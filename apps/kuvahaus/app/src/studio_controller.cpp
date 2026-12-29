#include "studio_controller.hpp"
#include "kuvahaus/color_science.hpp"
#include "kuvahaus/image_io.hpp"

#include <QDir>
#include <QFileInfo>
#include <QMetaObject>
#include <QPointer>
#include <QUrl>
#include <QtConcurrent/QtConcurrent>
#include <algorithm>
#include <cmath>
#include <filesystem>

static QImage bufferToQImage(const ph::ImageBuffer& buf, bool hiClip, bool shClip, int zone) {
    if (buf.empty()) return {};
    auto rgba = buf.toSRGB8RGBA(hiClip, shClip, zone);
    QImage img(rgba.data(), buf.width(), buf.height(), buf.width() * 4, QImage::Format_RGBA8888);
    return img.copy();
}

StudioController::StudioController(LiveImageProvider* provider, QObject* parent)
    : QObject(parent), provider_(provider) {
    debounceTimer_.setSingleShot(true);
    debounceTimer_.setInterval(35);
    connect(&debounceTimer_, &QTimer::timeout, this, &StudioController::triggerRender);
    connect(&renderWatcher_, &QFutureWatcher<RenderOutput>::finished, this, &StudioController::onRenderFinished);

    populateDemoCatalog();
    reloadUserPresets();
    loadDemoScene(0);
    renderSynchronously();
}

void StudioController::setActivePersona(int p) {
    if (activePersona_ == p) return;
    activePersona_ = std::clamp(p, 0, 7);
    emit activePersonaChanged();
}

void StudioController::setShowHighlightClip(bool v) {
    if (showHighlightClip_ == v) return;
    showHighlightClip_ = v;
    emit viewOptionsChanged();
    scheduleRender();
}

void StudioController::setShowShadowClip(bool v) {
    if (showShadowClip_ == v) return;
    showShadowClip_ = v;
    emit viewOptionsChanged();
    scheduleRender();
}

void StudioController::setShowMaskOverlay(bool v) {
    if (showMaskOverlay_ == v) return;
    showMaskOverlay_ = v;
    emit viewOptionsChanged();
    scheduleRender();
}

void StudioController::setPreviewZone(int z) {
    if (previewZone_ == z) return;
    previewZone_ = z;
    doc_.fxStudio.monoLab.previewZone = z;
    emit viewOptionsChanged();
    scheduleRender();
}

void StudioController::setLayoutOverride(const QString& mode) {
    if (layoutOverride_ == mode) return;
    layoutOverride_ = mode;
    emit layoutOverrideChanged();
}

QString StudioController::fileName() const {
    return QString::fromStdString(fullSource_.metadata.fileName.empty()
        ? "Untitled.dng" : fullSource_.metadata.fileName);
}

QString StudioController::cameraInfo() const {
    const auto& m = fullSource_.metadata;
    QStringList parts;
    if (!m.cameraModel.empty()) parts << QString::fromStdString(m.cameraModel);
    if (!m.lensModel.empty()) parts << QString::fromStdString(m.lensModel);
    if (m.focalLengthMm > 0.0f) parts << QString::number(m.focalLengthMm, 'f', 0) + "mm";
    if (m.apertureF > 0.0f) parts << QString("f/%1").arg(m.apertureF, 0, 'f', 1);
    if (m.iso > 0) parts << QString("ISO %1").arg(m.iso);
    return parts.isEmpty() ? QStringLiteral("32-bit Float Linear Rec.2020") : parts.join("  •  ");
}

QString StudioController::dimensionsText() const {
    return QString("%1 × %2 px").arg(fullSource_.width()).arg(fullSource_.height());
}

QVariantList StudioController::filmProfiles() const {
    QVariantList list;
    for (const auto& p : ph::listFilmProfiles()) {
        QVariantMap m;
        m["id"] = static_cast<int>(p.id);
        m["name"] = QString::fromStdString(p.name);
        m["category"] = QString::fromStdString(p.category);
        m["description"] = QString::fromStdString(p.description);
        m["isMonochrome"] = p.isMonochrome;
        list.append(m);
    }
    return list;
}

QStringList StudioController::capabilities() const {
    QStringList list;
    for (const auto& c : ph::supportedCapabilities()) {
        list.append(QString::fromStdString(c));
    }
    return list;
}

void StudioController::populateDemoCatalog() {
    catalogItems_.clear();
    const std::vector<std::tuple<int, QString, QString, QString, int>> demos = {
        {0, "demo://0", "Alpine_GoldenHour_RAW.dng", "KH-FullFrame 45MP • 35mm f/4 • ISO 400", 5},
        {1, "demo://1", "Cathedral_Architecture.dng", "KH-FullFrame 45MP • 24mm f/4 • ISO 400", 4}
    };
    for (const auto& [idx, path, name, info, rating] : demos) {
        auto thumb = ph::generateTestScene(320, 214, idx);
        QString key = QString("demo_%1").arg(idx);
        if (provider_) provider_->setThumbnail(key, bufferToQImage(thumb, false, false, -1));
        QVariantMap item;
        item["path"] = path;
        item["fileName"] = name;
        item["cameraInfo"] = info;
        item["thumbKey"] = key;
        item["rating"] = rating;
        item["flag"] = 1;
        item["isRaw"] = true;
        item["demoIndex"] = idx;
        catalogItems_.append(item);
    }
    emit catalogChanged();
}

void StudioController::loadDemoScene(int sceneIndex) {
    preAiBackupSource_ = ph::ImageBuffer{};
    fullSource_ = ph::generateTestScene(1280, 854, sceneIndex);
    previewSource_ = fullSource_.makePreview(960);
    doc_ = ph::EditDocument{};
    doc_.sourcePath = "demo://" + std::to_string(sceneIndex);
    selectedLocalLayer_ = -1;
    selectedPointGradeNode_ = -1;
    history_.clear();
    historyIdx_ = -1;
    pushHistory();
    updateOriginalDisplay();
    emit documentChanged();
    emit paramsRevisionChanged();
    emit localLayersChanged();
    emit filterRackChanged();
    emit pointGradesChanged();
    setStatus(QString("Loaded synthetic 32-bit RAW scene: %1").arg(fileName()));
    scheduleRender();
}

void StudioController::applyLoadedImage(ph::ImageBuffer&& loaded, const QString& localPath) {
    preAiBackupSource_ = ph::ImageBuffer{};
    fullSource_ = std::move(loaded);
    previewSource_ = fullSource_.makePreview(1080);
    doc_ = ph::EditDocument{};
    doc_.sourcePath = localPath.toStdString();
    ph::loadSidecarFile(doc_.sourcePath, doc_);
    selectedLocalLayer_ = doc_.localLayers.empty() ? -1 : 0;
    selectedPointGradeNode_ = doc_.fxStudio.pointGrades.empty() ? -1 : 0;
    history_.clear();
    historyIdx_ = -1;
    pushHistory();
    updateOriginalDisplay();
    emit documentChanged();
    emit paramsRevisionChanged();
    emit localLayersChanged();
    emit filterRackChanged();
    emit pointGradesChanged();
    setStatus(QString("Opened %1 (%2)").arg(fileName(), dimensionsText()));
}

bool StudioController::openImageFileSync(const QString& fileUrlOrPath) {
    if (fileUrlOrPath.startsWith("demo://")) {
        loadDemoScene(fileUrlOrPath.mid(7).toInt());
        return true;
    }
    QString localPath = fileUrlOrPath;
    if (localPath.startsWith("file://")) {
        localPath = QUrl(localPath).toLocalFile();
    }
    ph::ImageBuffer loaded;
    std::string err;
    if (!ph::loadImage(localPath.toStdString(), loaded, {}, &err)) {
        setStatus(QString("Failed to load: %1").arg(QString::fromStdString(err)));
        return false;
    }
    applyLoadedImage(std::move(loaded), localPath);
    scheduleRender();
    return true;
}

void StudioController::openImageFile(const QString& fileUrlOrPath) {
    if (fileUrlOrPath.startsWith("demo://")) {
        loadDemoScene(fileUrlOrPath.mid(7).toInt());
        return;
    }
    QString localPath = fileUrlOrPath;
    if (localPath.startsWith("file://")) {
        localPath = QUrl(localPath).toLocalFile();
    }

    const uint64_t gen = ++fileLoadGeneration_;
    isLoadingFile_ = true;
    emit loadingStateChanged();
    setStatus(QString("Loading %1...").arg(QFileInfo(localPath).fileName()));

    QPointer<StudioController> self(this);
    (void)QtConcurrent::run([self, localPath, gen]() {
        ph::ImageBuffer loaded;
        std::string err;
        bool ok = ph::loadImage(localPath.toStdString(), loaded, {}, &err);
        if (!self) return;
        QMetaObject::invokeMethod(self, [self, ok, loaded = std::move(loaded), localPath, err, gen]() mutable {
            if (!self || self->fileLoadGeneration_.load() != gen) return;
            self->isLoadingFile_ = false;
            emit self->loadingStateChanged();
            if (!ok) {
                self->setStatus(QString("Failed to load: %1").arg(QString::fromStdString(err)));
                return;
            }
            self->applyLoadedImage(std::move(loaded), localPath);
            self->scheduleRender();
        }, Qt::QueuedConnection);
    });
}

