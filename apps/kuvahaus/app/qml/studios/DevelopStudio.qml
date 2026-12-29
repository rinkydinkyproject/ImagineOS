import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus
import KuvaHaus.Native

StudioScrollView {
    id: root
    property bool compactTouch: false
    property int selectedHslBand: 0
    property int selectedCurveChannel: 0

    SectionCard {
        title: "Light, Adaptive Tone & Dehaze"
        accentColor: Theme.accentDevelop

        ProSlider { label: "Exposure"; paramKey: "dev.exposure"; from: -4.0; to: 4.0; stepSize: 0.05; decimals: 2; suffix: " EV"; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Adaptive Lighting (DR Opt)"; paramKey: "dev.adaptiveLighting"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Atmospheric Dehaze"; paramKey: "dev.dehaze"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Highlights"; paramKey: "dev.highlights"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Midtones"; paramKey: "dev.midtones"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Shadows"; paramKey: "dev.shadows"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Whites"; paramKey: "dev.whites"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Blacks"; paramKey: "dev.blacks"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Contrast"; paramKey: "dev.contrast"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Microcontrast"; paramKey: "dev.microcontrast"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Fine Contrast"; paramKey: "dev.fineContrast"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
    }

    SectionCard {
        title: "White Balance & Wide-Gamut Color"
        accentColor: Theme.accentDevelop

        ProSlider { label: "Temperature"; paramKey: "dev.tempK"; from: 2200; to: 12000; stepSize: 50; defaultValue: 5500; suffix: " K"; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Tint (Green ↔ Magenta)"; paramKey: "dev.tint"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Vibrancy"; paramKey: "dev.vibrancy"; from: -100; to: 100; defaultValue: 10; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Saturation"; paramKey: "dev.saturation"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }

        ProCheckBox {
            Layout.fillWidth: true
            compactTouch: root.compactTouch
            text: "ICC Soft Proofing (LittleCMS2 sRGB)"
            checked: { var r = studio.paramsRevision; void(r); return studio.getParam("dev.softProof") }
            onToggled: studio.setParam("dev.softProof", checked)
        }
    }

    SectionCard {
        title: "8-Band HSL Color Wheel"
        accentColor: Theme.accentDevelop
        expanded: false

        RowLayout {
            Layout.fillWidth: true
            spacing: 4
            Repeater {
                model: [
                    { name: "R", col: "#EF4444" }, { name: "O", col: "#F97316" },
                    { name: "Y", col: "#EAB308" }, { name: "G", col: "#22C55E" },
                    { name: "A", col: "#06B6D4" }, { name: "B", col: "#3B82F6" },
                    { name: "P", col: "#8B5CF6" }, { name: "M", col: "#EC4899" }
                ]
                delegate: Rectangle {
                    required property int index
                    required property var modelData
                    Layout.fillWidth: true
                    height: 24
                    radius: 12
                    color: modelData.col
                    border.color: root.selectedHslBand === index ? "#FFFFFF" : "transparent"
                    border.width: 2
                    opacity: root.selectedHslBand === index ? 1.0 : 0.55
                    Text { anchors.centerIn: parent; text: modelData.name; color: "#0B0D12"; font.pixelSize: 10; font.bold: true }
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.selectedHslBand = index }
                }
            }
        }

        ProSlider {
            label: "Hue Shift"; from: -90; to: 90; suffix: "°"; accentColor: Theme.accentDevelop; useDirectValue: true
            boundValue: { var r = studio.paramsRevision; void(r); return studio.getHslBand(root.selectedHslBand, "hue") }
            onValueEdited: function(v) { studio.setHslBand(root.selectedHslBand, "hue", v) }
        }
        ProSlider {
            label: "Band Saturation"; from: -100; to: 100; accentColor: Theme.accentDevelop; useDirectValue: true
            boundValue: { var r = studio.paramsRevision; void(r); return studio.getHslBand(root.selectedHslBand, "sat") }
            onValueEdited: function(v) { studio.setHslBand(root.selectedHslBand, "sat", v) }
        }
        ProSlider {
            label: "Band Luminance"; from: -100; to: 100; accentColor: Theme.accentDevelop; useDirectValue: true
            boundValue: { var r = studio.paramsRevision; void(r); return studio.getHslBand(root.selectedHslBand, "lum") }
            onValueEdited: function(v) { studio.setHslBand(root.selectedHslBand, "lum", v) }
        }
        ProSlider {
            label: "Hue Uniformity"; from: 0; to: 100; accentColor: Theme.accentDevelop; useDirectValue: true
            boundValue: { var r = studio.paramsRevision; void(r); return studio.getHslBand(root.selectedHslBand, "uni") }
            onValueEdited: function(v) { studio.setHslBand(root.selectedHslBand, "uni", v) }
        }
    }

    SectionCard {
        title: "Tone Curve (Master & R/G/B)"
        accentColor: Theme.accentDevelop
        showToggle: true
        toggleKey: "dev.toneCurveEnabled"
        expanded: false

        RowLayout {
            Layout.fillWidth: true
            spacing: 4
            Repeater {
                model: ["RGB", "Red", "Green", "Blue"]
                delegate: Button {
                    required property int index
                    required property string modelData
                    text: modelData
                    Layout.fillWidth: true
                    implicitHeight: 26
                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                    onClicked: {
                        root.selectedCurveChannel = index
                        curveWidget.points = studio.getToneCurvePoints(index)
                    }
                    background: Rectangle {
                        radius: 5
                        color: root.selectedCurveChannel === index ? Theme.accentDevelop : Theme.bgElevated
                    }
                    contentItem: Text {
                        text: parent.text
                        color: root.selectedCurveChannel === index ? "#0B0D12" : Theme.textSecondary
                        font.pixelSize: 10; font.bold: true
                        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                    }
                }
            }
        }

        ToneCurveItem {
            id: curveWidget
            Layout.fillWidth: true
            Layout.preferredHeight: 165
            lineColor: root.selectedCurveChannel === 1 ? "#EF4444"
                     : root.selectedCurveChannel === 2 ? "#22C55E"
                     : root.selectedCurveChannel === 3 ? "#3B82F6" : "#F3F5F9"
            onCurveEdited: function(pts) { studio.setToneCurvePoints(root.selectedCurveChannel, pts) }
        }
    }

    SectionCard {
        title: "Local Adjustments & ChromaPoint"
        accentColor: Theme.accentDevelop

        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            Button {
                text: "+ ChromaPoint"
                Layout.fillWidth: true
                implicitHeight: 30
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: studio.addLocalLayer(0, 0.5, 0.38)
                background: Rectangle { radius: 6; color: Theme.accentDevelop }
                contentItem: Text { text: parent.text; color: "#0B0D12"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }
            Button {
                text: "+ Control Line"
                Layout.fillWidth: true
                implicitHeight: 30
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: studio.addLocalLayer(1, 0.5, 0.15)
                background: Rectangle { radius: 6; color: Theme.bgElevated; border.color: Theme.borderBright }
                contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            Button {
                text: "+ Luma Mask"
                Layout.fillWidth: true
                implicitHeight: 28
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: studio.addLocalLayer(3, 0.5, 0.5)
                background: Rectangle { radius: 6; color: Theme.bgElevated; border.color: Theme.borderSubtle }
                contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 10; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }
            ProCheckBox {
                compactTouch: root.compactTouch
                text: "Mask Overlay"
                checked: studio.showMaskOverlay
                onToggled: studio.showMaskOverlay = checked
            }
        }

        // Active local layer list (generous, clearly inset delete button safely away from scrollbar!)
        Repeater {
            model: studio.localLayers
            delegate: Rectangle {
                required property var modelData
                property bool isSel: studio.selectedLocalLayer === modelData.index
                Layout.fillWidth: true
                height: 36
                radius: 6
                color: isSel ? Qt.rgba(0.96, 0.62, 0.04, 0.18) : Theme.bgBase
                border.color: isSel ? Theme.accentDevelop : Theme.borderSubtle

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 6
                    spacing: 6

                    Text {
                        text: (modelData.negative ? "⊘ " : "● ") + modelData.name
                        color: Theme.textPrimary
                        font.pixelSize: 11
                        font.weight: isSel ? Font.DemiBold : Font.Normal
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: studio.selectedLocalLayer = modelData.index
                        }
                    }

                    Rectangle {
                        id: delBtn
                        Layout.preferredWidth: 24
                        Layout.preferredHeight: 24
                        implicitWidth: 24
                        implicitHeight: 24
                        radius: 5
                        color: delMa.containsMouse ? "#5B1E28" : "#2D1C22"
                        border.color: delMa.containsMouse ? "#EF4444" : "#552832"
                        Text {
                            anchors.centerIn: parent
                            text: "×"
                            color: "#FCA5A5"
                            font.pixelSize: 14
                            font.bold: true
                        }
                        MouseArea {
                            id: delMa
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: studio.removeLocalLayer(modelData.index)
                        }
                    }
                }
            }
        }

        // Selected local layer parameters
        ColumnLayout {
            visible: studio.selectedLocalLayer >= 0 && studio.selectedLocalLayer < studio.localLayers.length
            Layout.fillWidth: true
            spacing: 4
            property var cur: (studio.selectedLocalLayer >= 0 && studio.selectedLocalLayer < studio.localLayers.length)
                              ? studio.localLayers[studio.selectedLocalLayer] : null

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                ProCheckBox {
                    compactTouch: root.compactTouch
                    text: "Protection Point (−)"
                    checked: parent.parent.cur ? parent.parent.cur.negative : false
                    onToggled: studio.setLocalLayerParam(studio.selectedLocalLayer, "negative", checked)
                }
                ProCheckBox {
                    compactTouch: root.compactTouch
                    text: "Invert"
                    checked: parent.parent.cur ? parent.parent.cur.invert : false
                    onToggled: studio.setLocalLayerParam(studio.selectedLocalLayer, "invert", checked)
                }
            }

            ProSlider { label: "Radius"; from: 0.03; to: 0.65; stepSize: 0.01; decimals: 2; useDirectValue: true; boundValue: parent.cur ? parent.cur.radius : 0.18; onValueEdited: function(v){ studio.setLocalLayerParam(studio.selectedLocalLayer, "radius", v) } }
            ProSlider { label: "Chroma Selectivity"; from: 0; to: 100; useDirectValue: true; boundValue: parent.cur ? parent.cur.chromaSel : 50; onValueEdited: function(v){ studio.setLocalLayerParam(studio.selectedLocalLayer, "chromaSel", v) } }
            ProSlider { label: "Luma Selectivity"; from: 0; to: 100; useDirectValue: true; boundValue: parent.cur ? parent.cur.lumaSel : 50; onValueEdited: function(v){ studio.setLocalLayerParam(studio.selectedLocalLayer, "lumaSel", v) } }
            ProSlider { label: "Local Exposure"; from: -3; to: 3; stepSize: 0.05; decimals: 2; suffix: " EV"; useDirectValue: true; boundValue: parent.cur ? parent.cur.exposure : 0; onValueEdited: function(v){ studio.setLocalLayerParam(studio.selectedLocalLayer, "exposure", v) } }
            ProSlider { label: "Local Microcontrast"; from: -100; to: 100; useDirectValue: true; boundValue: parent.cur ? parent.cur.microcontrast : 0; onValueEdited: function(v){ studio.setLocalLayerParam(studio.selectedLocalLayer, "microcontrast", v) } }
            ProSlider { label: "Local Dehaze"; from: 0; to: 100; useDirectValue: true; boundValue: parent.cur ? parent.cur.dehaze : 0; onValueEdited: function(v){ studio.setLocalLayerParam(studio.selectedLocalLayer, "dehaze", v) } }
            ProSlider { label: "Local Saturation"; from: -100; to: 100; useDirectValue: true; boundValue: parent.cur ? parent.cur.sat : 0; onValueEdited: function(v){ studio.setLocalLayerParam(studio.selectedLocalLayer, "sat", v) } }
        }
    }

    SectionCard {
        title: "Detail & Gaussian Unsharp Mask"
        accentColor: Theme.accentDevelop
        expanded: true

        ProSlider { label: "Sharpen Amount"; paramKey: "dev.sharpenAmount"; from: 0; to: 100; defaultValue: 10; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
        ProSlider { label: "Radius"; paramKey: "dev.sharpenRadius"; from: 0.3; to: 4.0; stepSize: 0.1; decimals: 1; defaultValue: 0.8; accentColor: Theme.accentDevelop; compactTouch: root.compactTouch }
    }
}
