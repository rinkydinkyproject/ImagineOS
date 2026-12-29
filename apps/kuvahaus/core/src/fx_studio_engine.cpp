#include "kuvahaus/engines.hpp"
#include "kuvahaus/color_science.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <vector>

namespace ph {

// Separable box blur helper for multi-scale structure, glow, and HDR tone mapping
static void fastBoxBlurRGB(const ImageBuffer& src, ImageBuffer& dst, int radius) {
    int w = src.width(), h = src.height();
    radius = std::max(1, radius);
    int diam = 2 * radius + 1;
    float invD = 1.0f / diam;
    ImageBuffer tmp(w, h);

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        RGBf sum{0, 0, 0};
        for (int dx = -radius; dx <= radius; ++dx) sum += src.getRGB(std::clamp(dx, 0, w - 1), y);
        tmp.setRGB(0, y, sum * invD);
        for (int x = 1; x < w; ++x) {
            sum = sum + src.getRGB(std::min(x + radius, w - 1), y) - src.getRGB(std::max(x - radius - 1, 0), y);
            tmp.setRGB(x, y, sum * invD);
        }
    }

    dst = ImageBuffer(w, h);
    dst.colorSpace = src.colorSpace;
    dst.metadata = src.metadata;
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int x = 0; x < w; ++x) {
        RGBf sum{0, 0, 0};
        for (int dy = -radius; dy <= radius; ++dy) sum += tmp.getRGB(x, std::clamp(dy, 0, h - 1));
        dst.setRGB(x, 0, sum * invD);
        for (int y = 1; y < h; ++y) {
            sum = sum + tmp.getRGB(x, std::min(y + radius, h - 1)) - tmp.getRGB(x, std::max(y - radius - 1, 0));
            dst.setRGB(x, y, sum * invD);
        }
    }
}

// ==============================================================================
// 1. NoiseLab — Automatic Flat-Patch Noise Estimation & Dual Luma/Chroma Denoise
// ==============================================================================
static void applyNoiseLab(ImageBuffer& img, const NoiseLabParams& p, bool previewMode) {
    if (!p.enabled) return;
    int w = img.width(), h = img.height();

    float autoScale = 1.0f;
    if (p.autoProfile) {
        // Estimate sensor noise floor via Median Absolute Deviation of Laplacian on flat patches
        std::vector<float> diffs;
        diffs.reserve(4096);
        int step = std::max(2, std::min(w, h) / 64);
        for (int y = step; y < h - step; y += step) {
            for (int x = step; x < w - step; x += step) {
                float c = luminanceRec2020(img.getRGB(x, y));
                float lap = std::fabs(4.0f * c - luminanceRec2020(img.getRGB(x - 1, y))
                                      - luminanceRec2020(img.getRGB(x + 1, y))
                                      - luminanceRec2020(img.getRGB(x, y - 1))
                                      - luminanceRec2020(img.getRGB(x, y + 1)));
                diffs.push_back(lap);
            }
        }
        if (!diffs.empty()) {
            std::nth_element(diffs.begin(), diffs.begin() + diffs.size() / 4, diffs.end());
            float noiseEst = diffs[diffs.size() / 4];
            autoScale = std::clamp(0.6f + noiseEst * 18.0f, 0.6f, 1.8f);
        }
    }

    float lumaAmt = std::clamp(p.contrastNoise * autoScale, 0.0f, 100.0f);
    float chromaAmt = std::clamp(p.colorNoise * autoScale, 0.0f, 100.0f);
    if (lumaAmt < 0.5f && chromaAmt < 0.5f) return;

    int rad = previewMode ? 2 : 3;
    float edgeSigma = std::max(0.8f, (105.0f - p.edgePreservation) * 0.14f);
    float invSigL2 = 1.0f / (2.0f * edgeSigma * edgeSigma);
    float invSigC2 = 1.0f / (2.0f * (chromaAmt * 0.35f + 4.0f) * (chromaAmt * 0.35f + 4.0f));
    float lMix = lumaAmt * 0.0085f;
    float cMix = chromaAmt * 0.0095f;

    std::vector<Labf> labBuf(img.pixelCount());
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y)
        for (int x = 0; x < w; ++x)
            labBuf[static_cast<size_t>(y) * w + x] = linearRec2020ToLab(img.getRGB(x, y));

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            Labf c = labBuf[static_cast<size_t>(y) * w + x];
            float sumL = 0, wL = 0, sumA = 0, sumB = 0, wC = 0;
            for (int dy = -rad; dy <= rad; ++dy) {
                int ny = std::clamp(y + dy, 0, h - 1);
                for (int dx = -rad; dx <= rad; ++dx) {
                    int nx = std::clamp(x + dx, 0, w - 1);
                    Labf nb = labBuf[static_cast<size_t>(ny) * w + nx];
                    float dl = nb.L - c.L;
                    float da = nb.a - c.a, db = nb.b - c.b;
                    float wtL = std::exp(-(dl * dl) * invSigL2);
                    float wtC = std::exp(-(dl * dl * 0.15f + da * da + db * db) * invSigC2);
                    sumL += nb.L * wtL; wL += wtL;
                    sumA += nb.a * wtC; sumB += nb.b * wtC; wC += wtC;
                }
            }
            Labf out{
                c.L * (1.0f - lMix) + (sumL / std::max(1e-5f, wL)) * lMix,
                c.a * (1.0f - cMix) + (sumA / std::max(1e-5f, wC)) * cMix,
                c.b * (1.0f - cMix) + (sumB / std::max(1e-5f, wC)) * cMix
            };
            img.setRGB(x, y, labToLinearRec2020(out));
        }
    }
}

