"""DXF import (A4): planar lines, arcs, circles, polylines and splines into features.

Splines are fitted with true arcs and lines (DXF-Tooling biarc fit, within
FIT_TOL_MM, worst deviation reported). Before chaining, overlapping
collinear lines are merged and stacked duplicate arcs and circles dropped
(DXF-Tooling cleanup); the survivors keep every absorbed entity's handle.

Native circles stay circle features (drilling picks their centres). Other
entities are chained end to end into contour features, closed where the
chain closes. Nothing is silently closed, dropped or approximated: gaps,
branches and unsupported entities are listed in the report and highlighted.

Optional: needs ``ezdxf``. Block references are exploded with their
transforms. Units come from $INSUNITS when present, otherwise the caller
must say.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from convmill.core.model import Feature
from convmill.core.units import MM_PER_IN
from convmill.geometry.contour import segment_to_dict
from convmill.geometry.path import Arc, Line

JOIN_TOL = 0.002 / MM_PER_IN     # inch: endpoints closer than 0.002 mm are joined
SUPPORTED = {"LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "SPLINE", "INSERT",
             "TEXT", "MTEXT"}
FIT_TOL_MM = 0.001               # spline -> arc fit; inside the 0.002 mm import budget

try:
    import ezdxf  # type: ignore
    from ezdxf import bbox as _bbox  # noqa: F401
except ImportError:          # pragma: no cover
    ezdxf = None


class DxfUnavailable(RuntimeError):
    pass


@dataclass
class DxfReport:
    path: str = ""
    units: Optional[str] = None           # from $INSUNITS: "inch", "mm" or None
    layers: dict = field(default_factory=dict)        # layer -> entity count
    unsupported: dict = field(default_factory=dict)   # type -> count
    open_chains: int = 0
    closed_chains: int = 0
    circles: int = 0
    branches: int = 0
    splines_fitted: int = 0
    fit_max_dev_mm: float = 0.0          # worst measured spline fit deviation
    duplicates_removed: int = 0          # stacked arcs/circles, absorbed overlapping lines
    notes: list = field(default_factory=list)


@dataclass
class DxfOptions:
    units: str = "inch"                   # what one drawing unit means
    layers: Optional[set] = None          # None = all
    offset_x: float = 0.0                 # inch, added after scaling
    offset_y: float = 0.0
    rotate_deg: float = 0.0
    mirror_x: bool = False


def available() -> bool:
    return ezdxf is not None


def scan(path: str) -> DxfReport:
    """Read the drawing's units, layers and entity mix without importing."""
    doc = _read(path)
    rep = DxfReport(path=path, units=_units(doc))
    for e in _entities(doc):
        rep.layers[e.dxf.layer] = rep.layers.get(e.dxf.layer, 0) + 1
        t = e.dxftype()
        if t not in SUPPORTED:
            rep.unsupported[t] = rep.unsupported.get(t, 0) + 1
    return rep


