#include "kuvahaus/engines.hpp"
#include "kuvahaus/color_science.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <vector>

namespace ph {

// 3x3 matrix helpers for planar projective homography
struct Mat3 {
    std::array<double, 9> m{1,0,0, 0,1,0, 0,0,1};
    double& at(int r, int c) { return m[r * 3 + c]; }
    double at(int r, int c) const { return m[r * 3 + c]; }

    Mat3 operator*(const Mat3& o) const {
        Mat3 r;
        r.m.fill(0.0);
        for (int i = 0; i < 3; ++i)
            for (int j = 0; j < 3; ++j)
                for (int k = 0; k < 3; ++k)
                    r.at(i, j) += at(i, k) * o.at(k, j);
        return r;
    }

    std::pair<double, double> map(double x, double y) const {
        double wx = at(0, 0) * x + at(0, 1) * y + at(0, 2);
        double wy = at(1, 0) * x + at(1, 1) * y + at(1, 2);
        double w  = at(2, 0) * x + at(2, 1) * y + at(2, 2);
        if (std::fabs(w) < 1e-9) w = (w >= 0.0) ? 1e-9 : -1e-9;
        return {wx / w, wy / w};
    }
};

// Solve 8x8 linear system (Gaussian elimination with partial pivoting) for 4-point quad homography
static bool computeQuadHomography(const std::array<std::array<float, 2>, 4>& dstQuad, Mat3& outH) {
    // Maps normalized rectangle [0,1]^2 -> source quad corners (inverse mapping for rendering)
    const double src[4][2] = {{0.0, 0.0}, {1.0, 0.0}, {1.0, 1.0}, {0.0, 1.0}};
    double A[8][9]{};
    for (int i = 0; i < 4; ++i) {
        double x = src[i][0], y = src[i][1];
        double u = dstQuad[i][0], v = dstQuad[i][1];
        int r0 = 2 * i, r1 = 2 * i + 1;
        A[r0][0] = x; A[r0][1] = y; A[r0][2] = 1.0;
        A[r0][6] = -u * x; A[r0][7] = -u * y; A[r0][8] = u;
        A[r1][3] = x; A[r1][4] = y; A[r1][5] = 1.0;
        A[r1][6] = -v * x; A[r1][7] = -v * y; A[r1][8] = v;
    }
    for (int col = 0; col < 8; ++col) {
        int piv = col;
        for (int r = col + 1; r < 8; ++r) {
            if (std::fabs(A[r][col]) > std::fabs(A[piv][col])) piv = r;
        }
        if (std::fabs(A[piv][col]) < 1e-10) return false;
        if (piv != col) {
            for (int j = col; j <= 8; ++j) std::swap(A[col][j], A[piv][j]);
        }
        double d = A[col][col];
        for (int j = col; j <= 8; ++j) A[col][j] /= d;
        for (int r = 0; r < 8; ++r) {
            if (r == col) continue;
            double f = A[r][col];
            for (int j = col; j <= 8; ++j) A[r][j] -= f * A[col][j];
        }
    }
    outH.m = {A[0][8], A[1][8], A[2][8], A[3][8], A[4][8], A[5][8], A[6][8], A[7][8], 1.0};
    return true;
}

// Auto-horizon angle estimator from dominant horizontal/vertical Sobel edge orientation
float estimateAutoHorizonAngle(const ImageBuffer& img) {
    if (img.empty()) return 0.0f;
    ImageBuffer small = img.makePreview(320);
    int w = small.width(), h = small.height();
    // Histogram over [-15, +15] degrees in 0.25-deg bins (121 bins)
    std::array<double, 121> hist{};
    for (int y = 2; y < h - 2; ++y) {
        for (int x = 2; x < w - 2; ++x) {
            float l00 = luminanceRec2020(small.getRGB(x - 1, y - 1));
            float l10 = luminanceRec2020(small.getRGB(x,     y - 1));
            float l20 = luminanceRec2020(small.getRGB(x + 1, y - 1));
            float l01 = luminanceRec2020(small.getRGB(x - 1, y));
            float l21 = luminanceRec2020(small.getRGB(x + 1, y));
            float l02 = luminanceRec2020(small.getRGB(x - 1, y + 1));
            float l12 = luminanceRec2020(small.getRGB(x,     y + 1));
            float l22 = luminanceRec2020(small.getRGB(x + 1, y + 1));
            float gx = (l20 + 2.0f * l21 + l22) - (l00 + 2.0f * l01 + l02);
            float gy = (l02 + 2.0f * l12 + l22) - (l00 + 2.0f * l10 + l20);
            float mag = std::sqrt(gx * gx + gy * gy);
            if (mag < 0.04f) continue;

            // Edge tangent angle relative to horizontal/vertical axes
            float angDeg = std::atan2(gy, gx) * 57.2957795f;
            // Fold into [-45, +45] distance from nearest cardinal axis
            float mod90 = std::fmod(angDeg + 360.0f + 45.0f, 90.0f) - 45.0f;
            if (std::fabs(mod90) <= 15.0f) {
                int bin = std::clamp(static_cast<int>(std::round((mod90 + 15.0f) * 4.0f)), 0, 120);
                hist[bin] += mag;
            }
        }
    }
    int bestBin = 60;
    double bestVal = 0.0;
    for (int i = 0; i < 121; ++i) {
        if (hist[i] > bestVal) {
            bestVal = hist[i];
            bestBin = i;
        }
    }
    return (static_cast<float>(bestBin) * 0.25f) - 15.0f;
}

// Bilinear evaluation of FlexGrid NxM control mesh offset at normalized (u, v)
static std::pair<float, float> sampleFlexGridOffset(const FlexGridMesh& mesh, float u, float v) {
    if (!mesh.enabled || mesh.cols < 2 || mesh.rows < 2 ||
        mesh.offsets.size() != static_cast<size_t>(mesh.cols * mesh.rows)) {
        return {0.0f, 0.0f};
    }
    float gx = std::clamp(u, 0.0f, 1.0f) * (mesh.cols - 1);
    float gy = std::clamp(v, 0.0f, 1.0f) * (mesh.rows - 1);
    int x0 = std::min(static_cast<int>(gx), mesh.cols - 2);
    int y0 = std::min(static_cast<int>(gy), mesh.rows - 2);
    float tx = gx - x0;
    float ty = gy - y0;
    // Smoothstep interpolation between control vertices for organic straight-line transitions
    tx = tx * tx * (3.0f - 2.0f * tx);
    ty = ty * ty * (3.0f - 2.0f * ty);

    auto at = [&](int cx, int cy) { return mesh.offsets[static_cast<size_t>(cy) * mesh.cols + cx]; };
    auto p00 = at(x0, y0), p10 = at(x0 + 1, y0), p01 = at(x0, y0 + 1), p11 = at(x0 + 1, y0 + 1);
    float dx = (p00[0] * (1 - tx) + p10[0] * tx) * (1 - ty) + (p01[0] * (1 - tx) + p11[0] * tx) * ty;
    float dy = (p00[1] * (1 - tx) + p10[1] * tx) * (1 - ty) + (p01[1] * (1 - tx) + p11[1] * tx) * ty;
    return {dx, dy};
}

// Clean-room Edge Projection Fix (Cylindrical/Panini/Stereographic wide-angle edge proportion recovery)
static std::pair<double, double> mapEdgeProjection(double nx, double ny, double aspect,
                                                      EdgeProjectionMode mode,
                                                      double strength, double fovDeg) {
    if (mode == EdgeProjectionMode::Off || strength <= 0.001) return {nx, ny};
    double halfFov = std::clamp(fovDeg, 30.0, 130.0) * 0.5 * (3.14159265358979 / 180.0);
    double f = 1.0 / std::tan(halfFov);

    // Centered coordinates in [-1, 1] scaled by aspect
    double cx = (nx - 0.5) * 2.0;
    double cy = (ny - 0.5) * 2.0;

    double sx = cx, sy = cy;
    if (mode == EdgeProjectionMode::HorizontalVertical) {
        // Panini / Cylindrical hybrid: pulls wide-angle stretched edges smoothly inward horizontally
        double theta = std::atan2(cx * aspect, f);
        double d = 0.65 * strength; // Panini projection parameter
        double paniniX = (1.0 + d) * std::sin(theta) / (d + std::cos(theta));
        double cylScale = (std::fabs(cx) > 1e-6) ? (paniniX / (cx * aspect / f)) : 1.0;
        // Blend between rectilinear and cylindrical/Panini mapping
        double rectX = cx;
        double mappedX = std::tan(theta * (1.0 - 0.35 * strength)) * f / aspect;
        sx = rectX * (1.0 - strength) + mappedX * strength;
        sy = cy * (1.0 + (cylScale - 1.0) * 0.15 * strength);
    } else {
        // Spherical / Stereographic radial edge compression (fixes diagonal corner stretching on portraits/groups)
        double r = std::sqrt(cx * cx + cy * cy);
        if (r > 1e-6) {
            double angle = std::atan(r / f);
            // Stereographic radial remap: r_src = 2 * f * tan(angle / 2) normalized to preserve center scale
            double rNew = r * (1.0 - strength * 0.22 * (angle * angle));
            double scale = rNew / r;
            sx = cx * scale;
            sy = cy * scale;
        }
    }
    return {sx * 0.5 + 0.5, sy * 0.5 + 0.5};
}

// Tilt-Shift Miniature Effect (variable-axis depth-of-field bokeh plane + micro-saturation pop)
static void applyMiniatureEffect(ImageBuffer& img, const GeometryParams& p, bool previewMode) {
    if (!p.miniatureEnabled || p.miniatureBlurStrength < 1.0f) return;
    int w = img.width(), h = img.height();
    ImageBuffer src = img.clone();

    float radAng = p.miniatureAngleDeg * 0.0174532925f;
    float sinA = std::sin(radAng);
    float cosA = std::cos(radAng);
    int maxBlurR = std::max(2, static_cast<int>(p.miniatureBlurStrength * (previewMode ? 0.10f : 0.18f)));
    float satBoost = 1.0f + p.miniatureSatBoost * 0.01f;

#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
    for (int y = 0; y < h; ++y) {
        float ny = static_cast<float>(y) / std::max(1, h - 1);
        for (int x = 0; x < w; ++x) {
            float nx = static_cast<float>(x) / std::max(1, w - 1);
            // Signed perpendicular distance from tilted focus line passing through (0.5, miniatureCenterY)
            float dist = std::fabs(-(nx - 0.5f) * sinA + (ny - p.miniatureCenterY) * cosA);
            float blurAmt = std::clamp((dist - p.miniatureBandWidth * 0.5f) / std::max(0.02f, p.miniatureFeather), 0.0f, 1.0f);
            blurAmt = blurAmt * blurAmt;

            RGBf c = src.getRGB(x, y);
            if (blurAmt > 0.02f) {
                int r = std::max(1, static_cast<int>(std::round(blurAmt * maxBlurR)));
                int step = std::max(1, r / 3);
                RGBf acc{0, 0, 0};
                int cnt = 0;
                for (int dy = -r; dy <= r; dy += step) {
                    int sy = std::clamp(y + dy, 0, h - 1);
                    for (int dx = -r; dx <= r; dx += step) {
                        if (dx * dx + dy * dy > r * r) continue;
                        int sx = std::clamp(x + dx, 0, w - 1);
                        acc += src.getRGB(sx, sy);
                        ++cnt;
                    }
                }
                if (cnt > 0) c = acc * (1.0f / cnt);
            }

            if (satBoost > 1.005f) {
                float l = luminanceRec2020(c);
                c = {std::max(0.0f, l + (c.r - l) * satBoost),
                     std::max(0.0f, l + (c.g - l) * satBoost),
                     std::max(0.0f, l + (c.b - l) * satBoost)};
            }
            img.setRGB(x, y, c);
        }
    }
}

void applyGeometryEngine(ImageBuffer& img, const GeometryParams& params, bool previewMode) {
    if (!params.enabled || img.empty()) return;

    // 1. Exact 90-degree rotations & flips (lossless pixel permutation)
    int rot = ((params.rotate90Steps % 4) + 4) % 4;
    if (rot != 0 || params.flipHorizontal || params.flipVertical) {
        int sw = img.width(), sh = img.height();
        int dw = (rot % 2 == 1) ? sh : sw;
        int dh = (rot % 2 == 1) ? sw : sh;
        ImageBuffer dst(dw, dh);
        dst.colorSpace = img.colorSpace;
        dst.metadata = img.metadata;

        for (int y = 0; y < sh; ++y) {
            for (int x = 0; x < sw; ++x) {
                int sx = params.flipHorizontal ? (sw - 1 - x) : x;
                int sy = params.flipVertical ? (sh - 1 - y) : y;
                int dx = sx, dy = sy;
                if (rot == 1) { dx = sh - 1 - sy; dy = sx; }
                else if (rot == 2) { dx = sw - 1 - sx; dy = sh - 1 - sy; }
                else if (rot == 3) { dx = sy; dy = sw - 1 - sx; }
                dst.setRGB(dx, dy, img.getRGB(x, y));
            }
        }
        img = std::move(dst);
    }

    // 2. Check if any continuous geometric warp is active
    bool hasRot = std::fabs(params.horizonAngleDeg) > 0.01f;
    bool hasKeystone = std::fabs(params.verticalKeystone) > 0.1f ||
                       std::fabs(params.horizontalKeystone) > 0.1f ||
                       std::fabs(params.aspectRatioComp) > 0.1f ||
                       params.useFourPointQuad;
    bool hasVolume = (params.volumeMode != EdgeProjectionMode::Off && params.volumeStrength > 0.5f);
    bool hasFlexGrid = params.flexGrid.enabled && !params.flexGrid.offsets.empty();

    if (hasRot || hasKeystone || hasVolume || hasFlexGrid) {
        int w = img.width(), h = img.height();
        double aspect = static_cast<double>(w) / std::max(1, h);

        // Construct inverse mapping homography H: normalized dst [0,1]^2 -> normalized src [0,1]^2
        Mat3 H;
        if (params.useFourPointQuad) {
            computeQuadHomography(params.quadPoints, H);
        } else {
            // Center -> Rotate -> Aspect -> Keystone -> Uncenter
            double rad = -params.horizonAngleDeg * (3.14159265358979 / 180.0);
            double c = std::cos(rad), s = std::sin(rad);
            double kv = params.verticalKeystone * 0.0042;
            double kh = params.horizontalKeystone * 0.0042;
            double aspScale = std::pow(2.0, -params.aspectRatioComp * 0.008);

            Mat3 T0{{1, 0, -0.5,  0, 1, -0.5,  0, 0, 1}};
            Mat3 AspectIn{{aspect, 0, 0,  0, 1.0, 0,  0, 0, 1}};
            Mat3 R{{c, -s, 0,  s, c, 0,  0, 0, 1}};
            Mat3 AspectOut{{1.0 / aspect, 0, 0,  0, aspScale, 0,  0, 0, 1}};
            Mat3 K{{1.0, 0.0, 0.0,  0.0, 1.0, 0.0,  kh, kv, 1.0}};
            Mat3 T1{{1, 0, 0.5,  0, 1, 0.5,  0, 0, 1}};
            H = T1 * K * AspectOut * R * AspectIn * T0;
        }

        // Full inverse coordinate map (dst [0,1]^2 -> src [0,1]^2)
        auto mapDstToSrc = [&](double u, double v) -> std::pair<double, double> {
            // FlexGrid mesh displacement
            if (hasFlexGrid) {
                auto [dx, dy] = sampleFlexGridOffset(params.flexGrid, static_cast<float>(u), static_cast<float>(v));
                u -= dx;
                v -= dy;
            }
            // Perspective & horizon homography
            auto [hu, hv] = H.map(u, v);
            // Wide-angle edge projection correction
            if (hasVolume) {
                auto [vu, vv] = mapEdgeProjection(hu, hv, aspect, params.volumeMode,
                                                     params.volumeStrength * 0.01, params.fovDegrees);
                hu = vu;
                hv = vv;
            }
            return {hu, hv};
        };

        // Smart Auto-Crop: binary search for maximal centered uniform zoom keeping all corners inside [0,1]^2
        double zoomScale = 1.0;
        if (params.autoCropAfterWarp) {
            auto allInside = [&](double scale) {
                constexpr int samples = 12;
                for (int i = 0; i <= samples; ++i) {
                    double t = static_cast<double>(i) / samples;
                    std::array<std::pair<double, double>, 4> border = {{
                        {t, 0.0}, {t, 1.0}, {0.0, t}, {1.0, t}
                    }};
                    for (auto [bu, bv] : border) {
                        double u = 0.5 + (bu - 0.5) * scale;
                        double v = 0.5 + (bv - 0.5) * scale;
                        auto [su, sv] = mapDstToSrc(u, v);
                        if (su < 0.0 || su > 1.0 || sv < 0.0 || sv > 1.0) return false;
                    }
                }
                return true;
            };
            if (!allInside(1.0)) {
                double lo = 0.30, hi = 1.0;
                for (int it = 0; it < 16; ++it) {
                    double mid = 0.5 * (lo + hi);
                    if (allInside(mid)) lo = mid; else hi = mid;
                }
                zoomScale = lo;
            }
        }

        ImageBuffer src = img.clone();
#ifdef PH_HAVE_OPENMP
#pragma omp parallel for schedule(static)
#endif
        for (int y = 0; y < h; ++y) {
            double v = 0.5 + ((static_cast<double>(y) / std::max(1, h - 1)) - 0.5) * zoomScale;
            for (int x = 0; x < w; ++x) {
                double u = 0.5 + ((static_cast<double>(x) / std::max(1, w - 1)) - 0.5) * zoomScale;
                auto [su, sv] = mapDstToSrc(u, v);
                if (su < 0.0 || su > 1.0 || sv < 0.0 || sv > 1.0) {
                    img.setRGB(x, y, {0.0f, 0.0f, 0.0f});
                } else {
                    float fx = static_cast<float>(su * (w - 1));
                    float fy = static_cast<float>(sv * (h - 1));
                    img.setRGB(x, y, previewMode ? src.sampleBilinear(fx, fy) : src.sampleBicubic(fx, fy));
                }
            }
        }
    }

    // 3. Manual Crop
    if (params.cropEnabled) {
        int w = img.width(), h = img.height();
        int x0 = std::clamp(static_cast<int>(std::round(params.cropX * w)), 0, w - 2);
        int y0 = std::clamp(static_cast<int>(std::round(params.cropY * h)), 0, h - 2);
        int cw = std::clamp(static_cast<int>(std::round(params.cropW * w)), 2, w - x0);
        int ch = std::clamp(static_cast<int>(std::round(params.cropH * h)), 2, h - y0);
        if (cw < w || ch < h || x0 > 0 || y0 > 0) {
            ImageBuffer cropped(cw, ch);
            cropped.colorSpace = img.colorSpace;
            cropped.metadata = img.metadata;
            for (int y = 0; y < ch; ++y)
                for (int x = 0; x < cw; ++x)
                    cropped.setRGB(x, y, img.getRGB(x0 + x, y0 + y));
            img = std::move(cropped);
        }
    }

    // 4. Tilt-Shift Miniature Effect
    applyMiniatureEffect(img, params, previewMode);
}

} // namespace ph
