#pragma once

#include <QQuickItem>
#include <QString>

class PhotoDragTile : public QQuickItem {
    Q_OBJECT
    Q_PROPERTY(QString stagedFilePath READ stagedFilePath WRITE setStagedFilePath NOTIFY stagedFilePathChanged)

public:
    explicit PhotoDragTile(QQuickItem* parent = nullptr);

    QString stagedFilePath() const { return stagedFilePath_; }
    void setStagedFilePath(const QString& p);

signals:
    void stagedFilePathChanged();
    void dragRequested();
    void dragCompleted();

protected:
    void mousePressEvent(QMouseEvent* event) override;
    void mouseMoveEvent(QMouseEvent* event) override;
    void mouseReleaseEvent(QMouseEvent* event) override;

private:
    QString stagedFilePath_;
    QPointF pressPos_;
    bool dragging_ = false;
};
