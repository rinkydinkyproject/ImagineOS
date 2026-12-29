#include "kuvahaus/engines.hpp"
#include "kuvahaus/color_science.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <vector>

namespace ph {

// Fast separable box blur (O(N) via running sum) used for Guided Filter, Adaptive Lighting, Dehaze, Microcontrast
static void boxBlurPlane(const std::vector<float>& in, std::vector<float>& out,
                         std::vector<float>& tmp, int w, int h, int radius) {
    radius = std::max(1, radius);
    int diam = 2 * radius + 1;
    float invDiam = 1.0f / static_cast<float>(diam);

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        const float* row = in.data() + static_cast<size_t>(y) * w;
        float* dst = tmp.data() + static_cast<size_t>(y) * w;
        float sum = 0.0f;
        for (int dx = -radius; dx <= radius; ++dx) {
            sum += row[std::clamp(dx, 0, w - 1)];
        }
        dst[0] = sum * invDiam;
        for (int x = 1; x < w; ++x) {
            int addX = std::min(x + radius, w - 1);
            int remX = std::max(x - radius - 1, 0);
            sum += row[addX] - row[remX];
            dst[x] = sum * invDiam;
        }
    }

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int x = 0; x < w; ++x) {
        float sum = 0.0f;
        for (int dy = -radius; dy <= radius; ++dy) {
            int sy = std::clamp(dy, 0, h - 1);
            sum += tmp[static_cast<size_t>(sy) * w + x];
        }
        out[x] = sum * invDiam;
        for (int y = 1; y < h; ++y) {
            int addY = std::min(y + radius, h - 1);
            int remY = std::max(y - radius - 1, 0);
            sum += tmp[static_cast<size_t>(addY) * w + x] - tmp[static_cast<size_t>(remY) * w + x];
            out[static_cast<size_t>(y) * w + x] = sum * invDiam;
        }
    }
}

// He et al. Guided Image Filter (edge-preserving O(N) smoothing — zero halos!)
static void guidedFilter(const std::vector<float>& guide, const std::vector<float>& src,
                         std::vector<float>& out, int w, int h, int radius, float eps) {
    size_t n = static_cast<size_t>(w) * h;
    std::vector<float> tmp(n), meanI(n), meanP(n), corrII(n), corrIP(n), meanII(n), meanIP(n);
    std::vector<float> a(n), b(n), meanA(n), meanB(n);

    boxBlurPlane(guide, meanI, tmp, w, h, radius);
    boxBlurPlane(src, meanP, tmp, w, h, radius);
    for (size_t i = 0; i < n; ++i) {
        corrII[i] = guide[i] * guide[i];
        corrIP[i] = guide[i] * src[i];
    }
    boxBlurPlane(corrII, meanII, tmp, w, h, radius);
    boxBlurPlane(corrIP, meanIP, tmp, w, h, radius);

    for (size_t i = 0; i < n; ++i) {
        float varI = std::max(0.0f, meanII[i] - meanI[i] * meanI[i]);
        float covIP = meanIP[i] - meanI[i] * meanP[i];
        a[i] = covIP / (varI + eps);
        b[i] = meanP[i] - a[i] * meanI[i];
    }
    boxBlurPlane(a, meanA, tmp, w, h, radius);
    boxBlurPlane(b, meanB, tmp, w, h, radius);

    out.resize(n);
    for (size_t i = 0; i < n; ++i) {
        out[i] = meanA[i] * guide[i] + meanB[i];
    }
}

