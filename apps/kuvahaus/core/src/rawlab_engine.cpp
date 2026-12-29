#include "kuvahaus/engines.hpp"
#include "kuvahaus/color_science.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <filesystem>
#include <vector>

#ifdef PH_HAVE_ONNXRUNTIME
#include <onnxruntime_cxx_api.h>
#endif

namespace ph {

// 1. Hot / Dead impulse pixel suppression (3x3 median threshold filter)
static void removeImpulsePixels(ImageBuffer& img, float strength) {
    if (strength <= 1.0f || img.width() < 3 || img.height() < 3) return;
    int w = img.width(), h = img.height();
    ImageBuffer src = img.clone();
    float thresh = std::max(0.04f, 0.35f * (1.0f - strength * 0.0085f));

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 1; y < h - 1; ++y) {
        for (int x = 1; x < w - 1; ++x) {
            RGBf c = src.getRGB(x, y);
            float lumC = luminanceRec2020(c);
            std::array<float, 8> nl;
            RGBf avg{0, 0, 0};
            int k = 0;
            for (int dy = -1; dy <= 1; ++dy) {
                for (int dx = -1; dx <= 1; ++dx) {
                    if (dx == 0 && dy == 0) continue;
                    RGBf nb = src.getRGB(x + dx, y + dy);
                    nl[k++] = luminanceRec2020(nb);
                    avg += nb;
                }
            }
            std::sort(nl.begin(), nl.end());
            float med = 0.5f * (nl[3] + nl[4]);
            float spread = nl[6] - nl[1];
            if (std::fabs(lumC - med) > thresh + 1.8f * spread) {
                img.setRGB(x, y, avg * 0.125f);
            }
        }
    }
}

// Separable à-trous B3-spline wavelet low-pass filter [1/16, 1/4, 3/8, 1/4, 1/16] at stride step
static void atrousBlurPlane(const std::vector<float>& in, std::vector<float>& out,
                            std::vector<float>& tmp, int w, int h, int step) {
    constexpr float k0 = 3.0f / 8.0f;
    constexpr float k1 = 1.0f / 4.0f;
    constexpr float k2 = 1.0f / 16.0f;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        const float* row = in.data() + static_cast<size_t>(y) * w;
        float* dst = tmp.data() + static_cast<size_t>(y) * w;
        for (int x = 0; x < w; ++x) {
            int xm2 = std::clamp(x - 2 * step, 0, w - 1);
            int xm1 = std::clamp(x - step, 0, w - 1);
            int xp1 = std::clamp(x + step, 0, w - 1);
            int xp2 = std::clamp(x + 2 * step, 0, w - 1);
            dst[x] = k2 * (row[xm2] + row[xp2]) + k1 * (row[xm1] + row[xp1]) + k0 * row[x];
        }
    }

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        int ym2 = std::clamp(y - 2 * step, 0, h - 1);
        int ym1 = std::clamp(y - step, 0, h - 1);
        int yp1 = std::clamp(y + step, 0, h - 1);
        int yp2 = std::clamp(y + 2 * step, 0, h - 1);
        float* dst = out.data() + static_cast<size_t>(y) * w;
        for (int x = 0; x < w; ++x) {
            dst[x] = k2 * (tmp[static_cast<size_t>(ym2) * w + x] + tmp[static_cast<size_t>(yp2) * w + x])
                   + k1 * (tmp[static_cast<size_t>(ym1) * w + x] + tmp[static_cast<size_t>(yp1) * w + x])
                   + k0 * tmp[static_cast<size_t>(y) * w + x];
        }
    }
}

