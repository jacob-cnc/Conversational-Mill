#!/bin/sh
# Install Conversational Mill for the current user on Debian 13 (or any
# Linux with Python 3.11+). No root needed except for the apt line below.
#
#   sudo apt install python3-venv python3-pyqt5 python3-numpy   # once
#   packaging/linux/install.sh            # from a checkout of this repo
#   packaging/linux/install.sh --uninstall
#
# What it does:
#   - venv at ~/.local/share/conversational-mill/venv, with
#     --system-site-packages so Debian's PyQt5 5.15.11 and numpy are used
#     (Debian 13 forbids pip into the system Python, PEP 668)
#   - pip installs this checkout plus ezdxf and pyclipper into the venv
#   - ~/.local/bin/convmill, a menu entry and an icon
#   - runs `convmill doctor` and prints the mill INI line
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
DATA=${XDG_DATA_HOME:-$HOME/.local/share}
VENV=$DATA/conversational-mill/venv
BIN=$HOME/.local/bin
APPS=$DATA/applications
ICONS=$DATA/icons/hicolor/scalable/apps
PY=${PYTHON:-python3}
export PIP_DISABLE_PIP_VERSION_CHECK=1

if [ "${1:-}" = "--uninstall" ]; then
    rm -rf "$VENV" "$BIN/convmill" "$APPS/conversational-mill.desktop" \
           "$ICONS/conversational-mill.svg"
    echo "Removed. Jobs, history and templates in $DATA/conversational-mill are kept."
    exit 0
fi

"$PY" - <<'PYEOF'
import sys
if sys.version_info < (3, 11):
    sys.exit(f"Python {sys.version.split()[0]} is too old: Conversational Mill needs 3.11 or newer")
PYEOF

if ! "$PY" -c "import PyQt5.QtCore" 2>/dev/null; then
    echo "PyQt5 is missing. Run: sudo apt install python3-pyqt5" >&2
    exit 1
fi

mkdir -p "$BIN" "$APPS" "$ICONS"
if [ ! -x "$VENV/bin/python" ]; then
    "$PY" -m venv --system-site-packages "$VENV"
fi
if ! "$VENV/bin/python" -m pip install --quiet --upgrade "$REPO"; then
    echo "pip could not fetch ezdxf/pyclipper (offline?): installing without them." >&2
    echo "DXF import and irregular pockets stay off until they are installed." >&2
    "$VENV/bin/python" -m pip install --quiet --upgrade --no-deps "$REPO"
fi

# Adaptive clearing's C++ core (optional): built here when a compiler is
# present; otherwise the app uses the Python engine and doctor says so.
if command -v c++ >/dev/null 2>&1 && command -v cmake >/dev/null 2>&1; then
    if ! "$VENV/bin/python" -m pip install --quiet --upgrade "$REPO/native"; then
        echo "The adaptive C++ core did not build: adaptive clearing uses the Python engine." >&2
    fi
else
    echo "No C++ compiler/cmake: adaptive clearing uses the Python engine." >&2
    echo "For the faster core: sudo apt install build-essential cmake python3-dev, then re-run." >&2
fi

ln -sf "$VENV/bin/convmill" "$BIN/convmill"
cp "$HERE/conversational-mill.svg" "$ICONS/conversational-mill.svg"
sed "s|@EXEC@|$BIN/convmill|" "$HERE/conversational-mill.desktop.in" \
    > "$APPS/conversational-mill.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q "$APPS" || true

echo
"$BIN/convmill" doctor || true
echo
echo "Installed: $BIN/convmill (menu: Conversational Mill)."
echo "Mill GUI launch line, in the mill INI:"
echo "    [DISPLAY]"
echo "    CONVERSATIONAL_CAM = $BIN/convmill"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Note: $BIN is not on PATH yet (log out and in, or add it)." ;; esac
