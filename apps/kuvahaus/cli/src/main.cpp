#include "kuvahaus/engines.hpp"
#include "kuvahaus/image_io.hpp"

#include <cstring>
#include <iostream>
#include <string>
#include <vector>

static void printUsage() {
    std::cout <<
        "KuvaHaus CLI " KUVAHAUS_VERSION_STRING " — Clean-Room Unified RAW, Film, Geometry & Creative Photography Engine\n\n"
        "Usage:\n"
        "  kuvahaus-cli info                                 Show compiled capabilities & lens database status\n"
        "  kuvahaus-cli rawlab <in> <out.dng|tif|jpg>       Run RawLab optical + deep hybrid denoise pipeline\n"
        "  kuvahaus-cli process <in> <out> [options]         Process image with sidecar or CLI flags\n"
        "      --sidecar <file.khsidecar>                      Apply non-destructive KuvaHaus sidecar\n"
        "      --film <0..18>                                  Apply Analog Studio film profile\n"
        "      --dehaze <0..100>                               Apply Atmospheric Dehaze\n"
        "      --adaptive-light <0..100>                          Apply Adaptive Lighting dynamic range optimizer\n"
        "      --keystone-v <-100..100>                        Apply Geometry vertical perspective correction\n"
        "      --monolab-bw                                     Enable MonoLab darkroom B&W mode\n"
        "      --hdr-tonemap                                   Enable single-image HDRLab tone mapping\n"
        "      --format <jpg|png|png16|tif|tif16|dng|webp|jxl|avif>\n"
        "  kuvahaus-cli hdr-merge <out.tif> <in1> <in2> ...  Merge bracketed exposures into linear HDR\n"
        "  kuvahaus-cli demo <out_prefix>                    Render synthetic RAW scene across all studios\n";
}

static ph::ExportFormat parseFormat(const std::string& s) {
    if (s == "png") return ph::ExportFormat::PNG8;
    if (s == "png16") return ph::ExportFormat::PNG16;
    if (s == "tif" || s == "tiff") return ph::ExportFormat::TIFF8;
    if (s == "tif16" || s == "tiff16") return ph::ExportFormat::TIFF16;
    if (s == "dng") return ph::ExportFormat::LinearDNG_TIFF16;
    if (s == "webp") return ph::ExportFormat::WebP;
    if (s == "jxl") return ph::ExportFormat::JPEG_XL;
    if (s == "avif") return ph::ExportFormat::AVIF;
    if (s == "heif" || s == "heic") return ph::ExportFormat::HEIF;
    return ph::ExportFormat::JPEG;
}

