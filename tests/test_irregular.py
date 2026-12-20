"""DXF import and island pockets (skipped without the optional libraries)."""

import math

import pytest

ezdxf = pytest.importorskip("ezdxf")
pytest.importorskip("pyclipper")

from convmill.app import edits  # noqa: E402
from convmill.app.workspace import Workspace  # noqa: E402
from convmill.exchange.dxf import DxfOptions, load  # noqa: E402


def drawing(path):
    doc = ezdxf.new(units=4)                         # millimetres
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0, 0), (100, 0, 0), (100, 50, math.tan(math.pi / 8)), (75, 75, 0), (0, 75, 0)],
                       format="xyb", close=True, dxfattribs={"layer": "OUT"})
    msp.add_lwpolyline([(40, 25), (60, 25), (60, 45), (40, 45)], close=True,
                       dxfattribs={"layer": "ISL"})
    msp.add_circle((10, 10), 3, dxfattribs={"layer": "HOLES"})
    msp.add_line((0, 90), (50, 90))
    msp.add_line((50.0005, 90), (80, 95))           # 0.0005 mm gap: joined
    msp.add_text("x")
    doc.saveas(path)


def test_dxf_units_chains_and_report(tmp_path):
    p = tmp_path / "part.dxf"
    drawing(str(p))
    feats, rep = load(str(p), DxfOptions(units="mm"))
    assert rep.units == "mm" and rep.circles == 1 and rep.closed_chains == 2
    assert rep.open_chains == 1 and rep.unsupported == {}
    (txt,) = [f for f in feats if f.kind == "text"]
    assert txt.params.text == "x" and txt.params.height == pytest.approx(2.5 / 25.4)
    circle = next(f for f in feats if f.kind == "circle")
    assert circle.params.diameter == pytest.approx(6 / 25.4)
    arc = next(s for f in feats if f.kind == "contour" for s in f.params.segments
               if s["t"] == "A")
    assert arc["r"] == pytest.approx(25 / 25.4, abs=1e-9)


def test_island_pocket_plans_and_avoids_the_island(tmp_path):
    p = tmp_path / "part.dxf"
    drawing(str(p))
    feats, _ = load(str(p), DxfOptions(units="mm", layers={"OUT", "ISL"}))
    ws = Workspace()
    ws.load_tools("convmill/examples/tool.tbl")
    ws.job.features += feats
    op = edits.add_operation(ws.job, "pocket", [f.id for f in feats])
    op.tool, op.heights.surface_z, op.heights.bottom_z = 1, 0.0, -0.1
    op.cutting.feed_xy, op.cutting.feed_plunge, op.cutting.rpm = 20, 8, 12000
    plan, _ = ws.check()
    assert not plan.errors
    island = next(f for f in feats if "ISL" in f.name)
    xs = [s["x0"] for s in island.params.segments]
    ys = [s["y0"] for s in island.params.segments]
    rt = 0.125
    from convmill.planning.moves import Feed
    for m in plan.op_moves[op.id]:
        if isinstance(m, Feed) and m.z is not None and m.z < 0:
            dx = max(min(xs) - m.x, 0, m.x - max(xs))
            dy = max(min(ys) - m.y, 0, m.y - max(ys))
            assert math.hypot(dx, dy) > rt - 1e-3, (m.x, m.y)   # never gouges the island


def test_contour_profile_keeps_true_arcs_and_dxf_handles(tmp_path):
    p = tmp_path / "part.dxf"
    drawing(str(p))
    feats, _ = load(str(p), DxfOptions(units="mm", layers={"OUT"}))
    (outline,) = feats
    assert outline.source["handles"]                 # provenance back to the DXF entity
    ws = Workspace()
    ws.load_tools("convmill/examples/tool.tbl")
    ws.job.features.append(outline)
    op = edits.add_operation(ws.job, "profile", [outline.id])
    op.tool, op.heights.surface_z, op.heights.bottom_z = 1, 0.0, -0.1
    op.cutting.feed_xy, op.cutting.feed_plunge, op.cutting.rpm = 20, 8, 12000
    for f in ws.check()[1]:
        if f.severity == "approval":
            ws.accept(f)
    res = ws.generate(str(tmp_path / "o.ngc"), "inch")
    code = [l for l in res.text.splitlines() if not l.startswith(";")]
    assert any(l.startswith(("G2 ", "G3 ")) for l in code)
    assert len(code) < 200                           # arcs posted, not tessellated