def load(path: str, opts: DxfOptions) -> tuple:
    """(features, report). Features carry DXF provenance in ``source``."""
    doc = _read(path)
    rep = DxfReport(path=path, units=_units(doc))
    scale = 1.0 / MM_PER_IN if opts.units == "mm" else 1.0
    tf = _transform(opts, scale)
    segs, circles, texts = [], [], []
    for e in _entities(doc):
        layer = e.dxf.layer
        rep.layers[layer] = rep.layers.get(layer, 0) + 1
        if opts.layers is not None and layer not in opts.layers:
            continue
        t = e.dxftype()
        if t in ("TEXT", "MTEXT"):
            f = _text(e, opts, scale, path, rep)
            if f is not None:
                texts.append(f)
            continue
        try:
            got = _spline(e, tf, opts.mirror_x, rep) if t == "SPLINE" else \
                _convert(e, tf, opts.mirror_x)
        except _Unsupported:
            rep.unsupported[t] = rep.unsupported.get(t, 0) + 1
            continue
        handle = e.dxf.handle
        for kind, item in got:
            if kind == "circle":
                circles.append((item, layer, handle))
            else:
                segs.append((item, layer, handle))
    segs, circles = _clean(segs, circles, rep)
    feats = []
    for (cx, cy, r), layer, handle in circles:
        f = Feature.new("circle", f"Circle D{2 * r:.4f}", center_x=cx, center_y=cy,
                        diameter=2 * r)
        f.source = {"from": "dxf", "file": path, "layer": layer, "handles": handle}
        feats.append(f)
    rep.circles = len(circles)
    for chain, handles, closed, layer in _chain(segs, rep):
        f = Feature.new("contour", "", closed=closed,
                        segments=[segment_to_dict(s) for s in chain])
        f.name = f"{'Closed' if closed else 'Open'} contour ({layer})"
        f.source = {"from": "dxf", "file": path, "layer": layer,
                    "handles": sorted(set(handles), key=handles.index),
                    **({} if closed else {"warning": "open chain"})}
        feats.append(f)
        if closed:
            rep.closed_chains += 1
        else:
            rep.open_chains += 1
    feats.extend(texts)
    if texts:
        rep.notes.append(f"{len(texts)} text(s) imported as editable single-stroke text "
                         "(font sans; the drawing's own font is not used)")
    if rep.open_chains:
        rep.notes.append(f"{rep.open_chains} open chain(s): gaps are not closed automatically")
    if rep.branches:
        rep.notes.append(f"{rep.branches} branch point(s): chains were split there")
    if rep.splines_fitted:
        rep.notes.append(f"{rep.splines_fitted} spline(s) fitted with arcs and lines "
                         f"(worst deviation {rep.fit_max_dev_mm:.4f} mm)")
    if rep.duplicates_removed:
        rep.notes.append(f"{rep.duplicates_removed} duplicate or overlapping entit"
                         f"{'y' if rep.duplicates_removed == 1 else 'ies'} merged")
    if rep.unsupported:
        kinds = ", ".join(f"{k} x{v}" for k, v in sorted(rep.unsupported.items()))
        rep.notes.append(f"Not imported: {kinds}")
    return feats, rep


# -- internals -----------------------------------------------------------------
class _Unsupported(Exception):
    pass


def _read(path):
    if ezdxf is None:
        raise DxfUnavailable("DXF import needs the optional ezdxf package")
    return ezdxf.readfile(path)


def _units(doc) -> Optional[str]:
    code = doc.header.get("$INSUNITS", 0)
    return {1: "inch", 4: "mm"}.get(code)


def _entities(doc):
    for e in doc.modelspace():
        if e.dxftype() == "INSERT":
            try:
                yield from e.virtual_entities()
            except Exception:                       # noqa: BLE001 - reported below
                yield e
        else:
            yield e


def _text(e, opts: DxfOptions, scale: float, path: str, rep: DxfReport):
    """A TEXT or MTEXT entity as an editable text feature (A4/A5). The
    position is the first baseline; MTEXT's top/middle attachment is
    converted using its character height, which is close but not exact."""
    from convmill.geometry import transform as T
    t = e.dxftype()
    try:
        _planar(e)
    except _Unsupported:
        rep.unsupported[t] = rep.unsupported.get(t, 0) + 1
        return None
    if t == "TEXT":
        text = e.dxf.text
        height = float(e.dxf.height)
        halign = int(e.dxf.get("halign", 0))
        at = e.dxf.align_point if halign in (1, 2, 4) and e.dxf.hasattr("align_point") \
            else e.dxf.insert
        align = {1: "centre", 2: "right", 4: "centre"}.get(halign, "left")
        angle = float(e.dxf.get("rotation", 0.0))
        x, y = float(at[0]), float(at[1])
    else:
        text = e.plain_text()
        height = float(e.dxf.get("char_height", 1.0))
        ap = int(e.dxf.get("attachment_point", 1))
        align = ("left", "centre", "right")[(ap - 1) % 3]
        angle = math.degrees(math.atan2(*reversed(e.get_rotation_vector()[:2]))) \
            if hasattr(e, "get_rotation_vector") else float(e.dxf.get("rotation", 0.0))
        lines = max(1, text.count("\n") + 1)
        row = (ap - 1) // 3                           # 0 top, 1 middle, 2 bottom
        pitch = 5.0 / 3.0 * height                   # MTEXT default line spacing
        # first baseline below the insert: top rows hang one height down,
        # middle rows centre the block, bottom rows end on the insert
        drop = (height if row == 0 else
                height / 2 - (lines - 1) * pitch / 2 if row == 1 else
                -(lines - 1) * pitch)
        ins = e.dxf.insert
        a = math.radians(angle)
        x = float(ins[0]) + drop * math.sin(a)
        y = float(ins[1]) - drop * math.cos(a)
    text = (text or "").strip("\n")
    if not text.strip() or height <= 0:
        return None
    f = Feature.new("text", f"Text {text.splitlines()[0][:20]}", text=text, height=height,
                    x=x, y=y, align=align, angle=angle)
    if t == "MTEXT":
        f.params.line_spacing = 500.0 / 3.0
    xf = T.Xform(opts.offset_x, opts.offset_y,
                 opts.rotate_deg + (180.0 if opts.mirror_x else 0.0), opts.mirror_x, scale)
    g = T.transform_feature(f, xf)
    g.name = f.name
    g.source = {"from": "dxf", "file": path, "layer": e.dxf.layer, "handles": e.dxf.handle}
    return g


