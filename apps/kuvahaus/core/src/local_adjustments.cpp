#include "kuvahaus/engines.hpp"
#include "kuvahaus/color_science.hpp"

#include <algorithm>
#include <cmath>
#include <vector>

namespace ph {

// Sample mean CIELAB color around a normalized point (nx, ny) for noise-resistant ChromaPoint targeting
static Labf sampleReferenceLab(const ImageBuffer& img, float nx, float ny) {
    int w = img.width(), h = img.height();
    int cx = std::clamp(static_cast<int>(nx * (w - 1)), 0, w - 1);
    int cy = std::clamp(static_cast<int>(ny * (h - 1)), 0, h - 1);
    Labf sum{0, 0, 0};
    int cnt = 0;
    for (int dy = -2; dy <= 2; ++dy) {
        int y = std::clamp(cy + dy, 0, h - 1);
        for (int dx = -2; dx <= 2; ++dx) {
            int x = std::clamp(cx + dx, 0, w - 1);
            Labf p = linearRec2020ToLab(img.getRGB(x, y));
            sum.L += p.L; sum.a += p.a; sum.b += p.b;
            ++cnt;
        }
    }
    return {sum.L / cnt, sum.a / cnt, sum.b / cnt};
}

// Computes an individual layer's raw [0..1] spatial + tonal/chromatic mask
std::vector<float> computeLocalMaskOverlay(const ImageBuffer& img,
                                           const LocalAdjustmentLayer& layer) {
    int w = img.width(), h = img.height();
    std::vector<float> mask(static_cast<size_t>(w) * h, 0.0f);
    if (img.empty()) return mask;

    Labf refLab = sampleReferenceLab(img, layer.x, layer.y);
    float aspect = static_cast<float>(w) / std::max(1, h);

    // Selectivity mapping: 0 = purely geometric (infinite sigma), 100 = tight color/luma lock
    float sigmaL = 12.0f + (100.0f - std::clamp(layer.lumaSelectivity, 0.0f, 100.0f)) * 0.85f;
    float sigmaC = 10.0f + (100.0f - std::clamp(layer.chromaSelectivity, 0.0f, 100.0f)) * 0.95f;
    bool useColorSel = (layer.type == LocalMaskType::ChromaPoint || layer.type == LocalMaskType::ControlLine);

    float lineDx = layer.x2 - layer.x;
    float lineDy = layer.y2 - layer.y;
    float lineLen2 = std::max(1e-5f, lineDx * lineDx + lineDy * lineDy);

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        float ny = static_cast<float>(y) / std::max(1, h - 1);
        for (int x = 0; x < w; ++x) {
            float nx = static_cast<float>(x) / std::max(1, w - 1);
            float geo = 0.0f;

            switch (layer.type) {
                case LocalMaskType::ChromaPoint: {
                    float dx = (nx - layer.x) * aspect;
                    float dy = (ny - layer.y);
                    float r = std::max(0.01f, layer.radius);
                    float d = std::sqrt(dx * dx + dy * dy) / r;
                    if (d < 1.0f) {
                        // Smooth raised cosine radial falloff
                        geo = 0.5f * (1.0f + std::cos(d * 3.14159265f));
                    }
                    break;
                }
                case LocalMaskType::ControlLine: {
                    float t = ((nx - layer.x) * lineDx + (ny - layer.y) * lineDy) / lineLen2;
                    t = std::clamp(t, 0.0f, 1.0f);
                    // 1.0 at start, smooth transition to 0.0 past end
                    geo = 1.0f - (3.0f * t * t - 2.0f * t * t * t);
                    break;
                }
                case LocalMaskType::RadialGradient: {
                    float rx = std::max(0.01f, layer.radius);
                    float ry = std::max(0.01f, layer.radius * std::clamp(layer.y2, 0.25f, 2.5f));
                    float dx = (nx - layer.x) / rx;
                    float dy = (ny - layer.y) / ry;
                    float d = std::sqrt(dx * dx + dy * dy);
                    float inner = std::max(0.0f, 1.0f - layer.feather);
                    if (d <= inner) geo = 1.0f;
                    else if (d < 1.0f) {
                        float t = (d - inner) / std::max(1e-4f, 1.0f - inner);
                        geo = 0.5f * (1.0f + std::cos(t * 3.14159265f));
                    }
                    break;
                }
                case LocalMaskType::LuminosityMask: {
                    float l = linearToSrgb(std::clamp(luminanceRec2020(img.getRGB(x, y)), 0.0f, 1.0f));
                    float f = std::max(0.02f, layer.feather * 0.25f);
                    float low = std::clamp((l - (layer.lumaMin - f)) / f, 0.0f, 1.0f);
                    float high = std::clamp(((layer.lumaMax + f) - l) / f, 0.0f, 1.0f);
                    geo = std::min(low, high);
                    break;
                }
                case LocalMaskType::HueRangeMask: {
                    RGBf sLin = linearRec2020ToSRGB(img.getRGB(x, y));
                    HSLf hsl = rgbToHSL({linearToSrgb(std::clamp(sLin.r, 0.0f, 1.0f)),
                                         linearToSrgb(std::clamp(sLin.g, 0.0f, 1.0f)),
                                         linearToSrgb(std::clamp(sLin.b, 0.0f, 1.0f))});
                    float diff = std::fabs(hsl.h - layer.hueCenter);
                    if (diff > 180.0f) diff = 360.0f - diff;
                    if (diff < layer.hueSpread && hsl.s > 0.05f) {
                        geo = 0.5f * (1.0f + std::cos(3.14159265f * diff / layer.hueSpread))
                            * std::clamp(hsl.s * 3.0f, 0.0f, 1.0f);
                    }
                    break;
                }
                case LocalMaskType::BrushStroke: {
                    float br = std::max(0.005f, layer.brushSize);
                    for (const auto& pt : layer.strokes) {
                        float dx = (nx - pt.x) * aspect;
                        float dy = (ny - pt.y);
                        float d = std::sqrt(dx * dx + dy * dy) / (br * std::max(0.2f, pt.pressure));
                        if (d < 1.0f) {
                            float dab = 0.5f * (1.0f + std::cos(d * 3.14159265f));
                            geo = std::max(geo, dab);
                        }
                    }
                    break;
                }
            }

            float alpha = geo;
            if (useColorSel && geo > 1e-4f) {
                Labf cur = linearRec2020ToLab(img.getRGB(x, y));
                float dL = (cur.L - refLab.L) / sigmaL;
                float da = (cur.a - refLab.a) / sigmaC;
                float db = (cur.b - refLab.b) / sigmaC;
                float colorSim = std::exp(-0.5f * (dL * dL + da * da + db * db));
                alpha = geo * colorSim;
            }

            if (layer.invertMask) alpha = 1.0f - alpha;
            mask[static_cast<size_t>(y) * w + x] = std::clamp(alpha * (layer.opacity * 0.01f), 0.0f, 1.0f);
        }
    }

