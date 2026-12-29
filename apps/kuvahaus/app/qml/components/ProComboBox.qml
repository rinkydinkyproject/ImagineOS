import QtQuick
import QtQuick.Controls
import KuvaHaus

ComboBox {
    id: control
    property bool compactTouch: false
    property real minPopupWidth: 195
    property bool alignPopupRight: true

    implicitWidth: Math.max(implicitBackgroundWidth + leftInset + rightInset, 110)
    implicitHeight: compactTouch ? 36 : 30
    topInset: 0
    bottomInset: 0
    leftInset: 0
    rightInset: 0
    leftPadding: 8
    rightPadding: 22
    topPadding: 0
    bottomPadding: 0
    font.pixelSize: compactTouch ? 12 : 11

    background: Rectangle {
        radius: 6
        color: control.enabled ? Theme.bgBase : "#12151C"
        border.color: control.activeFocus || control.popup.visible ? Theme.personaColor(studio.activePersona) : Theme.borderBright
        border.width: 1
    }

    indicator: Text {
        x: control.width - width - 6
        y: (control.height - height) / 2
        text: control.popup.visible ? "▴" : "▾"
        color: Theme.textSecondary
        font.pixelSize: 11
    }

    contentItem: Item {
        implicitHeight: control.implicitHeight

        Text {
            visible: !control.editable
            anchors.fill: parent
            text: control.displayText
            color: control.enabled ? Theme.textPrimary : Theme.textMuted
            font.pixelSize: control.font.pixelSize
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: 8
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: Text.AlignLeft
            elide: Text.ElideRight
        }

        TextInput {
            visible: control.editable
            anchors.fill: parent
            text: control.editText
            color: Theme.textPrimary
            font.pixelSize: control.font.pixelSize
            verticalAlignment: TextInput.AlignVCenter
            selectByMouse: true
            clip: true
            onTextEdited: control.editText = text
            onEditingFinished: control.editText = text
            onAccepted: control.accepted()
        }
    }

    delegate: ItemDelegate {
        id: itemDel
        required property var modelData
        required property int index
        width: ListView.view ? ListView.view.width : control.width
        implicitHeight: compactTouch ? 34 : 28
        highlighted: control.highlightedIndex === index
        topPadding: 0
        bottomPadding: 0
        leftPadding: 10
        rightPadding: 10

        background: Rectangle {
            color: itemDel.highlighted ? Theme.bgElevated
                 : (control.currentIndex === itemDel.index ? "#202736" : "transparent")
        }

        contentItem: Text {
            text: control.textRole ? String(itemDel.modelData[control.textRole]) : String(itemDel.modelData)
            color: control.currentIndex === itemDel.index ? Theme.personaColor(studio.activePersona) : Theme.textPrimary
            font.pixelSize: compactTouch ? 12 : 11
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: 9
            font.bold: control.currentIndex === itemDel.index
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
    }

    popup: Popup {
        y: control.height + 2
        width: Math.max(control.width, control.minPopupWidth)
        x: control.alignPopupRight ? Math.min(0, control.width - width) : 0
        implicitHeight: Math.min(contentItem.implicitHeight + 8, 320)
        padding: 4

        background: Rectangle {
            radius: 7
            color: Theme.bgPanel
            border.color: Theme.borderBright
            border.width: 1
        }

        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: control.popup.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
            ScrollBar.vertical: ScrollBar {
                policy: ScrollBar.AsNeeded
                width: 6
            }
        }
    }
}
