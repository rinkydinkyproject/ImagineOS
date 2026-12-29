import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus

Item {
    id: libRoot
    property bool compactTouch: false
    signal openFolderRequested()

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 10

        // Library DAM Toolbar
        Rectangle {
            Layout.fillWidth: true
            height: compactTouch ? 56 : 48
            radius: 8
            color: Theme.bgCard
            border.color: Theme.borderSubtle

            RowLayout {
                anchors.fill: parent
                anchors.margins: 8
                spacing: 8

                Text {
                    text: "Media Library"
                    color: Theme.accentLibrary
                    font.pixelSize: 13
                    font.bold: true
                }

                TextField {
                    id: searchBox
                    placeholderText: "Search filename, camera, lens, keyword…"
                    Layout.fillWidth: true
                    color: Theme.textPrimary
                    placeholderTextColor: Theme.textMuted
                    background: Rectangle { radius: 6; color: Theme.bgBase; border.color: Theme.borderSubtle }
                    onTextChanged: studio.filterCatalog(text, minRatingCombo.currentIndex, rawOnlyCheck.checked)
                }

                ProComboBox {
                    id: minRatingCombo
                    model: ["All ★", "1+ ★", "2+ ★", "3+ ★", "4+ ★", "5 ★"]
                    implicitWidth: 84
                    minPopupWidth: 96
                    compactTouch: libRoot.compactTouch
                    onActivated: studio.filterCatalog(searchBox.text, currentIndex, rawOnlyCheck.checked)
                }

                ProCheckBox {
                    id: rawOnlyCheck
                    text: "RAW"
                    compactTouch: libRoot.compactTouch
                    onToggled: studio.filterCatalog(searchBox.text, minRatingCombo.currentIndex, checked)
                }

                Button {
                    text: studio.isScanning ? "Scanning…" : "+ Scan Folder"
                    enabled: !studio.isScanning
                    implicitHeight: 30
                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                    onClicked: libRoot.openFolderRequested()
                    background: Rectangle { radius: 6; color: Theme.accentLibrary; opacity: parent.enabled ? 1.0 : 0.6 }
                    contentItem: Text { text: parent.text; color: "#FFFFFF"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; leftPadding: 10; rightPadding: 10 }
                }
            }
        }

        // Live Non-Blocking Directory Loading Progress Banner
        Rectangle {
            visible: studio.isScanning
            Layout.fillWidth: true
            height: 44
            radius: 8
            color: "#1B2133"
            border.color: Theme.accentLibrary
            border.width: 1

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 12
                anchors.rightMargin: 10
                spacing: 10

                BusyIndicator {
                    running: studio.isScanning
                    implicitWidth: 24
                    implicitHeight: 24
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3
                    RowLayout {
                        Layout.fillWidth: true
                        Text {
                            text: studio.scanStatusText
                            color: Theme.textPrimary
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                            Layout.fillWidth: true
                        }
                        Text {
                            visible: studio.scanTotal > 0
                            text: Math.round(studio.scanProgress * 100) + "%"
                            color: Theme.accentLibrary
                            font.pixelSize: 11
                            font.family: "monospace"
                            font.bold: true
                        }
                    }
                    ProgressBar {
                        Layout.fillWidth: true
                        from: 0.0
                        to: 1.0
                        indeterminate: studio.scanTotal === 0
                        value: studio.scanProgress
                    }
                }

                Button {
                    text: "Cancel"
                    implicitHeight: 28
                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                    onClicked: studio.cancelScan()
                    background: Rectangle { radius: 6; color: "#3A1F26" }
                    contentItem: Text { text: parent.text; color: "#FCA5A5"; font.pixelSize: 11; leftPadding: 10; rightPadding: 10; verticalAlignment: Text.AlignVCenter }
                }
            }
        }

        // Photo Grid
        GridView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            cellWidth: compactTouch ? 180 : 230
            cellHeight: compactTouch ? 190 : 220
            model: studio.catalogItems

            delegate: Item {
                required property var modelData
                width: GridView.view.cellWidth
                height: GridView.view.cellHeight

                Rectangle {
                    anchors.fill: parent
                    anchors.margins: 6
                    radius: 8
                    color: Theme.bgCard
                    border.color: studio.fileName === modelData.fileName ? Theme.accentLibrary : Theme.borderSubtle
                    border.width: studio.fileName === modelData.fileName ? 2 : 1

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 6

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            radius: 6
                            color: Theme.bgBase
                            clip: true

                            Image {
                                anchors.fill: parent
                                source: "image://kuvahaus/thumb/" + modelData.thumbKey
                                fillMode: Image.PreserveAspectCrop
                            }

                            Rectangle {
                                visible: modelData.isRaw
                                anchors.top: parent.top
                                anchors.right: parent.right
                                anchors.margins: 6
                                width: 34; height: 16; radius: 4
                                color: Theme.accentRawLab
                                Text { anchors.centerIn: parent; text: "RAW"; color: "#0B0D12"; font.pixelSize: 9; font.bold: true }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: studio.openImageFile(modelData.path)
                                onDoubleClicked: {
                                    studio.openImageFile(modelData.path)
                                    studio.activePersona = 2
                                }
                            }
                        }

                        Text {
                            text: modelData.fileName
                            color: Theme.textPrimary
                            font.pixelSize: 11
                            font.bold: true
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }

                        Text {
                            text: modelData.cameraInfo
                            color: Theme.textMuted
                            font.pixelSize: 9
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                        }

                        // Star rating + Edit button row
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Repeater {
                                model: 5
                                Text {
                                    required property int index
                                    text: index < modelData.rating ? "★" : "☆"
                                    color: index < modelData.rating ? "#F59E0B" : Theme.textMuted
                                    font.pixelSize: 13
                                    MouseArea {
                                        anchors.fill: parent
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: studio.setCatalogRating(modelData.path, index + 1)
                                    }
                                }
                            }
                            Item { Layout.fillWidth: true }
                            Button {
                                text: "Develop →"
                                implicitHeight: 24
                                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                                onClicked: {
                                    studio.openImageFile(modelData.path)
                                    studio.activePersona = 2
                                }
                                background: Rectangle { radius: 4; color: Theme.bgElevated }
                                contentItem: Text { text: parent.text; color: Theme.accentDevelop; font.pixelSize: 10; font.bold: true; leftPadding: 6; rightPadding: 6; verticalAlignment: Text.AlignVCenter }
                            }
                        }
                    }
                }
            }
        }

        // Engine Capabilities Status Strip
        Rectangle {
            Layout.fillWidth: true
            height: 36
            radius: 6
            color: Theme.bgPanel
            border.color: Theme.borderSubtle
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                Text {
                    text: "Engine: " + studio.capabilities.join("  •  ")
                    color: Theme.textMuted
                    font.pixelSize: 10
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
            }
        }
    }
}
