"""GUI entry point.

    python -m convmill [JOB.json] [--tools tool.tbl] [--demo] [--from-mill]
                       [--screenshot out.png] [--size 1920x1040]
"""

from __future__ import annotations

import argparse
import os
import sys

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication, QMessageBox, QStyleFactory

from convmill import APP_NAME
from convmill.app import storage
from convmill.app.workspace import Workspace
from convmill.gui import style
from convmill.profiles.profile import ProfileStore


def resource(*parts) -> str:
    """A file shipped inside the convmill package (examples, fonts...).
    Resolved from the package itself, so it works the same from a checkout,
    a pip/venv install (site-packages) and the PyInstaller bundle."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), *parts)


def _parse(argv):
    ap = argparse.ArgumentParser(prog="convmill")
    ap.add_argument("job", nargs="?")
    ap.add_argument("--tools")
    ap.add_argument("--demo", action="store_true", help="open the bracket example (unsaved)")
    ap.add_argument("--from-mill", action="store_true")
    ap.add_argument("--offline", action="store_true", help="do not connect to the mill GUI")
    ap.add_argument("--link-endpoint", help="mill endpoint file (tests; default: the usual one)")
    ap.add_argument("--screenshot")
    ap.add_argument("--size", default="")
    ap.add_argument("--select", default="", help="toolpath id to select (screenshots)")
    ap.add_argument("--inspect-sheet", metavar="DIR",
                    help="save every panel tab with and without F12 codes, plus names.txt")
    return ap.parse_args(argv)


def demo_workspace(profiles=None) -> Workspace:
    """The bracket example with its tool table, unsaved."""
    with open(resource("examples", "bracket.json"), encoding="utf-8") as fh:
        ws = Workspace.from_text(fh.read())
    if profiles is not None:
        ws.profiles = profiles
    ws.load_tools(resource("examples", "tool.tbl"))
    return ws


def _place(win, size: str) -> None:
    """C5: restore a saved layout only if it fits the current desktop;
    otherwise use the shop layout (maximized on the available area)."""
    screen = QApplication.primaryScreen()
    avail = screen.availableGeometry()
    if size:
        w, h = (int(v) for v in size.lower().split("x"))
        win.resize(w, h)
        return
    geo = win.settings.value("geometry")
    if geo is not None and win.restoreGeometry(geo):
        g = win.frameGeometry()
        if avail.contains(g) or (g.width() <= avail.width() and g.height() <= avail.height()
                                 and avail.intersects(g)):
            for key, widget in (("split", win.split), ("centre", win.centre)):
                state = win.settings.value(key)
                if state is not None:
                    widget.restoreState(state)
            return
    win.resize(min(1920, avail.width()), min(1040, avail.height()))
    win.showMaximized()


def offer_recovery(win, profiles) -> None:
    """Offer the most recent recovery draft. Only the draft the operator
    answered is removed; any others wait for the next start, so several
    unsaved jobs are never lost at once. A recovered draft opens as unsaved
    work: closing it asks before discarding it."""
    import datetime as _dt
    pending = storage.pending_recoveries()
    if not pending:
        return
    latest = max(pending, key=os.path.getmtime)
    try:
        with open(latest, encoding="utf-8") as fh:
            rec = Workspace.recovered(fh.read(), profiles)
    except (OSError, ValueError, TypeError) as e:
        QMessageBox.warning(win, "Recover work", f"A recovery file could not be read and was "
                            f"set aside:\n{latest}\n\n{e}")
        try:
            os.replace(latest, latest + ".bad")
        except OSError:
            pass
        return
    when = _dt.datetime.fromtimestamp(os.path.getmtime(latest)).strftime("%Y-%m-%d %H:%M")
    where = os.path.basename(rec.origin) if rec.origin else "never saved"
    more = (f"\n\n{len(pending) - 1} other recovered job(s) will be offered next time."
            if len(pending) > 1 else "")
    r = QMessageBox.question(
        win, "Recover work",
        f"Unsaved work was recovered after an unexpected exit:\n\n"
        f"    {rec.job.name}  ({where}, autosaved {when})\n\n"
        "Open it as an unsaved draft? Your last saved file is unchanged. "
        f"No discards the draft.{more}")
    if r == QMessageBox.Yes:
        win._adopt(rec)
    try:
        os.unlink(latest)
    except OSError:
        pass


def _version() -> str:
    import convmill
    return f"convmill {convmill.__version__}"


def main(argv=None) -> int:
    args = _parse(sys.argv[1:] if argv is None else argv)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    from convmill.gui import crash
    last_crash = crash.previous_fatal()          # read before this session appends
    crash.install(_version())
    app.setDesktopFileName("conversational-mill")       # Linux menu entry / taskbar icon
    from PyQt5.QtGui import QIcon
    app.setWindowIcon(QIcon.fromTheme("conversational-mill"))
    app.setStyle(QStyleFactory.create("Fusion"))
    app.setStyleSheet(style.SHEET)
    from convmill.gui.main_window import MainWindow

    profiles = ProfileStore(storage.profiles_dir())
    ws = Workspace(profiles=profiles)
    notice = ""
    try:
        if args.demo:
            ws = demo_workspace(profiles)
        elif args.job:
            ws = Workspace.open(args.job, profiles)
        if args.tools:
            ws.load_tools(args.tools)
    except Exception as e:      # still open the app, explain what failed
        notice = f"Could not open: {e}"

    shooting = bool(args.screenshot or args.inspect_sheet)
    win = MainWindow(ws, from_mill=args.from_mill, link=not (args.offline or shooting),
                     link_endpoint=args.link_endpoint)
    if ws.tools is None and not shooting:
        last = win.settings.value("tool_table")
        if last and os.path.isfile(last):
            try:
                ws.load_tools(last)
                win.reload_all()
            except OSError:
                pass
    if args.select:
        win.sel_ops = [args.select]
        win.reload_all()
    _place(win, args.size)
    win.show()
    if last_crash and not shooting:
        QTimer.singleShot(500, lambda: QMessageBox.warning(
            win, "Last session crashed",
            "The previous session ended in a crash. Its report is in\n"
            f"{os.path.join(crash.log_dir(), 'fatal.log')}\n\nPlease send that file with a "
            "note of what you were doing."))

    if args.inspect_sheet:
        def sheet():
            from convmill.gui.inspect import capture_sheet
            if not args.select and win.ws.job.operations:   # fill the inspector
                win._ops_selected([win.ws.job.operations[0].id])
            win.planner.wait(10000)
            files = capture_sheet(win, args.inspect_sheet)
            print("\n".join(files))
            app.exit(0)
        QTimer.singleShot(900, sheet)
        return app.exec_()

    if args.screenshot:
        def shoot():
            win.planner.wait(10000)
            app.processEvents()
            win.viewport.fit()
            app.processEvents()
            ok = win.grab().save(args.screenshot)
            app.exit(0 if ok else 1)
        QTimer.singleShot(900, shoot)
        return app.exec_()

    if notice:
        QMessageBox.warning(win, APP_NAME, notice)
    offer_recovery(win, profiles)
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
