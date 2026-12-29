#include "kuvahaus/types.hpp"
#include "kuvahaus/color_science.hpp"

#include <cmath>
#include <cstring>

namespace ph {

ImageBuffer::ImageBuffer(int width, int height)
    : width_(std::max(0, width)), height_(std::max(0, height)) {
    if (width_ > 0 && height_ > 0) {
        data_.assign(static_cast<size_t>(width_) * height_ * 4, 0.0f);
        for (size_t i = 3; i < data_.size(); i += 4) {
            data_[i] = 1.0f;
        }
    }
}

RGBf ImageBuffer::sampleBilinear(float fx, float fy) const {
    if (empty()) return {0.0f, 0.0f, 0.0f};
    fx = std::clamp(fx, 0.0f, static_cast<float>(width_ - 1));
    fy = std::clamp(fy, 0.0f, static_cast<float>(height_ - 1));

    int x0 = static_cast<int>(std::floor(fx));
    int y0 = static_cast<int>(std::floor(fy));
    int x1 = std::min(x0 + 1, width_ - 1);
    int y1 = std::min(y0 + 1, height_ - 1);

    float tx = fx - static_cast<float>(x0);
    float ty = fy - static_cast<float>(y0);

    const float* p00 = pixel(x0, y0);
    const float* p10 = pixel(x1, y0);
    const float* p01 = pixel(x0, y1);
    const float* p11 = pixel(x1, y1);

    float w00 = (1.0f - tx) * (1.0f - ty);
    float w10 = tx * (1.0f - ty);
    float w01 = (1.0f - tx) * ty;
    float w11 = tx * ty;

    return {
        p00[0] * w00 + p10[0] * w10 + p01[0] * w01 + p11[0] * w11,
        p00[1] * w00 + p10[1] * w10 + p01[1] * w01 + p11[1] * w11,
        p00[2] * w00 + p10[2] * w10 + p01[2] * w01 + p11[2] * w11
    };
}

static inline float cubicWeight(float x) {
    // Catmull-Rom spline (a = -0.5)
    x = std::fabs(x);
    if (x < 1.0f) {
        return (1.5f * x - 2.5f) * x * x + 1.0f;
    } else if (x < 2.0f) {
        return ((-0.5f * x + 2.5f) * x - 4.0f) * x + 2.0f;
    }
    return 0.0f;
}

RGBf ImageBuffer::sampleBicubic(float fx, float fy) const {
    if (empty()) return {0.0f, 0.0f, 0.0f};
    int ix = static_cast<int>(std::floor(fx));
    int iy = static_cast<int>(std::floor(fy));
    float dx = fx - static_cast<float>(ix);
    float dy = fy - static_cast<float>(iy);

    float wx[4], wy[4];
    for (int i = 0; i < 4; ++i) {
        wx[i] = cubicWeight(dx - static_cast<float>(i - 1));
        wy[i] = cubicWeight(dy - static_cast<float>(i - 1));
    }

    RGBf acc{0.0f, 0.0f, 0.0f};
    float wSum = 0.0f;
    for (int j = 0; j < 4; ++j) {
        int sy = std::clamp(iy + j - 1, 0, height_ - 1);
        for (int i = 0; i < 4; ++i) {
            int sx = std::clamp(ix + i - 1, 0, width_ - 1);
            float w = wx[i] * wy[j];
            const float* p = pixel(sx, sy);
            acc.r += p[0] * w;
            acc.g += p[1] * w;
            acc.b += p[2] * w;
            wSum += w;
        }
    }
    if (wSum > 1e-6f) {
        acc.r /= wSum;
        acc.g /= wSum;
        acc.b /= wSum;
    }
    return {std::max(0.0f, acc.r), std::max(0.0f, acc.g), std::max(0.0f, acc.b)};
}

ImageBuffer ImageBuffer::clone() const {
    return *this;
}

static inline float lanczos3(float x) {
    x = std::fabs(x);
    if (x < 1e-6f) return 1.0f;
    if (x >= 3.0f) return 0.0f;
    constexpr float pi = 3.14159265358979323846f;
    float pix = pi * x;
    return (std::sin(pix) / pix) * (std::sin(pix / 3.0f) / (pix / 3.0f));
}

ImageBuffer ImageBuffer::resize(int newWidth, int newHeight) const {
    if (empty() || newWidth <= 0 || newHeight <= 0) return {};
    if (newWidth == width_ && newHeight == height_) return clone();

    // Two-pass separable Lanczos3 resize (sharp & clean for downscaling and upscaling)
    ImageBuffer tmp(newWidth, height_);
    tmp.colorSpace = colorSpace;
    tmp.metadata = metadata;

    float scaleX = static_cast<float>(width_) / static_cast<float>(newWidth);
    float supportX = 3.0f * std::max(1.0f, scaleX);

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < height_; ++y) {
        for (int x = 0; x < newWidth; ++x) {
            float center = (x + 0.5f) * scaleX - 0.5f;
            int left = std::max(0, static_cast<int>(std::floor(center - supportX)));
            int right = std::min(width_ - 1, static_cast<int>(std::ceil(center + supportX)));
            float r = 0.0f, g = 0.0f, b = 0.0f, wsum = 0.0f;
            float invFilter = 1.0f / std::max(1.0f, scaleX);
            for (int sx = left; sx <= right; ++sx) {
                float w = lanczos3((sx - center) * invFilter);
                const float* p = pixel(sx, y);
                r += p[0] * w;
                g += p[1] * w;
                b += p[2] * w;
                wsum += w;
            }
            if (wsum > 1e-6f) {
                tmp.setRGB(x, y, {std::max(0.0f, r / wsum), std::max(0.0f, g / wsum), std::max(0.0f, b / wsum)});
            }
        }
    }

