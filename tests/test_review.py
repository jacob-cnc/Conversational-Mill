"""Offline program review and hand editing (convmill/review, gui/program_review)."""

import os

import pytest

from convmill.review import ngc

HEAD = "G17 G90 G94 G40 G49 G80 G91.1\nG20\nG54\nT1 M6\nG43 H1\nS10000 M3\nG0 Z0.5\nX0 Y0\n"
LIM = ngc.Limits(max_feed=40, spindle_max=24000, rapid_feed=40, tools={1, 2})


def _codes(text, lim=LIM):
    return [f.code for f in ngc.read(text, lim).findings]


def _generated(tmp_path, units="inch"):
    from conftest import EXAMPLES
    from convmill.app.workspace import Workspace
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    ws.load_tools(os.path.join(EXAMPLES, "tool.tbl"))
    _plan, res = ws.post_program(units)
    return res.text


@pytest.mark.parametrize("units", ["inch", "mm"])
def test_generated_programs_read_clean(tmp_path, units):
    text = _generated(tmp_path, units)
    r = ngc.read(text, ngc.Limits(max_feed=40, spindle_max=24000, tools={1, 2, 4, 5, 6}))
    assert r.units == units
    assert [f for f in r.findings if f.severity != "info"] == []
    assert r.end_line and r.tools and r.segments
    x0, y0, z0, x1, y1, z1 = r.extents          # inch whatever the program units
    assert -0.6 < z0 < -0.5 and 4.0 < x1 < 4.2


def test_mm_and_inch_programs_draw_the_same_path(tmp_path):
    a = ngc.read(_generated(tmp_path, "inch"), LIM)
    b = ngc.read(_generated(tmp_path, "mm"), LIM)
    assert len(a.segments) == len(b.segments)
    assert all(abs(p - q) < 1e-3 for p, q in zip(a.extents, b.extents))


def test_hand_edit_mistakes_are_found():
    text = HEAD + "\n".join([
        "G1 Z-0.1",                                  # no feed yet
        "G1 X1 F60",                                 # above max feed
        "G2 X2 Y0 I0.4 J0",                          # end not on the circle
        "G3 X3 Y0",                                  # no centre
        "G0 X0 Y0 Z-0.2",                            # rapid through uncut stock
        "T7 M6",                                     # not in the table
        "G1 X1 F10",                                 # no G43 for T7
        "G5 X1",                                     # not a G-code
        "M2",
        "G0 X0",                                     # after the end
    ])
    codes = _codes(text)
    for code in ("no_feed", "feed_max", "arc_radius", "arc_center", "rapid_stock",
                 "tool_missing", "no_tlo:7", "unknown_g", "after_end"):
        assert code in codes, code


def test_rapid_inside_a_cleared_pocket_is_fine():
    text = HEAD + "G1 Z-0.2 F10\nG1 X1\nG1 X0\nG0 Z-0.1\nX0.5\nG0 Z0.5\nM5\nM2\n"
    assert "rapid_stock" not in _codes(text)
    text = HEAD + "G1 Z-0.2 F10\nG1 X1\nG1 X0\nG0 Z-0.1\nY0.6\nG0 Z0.5\nM5\nM2\n"
    assert "rapid_stock" in _codes(text)


def test_spindle_off_and_missing_end():
    text = HEAD.replace("S10000 M3", "S10000") + "G1 Z-0.1 F10\n"
    codes = _codes(text)
    assert "spindle_off" in codes and "no_end" in codes


def test_canned_cycle_draws_each_hole():
    text = HEAD + "G98 G81 X1 Y1 Z-0.3 R0.1 F5\nX2\nX3\nG80\nG0 Z0.5\nM5\nM2\n"
    r = ngc.read(text, LIM)
    plunges = [s for s in r.segments if s.kind == "plunge"]
    assert [p.points[0][0] for p in plunges] == [1, 2, 3]
    assert all(abs(p.points[-1][2] + 0.3) < 1e-9 for p in plunges)
    assert not [f for f in r.findings if f.severity == "error"]


def test_arc_by_radius_and_full_circle():
    text = HEAD + "G1 Z-0.1 F10\nG2 X1 Y0 R0.5\nG3 X1 Y0 I-0.5 J0\nG0 Z0.5\nM5\nM2\n"
    r = ngc.read(text, LIM)
    assert not [f for f in r.findings if f.severity == "error"]
    full = r.segments_at(len(HEAD.splitlines()) + 3)[0]
    xs = [p[0] for p in full.points]
    assert min(xs) < 0.01 and max(xs) == pytest.approx(1.0)


