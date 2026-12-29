#include "image_provider.hpp"

#include <QMutexLocker>

LiveImageProvider::LiveImageProvider()
    : QQuickImageProvider(QQuickImageProvider::Image) {}

QImage LiveImageProvider::requestImage(const QString& id, QSize* size, const QSize& requestedSize) {
    QMutexLocker lock(&mutex_);
    // Strip cache-busting query string (?v=123)
    QString key = id.section('?', 0, 0);
    QImage img;
    if (key == QStringLiteral("processed")) {
        img = processed_;
    } else if (key == QStringLiteral("original")) {
        img = original_;
    } else if (key.startsWith(QStringLiteral("thumb/"))) {
        img = thumbs_.value(key.mid(6));
    }

    if (img.isNull()) {
        img = QImage(64, 64, QImage::Format_RGBA8888);
        img.fill(QColor(24, 27, 34));
    }
    if (requestedSize.isValid() && !requestedSize.isEmpty()) {
        img = img.scaled(requestedSize, Qt::KeepAspectRatio, Qt::SmoothTransformation);
    }
    if (size) *size = img.size();
    return img;
}

void LiveImageProvider::setProcessedImage(const QImage& img) {
    QMutexLocker lock(&mutex_);
    processed_ = img.copy();
}

void LiveImageProvider::setOriginalImage(const QImage& img) {
    QMutexLocker lock(&mutex_);
    original_ = img.copy();
}

void LiveImageProvider::setThumbnail(const QString& key, const QImage& img) {
    QMutexLocker lock(&mutex_);
    thumbs_.insert(key, img.copy());
}

bool LiveImageProvider::hasThumbnail(const QString& key) {
    QMutexLocker lock(&mutex_);
    return thumbs_.contains(key);
}