    ImageBuffer out(newWidth, newHeight);
    out.colorSpace = colorSpace;
    out.metadata = metadata;

    float scaleY = static_cast<float>(height_) / static_cast<float>(newHeight);
    float supportY = 3.0f * std::max(1.0f, scaleY);

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < newHeight; ++y) {
        float center = (y + 0.5f) * scaleY - 0.5f;
        int top = std::max(0, static_cast<int>(std::floor(center - supportY)));
        int bottom = std::min(height_ - 1, static_cast<int>(std::ceil(center + supportY)));
        float invFilter = 1.0f / std::max(1.0f, scaleY);
        for (int x = 0; x < newWidth; ++x) {
            float r = 0.0f, g = 0.0f, b = 0.0f, wsum = 0.0f;
            for (int sy = top; sy <= bottom; ++sy) {
                float w = lanczos3((sy - center) * invFilter);
                const float* p = tmp.pixel(x, sy);
                r += p[0] * w;
                g += p[1] * w;
                b += p[2] * w;
                wsum += w;
            }
            if (wsum > 1e-6f) {
                out.setRGB(x, y, {std::max(0.0f, r / wsum), std::max(0.0f, g / wsum), std::max(0.0f, b / wsum)});
            }
        }
    }
    return out;
}

ImageBuffer ImageBuffer::makePreview(int maxDimension) const {
    if (empty()) return {};
    int longest = std::max(width_, height_);
    if (longest <= maxDimension) return clone();
    float scale = static_cast<float>(maxDimension) / static_cast<float>(longest);
    int nw = std::max(1, static_cast<int>(std::round(width_ * scale)));
    int nh = std::max(1, static_cast<int>(std::round(height_ * scale)));
    return resize(nw, nh);
}

std::vector<uint8_t> ImageBuffer::toSRGB8RGBA(bool highlightClipOverlay,
                                              bool shadowClipOverlay,
                                              int highlightZone) const {
    std::vector<uint8_t> out(pixelCount() * 4, 255);
    if (empty()) return out;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < height_; ++y) {
        for (int x = 0; x < width_; ++x) {
            const float* src = pixel(x, y);
            RGBf lin{src[0], src[1], src[2]};
            RGBf srgbLin = (colorSpace == ColorSpace::LinearRec2020)
                ? linearRec2020ToSRGB(lin)
                : lin;

            bool isHighlightClip = (srgbLin.r >= 0.995f || srgbLin.g >= 0.995f || srgbLin.b >= 0.995f);
            bool isShadowClip = (srgbLin.r <= 0.0005f && srgbLin.g <= 0.0005f && srgbLin.b <= 0.0005f);

            float r = linearToSrgb(std::clamp(srgbLin.r, 0.0f, 1.0f));
            float g = linearToSrgb(std::clamp(srgbLin.g, 0.0f, 1.0f));
            float b = linearToSrgb(std::clamp(srgbLin.b, 0.0f, 1.0f));

            size_t idx = (static_cast<size_t>(y) * width_ + x) * 4;

            if (highlightZone >= 0 && highlightZone <= 10) {
                float lum = 0.2126f * r + 0.7152f * g + 0.0722f * b;
                int z = std::clamp(static_cast<int>(std::floor(lum * 10.999f)), 0, 10);
                if (z == highlightZone) {
                    // Subtle diagonal hatching highlight for MonoLab Zone System preview
                    bool hatch = ((x + y) % 6) < 2;
                    if (hatch) {
                        r = 1.0f; g = 0.28f; b = 0.15f;
                    } else {
                        r = std::min(1.0f, r * 0.65f + 0.35f);
                        g = g * 0.65f;
                        b = b * 0.65f;
                    }
                }
            } else if (highlightClipOverlay && isHighlightClip) {
                r = 1.0f; g = 0.15f; b = 0.15f;
            } else if (shadowClipOverlay && isShadowClip) {
                r = 0.12f; g = 0.45f; b = 1.0f;
            }

            out[idx + 0] = static_cast<uint8_t>(std::clamp(r * 255.0f + 0.5f, 0.0f, 255.0f));
            out[idx + 1] = static_cast<uint8_t>(std::clamp(g * 255.0f + 0.5f, 0.0f, 255.0f));
            out[idx + 2] = static_cast<uint8_t>(std::clamp(b * 255.0f + 0.5f, 0.0f, 255.0f));
            out[idx + 3] = 255;
        }
    }
    return out;
}

