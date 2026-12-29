#include "kuvahaus/color_science.hpp"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <sstream>

#ifdef PH_HAVE_LCMS2
#include <lcms2.h>
#endif

namespace ph {

float srgbToLinear(float c) {
    if (c <= 0.04045f) return c / 12.92f;
    return std::pow((c + 0.055f) / 1.055f, 2.4f);
}

float linearToSrgb(float c) {
    if (c <= 0.0f) return 0.0f;
    if (c <= 0.0031308f) return c * 12.92f;
    return 1.055f * std::pow(c, 1.0f / 2.4f) - 0.055f;
}

// Standard ITU-R BT.709 / sRGB <-> BT.2020 D65 linear matrices
RGBf linearSRGBToRec2020(const RGBf& c) {
    return {
        0.6274039f * c.r + 0.3292830f * c.g + 0.0433131f * c.b,
        0.0690973f * c.r + 0.9195404f * c.g + 0.0113623f * c.b,
        0.0163914f * c.r + 0.0880133f * c.g + 0.8955953f * c.b
    };
}

RGBf linearRec2020ToSRGB(const RGBf& c) {
    return {
         1.6604910f * c.r - 0.5876411f * c.g - 0.0728499f * c.b,
        -0.1245505f * c.r + 1.1328999f * c.g - 0.0083494f * c.b,
        -0.0181508f * c.r - 0.1005789f * c.g + 1.1187297f * c.b
    };
}

static RGBf linearRec2020ToDisplayP3(const RGBf& c) {
    return {
         1.3435782f * c.r - 0.2821797f * c.g - 0.0613986f * c.b,
        -0.0652975f * c.r + 1.0757879f * c.g - 0.0104905f * c.b,
         0.0028218f * c.r - 0.0195985f * c.g + 1.0167767f * c.b
    };
}

static RGBf linearRec2020ToWidePrintRGB(const RGBf& c) {
    return {
         1.1799642f * c.r - 0.1419147f * c.g - 0.0380495f * c.b,
        -0.0846949f * c.r + 1.0894127f * c.g - 0.0047178f * c.b,
        -0.0148341f * c.r - 0.0695467f * c.g + 1.0843808f * c.b
    };
}

RGBf linearWorkingToColorSpace(const RGBf& c, ColorSpace working, ColorSpace target) {
    RGBf rec2020 = (working == ColorSpace::LinearRec2020) ? c : linearSRGBToRec2020(c);
    switch (target) {
        case ColorSpace::LinearRec2020:
            return rec2020;
        case ColorSpace::LinearSRGB:
            return linearRec2020ToSRGB(rec2020);
        case ColorSpace::SRGB: {
            RGBf s = linearRec2020ToSRGB(rec2020);
            return {linearToSrgb(std::clamp(s.r, 0.0f, 1.0f)),
                    linearToSrgb(std::clamp(s.g, 0.0f, 1.0f)),
                    linearToSrgb(std::clamp(s.b, 0.0f, 1.0f))};
        }
        case ColorSpace::DisplayP3: {
            RGBf p3 = linearRec2020ToDisplayP3(rec2020);
            return {linearToSrgb(std::clamp(p3.r, 0.0f, 1.0f)),
                    linearToSrgb(std::clamp(p3.g, 0.0f, 1.0f)),
                    linearToSrgb(std::clamp(p3.b, 0.0f, 1.0f))};
        }
        case ColorSpace::WidePrintRGB: {
            RGBf a = linearRec2020ToWidePrintRGB(rec2020);
            constexpr float invGamma = 1.0f / 2.19921875f;
            return {std::pow(std::clamp(a.r, 0.0f, 1.0f), invGamma),
                    std::pow(std::clamp(a.g, 0.0f, 1.0f), invGamma),
                    std::pow(std::clamp(a.b, 0.0f, 1.0f), invGamma)};
        }
        case ColorSpace::Rec2020: {
            auto oetf2020 = [](float v) {
                v = std::clamp(v, 0.0f, 1.0f);
                constexpr float alpha = 1.09929682680944f;
                constexpr float beta = 0.018053968510807f;
                return (v < beta) ? (4.5f * v) : (alpha * std::pow(v, 0.45f) - (alpha - 1.0f));
            };
            return {oetf2020(rec2020.r), oetf2020(rec2020.g), oetf2020(rec2020.b)};
        }
    }
    return rec2020;
}

float luminanceRec2020(const RGBf& c) {
    return 0.2627f * c.r + 0.6780f * c.g + 0.0593f * c.b;
}

float luminanceSRGB(const RGBf& c) {
    return 0.2126f * c.r + 0.7152f * c.g + 0.0722f * c.b;
}

static inline float labF(float t) {
    constexpr float eps = 216.0f / 24389.0f;
    constexpr float kappa = 24389.0f / 27.0f;
    return (t > eps) ? std::cbrt(t) : ((kappa * t + 16.0f) / 116.0f);
}

static inline float labInvF(float t) {
    constexpr float delta = 6.0f / 29.0f;
    if (t > delta) return t * t * t;
    return 3.0f * delta * delta * (t - 4.0f / 29.0f);
}

Labf linearSRGBToLab(const RGBf& c) {
    float r = std::max(0.0f, c.r);
    float g = std::max(0.0f, c.g);
    float b = std::max(0.0f, c.b);
    float X = (0.4124564f * r + 0.3575761f * g + 0.1804375f * b) / 0.95047f;
    float Y = (0.2126729f * r + 0.7151522f * g + 0.0721750f * b);
    float Z = (0.0193339f * r + 0.1191920f * g + 0.9503041f * b) / 1.08883f;

    float fx = labF(X);
    float fy = labF(Y);
    float fz = labF(Z);
    return {116.0f * fy - 16.0f, 500.0f * (fx - fy), 200.0f * (fy - fz)};
}

RGBf labToLinearSRGB(const Labf& lab) {
    float fy = (lab.L + 16.0f) / 116.0f;
    float fx = fy + lab.a / 500.0f;
    float fz = fy - lab.b / 200.0f;
    float X = 0.95047f * labInvF(fx);
    float Y = labInvF(fy);
    float Z = 1.08883f * labInvF(fz);

    return {
        std::max(0.0f,  3.2404542f * X - 1.5371385f * Y - 0.4985314f * Z),
        std::max(0.0f, -0.9692660f * X + 1.8760108f * Y + 0.0415560f * Z),
        std::max(0.0f,  0.0556434f * X - 0.2040259f * Y + 1.0572252f * Z)
    };
}

Labf linearRec2020ToLab(const RGBf& c) {
    float r = std::max(0.0f, c.r);
    float g = std::max(0.0f, c.g);
    float b = std::max(0.0f, c.b);
    float X = (0.6369580f * r + 0.1446169f * g + 0.1688810f * b) / 0.95047f;
    float Y = (0.2627002f * r + 0.6779981f * g + 0.0593017f * b);
    float Z = (0.0000000f * r + 0.0280727f * g + 1.0609851f * b) / 1.08883f;
    float fx = labF(X);
    float fy = labF(Y);
    float fz = labF(Z);
    return {116.0f * fy - 16.0f, 500.0f * (fx - fy), 200.0f * (fy - fz)};
}

RGBf labToLinearRec2020(const Labf& lab) {
    float fy = (lab.L + 16.0f) / 116.0f;
    float fx = fy + lab.a / 500.0f;
    float fz = fy - lab.b / 200.0f;
    float X = 0.95047f * labInvF(fx);
    float Y = labInvF(fy);
    float Z = 1.08883f * labInvF(fz);

    return {
        std::max(0.0f,  1.7166512f * X - 0.3556708f * Y - 0.2533663f * Z),
        std::max(0.0f, -0.6666844f * X + 1.6164812f * Y + 0.0157685f * Z),
        std::max(0.0f,  0.0176399f * X - 0.0427706f * Y + 0.9421031f * Z)
    };
}

HSLf rgbToHSL(const RGBf& c) {
    float r = std::clamp(c.r, 0.0f, 1.0f);
    float g = std::clamp(c.g, 0.0f, 1.0f);
    float b = std::clamp(c.b, 0.0f, 1.0f);
    float mx = std::max({r, g, b});
    float mn = std::min({r, g, b});
    float d = mx - mn;
    HSLf out;
    out.l = 0.5f * (mx + mn);
    if (d < 1e-6f) {
        out.h = 0.0f;
        out.s = 0.0f;
        return out;
    }
    out.s = (out.l > 0.5f) ? d / (2.0f - mx - mn) : d / (mx + mn);
    if (mx == r) {
        out.h = 60.0f * std::fmod(((g - b) / d) + 6.0f, 6.0f);
    } else if (mx == g) {
        out.h = 60.0f * (((b - r) / d) + 2.0f);
    } else {
        out.h = 60.0f * (((r - g) / d) + 4.0f);
    }
    if (out.h < 0.0f) out.h += 360.0f;
    return out;
}

RGBf hslToRGB(const HSLf& hsl) {
    float h = std::fmod(std::fmod(hsl.h, 360.0f) + 360.0f, 360.0f);
    float s = std::clamp(hsl.s, 0.0f, 1.0f);
    float l = std::clamp(hsl.l, 0.0f, 1.0f);
    if (s < 1e-6f) return {l, l, l};

    auto hue2rgb = [](float p, float q, float t) {
        if (t < 0.0f) t += 1.0f;
        if (t > 1.0f) t -= 1.0f;
        if (t < 1.0f / 6.0f) return p + (q - p) * 6.0f * t;
        if (t < 0.5f) return q;
        if (t < 2.0f / 3.0f) return p + (q - p) * (2.0f / 3.0f - t) * 6.0f;
        return p;
    };
    float q = (l < 0.5f) ? l * (1.0f + s) : l + s - l * s;
    float p = 2.0f * l - q;
    float hn = h / 360.0f;
    return {
        hue2rgb(p, q, hn + 1.0f / 3.0f),
        hue2rgb(p, q, hn),
        hue2rgb(p, q, hn - 1.0f / 3.0f)
    };
}

// Planckian locus RGB chromaticity approximation (Kang et al. / Tanner Helland smooth linear fit)
static RGBf kelvinToLinearRGB(float T) {
    T = std::clamp(T, 1800.0f, 20000.0f) / 100.0f;
    float r, g, b;
    if (T <= 66.0f) {
        r = 1.0f;
        g = std::clamp((99.4708025861f * std::log(T) - 161.1195681661f) / 255.0f, 0.0f, 1.0f);
        b = (T <= 19.0f) ? 0.0f
                         : std::clamp((138.5177312231f * std::log(T - 10.0f) - 305.0447927307f) / 255.0f, 0.0f, 1.0f);
    } else {
        r = std::clamp((329.698727446f * std::pow(T - 60.0f, -0.1332047592f)) / 255.0f, 0.0f, 1.0f);
        g = std::clamp((288.1221695283f * std::pow(T - 60.0f, -0.0755148492f)) / 255.0f, 0.0f, 1.0f);
        b = 1.0f;
    }
    return {std::max(0.05f, srgbToLinear(r)),
            std::max(0.05f, srgbToLinear(g)),
            std::max(0.05f, srgbToLinear(b))};
}

RGBf whiteBalanceMultipliers(float temperatureK, float tint, float refTempK) {
    RGBf ref = kelvinToLinearRGB(refTempK);
    RGBf cur = kelvinToLinearRGB(temperatureK);
    // Warming increases temperatureK -> boosts red, lowers blue (matching photography slider convention)
    float rMul = ref.r / cur.r;
    float gMul = ref.g / cur.g;
    float bMul = ref.b / cur.b;

    // Tint: positive = magenta (reduce green), negative = green (boost green)
    float tintFactor = std::pow(2.0f, -tint * 0.0055f);
    gMul *= tintFactor;

    // Normalize by luminance to avoid shifting exposure
    float lum = 0.2627f * rMul + 0.6780f * gMul + 0.0593f * bMul;
    if (lum > 1e-5f) {
        rMul /= lum;
        gMul /= lum;
        bMul /= lum;
    }
    return {rMul, gMul, bMul};
}

float CurveLUT::eval(float x) const {
    if (x <= 0.0f) return table.front();
    if (x >= 1.0f) return table.back();
    float pos = x * static_cast<float>(table.size() - 1);
    int idx = static_cast<int>(pos);
    float frac = pos - static_cast<float>(idx);
    int next = std::min(idx + 1, static_cast<int>(table.size() - 1));
    return table[idx] * (1.0f - frac) + table[next] * frac;
}

CurveLUT buildToneCurveLUT(const std::vector<std::pair<float, float>>& rawPoints) {
    CurveLUT lut;
    std::vector<std::pair<float, float>> pts = rawPoints;
    if (pts.size() < 2) {
        for (size_t i = 0; i < lut.table.size(); ++i) {
            lut.table[i] = static_cast<float>(i) / static_cast<float>(lut.table.size() - 1);
        }
        return lut;
    }

    std::sort(pts.begin(), pts.end(), [](const auto& a, const auto& b) { return a.first < b.first; });
    // Deduplicate close x coordinates
    std::vector<std::pair<float, float>> p;
    for (const auto& pt : pts) {
        if (p.empty() || pt.first - p.back().first > 1e-4f) {
            p.push_back({std::clamp(pt.first, 0.0f, 1.0f), std::clamp(pt.second, 0.0f, 1.0f)});
        } else {
            p.back().second = std::clamp(pt.second, 0.0f, 1.0f);
        }
    }
    const size_t n = p.size();
    if (n < 2) {
        lut.table.fill(p[0].second);
        return lut;
    }

    // Fritsch-Carlson monotone cubic Hermite interpolation (never overshoots!)
    std::vector<float> h(n - 1), delta(n - 1), m(n, 0.0f);
    for (size_t i = 0; i < n - 1; ++i) {
        h[i] = p[i + 1].first - p[i].first;
        delta[i] = (p[i + 1].second - p[i].second) / std::max(1e-6f, h[i]);
    }
    m[0] = delta[0];
    m[n - 1] = delta[n - 2];
    for (size_t i = 1; i < n - 1; ++i) {
        if (delta[i - 1] * delta[i] <= 0.0f) {
            m[i] = 0.0f;
        } else {
            m[i] = 0.5f * (delta[i - 1] + delta[i]);
        }
    }
    for (size_t i = 0; i < n - 1; ++i) {
        if (std::fabs(delta[i]) < 1e-6f) {
            m[i] = 0.0f;
            m[i + 1] = 0.0f;
        } else {
            float alpha = m[i] / delta[i];
            float beta = m[i + 1] / delta[i];
            float s2 = alpha * alpha + beta * beta;
            if (s2 > 9.0f) {
                float tau = 3.0f / std::sqrt(s2);
                m[i] = tau * alpha * delta[i];
                m[i + 1] = tau * beta * delta[i];
            }
        }
    }

    size_t seg = 0;
    for (size_t i = 0; i < lut.table.size(); ++i) {
        float x = static_cast<float>(i) / static_cast<float>(lut.table.size() - 1);
        if (x <= p.front().first) {
            lut.table[i] = p.front().second;
            continue;
        }
        if (x >= p.back().first) {
            lut.table[i] = p.back().second;
            continue;
        }
        while (seg + 1 < n - 1 && x > p[seg + 1].first) ++seg;
        float t = (x - p[seg].first) / std::max(1e-6f, h[seg]);
        float t2 = t * t;
        float t3 = t2 * t;
        float h00 = 2.0f * t3 - 3.0f * t2 + 1.0f;
        float h10 = t3 - 2.0f * t2 + t;
        float h01 = -2.0f * t3 + 3.0f * t2;
        float h11 = t3 - t2;
        float y = h00 * p[seg].second + h10 * h[seg] * m[seg]
                + h01 * p[seg + 1].second + h11 * h[seg] * m[seg + 1];
        lut.table[i] = std::clamp(y, 0.0f, 1.0f);
    }
    return lut;
}

bool CubeLUT3D::loadFromFile(const std::string& path) {
    size_ = 0;
    data_.clear();
    std::ifstream in(path);
    if (!in.is_open()) return false;

    std::string line;
    while (std::getline(in, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::istringstream iss(line);
        std::string tok;
        iss >> tok;
        if (tok == "LUT_3D_SIZE") {
            iss >> size_;
            if (size_ < 2 || size_ > 129) return false;
            data_.reserve(static_cast<size_t>(size_) * size_ * size_);
        } else if (tok == "DOMAIN_MIN") {
            iss >> domainMin_.r >> domainMin_.g >> domainMin_.b;
        } else if (tok == "DOMAIN_MAX") {
            iss >> domainMax_.r >> domainMax_.g >> domainMax_.b;
        } else if (tok == "TITLE" || tok == "LUT_1D_SIZE") {
            continue;
        } else {
            try {
                float r = std::stof(tok);
                float g = 0.0f, b = 0.0f;
                if (iss >> g >> b) {
                    data_.push_back({r, g, b});
                }
            } catch (...) {
            }
        }
    }
    return size_ > 1 && data_.size() == static_cast<size_t>(size_) * size_ * size_;
}

RGBf CubeLUT3D::evaluate(const RGBf& in) const {
    if (!valid()) return in;
    auto norm = [](float v, float mn, float mx) {
        return std::clamp((v - mn) / std::max(1e-6f, mx - mn), 0.0f, 1.0f);
    };
    float rn = norm(in.r, domainMin_.r, domainMax_.r) * (size_ - 1);
    float gn = norm(in.g, domainMin_.g, domainMax_.g) * (size_ - 1);
    float bn = norm(in.b, domainMin_.b, domainMax_.b) * (size_ - 1);

    int r0 = std::min(static_cast<int>(rn), size_ - 1);
    int g0 = std::min(static_cast<int>(gn), size_ - 1);
    int b0 = std::min(static_cast<int>(bn), size_ - 1);
    int r1 = std::min(r0 + 1, size_ - 1);
    int g1 = std::min(g0 + 1, size_ - 1);
    int b1 = std::min(b0 + 1, size_ - 1);

    float dr = rn - r0, dg = gn - g0, db = bn - b0;
    auto at = [&](int r, int g, int b) -> const RGBf& {
        return data_[(static_cast<size_t>(b) * size_ + g) * size_ + r];
    };

    auto lerp = [](const RGBf& a, const RGBf& b, float t) -> RGBf {
        return {a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t};
    };

    RGBf c00 = lerp(at(r0, g0, b0), at(r1, g0, b0), dr);
    RGBf c10 = lerp(at(r0, g1, b0), at(r1, g1, b0), dr);
    RGBf c01 = lerp(at(r0, g0, b1), at(r1, g0, b1), dr);
    RGBf c11 = lerp(at(r0, g1, b1), at(r1, g1, b1), dr);
    RGBf c0 = lerp(c00, c10, dg);
    RGBf c1 = lerp(c01, c11, dg);
    return lerp(c0, c1, db);
}

void applySoftProofICC(ImageBuffer& img, ColorSpace targetSpace) {
    if (img.empty()) return;
#ifdef PH_HAVE_LCMS2
    // LittleCMS2 gamut clamping & intent simulation for soft-proofing
    cmsCIExyY d65{0.3127, 0.3290, 1.0};
    cmsCIExyYTRIPLE rec2020Prim = {{0.708, 0.292, 1.0}, {0.170, 0.797, 1.0}, {0.131, 0.046, 1.0}};
    cmsCIExyYTRIPLE p3Prim      = {{0.680, 0.320, 1.0}, {0.265, 0.690, 1.0}, {0.150, 0.060, 1.0}};
    cmsCIExyYTRIPLE widePrintPrim   = {{0.640, 0.330, 1.0}, {0.210, 0.710, 1.0}, {0.150, 0.060, 1.0}};
    cmsToneCurve* linearCurve = cmsBuildGamma(nullptr, 1.0);
    cmsToneCurve* linCurves[3] = {linearCurve, linearCurve, linearCurve};

    cmsHPROFILE srcProf = cmsCreateRGBProfile(&d65, &rec2020Prim, linCurves);
    cmsHPROFILE dstProf = nullptr;
    if (targetSpace == ColorSpace::DisplayP3) {
        dstProf = cmsCreateRGBProfile(&d65, &p3Prim, linCurves);
    } else if (targetSpace == ColorSpace::WidePrintRGB) {
        dstProf = cmsCreateRGBProfile(&d65, &widePrintPrim, linCurves);
    } else {
        dstProf = cmsCreate_sRGBProfile();
    }

    if (srcProf && dstProf) {
        cmsHTRANSFORM fwd = cmsCreateTransform(srcProf, TYPE_RGB_FLT, dstProf, TYPE_RGB_FLT,
                                               INTENT_RELATIVE_COLORIMETRIC, cmsFLAGS_BLACKPOINTCOMPENSATION);
        cmsHTRANSFORM rev = cmsCreateTransform(dstProf, TYPE_RGB_FLT, srcProf, TYPE_RGB_FLT,
                                               INTENT_RELATIVE_COLORIMETRIC, 0);
        if (fwd && rev) {
            std::vector<float> tmp(img.pixelCount() * 3);
            for (int y = 0; y < img.height(); ++y) {
                for (int x = 0; x < img.width(); ++x) {
                    const float* p = img.pixel(x, y);
                    size_t i = (static_cast<size_t>(y) * img.width() + x) * 3;
                    tmp[i] = p[0]; tmp[i + 1] = p[1]; tmp[i + 2] = p[2];
                }
            }
            cmsDoTransform(fwd, tmp.data(), tmp.data(), static_cast<cmsUInt32Number>(img.pixelCount()));
            for (float& v : tmp) v = std::clamp(v, 0.0f, 1.0f);
            cmsDoTransform(rev, tmp.data(), tmp.data(), static_cast<cmsUInt32Number>(img.pixelCount()));
            for (int y = 0; y < img.height(); ++y) {
                for (int x = 0; x < img.width(); ++x) {
                    size_t i = (static_cast<size_t>(y) * img.width() + x) * 3;
                    img.setRGB(x, y, {tmp[i], tmp[i + 1], tmp[i + 2]});
                }
            }
        }
        if (fwd) cmsDeleteTransform(fwd);
        if (rev) cmsDeleteTransform(rev);
    }
    if (srcProf) cmsCloseProfile(srcProf);
    if (dstProf) cmsCloseProfile(dstProf);
    cmsFreeToneCurve(linearCurve);
#else
    // Analytic gamut clipping fallback
    for (int y = 0; y < img.height(); ++y) {
        for (int x = 0; x < img.width(); ++x) {
            RGBf c = img.getRGB(x, y);
            RGBf s = linearRec2020ToSRGB(c);
            s.r = std::clamp(s.r, 0.0f, 1.0f);
            s.g = std::clamp(s.g, 0.0f, 1.0f);
            s.b = std::clamp(s.b, 0.0f, 1.0f);
            img.setRGB(x, y, linearSRGBToRec2020(s));
        }
    }
#endif
}

} // namespace ph
