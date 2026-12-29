#pragma once

#include <array>
#include <string>
#include <vector>

#include "kuvahaus/types.hpp"

namespace ph {

// ==============================================================================
// 1. RawLab Studio Parameters (RAW Pre-Processing, Denoise, Optics)
// ==============================================================================
enum class DemosaicAlgorithm {
    FastBilinear = 0,
    AHD = 1,
    DCB = 2,
    DHT = 3,
    AAHD = 4
};

enum class DenoiseMode {
    Off = 0,
    StandardWavelet = 1,
    DeepHybridNLM = 2,      // Clean-room multi-scale wavelet + Non-Local Means
    DeepExtraDetail = 3,    // High-detail preservation bilateral/wavelet hybrid
    NeuralOnnxPlugin = 4    // User-supplied ONNX model (e.g. NAFNet/Restormer)
};

struct RawLabParams {
    bool enabled = true;
    DemosaicAlgorithm demosaic = DemosaicAlgorithm::DCB;
    DenoiseMode denoiseMode = DenoiseMode::StandardWavelet;
    bool adaptiveAutoDenoise = true;     // Scales denoise to detected image noise floor
    float luminanceDenoise = 12.0f;      // 0..100 (light adaptive default)
    float chrominanceDenoise = 22.0f;    // 0..100 (chroma-first without softening detail)
    float detailRecovery = 75.0f;        // 0..100
    float deadPixelRemoval = 0.0f;       // 0..100 (off by default to protect specular glints)
    std::string onnxModelPath;           // Optional open neural denoiser weights

    // Lensfun & Clean-Room Optical Corrections
    bool autoLensProfile = true;
    std::string overrideCamera;
    std::string overrideLens;
    bool correctDistortion = true;
    float distortionIntensity = 100.0f;  // 0..100
    float manualDistortionK1 = 0.0f;     // -0.5..+0.5 manual override
    bool correctChromaticAberration = true;
    float caPurpleFringe = 15.0f;        // 0..100
    bool correctVignetting = true;
    float vignettingIntensity = 100.0f;  // 0..100
    float manualVignetteAmount = 0.0f;   // -100..+100
    bool opticalSharpness = true;
    float opticalSharpnessGlobal = 12.0f;// 0..100 (light Richardson-Lucy acutance)
    float opticalSharpnessEdge = 8.0f;   // 0..100 (radial edge compensation)
    bool forceLuminancePreserve = true;
};

// ==============================================================================
// 2. Develop Studio Parameters (Full Non-Destructive RAW Editor)
// ==============================================================================
struct CurvePoint {
    float x = 0.0f; // 0..1
    float y = 0.0f; // 0..1
};

struct ToneCurveParams {
    bool enabled = false;
    std::vector<CurvePoint> master = {{0.0f, 0.0f}, {0.25f, 0.25f}, {0.75f, 0.75f}, {1.0f, 1.0f}};
    std::vector<CurvePoint> red    = {{0.0f, 0.0f}, {1.0f, 1.0f}};
    std::vector<CurvePoint> green  = {{0.0f, 0.0f}, {1.0f, 1.0f}};
    std::vector<CurvePoint> blue   = {{0.0f, 0.0f}, {1.0f, 1.0f}};
};

struct HslBand {
    float hueShift = 0.0f;    // -180..+180 degrees
    float saturation = 0.0f;  // -100..+100
    float luminance = 0.0f;   // -100..+100
    float uniformity = 0.0f;  // 0..100 (pulls band hues toward center)
};

struct RetouchStamp {
    float srcX = 0.5f;
    float srcY = 0.5f;
    float dstX = 0.5f;
    float dstY = 0.5f;
    float radius = 0.025f;    // normalized to min(w,h)
    float feather = 0.6f;     // 0..1
    float opacity = 1.0f;     // 0..1
    bool healMode = true;     // true = seamless luminance/color matching heal, false = direct clone
};

struct DevelopParams {
    // Light & Tone
    float exposureEV = 0.0f;             // -5..+5 EV
    float adaptiveLighting = 0.0f;          // 0..100 (clean-room dynamic range optimizer)
    float highlights = 0.0f;             // -100..+100
    float midtones = 0.0f;               // -100..+100
    float shadows = 0.0f;                // -100..+100
    float blacks = 0.0f;                 // -100..+100
    float whites = 0.0f;                 // -100..+100