int main(int argc, char** argv) {
    if (argc < 2) {
        printUsage();
        return 0;
    }

    std::string cmd = argv[1];
    if (cmd == "info" || cmd == "--info") {
        std::cout << "KuvaHaus Engine " KUVAHAUS_VERSION_STRING "\nCapabilities:\n";
        for (const auto& c : ph::supportedCapabilities()) {
            std::cout << "  [+] " << c << "\n";
        }
        std::cout << "Lensfun DB Loaded: " << (ph::LensDatabase::instance().isLoaded() ? "YES" : "NO") << "\n";
        std::cout << "Built-in Analog Film Profiles: " << ph::listFilmProfiles().size() << "\n";
        return 0;
    }

    if (cmd == "rawlab" && argc >= 4) {
        std::string inPath = argv[2];
        std::string outPath = argv[3];
        ph::ImageBuffer img;
        std::string err;
        if (!ph::loadImage(inPath, img, {}, &err)) {
            std::cerr << "Error loading image: " << err << "\n";
            return 1;
        }
        ph::EditDocument doc;
        doc.rawLab.enabled = true;
        doc.rawLab.denoiseMode = ph::DenoiseMode::DeepHybridNLM;
        doc.rawLab.luminanceDenoise = 42.0f;
        doc.rawLab.chrominanceDenoise = 52.0f;
        doc.rawLab.opticalSharpness = true;
        doc.rawLab.opticalSharpnessGlobal = 38.0f;

        ph::UnifiedPipeline pipe;
        ph::PipelineStageTiming t;
        auto out = pipe.process(img, doc, false, &t);

        ph::ExportParams ep;
        ep.format = (outPath.ends_with(".dng")) ? ph::ExportFormat::LinearDNG_TIFF16
                  : (outPath.ends_with(".tif") || outPath.ends_with(".tiff")) ? ph::ExportFormat::TIFF16
                  : (outPath.ends_with(".png")) ? ph::ExportFormat::PNG16
                  : ph::ExportFormat::JPEG;
        auto res = ph::exportImage(out, ep, outPath);
        if (!res.ok) {
            std::cerr << "Export failed: " << res.error << "\n";
            return 1;
        }
        std::cout << "RawLab exported " << res.outputPath << " (" << res.bytesWritten
                  << " bytes) in " << t.totalMs << " ms\n";
        return 0;
    }

    if (cmd == "process" && argc >= 4) {
        std::string inPath = argv[2];
        std::string outPath = argv[3];
        ph::ImageBuffer img;
        std::string err;
        if (!ph::loadImage(inPath, img, {}, &err)) {
            std::cerr << "Error loading image: " << err << "\n";
            return 1;
        }
        ph::EditDocument doc;
        ph::loadSidecarFile(inPath, doc); // automatically inherit existing sidecar if present
        ph::ExportParams ep;
        ep.format = ph::ExportFormat::JPEG;

        for (int i = 4; i < argc; ++i) {
            std::string arg = argv[i];
            if (arg == "--sidecar" && i + 1 < argc) {
                ph::loadSidecarFile(argv[++i], doc);
            } else if (arg == "--film" && i + 1 < argc) {
                doc.analog.enabled = true;
                doc.analog.filmStock = static_cast<ph::FilmStockId>(std::stoi(argv[++i]));
            } else if (arg == "--dehaze" && i + 1 < argc) {
                doc.develop.atmosphericDehaze = std::stof(argv[++i]);
            } else if (arg == "--adaptive-light" && i + 1 < argc) {
                doc.develop.adaptiveLighting = std::stof(argv[++i]);
            } else if (arg == "--keystone-v" && i + 1 < argc) {
                doc.geometry.verticalKeystone = std::stof(argv[++i]);
            } else if (arg == "--monolab-bw") {
                doc.fxStudio.monoLab.enabled = true;
                doc.fxStudio.monoLab.contrast = 30.0f;
                doc.fxStudio.monoLab.structure = 35.0f;
            } else if (arg == "--hdr-tonemap") {
                doc.fxStudio.hdrLab.enabled = true;
            } else if (arg == "--format" && i + 1 < argc) {
                ep.format = parseFormat(argv[++i]);
            }
        }

        ph::UnifiedPipeline pipe;
        ph::PipelineStageTiming t;
        auto out = pipe.process(img, doc, false, &t);
        auto res = ph::exportImage(out, ep, outPath);
        if (!res.ok) {
            std::cerr << "Export failed: " << res.error << "\n";
            return 1;
        }
        std::cout << "Processed -> " << res.outputPath << " (" << res.bytesWritten
                  << " bytes) in " << t.totalMs << " ms\n";
        return 0;
    }

    if (cmd == "hdr-merge" && argc >= 5) {
        std::string outPath = argv[2];
        std::vector<ph::ImageBuffer> brackets;
        std::vector<float> exposures;
        for (int i = 3; i < argc; ++i) {
            ph::ImageBuffer b;
            std::string err;
            if (!ph::loadImage(argv[i], b, {}, &err)) {
                std::cerr << "Failed loading bracket " << argv[i] << ": " << err << "\n";
                return 1;
            }
            float ev = (b.metadata.shutterSpeedSec > 0.0f)
                ? b.metadata.shutterSpeedSec
                : std::pow(2.0f, static_cast<float>(i - 3) * 2.0f - 2.0f);
            brackets.push_back(std::move(b));
            exposures.push_back(ev);
        }
        ph::ImageBuffer merged;
        if (!ph::mergeHdrBrackets(brackets, exposures, merged, true, true)) {
            std::cerr << "HDR merge failed\n";
            return 1;
        }
        ph::EditDocument doc;
        doc.fxStudio.hdrLab.enabled = true;
        ph::UnifiedPipeline pipe;
        auto mapped = pipe.process(merged, doc, false);
        ph::ExportParams ep;
        ep.format = ph::ExportFormat::TIFF16;
        auto res = ph::exportImage(mapped, ep, outPath);
        std::cout << "HDR merged -> " << res.outputPath << " (" << res.bytesWritten << " bytes)\n";
        return res.ok ? 0 : 1;
    }

    if (cmd == "demo" && argc >= 3) {
        std::string prefix = argv[2];
        auto scene = ph::generateTestScene(960, 640, 0);
        ph::EditDocument doc;
        doc.rawLab.luminanceDenoise = 38.0f;
        doc.develop.adaptiveLighting = 45.0f;
        doc.develop.atmosphericDehaze = 35.0f;
        doc.develop.microcontrast = 25.0f;
        doc.analog.enabled = true;
        doc.analog.filmStock = ph::FilmStockId::WarmPortrait160;
        doc.analog.grainEnabled = true;
        doc.analog.grainIntensity = 22.0f;
        ph::UnifiedPipeline pipe;
        ph::PipelineStageTiming t;
        auto out = pipe.process(scene, doc, false, &t);
        ph::ExportParams ep;
        ep.format = ph::ExportFormat::PNG8;
        auto res = ph::exportImage(out, ep, prefix + "_demo.png");
        std::cout << "Demo rendered -> " << res.outputPath << " in " << t.totalMs << " ms\n";
        return res.ok ? 0 : 1;
    }

    printUsage();
    return 1;
}
