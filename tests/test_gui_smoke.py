"""One GUI smoke test: the bracket opens and plans, F12 codes, delete prompt."""

import os

import pytest

pytest.importorskip("PyQt5")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_workspace_opens_and_plans(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    from PyQt5.QtWidgets import QApplication
    from conftest import EXAMPLES
    from convmill.app.workspace import Workspace
    from convmill.gui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    ws.load_tools(os.path.join(EXAMPLES, "tool.tbl"))
    win = MainWindow(ws)
    win.resize(1920, 1040)
    win.show()
    win._replan()
    win.planner.wait(10000)
    for _ in range(20):
        app.processEvents()
    assert win.plan is not None and win.plan.complete
    assert win.strokes
    assert not win.ws.dirty

    # F12 overlay: every visible element has a registered (not provisional) code.
    win._ops_selected([ws.job.operations[0].id])
    app.processEvents()
    assert win.inspect_overlay.toggle()
    from convmill.gui.inspect import describe
    rows = describe(win.inspect_overlay)
    assert rows and not [r for r in rows if r.split("\t")[0].endswith("*")]
    win.inspect_overlay.set_on(False)

    # Deleting a toolpath asks first; Cancel keeps it.
    from PyQt5.QtWidgets import QMessageBox
    n = len(ws.job.operations)
    monkeypatch.setattr(QMessageBox, "exec_", lambda self: 0)    # dialog dismissed
    win._op_action("delete", ws.job.operations[0].id)
    assert len(ws.job.operations) == n
    win.close()
