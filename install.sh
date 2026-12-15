#!/data/data/com.termux/files/usr/bin/bash
# YSNZ installer for Termux
# Usage: bash install.sh

set -e

REPO_URL="https://github.com/ys-nz/YSNZ.git"
INSTALL_DIR="$HOME/YSNZ"
PROPERTIES="$HOME/.termux/termux.properties"

echo "== YSNZ installer =="

if ! command -v pkg >/dev/null 2>&1; then
    echo "This installer is for Termux on Android (pkg not found)."
    exit 1
fi

if [ -e "$INSTALL_DIR" ] && [ ! -d "$INSTALL_DIR/.git" ]; then
    echo "$INSTALL_DIR already exists but is not a git checkout."
    echo "Move or remove it, then run this installer again."
    exit 1
fi

echo "[1/5] Updating packages..."
pkg update -y
pkg upgrade -y

echo "[2/5] Installing python, git and termux-api..."
pkg install -y python git termux-api

echo "[3/5] Requesting storage access..."
termux-setup-storage || true

echo "[4/5] External app access (optional)"
echo "YSNZ starts its worker in a new Termux session. On some devices this"
echo "only works with allow-external-apps=true, which lets other apps that"
echo "hold the RUN_COMMAND permission run commands in Termux."
echo "Skip it if YSNZ already starts fine on your device."

answer="${YSNZ_ALLOW_EXTERNAL:-}"

if [ -z "$answer" ] && [ -r /dev/tty ]; then
    printf "Enable it now? [y/N] "
    read -r answer < /dev/tty || answer=""
fi

case "$answer" in
    y|Y)
        mkdir -p "$HOME/.termux"

        if ! grep -qs '^allow-external-apps *= *true' "$PROPERTIES"; then
            echo "allow-external-apps=true" >> "$PROPERTIES"
        fi

        termux-reload-settings || true
        echo "Enabled."
        ;;
    *)
        echo "Skipped."
        ;;
esac

echo "[5/5] Downloading YSNZ..."

if [ -d "$INSTALL_DIR/.git" ]; then
    echo "Existing install found, updating..."
    git -C "$INSTALL_DIR" pull --ff-only
else
    git clone "$REPO_URL" "$INSTALL_DIR"
fi

if [ ! -f "$INSTALL_DIR/assets/theft-alarm.mp3" ]; then
    echo "Warning: assets/theft-alarm.mp3 is missing in $INSTALL_DIR"
fi

echo
echo "Done. Start YSNZ with:"
echo "    python ~/YSNZ/charging.py"