// Clean-Room Atmospheric Dehaze (Dark Channel Prior + Guided Filter transmission)
static void applyAtmosphericDehaze(ImageBuffer& img, float strength, bool previewMode) {
    if (strength <= 0.5f) return;
    int w = img.width(), h = img.height();
    size_t n = img.pixelCount();
    float omega = std::clamp(strength * 0.0082f, 0.0f, 0.85f);

    std::vector<float> minChan(n), guideL(n);
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            RGBf c = img.getRGB(x, y);
            size_t i = static_cast<size_t>(y) * w + x;
            // Operate in perceptual gamma domain for natural dark-channel response
            float r = linearToSrgb(std::clamp(c.r, 0.0f, 1.0f));
            float g = linearToSrgb(std::clamp(c.g, 0.0f, 1.0f));
            float b = linearToSrgb(std::clamp(c.b, 0.0f, 1.0f));
            minChan[i] = std::min({r, g, b});
            guideL[i] = 0.2627f * r + 0.6780f * g + 0.0593f * b;
        }
    }

    // Morphological local minimum (separable 1D min filter)
    int patchRad = previewMode ? 5 : 9;
    std::vector<float> darkTmp(n), dark(n);
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float m = 1.0f;
            int x0 = std::max(0, x - patchRad), x1 = std::min(w - 1, x + patchRad);
            for (int sx = x0; sx <= x1; ++sx) m = std::min(m, minChan[static_cast<size_t>(y) * w + sx]);
            darkTmp[static_cast<size_t>(y) * w + x] = m;
        }
    }
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        int y0 = std::max(0, y - patchRad), y1 = std::min(h - 1, y + patchRad);
        for (int x = 0; x < w; ++x) {
            float m = 1.0f;
            for (int sy = y0; sy <= y1; ++sy) m = std::min(m, darkTmp[static_cast<size_t>(sy) * w + x]);
            dark[static_cast<size_t>(y) * w + x] = m;
        }
    }

    // Estimate atmospheric airlight A from brightest 0.2% dark-channel pixels
    float airR = 0.92f, airG = 0.92f, airB = 0.94f;
    float maxDark = 0.0f;
    for (size_t i = 0; i < n; i += 7) maxDark = std::max(maxDark, dark[i]);
    float thresh = maxDark * 0.90f;
    double sumR = 0.0, sumG = 0.0, sumB = 0.0;
    int cnt = 0;
    for (int y = 0; y < h; y += 2) {
        for (int x = 0; x < w; x += 2) {
            if (dark[static_cast<size_t>(y) * w + x] >= thresh) {
                RGBf c = img.getRGB(x, y);
                sumR += linearToSrgb(std::clamp(c.r, 0.0f, 1.0f));
                sumG += linearToSrgb(std::clamp(c.g, 0.0f, 1.0f));
                sumB += linearToSrgb(std::clamp(c.b, 0.0f, 1.0f));
                ++cnt;
            }
        }
    }
    if (cnt > 8) {
        airR = std::clamp(static_cast<float>(sumR / cnt), 0.45f, 0.98f);
        airG = std::clamp(static_cast<float>(sumG / cnt), 0.45f, 0.98f);
        airB = std::clamp(static_cast<float>(sumB / cnt), 0.45f, 0.98f);
    }

    std::vector<float> rawT(n), smoothT;
    float airMin = std::min({airR, airG, airB});
    for (size_t i = 0; i < n; ++i) {
        rawT[i] = std::clamp(1.0f - omega * (dark[i] / std::max(0.2f, airMin)), 0.18f, 1.0f);
    }
    guidedFilter(guideL, rawT, smoothT, w, h, previewMode ? 12 : 24, 0.002f);

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            size_t i = static_cast<size_t>(y) * w + x;
            float t = std::clamp(smoothT[i], 0.22f, 1.0f);
            RGBf c = img.getRGB(x, y);
            float r = linearToSrgb(std::clamp(c.r, 0.0f, 1.0f));
            float g = linearToSrgb(std::clamp(c.g, 0.0f, 1.0f));
            float b = linearToSrgb(std::clamp(c.b, 0.0f, 1.0f));
            float dr = std::clamp((r - airR) / t + airR, 0.0f, 1.0f);
            float dg = std::clamp((g - airG) / t + airG, 0.0f, 1.0f);
            float db = std::clamp((b - airB) / t + airB, 0.0f, 1.0f);
            // Preserve HDR energy above 1.0 smoothly
            RGBf res{srgbToLinear(dr), srgbToLinear(dg), srgbToLinear(db)};
            if (c.r > 1.0f) res.r = c.r;
            if (c.g > 1.0f) res.g = c.g;
            if (c.b > 1.0f) res.b = c.b;
            img.setRGB(x, y, res);
        }
    }
}

