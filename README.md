# illogical-impulse-kaan-custom

Personal customization suite and declarative installer (`dotsync`) for **end-4 / illogical-impulse** on **Hyprland + Quickshell (Arch / CachyOS)**.

## Quick Install

```bash
curl -fsSL https://raw.githubusercontent.com/KaanAlper/illogical-impulse-kaan-custom/main/install.sh | bash
```

Or clone and bootstrap manually:

```bash
git clone https://github.com/KaanAlper/illogical-impulse-kaan-custom.git ~/kaan-dots
~/kaan-dots/bootstrap.sh
```

On boot/setup, `dotsync` opens a GUI where each bundle can be expanded (`▸` / `▾`) to pick individual sub-features, along with a collapsible **Already installed** section at the bottom.

### How selection works

What you tick is what gets installed. Features in `manifest.json` can list `paths` (files they own); files a feature owns are only
copied when that feature is chosen, and everything else is always installed. Your choice is remembered, so unchosen files are not
reported as missing later. The Hyprland snippets (`execs.lua`, `keybinds.lua`) only act on a feature when its files exist.

### Updates

On boot and setup, dotsync checks **itself first**: if the repo copy of `dotsync` (`dotsync.py` or `ui/`) changed, it offers to
update the installed client first and then relaunches the new version to check items and updates. You can skip a client version
until the repo changes it again.

For items, dotsync records a fingerprint (sha256) of every file it writes in `~/.local/state/dotsync/installed.json`. When the repo
version of an installed file changes, the item shows up as an update: files still exactly as dotsync wrote them are updated,
files you edited (or that have no record yet) are listed as locally modified and only overwritten if you tick that.
An update you leave unticked is not asked again until the repo changes that file once more.

### CLI Commands

```bash
dotsync setup              # Open the full installer UI (including declined items)
dotsync status --sync      # Sync from GitHub and print JSON status
dotsync self-update --sync # Update the dotsync client itself from GitHub
dotsync apply <id...>      # Install specific items from CLI
dotsync apply --update <id...> [--overwrite-modified <id...>]   # Update installed items
dotsync apply --skip-updates <id...>                            # Skip the current updates of these items
```

---

## Feature Tree (What You Can Select & What Each Item Does)

```text
illogical-impulse-kaan-custom
├── qs-custom — Quickshell ii customizations
│   ├── bar-widgets
│   │   ├── app-volume-mixer        # Per-app PipeWire volume mixer popup in the top bar
│   │   ├── audio-mono-toggle       # One-click Mono/Stereo audio downmix toggle in the bar
│   │   ├── audio-output-switcher   # Quick audio output device switcher popup in the bar
│   │   └── sleep-inhibit-toggle    # Top bar toggle to inhibit idle sleep, DPMS, and lid-close
│   ├── live-wallpaper              # Wallpaper group (each part selectable on its own)
│   │   ├── live-video              # Native live (video/GIF) wallpapers via QtMultimedia + Live Store (motionbgs.com);
│   │   │                           # installs ffmpeg, qt6-multimedia-ffmpeg and jq
│   │   └── wallpaper-settings      # Settings -> Wallpaper page, per-monitor wallpapers, drag-to-reorder monitor
│   │                               # pills, main-monitor star + 14-lang translations
│   ├── alt-tab                     # Alt+Tab / Alt+Shift+Tab window switcher built into the shell + keybinds
│   ├── keyboard-layout             # Settings -> General -> Language: keyboard layout selector (applied to Hyprland, remembered)
│   ├── weather-settings            # Shared weather settings (Bar, Background, Services): automatic location or city search, unit,
│   │                               # refresh; bar weather popup with a refresh button that stays open on hover
│   ├── screensaver                 # Screensaver (DVD, Matrix, Starfield, Mystify, XANA, Color, Custom/GIF/Video/.scr),
│   │                               # per-monitor settings, deferred lock (keeps running until input), + 14-lang translations
│   ├── lock-power                  # Settings -> General -> Lock (idle lock, DPMS, Suspend toggles/timeouts,
│   │                               # conditional Plymouth xana logo picker), hypridle sync, + 14-lang translations
│   ├── startup-apps                # Settings -> General -> Startup Apps (responsive scrollable grid for autostart & Hyprland execs)
│   ├── ai-sidebar                  # Left sidebar AI (Claude | Agy | Codex | Anime), + 14-lang translations
│   │   ├── ai-panel                # The tabs, model/effort & config pickers, floating anime image viewer
│   │   ├── cli-agy                 # Installs the Antigravity CLI (~/.local/bin/agy)
│   │   ├── cli-claude              # Installs claude-code
│   │   └── cli-codex               # Installs openai-codex
│   │                               # (CLIs you skip are offered inside Super+A when you open that tab)
│   ├── everything-search           # Everything (#) file search via plocate + systemd timer, sort/filter toolbar,
│   │                               # Super+B (files #) and Super+P (all apps A-Z !)
│   ├── workspace-split             # Per-monitor workspace splitting in Bar Settings, dims unfocused monitor
│   │                               # workspace indicator, Ctrl+Super+Left/Right (+Shift) cross-monitor navigation
│   └── split-maximize              # Super+D tap: maximize / restore. Hold Super+D, pick a second window with the arrows,
│                                   # release: both go side by side maximized, the rest hide until the next tap
│
├── hypr-custom — Hyprland custom configuration (~/.config/hypr/custom, non-destructive)
│   └── bootsplash                  # Boot splash logo; shown automatically when Hyprland starts
│
├── flameshot                       # Installs flameshot, configures Wayland-compatible INI, wires Print keybind
├── fish-settings                   # Bash compatibility helpers for Fish ($?, !!, b, bp)
│
├── howdy — Infrared (IR) face unlock (runs in terminal, requires sudo)
│   ├── howdy-packages              # Builds & installs python-dlib (CPU) and howdy-git
│   ├── howdy-config                # Detects IR camera, configures /etc/howdy/config.ini, fixes cv2
│   ├── howdy-stub                  # Installs ~/.local/bin/howdy-gtk to suppress floating auth popups
│   └── howdy-lock                  # Adds face-scan status & retry UI to the ii lock screen
│
├── autologin-lock                  # (Optional, default off, sudo) Disables display managers and sets greetd
│                                   # tty1 autologin directly into Hyprland + ii lock screen
├── default-file-manager            # Sets Dolphin as the default handler for folders (inode/directory)
├── grub-theme                      # (Terminal, sudo) Installs Marathon-NewCascadia GRUB theme & /etc/default/grub settings
└── claude-latex-math               # (Terminal, sudo) Claude Code latex-math plugin: formulas drawn as images in kitty/Ghostty;
                                    # installs TeX Live + ImageMagick
```