def _transform(opts: DxfOptions, scale: float):
    a = math.radians(opts.rotate_deg)
    c, s = math.cos(a), math.sin(a)

    def tf(x, y):
        x, y = float(x) * scale, float(y) * scale
        if opts.mirror_x:
            x = -x
        return (x * c - y * s + opts.offset_x, x * s + y * c + opts.offset_y)
    tf.scale, tf.angle = scale, a
    return tf


def _planar(e):
    ext = getattr(e.dxf, "extrusion", None)
    if ext is not None and (abs(ext[0]) > 1e-9 or abs(ext[1]) > 1e-9 or ext[2] < 0):
        raise _Unsupported()


def _arc(tf, mirror, cx, cy, r, a0_deg, a1_deg):
    """DXF arcs run CCW from start to end angle."""
    sweep = math.radians((float(a1_deg) - float(a0_deg)) % 360 or 360)
    a0 = math.radians(float(a0_deg))
    x, y = tf(cx, cy)
    rr = float(r) * tf.scale
    if mirror:
        a0, sweep = math.pi - a0, -sweep
    return Arc(x, y, rr, a0 + tf.angle, sweep)


def _convert(e, tf, mirror):
    t = e.dxftype()
    if t == "LINE":
        _planar(e)
        (x0, y0), (x1, y1) = tf(e.dxf.start.x, e.dxf.start.y), tf(e.dxf.end.x, e.dxf.end.y)
        return [("seg", Line(x0, y0, x1, y1))]
    if t == "ARC":
        _planar(e)
        return [("seg", _arc(tf, mirror, e.dxf.center.x, e.dxf.center.y, e.dxf.radius,
                             e.dxf.start_angle, e.dxf.end_angle))]
    if t == "CIRCLE":
        _planar(e)
        x, y = tf(e.dxf.center.x, e.dxf.center.y)
        return [("circle", (x, y, float(e.dxf.radius) * tf.scale))]
    if t in ("LWPOLYLINE", "POLYLINE"):
        _planar(e)
        if t == "POLYLINE" and not e.is_2d_polyline:
            raise _Unsupported()
        pts = list(e.get_points("xyb")) if t == "LWPOLYLINE" else \
            [(v.dxf.location.x, v.dxf.location.y, v.dxf.get("bulge", 0)) for v in e.vertices]
        closed = e.closed if t == "LWPOLYLINE" else e.is_closed
        if closed and pts:
            pts = pts + [pts[0]]
        out = []
        for (x0, y0, b), (x1, y1, _b) in zip(pts, pts[1:]):
            out.append(("seg", _bulge(tf, mirror, x0, y0, x1, y1, b)))
        return out
    raise _Unsupported()


