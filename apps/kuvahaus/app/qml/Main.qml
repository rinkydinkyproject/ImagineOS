import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import KuvaHaus
import KuvaHaus.Native

ApplicationWindow {
    id: win
    visible: true
    width: 1440
    height: 900
    minimumWidth: 360
    minimumHeight: 600
    title: "KuvaHaus " + appVersion + " — " + Theme.personaName(studio.activePersona) + "  (" + studio.fileName + ")"
    color: Theme.bgBase

    // Responsive Breakpoint Engine: Desktop Workstation vs Tablet Studio vs Mobile Compact
    readonly property string effectiveLayout: {
        if (studio.layoutOverride !== "auto") return studio.layoutOverride
        if (width < 760) return "mobile"
        if (width < 1160) return "tablet"
        return "desktop"
    }
    readonly property bool isMobile: effectiveLayout === "mobile"
    readonly property bool isTablet: effectiveLayout === "tablet"
    readonly property bool isDesktop: effectiveLayout === "desktop"
    property bool mobileSheetOpen: true
    property bool tabletDrawerOpen: true
    property bool artsyWebActive: false

    FileDialog {
        id: openFileDialog
        title: "Open RAW or Image File"
        nameFilters: [
            "All Photos (*.dng *.cr2 *.cr3 *.nef *.arw *.raf *.orf *.rw2 *.tif *.tiff *.png *.jpg *.jpeg *.webp *.jxl *.avif *.heic)",
            "All Files (*)"
        ]
        onAccepted: studio.openImageFile(selectedFile)
    }

    FolderDialog {
        id: openFolderDialog
        title: "Select Photo Folder to Index in Library DAM"
        onAccepted: studio.openFolder(selectedFolder)
    }

    // Keyboard shortcuts (Desktop & external tablet keyboard)
    Shortcut { sequences: [StandardKey.Undo]; onActivated: studio.undo() }
    Shortcut { sequences: [StandardKey.Redo]; onActivated: studio.redo() }
    Shortcut { sequence: "B"; onActivated: studio.beforeAfterMode = !studio.beforeAfterMode }
    Shortcut { sequence: "1"; onActivated: studio.activePersona = 0 }
    Shortcut { sequence: "2"; onActivated: studio.activePersona = 1 }
    Shortcut { sequence: "3"; onActivated: studio.activePersona = 2 }
    Shortcut { sequence: "4"; onActivated: studio.activePersona = 3 }
    Shortcut { sequence: "5"; onActivated: studio.activePersona = 4 }
    Shortcut { sequence: "6"; onActivated: studio.activePersona = 5 }
    Shortcut { sequence: "7"; onActivated: studio.activePersona = 6 }
    Shortcut { sequence: "8"; onActivated: studio.activePersona = 7 }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // Top Unified Persona-Style Unified Studio Persona Bar
        PersonaBar {
            Layout.fillWidth: true
            isCompact: win.isTablet
            isMobile: win.isMobile
            onOpenFileRequested: openFileDialog.open()
            onOpenFolderRequested: openFolderDialog.open()
            onPresetsRequested: mobilePresetsDialog.open()
        }

        // Main Workspace Area
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            // PERSONA 0: FULL-WORKSPACE LIBRARY DAM
            LibraryStudio {
                anchors.fill: parent
                visible: studio.activePersona === 0
                compactTouch: !win.isDesktop
                onOpenFolderRequested: openFolderDialog.open()
            }

            // PERSONAS 1..6: UNIFIED LIVE CANVAS + ADAPTIVE STUDIO DOCKS
            RowLayout {
                anchors.fill: parent
                visible: studio.activePersona !== 0
                spacing: 0

                // LEFT DOCK (Desktop Only): Custom Workflow Presets, Built-In Presets & Test Scenes
                Rectangle {
                    visible: win.isDesktop
                    Layout.preferredWidth: 238
                    Layout.fillHeight: true
                    color: Theme.bgPanel
                    border.color: Theme.borderSubtle
                    border.width: 1

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 8

                        StudioScrollView {
                            Layout.fillWidth: true
                            Layout.fillHeight: true

                                // MY WORKFLOW PRESETS (User-Created)
                                RowLayout {
                                    Layout.fillWidth: true
                                    Text {
                                        text: "MY PRESETS"
                                        color: Theme.textMuted
                                        font.pixelSize: 10
                                        font.letterSpacing: 1.2
                                        font.bold: true
                                        Layout.fillWidth: true
                                    }
                                    Button {
                                        text: "+ Save"
                                        implicitHeight: 24
                                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                                        onClicked: savePresetDialog.open()
                                        background: Rectangle { radius: 5; color: Theme.accentDevelop }
                                        contentItem: Text { text: parent.text; color: "#0B0D12"; font.pixelSize: 10; font.bold: true; leftPadding: 8; rightPadding: 8; verticalAlignment: Text.AlignVCenter }
                                    }
                                }

                                Text {
                                    visible: studio.userPresets.length === 0
                                    text: "Save your current adjustments across all studios as reusable workflow presets."
                                    color: Theme.textMuted
                                    font.pixelSize: 10
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }

                                Repeater {
                                    model: studio.userPresets
                                    delegate: Rectangle {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        height: 46
                                        radius: 7
                                        color: maUserPre.containsMouse ? Theme.bgElevated : Theme.bgCard
                                        border.color: maUserPre.containsMouse ? modelData.accentColor : Theme.borderSubtle

                                        RowLayout {
                                            anchors.fill: parent
                                            anchors.margins: 6
                                            spacing: 5
                                            Rectangle { Layout.preferredWidth: 4; Layout.fillHeight: true; radius: 2; color: modelData.accentColor }
                                            ColumnLayout {
                                                spacing: 1
                                                Layout.fillWidth: true
                                                Text { text: modelData.name; color: Theme.textPrimary; font.pixelSize: 11; font.weight: Font.DemiBold; elide: Text.ElideRight; Layout.fillWidth: true }
                                                Text { text: modelData.subtitle; color: Theme.textMuted; font.pixelSize: 9; elide: Text.ElideRight; Layout.fillWidth: true }
                                                MouseArea {
                                                    id: maUserPre
                                                    anchors.fill: parent
                                                    hoverEnabled: true
                                                    cursorShape: Qt.PointingHandCursor
                                                    onClicked: studio.applyUserPreset(modelData.id)
                                                }
                                            }
                                            Rectangle {
                                                Layout.preferredWidth: 22; Layout.preferredHeight: 22
                                                implicitWidth: 22; implicitHeight: 22
                                                radius: 4
                                                color: updPreMa.containsMouse ? Theme.bgElevated : "transparent"
                                                border.color: updPreMa.containsMouse ? Theme.borderBright : "transparent"
                                                Text { anchors.centerIn: parent; text: "↻"; color: Theme.textSecondary; font.pixelSize: 12 }
                                                ToolTip.visible: updPreMa.containsMouse
                                                ToolTip.text: "Update preset with current settings"
                                                MouseArea {
                                                    id: updPreMa
                                                    anchors.fill: parent
                                                    hoverEnabled: true
                                                    cursorShape: Qt.PointingHandCursor
                                                    onClicked: studio.updateUserPreset(modelData.id)
                                                }
                                            }
                                            Rectangle {
                                                Layout.preferredWidth: 22; Layout.preferredHeight: 22
                                                implicitWidth: 22; implicitHeight: 22
                                                radius: 4
                                                color: delPreMa.containsMouse ? "#5B1E28" : "#2D1C22"
                                                border.color: delPreMa.containsMouse ? "#EF4444" : "#552832"
                                                Text { anchors.centerIn: parent; text: "×"; color: "#FCA5A5"; font.pixelSize: 13; font.bold: true }
                                                ToolTip.visible: delPreMa.containsMouse
                                                ToolTip.text: "Delete custom preset"
                                                MouseArea {
                                                    id: delPreMa
                                                    anchors.fill: parent
                                                    hoverEnabled: true
                                                    cursorShape: Qt.PointingHandCursor
                                                    onClicked: studio.deleteUserPreset(modelData.id)
                                                }
                                            }
                                        }
                                    }
                                }

                                Rectangle { Layout.fillWidth: true; height: 1; color: Theme.borderSubtle }

                                Text {
                                    text: "BUILT-IN PRESETS"
                                    color: Theme.textMuted
                                    font.pixelSize: 10
                                    font.letterSpacing: 1.2
                                    font.bold: true
                                }

                                Repeater {
                                    model: [
                                        { id: "clean_natural", name: "Clean Natural Default", sub: "Adaptive Denoise + Light Pop", col: Theme.accentGeometry },
                                        { id: "rawlab_deep",   name: "RawLab High-ISO Clean", sub: "Hybrid NLM + Deconv",        col: Theme.accentRawLab },
                                        { id: "landscape_pop", name: "Alpine Dynamic Pop",    sub: "AdaptiveLight + Dehaze",     col: Theme.accentDevelop },
                                        { id: "cinema_800",    name: "Cinema 800T Grain",     sub: "Analog Film + Grain",        col: Theme.accentAnalog },
                                        { id: "arch_straight", name: "Arch Keystone + Vol",   sub: "Keystone & Projection",      col: Theme.accentGeometry },
                                        { id: "fine_art_bw",   name: "MonoLab Gallery B&W",   sub: "Red Filter + Burn",          col: Theme.accentFxStudio },
                                        { id: "hdr_dramatic",  name: "HDRLab Local ToneMap",  sub: "Bilateral Compression",      col: Theme.accentFxStudio }
                                    ]
                                    delegate: Rectangle {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        height: 44
                                        radius: 7
                                        color: maPre.containsMouse ? Theme.bgElevated : Theme.bgCard
                                        border.color: maPre.containsMouse ? modelData.col : Theme.borderSubtle

                                        RowLayout {
                                            anchors.fill: parent
                                            anchors.margins: 8
                                            spacing: 8
                                            Rectangle { Layout.preferredWidth: 4; Layout.fillHeight: true; radius: 2; color: modelData.col }
                                            ColumnLayout {
                                                spacing: 1
                                                Layout.fillWidth: true
                                                Text { text: modelData.name; color: Theme.textPrimary; font.pixelSize: 11; font.weight: Font.DemiBold; elide: Text.ElideRight; Layout.fillWidth: true }
                                                Text { text: modelData.sub; color: Theme.textMuted; font.pixelSize: 9; elide: Text.ElideRight; Layout.fillWidth: true }
                                            }
                                        }
                                        MouseArea {
                                            id: maPre
                                            anchors.fill: parent
                                            hoverEnabled: true
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: studio.applyPreset(modelData.id)
                                        }
                                    }
                                }

                                Rectangle { Layout.fillWidth: true; height: 1; color: Theme.borderSubtle }

                                Text {
                                    text: "BUILT-IN TEST SCENES"
                                    color: Theme.textMuted
                                    font.pixelSize: 10
                                    font.letterSpacing: 1.2
                                    font.bold: true
                                }

                                Button {
                                    Layout.fillWidth: true; implicitHeight: 30; text: "Alpine Golden Hour"
                                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                                    onClicked: studio.loadDemoScene(0)
                                    background: Rectangle { radius: 6; color: Theme.bgCard; border.color: Theme.borderSubtle }
                                    contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                                }
                                Button {
                                    Layout.fillWidth: true; implicitHeight: 30; text: "Cathedral Architecture"
                                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                                    onClicked: studio.loadDemoScene(1)
                                    background: Rectangle { radius: 6; color: Theme.bgCard; border.color: Theme.borderSubtle }
                                    contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                                }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            Button {
                                Layout.fillWidth: true; implicitHeight: 30; text: "Reset Studio"
                                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                                onClicked: studio.resetCurrentStudio()
                                background: Rectangle { radius: 6; color: Theme.bgElevated }
                                contentItem: Text { text: parent.text; color: Theme.textSecondary; font.pixelSize: 10; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                            }
                            Button {
                                Layout.fillWidth: true; implicitHeight: 30; text: "Reset All"
                                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                                onClicked: studio.resetAll()
                                background: Rectangle { radius: 6; color: "#3A1F26" }
                                contentItem: Text { text: parent.text; color: "#FCA5A5"; font.pixelSize: 10; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                            }
                        }
                    }
                }

                // CENTER WORKSPACE: Live Hardware Canvas (+ Embedded ArtsyIntel Web Drop-In Split) + Optional Filmstrip
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 0

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: 0

                        StudioCanvas {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: (studio.activePersona === 6 && win.artsyWebActive && hasWebEngine) ? 380 : 800
                        }

                        // Embedded Live Chromium WebView for ArtsyIntel Web Drop-In (loaded dynamically when WebEngine active)
                        Loader {
                            visible: studio.activePersona === 6 && win.artsyWebActive && hasWebEngine
                            active: hasWebEngine && studio.activePersona === 6 && win.artsyWebActive
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: 560
                            source: active ? "qrc:/qt/qml/KuvaHaus/ArtsyWebView.qml" : ""
                        }
                    }

                    // Mobile Collapsible Bottom Adjustment Sheet
                    Rectangle {
                        visible: win.isMobile
                        Layout.fillWidth: true
                        Layout.preferredHeight: win.mobileSheetOpen ? win.height * 0.44 : 38
                        color: Theme.bgPanel
                        border.color: Theme.borderSubtle

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                Text {
                                    text: Theme.personaName(studio.activePersona) + " Controls"
                                    color: Theme.personaColor(studio.activePersona)
                                    font.pixelSize: 12; font.bold: true
                                    Layout.fillWidth: true
                                }
                                Button {
                                    text: win.mobileSheetOpen ? "Hide ▾" : "Edit ▴"
                                    implicitHeight: 26
                                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                                    onClicked: win.mobileSheetOpen = !win.mobileSheetOpen
                                    background: Rectangle { radius: 5; color: Theme.bgElevated }
                                    contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 11; leftPadding: 8; rightPadding: 8; verticalAlignment: Text.AlignVCenter }
                                }
                            }

                            Loader {
                                visible: win.mobileSheetOpen
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                sourceComponent: inspectorStackComp
                            }
                        }
                    }

                    // Desktop Bottom Filmstrip
                    FilmstripBar {
                        visible: win.isDesktop
                        Layout.fillWidth: true
                    }
                }

                // RIGHT STUDIO INSPECTOR DOCK (Desktop & Tablet)
                Rectangle {
                    visible: win.isDesktop || (win.isTablet && win.tabletDrawerOpen)
                    Layout.preferredWidth: win.isTablet ? 310 : 340
                    Layout.fillHeight: true
                    color: Theme.bgPanel
                    border.color: Theme.borderSubtle
                    border.width: 1

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 8

                        // Studio Header Banner
                        RowLayout {
                            Layout.fillWidth: true
                            ColumnLayout {
                                spacing: 1
                                Layout.fillWidth: true
                                Text {
                                    text: (studio.activePersona === 5 || studio.activePersona === 6)
                                          ? Theme.personaName(studio.activePersona)
                                          : (Theme.personaName(studio.activePersona) + " Studio")
                                    color: Theme.personaColor(studio.activePersona)
                                    font.pixelSize: 14
                                    font.bold: true
                                }
                                Text {
                                    text: Theme.personaTagline(studio.activePersona)
                                    color: Theme.textMuted
                                    font.pixelSize: 9
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                            }
                            Button {
                                visible: win.isTablet
                                text: "Hide"
                                implicitHeight: 26
                                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                                onClicked: win.tabletDrawerOpen = false
                                background: Rectangle { radius: 5; color: Theme.bgElevated }
                                contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 10; leftPadding: 8; rightPadding: 8; verticalAlignment: Text.AlignVCenter }
                            }
                        }

                        // Real-Time RGB / Luminance Histogram
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 92
                            radius: 7
                            color: "#12151B"
                            border.color: Theme.borderSubtle
                            clip: true

                            HistogramItem {
                                anchors.fill: parent
                                anchors.margins: 2
                                redBins: studio.histogramRed
                                greenBins: studio.histogramGreen
                                blueBins: studio.histogramBlue
                                lumaBins: studio.histogramLuma
                                highlightClipPct: studio.highlightClipPct
                                shadowClipPct: studio.shadowClipPct
                            }
                        }

                        // Active Studio Inspector Panels
                        Loader {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            sourceComponent: inspectorStackComp
                        }
                    }
                }
            }

            // Floating Tablet Drawer Re-open Button
            Button {
                visible: win.isTablet && !win.tabletDrawerOpen && studio.activePersona !== 0
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 12
                text: "Studio Panels ◂"
                onClicked: win.tabletDrawerOpen = true
                background: Rectangle { radius: 18; color: Theme.personaColor(studio.activePersona) }
                contentItem: Text { text: parent.text; color: "#0B0D12"; font.pixelSize: 11; font.bold: true; leftPadding: 12; rightPadding: 12; topPadding: 6; bottomPadding: 6 }
            }
        }

        // MOBILE BOTTOM PERSONA TAB BAR (Android & iOS Friendly!)
        Rectangle {
            visible: win.isMobile
            Layout.fillWidth: true
            height: 54
            color: Theme.bgPanel
            border.color: Theme.borderSubtle
            RowLayout {
                anchors.fill: parent
                spacing: 0
                Repeater {
                    model: [
                        { idx: 0, label: "Lib" }, { idx: 1, label: "RAW" },
                        { idx: 2, label: "Dev" }, { idx: 3, label: "Film" },
                        { idx: 4, label: "Geo" }, { idx: 5, label: "FX" },
                        { idx: 6, label: "AI" },  { idx: 7, label: "Exp" }
                    ]
                    delegate: Item {
                        required property var modelData
                        property bool active: studio.activePersona === modelData.idx
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        ColumnLayout {
                            anchors.centerIn: parent
                            spacing: 3
                            Rectangle {
                                Layout.alignment: Qt.AlignHCenter
                                width: 22; height: 4; radius: 2
                                color: active ? Theme.personaColor(modelData.idx) : "transparent"
                            }
                            Text {
                                text: modelData.label
                                color: active ? Theme.textPrimary : Theme.textMuted
                                font.pixelSize: 11
                                font.bold: active
                            }
                        }
                        MouseArea { anchors.fill: parent; onClicked: studio.activePersona = modelData.idx }
                    }
                }
            }
        }

        // Desktop/Tablet Status Bar with Live Background Loading Progress
        Rectangle {
            visible: !win.isMobile
            Layout.fillWidth: true
            height: 26
            color: "#0B0D12"
            border.color: Theme.borderSubtle
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 10
                anchors.rightMargin: 10
                spacing: 10
                BusyIndicator {
                    visible: studio.isScanning || studio.isLoadingFile
                    running: visible
                    implicitWidth: 16
                    implicitHeight: 16
                }
                Text {
                    text: studio.isScanning ? studio.scanStatusText : studio.statusMessage
                    color: (studio.isScanning || studio.isLoadingFile) ? Theme.accentRawLab : Theme.textSecondary
                    font.pixelSize: 10
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
                ProgressBar {
                    visible: studio.isScanning
                    implicitWidth: 120
                    from: 0.0; to: 1.0
                    indeterminate: studio.scanTotal === 0
                    value: studio.scanProgress
                }
                Text { text: "v" + appVersion + "  •  " + studio.dimensionsText + "  •  32-bit Linear Rec.2020"; color: Theme.textMuted; font.pixelSize: 10 }
            }
        }
    }

    // Create Custom Workflow Preset Modal Dialog
    Dialog {
        id: savePresetDialog
        title: "Save Workflow Preset"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(380, win.width - 32)
        property string pickedColor: "#F59E0B"

        background: Rectangle {
            radius: 10
            color: Theme.bgPanel
            border.color: Theme.borderBright
            border.width: 1
        }

        ColumnLayout {
            anchors.fill: parent
            spacing: 10

            Text {
                text: "Captures your current RawLab, Develop, Analog, Geometry, and FX Studio settings for 1-click reuse."
                color: Theme.textMuted
                font.pixelSize: 11
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            TextField {
                id: presetNameField
                Layout.fillWidth: true
                placeholderText: "Preset name (e.g. Portrait Daylight)"
                color: Theme.textPrimary
                placeholderTextColor: Theme.textMuted
            }

            TextField {
                id: presetSubField
                Layout.fillWidth: true
                placeholderText: "Workflow note (e.g. Light denoise + warm tones)"
                color: Theme.textPrimary
                placeholderTextColor: Theme.textMuted
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Text { text: "Tag Color"; color: Theme.textSecondary; font.pixelSize: 11; Layout.fillWidth: true }
                Repeater {
                    model: ["#F59E0B", "#06B6D4", "#EC4899", "#10B981", "#A855F7", "#6366F1"]
                    delegate: Rectangle {
                        required property string modelData
                        width: 22; height: 22; radius: 11
                        color: modelData
                        border.color: savePresetDialog.pickedColor === modelData ? "#FFFFFF" : "transparent"
                        border.width: 2
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: savePresetDialog.pickedColor = modelData
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Item { Layout.fillWidth: true }
                Button {
                    text: "Cancel"
                    implicitHeight: 30
                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                    onClicked: savePresetDialog.close()
                    background: Rectangle { radius: 6; color: Theme.bgElevated }
                    contentItem: Text { text: parent.text; color: Theme.textSecondary; font.pixelSize: 11; leftPadding: 12; rightPadding: 12; verticalAlignment: Text.AlignVCenter }
                }
                Button {
                    text: "Save Preset"
                    implicitHeight: 30
                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                    onClicked: {
                        if (studio.saveUserPreset(presetNameField.text, presetSubField.text, savePresetDialog.pickedColor)) {
                            presetNameField.text = ""
                            presetSubField.text = ""
                            savePresetDialog.close()
                        }
                    }
                    background: Rectangle { radius: 6; color: Theme.accentDevelop }
                    contentItem: Text { text: parent.text; color: "#0B0D12"; font.bold: true; font.pixelSize: 11; leftPadding: 12; rightPadding: 12; verticalAlignment: Text.AlignVCenter }
                }
            }
        }
    }

    // Tablet & Mobile Presets Drawer Dialog
    Dialog {
        id: mobilePresetsDialog
        title: "Workflow Presets"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(360, win.width - 28)
        height: Math.min(480, win.height - 60)

        background: Rectangle {
            radius: 10
            color: Theme.bgPanel
            border.color: Theme.borderBright
            border.width: 1
        }

        ColumnLayout {
            anchors.fill: parent
            spacing: 8

            Button {
                Layout.fillWidth: true
                implicitHeight: 34
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                text: "+ Save Current Settings as Preset"
                onClicked: {
                    mobilePresetsDialog.close()
                    savePresetDialog.open()
                }
                background: Rectangle { radius: 6; color: Theme.accentDevelop }
                contentItem: Text { text: parent.text; color: "#0B0D12"; font.bold: true; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            }

            StudioScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                itemSpacing: 6

                Repeater {
                    model: studio.userPresets
                    delegate: Rectangle {
                        required property var modelData
                        Layout.fillWidth: true
                        height: 44; radius: 6
                        color: Theme.bgCard; border.color: Theme.borderSubtle
                        RowLayout {
                            anchors.fill: parent; anchors.margins: 8; spacing: 8
                            Rectangle { Layout.preferredWidth: 4; Layout.fillHeight: true; radius: 2; color: modelData.accentColor }
                            ColumnLayout {
                                Layout.fillWidth: true; spacing: 1
                                Text { text: modelData.name; color: Theme.textPrimary; font.pixelSize: 12; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true }
                                Text { text: modelData.subtitle; color: Theme.textMuted; font.pixelSize: 10; elide: Text.ElideRight; Layout.fillWidth: true }
                                MouseArea {
                                    anchors.fill: parent
                                    onClicked: { studio.applyUserPreset(modelData.id); mobilePresetsDialog.close() }
                                }
                            }
                            Rectangle {
                                Layout.preferredWidth: 26; Layout.preferredHeight: 26
                                implicitWidth: 26; implicitHeight: 26
                                radius: 5
                                color: mobDelMa.containsMouse ? "#5B1E28" : "#2D1C22"
                                border.color: mobDelMa.containsMouse ? "#EF4444" : "#552832"
                                Text { anchors.centerIn: parent; text: "×"; color: "#FCA5A5"; font.pixelSize: 14; font.bold: true }
                                MouseArea {
                                    id: mobDelMa
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: studio.deleteUserPreset(modelData.id)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // Shared Studio Inspector Stack (reused smoothly across Desktop, Tablet & Mobile!)
    Component {
        id: inspectorStackComp
        StackLayout {
            currentIndex: Math.max(0, studio.activePersona - 1)
            RawLabStudio     { compactTouch: !win.isDesktop }
            DevelopStudio    { compactTouch: !win.isDesktop }
            AnalogStudio     { compactTouch: !win.isDesktop }
            GeometryStudio   { compactTouch: !win.isDesktop }
            FxStudio         { compactTouch: !win.isDesktop }
            ArtsyIntelStudio {
                compactTouch: !win.isDesktop
                onWebWorkspaceRequestedChanged: win.artsyWebActive = webWorkspaceRequested
            }
            ExportStudio     { compactTouch: !win.isDesktop }
        }
    }
}
