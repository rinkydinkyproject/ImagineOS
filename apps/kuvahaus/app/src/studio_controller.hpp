#pragma once

#include <QFutureWatcher>
#include <QImage>
#include <QObject>
#include <QString>
#include <QTimer>
#include <QVariantList>
#include <QVariantMap>
#include <atomic>
#include <memory>
#include <vector>

#include "image_provider.hpp"
#include "kuvahaus/edit_params.hpp"
#include "kuvahaus/engines.hpp"
#include "kuvahaus/types.hpp"

class StudioController : public QObject {
    Q_OBJECT

    Q_PROPERTY(int activePersona READ activePersona WRITE setActivePersona NOTIFY activePersonaChanged)
    Q_PROPERTY(int imageRevision READ imageRevision NOTIFY imageRevisionChanged)
    Q_PROPERTY(int paramsRevision READ paramsRevision NOTIFY paramsRevisionChanged)
    Q_PROPERTY(bool isProcessing READ isProcessing NOTIFY isProcessingChanged)
    Q_PROPERTY(bool isLoadingFile READ isLoadingFile NOTIFY loadingStateChanged)
    Q_PROPERTY(bool isScanning READ isScanning NOTIFY scanStateChanged)
    Q_PROPERTY(double scanProgress READ scanProgress NOTIFY scanStateChanged)
    Q_PROPERTY(int scanProcessed READ scanProcessed NOTIFY scanStateChanged)
    Q_PROPERTY(int scanTotal READ scanTotal NOTIFY scanStateChanged)
    Q_PROPERTY(QString scanStatusText READ scanStatusText NOTIFY scanStateChanged)
    Q_PROPERTY(double lastRenderMs READ lastRenderMs NOTIFY imageRevisionChanged)

    Q_PROPERTY(bool beforeAfterMode READ beforeAfterMode WRITE setBeforeAfterMode NOTIFY viewOptionsChanged)
    Q_PROPERTY(double splitPosition READ splitPosition WRITE setSplitPosition NOTIFY viewOptionsChanged)
    Q_PROPERTY(bool showHighlightClip READ showHighlightClip WRITE setShowHighlightClip NOTIFY viewOptionsChanged)
    Q_PROPERTY(bool showShadowClip READ showShadowClip WRITE setShowShadowClip NOTIFY viewOptionsChanged)
    Q_PROPERTY(bool showMaskOverlay READ showMaskOverlay WRITE setShowMaskOverlay NOTIFY viewOptionsChanged)
    Q_PROPERTY(int previewZone READ previewZone WRITE setPreviewZone NOTIFY viewOptionsChanged)

    Q_PROPERTY(QString fileName READ fileName NOTIFY documentChanged)
    Q_PROPERTY(QString cameraInfo READ cameraInfo NOTIFY documentChanged)
    Q_PROPERTY(QString dimensionsText READ dimensionsText NOTIFY documentChanged)
    Q_PROPERTY(QString statusMessage READ statusMessage NOTIFY statusMessageChanged)
    Q_PROPERTY(bool hasAiEditedBase READ hasAiEditedBase NOTIFY documentChanged)
    Q_PROPERTY(bool canUndo READ canUndo NOTIFY historyChanged)
    Q_PROPERTY(bool canRedo READ canRedo NOTIFY historyChanged)

    Q_PROPERTY(QVariantList histogramRed READ histogramRed NOTIFY histogramChanged)
    Q_PROPERTY(QVariantList histogramGreen READ histogramGreen NOTIFY histogramChanged)
    Q_PROPERTY(QVariantList histogramBlue READ histogramBlue NOTIFY histogramChanged)
    Q_PROPERTY(QVariantList histogramLuma READ histogramLuma NOTIFY histogramChanged)
    Q_PROPERTY(double highlightClipPct READ highlightClipPct NOTIFY histogramChanged)
    Q_PROPERTY(double shadowClipPct READ shadowClipPct NOTIFY histogramChanged)

    Q_PROPERTY(QVariantList filmProfiles READ filmProfiles CONSTANT)
    Q_PROPERTY(QStringList capabilities READ capabilities CONSTANT)
    Q_PROPERTY(QVariantList catalogItems READ catalogItems NOTIFY catalogChanged)
    Q_PROPERTY(QVariantList userPresets READ userPresets NOTIFY userPresetsChanged)
    Q_PROPERTY(QVariantList localLayers READ localLayers NOTIFY localLayersChanged)
    Q_PROPERTY(int selectedLocalLayer READ selectedLocalLayer WRITE setSelectedLocalLayer NOTIFY localLayersChanged)
    Q_PROPERTY(QVariantList filterRack READ filterRack NOTIFY filterRackChanged)
    Q_PROPERTY(QVariantList pointGrades READ pointGrades NOTIFY pointGradesChanged)
    Q_PROPERTY(int selectedPointGradeNode READ selectedPointGradeNode WRITE setSelectedPointGradeNode NOTIFY pointGradesChanged)

