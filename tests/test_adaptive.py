"""Adaptive clearing (docs/adaptive-design.md): engagement limit, containment,
links and output. Small pockets keep the reference engine quick."""

import math

import pytest

np = pytest.importorskip("numpy")
pyclipper = pytest.importorskip("pyclipper")

from convmill.app import edits  # noqa: E402
from convmill.app.workspace import Workspace  # noqa: E402
from convmill.geometry import adaptive  # noqa: E402
from convmill.geometry import polygon as poly  # noqa: E402
from convmill.geometry.adaptive.check import sample_path  # noqa: E402
from convmill.geometry.adaptive.fit import fit  # noqa: E402
from convmill.geometry.path import Arc, Line  # noqa: E402
from convmill.planning.moves import ArcMove, Feed  # noqa: E402

R = 0.125


def square(s, x0=0.0, y0=0.0):
    return [(x0, y0), (x0 + s, y0), (x0 + s, y0 + s), (x0, y0 + s)]


def outside(paths, region, tol=1e-4):
    """Total length of the sampled paths lying outside ``region`` grown by tol."""
    grown = poly.offset(region, tol)
    pc = pyclipper.Pyclipper()
    for points in paths:
        pc.AddPath(poly._to([tuple(q) for q in points]), pyclipper.PT_SUBJECT, False)
    for ring in grown.rings():
        pc.AddPath(poly._to(ring), pyclipper.PT_CLIP, True)
    tree = pc.Execute2(pyclipper.CT_DIFFERENCE, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO)
    return sum(poly.ring_length(poly._from(p)) - math.dist(*poly._from(p)[::len(p) - 1])
               for p in pyclipper.OpenPathsFromPolyTree(tree) if len(p) > 1)


def all_paths(res):
    return [np.vstack([[ps.path.segments[0].start], sample_path(ps.path, 0.002)])
            for ps in res.passes + res.laps if ps.path is not None]


@pytest.mark.parametrize("islands", [[], [square(0.4, 0.55, 0.55)]])
def test_engine_keeps_the_limit_and_stays_inside(islands):
    base = poly.region([square(1.5)], islands)
    p = adaptive.AdaptiveParams(tool_radius=R, load=0.12)
    res = adaptive.plan(base, p)
    assert res.max_deg <= res.limit_deg + 5.0, (res.max_deg, res.max_at)
    assert res.link_deg <= 5.0                         # stay-down links cut nothing
    assert res.lap_depth <= p.load * 2 * R + 1e-9
    assert res.left_area < 0.01                        # square inches uncut before the laps
    rough = poly.offset(base, -R)
    assert outside(all_paths(res), rough) < 1e-6   # never gouges a wall or island
    assert any(isinstance(s, Arc) for ps in res.passes if ps.path for s in ps.path.segments)
    assert adaptive.plan(base, p) is res               # cached for re-planning


def test_conventional_runs_the_other_way():
    base = poly.region([square(1.0)], [])
    climb = adaptive.plan(base, adaptive.AdaptiveParams(tool_radius=R))
    conv = adaptive.plan(base, adaptive.AdaptiveParams(tool_radius=R, climb=False))

    def turning(res):           # signed area swept by the first long pass
        ps = max((q for q in res.passes if q.path), key=lambda q: len(q.path.segments))
        xy = sample_path(ps.path, 0.005)
        d = np.diff(xy, axis=0)
        return np.sum(d[:-1, 0] * d[1:, 1] - d[:-1, 1] * d[1:, 0])
    assert turning(climb) > 0 > turning(conv)          # CCW for climb inside a pocket


def test_fit_keeps_tolerance_and_never_cuts_corners():
    pts = [(math.cos(t), math.sin(t)) for t in np.linspace(0, 2.5, 200)] + square(1.0, 2, 2)
    path = fit(pts, 0.0005)
    for (x, y) in pts:
        d = min(_dist(s, x, y) for s in path.segments)
        assert d < 0.0005 + 1e-9
    for a, b in zip(path.segments, path.segments[1:]):
        assert math.dist(a.end, b.start) < 1e-9


