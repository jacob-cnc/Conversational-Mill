"""Light checks of the shared contracts (kept small on purpose)."""

import json
import os

import pytest

from conftest import EXAMPLES
from convmill.app.workspace import OutputConflict, Workspace
from convmill.core.model import Job, Operation, Placement
from convmill.core.persistence import job_from_data
from convmill.planning.schedule import schedule
from convmill.tools.contract import EXPLICIT, INVALID, UNTAGGED, parse_tag


def bracket():
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    ws.load_tools(os.path.join(EXAMPLES, "tool.tbl"))
    return ws


def test_job_round_trip_keeps_unknown_data():
    with open(os.path.join(EXAMPLES, "bracket-partial.json")) as fh:
        data = json.load(fh)
    data["future_field"] = {"x": 1}
    data["operations"][0]["params"]["future_param"] = 3
    data["operations"].append({"id": "op-x", "kind": "engrave_v9", "params": {"a": 1}})
    job, report = job_from_data(data)
    again = job.to_dict()
    assert again["future_field"] == {"x": 1}
    assert again["operations"][0]["params"]["future_param"] == 3
    assert again["operations"][-1]["params"] == {"a": 1}
    assert any("engrave_v9" in n for n in report.notes)
    # incomplete values survive
    assert again["operations"][1]["heights"]["bottom_z"] is None


def test_newer_schema_opens_read_only():
    job = Job.new().to_dict()
    job["schema_version"] = 99
    _, report = job_from_data(job)
    assert report.read_only


@pytest.mark.parametrize("comment,status", [
    ("[BULL CR=0.0300 N=4] 3/8", EXPLICIT),
    ("[BULL CR=1.2.3] bad", INVALID),            # review G2: never silently zeroed
    ("[BULL] no radius", INVALID),
    ("[THREAD A=60 ROWS=1 TL=0.03]", EXPLICIT),
    ("[THREAD A=60 ROWS=3 TL=0.15]", INVALID),   # multi-form needs its pitch
    ("[FLAT XX=1]", INVALID),
    ("[CHAMFER V=1 A=90 TD=0.02]", EXPLICIT),    # tag version 1
    ("[CHAMFER V=2 A=90]", INVALID),             # unknown version: whole tag invalid
    ("1/4 ball nose", UNTAGGED),
])
def test_tool_tags_are_strict(comment, status):
    assert parse_tag(comment)[0] == status


def test_bracket_generates_native_cycles_and_restart_map(tmp_path):
    ws = bracket()
    plan, findings = ws.check()
    assert plan.complete and not [f for f in findings if f.blocking]
    out = tmp_path / "b.ngc"
    res = ws.generate(str(out), "inch")
    text = out.read_text()
    assert "G98 G83" in text and "G98 G82" in text and text.rstrip().endswith("M2")
    assert "G3 " in text and "T5 M6" in text
    assert res.text == text
    gen = ws.job.generated
    assert gen["output_digest"] and gen["line_map"] and gen["restart_candidates"]
    lines = text.splitlines()
    first = gen["line_map"][0]
    assert "TOOLPATH 01" in "\n".join(lines[first["first_line"] - 1:first["last_line"]])


def test_expanded_drilling_when_cycles_are_off(tmp_path):
    ws = bracket()
    prof = ws.profile.duplicate("No cycles")
    prof.output.native_cycles = False
    ws.profiles.profiles[prof.id] = prof
    ws.job.profile_id = prof.id
    res = ws.generate(str(tmp_path / "x.ngc"), "mm")
    code = "\n".join(l for l in res.text.splitlines() if not l.startswith(";"))
    assert "G83" not in code and "G82" not in code and "G4 P0.2" in code
    assert "G21" in res.text


def test_modified_output_is_not_replaced(tmp_path):
    ws = bracket()
    out = tmp_path / "b.ngc"
    ws.generate(str(out), "inch")
    ws.generate(str(out), "inch")                 # unchanged file: fine
    out.write_text(out.read_text() + "; hand edit\n")
    with pytest.raises(OutputConflict):
        ws.generate(str(out), "inch")


