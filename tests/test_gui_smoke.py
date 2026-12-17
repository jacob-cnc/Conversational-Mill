"""One GUI smoke test: the workspace opens the bracket and plans it."""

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
    win.close()