// Robust flat-patch high-frequency noise estimator (Immerkaer 3x3 Laplacian MAD in CIELAB)
static std::pair<float, float> estimateLabNoiseSigma(const std::vector<float>& L,
                                                     const std::vector<float>& A,
                                                     const std::vector<float>& B,
                                                     int w, int h) {
    if (w < 8 || h < 8) return {0.0f, 0.0f};
    std::vector<float> lapL, lapC;
    int step = std::max(2, std::min(w, h) / 72);
    lapL.reserve(4096);
    lapC.reserve(4096);

    for (int y = 2; y < h - 2; y += step) {
        for (int x = 2; x < w - 2; x += step) {
            size_t c = static_cast<size_t>(y) * w + x;
            // Immerkaer fast noise-estimation kernel: [1 -2 1; -2 4 -2; 1 -2 1] / 6
            auto immerkaer = [&](const std::vector<float>& ch) {
                float v = 4.0f * ch[c]
                        - 2.0f * (ch[c - 1] + ch[c + 1] + ch[c - w] + ch[c + w])
                        + (ch[c - w - 1] + ch[c - w + 1] + ch[c + w - 1] + ch[c + w + 1]);
                return std::fabs(v) * (1.0f / 6.0f);
            };
            lapL.push_back(immerkaer(L));
            lapC.push_back(0.5f * (immerkaer(A) + immerkaer(B)));
        }
    }
    if (lapL.empty()) return {0.0f, 0.0f};
    // Lower quartile isolates smooth background/skin patches from high-detail hair/edges
    size_t qIdx = lapL.size() / 4;
    std::nth_element(lapL.begin(), lapL.begin() + qIdx, lapL.end());
    std::nth_element(lapC.begin(), lapC.begin() + qIdx, lapC.end());
    return {lapL[qIdx] * 1.4826f, lapC[qIdx] * 1.4826f};
}

