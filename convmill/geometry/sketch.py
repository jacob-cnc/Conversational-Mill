"""Construct single lines and arcs from operator input (Geometry > Line / Arc).

Every constructor returns an analytic ``Line`` or ``Arc`` (path.py) or raises
``SketchError`` with a sentence the dialog can show. Nothing here guesses:
where the input admits more than one arc (end points plus a radius), the
caller names which one with ``direction`` and ``size``, and
``radius_candidates`` lists all of them so the GUI can draw them and let the
operator click the arc they mean.

Arc modes (the usual conversational set):

* ``center``  - start, end, centre, direction
* ``radius``  - start, end, radius, direction, short or long way round
* ``three``   - start, a point on the arc, end (direction follows the points)
* ``angles``  - centre, radius, start and end angle, direction
* ``tangent`` - continues the previous segment's direction to an end point

Units are whatever the caller uses (the job stores inches); angles in
degrees at this boundary, radians inside ``Arc``.
"""

from __future__ import annotations

import math
from typing import Optional

from convmill.geometry.path import Arc, Line

TAU = 2 * math.pi
ON_CIRCLE_TOL = 0.0005      # inch: end point must lie on the start's circle
MIN_LEN = 1e-6


class SketchError(ValueError):
    pass


def _xy(p, name):
    if p is None or len(p) < 2 or any(v is None for v in p[:2]):
        raise SketchError(f"{name} needs both X and Y")
    return (float(p[0]), float(p[1]))


# -- lines ---------------------------------------------------------------
def line(start, end) -> Line:
    (x0, y0), (x1, y1) = _xy(start, "Start"), _xy(end, "End")
    if math.hypot(x1 - x0, y1 - y0) < MIN_LEN:
        raise SketchError("Start and end are the same point")
    return Line(x0, y0, x1, y1)


def line_polar(start, length: float, angle_deg: float) -> Line:
    x0, y0 = _xy(start, "Start")
    if length is None or length <= MIN_LEN:
        raise SketchError("Length must be more than zero")
    a = math.radians(angle_deg or 0.0)
    return Line(x0, y0, x0 + length * math.cos(a), y0 + length * math.sin(a))


# -- arcs ----------------------------------------------------------------
def _sweep(a0: float, a1: float, ccw: bool) -> float:
    """Signed sweep from a0 to a1 in the given direction; equal angles give
    a full turn."""
    d = ((a1 - a0) if ccw else (a0 - a1)) % TAU
    if d < 1e-12 or TAU - d < 1e-12:
        d = TAU
    return d if ccw else -d


def arc_center(start, end, center, ccw: bool) -> Arc:
    """Start, end and centre. The radius comes from the start; the end must
    lie on the same circle within ``ON_CIRCLE_TOL``. Equal start and end
    make a full circle."""
    s, e, c = _xy(start, "Start"), _xy(end, "End"), _xy(center, "Centre")
    r = math.dist(s, c)
    if r < MIN_LEN:
        raise SketchError("The centre is on the start point")
    off = abs(math.dist(e, c) - r)
    if off > ON_CIRCLE_TOL:
        raise SketchError(f"The end point is {off:.4f} in off the circle through the start "
                          f"(radius {r:.4f} in)")
    a0 = math.atan2(s[1] - c[1], s[0] - c[0])
    a1 = math.atan2(e[1] - c[1], e[0] - c[0])
    return Arc(c[0], c[1], r, a0, _sweep(a0, a1, ccw))


def radius_candidates(start, end, radius: float) -> list:
    """Every arc from start to end with this radius, as
    [(direction, size, Arc)] with direction "ccw"/"cw" and size
    "short"/"long". Four arcs, or two when the chord is a diameter."""
    s, e = _xy(start, "Start"), _xy(end, "End")
    if radius is None or radius <= MIN_LEN:
        raise SketchError("Radius must be more than zero")
    chord = math.dist(s, e)
    if chord < MIN_LEN:
        raise SketchError("Start and end are the same point: use Centre + angles for a circle")
    half = chord / 2
    if radius < half - ON_CIRCLE_TOL:
        raise SketchError(f"Radius {radius:.4f} in is too small: the points are "
                          f"{chord:.4f} in apart (radius at least {half:.4f} in)")
    r = max(radius, half)
    h = math.sqrt(max(r * r - half * half, 0.0))
    mx, my = (s[0] + e[0]) / 2, (s[1] + e[1]) / 2
    ux, uy = (e[0] - s[0]) / chord, (e[1] - s[1]) / chord
    left = (mx - uy * h, my + ux * h)          # centre left of start->end
    right = (mx + uy * h, my - ux * h)
    out = []
    # CCW travel bulges right of the chord when the centre is on the left
    for direction, size, c in (("ccw", "short", left), ("ccw", "long", right),
                               ("cw", "short", right), ("cw", "long", left)):
        if h < 1e-9 and size == "long":
            continue                          # semicircle: short and long coincide
        a0 = math.atan2(s[1] - c[1], s[0] - c[0])
        a1 = math.atan2(e[1] - c[1], e[0] - c[0])
        out.append((direction, size, Arc(c[0], c[1], r, a0, _sweep(a0, a1, direction == "ccw"))))
    return out


def arc_radius(start, end, radius: float, ccw: bool, size: str = "short") -> Arc:
    want = ("ccw" if ccw else "cw", size)
    cands = radius_candidates(start, end, radius)
    for d, sz, a in cands:
        if (d, sz) == want:
            return a
    return next(a for d, _, a in cands if d == want[0])     # semicircle