def test_schedule_counts_and_by_tool_grouping():
    job = Job.new()
    job.placements = [Placement(id=f"p{i}", work_offset=w)
                      for i, w in enumerate(("G54", "G55", "G56", "G57"))]
    for name, tool in (("A", 1), ("B", 1), ("C", 2)):
        o = Operation.new("drill", name)
        o.id, o.tool = name, tool
        job.operations.append(o)
    for mode in ("by_blank", "by_operation", "by_tool"):
        job.order_mode = mode
        assert len(schedule(job)) == 12
    job.operations.insert(1, Operation.new("profile", "D"))
    job.operations[1].tool, job.operations[1].id = 2, "D"
    pause = Operation.new("pause", "Inspect")
    pause.id = "P"
    job.operations.insert(3, pause)               # barrier between B and C
    job.order_mode = "by_tool"
    seq = [oc.op_id for oc in schedule(job)]
    # A, B (T1) then D (T2) before the barrier; C after it
    assert seq.index("P") > max(i for i, x in enumerate(seq) if x in ("A", "B", "D"))
    assert min(i for i, x in enumerate(seq) if x == "C") > seq.index("P")


def test_duplicate_patterns_add_copies_to_operations():
    from convmill.app import edits
    from convmill.geometry import transform as T
    from convmill.geometry.features import points_of
    ws = bracket()
    job = ws.job
    holes = next(f for f in job.features if f.kind in ("points", "bolt_circle", "grid"))
    users = job.users_of(holes.id)
    before = points_of(holes)
    copies = edits.pattern_feature(job, holes.id, [T.mirror_about_y(0.0)], "mirror")
    assert all(copies[0].id in op.feature_ids for op in users)
    mirrored = sorted((round(x, 9), round(y, 9)) for x, y in points_of(copies[0]))
    assert mirrored == sorted((round(-x, 9), round(y, 9)) for x, y in before)
    grid = edits.pattern_feature(job, holes.id, T.grid(2, 2, 1.0, 1.0), "grid", add_to_ops=False)
    assert len(grid) == 3 and not any(c.id in users[0].feature_ids for c in grid)
    plan, _ = ws.check()
    assert plan.op_moves                                  # still plans with the extra copies


def test_linked_pattern_edits_as_one_and_posts_a_parameter_subroutine(tmp_path):
    from convmill.app import edits
    ws = bracket()
    job = ws.job
    pocket = next(o for o in job.operations if o.kind == "pocket")
    src = pocket.feature_ids[0]
    pat = edits.make_pattern(job, src, layout="linear", count=3, spacing_x=0.0, spacing_y=-3.0)
    assert pocket.feature_ids == [pat.id]
    assert not ws.profile.output.subroutines        # opt-in (Q8 default: inline)
    ws.profile.output.subroutines = True
    plan, findings = ws.check()
    assert not plan.errors
    for f in findings:
        if f.severity == "approval":
            ws.accept(f)
    text = ws.generate(str(tmp_path / "p.ngc"), "inch").text
    assert text.count("o100 sub") == 1 and "o100 call [0] [-6]" in text
    assert "o100 call [0] [0]" in text              # both arguments always explicit (Codex R23)
    assert "X[#1+" in text and "Y[#2+" in text
    job.feature(src).params.width += 0.25          # edit the source: every instance follows
    plan2, _ = ws.check()
    ids = {f.id for f in plan2.contexts[pocket.id].features}
    assert {f"{pat.id}~1", f"{pat.id}~3"} <= ids
    ws.profile.output.subroutines = False          # default: inline instances
    plan3, _ = ws.check()
    from convmill.posts.linuxcnc import LinuxCNCPost
    inline = LinuxCNCPost().encode(plan3, "inch").text
    assert " sub" not in inline and inline.count("pattern instance") == 6


def test_scaled_duplicate_scales_every_size():
    import math
    from convmill.core.model import Feature
    from convmill.geometry import transform as T
    from convmill.geometry.contour import segment_from_dict
    r = Feature.new("rectangle", "R", center_x=1, center_y=1, width=2, height=4,
                    corner_radius=0.25)
    g = T.transform_feature(r, T.scaled(1.5, 1, 1))           # about its own centre
    p = g.params
    assert (p.center_x, p.center_y, p.width, p.height, p.corner_radius) == \
        (1, 1, 3.0, 6.0, 0.375)
    segs = [{"t": "L", "x0": 0, "y0": 0, "x1": 2, "y1": 0},
            {"t": "A", "cx": 2, "cy": 1, "r": 1, "a0": -math.pi / 2, "sweep": math.pi},
            {"t": "L", "x0": 2, "y0": 2, "x1": 0, "y1": 2},
            {"t": "L", "x0": 0, "y0": 2, "x1": 0, "y1": 0}]
    c = Feature.new("contour", "C", closed=True, segments=segs)
    t = T.scaled(0.5).then(T.Xform(3, 0, 30, True))
    ss = [segment_from_dict(d) for d in T.transform_feature(c, t).params.segments]
    assert ss[1].r == 0.5
    assert max(math.dist(ss[i].end, ss[(i + 1) % 4].start) for i in range(4)) < 1e-12


