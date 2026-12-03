pragma Singleton

import qs.modules.common
import QtQuick
import Quickshell
import Quickshell.Services.SystemTray

Singleton {
    id: root

    property bool smartTray: Config.options.tray.filterPassive
    property bool invertPins: Config.options.tray.invertPinnedItems
    property int maxVisibleItems: Config.options.tray.maxVisibleItems ?? 5

    function _sortByOrder(items, order) {
        if (!order || order.length === 0)
            return items.slice();
        const rank = {};
        for (let i = 0; i < order.length; i++) {
            rank[order[i]] = i;
        }
        return items.slice().sort((a, b) => {
            const ra = (a.id in rank) ? rank[a.id] : 1000000;
            const rb = (b.id in rank) ? rank[b.id] : 1000000;
            return ra - rb;
        });
    }

    readonly property list<var> allActiveItems: _sortByOrder(
        SystemTray.items.values.filter(i => (!smartTray || i.status !== Status.Passive)),
        Config.options.tray.itemOrder
    )

    readonly property list<var> itemsInUserList: allActiveItems.filter(i => Config.options.tray.pinnedItems.includes(i.id))
    readonly property list<var> itemsNotInUserList: allActiveItems.filter(i => !Config.options.tray.pinnedItems.includes(i.id))

    readonly property list<var> userPinnedItems: invertPins ? itemsNotInUserList : itemsInUserList
    readonly property list<var> userUnpinnedItems: invertPins ? itemsInUserList : itemsNotInUserList

    // When total icons exceed maxVisibleItems (default 5) or any icon is explicitly hidden,
    // show the overflow button + at most (maxVisibleItems - 1) = 4 active icons on the bar.
    readonly property bool hasOverflow: userUnpinnedItems.length > 0
        || (maxVisibleItems > 0 && userPinnedItems.length > maxVisibleItems)
    readonly property int barCapacity: maxVisibleItems > 0
        ? (hasOverflow ? Math.max(1, maxVisibleItems - 1) : maxVisibleItems)
        : 9999

    property list<var> pinnedItems: userPinnedItems.slice(0, barCapacity)
    property list<var> unpinnedItems: userPinnedItems.slice(barCapacity).concat(userUnpinnedItems)

    function getTooltipForItem(item) {
        var result = item.tooltipTitle.length > 0 ? item.tooltipTitle
                : (item.title.length > 0 ? item.title : item.id);
        if (item.tooltipDescription.length > 0) result += " • " + item.tooltipDescription;
        if (Config.options.tray.showItemId) result += "\n[" + item.id + "]";
        return result;
    }

    function _ensureInUserPinned(itemId) {
        var pins = Array.from(Config.options.tray.pinnedItems ?? []);
        if (invertPins) {
            if (pins.includes(itemId)) {
                Config.options.tray.pinnedItems = pins.filter(id => id !== itemId);
            }
        } else {
            if (!pins.includes(itemId)) {
                pins.push(itemId);
                Config.options.tray.pinnedItems = pins;
            }
        }
    }

    function _ensureInUserUnpinned(itemId) {
        var pins = Array.from(Config.options.tray.pinnedItems ?? []);
        if (invertPins) {
            if (!pins.includes(itemId)) {
                pins.push(itemId);
                Config.options.tray.pinnedItems = pins;
            }
        } else {
            if (pins.includes(itemId)) {
                Config.options.tray.pinnedItems = pins.filter(id => id !== itemId);
            }
        }
    }

    function _offlineOrderIds(activeIds) {
        const saved = Array.from(Config.options.tray.itemOrder ?? []);
        const activeSet = {};
        for (let i = 0; i < activeIds.length; i++) activeSet[activeIds[i]] = true;
        return saved.filter(id => !activeSet[id]);
    }

    function moveToBarAt(itemId, insertIndex) {
        if (!itemId) return;
        const barIds = root.pinnedItems.map(i => i.id);
        const overflowIds = root.unpinnedItems.map(i => i.id);
        const offlineIds = _offlineOrderIds(barIds.concat(overflowIds));

        const oldBarIdx = barIds.indexOf(itemId);
        let targetIdx = insertIndex;
        if (oldBarIdx !== -1) {
            barIds.splice(oldBarIdx, 1);
            if (targetIdx > oldBarIdx) targetIdx -= 1;
            targetIdx = Math.max(0, Math.min(barIds.length, targetIdx));
            barIds.splice(targetIdx, 0, itemId);
        } else {
            const oldOverflowIdx = overflowIds.indexOf(itemId);
            if (oldOverflowIdx !== -1) overflowIds.splice(oldOverflowIdx, 1);
            _ensureInUserPinned(itemId);
            targetIdx = Math.max(0, Math.min(barIds.length, targetIdx));
            barIds.splice(targetIdx, 0, itemId);
        }

        // Deduplicate while preserving order
        const combined = barIds.concat(overflowIds).concat(offlineIds);
        const seen = {};
        const deduped = [];
        for (let i = 0; i < combined.length; i++) {
            const id = combined[i];
            if (!seen[id]) {
                seen[id] = true;
                deduped.push(id);
            }
        }
        Config.options.tray.itemOrder = deduped;
    }

    function moveToOverflow(itemId) {
        if (!itemId) return;
        const barIds = root.pinnedItems.map(i => i.id);
        const overflowIds = root.unpinnedItems.map(i => i.id);
        const offlineIds = _offlineOrderIds(barIds.concat(overflowIds));

        const oldBarIdx = barIds.indexOf(itemId);
        if (oldBarIdx !== -1) barIds.splice(oldBarIdx, 1);
        const oldOverflowIdx = overflowIds.indexOf(itemId);
        if (oldOverflowIdx !== -1) overflowIds.splice(oldOverflowIdx, 1);

        // If total user-pinned items wouldn't overflow on their own, explicitly mark as unpinned.
        if (root.maxVisibleItems <= 0 || root.userPinnedItems.length <= root.maxVisibleItems) {
            _ensureInUserUnpinned(itemId);
        }

        overflowIds.unshift(itemId);
        const combined = barIds.concat(overflowIds).concat(offlineIds);
        const seen = {};
        const deduped = [];
        for (let i = 0; i < combined.length; i++) {
            const id = combined[i];
            if (!seen[id]) {
                seen[id] = true;
                deduped.push(id);
            }
        }
        Config.options.tray.itemOrder = deduped;
    }

    // Pinning (used by right-click menu & waffle tray)
    function pin(itemId) {
        moveToBarAt(itemId, 0);
    }

    function unpin(itemId) {
        moveToOverflow(itemId);
    }

    function isPinned(itemId) {
        for (var i = 0; i < root.pinnedItems.length; i++) {
            if (root.pinnedItems[i].id === itemId)
                return true;
        }
        return false;
    }

    function togglePin(itemId) {
        if (isPinned(itemId)) {
            unpin(itemId);
        } else {
            pin(itemId);
        }
    }
}
