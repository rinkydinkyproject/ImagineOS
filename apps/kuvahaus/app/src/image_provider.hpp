#pragma once

#include <QImage>
#include <QMutex>
#include <QQuickImageProvider>
#include <QHash>

class LiveImageProvider : public QQuickImageProvider {
public:
    LiveImageProvider();

    QImage requestImage(const QString& id, QSize* size, const QSize& requestedSize) override;

    void setProcessedImage(const QImage& img);
    void setOriginalImage(const QImage& img);
    void setThumbnail(const QString& key, const QImage& img);
    bool hasThumbnail(const QString& key);

private:
    QMutex mutex_;
    QImage processed_;
    QImage original_;
    QHash<QString, QImage> thumbs_;
};