def _clean(segs, circles, rep):
    """DXF-Tooling cleanup: merge overlapping lines, drop stacked arcs and
    circles. Handles of everything absorbed stay on the survivor."""
    from convmill.exchange.cleanup.overlap import dedupe_arcs, merge_overlapping_lines
    lines = [(s, ly, [h]) for s, ly, h in segs if isinstance(s, Line)]
    arcs = [(s, ly, [h]) for s, ly, h in segs if isinstance(s, Arc)]
    ml, mly, mtg, n1 = merge_overlapping_lines(*_unzip(lines))
    ka, kly, ktg, n2 = dedupe_arcs(*_unzip(arcs), tol=JOIN_TOL)
    kept_c: list = []
    n3 = 0
    for (cx, cy, r), ly, h in circles:
        for i, ((kx, ky, kr), kl, kh) in enumerate(kept_c):
            if kl == ly and max(abs(cx - kx), abs(cy - ky), abs(r - kr)) <= JOIN_TOL:
                kh.append(h)
                n3 += 1
                break
        else:
            kept_c.append(((cx, cy, r), ly, [h]))
    rep.duplicates_removed += n1 + n2 + n3
    return list(zip(ml, mly, mtg)) + list(zip(ka, kly, ktg)), kept_c


def _unzip(rows):
    return ([r[0] for r in rows], [r[1] for r in rows], [r[2] for r in rows])


def _spline(e, tf, mirror, rep):
    """SPLINE -> true arcs and lines (DXF-Tooling biarc fit), within
    FIT_TOL_MM; the measured worst deviation goes into the report."""
    from convmill.exchange.cleanup import arcfit
    _planar(e)
    if any(abs(p[2]) > 1e-9 for p in e.control_points):
        raise _Unsupported()
    tol = FIT_TOL_MM / MM_PER_IN / tf.scale            # drawing units
    pieces = arcfit.fit_spline(e, tol)
    if not pieces:
        raise _Unsupported()
    ct = e.construction_tool()
    n = max(200, 20 * len(pieces))
    tmax = float(ct.max_t)
    dev = max(min(arcfit._dist_to_piece((p[0], p[1]), pc) for pc in pieces)
              for p in (ct.point(tmax * k / n) for k in range(n + 1)))
    dev_mm = dev * tf.scale * MM_PER_IN
    rep.splines_fitted += 1
    rep.fit_max_dev_mm = max(rep.fit_max_dev_mm, dev_mm)
    out = []
    for pc in pieces:
        if isinstance(pc, arcfit.LineSeg):
            (x0, y0), (x1, y1) = tf(*pc.start), tf(*pc.end)
            out.append(("seg", Line(x0, y0, x1, y1)))
            continue
        (cx, cy), r = pc.center, pc.radius
        if math.dist(pc.start, pc.end) < 1e-9 * max(1.0, r):   # no sweep: not a full circle
            continue
        a_s = math.degrees(math.atan2(pc.start[1] - cy, pc.start[0] - cx))
        a_e = math.degrees(math.atan2(pc.end[1] - cy, pc.end[0] - cx))
        if pc.cw:                                  # CCW from end to start, then flip
            out.append(("seg", _arc(tf, mirror, cx, cy, r, a_e, a_s).reversed()))
        else:
            out.append(("seg", _arc(tf, mirror, cx, cy, r, a_s, a_e)))
    return out


def _bulge(tf, mirror, x0, y0, x1, y1, b):
    if abs(b) < 1e-12:
        (a, c), (d, e) = tf(x0, y0), tf(x1, y1)
        return Line(a, c, d, e)
    theta = 4 * math.atan(b)                        # signed included angle
    chord = math.hypot(x1 - x0, y1 - y0)
    r = chord / (2 * math.sin(abs(theta) / 2))
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    h = r * math.cos(theta / 2)                     # centre distance from chord midpoint
    ux, uy = (x1 - x0) / chord, (y1 - y0) / chord
    nx, ny = -uy, ux
    s = 1 if b > 0 else -1
    cx, cy = mx + nx * h * s, my + ny * h * s
    a0 = math.degrees(math.atan2(y0 - cy, x0 - cx))
    if b > 0:
        a1 = a0 + math.degrees(theta)
        return _arc(tf, mirror, cx, cy, r, a0, a1)
    arc = _arc(tf, mirror, cx, cy, r, math.degrees(math.atan2(y1 - cy, x1 - cx)), a0)
    return arc.reversed()