void StudioController::cancelScan() {
    ++scanGeneration_;
    if (isScanning_) {
        isScanning_ = false;
        scanStatusText_ = QStringLiteral("Scan cancelled");
        emit scanStateChanged();
        setStatus(QStringLiteral("Directory loading cancelled"));
    }
}

void StudioController::openFolder(const QString& folderUrlOrPath) {
    QString dir = folderUrlOrPath;
    if (dir.startsWith("file://")) dir = QUrl(dir).toLocalFile();

    const uint64_t gen = ++scanGeneration_;
    isScanning_ = true;
    scanProgress_ = 0.0;
    scanProcessed_ = 0;
    scanTotal_ = 0;
    scanStatusText_ = QString("Scanning %1...").arg(QFileInfo(dir).fileName());
    emit scanStateChanged();
    setStatus(scanStatusText_);

    // Start with clean grid showing demos while real folder photos stream in live
    populateDemoCatalog();

    QPointer<StudioController> self(this);
    (void)QtConcurrent::run([self, dir, gen]() {
        auto files = ph::listSupportedImagesInFolder(dir.toStdString(), false);
        const int total = static_cast<int>(files.size());
        if (!self || self->scanGeneration_.load() != gen) return;

        QMetaObject::invokeMethod(self, [self, total, dir, gen]() {
            if (!self || self->scanGeneration_.load() != gen) return;
            self->scanTotal_ = total;
            self->scanProcessed_ = 0;
            self->scanProgress_ = (total == 0) ? 1.0 : 0.0;
            self->scanStatusText_ = (total == 0)
                ? QString("No supported images in %1").arg(QFileInfo(dir).fileName())
                : QString("Loading photos: 0 / %1...").arg(total);
            emit self->scanStateChanged();
            self->setStatus(self->scanStatusText_);
        }, Qt::QueuedConnection);

        struct ScannedBatchItem {
            ph::CatalogEntry entry;
            QImage thumb;
            QString thumbKey;
        };

        std::vector<ScannedBatchItem> batch;
        batch.reserve(6);

        for (int i = 0; i < total; ++i) {
            if (!self || self->scanGeneration_.load() != gen) return;
            const std::string& fullPath = files[static_cast<size_t>(i)];
            std::filesystem::path p(fullPath);

            ph::ImageMetadata meta;
            ph::readMetadata(fullPath, meta);

            ph::CatalogEntry entry;
            entry.path = fullPath;
            entry.fileName = p.filename().string();
            entry.folder = p.parent_path().string();
            entry.cameraModel = meta.cameraModel;
            entry.lensModel = meta.lensModel;
            entry.dateTime = meta.dateTime;
            entry.iso = meta.iso;
            entry.focalLengthMm = meta.focalLengthMm;
            entry.apertureF = meta.apertureF;
            entry.isRaw = ph::isRawFilePath(fullPath);

            QString key = QString("path_%1").arg(qHash(QString::fromStdString(fullPath)));
            QImage qThumb;
            if (!self->provider_ || !self->provider_->hasThumbnail(key)) {
                ph::ImageBuffer thumbBuf;
                if (ph::loadThumbnail(fullPath, 240, thumbBuf)) {
                    qThumb = bufferToQImage(thumbBuf, false, false, -1);
                }
            }
            batch.push_back({std::move(entry), std::move(qThumb), std::move(key)});

            // Flush batch every 4 images or on final image so UI stays 60fps and streams smoothly
            bool isLast = (i + 1 == total);
            if (batch.size() >= 4 || isLast) {
                int doneCount = i + 1;
                auto flushBatch = std::move(batch);
                batch.clear();
                batch.reserve(6);

                QMetaObject::invokeMethod(self, [self, flushBatch = std::move(flushBatch), doneCount, total, dir, isLast, gen]() {
                    if (!self || self->scanGeneration_.load() != gen) return;
                    for (const auto& b : flushBatch) {
                        self->catalog_.upsertEntry(b.entry);
                        if (!b.thumb.isNull() && self->provider_) {
                            self->provider_->setThumbnail(b.thumbKey, b.thumb);
                        }
                        QVariantMap item;
                        item["path"] = QString::fromStdString(b.entry.path);
                        item["fileName"] = QString::fromStdString(b.entry.fileName);
                        QString cam = QString::fromStdString(b.entry.cameraModel + (b.entry.lensModel.empty() ? "" : (" • " + b.entry.lensModel))).trimmed();
                        item["cameraInfo"] = cam.isEmpty() ? QString::fromStdString(b.entry.folder) : cam;
                        item["thumbKey"] = b.thumbKey;
                        item["rating"] = b.entry.rating;
                        item["flag"] = b.entry.flag;
                        item["isRaw"] = b.entry.isRaw;
                        item["demoIndex"] = -1;
                        self->catalogItems_.append(item);
                    }
                    self->scanProcessed_ = doneCount;
                    self->scanTotal_ = total;
                    self->scanProgress_ = (total > 0) ? (static_cast<double>(doneCount) / total) : 1.0;
                    if (isLast) {
                        self->isScanning_ = false;
                        self->scanStatusText_.clear();
                        self->setStatus(QString("Loaded %1 photos from %2").arg(total).arg(dir));
                    } else {
                        self->scanStatusText_ = QString("Loading photos: %1 / %2...").arg(doneCount).arg(total);
                    }
                    emit self->catalogChanged();
                    emit self->scanStateChanged();
                }, Qt::QueuedConnection);
            }
        }

        if (total == 0 && self) {
            QMetaObject::invokeMethod(self, [self, gen]() {
                if (!self || self->scanGeneration_.load() != gen) return;
                self->isScanning_ = false;
                emit self->scanStateChanged();
            }, Qt::QueuedConnection);
        }
    });
}

void StudioController::startAsyncThumbnailsForEntries(const std::vector<ph::CatalogEntry>& entries) {
    std::vector<std::pair<std::string, QString>> missing;
    for (const auto& e : entries) {
        QString key = QString("path_%1").arg(qHash(QString::fromStdString(e.path)));
        if (provider_ && !provider_->hasThumbnail(key)) {
            missing.emplace_back(e.path, key);
        }
    }
    if (missing.empty()) return;

    const uint64_t gen = ++scanGeneration_;
    isScanning_ = true;
    scanProcessed_ = 0;
    scanTotal_ = static_cast<int>(missing.size());
    scanProgress_ = 0.0;
    scanStatusText_ = QString("Loading thumbnails: 0 / %1...").arg(scanTotal_);
    emit scanStateChanged();

    QPointer<StudioController> self(this);
    (void)QtConcurrent::run([self, missing = std::move(missing), gen]() {
        int total = static_cast<int>(missing.size());
        for (int i = 0; i < total; ++i) {
            if (!self || self->scanGeneration_.load() != gen) return;
            ph::ImageBuffer thumb;
            QImage qImg;
            if (ph::loadThumbnail(missing[static_cast<size_t>(i)].first, 240, thumb)) {
                qImg = bufferToQImage(thumb, false, false, -1);
            }
            QString key = missing[static_cast<size_t>(i)].second;
            int done = i + 1;
            bool isLast = (done == total);
            QMetaObject::invokeMethod(self, [self, key, qImg, done, total, isLast, gen]() {
                if (!self || self->scanGeneration_.load() != gen) return;
                if (!qImg.isNull() && self->provider_) {
                    self->provider_->setThumbnail(key, qImg);
                }
                self->scanProcessed_ = done;
                self->scanProgress_ = static_cast<double>(done) / total;
                if (isLast) {
                    self->isScanning_ = false;
                    self->scanStatusText_.clear();
                } else {
                    self->scanStatusText_ = QString("Loading thumbnails: %1 / %2...").arg(done).arg(total);
                }
                if (done % 4 == 0 || isLast) emit self->catalogChanged();
                emit self->scanStateChanged();
            }, Qt::QueuedConnection);
        }
    });
}

void StudioController::filterCatalog(const QString& search, int minRating, bool rawOnly) {
    ph::CatalogFilter f;
    f.searchText = search.toStdString();
    f.minRating = minRating;
    f.rawOnly = rawOnly;
    auto entries = catalog_.query(f);

    populateDemoCatalog();
    for (const auto& e : entries) {
        QString key = QString("path_%1").arg(qHash(QString::fromStdString(e.path)));
        QVariantMap item;
        item["path"] = QString::fromStdString(e.path);
        item["fileName"] = QString::fromStdString(e.fileName);
        QString cam = QString::fromStdString(e.cameraModel + (e.lensModel.empty() ? "" : (" • " + e.lensModel))).trimmed();
        item["cameraInfo"] = cam.isEmpty() ? QString::fromStdString(e.folder) : cam;
        item["thumbKey"] = key;
        item["rating"] = e.rating;
        item["flag"] = e.flag;
        item["isRaw"] = e.isRaw;
        item["demoIndex"] = -1;
        catalogItems_.append(item);
    }
    emit catalogChanged();
    startAsyncThumbnailsForEntries(entries);
}

void StudioController::setCatalogRating(const QString& path, int rating) {
    if (!path.startsWith("demo://")) catalog_.setRating(path.toStdString(), rating);
    for (auto& v : catalogItems_) {
        QVariantMap m = v.toMap();
        if (m["path"].toString() == path) { m["rating"] = rating; v = m; }
    }
    emit catalogChanged();
}

