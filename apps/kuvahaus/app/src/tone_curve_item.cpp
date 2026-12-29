#include "tone_curve_item.hpp"
#include "kuvahaus/color_science.hpp"

#include <QMouseEvent>
#include <QPainter>
#include <QPainterPath>
#include <QVariantMap>
#include <algorithm>
#include <cmath>

ToneCurveItem::ToneCurveItem(QQuickItem* parent) : QQuickPaintedItem(parent) {
    setAcceptedMouseButtons(Qt::LeftButton | Qt::RightButton);
    setAntialiasing(true);
}

QVariantList ToneCurveItem::points() const {
    QVariantList out;
    for (const auto& [x, y] : pts_) {
        QVariantMap m;
        m[QStringLiteral("x")] = x;
        m[QStringLiteral("y")] = y;
        out.append(m);
    }
    return out;
}

void ToneCurveItem::setPoints(const QVariantList& pts) {
    std::vector<std::pair<float, float>> parsed;
    for (const auto& v : pts) {
        QVariantMap m = v.toMap();
        parsed.emplace_back(m.value(QStringLiteral("x")).toFloat(),
                            m.value(QStringLiteral("y")).toFloat());
    }
    if (parsed.size() >= 2) {
        pts_ = std::move(parsed);
        update();
        emit pointsChanged();
    }
}

void ToneCurveItem::resetCurve() {
    pts_ = {{0.0f, 0.0f}, {0.25f, 0.25f}, {0.75f, 0.75f}, {1.0f, 1.0f}};
    update();
    emit pointsChanged();
    emit curveEdited(points());
}

void ToneCurveItem::paint(QPainter* painter) {
    const qreal pad = 8.0;
    const qreal w = width() - 2 * pad;
    const qreal h = height() - 2 * pad;
    if (w <= 4 || h <= 4) return;

    painter->fillRect(boundingRect(), QColor(18, 21, 27));

    // 4x4 grid + identity diagonal
    painter->setPen(QPen(QColor(255, 255, 255, 24), 1.0));
    for (int i = 0; i <= 4; ++i) {
        qreal t = i / 4.0;
        painter->drawLine(QPointF(pad + t * w, pad), QPointF(pad + t * w, pad + h));
        painter->drawLine(QPointF(pad, pad + t * h), QPointF(pad + w, pad + t * h));
    }
    painter->setPen(QPen(QColor(255, 255, 255, 45), 1.0, Qt::DashLine));
    painter->drawLine(QPointF(pad, pad + h), QPointF(pad + w, pad));

    // Spline curve
    auto lut = ph::buildToneCurveLUT(pts_);
    QPainterPath path;
    constexpr int steps = 128;
    for (int i = 0; i <= steps; ++i) {
        float x = static_cast<float>(i) / steps;
        float y = lut.eval(x);
        QPointF p(pad + x * w, pad + (1.0f - y) * h);
        if (i == 0) path.moveTo(p); else path.lineTo(p);
    }
    painter->setPen(QPen(lineColor_, 2.0));
    painter->setBrush(Qt::NoBrush);
    painter->drawPath(path);

    // Control handles
    for (size_t i = 0; i < pts_.size(); ++i) {
        QPointF p(pad + pts_[i].first * w, pad + (1.0f - pts_[i].second) * h);
        painter->setPen(QPen(QColor(20, 24, 30), 1.5));
        painter->setBrush(static_cast<int>(i) == activeIdx_ ? QColor(245, 166, 35) : lineColor_);
        painter->drawEllipse(p, 5.0, 5.0);
    }
}

void ToneCurveItem::mousePressEvent(QMouseEvent* event) {
    const qreal pad = 8.0;
    const qreal w = std::max(1.0, width() - 2 * pad);
    const qreal h = std::max(1.0, height() - 2 * pad);
    float nx = std::clamp(static_cast<float>((event->position().x() - pad) / w), 0.0f, 1.0f);
    float ny = std::clamp(static_cast<float>(1.0 - (event->position().y() - pad) / h), 0.0f, 1.0f);

    // Find nearest point
    int best = -1;
    float bestDist = 0.08f;
    for (size_t i = 0; i < pts_.size(); ++i) {
        float d = std::hypot(pts_[i].first - nx, pts_[i].second - ny);
        if (d < bestDist) {
            bestDist = d;
            best = static_cast<int>(i);
        }
    }

    if (event->button() == Qt::RightButton) {
        if (best > 0 && best < static_cast<int>(pts_.size()) - 1) {
            pts_.erase(pts_.begin() + best);
            update();
            emit pointsChanged();
            emit curveEdited(points());
        }
        return;
    }

    if (best >= 0) {
        activeIdx_ = best;
    } else if (pts_.size() < 10) {
        pts_.emplace_back(nx, ny);
        std::sort(pts_.begin(), pts_.end(), [](const auto& a, const auto& b) { return a.first < b.first; });
        for (size_t i = 0; i < pts_.size(); ++i) {
            if (std::fabs(pts_[i].first - nx) < 1e-4f && std::fabs(pts_[i].second - ny) < 1e-4f) {
                activeIdx_ = static_cast<int>(i);
                break;
            }
        }
        update();
        emit pointsChanged();
        emit curveEdited(points());
    }
}

void ToneCurveItem::mouseMoveEvent(QMouseEvent* event) {
    if (activeIdx_ < 0 || activeIdx_ >= static_cast<int>(pts_.size())) return;
    const qreal pad = 8.0;
    const qreal w = std::max(1.0, width() - 2 * pad);
    const qreal h = std::max(1.0, height() - 2 * pad);
    float nx = std::clamp(static_cast<float>((event->position().x() - pad) / w), 0.0f, 1.0f);
    float ny = std::clamp(static_cast<float>(1.0 - (event->position().y() - pad) / h), 0.0f, 1.0f);

    if (activeIdx_ == 0) {
        pts_[0].first = 0.0f;
        pts_[0].second = ny;
    } else if (activeIdx_ == static_cast<int>(pts_.size()) - 1) {
        pts_[activeIdx_].first = 1.0f;
        pts_[activeIdx_].second = ny;
    } else {
        float minX = pts_[activeIdx_ - 1].first + 0.02f;
        float maxX = pts_[activeIdx_ + 1].first - 0.02f;
        pts_[activeIdx_].first = std::clamp(nx, minX, maxX);
        pts_[activeIdx_].second = ny;
    }
    update();
    emit pointsChanged();
    emit curveEdited(points());
}

void ToneCurveItem::mouseReleaseEvent(QMouseEvent* /*event*/) {
    activeIdx_ = -1;
    update();
}

void ToneCurveItem::mouseDoubleClickEvent(QMouseEvent* /*event*/) {
    resetCurve();
}
