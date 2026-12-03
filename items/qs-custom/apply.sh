#!/usr/bin/env bash
# Re-apply the custom bar widgets after an end-4 / illogical-impulse dots update.
#
# Widgets restored here:
#   - AudioMonoToggle    — mono/stereo output downmix toggle (uses scripts/audio-mono-toggle.sh)
#   - AudioOutputSwitcher — pick the default output device from a hover popup (pure QML)
#   - SleepInhibitToggle  — moon icon: block sleep/idle/lid-close (uses scripts/sleep-inhibit-toggle.sh)
#   - AppVolumeMixer      — per-app volume mixer popup, EarTrumpet-style (pure QML)
#
# The dots updater overwrites tracked files (notably BarContent.qml, which IS in
# ~/.config/illogical-impulse/installed_listfile) and may delete untracked files,
# so the customizations can be lost on update. Run this once after every dots update:
#
#     ~/.config/quickshell-custom/apply.sh
#
# It is idempotent: safe to run any number of times.
set -u

CUSTOM_DIR="$HOME/.config/quickshell-custom"
II="$HOME/.config/quickshell/ii"
BAR="$II/modules/ii/bar"
FEATS="${DOTSYNC_FEATURES:-all}"

has_feat() {
    [ "$FEATS" = "all" ] && return 0
    case ",$FEATS," in
        *,"$1",*) return 0 ;;
        *) return 1 ;;
    esac
}

if [ ! -d "$II" ]; then
    echo "✗ $II yok — quickshell ii config bulunamadı." >&2
    exit 1
fi

# 1) Restore selected files/scripts into the dots tree.
mkdir -p "$II/scripts" "$BAR"
if has_feat "bar-widgets" || has_feat "audio-mono-toggle"; then
    cp "$CUSTOM_DIR/audio-mono-toggle.sh" "$II/scripts/audio-mono-toggle.sh"
    chmod +x "$II/scripts/audio-mono-toggle.sh"
    cp "$CUSTOM_DIR/AudioMonoToggle.qml" "$BAR/AudioMonoToggle.qml"
fi
if has_feat "bar-widgets" || has_feat "audio-output-switcher"; then
    cp "$CUSTOM_DIR/AudioOutputSwitcher.qml" "$BAR/AudioOutputSwitcher.qml"
fi
if has_feat "bar-widgets" || has_feat "sleep-inhibit-toggle"; then
    cp "$CUSTOM_DIR/sleep-inhibit-toggle.sh" "$II/scripts/sleep-inhibit-toggle.sh"
    chmod +x "$II/scripts/sleep-inhibit-toggle.sh"
    cp "$CUSTOM_DIR/SleepInhibitToggle.qml" "$BAR/SleepInhibitToggle.qml"
fi
if has_feat "bar-widgets" || has_feat "app-volume-mixer"; then
    cp "$CUSTOM_DIR/pw-app-ancestry.py" "$II/scripts/pw-app-ancestry.py"
    chmod +x "$II/scripts/pw-app-ancestry.py"
    cp "$CUSTOM_DIR/AppVolumeMixer.qml" "$BAR/AppVolumeMixer.qml"
fi
if has_feat "tray-overflow-dnd"; then
    cp "$CUSTOM_DIR/TrayService.qml" "$II/services/TrayService.qml"
    cp "$CUSTOM_DIR/SysTray.qml" "$BAR/SysTray.qml"
    cp "$CUSTOM_DIR/SysTrayItem.qml" "$BAR/SysTrayItem.qml"
    python3 - "$II/modules/common/Config.qml" <<'PY_TRAY'
import pathlib, sys
p = pathlib.Path(sys.argv[1])
if not p.exists():
    sys.exit(0)
src = p.read_text(encoding="utf-8")
anchor = "                property bool filterPassive: true\n"
insert = (
    "                property int maxVisibleItems: 5\n"
    "                property list<string> itemOrder: []\n"
)
if "property int maxVisibleItems:" not in src and anchor in src:
    src = src.replace(anchor, anchor + insert, 1)
    p.write_text(src, encoding="utf-8")
    print("  Config.qml: tray.maxVisibleItems & tray.itemOrder eklendi")
PY_TRAY
fi
if has_feat "workspace-split"; then
    cp "$CUSTOM_DIR/apply-workspace-split.py" "$II/scripts/apply-workspace-split.py"
    chmod +x "$II/scripts/apply-workspace-split.py"