void StudioController::setCatalogFlag(const QString& path, int flag) {
    if (!path.startsWith("demo://")) catalog_.setFlag(path.toStdString(), flag);
    for (auto& v : catalogItems_) {
        QVariantMap m = v.toMap();
        if (m["path"].toString() == path) { m["flag"] = flag; v = m; }
    }
    emit catalogChanged();
}

void StudioController::updateOriginalDisplay() {
    if (provider_ && !previewSource_.empty()) {
        provider_->setOriginalImage(bufferToQImage(previewSource_, false, false, -1));
    }
}

void StudioController::pushHistory() {
    if (historyIdx_ + 1 < static_cast<int>(history_.size())) {
        history_.resize(historyIdx_ + 1);
    }
    history_.push_back(doc_);
    if (history_.size() > 64) {
        history_.erase(history_.begin());
    }
    historyIdx_ = static_cast<int>(history_.size()) - 1;
    emit historyChanged();
}

void StudioController::undo() {
    if (!canUndo()) return;
    --historyIdx_;
    doc_ = history_[historyIdx_];
    emit historyChanged();
    emit paramsRevisionChanged();
    emit localLayersChanged();
    emit filterRackChanged();
    emit pointGradesChanged();
    setStatus(QStringLiteral("Undo"));
    scheduleRender();
}

void StudioController::redo() {
    if (!canRedo()) return;
    ++historyIdx_;
    doc_ = history_[historyIdx_];
    emit historyChanged();
    emit paramsRevisionChanged();
    emit localLayersChanged();
    emit filterRackChanged();
    emit pointGradesChanged();
    setStatus(QStringLiteral("Redo"));
    scheduleRender();
}

void StudioController::resetAll() {
    std::string src = doc_.sourcePath;
    doc_ = ph::EditDocument{};
    doc_.sourcePath = src;
    previewZone_ = -1;
    pushHistory();
    emit paramsRevisionChanged();
    emit localLayersChanged();
    emit filterRackChanged();
    emit pointGradesChanged();
    emit viewOptionsChanged();
    setStatus(QStringLiteral("Reset all studios to neutral"));
    scheduleRender();
}

void StudioController::resetCurrentStudio() {
    switch (activePersona_) {
        case 1: doc_.rawLab = ph::RawLabParams{}; break;
        case 2: doc_.develop = ph::DevelopParams{}; doc_.localLayers.clear(); break;
        case 3: doc_.analog = ph::AnalogParams{}; break;
        case 4: doc_.geometry = ph::GeometryParams{}; break;
        case 5: doc_.fxStudio = ph::FxStudioParams{}; previewZone_ = -1; break;
        case 7: doc_.exportSettings = ph::ExportParams{}; break;
        default: break;
    }
    pushHistory();
    emit paramsRevisionChanged();
    emit localLayersChanged();
    emit filterRackChanged();
    emit pointGradesChanged();
    emit viewOptionsChanged();
    scheduleRender();
}

void StudioController::reloadUserPresets() {
    userPresets_.clear();
    for (const auto& p : ph::listUserPresets()) {
        QVariantMap m;
        m["id"] = QString::fromStdString(p.id);
        m["name"] = QString::fromStdString(p.name);
        m["subtitle"] = QString::fromStdString(p.subtitle);
        m["accentColor"] = QString::fromStdString(p.accentColor);
        userPresets_.append(m);
    }
    emit userPresetsChanged();
}

bool StudioController::saveUserPreset(const QString& name, const QString& subtitle, const QString& accentColor) {
    QString trimmed = name.trimmed();
    if (trimmed.isEmpty()) {
        setStatus(QStringLiteral("Enter a preset name before saving"));
        return false;
    }
    ph::UserPreset p;
    p.name = trimmed.toStdString();
    p.subtitle = subtitle.trimmed().isEmpty() ? "Custom Workflow" : subtitle.trimmed().toStdString();
    p.accentColor = accentColor.trimmed().isEmpty() ? "#F59E0B" : accentColor.trimmed().toStdString();
    p.document = doc_;
    p.document.sourcePath.clear();
    if (!ph::saveUserPreset(p)) {
        setStatus(QStringLiteral("Failed to save custom preset"));
        return false;
    }
    reloadUserPresets();
    setStatus(QString("Saved workflow preset \"%1\"").arg(trimmed));
    return true;
}

bool StudioController::applyUserPreset(const QString& presetId) {
    ph::UserPreset p;
    if (!ph::loadUserPreset(presetId.toStdString(), p)) {
        setStatus(QString("Could not load preset: %1").arg(presetId));
        return false;
    }
    std::string keepSource = doc_.sourcePath;
    doc_ = p.document;
    doc_.sourcePath = keepSource;
    pushHistory();
    ++paramsRevision_;
    emit paramsRevisionChanged();
    emit localLayersChanged();
    emit filterRackChanged();
    emit pointGradesChanged();
    setStatus(QString("Applied workflow preset: %1").arg(QString::fromStdString(p.name)));
    scheduleRender();
    return true;
}

bool StudioController::updateUserPreset(const QString& presetId) {
    ph::UserPreset existing;
    if (!ph::loadUserPreset(presetId.toStdString(), existing)) return false;
    existing.document = doc_;
    existing.document.sourcePath.clear();
    if (!ph::saveUserPreset(existing)) return false;
    reloadUserPresets();
    setStatus(QString("Updated workflow preset \"%1\"").arg(QString::fromStdString(existing.name)));
    return true;
}

bool StudioController::deleteUserPreset(const QString& presetId) {
    if (!ph::deleteUserPreset(presetId.toStdString())) return false;
    reloadUserPresets();
    setStatus(QString("Deleted custom preset: %1").arg(presetId));
    return true;
}

void StudioController::applyPreset(const QString& presetId) {
    if (presetId == "clean_natural") {
        // Light adaptive default: adaptive denoise, very light crisp sharpening, subtle vibrancy
        std::string keepSource = doc_.sourcePath;
        doc_ = ph::EditDocument{};
        doc_.sourcePath = keepSource;
    } else if (presetId == "rawlab_deep") {
        doc_.rawLab.enabled = true;
        doc_.rawLab.adaptiveAutoDenoise = false;
        doc_.rawLab.denoiseMode = ph::DenoiseMode::DeepHybridNLM;
        doc_.rawLab.luminanceDenoise = 38.0f;
        doc_.rawLab.chrominanceDenoise = 50.0f;
        doc_.rawLab.detailRecovery = 75.0f;
        doc_.rawLab.opticalSharpness = true;
        doc_.rawLab.opticalSharpnessGlobal = 25.0f;
        doc_.rawLab.opticalSharpnessEdge = 20.0f;
    } else if (presetId == "landscape_pop") {
        doc_.develop.adaptiveLighting = 45.0f;
        doc_.develop.atmosphericDehaze = 35.0f;
        doc_.develop.microcontrast = 28.0f;
        doc_.develop.vibrancy = 24.0f;
        doc_.develop.highlights = -25.0f;
        doc_.develop.shadows = 20.0f;
    } else if (presetId == "cinema_800") {
        doc_.analog.enabled = true;
        doc_.analog.filmStock = ph::FilmStockId::CinemaTungsten800;
        doc_.analog.filmIntensity = 90.0f;
        doc_.analog.grainEnabled = true;
        doc_.analog.grainIntensity = 28.0f;
        doc_.analog.vignetteIntensity = -22.0f;
    } else if (presetId == "fine_art_bw") {
        doc_.fxStudio.monoLab.enabled = true;
        doc_.fxStudio.monoLab.filter = ph::ColorFilterId::Red;
        doc_.fxStudio.monoLab.filterStrength = 75.0f;
        doc_.fxStudio.monoLab.contrast = 32.0f;
        doc_.fxStudio.monoLab.structure = 36.0f;
        doc_.fxStudio.monoLab.amplifyWhites = 20.0f;
        doc_.fxStudio.monoLab.amplifyBlacks = 24.0f;
        doc_.fxStudio.monoLab.burnEdges = 35.0f;
    } else if (presetId == "hdr_dramatic") {
        doc_.fxStudio.hdrLab.enabled = true;
        doc_.fxStudio.hdrLab.toneCompression = 62.0f;
        doc_.fxStudio.hdrLab.structure = 42.0f;
        doc_.fxStudio.hdrLab.depth = 35.0f;
        doc_.fxStudio.hdrLab.saturation = 18.0f;
    } else if (presetId == "arch_straight") {
        doc_.geometry.verticalKeystone = -32.0f;
        doc_.geometry.volumeMode = ph::EdgeProjectionMode::HorizontalVertical;
        doc_.geometry.volumeStrength = 45.0f;
        doc_.geometry.autoCropAfterWarp = true;
    }
    pushHistory();
    emit paramsRevisionChanged();
    emit filterRackChanged();
    setStatus(QString("Applied preset: %1").arg(presetId));
    scheduleRender();
}

