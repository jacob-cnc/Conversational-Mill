"""Drawn lines and arcs (geometry/sketch.py) and profiles of open chains."""

import math

import pytest

from convmill.app import edits
from convmill.app.workspace import Workspace
from convmill.geometry import sketch as K


def close(a, b, tol=1e-9):
    return math.dist(a, b) < tol


def test_arc_modes_agree_and_refuse_bad_input():
    s, e = (1.0, 0.0), (0.0, 1.0)
    by_centre = K.arc_center(s, e, (0, 0), ccw=True)
    assert abs(by_centre.sweep - math.pi / 2) < 1e-12
    assert abs(K.arc_center(s, e, (0, 0), ccw=False).sweep + 1.5 * math.pi) < 1e-12
    by_three = K.arc_three(s, (math.cos(0.7), math.sin(0.7)), e)
    by_radius = K.arc_radius(s, e, 1.0, ccw=True, size="short")
    by_angles = K.arc_angles((0, 0), 1.0, 0, 90, ccw=True)
    for a in (by_three, by_radius, by_angles):
        assert close((a.cx, a.cy), (0, 0), 1e-9) and abs(a.r - 1) < 1e-9
        assert abs(a.sweep - by_centre.sweep) < 1e-9
        assert close(a.start, s, 1e-9) and close(a.end, e, 1e-9)
    # end points + radius: four distinct arcs, all from s to e
    cands = K.radius_candidates(s, e, 2.0)
    assert {(d, z) for d, z, _ in cands} == {("ccw", "short"), ("ccw", "long"),
                                             ("cw", "short"), ("cw", "long")}
    for d, z, a in cands:
        assert close(a.start, s, 1e-9) and close(a.end, e, 1e-9)
        assert (abs(a.sweep) < math.pi) == (z == "short") and (a.sweep > 0) == (d == "ccw")
    assert len(K.radius_candidates((0, 0), (2, 0), 1.0)) == 2   # semicircle
    assert K.arc_angles((0, 0), 1, 30, 30, ccw=False).sweep == -2 * math.pi
    t = K.arc_tangent((0, 0), (1, 0), (1, 1))
    assert close((t.cx, t.cy), (0, 1)) and abs(t.sweep - math.pi / 2) < 1e-12
    for bad in (lambda: K.arc_center(s, (0, 1.01), (0, 0), True),
                lambda: K.arc_radius((0, 0), (2, 0), 0.5, True),
                lambda: K.arc_three((0, 0), (1, 1), (2, 2)),
                lambda: K.line((1, 1), (1, 1)),
                lambda: K.arc_tangent((0, 0), (1, 0), (3, 0))):
        with pytest.raises(K.SketchError):
            bad()


def test_chain_snap_and_close():
    job = Workspace().job
    edits.add_feature(job, "circle", center_x=5, center_y=5, diameter=1)
    f = edits.add_segment(job, K.line((0, 0), (2, 0)))
    assert f.name == "Line 1" and not f.params.closed
    seg = f.params.segments[-1]
    tan = K.end_tangent(K.line((seg["x0"], seg["y0"]), (seg["x1"], seg["y1"])))
    edits.add_segment(job, K.arc_tangent((2, 0), tan, (2, 2)), chain_to=f.id)
    with pytest.raises(ValueError):
        edits.add_segment(job, K.line((5, 5), (6, 6)), chain_to=f.id)
    labels = {lab: (x, y) for lab, x, y in K.snap_points(job.features)}
    assert labels["Circle 1 centre"] == (5, 5)
    assert close(labels["Line 1 end"], (2, 2), 1e-9) and labels["Line 1 start"] == (0, 0)
    assert close(labels["Line 1 arc 2 centre"], (2, 1), 1e-9)
    edits.add_segment(job, K.line((2, 2), (0, 0)), chain_to=f.id)
    assert f.params.closed                            # back at the start: closed
    assert K.nearest(K.snap_points(job.features), 2.01, 1.0, 0.05)[0] == "Line 1 arc 2 centre"


def _job_with_chain(side):
    ws = Workspace()
    ws.load_tools("convmill/examples/tool.tbl")
    job = ws.job
    f = edits.add_segment(job, K.line((0, 0), (2, 0)))
    edits.add_segment(job, K.arc_radius((2, 0), (3, 1), 1.0, ccw=True), chain_to=f.id)
    edits.add_segment(job, K.line((3, 1), (3, 2)), chain_to=f.id)
    op = edits.add_operation(job, "profile", [f.id])
    if side:
        op.params.side = side
    op.tool, op.heights.surface_z, op.heights.bottom_z = 1, 0.0, -0.1
    op.cutting.feed_xy, op.cutting.feed_plunge, op.cutting.rpm = 20, 8, 12000
    op.params.stepdown = 0.05
    return ws, f, op