    // Contrast & Atmospheric Dehaze (Atmospheric Dehaze)
    float contrast = 0.0f;               // -100..+100
    float microcontrast = 0.0f;          // -100..+100
    float fineContrast = 0.0f;           // -100..+100
    float atmosphericDehaze = 0.0f;      // 0..100 (Dark Channel Prior + Guided Filter)

    // Color & White Balance
    float temperatureK = 5500.0f;        // 2000..15000 K (5500 = neutral delta)
    float tint = 0.0f;                   // -100..+100
    float vibrancy = 10.0f;              // -100..+100 (light auto color vibrancy default)
    float saturation = 0.0f;             // -100..+100
    bool wideGamutWorkingSpace = true;
    bool softProofing = false;
    ColorSpace softProofTarget = ColorSpace::SRGB;

    // 8-band HSL Color Wheel: Red, Orange, Yellow, Green, Aqua, Blue, Purple, Magenta
    bool hslEnabled = true;
    std::array<HslBand, 8> hslBands{};

    // 3D LUT (.cube)
    std::string lutPath;
    float lutIntensity = 0.0f;           // 0..100

    // Tone Curve
    ToneCurveParams toneCurve;

    // Detail (Manual Gaussian Unsharp Mask)
    float sharpenAmount = 10.0f;         // 0..100 (very light crisp sharpening default)
    float sharpenRadius = 0.8f;          // 0.3..4.0
    float sharpenThreshold = 3.0f;       // 0..20

    // Retouch Stamps (Heal / Clone)
    std::vector<RetouchStamp> retouchStamps;
};

// ==============================================================================
// 3. Local Adjustments (ChromaPoint Control Points, Control Lines, Masks)
// ==============================================================================
enum class LocalMaskType {
    ChromaPoint = 0,     // Radial position + CIELAB chroma/luma selectivity
    ControlLine = 1,     // Directional linear gradient + CIELAB selectivity
    RadialGradient = 2,  // Elliptical smooth gradient
    LuminosityMask = 3,  // Tone range mask
    HueRangeMask = 4,    // Color hue range mask
    BrushStroke = 5      // Freehand dab strokes
};

struct BrushPoint {
    float x = 0.5f;
    float y = 0.5f;
    float pressure = 1.0f;
};

struct LocalAdjustmentLayer {
    std::string id;
    std::string name = "ChromaPoint";
    bool enabled = true;
    bool invertMask = false;
    bool negativePoint = false;          // Acts as protection/exclusion point
    LocalMaskType type = LocalMaskType::ChromaPoint;

    // Geometry (normalized 0..1 coordinates)
    float x = 0.5f;
    float y = 0.5f;
    float x2 = 0.5f;                     // For ControlLine end or Radial ellipse aspect
    float y2 = 0.75f;
    float radius = 0.18f;                // Normalized radius
    float feather = 0.6f;

    // CIELAB Chroma / Luma Selectivity (ChromaPoint & ControlLine)
    float chromaSelectivity = 50.0f;     // 0..100 (higher = stricter color match)
    float lumaSelectivity = 50.0f;       // 0..100 (higher = stricter brightness match)

    // Range mask parameters
    float lumaMin = 0.0f;
    float lumaMax = 1.0f;
    float hueCenter = 0.0f;              // 0..360
    float hueSpread = 30.0f;             // 5..180

    // Brush strokes
    float brushSize = 0.05f;
    std::vector<BrushPoint> strokes;

