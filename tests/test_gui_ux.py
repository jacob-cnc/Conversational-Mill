"""GUI behaviour: recovery prompts and an inspector that fits its panel."""

import os
import time

import pytest

pytest.importorskip("PyQt5")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


_APP = []


def _app():
    from PyQt5.QtWidgets import QApplication
    if not _APP:                       # keep it alive: a collected QApplication aborts
        _APP.append(QApplication.instance() or QApplication([]))
    return _APP[0]


def _window(ws):
    from convmill.gui.main_window import MainWindow
    win = MainWindow(ws)
    win.resize(1920, 1040)
    win.show()
    win._replan()
    win.planner.wait(10000)
    for _ in range(20):
        _app().processEvents()
    return win


def _close(win, monkeypatch):
    from PyQt5.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    win.close()
    win.deleteLater()
    _app().processEvents()


def _bracket():
    from conftest import EXAMPLES
    from convmill.app.workspace import Workspace
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    ws.load_tools(os.path.join(EXAMPLES, "tool.tbl"))
    return ws


def test_recovery_offers_one_draft_and_keeps_the_others(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    _app()
    from PyQt5.QtWidgets import QMessageBox
    from convmill.app import storage
    from convmill.app.workspace import Workspace
    from convmill.gui.app import offer_recovery
    a, b = Workspace(), Workspace()
    a.job.name, b.job.name = "Older", "Newer"
    first = storage.write_recovery(a.job.id, "", a.recover_text())
    os.utime(first, (time.time() - 60, time.time() - 60))
    storage.write_recovery(b.job.id, "", b.recover_text())
    asked = []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes)
    win = _window(Workspace())
    offer_recovery(win, None)
    assert win.ws.job.name == "Newer" and win.ws.dirty
    assert "1 other recovered job" in asked[0]
    assert storage.pending_recoveries() == [first]       # offered next time
    _close(win, monkeypatch)


def test_inspector_never_wider_than_its_panel(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    _app()
    win = _window(_bracket())
    for op in win.ws.job.operations:
        win._ops_selected([op.id])
        _app().processEvents()
        need = win.inspector.widget().minimumSizeHint().width()
        assert need <= win.inspector.viewport().width(), op.name
    _close(win, monkeypatch)


def test_playback_steps_through_the_program_and_material_follows(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    pytest.importorskip("numpy")
    _app()
    ws = _bracket()
    ws.job.stock.enabled = True
    win = _window(ws)
    win.material.toggle.setChecked(True)
    win.material.pool.waitForDone(30000)
    for _ in range(20):
        _app().processEvents()
    bar = win.playback
    assert bar.timeline is not None and not bar.active
    assert win.viewport.playback is None
    bar.seek_occurrence(2)
    for _ in range(25):
        bar.step_fwd()
    assert bar.active and win.viewport.playback is not None
    assert win.material.follow is not None and not win.material.slider.isVisible()
    assert "Bearing pocket" in bar.info.text()
    z = win.viewport.material[0]
    bar.step_fwd()
    assert win.viewport.material[0] is not z          # a new picture, not the same array
    last = ws.job.operations[-1].id
    win._ops_selected([last])                         # picking a toolpath jumps to it
    oc = bar.timeline.occurrences[bar.current()[1].occ]
    assert oc.op_id == last
    bar.seek(bar.timeline.total)                      # the end: whole program again
    assert win.viewport.playback is None and win.material.follow is None
    _close(win, monkeypatch)


def test_first_shape_is_framed_once_it_has_a_size(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    _app()
    from convmill.app.workspace import Workspace
    win = _window(Workspace())
    win.add_feature("rectangle")                    # blank width and height
    win._show_paths()                               # drawn once while still blank
    f = win.ws.job.features[0]
    f.params.center_x, f.params.center_y = 20.0, 10.0   # far from the origin
    f.params.width, f.params.height = 8.0, 4.0
    win.edited()
    win._show_paths()
    vp = win.viewport
    a, b = vp.pt(16.0, 8.0), vp.pt(24.0, 12.0)
    assert 0 <= a.x() < b.x() <= vp.width() and 0 <= b.y() < a.y() <= vp.height()
    _close(win, monkeypatch)


def test_program_output_and_playback_follow_each_other(tmp_path, monkeypatch):
    """Jacob, 2026-12-20: bracket example, Generate, then playback."""
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    _app()
    from PyQt5.QtGui import QTextCursor
    from PyQt5.QtWidgets import QFileDialog, QMessageBox
    from convmill.app.workspace import Workspace
    win = _window(Workspace())
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Save)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (
        str(tmp_path / ("b.json" if "job" in a[1].lower() else "b.ngc")), ""))
    from PyQt5.QtTest import QTest

    def settle():
        for _ in range(3):
            QTest.qWait(200)                      # the replan timer, then the plan
            win.planner.wait(10000)
        _app().processEvents()
    win.open_example("bracket.json")
    settle()
    win.generate()
    settle()
    bar = win.playback
    assert bar.timeline is not None and bar.slider.isEnabled()
    bar.seek_occurrence(2)
    bar.step_fwd()
    assert bar.active and win.viewport.playback is not None
    sel = win.output_view.textCursor().selectedText()
    assert sel                                        # the toolpath's posted block (or line)
    # a click on a line of another toolpath's block jumps playback there
    entry = win.ws.job.generated["line_map"][-1]
    doc = win.output_view.document()
    cur = QTextCursor(doc.findBlockByNumber(int(entry["first_line"]) + 2))
    win.output_view.setTextCursor(cur)
    oc = bar.timeline.occurrences[bar.current()[1].occ]
    assert oc.op_id == entry["op_id"]
    _close(win, monkeypatch)


def test_toolbar_fits_1920_with_generate_visible(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    _app()
    from PyQt5.QtWidgets import QToolBar
    win = _window(_bracket())
    tb = win.findChildren(QToolBar)[0]
    assert tb.sizeHint().width() <= 1920 - 40          # room for one more menu
    btn = tb.widgetForAction(win.a_generate)
    assert btn is not None and btn.isVisible()
    assert btn.geometry().right() <= tb.width()
    _close(win, monkeypatch)


def test_title_shows_build_label_not_method(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    _app()
    from convmill import build_info
    win = _window(_bracket())
    try:
        title = win.windowTitle()
        assert "bound method" not in title
        if build_info():
            assert build_info() in title
        assert callable(win._build)
    finally:
        _close(win, monkeypatch)
