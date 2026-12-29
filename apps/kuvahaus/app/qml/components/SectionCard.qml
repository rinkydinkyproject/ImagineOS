import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus

Rectangle {
    id: card
    property string title: "Module"
    property color accentColor: Theme.accentDevelop
    property bool expanded: true
    property bool showToggle: false
    property string toggleKey: ""
    default property alias contentData: innerCol.data

    Layout.fillWidth: true
    implicitWidth: 120
    implicitHeight: mainCol.implicitHeight + 16
    clip: true
    radius: 8
    color: Theme.bgCard
    border.color: Theme.borderSubtle
    border.width: 1

    ColumnLayout {
        id: mainCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 8
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            spacing: 6

            Rectangle {
                Layout.preferredWidth: 3
                Layout.preferredHeight: 14
                radius: 2
                color: card.accentColor
            }

            Text {
                text: card.title
                color: Theme.textPrimary
                font.pixelSize: 12
                font.weight: Font.DemiBold
                elide: Text.ElideRight
                Layout.fillWidth: true
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: card.expanded = !card.expanded
                }
            }

            Switch {
                visible: card.showToggle && card.toggleKey !== ""
                topInset: 0
                bottomInset: 0
                leftInset: 0
                rightInset: 0
                padding: 0
                Layout.preferredHeight: 24
                checked: {
                    if (!card.toggleKey) return false
                    var rev = studio.paramsRevision
                    void(rev)
                    return Boolean(studio.getParam(card.toggleKey))
                }
                scale: 0.78
                onToggled: if (card.toggleKey) studio.setParam(card.toggleKey, checked)
            }

            Text {
                Layout.preferredWidth: 20
                Layout.preferredHeight: 20
                text: card.expanded ? "▾" : "▸"
                color: Theme.textMuted
                font.pixelSize: 13
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: card.expanded = !card.expanded
                }
            }
        }

        ColumnLayout {
            id: innerCol
            visible: card.expanded
            Layout.fillWidth: true
            spacing: 6
        }
    }
}
