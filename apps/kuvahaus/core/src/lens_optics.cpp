#include "kuvahaus/engines.hpp"
#include "kuvahaus/color_science.hpp"

#include <algorithm>
#include <cmath>

#ifdef PH_HAVE_LENSFUN
#include <lensfun/lensfun.h>
#endif

namespace ph {

LensDatabase& LensDatabase::instance() {
    static LensDatabase inst;
    return inst;
}

LensDatabase::LensDatabase() {
#ifdef PH_HAVE_LENSFUN
    lfDatabase* db = lf_db_new();
    if (db) {
        if (db->Load() == LF_NO_ERROR) {
            dbHandle_ = db;
            loaded_ = true;
        } else {
            lf_db_destroy(db);
        }
    }
#endif
}

LensDatabase::~LensDatabase() {
#ifdef PH_HAVE_LENSFUN
    if (dbHandle_) {
        lf_db_destroy(static_cast<lfDatabase*>(dbHandle_));
        dbHandle_ = nullptr;
    }
#endif
}

std::vector<std::string> LensDatabase::searchCameras(const std::string& query) const {
    std::vector<std::string> results;
#ifdef PH_HAVE_LENSFUN
    if (!loaded_ || !dbHandle_) return results;
    auto* db = static_cast<lfDatabase*>(dbHandle_);
    const lfCamera** cams = db->FindCameras(nullptr, query.empty() ? nullptr : query.c_str());
    if (cams) {
        for (int i = 0; cams[i] && i < 64; ++i) {
            std::string name;
            if (cams[i]->Maker) name += cams[i]->Maker;
            if (cams[i]->Model) {
                if (!name.empty()) name += " ";
                name += cams[i]->Model;
            }
            if (!name.empty()) results.push_back(name);
        }
        lf_free(cams);
    }
#endif
    return results;
}

std::vector<LensInfo> LensDatabase::searchLenses(const std::string& cameraQuery,
                                                 const std::string& lensQuery) const {
    std::vector<LensInfo> results;
#ifdef PH_HAVE_LENSFUN
    if (!loaded_ || !dbHandle_) return results;
    auto* db = static_cast<lfDatabase*>(dbHandle_);
    const lfCamera* cam = nullptr;
    const lfCamera** cams = nullptr;
    if (!cameraQuery.empty()) {
        cams = db->FindCameras(nullptr, cameraQuery.c_str());
        if (cams && cams[0]) cam = cams[0];
    }
    const lfLens** lenses = db->FindLenses(cam, nullptr, lensQuery.empty() ? nullptr : lensQuery.c_str());
    if (lenses) {
        for (int i = 0; lenses[i] && i < 64; ++i) {
            LensInfo info;
            if (lenses[i]->Maker) info.maker = lenses[i]->Maker;
            if (lenses[i]->Model) info.model = lenses[i]->Model;
            info.minFocal = lenses[i]->MinFocal;
            info.maxFocal = lenses[i]->MaxFocal;
            info.minAperture = lenses[i]->MinAperture;
            results.push_back(info);
        }
        lf_free(lenses);
    }
    if (cams) lf_free(cams);
#endif
    return results;
}

// Clean-room Brown-Conrady manual radial distortion & cosine^4 vignetting fallback
static void applyManualOptics(ImageBuffer& img, const RawLabParams& params) {
    int w = img.width();
    int h = img.height();
    float cx = 0.5f * (w - 1);
    float cy = 0.5f * (h - 1);
    float maxR = std::sqrt(cx * cx + cy * cy);

    if (params.correctVignetting && std::fabs(params.manualVignetteAmount) > 0.25f) {
        float strength = params.manualVignetteAmount * 0.01f * (params.vignettingIntensity * 0.01f);
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
        for (int y = 0; y < h; ++y) {
            float dy = (y - cy) / maxR;
            for (int x = 0; x < w; ++x) {
                float dx = (x - cx) / maxR;
                float r2 = dx * dx + dy * dy;
                float gain = 1.0f + strength * (0.55f * r2 + 0.45f * r2 * r2);
                gain = std::clamp(gain, 0.2f, 3.0f);
                RGBf c = img.getRGB(x, y);
                img.setRGB(x, y, c * gain);
            }
        }
    }

    if (params.correctDistortion && std::fabs(params.manualDistortionK1) > 0.001f) {
        float k1 = params.manualDistortionK1 * (params.distortionIntensity * 0.01f);
        float k2 = k1 * 0.15f;
        // Compute subtle auto-scale so corners remain filled
        float cornerScale = 1.0f / std::max(0.6f, 1.0f + k1 * 0.5f + k2 * 0.25f);
        if (k1 > 0.0f) cornerScale = 1.0f;

        ImageBuffer src = img.clone();
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
        for (int y = 0; y < h; ++y) {
            float ny = ((y - cy) / maxR) * cornerScale;
            for (int x = 0; x < w; ++x) {
                float nx = ((x - cx) / maxR) * cornerScale;
                float r2 = nx * nx + ny * ny;
                float f = 1.0f + k1 * r2 + k2 * r2 * r2;
                float sx = cx + nx * f * maxR;
                float sy = cy + ny * f * maxR;
                img.setRGB(x, y, src.sampleBicubic(sx, sy));
            }
        }
    }
}

bool LensDatabase::applyLensCorrections(ImageBuffer& img, const RawLabParams& params) const {
    if (img.empty()) return false;
    bool appliedProfile = false;

#ifdef PH_HAVE_LENSFUN
    if (loaded_ && dbHandle_ && params.autoLensProfile) {
        auto* db = static_cast<lfDatabase*>(dbHandle_);
        std::string camModel = params.overrideCamera.empty() ? img.metadata.cameraModel : params.overrideCamera;
        std::string lensModel = params.overrideLens.empty() ? img.metadata.lensModel : params.overrideLens;

        if (!lensModel.empty()) {
            const lfCamera* cam = nullptr;
            const lfCamera** cams = nullptr;
            if (!camModel.empty()) {
                cams = db->FindCameras(img.metadata.cameraMake.empty() ? nullptr : img.metadata.cameraMake.c_str(),
                                       camModel.c_str());
                if (cams && cams[0]) cam = cams[0];
            }
            const lfLens** lenses = db->FindLenses(cam, nullptr, lensModel.c_str());
            if (lenses && lenses[0]) {
                const lfLens* lens = lenses[0];
                float crop = cam ? cam->CropFactor : (img.metadata.cropFactor > 0.0f ? img.metadata.cropFactor : 1.0f);
                float focal = (img.metadata.focalLengthMm > 0.0f) ? img.metadata.focalLengthMm : lens->MinFocal;
                float aperture = (img.metadata.apertureF > 0.0f) ? img.metadata.apertureF : std::max(2.8f, lens->MinAperture);

                int flags = 0;
                if (params.correctVignetting && params.vignettingIntensity > 1.0f) flags |= LF_MODIFY_VIGNETTING;
                if (params.correctDistortion && params.distortionIntensity > 1.0f) flags |= LF_MODIFY_DISTORTION | LF_MODIFY_SCALE;
                if (params.correctChromaticAberration) flags |= LF_MODIFY_TCA;

                if (flags != 0 && focal > 0.0f) {
                    lfModifier mod(lens, crop, img.width(), img.height());
                    int appliedFlags = mod.Initialize(lens, LF_PF_F32, focal, aperture, 1000.0f, 0.0f, LF_RECTILINEAR, flags, false);

                    // 1. Vignetting (in-place linear RGB)
                    if ((appliedFlags & LF_MODIFY_VIGNETTING) && params.correctVignetting) {
                        int w = img.width(), h = img.height();
                        float mix = std::clamp(params.vignettingIntensity * 0.01f, 0.0f, 1.0f);
                        ImageBuffer orig = (mix < 0.99f) ? img.clone() : ImageBuffer{};
                        mod.ApplyColorModification(img.data(), 0.0f, 0.0f, w, h, LF_CR_4(RED, GREEN, BLUE, UNKNOWN), w * 4 * sizeof(float));
                        if (!orig.empty()) {
                            for (int y = 0; y < h; ++y)
                                for (int x = 0; x < w; ++x)
                                    img.setRGB(x, y, orig.getRGB(x, y) * (1.0f - mix) + img.getRGB(x, y) * mix);
                        }
                        appliedProfile = true;
                    }

                    // 2. Geometry distortion + lateral chromatic aberration (subpixel R/G/B warp)
                    if ((appliedFlags & (LF_MODIFY_DISTORTION | LF_MODIFY_TCA)) != 0) {
                        int w = img.width(), h = img.height();
                        ImageBuffer src = img.clone();
                        std::vector<float> coords(static_cast<size_t>(w) * 6);
                        for (int y = 0; y < h; ++y) {
                            if (mod.ApplySubpixelDistortion(0.0f, static_cast<float>(y), w, 1, coords.data())) {
                                for (int x = 0; x < w; ++x) {
                                    float rx = coords[x * 6 + 0], ry = coords[x * 6 + 1];
                                    float gx = coords[x * 6 + 2], gy = coords[x * 6 + 3];
                                    float bx = coords[x * 6 + 4], by = coords[x * 6 + 5];
                                    RGBf rS = src.sampleBilinear(rx, ry);
                                    RGBf gS = src.sampleBilinear(gx, gy);
                                    RGBf bS = src.sampleBilinear(bx, by);
                                    img.setRGB(x, y, {rS.r, gS.g, bS.b});
                                }
                            }
                        }
                        appliedProfile = true;
                    }
                }
            }
            if (lenses) lf_free(lenses);
            if (cams) lf_free(cams);
        }
    }
#endif

    // Apply manual overrides on top (or when no automatic profile matched)
    applyManualOptics(img, params);
    return appliedProfile;
}

} // namespace ph
