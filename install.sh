#!/bin/sh
# Gacha Screen Reader installer. Installs the system tools and Python packages it needs, then sets up the
# launcher and app-menu entry. Works from wherever this folder lives; rerun it after moving the folder.
#
#   ./install.sh                 install everything that is missing (asks before using sudo)
#   ./install.sh --yes           no questions (CI / scripts)
#   ./install.sh --no-system     do not touch system packages; only report what is missing
#   ./install.sh --venv          always use a private .venv for the Python packages
#   ./install.sh --system        never create a .venv (use the system Python and its packages)
#   ./install.sh --dry-run       print what would be installed, change nothing
#   ./install.sh --check         only run the health check
#   ./install.sh --uninstall     remove the launcher and menu entry (data and this folder are kept)
#
# System packages (pacman / apt / dnf / zypper): grim, tesseract + English data, libnotify, Python 3.10+ with
# venv and pip (+ the Qt runtime libraries on Debian/Ubuntu/Fedora). Python packages (pip, in a private .venv
# unless your Python already has them): see requirements.txt. Hyprland itself is not installed for you.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
BIN="${XDG_BIN_HOME:-$HOME/.local/bin}"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/gacha-screen-reader"
MODE=auto SYSPKG=1 YES=0 DRY=0 CHECK=0
for a in "$@"; do
    case "$a" in
        --venv) MODE=venv ;;
        --system) MODE=system ;;
        --no-system) SYSPKG=0 ;;
        -y|--yes) YES=1 ;;
        --dry-run) DRY=1 ;;
        --check) CHECK=1 ;;
        --uninstall)
            rm -f "$BIN/gacha-reader" "$APPS/gacha-screen-reader.desktop"
            echo "Removed launcher and menu entry. Data kept in $DATA; delete it by hand if you want it gone."
            exit 0 ;;
        -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
        *) echo "unknown option: $a (try --help)" >&2; exit 2 ;;
    esac
done

say() { printf '%s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
have() { command -v "$1" >/dev/null 2>&1; }
run() { if [ "$DRY" = 1 ]; then say "  [dry-run] $*"; else "$@"; fi; }

# ------------------------------------------------------------------ health check only
if [ "$CHECK" = 1 ]; then exec "$DIR/gacha-reader" doctor; fi

# ------------------------------------------------------------------ package manager, python
PM=""
for c in pacman apt-get dnf zypper; do
    if have "$c"; then PM="$c"; break; fi
done

pick_python() {
    for c in /usr/bin/python3 python3; do
        if have "$c" && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then echo "$c"; return; fi
    done
}
PY="$(pick_python)"

# what is missing at system level
NEED=""
[ -n "$PY" ] || NEED="$NEED python"
have grim || NEED="$NEED grim"
have tesseract || NEED="$NEED tesseract"
if have tesseract && ! tesseract --list-langs 2>/dev/null | grep -qx eng; then NEED="$NEED tesseract-eng"; fi
have notify-send || NEED="$NEED notify"

MODS='PyQt6.QtWidgets requests bs4 lxml PIL numpy cv2'
have_all() { "$1" -c "import $(echo "$MODS" | sed 's/ /, /g')" >/dev/null 2>&1; }
venv_ok() { [ -n "$PY" ] && "$PY" -c 'import venv, ensurepip' >/dev/null 2>&1; }
if [ "$MODE" = auto ]; then
    if [ -n "$PY" ] && have_all "$PY"; then MODE=system; else MODE=venv; fi
fi
if [ "$MODE" = venv ] && [ -n "$PY" ] && ! venv_ok; then NEED="$NEED python-venv"; fi

# generic need -> distro package names
pkgs_for() {
    out=""
    for n in $NEED; do
        case "$PM:$n" in
            pacman:python) out="$out python python-pip" ;;
            pacman:grim) out="$out grim" ;;
            pacman:tesseract) out="$out tesseract tesseract-data-eng" ;;
            pacman:tesseract-eng) out="$out tesseract-data-eng" ;;
            pacman:notify) out="$out libnotify" ;;
            apt-get:python) out="$out python3 python3-venv python3-pip" ;;
            apt-get:python-venv) out="$out python3-venv python3-pip" ;;
            apt-get:grim) out="$out grim" ;;
            apt-get:tesseract) out="$out tesseract-ocr tesseract-ocr-eng" ;;
            apt-get:tesseract-eng) out="$out tesseract-ocr-eng" ;;
            apt-get:notify) out="$out libnotify-bin" ;;
            dnf:python) out="$out python3 python3-pip" ;;
            dnf:python-venv) out="$out python3-pip" ;;
            dnf:grim) out="$out grim" ;;
            dnf:tesseract) out="$out tesseract tesseract-langpack-eng" ;;
            dnf:tesseract-eng) out="$out tesseract-langpack-eng" ;;
            dnf:notify) out="$out libnotify" ;;
            zypper:python) out="$out python3 python3-pip" ;;
            zypper:grim) out="$out grim" ;;
            zypper:tesseract) out="$out tesseract-ocr tesseract-ocr-traineddata-english" ;;
            zypper:tesseract-eng) out="$out tesseract-ocr-traineddata-english" ;;
            zypper:notify) out="$out libnotify-tools" ;;
        esac
    done
    # Qt runtime libraries the PyQt6 wheel (from pip) needs on a bare system
    if [ "$MODE" = venv ]; then
        case "$PM" in
            apt-get) out="$out libgl1 libegl1 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libfontconfig1 libdbus-1-3" ;;
            dnf) out="$out mesa-libGL mesa-libEGL libxkbcommon-x11 xcb-util-cursor xcb-util-image xcb-util-keysyms xcb-util-renderutil xcb-util-wm fontconfig dbus-libs" ;;
        esac
    fi
    echo $out
}