fi
if has_feat "screensaver" || has_feat "lock-power"; then
    cp "$CUSTOM_DIR/apply-screensaver-idle.py" "$II/scripts/apply-screensaver-idle.py"
    chmod +x "$II/scripts/apply-screensaver-idle.py"
fi
if has_feat "lock-power"; then
    cp "$CUSTOM_DIR/apply-plymouth-logo.sh" "$II/scripts/apply-plymouth-logo.sh"
    chmod +x "$II/scripts/apply-plymouth-logo.sh"
fi
if has_feat "startup-apps"; then
    cp "$CUSTOM_DIR/startup-apps.py" "$II/scripts/startup-apps.py"
    chmod +x "$II/scripts/startup-apps.py"
fi
if has_feat "screensaver"; then
    mkdir -p "$II/modules/ii/screensaver" "$II/modules/settings"
    cp "$CUSTOM_DIR/ScreensaverOverlay.qml" "$II/modules/ii/screensaver/ScreensaverOverlay.qml"
    cp "$CUSTOM_DIR/xana-logo.png" "$II/modules/ii/screensaver/xana-logo.png"
    cp "$CUSTOM_DIR/ScreensaverConfig.qml" "$II/modules/settings/ScreensaverConfig.qml"
fi
if has_feat "live-wallpaper"; then
    cp "$CUSTOM_DIR/MonitorOrderPills.qml" "$II/modules/common/widgets/MonitorOrderPills.qml"
    cp "$CUSTOM_DIR/WallpaperConfig.qml" "$II/modules/settings/WallpaperConfig.qml"
    rm -f "$II/modules/settings/MonitorOrderPills.qml"
    if has_feat "live-video"; then
        cp "$CUSTOM_DIR/LiveWallpaperStoreDialog.qml" "$II/modules/common/widgets/LiveWallpaperStoreDialog.qml"
        cp "$CUSTOM_DIR/live-wallpaper-store.py" "$II/scripts/colors/live-wallpaper-store.py"
        chmod +x "$II/scripts/colors/live-wallpaper-store.py"
        # Runtime dependencies of native live wallpapers (installed by the live-video feature)
        for dep in ffmpeg ffprobe jq; do
            command -v "$dep" >/dev/null 2>&1 || echo "! Canlı duvar kâğıdı için '$dep' eksik" >&2
        done
        pacman -Q qt6-multimedia-ffmpeg >/dev/null 2>&1 || echo "! qt6-multimedia-ffmpeg eksik: video duvar kâğıdı oynatılamayabilir" >&2
    else
        # Canlı Mağaza kapalı: ayarlar sayfası için boş bir yer tutucu, düğme gizlenir
        cp "$CUSTOM_DIR/LiveWallpaperStoreDialogStub.qml" "$II/modules/common/widgets/LiveWallpaperStoreDialog.qml"
    fi
fi
if has_feat "keyboard-layout"; then
    mkdir -p "$II/modules/ii/keyboard"
    cp "$CUSTOM_DIR/KeyboardLayoutApplier.qml" "$II/modules/ii/keyboard/KeyboardLayoutApplier.qml"
    cp "$CUSTOM_DIR/list-keyboard-layouts.py" "$II/scripts/list-keyboard-layouts.py"
    chmod +x "$II/scripts/list-keyboard-layouts.py"
fi
if has_feat "alt-tab"; then
    mkdir -p "$II/modules/ii/altSwitcher"
    cp "$CUSTOM_DIR/AltSwitcher.qml" "$II/modules/ii/altSwitcher/AltSwitcher.qml"
fi
if has_feat "weather-settings"; then
    cp "$CUSTOM_DIR/WeatherLocationSettings.qml" "$II/modules/common/widgets/WeatherLocationSettings.qml"
fi
if has_feat "everything-search"; then
    cp "$CUSTOM_DIR/everything-update.sh" "$II/scripts/everything-update.sh"
    chmod +x "$II/scripts/everything-update.sh"
    cp "$CUSTOM_DIR/everything-query.py" "$II/scripts/everything-query.py"
    chmod +x "$II/scripts/everything-query.py"
    cp "$CUSTOM_DIR/FileSearch.qml" "$II/services/FileSearch.qml"
    cp "$CUSTOM_DIR/EverythingToolbar.qml" "$II/modules/ii/overview/EverythingToolbar.qml"
    cp "$CUSTOM_DIR/EverythingMenus.qml" "$II/modules/ii/overview/EverythingMenus.qml"
