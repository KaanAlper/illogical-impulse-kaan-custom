import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Hyprland
import Quickshell.Wayland
import Quickshell.Widgets
import Quickshell.Services.SystemTray
import qs.services
import qs.modules.common
import qs.modules.common.widgets
import qs.modules.common.functions

Item {
    id: root
    implicitWidth: gridLayout.implicitWidth
    implicitHeight: gridLayout.implicitHeight
    property bool vertical: false
    property bool invertSide: false
    property bool trayOverflowOpen: false
    property bool showSeparator: true
    property bool showOverflowMenu: true
    property var activeMenu: null

    // Drag-and-drop state (supports reordering bar items & moving between overflow and bar)
    property bool isDragging: false
    property var draggedItem: null
    property string draggedItemId: ""
    property bool dragFromOverflow: false
    property int dragSourceIndex: -1
    property real dragScreenX: 0
    property real dragScreenY: 0
    property int dropInsertIndex: -1
    property real dropIndicatorPos: 0
    property bool dropOnOverflow: false

    property list<var> pinnedItems: TrayService.pinnedItems
    property list<var> unpinnedItems: TrayService.unpinnedItems
    onUnpinnedItemsChanged: {
        if (unpinnedItems.length == 0 && !root.isDragging) root.closeOverflowMenu();
    }

    function grabFocus() {
        focusGrab.active = true;
    }

    function setExtraWindowAndGrabFocus(window) {
        if (root.activeMenu && root.activeMenu !== window) {
            if (typeof root.activeMenu.close === "function")
                root.activeMenu.close();
            root.activeMenu = null;
        }
        root.activeMenu = window;
        root.grabFocus();
    }

    function releaseFocus() {
        focusGrab.active = false;
    }

    function closeOverflowMenu() {
        focusGrab.active = false;
    }

    onTrayOverflowOpenChanged: {
        if (root.trayOverflowOpen) {
            root.grabFocus();
        }
    }

    function _mapPointer(localX, localY, sourceItem, fromOverflow) {
        const barWin = root.QsWindow?.window;
        if (!sourceItem || !barWin) return null;

        if (!fromOverflow) {
            const barPt = sourceItem.mapToItem(root, localX, localY);
            const winPt = sourceItem.mapToItem(barWin.contentItem, localX, localY);
            let sx = winPt.x;
            let sy = winPt.y;
            if (!root.vertical && root.invertSide) {
                const sh = barWin.screen?.height ?? barWin.height;
                sy = sh - barWin.height + winPt.y;
            } else if (root.vertical && root.invertSide) {
                const sw = barWin.screen?.width ?? barWin.width;
                sx = sw - barWin.width + winPt.x;
            }
            return { barX: barPt.x, barY: barPt.y, screenX: sx, screenY: sy };
        }

        const popupWin = sourceItem.QsWindow?.window;
        if (!popupWin) return null;
        const pPt = sourceItem.mapToItem(popupWin.contentItem, localX, localY);
        let sx = 0, sy = 0, bwx = 0, bwy = 0;

        if (!root.vertical && !root.invertSide) {
            sx = popupWin.margins.left + pPt.x;
            sy = popupWin.margins.top + pPt.y;
            bwx = sx;
            bwy = sy;
        } else if (!root.vertical && root.invertSide) {
            const sh = popupWin.screen?.height ?? barWin.screen?.height ?? 1080;
            sx = popupWin.margins.left + pPt.x;
            sy = (sh - popupWin.margins.bottom - popupWin.height) + pPt.y;
            bwx = sx;
            bwy = sy - (sh - barWin.height);
        } else if (root.vertical && !root.invertSide) {
            sx = popupWin.margins.left + pPt.x;
            sy = popupWin.margins.top + pPt.y;
            bwx = sx;
            bwy = sy;
        } else {
            const sw = popupWin.screen?.width ?? barWin.screen?.width ?? 1920;
            sx = (sw - popupWin.margins.right - popupWin.width) + pPt.x;
            sy = popupWin.margins.top + pPt.y;
            bwx = sx - (sw - barWin.width);
            bwy = sy;
        }

        const barPt = barWin.contentItem.mapToItem(root, bwx, bwy);
        return { barX: barPt.x, barY: barPt.y, screenX: sx, screenY: sy };
    }

    function _updateDropTarget(barX, barY) {
        root.dropInsertIndex = -1;
        root.dropOnOverflow = false;

        // Check drop onto overflow button (to hide a bar item)
        if (!root.dragFromOverflow && trayOverflowButton.visible) {
            const overBtn = barX >= trayOverflowButton.x - 10
                && barX <= trayOverflowButton.x + trayOverflowButton.width + 10
                && barY >= trayOverflowButton.y - 20
                && barY <= trayOverflowButton.y + trayOverflowButton.height + 20;
            if (overBtn) {
                root.dropOnOverflow = true;
                return;
            }
        }

        // Check if pointer is in the active bar tray band
        const inCrossAxis = root.vertical
            ? (barX >= -28 && barX <= root.width + 28)
            : (barY >= -28 && barY <= root.height + 28);
        if (!inCrossAxis) {
            // Dragging a bar item down into an open overflow popup also moves it to overflow
            if (!root.dragFromOverflow && root.trayOverflowOpen) {
                const draggedIntoPopup = root.vertical
                    ? (root.invertSide ? barX < -10 : barX > root.width + 10)
                    : (root.invertSide ? barY < -10 : barY > root.height + 10);
                if (draggedIntoPopup) {
                    root.dropOnOverflow = true;
                }
            }
            return;
        }

        const count = pinnedRepeater.count;
        if (count === 0) {
            if (root.dragFromOverflow) {
                root.dropInsertIndex = 0;
                root.dropIndicatorPos = root.vertical
                    ? (trayOverflowButton.visible ? trayOverflowButton.y + trayOverflowButton.height + gridLayout.rowSpacing / 2 : root.height / 2)
                    : (trayOverflowButton.visible ? trayOverflowButton.x + trayOverflowButton.width + gridLayout.columnSpacing / 2 : root.width / 2);
            }
            return;
        }

        const firstItem = pinnedRepeater.itemAt(0);
        const lastItem = pinnedRepeater.itemAt(count - 1);
        if (!firstItem || !lastItem) return;

        const pos = root.vertical ? barY : barX;
        const minPos = (root.vertical ? firstItem.y : firstItem.x) - 24;
        const maxPos = (root.vertical ? (lastItem.y + lastItem.height) : (lastItem.x + lastItem.width)) + 24;
        if (pos < minPos || pos > maxPos) return;

        let idx = 0;
        for (let i = 0; i < count; i++) {
            const it = pinnedRepeater.itemAt(i);
            if (!it) continue;
            const center = root.vertical ? (it.y + it.height / 2) : (it.x + it.width / 2);
            if (pos > center) idx = i + 1;
        }

        // Skip no-op slots (immediately before or after the item's own bar slot)
        if (!root.dragFromOverflow && (idx === root.dragSourceIndex || idx === root.dragSourceIndex + 1)) {
            return;
        }

        root.dropInsertIndex = idx;
        const spacing = root.vertical ? gridLayout.rowSpacing : gridLayout.columnSpacing;
        if (idx === 0) {
            root.dropIndicatorPos = (root.vertical ? firstItem.y : firstItem.x) - spacing / 2;
        } else if (idx >= count) {
            root.dropIndicatorPos = (root.vertical ? (lastItem.y + lastItem.height) : (lastItem.x + lastItem.width)) + spacing / 2;
        } else {
            const prevIt = pinnedRepeater.itemAt(idx - 1);
            const nextIt = pinnedRepeater.itemAt(idx);
            if (prevIt && nextIt) {
                const prevEnd = root.vertical ? (prevIt.y + prevIt.height) : (prevIt.x + prevIt.width);
                const nextStart = root.vertical ? nextIt.y : nextIt.x;
                root.dropIndicatorPos = (prevEnd + nextStart) / 2;
            }
        }
    }

    function handleDragStarted(trayItem, fromOverflow, itemIndex, localX, localY, sourceItem) {
        if (!trayItem) return;
        root.draggedItem = trayItem;
        root.draggedItemId = trayItem.id;
        root.dragFromOverflow = fromOverflow;
        root.dragSourceIndex = itemIndex;
        root.isDragging = true;
        handleDragMoved(localX, localY, sourceItem);
    }

    function handleDragMoved(localX, localY, sourceItem) {
        if (!root.isDragging) return;
        const mapped = _mapPointer(localX, localY, sourceItem, root.dragFromOverflow);
        if (!mapped) return;
        root.dragScreenX = mapped.screenX;
        root.dragScreenY = mapped.screenY;
        _updateDropTarget(mapped.barX, mapped.barY);
    }

    function handleDragEnded(localX, localY, sourceItem) {
        if (!root.isDragging) return;
        if (localX > -9000 && localY > -9000) {
            const mapped = _mapPointer(localX, localY, sourceItem, root.dragFromOverflow);
            if (mapped) _updateDropTarget(mapped.barX, mapped.barY);
        }

        const itemId = root.draggedItemId;
        const targetIdx = root.dropInsertIndex;
        const toOverflow = root.dropOnOverflow;

        root.isDragging = false;
        root.draggedItem = null;
        root.draggedItemId = "";
        root.dragFromOverflow = false;
        root.dragSourceIndex = -1;
        root.dropInsertIndex = -1;
        root.dropOnOverflow = false;

        // Defer model mutation out of MouseArea.onReleased so Quickshell never destroys the active delegate mid-event
        if (itemId && toOverflow) {
            Qt.callLater(() => TrayService.moveToOverflow(itemId));
        } else if (itemId && targetIdx >= 0) {
            Qt.callLater(() => TrayService.moveToBarAt(itemId, targetIdx));
        }
    }

    HyprlandFocusGrab {
        id: focusGrab
        active: false
        windows: [trayOverflowLayout.QsWindow?.window, root.activeMenu]
        onCleared: {
            if (root.isDragging) return;
            root.trayOverflowOpen = false;
            if (root.activeMenu) {
                root.activeMenu.close();
                root.activeMenu = null;
            }
        }
    }

    GridLayout {
        id: gridLayout
        columns: root.vertical ? 1 : -1
        anchors.fill: parent
        rowSpacing: 8
        columnSpacing: 15

        RippleButton {
            id: trayOverflowButton
            visible: root.showOverflowMenu && (root.unpinnedItems.length > 0 || (root.isDragging && !root.dragFromOverflow))
            toggled: root.trayOverflowOpen || root.dropOnOverflow
            property bool containsMouse: hovered

            downAction: () => root.trayOverflowOpen = !root.trayOverflowOpen

            Layout.fillHeight: !root.vertical
            Layout.fillWidth: root.vertical
            background.implicitWidth: 24
            background.implicitHeight: 24
            background.anchors.centerIn: this
            colBackgroundToggled: Appearance.colors.colSecondaryContainer
            colBackgroundToggledHover: Appearance.colors.colSecondaryContainerHover
            colRippleToggled: Appearance.colors.colSecondaryContainerActive

            Rectangle {
                anchors.centerIn: parent
                width: 26
                height: 26
                radius: Appearance.rounding.full
                color: "transparent"
                border.width: root.dropOnOverflow ? 2 : 0
                border.color: Appearance.colors.colPrimary
                visible: root.dropOnOverflow
            }

            contentItem: MaterialSymbol {
                anchors.centerIn: parent
                iconSize: Appearance.font.pixelSize.larger
                text: "expand_more"
                horizontalAlignment: Text.AlignHCenter
                color: (root.trayOverflowOpen || root.dropOnOverflow) ? Appearance.colors.colOnSecondaryContainer : Appearance.colors.colOnLayer2
                rotation: (root.trayOverflowOpen ? 180 : 0) - (90 * root.vertical) + (180 * root.invertSide)
                Behavior on rotation {
                    animation: Appearance.animation.elementMoveFast.numberAnimation.createObject(this)
                }
            }

            StyledPopup {
                id: overflowPopup
                hoverTarget: trayOverflowButton
                active: (root.trayOverflowOpen || (root.isDragging && root.dragFromOverflow)) && root.unpinnedItems.length > 0

                GridLayout {
                    id: trayOverflowLayout
                    anchors.centerIn: parent
                    columns: Math.max(1, Math.ceil(Math.sqrt(root.unpinnedItems.length)))
                    columnSpacing: 10
                    rowSpacing: 10

                    Repeater {
                        model: root.unpinnedItems

                        delegate: SysTrayItem {
                            required property SystemTrayItem modelData
                            required property int index
                            item: modelData
                            fromOverflow: true
                            itemIndex: index
                            isBeingDragged: root.isDragging && root.dragFromOverflow && root.draggedItemId === modelData.id
                            anyDragging: root.isDragging
                            Layout.fillHeight: !root.vertical
                            Layout.fillWidth: root.vertical
                            onMenuClosed: root.releaseFocus();
                            onMenuOpened: (qsWindow) => root.setExtraWindowAndGrabFocus(qsWindow);
                            onDragStarted: (tItem, fromOv, idx, lx, ly, src) => root.handleDragStarted(tItem, fromOv, idx, lx, ly, src);
                            onDragMoved: (lx, ly, src) => root.handleDragMoved(lx, ly, src);
                            onDragEnded: (lx, ly, src) => root.handleDragEnded(lx, ly, src);
                        }
                    }
                }
            }
        }

        Repeater {
            id: pinnedRepeater
            model: ScriptModel {
                values: root.pinnedItems
            }

            delegate: SysTrayItem {
                required property SystemTrayItem modelData
                required property int index
                item: modelData
                fromOverflow: false
                itemIndex: index
                isBeingDragged: root.isDragging && !root.dragFromOverflow && root.draggedItemId === modelData.id
                anyDragging: root.isDragging
                Layout.fillHeight: !root.vertical
                Layout.fillWidth: root.vertical
                onMenuClosed: root.releaseFocus();
                onMenuOpened: (qsWindow) => {
                    root.setExtraWindowAndGrabFocus(qsWindow);
                }
                onDragStarted: (tItem, fromOv, idx, lx, ly, src) => root.handleDragStarted(tItem, fromOv, idx, lx, ly, src);
                onDragMoved: (lx, ly, src) => root.handleDragMoved(lx, ly, src);
                onDragEnded: (lx, ly, src) => root.handleDragEnded(lx, ly, src);
            }
        }

        StyledText {
            Layout.alignment: Qt.AlignVCenter | Qt.AlignHCenter
            font.pixelSize: Appearance.font.pixelSize.larger
            color: Appearance.colors.colSubtext
            text: "•"
            visible: root.showSeparator && SystemTray.items.values.length > 0
        }
    }

    // Windows-style '|' insertion indicator between tray slots during drag
    Rectangle {
        id: dropIndicator
        visible: root.isDragging && root.dropInsertIndex >= 0
        z: 50
        width: root.vertical ? 20 : 3
        height: root.vertical ? 3 : 20
        radius: 2
        color: Appearance.colors.colPrimary
        x: root.vertical ? (root.width - width) / 2 : (root.dropIndicatorPos - width / 2)
        y: root.vertical ? (root.dropIndicatorPos - height / 2) : (root.height - height) / 2

        Behavior on x {
            enabled: !root.vertical
            NumberAnimation { duration: 75; easing.type: Easing.OutCubic }
        }
        Behavior on y {
            enabled: root.vertical
            NumberAnimation { duration: 75; easing.type: Easing.OutCubic }
        }
    }

    // Click-through overlay ghost icon that follows the cursor across overflow popup & bar
    LazyLoader {
        id: dragGhostLoader
        active: root.isDragging && root.draggedItem !== null

        component: PanelWindow {
            screen: root.QsWindow?.window?.screen
            color: "transparent"
            exclusionMode: ExclusionMode.Ignore
            exclusiveZone: 0
            WlrLayershell.namespace: "quickshell:tray-drag-ghost"
            WlrLayershell.layer: WlrLayer.Overlay
            anchors {
                top: true
                bottom: true
                left: true
                right: true
            }
            mask: Region {}

            Rectangle {
                x: Math.round(root.dragScreenX - width / 2)
                y: Math.round(root.dragScreenY - height / 2)
                width: 30
                height: 30
                radius: Appearance.rounding.small
                color: ColorUtils.transparentize(Appearance.m3colors.m3surfaceContainerHigh, 0.15)
                border.width: 1
                border.color: Appearance.colors.colPrimary

                IconImage {
                    anchors.centerIn: parent
                    width: 20
                    height: 20
                    source: root.draggedItem ? root.draggedItem.icon : ""
                }
            }
        }
    }
}