# keep only packages that are not installed yet (Qt libs are always listed, so filter them)
not_installed() {
    for p in "$@"; do
        case "$PM" in
            pacman) pacman -Q "$p" >/dev/null 2>&1 || echo "$p" ;;
            apt-get) dpkg -s "$p" >/dev/null 2>&1 || echo "$p" ;;
            dnf|zypper) rpm -q "$p" >/dev/null 2>&1 || echo "$p" ;;
            *) echo "$p" ;;
        esac
    done
}

PKGS=""
if [ -n "$NEED" ] || [ "$MODE" = venv ]; then
    # shellcheck disable=SC2046,SC2086
    PKGS="$(not_installed $(pkgs_for) | tr '\n' ' ' | sed 's/ *$//')"
fi

install_cmd() {
    case "$PM" in
        pacman) echo "pacman -S --needed --noconfirm $PKGS" ;;
        apt-get) echo "apt-get install -y $PKGS" ;;
        dnf) echo "dnf install -y $PKGS" ;;
        zypper) echo "zypper --non-interactive install $PKGS" ;;
    esac
}

if [ -n "$PKGS" ]; then
    if [ -z "$PM" ]; then
        warn "no supported package manager (pacman, apt, dnf, zypper). Install by hand: grim, tesseract (+ English data), libnotify, Python 3.10+ with venv and pip."
    else
        CMD="$(install_cmd)"
        SUDO=""
        if [ "$(id -u)" != 0 ] && have sudo; then SUDO="sudo"; fi
        say "System packages to install ($PM): $PKGS"
        if [ "$SYSPKG" = 0 ]; then
            warn "--no-system given; install them yourself:  $SUDO $CMD"
        elif [ "$DRY" = 1 ]; then
            say "  [dry-run] $SUDO $CMD"
        else
            go=0
            if [ "$YES" = 1 ]; then
                go=1
            elif [ -r /dev/tty ]; then
                printf 'Run "%s %s" now? [Y/n] ' "$SUDO" "$CMD" >/dev/tty
                read -r ans </dev/tty || ans=n
                case "$ans" in ""|y|Y|yes) go=1 ;; esac
            fi
            if [ "$go" = 1 ]; then
                if [ "$PM" = apt-get ]; then $SUDO apt-get update -y || true; fi
                # shellcheck disable=SC2086
                $SUDO $CMD || warn "package installation failed; install them by hand:  $SUDO $CMD"
            else
                warn "skipped. Install later with:  $SUDO $CMD"
            fi
        fi
    fi
    [ "$DRY" = 1 ] || PY="$(pick_python)"