// 2. Clean-Room Adaptive Edge-Preserving Wavelet + Hybrid Denoiser (CIELAB space)
static void applyHybridWaveletDenoise(ImageBuffer& img, const RawLabParams& params, bool previewMode) {
    if (params.denoiseMode == DenoiseMode::Off) return;
    if (params.luminanceDenoise < 0.5f && params.chrominanceDenoise < 0.5f) return;

    int w = img.width(), h = img.height();
    size_t n = img.pixelCount();
    std::vector<float> L(n), A(n), B(n);

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            size_t i = static_cast<size_t>(y) * w + x;
            Labf lab = linearRec2020ToLab(img.getRGB(x, y));
            L[i] = lab.L;
            A[i] = lab.a;
            B[i] = lab.b;
        }
    }

    float effLuma = params.luminanceDenoise;
    float effChroma = params.chrominanceDenoise;

    // Adaptive noise gating: on clean low-noise portraits/daylight photos, avoid softening skin/hair!
    if (params.adaptiveAutoDenoise) {
        auto [sigL, sigC] = estimateLabNoiseSigma(L, A, B, w, h);
        // Clean photos typically have sigL ~ 0.05..0.35; noisy high-ISO photos have sigL ~ 0.8..4.0+
        float lumaGate = std::clamp((sigL - 0.35f) / 1.45f, 0.0f, 1.0f);
        float chromaGate = std::clamp((sigC - 0.18f) / 1.10f, 0.12f, 1.0f);
        if (img.metadata.iso >= 1600) {
            lumaGate = std::max(lumaGate, std::clamp((img.metadata.iso - 800.0f) / 3200.0f, 0.25f, 1.0f));
        }
        effLuma *= lumaGate;
        effChroma *= chromaGate;
    }

    if (effLuma < 0.3f && effChroma < 0.3f) return;

    // Precompute normalized luminance edge magnitude so hair, eyelashes, and sharp edges are protected
    std::vector<float> edgeProtect(n, 0.0f);
    if (effLuma >= 0.3f) {
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
        for (int y = 1; y < h - 1; ++y) {
            for (int x = 1; x < w - 1; ++x) {
                size_t i = static_cast<size_t>(y) * w + x;
                float gx = L[i + 1] - L[i - 1];
                float gy = L[i + w] - L[i - w];
                float mag = std::sqrt(gx * gx + gy * gy);
                // Edges stronger than 2.2 Lab units get strong detail protection
                edgeProtect[i] = std::clamp((mag - 1.2f) / 5.5f, 0.0f, 1.0f);
            }
        }
    }

    auto waveletShrink = [&](std::vector<float>& ch, float strength, bool isLuma) {
        if (strength < 0.3f) return;
        int levels = isLuma ? (previewMode ? 1 : 2) : (previewMode ? 2 : 3);
        std::vector<float> cur = ch;
        std::vector<float> smooth(n), tmp(n), accum(n, 0.0f);

        // Conservative luminance sigma preserves fine texture while chroma smoothly cleans color blotches
        float baseSigma = isLuma ? (strength * 0.032f) : (strength * 0.18f);
        float detailFloor = isLuma ? std::clamp(params.detailRecovery * 0.0065f, 0.0f, 0.65f) : 0.08f;

        for (int lvl = 0; lvl < levels; ++lvl) {
            int step = 1 << lvl;
            atrousBlurPlane(cur, smooth, tmp, w, h, step);
            float thr = baseSigma / std::pow(1.55f, static_cast<float>(lvl));

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
            for (size_t i = 0; i < n; ++i) {
                float d = cur[i] - smooth[i];
                float ad = std::fabs(d);
                float shrunk = 0.0f;
                if (ad > 1e-5f) {
                    float atten = (ad * ad) / (ad * ad + thr * thr);
                    if (isLuma) {
                        // Combine structural edge protection with user detailRecovery slider
                        float keep = std::max(detailFloor, edgeProtect[i] * 0.90f);
                        atten = atten + (1.0f - atten) * keep;
                    }
                    shrunk = d * atten;
                }
                accum[i] += shrunk;
            }
            cur.swap(smooth);
        }
        for (size_t i = 0; i < n; ++i) {
            ch[i] = cur[i] + accum[i];
        }
    };

    waveletShrink(L, effLuma, true);
    waveletShrink(A, effChroma, false);
    waveletShrink(B, effChroma, false);

    // Optional edge-preserving bilateral pass ONLY when DeepHybridNLM / DeepExtraDetail selected
    if ((params.denoiseMode == DenoiseMode::DeepHybridNLM ||
         params.denoiseMode == DenoiseMode::DeepExtraDetail) &&
        effLuma > 6.0f) {
        int rad = previewMode ? 1 : 2;
        float sigmaRange = std::max(0.6f, effLuma * (params.denoiseMode == DenoiseMode::DeepExtraDetail ? 0.038f : 0.055f));
        float invTwoSig2 = 1.0f / (2.0f * sigmaRange * sigmaRange);
        std::vector<float> Lout = L;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
        for (int y = 0; y < h; ++y) {
            for (int x = 0; x < w; ++x) {
                size_t idx = static_cast<size_t>(y) * w + x;
                float lc = L[idx];
                float sum = 0.0f, wsum = 0.0f;
                for (int dy = -rad; dy <= rad; ++dy) {
                    int ny = std::clamp(y + dy, 0, h - 1);
                    for (int dx = -rad; dx <= rad; ++dx) {
                        int nx = std::clamp(x + dx, 0, w - 1);
                        float ln = L[static_cast<size_t>(ny) * w + nx];
                        float dl = ln - lc;
                        float spatial = std::exp(-static_cast<float>(dx * dx + dy * dy) / (2.0f * rad * rad));
                        float weight = spatial * std::exp(-(dl * dl) * invTwoSig2);
                        sum += ln * weight;
                        wsum += weight;
                    }
                }
                float filtered = (wsum > 1e-6f) ? (sum / wsum) : lc;
                float detailBlend = std::clamp(params.detailRecovery * 0.006f + edgeProtect[idx] * 0.5f, 0.0f, 0.85f);
                Lout[idx] = filtered * (1.0f - detailBlend) + lc * detailBlend;
            }
        }
        L.swap(Lout);
    }

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            size_t i = static_cast<size_t>(y) * w + x;
            img.setRGB(x, y, labToLinearRec2020({std::clamp(L[i], 0.0f, 120.0f), A[i], B[i]}));
        }
    }
}

