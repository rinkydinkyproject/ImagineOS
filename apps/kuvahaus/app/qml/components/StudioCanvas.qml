import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus

Rectangle {
    id: canvasRoot
    color: "#090B0F"
    clip: true

    property real zoomLevel: 1.0
    property real panX: 0.0
    property real panY: 0.0

    function resetView() {
        zoomLevel = 1.0
        panX = 0.0
        panY = 0.0
    }

    // Subtle darkroom checkerboard backdrop
    Item {
        id: viewport
        anchors.fill: parent
        anchors.margins: 12

        Item {
            id: imgContainer
            anchors.centerIn: parent
            width: Math.min(viewport.width, viewport.height * (processedImg.implicitWidth / Math.max(1, processedImg.implicitHeight))) * canvasRoot.zoomLevel
            height: width * (processedImg.implicitHeight / Math.max(1, processedImg.implicitWidth))
            x: (viewport.width - width) / 2 + canvasRoot.panX
            y: (viewport.height - height) / 2 + canvasRoot.panY

            // Processed ("After") Live 32-bit Linear Render
            Image {
                id: processedImg
                anchors.fill: parent
                source: "image://kuvahaus/processed?v=" + studio.imageRevision
                fillMode: Image.PreserveAspectFit
                smooth: true
                cache: false
                asynchronous: false
            }

            // Before/After Split-Screen Original Overlay
            Item {
                visible: studio.beforeAfterMode
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                anchors.left: parent.left
                width: parent.width * studio.splitPosition
                clip: true

                Image {
                    width: imgContainer.width
                    height: imgContainer.height
                    source: "image://kuvahaus/original?v=" + studio.imageRevision
                    fillMode: Image.PreserveAspectFit
                    smooth: true
                    cache: false
                }
            }

            // Interactive Split-Screen Divider Bar
            Rectangle {
                visible: studio.beforeAfterMode
                x: parent.width * studio.splitPosition - 1
                width: 2
                height: parent.height
                color: Theme.personaColor(studio.activePersona)

                Rectangle {
                    width: 28
                    height: 28
                    radius: 14
                    anchors.centerIn: parent
                    color: Theme.bgPanel
                    border.color: Theme.personaColor(studio.activePersona)
                    border.width: 2
                    Text {
                        anchors.centerIn: parent
                        text: "⇆"
                        color: Theme.textPrimary
                        font.pixelSize: 13
                    }
                }

                MouseArea {
                    anchors.fill: parent
                    anchors.margins: -14
                    cursorShape: Qt.SplitHCursor
                    onPositionChanged: function(mouse) {
                        var pt = mapToItem(imgContainer, mouse.x, mouse.y)
                        studio.splitPosition = pt.x / Math.max(1, imgContainer.width)
                    }
                }
            }

            // Before / After Corner Badges
            Rectangle {
                visible: studio.beforeAfterMode
                anchors.left: parent.left
                anchors.top: parent.top
                anchors.margins: 8
                width: 60; height: 22; radius: 4
                color: Qt.rgba(0, 0, 0, 0.72)
                Text { anchors.centerIn: parent; text: "BEFORE"; color: "#D1D5DB"; font.pixelSize: 10; font.bold: true }
            }
            Rectangle {
                visible: studio.beforeAfterMode
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 8
                width: 54; height: 22; radius: 4
                color: Qt.rgba(0, 0, 0, 0.72)
                Text { anchors.centerIn: parent; text: "AFTER"; color: Theme.personaColor(studio.activePersona); font.pixelSize: 10; font.bold: true }
            }

            // Interactive On-Canvas ChromaPoint Control Points (Develop Studio)
            Repeater {
                model: studio.activePersona === 2 ? studio.localLayers : []
                delegate: Item {
                    required property var modelData
                    property bool isSel: studio.selectedLocalLayer === modelData.index
                    x: modelData.x * imgContainer.width
                    y: modelData.y * imgContainer.height
                    visible: modelData.enabled

                    // Influence radius circle
                    Rectangle {
                        width: modelData.radius * imgContainer.height * 2
                        height: width
                        radius: width / 2
                        anchors.centerIn: parent
                        color: "transparent"
                        border.color: modelData.negative ? "#EF4444" : (isSel ? "#F59E0B" : Qt.rgba(1,1,1,0.5))
                        border.width: isSel ? 2 : 1
                        opacity: isSel ? 0.9 : 0.45
                    }

                    // Center draggable control pin
                    Rectangle {
                        width: 20; height: 20; radius: 10
                        anchors.centerIn: parent
                        color: modelData.negative ? "#EF4444" : (isSel ? "#F59E0B" : "#1D222D")
                        border.color: "#FFFFFF"
                        border.width: 2
                        Text {
                            anchors.centerIn: parent
                            text: modelData.negative ? "−" : (modelData.index + 1)
                            color: "#FFFFFF"
                            font.pixelSize: 10
                            font.bold: true
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.OpenHandCursor
                            onPressed: studio.selectedLocalLayer = modelData.index
                            onPositionChanged: function(mouse) {
                                if (pressed) {
                                    var p = mapToItem(imgContainer, mouse.x, mouse.y)
                                    studio.moveLocalLayer(modelData.index, p.x / imgContainer.width, p.y / imgContainer.height)
                                }
                            }
                        }
                    }
                }
            }

            // Interactive On-Canvas PointGrade Control Points (FX Studio)
            Repeater {
                model: studio.activePersona === 5 ? studio.pointGrades : []
                delegate: Item {
                    required property var modelData
                    property bool isSel: studio.selectedPointGradeNode === modelData.index
                    x: modelData.x * imgContainer.width
                    y: modelData.y * imgContainer.height

                    Rectangle {
                        width: modelData.radius * imgContainer.height * 2
                        height: width
                        radius: width / 2
                        anchors.centerIn: parent
                        color: "transparent"
                        border.color: isSel ? "#A855F7" : Qt.rgba(0.8, 0.6, 1.0, 0.5)
                        border.width: isSel ? 2 : 1
                    }
                    Rectangle {
                        width: 20; height: 20; radius: 10
                        anchors.centerIn: parent
                        color: isSel ? "#A855F7" : "#1D222D"
                        border.color: "#FFFFFF"
                        border.width: 2
                        Text { anchors.centerIn: parent; text: "P"; color: "#FFF"; font.pixelSize: 10; font.bold: true }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.OpenHandCursor
                            onPressed: studio.selectedPointGradeNode = modelData.index
                            onPositionChanged: function(mouse) {
                                if (pressed) {
                                    var p = mapToItem(imgContainer, mouse.x, mouse.y)
                                    studio.movePointGradeNode(modelData.index, p.x / imgContainer.width, p.y / imgContainer.height)
                                }
                            }
                        }
                    }
                }
            }

            // Geometry Perspective Rule-of-Thirds & Leveling Overlay Grid
            Item {
                anchors.fill: parent
                visible: studio.activePersona === 4
                Repeater {
                    model: 5
                    Rectangle {
                        required property int index
                        x: parent.width * ((index + 1) / 6.0)
                        width: 1; height: parent.height
                        color: Qt.rgba(0.06, 0.72, 0.50, 0.35)
                    }
                }
                Repeater {
                    model: 5
                    Rectangle {
                        required property int index
                        y: parent.height * ((index + 1) / 6.0)
                        height: 1; width: parent.width
                        color: Qt.rgba(0.06, 0.72, 0.50, 0.35)
                    }
                }
            }
        }

        // Pinch-to-zoom (touch/tablet/mobile) + Mouse Wheel Zoom & Pan
        PinchHandler {
            target: null
            onActiveScaleChanged: {
                canvasRoot.zoomLevel = Math.max(0.5, Math.min(6.0, canvasRoot.zoomLevel * activeScale))
            }
        }

        MouseArea {
            anchors.fill: parent
            z: -1
            property point lastPos
            onPressed: function(mouse) { lastPos = Qt.point(mouse.x, mouse.y) }
            onPositionChanged: function(mouse) {
                if (pressed && canvasRoot.zoomLevel > 1.01) {
                    canvasRoot.panX += mouse.x - lastPos.x
                    canvasRoot.panY += mouse.y - lastPos.y
                    lastPos = Qt.point(mouse.x, mouse.y)
                }
            }
            onWheel: function(wheel) {
                var factor = wheel.angleDelta.y > 0 ? 1.12 : 0.89
                canvasRoot.zoomLevel = Math.max(0.5, Math.min(6.0, canvasRoot.zoomLevel * factor))
                if (canvasRoot.zoomLevel <= 1.02) { canvasRoot.panX = 0; canvasRoot.panY = 0 }
            }
            onDoubleClicked: canvasRoot.resetView()
        }
    }

    // Live Non-Blocking File Loading Overlay
    Rectangle {
        visible: studio.isLoadingFile
        anchors.centerIn: parent
        width: loadingRow.implicitWidth + 32
        height: 48
        radius: 24
        color: "#EC10141D"
        border.color: Theme.personaColor(studio.activePersona)
        border.width: 1

        RowLayout {
            id: loadingRow
            anchors.centerIn: parent
            spacing: 10
            BusyIndicator {
                running: studio.isLoadingFile
                implicitWidth: 24
                implicitHeight: 24
            }
            Text {
                text: "Loading full-resolution photo…"
                color: Theme.textPrimary
                font.pixelSize: 12
                font.weight: Font.DemiBold
            }
        }
    }

    // Floating Top-Left EXIF & Working Space HUD Pill
    Rectangle {
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.margins: 12
        height: 28
        width: hudRow.implicitWidth + 18
        radius: 14
        color: "#DC0F131A"
        border.color: Theme.borderSubtle

        RowLayout {
            id: hudRow
            anchors.centerIn: parent
            spacing: 8
            Text { text: studio.fileName; color: Theme.textPrimary; font.pixelSize: 11; font.bold: true }
            Text { text: "•"; color: Theme.textMuted; font.pixelSize: 11 }
            Text { text: studio.cameraInfo; color: Theme.textSecondary; font.pixelSize: 11 }
        }
    }

    // Floating Bottom-Center Zoom, Clipping & Render Telemetry HUD
    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.margins: 12
        height: 32
        width: bottomHud.implicitWidth + 20
        radius: 16
        color: "#E012161E"
        border.color: Theme.borderSubtle

        RowLayout {
            id: bottomHud
            anchors.centerIn: parent
            spacing: 10

            Text {
                text: Math.round(canvasRoot.zoomLevel * 100) + "%"
                color: Theme.textPrimary
                font.pixelSize: 11
                font.family: "monospace"
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: canvasRoot.resetView() }
            }
            Text {
                text: "Shadow Clip"
                color: studio.showShadowClip ? "#60A5FA" : Theme.textMuted
                font.pixelSize: 11
                font.bold: studio.showShadowClip
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: studio.showShadowClip = !studio.showShadowClip }
            }
            Text {
                text: "Highlight Clip"
                color: studio.showHighlightClip ? "#F87171" : Theme.textMuted
                font.pixelSize: 11
                font.bold: studio.showHighlightClip
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: studio.showHighlightClip = !studio.showHighlightClip }
            }
            Text {
                text: studio.isProcessing ? "Rendering…" : (studio.lastRenderMs.toFixed(1) + " ms")
                color: studio.isProcessing ? Theme.accentDevelop : Theme.accentGeometry
                font.pixelSize: 11
                font.family: "monospace"
            }
        }
    }
}
