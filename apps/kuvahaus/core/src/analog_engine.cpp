#include "kuvahaus/engines.hpp"
#include "kuvahaus/color_science.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <vector>

namespace ph {

const std::vector<FilmProfileInfo>& listFilmProfiles() {
    static const std::vector<FilmProfileInfo> profiles = {
        {FilmStockId::None,               "Digital Neutral",       "None",           "Bypass film emulsion simulation", false},
        {FilmStockId::WarmPortrait160,    "Warm Portrait 160",     "Color Negative", "Fine-grain golden skin tones, creamy highlight shoulder", false},
        {FilmStockId::NaturalPortrait400, "Natural Portrait 400",  "Color Negative", "Balanced pastel latitude with gentle shadow lift", false},
        {FilmStockId::VibrantDaylight100, "Vibrant Daylight 100",  "Color Negative", "Punchy primary reds and blues with crisp micro-contrast", false},
        {FilmStockId::CinemaTungsten800,  "Cinema Tungsten 800",   "Color Negative", "Cool cyan shadows, warm tungsten highlights & halation glow", false},
        {FilmStockId::WarmAmber200,   "Warm Amber 200",    "Color Negative", "Amber highlights, classic consumer film warmth", false},
        {FilmStockId::CoolStreet400,      "Cool Street 400",       "Color Negative", "Emerald-teal shadows and muted urban daylight palette", false},
        {FilmStockId::LandscapeSlide50,   "Landscape Slide 50",    "Color Slide",    "Deep magenta-violet skies, vivid greens, steep slide contrast", false},
        {FilmStockId::RichChroma100,      "Rich Chroma 100",       "Color Slide",    "Clean neutral whites with rich reversal saturation", false},
        {FilmStockId::CrossProcessSlide,  "Cross Process C41",     "Color Slide",    "Experimental yellow-green highlights & deep cobalt shadows", false},
        {FilmStockId::InstantMatte,     "Instant Matte",      "Instant",        "Lifted matte blacks, soft cyan-amber instant print palette", false},
        {FilmStockId::BleachSilverColor,  "Silver Retention",      "Experimental",   "High contrast, desaturated metallic bleach-bypass look", false},
        {FilmStockId::ClassicPan100,      "Classic Pan 100",       "Black & White",  "Smooth panchromatic tonal scale for fine-art prints", true},
        {FilmStockId::StreetClassic400,       "Street Classic 400",      "Black & White",  "Iconic gritty midtone punch and deep shadow blacks", true},
        {FilmStockId::HighSpeedGrain3200, "High-Speed Grain 3200",       "Black & White",  "Pushed low-light emulsion with dramatic shadow texture", true},
        {FilmStockId::FineTabular100,     "Fine Tabular 100",      "Black & White",  "Ultra-clean modern tabular silver micro-acutance", true},
        {FilmStockId::OrthoLitho25,       "Ortho Litho 25",        "Black & White",  "Red-blind orthochromatic response with dark lips & crisp sky", true},
        {FilmStockId::SilverInfrared720,  "Infrared 720nm",        "Black & White",  "Luminous white foliage and dramatic dark obsidian skies", true},
        {FilmStockId::CinemaNoir250,   "Cinema Noir 250",       "Black & White",  "Classic motion-picture monochrome with rich midtone curve", true}
    };
    return profiles;
}

struct FilmRecipe {
    bool mono = false;
    float contrast = 1.0f;       // S-curve steepness
    float toeLift = 0.0f;        // Lifted black floor
    float shoulder = 0.0f;       // Highlight compression
    float sat = 1.0f;            // Saturation multiplier
    RGBf shadowTint{0, 0, 0};    // Added to dark tones
    RGBf highlightTint{0, 0, 0}; // Added to bright tones
    RGBf bwWeights{0.299f, 0.587f, 0.114f};
    std::array<float, 9> mat = {1,0,0, 0,1,0, 0,0,1};
};

static FilmRecipe recipeForStock(FilmStockId id) {
    FilmRecipe r;
    switch (id) {
        case FilmStockId::WarmPortrait160:
            r.contrast = 0.94f; r.toeLift = 0.025f; r.shoulder = 0.12f; r.sat = 0.94f;
            r.shadowTint = {0.01f, 0.015f, 0.012f};
            r.highlightTint = {0.035f, 0.018f, -0.015f};
            r.mat = {1.04f, 0.02f, -0.04f,  0.01f, 1.01f, -0.01f,  -0.02f, 0.03f, 0.96f};
            break;
        case FilmStockId::NaturalPortrait400:
            r.contrast = 0.96f; r.toeLift = 0.020f; r.shoulder = 0.10f; r.sat = 0.98f;
            r.shadowTint = {0.005f, 0.012f, 0.018f};
            r.highlightTint = {0.025f, 0.015f, -0.008f};
            break;
        case FilmStockId::VibrantDaylight100:
            r.contrast = 1.15f; r.toeLift = 0.005f; r.shoulder = 0.08f; r.sat = 1.24f;
            r.highlightTint = {0.015f, 0.005f, -0.005f};
            r.mat = {1.08f, -0.04f, -0.02f, -0.02f, 1.05f, -0.02f, -0.02f, -0.03f, 1.08f};
            break;
        case FilmStockId::CinemaTungsten800:
            r.contrast = 1.08f; r.toeLift = 0.025f; r.shoulder = 0.14f; r.sat = 1.08f;
            r.shadowTint = {-0.025f, 0.018f, 0.045f};
            r.highlightTint = {0.055f, 0.015f, -0.035f};
            break;
        case FilmStockId::WarmAmber200:
            r.contrast = 1.06f; r.toeLift = 0.018f; r.shoulder = 0.10f; r.sat = 1.10f;
            r.shadowTint = {0.012f, 0.008f, -0.012f};
            r.highlightTint = {0.048f, 0.025f, -0.032f};
            break;
        case FilmStockId::CoolStreet400:
            r.contrast = 1.05f; r.toeLift = 0.022f; r.shoulder = 0.08f; r.sat = 0.92f;
            r.shadowTint = {-0.018f, 0.026f, 0.024f};
            r.highlightTint = {0.012f, 0.008f, -0.005f};
            break;
        case FilmStockId::LandscapeSlide50:
            r.contrast = 1.28f; r.toeLift = 0.0f; r.shoulder = 0.04f; r.sat = 1.38f;
            r.shadowTint = {0.012f, -0.012f, 0.022f};
            r.highlightTint = {0.025f, 0.005f, 0.010f};
            r.mat = {1.10f, -0.05f, 0.02f, -0.03f, 1.09f, -0.04f, 0.03f, -0.04f, 1.06f};
            break;
        case FilmStockId::RichChroma100:
            r.contrast = 1.18f; r.toeLift = 0.0f; r.shoulder = 0.06f; r.sat = 1.18f;
            r.shadowTint = {-0.008f, 0.0f, 0.015f};
            break;
        case FilmStockId::CrossProcessSlide:
            r.contrast = 1.24f; r.toeLift = 0.02f; r.shoulder = 0.05f; r.sat = 1.22f;
            r.shadowTint = {-0.035f, 0.010f, 0.075f};
            r.highlightTint = {0.040f, 0.060f, -0.050f};
            break;
        case FilmStockId::InstantMatte:
            r.contrast = 0.90f; r.toeLift = 0.065f; r.shoulder = 0.16f; r.sat = 0.84f;
            r.shadowTint = {0.015f, 0.032f, 0.028f};
            r.highlightTint = {0.045f, 0.028f, -0.022f};
            break;
        case FilmStockId::BleachSilverColor:
            r.contrast = 1.36f; r.toeLift = 0.01f; r.shoulder = 0.08f; r.sat = 0.42f;
            r.shadowTint = {-0.01f, 0.005f, 0.015f};
            break;
        case FilmStockId::ClassicPan100:
            r.mono = true; r.contrast = 1.08f; r.toeLift = 0.012f; r.shoulder = 0.08f;
            r.bwWeights = {0.30f, 0.57f, 0.13f};
            break;
        case FilmStockId::StreetClassic400:
            r.mono = true; r.contrast = 1.26f; r.toeLift = 0.008f; r.shoulder = 0.06f;
            r.bwWeights = {0.34f, 0.54f, 0.12f};
            break;
        case FilmStockId::HighSpeedGrain3200:
            r.mono = true; r.contrast = 1.32f; r.toeLift = 0.030f; r.shoulder = 0.10f;
            r.bwWeights = {0.36f, 0.50f, 0.14f};
            break;
        case FilmStockId::FineTabular100:
            r.mono = true; r.contrast = 1.14f; r.toeLift = 0.005f; r.shoulder = 0.07f;
            r.bwWeights = {0.26f, 0.62f, 0.12f};
            break;
        case FilmStockId::OrthoLitho25:
            // Orthochromatic: blind to deep red -> skin & reds darken dramatically!
            r.mono = true; r.contrast = 1.38f; r.toeLift = 0.0f; r.shoulder = 0.05f;
            r.bwWeights = {0.04f, 0.62f, 0.34f};
            break;
        case FilmStockId::SilverInfrared720:
            // Wood effect: bright green/red foliage, deep black blue skies
            r.mono = true; r.contrast = 1.35f; r.toeLift = 0.005f; r.shoulder = 0.08f;
            r.bwWeights = {0.65f, 0.85f, -0.50f};
            break;
        case FilmStockId::CinemaNoir250:
            r.mono = true; r.contrast = 1.22f; r.toeLift = 0.015f; r.shoulder = 0.09f;
            r.bwWeights = {0.32f, 0.55f, 0.13f};
            break;
        default:
            break;
    }
    return r;
}

static RGBf filterWeightsForColorFilter(ColorFilterId id) {
    switch (id) {
        case ColorFilterId::Yellow:      return {0.42f, 0.52f, 0.06f};
        case ColorFilterId::Orange:      return {0.64f, 0.34f, 0.02f};
        case ColorFilterId::Red:         return {0.82f, 0.17f, 0.01f};
        case ColorFilterId::DeepRed:     return {0.95f, 0.05f, 0.00f};
        case ColorFilterId::YellowGreen: return {0.28f, 0.66f, 0.06f};
        case ColorFilterId::Green:       return {0.14f, 0.78f, 0.08f};
        case ColorFilterId::Blue:        return {0.06f, 0.24f, 0.70f};
        case ColorFilterId::InfraredSim: return {0.72f, 0.88f, -0.60f};
        default:                         return {0.299f, 0.587f, 0.114f};
    }
}

static void applyChemicalOrSplitTone(RGBf& srgb, const AnalogParams& p) {
    if (p.chemicalTone == ChemicalToneId::None && p.splitHighlightSat < 0.5f && p.splitShadowSat < 0.5f) return;
    float lum = std::clamp(0.2126f * srgb.r + 0.7152f * srgb.g + 0.0722f * srgb.b, 0.0f, 1.0f);

    if (p.chemicalTone != ChemicalToneId::None && p.chemicalTone != ChemicalToneId::CustomSplit) {
        RGBf shadowCol{0.0f, 0.0f, 0.0f};
        RGBf midCol{0.5f, 0.5f, 0.5f};
        RGBf hiCol{1.0f, 1.0f, 1.0f};
        switch (p.chemicalTone) {
            case ChemicalToneId::SepiaWarm:
                shadowCol = {0.14f, 0.08f, 0.04f}; midCol = {0.62f, 0.48f, 0.34f}; hiCol = {0.99f, 0.94f, 0.85f}; break;
            case ChemicalToneId::SeleniumCool:
                shadowCol = {0.08f, 0.06f, 0.12f}; midCol = {0.48f, 0.44f, 0.50f}; hiCol = {0.97f, 0.96f, 0.98f}; break;
            case ChemicalToneId::CyanotypeBlue:
                shadowCol = {0.02f, 0.09f, 0.22f}; midCol = {0.20f, 0.44f, 0.68f}; hiCol = {0.92f, 0.97f, 1.00f}; break;
            case ChemicalToneId::GoldProtective:
                shadowCol = {0.05f, 0.09f, 0.14f}; midCol = {0.46f, 0.50f, 0.55f}; hiCol = {0.99f, 0.96f, 0.90f}; break;
            case ChemicalToneId::PlatinumPalladium:
                shadowCol = {0.09f, 0.08f, 0.07f}; midCol = {0.53f, 0.50f, 0.46f}; hiCol = {0.98f, 0.96f, 0.92f}; break;
            case ChemicalToneId::CopperRed:
                shadowCol = {0.18f, 0.06f, 0.04f}; midCol = {0.68f, 0.36f, 0.28f}; hiCol = {1.00f, 0.93f, 0.88f}; break;
            default: break;
        }
        RGBf toned = (lum < 0.5f)
            ? shadowCol * (1.0f - lum * 2.0f) + midCol * (lum * 2.0f)
            : midCol * (1.0f - (lum - 0.5f) * 2.0f) + hiCol * ((lum - 0.5f) * 2.0f);
        float mix = std::clamp(p.toneIntensity * 0.01f, 0.0f, 1.0f);
        srgb = srgb * (1.0f - mix) + toned * mix;
    }

    if (p.splitHighlightSat > 0.5f || p.splitShadowSat > 0.5f) {
        float pivot = std::clamp(0.5f - p.splitBalance * 0.0035f, 0.15f, 0.85f);
        float wHi = std::clamp((lum - pivot) / std::max(0.1f, 1.0f - pivot), 0.0f, 1.0f);
        float wSh = std::clamp((pivot - lum) / std::max(0.1f, pivot), 0.0f, 1.0f);
        RGBf hiTint = hslToRGB({p.splitHighlightHue, 1.0f, 0.5f});
        RGBf shTint = hslToRGB({p.splitShadowHue, 1.0f, 0.5f});
        float hiAmt = (p.splitHighlightSat * 0.0045f) * wHi * (1.0f - lum * 0.4f);
        float shAmt = (p.splitShadowSat * 0.0045f) * wSh * (0.3f + lum * 0.7f);
        srgb.r = std::clamp(srgb.r + (hiTint.r - 0.5f) * hiAmt + (shTint.r - 0.5f) * shAmt, 0.0f, 1.0f);
        srgb.g = std::clamp(srgb.g + (hiTint.g - 0.5f) * hiAmt + (shTint.g - 0.5f) * shAmt, 0.0f, 1.0f);
        srgb.b = std::clamp(srgb.b + (hiTint.b - 0.5f) * hiAmt + (shTint.b - 0.5f) * shAmt, 0.0f, 1.0f);
    }
}

// Fast deterministic value noise for physically-inspired organic film grain clumps
static inline float hashNoise(int x, int y, uint32_t seed) {
    uint32_t h = static_cast<uint32_t>(x) * 374761393u + static_cast<uint32_t>(y) * 668265263u + seed * 1442695041u;
    h = (h ^ (h >> 13)) * 1274126177u;
    h ^= (h >> 16);
    return (static_cast<float>(h & 0xFFFFu) / 32767.5f) - 1.0f;
}

static float smoothValueNoise(float x, float y, uint32_t seed) {
    int ix = static_cast<int>(std::floor(x));
    int iy = static_cast<int>(std::floor(y));
    float fx = x - ix, fy = y - iy;
    float ux = fx * fx * (3.0f - 2.0f * fx);
    float uy = fy * fy * (3.0f - 2.0f * fy);
    float a = hashNoise(ix, iy, seed);
    float b = hashNoise(ix + 1, iy, seed);
    float c = hashNoise(ix, iy + 1, seed);
    float d = hashNoise(ix + 1, iy + 1, seed);
    return (a * (1.0f - ux) + b * ux) * (1.0f - uy) + (c * (1.0f - ux) + d * ux) * uy;
}

void applyAnalogEngine(ImageBuffer& img, const AnalogParams& params, bool previewMode) {
    if (!params.enabled || img.empty()) return;
    int w = img.width(), h = img.height();

    FilmRecipe recipe = recipeForStock(params.filmStock);
    float filmMix = (params.filmStock == FilmStockId::None) ? 0.0f : std::clamp(params.filmIntensity * 0.01f, 0.0f, 1.0f);
    RGBf filterW = filterWeightsForColorFilter(params.colorFilter);
    float filterMix = (params.colorFilter == ColorFilterId::None) ? 0.0f : std::clamp(params.colorFilterDensity * 0.01f, 0.0f, 1.0f);

    // Optional soft-focus blur vignette buffer
    ImageBuffer blurred;
    if (params.blurVignetteAmount > 0.5f) {
        int rad = previewMode ? 4 : 8;
        blurred = ImageBuffer(w, h);
        blurred.colorSpace = img.colorSpace;
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
        for (int y = 0; y < h; ++y) {
            for (int x = 0; x < w; ++x) {
                RGBf acc{0, 0, 0};
                int cnt = 0;
                for (int dy = -rad; dy <= rad; dy += 2) {
                    int sy = std::clamp(y + dy, 0, h - 1);
                    for (int dx = -rad; dx <= rad; dx += 2) {
                        int sx = std::clamp(x + dx, 0, w - 1);
                        acc += img.getRGB(sx, sy);
                        ++cnt;
                    }
                }
                blurred.setRGB(x, y, acc * (1.0f / cnt));
            }
        }
    }

    float aspect = static_cast<float>(w) / std::max(1, h);
    float grainFreq = 1.0f / std::max(0.45f, params.grainSize);
    float grainAmp = params.grainEnabled ? (params.grainIntensity * 0.0024f) : 0.0f;
    float grainRough = std::clamp(params.grainRoughness * 0.01f, 0.0f, 1.0f);

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        float ny = static_cast<float>(y) / std::max(1, h - 1);
        for (int x = 0; x < w; ++x) {
            float nx = static_cast<float>(x) / std::max(1, w - 1);
            RGBf lin = img.getRGB(x, y);

            // Soft-focus blur vignette blend near periphery
            if (!blurred.empty()) {
                float dx = (nx - 0.5f) * 2.0f;
                float dy = (ny - 0.5f) * 2.0f;
                float r = std::sqrt(dx * dx + dy * dy);
                float rStart = params.blurVignetteRadius * 0.01f;
                float blurW = std::clamp((r - rStart) / std::max(0.15f, 1.4f - rStart), 0.0f, 1.0f);
                blurW = blurW * blurW * (params.blurVignetteAmount * 0.01f);
                lin = lin * (1.0f - blurW) + blurred.getRGB(x, y) * blurW;
            }

            // Convert to perceptual display-referred sRGB for film H&D curve & dye modeling
            RGBf sLin = linearRec2020ToSRGB(lin);
            RGBf origS{linearToSrgb(std::clamp(sLin.r, 0.0f, 1.0f)),
                       linearToSrgb(std::clamp(sLin.g, 0.0f, 1.0f)),
                       linearToSrgb(std::clamp(sLin.b, 0.0f, 1.0f))};
            RGBf s = origS;

            // Film emulsion emulation
            if (filmMix > 0.001f) {
                RGBf f = s;
                if (recipe.mono) {
                    RGBf bwW = recipe.bwWeights * (1.0f - filterMix) + filterW * filterMix;
                    float g = std::clamp(f.r * bwW.r + f.g * bwW.g + f.b * bwW.b, 0.0f, 1.0f);
                    f = {g, g, g};
                } else {
                    // 3x3 dye matrix
                    f = {
                        std::clamp(recipe.mat[0] * s.r + recipe.mat[1] * s.g + recipe.mat[2] * s.b, 0.0f, 1.0f),
                        std::clamp(recipe.mat[3] * s.r + recipe.mat[4] * s.g + recipe.mat[5] * s.b, 0.0f, 1.0f),
                        std::clamp(recipe.mat[6] * s.r + recipe.mat[7] * s.g + recipe.mat[8] * s.b, 0.0f, 1.0f)
                    };
                    float l = 0.2126f * f.r + 0.7152f * f.g + 0.0722f * f.b;
                    f = {
                        std::clamp(l + (f.r - l) * recipe.sat, 0.0f, 1.0f),
                        std::clamp(l + (f.g - l) * recipe.sat, 0.0f, 1.0f),
                        std::clamp(l + (f.b - l) * recipe.sat, 0.0f, 1.0f)
                    };
                    // Optional B&W filter applied even on color film when user selects one
                    if (filterMix > 0.01f) {
                        RGBf tint{filterW.r * 1.4f, filterW.g * 1.4f, filterW.b * 1.4f};
                        f = f * (1.0f - filterMix * 0.35f) + (f * tint) * (filterMix * 0.35f);
                    }
                }

                // H&D characteristic S-curve (toe lift + contrast slope + highlight shoulder)
                auto hdCurve = [&](float v) {
                    v = std::clamp(v, 0.0f, 1.0f);
                    float c = 0.5f + (v - 0.5f) * recipe.contrast;
                    float sVal = 0.5f - 0.5f * std::cos(std::clamp(c, 0.0f, 1.0f) * 3.14159265f);
                    float blended = std::clamp(c * 0.65f + sVal * 0.35f, 0.0f, 1.0f);
                    // Highlight compression shoulder
                    if (recipe.shoulder > 0.0f && blended > 0.7f) {
                        float t = (blended - 0.7f) / 0.3f;
                        blended = 0.7f + 0.3f * (t - recipe.shoulder * t * t * 0.5f);
                    }
                    // Toe lift
                    blended = recipe.toeLift + blended * (1.0f - recipe.toeLift);
                    return std::clamp(blended, 0.0f, 1.0f);
                };
                f = {hdCurve(f.r), hdCurve(f.g), hdCurve(f.b)};

                // Shadow / Highlight dye crossover
                float l = 0.2126f * f.r + 0.7152f * f.g + 0.0722f * f.b;
                float wSh = (1.0f - l) * (1.0f - l);
                float wHi = l * l;
                f.r = std::clamp(f.r + recipe.shadowTint.r * wSh + recipe.highlightTint.r * wHi, 0.0f, 1.0f);
                f.g = std::clamp(f.g + recipe.shadowTint.g * wSh + recipe.highlightTint.g * wHi, 0.0f, 1.0f);
                f.b = std::clamp(f.b + recipe.shadowTint.b * wSh + recipe.highlightTint.b * wHi, 0.0f, 1.0f);

                s = origS * (1.0f - filmMix) + f * filmMix;
            } else if (filterMix > 0.01f) {
                // Standalone B&W filter preview when no monochrome film is picked
                float g = std::clamp(s.r * filterW.r + s.g * filterW.g + s.b * filterW.b, 0.0f, 1.0f);
                s = s * (1.0f - filterMix) + RGBf{g, g, g} * filterMix;
            }

            // Chemical & Split Toning
            applyChemicalOrSplitTone(s, params);

            // Physically-inspired Luminance-Modulated Organic Film Grain
            if (grainAmp > 1e-5f) {
                float lum = 0.2126f * s.r + 0.7152f * s.g + 0.0722f * s.b;
                // Silver-halide grain density peaks in midtones and rolls off in shadows & specular highlights
                float lumEnv = 4.0f * lum * (1.0f - lum);
                lumEnv = 0.15f + 0.85f * std::pow(std::clamp(lumEnv, 0.0f, 1.0f), 0.75f);

                float gx = static_cast<float>(x) * grainFreq;
                float gy = static_cast<float>(y) * grainFreq;
                float fine = smoothValueNoise(gx * 1.15f, gy * 1.15f, 17u);
                float clump = smoothValueNoise(gx * 0.45f, gy * 0.45f, 53u);
                float gLuma = (fine * (0.45f + 0.45f * grainRough) + clump * (0.55f - 0.35f * grainRough)) * grainAmp * lumEnv;

                if (recipe.mono) {
                    s.r = std::clamp(s.r + gLuma, 0.0f, 1.0f);
                    s.g = std::clamp(s.g + gLuma, 0.0f, 1.0f);
                    s.b = std::clamp(s.b + gLuma, 0.0f, 1.0f);
                } else {
                    // Subtle dye-cloud chromatic grain variation
                    float gr = smoothValueNoise(gx * 0.8f, gy * 0.8f, 91u) * grainAmp * 0.25f * lumEnv;
                    float gb = smoothValueNoise(gx * 0.8f, gy * 0.8f, 137u) * grainAmp * 0.25f * lumEnv;
                    s.r = std::clamp(s.r + gLuma + gr, 0.0f, 1.0f);
                    s.g = std::clamp(s.g + gLuma, 0.0f, 1.0f);
                    s.b = std::clamp(s.b + gLuma + gb, 0.0f, 1.0f);
                }
            }

            // Light Leaks
            if (params.lightLeakStyle > 0 && params.lightLeakIntensity > 0.5f) {
                float amt = params.lightLeakIntensity * 0.01f;
                float leak = 0.0f;
                RGBf leakCol{1.0f, 0.35f, 0.06f};
                if (params.lightLeakStyle == 1) {
                    // Warm right-edge vertical film-back leak
                    leak = std::exp(-std::pow((1.0f - nx) / 0.22f, 2.0f)) * (0.6f + 0.4f * std::sin(ny * 5.0f));
                } else if (params.lightLeakStyle == 2) {
                    // Top-left amber/crimson corner flare
                    float d = std::sqrt(nx * nx + ny * ny);
                    leak = std::exp(-d * d * 5.5f);
                    leakCol = {1.0f, 0.22f, 0.12f};
                } else if (params.lightLeakStyle == 3) {
                    // Warm golden horizontal streak
                    leak = std::exp(-std::pow((ny - 0.35f) / 0.14f, 2.0f)) * (0.4f + 0.6f * nx);
                    leakCol = {1.0f, 0.65f, 0.18f};
                } else {
                    // Dual edge ruby & cyan vintage fogging
                    float l1 = std::exp(-std::pow(nx / 0.18f, 2.0f));
                    float l2 = std::exp(-std::pow((1.0f - nx) / 0.20f, 2.0f));
                    s.r = std::clamp(s.r + l1 * 0.85f * amt + l2 * 0.15f * amt, 0.0f, 1.0f);
                    s.g = std::clamp(s.g + l1 * 0.25f * amt + l2 * 0.45f * amt, 0.0f, 1.0f);
                    s.b = std::clamp(s.b + l1 * 0.08f * amt + l2 * 0.70f * amt, 0.0f, 1.0f);
                    leak = 0.0f;
                }
                if (leak > 0.001f) {
                    // Screen blend for organic optical light fogging
                    float m = std::clamp(leak * amt * 0.85f, 0.0f, 1.0f);
                    s.r = 1.0f - (1.0f - s.r) * (1.0f - leakCol.r * m);
                    s.g = 1.0f - (1.0f - s.g) * (1.0f - leakCol.g * m);
                    s.b = 1.0f - (1.0f - s.b) * (1.0f - leakCol.b * m);
                }
            }

            // Creative Vignette
            if (std::fabs(params.vignetteIntensity) > 0.5f) {
                float dx = (nx - 0.5f) * 2.0f;
                float dy = (ny - 0.5f) * 2.0f;
                float round = std::clamp(params.vignetteRoundness * 0.01f, -1.0f, 1.0f);
                if (round > 0.0f) dx *= (1.0f + round * (aspect - 1.0f));
                float r = std::sqrt(dx * dx + dy * dy);
                float mid = std::clamp(params.vignetteMidpoint * 0.012f, 0.1f, 1.3f);
                float fth = std::max(0.08f, params.vignetteFeather * 0.01f);
                float t = std::clamp((r - mid) / fth, 0.0f, 1.0f);
                t = t * t * (3.0f - 2.0f * t);
                float v = params.vignetteIntensity * 0.01f;
                if (v < 0.0f) {
                    float mul = 1.0f + v * t * 0.92f;
                    s = s * std::max(0.05f, mul);
                } else {
                    s = s * (1.0f - v * t * 0.85f) + RGBf{1.0f, 1.0f, 1.0f} * (v * t * 0.85f);
                }
            }

            // Film Frames & Borders
            if (params.frameStyle != FrameStyleId::None) {
                float thick = std::clamp(params.frameThickness * 0.01f, 0.01f, 0.18f);
                float edgeX = std::min(nx, 1.0f - nx);
                float edgeY = std::min(ny, 1.0f - ny);
                float minEdge = std::min(edgeX, edgeY);

                if (params.frameStyle == FrameStyleId::CleanWhiteBorder) {
                    if (minEdge < thick) s = {0.97f, 0.96f, 0.94f};
                } else if (params.frameStyle == FrameStyleId::DarkroomBlackEdge) {
                    float jitter = 0.004f * smoothValueNoise(nx * 65.0f, ny * 65.0f, 211u);
                    if (minEdge + jitter < thick) s = {0.02f, 0.02f, 0.02f};
                } else if (params.frameStyle == FrameStyleId::FilmSprocket35mm) {
                    float topBot = std::min(ny, 1.0f - ny);
                    if (topBot < thick * 1.35f) {
                        s = {0.03f, 0.03f, 0.03f};
                        // Perforated 35mm sprocket holes
                        float holeU = std::fmod(nx * 14.0f, 1.0f);
                        bool inBand = (topBot > thick * 0.30f && topBot < thick * 0.95f);
                        if (inBand && holeU > 0.25f && holeU < 0.72f) {
                            s = {0.92f, 0.90f, 0.86f};
                        }
                    } else if (edgeX < thick * 0.35f) {
                        s = {0.03f, 0.03f, 0.03f};
                    }
                } else if (params.frameStyle == FrameStyleId::MediumFormat6x7) {
                    if (minEdge < thick) s = {0.02f, 0.02f, 0.02f};
                    else if (minEdge < thick + 0.004f) s = {0.14f, 0.14f, 0.14f};
                } else if (params.frameStyle == FrameStyleId::InstantPrintFrame) {
                    if (nx < thick || (1.0f - nx) < thick || ny < thick || (1.0f - ny) < thick * 2.6f) {
                        s = {0.95f, 0.94f, 0.91f};
                    }
                } else if (params.frameStyle == FrameStyleId::RoughGlassPlate) {
                    float rough = 0.016f * smoothValueNoise(nx * 28.0f, ny * 28.0f, 307u);
                    if (minEdge + rough < thick) s = {0.04f, 0.035f, 0.03f};
                }
            }

            img.setRGB(x, y, linearSRGBToRec2020({srgbToLinear(s.r), srgbToLinear(s.g), srgbToLinear(s.b)}));
        }
    }
}

} // namespace ph
