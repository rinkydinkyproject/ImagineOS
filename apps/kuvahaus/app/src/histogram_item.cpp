#include "histogram_item.hpp"

#include <QPainter>
#include <QPainterPath>

HistogramItem::HistogramItem(QQuickItem* parent) : QQuickPaintedItem(parent) {
    setAntialiasing(true);
    setRenderTarget(QQuickPaintedItem::FramebufferObject);
}

void HistogramItem::paint(QPainter* painter) {
    const qreal w = width();
    const qreal h = height();
    if (w <= 4 || h <= 4) return;

    painter->fillRect(QRectF(0, 0, w, h), QColor(18, 21, 27));

    // Subtle 4-zone vertical exposure guides
    painter->setPen(QPen(QColor(255, 255, 255, 22), 1.0));
    for (int i = 1; i < 4; ++i) {
        qreal gx = w * (i / 4.0);
        painter->drawLine(QPointF(gx, 0), QPointF(gx, h));
    }

    auto drawChannel = [&](const QVariantList& bins, const QColor& fillCol, const QColor& strokeCol) {
        if (bins.size() < 2) return;
        QPainterPath path;
        path.moveTo(0, h);
        const int n = bins.size();
        for (int i = 0; i < n; ++i) {
            qreal x = w * (static_cast<qreal>(i) / (n - 1));
            qreal v = std::clamp(bins[i].toDouble(), 0.0, 1.0);
            qreal y = h - v * (h - 6.0);
            path.lineTo(x, y);
        }
        path.lineTo(w, h);
        path.closeSubpath();

        painter->setPen(Qt::NoPen);
        painter->setBrush(fillCol);
        painter->drawPath(path);

        painter->setPen(QPen(strokeCol, 1.1));
        painter->setBrush(Qt::NoBrush);
        painter->drawPath(path);
    };

    painter->setCompositionMode(QPainter::CompositionMode_Plus);
    drawChannel(r_, QColor(235, 68, 72, 95), QColor(245, 95, 95, 190));
    drawChannel(g_, QColor(72, 215, 115, 95), QColor(95, 230, 135, 190));
    drawChannel(b_, QColor(74, 145, 250, 95), QColor(105, 168, 255, 190));
    painter->setCompositionMode(QPainter::CompositionMode_SourceOver);
    drawChannel(l_, QColor(225, 230, 240, 38), QColor(235, 240, 248, 175));

    // Clipping warning triangles at top-left (shadows) and top-right (highlights)
    if (shClip_ > 0.2) {
        painter->setBrush(QColor(72, 148, 255));
        painter->setPen(Qt::NoPen);
        painter->drawEllipse(QPointF(8, 8), 4.0, 4.0);
    }
    if (hiClip_ > 0.2) {
        painter->setBrush(QColor(250, 75, 75));
        painter->setPen(Qt::NoPen);
        painter->drawEllipse(QPointF(w - 8, 8), 4.0, 4.0);
    }
}
