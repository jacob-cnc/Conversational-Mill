"""Move-by-move playback timeline and the shaded stock picture."""

import math
import os

import pytest
from conftest import EXAMPLES

from convmill.app.workspace import Workspace
from convmill.simulation import playback


def _plan(stock=False):
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    ws.load_tools(os.path.join(EXAMPLES, "tool.tbl"))
    ws.job.stock.enabled = stock
    return ws, ws.plan()


def test_timeline_follows_the_program_in_order():
    ws, plan = _plan()
    tl = playback.build(plan, ws.profile.rapid_feed, 0.5, total=plan.seconds)
    assert tl.steps and math.isclose(tl.total, plan.seconds, rel_tol=1e-9)
    # contiguous in space and time
    for a, b in zip(tl.steps, tl.steps[1:]):
        assert a.p1 == b.p0 and math.isclose(a.t1, b.t0, abs_tol=1e-9)
    # every scheduled toolpath has its moves, in schedule order
    assert sorted(tl.occ_steps) == list(range(len(plan.occurrences)))
    starts = [tl.occurrence_start(k) for k in sorted(tl.occ_steps)
              if tl.occ_steps[k][1] > tl.occ_steps[k][0]]
    assert starts == sorted(starts)
    # the active tool carries across toolpaths that share it
    ops = {o.id: o for o in ws.job.operations}
    for k, oc in enumerate(plan.occurrences):
        if not ops[oc.op_id].is_event:
            assert tl.tools[k] == ops[oc.op_id].tool
    # position is continuous and ends at the last point
    assert tl.position(tl.total) == tl.steps[-1].p1
    mid = tl.steps[len(tl.steps) // 2]
    p = tl.position((mid.t0 + mid.t1) / 2)
    assert all(min(a, b) - 1e-9 <= c <= max(a, b) + 1e-9 for a, b, c in zip(mid.p0, mid.p1, p))


def test_material_part_way_through_a_toolpath():
    pytest.importorskip("numpy")
    from convmill.simulation import material as M
    ws, plan = _plan(stock=True)
    res = M.simulate(plan)
    tl = playback.build(plan, ws.profile.rapid_feed, 0.5)
    occ = next(k for k, oc in enumerate(plan.occurrences) if oc.op_id == ws.job.operations[2].id)
    a, b = tl.occ_steps[occ]
    steps = tl.steps[a:b]
    cache = {}
    bi, z_half = res.during(occ, steps, len(steps) // 2, 0.0, cache)
    _, z_end = res.during(occ, steps, len(steps), 0.0, cache)
    bi2, si = res.occ_snap[occ]
    after = res.blanks[bi2].snapshots[si].z
    before = res.blanks[bi2].snapshots[si - 1].z
    removed = lambda z: float((before - z).sum())
    assert 0 < removed(z_half) < removed(z_end)
    assert abs(removed(z_end) - removed(after)) <= 1e-3 * removed(after)


def test_stock_outlines_follow_the_cuts():
    np = pytest.importorskip("numpy")
    from convmill.simulation import material as M, surface as S
    ws, plan = _plan(stock=True)
    res = M.simulate(plan)
    b, g = res.blanks[0], res.grid
    surf = S.build(b.snapshots[-1].z, b.present, g)
    zs = [lv.z for lv in surf.levels]
    assert zs == sorted(zs) and len(zs) <= S.MAX_LEVELS
    assert abs(zs[-1] - g.top) < 1e-3                     # the uncut top is a level
    for lo, hi in zip(surf.levels, surf.levels[1:]):
        assert hi.below == lo.z                          # walls stack without gaps
    # the through bore is a hole (clockwise loop) in every level
    assert all(any(S._area(p) < 0 for p in lv.loops) for lv in surf.levels)
    # raw stock is one level with one counter-clockwise outline round the stock
    raw = S.build(None, b.present, g)
    assert len(raw.levels) == 1 and len(raw.levels[0].loops) == 1
    stock = float(b.present.sum()) * g.cell * g.cell
    assert abs(S._area(raw.levels[0].loops[0]) - stock) < 0.01 * stock


def test_traced_outline_is_sub_cell_accurate():
    np = pytest.importorskip("numpy")
    from convmill.simulation import surface as S
    from convmill.simulation.material import Grid
    n, cell = 80, 0.01
    g = Grid(0.0, 0.0, cell, n, n, 0.0, -1.0)
    xs = (np.arange(n) + 0.5) * cell
    X, Y = np.meshgrid(xs, xs)
    z = np.where((X - 0.4) ** 2 + (Y - 0.4) ** 2 <= 0.25 ** 2, -0.5, 0.0).astype(np.float32)
    surf = S.build(z, np.ones((n, n), bool), g)
    assert [round(lv.z, 4) for lv in surf.levels] == [-0.5, 0.0]
    hole = [p for p in surf.levels[1].loops if S._area(p) < 0]
    assert len(hole) == 1
    r = np.hypot(hole[0][:, 0] - 0.4, hole[0][:, 1] - 0.4)
    assert abs(r.mean() - 0.25) < cell / 2 and r.max() - r.min() < 1.5 * cell


def test_stock_picture_shows_walls_in_iso():
    pytest.importorskip("numpy")
    pytest.importorskip("PyQt5")
    from PyQt5.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])  # noqa: F841
    from convmill.gui import material_paint as MP
    from convmill.simulation import material as M, surface as S
    ws, plan = _plan(stock=True)
    res = M.simulate(plan)
    b, g = res.blanks[0], res.grid
    surf = S.build(b.snapshots[-1].z, b.present, g)
    cx, cy = (g.x0 + g.nx * g.cell / 2), (g.y0 + g.ny * g.cell / 2)
    top = MP.image(surf, 400, 300, 0, 90, 70, (cx, cy))
    iso = MP.image(surf, 400, 300, -35, 32, 70, (0.9, 0.2))

    def alpha(img, x, y):
        return img.pixelColor(x, y).alpha()
    # the through bore leaves a hole in the top view at the part centre
    assert alpha(top, 200, 150) == 0 and alpha(top, 200, 60) > 0
    assert any(alpha(iso, x, y) for x in range(0, 400, 10) for y in range(0, 300, 10))
    # raw stock draws too (z None), and HiDPI screens get a full-size image
    raw = MP.image(S.build(None, b.present, g), 200, 150, -35, 32, 35, (0.9, 0.2), dpr=2.0)
    assert (raw.width(), raw.height()) == (400, 300) and raw.devicePixelRatio() == 2.0
    assert alpha(raw, 200, 150) > 0


