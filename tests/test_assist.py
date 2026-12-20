"""Hole wizard (convmill/assist/holes.py)."""

import os

import pytest

from conftest import EXAMPLES
from convmill.app.workspace import Workspace
from convmill.assist import hole_sizes, holes
from convmill.core.model import Job
from convmill.tools.table import parse_table


def tools():
    with open(os.path.join(EXAMPLES, "tool.tbl")) as fh:
        return parse_table(fh.read())


def feeds(job):
    for op in job.operations:
        if op.cutting is not None:
            op.cutting.feed_xy = op.cutting.feed_xy or 20.0
            op.cutting.feed_plunge = op.cutting.feed_plunge or 8.0
            op.cutting.rpm = op.cutting.rpm or 12000.0


def errors(ws):
    _plan, found = ws.check()
    return [f for f in found if f.severity == "error"]


def test_tapped_bolt_circle_picks_tools_and_depths():
    req = holes.HoleRequest(purpose="tapped", size="1/4-20", layout="bolt_circle",
                            bolt_circle=dict(center_x=2, center_y=1.5, diameter=2, count=4),
                            through=False, depth=0.375, chamfer=0.02)
    p = holes.plan(req, tools())
    assert p.ok
    kinds = [(s.kind, s.tool) for s in p.steps]
    assert kinds == [("drill", 4), ("drill", 2), ("thread_mill", 5)]
    spot, drill, thread = p.steps
    assert "edge chamfer" in spot.why                  # spot doubles as the chamfer
    assert thread.bottom_z == pytest.approx(-0.375)
    # The drill's full diameter clears the thread mill tip (OFS 0.015).
    tip = (0.201 / 2) / __import__("math").tan(__import__("math").radians(59))
    assert -(drill.bottom_z + tip) >= 0.375 + 0.015
    assert drill.params["cycle"] == "standard"       # 0.49 in < 3 x 0.201


def test_apply_makes_a_linked_pattern_and_valid_program(tmp_path):
    ws = Workspace(Job.new())
    ws.tools = tools()
    req = holes.HoleRequest(purpose="tapped", size="1/4-20", layout="bolt_circle",
                            bolt_circle=dict(center_x=2, center_y=1.5, diameter=2, count=4),
                            through=False, depth=0.375)
    p = holes.plan(req, ws.tools)
    got = holes.apply(ws.job, p, req, ws.tools)
    assert [f.kind for f in got.features] == ["circle", "pattern"]
    pat = got.features[1]
    assert all(op.feature_ids == [pat.id] for op in got.operations)
    assert got.group.members == [o.id for o in got.operations]
    feeds(ws.job)
    assert errors(ws) == []
    out = tmp_path / "holes.ngc"
    ws.generate(str(out), "inch")
    text = out.read_text()
    assert "G81" in text or "G82" in text
    assert text.count("G3") + text.count("G2") >= 4   # a helix per hole


def test_counterbore_point_list_uses_both_circle_sets():
    job = Job.new()
    req = holes.HoleRequest(purpose="counterbore", size="#10-32",
                            points=[(0.5, 0.5), (3.5, 0.5)], thickness=0.5)
    p = holes.plan(req, tools())
    assert p.cbore_diameter == pytest.approx(0.375)
    got = holes.apply(job, p, req, tools())
    cb = next(o for o in got.operations if o.name.endswith("counterbore"))
    dr = next(o for o in got.operations if o.name.endswith("drill"))
    assert len(cb.feature_ids) == 2 and len(dr.feature_ids) == 2
    assert {job.feature(f).params.diameter for f in cb.feature_ids} == {0.375}
    assert cb.heights.bottom_z == pytest.approx(-hole_sizes.get("#10-32").cbore_depth)
    assert cb.params.stepdown == pytest.approx(0.125)


def test_no_drill_bores_with_an_end_mill_and_skips_spot():
    req = holes.HoleRequest(purpose="plain", diameter=0.375, thickness=0.5)
    p = holes.plan(req, tools())
    assert [s.kind for s in p.steps] == ["pocket"]
    assert p.steps[0].tool == 1
    assert any("No spot drill" in n for n in p.notes)


def test_gaps_are_explained_not_guessed():
    req = holes.HoleRequest(purpose="countersink", size="#8-32", thickness=0.25)
    p = holes.plan(req, tools())
    csk = p.steps[-1]
    assert csk.tool is None and "82 deg" in csk.gap
    none = holes.plan(holes.HoleRequest(thickness=0.5), None)
    assert all(s.tool is None for s in none.steps)
    assert any("No tool table" in n for n in none.notes)


def test_feeds_copied_only_for_same_tool_and_kind():
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    ws.tools = tools()
    req = holes.HoleRequest(purpose="plain", diameter=0.201, thickness=0.5, spot=False)
    p = holes.plan(req, ws.tools)
    got = holes.apply(ws.job, p, req, ws.tools)
    src = next(o for o in ws.job.operations if o.kind == "drill" and o.tool == 2
               and o not in got.operations)
    assert got.operations[0].cutting.to_dict() == src.cutting.to_dict()
    req2 = holes.HoleRequest(purpose="plain", diameter=0.375, thickness=0.5)
    got2 = holes.apply(ws.job, holes.plan(req2, ws.tools), req2, ws.tools)
    bore = got2.operations[0]
    pockets_t1 = [o for o in ws.job.operations if o.kind == "pocket" and o.tool == 1
                  and o not in got2.operations]
    if not pockets_t1:
        assert bore.cutting.feed_xy is None


@pytest.mark.parametrize("req, msg", [
    (holes.HoleRequest(through=True, thickness=None), "thickness"),
    (holes.HoleRequest(through=False, depth=None), "depth"),
    (holes.HoleRequest(layout="bolt_circle", bolt_circle={}, thickness=0.5), "bolt circle"),
    (holes.HoleRequest(purpose="plain", thickness=0.5), "diameter"),
])
def test_missing_inputs_block_apply(req, msg):
    p = holes.plan(req, tools())
    assert not p.ok and any(msg in e for e in p.errors)
    with pytest.raises(ValueError):
        holes.apply(Job.new(), p, req)


def test_size_table_is_consistent():
    for s in hole_sizes.SIZES:
        assert s.tap_drill < s.major < s.close <= s.normal < s.cbore_dia
        assert s.csk_dia > s.normal


def test_wizard_dialog_creates_one_undo_step(tmp_path, monkeypatch):
    pytest.importorskip("PyQt5")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    from PyQt5.QtWidgets import QApplication, QDialog
    from convmill.gui import wizard_holes
    from convmill.gui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    ws.load_tools(os.path.join(EXAMPLES, "tool.tbl"))
    win = MainWindow(ws)
    grid = next(f for f in ws.job.features if f.kind == "grid")
    win.sel_features = [grid.id]
    before = len(ws.job.operations)

    def run(dlg):
        assert dlg.layout_box.currentData() == "grid"          # prefilled from selection
        dlg.purpose.setCurrentIndex(holes.PURPOSES.index("tapped"))
        dlg.through.setChecked(False)
        dlg.depth.setValue(0.375)
        app.processEvents()
        assert "T5" in dlg.review.toPlainText()
        return QDialog.Accepted
    monkeypatch.setattr(wizard_holes.HoleWizard, "exec_", run)
    win.hole_wizard()
    assert len(ws.job.operations) == before + 3
    win.undo()
    assert len(ws.job.operations) == before