// Clean-Room Adaptive Lighting (Edge-Preserving Dynamic Range Optimizer) + Micro/Fine Contrast
static void applySmartToneAndMicrocontrast(ImageBuffer& img, const DevelopParams& params, bool previewMode) {
    bool needSmart = std::fabs(params.adaptiveLighting) > 0.5f;
    bool needMicro = std::fabs(params.microcontrast) > 0.5f;
    bool needFine  = std::fabs(params.fineContrast) > 0.5f;
    if (!needSmart && !needMicro && !needFine) return;

    int w = img.width(), h = img.height();
    size_t n = img.pixelCount();
    std::vector<float> logL(n);

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float l = std::max(1e-4f, luminanceRec2020(img.getRGB(x, y)));
            logL[static_cast<size_t>(y) * w + x] = std::log2(l);
        }
    }

    std::vector<float> baseSmart, baseMicro, baseFine;
    if (needSmart) {
        guidedFilter(logL, logL, baseSmart, w, h, previewMode ? 18 : 36, 0.12f);
    }
    if (needMicro) {
        guidedFilter(logL, logL, baseMicro, w, h, previewMode ? 6 : 12, 0.04f);
    }
    if (needFine) {
        guidedFilter(logL, logL, baseFine, w, h, previewMode ? 2 : 4, 0.02f);
    }

    float smartK = params.adaptiveLighting * 0.01f;
    float microK = params.microcontrast * 0.009f;
    float fineK  = params.fineContrast * 0.008f;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            size_t i = static_cast<size_t>(y) * w + x;
            float lLog = logL[i];
            float deltaEV = 0.0f;

            if (needSmart) {
                // Compress extreme dark/bright base illumination toward balanced 18% middle gray (-2.47 EV)
                float base = baseSmart[i];
                float target = -2.2f;
                float diff = target - base;
                // Stronger shadow lift, gentle highlight roll-off
                float weight = (diff > 0.0f) ? 0.42f : 0.28f;
                deltaEV += std::clamp(diff * weight * smartK, -1.5f, 2.2f);
            }
            if (needMicro) {
                float detail = lLog - baseMicro[i];
                deltaEV += std::clamp(detail * microK, -1.2f, 1.2f);
            }
            if (needFine) {
                float fine = lLog - baseFine[i];
                deltaEV += std::clamp(fine * fineK, -1.0f, 1.0f);
            }

            float gain = std::pow(2.0f, deltaEV);
            RGBf c = img.getRGB(x, y);
            img.setRGB(x, y, c * gain);
        }
    }
}

