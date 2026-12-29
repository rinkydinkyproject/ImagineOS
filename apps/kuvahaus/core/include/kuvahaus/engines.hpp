#pragma once

#include <functional>
#include <string>
#include <vector>

#include "kuvahaus/edit_params.hpp"
#include "kuvahaus/types.hpp"

namespace ph {

// ==============================================================================
// Lensfun Optical Database & Clean-Room Optics Engine
// ==============================================================================
struct LensInfo {
    std::string maker;
    std::string model;
    float minFocal = 0.0f;
    float maxFocal = 0.0f;
    float minAperture = 0.0f;
};

class LensDatabase {
public:
    static LensDatabase& instance();
    bool isLoaded() const { return loaded_; }
    std::vector<std::string> searchCameras(const std::string& query) const;
    std::vector<LensInfo> searchLenses(const std::string& cameraQuery, const std::string& lensQuery) const;
    bool applyLensCorrections(ImageBuffer& img, const RawLabParams& params) const;

private:
    LensDatabase();
    ~LensDatabase();
    void* dbHandle_ = nullptr;
    bool loaded_ = false;
};

// ==============================================================================
// Individual Clean-Room Studio Processing Engines
// ==============================================================================

// 1. RawLab Engine: Hot-pixel removal, Hybrid Wavelet+NLM / ONNX Denoise,
//    Lensfun optics, Purple Fringe, FFT Richardson-Lucy Optical Sharpness
void applyRawLabEngine(ImageBuffer& img, const RawLabParams& params, bool previewMode = false);

// 2. Develop Engine: WB, Exposure, Adaptive Lighting, Selective Tone, Dehaze,
//    Contrast/Microcontrast/FineContrast, 8-band HSL, Tone Curve, 3D LUT, Retouch, USM
void applyDevelopEngine(ImageBuffer& img, const DevelopParams& params, bool previewMode = false);

// 3. Local Adjustments Engine: ChromaPoint (CIELAB-selective control points),
//    Control Lines, Radial/Luminosity/Hue/Brush Masks
void applyLocalAdjustments(ImageBuffer& img, const std::vector<LocalAdjustmentLayer>& layers,
                           bool previewMode = false);

// Computes a single layer's mask alpha map [0..1] for UI overlay visualization
std::vector<float> computeLocalMaskOverlay(const ImageBuffer& img,
                                           const LocalAdjustmentLayer& layer);

// 4. Analog Studio Engine: Clean-Room Film Emulations, Organic Grain,
//    B&W Filters, Chemical/Split Toning, Vignettes, Light Leaks, Frames
struct FilmProfileInfo {
    FilmStockId id;
    std::string name;
    std::string category;
    std::string description;
    bool isMonochrome = false;
};
const std::vector<FilmProfileInfo>& listFilmProfiles();
void applyAnalogEngine(ImageBuffer& img, const AnalogParams& params, bool previewMode = false);

// 5. Geometry Studio Engine: Perspective Homography, 4-pt Keystone, Horizon,
//    Edge Projection Fix, FlexGrid Mesh Warp, Tilt-Shift Miniature, Smart Auto-Crop
void applyGeometryEngine(ImageBuffer& img, const GeometryParams& params, bool previewMode = false);

// Auto-estimates vertical/horizon straightening angle from Sobel gradient histogram
float estimateAutoHorizonAngle(const ImageBuffer& img);

// 6. FX Studio Engine: FilterRack stack, MonoLab B&W Darkroom, RetroLab Vintage Lab,
//    PointGrade Selective Grading, NoiseLab Noise Profiling, FocusLab, HDRLab Tone Mapping
void applyFxStudioEngine(ImageBuffer& img, const FxStudioParams& params, bool previewMode = false);

// ==============================================================================
// Unified Non-Destructive Pipeline (Unified Persona-Style Single Document Graph)
// ==============================================================================
struct PipelineStageTiming {
    double rawLabMs = 0.0;
    double geometryMs = 0.0;
    double developMs = 0.0;
    double localMs = 0.0;
    double analogMs = 0.0;
    double fxStudioMs = 0.0;
    double totalMs = 0.0;
};

class UnifiedPipeline {
public:
    ImageBuffer process(const ImageBuffer& sourceLinear,
                        const EditDocument& doc,
                        bool previewMode = false,
                        PipelineStageTiming* timings = nullptr) const;
};

// ==============================================================================
// Sidecar & Project Serialization (.khsidecar / JSON) + Custom User Presets
// ==============================================================================
std::string serializeEditDocumentJson(const EditDocument& doc);
bool deserializeEditDocumentJson(const std::string& json, EditDocument& outDoc);
bool saveSidecarFile(const std::string& imagePath, const EditDocument& doc);
bool loadSidecarFile(const std::string& imagePath, EditDocument& outDoc);

struct UserPreset {
    std::string id;
    std::string name;
    std::string subtitle;
    std::string accentColor = "#F59E0B";
    EditDocument document;
};

std::string defaultUserPresetsDir();
std::vector<UserPreset> listUserPresets(const std::string& dirOverride = "");
bool saveUserPreset(const UserPreset& preset, const std::string& dirOverride = "");
bool loadUserPreset(const std::string& id, UserPreset& outPreset, const std::string& dirOverride = "");
bool deleteUserPreset(const std::string& id, const std::string& dirOverride = "");

// ==============================================================================
// Media Library Catalog (SQLite-backed)
// ==============================================================================
struct CatalogEntry {
    int64_t id = 0;
    std::string path;
    std::string fileName;
    std::string folder;
    std::string cameraModel;
    std::string lensModel;
    std::string dateTime;
    int iso = 0;
    float focalLengthMm = 0.0f;
    float apertureF = 0.0f;
    int rating = 0;
    int flag = 0;
    int colorLabel = 0;
    bool isRaw = false;
    std::string keywordsCsv;
    std::string projectName;
};

struct CatalogFilter {
    std::string searchText;
    std::string folder;
    std::string projectName;
    int minRating = 0;
    int flagFilter = -99;     // -99 = any, -1 reject, 0 neutral, 1 pick
    int colorLabelFilter = -1;// -1 = any
    bool rawOnly = false;
};

class PhotoCatalog {
public:
    explicit PhotoCatalog(const std::string& dbPath = "");
    ~PhotoCatalog();

    bool isOpen() const { return db_ != nullptr; }
    int scanFolder(const std::string& folderPath, bool recursive = false);
    bool upsertEntry(const CatalogEntry& entry);
    std::vector<CatalogEntry> query(const CatalogFilter& filter = {}) const;
    bool setRating(const std::string& path, int rating);
    bool setFlag(const std::string& path, int flag);
    bool setColorLabel(const std::string& path, int colorLabel);
    bool setKeywords(const std::string& path, const std::string& keywordsCsv);
    bool setProject(const std::string& path, const std::string& projectName);
    std::vector<std::string> listProjects() const;

private:
    void initSchema();
    void* db_ = nullptr;
    std::string dbPath_;
};

} // namespace ph