std::vector<uint16_t> ImageBuffer::toSRGB16RGB() const {
    std::vector<uint16_t> out(pixelCount() * 3, 0);
    if (empty()) return out;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < height_; ++y) {
        for (int x = 0; x < width_; ++x) {
            const float* src = pixel(x, y);
            RGBf lin{src[0], src[1], src[2]};
            RGBf srgbLin = (colorSpace == ColorSpace::LinearRec2020)
                ? linearRec2020ToSRGB(lin)
                : lin;
            float r = linearToSrgb(std::clamp(srgbLin.r, 0.0f, 1.0f));
            float g = linearToSrgb(std::clamp(srgbLin.g, 0.0f, 1.0f));
            float b = linearToSrgb(std::clamp(srgbLin.b, 0.0f, 1.0f));
            size_t idx = (static_cast<size_t>(y) * width_ + x) * 3;
            out[idx + 0] = static_cast<uint16_t>(std::clamp(r * 65535.0f + 0.5f, 0.0f, 65535.0f));
            out[idx + 1] = static_cast<uint16_t>(std::clamp(g * 65535.0f + 0.5f, 0.0f, 65535.0f));
            out[idx + 2] = static_cast<uint16_t>(std::clamp(b * 65535.0f + 0.5f, 0.0f, 65535.0f));
        }
    }
    return out;
}

HistogramData ImageBuffer::computeHistogram() const {
    HistogramData h{};
    if (empty()) return h;

    uint64_t hiClip = 0;
    uint64_t shClip = 0;
    std::array<uint64_t, 11> zones{};

    int step = std::max(1, static_cast<int>(std::sqrt(static_cast<double>(pixelCount()) / 120000.0)));
    uint64_t sampled = 0;

    for (int y = 0; y < height_; y += step) {
        for (int x = 0; x < width_; x += step) {
            const float* src = pixel(x, y);
            RGBf srgbLin = (colorSpace == ColorSpace::LinearRec2020)
                ? linearRec2020ToSRGB({src[0], src[1], src[2]})
                : RGBf{src[0], src[1], src[2]};

            if (srgbLin.r >= 0.995f || srgbLin.g >= 0.995f || srgbLin.b >= 0.995f) ++hiClip;
            if (srgbLin.r <= 0.0005f && srgbLin.g <= 0.0005f && srgbLin.b <= 0.0005f) ++shClip;

            float r = linearToSrgb(std::clamp(srgbLin.r, 0.0f, 1.0f));
            float g = linearToSrgb(std::clamp(srgbLin.g, 0.0f, 1.0f));
            float b = linearToSrgb(std::clamp(srgbLin.b, 0.0f, 1.0f));
            float l = 0.2126f * r + 0.7152f * g + 0.0722f * b;

            int ir = std::clamp(static_cast<int>(r * 255.0f), 0, 255);
            int ig = std::clamp(static_cast<int>(g * 255.0f), 0, 255);
            int ib = std::clamp(static_cast<int>(b * 255.0f), 0, 255);
            int il = std::clamp(static_cast<int>(l * 255.0f), 0, 255);

            h.r[ir]++;
            h.g[ig]++;
            h.b[ib]++;
            h.luma[il]++;
            int z = std::clamp(static_cast<int>(l * 10.999f), 0, 10);
            zones[z]++;
            ++sampled;
        }
    }

    uint32_t maxC = 1;
    // Ignore extreme bins 0 and 255 when normalizing display height unless everything is clipped
    for (int i = 2; i < 254; ++i) {
        maxC = std::max({maxC, h.r[i], h.g[i], h.b[i], h.luma[i]});
    }
    if (maxC <= 1) {
        for (int i = 0; i < 256; ++i) {
            maxC = std::max({maxC, h.r[i], h.g[i], h.b[i], h.luma[i]});
        }
    }
    h.maxCount = maxC;
    if (sampled > 0) {
        h.clippedHighlightsPct = 100.0f * static_cast<float>(hiClip) / static_cast<float>(sampled);
        h.clippedShadowsPct = 100.0f * static_cast<float>(shClip) / static_cast<float>(sampled);
        for (int z = 0; z < 11; ++z) {
            h.zoneDistribution[z] = 100.0f * static_cast<float>(zones[z]) / static_cast<float>(sampled);
        }
    }
    return h;
}