#ifdef PH_HAVE_ONNXRUNTIME
// Optional user-supplied ONNX neural denoiser inference (expects NCHW [1, 3, H, W] float32 [0..1])
static bool applyOnnxNeuralDenoise(ImageBuffer& img, const std::string& modelPath, float blend) {
    if (modelPath.empty() || !std::filesystem::exists(modelPath)) return false;
    try {
        Ort::Env env(ORT_LOGGING_LEVEL_WARNING, "KuvaHausNeural");
        Ort::SessionOptions opts;
        opts.SetIntraOpNumThreads(4);
        opts.SetGraphOptimizationLevel(GraphOptimizationLevel::ORT_ENABLE_ALL);
        Ort::Session session(env, modelPath.c_str(), opts);

        Ort::AllocatorWithDefaultOptions alloc;
        auto inName = session.GetInputNameAllocated(0, alloc);
        auto outName = session.GetOutputNameAllocated(0, alloc);

        int w = img.width(), h = img.height();
        std::vector<float> inputData(static_cast<size_t>(3) * h * w);
        for (int y = 0; y < h; ++y) {
            for (int x = 0; x < w; ++x) {
                RGBf s = linearRec2020ToSRGB(img.getRGB(x, y));
                size_t idx = static_cast<size_t>(y) * w + x;
                inputData[0 * h * w + idx] = linearToSrgb(std::clamp(s.r, 0.0f, 1.0f));
                inputData[1 * h * w + idx] = linearToSrgb(std::clamp(s.g, 0.0f, 1.0f));
                inputData[2 * h * w + idx] = linearToSrgb(std::clamp(s.b, 0.0f, 1.0f));
            }
        }
        std::array<int64_t, 4> shape = {1, 3, h, w};
        Ort::MemoryInfo memInfo = Ort::MemoryInfo::CreateCpu(OrtArenaAllocator, OrtMemTypeDefault);
        Ort::Value inTensor = Ort::Value::CreateTensor<float>(memInfo, inputData.data(), inputData.size(), shape.data(), 4);

        const char* inNames[] = {inName.get()};
        const char* outNames[] = {outName.get()};
        auto outputs = session.Run(Ort::RunOptions{nullptr}, inNames, &inTensor, 1, outNames, 1);
        if (outputs.empty()) return false;

        const float* outData = outputs[0].GetTensorData<float>();
        for (int y = 0; y < h; ++y) {
            for (int x = 0; x < w; ++x) {
                size_t idx = static_cast<size_t>(y) * w + x;
                RGBf denoised = linearSRGBToRec2020({
                    srgbToLinear(std::clamp(outData[0 * h * w + idx], 0.0f, 1.0f)),
                    srgbToLinear(std::clamp(outData[1 * h * w + idx], 0.0f, 1.0f)),
                    srgbToLinear(std::clamp(outData[2 * h * w + idx], 0.0f, 1.0f))
                });
                RGBf orig = img.getRGB(x, y);
                img.setRGB(x, y, orig * (1.0f - blend) + denoised * blend);
            }
        }
        return true;
    } catch (...) {
        return false;
    }
}
#endif

// 3. Purple Fringe / Longitudinal CA Suppression along high-contrast edges
static void suppressPurpleFringe(ImageBuffer& img, float strength) {
    if (strength <= 1.0f) return;
    int w = img.width(), h = img.height();
    ImageBuffer src = img.clone();
    float amt = std::clamp(strength * 0.01f, 0.0f, 1.0f);

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 1; y < h - 1; ++y) {
        for (int x = 1; x < w - 1; ++x) {
            RGBf c = src.getRGB(x, y);
            // Purple/magenta excess: both R and B exceed G noticeably near bright edges
            float purpleExcess = std::min(c.r, c.b) - c.g;
            if (purpleExcess > 0.03f) {
                float maxNb = 0.0f;
                for (int dy = -1; dy <= 1; ++dy)
                    for (int dx = -1; dx <= 1; ++dx)
                        maxNb = std::max(maxNb, luminanceRec2020(src.getRGB(x + dx, y + dy)));
                float curL = luminanceRec2020(c);
                if (maxNb - curL > 0.15f) {
                    float f = std::clamp(purpleExcess * 4.0f, 0.0f, 1.0f) * amt;
                    RGBf neutral{curL, curL, curL};
                    img.setRGB(x, y, c * (1.0f - f) + neutral * f);
                }
            }
        }
    }
}

