import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus

Rectangle {
    id: strip
    height: 84
    color: Theme.bgPanel
    border.color: Theme.borderSubtle
    border.width: 1

    RowLayout {
        anchors.fill: parent
        anchors.margins: 6
        spacing: 8

        ListView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            orientation: ListView.Horizontal
            spacing: 8
            clip: true
            model: studio.catalogItems

            delegate: Rectangle {
                required property var modelData
                width: 116
                height: 70
                radius: 6
                color: Theme.bgCard
                border.color: studio.fileName === modelData.fileName ? Theme.personaColor(studio.activePersona) : Theme.borderSubtle
                border.width: studio.fileName === modelData.fileName ? 2 : 1

                Image {
                    anchors.fill: parent
                    anchors.margins: 3
                    source: "image://kuvahaus/thumb/" + modelData.thumbKey
                    fillMode: Image.PreserveAspectCrop
                    clip: true
                }

                Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 18
                    color: Qt.rgba(0, 0, 0, 0.72)
                    Text {
                        anchors.fill: parent
                        anchors.leftMargin: 4
                        anchors.rightMargin: 4
                        text: modelData.fileName
                        color: "#E5E7EB"
                        font.pixelSize: 9
                        elide: Text.ElideRight
                        verticalAlignment: Text.AlignVCenter
                    }
                }

                Rectangle {
                    visible: modelData.isRaw
                    anchors.top: parent.top
                    anchors.right: parent.right
                    anchors.margins: 4
                    width: 28; height: 14; radius: 3
                    color: Theme.accentRawLab
                    Text { anchors.centerIn: parent; text: "RAW"; color: "#0B0E14"; font.pixelSize: 8; font.bold: true }
                }

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: studio.openImageFile(modelData.path)
                }
            }
        }
    }
}
