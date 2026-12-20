"""Tool geometry against the cut (planning/toolcheck.py) and drill depth reference."""

import os

import pytest

from conftest import EXAMPLES
from convmill.app.workspace import Workspace
from convmill.planning.moves import DrillCycle
from convmill.planning.toolcheck import point_length
from convmill.tools.contract import make_record


def bracket(**tools):
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    ws.load_tools(os.path.join(EXAMPLES, "tool.tbl"))
    for number, comment in tools.items():
        n = int(number[1:])
        old = ws.tools.get(n)
        ws.tools.tools[n] = make_record(n, old.diameter, old.length, comment)
    return ws


def op(ws, name):
    return next(o for o in ws.job.operations if o.name == name)


def codes(ws, name):
    _, findings = ws.check()
    oid = op(ws, name).id
    return {f.code: f for f in findings if f.subject == oid}


def test_point_length_from_the_tagged_angle():
    d = make_record(2, 0.201, 1.0, "[DRILL A=118]")
    assert point_length(d) == pytest.approx(0.0604, abs=1e-4)
    assert point_length(make_record(2, 0.201, 1.0, "jobber drill")) == 0.0   # untagged


def test_flute_length_per_pass_is_an_error():
    ws = bracket(T1="[FLAT FL=0.0500 N=3] stubby")
    found = codes(ws, "Bearing pocket")
    assert found["flute_length"].severity == "error"
    assert "per pass" in found["flute_length"].message


def test_wall_deeper_than_flutes_warns_about_the_shank():
    ws = bracket(T1="[FLAT FL=0.3000 N=3] short")
    found = codes(ws, "Cut out plate")
    assert found["flute_length"].severity == "warning"
    assert "shank" in found["flute_length"].message
    assert "flute_length" not in codes(ws, "Bearing pocket")      # 0.25 deep: fine


def test_drill_cannot_cut_a_pocket():
    ws = bracket()
    op(ws, "Bearing pocket").tool = 2
    op(ws, "Bearing pocket").tool_seen = None
    assert codes(ws, "Bearing pocket")["tool_kind"].severity == "error"


def test_ball_and_bull_ends_explain_the_floor():
    ws = bracket(T1="[BALL FL=0.7500 N=2] ball")
    assert codes(ws, "Bearing pocket")["ball_floor"].severity == "warning"
    ws = bracket(T1="[BULL CR=0.0300 FL=0.7500 N=3] bull")
    assert "R0.0300" in codes(ws, "Bearing pocket")["corner_fillet"].message


def test_drill_depth_info_and_full_diameter_reference():
    ws = bracket()
    drill = op(ws, "Drill mounting holes")
    assert "tip reaches Z-0.5500" in codes(ws, "Drill mounting holes")["drill_depth"].message
    drill.params.depth_ref = "full_diameter"
    plan = ws.plan()
    cycle = next(m for m in plan.op_moves[drill.id] if isinstance(m, DrillCycle))
    assert cycle.z == pytest.approx(-0.55 - point_length(ws.tools.get(2)))
    assert "full 0.2010 in diameter to Z-0.5500" in \
        codes(ws, "Drill mounting holes")["drill_depth"].message


def test_full_diameter_needs_the_point_angle():
    ws = bracket(T2="#7 jobber (untagged)")
    op(ws, "Drill mounting holes").params.depth_ref = "full_diameter"
    plan = ws.plan()
    assert plan.errors[op(ws, "Drill mounting holes").id].code == "tool_fields"


def test_spot_reports_its_surface_diameter():
    ws = bracket()
    msg = codes(ws, "Spot mounting holes")["drill_depth"].message
    assert "0.1200 in diameter spot" in msg
    assert "hole_size" not in codes(ws, "Spot mounting holes")     # spotting a bore is fine


def test_drilling_a_drawn_circle_of_another_size_warns():
    ws = bracket()
    drill = op(ws, "Drill mounting holes")
    drill.feature_ids = ["f-holes", "f-bore"]
    assert codes(ws, "Drill mounting holes")["hole_size"].severity == "warning"


def test_wide_helix_leaves_a_core():
    ws = bracket()
    op(ws, "Bearing pocket").params.helix_diameter = 0.3
    assert "helix_core" in codes(ws, "Bearing pocket")


def test_stock_collisions_block_output(monkeypatch):
    import sys
    import types
    from dataclasses import dataclass, field

    @dataclass
    class Hit:
        kind: str
        op_id: str
        work_offset: str
        fix: str
        work_offsets: list = field(default_factory=list)

    ws = bracket()
    pocket = op(ws, "Bearing pocket")
    fake = types.ModuleType("convmill.simulation.material")
    fake.stock_collisions = lambda plan, clearance=None: [
        Hit("rapid_in_stock", pocket.id, "G54", "Bearing pocket: Set Surface Z to 0.1500",
            ["G54", "G55"])]
    monkeypatch.setitem(sys.modules, "convmill.simulation.material", fake)
    _, findings = ws.check()
    assert not [f for f in findings if f.code == "rapid_in_stock"]     # stock off: no check
    ws.job.stock.enabled = True
    _, findings = ws.check()
    hit = next(f for f in findings if f.code == "rapid_in_stock")
    assert hit.blocking and hit.subject == pocket.id
    assert "Set Surface Z to 0.1500 (G54, G55)" in hit.message