fi
if has_feat "ai-sidebar"; then
    mkdir -p "$II/scripts/ai" "$II/modules/ii/sidebarLeft" "$II/modules/ii/sidebarLeft/anime"
    cp "$CUSTOM_DIR/fetch-agy-models.py" "$II/scripts/ai/fetch-agy-models.py"
    chmod +x "$II/scripts/ai/fetch-agy-models.py"
    cp "$CUSTOM_DIR/fetch-agy-commands.py" "$II/scripts/ai/fetch-agy-commands.py"
    chmod +x "$II/scripts/ai/fetch-agy-commands.py"
    cp "$CUSTOM_DIR/fetch-cli-meta.py" "$II/scripts/ai/fetch-cli-meta.py"
    chmod +x "$II/scripts/ai/fetch-cli-meta.py"
    cp "$CUSTOM_DIR/agy-config.py" "$II/scripts/ai/agy-config.py"
    chmod +x "$II/scripts/ai/agy-config.py"
    cp "$CUSTOM_DIR/parallel-fetch-image.py" "$II/scripts/ai/parallel-fetch-image.py"
    chmod +x "$II/scripts/ai/parallel-fetch-image.py"
    cp "$CUSTOM_DIR/AgyModelPicker.qml" "$II/modules/ii/sidebarLeft/AgyModelPicker.qml"
    cp "$CUSTOM_DIR/AgyConfigPicker.qml" "$II/modules/ii/sidebarLeft/AgyConfigPicker.qml"
    cp "$CUSTOM_DIR/CliSlashList.qml" "$II/modules/ii/sidebarLeft/CliSlashList.qml"
    cp "$CUSTOM_DIR/CliChatPanel.qml" "$II/modules/ii/sidebarLeft/CliChatPanel.qml"
    cp "$CUSTOM_DIR/AnimeImageViewer.qml" "$II/modules/ii/sidebarLeft/anime/AnimeImageViewer.qml"
fi

# 2) Idempotently insert each widget into BarContent.qml (right section, before SysTray).
#    Order ends up: ... SleepInhibitToggle, AudioMonoToggle, AudioOutputSwitcher, AppVolumeMixer, SysTray ...
python3 - "$BAR/BarContent.qml" <<'PY'
import os, sys
path = sys.argv[1]
feats = os.environ.get("DOTSYNC_FEATURES", "all")
fset = {x.strip() for x in feats.split(",") if x.strip()}
def want_widget(fid):
    return feats == "all" or "bar-widgets" in fset or fid in fset

with open(path, encoding="utf-8") as f:
    src = f.read()

# Each widget: name used for the "already patched?" guard, and the block to insert.
widgets = [
    ("sleep-inhibit-toggle", "SleepInhibitToggle",
     "            SleepInhibitToggle {\n"
     "                visible: Config.options.bar.showSleepInhibitToggle && root.useShortenedForm < 2\n"
     "                Layout.alignment: Qt.AlignVCenter\n"
     "                Layout.leftMargin: 4\n"
     "                Layout.rightMargin: 4\n"
     "            }\n"
     "\n"),
    ("audio-mono-toggle", "AudioMonoToggle",
     "            AudioMonoToggle {\n"
     "                visible: Config.options.bar.showAudioMonoToggle && root.useShortenedForm < 2\n"
     "                Layout.alignment: Qt.AlignVCenter\n"
     "                Layout.leftMargin: 4\n"
     "                Layout.rightMargin: 4\n"
     "            }\n"
     "\n"),
    ("audio-output-switcher", "AudioOutputSwitcher",
     "            AudioOutputSwitcher {\n"
     "                visible: Config.options.bar.showAudioOutputSwitcher && root.useShortenedForm < 2\n"
     "                Layout.alignment: Qt.AlignVCenter\n"
     "                Layout.leftMargin: 4\n"
     "                Layout.rightMargin: 4\n"
     "            }\n"
     "\n"),
    ("app-volume-mixer", "AppVolumeMixer",
     "            AppVolumeMixer {\n"
     "                visible: Config.options.bar.showAppVolumeMixer && root.useShortenedForm < 2\n"
     "                Layout.alignment: Qt.AlignVCenter\n"
     "                Layout.leftMargin: 4\n"
     "                Layout.rightMargin: 4\n"
     "            }\n"
     "\n"),
]

