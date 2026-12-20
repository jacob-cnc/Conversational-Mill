"""Checked value suggestions beside the fields behind a finding
(convmill/assist/suggest.py, gui/field_suggest.py)."""

import os
import time

import pytest

from conftest import EXAMPLES
from convmill.app.workspace import Workspace
from convmill.assist import fixes as fixmod
from convmill.assist import suggest as S
from convmill.simulation import material
from convmill.tools.table import parse_table

pytestmark = pytest.mark.skipif(not material.available(), reason="needs numpy")


def _bracket():
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    with open(os.path.join(EXAMPLES, "tool.tbl")) as fh:
        ws.tools = parse_table(fh.read())
    return ws


def _high_stock(ws):
    """Stock 0.25 above the toolpaths' Surface Z 0: Retract 0.2 is inside it."""
    ws.job.stock.enabled = True
    ws.job.stock.top_z = 0.25
    return ws


def _checked(ws):
    plan, found = ws.check()
    return found, {(c.finding.code, c.finding.subject): c
                   for c in S.suggest(ws.job, ws.profile, ws.tools, plan, found)}


def test_retract_suggestion_is_checked_and_clears_the_finding():
    ws = _high_stock(_bracket())
    found, checked = _checked(ws)
    drill = checked[("rapid_in_stock", "op-drill")]
    (s,) = drill.suggestions
    assert s.path == ("heights", "retract", "value") and s.label == "Retract"
    assert s.value == pytest.approx(0.3) and s.current == pytest.approx(0.2)
    assert s.text("inch") == "0.3 in"
    before = {(f.code, f.subject) for f in found if f.severity == "error"}
    s.apply(ws.job)
    after = {(f.code, f.subject) for f in ws.check()[1] if f.severity == "error"}
    assert ("rapid_in_stock", "op-drill") not in after and after < before


def test_a_value_that_does_not_clear_it_is_not_offered():
    """Raising Retract on the spot drill still leaves its rapid down to
    Feed start inside the stock: nothing is offered and the note says what
    was tried."""
    ws = _high_stock(_bracket())
    _found, checked = _checked(ws)
    spot = checked[("rapid_in_stock", "op-spot")]
    assert spot.suggestions == [] and spot.tried == ["Retract"]
    assert "Retract" in spot.note()
    fx = fixmod.fixes_for(spot.finding, ws.job, ws.tools, ws.profile, checked=spot)
    assert [f.action for f in fx] == ["note"]


def test_toolpath_fault_gets_no_field():
    """A rapid below the surface that no height names (the adaptive linking
    bug in Jacob's Bearing pocket) is the toolpath's fault, not a setting."""
    ws = _bracket()
    c = material.Collision("rapid_in_stock", "op-pocket", "G54", 1.0, 1.1, -0.1375, 0.0)
    assert S._toolpath_fault(c, ws.job)
    c.param, c.value = "retract", 0.05
    assert not S._toolpath_fault(c, ws.job)
    assert S.Checked(None, toolpath=True).note().startswith("No setting causes this")


def test_retract_above_clearance_suggests_a_lower_retract():
    ws = _bracket()
    op = ws.job.operation("op-pocket")
    op.heights.retract.value = 1.0
    found, checked = _checked(ws)
    (s,) = checked[("heights", "op-pocket")].suggestions
    assert s.path == ("heights", "retract", "value") and s.value == pytest.approx(0.5)


def test_rpm_and_feed_suggestions_are_per_field():
    ws = _bracket()
    op = ws.job.operation("op-pocket")
    op.cutting.rpm = 30000
    op.cutting.feed_xy = 80
    op.cutting.feed_plunge = 90
    plan, found = ws.check()
    out = S.suggest(ws.job, ws.profile, ws.tools, plan, found)
    got = {(c.finding.code, s.path): s.value for c in out for s in c.suggestions
           if c.finding.subject == op.id}
    assert got[("rpm_range", ("cutting", "rpm"))] == 24000
    assert got[("feed_limit", ("cutting", "feed_xy"))] == ws.profile.max_feed
    assert got[("feed_limit", ("cutting", "feed_plunge"))] == ws.profile.max_feed


def test_pending_check_offers_no_unchecked_edit():
    ws = _bracket()
    ws.job.operation("op-pocket").cutting.rpm = 30000
    f = next(f for f in ws.check()[1] if f.code == "rpm_range")
    fx = fixmod.fixes_for(f, ws.job, ws.tools, ws.profile, checked=fixmod.PENDING)
    assert [x.action for x in fx] == ["note"]


def test_accept_button_beside_the_field(tmp_path, monkeypatch):
    pytest.importorskip("PyQt5")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    from PyQt5.QtWidgets import QApplication, QLineEdit, QMessageBox, QPushButton
    from convmill.gui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    ws = _high_stock(_bracket())
    win = MainWindow(ws)
    try:
        win.show()
        win._select_subject("op-drill")

        def wait(cond, secs=60):
            end = time.time() + secs
            while time.time() < end and not cond():
                app.processEvents()
                time.sleep(0.02)
            return cond()
        assert wait(lambda: win.field_suggest.checked)

        def button():
            return next((b for b in win.inspector.findChildren(QPushButton)
                         if b.property("inspectKey") == "suggest_heights_retract_value"
                         and not b.isHidden()), None)
        assert wait(lambda: button() is not None)
        b = button()
        assert b.text() == "Accept 0.3 in"
        edit = b.parentWidget().findChildren(QLineEdit)[0]        # same row as the field
        assert edit.property("inspectKey") == "value"
        b.click()
        assert ws.job.operation("op-drill").heights.retract.value == pytest.approx(0.3)
        win.undo()
        assert ws.job.operation("op-drill").heights.retract.value == pytest.approx(0.2)
    finally:
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
        win.close()
        win.deleteLater()
        app.processEvents()