// ==============================================================================
// 2. HDRLab — Multi-Scale Bilateral / Local-Contrast HDR Tone Mapping
// ==============================================================================
static void applyHdrLab(ImageBuffer& img, const HdrLabParams& p, bool previewMode) {
    if (!p.enabled) return;
    int w = img.width(), h = img.height();

    ImageBuffer baseBroad, baseDetail;
    fastBoxBlurRGB(img, baseBroad, previewMode ? 14 : 28);
    fastBoxBlurRGB(img, baseDetail, previewMode ? 3 : 6);

    float comp = std::clamp(p.toneCompression * 0.01f, 0.0f, 1.0f);
    float method = std::clamp(p.methodStrength * 0.01f, 0.0f, 1.0f);
    float expMul = std::pow(2.0f, p.exposure);
    float structK = p.structure * 0.012f;
    float depthK = p.depth * 0.008f;
    float glowK = p.dramaticGlow * 0.006f;
    float satMul = 1.0f + p.saturation * 0.01f;
    float shK = p.shadows * 0.01f;
    float hiK = p.highlights * 0.01f;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        for (int x = 0; x < w; ++x) {
            RGBf c = img.getRGB(x, y) * expMul;
            RGBf bBroad = baseBroad.getRGB(x, y) * expMul;
            RGBf bDet = baseDetail.getRGB(x, y) * expMul;

            float lum = std::max(1e-5f, luminanceRec2020(c));
            float baseL = std::max(1e-5f, luminanceRec2020(bBroad));
            float detL = std::max(1e-5f, luminanceRec2020(bDet));

            // Durand/Reinhard hybrid tone compression on base illumination layer
            float logBase = std::log2(baseL);
            float logDetail = std::log2(lum) - logBase;
            float logFine = std::log2(lum) - std::log2(detL);

            // Compress wide dynamic range toward balanced midtone (-1.8 EV)
            float compressedBase = logBase * (1.0f - comp * 0.55f) + (-1.8f) * (comp * 0.55f);
            float outLog = compressedBase + logDetail * (1.0f + method * 0.45f) + logFine * structK;

            float newL = std::pow(2.0f, outLog);
            // Reinhard display shoulder
            newL = newL / (1.0f + newL * (0.35f + comp * 0.45f));

            // Shadow / Highlight / Depth finishing
            float pl = linearToSrgb(std::clamp(newL, 0.0f, 1.0f));
            pl += shK * 0.22f * std::pow(1.0f - pl, 2.2f) + hiK * 0.22f * std::pow(pl, 2.2f);
            if (depthK > 0.002f) {
                float s = 0.5f - 0.5f * std::cos(std::clamp(pl, 0.0f, 1.0f) * 3.14159265f);
                pl = pl + (s - pl) * depthK;
            }
            float finalL = srgbToLinear(std::clamp(pl, 0.0f, 1.0f));

            RGBf out = c * (finalL / lum);
            if (glowK > 0.002f) {
                out = out + bBroad * glowK;
            }
            if (std::fabs(satMul - 1.0f) > 0.005f) {
                float l = luminanceRec2020(out);
                out = {std::max(0.0f, l + (out.r - l) * satMul),
                       std::max(0.0f, l + (out.g - l) * satMul),
                       std::max(0.0f, l + (out.b - l) * satMul)};
            }
            img.setRGB(x, y, out);
        }
    }
}

