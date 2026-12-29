#pragma once

#include <QQuickPaintedItem>
#include <QVariantList>
#include <QPointF>
#include <vector>

class ToneCurveItem : public QQuickPaintedItem {
    Q_OBJECT
    Q_PROPERTY(QVariantList points READ points WRITE setPoints NOTIFY pointsChanged)
    Q_PROPERTY(QColor lineColor READ lineColor WRITE setLineColor NOTIFY lineColorChanged)

public:
    explicit ToneCurveItem(QQuickItem* parent = nullptr);

    void paint(QPainter* painter) override;

    QVariantList points() const;
    void setPoints(const QVariantList& pts);

    QColor lineColor() const { return lineColor_; }
    void setLineColor(const QColor& c) { lineColor_ = c; update(); emit lineColorChanged(); }

    Q_INVOKABLE void resetCurve();

signals:
    void pointsChanged();
    void curveEdited(const QVariantList& pts);
    void lineColorChanged();

protected:
    void mousePressEvent(QMouseEvent* event) override;
    void mouseMoveEvent(QMouseEvent* event) override;
    void mouseReleaseEvent(QMouseEvent* event) override;
    void mouseDoubleClickEvent(QMouseEvent* event) override;

private:
    std::vector<std::pair<float, float>> pts_ = {{0.0f, 0.0f}, {0.25f, 0.25f}, {0.75f, 0.75f}, {1.0f, 1.0f}};
    int activeIdx_ = -1;
    QColor lineColor_ = QColor(240, 244, 252);
};