def test_dxf_cleanup_merges_duplicates_and_fits_splines(tmp_path):
    doc = ezdxf.new(units=4)
    msp = doc.modelspace()
    msp.add_line((0, 0), (40, 0))
    msp.add_line((10, 0), (30, 0))                  # lies on the first: merged
    msp.add_line((40, 0), (40, 20))
    msp.add_arc((20, 20), 20, 0, 180)               # top half, stacked twice
    msp.add_arc((20, 20), 20, 0, 180)
    msp.add_line((0, 20), (0, 0))
    msp.add_spline([(60, 0), (70, 10), (80, -5), (95, 5)])
    p = tmp_path / "messy.dxf"
    doc.saveas(str(p))
    feats, rep = load(str(p), DxfOptions(units="mm"))
    assert rep.duplicates_removed == 2 and rep.branches == 0
    assert rep.closed_chains == 1 and rep.splines_fitted == 1
    assert 0 < rep.fit_max_dev_mm <= 0.002          # inside the import budget
    spline = next(f for f in feats if not f.params.closed)
    assert any(s["t"] == "A" for s in spline.params.segments)
    outline = next(f for f in feats if f.params.closed)
    assert len(outline.source["handles"]) == 6      # absorbed entities stay traceable


def test_csv_points_header_groups_decimal_comma_and_bad_rows():
    from convmill.exchange import csv_points as C
    rep = C.scan("Hole;X (mm);Y (mm)\nA;25,4;0\nB;0;50,8\nA;25,4;0\nA;x;1\n", "h.csv")
    assert (rep.delimiter, rep.decimal_comma, rep.header) == (";", True, True)
    assert (rep.x_col, rep.y_col, rep.group_col) == (1, 2, 0)
    feats, res = C.load(rep, C.CsvOptions(units="mm", x_col=1, y_col=2, group_col=0))
    assert [f.params.points for f in feats] == [[[1.0, 0.0]], [[0.0, 2.0]]]
    assert feats[0].source["rows"] == [2] and res.duplicates == 1 and res.skipped[0][0] == 5
    plain = C.scan("1.5 2\n3 4.25\n")
    assert not plain.header and (plain.x_col, plain.y_col) == (0, 1)


def test_engrave_text_posts_and_transforms_exactly(tmp_path):
    from test_core import bracket
    from convmill.app import edits
    from convmill.geometry import transform as T
    from convmill.geometry.text import strokes_of, width_of
    ws = bracket()
    job = ws.job
    t = edits.add_feature(job, "text", text="CAM 3040", height=0.2, x=1.0, y=0.5)
    assert abs(width_of(t.params) / 0.2 - 7.0) < 1.5           # roughly 7 letter heights
    m = T.transform_feature(t, T.mirror_about_y(1.0))           # mirrored copy, exact
    a = [T.mirror_about_y(1.0).point(*q) for s in strokes_of(t.params) for q in s]
    b = [q for s in strokes_of(m.params) for q in s]
    assert max(abs(x - u) + abs(y - v) for (x, y), (u, v) in zip(a, b)) < 1e-12
    op = edits.add_operation(job, "engrave", [t.id])
    op.tool = 3
    op.heights.surface_z, op.heights.bottom_z = 0.0, -0.01
    op.cutting.feed_xy, op.cutting.feed_plunge, op.cutting.rpm = 20.0, 5.0, 18000.0
    ws.record_tool(op)
    plan, findings = ws.check(only=[op.id])
    assert not plan.errors, plan.errors
    for f in findings:
        if f.severity == "approval":
            ws.accept(f)
    text = ws.generate(str(tmp_path / "e.ngc"), "inch").text
    assert "Engrave" in text and "Z-0.01" in text