    // Optional layout override ("auto", "desktop", "tablet", "mobile") for responsive previewing
    Q_PROPERTY(QString layoutOverride READ layoutOverride WRITE setLayoutOverride NOTIFY layoutOverrideChanged)

public:
    explicit StudioController(LiveImageProvider* provider, QObject* parent = nullptr);

    int activePersona() const { return activePersona_; }
    void setActivePersona(int p);

    int imageRevision() const { return imageRevision_; }
    int paramsRevision() const { return paramsRevision_; }
    bool isProcessing() const { return isProcessing_; }
    bool isLoadingFile() const { return isLoadingFile_; }
    bool isScanning() const { return isScanning_; }
    double scanProgress() const { return scanProgress_; }
    int scanProcessed() const { return scanProcessed_; }
    int scanTotal() const { return scanTotal_; }
    QString scanStatusText() const { return scanStatusText_; }
    double lastRenderMs() const { return lastRenderMs_; }

    bool beforeAfterMode() const { return beforeAfterMode_; }
    void setBeforeAfterMode(bool v) { beforeAfterMode_ = v; emit viewOptionsChanged(); }
    double splitPosition() const { return splitPosition_; }
    void setSplitPosition(double v) { splitPosition_ = std::clamp(v, 0.02, 0.98); emit viewOptionsChanged(); }
    bool showHighlightClip() const { return showHighlightClip_; }
    void setShowHighlightClip(bool v);
    bool showShadowClip() const { return showShadowClip_; }
    void setShowShadowClip(bool v);
    bool showMaskOverlay() const { return showMaskOverlay_; }
    void setShowMaskOverlay(bool v);
    int previewZone() const { return previewZone_; }
    void setPreviewZone(int z);

    QString fileName() const;
    QString cameraInfo() const;
    QString dimensionsText() const;
    QString statusMessage() const { return statusMessage_; }
    bool hasAiEditedBase() const { return !preAiBackupSource_.empty(); }
    bool canUndo() const { return historyIdx_ > 0; }
    bool canRedo() const { return historyIdx_ + 1 < static_cast<int>(history_.size()); }

    QVariantList histogramRed() const { return histR_; }
    QVariantList histogramGreen() const { return histG_; }
    QVariantList histogramBlue() const { return histB_; }
    QVariantList histogramLuma() const { return histL_; }
    double highlightClipPct() const { return hiClipPct_; }
    double shadowClipPct() const { return shClipPct_; }

    QVariantList filmProfiles() const;
    QStringList capabilities() const;
    QVariantList catalogItems() const { return catalogItems_; }
    QVariantList userPresets() const { return userPresets_; }
    QVariantList localLayers() const;
    int selectedLocalLayer() const { return selectedLocalLayer_; }
    void setSelectedLocalLayer(int idx);
    QVariantList filterRack() const;
    QVariantList pointGrades() const;
    int selectedPointGradeNode() const { return selectedPointGradeNode_; }
    void setSelectedPointGradeNode(int idx);

    QString layoutOverride() const { return layoutOverride_; }
    void setLayoutOverride(const QString& mode);

    // Unified reactive parameter access for all 7 studios
    Q_INVOKABLE QVariant getParam(const QString& key) const;
    Q_INVOKABLE void setParam(const QString& key, const QVariant& value);
    Q_INVOKABLE void setToneCurvePoints(int channel, const QVariantList& pts);
    Q_INVOKABLE QVariantList getToneCurvePoints(int channel) const;
    Q_INVOKABLE void setHslBand(int bandIdx, const QString& field, double value);
    Q_INVOKABLE double getHslBand(int bandIdx, const QString& field) const;

    // Document, Catalog & Demo loading (non-blocking async + sync CLI helper)
    Q_INVOKABLE void loadDemoScene(int sceneIndex);
    Q_INVOKABLE void openImageFile(const QString& fileUrlOrPath);
    bool openImageFileSync(const QString& fileUrlOrPath);
    Q_INVOKABLE void openFolder(const QString& folderUrlOrPath);
    Q_INVOKABLE void cancelScan();
    Q_INVOKABLE void filterCatalog(const QString& search, int minRating, bool rawOnly);
    Q_INVOKABLE void setCatalogRating(const QString& path, int rating);
    Q_INVOKABLE void setCatalogFlag(const QString& path, int flag);

    // Local ChromaPoint / Mask CRUD
    Q_INVOKABLE void addLocalLayer(int maskType, double nx, double ny);
    Q_INVOKABLE void removeLocalLayer(int idx);
    Q_INVOKABLE void moveLocalLayer(int idx, double nx, double ny);
    Q_INVOKABLE void setLocalLayerParam(int idx, const QString& field, const QVariant& value);

    // FilterRack stackable recipe rack CRUD
    Q_INVOKABLE void addFilterRackNode(int filterType);
    Q_INVOKABLE void removeFilterRackNode(int idx);
    Q_INVOKABLE void setFilterRackParam(int idx, const QString& field, const QVariant& value);