def test_circular_pattern_size_puts_every_instance_on_the_circle():
    import math
    from convmill.app import edits
    from convmill.core.model import Feature
    from convmill.geometry import pattern
    ws = bracket()
    job = ws.job
    c = Feature.new("circle", "Hole", center_x=1.0, center_y=0.0, diameter=0.25)
    job.features.append(c)
    pat = edits.make_pattern(job, c.id, False, layout="circular", count=4, center_x=0.0,
                             center_y=0.0, size_as="diameter", size=3.0, start_angle=90.0)
    centres = [(round(f.params.center_x, 9), round(f.params.center_y, 9))
               for f in pattern.instances(job, pat)]
    assert centres == [(0.0, 1.5), (-1.5, 0.0), (0.0, -1.5), (1.5, 0.0)]
    pat.params.size_as, pat.params.size, pat.params.start_angle = "radius", None, None
    first = pattern.instances(job, pat)[0].params       # blank: where the source is
    assert math.isclose(first.center_x, 1.0) and abs(first.center_y) < 1e-12


def test_material_simulation_cuts_and_flags_rapids_through_stock():
    import pytest
    from convmill.simulation import material as M
    if not M.available():
        pytest.skip("numpy not installed")
    ws = bracket()
    plan, _ = ws.check()
    assert not M.simulate(plan).blanks                          # no stock: unavailable
    ws.job.stock.enabled = True
    plan, _ = ws.check()
    res = M.simulate(plan, ws.job.clearance_z)
    assert len(res.blanks) == 2 and not res.not_simulated
    pocket = next(o for o in ws.job.operations if o.name == "Bearing pocket")
    step = 1 + [s.op_id for s in res.blanks[0].snapshots].index(pocket.id)
    x, y = 2.0, 1.5 + 0.6                                       # inside the pocket, off the bore
    assert res.remaining(0, 0, x, y) == 0.0
    assert abs(res.remaining(0, step, x, y) - pocket.heights.bottom_z) < 1e-3
    assert not any(b.rapids_in_material for b in res.blanks)
    ws.job.clearance_z = -0.05                                  # travel inside the stock
    plan, _ = ws.check()
    assert any(b.rapids_in_material for b in M.simulate(plan, -0.05).blanks)


def test_bulk_edit_feeds_percent_and_z_shift_is_one_undo_step():
    from convmill.app import edits
    ws = bracket()
    job = ws.job
    ops = [o for o in job.operations if not o.is_event and o.heights.bottom_z is not None
           and o.cutting.feed_xy is not None][:3]
    before = [(o.cutting.feed_xy, o.heights.bottom_z) for o in ops]
    ops[2].cutting.feed_xy = None                           # blank: skipped, not guessed
    ws.checkpoint()
    changed, skipped = edits.bulk_edit(job, [o.id for o in ops],
                                       [("feed_xy", "percent", 50.0), ("rpm", "set", 12000.0),
                                        ("bottom_z", "shift", -0.01)])
    assert len(changed) == 3 and [n for n, _ in skipped] == [ops[2].name]
    assert ops[0].cutting.feed_xy == before[0][0] * 0.5 and ops[2].cutting.feed_xy is None
    assert all(o.cutting.rpm == 12000.0 for o in ops)
    assert abs(ops[1].heights.bottom_z - (before[1][1] - 0.01)) < 1e-12
    assert ws.undo()
    restored = [ws.job.operation(o.id) for o in ops]
    assert [o.cutting.feed_xy for o in restored[:2]] == [b[0] for b in before[:2]]
    assert restored[1].heights.bottom_z == before[1][1]


def test_operation_template_round_trip_carries_settings_not_dimensions(tmp_path):
    from convmill.app import templates
    ws = bracket()
    job = ws.job
    thread = next(o for o in job.operations if o.kind == "thread_mill")
    store = templates.TemplateStore(str(tmp_path / "t"))
    store.save(templates.from_operation(thread, "1/4-20 internal"))
    assert store.names() == ["1/4-20 internal"]
    t = store.get("1/4-20 internal")
    assert "pitch" not in t["params"] and "major_diameter" not in t["params"]
    holes = [f.id for f in job.features if f.kind in ("points", "bolt_circle", "grid")][:1]
    op = templates.apply(job, t, holes)
    assert op.kind == "thread_mill" and op.tool == thread.tool and op.feature_ids == holes
    assert op.cutting.to_dict() == thread.cutting.to_dict()
    assert op.heights.surface_z is None and op.heights.bottom_z is None
    assert op.params.pitch is None and op.params.form_angle == thread.params.form_angle
    assert store.delete("1/4-20 internal") and not store.names()