    return mask;
}

void applyLocalAdjustments(ImageBuffer& img, const std::vector<LocalAdjustmentLayer>& layers,
                           bool /*previewMode*/) {
    if (img.empty() || layers.empty()) return;
    int w = img.width(), h = img.height();
    size_t n = img.pixelCount();

    // Precompute protection/negative ChromaPoint exclusion map
    std::vector<float> protection(n, 0.0f);
    for (const auto& layer : layers) {
        if (!layer.enabled || !layer.negativePoint) continue;
        auto m = computeLocalMaskOverlay(img, layer);
        for (size_t i = 0; i < n; ++i) {
            protection[i] = std::max(protection[i], m[i]);
        }
    }

    // Apply each positive local adjustment layer sequentially
    for (const auto& layer : layers) {
        if (!layer.enabled || layer.negativePoint || layer.opacity < 0.5f) continue;

        auto mask = computeLocalMaskOverlay(img, layer);
        // Subtract protection points for ChromaPoint & ControlLine layers
        if (layer.type == LocalMaskType::ChromaPoint || layer.type == LocalMaskType::ControlLine) {
            for (size_t i = 0; i < n; ++i) {
                mask[i] *= (1.0f - protection[i]);
            }
        }

        // Precompute local detail buffer if sharpness, microcontrast, or denoise is active
        bool needBlur = (std::fabs(layer.microcontrast) > 0.5f ||
                         std::fabs(layer.sharpness) > 0.5f ||
                         layer.denoise > 0.5f);
        ImageBuffer blurred;
        if (needBlur) {
            blurred = img.clone();
            int rad = (layer.denoise > 0.5f) ? 2 : 3;
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
            for (int y = 0; y < h; ++y) {
                for (int x = 0; x < w; ++x) {
                    if (mask[static_cast<size_t>(y) * w + x] < 0.005f) continue;
                    RGBf sum{0, 0, 0};
                    int cnt = 0;
                    for (int dy = -rad; dy <= rad; ++dy) {
                        int sy = std::clamp(y + dy, 0, h - 1);
                        for (int dx = -rad; dx <= rad; ++dx) {
                            int sx = std::clamp(x + dx, 0, w - 1);
                            sum += img.getRGB(sx, sy);
                            ++cnt;
                        }
                    }
                    blurred.setRGB(x, y, sum * (1.0f / cnt));
                }
            }
        }

        RGBf wbMul = whiteBalanceMultipliers(5500.0f + layer.temperatureDelta * 35.0f, layer.tintDelta);
        float expGain = std::pow(2.0f, layer.exposureEV);
        float conK = layer.contrast * 0.01f;
        float shK = layer.shadows * 0.01f;
        float hiK = layer.highlights * 0.01f;
        float dehazeK = layer.dehaze * 0.01f;
        float satK = layer.saturation * 0.01f;
        float vibK = layer.vibrancy * 0.01f;
        float microK = layer.microcontrast * 0.01f;
        float sharpK = layer.sharpness * 0.015f;
        float denoiseK = layer.denoise * 0.0085f;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
        for (int y = 0; y < h; ++y) {
            for (int x = 0; x < w; ++x) {
                float m = mask[static_cast<size_t>(y) * w + x];
                if (m < 0.002f) continue;

                RGBf orig = img.getRGB(x, y);
                RGBf c = orig;

                // Exposure & WB
                c = {c.r * wbMul.r * expGain, c.g * wbMul.g * expGain, c.b * wbMul.b * expGain};

                // Local Shadows / Highlights / Contrast / Dehaze
                float l = std::max(1e-5f, luminanceRec2020(c));
                float pl = linearToSrgb(std::clamp(l, 0.0f, 1.0f));
                float newPl = pl
                    + shK * 0.25f * std::pow(1.0f - pl, 2.0f)
                    + hiK * 0.25f * std::pow(pl, 2.0f);
                if (std::fabs(conK) > 0.002f) {
                    float s = 0.5f - 0.5f * std::cos(std::clamp(newPl, 0.0f, 1.0f) * 3.14159265f);
                    newPl = newPl + (s - newPl) * conK * 0.8f;
                }
                if (dehazeK > 0.005f) {
                    // Local black-point & contrast punch for local dehaze
                    newPl = std::clamp((newPl - 0.06f * dehazeK) / std::max(0.5f, 1.0f - 0.06f * dehazeK), 0.0f, 1.0f);
                }
                float newL = srgbToLinear(std::clamp(newPl, 0.0f, 1.0f));
                c = c * (newL / l);

                // Local Microcontrast, Sharpness, or Denoise
                if (needBlur) {
                    RGBf bPx = blurred.getRGB(x, y);
                    if (denoiseK > 0.005f) {
                        c = c * (1.0f - denoiseK) + bPx * denoiseK;
                    }
                    RGBf detail = orig - bPx;
                    if (std::fabs(microK) > 0.005f) {
                        c = {std::max(0.0f, c.r + detail.r * microK * 0.7f),
                             std::max(0.0f, c.g + detail.g * microK * 0.7f),
                             std::max(0.0f, c.b + detail.b * microK * 0.7f)};
                    }
                    if (std::fabs(sharpK) > 0.005f) {
                        c = {std::max(0.0f, c.r + detail.r * sharpK),
                             std::max(0.0f, c.g + detail.g * sharpK),
                             std::max(0.0f, c.b + detail.b * sharpK)};
                    }
                }

                // Saturation, Vibrancy, Hue Shift
                if (std::fabs(satK) > 0.002f || std::fabs(vibK) > 0.002f) {
                    float lc = luminanceRec2020(c);
                    float mx = std::max({c.r, c.g, c.b});
                    float mn = std::min({c.r, c.g, c.b});
                    float ch = (mx > 1e-5f) ? (mx - mn) / mx : 0.0f;
                    float eff = std::clamp(1.0f + satK + vibK * (1.0f - ch) * 0.85f, 0.0f, 2.5f);
                    c = {std::max(0.0f, lc + (c.r - lc) * eff),
                         std::max(0.0f, lc + (c.g - lc) * eff),
                         std::max(0.0f, lc + (c.b - lc) * eff)};
                }
                if (std::fabs(layer.hueShift) > 0.2f) {
                    RGBf sLin = linearRec2020ToSRGB(c);
                    HSLf hsl = rgbToHSL({linearToSrgb(std::clamp(sLin.r, 0.0f, 1.0f)),
                                         linearToSrgb(std::clamp(sLin.g, 0.0f, 1.0f)),
                                         linearToSrgb(std::clamp(sLin.b, 0.0f, 1.0f))});
                    hsl.h += layer.hueShift;
                    RGBf outS = hslToRGB(hsl);
                    c = linearSRGBToRec2020({srgbToLinear(outS.r), srgbToLinear(outS.g), srgbToLinear(outS.b)});
                }

                img.setRGB(x, y, orig * (1.0f - m) + c * m);
            }
        }
    }
}

} // namespace ph
