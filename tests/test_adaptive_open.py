"""Adaptive clearing that knows the stock and a previous tool: open sides
are entered from the air, nothing outside the stock is cut, rest machining
cuts only what the larger tool left, and open-side passes keep climbing."""

import math

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pyclipper")

from convmill.app import edits  # noqa: E402
from convmill.app.workspace import Workspace  # noqa: E402
from convmill.geometry import adaptive  # noqa: E402
from convmill.geometry import polygon as poly  # noqa: E402
from convmill.geometry.adaptive.check import sample_path  # noqa: E402
from convmill.geometry.adaptive.raster import Grid  # noqa: E402
from convmill.planning.moves import ArcMove, Feed  # noqa: E402

R = 0.125
P = adaptive.AdaptiveParams(tool_radius=R, load=0.12)


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


STOCK = poly.region([rect(0, 0, 2, 2)], [])


def replay(res, material, h=0.0025):
    """Cut ``material`` (a Region) along the passes and laps in order.
    Returns (climb length, conventional length, length cutting outside
    ``material``'s grown outline), from which side of each sample the
    material met the rim."""
    rings = list(material.rings())
    g = Grid.around(rings + [r for q in res.passes + res.laps if q.path
                             for r in [[s.start for s in q.path.segments]]], 2 * R, h)
    mat = g.fill(rings)
    a = np.linspace(0, 2 * math.pi, 96, endpoint=False)
    ca, sa = np.cos(a), np.sin(a)
    climb = conv = 0.0
    for q in res.passes + res.laps:
        if q.seed is not None:
            cx, cy, rh = q.seed
            g.stamp_disc(mat, cx, cy, R + rh)
            continue
        xy = np.vstack([[q.path.segments[0].start], sample_path(q.path, 0.004)])
        for (x0, y0), (x1, y1) in zip(xy, xy[1:]):
            hit = g.lookup(mat, x1 + (R - h) * ca, y1 + (R - h) * sa)
            if hit.sum() >= 4:
                mx, my = (ca * hit).sum(), (sa * hit).sum()
                c = (x1 - x0) * my - (y1 - y0) * mx
                d = math.hypot(x1 - x0, y1 - y0)
                if c < 0:
                    climb += d
                else:
                    conv += d
            g.stamp_disc(mat, x1, y1, R)
    return climb, conv


def cut_paths(res):
    return [q for q in res.passes + res.laps if q.path is not None]


def disc_outside(paths, stock):
    """Length of path whose tool disc lies wholly outside the stock."""
    grown = poly.offset(stock, R)
    out = 0.0
    for q in paths:
        xy = sample_path(q.path, 0.01)
        for x, y in xy:
            if not _inside(grown, x, y):
                out += 0.01
    return out


def _inside(reg, x, y):
    import pyclipper
    return any(pyclipper.PointInPolygon(poly._to([(x, y)])[0], poly._to(r)) != 0
               for r in reg.rings())


def test_open_side_is_entered_from_the_air_and_keeps_climbing():
    base = poly.region([rect(1.2, 0.5, 2.5, 1.5)], [])      # runs 0.5 in off the stock
    closed = adaptive.plan(base, P)
    res = adaptive.plan(base, P, STOCK)
    assert not any(q.seed for q in res.passes)            # no helix into the stock
    first = cut_paths(res)[0].path.segments[0].start
    assert first[0] > 2.0 + R - 1e-6                      # first plunge beside the stock
    assert res.air_starts > 0
    assert res.max_deg <= res.limit_deg + 5.0 and res.link_deg <= 5.0
    assert res.left_area < 0.01
    inside = poly.boolean(base, STOCK, "intersect")
    climb, conv = replay(res, inside)
    assert climb > 0.85 * (climb + conv), (climb, conv)
    # closed, the same pocket helixes in and cuts the overhang as if solid
    assert any(q.seed for q in closed.passes)
    assert sum(1 for q in closed.passes if q.path) < 2 * sum(1 for q in res.passes if q.path)


def test_boss_band_keeps_climbing_and_cuts_only_the_stock():
    outer = poly.region([rect(-0.4, -0.4, 2.4, 2.4)], [])
    boss = poly.region([rect(0.3, 0.3, 1.7, 1.7)], [])
    base = poly.boolean(outer, boss, "minus")
    res = adaptive.plan(base, P, STOCK)
    assert not any(q.seed for q in res.passes)
    assert res.max_deg <= res.limit_deg + 5.0 and res.link_deg <= 5.0
    climb, conv = replay(res, poly.boolean(STOCK, boss, "minus"))
    assert climb > 0.85 * (climb + conv), (climb, conv)
    # no lap runs round the outer edge of the region, which is all air
    for q in res.laps:
        xs = [s.start[0] for s in q.path.segments]
        assert max(xs) < 2.0 + 2 * R


def test_rest_cuts_only_the_corners_from_the_cleared_floor():
    base = poly.region([rect(0, 0, 1.5, 1.0)], [])
    prev = 0.25                                            # a 1/2 in tool went first
    cleared = poly.offset(poly.offset(base, -prev), prev)
    full = adaptive.plan(base, P)
    res = adaptive.plan(base, P, None, cleared)
    assert not any(q.seed for q in res.passes)
    assert res.max_deg <= res.limit_deg + 5.0 and res.link_deg <= 5.0
    length = sum(s.length for q in cut_paths(res) for s in q.path.segments)
    full_len = sum(s.length for q in cut_paths(full) for s in q.path.segments)
    assert length < 0.2 * full_len
    assert len(res.laps) == 4                              # one short lap per corner
    for q in res.laps:
        assert math.dist(q.path.segments[0].start, q.path.segments[-1].end) > 0.05
    assert res.lap_depth <= P.load * 2 * R + 1e-9