    // Local adjustment values
    float opacity = 100.0f;              // 0..100
    float exposureEV = 0.0f;             // -4..+4
    float contrast = 0.0f;               // -100..+100
    float microcontrast = 0.0f;          // -100..+100
    float highlights = 0.0f;             // -100..+100
    float shadows = 0.0f;                // -100..+100
    float dehaze = 0.0f;                 // 0..100
    float temperatureDelta = 0.0f;       // -100..+100
    float tintDelta = 0.0f;              // -100..+100
    float vibrancy = 0.0f;               // -100..+100
    float saturation = 0.0f;             // -100..+100
    float hueShift = 0.0f;               // -180..+180
    float sharpness = 0.0f;              // -100..+100
    float denoise = 0.0f;                // 0..100
};

// ==============================================================================
// 4. Analog Studio Parameters (Clean-Room Film Emulation, Grain, Darkroom)
// ==============================================================================
enum class FilmStockId {
    None = 0,
    // Clean-room mathematical Color Negative profiles
    WarmPortrait160 = 1,
    NaturalPortrait400 = 2,
    VibrantDaylight100 = 3,
    CinemaTungsten800 = 4,
    WarmAmber200 = 5,
    CoolStreet400 = 6,
    // Clean-room Color Slide / Reversal profiles
    LandscapeSlide50 = 7,
    RichChroma100 = 8,
    CrossProcessSlide = 9,
    // Clean-room Instant / Experimental profiles
    InstantMatte = 10,
    BleachSilverColor = 11,
    // Clean-room B&W Panchromatic / Orthochromatic / Infrared profiles
    ClassicPan100 = 12,
    StreetClassic400 = 13,
    HighSpeedGrain3200 = 14,
    FineTabular100 = 15,
    OrthoLitho25 = 16,
    SilverInfrared720 = 17,
    CinemaNoir250 = 18
};

enum class ColorFilterId {
    None = 0,
    Yellow = 1,
    Orange = 2,
    Red = 3,
    DeepRed = 4,
    YellowGreen = 5,
    Green = 6,
    Blue = 7,
    InfraredSim = 8
};

enum class ChemicalToneId {
    None = 0,
    SepiaWarm = 1,
    SeleniumCool = 2,
    CyanotypeBlue = 3,
    GoldProtective = 4,
    PlatinumPalladium = 5,
    CopperRed = 6,
    CustomSplit = 7
};

enum class FrameStyleId {
    None = 0,
    CleanWhiteBorder = 1,
    DarkroomBlackEdge = 2,
    FilmSprocket35mm = 3,
    MediumFormat6x7 = 4,
    InstantPrintFrame = 5,
    RoughGlassPlate = 6
};

struct AnalogParams {
    bool enabled = false;
    FilmStockId filmStock = FilmStockId::None;
    float filmIntensity = 100.0f;        // 0..100

    // Organic luminance-modulated film grain
    bool grainEnabled = false;
    float grainIntensity = 30.0f;        // 0..100
    float grainSize = 1.0f;              // 0.5..3.0
    float grainRoughness = 50.0f;        // 0..100

    // B&W Spectral Color Filter
    ColorFilterId colorFilter = ColorFilterId::None;
    float colorFilterDensity = 75.0f;    // 0..100

    // Chemical & Split Toning
    ChemicalToneId chemicalTone = ChemicalToneId::None;
    float toneIntensity = 50.0f;         // 0..100
    float splitHighlightHue = 45.0f;     // 0..360
    float splitHighlightSat = 0.0f;      // 0..100
    float splitShadowHue = 220.0f;       // 0..360
    float splitShadowSat = 0.0f;         // 0..100
    float splitBalance = 0.0f;           // -100..+100

    // Creative Vignette & Blur Vignette
    float vignetteIntensity = 0.0f;      // -100..+100 (negative = darken)
    float vignetteMidpoint = 50.0f;      // 0..100
    float vignetteRoundness = 0.0f;      // -100..+100
    float vignetteFeather = 60.0f;       // 0..100
    float blurVignetteAmount = 0.0f;     // 0..100
    float blurVignetteRadius = 55.0f;    // 10..90

    // Light Leaks & Film Frames
    int lightLeakStyle = 0;              // 0 = none, 1..4 = warm edge / corner / flare / dual
    float lightLeakIntensity = 0.0f;     // 0..100
    FrameStyleId frameStyle = FrameStyleId::None;
    float frameThickness = 4.0f;         // 1..15%
};

// ==============================================================================
// 5. Geometry Studio Parameters (Perspective, Projection, FlexGrid)
// ==============================================================================
enum class EdgeProjectionMode {
    Off = 0,
    HorizontalVertical = 1,              // Cylindrical/Panini wide-angle portrait fix
    SphericalDiagonal = 2                // Full spherical edge-stretch correction
};

struct FlexGridMesh {
    bool enabled = false;
    int cols = 5;                        // Grid vertices horizontally (e.g. 5x5)
    int rows = 5;                        // Grid vertices vertically
    // Normalized displacement offsets (dx, dy) per vertex in [-0.25, +0.25]
    std::vector<std::array<float, 2>> offsets;

    void ensureInitialized() {
        size_t n = static_cast<size_t>(cols * rows);
        if (offsets.size() != n) {
            offsets.assign(n, {0.0f, 0.0f});
        }
    }
};

struct GeometryParams {
    bool enabled = true;