// ==============================================================================
// 3. FilterRack Stack — 16 Modular Creative Photographic Filters
// ==============================================================================
static void applySingleFilterRack(ImageBuffer& img, const FilterRackNode& node, bool previewMode) {
    if (!node.enabled || node.opacity < 0.5f) return;
    int w = img.width(), h = img.height();
    float op = std::clamp(node.opacity * 0.01f, 0.0f, 1.0f);
    float p1 = node.param1 * 0.01f;
    float p2 = node.param2 * 0.01f;
    float p3 = node.param3 * 0.01f;

    ImageBuffer blurMed, blurWide;
    if (node.type == FilterRackType::BandContrast ||
        node.type == FilterRackType::MicroDetailBoost ||
        node.type == FilterRackType::SoftDiffusionGlow ||
        node.type == FilterRackType::Sunlight ||
        node.type == FilterRackType::TwilightBlue) {
        fastBoxBlurRGB(img, blurMed, previewMode ? 5 : 10);
    }
    if (node.type == FilterRackType::MicroDetailBoost ||
        node.type == FilterRackType::SoftDiffusionGlow ||
        node.type == FilterRackType::Sunlight) {
        fastBoxBlurRGB(img, blurWide, previewMode ? 12 : 24);
    }

    // For Dynamic Contrast: estimate mean chromatic cast to remove color casts cleanly
    RGBf meanCol{0.5f, 0.5f, 0.5f};
    if (node.type == FilterRackType::DynamicContrast) {
        double sr = 0, sg = 0, sb = 0;
        int cnt = 0;
        for (int y = 0; y < h; y += 4)
            for (int x = 0; x < w; x += 4) {
                RGBf c = img.getRGB(x, y);
                sr += c.r; sg += c.g; sb += c.b; ++cnt;
            }
        if (cnt > 0) meanCol = {static_cast<float>(sr / cnt), static_cast<float>(sg / cnt), static_cast<float>(sb / cnt)};
    }
    float grayMean = (meanCol.r + meanCol.g + meanCol.b) / 3.0f;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        float ny = static_cast<float>(y) / std::max(1, h - 1);
        for (int x = 0; x < w; ++x) {
            float nx = static_cast<float>(x) / std::max(1, w - 1);
            RGBf orig = img.getRGB(x, y);
            RGBf res = orig;

            switch (node.type) {
                case FilterRackType::DynamicContrast: {
                    // p1 = Correct Color Cast, p2 = Correct Contrast, p3 = Dynamic Contrast
                    if (p1 > 0.01f && grayMean > 1e-4f) {
                        RGBf neutral{orig.r * (grayMean / std::max(1e-4f, meanCol.r)),
                                     orig.g * (grayMean / std::max(1e-4f, meanCol.g)),
                                     orig.b * (grayMean / std::max(1e-4f, meanCol.b))};
                        res = orig * (1.0f - p1 * 0.65f) + neutral * (p1 * 0.65f);
                    }
                    float l = std::max(1e-5f, luminanceRec2020(res));
                    float pl = linearToSrgb(std::clamp(l, 0.0f, 1.0f));
                    float sc = 0.5f - 0.5f * std::cos(pl * 3.14159265f);
                    pl = std::clamp(pl + (sc - pl) * (p2 * 0.55f + p3 * 0.45f), 0.0f, 1.0f);
                    res = res * (srgbToLinear(pl) / l);
                    break;
                }
                case FilterRackType::BandContrast: {
                    // p1 = Highlights, p2 = Midtones, p3 = Shadows local contrast
                    RGBf det = orig - blurMed.getRGB(x, y);
                    float pl = linearToSrgb(std::clamp(luminanceRec2020(orig), 0.0f, 1.0f));
                    float gain = p1 * pl * pl + p2 * (1.0f - std::fabs(2.0f * pl - 1.0f)) + p3 * (1.0f - pl) * (1.0f - pl);
                    res = {std::max(0.0f, orig.r + det.r * gain * 1.4f),
                           std::max(0.0f, orig.g + det.g * gain * 1.4f),
                           std::max(0.0f, orig.b + det.b * gain * 1.4f)};
                    break;
                }
                case FilterRackType::MicroDetailBoost: {
                    RGBf det = orig - blurWide.getRGB(x, y);
                    float l = std::max(1e-5f, luminanceRec2020(orig));
                    res = {std::max(0.0f, orig.r + det.r * p1 * 1.8f),
                           std::max(0.0f, orig.g + det.g * p1 * 1.8f),
                           std::max(0.0f, orig.b + det.b * p1 * 1.8f)};
                    float nl = luminanceRec2020(res);
                    res = {std::max(0.0f, nl + (res.r - nl) * (1.0f + p2 * 0.5f)),
                           std::max(0.0f, nl + (res.g - nl) * (1.0f + p2 * 0.5f)),
                           std::max(0.0f, nl + (res.b - nl) * (1.0f + p2 * 0.5f))};
                    (void)l;
                    break;
                }
                case FilterRackType::SoftDiffusionGlow: {
                    // Dreamy Orton-style warm soft diffusion glow
                    RGBf glow = blurWide.getRGB(x, y);
                    RGBf warm{glow.r * (1.0f + p2 * 0.25f), glow.g * (1.0f + p2 * 0.08f), glow.b * (1.0f - p2 * 0.15f)};
                    // Screen-like additive diffusion
                    res = orig * (1.0f - p1 * 0.45f) + warm * (p1 * 0.65f);
                    break;
                }
                case FilterRackType::Polarization: {
                    // Deepens blue skies & removes pale atmospheric glare on saturated colors
                    RGBf s = linearRec2020ToSRGB(orig);
                    HSLf hsl = rgbToHSL({linearToSrgb(std::clamp(s.r, 0.0f, 1.0f)),
                                         linearToSrgb(std::clamp(s.g, 0.0f, 1.0f)),
                                         linearToSrgb(std::clamp(s.b, 0.0f, 1.0f))});
                    float blueMask = std::exp(-std::pow((hsl.h - 215.0f) / 48.0f, 2.0f));
                    hsl.l = std::clamp(hsl.l * (1.0f - p1 * 0.35f * blueMask), 0.0f, 1.0f);
                    hsl.s = std::clamp(hsl.s * (1.0f + p1 * (0.45f * blueMask + 0.18f)), 0.0f, 1.0f);
                    RGBf outS = hslToRGB(hsl);
                    res = linearSRGBToRec2020({srgbToLinear(outS.r), srgbToLinear(outS.g), srgbToLinear(outS.b)});
                    break;
                }
                case FilterRackType::Warming1BFilter: {
                    // Classic 1B warm optical warming filter
                    res = {orig.r * (1.0f + p1 * 0.22f), orig.g * (1.0f + p1 * 0.04f), orig.b * (1.0f - p1 * 0.18f)};
                    break;
                }
                case FilterRackType::GraduatedND: {
                    // Upper frame neutral density darkening (p1 = stops, p2 = vertical blend center)
                    float center = std::clamp(0.25f + p2 * 0.5f, 0.1f, 0.9f);
                    float t = std::clamp((center - ny + 0.2f) / 0.4f, 0.0f, 1.0f);
                    float gain = std::pow(2.0f, -p1 * 2.2f * t);
                    res = orig * gain;
                    break;
                }
                case FilterRackType::BiColorFilter: {
                    // Top warm amber / Bottom cool teal gradient
                    float t = std::clamp(ny, 0.0f, 1.0f);
                    RGBf topCol{1.0f + p1 * 0.35f, 1.0f + p1 * 0.08f, 1.0f - p1 * 0.25f};
                    RGBf botCol{1.0f - p2 * 0.25f, 1.0f + p2 * 0.05f, 1.0f + p2 * 0.35f};
                    RGBf mul = topCol * (1.0f - t) + botCol * t;
                    res = orig * mul;
                    break;
                }
                case FilterRackType::BleachBypass: {
                    float l = luminanceRec2020(orig);
                    RGBf gray{l, l, l};
                    RGBf desat = orig * (1.0f - p1 * 0.72f) + gray * (p1 * 0.72f);
                    float pl = linearToSrgb(std::clamp(l, 0.0f, 1.0f));
                    float sc = 0.5f - 0.5f * std::cos(pl * 3.14159265f);
                    float gain = srgbToLinear(std::clamp(pl + (sc - pl) * p1 * 0.85f, 0.0f, 1.0f)) / std::max(1e-5f, l);
                    res = desat * gain;
                    break;
                }
                case FilterRackType::CrossProcessing: {
                    RGBf sLin = linearRec2020ToSRGB(orig);
                    float r = linearToSrgb(std::clamp(sLin.r, 0.0f, 1.0f));
                    float g = linearToSrgb(std::clamp(sLin.g, 0.0f, 1.0f));
                    float b = linearToSrgb(std::clamp(sLin.b, 0.0f, 1.0f));
                    // Steep S-curve on R & G, inverted muted curve with lifted blue shadows
                    r = std::clamp(r + p1 * 0.14f * std::sin(r * 3.14159f) + p1 * 0.06f * (r - 0.5f), 0.0f, 1.0f);
                    g = std::clamp(g + p1 * 0.18f * (g - 0.42f), 0.0f, 1.0f);
                    b = std::clamp(0.10f * p1 + b * (1.0f - 0.22f * p1), 0.0f, 1.0f);
                    res = linearSRGBToRec2020({srgbToLinear(r), srgbToLinear(g), srgbToLinear(b)});
                    break;
                }
                case FilterRackType::Sunlight: {
                    RGBf glow = blurWide.getRGB(x, y);
                    float l = luminanceRec2020(glow);
                    RGBf sun{glow.r * 1.32f, glow.g * 1.12f, glow.b * 0.78f};
                    res = orig * (1.0f + p1 * 0.18f) + sun * (p1 * 0.45f * std::clamp(l * 1.5f, 0.0f, 1.0f));
                    break;
                }
                case FilterRackType::FoliageBoost: {
                    RGBf sLin = linearRec2020ToSRGB(orig);
                    HSLf hsl = rgbToHSL({linearToSrgb(std::clamp(sLin.r, 0.0f, 1.0f)),
                                         linearToSrgb(std::clamp(sLin.g, 0.0f, 1.0f)),
                                         linearToSrgb(std::clamp(sLin.b, 0.0f, 1.0f))});
                    float greenMask = std::exp(-std::pow((hsl.h - 110.0f) / 42.0f, 2.0f));
                    hsl.h += (p2 - 0.5f) * 28.0f * greenMask; // Lush emerald vs golden autumn shift
                    hsl.s = std::clamp(hsl.s * (1.0f + p1 * 0.65f * greenMask), 0.0f, 1.0f);
                    RGBf outS = hslToRGB(hsl);
                    res = linearSRGBToRec2020({srgbToLinear(outS.r), srgbToLinear(outS.g), srgbToLinear(outS.b)});
                    break;
                }
                case FilterRackType::RadianceWarmth: {
                    float l = luminanceRec2020(orig);
                    float sat = 1.0f + p1 * 0.55f;
                    res = {std::max(0.0f, l + (orig.r - l) * sat) * (1.0f + p2 * 0.22f),
                           std::max(0.0f, l + (orig.g - l) * sat) * (1.0f + p2 * 0.05f),
                           std::max(0.0f, l + (orig.b - l) * sat) * (1.0f - p2 * 0.18f)};
                    break;
                }
                case FilterRackType::CenterSpotlight: {
                    float dx = (nx - 0.5f) * 2.0f, dy = (ny - 0.5f) * 2.0f;
                    float r = std::clamp(std::sqrt(dx * dx + dy * dy), 0.0f, 1.4f) / 1.4f;
                    float centerGain = 1.0f + p1 * 0.45f * (1.0f - r * r);
                    float borderGain = 1.0f - p2 * 0.62f * (r * r);
                    res = orig * (centerGain * std::max(0.15f, borderGain));
                    break;
                }
                case FilterRackType::TwilightBlue: {
                    RGBf blur = blurMed.getRGB(x, y);
                    RGBf mix = orig * (1.0f - p1 * 0.35f) + blur * (p1 * 0.35f);
                    res = {mix.r * (0.45f + (1.0f - p1) * 0.55f),
                           mix.g * (0.55f + (1.0f - p1) * 0.45f),
                           mix.b * (0.85f + (1.0f - p1) * 0.15f)};
                    break;
                }
                case FilterRackType::FilmNoir: {
                    float l = luminanceRec2020(orig);
                    float pl = linearToSrgb(std::clamp(l, 0.0f, 1.0f));
                    float sc = 0.5f - 0.5f * std::cos(pl * 3.14159265f);
                    float noir = srgbToLinear(std::clamp(pl * 0.3f + sc * 0.7f, 0.0f, 1.0f));
                    float dx = (nx - 0.5f) * 2.0f, dy = (ny - 0.5f) * 2.0f;
                    float vig = std::max(0.15f, 1.0f - (dx * dx + dy * dy) * 0.42f * p1);
                    res = {noir * vig, noir * vig, noir * vig};
                    break;
                }
            }

            img.setRGB(x, y, orig * (1.0f - op) + res * op);
        }
    }
}

