import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus

StudioScrollView {
    id: root
    property bool compactTouch: false

    SectionCard {
        title: "Horizon, Rotation & Flip"
        accentColor: Theme.accentGeometry

        ProSlider { label: "Horizon Level"; paramKey: "geo.horizon"; from: -45; to: 45; stepSize: 0.1; decimals: 1; suffix: "°"; defaultValue: 0; accentColor: Theme.accentGeometry; compactTouch: root.compactTouch }

        RowLayout {
            Layout.fillWidth: true
            spacing: 4
            Button {
                text: "Auto Horizon"
                Layout.fillWidth: true
                Layout.minimumWidth: 80
                implicitHeight: 30
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: studio.runAutoHorizon()
                background: Rectangle { radius: 6; color: Theme.accentGeometry }
                contentItem: Text { text: parent.text; color: "#0B0D12"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }
            Button {
                text: "↻ 90°"
                Layout.preferredWidth: 52
                implicitWidth: 52
                implicitHeight: 30
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: studio.setParam("geo.rotate90", Number(studio.getParam("geo.rotate90")) + 1)
                background: Rectangle { radius: 6; color: Theme.bgElevated }
                contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }
            Button {
                text: "⇄"
                Layout.preferredWidth: 34
                implicitWidth: 34
                implicitHeight: 30
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: studio.setParam("geo.flipH", !Boolean(studio.getParam("geo.flipH")))
                background: Rectangle { radius: 6; color: Theme.bgElevated }
                contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 12; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }
            Button {
                text: "⇅"
                Layout.preferredWidth: 34
                implicitWidth: 34
                implicitHeight: 30
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: studio.setParam("geo.flipV", !Boolean(studio.getParam("geo.flipV")))
                background: Rectangle { radius: 6; color: Theme.bgElevated }
                contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 12; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }
        }
    }

    SectionCard {
        title: "Perspective & Keystone Homography"
        accentColor: Theme.accentGeometry

        ProSlider { label: "Vertical Keystone"; paramKey: "geo.keystoneV"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentGeometry; compactTouch: root.compactTouch }
        ProSlider { label: "Horizontal Keystone"; paramKey: "geo.keystoneH"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentGeometry; compactTouch: root.compactTouch }
        ProSlider { label: "Natural Aspect Comp"; paramKey: "geo.aspectComp"; from: -50; to: 50; defaultValue: 0; accentColor: Theme.accentGeometry; compactTouch: root.compactTouch }

        ProCheckBox {
            Layout.fillWidth: true
            compactTouch: root.compactTouch
            text: "Smart Auto-Crop (Remove Warp Wedges)"
            checked: { var r = studio.paramsRevision; void(r); return studio.getParam("geo.autoCrop") }
            onToggled: studio.setParam("geo.autoCrop", checked)
        }
    }

    SectionCard {
        title: "Edge Projection Fix (Wide-Angle)"
        accentColor: Theme.accentGeometry

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text { text: "Projection"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 74 }
            ProComboBox {
                Layout.fillWidth: true
                compactTouch: root.compactTouch
                model: ["Off", "Horiz / Vert (Panini)", "Diagonal Spherical"]
                currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("geo.volumeMode") }
                onActivated: function(i) { studio.setParam("geo.volumeMode", i) }
            }
        }
        ProSlider { label: "Correction Strength"; paramKey: "geo.volumeStrength"; from: 0; to: 100; defaultValue: 0; suffix: "%"; accentColor: Theme.accentGeometry; compactTouch: root.compactTouch }
        ProSlider { label: "Lens Diagonal FOV"; paramKey: "geo.fov"; from: 35; to: 125; defaultValue: 84; suffix: "°"; accentColor: Theme.accentGeometry; compactTouch: root.compactTouch }
    }

    SectionCard {
        title: "FlexGrid Mesh Warp (5×5 Grid)"
        accentColor: Theme.accentGeometry
        showToggle: true
        toggleKey: "geo.flexGridEnabled"

        Text {
            text: "Localized grid warp straightens curved walls or balances proportions without distorting the entire frame."
            color: Theme.textMuted
            font.pixelSize: 10
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            Button {
                text: "Nudge Center ↑"
                Layout.fillWidth: true
                implicitHeight: 28
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: studio.setFlexGridVertex(2, 2, 0.0, -0.05)
                background: Rectangle { radius: 6; color: Theme.bgElevated }
                contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 10; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }
            Button {
                text: "Reset Mesh"
                Layout.fillWidth: true
                implicitHeight: 28
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: studio.resetFlexGridMesh()
                background: Rectangle { radius: 6; color: Theme.bgElevated }
                contentItem: Text { text: parent.text; color: Theme.textSecondary; font.pixelSize: 10; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }
        }
    }

    SectionCard {
        title: "Miniature / Tilt-Shift Effect"
        accentColor: Theme.accentGeometry
        showToggle: true
        toggleKey: "geo.miniatureEnabled"

        ProSlider { label: "Focus Plane Position"; paramKey: "geo.miniatureY"; from: 10; to: 90; defaultValue: 50; suffix: "%"; accentColor: Theme.accentGeometry; compactTouch: root.compactTouch }
        ProSlider { label: "Plane Tilt Angle"; paramKey: "geo.miniatureAngle"; from: -45; to: 45; defaultValue: 0; suffix: "°"; accentColor: Theme.accentGeometry; compactTouch: root.compactTouch }
        ProSlider { label: "Bokeh Blur Strength"; paramKey: "geo.miniatureBlur"; from: 0; to: 100; defaultValue: 55; accentColor: Theme.accentGeometry; compactTouch: root.compactTouch }
    }
}
