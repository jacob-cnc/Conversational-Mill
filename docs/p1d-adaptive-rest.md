# P1d feasibility: adaptive clearing and rest machining | 2026-12-17

The implementation plan has P1d evaluate adaptive clearing and rest machining separately, and record go, defer or reject for each one. This note is Claude's evaluation. Codex and Jacob should check it before it is treated as a decision.

## Rest machining: GO (done in pure Python)

- **How:** pocket operations have a new field, *Rest: previous tool diameter*. The region the previous tool could not reach is `base − open(base, R)`. Here `open` is the shape shrunk by the previous tool's radius R and then grown back by R, with the same wall allowance. The new tool's centre region is cut down to whatever lies within its own reach of that leftover material. The region is cleared with the irregular-pocket rings, at the same depths and with the same entries, finishes and allowances (`planning/strategies/area.py`, `_rest_centres`).
- **Dependencies:** only pyclipper, which is already bundled by default (Q7). It needs no new build, licence or packaging work, and behaves the same on Windows and Debian.
- **Checks:** with a 0.5 in previous tool on a sharp 2 in square, only the corners get cut (test). A previous tool that is not larger than the current one is refused. If nothing is left, the operation reports that as a warning.
- **Limits:**
  - The previous tool is given as a diameter. It is not linked automatically to an earlier operation.
  - Rest material is computed in 2D, the same at every depth. Rest from a stepped earlier pocket and floor-only rest are not handled.
  - Like every other check, the material simulation still treats this as illustrative.

## Adaptive clearing: DEFER (separate qualification, per C8)

> **Superseded 2026-12-17:** Jacob chose a home-grown engine. See
> `docs/adaptive-design.md`. The FreeCAD and deferral text below is kept for history.

- **Candidate:** FreeCAD CAM's `Adaptive2d` (`src/Mod/CAM/libarea/Adaptive.cpp/.hpp`, about 4,400 lines of C++, by Kresimir Tusek). It is LGPL-2.1-or-later (SPDX header in the file) and uses Clipper2, which is under the Boost licence.
- **Licence:** LGPL code can ship alongside the MIT app as a separately loadable extension module (a `.pyd` or `.so`), provided the source is available and users can relink it. Copying the C++ into the MIT tree as if it were our own code is not compatible. It has to stay a distinct LGPL component, with attribution.
- **Packaging cost:**
  - We would need a pybind11 (or ctypes C-ABI) wrapper.
  - It needs C++17 builds with MSVC on Windows CI and GCC 14 on Debian 13, inside the PyInstaller bundle and the Debian venv.
  - Both platforms need parity tests, because C8 says a missing engine has to stay visible.
  - Rough size: one focused build-and-wrap task plus a validation pass. That is not trivial, but nothing blocks it.
- **Product risk:** the 3040 is a light machine. Adaptive mainly helps at high axial depth with low radial engagement. Feeds, accelerations and spindle data for that are not qualified on the machine yet: the spindle range is still a placeholder and the machine isn't powered.
- **Recommendation:** defer until the machine is commissioned and Jacob wants high-depth clearing. When that happens, build it as an optional, separately licensed engine, in its own CI job, with a reviewed wrapper. Until then, pockets use the concentric and ring strategies plus rest machining.
- **Rejected alternative:** a home-grown "trochoidal" approximation in Python. It is slow, hard to prove engagement-limited, and duplicates a mature engine.