// ==============================================================================
// 4. PointGrade — Multi-Point Direct CIELAB Selective Color & Light Grading
// ==============================================================================
static void applyPointGrade(ImageBuffer& img, const std::vector<PointGradeNode>& points, bool previewMode) {
    if (points.empty()) return;
    int w = img.width(), h = img.height();
    float aspect = static_cast<float>(w) / std::max(1, h);

    ImageBuffer blurred;
    bool needStruct = false;
    for (const auto& pt : points) if (std::fabs(pt.structure) > 0.5f) needStruct = true;
    if (needStruct) fastBoxBlurRGB(img, blurred, previewMode ? 4 : 8);

    for (const auto& pt : points) {
        int cx = std::clamp(static_cast<int>(pt.x * (w - 1)), 0, w - 1);
        int cy = std::clamp(static_cast<int>(pt.y * (h - 1)), 0, h - 1);
        Labf ref = linearRec2020ToLab(img.getRGB(cx, cy));
        float rLim = std::max(0.02f, pt.radius);

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
        for (int y = 0; y < h; ++y) {
            float ny = static_cast<float>(y) / std::max(1, h - 1);
            for (int x = 0; x < w; ++x) {
                float nx = static_cast<float>(x) / std::max(1, w - 1);
                float dx = (nx - pt.x) * aspect, dy = ny - pt.y;
                float d = std::sqrt(dx * dx + dy * dy) / rLim;
                if (d >= 1.0f) continue;

                RGBf orig = img.getRGB(x, y);
                Labf cur = linearRec2020ToLab(orig);
                float geo = 0.5f * (1.0f + std::cos(d * 3.14159265f));
                float dL = (cur.L - ref.L) / 36.0f;
                float dC = std::sqrt((cur.a - ref.a) * (cur.a - ref.a) + (cur.b - ref.b) * (cur.b - ref.b)) / 38.0f;
                float m = geo * std::exp(-0.5f * (dL * dL + dC * dC));
                if (m < 0.002f) continue;

                RGBf c = orig * std::pow(2.0f, pt.brightness * 0.02f);
                // Warmth & R/G/B shifts
                c.r *= (1.0f + pt.warmth * 0.003f + pt.red * 0.004f);
                c.g *= (1.0f + pt.green * 0.004f);
                c.b *= (1.0f - pt.warmth * 0.003f + pt.blue * 0.004f);

                // Shadows & Contrast
                float l = std::max(1e-5f, luminanceRec2020(c));
                float pl = linearToSrgb(std::clamp(l, 0.0f, 1.0f));
                pl += (pt.shadows * 0.0025f) * std::pow(1.0f - pl, 2.0f);
                if (std::fabs(pt.contrast) > 0.5f) {
                    float s = 0.5f - 0.5f * std::cos(std::clamp(pl, 0.0f, 1.0f) * 3.14159265f);
                    pl += (s - pl) * (pt.contrast * 0.008f);
                }
                c = c * (srgbToLinear(std::clamp(pl, 0.0f, 1.0f)) / l);

                // Structure
                if (!blurred.empty() && std::fabs(pt.structure) > 0.5f) {
                    RGBf det = orig - blurred.getRGB(x, y);
                    float sk = pt.structure * 0.012f;
                    c = {std::max(0.0f, c.r + det.r * sk),
                         std::max(0.0f, c.g + det.g * sk),
                         std::max(0.0f, c.b + det.b * sk)};
                }

                // Saturation
                if (std::fabs(pt.saturation) > 0.5f) {
                    float lc = luminanceRec2020(c);
                    float sf = std::clamp(1.0f + pt.saturation * 0.01f, 0.0f, 2.5f);
                    c = {std::max(0.0f, lc + (c.r - lc) * sf),
                         std::max(0.0f, lc + (c.g - lc) * sf),
                         std::max(0.0f, lc + (c.b - lc) * sf)};
                }
                img.setRGB(x, y, orig * (1.0f - m) + c * m);
            }
        }
    }
}