def test_changes_list_edits_by_line():
    a = "G0 X0\nG1 X1 F10\nG1 X2\nM2\n"
    b = "G0 X0\nG1 X1 F12\nG1 X2\nG1 X3\nM2\n"
    ch = ngc.changes(a, b)
    assert [c.tag for c in ch] == ["changed", "added"]
    assert ngc.changed_lines(ch) == {2, 4}


# -- the window --------------------------------------------------------------

pytest.importorskip("PyQt5")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _win(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    from test_gui_ux import _app, _bracket, _window
    app = _app()
    win = _window(_bracket())
    return app, win


def _close(win, monkeypatch):
    from test_gui_ux import _close as close
    rv = getattr(win, "_review_win", None)
    if rv is not None:
        rv.saved_text = rv.text()
        rv.close()
    close(win, monkeypatch)


def _set_line(rv, n, text):
    from PyQt5.QtGui import QTextCursor
    rv.code.go_to(n)
    c = rv.code.textCursor()
    c.select(QTextCursor.LineUnderCursor)
    c.insertText(text)
    rv.recheck()


def test_review_opens_offline_with_the_shown_program(tmp_path, monkeypatch):
    app, win = _win(tmp_path, monkeypatch)
    try:
        assert win.link is None or not win.link.connected      # no mill
        assert win.a_review.isEnabled()
        rv = win.review_program()                               # generates (no file) first
        assert rv is not None and rv.text() == win.output_view.toPlainText()
        assert not os.listdir(tmp_path) or not any(f.endswith(".ngc")
                                                   for f in os.listdir(tmp_path))
        assert rv.reading.counts()["error"] == 0
        assert win.review_program() is rv                       # one window, raised
        # an edit shows as a change and a finding, on the line
        line = next(i for i, t in enumerate(rv.text().splitlines(), 1) if t.startswith("G3 "))
        _set_line(rv, line, "G3 X9 Y9 I0.1 J0")
        assert rv.code.changed == {line} and line in rv.code.marks
        assert rv.dirty()
        assert any(rv.change_list.item(i).data(0x0100) == line
                   for i in range(rv.change_list.count()))
    finally:
        _close(win, monkeypatch)


def test_save_edited_refuses_the_jobs_program_and_writes_a_copy(tmp_path, monkeypatch):
    from PyQt5.QtWidgets import QMessageBox
    app, win = _win(tmp_path, monkeypatch)
    try:
        win.ws.path = str(tmp_path / "bracket.json")
        rv = win.review_program()
        told = []
        monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: told.append(a[2]))
        own = str(tmp_path / "bracket.ngc")
        assert rv.protected == os.path.abspath(own)
        assert rv.save_edited(own) is False and told and not os.path.exists(own)
        assert rv.default_save_path().endswith("bracket-edited.ngc")
        rv.find_bar.find_box.setText("F24")
        rv.find_bar.replace_box.setText("F20")
        assert rv.find_bar.replace_all() > 0
        rv.recheck()
        out = rv.default_save_path()
        assert rv.save_edited(out) is True
        text = open(out, encoding="utf-8").read()
        from convmill.gui.program_review import EDIT_MARK
        assert text.startswith(EDIT_MARK) and "F20" in text and "F24" not in text
        assert not rv.dirty()
    finally:
        _close(win, monkeypatch)


def test_toolbar_still_fits_with_edit_ngc(tmp_path, monkeypatch):
    from PyQt5.QtWidgets import QToolBar
    app, win = _win(tmp_path, monkeypatch)
    try:
        tb = win.findChildren(QToolBar)[0]
        assert win.edit_button.defaultAction() is win.a_review
        assert win.a_send in win.edit_button.menu().actions()      # Send to Edit kept
        assert tb.sizeHint().width() <= 1920
    finally:
        _close(win, monkeypatch)


def test_cli_review_exit_code(tmp_path, capsys):
    from conftest import EXAMPLES
    from convmill.cli import main
    good = tmp_path / "a.ngc"
    good.write_text(_generated(tmp_path))
    assert main(["review", str(good), "--tools", os.path.join(EXAMPLES, "tool.tbl")]) == 0
    bad = tmp_path / "b.ngc"
    bad.write_text(HEAD + "G2 X3 Y0\nM2\n")
    assert main(["review", str(bad)]) == 1
    assert "b.ngc:" in capsys.readouterr().out
