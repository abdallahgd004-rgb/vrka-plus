pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import ".."
import "../components"

Item {
    id: quick
    property alias urlText: urlInput.text

    Connections {
        target: Controller
        function onSubmissionAccepted(taskId, url) { urlInput.text = "" }
        function onPrefillRequested(url) { urlInput.text = url; urlInput.forceActiveFocus() }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 16

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 88
            radius: 18
            color: Theme.isLight ? "#d9efff" : Theme.card
            clip: true
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 20
                spacing: 14
                Image {
                    source: Qt.resolvedUrl("../../../assets/branding/vrka-plus-256.png")
                    Layout.preferredWidth: 48
                    Layout.preferredHeight: 48
                    fillMode: Image.PreserveAspectFit
                    mipmap: true
                }
                Label {
                    text: "VRKA <font color='" + Theme.accent + "'>Plus</font>"
                    textFormat: Text.RichText
                    font.pixelSize: 25
                    font.bold: true
                    color: Theme.text
                }
                Item { Layout.fillWidth: true }
                ColumnLayout {
                    spacing: 2
                    Label { text: "Video Downloader"; font.pixelSize: 17; font.bold: true; color: Theme.text }
                    Label { text: "Save videos from the web in high quality."; color: Theme.textMuted; font.pixelSize: 12 }
                }
                Item { Layout.preferredWidth: 20 }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: controls.implicitHeight + 36
            radius: 18
            color: Theme.card
            border.width: 1
            border.color: Theme.border
            ColumnLayout {
                id: controls
                anchors.fill: parent
                anchors.margins: 18
                spacing: 14
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    VTextField {
                        id: urlInput
                        objectName: "quickMediaUrlInput"
                        Layout.fillWidth: true
                        placeholderText: "Paste a video link here"
                        onAccepted: downloadView.submitQuick(text, format.currentIndex, quality.currentIndex)
                    }
                    VSecondaryButton {
                        text: "Paste"
                        Layout.preferredWidth: 96
                        onClicked: { var value = Controller.getClipboardText(); if (value) urlInput.text = value.trim() }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 14
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 5
                        Label { text: "Format"; font.bold: true; color: Theme.text }
                        VComboBox { id: format; Layout.fillWidth: true; model: ["MP4 (Video)", "Audio only", "Video only (no sound)"] }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 5
                        Label { text: format.currentIndex === 1 ? "Audio format" : "Quality"; font.bold: true; color: Theme.text }
                        VComboBox {
                            id: quality
                            Layout.fillWidth: true
                            model: format.currentIndex === 1 ? ["best", "mp3", "m4a", "flac", "opus", "wav", "aac"] : ["Best Available", "8K (4320p)", "4K (2160p)", "1440p (2K)", "1080p (Full HD)", "720p (HD)", "480p (SD)", "360p"]
                        }
                    }
                    VPrimaryButton {
                        text: "Download"
                        iconName: "download"
                        Layout.preferredWidth: 165
                        Layout.alignment: Qt.AlignBottom
                        onClicked: downloadView.submitQuick(urlInput.text, format.currentIndex, quality.currentIndex)
                    }
                }
                Label {
                    visible: downloadView.errorText !== "" || downloadView.infoText !== ""
                    text: downloadView.errorText || downloadView.infoText
                    color: downloadView.errorText ? Theme.error : Theme.textMuted
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Label { text: "Downloads (" + Bridge.taskCount + ")"; color: Theme.text; font.pixelSize: 19; font.bold: true; Layout.fillWidth: true }
            Label { text: Bridge.activeCount + " active"; color: Theme.accent; font.bold: true }
        }
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Label {
                anchors.centerIn: parent
                visible: Bridge.taskCount === 0
                text: "Your downloads will appear here"
                color: Theme.textMuted
            }
            ListView {
                id: quickList
                anchors.fill: parent
                clip: true
                spacing: 8
                model: Bridge.tasksModel
                delegate: TaskDelegate { width: quickList.width }
            }
        }
    }
}
