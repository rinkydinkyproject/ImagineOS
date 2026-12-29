#pragma once

#include <array>
#include <string>
#include <vector>

#include "kuvahaus/types.hpp"

namespace ph {

// Exact sRGB electro-optical / opto-electrical transfer functions
float srgbToLinear(float c);
float linearToSrgb(float c);

// Rec.2020 <-> Linear sRGB chromaticity matrices (D65)
RGBf linearSRGBToRec2020(const RGBf& c);
RGBf linearRec2020ToSRGB(const RGBf& c);

// Linear Rec.2020 -> Display P3 / Wide Print RGB (D65) / Rec.2020 display encoding
RGBf linearWorkingToColorSpace(const RGBf& c, ColorSpace working, ColorSpace target);

// Luminance (Rec.2020 / Rec.709)
float luminanceRec2020(const RGBf& c);
float luminanceSRGB(const RGBf& c);

// CIELAB conversions (D65, working in Linear Rec.2020 or Linear sRGB)
Labf linearSRGBToLab(const RGBf& c);
RGBf labToLinearSRGB(const Labf& lab);
Labf linearRec2020ToLab(const RGBf& c);
RGBf labToLinearRec2020(const Labf& lab);

// HSL conversions (for 8-band HSL Color Wheel)
HSLf rgbToHSL(const RGBf& c);
RGBf hslToRGB(const HSLf& hsl);

// White Balance Bradford chromatic adaptation multipliers from Kelvin & Tint
RGBf whiteBalanceMultipliers(float temperatureK, float tint, float refTempK = 5500.0f);

// Smooth monotone cubic spline (Fritsch-Carlson) for Tone Curves
struct CurveLUT {
    std::array<float, 1024> table{};
    float eval(float x) const;
};
CurveLUT buildToneCurveLUT(const std::vector<std::pair<float, float>>& points);

// 3D .cube LUT loader and trilinear evaluator
class CubeLUT3D {
public:
    bool loadFromFile(const std::string& path);
    bool valid() const { return size_ > 0 && !data_.empty(); }
    RGBf evaluate(const RGBf& srgbIn) const;
    int size() const { return size_; }

private:
    int size_ = 0;
    RGBf domainMin_ = {0.0f, 0.0f, 0.0f};
    RGBf domainMax_ = {1.0f, 1.0f, 1.0f};
    std::vector<RGBf> data_;
};

// LittleCMS2 ICC transform wrapper (falls back to analytic matrices when LCMS2 absent)
void applySoftProofICC(ImageBuffer& img, ColorSpace targetSpace);

} // namespace ph