// ==============================================================================
// 5. MonoLab — Dedicated Zone-System Monochrome Darkroom Engine
// ==============================================================================
static void applyMonoLab(ImageBuffer& img, const MonoLabParams& p, bool previewMode) {
    if (!p.enabled) return;
    int w = img.width(), h = img.height();

    ImageBuffer blurCoarse, blurFine;
    if (std::fabs(p.structure) > 0.5f || std::fabs(p.dynamicBrightness) > 0.5f) {
        fastBoxBlurRGB(img, blurCoarse, previewMode ? 8 : 16);
    }
    if (std::fabs(p.fineStructure) > 0.5f) {
        fastBoxBlurRGB(img, blurFine, previewMode ? 2 : 4);
    }

    RGBf fw{0.299f, 0.587f, 0.114f};
    switch (p.filter) {
        case ColorFilterId::Yellow:      fw = {0.42f, 0.52f, 0.06f}; break;
        case ColorFilterId::Orange:      fw = {0.64f, 0.34f, 0.02f}; break;
        case ColorFilterId::Red:         fw = {0.82f, 0.17f, 0.01f}; break;
        case ColorFilterId::DeepRed:     fw = {0.95f, 0.05f, 0.00f}; break;
        case ColorFilterId::YellowGreen: fw = {0.28f, 0.66f, 0.06f}; break;
        case ColorFilterId::Green:       fw = {0.14f, 0.78f, 0.08f}; break;
        case ColorFilterId::Blue:        fw = {0.06f, 0.24f, 0.70f}; break;
        case ColorFilterId::InfraredSim: fw = {0.72f, 0.88f, -0.60f}; break;
        default: break;
    }
    float fMix = (p.filter == ColorFilterId::None) ? 0.0f : std::clamp(p.filterStrength * 0.01f, 0.0f, 1.0f);
    RGBf bwW = RGBf{0.299f, 0.587f, 0.114f} * (1.0f - fMix) + fw * fMix;

    auto toMono = [&](const RGBf& lin) {
        RGBf sLin = linearRec2020ToSRGB(lin);
        float r = linearToSrgb(std::clamp(sLin.r, 0.0f, 1.0f));
        float g = linearToSrgb(std::clamp(sLin.g, 0.0f, 1.0f));
        float b = linearToSrgb(std::clamp(sLin.b, 0.0f, 1.0f));
        return std::clamp(r * bwW.r + g * bwW.g + b * bwW.b, 0.0f, 1.0f);
    };

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        float ny = static_cast<float>(y) / std::max(1, h - 1);
        for (int x = 0; x < w; ++x) {
            float nx = static_cast<float>(x) / std::max(1, w - 1);
            float g = toMono(img.getRGB(x, y));

            // Dynamic Brightness (protects deep blacks and Zone IX highlights)
            g += (p.brightness * 0.003f) + (p.dynamicBrightness * 0.0035f) * (4.0f * g * (1.0f - g));

            // Structure & Fine Structure
            if (!blurCoarse.empty() && std::fabs(p.structure) > 0.5f) {
                float bg = toMono(blurCoarse.getRGB(x, y));
                g += (g - bg) * (p.structure * 0.011f);
            }
            if (!blurFine.empty() && std::fabs(p.fineStructure) > 0.5f) {
                float fg = toMono(blurFine.getRGB(x, y));
                g += (g - fg) * (p.fineStructure * 0.013f);
            }

            // Amplify Whites / Amplify Blacks
            g = std::clamp(g, 0.0f, 1.0f);
            g += (p.amplifyWhites * 0.0022f) * g * g;
            g -= (p.amplifyBlacks * 0.0022f) * (1.0f - g) * (1.0f - g);

            // Contrast & Soft Contrast
            g = std::clamp(g, 0.0f, 1.0f);
            float sCurve = 0.5f - 0.5f * std::cos(g * 3.14159265f);
            g = std::clamp(g + (sCurve - g) * (p.contrast * 0.008f + p.softContrast * 0.0045f), 0.0f, 1.0f);

            // Burn Edges (darkroom edge burning)
            if (p.burnEdges > 0.5f) {
                float edge = std::min({nx, 1.0f - nx, ny, 1.0f - ny});
                float burn = std::clamp(1.0f - edge / 0.28f, 0.0f, 1.0f);
                g *= (1.0f - burn * burn * p.burnEdges * 0.0075f);
            }

            RGBf outS{g, g, g};
            // Optional darkroom toning
            if (p.toning != ChemicalToneId::None && p.toningStrength > 0.5f) {
                AnalogParams tmpA;
                tmpA.chemicalTone = p.toning;
                tmpA.toneIntensity = p.toningStrength;
                // Re-use subtle toning tint
                RGBf tint{1.0f, 1.0f, 1.0f};
                if (p.toning == ChemicalToneId::SepiaWarm) tint = {1.12f, 0.96f, 0.76f};
                else if (p.toning == ChemicalToneId::SeleniumCool) tint = {0.98f, 0.94f, 1.06f};
                else if (p.toning == ChemicalToneId::CyanotypeBlue) tint = {0.72f, 0.92f, 1.20f};
                else if (p.toning == ChemicalToneId::CopperRed) tint = {1.18f, 0.88f, 0.82f};
                else if (p.toning == ChemicalToneId::PlatinumPalladium) tint = {1.04f, 1.00f, 0.94f};
                float tm = p.toningStrength * 0.01f;
                outS = {std::clamp(g * (1.0f - tm + tint.r * tm), 0.0f, 1.0f),
                        std::clamp(g * (1.0f - tm + tint.g * tm), 0.0f, 1.0f),
                        std::clamp(g * (1.0f - tm + tint.b * tm), 0.0f, 1.0f)};
            }

            img.setRGB(x, y, linearSRGBToRec2020({srgbToLinear(outS.r), srgbToLinear(outS.g), srgbToLinear(outS.b)}));
        }
    }
}