def test_serial_numbers_differ_per_blank_and_are_listed(tmp_path):
    from test_core import bracket
    from convmill.app import edits
    ws = bracket()
    job = ws.job
    t = edits.add_feature(job, "text", text="SN {SN}", height=0.2, x=1.0, y=0.5)
    t.params.serial.enabled, t.params.serial.prefix = True, "A-"
    t.params.serial.start, t.params.serial.padding = 7, 3
    op = edits.add_operation(job, "engrave", [t.id])
    op.tool = 3
    op.heights.surface_z, op.heights.bottom_z = 0.0, -0.01
    op.cutting.feed_xy, op.cutting.feed_plunge, op.cutting.rpm = 20.0, 5.0, 18000.0
    ws.record_tool(op)
    plan, findings = ws.check(only=[op.id])
    assert not plan.errors, plan.errors
    blanks = len(job.active_placements())
    assert blanks >= 2
    a, b = plan.variants[(op.id, 0)], plan.variants[(op.id, 1)]
    assert a != b                                   # different characters cut
    info = [f.message for f in findings if f.code == "serials"]
    assert info and "A-007" in info[0] and "A-008" in info[0]
    for f in findings:
        if f.severity == "approval":
            ws.accept(f)
    text = ws.generate(str(tmp_path / "s.ngc"), "inch").text
    assert "; Serial SN A-007" in text and f"; Serial SN A-{7 + blanks - 1:03d}" in text
    assert edits.next_serial_start(job, t.id) == 7 + blanks
    assert edits.continue_serials(job, t.id) == 7 + blanks
    assert edits.next_serial_start(job, t.id) is None          # not twice for one run


def test_irregular_wall_finish_runs_at_the_floor(tmp_path):
    """Regression: the wall finish lap of an irregular pocket ran at the
    last ramp height (in the air) instead of the floor."""
    from convmill.planning.moves import WALL, Feed
    p = tmp_path / "part.dxf"
    drawing(str(p))
    feats, _ = load(str(p), DxfOptions(units="mm", layers={"OUT", "ISL"}))
    ws = Workspace()
    ws.load_tools("convmill/examples/tool.tbl")
    ws.job.features += feats
    op = edits.add_operation(ws.job, "pocket", [f.id for f in feats])
    op.tool, op.heights.surface_z, op.heights.bottom_z = 1, 0.0, -0.1
    op.cutting.feed_xy, op.cutting.feed_plunge, op.cutting.rpm = 20, 8, 12000
    op.params.stepdown, op.params.wall_allowance, op.params.wall_finish = 0.05, 0.01, True
    for floor in (False, True):
        op.params.floor_allowance, op.params.floor_finish = (0.005, True) if floor else (0.0, False)
        plan, _ = ws.check()
        assert not plan.errors
        z, walls = None, set()
        for m in plan.op_moves[op.id]:
            if isinstance(m, Feed):
                z = m.z if m.z is not None else z
                if m.purpose == WALL:
                    walls.add(round(z, 6))
        assert walls == {-0.1}


