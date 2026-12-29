#include "kuvahaus/color_science.hpp"
#include "kuvahaus/engines.hpp"
#include "kuvahaus/image_io.hpp"

#include <cassert>
#include <cmath>
#include <filesystem>
#include <iostream>
#include <vector>

namespace fs = std::filesystem;

static int gPassed = 0;
static int gFailed = 0;

#define PH_CHECK(cond, msg) do { \
    if (cond) { \
        ++gPassed; \
        std::cout << "  [PASS] " << msg << "\n"; \
    } else { \
        ++gFailed; \
        std::cerr << "  [FAIL] " << msg << "\n"; \
    } \
} while (0)

static double imageMeanLuma(const ph::ImageBuffer& img) {
    double sum = 0.0;
    for (int y = 0; y < img.height(); ++y)
        for (int x = 0; x < img.width(); ++x)
            sum += ph::luminanceRec2020(img.getRGB(x, y));
    return sum / std::max<size_t>(1, img.pixelCount());
}

static double imageLumaDiff(const ph::ImageBuffer& a, const ph::ImageBuffer& b) {
    int w = std::min(a.width(), b.width()), h = std::min(a.height(), b.height());
    double sum = 0.0;
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x)
            sum += std::fabs(ph::luminanceRec2020(a.getRGB(x, y)) - ph::luminanceRec2020(b.getRGB(x, y)));
    return sum / std::max(1, w * h);
}

