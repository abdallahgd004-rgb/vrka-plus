pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window
import "."
import "components"
import "pages"

ApplicationWindow {
    id: shell

    property int currentPageIndex: 0

    function setDarkMode(dark) {
        Theme.mode = dark ? "dark" : "light"
    }

    readonly property bool macOS: Qt.platform.os === "osx"
    width: macOS ? Math.min(1240, Screen.desktopAvailableWidth - 40) : 1240
    height: macOS ? Math.min(820, Screen.desktopAvailableHeight - 70) : 820
    minimumWidth: macOS ? 900 : 1020
    minimumHeight: macOS ? 600 : 700
    visible: true
    title: "VRKA Plus"
    color: (shell.visibility === Window.Maximized || shell.width >= 1900) ? Theme.bg : "transparent"
    flags: Qt.Window | Qt.WindowMinMaxButtonsHint | (macOS ? Qt.WindowTitleHint | Qt.WindowCloseButtonHint : Qt.FramelessWindowHint)

    Popup {
        id: finishedPopup
        parent: Overlay.overlay
        x: parent.width - width - 24
        y: parent.height - height - 24
        width: 330
        padding: 14
        property string outputPath: ""
        background: Rectangle { color: Theme.card; radius: 10; border.color: Theme.borderStrong }
        contentItem: RowLayout {
            Label { text: "Queue finished"; color: Theme.text; Layout.fillWidth: true }
            VSecondaryButton { text: "Open folder"; onClicked: { QueueController.openFolder(finishedPopup.outputPath); finishedPopup.close(); } }
            VSecondaryButton { text: "×"; onClicked: finishedPopup.close() }
        }
    }
    Connections {
        target: QueueController
        function onDownloadsFinished(path) { finishedPopup.outputPath = path; finishedPopup.open(); }
    }

    // Outer Container for Application Shell
    Rectangle {
        id: appRoot
        anchors.fill: parent
        radius: (shell.visibility === Window.Maximized || shell.width >= 1900) ? 0 : Theme.cardRadius
        clip: true
        color: Theme.bg
        border.width: (shell.visibility === Window.Maximized || shell.width >= 1900) ? 0 : Theme.hairline
        border.color: (shell.visibility === Window.Maximized || shell.width >= 1900) ? "transparent" : Theme.borderStrong

        // Top Integrated Custom Windows Title Bar
        VTitleBar {
            id: customTitleBar
            visible: !shell.macOS
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            targetWindow: shell
            z: 100
        }

        // Main App Shell Body (Sidebar + Content Canvas)
        Item {
            id: shellBody
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: shell.macOS ? parent.top : customTitleBar.bottom
            anchors.bottom: parent.bottom

            Rectangle {
                id: sidebar
                objectName: "sidebar"
                anchors.left: parent.left
                anchors.leftMargin: 12
                anchors.top: parent.top
                anchors.topMargin: 12
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 12
                width: 186
                radius: 18
                color: Theme.card
                border.color: Theme.border
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 8
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.bottomMargin: 14
                        Image {
                            source: Qt.resolvedUrl("../../assets/branding/vrka-plus-256.png")
                            Layout.preferredWidth: 36
                            Layout.preferredHeight: 36
                            fillMode: Image.PreserveAspectFit
                        }
                        Label {
                            text: "VRKA Plus"
                            color: Theme.text
                            font.bold: true
                            font.pixelSize: 18
                        }
                    }
                    Repeater {
                        model: ["Download", "Queue", "History", "Settings", "Advanced"]
                        delegate: VNavItem {
                            required property int index
                            required property string modelData
                            Layout.fillWidth: true
                            text: modelData
                            selected: shell.currentPageIndex === index
                            badgeCount: index === 1 ? Bridge.activeCount : 0
                            onClicked: shell.currentPageIndex = index
                        }
                    }
                    Item { Layout.fillHeight: true }
                    VSecondaryButton {
                        Layout.fillWidth: true
                        text: Theme.isLight ? "Dark mode" : "Light mode"
                        onClicked: Theme.mode = Theme.isLight ? "dark" : "light"
                    }
                }
            }

            // Main Content Canvas Area
            Item {
                id: mainCanvas
                anchors.left: sidebar.right
                anchors.leftMargin: 8
                anchors.right: parent.right
                anchors.rightMargin: 12
                anchors.top: parent.top
                anchors.topMargin: 8
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 12

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 8
                    StackLayout {
                        id: pageStack
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        currentIndex: shell.currentPageIndex
                        QuickDownloadPage { id: quickView }
                        QueuePage { id: queueView }
                        HistoryPage { id: historyView }
                        SettingsPage { id: settingsView }
                        DownloadPage { id: downloadView }
                    }
                }
            }
        }

        // Non-blocking Startup Combined Component Update Dialog
        CombinedUpdateDialog {
            id: startupDialog
            visible: typeof Operational !== "undefined" && Operational && Operational.startupDialogVisible
            updatesList: (typeof Operational !== "undefined" && Operational) ? Operational.startupUpdates : []
            onUpdateRequested: {
                if (typeof Operational !== "undefined" && Operational) {
                    Operational.acceptStartupDialog()
                }
            }
            onDismissRequested: {
                if (typeof Operational !== "undefined" && Operational) {
                    Operational.dismissStartupDialog()
                }
            }
        }
    }

    // Native Window Edge & Corner Resize Handles
    MouseArea {
        enabled: !shell.macOS
        visible: shell.visibility !== Window.Maximized
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: 6
        cursorShape: Qt.SizeHorCursor
        acceptedButtons: Qt.LeftButton
        onPressed: if (shell.visibility !== Window.Maximized) shell.startSystemResize(Qt.LeftEdge)
    }

    MouseArea {
        enabled: !shell.macOS
        visible: shell.visibility !== Window.Maximized
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: 6
        cursorShape: Qt.SizeHorCursor
        acceptedButtons: Qt.LeftButton
        onPressed: if (shell.visibility !== Window.Maximized) shell.startSystemResize(Qt.RightEdge)
    }

    MouseArea {
        enabled: !shell.macOS
        visible: shell.visibility !== Window.Maximized
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 6
        cursorShape: Qt.SizeVerCursor
        acceptedButtons: Qt.LeftButton
        onPressed: if (shell.visibility !== Window.Maximized) shell.startSystemResize(Qt.BottomEdge)
    }

    MouseArea {
        enabled: !shell.macOS
        visible: shell.visibility !== Window.Maximized
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        width: 10
        height: 10
        cursorShape: Qt.SizeFDiagCursor
        acceptedButtons: Qt.LeftButton
        onPressed: if (shell.visibility !== Window.Maximized) shell.startSystemResize(Qt.RightEdge | Qt.BottomEdge)
    }

    MouseArea {
        enabled: !shell.macOS
        visible: shell.visibility !== Window.Maximized
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        width: 10
        height: 10
        cursorShape: Qt.SizeBDiagCursor
        acceptedButtons: Qt.LeftButton
        onPressed: if (shell.visibility !== Window.Maximized) shell.startSystemResize(Qt.LeftEdge | Qt.BottomEdge)
    }
}