def test_text_multiline_and_arc_layouts_transform_exactly():
    import dataclasses
    from convmill.geometry import transform as T
    from convmill.geometry.text import TextParams, strokes_of
    from convmill.core.model import Feature
    one = TextParams(text="AB", height=0.2)
    two = dataclasses.replace(one, text="AB\nAB", line_spacing=150.0)
    a, b = strokes_of(one), strokes_of(two)
    assert len(b) == 2 * len(a)
    low = b[len(a):]                                   # second line, 0.3 lower
    assert all(abs(r[1] - (q[1] - 0.3)) < 1e-12 for s, t in zip(a, low) for q, r in zip(s, t))
    arc = TextParams(text="RING", height=0.2, layout="arc", arc_radius=1.0, angle=90.0,
                     align="centre")
    pts = [q for s in strokes_of(arc) for q in s]
    radii = [math.hypot(x, y) for x, y in pts]
    assert 0.99 < min(radii) and max(radii) < 1.0 + 0.2 * 1.3   # standing on the circle
    assert all(y > 0.5 for _, y in pts)                       # centred on the top
    f = Feature(id="t", kind="text", name="t", params=arc)
    for t in (T.mirror_about_y(0.3), T.about(0.2, -0.1, T.Xform(angle=30.0)),
              T.scaled(1.5, 0.4, 0.4)):
        g = T.transform_feature(f, t)
        want = [t.point(*q) for s in strokes_of(arc) for q in s]
        got = [q for s in strokes_of(g.params) for q in s]
        assert max(abs(x - u) + abs(y - v) for (x, y), (u, v) in zip(want, got)) < 1e-9


def test_dxf_text_and_mtext_become_editable_text(tmp_path):
    p = tmp_path / "t.dxf"
    doc = ezdxf.new(units=1)
    msp = doc.modelspace()
    t = msp.add_text("PART 7", height=0.25, rotation=30, dxfattribs={"layer": "ENG"})
    t.set_placement((2, 1), align=ezdxf.enums.TextEntityAlignment.BOTTOM_CENTER)
    msp.add_mtext("LINE ONE\\PLINE TWO", dxfattribs={"char_height": 0.2,
                                                     "insert": (0, 3), "attachment_point": 1})
    doc.saveas(str(p))
    feats, rep = load(str(p), DxfOptions(units="inch", offset_x=1.0))
    a = next(f for f in feats if f.params.text == "PART 7")
    assert (a.params.x, a.params.y) == pytest.approx((3.0, 1.0))
    assert a.params.align == "centre" and a.params.angle == pytest.approx(30.0)
    b = next(f for f in feats if f.kind == "text" and "LINE ONE" in f.params.text)
    assert b.params.text == "LINE ONE\nLINE TWO"
    assert (b.params.x, b.params.y) == pytest.approx((1.0, 2.8))   # first baseline
    assert a.source["layer"] == "ENG" and not rep.unsupported


def test_dxf_export_round_trips_outlines_exactly(tmp_path):
    from test_core import bracket
    from convmill.exchange.dxf import export
    from convmill.geometry.features import shape_of
    job = bracket().job
    p = tmp_path / "out.dxf"
    rep = export(job, job.features, str(p), units="mm")
    assert rep.entities and not rep.skipped
    back, brep = load(str(p), DxfOptions(units="mm"))
    assert brep.units == "mm"
    for f in job.features:
        if f.kind not in ("rectangle", "slot", "contour"):
            continue
        a = shape_of(f).path()
        area = abs(a.signed_area())
        match = [g for g in back if g.kind == "contour"
                 and abs(abs(shape_of(g).path().signed_area()) - area) < 1e-9]
        assert match, f.name                          # same exact outline came back
    n_circles = sum(1 for f in job.features if f.kind == "circle")
    assert sum(1 for g in back if g.kind == "circle") >= n_circles