def test_profile_tabs_lift_over_the_bridges(tmp_path):
    from convmill.planning.moves import ArcMove, Feed
    ws = bracket()
    cut = op(ws, "Cut out plate")
    cut.params.tabs, cut.params.tab_width, cut.params.tab_height = 4, 0.25, 0.03
    plan = ws.plan()
    assert not plan.errors
    moves = plan.op_moves[cut.id]
    top = cut.heights.bottom_z + 0.03
    z, ups = None, 0
    for m in moves:
        if isinstance(m, (Feed, ArcMove)) and m.z is not None:
            if m.purpose == "tab" and z is not None and z < top - 1e-9 and abs(m.z - top) < 1e-9:
                ups += 1
            z = m.z
    deepest = sum(1 for m in moves if isinstance(m, Feed) and m.purpose == "plunge"
                  and abs(m.z - cut.heights.bottom_z) < 1e-9)
    assert deepest and ups == 4 * deepest
    # nothing below the tab top inside a tab span
    z, x, y = None, None, None
    for m in moves:
        if isinstance(m, (Feed, ArcMove)):
            moved_xy = (m.x, m.y) != (x, y)
            if m.purpose == "tab" and moved_xy:
                assert z >= top - 1e-9                      # crossing a tab, never below it
            x, y, z = m.x, m.y, (z if m.z is None else m.z)
    text = ws.generate(str(tmp_path / "t.ngc"), "inch").text
    assert "; over tab" in text and "Tabs: 4 x 0.25 wide, 0.03 high (top Z-0.49)" in text


def test_tabs_that_do_not_fit_are_refused():
    ws = bracket()
    cut = op(ws, "Cut out plate")
    cut.params.tabs, cut.params.tab_width = 40, 0.5
    assert ws.plan().errors[cut.id].code == "tabs"
    cut.params.tabs, cut.params.tab_width, cut.params.tab_height = 2, 0.25, 0.6
    assert ws.plan().errors[cut.id].code == "tabs"


@pytest.mark.parametrize("tabs_on", [False, True])
def test_profile_ramp_entry_stays_in_the_cut(tabs_on):
    from convmill.planning.moves import ArcMove, Feed
    ws = bracket()
    cut = op(ws, "Cut out plate")
    cut.params.entry, cut.params.entry_angle = "ramp", 3.0
    cut.params.finish_pass = False
    if tabs_on:
        cut.params.tabs = 4
    moves = ws.plan().op_moves[cut.id]
    z, lowest, drops = None, 0.0, []
    for m in moves:
        if isinstance(m, (Feed, ArcMove)) and m.z is not None:
            if m.purpose == "ramp" and z is not None and m.z < z - 1e-9:
                drops.append(m)
            z = m.z
            lowest = min(lowest, z)
    assert drops and lowest == pytest.approx(cut.heights.bottom_z)
    ramps = [m for m in moves if getattr(m, "purpose", "") == "ramp" and isinstance(m, Feed)
             and m.x is not None]
    # no straight plunge inside the ramped levels; tabs keep the bottom plunge loop
    plunges = [m for m in moves if isinstance(m, Feed) and m.purpose == "plunge"
               and m.z < -1e-9]
    assert len(plunges) == (1 if tabs_on else 0)
    assert ramps


def test_inside_arcs_keep_the_edge_at_the_programmed_feed():
    from convmill.geometry.path import Arc
    from convmill.planning.builder import EDGE_FEED_MIN, edge_feed
    from convmill.planning.moves import ArcMove
    ccw = Arc(0, 0, 0.25, 0.0, 1.0)
    assert edge_feed(ccw, 24, 0.125, True) == pytest.approx(24 * 0.25 / 0.375, abs=1e-3)
    assert edge_feed(ccw, 24, 0.125, False) == 24                 # convex: unchanged
    assert edge_feed(Arc(0, 0, 0.01, 0, 1), 24, 0.125, True) == pytest.approx(24 * EDGE_FEED_MIN)
    ws = bracket()
    plan = ws.plan()
    feed = op(ws, "Bearing pocket").cutting.feed_xy
    pocket_arcs = [m for m in plan.op_moves[op(ws, "Bearing pocket").id]
                   if isinstance(m, ArcMove) and m.purpose in ("cut", "wall_finish")]
    assert pocket_arcs and all(m.feed <= feed for m in pocket_arcs)
    assert any(m.feed < feed for m in pocket_arcs)
    cut = op(ws, "Cut out plate")                                # outside: convex corners
    assert all(m.feed == cut.cutting.feed_xy for m in plan.op_moves[cut.id]
               if isinstance(m, ArcMove) and m.purpose == "cut")


def test_deep_hole_without_pecking_suggests_a_peck():
    ws = bracket()
    drill = op(ws, "Drill mounting holes")
    drill.params.cycle = "standard"
    drill.heights.bottom_z = -0.8                                  # about 4 diameters
    ws.job.material = "mild_steel"
    found = codes(ws, "Drill mounting holes")
    assert "deep_hole" in found and "0.1005 in" in found["deep_hole"].message
    drill.params.cycle, drill.params.peck_depth = "peck", 0.5
    assert "peck_depth" in codes(ws, "Drill mounting holes")
