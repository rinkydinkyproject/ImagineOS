import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import KuvaHaus

Item {
    id: root
    property string label: "Parameter"
    property string paramKey: ""
    property real from: -100
    property real to: 100
    property real defaultValue: 0
    property real stepSize: 1
    property int decimals: 0
    property string suffix: ""
    property color accentColor: Theme.accentDevelop
    property bool compactTouch: false
    property real boundValue: defaultValue
    property bool useDirectValue: false

    signal valueEdited(real v)

    implicitHeight: compactTouch ? 48 : 38
    Layout.fillWidth: true

    function currentVal() {
        if (useDirectValue) return boundValue
        if (!paramKey) return defaultValue
        var rev = studio.paramsRevision // establish reactive dependency
        void(rev)
        return Number(studio.getParam(paramKey))
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 2

        RowLayout {
            Layout.fillWidth: true
            Text {
                text: root.label
                color: Theme.textSecondary
                font.pixelSize: compactTouch ? 12 : 11
                font.weight: Font.Medium
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
            Text {
                text: {
                    var v = slider.pressed ? slider.value : root.currentVal()
                    var prefix = (root.from < 0 && v > 0.0001) ? "+" : ""
                    return prefix + v.toFixed(root.decimals) + root.suffix
                }
                color: Math.abs((slider.pressed ? slider.value : root.currentVal()) - root.defaultValue) > 0.001
                       ? root.accentColor : Theme.textMuted
                font.pixelSize: compactTouch ? 12 : 11
                font.family: "monospace"
                font.weight: Font.DemiBold
            }
        }

        Slider {
            id: slider
            Layout.fillWidth: true
            implicitHeight: compactTouch ? 26 : 18
            from: root.from
            to: root.to
            stepSize: root.stepSize
            value: root.currentVal()

            onMoved: {
                if (root.useDirectValue) {
                    root.valueEdited(value)
                } else if (root.paramKey) {
                    studio.setParam(root.paramKey, value)
                }
            }

            background: Rectangle {
                x: slider.leftPadding
                y: slider.topPadding + slider.availableHeight / 2 - height / 2
                width: slider.availableWidth
                height: compactTouch ? 6 : 4
                radius: height / 2
                color: "#2B3242"

                // Active fill bar (centered at zero if bipolar slider!)
                Rectangle {
                    property real zeroNorm: (root.from < 0 && root.to > 0)
                        ? (-root.from) / (root.to - root.from) : 0.0
                    property real curNorm: slider.visualPosition
                    x: Math.min(zeroNorm, curNorm) * parent.width
                    width: Math.max(2, Math.abs(curNorm - zeroNorm) * parent.width)
                    height: parent.height
                    radius: parent.radius
                    color: root.accentColor
                }
            }

            handle: Rectangle {
                x: slider.leftPadding + slider.visualPosition * (slider.availableWidth - width)
                y: slider.topPadding + slider.availableHeight / 2 - height / 2
                implicitWidth: compactTouch ? 18 : 13
                implicitHeight: compactTouch ? 18 : 13
                radius: width / 2
                color: slider.pressed ? "#FFFFFF" : "#E5EAF2"
                border.color: root.accentColor
                border.width: 2
            }

            MouseArea {
                anchors.fill: parent
                acceptedButtons: Qt.LeftButton
                propagateComposedEvents: true
                onPressed: function(mouse) { mouse.accepted = false }
                onDoubleClicked: {
                    if (root.useDirectValue) {
                        root.valueEdited(root.defaultValue)
                    } else if (root.paramKey) {
                        studio.setParam(root.paramKey, root.defaultValue)
                    }
                }
            }
        }
    }
}
