#!/usr/bin/env bash
# ============================================================
# Axiom AI — Linux / macOS launch script
# Usage: bash run.sh          the application in a window
#        bash run.sh --web    in the browser
#        bash run.sh --cli    in this terminal; also every command: bash run.sh --cli mods list
# Works on both Ubuntu/Linux and macOS (both POSIX/bash).
# ============================================================
set -e

MODE="desktop"
case "$1" in
    --web) MODE="web"; shift ;;
    --cli) MODE="cli"; shift ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# ── Portability helpers (Linux vs macOS) ─────────────────────
OS="$(uname -s)"   # "Linux" or "Darwin" (macOS)

# macOS ships `shasum -a 256` instead of GNU `sha256sum`.
hash_file() {
    if command -v sha256sum &>/dev/null; then
        sha256sum "$1" | cut -d' ' -f1
    else
        shasum -a 256 "$1" | cut -d' ' -f1
    fi
}

# ── Prerequisites check ──────────────────────────────────────
echo "--- Axiom AI System Check ---"

# Axiom works with Python 3.11 to 3.14: a newer one has no onnxruntime yet (the memory needs it).
# The usual python3 when it suits, otherwise another one that is installed.
PYTHON=""
for candidate in python3 python3.14 python3.13 python3.12 python3.11; do
    if "$candidate" -c 'import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 14))' &>/dev/null; then
        PYTHON="$candidate"
        break
    fi
done

if [ -z "$PYTHON" ]; then
    echo "ERROR: Axiom needs Python 3.11, 3.12, 3.13 or 3.14 (found: $(python3 --version 2>/dev/null || echo none))."
    echo "It can be installed next to the one you have:"
    if [ "$OS" = "Darwin" ]; then
        echo "  macOS: brew install python@3.12   (or download from python.org)"
    else
        echo "  Ubuntu/Debian/Mint: sudo apt update && sudo apt install python3 python3-pip python3-venv"
        echo "  Fedora:             sudo dnf install python3.13"
        echo "  Arch/Manjaro:       yay -S python313   (from the AUR)"
    fi
    exit 1
fi

# Check for venv module specifically (common pitfall on Ubuntu; bundled on macOS).
if ! "$PYTHON" -c "import venv, ensurepip" &>/dev/null; then
    echo "ERROR: the python3 venv module is missing."
    if [ "$OS" = "Darwin" ]; then
        echo "  macOS: reinstall Python from python.org or 'brew install python@3.12'."
    else
        echo "  sudo apt update && sudo apt install python3-venv"
    fi
    exit 1
fi

# Check for common Qt/PySide6 system dependencies on Linux only.
# libxcb-cursor0 and libqt6svg6 are frequent missing libraries for PySide6 on Ubuntu.
# (macOS PySide6 wheels are self-contained, so this block is skipped there.)
if [ "$MODE" = "desktop" ] && [ "$OS" = "Linux" ] && command -v ldconfig &>/dev/null; then
    if ! ldconfig -p | grep -q "libxcb-cursor.so.0"; then
        echo "Warning: libxcb-cursor0 might be missing (required for PySide6 GUI)."
        echo "You can install it with:"
        echo "  Ubuntu/Debian/Mint: sudo apt update && sudo apt install libxcb-cursor0"
        echo "  Fedora/RHEL:        sudo dnf install xcb-cursor"
        echo "  Arch/Manjaro:       sudo pacman -S xcb-cursor"
    fi
    if ! ldconfig -p | grep -q "libQt6Svg.so.6"; then
        echo "Warning: libqt6svg6 might be missing (required for SVG icons)."
        echo "You can install it with:"
        echo "  Ubuntu/Debian/Mint: sudo apt update && sudo apt install libqt6svg6"
        echo "  Fedora/RHEL:        sudo dnf install qt6-svg"
        echo "  Arch/Manjaro:       sudo pacman -S qt6-svg"
    fi
fi

PYTHON_VER=$("$PYTHON" -c 'import sys; print("%d.%d" % sys.version_info[:2])')

echo "Using Python $PYTHON_VER"

# ── Virtual environment ──────────────────────────────────────
VENV_DIR=".venv"

# Check if venv exists and is valid for the current location
RECREATE_VENV=false
if [ ! -f "$VENV_DIR/bin/activate" ] || [ ! -f "$VENV_DIR/bin/python3" ]; then
    RECREATE_VENV=true
elif ! "$VENV_DIR/bin/python3" -c 'import sys, pip; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 14))' &>/dev/null; then
    echo "The virtual environment has no pip, or a Python that Axiom cannot use. Recreating..."
    RECREATE_VENV=true
else
    # Detect if the venv was moved (hardcoded absolute paths in activate script)
    # We source it in a subshell to see what VIRTUAL_ENV it actually sets
    VENV_ACTIVATE_PATH=$(bash -c "source \"$VENV_DIR/bin/activate\" 2>/dev/null && echo \$VIRTUAL_ENV" || echo "broken")
    if [ "$VENV_ACTIVATE_PATH" != "$SCRIPT_DIR/$VENV_DIR" ]; then
        echo "Virtual environment appears invalid or moved (pointing to '$VENV_ACTIVATE_PATH'). Recreating..."
        RECREATE_VENV=true
    fi
fi

if [ "$RECREATE_VENV" = true ]; then
    echo "Creating/Repairing virtual environment in $VENV_DIR..."
    rm -rf "$VENV_DIR"
    "$PYTHON" -m venv "$VENV_DIR"
fi

source "$VENV_DIR/bin/activate"

# ── Dependency Installation ──────────────────────────────────
REQ_HASH=$(hash_file requirements.txt)
MARKER="$VENV_DIR/.deps_hash"

if [ ! -f "$MARKER" ] || [ "$(cat "$MARKER")" != "$REQ_HASH" ]; then
    echo "Installing/updating dependencies (the first time: several minutes, about 1 GB)..."
    python3 -m pip install --upgrade pip
    python3 -m pip install -r requirements.txt
    echo "$REQ_HASH" > "$MARKER"
else
    echo "Dependencies up to date (skip)."
fi

# ── Startup Validation ───────────────────────────────────────
# Run a quick headless check of the environment before launching the GUI
echo "Running environment validation..."
python3 debug/startup_check.py "--$MODE"

# ── Launch ───────────────────────────────────────────────────
echo "Starting Axiom AI..."
case "$MODE" in
    web) exec python3 main_web.py "$@" ;;
    cli) exec python3 -m axiom.cli "$@" ;;
    *)   exec python3 main.py "$@" ;;
esac