inserted, skipped, missing = [], [], False
for fid, name, block in widgets:
    if not want_widget(fid):
        continue
    if name in src:
        skipped.append(name)
        continue
    lines = src.splitlines(keepends=True)
    for i, ln in enumerate(lines):
        if ln.strip() == "SysTray {":
            lines.insert(i, block)
            src = "".join(lines)
            inserted.append(name)
            break
    else:
        sys.stderr.write(
            f"  UYARI: BarContent.qml icinde 'SysTray {{' bulunamadi. "
            f"{name} blogunu sag bolume elle ekleyin.\n"
        )
        missing = True

if inserted:
    with open(path, "w", encoding="utf-8") as f:
        f.write(src)
    print("  BarContent.qml: eklendi -> " + ", ".join(inserted))
if skipped:
    print("  BarContent.qml: zaten yamalı -> " + ", ".join(skipped))

# 2a) Upgrade already-inserted blocks: honour the new Settings -> Bar switches
for _name, _opt in (("SleepInhibitToggle", "showSleepInhibitToggle"), ("AppVolumeMixer", "showAppVolumeMixer"), ("AudioMonoToggle", "showAudioMonoToggle"), ("AudioOutputSwitcher", "showAudioOutputSwitcher")):
    _old = f"            {_name} {{\n                visible: root.useShortenedForm < 2\n"
    _new = f"            {_name} {{\n                visible: Config.options.bar.{_opt} && root.useShortenedForm < 2\n"
    if _old in src:
        src = src.replace(_old, _new, 1)
        with open(path, "w", encoding="utf-8") as f:
            f.write(src)
        print(f"  BarContent.qml: {_name} artik Ayarlar anahtarina bagli")