    // Rotation & Flip
    float horizonAngleDeg = 0.0f;        // -45..+45 degrees
    int rotate90Steps = 0;               // 0, 1, 2, 3
    bool flipHorizontal = false;
    bool flipVertical = false;

    // Perspective / Keystone Homography
    float verticalKeystone = 0.0f;       // -100..+100
    float horizontalKeystone = 0.0f;     // -100..+100
    float aspectRatioComp = 0.0f;        // -50..+50 (natural proportion recovery)

    // 4-Point Manual Keystone Quad (normalized source corners mapped to rectangle)
    bool useFourPointQuad = false;
    std::array<std::array<float, 2>, 4> quadPoints = {{
        {0.0f, 0.0f}, {1.0f, 0.0f}, {1.0f, 1.0f}, {0.0f, 1.0f}
    }};

    // Edge Projection Fix (Wide-angle edge stretch recovery)
    EdgeProjectionMode volumeMode = EdgeProjectionMode::Off;
    float volumeStrength = 0.0f;         // 0..100
    float fovDegrees = 84.0f;            // Estimated diagonal FOV (e.g. 24mm = 84 deg)

    // FlexGrid Interactive Warp Grid
    FlexGridMesh flexGrid;

    // Miniature / Tilt-Shift Effect
    bool miniatureEnabled = false;
    float miniatureCenterY = 0.5f;       // 0..1
    float miniatureAngleDeg = 0.0f;      // -90..+90
    float miniatureBandWidth = 0.18f;    // Sharp band width
    float miniatureFeather = 0.20f;      // Blur transition feather
    float miniatureBlurStrength = 55.0f; // 0..100
    float miniatureSatBoost = 15.0f;     // 0..50

    // Crop
    bool autoCropAfterWarp = true;
    bool cropEnabled = false;
    float cropX = 0.0f;
    float cropY = 0.0f;
    float cropW = 1.0f;
    float cropH = 1.0f;
    int aspectPreset = 0;                // 0 Free, 1 Original, 2 1:1, 3 4:3, 4 3:2, 5 16:9, 6 5:4
};

// ==============================================================================
// 6. FX Studio Parameters (Unified 7-Module Creative Suite)
// ==============================================================================
enum class FilterRackType {
    DynamicContrast = 0,
    BandContrast = 1,
    MicroDetailBoost = 2,
    SoftDiffusionGlow = 3,
    Polarization = 4,
    Warming1BFilter = 5,
    GraduatedND = 6,
    BiColorFilter = 7,
    BleachBypass = 8,
    CrossProcessing = 9,
    Sunlight = 10,
    FoliageBoost = 11,
    RadianceWarmth = 12,
    CenterSpotlight = 13,
    TwilightBlue = 14,
    FilmNoir = 15
};

struct FilterRackNode {
    std::string id;
    FilterRackType type = FilterRackType::DynamicContrast;
    bool enabled = true;
    float opacity = 100.0f;              // 0..100
    float param1 = 40.0f;                // Primary strength / highlight
    float param2 = 30.0f;                // Secondary / midtone / warmth
    float param3 = 20.0f;                // Tertiary / shadow / radius
    float param4 = 0.0f;                 // Angle / color shift / transition
};

struct MonoLabParams {
    bool enabled = false;
    float brightness = 0.0f;             // -100..+100
    float dynamicBrightness = 0.0f;      // -100..+100
    float contrast = 0.0f;               // -100..+100
    float softContrast = 0.0f;           // -100..+100
    float amplifyWhites = 0.0f;          // 0..100
    float amplifyBlacks = 0.0f;          // 0..100
    float structure = 0.0f;              // -100..+100
    float fineStructure = 0.0f;          // -100..+100
    ColorFilterId filter = ColorFilterId::None;
    float filterStrength = 60.0f;
    ChemicalToneId toning = ChemicalToneId::None;
    float toningStrength = 0.0f;
    float burnEdges = 0.0f;              // 0..100
    int previewZone = -1;                // -1 = off, 0..10 = highlight Zone 0..X on canvas
};

struct RetroLabParams {
    bool enabled = false;
    int cameraStyle = 0;                 // 0 Classic, 1 Toy, 2 WetPlate, 3 VintageColor
    float dirtAndScratches = 0.0f;       // 0..100
    float lensBokehBlur = 0.0f;          // 0..100
    float motionBlurAmount = 0.0f;       // 0..100
    float motionBlurAngle = 0.0f;        // 0..360
    float chromaticEdgeShift = 0.0f;     // 0..100
    float lightLeak = 0.0f;              // 0..100
    float vintageFade = 0.0f;            // 0..100
    float vignette = 0.0f;               // 0..100
};

struct PointGradeNode {
    std::string id;
    float x = 0.5f;
    float y = 0.5f;
    float radius = 0.2f;
    float brightness = 0.0f;             // -100..+100
    float contrast = 0.0f;               // -100..+100
    float saturation = 0.0f;             // -100..+100
    float structure = 0.0f;              // -100..+100
    float shadows = 0.0f;                // -100..+100
    float warmth = 0.0f;                 // -100..+100
    float red = 0.0f;                    // -100..+100
    float green = 0.0f;                  // -100..+100
    float blue = 0.0f;                   // -100..+100
};

struct NoiseLabParams {
    bool enabled = false;
    bool autoProfile = true;
    float contrastNoise = 35.0f;         // 0..100
    float colorNoise = 45.0f;            // 0..100
    float edgePreservation = 70.0f;      // 0..100
};

enum class OutputSharpenTarget {
    Display = 0,
    InkjetPrint = 1,
    ContinuousTone = 2,
    Halftone = 3,
    Hybrid = 4
};

struct FocusLabParams {
    bool rawPreSharpenEnabled = false;
    float adaptiveSharpening = 35.0f;    // 0..100
    float microStructure = 20.0f;        // 0..100