// ==============================================================================
// 6. RetroLab — Vintage Camera Lab (Toy/WetPlate/Bokeh/Motion/Dirt/Scratches)
// ==============================================================================
static void applyRetroLab(ImageBuffer& img, const RetroLabParams& p, bool previewMode) {
    if (!p.enabled) return;
    int w = img.width(), h = img.height();
    ImageBuffer src = img.clone();

    float ang = p.motionBlurAngle * 0.0174532925f;
    float mdx = std::cos(ang), mdy = std::sin(ang);
    int motionSteps = (p.motionBlurAmount > 1.0f) ? std::max(3, static_cast<int>(p.motionBlurAmount * (previewMode ? 0.12f : 0.22f))) : 0;
    float caShift = p.chromaticEdgeShift * 0.08f;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        float ny = static_cast<float>(y) / std::max(1, h - 1);
        for (int x = 0; x < w; ++x) {
            float nx = static_cast<float>(x) / std::max(1, w - 1);
            float dx = (nx - 0.5f) * 2.0f, dy = (ny - 0.5f) * 2.0f;
            float r = std::sqrt(dx * dx + dy * dy);

            RGBf c = src.getRGB(x, y);

            // Vintage lens chromatic edge shift
            if (caShift > 0.05f) {
                float sx = dx * r * caShift;
                float sy = dy * r * caShift;
                c.r = src.sampleBilinear(x + sx, y + sy).r;
                c.b = src.sampleBilinear(x - sx, y - sy).b;
            }

            // Directional Motion Blur
            if (motionSteps > 0) {
                RGBf acc{0, 0, 0};
                for (int s = -motionSteps; s <= motionSteps; ++s) {
                    acc += src.sampleBilinear(x + mdx * s * 0.6f, y + mdy * s * 0.6f);
                }
                c = acc * (1.0f / (2 * motionSteps + 1));
            }

            // Radial Lens Bokeh Blur (vintage Petzval / Toy lens swirl falloff)
            if (p.lensBokehBlur > 1.0f && r > 0.35f) {
                float br = (r - 0.35f) * p.lensBokehBlur * (previewMode ? 0.06f : 0.11f);
                RGBf acc = c;
                constexpr int taps = 6;
                for (int k = 0; k < taps; ++k) {
                    float a = k * 1.04719755f;
                    acc += src.sampleBilinear(x + std::cos(a) * br, y + std::sin(a) * br);
                }
                c = acc * (1.0f / (taps + 1));
            }

            // Camera style tinting & wet-plate / toy look
            if (p.cameraStyle == 2) { // Wet Plate Collodion
                float l = 0.08f * c.r + 0.32f * c.g + 0.60f * c.b;
                c = {l * 1.08f, l * 0.98f, l * 0.84f};
            } else if (p.cameraStyle == 1) { // Toy Camera cross-shift
                c = {c.r * 1.06f, c.g * 0.98f, c.b * 1.12f};
            }

            // Vintage Matte Fade
            if (p.vintageFade > 0.5f) {
                float f = p.vintageFade * 0.0008f;
                c = {c.r * (1.0f - f * 1.2f) + f, c.g * (1.0f - f * 1.2f) + f * 0.95f, c.b * (1.0f - f * 1.2f) + f * 0.88f};
            }

            // Procedural Film Scratches & Emulsion Dust
            if (p.dirtAndScratches > 1.0f) {
                float amt = p.dirtAndScratches * 0.01f;
                // Fine vertical projector/negative scratches at deterministic X positions
                float scratchLine = std::sin(nx * 173.0f) * std::sin(nx * 419.0f) * std::cos(nx * 89.0f);
                if (scratchLine > 0.992f - amt * 0.008f) {
                    c = c * (1.0f - amt * 0.5f) + RGBf{0.85f, 0.82f, 0.78f} * (amt * 0.5f);
                }
                uint32_t hpx = static_cast<uint32_t>((x / 2) * 73856093u ^ (y / 2) * 19349663u);
                if ((hpx & 0x3FFFu) < static_cast<uint32_t>(amt * 14.0f)) {
                    c = c * 0.35f; // tiny dark dust speck
                }
            }

            // Light leak & Vignette
            if (p.lightLeak > 0.5f) {
                float lk = std::exp(-std::pow(nx / 0.24f, 2.0f)) * (p.lightLeak * 0.008f);
                c = {c.r + lk * 0.9f, c.g + lk * 0.35f, c.b + lk * 0.08f};
            }
            if (p.vignette > 0.5f) {
                float vig = std::max(0.08f, 1.0f - r * r * (p.vignette * 0.0055f));
                c = c * vig;
            }
            img.setRGB(x, y, c);
        }
    }
}