    // PointGrade on-canvas selective control point CRUD
    Q_INVOKABLE void addPointGradeNode(double nx, double ny);
    Q_INVOKABLE void removePointGradeNode(int idx);
    Q_INVOKABLE void movePointGradeNode(int idx, double nx, double ny);
    Q_INVOKABLE void setPointGradeParam(int idx, const QString& field, const QVariant& value);

    // Geometry tools & FlexGrid mesh
    Q_INVOKABLE void runAutoHorizon();
    Q_INVOKABLE void setFlexGridVertex(int col, int row, double dx, double dy);
    Q_INVOKABLE void resetFlexGridMesh();

    // History, Built-in & Custom User Workflow Presets, Sidecar & Export
    Q_INVOKABLE void undo();
    Q_INVOKABLE void redo();
    Q_INVOKABLE void resetAll();
    Q_INVOKABLE void resetCurrentStudio();
    Q_INVOKABLE void applyPreset(const QString& presetId);
    Q_INVOKABLE bool saveUserPreset(const QString& name, const QString& subtitle, const QString& accentColor);
    Q_INVOKABLE bool applyUserPreset(const QString& presetId);
    Q_INVOKABLE bool updateUserPreset(const QString& presetId);
    Q_INVOKABLE bool deleteUserPreset(const QString& presetId);
    Q_INVOKABLE void saveSidecar();
    Q_INVOKABLE void exportCurrentImage(const QString& explicitPath = QString());

    // ArtsyIntel AI Integration hooks
    QImage renderCurrentForAi(int maxDim) const;
    void applyAiParameterPatch(const QVariantMap& patch);
    void applyAiEditedImage(const QImage& editedImg, const QString& label);
    Q_INVOKABLE void revertAiEditedImage();

    // Synchronous render helper (used for instant startup & CLI screenshot verification)
    void renderSynchronously();

signals:
    void activePersonaChanged();
    void imageRevisionChanged();
    void paramsRevisionChanged();
    void isProcessingChanged();
    void loadingStateChanged();
    void scanStateChanged();
    void viewOptionsChanged();
    void documentChanged();
    void statusMessageChanged();
    void historyChanged();
    void histogramChanged();
    void catalogChanged();
    void userPresetsChanged();
    void localLayersChanged();
    void filterRackChanged();
    void pointGradesChanged();
    void layoutOverrideChanged();

private slots:
    void triggerRender();
    void onRenderFinished();

private:
    struct RenderOutput {
        QImage processedQImage;
        ph::HistogramData histogram;
        double renderMs = 0.0;
    };

    void pushHistory();
    void scheduleRender();
    void updateOriginalDisplay();
    void applyRenderOutput(const RenderOutput& out);
    void applyLoadedImage(ph::ImageBuffer&& loaded, const QString& localPath);
    void setStatus(const QString& msg);
    void populateDemoCatalog();
    void reloadUserPresets();
    void startAsyncThumbnailsForEntries(const std::vector<ph::CatalogEntry>& entries);

    LiveImageProvider* provider_ = nullptr;
    ph::PhotoCatalog catalog_;
    ph::UnifiedPipeline pipeline_;

    ph::ImageBuffer fullSource_;
    ph::ImageBuffer previewSource_;
    ph::ImageBuffer preAiBackupSource_;
    ph::EditDocument doc_;

    std::vector<ph::EditDocument> history_;
    int historyIdx_ = -1;

    int activePersona_ = 2; // Start directly in Develop Studio with live Alpine RAW scene
    int imageRevision_ = 0;
    int paramsRevision_ = 0;
    bool isProcessing_ = false;
    bool isLoadingFile_ = false;
    bool isScanning_ = false;
    double scanProgress_ = 0.0;
    int scanProcessed_ = 0;
    int scanTotal_ = 0;
    QString scanStatusText_;
    std::atomic<uint64_t> scanGeneration_{0};
    std::atomic<uint64_t> fileLoadGeneration_{0};
    bool renderPending_ = false;
    double lastRenderMs_ = 0.0;

    bool beforeAfterMode_ = false;
    double splitPosition_ = 0.5;
    bool showHighlightClip_ = false;
    bool showShadowClip_ = false;
    bool showMaskOverlay_ = false;
    int previewZone_ = -1;
    QString statusMessage_ = QStringLiteral("Ready — Clean-Room 32-bit Linear Rec.2020 Pipeline");
    QString layoutOverride_ = QStringLiteral("auto");

    QVariantList histR_, histG_, histB_, histL_;
    double hiClipPct_ = 0.0;
    double shClipPct_ = 0.0;

    QVariantList catalogItems_;
    QVariantList userPresets_;
    int selectedLocalLayer_ = -1;
    int selectedPointGradeNode_ = -1;

    QTimer debounceTimer_;
    QFutureWatcher<RenderOutput> renderWatcher_;
};
