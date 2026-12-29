import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import KuvaHaus
import KuvaHaus.Native

ColumnLayout {
    id: root
    property bool compactTouch: false
    property int aiTab: 0 // 0=Edit, 1=Connect/Local, 2=Web Drop-In, 3=Usage
    property bool webWorkspaceRequested: aiTab === 2
    spacing: 8

    FileDialog {
        id: importAiFileDialog
        title: "Import AI-Edited Image Into Live Canvas"
        nameFilters: ["Images (*.png *.jpg *.jpeg *.webp *.tif *.tiff)", "All Files (*)"]
        onAccepted: ai.importEditedFromFile(selectedFile)
    }

    // 4-Tab ArtsyIntel Workspace Bar
    GridLayout {
        Layout.fillWidth: true
        columns: 4
        columnSpacing: 4

        Repeater {
            model: ["Edit", "Connect", "Web Drop", "Usage"]
            delegate: Button {
                required property int index
                required property string modelData
                text: modelData
                Layout.fillWidth: true
                implicitHeight: 28
                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                onClicked: {
                    root.aiTab = index
                    if (index === 1 && ai.detectedLocalServers.length === 0 && !ai.isDetectingLocal) {
                        ai.detectLocalServers()
                    } else if (index === 2) {
                        ai.stageCurrentPhotoForDrop(false)
                    }
                }
                background: Rectangle {
                    radius: 6
                    color: root.aiTab === index ? Theme.accentArtsyIntel : Theme.bgCard
                    border.color: root.aiTab === index ? Theme.accentArtsyIntel : Theme.borderSubtle
                }
                contentItem: Text {
                    text: parent.text
                    color: root.aiTab === index ? "#0B0D12" : Theme.textSecondary
                    font.pixelSize: 10
                    font.bold: root.aiTab === index
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
        }
    }

    StudioScrollView {
        Layout.fillWidth: true
        Layout.fillHeight: true

            // ==================================================================
            // TAB 0: AI EDITING & PROMPT WORKBENCH
            // ==================================================================
            ColumnLayout {
                visible: root.aiTab === 0
                Layout.fillWidth: true
                spacing: 8

                SectionCard {
                    title: "Model & Editing Mode"
                    accentColor: Theme.accentArtsyIntel

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Text { text: "Provider"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 62 }
                        ProComboBox {
                            id: providerCombo
                            Layout.fillWidth: true
                            compactTouch: root.compactTouch
                            minPopupWidth: 220
                            textRole: "name"
                            model: ai.providers
                            currentIndex: {
                                var list = ai.providers
                                for (var i = 0; i < list.length; ++i) {
                                    if (list[i].id === ai.activeProviderId) return i
                                }
                                return 0
                            }
                            onActivated: function(i) {
                                if (i >= 0 && i < ai.providers.length) ai.activeProviderId = ai.providers[i].id
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Text { text: "Model"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 62 }
                        ProComboBox {
                            Layout.fillWidth: true
                            compactTouch: root.compactTouch
                            minPopupWidth: 230
                            editable: true
                            model: ai.availableModels
                            editText: ai.modelId
                            currentIndex: Math.max(0, ai.availableModels.indexOf(ai.modelId))
                            onActivated: function(i) {
                                if (i >= 0 && i < ai.availableModels.length) ai.modelId = ai.availableModels[i]
                            }
                            onAccepted: ai.modelId = editText
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Button {
                            text: "Smart Sliders"
                            Layout.fillWidth: true; implicitHeight: 28
                            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                            onClicked: ai.editMode = 0
                            background: Rectangle {
                                radius: 6
                                color: ai.editMode === 0 ? Qt.rgba(0.18, 0.83, 0.75, 0.25) : Theme.bgBase
                                border.color: ai.editMode === 0 ? Theme.accentArtsyIntel : Theme.borderSubtle
                            }
                            contentItem: Text { text: parent.text; color: ai.editMode === 0 ? Theme.accentArtsyIntel : Theme.textSecondary; font.pixelSize: 10; font.bold: ai.editMode === 0; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                        }
                        Button {
                            text: "Direct Pixel Edit"
                            Layout.fillWidth: true; implicitHeight: 28
                            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                            onClicked: ai.editMode = 1
                            background: Rectangle {
                                radius: 6
                                color: ai.editMode === 1 ? Qt.rgba(0.18, 0.83, 0.75, 0.25) : Theme.bgBase
                                border.color: ai.editMode === 1 ? Theme.accentArtsyIntel : Theme.borderSubtle
                            }
                            contentItem: Text { text: parent.text; color: ai.editMode === 1 ? Theme.accentArtsyIntel : Theme.textSecondary; font.pixelSize: 10; font.bold: ai.editMode === 1; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Text { text: "Send Size"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 62 }
                        ProComboBox {
                            Layout.fillWidth: true
                            compactTouch: root.compactTouch
                            minPopupWidth: 195
                            model: ["512 px (Low $)", "1024 px (Balanced)", "1536 px (High)", "2048 px (Max)"]
                            currentIndex: ai.uploadMaxDim <= 512 ? 0 : ai.uploadMaxDim <= 1024 ? 1 : ai.uploadMaxDim <= 1536 ? 2 : 3
                            onActivated: function(i) {
                                var dims = [512, 1024, 1536, 2048]
                                ai.uploadMaxDim = dims[i]
                            }
                        }
                    }

                    // Live Pre-Flight Cost & Token Estimator Pill
                    Rectangle {
                        Layout.fillWidth: true
                        height: 30
                        radius: 6
                        color: "#111A22"
                        border.color: ai.estimatedRequestCostUsd === 0 ? Theme.accentGeometry : Theme.borderBright
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 8; anchors.rightMargin: 8
                            Text {
                                text: ai.estimatedCostSummary
                                color: ai.estimatedRequestCostUsd === 0 ? Theme.accentGeometry : Theme.accentArtsyIntel
                                font.pixelSize: 10
                                fontSizeMode: Text.HorizontalFit
                                minimumPixelSize: 8
                                font.family: "monospace"
                                font.bold: true
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                    }
                }

                SectionCard {
                    title: "Creative Edit Instruction"
                    accentColor: Theme.accentArtsyIntel

                    // Quick 1-Click Workflow Prompt Chips
                    GridLayout {
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 4
                        rowSpacing: 4
                        Repeater {
                            model: [
                                { label: "Auto Enhance",   p: "Balance exposure, recover highlights, gently lift shadows, and add natural vibrance while keeping skin tones accurate." },
                                { label: "Golden Portrait",p: "Warm golden-hour portrait look with flattering skin tones, gentle contrast, soft vignette, and crisp eyes." },
                                { label: "Cinema Film",    p: "Apply a moody cinema 800T film grade with cool shadows, warm highlights, subtle organic silver grain, and natural microcontrast." },
                                { label: "Editorial B&W",  p: "Convert to dramatic high-contrast monochrome in MonoLab with rich structure, deep blacks, luminous whites, and subtle burned edges." }
                            ]
                            delegate: Button {
                                required property var modelData
                                text: modelData.label
                                Layout.fillWidth: true; implicitHeight: 26
                                topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                                onClicked: ai.promptText = modelData.p
                                background: Rectangle { radius: 5; color: Theme.bgBase; border.color: Theme.borderSubtle }
                                contentItem: Text { text: parent.text; color: Theme.textSecondary; font.pixelSize: 10; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                            }
                        }
                    }

                    TextArea {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 84
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0
                        topPadding: 7; bottomPadding: 7; leftPadding: 8; rightPadding: 8
                        wrapMode: TextArea.Wrap
                        text: ai.promptText
                        placeholderText: text.length === 0 ? "Describe the look or edit you want ArtsyIntel to perform..." : ""
                        color: Theme.textPrimary
                        font.pixelSize: 11
                        onTextChanged: if (ai.promptText !== text) ai.promptText = text
                        background: Rectangle { radius: 6; color: Theme.bgBase; border.color: Theme.borderSubtle }
                    }

                    ProCheckBox {
                        Layout.fillWidth: true
                        compactTouch: root.compactTouch
                        text: "Auto-Apply AI Edits (Undo with Ctrl+Z)"
                        checked: ai.autoApplyEdits
                        onToggled: ai.autoApplyEdits = checked
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Button {
                            Layout.fillWidth: true
                            implicitHeight: 36
                            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                            text: ai.isBusy ? "Processing…" : (ai.editMode === 1 ? "Run Direct Pixel Edit" : "Run ArtsyIntel Edit")
                            enabled: !ai.isBusy
                            onClicked: ai.runAiEdit()
                            background: Rectangle { radius: 7; color: Theme.accentArtsyIntel; opacity: parent.enabled ? 1.0 : 0.6 }
                            contentItem: Text { text: parent.text; color: "#0B0D12"; font.pixelSize: 12; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                        }
                        Button {
                            visible: ai.isBusy
                            text: "Stop"
                            implicitHeight: 36
                            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                            onClicked: ai.cancelActiveRequest()
                            background: Rectangle { radius: 7; color: "#3A1F26" }
                            contentItem: Text { text: parent.text; color: "#FCA5A5"; font.pixelSize: 11; leftPadding: 10; rightPadding: 10; verticalAlignment: Text.AlignVCenter }
                        }
                    }

                    // Revert AI Pixel Edit button when active
                    Button {
                        visible: studio.hasAiEditedBase
                        Layout.fillWidth: true
                        implicitHeight: 30
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                        text: "↶ Revert Canvas to Original Untouched Photo"
                        onClicked: studio.revertAiEditedImage()
                        background: Rectangle { radius: 6; color: "#3A1F26" }
                        contentItem: Text { text: parent.text; color: "#FCA5A5"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    }
                }

                // AI Output / Reasoning & Pending Recipe Preview Card
                SectionCard {
                    visible: ai.lastErrorText !== "" || ai.lastResponseText !== "" || ai.hasPendingPatch || ai.hasPendingEditedImage
                    title: ai.lastErrorText !== "" ? "AI Connection Note" : "ArtsyIntel Response"
                    accentColor: ai.lastErrorText !== "" ? "#EF4444" : Theme.accentArtsyIntel

                    Text {
                        visible: ai.lastErrorText !== ""
                        text: ai.lastErrorText
                        color: "#FCA5A5"
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    Text {
                        visible: ai.lastResponseText !== ""
                        text: ai.lastResponseText
                        color: Theme.textPrimary
                        font.pixelSize: 11
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    Repeater {
                        model: ai.pendingPatchPreview
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            Text { text: modelData.key; color: Theme.textMuted; font.pixelSize: 10; font.family: "monospace"; Layout.fillWidth: true }
                            Text { text: modelData.value; color: Theme.accentArtsyIntel; font.pixelSize: 10; font.family: "monospace"; font.bold: true }
                        }
                    }

                    Button {
                        visible: ai.hasPendingPatch && !ai.autoApplyEdits
                        Layout.fillWidth: true; implicitHeight: 30
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                        text: "Apply AI Slider Recipe"
                        onClicked: ai.applyPendingPatch()
                        background: Rectangle { radius: 6; color: Theme.accentArtsyIntel }
                        contentItem: Text { text: parent.text; color: "#0B0D12"; font.bold: true; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    }

                    Button {
                        visible: ai.hasPendingEditedImage && !ai.autoApplyEdits
                        Layout.fillWidth: true; implicitHeight: 30
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                        text: "Apply AI Edited Image to Canvas"
                        onClicked: ai.applyPendingEditedImage()
                        background: Rectangle { radius: 6; color: Theme.accentArtsyIntel }
                        contentItem: Text { text: parent.text; color: "#0B0D12"; font.bold: true; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    }
                }
            }

            // ==================================================================
            // TAB 1: PROVIDER CONNECTIONS & LOCAL LLM AUTO-DETECTION
            // ==================================================================
            ColumnLayout {
                visible: root.aiTab === 1
                Layout.fillWidth: true
                spacing: 8

                SectionCard {
                    title: "Provider Connection Settings"
                    accentColor: Theme.accentArtsyIntel

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Text { text: "Auth Type"; color: Theme.textSecondary; font.pixelSize: 11; Layout.preferredWidth: 66 }
                        ProComboBox {
                            Layout.fillWidth: true
                            compactTouch: root.compactTouch
                            minPopupWidth: 195
                            model: ["API Key", "OAuth / Bearer Token", "Local HTTP (No Auth)"]
                            currentIndex: ai.connectionMode === "oauth_bearer" ? 1 : ai.connectionMode === "local_http" ? 2 : 0
                            onActivated: function(i) {
                                ai.connectionMode = (i === 1) ? "oauth_bearer" : (i === 2) ? "local_http" : "api_key"
                            }
                        }
                    }

                    TextField {
                        Layout.fillWidth: true
                        echoMode: TextInput.Password
                        text: ai.apiKey
                        placeholderText: ai.apiKeyFromEnv ? "✓ Loaded automatically from environment variable" : "Paste API Key or Bearer Token..."
                        color: Theme.textPrimary
                        font.pixelSize: 11
                        onEditingFinished: ai.apiKey = text
                    }

                    TextField {
                        Layout.fillWidth: true
                        text: ai.baseUrl
                        placeholderText: "Base Endpoint URL (e.g. https://api.openai.com/v1)"
                        color: Theme.textPrimary
                        font.pixelSize: 11
                        onEditingFinished: ai.baseUrl = text
                    }

                    Button {
                        Layout.fillWidth: true; implicitHeight: 30
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                        text: "Test Active Connection"
                        onClicked: ai.testActiveConnection()
                        background: Rectangle { radius: 6; color: Theme.bgElevated; border.color: Theme.borderBright }
                        contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    }
                }

                SectionCard {
                    title: "Auto-Detected Local LLMs & Image Backends"
                    accentColor: Theme.accentGeometry

                    RowLayout {
                        Layout.fillWidth: true
                        Button {
                            Layout.fillWidth: true; implicitHeight: 30
                            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                            text: ai.isDetectingLocal ? "Scanning localhost…" : "⟳ Scan Local AI Servers"
                            enabled: !ai.isDetectingLocal
                            onClicked: ai.detectLocalServers()
                            background: Rectangle { radius: 6; color: Theme.accentGeometry; opacity: parent.enabled ? 1.0 : 0.6 }
                            contentItem: Text { text: parent.text; color: "#0B0D12"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                        }
                    }

                    Text {
                        visible: ai.detectedLocalServers.length === 0 && !ai.isDetectingLocal
                        text: "Checks Ollama (:11434), LM Studio (:1234), llama.cpp (:8080), vLLM (:8000), Magnitude (:11435), Jan (:1337), SD WebUI (:7860), and ComfyUI (:8188)."
                        color: Theme.textMuted; font.pixelSize: 10; wrapMode: Text.WordWrap; Layout.fillWidth: true
                    }

                    Repeater {
                        model: ai.detectedLocalServers
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: detCol.implicitHeight + 12
                            radius: 6
                            color: Theme.bgBase
                            border.color: Theme.accentGeometry

                            ColumnLayout {
                                id: detCol
                                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 6
                                spacing: 4
                                RowLayout {
                                    Layout.fillWidth: true
                                    Rectangle { Layout.preferredWidth: 8; Layout.preferredHeight: 8; radius: 4; color: Theme.accentGeometry }
                                    Text { text: modelData.label; color: Theme.textPrimary; font.pixelSize: 11; font.bold: true; Layout.fillWidth: true }
                                    Button {
                                        text: "Use"; implicitHeight: 24
                                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                                        onClicked: {
                                            ai.selectDetectedLocalServer(modelData.providerId, modelData.baseUrl, modelData.primaryModel)
                                            root.aiTab = (modelData.providerId === "comfyui") ? 2 : 0
                                        }
                                        background: Rectangle { radius: 4; color: Theme.accentGeometry }
                                        contentItem: Text { text: parent.text; color: "#0B0D12"; font.pixelSize: 10; font.bold: true; leftPadding: 8; rightPadding: 8; verticalAlignment: Text.AlignVCenter }
                                    }
                                }
                                Text { text: modelData.baseUrl + "  •  " + modelData.primaryModel; color: Theme.textMuted; font.pixelSize: 9; elide: Text.ElideRight; Layout.fillWidth: true }
                            }
                        }
                    }
                }

                SectionCard {
                    title: "Add Custom Local / LAN LLM"
                    accentColor: Theme.accentArtsyIntel
                    expanded: false

                    TextField { id: custName; Layout.fillWidth: true; placeholderText: "Name (e.g. Home Server Qwen-VL)"; font.pixelSize: 11; color: Theme.textPrimary }
                    TextField { id: custUrl;  Layout.fillWidth: true; placeholderText: "URL (e.g. http://192.168.1.50:11434)"; font.pixelSize: 11; color: Theme.textPrimary }
                    ProComboBox { id: custProto; Layout.fillWidth: true; compactTouch: root.compactTouch; model: ["openai", "ollama", "sdwebui"] }
                    TextField { id: custModel; Layout.fillWidth: true; placeholderText: "Model ID (e.g. qwen2.5vl:7b)"; font.pixelSize: 11; color: Theme.textPrimary }
                    TextField { id: custKey; Layout.fillWidth: true; placeholderText: "Optional API Token"; echoMode: TextInput.Password; font.pixelSize: 11; color: Theme.textPrimary }
                    Button {
                        Layout.fillWidth: true; implicitHeight: 30; text: "+ Add Custom Local Endpoint"
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                        onClicked: {
                            if (ai.addCustomLocalEndpoint(custName.text, custUrl.text, custProto.currentText, custModel.text, custKey.text)) {
                                custName.text = ""; custUrl.text = ""; custModel.text = ""; custKey.text = ""
                            }
                        }
                        background: Rectangle { radius: 6; color: Theme.accentArtsyIntel }
                        contentItem: Text { text: parent.text; color: "#0B0D12"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    }

                    Repeater {
                        model: ai.customLocalEndpoints
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 6
                            Text { text: modelData.name + " (" + modelData.model + ")"; color: Theme.textSecondary; font.pixelSize: 10; elide: Text.ElideRight; Layout.fillWidth: true }
                            Rectangle {
                                Layout.preferredWidth: 24
                                Layout.preferredHeight: 24
                                implicitWidth: 24
                                implicitHeight: 24
                                radius: 5
                                color: epDelMa.containsMouse ? "#5B1E28" : "#2D1C22"
                                border.color: epDelMa.containsMouse ? "#EF4444" : "#552832"
                                Text { anchors.centerIn: parent; text: "×"; color: "#FCA5A5"; font.pixelSize: 14; font.bold: true }
                                MouseArea {
                                    id: epDelMa
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: ai.removeCustomLocalEndpoint(modelData.id)
                                }
                            }
                        }
                    }
                }
            }

            // ==================================================================
            // TAB 2: WEB DROP-IN BRIDGE CONTROLS
            // ==================================================================
            ColumnLayout {
                visible: root.aiTab === 2
                Layout.fillWidth: true
                spacing: 8

                SectionCard {
                    title: "Drag-and-Drop Photo Into Web AI"
                    accentColor: Theme.accentArtsyIntel

                    Text {
                        text: hasWebEngine
                              ? "Select any AI web provider on the left, then drag the live thumbnail below into the web chat box or press Copy + Ctrl+V."
                              : "Stage & copy your photo below, open your preferred AI web portal, then pull the edited result right back into KuvaHaus."
                        color: Theme.textMuted; font.pixelSize: 10; wrapMode: Text.WordWrap; Layout.fillWidth: true
                    }

                    // Native OS Draggable Photo Tile (carries both file:// PNG & QImage!)
                    Rectangle {
                        Layout.fillWidth: true
                        height: 116
                        radius: 8
                        color: Theme.bgBase
                        border.color: Theme.accentArtsyIntel
                        border.width: 1
                        clip: true

                        Image {
                            anchors.fill: parent
                            anchors.margins: 4
                            source: "image://kuvahaus/processed?v=" + studio.imageRevision
                            fillMode: Image.PreserveAspectFit
                        }

                        Rectangle {
                            anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                            height: 24; color: "#CC0B0D12"
                            Text {
                                anchors.centerIn: parent
                                text: "⠿  Drag Photo Into Web AI Drop Zone"
                                color: Theme.accentArtsyIntel
                                font.pixelSize: 10; font.bold: true
                            }
                        }

                        PhotoDragTile {
                            anchors.fill: parent
                            stagedFilePath: ai.stagedPhotoPath
                            onDragRequested: ai.stageCurrentPhotoForDrop(false)
                        }
                    }

                    Button {
                        Layout.fillWidth: true; implicitHeight: 34
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                        text: "📋 Stage & Copy Photo (Ctrl+V in Web AI)"
                        onClicked: ai.stageCurrentPhotoForDrop(true)
                        background: Rectangle { radius: 6; color: Theme.accentArtsyIntel }
                        contentItem: Text { text: parent.text; color: "#0B0D12"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    }

                    // Fallback Web Portal Launcher when QtWebEngine is unavailable (Android/iOS/minimal)
                    ColumnLayout {
                        visible: !hasWebEngine
                        Layout.fillWidth: true
                        spacing: 4
                        ProComboBox {
                            id: fallbackPortalCombo
                            Layout.fillWidth: true
                            compactTouch: root.compactTouch
                            minPopupWidth: 210
                            textRole: "name"
                            model: ai.webProviders
                        }
                        Button {
                            Layout.fillWidth: true; implicitHeight: 32
                            topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                            text: "↗ Open Selected AI Portal in Browser"
                            onClicked: {
                                ai.stageCurrentPhotoForDrop(true)
                                var p = ai.webProviders[fallbackPortalCombo.currentIndex]
                                if (p) ai.openInExternalBrowser(p.url)
                            }
                            background: Rectangle { radius: 6; color: Theme.bgElevated; border.color: Theme.borderBright }
                            contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                        }
                    }
                }

                SectionCard {
                    title: "Bring AI Edit Back Into Workflow"
                    accentColor: Theme.accentArtsyIntel

                    Button {
                        Layout.fillWidth: true; implicitHeight: 34
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                        text: "⬇ Pull Edited Photo From Clipboard"
                        onClicked: ai.importEditedFromClipboard()
                        background: Rectangle { radius: 6; color: Theme.bgElevated; border.color: Theme.accentArtsyIntel }
                        contentItem: Text { text: parent.text; color: Theme.textPrimary; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    }

                    Button {
                        visible: ai.lastDownloadedFile !== ""
                        Layout.fillWidth: true; implicitHeight: 32
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                        text: "★ Import Latest Web Download"
                        onClicked: ai.importEditedFromFile(ai.lastDownloadedFile)
                        background: Rectangle { radius: 6; color: Theme.accentGeometry }
                        contentItem: Text { text: parent.text; color: "#0B0D12"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    }

                    Button {
                        Layout.fillWidth: true; implicitHeight: 30
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                        text: "Import Edited Image File…"
                        onClicked: importAiFileDialog.open()
                        background: Rectangle { radius: 6; color: Theme.bgBase; border.color: Theme.borderSubtle }
                        contentItem: Text { text: parent.text; color: Theme.textSecondary; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    }

                    Button {
                        visible: studio.hasAiEditedBase
                        Layout.fillWidth: true; implicitHeight: 30
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                        text: "↶ Revert to Original Untouched Photo"
                        onClicked: studio.revertAiEditedImage()
                        background: Rectangle { radius: 6; color: "#3A1F26" }
                        contentItem: Text { text: parent.text; color: "#FCA5A5"; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    }
                }
            }

            // ==================================================================
            // TAB 3: ESTIMATED USAGE & COST TRACKER
            // ==================================================================
            ColumnLayout {
                visible: root.aiTab === 3
                Layout.fillWidth: true
                spacing: 8

                SectionCard {
                    title: "Estimated Cumulative Usage"
                    accentColor: Theme.accentArtsyIntel

                    GridLayout {
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 6
                        rowSpacing: 6

                        Rectangle {
                            Layout.fillWidth: true; height: 48; radius: 6; color: Theme.bgBase; border.color: Theme.borderSubtle
                            ColumnLayout {
                                anchors.centerIn: parent; spacing: 1
                                Text { text: "$" + ai.totalEstimatedSpendUsd.toFixed(4); color: Theme.accentArtsyIntel; font.pixelSize: 14; font.bold: true; font.family: "monospace"; Layout.alignment: Qt.AlignHCenter }
                                Text { text: "Est. Total Spend"; color: Theme.textMuted; font.pixelSize: 9; Layout.alignment: Qt.AlignHCenter }
                            }
                        }
                        Rectangle {
                            Layout.fillWidth: true; height: 48; radius: 6; color: Theme.bgBase; border.color: Theme.borderSubtle
                            ColumnLayout {
                                anchors.centerIn: parent; spacing: 1
                                Text { text: String(ai.totalRequests); color: Theme.textPrimary; font.pixelSize: 14; font.bold: true; font.family: "monospace"; Layout.alignment: Qt.AlignHCenter }
                                Text { text: "AI Requests"; color: Theme.textMuted; font.pixelSize: 9; Layout.alignment: Qt.AlignHCenter }
                            }
                        }
                        Rectangle {
                            Layout.fillWidth: true; height: 48; radius: 6; color: Theme.bgBase; border.color: Theme.borderSubtle
                            ColumnLayout {
                                anchors.centerIn: parent; spacing: 1
                                Text { text: String(ai.totalInputTokens + ai.totalOutputTokens); color: Theme.textPrimary; font.pixelSize: 13; font.bold: true; font.family: "monospace"; Layout.alignment: Qt.AlignHCenter }
                                Text { text: "Total Tokens"; color: Theme.textMuted; font.pixelSize: 9; Layout.alignment: Qt.AlignHCenter }
                            }
                        }
                        Rectangle {
                            Layout.fillWidth: true; height: 48; radius: 6; color: Theme.bgBase; border.color: Theme.borderSubtle
                            ColumnLayout {
                                anchors.centerIn: parent; spacing: 1
                                Text { text: String(ai.totalEditedImages); color: Theme.textPrimary; font.pixelSize: 14; font.bold: true; font.family: "monospace"; Layout.alignment: Qt.AlignHCenter }
                                Text { text: "Pixel Edits"; color: Theme.textMuted; font.pixelSize: 9; Layout.alignment: Qt.AlignHCenter }
                            }
                        }
                    }

                    Text {
                        visible: ai.providerUsageBreakdown.length > 0
                        text: "BY PROVIDER"
                        color: Theme.textMuted; font.pixelSize: 9; font.bold: true; font.letterSpacing: 1.0
                    }

                    Repeater {
                        model: ai.providerUsageBreakdown
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            Text { text: modelData.providerId + " (" + modelData.requests + ")"; color: Theme.textSecondary; font.pixelSize: 10; Layout.fillWidth: true }
                            Text {
                                text: modelData.estimatedUsd === 0 ? "$0.00 (Local)" : ("$" + Number(modelData.estimatedUsd).toFixed(4))
                                color: modelData.estimatedUsd === 0 ? Theme.accentGeometry : Theme.accentArtsyIntel
                                font.pixelSize: 10; font.family: "monospace"; font.bold: true
                            }
                        }
                    }

                    Text {
                        text: "Estimates use published per-token & image-edit pricing plus actual token counts returned by providers. Local LLMs always log $0.00."
                        color: Theme.textMuted; font.pixelSize: 9; wrapMode: Text.WordWrap; Layout.fillWidth: true
                    }

                    Button {
                        Layout.fillWidth: true; implicitHeight: 28; text: "Reset Usage Counters"
                        topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                        onClicked: ai.resetUsageStats()
                        background: Rectangle { radius: 6; color: Theme.bgElevated }
                        contentItem: Text { text: parent.text; color: Theme.textSecondary; font.pixelSize: 10; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    }
                }
            }

            // Live ArtsyIntel Status Footer
            Text {
                text: ai.aiStatusText
                color: Theme.textMuted
                font.pixelSize: 9
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
    }
}