// Clean-Room Retouch (Frequency-Separated Healing / Direct Cloning Stamps)
static void applyRetouchStamps(ImageBuffer& img, const std::vector<RetouchStamp>& stamps) {
    if (stamps.empty()) return;
    int w = img.width(), h = img.height();
    int minDim = std::min(w, h);

    for (const auto& st : stamps) {
        int rad = std::max(2, static_cast<int>(st.radius * minDim));
        int dstCx = static_cast<int>(st.dstX * (w - 1));
        int dstCy = static_cast<int>(st.dstY * (h - 1));
        int srcCx = static_cast<int>(st.srcX * (w - 1));
        int srcCy = static_cast<int>(st.srcY * (h - 1));

        ImageBuffer snap = img.clone();

        // Compute boundary mean ratio for seamless healing mode (Poisson-like luminance/color adaptation)
        RGBf meanDst{0, 0, 0}, meanSrc{0, 0, 0};
        int ringCount = 0;
        if (st.healMode) {
            for (int dy = -rad; dy <= rad; ++dy) {
                for (int dx = -rad; dx <= rad; ++dx) {
                    float d = std::sqrt(static_cast<float>(dx * dx + dy * dy)) / rad;
                    if (d >= 0.72f && d <= 1.05f) {
                        int tx = std::clamp(dstCx + dx, 0, w - 1);
                        int ty = std::clamp(dstCy + dy, 0, h - 1);
                        int sx = std::clamp(srcCx + dx, 0, w - 1);
                        int sy = std::clamp(srcCy + dy, 0, h - 1);
                        meanDst += snap.getRGB(tx, ty);
                        meanSrc += snap.getRGB(sx, sy);
                        ++ringCount;
                    }
                }
            }
        }
        RGBf colorDelta{0, 0, 0};
        if (st.healMode && ringCount > 0) {
            colorDelta = (meanDst * (1.0f / ringCount)) - (meanSrc * (1.0f / ringCount));
        }

        float inner = std::max(0.05f, 1.0f - st.feather);
        for (int dy = -rad; dy <= rad; ++dy) {
            int ty = dstCy + dy;
            if (ty < 0 || ty >= h) continue;
            for (int dx = -rad; dx <= rad; ++dx) {
                int tx = dstCx + dx;
                if (tx < 0 || tx >= w) continue;
                float dist = std::sqrt(static_cast<float>(dx * dx + dy * dy)) / rad;
                if (dist >= 1.0f) continue;

                float alpha = 1.0f;
                if (dist > inner) {
                    float t = (dist - inner) / std::max(1e-4f, 1.0f - inner);
                    alpha = 0.5f * (1.0f + std::cos(t * 3.14159265f));
                }
                alpha *= std::clamp(st.opacity, 0.0f, 1.0f);

                int sx = std::clamp(srcCx + dx, 0, w - 1);
                int sy = std::clamp(srcCy + dy, 0, h - 1);
                RGBf srcPx = snap.getRGB(sx, sy);
                if (st.healMode) {
                    srcPx.r = std::max(0.0f, srcPx.r + colorDelta.r);
                    srcPx.g = std::max(0.0f, srcPx.g + colorDelta.g);
                    srcPx.b = std::max(0.0f, srcPx.b + colorDelta.b);
                }
                RGBf dstPx = snap.getRGB(tx, ty);
                img.setRGB(tx, ty, dstPx * (1.0f - alpha) + srcPx * alpha);
            }
        }
    }
}

// True separable 1D Gaussian blur for halo-free fine sharpening
static void gaussianBlurPlane(const std::vector<float>& in, std::vector<float>& out,
                              std::vector<float>& tmp, int w, int h, float sigma) {
    sigma = std::clamp(sigma, 0.3f, 4.0f);
    int rad = std::max(1, static_cast<int>(std::ceil(sigma * 2.5f)));
    std::vector<float> kern(static_cast<size_t>(2 * rad + 1));
    float kSum = 0.0f;
    for (int i = -rad; i <= rad; ++i) {
        float wt = std::exp(-(i * i) / (2.0f * sigma * sigma));
        kern[static_cast<size_t>(i + rad)] = wt;
        kSum += wt;
    }
    for (float& wt : kern) wt /= kSum;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        const float* row = in.data() + static_cast<size_t>(y) * w;
        float* dst = tmp.data() + static_cast<size_t>(y) * w;
        for (int x = 0; x < w; ++x) {
            float acc = 0.0f;
            for (int dx = -rad; dx <= rad; ++dx) {
                acc += row[std::clamp(x + dx, 0, w - 1)] * kern[static_cast<size_t>(dx + rad)];
            }
            dst[x] = acc;
        }
    }

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        float* dst = out.data() + static_cast<size_t>(y) * w;
        for (int x = 0; x < w; ++x) {
            float acc = 0.0f;
            for (int dy = -rad; dy <= rad; ++dy) {
                int sy = std::clamp(y + dy, 0, h - 1);
                acc += tmp[static_cast<size_t>(sy) * w + x] * kern[static_cast<size_t>(dy + rad)];
            }
            dst[x] = acc;
        }
    }
}

