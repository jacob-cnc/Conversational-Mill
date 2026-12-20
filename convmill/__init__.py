"""Conversational Mill: standalone 2.5D conversational milling CAM.

The package is layered. Everything except ``convmill.gui`` runs headless and
imports neither Qt nor LinuxCNC:

    core        records, units, schema, persistence, digests
    geometry    analytic shapes, offsets and point patterns
    tools       tool table reading and the explicit tool field contract
    operations  typed machining intent (no motion, no post syntax)
    planning    scheduling and strategies that turn intent into moves
    posts       controller encoding (LinuxCNC first)
    validation  findings and approvals shared by every client
    profiles    machine profiles (protected factory + user copies)
    app         the application service the GUI and CLI both drive
    gui         PyQt5 workspace
"""

__version__ = "0.1.0"
APP_NAME = "Conversational Mill"


def build_info() -> str:
    """The source revision this copy was built from, e.g. "a1b2c3d 2026-12-20".
    A bundle or install carries convmill/BUILD (written by CI or install.sh);
    a git checkout asks git. "" when neither is known."""
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        with open(os.path.join(here, "BUILD"), encoding="utf-8") as fh:
            text = fh.read().strip()
        if text:
            return text
    except OSError:
        pass
    root = os.path.dirname(here)
    if os.path.isdir(os.path.join(root, ".git")):
        import subprocess
        try:
            out = subprocess.run(["git", "-C", root, "log", "-1", "--format=%h %cs"],
                                 capture_output=True, text=True, timeout=3)
            return out.stdout.strip() if out.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            return ""
    return ""
