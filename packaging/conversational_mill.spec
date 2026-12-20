# PyInstaller spec: one-folder Windows bundle of Conversational Mill.
# The bundle carries its own Python and Qt; it shares nothing with the mill
# GUI's or the lathe's Python installations.
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(ROOT, "packaging", "launcher.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "convmill", "examples"), os.path.join("convmill", "examples")),
           (os.path.join(ROOT, "convmill", "tools", "standard.tbl"), os.path.join("convmill", "tools")),
           (os.path.join(ROOT, "convmill", "profiles", "factory"),
            os.path.join("convmill", "profiles", "factory")),
           (os.path.join(ROOT, "convmill", "geometry", "fonts"),
            os.path.join("convmill", "geometry", "fonts")),
           (os.path.join(ROOT, "convmill", "gui", "inspect_codes.json"),
            os.path.join("convmill", "gui"))]
          + ([(os.path.join(ROOT, "convmill", "BUILD"), "convmill")]   # revision (CI)
             if os.path.isfile(os.path.join(ROOT, "convmill", "BUILD")) else []),
    hiddenimports=["convmill.operations", "convmill.geometry.features",
                   "convmill.gui.app", "convmill.cli", "pyclipper", "ezdxf",
                   "convmill_adaptive_core"],
    excludes=["tkinter", "matplotlib", "scipy", "IPython", "pytest", "linuxcnc", "hal"],
    noarchive=False,
)
# Qt translations and unused plugins are not needed and only slow down swaps.
a.datas = [d for d in a.datas if "translations" not in d[0]]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Conversational Mill",
          console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="Conversational Mill", upx=False)