def _chain(segs, rep):
    """Greedy end-to-end chaining by layer. Splits at branches.

    Yields (segments, source handles in chain order, closed, layer).
    """
    by_layer: dict = {}
    for s, layer, handle in segs:
        by_layer.setdefault(layer, []).append((s, handle))
    for layer, items in by_layer.items():
        remaining = list(items)
        ends: dict = {}
        for s, _ in remaining:
            for p in (s.start, s.end):
                ends[_key(p)] = ends.get(_key(p), 0) + 1
        rep.branches += sum(1 for v in ends.values() if v > 2)
        while remaining:
            chain = [remaining.pop(0)]
            grown = True
            while grown:
                grown = False
                head, tail = chain[0][0], chain[-1][0]
                for i, (s, h) in enumerate(remaining):
                    if _near(tail.end, s.start):
                        chain.append(remaining.pop(i))
                    elif _near(tail.end, s.end):
                        remaining.pop(i); chain.append((s.reversed(), h))
                    elif _near(head.start, s.end):
                        chain.insert(0, remaining.pop(i))
                    elif _near(head.start, s.start):
                        remaining.pop(i); chain.insert(0, (s.reversed(), h))
                    else:
                        continue
                    grown = True
                    break
                if grown and _near(chain[-1][0].end, chain[0][0].start) and len(chain) > 1:
                    break
            segs_ = [s for s, _ in chain]
            closed = _near(segs_[-1].end, segs_[0].start) and (
                len(segs_) > 1 or isinstance(segs_[0], Arc))
            yield segs_, [h for _, hs in chain for h in hs], closed, layer


def _key(p):
    return (round(p[0] / JOIN_TOL), round(p[1] / JOIN_TOL))


def _near(a, b) -> bool:
    return math.dist(a, b) <= JOIN_TOL


# -- export (A4: "Export selected or complete geometry as DXF") ------------------
@dataclass
class DxfExportReport:
    path: str = ""
    entities: int = 0
    skipped: list = field(default_factory=list)       # feature names left out (incomplete)


def export(job, features, path: str, units: str = "inch") -> DxfExportReport:
    """Write features as a DXF in ``units`` ("inch" or "mm"). Outlines are
    exact (lines and arcs as bulged polylines, circles as circles); point
    features become POINTs; text is written as the single-stroke polylines
    that would be engraved, so the drawing matches the cut, not a font.
    Patterns are written as their instances. Layers keep a DXF source
    layer, else name the feature kind."""
    from convmill.geometry import pattern
    from convmill.geometry.features import GeometryIncomplete, points_of, shape_of
    if ezdxf is None:
        raise DxfUnavailable("DXF export needs the optional ezdxf package")
    k = MM_PER_IN if units == "mm" else 1.0
    doc = ezdxf.new(units=4 if units == "mm" else 1)
    msp = doc.modelspace()
    rep = DxfExportReport(path=path)

    def layer_of(f):
        src = f.source if isinstance(f.source, dict) else {}
        name = src.get("layer") or f"CM_{f.kind.upper()}"
        if name not in doc.layers:
            doc.layers.add(name)
        return {"layer": name}

    for f in pattern.expand(job, features):
        try:
            if f.kind == "circle":
                s = shape_of(f)
                msp.add_circle((s.cx * k, s.cy * k), s.r * k, dxfattribs=layer_of(f))
                rep.entities += 1
            elif f.kind in ("rectangle", "slot", "contour"):
                _bulged(msp, shape_of(f).path(), k, layer_of(f))
                rep.entities += 1
            elif f.kind == "text":
                from convmill.geometry.text import strokes_of
                for st in strokes_of(f.params):
                    msp.add_lwpolyline([(x * k, y * k) for x, y in st], dxfattribs=layer_of(f))
                    rep.entities += 1
            elif f.kind in ("points", "bolt_circle", "grid"):
                for x, y in points_of(f):
                    msp.add_point((x * k, y * k), dxfattribs=layer_of(f))
                    rep.entities += 1
            else:
                rep.skipped.append(f.name)
        except GeometryIncomplete:
            rep.skipped.append(f.name)
    doc.saveas(path)
    return rep


def _bulged(msp, path, k, attribs) -> None:
    pts = []
    for seg in path.segments:
        bulge = math.tan(seg.sweep / 4.0) if isinstance(seg, Arc) else 0.0
        pts.append((seg.start[0] * k, seg.start[1] * k, bulge))
    if not path.closed:
        pts.append((path.end[0] * k, path.end[1] * k, 0.0))
    msp.add_lwpolyline(pts, format="xyb", close=path.closed, dxfattribs=attribs)
