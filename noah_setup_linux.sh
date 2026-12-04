#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
mkdir -p data

PYTHON_BIN=""
for cand in python3.12 python3.11 python3.10 python3; do
    if command -v "$cand" >/dev/null 2>&1; then
        if "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
            PYTHON_BIN="$(command -v "$cand")"
            break
        fi
    fi
done

if [ -z "$PYTHON_BIN" ]; then
    echo "ERROR: Python 3.10+ not found. Install python3 (>=3.10) and python3-venv first."
    exit 1
fi

echo "Noah Linux setup using: $PYTHON_BIN ($("$PYTHON_BIN" --version))"

if [ ! -d ".venv" ]; then
    echo "Creating virtual environment in .venv ..."
    "$PYTHON_BIN" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip wheel setuptools
python -m pip install -r requirements.txt

echo ""
echo "Checking optional system tools (audio, clipboard, screenshots, OCR):"
for tool in portaudio19 xclip wl-copy tesseract grim vulkaninfo nvidia-smi; do
    if command -v "$tool" >/dev/null 2>&1; then
        echo "  [OK] $tool"
    fi
done

echo ""
echo "Setup complete! Start Noah with:"
echo "  ./noah_gui.sh           (GUI panel + avatar)"
echo "  ./noah_gui.sh --hidden  (tray/hidden mode)"
echo "  ./noah_console.sh       (console mode)"