def test_append_job_reuses_equal_geometry_and_skips_equal_operations():
    from convmill.core.model import Job
    from convmill.exchange.append import append_job
    ws, other = bracket(), bracket()
    job = ws.job
    nf, no = len(job.features), len(job.operations)
    rep = append_job(job, other.job)                        # the same job: nothing new
    assert (len(job.features), len(job.operations)) == (nf, no)
    assert rep.features_reused == nf and len(rep.operations_skipped) == no
    pocket = next(o for o in other.job.operations if o.name == "Bearing pocket")
    pocket.cutting.feed_xy = (pocket.cutting.feed_xy or 10) * 2   # a variant: appended
    rep = append_job(job, other.job)
    added = job.operation(rep.operations_added[0])
    assert len(rep.operations_added) == 1 and added.name == "Bearing pocket (2)"
    assert added.feature_ids == next(o for o in job.operations
                                     if o.name == "Bearing pocket").feature_ids
    empty = Job.new("E")
    rep = append_job(empty, other.job)
    assert len(empty.features) == nf and len(empty.operations) == no
    ids = {f.id for f in empty.features}
    assert all(set(o.feature_ids) <= ids for o in empty.operations)


def test_locked_group_runs_together_in_every_order_mode():
    from convmill.app import edits
    from convmill.planning.schedule import schedule
    ws = bracket()
    job = ws.job
    ops = [o for o in job.operations if not o.is_event]
    t1 = [o for o in ops if o.tool == ops[2].tool]           # e.g. pocket, bore, cut-out on T1
    other = next(o for o in ops if o.tool != t1[0].tool and
                 job.operations.index(o) > job.operations.index(t1[0]))
    g = edits.make_group(job, [t1[0].id, other.id], "Pocket then other", lock=True)
    for mode in ("by_blank", "by_operation", "by_tool"):
        job.order_mode = mode
        occ = schedule(job)
        for pid in {o.placement_id for o in occ}:
            seq = [o.op_id for o in occ if o.placement_id == pid]
            i = seq.index(t1[0].id)
            assert seq[i + 1] == other.id, mode
    g.enabled = False                                         # suppressed group
    assert all(o.op_id not in g.members for o in schedule(job))
    edits.delete_operation(job, other.id)
    assert job.groups[0].members == [t1[0].id]


def test_material_simulation_flags_cuts_into_a_fixture():
    import pytest
    from convmill.core.model import Fixture
    from convmill.simulation import material as M
    if not M.available():
        pytest.skip("numpy not installed")
    ws = bracket()
    ws.job.stock.enabled = True
    # a clamp right on the cut-out path, at the left edge of the plate
    ws.job.fixtures.append(Fixture(name="Left clamp", x_min=-0.6, x_max=0.1, y_min=1.2,
                                   y_max=1.8, top_z=0.3, bottom_z=-0.5))
    ws.job.fixtures.append(Fixture(name="Far clamp", x_min=8, x_max=9, y_min=8, y_max=9,
                                   top_z=0.3, bottom_z=-0.5))
    plan, _ = ws.check()
    res = M.simulate(plan, ws.job.clearance_z)
    hits = {(h[1]) for b in res.blanks for h in b.fixture_hits}
    assert hits == {"Left clamp"}
    assert res.blanks[0].present.sum() < res.blanks[0].present.size   # grid grew past stock


def test_doctor_reports_python_and_fonts():
    from convmill.runtime import OK, run_checks
    checks = {c.name: c for c in run_checks(gui=False)}
    assert checks["Python"].status == OK
    assert checks["Engraving fonts"].status == OK


