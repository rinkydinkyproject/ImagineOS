import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtWebEngine
import KuvaHaus

Rectangle {
    id: webRoot
    color: Theme.bgPanel
    border.color: Theme.borderSubtle
    border.width: 1

    WebEngineProfile {
        id: persistentProfile
        storageName: "KuvaHausArtsyIntel"
        persistentStoragePath: ai.webProfilePath
        httpCacheType: WebEngineProfile.DiskHttpCache
        persistentCookiesPolicy: WebEngineProfile.ForcePersistentCookies
        onDownloadRequested: function(download) {
            download.accept()
            download.isFinishedChanged.connect(function() {
                if (download.isFinished && download.state === WebEngineDownloadRequest.DownloadCompleted) {
                    ai.notifyWebDownloadFinished(download.downloadDirectory + "/" + download.downloadFileName)
                }
            })
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // Web Provider Selector & Navigation Bar
        Rectangle {
            Layout.fillWidth: true
            height: 42
            color: Theme.bgCard
            border.color: Theme.borderSubtle

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 8
                anchors.rightMargin: 8
                spacing: 6

                Button {
                    text: "◂"; enabled: webView.canGoBack; implicitWidth: 28; implicitHeight: 28
                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                    onClicked: webView.goBack()
                    background: Rectangle { radius: 5; color: Theme.bgElevated; opacity: parent.enabled ? 1.0 : 0.4 }
                    contentItem: Text { text: parent.text; color: Theme.textPrimary; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                }
                Button {
                    text: "▸"; enabled: webView.canGoForward; implicitWidth: 28; implicitHeight: 28
                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                    onClicked: webView.goForward()
                    background: Rectangle { radius: 5; color: Theme.bgElevated; opacity: parent.enabled ? 1.0 : 0.4 }
                    contentItem: Text { text: parent.text; color: Theme.textPrimary; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                }
                Button {
                    text: webView.loading ? "×" : "↻"; implicitWidth: 28; implicitHeight: 28
                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                    onClicked: webView.loading ? webView.stop() : webView.reload()
                    background: Rectangle { radius: 5; color: Theme.bgElevated }
                    contentItem: Text { text: parent.text; color: Theme.textPrimary; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                }

                ProComboBox {
                    id: webPortalCombo
                    implicitWidth: 165
                    minPopupWidth: 200
                    alignPopupRight: false
                    textRole: "name"
                    model: ai.webProviders
                    onActivated: function(i) {
                        var item = ai.webProviders[i]
                        if (item) ai.activeWebUrl = item.url
                    }
                }

                TextField {
                    id: urlBar
                    Layout.fillWidth: true
                    implicitHeight: 30
                    text: webView.url.toString()
                    color: Theme.textPrimary
                    font.pixelSize: 11
                    onAccepted: {
                        var u = text.trim()
                        if (u.indexOf("://") < 0) u = "https://" + u
                        ai.activeWebUrl = u
                    }
                }

                Button {
                    text: "↗ Browser"
                    implicitHeight: 28
                    topInset: 0; bottomInset: 0; leftInset: 0; rightInset: 0; padding: 0
                    onClicked: ai.openInExternalBrowser(webView.url.toString())
                    background: Rectangle { radius: 5; color: Theme.bgElevated }
                    contentItem: Text { text: parent.text; color: Theme.accentArtsyIntel; font.pixelSize: 10; font.bold: true; leftPadding: 8; rightPadding: 8; verticalAlignment: Text.AlignVCenter }
                }
            }
        }

        // Loading Progress Hairline
        ProgressBar {
            visible: webView.loading
            Layout.fillWidth: true
            implicitHeight: 3
            from: 0; to: 100
            value: webView.loadProgress
        }

        // Embedded Chromium WebView
        WebEngineView {
            id: webView
            Layout.fillWidth: true
            Layout.fillHeight: true
            profile: persistentProfile
            url: ai.activeWebUrl
            backgroundColor: Theme.bgBase
        }
    }
}