    bool outputSharpenEnabled = false;
    OutputSharpenTarget target = OutputSharpenTarget::Display;
    float outputStrength = 45.0f;        // 0..100
    float structure = 15.0f;             // -100..+100
    float localContrast = 10.0f;         // 0..100
    float focus = 20.0f;                 // 0..100
};

struct HdrLabParams {
    bool enabled = false;
    float toneCompression = 45.0f;       // 0..100
    float methodStrength = 50.0f;        // 0..100
    float exposure = 0.0f;               // -2..+2
    float shadows = 25.0f;               // -100..+100
    float highlights = -20.0f;           // -100..+100
    float structure = 30.0f;             // -100..+100
    float depth = 25.0f;                 // 0..100
    float dramaticGlow = 0.0f;           // 0..100
    float saturation = 10.0f;            // -100..+100
    bool ghostReduction = true;
};

struct FxStudioParams {
    bool enabled = true;
    std::vector<FilterRackNode> filterRack;
    MonoLabParams monoLab;
    RetroLabParams retroLab;
    std::vector<PointGradeNode> pointGrades;
    NoiseLabParams noiseLab;
    FocusLabParams focusLab;
    HdrLabParams hdrLab;
};

// ==============================================================================
// 7. Export Parameters
// ==============================================================================
enum class ExportFormat {
    JPEG = 0,
    PNG8 = 1,
    PNG16 = 2,
    TIFF8 = 3,
    TIFF16 = 4,
    LinearDNG_TIFF16 = 5,
    WebP = 6,
    JPEG_XL = 7,
    AVIF = 8,
    HEIF = 9
};

struct ExportParams {
    ExportFormat format = ExportFormat::JPEG;
    ColorSpace colorSpace = ColorSpace::SRGB;
    int quality = 92;                    // 1..100
    bool resizeEnabled = false;
    int maxWidth = 3840;
    int maxHeight = 2160;
    bool preserveMetadata = true;
    bool watermarkEnabled = false;
    std::string watermarkText = "© KuvaHaus";
    float watermarkOpacity = 0.45f;
    int watermarkPosition = 3;           // 0 TL, 1 TR, 2 BL, 3 BR, 4 Center
    std::string outputDir;
    std::string suffix = "_KH";
};

// ==============================================================================
// Unified Non-Destructive KuvaHaus Document State
// ==============================================================================
struct EditDocument {
    int schemaVersion = 1;
    std::string sourcePath;
    std::string virtualCopyName = "Master";

    RawLabParams rawLab;
    DevelopParams develop;
    std::vector<LocalAdjustmentLayer> localLayers;
    AnalogParams analog;
    GeometryParams geometry;
    FxStudioParams fxStudio;
    ExportParams exportSettings;

    void resetAll() { *this = EditDocument{}; }
};

} // namespace ph
