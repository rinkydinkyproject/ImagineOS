#include "photo_drag_tile.hpp"

#include <QCursor>
#include <QDrag>
#include <QFileInfo>
#include <QImage>
#include <QMimeData>
#include <QMouseEvent>
#include <QPixmap>
#include <QUrl>

PhotoDragTile::PhotoDragTile(QQuickItem* parent) : QQuickItem(parent) {
    setAcceptedMouseButtons(Qt::LeftButton);
    setCursor(Qt::OpenHandCursor);
}

void PhotoDragTile::setStagedFilePath(const QString& p) {
    if (stagedFilePath_ == p) return;
    stagedFilePath_ = p;
    emit stagedFilePathChanged();
}

void PhotoDragTile::mousePressEvent(QMouseEvent* event) {
    pressPos_ = event->position();
    dragging_ = false;
    setCursor(Qt::ClosedHandCursor);
    event->accept();
}

void PhotoDragTile::mouseMoveEvent(QMouseEvent* event) {
    if (dragging_) return;
    if ((event->position() - pressPos_).manhattanLength() < 8.0) return;

    dragging_ = true;
    emit dragRequested();

    if (stagedFilePath_.isEmpty() || !QFileInfo::exists(stagedFilePath_)) {
        dragging_ = false;
        setCursor(Qt::OpenHandCursor);
        return;
    }

    auto* drag = new QDrag(this);
    auto* mime = new QMimeData();
    mime->setUrls({QUrl::fromLocalFile(stagedFilePath_)});
    QImage img(stagedFilePath_);
    if (!img.isNull()) {
        mime->setImageData(img);
        QPixmap thumb = QPixmap::fromImage(img.scaled(96, 96, Qt::KeepAspectRatio, Qt::SmoothTransformation));
        drag->setPixmap(thumb);
        drag->setHotSpot(QPoint(thumb.width() / 2, thumb.height() / 2));
    }
    drag->setMimeData(mime);
    drag->exec(Qt::CopyAction);
    dragging_ = false;
    setCursor(Qt::OpenHandCursor);
    emit dragCompleted();
}

void PhotoDragTile::mouseReleaseEvent(QMouseEvent* /*event*/) {
    dragging_ = false;
    setCursor(Qt::OpenHandCursor);
}
