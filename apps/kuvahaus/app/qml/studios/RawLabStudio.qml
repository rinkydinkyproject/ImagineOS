import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus

StudioScrollView {
    id: root
    property bool compactTouch: false

    SectionCard {
        title: "RAW Demosaic & Adaptive Denoise"
        accentColor: Theme.accentRawLab
        showToggle: true
        toggleKey: "pr.enabled"

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text { text: "Demosaic"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 86 }
            ProComboBox {
                Layout.fillWidth: true
                compactTouch: root.compactTouch
                model: ["Fast Bilinear", "AHD Adaptive", "DCB Reference", "DHT Precision", "AAHD Smooth"]
                currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("pr.demosaic") }
                onActivated: function(i) { studio.setParam("pr.demosaic", i) }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text { text: "Denoise"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 86 }
            ProComboBox {
                Layout.fillWidth: true
                compactTouch: root.compactTouch
                model: ["Off", "Wavelet Fast", "Deep Hybrid NLM", "Deep ExtraDetail", "ONNX Neural Hook"]
                currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("pr.denoiseMode") }
                onActivated: function(i) { studio.setParam("pr.denoiseMode", i) }
            }
        }

        ProCheckBox {
            Layout.fillWidth: true
            compactTouch: root.compactTouch
            text: "Auto-Scale Denoise to Detected Noise"
            checked: { var r = studio.paramsRevision; void(r); return studio.getParam("pr.autoDenoise") }
            onToggled: studio.setParam("pr.autoDenoise", checked)
        }

        ProSlider { label: "Luminance Denoise"; paramKey: "pr.lumaDenoise"; from: 0; to: 100; defaultValue: 12; accentColor: Theme.accentRawLab; compactTouch: root.compactTouch }
        ProSlider { label: "Chrominance Denoise"; paramKey: "pr.chromaDenoise"; from: 0; to: 100; defaultValue: 22; accentColor: Theme.accentRawLab; compactTouch: root.compactTouch }
        ProSlider { label: "Fine Detail Recovery"; paramKey: "pr.detailRecovery"; from: 0; to: 100; defaultValue: 75; accentColor: Theme.accentRawLab; compactTouch: root.compactTouch }
        ProSlider { label: "Dead / Hot Pixel Cleanup"; paramKey: "pr.deadPixel"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentRawLab; compactTouch: root.compactTouch }
    }

    SectionCard {
        title: "Lensfun Optical Modules"
        accentColor: Theme.accentRawLab

        ProCheckBox {
            Layout.fillWidth: true
            compactTouch: root.compactTouch
            text: "Auto-Match Lensfun Camera/Lens Profile"
            checked: { var r = studio.paramsRevision; void(r); return studio.getParam("pr.autoLens") }
            onToggled: studio.setParam("pr.autoLens", checked)
        }
        ProCheckBox {
            Layout.fillWidth: true
            compactTouch: root.compactTouch
            text: "Correct Geometric Distortion"
            checked: { var r = studio.paramsRevision; void(r); return studio.getParam("pr.distortion") }
            onToggled: studio.setParam("pr.distortion", checked)
        }
        ProSlider { label: "Distortion Profile Mix"; paramKey: "pr.distIntensity"; from: 0; to: 100; defaultValue: 100; suffix: "%"; accentColor: Theme.accentRawLab; compactTouch: root.compactTouch }
        ProSlider { label: "Manual Radial K1"; paramKey: "pr.manualK1"; from: -40; to: 40; defaultValue: 0; accentColor: Theme.accentRawLab; compactTouch: root.compactTouch }

        ProCheckBox {
            Layout.fillWidth: true
            compactTouch: root.compactTouch
            text: "Chromatic Aberration & Fringe"
            checked: { var r = studio.paramsRevision; void(r); return studio.getParam("pr.ca") }
            onToggled: studio.setParam("pr.ca", checked)
        }
        ProSlider { label: "Purple Fringe Suppression"; paramKey: "pr.purpleFringe"; from: 0; to: 100; defaultValue: 15; accentColor: Theme.accentRawLab; compactTouch: root.compactTouch }

        ProCheckBox {
            Layout.fillWidth: true
            compactTouch: root.compactTouch
            text: "Correct Optical Vignetting"
            checked: { var r = studio.paramsRevision; void(r); return studio.getParam("pr.vignetting") }
            onToggled: studio.setParam("pr.vignetting", checked)
        }
        ProSlider { label: "Manual Vignette Recovery"; paramKey: "pr.manualVig"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentRawLab; compactTouch: root.compactTouch }
    }

    SectionCard {
        title: "Optical Sharpness Deconvolution"
        accentColor: Theme.accentRawLab
        showToggle: true
        toggleKey: "pr.optSharp"

        ProSlider { label: "Global Acutance (R-L)"; paramKey: "pr.optSharpGlobal"; from: 0; to: 100; defaultValue: 12; accentColor: Theme.accentRawLab; compactTouch: root.compactTouch }
        ProSlider { label: "Corner-to-Edge Compensation"; paramKey: "pr.optSharpEdge"; from: 0; to: 100; defaultValue: 8; accentColor: Theme.accentRawLab; compactTouch: root.compactTouch }
    }

    Button {
        Layout.fillWidth: true
        implicitHeight: 36
        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
        text: "Export Linear DNG (16-bit)"
        onClicked: {
            studio.setParam("exp.format", 5)
            studio.exportCurrentImage()
        }
        background: Rectangle { radius: 8; color: Theme.accentRawLab }
        contentItem: Text { text: parent.text; color: "#0B0D12"; font.pixelSize: 12; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
    }
}
