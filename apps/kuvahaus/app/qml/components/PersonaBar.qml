import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus

Rectangle {
    id: bar
    property bool isCompact: false
    property bool isMobile: false
    signal openFileRequested()
    signal openFolderRequested()
    signal presetsRequested()

    height: isMobile ? 48 : 52
    color: Theme.bgPanel
    border.color: Theme.borderSubtle
    border.width: 1

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 10
        anchors.rightMargin: 10
        spacing: 8

        // KuvaHaus Brand Logo + Badge
        RowLayout {
            spacing: 8
            Image {
                source: "qrc:/qt/qml/KuvaHaus/kuvahaus.svg"
                sourceSize.width: 28
                sourceSize.height: 28
                Layout.preferredWidth: 28
                Layout.preferredHeight: 28
            }
            ColumnLayout {
                visible: !bar.isMobile
                spacing: 0
                Text {
                    text: "KuvaHaus"
                    color: Theme.textPrimary
                    font.pixelSize: 14
                    font.weight: Font.Bold
                }
                Text {
                    text: "UNIFIED SUITE"
                    color: Theme.personaColor(studio.activePersona)
                    font.pixelSize: 8
                    font.letterSpacing: 1.4
                    font.weight: Font.Bold
                }
            }
        }

        Rectangle {
            visible: !bar.isMobile
            width: 1
            Layout.preferredHeight: 26
            color: Theme.borderSubtle
        }

        // Unified Persona-Style Unified Persona Switcher (Desktop & Tablet)
        RowLayout {
            visible: !bar.isMobile
            spacing: 4
            Repeater {
                model: [
                    { idx: 0, label: "Library",    short: "LIB" },
                    { idx: 1, label: "RawLab",     short: "RAW" },
                    { idx: 2, label: "Develop",    short: "DEV" },
                    { idx: 3, label: "Analog",     short: "FLM" },
                    { idx: 4, label: "Geometry",   short: "GEO" },
                    { idx: 5, label: "FX Studio",  short: "FX"  },
                    { idx: 6, label: "ArtsyIntel", short: "AI"  },
                    { idx: 7, label: "Export",     short: "EXP" }
                ]
                delegate: Rectangle {
                    required property var modelData
                    property bool active: studio.activePersona === modelData.idx
                    property color pColor: Theme.personaColor(modelData.idx)

                    Layout.preferredHeight: 34
                    Layout.preferredWidth: bar.isCompact ? 56 : 88
                    radius: 7
                    color: active ? Qt.rgba(pColor.r, pColor.g, pColor.b, 0.20) : "transparent"
                    border.color: active ? pColor : (ma.containsMouse ? Theme.borderBright : "transparent")
                    border.width: 1

                    RowLayout {
                        anchors.centerIn: parent
                        spacing: 5
                        Rectangle {
                            width: 8
                            height: 8
                            radius: 4
                            color: pColor
                        }
                        Text {
                            text: bar.isCompact ? modelData.short : modelData.label
                            color: active ? Theme.textPrimary : Theme.textSecondary
                            font.pixelSize: 12
                            font.weight: active ? Font.DemiBold : Font.Normal
                        }
                    }

                    MouseArea {
                        id: ma
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: studio.activePersona = modelData.idx
                    }
                }
            }
        }

        Item { Layout.fillWidth: true }

        // Global Action Controls (Open, Compare, Undo/Redo, Layout Preview)
        RowLayout {
            spacing: 4

            Button {
                visible: bar.isCompact || bar.isMobile
                text: "Presets"
                implicitHeight: 30
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: bar.presetsRequested()
                background: Rectangle { radius: 6; color: Theme.bgElevated; border.color: Theme.borderSubtle }
                contentItem: Text { text: parent.text; color: Theme.accentDevelop; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; leftPadding: 8; rightPadding: 8 }
            }

            Button {
                text: bar.isMobile ? "Open" : "Open File"
                implicitHeight: 30
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: bar.openFileRequested()
                background: Rectangle { radius: 6; color: Theme.bgElevated; border.color: Theme.borderSubtle }
                contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 11; leftPadding: 10; rightPadding: 10; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }

            Button {
                text: studio.beforeAfterMode ? "Split: ON" : "Before/After"
                implicitHeight: 30
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: studio.beforeAfterMode = !studio.beforeAfterMode
                background: Rectangle {
                    radius: 6
                    color: studio.beforeAfterMode ? Theme.personaColor(studio.activePersona) : Theme.bgElevated
                    border.color: Theme.borderSubtle
                }
                contentItem: Text {
                    text: parent.text
                    color: studio.beforeAfterMode ? "#0D1016" : Theme.textPrimary
                    font.pixelSize: 11
                    font.weight: studio.beforeAfterMode ? Font.Bold : Font.Normal
                    leftPadding: 10; rightPadding: 10
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }

            Button {
                text: "↶"
                enabled: studio.canUndo
                implicitWidth: 30
                implicitHeight: 30
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                ToolTip.visible: hovered
                ToolTip.text: "Undo"
                onClicked: studio.undo()
                background: Rectangle { radius: 6; color: Theme.bgElevated; opacity: parent.enabled ? 1.0 : 0.4 }
                contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }

            Button {
                text: "↷"
                enabled: studio.canRedo
                implicitWidth: 30
                implicitHeight: 30
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                ToolTip.visible: hovered
                ToolTip.text: "Redo"
                onClicked: studio.redo()
                background: Rectangle { radius: 6; color: Theme.bgElevated; opacity: parent.enabled ? 1.0 : 0.4 }
                contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 14; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }

            // Responsive Form-Factor Previewer (Auto / Desktop / Tablet / Phone)
            ProComboBox {
                visible: !bar.isMobile
                implicitWidth: 96
                minPopupWidth: 114
                model: ["Auto UI", "Desktop", "Tablet", "Mobile"]
                currentIndex: studio.layoutOverride === "desktop" ? 1
                            : studio.layoutOverride === "tablet" ? 2
                            : studio.layoutOverride === "mobile" ? 3 : 0
                onActivated: function(i) {
                    studio.layoutOverride = (i === 1) ? "desktop" : (i === 2) ? "tablet" : (i === 3) ? "mobile" : "auto"
                }
            }
        }
    }
}
