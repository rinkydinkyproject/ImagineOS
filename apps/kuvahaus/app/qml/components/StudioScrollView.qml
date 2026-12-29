import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus

ScrollView {
    id: sv
    default property alias bodyData: bodyCol.data
    property real itemSpacing: 8

    clip: true
    contentWidth: availableWidth
    contentHeight: bodyCol.implicitHeight + 12

    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    ScrollBar.vertical: ScrollBar {
        id: vbar
        parent: sv
        x: sv.width - width
        y: 2
        height: sv.height - 4
        width: 10
        policy: ScrollBar.AsNeeded
        hoverEnabled: true

        background: Rectangle {
            color: "transparent"
        }

        contentItem: Rectangle {
            implicitWidth: 6
            radius: 3
            color: vbar.pressed ? Theme.personaColor(studio.activePersona)
                 : (vbar.hovered ? Theme.borderBright : "#3E475B")
            opacity: vbar.size < 1.0 ? (vbar.hovered || vbar.pressed ? 1.0 : 0.72) : 0.0
        }
    }

    // Dedicated 14px right gutter so the scrollbar NEVER overlaps cards, toggles, or delete buttons!
    ColumnLayout {
        id: bodyCol
        x: 0
        y: 0
        width: Math.max(100, sv.width - 14)
        spacing: sv.itemSpacing
    }
}
