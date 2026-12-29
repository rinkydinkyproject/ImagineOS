#include "kuvahaus/engines.hpp"

#include <chrono>

namespace ph {

using Clock = std::chrono::steady_clock;

static double elapsedMs(Clock::time_point t0) {
    return std::chrono::duration<double, std::milli>(Clock::now() - t0).count();
}

ImageBuffer UnifiedPipeline::process(const ImageBuffer& sourceLinear,
                                     const EditDocument& doc,
                                     bool previewMode,
                                     PipelineStageTiming* timings) const {
    auto totalStart = Clock::now();
    if (sourceLinear.empty()) return {};

    ImageBuffer work = sourceLinear.clone();

    // Stage 1: RawLab Studio (Sensor Impulse Cleanup, Wavelet+NLM/ONNX Denoise, Lensfun Optics, Optical Deconvolution)
    auto t1 = Clock::now();
    applyRawLabEngine(work, doc.rawLab, previewMode);
    if (timings) timings->rawLabMs = elapsedMs(t1);

    // Stage 2: Geometry Studio (Horizon, Keystone Homography, Edge Projection Fix, FlexGrid Mesh, Smart Auto-Crop, Tilt-Shift)
    auto t2 = Clock::now();
    applyGeometryEngine(work, doc.geometry, previewMode);
    if (timings) timings->geometryMs = elapsedMs(t2);

    // Stage 3: Develop Studio (Retouch, WB, Exposure, Dehaze, Adaptive Lighting, Selective Tone, HSL, Tone Curve, 3D LUT, USM)
    auto t3 = Clock::now();
    applyDevelopEngine(work, doc.develop, previewMode);
    if (timings) timings->developMs = elapsedMs(t3);

    // Stage 4: Local Adjustments (ChromaPoint CIELAB-Selective Control Points, Control Lines, Masks)
    auto t4 = Clock::now();
    applyLocalAdjustments(work, doc.localLayers, previewMode);
    if (timings) timings->localMs = elapsedMs(t4);

    // Stage 5: Analog Studio (Film Emulation, Organic Grain, Spectral Filters, Chemical/Split Toning, Light Leaks, Frames)
    auto t5 = Clock::now();
    applyAnalogEngine(work, doc.analog, previewMode);
    if (timings) timings->analogMs = elapsedMs(t5);

    // Stage 6: FX Studio (NoiseLab, HDRLab, FilterRack Stack, PointGrade, MonoLab, RetroLab, FocusLab)
    auto t6 = Clock::now();
    applyFxStudioEngine(work, doc.fxStudio, previewMode);
    if (timings) timings->fxStudioMs = elapsedMs(t6);

    if (timings) timings->totalMs = elapsedMs(totalStart);
    return work;
}

} // namespace ph