def test_extract_finish_splits_the_wall_pass_into_its_own_operation():
    from convmill.app import edits
    from convmill.planning.moves import WALL, CUT, Feed
    ws = bracket()
    job = ws.job
    op = next(o for o in job.operations if o.kind == "pocket")
    p = op.params
    p.wall_allowance, p.wall_finish = 0.01, True
    p.wall_override.feed_mode, p.wall_override.feed_percent = "percent", 50.0
    plan, _ = ws.check()
    before = [(m.x, m.y, m.z) for m in plan.op_moves[op.id]
              if isinstance(m, Feed) and m.purpose == WALL]
    assert before and edits.finishes_of(op) == ["wall"]
    new = edits.extract_finish(job, op.id, "wall")
    assert job.operations.index(new) == job.operations.index(op) + 1
    assert new.feature_ids == op.feature_ids and new.params.wall_allowance == 0.01
    assert new.cutting.feed_xy == op.cutting.feed_xy * 0.5
    assert edits.finishes_of(op) == [] and edits.finishes_of(new) == []
    plan, _ = ws.check()
    assert not plan.errors, plan.errors
    rough = [m for m in plan.op_moves[op.id] if isinstance(m, Feed)]
    fin = [m for m in plan.op_moves[new.id] if isinstance(m, Feed)]
    assert not any(m.purpose == WALL for m in rough)
    assert not any(m.purpose == CUT for m in fin)
    after = [(m.x, m.y, m.z) for m in fin if m.purpose == WALL]
    assert after[:-1] == before[:-1]                # the same lap (it then steps back off the wall)
    assert all(m.feed == new.cutting.feed_xy for m in fin if m.purpose == WALL)


def test_change_all_scope_by_tool_and_kind():
    from convmill.app import edits
    job = bracket().job
    drill = next(o for o in job.operations if o.kind == "drill")
    by_kind = edits.like_operations(job, drill.id, "kind")
    assert drill.id in by_kind and all(job.operation(i).kind == "drill" for i in by_kind)
    by_tool = edits.like_operations(job, drill.id, "tool")
    assert all(job.operation(i).tool == drill.tool for i in by_tool)


def test_material_region_query_reports_depth_and_cleared_share():
    import pytest
    from convmill.simulation import material as M
    if not M.available():
        pytest.skip("numpy not installed")
    ws = bracket()
    ws.job.stock.enabled = True
    plan, _ = ws.check()
    res = M.simulate(plan, ws.job.clearance_z)
    pocket = next(o for o in ws.job.operations if o.name == "Bearing pocket")
    step = 1 + [s.op_id for s in res.blanks[0].snapshots].index(pocket.id)
    raw = res.region(0, 0, 1.98, 2.08, 2.02, 2.12)
    assert raw.cut_area == 0 and raw.removed == 0 and raw.stock_area > 0
    after = res.region(0, step, 1.98, 2.08, 2.02, 2.12, target_z=pocket.heights.bottom_z)
    assert abs(after.min_z - pocket.heights.bottom_z) < 1e-3
    assert after.below_target > 0.99 and after.removed > 0 and not after.unknown
    assert res.region(0, step, 50, 50, 51, 51).stock_area == 0        # off the stock


def test_stock_outline_extrudes_a_closed_shape():
    import math
    import pytest
    from convmill.app import edits
    from convmill.simulation import material as M
    if not M.available():
        pytest.skip("numpy not installed")
    ws = bracket()
    job = ws.job
    disc = edits.add_feature(job, "circle", center_x=2.0, center_y=1.5, diameter=5.0)
    edits.use_as_stock_outline(job, disc.id)
    assert (job.stock.x_min, job.stock.x_max) == pytest.approx((-0.5, 4.5), abs=1e-3)
    plan, _ = ws.check()
    res = M.simulate(plan, job.clearance_z)
    assert res.blanks, res.notes
    g, present = res.grid, res.blanks[0].present
    area = float(present.sum()) * g.cell ** 2
    assert area == pytest.approx(math.pi * 2.5 ** 2, rel=0.01)
    assert res.remaining(0, 0, 4.4, 2.9) is None              # box corner, outside the disc
    with pytest.raises(ValueError):
        edits.use_as_stock_outline(job, next(f.id for f in job.features if f.kind == "grid"))


