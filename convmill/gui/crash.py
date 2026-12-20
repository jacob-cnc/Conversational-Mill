"""Crash safety net for the GUI.

PyQt5 aborts the whole program when a Python exception escapes a slot
(since 5.5), so one unexpected error used to close the app and lose the
session. ``install`` replaces that: the error is written to
``<app data>/logs/errors.log`` and shown in a dialog, and the app keeps
running (the job is still in memory; save it). Native crashes (a fault in
Qt or a compiled extension) cannot be caught, but faulthandler writes their
Python stack to ``logs/fatal.log`` so the next session can report it.
"""

from __future__ import annotations

import datetime
import faulthandler
import os
import sys
import traceback

_fatal = None          # keep the file open for faulthandler


def log_dir() -> str:
    from convmill.app.storage import data_dir
    d = os.path.join(data_dir(), "logs")
    os.makedirs(d, exist_ok=True)
    return d


def install(app_version: str = "") -> None:
    global _fatal
    try:
        d = log_dir()
        path = os.path.join(d, "fatal.log")
        if os.path.exists(path) and os.path.getsize(path) > 256 * 1024:
            os.replace(path, path + ".old")
        _fatal = open(os.path.join(d, "fatal.log"), "a", encoding="utf-8")
        _fatal.write(f"\n=== session {datetime.datetime.now():%Y-%m-%d %H:%M:%S} "
                     f"{app_version} ===\n")
        _fatal.flush()
        faulthandler.enable(_fatal)
    except OSError:
        d = None
    showing = [False]

    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        sys.__stderr__ and sys.__stderr__.write(text)
        path = None
        if d:
            path = os.path.join(d, "errors.log")
            try:
                with open(path, "a", encoding="utf-8") as fh:
                    fh.write(f"\n=== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} "
                             f"{app_version} ===\n{text}")
            except OSError:
                path = None
        if showing[0]:
            return                             # one dialog at a time
        showing[0] = True
        try:
            from PyQt5.QtWidgets import QApplication, QMessageBox
            if QApplication.instance() is not None:
                QMessageBox.critical(
                    None, "Unexpected error",
                    f"{etype.__name__}: {value}\n\nThe app is still running; save your "
                    "job. This error was recorded"
                    + (f" in\n{path}" if path else "") + "\n\nPlease send that file "
                    "with a note of what you were doing.")
        finally:
            showing[0] = False

    sys.excepthook = hook


def previous_fatal() -> str:
    """The last session's native crash report, if it ended in one."""
    try:
        with open(os.path.join(log_dir(), "fatal.log"), encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return ""
    parts = text.split("\n=== session ")
    last = parts[-1] if parts else ""
    return last if "Fatal Python error" in last else ""