# Raise shorten threshold to 1366 and let rightCenterGroup expand for ClockWidget on narrow monitors.
feats_env = os.environ.get("DOTSYNC_FEATURES", "all")
if feats_env == "all" or "bar-compact" in feats_env.split(","):
    old_thresh = "(Appearance.sizes.barShortenScreenWidthThreshold >= screen?.width) ? 1 : 0"
    new_thresh = "(Math.max(Appearance.sizes.barShortenScreenWidthThreshold, 1366) >= screen?.width) ? 1 : 0"
    if new_thresh not in src and old_thresh in src:
        src = src.replace(old_thresh, new_thresh, 1)
        with open(path, "w", encoding="utf-8") as f:
            f.write(src)
        print("  BarContent.qml: kucuk monitor esigi -> 1366px")

    old_rcg = """        MouseArea {
            id: rightCenterGroup
            anchors.verticalCenter: parent.verticalCenter
            implicitWidth: root.centerSideModuleWidth"""
    new_rcg = """        MouseArea {
            id: rightCenterGroup
            anchors.verticalCenter: parent.verticalCenter
            implicitWidth: Math.max(root.centerSideModuleWidth, rightCenterGroupContent.implicitWidth)"""
    if new_rcg not in src and old_rcg in src:
        src = src.replace(old_rcg, new_rcg, 1)
        with open(path, "w", encoding="utf-8") as f:
            f.write(src)
        print("  BarContent.qml: rightCenterGroup genisligi saate gore esnetildi")

    old_date = "showDate: (Config.options.bar.verbose && root.useShortenedForm < 2)"
    new_clock_weather = """showDate: (Config.options.bar.verbose && root.useShortenedForm < 2 && ((root.width / 2 - middleCenterGroup.width / 2 - 12 - rightSectionRowLayout.implicitWidth) >= 210))
                    Layout.alignment: Qt.AlignVCenter
                    Layout.fillWidth: !Config.options.bar.weather.enable
                }

                StyledText {
                    visible: Config.options.bar.weather.enable
                    Layout.alignment: Qt.AlignVCenter
                    font.pixelSize: Appearance.font.pixelSize.small
                    color: Appearance.colors.colOnLayer1
                    text: "•"
                }

                Loader {
                    active: Config.options.bar.weather.enable
                    visible: active
                    Layout.alignment: Qt.AlignVCenter
                    sourceComponent: WeatherBar {}
                }

                Item {
                    visible: Config.options.bar.weather.enable
                    Layout.fillWidth: true"""
    old_clock_block = """showDate: (Config.options.bar.verbose && root.useShortenedForm < 2)
                    Layout.alignment: Qt.AlignVCenter
                    Layout.fillWidth: true"""
    prev_clock_blocks = [
        old_clock_block,
        """showDate: (Config.options.bar.verbose && root.useShortenedForm < 2 && ((root.width / 2 - middleCenterGroup.width / 2 - 12 - rightSectionRowLayout.implicitWidth) >= 210))
                    Layout.alignment: Qt.AlignVCenter
                    Layout.fillWidth: false
                }

                StyledText {
                    visible: Config.options.bar.weather.enable
                    Layout.alignment: Qt.AlignVCenter
                    font.pixelSize: Appearance.font.pixelSize.small
                    color: Appearance.colors.colOnLayer1
                    text: "•"
                }

                Loader {
                    active: Config.options.bar.weather.enable
                    visible: active
                    Layout.alignment: Qt.AlignVCenter
                    sourceComponent: WeatherBar {}
                }

                Item {
                    Layout.fillWidth: true""",
        """showDate: (Config.options.bar.verbose && root.useShortenedForm === 0)
                    Layout.alignment: Qt.AlignVCenter
                    Layout.fillWidth: true""",
        """showDate: (Config.options.bar.verbose && (root.useShortenedForm === 0 || (root.useShortenedForm === 1 && !Config.options.bar.weather.enable)))
                    Layout.alignment: Qt.AlignVCenter
                    Layout.fillWidth: true""",
        """showDate: (Config.options.bar.verbose && root.useShortenedForm < 2 && ((root.width / 2 - middleCenterGroup.width / 2 - 12 - rightSectionRowLayout.implicitWidth) >= 145))
                    Layout.alignment: Qt.AlignVCenter
                    Layout.fillWidth: true""",
    ]
    changed = False
    if new_clock_weather not in src:
        for _pd in prev_clock_blocks:
            if _pd in src:
                src = src.replace(_pd, new_clock_weather, 1)
                changed = True
                break
    old_weather_right = """            // Weather
            Loader {
                Layout.leftMargin: 4
                active: Config.options.bar.weather.enable

                sourceComponent: BarGroup {
                    WeatherBar {}
                }
            }\n"""
    if old_weather_right in src:
        src = src.replace(old_weather_right, "", 1)
        changed = True
    if changed:
        with open(path, "w", encoding="utf-8") as f:
            f.write(src)
        print("  BarContent.qml: hava durumu saatin yanina alindi ve dinamik bosluk guncellendi")

sys.exit(1 if missing else 0)
PY
rc=$?

# 2b) Fix an upstream half-finished rename in the pinned dots snapshot:
#     Config.qml declares  notifications.monitor
#     but NotificationPopup.qml / InterfaceConfig.qml read
#     notifications.forceMonitor  -> "TypeError: Cannot read property 'enable'
#     of undefined", and the notification popup's screen selection breaks.
#     Config.qml IS in installed_listfile, so a dots update reverts this.
python3 - "$II/modules/common/Config.qml" "$II" <<'PY_CFG'
import sys, pathlib
cfg = pathlib.Path(sys.argv[1])
root = pathlib.Path(sys.argv[2])
if not cfg.exists():
    print("  UYARI: Config.qml yok, forceMonitor yaması atlandı.")
    sys.exit(0)
src = cfg.read_text(encoding="utf-8")
old = "property JsonObject monitor: JsonObject {"
new = "property JsonObject forceMonitor: JsonObject {"
uses_force = any(
    "forceMonitor" in p.read_text(encoding="utf-8", errors="ignore")
    for p in root.rglob("*.qml") if p != cfg
)
if not uses_force:
    print("  Config.qml: forceMonitor okuyan dosya yok -> yama gereksiz (upstream düzeltmiş).")
elif new in src:
    print("  Config.qml: zaten yamalı -> forceMonitor")
elif src.count(old) == 1:
    cfg.write_text(src.replace(old, new), encoding="utf-8")
    print("  Config.qml: notifications.monitor -> forceMonitor")
elif src.count(old) == 0:
    print("  Config.qml: 'JsonObject monitor' yok -> şema değişmiş, elle bakın.")