QVariant StudioController::getParam(const QString& k) const {
    // RawLab
    if (k == "pr.enabled") return doc_.rawLab.enabled;
    if (k == "pr.demosaic") return static_cast<int>(doc_.rawLab.demosaic);
    if (k == "pr.denoiseMode") return static_cast<int>(doc_.rawLab.denoiseMode);
    if (k == "pr.autoDenoise") return doc_.rawLab.adaptiveAutoDenoise;
    if (k == "pr.lumaDenoise") return doc_.rawLab.luminanceDenoise;
    if (k == "pr.chromaDenoise") return doc_.rawLab.chrominanceDenoise;
    if (k == "pr.detailRecovery") return doc_.rawLab.detailRecovery;
    if (k == "pr.deadPixel") return doc_.rawLab.deadPixelRemoval;
    if (k == "pr.autoLens") return doc_.rawLab.autoLensProfile;
    if (k == "pr.distortion") return doc_.rawLab.correctDistortion;
    if (k == "pr.distIntensity") return doc_.rawLab.distortionIntensity;
    if (k == "pr.manualK1") return doc_.rawLab.manualDistortionK1 * 100.0;
    if (k == "pr.ca") return doc_.rawLab.correctChromaticAberration;
    if (k == "pr.purpleFringe") return doc_.rawLab.caPurpleFringe;
    if (k == "pr.vignetting") return doc_.rawLab.correctVignetting;
    if (k == "pr.vigIntensity") return doc_.rawLab.vignettingIntensity;
    if (k == "pr.manualVig") return doc_.rawLab.manualVignetteAmount;
    if (k == "pr.optSharp") return doc_.rawLab.opticalSharpness;
    if (k == "pr.optSharpGlobal") return doc_.rawLab.opticalSharpnessGlobal;
    if (k == "pr.optSharpEdge") return doc_.rawLab.opticalSharpnessEdge;

    // Develop
    if (k == "dev.exposure") return doc_.develop.exposureEV;
    if (k == "dev.adaptiveLighting") return doc_.develop.adaptiveLighting;
    if (k == "dev.highlights") return doc_.develop.highlights;
    if (k == "dev.midtones") return doc_.develop.midtones;
    if (k == "dev.shadows") return doc_.develop.shadows;
    if (k == "dev.whites") return doc_.develop.whites;
    if (k == "dev.blacks") return doc_.develop.blacks;
    if (k == "dev.contrast") return doc_.develop.contrast;
    if (k == "dev.microcontrast") return doc_.develop.microcontrast;
    if (k == "dev.fineContrast") return doc_.develop.fineContrast;
    if (k == "dev.dehaze") return doc_.develop.atmosphericDehaze;
    if (k == "dev.tempK") return doc_.develop.temperatureK;
    if (k == "dev.tint") return doc_.develop.tint;
    if (k == "dev.vibrancy") return doc_.develop.vibrancy;
    if (k == "dev.saturation") return doc_.develop.saturation;
    if (k == "dev.softProof") return doc_.develop.softProofing;
    if (k == "dev.toneCurveEnabled") return doc_.develop.toneCurve.enabled;
    if (k == "dev.sharpenAmount") return doc_.develop.sharpenAmount;
    if (k == "dev.sharpenRadius") return doc_.develop.sharpenRadius;

    // Analog
    if (k == "an.enabled") return doc_.analog.enabled;
    if (k == "an.filmStock") return static_cast<int>(doc_.analog.filmStock);
    if (k == "an.filmIntensity") return doc_.analog.filmIntensity;
    if (k == "an.grainEnabled") return doc_.analog.grainEnabled;
    if (k == "an.grainIntensity") return doc_.analog.grainIntensity;
    if (k == "an.grainSize") return doc_.analog.grainSize;
    if (k == "an.grainRoughness") return doc_.analog.grainRoughness;
    if (k == "an.colorFilter") return static_cast<int>(doc_.analog.colorFilter);
    if (k == "an.filterDensity") return doc_.analog.colorFilterDensity;
    if (k == "an.chemicalTone") return static_cast<int>(doc_.analog.chemicalTone);
    if (k == "an.toneIntensity") return doc_.analog.toneIntensity;
    if (k == "an.splitHiHue") return doc_.analog.splitHighlightHue;
    if (k == "an.splitHiSat") return doc_.analog.splitHighlightSat;
    if (k == "an.splitShHue") return doc_.analog.splitShadowHue;
    if (k == "an.splitShSat") return doc_.analog.splitShadowSat;
    if (k == "an.splitBalance") return doc_.analog.splitBalance;
    if (k == "an.vignette") return doc_.analog.vignetteIntensity;
    if (k == "an.blurVignette") return doc_.analog.blurVignetteAmount;
    if (k == "an.lightLeakStyle") return doc_.analog.lightLeakStyle;
    if (k == "an.lightLeakIntensity") return doc_.analog.lightLeakIntensity;
    if (k == "an.frameStyle") return static_cast<int>(doc_.analog.frameStyle);
    if (k == "an.frameThickness") return doc_.analog.frameThickness;

    // Geometry
    if (k == "geo.horizon") return doc_.geometry.horizonAngleDeg;
    if (k == "geo.rotate90") return doc_.geometry.rotate90Steps;
    if (k == "geo.flipH") return doc_.geometry.flipHorizontal;
    if (k == "geo.flipV") return doc_.geometry.flipVertical;
    if (k == "geo.keystoneV") return doc_.geometry.verticalKeystone;
    if (k == "geo.keystoneH") return doc_.geometry.horizontalKeystone;
    if (k == "geo.aspectComp") return doc_.geometry.aspectRatioComp;
    if (k == "geo.volumeMode") return static_cast<int>(doc_.geometry.volumeMode);
    if (k == "geo.volumeStrength") return doc_.geometry.volumeStrength;
    if (k == "geo.fov") return doc_.geometry.fovDegrees;
    if (k == "geo.flexGridEnabled") return doc_.geometry.flexGrid.enabled;
    if (k == "geo.miniatureEnabled") return doc_.geometry.miniatureEnabled;
    if (k == "geo.miniatureY") return doc_.geometry.miniatureCenterY * 100.0;
    if (k == "geo.miniatureAngle") return doc_.geometry.miniatureAngleDeg;
    if (k == "geo.miniatureBlur") return doc_.geometry.miniatureBlurStrength;
    if (k == "geo.autoCrop") return doc_.geometry.autoCropAfterWarp;

    // FX Studio
    if (k == "fx.monoEnabled") return doc_.fxStudio.monoLab.enabled;
    if (k == "fx.monoBrightness") return doc_.fxStudio.monoLab.brightness;
    if (k == "fx.monoDynBright") return doc_.fxStudio.monoLab.dynamicBrightness;
    if (k == "fx.monoContrast") return doc_.fxStudio.monoLab.contrast;
    if (k == "fx.monoSoftCon") return doc_.fxStudio.monoLab.softContrast;
    if (k == "fx.monoWhites") return doc_.fxStudio.monoLab.amplifyWhites;
    if (k == "fx.monoBlacks") return doc_.fxStudio.monoLab.amplifyBlacks;
    if (k == "fx.monoStructure") return doc_.fxStudio.monoLab.structure;
    if (k == "fx.monoFineStruct") return doc_.fxStudio.monoLab.fineStructure;
    if (k == "fx.monoFilter") return static_cast<int>(doc_.fxStudio.monoLab.filter);
    if (k == "fx.monoTone") return static_cast<int>(doc_.fxStudio.monoLab.toning);
    if (k == "fx.monoToneStr") return doc_.fxStudio.monoLab.toningStrength;
    if (k == "fx.monoBurnEdges") return doc_.fxStudio.monoLab.burnEdges;

    if (k == "fx.retroEnabled") return doc_.fxStudio.retroLab.enabled;
    if (k == "fx.retroStyle") return doc_.fxStudio.retroLab.cameraStyle;
    if (k == "fx.retroDirt") return doc_.fxStudio.retroLab.dirtAndScratches;
    if (k == "fx.retroBokeh") return doc_.fxStudio.retroLab.lensBokehBlur;
    if (k == "fx.retroMotion") return doc_.fxStudio.retroLab.motionBlurAmount;
    if (k == "fx.retroEdgeCA") return doc_.fxStudio.retroLab.chromaticEdgeShift;
    if (k == "fx.retroLeak") return doc_.fxStudio.retroLab.lightLeak;
    if (k == "fx.retroFade") return doc_.fxStudio.retroLab.vintageFade;
    if (k == "fx.retroVig") return doc_.fxStudio.retroLab.vignette;

    if (k == "fx.noiseEnabled") return doc_.fxStudio.noiseLab.enabled;
    if (k == "fx.noiseAuto") return doc_.fxStudio.noiseLab.autoProfile;
    if (k == "fx.noiseContrast") return doc_.fxStudio.noiseLab.contrastNoise;
    if (k == "fx.noiseColor") return doc_.fxStudio.noiseLab.colorNoise;
    if (k == "fx.noiseEdge") return doc_.fxStudio.noiseLab.edgePreservation;

    if (k == "fx.sharpRaw") return doc_.fxStudio.focusLab.rawPreSharpenEnabled;
    if (k == "fx.sharpAdaptive") return doc_.fxStudio.focusLab.adaptiveSharpening;
    if (k == "fx.sharpMicro") return doc_.fxStudio.focusLab.microStructure;
    if (k == "fx.sharpOut") return doc_.fxStudio.focusLab.outputSharpenEnabled;
    if (k == "fx.sharpTarget") return static_cast<int>(doc_.fxStudio.focusLab.target);
    if (k == "fx.sharpStrength") return doc_.fxStudio.focusLab.outputStrength;
    if (k == "fx.sharpStructure") return doc_.fxStudio.focusLab.structure;

    if (k == "fx.hdrEnabled") return doc_.fxStudio.hdrLab.enabled;
    if (k == "fx.hdrComp") return doc_.fxStudio.hdrLab.toneCompression;
    if (k == "fx.hdrMethod") return doc_.fxStudio.hdrLab.methodStrength;
    if (k == "fx.hdrStructure") return doc_.fxStudio.hdrLab.structure;
    if (k == "fx.hdrDepth") return doc_.fxStudio.hdrLab.depth;
    if (k == "fx.hdrGlow") return doc_.fxStudio.hdrLab.dramaticGlow;
    if (k == "fx.hdrSat") return doc_.fxStudio.hdrLab.saturation;

    // Export
    if (k == "exp.format") return static_cast<int>(doc_.exportSettings.format);
    if (k == "exp.colorSpace") return static_cast<int>(doc_.exportSettings.colorSpace);
    if (k == "exp.quality") return doc_.exportSettings.quality;
    if (k == "exp.resize") return doc_.exportSettings.resizeEnabled;
    if (k == "exp.maxW") return doc_.exportSettings.maxWidth;
    if (k == "exp.watermark") return doc_.exportSettings.watermarkEnabled;
    if (k == "exp.watermarkText") return QString::fromStdString(doc_.exportSettings.watermarkText);

    return 0.0;
}