// ==============================================================================
// 7. FocusLab — RAW Pre-Sharpener & Target-Aware Output Sharpener
// ==============================================================================
static void applyFocusLab(ImageBuffer& img, const FocusLabParams& p, bool previewMode) {
    if (!p.rawPreSharpenEnabled && !p.outputSharpenEnabled) return;

    auto sharpenPass = [&](float strength, float structure, int radius) {
        if (strength < 0.5f && std::fabs(structure) < 0.5f) return;
        ImageBuffer fineBlur, midBlur;
        fastBoxBlurRGB(img, fineBlur, std::max(1, radius));
        if (std::fabs(structure) > 0.5f) fastBoxBlurRGB(img, midBlur, std::max(2, radius * 3));

        float k = strength * 0.022f;
        float sk = structure * 0.010f;
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
        for (int y = 0; y < img.height(); ++y) {
            for (int x = 0; x < img.width(); ++x) {
                RGBf orig = img.getRGB(x, y);
                float l = luminanceRec2020(orig);
                float bl = luminanceRec2020(fineBlur.getRGB(x, y));
                float dl = l - bl;
                // Adaptive sharpening reduces noise amplification in smooth areas
                float edgeWeight = std::clamp(std::fabs(dl) * 28.0f, 0.15f, 1.0f);
                float newL = l + dl * k * edgeWeight;
                if (!midBlur.empty()) {
                    float ml = luminanceRec2020(midBlur.getRGB(x, y));
                    newL += (l - ml) * sk;
                }
                float gain = (l > 1e-5f) ? std::clamp(newL / l, 0.45f, 2.2f) : 1.0f;
                img.setRGB(x, y, orig * gain);
            }
        }
    };

    if (p.rawPreSharpenEnabled) {
        sharpenPass(p.adaptiveSharpening, p.microStructure, 1);
    }
    if (p.outputSharpenEnabled) {
        int rad = 1;
        float targetMul = 1.0f;
        switch (p.target) {
            case OutputSharpenTarget::Display:        rad = 1; targetMul = 0.90f; break;
            case OutputSharpenTarget::InkjetPrint:    rad = previewMode ? 1 : 2; targetMul = 1.25f; break;
            case OutputSharpenTarget::ContinuousTone: rad = 1; targetMul = 1.05f; break;
            case OutputSharpenTarget::Halftone:       rad = previewMode ? 2 : 3; targetMul = 1.35f; break;
            case OutputSharpenTarget::Hybrid:         rad = previewMode ? 1 : 2; targetMul = 1.15f; break;
        }
        sharpenPass(p.outputStrength * targetMul + p.focus * 0.35f, p.structure + p.localContrast * 0.4f, rad);
    }
}

void applyFxStudioEngine(ImageBuffer& img, const FxStudioParams& params, bool previewMode) {
    if (!params.enabled || img.empty()) return;

    // 1. NoiseLab targeted noise cleanup first
    applyNoiseLab(img, params.noiseLab, previewMode);

    // 2. HDRLab tone mapping
    applyHdrLab(img, params.hdrLab, previewMode);

    // 3. FilterRack stackable recipe nodes
    for (const auto& node : params.filterRack) {
        applySingleFilterRack(img, node, previewMode);
    }

    // 4. PointGrade selective multi-point grading
    applyPointGrade(img, params.pointGrades, previewMode);

    // 5. MonoLab dedicated B&W darkroom
    applyMonoLab(img, params.monoLab, previewMode);

    // 6. RetroLab vintage camera lab
    applyRetroLab(img, params.retroLab, previewMode);

    // 7. FocusLab RAW Pre-Sharpener & Output Sharpener
    applyFocusLab(img, params.focusLab, previewMode);
}

} // namespace ph