// Luminance-preserving Gaussian Unsharp Mask (perceptual domain for natural halo-free acutance)
static void applyUnsharpMask(ImageBuffer& img, float amount, float radius, float threshold) {
    if (amount <= 0.5f) return;
    int w = img.width(), h = img.height();
    size_t n = img.pixelCount();
    std::vector<float> pLum(n), blur(n), tmp(n);

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            float l = std::max(0.0f, luminanceRec2020(img.getRGB(x, y)));
            pLum[static_cast<size_t>(y) * w + x] = linearToSrgb(std::clamp(l, 0.0f, 1.0f));
        }
    }

    gaussianBlurPlane(pLum, blur, tmp, w, h, radius);

    float k = amount * 0.014f;
    float thr = threshold * 0.0025f;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            size_t i = static_cast<size_t>(y) * w + x;
            float diff = pLum[i] - blur[i];
            if (std::fabs(diff) > thr) {
                float sign = (diff >= 0.0f) ? 1.0f : -1.0f;
                float effective = sign * (std::fabs(diff) - thr);
                float newP = std::clamp(pLum[i] + effective * k, 0.0f, 1.0f);
                float oldL = srgbToLinear(pLum[i]);
                float newL = srgbToLinear(newP);
                float gain = (oldL > 1e-5f) ? std::clamp(newL / oldL, 0.65f, 1.65f) : 1.0f;
                img.setRGB(x, y, img.getRGB(x, y) * gain);
            }
        }
    }
}