void StudioController::setParam(const QString& k, const QVariant& val) {
    float f = val.toFloat();
    int i = val.toInt();
    bool b = val.toBool();

    // RawLab
    if (k == "pr.enabled") doc_.rawLab.enabled = b;
    else if (k == "pr.demosaic") doc_.rawLab.demosaic = static_cast<ph::DemosaicAlgorithm>(i);
    else if (k == "pr.denoiseMode") doc_.rawLab.denoiseMode = static_cast<ph::DenoiseMode>(i);
    else if (k == "pr.autoDenoise") doc_.rawLab.adaptiveAutoDenoise = b;
    else if (k == "pr.lumaDenoise") doc_.rawLab.luminanceDenoise = f;
    else if (k == "pr.chromaDenoise") doc_.rawLab.chrominanceDenoise = f;
    else if (k == "pr.detailRecovery") doc_.rawLab.detailRecovery = f;
    else if (k == "pr.deadPixel") doc_.rawLab.deadPixelRemoval = f;
    else if (k == "pr.autoLens") doc_.rawLab.autoLensProfile = b;
    else if (k == "pr.distortion") doc_.rawLab.correctDistortion = b;
    else if (k == "pr.distIntensity") doc_.rawLab.distortionIntensity = f;
    else if (k == "pr.manualK1") doc_.rawLab.manualDistortionK1 = f * 0.01f;
    else if (k == "pr.ca") doc_.rawLab.correctChromaticAberration = b;
    else if (k == "pr.purpleFringe") doc_.rawLab.caPurpleFringe = f;
    else if (k == "pr.vignetting") doc_.rawLab.correctVignetting = b;
    else if (k == "pr.vigIntensity") doc_.rawLab.vignettingIntensity = f;
    else if (k == "pr.manualVig") doc_.rawLab.manualVignetteAmount = f;
    else if (k == "pr.optSharp") doc_.rawLab.opticalSharpness = b;
    else if (k == "pr.optSharpGlobal") doc_.rawLab.opticalSharpnessGlobal = f;
    else if (k == "pr.optSharpEdge") doc_.rawLab.opticalSharpnessEdge = f;

    // Develop
    else if (k == "dev.exposure") doc_.develop.exposureEV = f;
    else if (k == "dev.adaptiveLighting") doc_.develop.adaptiveLighting = f;
    else if (k == "dev.highlights") doc_.develop.highlights = f;
    else if (k == "dev.midtones") doc_.develop.midtones = f;
    else if (k == "dev.shadows") doc_.develop.shadows = f;
    else if (k == "dev.whites") doc_.develop.whites = f;
    else if (k == "dev.blacks") doc_.develop.blacks = f;
    else if (k == "dev.contrast") doc_.develop.contrast = f;
    else if (k == "dev.microcontrast") doc_.develop.microcontrast = f;
    else if (k == "dev.fineContrast") doc_.develop.fineContrast = f;
    else if (k == "dev.dehaze") doc_.develop.atmosphericDehaze = f;
    else if (k == "dev.tempK") doc_.develop.temperatureK = f;
    else if (k == "dev.tint") doc_.develop.tint = f;
    else if (k == "dev.vibrancy") doc_.develop.vibrancy = f;
    else if (k == "dev.saturation") doc_.develop.saturation = f;
    else if (k == "dev.softProof") doc_.develop.softProofing = b;
    else if (k == "dev.toneCurveEnabled") doc_.develop.toneCurve.enabled = b;
    else if (k == "dev.sharpenAmount") doc_.develop.sharpenAmount = f;
    else if (k == "dev.sharpenRadius") doc_.develop.sharpenRadius = f;

    // Analog
    else if (k == "an.enabled") doc_.analog.enabled = b;
    else if (k == "an.filmStock") { doc_.analog.filmStock = static_cast<ph::FilmStockId>(i); doc_.analog.enabled = true; }
    else if (k == "an.filmIntensity") doc_.analog.filmIntensity = f;
    else if (k == "an.grainEnabled") { doc_.analog.grainEnabled = b; if (b) doc_.analog.enabled = true; }
    else if (k == "an.grainIntensity") { doc_.analog.grainIntensity = f; doc_.analog.grainEnabled = true; doc_.analog.enabled = true; }
    else if (k == "an.grainSize") doc_.analog.grainSize = f;
    else if (k == "an.grainRoughness") doc_.analog.grainRoughness = f;
    else if (k == "an.colorFilter") { doc_.analog.colorFilter = static_cast<ph::ColorFilterId>(i); doc_.analog.enabled = true; }
    else if (k == "an.filterDensity") doc_.analog.colorFilterDensity = f;
    else if (k == "an.chemicalTone") { doc_.analog.chemicalTone = static_cast<ph::ChemicalToneId>(i); doc_.analog.enabled = true; }
    else if (k == "an.toneIntensity") doc_.analog.toneIntensity = f;
    else if (k == "an.splitHiHue") { doc_.analog.splitHighlightHue = f; doc_.analog.enabled = true; }
    else if (k == "an.splitHiSat") { doc_.analog.splitHighlightSat = f; doc_.analog.enabled = true; }
    else if (k == "an.splitShHue") { doc_.analog.splitShadowHue = f; doc_.analog.enabled = true; }
    else if (k == "an.splitShSat") { doc_.analog.splitShadowSat = f; doc_.analog.enabled = true; }
    else if (k == "an.splitBalance") doc_.analog.splitBalance = f;
    else if (k == "an.vignette") { doc_.analog.vignetteIntensity = f; doc_.analog.enabled = true; }
    else if (k == "an.blurVignette") { doc_.analog.blurVignetteAmount = f; doc_.analog.enabled = true; }
    else if (k == "an.lightLeakStyle") { doc_.analog.lightLeakStyle = i; doc_.analog.enabled = true; }
    else if (k == "an.lightLeakIntensity") { doc_.analog.lightLeakIntensity = f; doc_.analog.enabled = true; }
    else if (k == "an.frameStyle") { doc_.analog.frameStyle = static_cast<ph::FrameStyleId>(i); doc_.analog.enabled = true; }
    else if (k == "an.frameThickness") doc_.analog.frameThickness = f;

    // Geometry
    else if (k == "geo.horizon") doc_.geometry.horizonAngleDeg = f;
    else if (k == "geo.rotate90") doc_.geometry.rotate90Steps = ((i % 4) + 4) % 4;
    else if (k == "geo.flipH") doc_.geometry.flipHorizontal = b;
    else if (k == "geo.flipV") doc_.geometry.flipVertical = b;
    else if (k == "geo.keystoneV") doc_.geometry.verticalKeystone = f;
    else if (k == "geo.keystoneH") doc_.geometry.horizontalKeystone = f;
    else if (k == "geo.aspectComp") doc_.geometry.aspectRatioComp = f;
    else if (k == "geo.volumeMode") doc_.geometry.volumeMode = static_cast<ph::EdgeProjectionMode>(i);
    else if (k == "geo.volumeStrength") doc_.geometry.volumeStrength = f;
    else if (k == "geo.fov") doc_.geometry.fovDegrees = f;
    else if (k == "geo.flexGridEnabled") { doc_.geometry.flexGrid.enabled = b; doc_.geometry.flexGrid.ensureInitialized(); }
    else if (k == "geo.miniatureEnabled") doc_.geometry.miniatureEnabled = b;
    else if (k == "geo.miniatureY") doc_.geometry.miniatureCenterY = f * 0.01f;
    else if (k == "geo.miniatureAngle") doc_.geometry.miniatureAngleDeg = f;
    else if (k == "geo.miniatureBlur") doc_.geometry.miniatureBlurStrength = f;
    else if (k == "geo.autoCrop") doc_.geometry.autoCropAfterWarp = b;

    // FX Studio
    else if (k == "fx.monoEnabled") doc_.fxStudio.monoLab.enabled = b;
    else if (k == "fx.monoBrightness") doc_.fxStudio.monoLab.brightness = f;
    else if (k == "fx.monoDynBright") doc_.fxStudio.monoLab.dynamicBrightness = f;
    else if (k == "fx.monoContrast") doc_.fxStudio.monoLab.contrast = f;
    else if (k == "fx.monoSoftCon") doc_.fxStudio.monoLab.softContrast = f;
    else if (k == "fx.monoWhites") doc_.fxStudio.monoLab.amplifyWhites = f;
    else if (k == "fx.monoBlacks") doc_.fxStudio.monoLab.amplifyBlacks = f;
    else if (k == "fx.monoStructure") doc_.fxStudio.monoLab.structure = f;
    else if (k == "fx.monoFineStruct") doc_.fxStudio.monoLab.fineStructure = f;
    else if (k == "fx.monoFilter") doc_.fxStudio.monoLab.filter = static_cast<ph::ColorFilterId>(i);
    else if (k == "fx.monoTone") doc_.fxStudio.monoLab.toning = static_cast<ph::ChemicalToneId>(i);
    else if (k == "fx.monoToneStr") doc_.fxStudio.monoLab.toningStrength = f;
    else if (k == "fx.monoBurnEdges") doc_.fxStudio.monoLab.burnEdges = f;

    else if (k == "fx.retroEnabled") doc_.fxStudio.retroLab.enabled = b;
    else if (k == "fx.retroStyle") doc_.fxStudio.retroLab.cameraStyle = i;
    else if (k == "fx.retroDirt") doc_.fxStudio.retroLab.dirtAndScratches = f;
    else if (k == "fx.retroBokeh") doc_.fxStudio.retroLab.lensBokehBlur = f;
    else if (k == "fx.retroMotion") doc_.fxStudio.retroLab.motionBlurAmount = f;
    else if (k == "fx.retroEdgeCA") doc_.fxStudio.retroLab.chromaticEdgeShift = f;
    else if (k == "fx.retroLeak") doc_.fxStudio.retroLab.lightLeak = f;
    else if (k == "fx.retroFade") doc_.fxStudio.retroLab.vintageFade = f;
    else if (k == "fx.retroVig") doc_.fxStudio.retroLab.vignette = f;

    else if (k == "fx.noiseEnabled") doc_.fxStudio.noiseLab.enabled = b;
    else if (k == "fx.noiseAuto") doc_.fxStudio.noiseLab.autoProfile = b;
    else if (k == "fx.noiseContrast") doc_.fxStudio.noiseLab.contrastNoise = f;
    else if (k == "fx.noiseColor") doc_.fxStudio.noiseLab.colorNoise = f;
    else if (k == "fx.noiseEdge") doc_.fxStudio.noiseLab.edgePreservation = f;

    else if (k == "fx.sharpRaw") doc_.fxStudio.focusLab.rawPreSharpenEnabled = b;
    else if (k == "fx.sharpAdaptive") doc_.fxStudio.focusLab.adaptiveSharpening = f;
    else if (k == "fx.sharpMicro") doc_.fxStudio.focusLab.microStructure = f;
    else if (k == "fx.sharpOut") doc_.fxStudio.focusLab.outputSharpenEnabled = b;
    else if (k == "fx.sharpTarget") doc_.fxStudio.focusLab.target = static_cast<ph::OutputSharpenTarget>(i);
    else if (k == "fx.sharpStrength") doc_.fxStudio.focusLab.outputStrength = f;
    else if (k == "fx.sharpStructure") doc_.fxStudio.focusLab.structure = f;

    else if (k == "fx.hdrEnabled") doc_.fxStudio.hdrLab.enabled = b;
    else if (k == "fx.hdrComp") doc_.fxStudio.hdrLab.toneCompression = f;
    else if (k == "fx.hdrMethod") doc_.fxStudio.hdrLab.methodStrength = f;
    else if (k == "fx.hdrStructure") doc_.fxStudio.hdrLab.structure = f;
    else if (k == "fx.hdrDepth") doc_.fxStudio.hdrLab.depth = f;
    else if (k == "fx.hdrGlow") doc_.fxStudio.hdrLab.dramaticGlow = f;
    else if (k == "fx.hdrSat") doc_.fxStudio.hdrLab.saturation = f;

    // Export
    else if (k == "exp.format") doc_.exportSettings.format = static_cast<ph::ExportFormat>(i);
    else if (k == "exp.colorSpace") doc_.exportSettings.colorSpace = static_cast<ph::ColorSpace>(i);
    else if (k == "exp.quality") doc_.exportSettings.quality = i;
    else if (k == "exp.resize") doc_.exportSettings.resizeEnabled = b;
    else if (k == "exp.maxW") doc_.exportSettings.maxWidth = i;
    else if (k == "exp.watermark") doc_.exportSettings.watermarkEnabled = b;
    else if (k == "exp.watermarkText") doc_.exportSettings.watermarkText = val.toString().toStdString();

    pushHistory();
    ++paramsRevision_;
    emit paramsRevisionChanged();
    if (!k.startsWith("exp.")) scheduleRender();
}

