#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <string>
#include <vector>

namespace ph {

struct RGBf {
    float r = 0.0f;
    float g = 0.0f;
    float b = 0.0f;

    RGBf operator+(const RGBf& o) const { return {r + o.r, g + o.g, b + o.b}; }
    RGBf operator-(const RGBf& o) const { return {r - o.r, g - o.g, b - o.b}; }
    RGBf operator*(float s) const { return {r * s, g * s, b * s}; }
    RGBf operator*(const RGBf& o) const { return {r * o.r, g * o.g, b * o.b}; }
    RGBf& operator+=(const RGBf& o) { r += o.r; g += o.g; b += o.b; return *this; }
};

struct Labf {
    float L = 0.0f; // 0..100
    float a = 0.0f; // ~-128..128
    float b = 0.0f; // ~-128..128
};

struct HSLf {
    float h = 0.0f; // 0..360
    float s = 0.0f; // 0..1
    float l = 0.0f; // 0..1
};

enum class ColorSpace {
    LinearSRGB = 0,
    LinearRec2020 = 1, // Wide-gamut default working space
    SRGB = 2,
    DisplayP3 = 3,
    WidePrintRGB = 4,
    Rec2020 = 5
};

enum class StudioPersona {
    Library = 0,
    RawLab = 1,
    Develop = 2,
    Analog = 3,
    Geometry = 4,
    FxStudio = 5,
    ArtsyIntel = 6,
    Export = 7
};

struct ImageMetadata {
    std::string filePath;
    std::string fileName;
    std::string cameraMake;
    std::string cameraModel;
    std::string lensModel;
    std::string dateTime;
    float focalLengthMm = 0.0f;
    float apertureF = 0.0f;
    float shutterSpeedSec = 0.0f;
    int iso = 0;
    int orientation = 1;
    int rawWidth = 0;
    int rawHeight = 0;
    bool isRaw = false;
    float cropFactor = 1.0f;
    std::array<float, 4> wbMultipliers = {1.0f, 1.0f, 1.0f, 1.0f};
    std::string copyright;
    std::string artist;
    std::string description;
    std::vector<std::string> keywords;
    int rating = 0; // 0..5
    int flag = 0;   // -1 reject, 0 none, +1 pick
    int colorLabel = 0; // 0 none, 1 red, 2 yellow, 3 green, 4 blue, 5 purple
};

struct HistogramData {
    std::array<uint32_t, 256> r{};
    std::array<uint32_t, 256> g{};
    std::array<uint32_t, 256> b{};
    std::array<uint32_t, 256> luma{};
    uint32_t maxCount = 1;
    float clippedHighlightsPct = 0.0f;
    float clippedShadowsPct = 0.0f;
    std::array<float, 11> zoneDistribution{}; // Zone 0..X percentages
};

/**
 * 32-bit floating-point RGBA linear image buffer.
 * Channels are stored interleaved [R, G, B, A] in scene-referred linear light.
 */
class ImageBuffer {
public:
    ImageBuffer() = default;
    ImageBuffer(int width, int height);

    int width() const { return width_; }
    int height() const { return height_; }
    bool empty() const { return width_ <= 0 || height_ <= 0 || data_.empty(); }
    size_t pixelCount() const { return static_cast<size_t>(width_) * static_cast<size_t>(height_); }

    float* data() { return data_.data(); }
    const float* data() const { return data_.data(); }

    float* pixel(int x, int y) {
        return &data_[(static_cast<size_t>(y) * width_ + x) * 4];
    }
    const float* pixel(int x, int y) const {
        return &data_[(static_cast<size_t>(y) * width_ + x) * 4];
    }

    RGBf getRGB(int x, int y) const {
        x = std::clamp(x, 0, width_ - 1);
        y = std::clamp(y, 0, height_ - 1);
        const float* p = pixel(x, y);
        return {p[0], p[1], p[2]};
    }

    void setRGB(int x, int y, const RGBf& c) {
        float* p = pixel(x, y);
        p[0] = c.r;
        p[1] = c.g;
        p[2] = c.b;
        p[3] = 1.0f;
    }

    RGBf sampleBilinear(float fx, float fy) const;
    RGBf sampleBicubic(float fx, float fy) const;

    ImageBuffer clone() const;
    ImageBuffer resize(int newWidth, int newHeight) const;
    ImageBuffer makePreview(int maxDimension) const;

    // 8-bit sRGB conversion for display & 8-bit export
    std::vector<uint8_t> toSRGB8RGBA(bool highlightClipOverlay = false,
                                     bool shadowClipOverlay = false,
                                     int highlightZone = -1) const;
    std::vector<uint16_t> toSRGB16RGB() const;

    HistogramData computeHistogram() const;

    ColorSpace colorSpace = ColorSpace::LinearRec2020;
    ImageMetadata metadata;

private:
    int width_ = 0;
    int height_ = 0;
    std::vector<float> data_;
};

// Built-in synthetic photographic test chart generator (for testing, calibration & demo mode)
ImageBuffer generateTestScene(int width = 1280, int height = 854, int sceneIndex = 0);

} // namespace ph