// High-dynamic-range synthetic photographic test scene (Alpine Golden Hour / Architectural / Color Chart)
ImageBuffer generateTestScene(int width, int height, int sceneIndex) {
    ImageBuffer img(width, height);
    img.colorSpace = ColorSpace::LinearRec2020;
    img.metadata.fileName = (sceneIndex == 0) ? "Alpine_GoldenHour_RAW.dng"
                          : (sceneIndex == 1) ? "Cathedral_Architecture.dng"
                          : "ColorChecker_Studio.dng";
    img.metadata.cameraMake = "KuvaHaus Virtual";
    img.metadata.cameraModel = "KH-FullFrame 45MP";
    img.metadata.lensModel = "24-70mm f/2.8 Reference";
    img.metadata.focalLengthMm = (sceneIndex == 1) ? 24.0f : 35.0f;
    img.metadata.apertureF = 4.0f;
    img.metadata.shutterSpeedSec = 1.0f / 250.0f;
    img.metadata.iso = 400;
    img.metadata.isRaw = true;
    img.metadata.rawWidth = width;
    img.metadata.rawHeight = height;

    auto hash2 = [](int x, int y) -> float {
        uint32_t h = static_cast<uint32_t>(x * 374761393u + y * 668265263u);
        h = (h ^ (h >> 13)) * 1274126177u;
        return static_cast<float>(h & 0xFFFFu) / 65535.0f;
    };

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < height; ++y) {
        float v = static_cast<float>(y) / static_cast<float>(height - 1);
        for (int x = 0; x < width; ++x) {
            float u = static_cast<float>(x) / static_cast<float>(width - 1);
            RGBf srgb{0.0f, 0.0f, 0.0f};

            if (sceneIndex == 1) {
                // Architectural scene with strong verticals & subtle keystone for Perspective Geometry testing
                float skyT = std::clamp(v * 1.4f, 0.0f, 1.0f);
                srgb = {0.14f + 0.35f * skyT, 0.28f + 0.38f * skyT, 0.65f + 0.25f * skyT};
                // Converging building facade
                float taper = 0.09f * (1.0f - v);
                if (u > 0.22f + taper && u < 0.78f - taper && v > 0.14f) {
                    float bu = (u - (0.22f + taper)) / (0.56f - 2.0f * taper);
                    float bv = (v - 0.14f) / 0.86f;
                    // Stone facade with window grid
                    bool col = std::fmod(bu * 7.0f, 1.0f) < 0.18f || std::fmod(bu * 7.0f, 1.0f) > 0.82f;
                    bool floorLine = std::fmod(bv * 9.0f, 1.0f) < 0.14f;
                    if (col || floorLine) {
                        float shade = 0.42f + 0.22f * bu;
                        srgb = {shade * 1.05f, shade * 0.96f, shade * 0.84f};
                    } else {
                        // Reflective warm/cool glass windows
                        srgb = {0.06f + 0.12f * (1.0f - bv), 0.12f + 0.15f * bv, 0.24f + 0.18f * (1.0f - bv)};
                    }
                }
                if (v > 0.84f) {
                    srgb = {0.10f, 0.10f, 0.11f}; // Foreground plaza
                }
            } else {
                // Alpine Golden Hour Landscape (rich dynamic range, sky, sun, mountains, lake, foliage)
                float sunX = 0.72f, sunY = 0.28f;
                float dx = (u - sunX) * (static_cast<float>(width) / height);
                float dy = v - sunY;
                float sunDist = std::sqrt(dx * dx + dy * dy);

                // Sky gradient with warm sunset horizon and deep zenith blue
                float hor = std::pow(std::clamp(v / 0.56f, 0.0f, 1.0f), 1.6f);
                srgb.r = 0.05f + 0.82f * hor;
                srgb.g = 0.14f + 0.42f * hor;
                srgb.b = 0.45f * (1.0f - 0.55f * hor) + 0.16f * hor;

                // Solar glow & HDR disc (exceeds 1.0 linearly to test highlight recovery!)
                float glow = std::exp(-sunDist * 5.2f);
                srgb.r += 1.45f * glow;
                srgb.g += 0.92f * glow;
                srgb.b += 0.35f * glow;
                if (sunDist < 0.032f) {
                    srgb.r += 1.8f; srgb.g += 1.5f; srgb.b += 1.1f;
                }

                // Soft atmospheric clouds
                float cloud = 0.5f + 0.5f * std::sin(u * 14.0f + std::sin(v * 18.0f)) * std::cos(v * 22.0f + u * 6.0f);
                if (v < 0.48f && cloud > 0.62f) {
                    float cf = (cloud - 0.62f) * 1.4f * (1.0f - v / 0.5f);
                    srgb.r = srgb.r * (1.0f - cf) + 0.95f * cf;
                    srgb.g = srgb.g * (1.0f - cf) + 0.76f * cf;
                    srgb.b = srgb.b * (1.0f - cf) + 0.62f * cf;
                }

                // Distant jagged alpine peaks (with atmospheric haze for Atmospheric Dehaze testing!)
                float ridgeFar = 0.48f - 0.15f * std::fabs(std::sin(u * 5.8f + 0.6f))
                                       - 0.05f * std::sin(u * 19.0f)
                                       - 0.02f * std::cos(u * 43.0f);
                if (v > ridgeFar) {
                    float snow = std::clamp((0.42f - v) * 9.0f + 0.35f * std::sin(u * 31.0f), 0.0f, 1.0f);
                    RGBf rock{0.10f, 0.13f, 0.22f};
                    RGBf snowC{0.78f, 0.72f, 0.68f};
                    srgb = rock * (1.0f - snow) + snowC * snow;
                    // Atmospheric perspective haze
                    srgb = srgb * 0.78f + RGBf{0.34f, 0.36f, 0.46f} * 0.22f;
                }

                // Closer forested ridge (rich greens & shadow detail for Adaptive Lighting / Shadows!)
                float ridgeNear = 0.56f - 0.09f * std::sin(u * 4.2f + 1.4f)
                                        - 0.03f * std::sin(u * 27.0f);
                if (v > ridgeNear && v < 0.64f) {
                    float tex = 0.75f + 0.25f * std::sin(u * 140.0f) * std::cos(v * 90.0f);
                    srgb = {0.035f * tex, 0.095f * tex, 0.045f * tex};
                }

                // Alpine Lake reflection (v >= 0.64)
                if (v >= 0.64f) {
                    float t = (v - 0.64f) / 0.36f;
                    float ripple = std::sin(v * 210.0f + u * 25.0f) * 0.015f;
                    float sunRefl = std::exp(-std::fabs(u - sunX + ripple) * 14.0f) * (0.4f + 0.6f * t);
                    srgb = {
                        0.04f + 0.38f * (1.0f - t) + 0.95f * sunRefl,
                        0.09f + 0.24f * (1.0f - t) + 0.55f * sunRefl,
                        0.16f + 0.22f * (1.0f - t) + 0.18f * sunRefl
                    };
                }

                // Foreground wildflower bank (bottom-left colorful accents for HSL & ChromaPoint testing!)
                float bankY = 0.78f + 0.14f * u + 0.025f * std::sin(u * 18.0f);
                if (v > bankY) {
                    float grass = 0.65f + 0.35f * hash2(x / 2, y / 2);
                    srgb = {0.06f * grass, 0.14f * grass, 0.04f * grass};
                    float flower = hash2(x / 6, y / 6);
                    if (flower > 0.965f) {
                        srgb = {0.88f, 0.16f, 0.12f}; // Crimson poppy
                    } else if (flower > 0.935f) {
                        srgb = {0.95f, 0.72f, 0.08f}; // Golden marigold
                    }
                }
            }

            // Subtle simulated high-ISO sensor noise so RawLab/NoiseLab denoiser has realistic signal
            float n = (hash2(x, y) - 0.5f) * 0.018f;
            srgb.r = std::max(0.0f, srgb.r + n);
            srgb.g = std::max(0.0f, srgb.g + n * 0.8f);
            srgb.b = std::max(0.0f, srgb.b + n * 1.15f);

            img.setRGB(x, y, linearSRGBToRec2020(srgb));
        }
    }

    return img;
}

} // namespace ph