def _job(stock=True, bottom=-0.3):
    ws = Workspace()
    ws.load_tools("convmill/examples/tool.tbl")
    job = ws.job
    if stock:
        st = job.stock
        st.enabled, st.shape = True, "block"
        st.x_min, st.y_min, st.x_max, st.y_max, st.top_z, st.bottom_z = 0, 0, 2, 2, 0, -0.5
    rc = edits.add_feature(job, "rectangle", center_x=1.85, center_y=1.0, width=1.3,
                           height=1.0, corner_radius=0.0)
    op = edits.add_operation(job, "pocket", [rc.id])
    op.tool, op.heights.surface_z, op.heights.bottom_z = 1, 0.0, bottom
    op.cutting.feed_xy, op.cutting.feed_plunge, op.cutting.rpm = 30, 8, 18000
    op.params.strategy = "adaptive"
    return ws, op


def test_strategy_plunges_beside_the_stock_without_a_helix():
    ws, op = _job()
    plan, findings = ws.check()
    assert not plan.errors, plan.errors
    assert not [f for f in findings if f.severity == "error"], findings
    mv = plan.op_moves[op.id]
    assert not any(getattr(m, "purpose", "") == "ramp" for m in mv)
    assert any("outside the stock" in f.message for f in findings if f.code == "info")
    cut = [m for m in mv if isinstance(m, (Feed, ArcMove)) and m.purpose == "cut"]
    assert cut


def test_below_the_stock_bottom_is_a_closed_pocket():
    ws, op = _job(bottom=-0.6)
    plan, findings = ws.check()
    assert not plan.errors, plan.errors
    assert any(getattr(m, "purpose", "") == "ramp" for m in plan.op_moves[op.id])
    assert any("below the stock bottom" in f.message for f in findings)


def test_adaptive_rest_from_a_larger_tool():
    ws, op = _job(stock=False)
    op.params.rest_from = 0.5
    plan, findings = ws.check()
    assert not plan.errors, plan.errors
    assert any("previous tool cleared" in f.message for f in findings if f.code == "info")
    op.params.rest_from = 0.2                     # smaller than this tool
    plan, _ = ws.check()
    assert "previous tool" in str(plan.errors[op.id]).lower()


def _links(mv, z):
    """(stay-down feed links at z with their length, hops) in move order."""
    from convmill.planning.moves import Rapid
    feeds, hops = [], 0
    x = y = cz = None
    for i, m in enumerate(mv):
        if isinstance(m, Feed) and m.purpose == "link" and cz is not None and \
                abs(cz - z) < 1e-9 and m.x is not None and (m.z is None or abs(m.z - z) < 1e-9):
            feeds.append(math.dist((x, y), (m.x, m.y)))
        if (isinstance(m, Rapid) and m.z is not None and cz is not None and abs(cz - z) < 1e-9
                and m.z - z < 0.0051 and m.z > z):
            nxt = mv[i + 1]
            assert isinstance(nxt, Rapid) and nxt.z is None          # across, at the lift
            down = mv[i + 2]
            assert isinstance(down, Feed) and abs(down.z - z) < 1e-9
            hops += 1
        if getattr(m, "x", None) is not None:
            x, y = m.x, m.y
        if getattr(m, "z", None) is not None:
            cz = m.z
    return feeds, hops


def test_long_links_hop_by_the_link_lift_and_pass_the_material_check():
    """Jacob's case: across a 4 in pocket the tool feeds up to the max link,
    then lifts by the link lift (not to Feed start), rapids, feeds down."""
    ws = Workspace()
    ws.load_tools("convmill/examples/tool.tbl")
    job = ws.job
    st = job.stock
    st.enabled = True
    st.x_min, st.y_min, st.x_max, st.y_max, st.top_z, st.bottom_z = -0.5, -0.5, 4.5, 4.5, 0, -1
    rc = edits.add_feature(job, "rectangle", center_x=2, center_y=2, width=4, height=4,
                           corner_radius=0.25)
    op = edits.add_operation(job, "pocket", [rc.id])
    op.tool, op.heights.surface_z, op.heights.bottom_z = 1, 0.0, -0.3
    op.cutting.feed_xy, op.cutting.feed_plunge, op.cutting.rpm = 30, 8, 18000
    op.params.strategy = "adaptive"
    hops = {}
    for lm in (None, 0.05):
        op.params.link_max = lm
        plan, findings = ws.check()
        assert not plan.errors, plan.errors
        assert not [f for f in findings if f.code == "rapid_in_stock"], findings
        hops[lm] = _links(plan.op_moves[op.id], -0.3)[1]
    assert hops[None] > 0 and hops[0.05] > hops[None]


def test_bracket_bearing_pocket_adaptive_has_no_rapid_through_stock():
    """Jacob's Bracket OP1 (2026-12-20): adaptive Bearing pocket, 4 levels,
    wall allowance 0.005, stock simulated. Lifts between passes and the move
    to the wall finish rapided along the standing allowance."""
    ws = Workspace.open("convmill/examples/bracket.json")
    ws.load_tools("convmill/examples/tool.tbl")
    st = ws.job.stock
    st.enabled, st.shape = True, "block"
    st.x_min, st.y_min, st.x_max, st.y_max, st.top_z, st.bottom_z = -0.25, -0.25, 4.25, 3.25, 0, -0.5
    op = next(o for o in ws.job.operations if o.name == "Bearing pocket")
    op.params.strategy = "adaptive"
    plan, findings = ws.check()
    assert op.id not in plan.errors
    assert not [f for f in findings if f.code == "rapid_in_stock"], \
        [f.message for f in findings if f.code == "rapid_in_stock"]
    assert any(m.purpose == "wall_finish" for m in plan.op_moves[op.id] if isinstance(m, Feed))