void applyDevelopEngine(ImageBuffer& img, const DevelopParams& params, bool previewMode) {
    if (img.empty()) return;

    // 1. Retouch stamps first in linear scene space
    applyRetouchStamps(img, params.retouchStamps);

    // 2. White Balance & Exposure EV (linear light)
    RGBf wb = whiteBalanceMultipliers(params.temperatureK, params.tint);
    float expGain = std::pow(2.0f, params.exposureEV);
    bool needLinearGain = (std::fabs(params.exposureEV) > 0.001f ||
                           std::fabs(params.temperatureK - 5500.0f) > 5.0f ||
                           std::fabs(params.tint) > 0.2f);
    if (needLinearGain) {
        RGBf mul = wb * expGain;
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
        for (int y = 0; y < img.height(); ++y) {
            for (int x = 0; x < img.width(); ++x) {
                RGBf c = img.getRGB(x, y);
                img.setRGB(x, y, {std::max(0.0f, c.r * mul.r),
                                  std::max(0.0f, c.g * mul.g),
                                  std::max(0.0f, c.b * mul.b)});
            }
        }
    }

    // 3. Atmospheric Dehaze (Atmospheric Dehaze Dark Channel Prior)
    applyAtmosphericDehaze(img, params.atmosphericDehaze, previewMode);

    // 4. Adaptive Lighting + Microcontrast + Fine Contrast (Guided-Filter Multi-Scale)
    applySmartToneAndMicrocontrast(img, params, previewMode);

    // 5. Selective Tone (Highlights, Midtones, Shadows, Blacks, Whites), Global Contrast,
    //    Vibrancy, Saturation, 8-Band HSL Color Wheel, Tone Curves, and 3D LUT
    bool anyHsl = false;
    if (params.hslEnabled) {
        for (const auto& b : params.hslBands) {
            if (std::fabs(b.hueShift) > 0.1f || std::fabs(b.saturation) > 0.1f ||
                std::fabs(b.luminance) > 0.1f || b.uniformity > 0.5f) {
                anyHsl = true;
                break;
            }
        }
    }

    CurveLUT lutM, lutR, lutG, lutB;
    if (params.toneCurve.enabled) {
        auto toPairs = [](const std::vector<CurvePoint>& pts) {
            std::vector<std::pair<float, float>> res;
            res.reserve(pts.size());
            for (const auto& p : pts) res.push_back({p.x, p.y});
            return res;
        };
        lutM = buildToneCurveLUT(toPairs(params.toneCurve.master));
        lutR = buildToneCurveLUT(toPairs(params.toneCurve.red));
        lutG = buildToneCurveLUT(toPairs(params.toneCurve.green));
        lutB = buildToneCurveLUT(toPairs(params.toneCurve.blue));
    }

    CubeLUT3D lut3d;
    bool useLut3d = (!params.lutPath.empty() && params.lutIntensity > 0.5f && lut3d.loadFromFile(params.lutPath));

    constexpr std::array<float, 8> bandCenters = {0.0f, 30.0f, 60.0f, 120.0f, 180.0f, 225.0f, 275.0f, 320.0f};
    constexpr std::array<float, 8> bandWidths  = {30.0f, 30.0f, 45.0f, 55.0f, 45.0f, 45.0f, 45.0f, 40.0f};

    float hiK = params.highlights * 0.01f;
    float midK = params.midtones * 0.01f;
    float shK = params.shadows * 0.01f;
    float blkK = params.blacks * 0.01f;
    float whtK = params.whites * 0.01f;
    float conK = params.contrast * 0.01f;
    float vibK = params.vibrancy * 0.01f;
    float satK = params.saturation * 0.01f;

    bool needSelectiveTone = (std::fabs(hiK) > 0.001f || std::fabs(midK) > 0.001f ||
                              std::fabs(shK) > 0.001f || std::fabs(blkK) > 0.001f ||
                              std::fabs(whtK) > 0.001f || std::fabs(conK) > 0.001f);
    bool needVibranceSat = (std::fabs(vibK) > 0.002f || std::fabs(satK) > 0.002f);

    if (needSelectiveTone || needVibranceSat || anyHsl || params.toneCurve.enabled || useLut3d) {
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < img.height(); ++y) {
        for (int x = 0; x < img.width(); ++x) {
            RGBf lin = img.getRGB(x, y);
            RGBf c = lin;

            if (needSelectiveTone) {
                // Only roll off true out-of-range HDR values > 1.0; never muddy normal [0..1] whites!
                auto softShoulder = [](float v) {
                    if (v <= 1.0f) return std::max(0.0f, v);
                    return 1.0f + 0.15f * std::tanh((v - 1.0f) / 0.35f);
                };
                RGBf toneLin{softShoulder(lin.r), softShoulder(lin.g), softShoulder(lin.b)};

                // Selective Tone in perceptual domain (preserves hue cleanly via luminance ratio)
                float lum = std::max(1e-6f, luminanceRec2020(toneLin));
                float pLum = linearToSrgb(std::clamp(lum, 0.0f, 1.0f));

                // Smooth overlapping tonal weights
                float wBlk = std::pow(1.0f - pLum, 4.0f);
                float wSh  = std::exp(-std::pow((pLum - 0.22f) / 0.22f, 2.0f));
                float wMid = std::exp(-std::pow((pLum - 0.50f) / 0.26f, 2.0f));
                float wHi  = std::exp(-std::pow((pLum - 0.80f) / 0.22f, 2.0f));
                float wWht = std::pow(pLum, 4.0f);

                float newPLum = pLum
                    + blkK * 0.16f * wBlk
                    + shK  * 0.26f * wSh
                    + midK * 0.22f * wMid
                    + hiK  * 0.26f * wHi
                    + whtK * 0.18f * wWht;

                // Global S-curve contrast centered at perceptual 0.5
                if (std::fabs(conK) > 0.002f) {
                    float cv = std::clamp(newPLum, 0.0f, 1.0f);
                    float sCurve = 0.5f - 0.5f * std::cos(cv * 3.14159265f);
                    if (conK > 0.0f) {
                        newPLum = cv + (sCurve - cv) * conK * 0.85f;
                    } else {
                        newPLum = cv + (0.5f - cv) * (-conK) * 0.45f;
                    }
                }
                newPLum = std::clamp(newPLum, 0.0f, 1.0f);
                float targetLinL = srgbToLinear(newPLum);
                float ratio = targetLinL / std::max(1e-5f, lum);
                c = toneLin * ratio;
            }

            // Vibrancy (boosts muted colors while gently protecting warm skin hues) & Saturation
            if (needVibranceSat) {
                float l = luminanceRec2020(c);
                float mx = std::max({c.r, c.g, c.b});
                float mn = std::min({c.r, c.g, c.b});
                float chroma = (mx > 1e-5f) ? (mx - mn) / mx : 0.0f;
                // Gentle skin-tone warmth damper when boosting vibrancy so portraits stay natural
                float skinProtect = (c.r > c.g && c.g > c.b && vibK > 0.0f) ? 0.65f : 1.0f;
                float effSat = 1.0f + satK + vibK * (1.0f - chroma) * 0.85f * skinProtect;
                effSat = std::clamp(effSat, 0.0f, 2.5f);
                c.r = std::max(0.0f, l + (c.r - l) * effSat);
                c.g = std::max(0.0f, l + (c.g - l) * effSat);
                c.b = std::max(0.0f, l + (c.b - l) * effSat);
            }

            // Work in display-referred sRGB for HSL wheel, Tone Curve, and 3D LUT
            if (anyHsl || params.toneCurve.enabled || useLut3d) {
                RGBf sLin = linearRec2020ToSRGB(c);
                RGBf s{linearToSrgb(std::clamp(sLin.r, 0.0f, 1.0f)),
                       linearToSrgb(std::clamp(sLin.g, 0.0f, 1.0f)),
                       linearToSrgb(std::clamp(sLin.b, 0.0f, 1.0f))};

                if (anyHsl) {
                    HSLf hsl = rgbToHSL(s);
                    if (hsl.s > 0.01f) {
                        float dH = 0.0f, dS = 0.0f, dL = 0.0f;
                        for (int b = 0; b < 8; ++b) {
                            float diff = hsl.h - bandCenters[b];
                            while (diff > 180.0f) diff -= 360.0f;
                            while (diff < -180.0f) diff += 360.0f;
                            float ad = std::fabs(diff);
                            if (ad < bandWidths[b]) {
                                float w = 0.5f * (1.0f + std::cos(3.14159265f * ad / bandWidths[b]));
                                const auto& band = params.hslBands[b];
                                float unifPull = -diff * (band.uniformity * 0.008f);
                                dH += (band.hueShift + unifPull) * w;
                                dS += (band.saturation * 0.01f) * w;
                                dL += (band.luminance * 0.0035f) * w;
                            }
                        }
                        hsl.h += dH;
                        hsl.s = std::clamp(hsl.s * (1.0f + dS), 0.0f, 1.0f);
                        hsl.l = std::clamp(hsl.l + dL * hsl.s, 0.0f, 1.0f);
                        s = hslToRGB(hsl);
                    }
                }

                if (params.toneCurve.enabled) {
                    s.r = lutR.eval(lutM.eval(s.r));
                    s.g = lutG.eval(lutM.eval(s.g));
                    s.b = lutB.eval(lutM.eval(s.b));
                }

                if (useLut3d) {
                    RGBf mapped = lut3d.evaluate(s);
                    float m = std::clamp(params.lutIntensity * 0.01f, 0.0f, 1.0f);
                    s = s * (1.0f - m) + mapped * m;
                }

                c = linearSRGBToRec2020({srgbToLinear(s.r), srgbToLinear(s.g), srgbToLinear(s.b)});
            }

            img.setRGB(x, y, c);
        }
    }
    }

    // 6. Unsharp Mask
    applyUnsharpMask(img, params.sharpenAmount, params.sharpenRadius, params.sharpenThreshold);

    // 7. Optional Soft Proofing via LittleCMS2
    if (params.softProofing) {
        applySoftProofICC(img, params.softProofTarget);
    }
}

} // namespace ph