// 4. Clean-Room Optical Sharpness Recovery (Radial Edge-Compensated Richardson-Lucy Deconvolution)
static void applyOpticalDeconvolution(ImageBuffer& img, float globalAmt, float edgeBoost, bool previewMode) {
    if (globalAmt < 0.5f && edgeBoost < 0.5f) return;
    int w = img.width(), h = img.height();
    size_t n = img.pixelCount();

    std::vector<float> origL(n), estL(n), convL(n), ratioL(n), backL(n);
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float l = std::max(1e-5f, luminanceRec2020(img.getRGB(x, y)));
            origL[static_cast<size_t>(y) * w + x] = l;
            estL[static_cast<size_t>(y) * w + x] = l;
        }
    }

    // 3x3 symmetric Gaussian optical PSF
    auto convolvePsf = [&](const std::vector<float>& src, std::vector<float>& dst) {
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
        for (int y = 0; y < h; ++y) {
            int ym = std::max(0, y - 1), yp = std::min(h - 1, y + 1);
            for (int x = 0; x < w; ++x) {
                int xm = std::max(0, x - 1), xp = std::min(w - 1, x + 1);
                float c = src[static_cast<size_t>(y) * w + x];
                float card = src[static_cast<size_t>(ym) * w + x] + src[static_cast<size_t>(yp) * w + x]
                           + src[static_cast<size_t>(y) * w + xm] + src[static_cast<size_t>(y) * w + xp];
                float diag = src[static_cast<size_t>(ym) * w + xm] + src[static_cast<size_t>(ym) * w + xp]
                           + src[static_cast<size_t>(yp) * w + xm] + src[static_cast<size_t>(yp) * w + xp];
                dst[static_cast<size_t>(y) * w + x] = 0.44f * c + 0.10f * card + 0.04f * diag;
            }
        }
    };

    int iterations = previewMode ? 2 : 4;
    for (int it = 0; it < iterations; ++it) {
        convolvePsf(estL, convL);
        for (size_t i = 0; i < n; ++i) {
            ratioL[i] = origL[i] / std::max(1e-5f, convL[i]);
        }
        convolvePsf(ratioL, backL);
        for (size_t i = 0; i < n; ++i) {
            // Damped RL update to prevent halo ringing around high-contrast edges
            float damp = std::clamp(backL[i], 0.72f, 1.38f);
            estL[i] = std::max(1e-5f, estL[i] * damp);
        }
    }

    float cx = 0.5f * (w - 1), cy = 0.5f * (h - 1);
    float invMaxR2 = 1.0f / std::max(1.0f, cx * cx + cy * cy);
    float gFactor = globalAmt * 0.01f;
    float eFactor = edgeBoost * 0.01f;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        float dy = y - cy;
        for (int x = 0; x < w; ++x) {
            float dx = x - cx;
            float r2 = (dx * dx + dy * dy) * invMaxR2; // 0 at lens center, 1 at corners
            float mix = std::clamp(gFactor + eFactor * r2 * 0.85f, 0.0f, 1.25f);
            size_t i = static_cast<size_t>(y) * w + x;
            float newL = origL[i] + (estL[i] - origL[i]) * mix;
            float gain = std::clamp(newL / std::max(1e-5f, origL[i]), 0.5f, 2.0f);
            img.setRGB(x, y, img.getRGB(x, y) * gain);
        }
    }
}

void applyRawLabEngine(ImageBuffer& img, const RawLabParams& params, bool previewMode) {
    if (!params.enabled || img.empty()) return;

    // 1. Dead/Hot pixel cleanup
    removeImpulsePixels(img, params.deadPixelRemoval);

    // 2. Denoising (Optional ONNX neural model or clean-room Wavelet+NLM hybrid)
    bool ranNeural = false;
#ifdef PH_HAVE_ONNXRUNTIME
    if (params.denoiseMode == DenoiseMode::NeuralOnnxPlugin && !params.onnxModelPath.empty()) {
        ranNeural = applyOnnxNeuralDenoise(img, params.onnxModelPath,
                                           std::clamp(params.luminanceDenoise * 0.01f, 0.0f, 1.0f));
    }
#endif
    if (!ranNeural) {
        applyHybridWaveletDenoise(img, params, previewMode);
    }

    // 3. Lensfun optical corrections (vignetting, distortion, lateral CA) + manual overrides
    LensDatabase::instance().applyLensCorrections(img, params);

    // 4. Longitudinal Purple Fringe suppression
    if (params.correctChromaticAberration && params.caPurpleFringe > 1.0f) {
        suppressPurpleFringe(img, params.caPurpleFringe);
    }

    // 5. Optical Softness Deconvolution (center-to-corner adaptive acutance)
    if (params.opticalSharpness) {
        applyOpticalDeconvolution(img, params.opticalSharpnessGlobal, params.opticalSharpnessEdge, previewMode);
    }
}

} // namespace ph