int main() {
    std::cout << "=== KuvaHaus Comprehensive Clean-Room Core Test Suite ===\n";

    // 1. Color Science round-trips (sRGB <-> Linear <-> Rec.2020 <-> CIELAB <-> HSL)
    {
        ph::RGBf orig{0.35f, 0.58f, 0.22f};
        auto rec = ph::linearSRGBToRec2020(orig);
        auto back = ph::linearRec2020ToSRGB(rec);
        PH_CHECK(std::fabs(orig.r - back.r) < 1e-4f && std::fabs(orig.g - back.g) < 1e-4f && std::fabs(orig.b - back.b) < 1e-4f,
                 "Linear sRGB <-> Rec.2020 round-trip accuracy");

        auto lab = ph::linearRec2020ToLab(rec);
        auto fromLab = ph::labToLinearRec2020(lab);
        PH_CHECK(std::fabs(rec.r - fromLab.r) < 1e-3f && std::fabs(rec.g - fromLab.g) < 1e-3f && std::fabs(rec.b - fromLab.b) < 1e-3f,
                 "Linear Rec.2020 <-> CIELAB round-trip accuracy");

        auto hsl = ph::rgbToHSL(orig);
        auto rgb2 = ph::hslToRGB(hsl);
        PH_CHECK(std::fabs(orig.r - rgb2.r) < 1e-3f && std::fabs(orig.g - rgb2.g) < 1e-3f && std::fabs(orig.b - rgb2.b) < 1e-3f,
                 "RGB <-> HSL round-trip accuracy");

        auto curve = ph::buildToneCurveLUT({{0.0f, 0.0f}, {0.25f, 0.15f}, {0.75f, 0.85f}, {1.0f, 1.0f}});
        PH_CHECK(curve.eval(0.25f) < 0.20f && curve.eval(0.75f) > 0.80f && curve.eval(0.5f) > 0.45f,
                 "Monotone Fritsch-Carlson Tone Curve spline");
    }

    // Generate synthetic test scenes (Alpine landscape + Architecture)
    auto scene = ph::generateTestScene(320, 214, 0);
    auto archScene = ph::generateTestScene(320, 214, 1);

    // 2. RawLab Studio: Denoise variance reduction + Lensfun DB + Optical Deconvolution
    {
        auto noisy = scene.clone();
        ph::RawLabParams pr;
        pr.enabled = true;
        pr.denoiseMode = ph::DenoiseMode::DeepHybridNLM;
        pr.luminanceDenoise = 65.0f;
        pr.chrominanceDenoise = 70.0f;
        pr.opticalSharpness = true;
        pr.opticalSharpnessGlobal = 40.0f;
        pr.manualDistortionK1 = -0.08f;
        ph::applyRawLabEngine(noisy, pr, false);
        PH_CHECK(imageLumaDiff(scene, noisy) > 0.002, "RawLab Denoise + Optics + Deconvolution transforms image");
        auto lenses = ph::LensDatabase::instance().searchLenses("", "50mm");
        PH_CHECK(ph::LensDatabase::instance().isLoaded() && !lenses.empty(),
                 "Lensfun open optical database loaded with lens profiles");
    }

    // 3. Develop Studio: Exposure, Adaptive Lighting, Dehaze, HSL, Curves, Retouch
    {
        auto dev = scene.clone();
        ph::DevelopParams dp;
        dp.exposureEV = 0.5f;
        dp.adaptiveLighting = 50.0f;
        dp.atmosphericDehaze = 40.0f;
        dp.microcontrast = 35.0f;
        dp.temperatureK = 6200.0f;
        dp.hslBands[0].saturation = 30.0f; // Red poppies boost
        dp.toneCurve.enabled = true;
        dp.toneCurve.master = {{0.0f, 0.02f}, {0.25f, 0.20f}, {0.75f, 0.80f}, {1.0f, 0.98f}};
        dp.retouchStamps.push_back({0.3f, 0.3f, 0.4f, 0.4f, 0.04f, 0.5f, 1.0f, true});
        ph::applyDevelopEngine(dev, dp, false);
        PH_CHECK(imageMeanLuma(dev) > imageMeanLuma(scene) * 1.10, "Develop Studio Exposure + Adaptive Lighting + Dehaze + HSL");
    }

    // 4. Local Adjustments: ChromaPoint CIELAB color selectivity & Negative Protection Point
    {
        ph::LocalAdjustmentLayer cp;
        cp.type = ph::LocalMaskType::ChromaPoint;
        cp.x = 0.25f; cp.y = 0.15f; // Sky region
        cp.radius = 0.35f;
        cp.chromaSelectivity = 75.0f;
        cp.lumaSelectivity = 75.0f;
        cp.exposureEV = -1.2f;

        auto mask = ph::computeLocalMaskOverlay(scene, cp);
        float skyAlpha = mask[static_cast<size_t>(0.15f * scene.height()) * scene.width() + static_cast<int>(0.25f * scene.width())];
        float groundAlpha = mask[static_cast<size_t>(0.90f * scene.height()) * scene.width() + static_cast<int>(0.25f * scene.width())];
        PH_CHECK(skyAlpha > 0.80f && groundAlpha < 0.05f,
                 "ChromaPoint CIELAB selectivity isolates target sky from distant ground");

        auto loc = scene.clone();
        ph::LocalAdjustmentLayer neg = cp;
        neg.negativePoint = true;
        neg.radius = 0.12f;
        ph::applyLocalAdjustments(loc, {cp, neg}, false);
        PH_CHECK(imageLumaDiff(scene, loc) > 0.001, "ChromaPoint + Negative Protection Point local adjustment");
    }

    // 5. Analog Studio: 18 Film Profiles, Organic Grain, Toning, Light Leaks, Frames
    {
        PH_CHECK(ph::listFilmProfiles().size() >= 18, "Analog Studio ships 18+ clean-room film profiles");
        auto film = scene.clone();
        ph::AnalogParams ap;
        ap.enabled = true;
        ap.filmStock = ph::FilmStockId::StreetClassic400;
        ap.grainEnabled = true;
        ap.grainIntensity = 40.0f;
        ap.chemicalTone = ph::ChemicalToneId::SepiaWarm;
        ap.toneIntensity = 55.0f;
        ap.frameStyle = ph::FrameStyleId::FilmSprocket35mm;
        ph::applyAnalogEngine(film, ap, false);
        PH_CHECK(imageLumaDiff(scene, film) > 0.01, "Analog Studio Film Emulation + Grain + Sepia + 35mm Sprocket Frame");
    }

    // 6. Geometry Studio: Auto-Horizon, Keystone Homography, Edge Projection Fix, FlexGrid, Miniature
    {
        float autoAng = ph::estimateAutoHorizonAngle(archScene);
        PH_CHECK(std::isfinite(autoAng) && std::fabs(autoAng) <= 15.0f, "Geometry Auto-Horizon Sobel estimator");

        auto geo = archScene.clone();
        ph::GeometryParams gp;
        gp.verticalKeystone = -35.0f;
        gp.volumeMode = ph::EdgeProjectionMode::HorizontalVertical;
        gp.volumeStrength = 60.0f;
        gp.flexGrid.enabled = true;
        gp.flexGrid.ensureInitialized();
        gp.flexGrid.offsets[12] = {0.03f, -0.02f};
        gp.miniatureEnabled = true;
        gp.miniatureBlurStrength = 50.0f;
        ph::applyGeometryEngine(geo, gp, false);
        PH_CHECK(imageLumaDiff(archScene, geo) > 0.01, "Geometry Keystone + Edge Projection Fix + FlexGrid + Tilt-Shift");
    }

    // 7. FX Studio: FilterRack Stack + MonoLab + RetroLab + PointGrade + NoiseLab + FocusLab + HDRLab + HDR Merge
    {
        auto fx = scene.clone();
        ph::FxStudioParams fp;
        fp.filterRack.push_back({"c1", ph::FilterRackType::DynamicContrast, true, 80.0f, 40.0f, 35.0f, 25.0f, 0.0f});
        fp.filterRack.push_back({"c2", ph::FilterRackType::SoftDiffusionGlow, true, 50.0f, 35.0f, 30.0f, 20.0f, 0.0f});
        fp.pointGrades.push_back({"v1", 0.72f, 0.28f, 0.25f, 15.0f, 10.0f, 20.0f, 15.0f, 0.0f, 20.0f, 0, 0, 0});
        fp.noiseLab.enabled = true;
        fp.hdrLab.enabled = true;
        fp.focusLab.outputSharpenEnabled = true;
        ph::applyFxStudioEngine(fx, fp, false);
        PH_CHECK(imageLumaDiff(scene, fx) > 0.01, "FX Studio Unified Stack (NoiseLab + HDRLab + FilterRack + PointGrade + FocusLab)");

        // MonoLab dedicated monochrome darkroom
        auto sil = scene.clone();
        ph::FxStudioParams sp;
        sp.monoLab.enabled = true;
        sp.monoLab.filter = ph::ColorFilterId::Red;
        sp.monoLab.structure = 40.0f;
        sp.monoLab.burnEdges = 35.0f;
        ph::applyFxStudioEngine(sil, sp, false);
        auto pMid = sil.getRGB(sil.width() / 2, sil.height() / 2);
        auto pSrgb = ph::linearRec2020ToSRGB(pMid);
        PH_CHECK(std::fabs(pSrgb.r - pSrgb.g) < 0.02f && std::fabs(pSrgb.g - pSrgb.b) < 0.02f,
                 "MonoLab monochrome neutrality + red filter + edge burn");

        // Multi-Exposure HDR Merge
        auto bDark = scene.clone(), bMid = scene.clone(), bBright = scene.clone();
        for (int y = 0; y < scene.height(); ++y) {
            for (int x = 0; x < scene.width(); ++x) {
                auto c = scene.getRGB(x, y);
                bDark.setRGB(x, y, c * 0.25f);
                bBright.setRGB(x, y, c * 4.0f);
            }
        }
        ph::ImageBuffer hdrMerged;
        bool mergedOk = ph::mergeHdrBrackets({bDark, bMid, bBright}, {0.25f, 1.0f, 4.0f}, hdrMerged, true, true);
        PH_CHECK(mergedOk && !hdrMerged.empty(), "HDRLab Multi-Exposure Debevec + Ward MTB Bracket Merge");
    }

    // 8. Unified Pipeline + Sidecar JSON Round-Trip + SQLite Catalog + Multi-Format Export
    {
        ph::EditDocument doc;
        doc.rawLab.luminanceDenoise = 52.0f;
        doc.develop.exposureEV = 0.35f;
        doc.develop.atmosphericDehaze = 28.0f;
        doc.analog.enabled = true;
        doc.analog.filmStock = ph::FilmStockId::CinemaTungsten800;
        doc.geometry.horizonAngleDeg = 1.75f;
        doc.fxStudio.hdrLab.enabled = true;

        std::string json = ph::serializeEditDocumentJson(doc);
        ph::EditDocument restored;
        bool parsed = ph::deserializeEditDocumentJson(json, restored);
        PH_CHECK(parsed && std::fabs(restored.develop.exposureEV - 0.35f) < 1e-3f &&
                 restored.analog.filmStock == ph::FilmStockId::CinemaTungsten800 &&
                 std::fabs(restored.geometry.horizonAngleDeg - 1.75f) < 1e-3f,
                 "Non-destructive .khsidecar JSON serialization round-trip");

        ph::UnifiedPipeline pipe;
        ph::PipelineStageTiming timing;
        auto finalImg = pipe.process(scene, restored, false, &timing);
        PH_CHECK(!finalImg.empty() && timing.totalMs > 0.0, "Unified 6-Studio Non-Destructive Pipeline execution");

        auto hist = finalImg.computeHistogram();
        PH_CHECK(hist.maxCount > 0, "Live RGB/Luma Histogram & Zone 0-X statistics");

        // Multi-Format Export tests
        fs::path tmpDir = fs::temp_directory_path() / "kuvahaus_test_exports";
        fs::create_directories(tmpDir);
        const std::vector<std::pair<ph::ExportFormat, std::string>> fmts = {
            {ph::ExportFormat::JPEG, "out.jpg"},
            {ph::ExportFormat::PNG16, "out16.png"},
            {ph::ExportFormat::TIFF16, "out16.tif"},
            {ph::ExportFormat::LinearDNG_TIFF16, "out_linear.dng"},
            {ph::ExportFormat::WebP, "out.webp"},
            {ph::ExportFormat::JPEG_XL, "out.jxl"},
            {ph::ExportFormat::AVIF, "out.avif"}
        };
        for (const auto& [fmt, name] : fmts) {
            ph::ExportParams ep;
            ep.format = fmt;
            ep.watermarkEnabled = (fmt == ph::ExportFormat::JPEG);
            auto r = ph::exportImage(finalImg, ep, (tmpDir / name).string());
            PH_CHECK(r.ok && r.bytesWritten > 100, "Export format: " + name);
        }

        // Verify clean whites are never washed out or crushed on neutral / default Develop settings
        {
            ph::ImageBuffer whiteCheck(16, 16);
            whiteCheck.colorSpace = ph::ColorSpace::LinearRec2020;
            for (int y = 0; y < 16; ++y)
                for (int x = 0; x < 16; ++x)
                    whiteCheck.setRGB(x, y, {1.0f, 1.0f, 1.0f});
            ph::DevelopParams neutralDev;
            ph::applyDevelopEngine(whiteCheck, neutralDev, false);
            auto wp = whiteCheck.getRGB(8, 8);
            PH_CHECK(wp.r > 0.99f && wp.g > 0.99f && wp.b > 0.99f,
                     "Develop defaults preserve pure highlights with zero muddiness");
        }

        // Custom User Workflow Presets CRUD test
        {
            fs::path presetDir = tmpDir / "user_presets";
            ph::UserPreset up;
            up.name = "Portrait Daylight Workflow";
            up.subtitle = "Adaptive Denoise + Light Vibrance";
            up.accentColor = "#06B6D4";
            up.document = restored;
            up.document.rawLab.adaptiveAutoDenoise = true;
            up.document.develop.hslBands[1].saturation = 18.0f;
            bool saved = ph::saveUserPreset(up, presetDir.string());
            auto listed = ph::listUserPresets(presetDir.string());
            ph::UserPreset loaded;
            bool got = !listed.empty() && ph::loadUserPreset(listed[0].id, loaded, presetDir.string());
            bool deleted = !listed.empty() && ph::deleteUserPreset(listed[0].id, presetDir.string());
            PH_CHECK(saved && got && loaded.name == "Portrait Daylight Workflow" &&
                     std::fabs(loaded.document.develop.hslBands[1].saturation - 18.0f) < 1e-2f && deleted,
                     "Custom User Workflow Presets save/list/load/delete round-trip");
        }

        // SQLite Media Library Catalog test
        fs::path dbPath = tmpDir / "test_catalog.sqlite";
        fs::remove(dbPath);
        {
            ph::PhotoCatalog cat(dbPath.string());
            int scanned = cat.scanFolder(tmpDir.string(), false);
            PH_CHECK(cat.isOpen() && scanned >= 4, "SQLite Media Library folder scan");
            cat.setRating((tmpDir / "out.jpg").string(), 5);
            cat.setProject((tmpDir / "out.jpg").string(), "Favorites");
            ph::CatalogFilter cf;
            cf.minRating = 5;
            cf.projectName = "Favorites";
            auto rows = cat.query(cf);
            PH_CHECK(rows.size() == 1 && rows[0].rating == 5, "SQLite DAM rating/project query");
        }
        fs::remove_all(tmpDir);
    }

    std::cout << "\nSummary: " << gPassed << " passed, " << gFailed << " failed.\n";
    return (gFailed == 0) ? 0 : 1;
}