def test_p4_sequencing_exit_case():
    """P4 exit: A/B on T1 and C on T2 over four offsets give exactly 12
    pairs in each mode; D on T1 needs reorder approval; a locked group, an
    inspection barrier and serial assignments behave and stay stable."""
    from convmill.app import edits
    from convmill.planning.pipeline import serial_assignments
    ws = Workspace()
    ws.load_tools(os.path.join(EXAMPLES, "tool.tbl"))
    job = ws.job
    while len(job.active_placements()) < 4:
        edits.add_placement(job)
    holes = edits.add_feature(job, "points", points=[[0.5, 0.5], [1.0, 0.5]])
    ops = {}
    for name, tool in (("A", 1), ("B", 1), ("C", 2)):
        op = edits.add_operation(job, "drill", [holes.id])
        op.name, op.tool = name, tool
        op.heights.surface_z, op.heights.bottom_z = 0.0, -0.1
        op.cutting.feed_plunge, op.cutting.rpm = 5.0, 3000.0
        ws.record_tool(op)
        ops[name] = op

    def names(mode):
        job.order_mode = mode
        return [(job.operation(oc.op_id).name, oc.work_offset) for oc in schedule(job)]
    for mode in ("by_blank", "by_operation", "by_tool"):
        pairs = names(mode)
        assert len(pairs) == 12 and len(set(pairs)) == 12, mode
    assert [n for n, _ in names("by_tool")] == ["A", "B"] * 4 + ["C"] * 4

    d = edits.add_operation(job, "drill", [holes.id], after=ops["C"].id)   # D on T1 after C
    d.name, d.tool = "D", 1
    d.heights.surface_z, d.heights.bottom_z = 0.0, -0.05
    d.cutting.feed_plunge, d.cutting.rpm = 5.0, 3000.0
    ws.record_tool(d)
    job.order_mode = "by_tool"
    _, findings = ws.check()
    assert any(f.code == "reorder" and not f.accepted for f in findings)

    g = edits.make_group(job, [ops["C"].id, d.id], "C then D", lock=True)
    order = [n for n, _ in names("by_tool")]
    for i in range(len(order) - 1):                       # D always right after C
        if order[i] == "C":
            assert order[i + 1] == "D"
    edits.ungroup(job, g.id)

    stop = edits.add_operation(job, "pause", after=ops["B"].id)           # inspection barrier
    stop.name = "Inspect"
    order = [n for n, _ in names("by_tool")]
    last_before = max(i for i, n in enumerate(order) if n in ("A", "B"))
    first_after = min(i for i, n in enumerate(order) if n in ("C", "D"))
    assert all(n == "Inspect" for n in order[last_before + 1:first_after])

    text = edits.add_feature(job, "text", text="{SN}", height=0.1, x=0.2, y=1.0)
    text.params.serial.enabled = True
    e = edits.add_operation(job, "engrave", [text.id])
    e.tool, e.heights.surface_z, e.heights.bottom_z = 3, 0.0, -0.005
    e.cutting.feed_xy, e.cutting.feed_plunge, e.cutting.rpm = 10.0, 5.0, 18000.0
    ws.record_tool(e)
    seen = []
    for mode in ("by_blank", "by_operation", "by_tool"):
        job.order_mode = mode
        plan, _ = ws.check()
        seen.append(serial_assignments(plan)[e.id])
    assert seen[0] == seen[1] == seen[2]                  # same blank, same number
    assert [t for _, (t,) in seen[0]] == ["001", "002", "003", "004"]


def test_operation_table_sets_scales_shifts_and_skips():
    from convmill.app import op_table as T
    ws = bracket()
    job = ws.job
    mach = [o for o in job.operations if not o.is_event]
    event = next(o for o in job.operations if o.is_event)
    feeds = {o.id: o.cutting.feed_xy for o in mach}
    cells = [(o.id, "feed_xy") for o in mach] + [(event.id, "feed_xy")]
    changed, skipped = T.apply(job, cells, "50%", "inch")
    assert any(event.name in s for s in skipped)
    for o in mach:
        if feeds[o.id] is not None:
            assert o.cutting.feed_xy == pytest.approx(feeds[o.id] * 0.5)
    z = {o.id: o.heights.bottom_z for o in mach}
    T.apply(job, [(o.id, "bottom_z") for o in mach], "-=1.27", "mm")       # 0.05 in deeper
    for o in mach:
        if z[o.id] is not None:
            assert o.heights.bottom_z == pytest.approx(z[o.id] - 0.05)
    T.apply(job, [(mach[0].id, "surface_z")], "2.54", "mm")
    assert mach[0].heights.surface_z == pytest.approx(0.1)
    assert T.text_of(T.BY_KEY["surface_z"], mach[0], "mm") == "2.5400"
    with pytest.raises(T.EntryError):
        T.apply(job, [(mach[0].id, "rpm")], "fast", "inch")
    with pytest.raises(T.EntryError):
        T.apply(job, [(mach[0].id, "name")], "  ", "inch")
    _, skipped = T.apply(job, [(mach[0].id, "rpm")], "-5", "inch")
    assert skipped                                         # never negative