def _dist(s, x, y):
    if isinstance(s, Line):
        dx, dy = s.x1 - s.x0, s.y1 - s.y0
        L2 = dx * dx + dy * dy or 1e-30
        t = max(0.0, min(1.0, ((x - s.x0) * dx + (y - s.y0) * dy) / L2))
        return math.hypot(x - s.x0 - t * dx, y - s.y0 - t * dy)
    a = math.atan2(y - s.cy, x - s.cx)
    rel = (a - s.a0) % (2 * math.pi) if s.sweep > 0 else (s.a0 - a) % (2 * math.pi)
    if rel <= abs(s.sweep) + 1e-12:
        return abs(math.hypot(x - s.cx, y - s.cy) - s.r)
    return min(math.dist((x, y), s.start), math.dist((x, y), s.end))


def _job():
    ws = Workspace()
    ws.load_tools("convmill/examples/tool.tbl")
    job = ws.job
    sq = edits.add_feature(job, "rectangle", center_x=0.75, center_y=0.75, width=1.5,
                           height=1.5, corner_radius=0.25)
    op = edits.add_operation(job, "pocket", [sq.id])
    op.tool, op.heights.surface_z, op.heights.bottom_z = 1, 0.0, -0.3
    op.cutting.feed_xy, op.cutting.feed_plunge, op.cutting.rpm = 30, 8, 18000
    op.params.strategy = "adaptive"
    return ws, op


def test_adaptive_pocket_posts_arcs_full_depth_and_finish(tmp_path):
    ws, op = _job()
    op.params.wall_allowance, op.params.wall_finish = 0.005, True
    plan, findings = ws.check()
    assert not plan.errors, plan.errors
    codes = {f.code for f in findings}
    assert "full_depth" not in codes                   # adaptive cuts full depth on purpose
    assert any(f.code == "info" and "measured max" in f.message for f in findings)
    mv = plan.op_moves[op.id]
    cut = [m for m in mv if isinstance(m, (Feed, ArcMove)) and m.purpose == "cut"]
    assert cut and {m.z for m in cut if m.z is not None} <= {-0.3}
    assert sum(isinstance(m, ArcMove) for m in cut) > 50
    assert any(m.purpose == "wall_finish" for m in mv if isinstance(m, Feed))
    for f in findings:
        if f.severity == "approval":
            ws.accept(f)
    text = ws.generate(str(tmp_path / "a.ngc"), "inch").text
    assert "G2 " in text or "G3 " in text
    assert "adaptive: " + adaptive.engine_name() + " engine" in text   # traceability (SIM ask)


def test_adaptive_never_falls_back_silently(monkeypatch):
    ws, op = _job()
    monkeypatch.setattr(adaptive, "np", None)
    plan, findings = ws.check()
    assert op.id in plan.errors
    assert any("numpy" in f.message for f in findings if f.severity == "error")
    op.params.strategy = "offset"
    op.params.rest_from = None
    plan, _ = ws.check()
    assert op.id not in plan.errors


def test_smoothing_halves_the_segments_and_keeps_the_limit(monkeypatch):
    base = poly.region([square(1.5)], [])
    p = adaptive.AdaptiveParams(tool_radius=R, load=0.12)

    def per_inch(res):
        segs = [s for q in res.passes if q.path for s in q.path.segments]
        return len(segs) / sum(s.length for s in segs)
    monkeypatch.setattr(adaptive, "SMOOTH", False)
    raw = adaptive.plan(base, p)
    monkeypatch.setattr(adaptive, "SMOOTH", True)
    adaptive._CACHE.clear()
    smooth = adaptive.plan(base, p)
    assert per_inch(smooth) < 0.7 * per_inch(raw)
    assert smooth.max_deg <= smooth.limit_deg and smooth.link_deg <= adaptive.LINK_SLACK
    assert outside(all_paths(smooth), poly.offset(base, -R)) < 1e-6
    lifts = lambda r: sum(1 for q in r.passes + r.laps if q.link == "lift")  # noqa: E731
    assert lifts(smooth) <= lifts(raw) + 2