fi

if [ -z "$PY" ]; then
    if [ "$DRY" = 1 ]; then PY=python3; else echo "Python 3.10+ is missing and could not be installed." >&2; exit 1; fi
fi
say "python: $($PY --version 2>&1) ($PY)"

# ------------------------------------------------------------------ python packages
if [ "$MODE" = venv ]; then
    if [ ! -x "$DIR/.venv/bin/python" ]; then
        say "creating $DIR/.venv (system packages stay visible, so nothing already installed is downloaded again)"
        run "$PY" -m venv --system-site-packages "$DIR/.venv" || { echo "could not create a venv (Debian/Ubuntu: apt install python3-venv)" >&2; exit 1; }
    fi
    say "installing Python packages from requirements.txt"
    run "$DIR/.venv/bin/python" -m pip install --quiet -r "$DIR/requirements.txt"
    [ "$DRY" = 1 ] || PY="$DIR/.venv/bin/python"
elif [ "$DRY" = 0 ]; then
    rm -rf "$DIR/.venv" 2>/dev/null || true      # a stale venv from another machine would shadow the system python
fi
if [ "$DRY" = 0 ]; then
    have_all "$PY" || { echo "Python packages are still missing for $PY; see requirements.txt" >&2; exit 1; }
    say "python packages: ok ($MODE)"
fi

# ------------------------------------------------------------------ what we cannot install
have hyprctl || warn "hyprctl not found: not running Hyprland. Only whole-screen capture works there (use --source screen); game-window capture and the hotkey installer need Hyprland."
if [ "$DRY" = 0 ]; then
    have grim || warn "grim is still missing (required)"
    have tesseract || warn "tesseract is still missing (required)"
fi

# ------------------------------------------------------------------ launcher + menu entry
if [ "$DRY" = 1 ]; then say "[dry-run] would link $BIN/gacha-reader and write $APPS/gacha-screen-reader.desktop"; exit 0; fi
chmod +x "$DIR/gacha-reader" 2>/dev/null || true
mkdir -p "$BIN" "$APPS"
ln -sf "$DIR/gacha-reader" "$BIN/gacha-reader"
cat > "$APPS/gacha-screen-reader.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Gacha Screen Reader
Comment=Read your game screen: builds, teams, artifact / disc / echo inventory and build calculator
Exec=$DIR/gacha-reader
Icon=applications-games
Terminal=false
Categories=Game;Utility;
StartupWMClass=main.py
EOF
say "launcher: $BIN/gacha-reader   menu entry: $APPS/gacha-screen-reader.desktop"
case ":$PATH:" in *":$BIN:"*) ;; *) warn "$BIN is not on PATH; add it, or start the app from the menu / $DIR/gacha-reader" ;; esac

# ------------------------------------------------------------------ data from a --with-data pack (only if this machine has none yet)
if [ -d "$DIR/userdata" ]; then
    mkdir -p "$DATA"
    for f in builds.db inventory.db; do
        if [ -f "$DIR/userdata/$f" ] && [ ! -f "$DATA/$f" ]; then
            cp "$DIR/userdata/$f" "$DATA/$f"; say "imported $f from userdata/"
        fi
    done
    if [ -f "$DIR/userdata/layout.json" ] && [ ! -f "${XDG_CONFIG_HOME:-$HOME/.config}/gacha-screen-reader/layout.json" ]; then
        mkdir -p "${XDG_CONFIG_HOME:-$HOME/.config}/gacha-screen-reader"
        cp "$DIR/userdata/layout.json" "${XDG_CONFIG_HOME:-$HOME/.config}/gacha-screen-reader/"
    fi
fi

say ""
"$DIR/gacha-reader" doctor || true
say ""
say "Done. Start it from the app menu or run: gacha-reader"
say "First run on a new machine: press 'Update database' (or: gacha-reader update all) unless you packed data."
say "If the item panel is not found at your resolution: gacha-reader calibrate <game>"