void StudioController::setToneCurvePoints(int channel, const QVariantList& pts) {
    std::vector<ph::CurvePoint> vec;
    for (const auto& v : pts) {
        auto m = v.toMap();
        vec.push_back({m["x"].toFloat(), m["y"].toFloat()});
    }
    doc_.develop.toneCurve.enabled = true;
    if (channel == 0) doc_.develop.toneCurve.master = vec;
    else if (channel == 1) doc_.develop.toneCurve.red = vec;
    else if (channel == 2) doc_.develop.toneCurve.green = vec;
    else if (channel == 3) doc_.develop.toneCurve.blue = vec;
    pushHistory();
    ++paramsRevision_;
    emit paramsRevisionChanged();
    scheduleRender();
}

QVariantList StudioController::getToneCurvePoints(int channel) const {
    const auto& vec = (channel == 1) ? doc_.develop.toneCurve.red
                    : (channel == 2) ? doc_.develop.toneCurve.green
                    : (channel == 3) ? doc_.develop.toneCurve.blue
                    : doc_.develop.toneCurve.master;
    QVariantList out;
    for (const auto& p : vec) {
        QVariantMap m; m["x"] = p.x; m["y"] = p.y;
        out.append(m);
    }
    return out;
}

void StudioController::setHslBand(int bandIdx, const QString& field, double value) {
    if (bandIdx < 0 || bandIdx >= 8) return;
    auto& b = doc_.develop.hslBands[bandIdx];
    if (field == "hue") b.hueShift = static_cast<float>(value);
    else if (field == "sat") b.saturation = static_cast<float>(value);
    else if (field == "lum") b.luminance = static_cast<float>(value);
    else if (field == "uni") b.uniformity = static_cast<float>(value);
    pushHistory();
    ++paramsRevision_;
    emit paramsRevisionChanged();
    scheduleRender();
}

double StudioController::getHslBand(int bandIdx, const QString& field) const {
    if (bandIdx < 0 || bandIdx >= 8) return 0.0;
    const auto& b = doc_.develop.hslBands[bandIdx];
    if (field == "hue") return b.hueShift;
    if (field == "sat") return b.saturation;
    if (field == "lum") return b.luminance;
    if (field == "uni") return b.uniformity;
    return 0.0;
}

QVariantList StudioController::localLayers() const {
    QVariantList out;
    for (size_t i = 0; i < doc_.localLayers.size(); ++i) {
        const auto& l = doc_.localLayers[i];
        QVariantMap m;
        m["index"] = static_cast<int>(i);
        m["name"] = QString::fromStdString(l.name);
        m["type"] = static_cast<int>(l.type);
        m["enabled"] = l.enabled;
        m["negative"] = l.negativePoint;
        m["invert"] = l.invertMask;
        m["x"] = l.x; m["y"] = l.y;
        m["radius"] = l.radius;
        m["chromaSel"] = l.chromaSelectivity;
        m["lumaSel"] = l.lumaSelectivity;
        m["exposure"] = l.exposureEV;
        m["contrast"] = l.contrast;
        m["microcontrast"] = l.microcontrast;
        m["shadows"] = l.shadows;
        m["highlights"] = l.highlights;
        m["dehaze"] = l.dehaze;
        m["temp"] = l.temperatureDelta;
        m["sat"] = l.saturation;
        m["sharpness"] = l.sharpness;
        out.append(m);
    }
    return out;
}

void StudioController::setSelectedLocalLayer(int idx) {
    selectedLocalLayer_ = idx;
    emit localLayersChanged();
    if (showMaskOverlay_) scheduleRender();
}

void StudioController::addLocalLayer(int maskType, double nx, double ny) {
    ph::LocalAdjustmentLayer layer;
    layer.type = static_cast<ph::LocalMaskType>(maskType);
    layer.x = static_cast<float>(std::clamp(nx, 0.05, 0.95));
    layer.y = static_cast<float>(std::clamp(ny, 0.05, 0.95));
    layer.x2 = layer.x;
    layer.y2 = std::min(0.95f, layer.y + 0.25f);
    layer.id = "loc_" + std::to_string(doc_.localLayers.size() + 1);
    const char* names[] = {"ChromaPoint", "Control Line", "Radial Mask", "Luminosity Mask", "Hue Mask", "Brush"};
    layer.name = std::string(names[std::clamp(maskType, 0, 5)]) + " #" + std::to_string(doc_.localLayers.size() + 1);
    layer.exposureEV = 0.35f;
    doc_.localLayers.push_back(layer);
    selectedLocalLayer_ = static_cast<int>(doc_.localLayers.size()) - 1;
    pushHistory();
    emit localLayersChanged();
    setStatus(QString("Added %1 at (%2, %3)").arg(QString::fromStdString(layer.name)).arg(nx, 0, 'f', 2).arg(ny, 0, 'f', 2));
    scheduleRender();
}

