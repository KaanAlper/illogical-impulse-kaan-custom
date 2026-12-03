pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Services.SystemTray
import Quickshell.Widgets
import Qt5Compat.GraphicalEffects
import qs.services
import qs.modules.common
import qs.modules.common.widgets
import qs.modules.common.functions

MouseArea {
    id: root
    required property SystemTrayItem item
    property bool targetMenuOpen: false
    property bool fromOverflow: false
    property int itemIndex: -1
    property bool isBeingDragged: false
    property bool anyDragging: false

    property bool _pressedLeft: false
    property real _pressX: 0
    property real _pressY: 0
    property bool _dragActive: false
    readonly property real dragThreshold: 6

    signal menuOpened(qsWindow: var)
    signal menuClosed()
    signal dragStarted(var trayItem, bool fromOverflow, int itemIndex, real localX, real localY, var sourceItem)
    signal dragMoved(real localX, real localY, var sourceItem)
    signal dragEnded(real localX, real localY, var sourceItem)

    hoverEnabled: true
    acceptedButtons: Qt.LeftButton | Qt.RightButton
    cursorShape: _dragActive ? Qt.ClosedHandCursor : Qt.PointingHandCursor
    implicitWidth: 20
    implicitHeight: 20

    onPressed: (event) => {
        switch (event.button) {
        case Qt.LeftButton:
            _pressedLeft = true;
            _pressX = event.x;
            _pressY = event.y;
            _dragActive = false;
            break;
        case Qt.RightButton:
            if (item.hasMenu)
                if (menu.active && menu.item && typeof menu.item.close === "function")
                    menu.item.close();
                else
                    menu.open();
            break;
        }
        event.accepted = true;
    }

    onPositionChanged: (event) => {
        if (!_pressedLeft) return;
        if (!_dragActive) {
            const dx = event.x - _pressX;
            const dy = event.y - _pressY;
            if (Math.hypot(dx, dy) >= dragThreshold) {
                _dragActive = true;
                root.dragStarted(root.item, root.fromOverflow, root.itemIndex, event.x, event.y, root);
            }
        } else {
            root.dragMoved(event.x, event.y, root);
        }
    }

    onReleased: (event) => {
        if (event.button === Qt.LeftButton && _pressedLeft) {
            const wasDrag = _dragActive;
            _pressedLeft = false;
            _dragActive = false;
            if (wasDrag) {
                root.dragEnded(event.x, event.y, root);
            } else {
                item.activate();
            }
        }
        event.accepted = true;
    }

    onCanceled: {
        if (_dragActive) {
            _pressedLeft = false;
            _dragActive = false;
            root.dragEnded(-9999, -9999, root);
        } else {
            _pressedLeft = false;
        }
    }

    onEntered: {
        tooltip.text = TrayService.getTooltipForItem(root.item);
    }

    Loader {
        id: menu
        function open() {
            menu.active = true;
        }
        active: false
        sourceComponent: SysTrayMenu {
            Component.onCompleted: this.open();
            trayItemMenuHandle: root.item.menu
            trayItemId: root.item.id
            anchor {
                window: root.QsWindow.window
                item: root
                gravity: Config.options.bar.vertical
                    ? (Config.options.bar.bottom ? Edges.Left : Edges.Right)
                    : (Config.options.bar.bottom ? Edges.Top : Edges.Bottom)
                edges: Config.options.bar.vertical
                    ? (Config.options.bar.bottom ? Edges.Left : Edges.Right)
                    : (Config.options.bar.bottom ? Edges.Top : Edges.Bottom)
            }
            onMenuOpened: (window) => root.menuOpened(window);
            onMenuClosed: {
                root.menuClosed();
                menu.active = false;
            }
        }
    }

    IconImage {
        id: trayIcon
        visible: !Config.options.tray.monochromeIcons
        source: root.item.icon
        anchors.centerIn: parent
        width: parent.width
        height: parent.height
        opacity: root.isBeingDragged ? 0.3 : 1.0
        Behavior on opacity {
            NumberAnimation { duration: 100 }
        }
    }

    Loader {
        active: Config.options.tray.monochromeIcons
        anchors.fill: trayIcon
        opacity: root.isBeingDragged ? 0.3 : 1.0
        Behavior on opacity {
            NumberAnimation { duration: 100 }
        }
        sourceComponent: Item {
            Desaturate {
                id: desaturatedIcon
                visible: false // There's already color overlay
                anchors.fill: parent
                source: trayIcon
                desaturation: 0.8 // 1.0 means fully grayscale
            }
            ColorOverlay {
                anchors.fill: desaturatedIcon
                source: desaturatedIcon
                color: ColorUtils.transparentize(Appearance.colors.colOnLayer0, 0.9)
            }
        }
    }

    PopupToolTip {
        id: tooltip
        extraVisibleCondition: root.containsMouse && !root.anyDragging
        alternativeVisibleCondition: extraVisibleCondition
        anchorEdges: (!Config.options.bar.bottom && !Config.options.bar.vertical) ? Edges.Bottom : Edges.Top
    }

}