def test_contour_drawing_edits_stay_exact():
    import math
    from convmill.geometry.features import shape_of
    ws = Workspace()
    job = ws.job
    rect = edits.add_feature(job, "rectangle", center_x=1.0, center_y=1.0, width=2.0,
                             height=1.0, corner_radius=0.25)
    area = abs(shape_of(rect).path().signed_area())
    edits.to_contour(job, rect.id)
    assert rect.kind == "contour" and abs(abs(shape_of(rect).path().signed_area()) - area) < 1e-12
    n = len(rect.params.segments)
    edits.contour_edit(job, rect.id, "split", 2)               # open the loop at vertex 2
    assert not rect.params.closed and len(rect.params.segments) == n
    a, b = edits.contour_edit(job, rect.id, "split", 3)        # now two open chains
    assert len(a.params.segments) + len(b.params.segments) == n
    edits.contour_edit(job, b.id, "reverse")
    edits.contour_edit(job, a.id, "join", b.id)                 # either way round
    assert job.feature(b.id) is None and rect.params.closed
    assert abs(abs(shape_of(rect).path().signed_area()) - area) < 1e-12
    line = edits.add_feature(job, "contour", closed=False,
                             segments=[{"t": "L", "x0": 0, "y0": 0, "x1": 1, "y1": 0}])
    edits.contour_edit(job, line.id, "extend_end", 0.5)
    edits.contour_edit(job, line.id, "extend_start", -0.25)
    s = line.params.segments[0]
    assert (s["x0"], s["x1"]) == (0.25, 1.5)
    arc = edits.add_feature(job, "contour", closed=False,
                            segments=[{"t": "A", "cx": 0, "cy": 0, "r": 1.0, "a0": 0.0,
                                       "sweep": math.pi / 2}])
    edits.contour_edit(job, arc.id, "extend_end", -math.pi / 4)  # trim half the arc length
    assert abs(arc.params.segments[0]["sweep"] - math.pi / 4) < 1e-12


def test_rest_machining_cuts_only_the_corners_the_big_tool_left():
    from convmill.planning.moves import CUT, Feed
    ws = Workspace()
    ws.load_tools("convmill/examples/tool.tbl")
    job = ws.job
    sq = edits.add_feature(job, "contour", closed=True, segments=[
        {"t": "L", "x0": 0, "y0": 0, "x1": 2, "y1": 0}, {"t": "L", "x0": 2, "y0": 0, "x1": 2, "y1": 2},
        {"t": "L", "x0": 2, "y0": 2, "x1": 0, "y1": 2}, {"t": "L", "x0": 0, "y0": 2, "x1": 0, "y1": 0}])
    op = edits.add_operation(job, "pocket", [sq.id])
    op.tool, op.heights.surface_z, op.heights.bottom_z = 3, 0.0, -0.1
    op.cutting.feed_xy, op.cutting.feed_plunge, op.cutting.rpm = 20, 8, 12000
    op.params.rest_from = 0.5
    plan, _ = ws.check()
    assert not plan.errors, plan.errors
    cuts = [m for m in plan.op_moves[op.id] if isinstance(m, Feed) and m.purpose == CUT]
    assert cuts
    for m in cuts:                                   # near a corner, never mid-pocket
        d = min(abs(m.x - cx) + abs(m.y - cy) for cx in (0, 2) for cy in (0, 2))
        assert d < 0.5, (m.x, m.y)
    rt = plan.contexts[op.id].tool_radius
    op.params.rest_from = 2 * rt                     # same size: refused
    plan, _ = ws.check()
    assert op.id in plan.errors


def test_select_same_diameter_and_connected_chain():
    job = Workspace().job
    a = edits.add_feature(job, "circle", center_x=0, center_y=0, diameter=0.25)
    b = edits.add_feature(job, "circle", center_x=1, center_y=0, diameter=0.25)
    edits.add_feature(job, "circle", center_x=2, center_y=0, diameter=0.3)
    assert edits.same_diameter(job, a.id) == [a.id, b.id]
    def line(x0, y0, x1, y1):
        return edits.add_feature(job, "contour", closed=False, segments=[
            {"t": "L", "x0": x0, "y0": y0, "x1": x1, "y1": y1}])
    p, q, r = line(0, 0, 1, 0), line(1, 0, 1, 1), line(0, 1, 1, 1)
    far = line(5, 5, 6, 5)
    assert set(edits.connected_chain(job, p.id)) == {p.id, q.id, r.id}
    assert edits.connected_chain(job, far.id) == [far.id]