void StudioController::removeLocalLayer(int idx) {
    if (idx < 0 || idx >= static_cast<int>(doc_.localLayers.size())) return;
    doc_.localLayers.erase(doc_.localLayers.begin() + idx);
    selectedLocalLayer_ = doc_.localLayers.empty() ? -1 : std::min(idx, static_cast<int>(doc_.localLayers.size()) - 1);
    pushHistory();
    emit localLayersChanged();
    scheduleRender();
}

void StudioController::moveLocalLayer(int idx, double nx, double ny) {
    if (idx < 0 || idx >= static_cast<int>(doc_.localLayers.size())) return;
    doc_.localLayers[idx].x = static_cast<float>(std::clamp(nx, 0.0, 1.0));
    doc_.localLayers[idx].y = static_cast<float>(std::clamp(ny, 0.0, 1.0));
    emit localLayersChanged();
    scheduleRender();
}

void StudioController::setLocalLayerParam(int idx, const QString& field, const QVariant& value) {
    if (idx < 0 || idx >= static_cast<int>(doc_.localLayers.size())) return;
    auto& l = doc_.localLayers[idx];
    float f = value.toFloat();
    bool b = value.toBool();
    if (field == "enabled") l.enabled = b;
    else if (field == "negative") l.negativePoint = b;
    else if (field == "invert") l.invertMask = b;
    else if (field == "radius") l.radius = f;
    else if (field == "chromaSel") l.chromaSelectivity = f;
    else if (field == "lumaSel") l.lumaSelectivity = f;
    else if (field == "exposure") l.exposureEV = f;
    else if (field == "contrast") l.contrast = f;
    else if (field == "microcontrast") l.microcontrast = f;
    else if (field == "shadows") l.shadows = f;
    else if (field == "highlights") l.highlights = f;
    else if (field == "dehaze") l.dehaze = f;
    else if (field == "temp") l.temperatureDelta = f;
    else if (field == "sat") l.saturation = f;
    else if (field == "sharpness") l.sharpness = f;
    pushHistory();
    emit localLayersChanged();
    scheduleRender();
}

QVariantList StudioController::filterRack() const {
    static const char* kNames[] = {
        "Dynamic Contrast", "Band Contrast", "Micro-Detail Boost", "Soft Diffusion Glow",
        "Polarization", "Warming 1B Filter", "Graduated ND", "Bi-Color Filter",
        "Bleach Bypass", "Cross Processing", "Sunlight", "Foliage Boost",
        "Radiance & Warmth", "Center Spotlight", "Twilight Blue", "Film Noir"
    };
    QVariantList out;
    for (size_t i = 0; i < doc_.fxStudio.filterRack.size(); ++i) {
        const auto& n = doc_.fxStudio.filterRack[i];
        QVariantMap m;
        m["index"] = static_cast<int>(i);
        m["type"] = static_cast<int>(n.type);
        m["name"] = QString::fromLatin1(kNames[std::clamp(static_cast<int>(n.type), 0, 15)]);
        m["enabled"] = n.enabled;
        m["opacity"] = n.opacity;
        m["param1"] = n.param1;
        m["param2"] = n.param2;
        m["param3"] = n.param3;
        out.append(m);
    }
    return out;
}

void StudioController::addFilterRackNode(int filterType) {
    ph::FilterRackNode n;
    n.id = "cfx_" + std::to_string(doc_.fxStudio.filterRack.size() + 1);
    n.type = static_cast<ph::FilterRackType>(std::clamp(filterType, 0, 15));
    n.enabled = true;
    n.opacity = 80.0f;
    n.param1 = 45.0f;
    n.param2 = 30.0f;
    n.param3 = 20.0f;
    doc_.fxStudio.filterRack.push_back(n);
    pushHistory();
    emit filterRackChanged();
    scheduleRender();
}

void StudioController::removeFilterRackNode(int idx) {
    if (idx < 0 || idx >= static_cast<int>(doc_.fxStudio.filterRack.size())) return;
    doc_.fxStudio.filterRack.erase(doc_.fxStudio.filterRack.begin() + idx);
    pushHistory();
    emit filterRackChanged();
    scheduleRender();
}

void StudioController::setFilterRackParam(int idx, const QString& field, const QVariant& value) {
    if (idx < 0 || idx >= static_cast<int>(doc_.fxStudio.filterRack.size())) return;
    auto& n = doc_.fxStudio.filterRack[idx];
    if (field == "enabled") n.enabled = value.toBool();
    else if (field == "opacity") n.opacity = value.toFloat();
    else if (field == "param1") n.param1 = value.toFloat();
    else if (field == "param2") n.param2 = value.toFloat();
    else if (field == "param3") n.param3 = value.toFloat();
    pushHistory();
    emit filterRackChanged();
    scheduleRender();
}

QVariantList StudioController::pointGrades() const {
    QVariantList out;
    for (size_t i = 0; i < doc_.fxStudio.pointGrades.size(); ++i) {
        const auto& p = doc_.fxStudio.pointGrades[i];
        QVariantMap m;
        m["index"] = static_cast<int>(i);
        m["x"] = p.x; m["y"] = p.y; m["radius"] = p.radius;
        m["brightness"] = p.brightness; m["contrast"] = p.contrast;
        m["saturation"] = p.saturation; m["structure"] = p.structure;
        m["shadows"] = p.shadows; m["warmth"] = p.warmth;
        out.append(m);
    }
    return out;
}

void StudioController::setSelectedPointGradeNode(int idx) {
    selectedPointGradeNode_ = idx;
    emit pointGradesChanged();
}

void StudioController::addPointGradeNode(double nx, double ny) {
    ph::PointGradeNode pt;
    pt.id = "viv_" + std::to_string(doc_.fxStudio.pointGrades.size() + 1);
    pt.x = static_cast<float>(std::clamp(nx, 0.05, 0.95));
    pt.y = static_cast<float>(std::clamp(ny, 0.05, 0.95));
    pt.brightness = 15.0f;
    pt.structure = 18.0f;
    doc_.fxStudio.pointGrades.push_back(pt);
    selectedPointGradeNode_ = static_cast<int>(doc_.fxStudio.pointGrades.size()) - 1;
    pushHistory();
    emit pointGradesChanged();
    scheduleRender();
}

void StudioController::removePointGradeNode(int idx) {
    if (idx < 0 || idx >= static_cast<int>(doc_.fxStudio.pointGrades.size())) return;
    doc_.fxStudio.pointGrades.erase(doc_.fxStudio.pointGrades.begin() + idx);
    selectedPointGradeNode_ = doc_.fxStudio.pointGrades.empty() ? -1 : 0;
    pushHistory();
    emit pointGradesChanged();
    scheduleRender();
}

void StudioController::movePointGradeNode(int idx, double nx, double ny) {
    if (idx < 0 || idx >= static_cast<int>(doc_.fxStudio.pointGrades.size())) return;
    doc_.fxStudio.pointGrades[idx].x = static_cast<float>(std::clamp(nx, 0.0, 1.0));
    doc_.fxStudio.pointGrades[idx].y = static_cast<float>(std::clamp(ny, 0.0, 1.0));
    emit pointGradesChanged();
    scheduleRender();
}

void StudioController::setPointGradeParam(int idx, const QString& field, const QVariant& value) {
    if (idx < 0 || idx >= static_cast<int>(doc_.fxStudio.pointGrades.size())) return;
    auto& p = doc_.fxStudio.pointGrades[idx];
    float f = value.toFloat();
    if (field == "radius") p.radius = f;
    else if (field == "brightness") p.brightness = f;
    else if (field == "contrast") p.contrast = f;
    else if (field == "saturation") p.saturation = f;
    else if (field == "structure") p.structure = f;
    else if (field == "shadows") p.shadows = f;
    else if (field == "warmth") p.warmth = f;
    pushHistory();
    emit pointGradesChanged();
    scheduleRender();
}

void StudioController::runAutoHorizon() {
    float ang = ph::estimateAutoHorizonAngle(previewSource_);
    doc_.geometry.horizonAngleDeg = -ang;
    pushHistory();
    ++paramsRevision_;
    emit paramsRevisionChanged();
    setStatus(QString("Auto-Horizon leveled by %1°").arg(doc_.geometry.horizonAngleDeg, 0, 'f', 2));
    scheduleRender();
}

void StudioController::setFlexGridVertex(int col, int row, double dx, double dy) {
    doc_.geometry.flexGrid.enabled = true;
    doc_.geometry.flexGrid.ensureInitialized();
    if (col < 0 || col >= doc_.geometry.flexGrid.cols || row < 0 || row >= doc_.geometry.flexGrid.rows) return;
    doc_.geometry.flexGrid.offsets[static_cast<size_t>(row) * doc_.geometry.flexGrid.cols + col] = {
        static_cast<float>(std::clamp(dx, -0.25, 0.25)),
        static_cast<float>(std::clamp(dy, -0.25, 0.25))
    };
    pushHistory();
    ++paramsRevision_;
    emit paramsRevisionChanged();
    scheduleRender();
}

