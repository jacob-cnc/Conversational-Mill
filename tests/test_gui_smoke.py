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


def test_number_boxes_always_match_the_record():
    """Jacob, 2026-12-17: Width 2 / Height 4 in the boxes but a 4 x 2 drawing.
    The box compared against the value shown when the form was built, so
    typing an earlier value back was ignored; boxes now also commit on a pause."""
    from PyQt5.QtWidgets import QApplication, QLineEdit
    from convmill.core.model import Feature
    from convmill.gui.forms import RecordForm
    app = QApplication.instance() or QApplication([])
    f = Feature.new("rectangle", "R", center_x=0, center_y=0, width=4.0, height=2.0)
    form = RecordForm(f.params, "inch")
    boxes = {w.property("inspectKey"): w for w in form.findChildren(QLineEdit)}
    for name, text in (("width", "2"), ("height", "4"), ("width", "4")):
        boxes[name].setText(text)
        boxes[name].editingFinished.emit()
        app.processEvents()
    assert (f.params.width, f.params.height) == (4.0, 4.0)   # back to the first value
    boxes["width"].setText("3")
    boxes["width"].textEdited.emit("3")            # typing pause, no Enter
    from PyQt5.QtTest import QTest
    QTest.qWait(800)
    assert f.params.width == 3.0