def arc_three(start, through, end) -> Arc:
    s, m, e = _xy(start, "Start"), _xy(through, "Point on arc"), _xy(end, "End")
    ax, ay = s
    bx, by = m
    cx, cy = e
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        raise SketchError("The three points are in a straight line")
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    ccw = d > 0                       # orientation of start, through, end
    r = math.dist(s, (ux, uy))
    a0 = math.atan2(ay - uy, ax - ux)
    a1 = math.atan2(cy - uy, cx - ux)
    return Arc(ux, uy, r, a0, _sweep(a0, a1, ccw))


def arc_angles(center, radius: float, start_deg: float, end_deg: float, ccw: bool) -> Arc:
    cx, cy = _xy(center, "Centre")
    if radius is None or radius <= MIN_LEN:
        raise SketchError("Radius must be more than zero")
    a0, a1 = math.radians(start_deg or 0.0), math.radians(end_deg or 0.0)
    return Arc(cx, cy, radius, a0, _sweep(a0, a1, ccw))


def arc_tangent(start, direction, end) -> Arc:
    """The arc leaving ``start`` along the unit-ish vector ``direction``
    (the previous segment's end tangent) and ending at ``end``."""
    s, e = _xy(start, "Start"), _xy(end, "End")
    tx, ty = direction
    n = math.hypot(tx, ty)
    if n < 1e-12:
        raise SketchError("No direction to be tangent to")
    tx, ty = tx / n, ty / n
    vx, vy = e[0] - s[0], e[1] - s[1]
    cross = tx * vy - ty * vx
    if abs(cross) < 1e-9 * max(1.0, math.hypot(vx, vy)):
        raise SketchError("The end point is straight ahead: use a line")
    # centre on the normal at start: c = s + k * n_left; |c - e| = |k|
    nx, ny = -ty, tx
    k = (vx * vx + vy * vy) / (2 * (vx * nx + vy * ny))
    c = (s[0] + k * nx, s[1] + k * ny)
    ccw = cross > 0
    a0 = math.atan2(s[1] - c[1], s[0] - c[0])
    a1 = math.atan2(e[1] - c[1], e[0] - c[0])
    return Arc(c[0], c[1], abs(k), a0, _sweep(a0, a1, ccw))


def end_tangent(seg) -> tuple:
    """Unit direction of travel at the end of a segment."""
    if isinstance(seg, Line):
        L = seg.length or 1.0
        return ((seg.x1 - seg.x0) / L, (seg.y1 - seg.y0) / L)
    a = seg.a0 + seg.sweep
    k = 1 if seg.sweep > 0 else -1
    return (-math.sin(a) * k, math.cos(a) * k)


def describe(seg) -> str:
    """One line for the dialog's read-out."""
    if isinstance(seg, Line):
        ang = math.degrees(math.atan2(seg.y1 - seg.y0, seg.x1 - seg.x0))
        return f"Line {seg.length:.4f} in at {ang:.2f} deg"
    sx, sy = seg.start
    ex, ey = seg.end
    return (f"{'CCW' if seg.sweep > 0 else 'CW'} arc R{seg.r:.4f} in, "
            f"{abs(math.degrees(seg.sweep)):.2f} deg, centre ({seg.cx:.4f}, {seg.cy:.4f}), "
            f"end ({ex:.4f}, {ey:.4f})")


# -- snap points -----------------------------------------------------------
def snap_points(features) -> list:
    """[(label, x, y)] of every point an operator may want to reuse: point
    features, region centres, contour and outline end points and arc
    centres. Duplicates (within 1e-6) keep their first label."""
    from convmill.geometry.features import GeometryIncomplete, points_of, shape_of
    out, seen = [], set()

    def add(label, x, y):
        key = (round(x, 6), round(y, 6))
        if key not in seen:
            seen.add(key)
            out.append((label, x, y))

    for f in features:
        try:
            if f.kind in ("points", "bolt_circle", "grid"):
                for i, (x, y) in enumerate(points_of(f), 1):
                    add(f"{f.name} point {i}", x, y)
                continue
            if f.kind not in ("rectangle", "circle", "slot", "contour"):
                continue
            shape = shape_of(f)
            segs = shape.path().segments if f.kind != "contour" else shape.segments
            if f.kind != "contour" or shape.closed:
                cx, cy = shape.center
                add(f"{f.name} centre", cx, cy)
            for i, s in enumerate(segs, 1):
                add(f"{f.name} {'start' if i == 1 and f.kind == 'contour' else f'vertex {i}'}",
                    *s.start)
                if isinstance(s, Arc) and f.kind in ("contour", "slot"):
                    add(f"{f.name} arc {i} centre", s.cx, s.cy)
            if f.kind == "contour" and not shape.closed:
                add(f"{f.name} end", *segs[-1].end)
        except (GeometryIncomplete, ValueError):
            continue
    return out


def nearest(points, x: float, y: float, within: float) -> Optional[tuple]:
    best, bd = None, within
    for label, px, py in points:
        d = math.hypot(px - x, py - y)
        if d <= bd:
            best, bd = (label, px, py), d
    return best


def flip_arc(arc: Arc) -> Arc:
    """The same arc mirrored across its chord: same ends, same radius and
    size, bulging the other way. A full circle has no chord to flip over."""
    s, e = arc.start, arc.end
    dx, dy = e[0] - s[0], e[1] - s[1]
    L2 = dx * dx + dy * dy
    if L2 < MIN_LEN ** 2:
        raise SketchError("A full circle can't be flipped")
    t = ((arc.cx - s[0]) * dx + (arc.cy - s[1]) * dy) / L2
    fx, fy = s[0] + t * dx, s[1] + t * dy            # foot of the centre on the chord
    a0 = math.atan2(s[1] - (2 * fy - arc.cy), s[0] - (2 * fx - arc.cx))
    return Arc(2 * fx - arc.cx, 2 * fy - arc.cy, arc.r, a0, -arc.sweep)