void StudioController::resetFlexGridMesh() {
    doc_.geometry.flexGrid.offsets.clear();
    doc_.geometry.flexGrid.ensureInitialized();
    doc_.geometry.flexGrid.enabled = false;
    pushHistory();
    ++paramsRevision_;
    emit paramsRevisionChanged();
    scheduleRender();
}

void StudioController::saveSidecar() {
    if (doc_.sourcePath.empty() || doc_.sourcePath.rfind("demo://", 0) == 0) {
        QString demoPath = QDir::homePath() + "/KuvaHaus_Demo.khsidecar";
        QFile f(demoPath);
        if (f.open(QIODevice::WriteOnly)) {
            f.write(QByteArray::fromStdString(ph::serializeEditDocumentJson(doc_)));
            setStatus(QString("Saved sidecar -> %1").arg(demoPath));
        }
        return;
    }
    if (ph::saveSidecarFile(doc_.sourcePath, doc_)) {
        setStatus(QString("Saved non-destructive sidecar for %1").arg(fileName()));
    } else {
        setStatus(QStringLiteral("Failed to write sidecar file"));
    }
}

void StudioController::exportCurrentImage(const QString& explicitPath) {
    setStatus(QStringLiteral("Rendering full-resolution export..."));
    ph::PipelineStageTiming timing;
    auto fullOut = pipeline_.process(fullSource_, doc_, false, &timing);
    ph::ExportParams ep = doc_.exportSettings;
    if (ep.outputDir.empty()) {
        ep.outputDir = (QDir::homePath() + "/Pictures/KuvaHausExports").toStdString();
    }
    QString cleanPath = explicitPath;
    if (cleanPath.startsWith("file://")) cleanPath = QUrl(cleanPath).toLocalFile();
    auto res = ph::exportImage(fullOut, ep, cleanPath.toStdString());
    if (res.ok) {
        setStatus(QString("Exported %1 (%2 KB) in %3 ms")
                      .arg(QString::fromStdString(res.outputPath))
                      .arg(res.bytesWritten / 1024)
                      .arg(timing.totalMs, 0, 'f', 1));
    } else {
        setStatus(QString("Export failed: %1").arg(QString::fromStdString(res.error)));
    }
}

void StudioController::scheduleRender() {
    debounceTimer_.start();
}

void StudioController::triggerRender() {
    if (previewSource_.empty()) return;
    if (isProcessing_) {
        renderPending_ = true;
        return;
    }
    isProcessing_ = true;
    emit isProcessingChanged();

    auto srcCopy = previewSource_;
    auto docCopy = doc_;
    bool hiClip = showHighlightClip_;
    bool shClip = showShadowClip_;
    int zone = previewZone_;
    bool maskOverlay = showMaskOverlay_;
    int selLayer = selectedLocalLayer_;

    auto future = QtConcurrent::run([srcCopy, docCopy, hiClip, shClip, zone, maskOverlay, selLayer]() -> RenderOutput {
        ph::UnifiedPipeline pipe;
        ph::PipelineStageTiming timing;
        auto processed = pipe.process(srcCopy, docCopy, true, &timing);
        RenderOutput out;
        out.histogram = processed.computeHistogram();
        out.processedQImage = bufferToQImage(processed, hiClip, shClip, zone);
        if (maskOverlay && selLayer >= 0 && selLayer < static_cast<int>(docCopy.localLayers.size())) {
            auto m = ph::computeLocalMaskOverlay(processed, docCopy.localLayers[selLayer]);
            int w = out.processedQImage.width(), h = out.processedQImage.height();
            for (int y = 0; y < h; ++y) {
                uchar* line = out.processedQImage.scanLine(y);
                for (int x = 0; x < w; ++x) {
                    float a = m[static_cast<size_t>(y) * w + x] * 0.55f;
                    if (a > 0.01f) {
                        line[x * 4 + 0] = static_cast<uchar>(line[x * 4 + 0] * (1.0f - a) + 245.0f * a);
                        line[x * 4 + 1] = static_cast<uchar>(line[x * 4 + 1] * (1.0f - a) + 95.0f * a);
                        line[x * 4 + 2] = static_cast<uchar>(line[x * 4 + 2] * (1.0f - a) + 42.0f * a);
                    }
                }
            }
        }
        out.renderMs = timing.totalMs;
        return out;
    });
    renderWatcher_.setFuture(future);
}

void StudioController::renderSynchronously() {
    if (previewSource_.empty()) return;
    ph::PipelineStageTiming timing;
    auto processed = pipeline_.process(previewSource_, doc_, true, &timing);
    RenderOutput out;
    out.histogram = processed.computeHistogram();
    out.processedQImage = bufferToQImage(processed, showHighlightClip_, showShadowClip_, previewZone_);
    out.renderMs = timing.totalMs;
    applyRenderOutput(out);
}

void StudioController::onRenderFinished() {
    applyRenderOutput(renderWatcher_.result());
    isProcessing_ = false;
    emit isProcessingChanged();
    if (renderPending_) {
        renderPending_ = false;
        triggerRender();
    }
}

void StudioController::applyRenderOutput(const RenderOutput& out) {
    if (provider_) {
        provider_->setProcessedImage(out.processedQImage);
    }
    lastRenderMs_ = out.renderMs;
    ++imageRevision_;
    emit imageRevisionChanged();

    histR_.clear(); histG_.clear(); histB_.clear(); histL_.clear();
    double invMax = 1.0 / std::max<uint32_t>(1, out.histogram.maxCount);
    for (int i = 0; i < 256; ++i) {
        histR_.append(std::min(1.0, out.histogram.r[i] * invMax));
        histG_.append(std::min(1.0, out.histogram.g[i] * invMax));
        histB_.append(std::min(1.0, out.histogram.b[i] * invMax));
        histL_.append(std::min(1.0, out.histogram.luma[i] * invMax));
    }
    hiClipPct_ = out.histogram.clippedHighlightsPct;
    shClipPct_ = out.histogram.clippedShadowsPct;
    emit histogramChanged();
}

void StudioController::setStatus(const QString& msg) {
    statusMessage_ = msg;
    emit statusMessageChanged();
}

QImage StudioController::renderCurrentForAi(int maxDim) const {
    if (fullSource_.empty()) return {};
    ph::ImageBuffer src = fullSource_.makePreview(std::clamp(maxDim, 256, 2048));
    auto processed = pipeline_.process(src, doc_, false);
    return bufferToQImage(processed, false, false, -1);
}

void StudioController::applyAiParameterPatch(const QVariantMap& patch) {
    if (patch.isEmpty()) return;
    // Apply all AI keys cleanly in one batch, then push a single Undo step
    auto savedHist = history_;
    int savedIdx = historyIdx_;
    for (auto it = patch.begin(); it != patch.end(); ++it) {
        setParam(it.key(), it.value());
    }
    history_ = std::move(savedHist);
    historyIdx_ = savedIdx;
    pushHistory();
    ++paramsRevision_;
    emit paramsRevisionChanged();
    scheduleRender();
}

void StudioController::applyAiEditedImage(const QImage& editedImg, const QString& label) {
    if (editedImg.isNull()) return;
    if (preAiBackupSource_.empty() && !fullSource_.empty()) {
        preAiBackupSource_ = fullSource_.clone();
    }
    QImage rgba = editedImg.convertToFormat(QImage::Format_RGBA8888);
    int w = rgba.width(), h = rgba.height();
    ph::ImageBuffer buf(w, h);
    buf.colorSpace = ph::ColorSpace::LinearRec2020;
    buf.metadata = fullSource_.metadata;
    buf.metadata.rawWidth = w;
    buf.metadata.rawHeight = h;

    for (int y = 0; y < h; ++y) {
        const uchar* line = rgba.constScanLine(y);
        for (int x = 0; x < w; ++x) {
            ph::RGBf lin{
                ph::srgbToLinear(line[x * 4 + 0] / 255.0f),
                ph::srgbToLinear(line[x * 4 + 1] / 255.0f),
                ph::srgbToLinear(line[x * 4 + 2] / 255.0f)
            };
            buf.setRGB(x, y, ph::linearSRGBToRec2020(lin));
        }
    }

    fullSource_ = std::move(buf);
    previewSource_ = fullSource_.makePreview(1080);
    // Reset edits to clean neutral pass-through so the AI edit is not double-processed
    std::string keepSrc = doc_.sourcePath;
    doc_ = ph::EditDocument{};
    doc_.sourcePath = keepSrc;
    doc_.rawLab.enabled = false;
    doc_.develop.vibrancy = 0.0f;
    doc_.develop.sharpenAmount = 0.0f;
    pushHistory();
    emit documentChanged();
    emit paramsRevisionChanged();
    setStatus(QString("Loaded %1 into live canvas — continue refining in any studio or Revert to Original").arg(label));
    scheduleRender();
}

void StudioController::revertAiEditedImage() {
    if (preAiBackupSource_.empty()) return;
    fullSource_ = std::move(preAiBackupSource_);
    preAiBackupSource_ = ph::ImageBuffer{};
    previewSource_ = fullSource_.makePreview(1080);
    std::string keepSrc = doc_.sourcePath;
    doc_ = ph::EditDocument{};
    doc_.sourcePath = keepSrc;
    pushHistory();
    updateOriginalDisplay();
    emit documentChanged();
    emit paramsRevisionChanged();
    setStatus(QStringLiteral("Reverted to original untouched source image"));
    scheduleRender();
}