@pytest.mark.parametrize("side", ["left", "right", "on"])
def test_drawn_lines_and_arcs_feed_profiles(side, tmp_path):
    from convmill.planning.moves import CUT, ArcMove, Feed
    ws, f, op = _job_with_chain(None if side == "left" else side)
    assert op.params.side == side                     # an open chain defaults to left
    plan, _ = ws.check()
    assert not plan.errors, plan.errors
    rt = plan.contexts[op.id].tool_radius
    want = 0.0 if side == "on" else rt
    moves = [m for m in plan.op_moves[op.id]
             if isinstance(m, (Feed, ArcMove)) and m.purpose == CUT]
    assert moves
    sign = {"left": 1, "right": -1, "on": 0}[side]
    for m in moves:
        if m.x is None:
            continue
        if 0.2 < m.x < 1.8:                            # beside the first line
            assert abs(m.y - sign * want) < 1e-9, (m.x, m.y)
    assert any(isinstance(m, ArcMove) for m in moves)  # true arcs, not chords
    for f_ in ws.check()[1]:
        if f_.severity == "approval":
            ws.accept(f_)
    code = ws.generate(str(tmp_path / "o.ngc"), "inch").text
    assert any(l.startswith(("G2 ", "G3 ")) for l in code.splitlines())


def test_left_climbs_forward_and_closed_shapes_refuse_left():
    from convmill.planning.moves import CUT, Feed
    ws, f, op = _job_with_chain("left")
    first = lambda: next(m for m in ws.check()[0].op_moves[op.id]       # noqa: E731
                         if isinstance(m, Feed) and m.purpose == CUT and m.x is not None)
    assert first().y < 0.5                            # left + climb runs start -> end
    op.params.direction = "conventional"
    assert first().y > 0.5                            # ... conventional runs end -> start
    op.params.side = "right"
    assert first().y < 0.5                            # right + conventional: forward
    sq = edits.add_feature(ws.job, "rectangle", center_x=5, center_y=5, width=1, height=1)
    op2 = edits.add_operation(ws.job, "profile", [sq.id])
    assert op2.params.side == "outside"               # copied 'right' does not fit a loop
    op2.params.side = "left"
    op2.tool, op2.heights.surface_z, op2.heights.bottom_z = 1, 0.0, -0.1
    assert op2.id in ws.check()[0].errors


def test_trim_and_extend_to_another_entity():
    job = Workspace().job
    wall = edits.add_segment(job, K.line((2, -1), (2, 3)))
    circ = edits.add_feature(job, "circle", center_x=0, center_y=0, diameter=2)
    ln = edits.add_segment(job, K.line((0.5, 0), (1.5, 0)))
    edits.contour_edit(job, ln.id, "to_entity_end", wall.id)      # extend to the wall
    assert ln.params.segments[0]["x1"] == pytest.approx(2.0)
    edits.contour_edit(job, ln.id, "to_entity_start", circ.id)    # trim back to the circle
    assert ln.params.segments[0]["x0"] == pytest.approx(1.0)
    arc = edits.add_segment(job, K.arc_angles((0, 0), 1.5, 20, 30, ccw=True))
    edits.contour_edit(job, arc.id, "to_entity_start", ln.id)     # arc start onto the line
    a = arc.params.segments[0]
    assert a["a0"] == pytest.approx(0.0, abs=1e-12)
    axis = edits.add_segment(job, K.line((0, -3), (0, 3)))
    edits.contour_edit(job, arc.id, "to_entity_end", axis.id)     # on round to x = 0
    a = arc.params.segments[0]
    assert a["sweep"] == pytest.approx(math.pi / 2)
    with pytest.raises(ValueError):
        far = edits.add_segment(job, K.line((5, 5), (6, 5)))
        edits.contour_edit(job, far.id, "to_entity_end", circ.id)


def test_tangent_chain_skips_corners():
    job = Workspace().job
    a = edits.add_segment(job, K.line((0, 0), (1, 0)))
    b = edits.add_segment(job, K.arc_tangent((1, 0), (1, 0), (2, 1)))   # smooth
    c = edits.add_segment(job, K.line((2, 1), (2, 3)))                   # smooth (arc ends +Y)
    d = edits.add_segment(job, K.line((2, 3), (0, 3)))                   # 90 deg corner
    assert set(edits.connected_chain(job, a.id)) == {a.id, b.id, c.id, d.id}
    assert set(edits.connected_chain(job, a.id, tangent=True)) == {a.id, b.id, c.id}


