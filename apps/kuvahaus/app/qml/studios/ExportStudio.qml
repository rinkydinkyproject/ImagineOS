import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus

StudioScrollView {
    id: root
    property bool compactTouch: false

    SectionCard {
        title: "Output Format & Color Space"
        accentColor: Theme.accentExport

        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            Text { text: "File Format"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 78 }
            ProComboBox {
                Layout.fillWidth: true
                compactTouch: root.compactTouch
                minPopupWidth: 200
                model: [
                    "JPEG (8-bit)", "PNG (8-bit)", "PNG (16-bit)", "TIFF (8-bit)",
                    "TIFF (16-bit)", "Linear DNG (16-bit)", "WebP", "JPEG XL (.jxl)",
                    "AVIF", "HEIF / HEIC"
                ]
                currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("exp.format") }
                onActivated: function(i) { studio.setParam("exp.format", i) }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            Text { text: "Color Profile"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 78 }
            ProComboBox {
                Layout.fillWidth: true
                compactTouch: root.compactTouch
                minPopupWidth: 205
                model: ["Linear sRGB", "Linear Rec.2020", "sRGB (Web)", "Display P3", "Wide Print RGB (D65)", "Rec.2020 HDR"]
                currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("exp.colorSpace") }
                onActivated: function(i) { studio.setParam("exp.colorSpace", i) }
            }
        }

        ProSlider { label: "Compression Quality"; paramKey: "exp.quality"; from: 50; to: 100; defaultValue: 92; suffix: "%"; accentColor: Theme.accentExport; compactTouch: root.compactTouch }
    }

    SectionCard {
        title: "Lanczos3 Resize & Watermarking"
        accentColor: Theme.accentExport

        ProCheckBox {
            Layout.fillWidth: true
            compactTouch: root.compactTouch
            text: "Resize Output (Lanczos3 High-Precision)"
            checked: { var r = studio.paramsRevision; void(r); return studio.getParam("exp.resize") }
            onToggled: studio.setParam("exp.resize", checked)
        }
        ProSlider { label: "Max Long Edge"; paramKey: "exp.maxW"; from: 800; to: 8192; stepSize: 64; defaultValue: 3840; suffix: " px"; accentColor: Theme.accentExport; compactTouch: root.compactTouch }

        ProCheckBox {
            Layout.fillWidth: true
            compactTouch: root.compactTouch
            text: "Embed Non-Destructive Watermark"
            checked: { var r = studio.paramsRevision; void(r); return studio.getParam("exp.watermark") }
            onToggled: studio.setParam("exp.watermark", checked)
        }

        TextField {
            Layout.fillWidth: true
            implicitHeight: 32
            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
            topPadding: 5; bottomPadding: 5; leftPadding: 8; rightPadding: 8
            placeholderText: text.length === 0 ? "© KuvaHaus" : ""
            text: { var r = studio.paramsRevision; void(r); return String(studio.getParam("exp.watermarkText")) }
            color: Theme.textPrimary
            font.pixelSize: 11
            background: Rectangle { radius: 6; color: Theme.bgBase; border.color: Theme.borderSubtle }
            onEditingFinished: studio.setParam("exp.watermarkText", text)
        }
    }

    SectionCard {
        title: "Non-Destructive Sidecar & Render"
        accentColor: Theme.accentExport

        Text {
            text: "Output destination defaults to ~/Pictures/KuvaHausExports with full 32-bit float processing."
            color: Theme.textMuted; font.pixelSize: 10; wrapMode: Text.WordWrap; Layout.fillWidth: true
        }

        Button {
            Layout.fillWidth: true
            implicitHeight: 34
            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
            text: "Save .khsidecar Recipe"
            onClicked: studio.saveSidecar()
            background: Rectangle { radius: 7; color: Theme.bgElevated; border.color: Theme.borderBright }
            contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 12; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
        }

        Button {
            Layout.fillWidth: true
            implicitHeight: 42
            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
            text: "Export Full-Resolution Master"
            onClicked: studio.exportCurrentImage()
            background: Rectangle { radius: 8; color: Theme.accentExport }
            contentItem: Text { text: parent.text; color: "#FFFFFF"; font.pixelSize: 13; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
        }
    }
}