else:
    sys.stderr.write("  UYARI: 'JsonObject monitor' birden fazla geçiyor, "
                     "otomatik yama güvenli değil. Elle düzeltin.\n")
PY_CFG

# 2c) Howdy face unlock on the lock screen (pam config + LockContext.qml patch).
#     LockContext.qml is in installed_listfile, so a dots update reverts it.
if has_feat "howdy-lock"; then
    LOCK="$II/modules/common/panels/lock"
    if [ -d "$LOCK" ]; then
        mkdir -p "$LOCK/pam"
        cp "$CUSTOM_DIR/pam/howdy.conf" "$LOCK/pam/howdy.conf"
        python3 "$CUSTOM_DIR/patch-lock-howdy.py" "$II" || rc=1
    else
        echo "  UYARI: $LOCK yok, howdy yaması atlandı."
    fi
fi

# 2d) Everything-style (#) file search in Overview (Super+B / # prefix).
if has_feat "everything-search"; then
    python3 "$CUSTOM_DIR/patch-everything.py" "$II" || rc=1
fi

# 2d-ai) Antigravity (agy) as default no-key AI backend in Super+A sidebar.
python3 "$CUSTOM_DIR/patch-agy-ai.py" "$II" || rc=1
STATES_JSON="$HOME/.local/state/quickshell/states.json"
if has_feat "ai-sidebar" && [ -f "$STATES_JSON" ]; then
    python3 - "$STATES_JSON" <<'PY_AI'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
try:
    d = json.loads(p.read_text(encoding="utf-8"))
except Exception:
    sys.exit(0)
if d.get("ai", {}).get("model") == "gemini-2.5-flash":
    d["ai"]["model"] = "antigravity"
    p.write_text(json.dumps(d, indent=4) + "\n", encoding="utf-8")
    print("  states.json: varsayilan AI modeli -> antigravity")
PY_AI
fi

# 2d-tr) Merge custom multi-language translations into ~/.config/illogical-impulse/translations/*.json
TR_DIR="$HOME/.config/illogical-impulse/translations"
mkdir -p "$TR_DIR"
python3 - "$CUSTOM_DIR/translations" "$TR_DIR" <<'PY_TR'
import json, pathlib, sys
src_dir, dst_dir = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
if not src_dir.is_dir():
    sys.exit(0)
count = 0
for src_p in sorted(src_dir.glob("*.json")):
    dst_p = dst_dir / src_p.name
    src_data = json.loads(src_p.read_text(encoding="utf-8"))
    dst_data = {}
    if dst_p.exists():
        try:
            dst_data = json.loads(dst_p.read_text(encoding="utf-8"))
        except Exception:
            dst_data = {}
    dst_data.update(src_data)
    dst_p.write_text(json.dumps(dst_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    count += 1
print(f"  translations: {count} dil dosyasi guncellendi")
PY_TR

# 2e) User systemd timer to keep the plocate Everything index fresh.
SYSTEMD_USER="$HOME/.config/systemd/user"
if has_feat "everything-search" && command -v systemctl >/dev/null 2>&1; then
    mkdir -p "$SYSTEMD_USER"
    cat > "$SYSTEMD_USER/everything-index.service" <<EOF
[Unit]
Description=Update user plocate database for Everything (#) search

[Service]
Type=oneshot
ExecStart=$II/scripts/everything-update.sh
Nice=19
IOSchedulingClass=idle
EOF
    cat > "$SYSTEMD_USER/everything-index.timer" <<EOF
[Unit]
Description=Periodically update user plocate database for Everything (#) search

[Timer]
OnBootSec=30s
OnUnitActiveSec=15min
Persistent=true

[Install]
WantedBy=timers.target
EOF
    systemctl --user daemon-reload >/dev/null 2>&1 || true
    systemctl --user enable --now everything-index.timer >/dev/null 2>&1 || true
    if [ ! -s "${XDG_CACHE_HOME:-$HOME/.cache}/everything/plocate.db" ]; then
        systemctl --user start --no-block everything-index.service >/dev/null 2>&1 || true
    fi
fi

# 3) Reload Quickshell.
touch "$II/shell.qml"

if [ "$rc" -eq 0 ]; then
    echo "✓ Custom bar widget'ları uygulandı, bar yeniden yüklendi."
else
    echo "✗ BarContent yaması kısmen başarısız — yukarıdaki uyarıya bakın."
fi
exit "$rc"
