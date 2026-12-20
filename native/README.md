# convmill-adaptive-core

C++ port of the adaptive walker (`convmill/geometry/adaptive/walker.py`),
built with pybind11 and scikit-build-core. Optional: without it the app uses
the Python reference engine and says so ("python engine") in the findings.

Build and install into the active environment:

    python -m pip install ./native

Windows needs the MSVC build tools; Debian 13 needs
`build-essential cmake python3-dev` (pybind11 comes from pip during the build).
CI builds the Windows wheel before the PyInstaller bundle.

Keep `src/walker.cpp` in step with `walker.py`: same constants, same rules,
same order of decisions. `tests/test_adaptive_native.py` checks parity.
