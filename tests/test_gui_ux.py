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
    asked = []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: asked.append(a[1]) or QMessageBox.Discard)
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *a, **k: asked.append(a[1]) or ("", ""))
    from PyQt5.QtTest import QTest

    def settle():
        for _ in range(3):
            QTest.qWait(200)                      # the replan timer, then the plan
            win.planner.wait(10000)
        _app().processEvents()
    win.open_example("bracket.json")
    settle()
    asked.clear()
    win.generate()                    # Jacob: Generate asks nothing and writes nothing
    settle()
    assert asked == [] and list(tmp_path.glob("*.ngc")) == []
    assert win.output_view.toPlainText().startswith("%") or win.output_view.toPlainText()
    bar = win.playback
    assert bar.timeline is not None and bar.slider.isEnabled()
    bar.seek_occurrence(2)
    bar.step_fwd()
    assert bar.active and win.viewport.playback is not None
    sel = win.output_view.textCursor().selectedText()
    assert sel                                        # the toolpath's posted block (or line)
    # a click on a line of another toolpath's block jumps playback there
    entry = win._output_current()["line_map"][-1]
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
    # The whole bar fits a 1920 px screen. CI's Linux fonts run ~5% wider
    # than Windows Segoe UI, so this is the strict case.
    assert tb.sizeHint().width() <= 1920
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


def _saving_window(tmp_path, monkeypatch, answers):
    """A bracket window whose Save dialogs answer from `answers` (title ->
    path); returns (win, asked titles)."""
    from PyQt5.QtWidgets import QFileDialog, QMessageBox
    from PyQt5.QtTest import QTest
    from convmill.app.workspace import Workspace
    asked = []
    win = _window(Workspace())
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: asked.append(("warn", a[2])))

    def dialog(*a, **k):
        asked.append(a[1])
        for key, path in answers.items():
            if a[1].startswith(key):
                return (str(path) if path else "", "")
        return ("", "")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", dialog)
    win.open_example("bracket.json")
    for _ in range(3):
        QTest.qWait(200)
        win.planner.wait(10000)
    _app().processEvents()
    return win, asked


def test_save_writes_job_and_program_and_overwrites(tmp_path, monkeypatch):
    """Jacob, 2026-12-20: Save writes the .ngc and .json, over the old ones."""
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path / "data"))
    _app()
    job, ngc = tmp_path / "b.json", tmp_path / "b.ngc"
    win, asked = _saving_window(tmp_path, monkeypatch,
                                {"Save job as": job, "Save program as": ngc})
    assert win.save_job()                            # first Save of a draft = Save As
    assert asked == ["Save job as", "Save program as (inch)"]
    assert job.exists() and ngc.exists()
    first = ngc.read_text()
    assert win.ws.job.generated["path"] == str(ngc) and not win.ws.dirty
    # Save again with nothing changed: no dialog, program left as it is
    asked.clear()
    stamp = ngc.stat().st_mtime_ns
    assert win.save_job() and asked == [] and ngc.stat().st_mtime_ns == stamp
    # edit, Save: both overwritten without a question
    ngc.write_text(first + "; hand edit\n")
    win.ws.job.name = "Bracket renamed"
    win.edited()
    assert win.save_job() and asked == []
    text = ngc.read_text()
    assert "hand edit" not in text and text != first
    assert '"Bracket renamed"' in job.read_text()
    _close(win, monkeypatch)


