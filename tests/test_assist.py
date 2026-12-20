"""Hole wizard (convmill/assist/holes.py)."""

import os

import pytest

from conftest import EXAMPLES
from convmill.app.workspace import Workspace
from convmill.assist import hole_sizes, holes
from convmill.core.model import Job
from convmill.tools.table import parse_table


@pytest.fixture
def closing(monkeypatch):
    """Close every MainWindow a test opens before its QApplication can go
    (a window left alive can crash a later test during cleanup)."""
    pytest.importorskip("PyQt5")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5 import sip
    from PyQt5.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication([])   # held until the windows are gone
    opened = []
    yield opened.append
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    for win in opened:
        if sip.isdeleted(win):
            continue
        win.close()
        win.deleteLater()
    app.processEvents()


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


def test_wizard_dialog_creates_one_undo_step(tmp_path, monkeypatch, closing):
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
    closing(win)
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


# -- finding fixes -----------------------------------------------------------
from convmill.assist import fixes as fixmod  # noqa: E402
from convmill.validation.findings import Finding  # noqa: E402


def _bracket():
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    ws.tools = tools()
    return ws


def test_rpm_and_feed_fixes_state_and_apply_the_value():
    ws = _bracket()
    op = next(o for o in ws.job.operations if o.kind == "pocket")
    op.cutting.rpm = 30000
    op.cutting.feed_xy = 80
    _plan, found = ws.check()
    rpm = next(f for f in found if f.code == "rpm_range" and f.subject == op.id)
    fx = fixmod.fixes_for(rpm, ws.job, ws.tools, ws.profile)
    assert fx[0].label == "Set spindle to 24000 rpm"
    fx[0].apply(ws.job)
    feed = next(f for f in ws.check()[1] if f.code == "feed_limit" and f.subject == op.id)
    fixmod.fixes_for(feed, ws.job, ws.tools, ws.profile)[0].apply(ws.job)
    codes = {(f.code, f.subject) for f in ws.check()[1]}
    assert ("rpm_range", op.id) not in codes and ("feed_limit", op.id) not in codes


def test_full_depth_fix_sets_passes():
    ws = _bracket()
    op = next(o for o in ws.job.operations if o.kind == "pocket")
    op.params.stepdown = None
    op.heights.bottom_z = op.heights.surface_z - 1.0
    f = next(f for f in ws.check()[1] if f.code == "full_depth")
    fx = fixmod.fixes_for(f, ws.job, ws.tools, ws.profile)
    assert fx[0].action == "edit" and fx[1].field == "stepdown"
    fx[0].apply(ws.job)
    assert op.params.stepdown and op.params.stepdown <= 0.25


def test_residual_corners_offers_a_rest_toolpath():
    ws = _bracket()
    pocket = next(o for o in ws.job.operations if o.kind == "pocket" and o.tool == 1)
    feat = ws.job.feature(pocket.feature_ids[0])
    feat.params.corner_radius = 0.0625                 # T1 is R0.125, T3 is R0.0625
    f = next(f for f in ws.check()[1] if f.code == "residual_corners" and f.subject == pocket.id)
    fx = fixmod.fixes_for(f, ws.job, ws.tools, ws.profile)
    assert fx[0].label.startswith("Add rest toolpath with T3")
    n = len(ws.job.operations)
    fx[0].apply(ws.job)
    rest = ws.job.operations[ws.job.operations.index(pocket) + 1]
    assert len(ws.job.operations) == n + 1
    assert rest.tool == 3 and rest.params.rest_from == pytest.approx(0.25)


def test_window_and_focus_fixes():
    job = Job.new()
    assert fixmod.fixes_for(Finding("info", "no_tools", "x"), job)[0].target == "load_tools"
    from convmill.app import edits
    g = edits.add_feature(job, "grid")
    fx = fixmod.fixes_for(Finding("info", "unused_feature", "x", g.id), job)
    assert fx[0].target == "hole_wizard"
    op = edits.add_operation(job, "drill", [g.id])
    fx = fixmod.fixes_for(Finding("error", "incomplete", "needs tool", op.id), job)
    assert fx and fx[0].field == "tool"


def test_fix_buttons_follow_the_selection(tmp_path, monkeypatch, closing):
    pytest.importorskip("PyQt5")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    from PyQt5.QtWidgets import QApplication
    from convmill.gui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    ws = _bracket()
    op = next(o for o in ws.job.operations if o.kind == "pocket")
    op.cutting.rpm = 30000
    win = MainWindow(ws)
    closing(win)
    win.show()
    _plan, found = ws.check()
    win.findings_panel.fill(found)
    tree = win.findings_panel.tree
    row = next(i for i in range(tree.topLevelItemCount())
               if tree.topLevelItem(i).data(0, 256).code == "rpm_range")
    tree.setCurrentItem(tree.topLevelItem(row))
    app.processEvents()
    b = win.finding_fixes.buttons[0]
    assert b.isVisible() and "24000" in b.text()
    b.click()
    assert op.cutting.rpm == 24000
    win.undo()
    assert ws.job.operation(op.id).cutting.rpm == 30000


# -- setup sheet ---------------------------------------------------------------
from convmill.assist import setup_sheet  # noqa: E402


