import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus

ColumnLayout {
    id: root
    property bool compactTouch: false
    property int fxTab: 0
    spacing: 8

    // Sub-Suite Selector (All 7 Creative FX Engines Unified Non-Destructively!)
    GridLayout {
        Layout.fillWidth: true
        columns: 3
        rowSpacing: 4
        columnSpacing: 4

        Repeater {
            model: ["FilterRack", "MonoLab", "RetroLab", "PointGrade", "Noise/Focus", "HDRLab"]
            delegate: Button {
                required property int index
                required property string modelData
                text: modelData
                Layout.fillWidth: true
                implicitHeight: 28
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: root.fxTab = index
                background: Rectangle {
                    radius: 6
                    color: root.fxTab === index ? Theme.accentFxStudio : Theme.bgCard
                    border.color: root.fxTab === index ? Theme.accentFxStudio : Theme.borderSubtle
                }
                contentItem: Text {
                    text: parent.text
                    color: root.fxTab === index ? "#FFFFFF" : Theme.textSecondary
                    font.pixelSize: 10
                    font.bold: root.fxTab === index
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
        }
    }

    StudioScrollView {
        Layout.fillWidth: true
        Layout.fillHeight: true

            // TAB 0: FilterRack (16 Stackable Creative Filter Recipes)
            ColumnLayout {
                visible: root.fxTab === 0
                Layout.fillWidth: true
                spacing: 8

                SectionCard {
                    title: "FilterRack Stackable Filter Rack"
                    accentColor: Theme.accentFxStudio

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        ProComboBox {
                            id: cfxPicker
                            Layout.fillWidth: true
                            compactTouch: root.compactTouch
                            minPopupWidth: 220
                            model: [
                                "Dynamic Contrast", "Band Contrast", "Micro-Detail Boost", "Soft Diffusion Glow",
                                "Polarization", "Warming 1B Filter", "Graduated ND", "Bi-Color Filter",
                                "Bleach Bypass", "Cross Processing", "Sunlight", "Foliage Boost",
                                "Radiance & Warmth", "Center Spotlight", "Twilight Blue", "Film Noir"
                            ]
                        }
                        Button {
                            text: "+ Add"
                            implicitHeight: 30
                            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                            onClicked: studio.addFilterRackNode(cfxPicker.currentIndex)
                            background: Rectangle { radius: 6; color: Theme.accentFxStudio }
                            contentItem: Text { text: parent.text; color: "#FFF"; font.pixelSize: 11; font.bold: true; leftPadding: 10; rightPadding: 10; verticalAlignment: Text.AlignVCenter }
                        }
                    }

                    Text {
                        visible: studio.filterRack.length === 0
                        text: "Add stackable filters above to build a live non-destructive FilterRack recipe."
                        color: Theme.textMuted; font.pixelSize: 10; wrapMode: Text.WordWrap; Layout.fillWidth: true
                    }

                    Repeater {
                        model: studio.filterRack
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: nodeCol.implicitHeight + 14
                            radius: 6
                            color: Theme.bgBase
                            border.color: Theme.borderSubtle

                            ColumnLayout {
                                id: nodeCol
                                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 7
                                spacing: 4
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    ProCheckBox {
                                        text: modelData.name
                                        checked: modelData.enabled
                                        Layout.fillWidth: true
                                        compactTouch: root.compactTouch
                                        onToggled: studio.setFilterRackParam(modelData.index, "enabled", checked)
                                    }
                                    Rectangle {
                                        Layout.preferredWidth: 24
                                        Layout.preferredHeight: 24
                                        implicitWidth: 24
                                        implicitHeight: 24
                                        radius: 5
                                        color: cfxDelMa.containsMouse ? "#5B1E28" : "#2D1C22"
                                        border.color: cfxDelMa.containsMouse ? "#EF4444" : "#552832"
                                        Text { anchors.centerIn: parent; text: "×"; color: "#FCA5A5"; font.pixelSize: 14; font.bold: true }
                                        MouseArea {
                                            id: cfxDelMa
                                            anchors.fill: parent
                                            hoverEnabled: true
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: studio.removeFilterRackNode(modelData.index)
                                        }
                                    }
                                }
                                ProSlider { label: "Opacity"; from: 0; to: 100; suffix: "%"; accentColor: Theme.accentFxStudio; useDirectValue: true; boundValue: modelData.opacity; onValueEdited: function(v){ studio.setFilterRackParam(modelData.index, "opacity", v) } }
                                ProSlider { label: "Primary Strength"; from: 0; to: 100; accentColor: Theme.accentFxStudio; useDirectValue: true; boundValue: modelData.param1; onValueEdited: function(v){ studio.setFilterRackParam(modelData.index, "param1", v) } }
                                ProSlider { label: "Secondary / Tone"; from: 0; to: 100; accentColor: Theme.accentFxStudio; useDirectValue: true; boundValue: modelData.param2; onValueEdited: function(v){ studio.setFilterRackParam(modelData.index, "param2", v) } }
                            }
                        }
                    }
                }
            }

            // TAB 1: MonoLab (Dedicated Monochrome Darkroom + Zone System 0–X)
            ColumnLayout {
                visible: root.fxTab === 1
                Layout.fillWidth: true
                spacing: 8

                SectionCard {
                    title: "MonoLab Monochrome Darkroom"
                    accentColor: Theme.accentFxStudio
                    showToggle: true
                    toggleKey: "fx.monoEnabled"

                    ProSlider { label: "Brightness"; paramKey: "fx.monoBrightness"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Dynamic Brightness"; paramKey: "fx.monoDynBright"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Contrast"; paramKey: "fx.monoContrast"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Soft Contrast"; paramKey: "fx.monoSoftCon"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Amplify Whites"; paramKey: "fx.monoWhites"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Amplify Blacks"; paramKey: "fx.monoBlacks"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Structure"; paramKey: "fx.monoStructure"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Fine Structure"; paramKey: "fx.monoFineStruct"; from: -100; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Burn Edges"; paramKey: "fx.monoBurnEdges"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Text { text: "Spectral Filter"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 92 }
                        ProComboBox {
                            Layout.fillWidth: true
                            compactTouch: root.compactTouch
                            minPopupWidth: 165
                            model: ["None", "Yellow", "Orange", "Red", "Deep Red", "Yel-Green", "Green", "Blue", "Infrared"]
                            currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("fx.monoFilter") }
                            onActivated: function(i) { studio.setParam("fx.monoFilter", i) }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Text { text: "Chemical Toning"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 92 }
                        ProComboBox {
                            Layout.fillWidth: true
                            compactTouch: root.compactTouch
                            minPopupWidth: 165
                            model: ["None", "Sepia", "Selenium", "Cyanotype", "Gold", "Platinum", "Copper"]
                            currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("fx.monoTone") }
                            onActivated: function(i) { studio.setParam("fx.monoTone", i) }
                        }
                    }
                    ProSlider { label: "Toning Strength"; paramKey: "fx.monoToneStr"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                }

                SectionCard {
                    title: "Zone System (0–X Live Overlay)"
                    accentColor: Theme.accentFxStudio

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Repeater {
                            model: 11
                            delegate: Rectangle {
                                required property int index
                                property real shade: index / 10.0
                                property bool active: studio.previewZone === index
                                Layout.fillWidth: true
                                height: 26
                                radius: 4
                                color: Qt.rgba(shade, shade, shade, 1.0)
                                border.color: active ? "#F59E0B" : Theme.borderSubtle
                                border.width: active ? 2 : 1
                                Text {
                                    anchors.centerIn: parent
                                    text: index
                                    color: index > 5 ? "#111" : "#EEE"
                                    font.pixelSize: 9; font.bold: true
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: studio.previewZone = (studio.previewZone === index) ? -1 : index
                                }
                            }
                        }
                    }
                }
            }

            // TAB 2: RetroLab (Vintage Camera Lab)
            ColumnLayout {
                visible: root.fxTab === 2
                Layout.fillWidth: true
                spacing: 8

                SectionCard {
                    title: "RetroLab Vintage Camera Lab"
                    accentColor: Theme.accentFxStudio
                    showToggle: true
                    toggleKey: "fx.retroEnabled"

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Text { text: "Camera Type"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 84 }
                        ProComboBox {
                            Layout.fillWidth: true
                            compactTouch: root.compactTouch
                            minPopupWidth: 195
                            model: ["Classic Camera", "Toy Camera", "Wet Plate Collodion", "Vintage Color"]
                            currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("fx.retroStyle") }
                            onActivated: function(i) { studio.setParam("fx.retroStyle", i) }
                        }
                    }
                    ProSlider { label: "Dirt & Scratches"; paramKey: "fx.retroDirt"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Petzval Bokeh Blur"; paramKey: "fx.retroBokeh"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Motion Blur"; paramKey: "fx.retroMotion"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Lens Edge Color Shift"; paramKey: "fx.retroEdgeCA"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Light Leak"; paramKey: "fx.retroLeak"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Vintage Matte Fade"; paramKey: "fx.retroFade"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Lens Vignette"; paramKey: "fx.retroVig"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                }
            }

            // TAB 3: PointGrade (Direct Multi-Point Selective Color & Light Grading)
            ColumnLayout {
                visible: root.fxTab === 3
                Layout.fillWidth: true
                spacing: 8

                SectionCard {
                    title: "PointGrade Control Points"
                    accentColor: Theme.accentFxStudio

                    Button {
                        Layout.fillWidth: true
                        implicitHeight: 30
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                        text: "+ Place Grade Point on Canvas"
                        onClicked: studio.addPointGradeNode(0.55, 0.45)
                        background: Rectangle { radius: 6; color: Theme.accentFxStudio }
                        contentItem: Text { text: parent.text; color: "#FFF"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    }

                    Repeater {
                        model: studio.pointGrades
                        delegate: Rectangle {
                            required property var modelData
                            property bool isSel: studio.selectedPointGradeNode === modelData.index
                            Layout.fillWidth: true
                            height: 36; radius: 6
                            color: isSel ? Qt.rgba(0.66, 0.33, 0.97, 0.22) : Theme.bgBase
                            border.color: isSel ? Theme.accentFxStudio : Theme.borderSubtle
                            RowLayout {
                                anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 6; spacing: 6
                                Text {
                                    text: "● Grade Point #" + (modelData.index + 1)
                                    color: Theme.textPrimary; font.pixelSize: 11; font.weight: isSel ? Font.DemiBold : Font.Normal
                                    elide: Text.ElideRight; Layout.fillWidth: true
                                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: studio.selectedPointGradeNode = modelData.index }
                                }
                                Rectangle {
                                    Layout.preferredWidth: 24
                                    Layout.preferredHeight: 24
                                    implicitWidth: 24
                                    implicitHeight: 24
                                    radius: 5
                                    color: pgDelMa.containsMouse ? "#5B1E28" : "#2D1C22"
                                    border.color: pgDelMa.containsMouse ? "#EF4444" : "#552832"
                                    Text { anchors.centerIn: parent; text: "×"; color: "#FCA5A5"; font.pixelSize: 14; font.bold: true }
                                    MouseArea {
                                        id: pgDelMa
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: studio.removePointGradeNode(modelData.index)
                                    }
                                }
                            }
                        }
                    }

                    ColumnLayout {
                        visible: studio.selectedPointGradeNode >= 0 && studio.selectedPointGradeNode < studio.pointGrades.length
                        Layout.fillWidth: true
                        property var cur: (studio.selectedPointGradeNode >= 0 && studio.selectedPointGradeNode < studio.pointGrades.length)
                                          ? studio.pointGrades[studio.selectedPointGradeNode] : null
                        ProSlider { label: "Radius"; from: 0.04; to: 0.65; stepSize: 0.01; decimals: 2; accentColor: Theme.accentFxStudio; useDirectValue: true; boundValue: parent.cur ? parent.cur.radius : 0.2; onValueEdited: function(v){ studio.setPointGradeParam(studio.selectedPointGradeNode, "radius", v) } }
                        ProSlider { label: "Brightness"; from: -100; to: 100; accentColor: Theme.accentFxStudio; useDirectValue: true; boundValue: parent.cur ? parent.cur.brightness : 0; onValueEdited: function(v){ studio.setPointGradeParam(studio.selectedPointGradeNode, "brightness", v) } }
                        ProSlider { label: "Contrast"; from: -100; to: 100; accentColor: Theme.accentFxStudio; useDirectValue: true; boundValue: parent.cur ? parent.cur.contrast : 0; onValueEdited: function(v){ studio.setPointGradeParam(studio.selectedPointGradeNode, "contrast", v) } }
                        ProSlider { label: "Saturation"; from: -100; to: 100; accentColor: Theme.accentFxStudio; useDirectValue: true; boundValue: parent.cur ? parent.cur.saturation : 0; onValueEdited: function(v){ studio.setPointGradeParam(studio.selectedPointGradeNode, "saturation", v) } }
                        ProSlider { label: "Structure"; from: -100; to: 100; accentColor: Theme.accentFxStudio; useDirectValue: true; boundValue: parent.cur ? parent.cur.structure : 0; onValueEdited: function(v){ studio.setPointGradeParam(studio.selectedPointGradeNode, "structure", v) } }
                        ProSlider { label: "Shadows"; from: -100; to: 100; accentColor: Theme.accentFxStudio; useDirectValue: true; boundValue: parent.cur ? parent.cur.shadows : 0; onValueEdited: function(v){ studio.setPointGradeParam(studio.selectedPointGradeNode, "shadows", v) } }
                        ProSlider { label: "Warmth"; from: -100; to: 100; accentColor: Theme.accentFxStudio; useDirectValue: true; boundValue: parent.cur ? parent.cur.warmth : 0; onValueEdited: function(v){ studio.setPointGradeParam(studio.selectedPointGradeNode, "warmth", v) } }
                    }
                }
            }

            // TAB 4: NoiseLab & FocusLab
            ColumnLayout {
                visible: root.fxTab === 4
                Layout.fillWidth: true
                spacing: 8

                SectionCard {
                    title: "NoiseLab Targeted Noise Reduction"
                    accentColor: Theme.accentFxStudio
                    showToggle: true
                    toggleKey: "fx.noiseEnabled"

                    ProCheckBox {
                        Layout.fillWidth: true
                        compactTouch: root.compactTouch
                        text: "Auto-Profile Flat Noise Patches"
                        checked: { var r = studio.paramsRevision; void(r); return studio.getParam("fx.noiseAuto") }
                        onToggled: studio.setParam("fx.noiseAuto", checked)
                    }
                    ProSlider { label: "Contrast (Luma) Noise"; paramKey: "fx.noiseContrast"; from: 0; to: 100; defaultValue: 35; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Color (Chroma) Noise"; paramKey: "fx.noiseColor"; from: 0; to: 100; defaultValue: 45; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Edge Preservation"; paramKey: "fx.noiseEdge"; from: 0; to: 100; defaultValue: 70; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                }

                SectionCard {
                    title: "FocusLab (RAW Pre & Output)"
                    accentColor: Theme.accentFxStudio

                    ProCheckBox {
                        Layout.fillWidth: true
                        compactTouch: root.compactTouch
                        text: "Enable RAW Pre-Sharpener"
                        checked: { var r = studio.paramsRevision; void(r); return studio.getParam("fx.sharpRaw") }
                        onToggled: studio.setParam("fx.sharpRaw", checked)
                    }
                    ProSlider { label: "Adaptive Sharpening"; paramKey: "fx.sharpAdaptive"; from: 0; to: 100; defaultValue: 35; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Micro-Structure"; paramKey: "fx.sharpMicro"; from: 0; to: 100; defaultValue: 20; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }

                    ProCheckBox {
                        Layout.fillWidth: true
                        compactTouch: root.compactTouch
                        text: "Enable Output Sharpener"
                        checked: { var r = studio.paramsRevision; void(r); return studio.getParam("fx.sharpOut") }
                        onToggled: studio.setParam("fx.sharpOut", checked)
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Text { text: "Output Target"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 84 }
                        ProComboBox {
                            Layout.fillWidth: true
                            compactTouch: root.compactTouch
                            minPopupWidth: 185
                            model: ["Display / Web", "Inkjet Print", "Continuous Tone", "Halftone Press", "Hybrid"]
                            currentIndex: { var r = studio.paramsRevision; void(r); return studio.getParam("fx.sharpTarget") }
                            onActivated: function(i) { studio.setParam("fx.sharpTarget", i) }
                        }
                    }
                    ProSlider { label: "Output Strength"; paramKey: "fx.sharpStrength"; from: 0; to: 100; defaultValue: 45; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Output Structure"; paramKey: "fx.sharpStructure"; from: -100; to: 100; defaultValue: 15; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                }
            }

            // TAB 5: HDRLab (Local Multi-Scale Tone Mapping)
            ColumnLayout {
                visible: root.fxTab === 5
                Layout.fillWidth: true
                spacing: 8

                SectionCard {
                    title: "HDRLab Local Tone Mapping"
                    accentColor: Theme.accentFxStudio
                    showToggle: true
                    toggleKey: "fx.hdrEnabled"

                    ProSlider { label: "Tone Compression"; paramKey: "fx.hdrComp"; from: 0; to: 100; defaultValue: 45; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Method Strength"; paramKey: "fx.hdrMethod"; from: 0; to: 100; defaultValue: 50; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "HDR Structure"; paramKey: "fx.hdrStructure"; from: -100; to: 100; defaultValue: 30; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Depth / Contrast"; paramKey: "fx.hdrDepth"; from: 0; to: 100; defaultValue: 25; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "Dramatic Glow"; paramKey: "fx.hdrGlow"; from: 0; to: 100; defaultValue: 0; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                    ProSlider { label: "HDR Saturation"; paramKey: "fx.hdrSat"; from: -100; to: 100; defaultValue: 10; accentColor: Theme.accentFxStudio; compactTouch: root.compactTouch }
                }
            }
    }
}