def test_save_as_takes_separate_job_and_program_names(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path / "data"))
    _app()
    job, ngc = tmp_path / "jobs" / "plate.json", tmp_path / "progs" / "O1001.ngc"
    job.parent.mkdir()
    ngc.parent.mkdir()
    win, asked = _saving_window(tmp_path, monkeypatch,
                                {"Save job as": job, "Save program as": ngc})
    assert win.save_job_as()
    assert job.exists() and ngc.exists()
    assert not (tmp_path / "jobs" / "plate.ngc").exists()
    # later Saves keep writing the program where Save As put it
    asked.clear()
    win.ws.job.name = "Plate 2"
    win.edited()
    assert win.save_job() and asked == []
    assert "Plate 2" in ngc.read_text()
    # cancelling the program dialog saves the job only
    job2 = tmp_path / "jobs" / "only.json"
    win2_answers = {"Save job as": job2, "Save program as": None}
    monkeypatch.setattr("PyQt5.QtWidgets.QFileDialog.getSaveFileName",
                        lambda *a, **k: (str(win2_answers[next(
                            k2 for k2 in win2_answers if a[1].startswith(k2))] or ""), ""))
    assert win.save_job_as()
    assert job2.exists() and not (tmp_path / "jobs" / "only.ngc").exists()
    _close(win, monkeypatch)


def test_reopened_job_plans_with_its_tool_table(tmp_path, monkeypatch):
    """Jacob, 2026-12-20: the saved bracket reopened after a restart had no
    tool table, so nothing planned and playback stayed greyed out."""
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path / "data"))
    _app()
    from PyQt5.QtTest import QTest
    from convmill.app.workspace import Workspace
    job, ngc = tmp_path / "b.json", tmp_path / "b.ngc"
    win, _asked = _saving_window(tmp_path, monkeypatch,
                                 {"Save job as": job, "Save program as": ngc})
    assert win.save_job_as()
    _close(win, monkeypatch)
    # a fresh start: no tools carried over, no remembered "Tool table..."
    win = _window(Workspace())
    win.settings.remove("tool_table")
    win.ws.tools = None
    win.open_job(str(job))
    for _ in range(3):
        QTest.qWait(200)
        win.planner.wait(10000)
    _app().processEvents()
    assert win.ws.tools is not None
    assert win.playback.b_play.isEnabled() and win.playback.timeline.steps
    _close(win, monkeypatch)


def test_playback_says_why_when_no_tool_table(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    _app()
    from PyQt5.QtTest import QTest
    ws = _bracket()
    ws.tools = None
    for op in ws.job.operations:
        op.tool_seen = None
    win = _window(ws)
    for _ in range(3):
        QTest.qWait(200)
        win.planner.wait(10000)
    _app().processEvents()
    assert not win.playback.b_play.isEnabled()
    assert "tool table" in win.playback.info.text()
    _close(win, monkeypatch)


def test_bracket_saved_before_the_fix_still_finds_the_example_tools(tmp_path, monkeypatch):
    """Jacob's Bracket OP1.json was saved without a remembered tool table."""
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    _app()
    import json
    from PyQt5.QtTest import QTest
    from conftest import EXAMPLES
    from convmill.app.workspace import Workspace
    data = json.load(open(os.path.join(EXAMPLES, "bracket.json"), encoding="utf-8"))
    data.setdefault("ui", {}).pop("tool_table", None)
    for op in data.get("operations", []):
        op.pop("tool_seen", None)
    path = tmp_path / "Bracket OP1.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    from PyQt5.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    win = _window(Workspace())
    win.settings.remove("tool_table")
    win.ws.tools = None
    win.open_job(str(path))
    for _ in range(3):
        QTest.qWait(200)
        win.planner.wait(10000)
    _app().processEvents()
    assert win.ws.tools is not None and win.playback.b_play.isEnabled()
    _close(win, monkeypatch)


def test_a_copied_job_saves_its_program_next_to_the_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path / "data"))
    _app()
    import shutil
    job, ngc = tmp_path / "b.json", tmp_path / "b.ngc"
    win, _asked = _saving_window(tmp_path, monkeypatch,
                                 {"Save job as": job, "Save program as": ngc})
    assert win.save_job_as()
    (tmp_path / "copy").mkdir()
    shutil.copy(job, tmp_path / "copy" / "b.json")
    before = ngc.read_text()
    win.open_job(str(tmp_path / "copy" / "b.json"))
    win.ws.job.name = "Copied"
    win.edited()
    assert win.save_job()
    assert (tmp_path / "copy" / "b.ngc").exists() and ngc.read_text() == before
    _close(win, monkeypatch)