def test_setup_sheet_lists_datum_tools_order_and_open_items():
    ws = _bracket()
    ws.job.stock.enabled = True
    ws.job.name = "Bracket <OP1>"
    plan, found = ws.check()
    html = setup_sheet.render(ws.job, plan, found, ws.tools)
    assert "Bracket &lt;OP1&gt;" in html and "<OP1>" not in html      # escaped
    assert "X0 is 0.2500 in from the left edge" in html
    assert "Z0 is the top of the stock" in html
    rows = setup_sheet.tool_rows(ws.job, plan, ws.tools)
    t5 = next(r for r in rows if r[0] == 5)
    assert t5[3] == "0.4650 in"            # thread mill tip goes OFS below Bottom Z
    order = [r[1] for r in setup_sheet.sequence_rows(ws.job, plan)]
    assert order[0] == ws.job.operations[0].name
    pocket = next(o for o in ws.job.operations if o.kind == "pocket")
    pocket.cutting.rpm = 30000
    plan, found = ws.check()
    assert "Still open" in setup_sheet.render(ws.job, plan, found, ws.tools)


def test_sheet_cli(tmp_path):
    from convmill.cli import main
    out = tmp_path / "s.html"
    assert main(["sheet", os.path.join(EXAMPLES, "bracket.json"), "--tools",
                 os.path.join(EXAMPLES, "tool.tbl"), "--units", "mm", "-o", str(out)]) == 0
    assert "Units: mm" in out.read_text()


# -- starter jobs and help -----------------------------------------------------
from convmill.assist import help as helpmod, starters  # noqa: E402
from convmill.core import registry  # noqa: E402


@pytest.mark.parametrize("kind", ["plate", "pocket"])
def test_starters_make_a_valid_job(kind, tmp_path):
    s = starters.build(starters.StarterRequest(kind=kind), tools())
    assert s.ok and not s.gaps
    ws = Workspace(s.job)
    ws.tools = tools()
    feeds(ws.job)
    assert errors(ws) == []
    assert ws.job.stock.enabled and ws.job.stock.top_z == 0.0
    ws.generate(str(tmp_path / "s.ngc"), "inch")


def test_plate_skin_and_centre_origin():
    s = starters.build(starters.StarterRequest(kind="plate", origin="centre", skin=0.01), tools())
    st = s.job.stock
    assert st.x_min == -2.0 and st.x_max == 2.0
    outline = next(o for o in s.job.operations if o.kind == "profile")
    assert outline.heights.bottom_z == pytest.approx(-0.49)
    through = starters.build(starters.StarterRequest(kind="plate", skin=0.0), tools())
    cut = next(o for o in through.job.operations if o.kind == "profile")
    assert cut.heights.bottom_z < -0.5


def test_pocket_tool_fits_corners_or_says_so():
    s = starters.build(starters.StarterRequest(kind="pocket", pocket_radius=0.0625), tools())
    assert next(o for o in s.job.operations if o.kind == "pocket").tool == 3   # D0.125
    tight = starters.build(starters.StarterRequest(kind="pocket", pocket_radius=0.03), tools())
    assert any("corners" in g for g in tight.gaps)


def test_starter_input_errors():
    assert not starters.build(starters.StarterRequest(kind="pocket", pocket_depth=0.6)).ok
    assert not starters.build(starters.StarterRequest(kind="plate", margin=3.0)).ok


def test_help_covers_every_toolpath_kind():
    machining = [k.kind for k in registry.operation_kinds() if k.category == "machining"]
    assert set(machining) <= set(helpmod.kinds())
    for k in machining:
        qs = [q for q, _ in helpmod.topic(k)]
        assert qs[:5] == list(helpmod.QUESTIONS)
    assert "Spot mounting holes" in dict(helpmod.topic("drill"))["Example"]


def test_starter_and_help_dialogs(tmp_path, monkeypatch, closing):
    pytest.importorskip("PyQt5")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    from PyQt5.QtWidgets import QApplication, QDialog
    from convmill.gui import wizard_help, wizard_starter
    from convmill.gui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    ws = Workspace(Job.new())
    ws.tools = tools()
    win = MainWindow(ws)
    closing(win)

    def run(dlg):
        dlg.kind.setCurrentIndex(1)
        app.processEvents()
        assert "Pocket" in dlg.review.toPlainText()
        return QDialog.Accepted
    monkeypatch.setattr(wizard_starter.StarterWizard, "exec_", run)
    monkeypatch.setattr(win, "_confirm_discard", lambda: True)
    win.starter_job()
    assert [o.kind for o in win.ws.job.operations] == ["face", "pocket"]
    shown = []
    monkeypatch.setattr(wizard_help.HelpDialog, "exec_", lambda d: shown.append(
        d.text.toPlainText()) or 0)
    win.sel_ops = [win.ws.job.operations[1].id]
    win.toolpath_help()
    assert shown and "What goes wrong most often?" in shown[0] and "Pocket" in shown[0]


def test_generate_says_what_blocks_before_any_dialog(tmp_path, monkeypatch, closing):
    pytest.importorskip("PyQt5")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("CONVMILL_DATA", str(tmp_path))
    from PyQt5.QtWidgets import QApplication, QFileDialog, QMessageBox
    from convmill.gui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    ws = _bracket()
    pocket = next(o for o in ws.job.operations if o.kind == "pocket")
    pocket.tool = None
    win = MainWindow(ws)
    closing(win)
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: shown.append(a[2]))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: pytest.fail("asked to save"))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: pytest.fail("file dialog"))
    win.generate()
    app.processEvents()
    assert shown and "must be fixed" in shown[0]
    assert win.findings_panel.current().blocking
    assert any(b.isVisible() or b.text() for b in win.finding_fixes.buttons)
