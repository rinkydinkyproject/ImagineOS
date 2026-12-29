import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus

StudioScrollView {
    id: root
    property bool compactTouch: false

    SectionCard {
        title: "Analog Film Emulation (19 Emulsions)"
        accentColor: Theme.accentAnalog
        showToggle: true
        toggleKey: "an.enabled"

        ProComboBox {
            Layout.fillWidth: true
            compactTouch: root.compactTouch
            textRole: "name"
            model: studio.filmProfiles
            currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("an.filmStock") }
            onActivated: function(i) { studio.setParam("an.filmStock", i) }
        }

        Text {
            property int idx: { var r = studio.paramsRevision; void(r); return studio.getParam("an.filmStock") }
            text: idx >= 0 && idx < studio.filmProfiles.length
                  ? (studio.filmProfiles[idx].category + " — " + studio.filmProfiles[idx].description) : ""
            color: Theme.textMuted
            font.pixelSize: 10
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }

        ProSlider { label: "Film Rendering Intensity"; paramKey: "an.filmIntensity"; from: 0; to: 100; defaultValue: 100; suffix: "%"; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }
    }

    SectionCard {
        title: "Organic Silver-Halide Film Grain"
        accentColor: Theme.accentAnalog
        showToggle: true
        toggleKey: "an.grainEnabled"

        ProSlider { label: "Grain Intensity"; paramKey: "an.grainIntensity"; from: 0; to: 100; defaultValue: 30; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }
        ProSlider { label: "Grain Size"; paramKey: "an.grainSize"; from: 0.5; to: 3.0; stepSize: 0.1; decimals: 1; defaultValue: 1.0; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }
        ProSlider { label: "Clump Roughness"; paramKey: "an.grainRoughness"; from: 0; to: 100; defaultValue: 50; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }
    }

    SectionCard {
        title: "B&W Color Filters & Chemical Toning"
        accentColor: Theme.accentAnalog

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text { text: "Lens Filter"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 86 }
            ProComboBox {
                Layout.fillWidth: true
                compactTouch: root.compactTouch
                model: ["None", "Yellow", "Orange", "Red", "Deep Red", "Yellow-Green", "Green", "Blue", "Infrared 720nm"]
                currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("an.colorFilter") }
                onActivated: function(i) { studio.setParam("an.colorFilter", i) }
            }
        }
        ProSlider { label: "Filter Density"; paramKey: "an.filterDensity"; from: 0; to: 100; defaultValue: 75; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text { text: "Darkroom Tone"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 86 }
            ProComboBox {
                Layout.fillWidth: true
                compactTouch: root.compactTouch
                model: ["None", "Sepia Warm", "Selenium Cool", "Cyanotype Blue", "Gold Protective", "Platinum-Palladium", "Copper Red", "Custom Split"]
                currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("an.chemicalTone") }
                onActivated: function(i) { studio.setParam("an.chemicalTone", i) }
            }
        }
        ProSlider { label: "Chemical Tone Mix"; paramKey: "an.toneIntensity"; from: 0; to: 100; defaultValue: 50; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }
        ProSlider { label: "Split Highlight Hue"; paramKey: "an.splitHiHue"; from: 0; to: 360; defaultValue: 45; suffix: "°"; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }
        ProSlider { label: "Split Highlight Sat"; paramKey: "an.splitHiSat"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }
        ProSlider { label: "Split Shadow Hue"; paramKey: "an.splitShHue"; from: 0; to: 360; defaultValue: 220; suffix: "°"; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }
        ProSlider { label: "Split Shadow Sat"; paramKey: "an.splitShSat"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }
    }

    SectionCard {
        title: "Vignette, Light Leaks & Film Frames"
        accentColor: Theme.accentAnalog

        ProSlider { label: "Creative Vignette"; paramKey: "an.vignette"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }
        ProSlider { label: "Soft-Focus Blur Vignette"; paramKey: "an.blurVignette"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text { text: "Light Leak"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 86 }
            ProComboBox {
                Layout.fillWidth: true
                compactTouch: root.compactTouch
                model: ["None", "Warm Right Edge", "Crimson Corner", "Golden Streak", "Dual Edge Fog"]
                currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("an.lightLeakStyle") }
                onActivated: function(i) { studio.setParam("an.lightLeakStyle", i) }
            }
        }
        ProSlider { label: "Light Leak Intensity"; paramKey: "an.lightLeakIntensity"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text { text: "Film Frame"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 86 }
            ProComboBox {
                Layout.fillWidth: true
                compactTouch: root.compactTouch
                model: ["None", "Gallery White", "Darkroom Black", "35mm Sprocket", "Medium Format 6x7", "Instant Print", "Rough Glass Plate"]
                currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("an.frameStyle") }
                onActivated: function(i) { studio.setParam("an.frameStyle", i) }
            }
        }
        ProSlider { label: "Frame Thickness"; paramKey: "an.frameThickness"; from: 1; to: 14; defaultValue: 4; suffix: "%"; accentColor: Theme.accentAnalog; compactTouch: root.compactTouch }
    }
}
