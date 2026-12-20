"""Runtime check (``convmill doctor``): is this Python fit to run the app?

Targets (Jacob, 2026-12-17): Debian 13 on the mill PC (Python 3.13,
python3-pyqt5 5.15.11); the code must keep running on Python 3.11 until the
lathe PC moves too. Stdlib only, so it runs before anything else is
installed.
"""

from __future__ import annotations

import importlib
import os
import sys
from dataclasses import dataclass

OK, WARN, FAIL = "ok", "warn", "FAIL"
MIN_PYTHON = (3, 11)


@dataclass
class Check:
    name: str
    status: str
    detail: str


def _version(module: str):
    try:
        mod = importlib.import_module(module)
    except Exception as e:                      # noqa: BLE001 - any import failure counts
        return None, f"{type(e).__name__}: {e}"
    return mod, ""


def _python() -> Check:
    v = sys.version_info
    text = f"{v.major}.{v.minor}.{v.micro} ({sys.executable})"
    if (v.major, v.minor) < MIN_PYTHON:
        return Check("Python", FAIL, text + "; needs 3.11 or newer")
    return Check("Python", OK, text)


def _pyqt() -> Check:
    mod, err = _version("PyQt5.QtCore")
    if mod is None:
        return Check("PyQt5 (GUI)", FAIL,
                     "missing; Debian: sudo apt install python3-pyqt5 " + f"({err})")
    pyqt, qt = mod.PYQT_VERSION_STR, mod.QT_VERSION_STR
    text = f"PyQt5 {pyqt}, Qt {qt}"
    parts = tuple(int(p) for p in pyqt.split(".")[:3])
    if parts[:2] != (5, 15):
        return Check("PyQt5 (GUI)", WARN, text + "; tested with 5.15 only")
    if sys.version_info >= (3, 12) and parts < (5, 15, 11):
        return Check("PyQt5 (GUI)", WARN,
                     text + f"; 5.15.9 and older are known to crash on Python "
                            f"{sys.version_info.major}.{sys.version_info.minor}, use 5.15.11")
    return Check("PyQt5 (GUI)", OK, text)


def _optional(module: str, name: str, purpose: str, apt: str) -> Check:
    mod, err = _version(module)
    if mod is None:
        return Check(name, WARN, f"missing: {purpose} is off; Debian: sudo apt install {apt}")
    return Check(name, OK, str(getattr(mod, "__version__", "present")))


def _adaptive_core() -> Check:
    mod, err = _version("convmill_adaptive_core")
    if mod is None:
        return Check("Adaptive core (C++)", WARN,
                     "missing: adaptive clearing uses the slower Python engine; build it "
                     "with: python -m pip install ./native (needs build-essential cmake "
                     "python3-dev)")
    from convmill.geometry import adaptive
    ver = getattr(mod, "VERSION", "present")
    if adaptive._core_version(mod) < adaptive.CORE_NEEDED:
        return Check("Adaptive core (C++)", WARN,
                     f"{ver} is older than this app needs (open sides and rest); the "
                     "slower Python engine is used. Rebuild: python -m pip install ./native")
    return Check("Adaptive core (C++)", OK, ver)


def _fonts() -> Check:
    here = os.path.join(os.path.dirname(__file__), "geometry", "fonts")
    try:
        found = sorted(f for f in os.listdir(here) if f.endswith(".jhf"))
    except OSError:
        found = []
    if not found:
        return Check("Engraving fonts", FAIL, f"no .jhf files in {here}")
    return Check("Engraving fonts", OK, ", ".join(f[:-4] for f in found))


def _writable(name: str, path: str) -> Check:
    probe = path
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    if os.access(probe or ".", os.W_OK):
        return Check(name, OK, path)
    return Check(name, FAIL, f"{path} (cannot write {probe})")


def run_checks(gui: bool = True) -> list[Check]:
    from convmill.app.storage import data_dir
    from convmill.link.transport import default_endpoint_path

    from convmill import __version__, build_info
    checks = [Check("Conversational Mill", OK, f"{__version__} {build_info() or '(revision unknown)'}"),
              _python()]
    if gui:
        checks.append(_pyqt())
    checks += [
        _optional("numpy", "numpy", "material simulation", "python3-numpy"),
        _optional("ezdxf", "ezdxf", "DXF import", "python3-ezdxf (or pip)"),
        _optional("pyclipper", "pyclipper", "irregular pockets", "python3-pyclipper (or pip)"),
        _adaptive_core(),
        _fonts(),
        _writable("App data", data_dir()),
        _writable("Live link folder", os.path.dirname(default_endpoint_path())),
    ]
    return checks


def report(checks: list[Check]) -> str:
    width = max(len(c.name) for c in checks)
    return "\n".join(f"{c.status:>4}  {c.name:<{width}}  {c.detail}" for c in checks)


def worst(checks: list[Check]) -> str:
    states = {c.status for c in checks}
    return FAIL if FAIL in states else WARN if WARN in states else OK