def test_save_state_indicator(tmp_path, monkeypatch):
    """Jacob, 2026-12-20: a simple indicator of the program's save state."""
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path / "data"))
    _app()
    job, ngc = tmp_path / "b.json", tmp_path / "b.ngc"
    win, _asked = _saving_window(tmp_path, monkeypatch,
                                 {"Save job as": job, "Save program as": ngc})
    assert win.save_state() == "unsaved" and "Not saved" in win.status_saved.text()
    assert win.save_job_as()
    assert win.save_state() == "saved" and "b.ngc" in win.status_saved.text()
    ngc.write_text("; edited by hand\n")
    win._title()
    assert win.save_state() == "job_only"
    win.ws.job.name = "Changed"
    win.edited()
    assert win.save_state() == "unsaved"
    _close(win, monkeypatch)


def test_playback_passes_tool_changes_quickly_with_a_note(tmp_path, monkeypatch):
    """Jacob, 2026-12-20: no tool change animation, a small note is fine."""
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    _app()
    from convmill.gui.playback_bar import PAUSE_WALL_S, pause_note
    win = _window(_bracket())
    bar = win.playback
    tl = bar.timeline
    i = next(k for k, s in enumerate(tl.steps) if s.kind == "tool_change")
    s = tl.steps[i]
    assert pause_note(tl, s).startswith("Tool change")
    bar.seek(s.t0 + 1e-6)
    bar.speed.setCurrentIndex(0)                      # slowest speed
    bar._clock.start()
    import time
    time.sleep(PAUSE_WALL_S * 1.2)
    bar._tick()
    assert bar.t >= s.t1 - 1e-6                       # through the change already
    _close(win, monkeypatch)


def test_ticking_material_without_stock_fits_one(tmp_path, monkeypatch):
    """The bracket example has no stock: ticking Material used to show only
    'No stock defined'. It now fits a block around the geometry."""
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    _app()
    win = _window(_bracket())
    assert not win.ws.job.stock.enabled
    win.material.toggle.setChecked(True)
    assert win.ws.job.stock.enabled and win.ws.can_undo
    _close(win, monkeypatch)


def test_material_see_through_slider(tmp_path, monkeypatch):
    """Jacob, 2026-12-20: a slider for material transparency, to judge holes."""
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    pytest.importorskip("numpy")
    _app()
    ws = _bracket()
    ws.job.stock.enabled = True
    win = _window(ws)
    bar = win.material
    assert not bar.see.isVisibleTo(win)              # only with Material ticked
    bar.toggle.setChecked(True)
    bar.pool.waitForDone(30000)
    for _ in range(20):
        _app().processEvents()
    assert bar.see.isVisibleTo(win)
    win.viewport.set_view("iso")
    solid = win.viewport.grab().toImage()
    bar.see.setValue(70)
    assert win.viewport.transparency == 70
    assert int(win.settings.value("material_transparency")) == 70
    clear = win.viewport.grab().toImage()
    assert solid != clear
    from convmill.gui.viewport import MATERIAL_TRANSPARENCY
    bar.see.setValue(MATERIAL_TRANSPARENCY)          # leave the setting as it was
    _close(win, monkeypatch)


def test_a_job_with_no_known_table_gets_the_standard_one(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    _app()
    table = pytest.importorskip("convmill.tools.table")
    if not hasattr(table, "standard_table_path"):
        pytest.skip("standard tool table not in this build")
    from convmill.app.workspace import Workspace
    win = _window(Workspace())
    win.settings.remove("tool_table")
    ws = Workspace(profiles=win.ws.profiles)
    win.load_job_tools(ws)
    assert ws.tools is not None and ws.tools.source == table.standard_table_path()
    win._adopt(ws)
    assert "touch off" in win.status_units.text()
    _close(win, monkeypatch)
