import QtQuick
import QtQuick.Controls
import KuvaHaus

CheckBox {
    id: control
    property bool compactTouch: false

    TextMetrics {
        id: tm
        font.pixelSize: control.compactTouch ? 12 : 11
        text: control.text
    }

    implicitWidth: Math.min(240, 16 + control.spacing + tm.advanceWidth + 4)
    implicitHeight: compactTouch ? 30 : 24
    topInset: 0
    bottomInset: 0
    leftInset: 0
    rightInset: 0
    padding: 0
    spacing: 8

    indicator: Rectangle {
        x: control.leftPadding
        y: (control.height - height) / 2
        implicitWidth: 16
        implicitHeight: 16
        width: 16
        height: 16
        radius: 4
        color: control.checked ? Theme.personaColor(studio.activePersona) : Theme.bgBase
        border.color: control.checked ? Theme.personaColor(studio.activePersona)
                    : (control.hovered ? Theme.borderBright : "#4B5568")
        border.width: 1

        Text {
            anchors.centerIn: parent
            visible: control.checked
            text: "✓"
            color: "#0B0D12"
            font.pixelSize: 11
            font.bold: true
        }
    }

    contentItem: Text {
        leftPadding: control.indicator.width + control.spacing
        text: control.text
        color: control.enabled ? Theme.textPrimary : Theme.textMuted
        font.pixelSize: control.compactTouch ? 12 : 11
        fontSizeMode: Text.HorizontalFit
        minimumPixelSize: 9
        elide: Text.ElideRight
        verticalAlignment: Text.AlignVCenter
    }
}
