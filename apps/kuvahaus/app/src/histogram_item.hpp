#pragma once

#include <QQuickPaintedItem>
#include <QVariantList>
#include <array>

#include "kuvahaus/types.hpp"

class HistogramItem : public QQuickPaintedItem {
    Q_OBJECT
    Q_PROPERTY(QVariantList redBins READ redBins WRITE setRedBins NOTIFY dataChanged)
    Q_PROPERTY(QVariantList greenBins READ greenBins WRITE setGreenBins NOTIFY dataChanged)
    Q_PROPERTY(QVariantList blueBins READ blueBins WRITE setBlueBins NOTIFY dataChanged)
    Q_PROPERTY(QVariantList lumaBins READ lumaBins WRITE setLumaBins NOTIFY dataChanged)
    Q_PROPERTY(double highlightClipPct READ highlightClipPct WRITE setHighlightClipPct NOTIFY dataChanged)
    Q_PROPERTY(double shadowClipPct READ shadowClipPct WRITE setShadowClipPct NOTIFY dataChanged)

public:
    explicit HistogramItem(QQuickItem* parent = nullptr);

    void paint(QPainter* painter) override;

    QVariantList redBins() const { return r_; }
    QVariantList greenBins() const { return g_; }
    QVariantList blueBins() const { return b_; }
    QVariantList lumaBins() const { return l_; }
    double highlightClipPct() const { return hiClip_; }
    double shadowClipPct() const { return shClip_; }

    void setRedBins(const QVariantList& v) { r_ = v; update(); emit dataChanged(); }
    void setGreenBins(const QVariantList& v) { g_ = v; update(); emit dataChanged(); }
    void setBlueBins(const QVariantList& v) { b_ = v; update(); emit dataChanged(); }
    void setLumaBins(const QVariantList& v) { l_ = v; update(); emit dataChanged(); }
    void setHighlightClipPct(double v) { hiClip_ = v; update(); emit dataChanged(); }
    void setShadowClipPct(double v) { shClip_ = v; update(); emit dataChanged(); }

signals:
    void dataChanged();

private:
    QVariantList r_, g_, b_, l_;
    double hiClip_ = 0.0;
    double shClip_ = 0.0;
};
