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
#   - the adaptive C++ core from a CI wheel (built here only as a fallback)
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
# Record the revision (title bar and `convmill doctor`), so the menu entry
# can be checked against the checkout.
if git -C "$REPO" rev-parse --git-dir >/dev/null 2>&1; then
    git -C "$REPO" log -1 --format="%h %cs $(git -C "$REPO" rev-parse --abbrev-ref HEAD)" \
        > "$REPO/convmill/BUILD" || true
fi
if ! "$VENV/bin/python" -m pip install --quiet --upgrade "$REPO"; then
    echo "pip could not fetch ezdxf/pyclipper (offline?): installing without them." >&2
    echo "DXF import and irregular pockets stay off until they are installed." >&2
    "$VENV/bin/python" -m pip install --quiet --upgrade --no-deps "$REPO"
fi

# Adaptive clearing's C++ core (optional). Normal route (Jacob, 2026-12-17):
# the CI-built wheel, tested in CI, copied next to this script or into
# native/wheels/ (CI artifact "convmill-adaptive-core-linux"). Fallback:
# build it here when a compiler is present. Otherwise the app uses the
# slower Python engine and `convmill doctor` says so.
TAG=$("$VENV/bin/python" -c 'import sys; print(f"cp{sys.version_info[0]}{sys.version_info[1]}")')
WHEEL=$(ls "$HERE"/convmill_adaptive_core-*-"$TAG"-*linux*.whl \
           "$REPO"/native/wheels/convmill_adaptive_core-*-"$TAG"-*linux*.whl 2>/dev/null | sort | tail -n 1 || true)
if [ -n "$WHEEL" ] && "$VENV/bin/python" -m pip install --quiet --no-index --force-reinstall --no-deps "$WHEEL"; then
    echo "Adaptive core: installed $(basename "$WHEEL") (CI build)."
elif command -v c++ >/dev/null 2>&1; then
    # scikit-build-core fetches a CMake wheel from PyPI when cmake is missing.
    command -v cmake >/dev/null 2>&1 || \
        echo "cmake not installed: pip will fetch it for the build (needs internet)." >&2
    echo "No CI wheel for $TAG found: building the adaptive core here (fallback)." >&2
    if ! "$VENV/bin/python" -m pip install --quiet --upgrade "$REPO/native"; then
        echo "The adaptive C++ core did not build: adaptive clearing uses the Python engine." >&2
        echo "Fix: sudo apt install cmake (and g++), or copy the CI wheel into native/wheels/." >&2
    fi
else
    echo "No CI wheel for $TAG and no C++ compiler (c++): adaptive clearing uses the Python engine." >&2
    echo "Copy the CI wheel (artifact convmill-adaptive-core-linux) into native/wheels/ and re-run," >&2
    echo "or sudo apt install g++ cmake to build it here." >&2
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