def test_outline_font_text_engraves_and_converts_to_pocketable_contours(tmp_path):
    import glob
    from convmill.geometry import outline_font
    from convmill.geometry.text import strokes_of
    fonts = sorted(glob.glob("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
                   + glob.glob("C:/Windows/Fonts/arial.ttf"))
    if not fonts or not outline_font.available():
        pytest.skip("no outline font or fontTools here")
    pytest.importorskip("pyclipper")
    ws = Workspace()
    ws.load_tools("convmill/examples/tool.tbl")
    t = edits.add_feature(ws.job, "text", text="OA", font="outline", font_file=fonts[0],
                          height=1.0, x=0.0, y=0.0)
    loops = strokes_of(t.params)
    assert len(loops) == 4                            # O: 2 loops, A: 2 loops
    assert all(math.dist(s[0], s[-1]) < 1e-9 for s in loops)
    ys = [y for s in loops for _, y in s if s]
    assert max(ys) == pytest.approx(1.0, abs=0.03)    # cap height ~ letter height
    new = edits.text_to_contours(ws.job, t.id)
    assert len(new) == 4 and all(g.params.closed for g in new)
    op = edits.add_operation(ws.job, "pocket", [g.id for g in new])
    op.tool, op.heights.surface_z, op.heights.bottom_z = 3, 0.0, -0.02
    op.cutting.feed_xy, op.cutting.feed_plunge, op.cutting.rpm = 20, 8, 12000
    plan, _ = ws.check()
    assert not plan.errors, plan.errors              # counters become islands
    t.params.font_file = str(tmp_path / "missing.ttf")
    from convmill.geometry.features import GeometryIncomplete
    with pytest.raises(GeometryIncomplete):
        strokes_of(t.params)


def _pocket_job(*feats, **params):
    pytest.importorskip("pyclipper")
    ws = Workspace()
    ws.load_tools("convmill/examples/tool.tbl")
    made = [edits.add_feature(ws.job, k, **v) for k, v in feats]
    op = edits.add_operation(ws.job, "pocket", [f.id for f in made])
    op.tool, op.heights.surface_z, op.heights.bottom_z = 3, 0.0, -0.1
    op.cutting.feed_xy, op.cutting.feed_plunge, op.cutting.rpm = 20, 8, 12000
    for k, v in params.items():
        setattr(op.params, k, v)
    return ws, made, op


def _cuts(ws, op):
    from convmill.planning.moves import CUT, Feed
    plan, _ = ws.check()
    assert not plan.errors, plan.errors
    return [(m.x, m.y) for m in plan.op_moves[op.id]
            if isinstance(m, Feed) and m.purpose == CUT and m.x is not None]


def test_boundary_with_several_islands_and_explicit_roles():
    rect = ("rectangle", dict(center_x=0, center_y=0, width=4, height=2))
    c1 = ("circle", dict(center_x=-1, center_y=0, diameter=0.6))
    c2 = ("circle", dict(center_x=1, center_y=0, diameter=0.6))
    ws, (r, a, b), op = _pocket_job(rect, c1, c2)
    rt = ws.check()[0].contexts[op.id].tool_radius
    for x, y in _cuts(ws, op):                         # never inside either island
        for cx in (-1, 1):
            assert math.hypot(x - cx, y) >= 0.3 + rt - 1e-3
    op.params.roles = {b.id: "boundary"}            # c2 cut away after all; c1 still kept
    pts = _cuts(ws, op)
    assert any(math.hypot(x - 1, y) < 0.2 for x, y in pts)
    assert all(math.hypot(x + 1, y) >= 0.3 + rt - 1e-3 for x, y in pts)


def test_boss_keeps_the_shape_and_clears_around_it():
    circ = ("circle", dict(center_x=0, center_y=0, diameter=1))
    ws, (c,), op = _pocket_job(circ, mode="boss", boss_margin=0.5)
    rt = ws.check()[0].contexts[op.id].tool_radius
    d = [math.hypot(x, y) for x, y in _cuts(ws, op)]
    assert min(d) >= 0.5 + rt - 1e-3 and max(d) <= 0.5 + 0.5 - rt + 1e-3   # band = margin
    box = ("rectangle", dict(center_x=0, center_y=0, width=3, height=3))
    ws, (c, bx), op = _pocket_job(circ, box, mode="boss")
    op.params.roles = {bx.id: "boundary"}
    pts = _cuts(ws, op)
    assert min(math.hypot(x, y) for x, y in pts) >= 0.5 + rt - 1e-3
    assert max(max(abs(x), abs(y)) for x, y in pts) <= 1.5 - rt + 1e-3


def test_flip_and_replace_segment():
    """Jacob 21:16Z: an arc must be changeable after it is drawn (flip,
    redraw by centre or radius); neighbouring lines follow a moved end."""
    import math
    from convmill.app import edits as E
    from convmill.core.model import Job
    from convmill.geometry.contour import segment_from_dict
    job = Job.new("t")
    f = E.add_segment(job, K.line((-1, 0), (1, 0)))
    E.add_segment(job, K.arc_center((1, 0), (0, 1), (0, 0), True), f.id)
    E.add_segment(job, K.line((0, 1), (-1, 1)), f.id)
    E.contour_edit(job, f.id, "flip", 2)
    a = segment_from_dict(f.params.segments[1])
    assert (round(a.cx, 9), round(a.cy, 9), a.r) == (1.0, 1.0, 1.0)
    assert math.dist(a.start, (1, 0)) < 1e-9 and math.dist(a.end, (0, 1)) < 1e-9
    # the arc is redrawn ending higher up: the following line follows it
    E.replace_segment(job, f.id, 1, K.arc_center((1, 0), (-1, 0 + 0.0), (0, 0), True))
    nxt = segment_from_dict(f.params.segments[2])
    assert math.dist(nxt.start, (-1, 0)) < 1e-9
    with pytest.raises(ValueError):                 # can't move an end shared with an arc
        E.replace_segment(job, f.id, 2, K.line((0, 5), (-1, 1)))