def test_stock_from_geometry_fits_the_drawn_parts():
    from convmill.app import edits
    from convmill.core.model import Job
    job = Job.new()
    assert not edits.fit_stock(job)                      # nothing drawn yet
    f = edits.add_feature(job, "rectangle")
    f.params.width, f.params.height = 2.0, 1.0           # centred on 0, 0
    op = edits.add_operation(job, "pocket", [f.id])
    op.heights.surface_z = 0.1
    assert edits.fit_stock(job)
    st = job.stock
    assert st.enabled and st.shape == "block"
    assert (round(st.x_min, 6), round(st.x_max, 6)) == (-1.1, 1.1)
    assert (round(st.y_min, 6), round(st.y_max, 6)) == (-0.6, 0.6)
    assert st.top_z == 0.1 and st.bottom_z < st.top_z


def test_stock_collisions_name_the_height_to_raise():
    pytest.importorskip("numpy")
    from convmill.simulation import material as M
    ws, plan = _plan(stock=False)
    assert M.stock_collisions(plan) == []              # stock off: nothing simulated
    assert getattr(plan, "material_result", None) is None
    ws, plan = _plan(stock=True)
    assert M.stock_collisions(plan) == []              # the bracket is clean
    assert plan.material_result is not None            # kept for the GUI
    # Stock 0.15 thicker than programmed: retracts at 0.2 above Z0 are fine,
    # but the spot drill's feed start (0.05) is now inside the material.
    ws.job.stock.top_z = 0.15
    plan = ws.plan()
    hits = M.stock_collisions(plan)
    assert hits and all(h.kind == "rapid_in_stock" for h in hits)
    first = hits[0]
    assert first.param in ("surface_z", "feed_start", "retract", "clearance_z")
    assert first.value is not None and first.value >= 0.15 - 1e-6
    assert "Z0.15" in first.fix or "0.1500" in first.fix
    # one entry per toolpath and problem, naming every blank it happens on
    keys = [(h.op_id, h.param) for h in hits]
    assert len(keys) == len(set(keys))
    assert all(h.work_offsets == ["G54", "G55"] for h in hits)
    # stock above Clearance Z: the fix is Clearance Z
    ws.job.stock.top_z = 0.6
    hits = M.stock_collisions(ws.plan())
    assert any(h.param == "clearance_z" and h.value >= 0.65 - 1e-9 for h in hits)
