"""Exact (analytic) offsets of line/arc chains, closed or open.

Lines shift along their normal, arcs change radius, convex corners get an
arc of radius |d| about the original vertex and concave corners are trimmed
at the true intersection. The result keeps real arcs, so the post writes
G2/G3 instead of a tessellation.

The construction is checked against the Clipper offset of the same chain
(when Clipper is installed): if a segment vanished, a trim ran backwards or
the two disagree by more than ``CHECK_TOL``, ``None`` is returned and the
caller falls back to the tessellated offset and says so.
"""

from __future__ import annotations

import math
from typing import Optional

from convmill.geometry.path import Arc, Line, Path

EPS = 1e-9
CHECK_TOL = 0.0002        # inch, agreement with the Clipper offset


class _Fail(Exception):
    pass


def offset_closed(path: Path, d: float) -> Optional[Path]:
    """Offset a closed CCW path by ``d`` (positive grows it)."""
    if abs(d) < EPS:
        return path
    try:
        out = _build(list(path.segments), d)
    except _Fail:
        return None
    result = Path(tuple(out), True)
    if not _agrees(path, result, d):
        return None
    return result


def offset_open(path: Path, d: float) -> Optional[Path]:
    """Offset an open chain ``d`` to the right of travel (negative: left).

    Joins are built as for closed chains; the ends stay square to the first
    and last segment. ``None`` when a segment vanishes, a trim runs
    backwards, or any point of the result comes closer than ``|d|`` to the
    chain (a gouge), so the caller can refuse rather than cut wrong."""
    if abs(d) < EPS:
        return path
    try:
        out = _build(list(path.segments), d, closed=False)
    except _Fail:
        return None
    result = Path(tuple(out), False)
    from convmill.geometry.contour import TESS_TOL
    src = path.sample(TESS_TOL)
    mine = result.sample(TESS_TOL)
    if _min_dist_open(mine[::max(1, len(mine) // 400)], src) < abs(d) - CHECK_TOL:
        return None
    return result


def _min_dist_open(points, poly_pts):
    best = math.inf
    for x, y in points:
        for (x0, y0), (x1, y1) in zip(poly_pts, poly_pts[1:]):
            dx, dy = x1 - x0, y1 - y0
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / L2))
            best = min(best, math.hypot(x - x0 - t * dx, y - y0 - t * dy))
    return best


def _tan_start(s):
    if isinstance(s, Line):
        L = s.length
        return ((s.x1 - s.x0) / L, (s.y1 - s.y0) / L)
    k = 1 if s.sweep > 0 else -1
    return (-math.sin(s.a0) * k, math.cos(s.a0) * k)


def _tan_end(s):
    if isinstance(s, Line):
        return _tan_start(s)
    a = s.a0 + s.sweep
    k = 1 if s.sweep > 0 else -1
    return (-math.sin(a) * k, math.cos(a) * k)


def _shift(s, d):
    if isinstance(s, Line):
        tx, ty = _tan_start(s)
        nx, ny = ty, -tx                      # right of travel = outside of a CCW path
        return Line(s.x0 + nx * d, s.y0 + ny * d, s.x1 + nx * d, s.y1 + ny * d)
    r = s.r + d if s.sweep > 0 else s.r - d
    if r <= EPS:
        raise _Fail()
    return Arc(s.cx, s.cy, r, s.a0, s.sweep)


def _build(segs, d, closed: bool = True):
    shifted = [_shift(s, d) for s in segs]
    n = len(segs)
    starts = [s.start for s in shifted]
    ends = [s.end for s in shifted]
    joins = [None] * n                        # arc inserted after segment i
    for i in range(n if closed else n - 1):
        j = (i + 1) % n
        t0, t1 = _tan_end(segs[i]), _tan_start(segs[j])
        cross = t0[0] * t1[1] - t0[1] * t1[0]
        dot = t0[0] * t1[0] + t0[1] * t1[1]
        if abs(cross) < 1e-9 and dot > 0:
            continue                          # tangent: offsets meet
        vx, vy = segs[i].end
        if cross * d > 0:                     # offset side is outside the corner
            a0 = math.atan2(ends[i][1] - vy, ends[i][0] - vx)
            a1 = math.atan2(starts[j][1] - vy, starts[j][0] - vx)
            sweep = a1 - a0
            if cross > 0:
                sweep %= 2 * math.pi
            else:
                sweep = -((-sweep) % (2 * math.pi))
            joins[i] = Arc(vx, vy, abs(d), a0, sweep)
        else:
            x = _intersect(shifted[i], shifted[j], (vx, vy))
            shifted[i] = _trim_end(shifted[i], x)
            shifted[j] = _trim_start(shifted[j], x)
    out = []
    for i in range(n):
        out.append(shifted[i])
        if joins[i] is not None:
            out.append(joins[i])
    # continuity check
    for a, b in zip(out, out[1:] + (out[:1] if closed else [])):
        if math.dist(a.end, b.start) > 1e-6:
            raise _Fail()
    return out


def _trim_end(s, p):
    if isinstance(s, Line):
        new = Line(s.x0, s.y0, p[0], p[1])
        if new.length < EPS or _dot(_tan_start(new), _tan_start(s)) < 0:
            raise _Fail()
        return new
    a1 = math.atan2(p[1] - s.cy, p[0] - s.cx)
    sweep = _same_sense(a1 - s.a0, s.sweep)
    if abs(sweep) > abs(s.sweep) + 1e-9 or abs(sweep) < EPS:
        raise _Fail()
    return Arc(s.cx, s.cy, s.r, s.a0, sweep)


def _trim_start(s, p):
    if isinstance(s, Line):
        new = Line(p[0], p[1], s.x1, s.y1)
        if new.length < EPS or _dot(_tan_start(new), _tan_start(s)) < 0:
            raise _Fail()
        return new
    a0 = math.atan2(p[1] - s.cy, p[0] - s.cx)
    end = s.a0 + s.sweep
    sweep = _same_sense(end - a0, s.sweep)
    if abs(sweep) > abs(s.sweep) + 1e-9 or abs(sweep) < EPS:
        raise _Fail()
    return Arc(s.cx, s.cy, s.r, a0, sweep)


def _same_sense(delta, ref):
    if ref > 0:
        return delta % (2 * math.pi)
    return -((-delta) % (2 * math.pi))


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _intersect(a, b, near):
    pts = _xs(a, b)
    if not pts:
        raise _Fail()
    return min(pts, key=lambda p: math.dist(p, near))


def _xs(a, b):
    if isinstance(a, Line) and isinstance(b, Line):
        x1, y1, x2, y2 = a.x0, a.y0, a.x1, a.y1
        x3, y3, x4, y4 = b.x0, b.y0, b.x1, b.y1
        den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        if abs(den) < 1e-15:
            return []
        t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
        return [(x1 + t * (x2 - x1), y1 + t * (y2 - y1))]
    if isinstance(a, Arc) and isinstance(b, Line):
        return _line_circle(b, a)
    if isinstance(a, Line) and isinstance(b, Arc):
        return _line_circle(a, b)
    return _circle_circle(a, b)


def _line_circle(ln, c):
    dx, dy = ln.x1 - ln.x0, ln.y1 - ln.y0
    fx, fy = ln.x0 - c.cx, ln.y0 - c.cy
    A = dx * dx + dy * dy
    B = 2 * (fx * dx + fy * dy)
    C = fx * fx + fy * fy - c.r * c.r
    disc = B * B - 4 * A * C
    if disc < 0 or A < 1e-18:
        return []
    s = math.sqrt(disc)
    return [(ln.x0 + t * dx, ln.y0 + t * dy) for t in ((-B - s) / (2 * A), (-B + s) / (2 * A))]


def _circle_circle(a, b):
    d = math.dist((a.cx, a.cy), (b.cx, b.cy))
    if d < 1e-12 or d > a.r + b.r or d < abs(a.r - b.r):
        return []
    x = (d * d + a.r * a.r - b.r * b.r) / (2 * d)
    h = math.sqrt(max(a.r * a.r - x * x, 0.0))
    ux, uy = (b.cx - a.cx) / d, (b.cy - a.cy) / d
    mx, my = a.cx + ux * x, a.cy + uy * x
    return [(mx - uy * h, my + ux * h), (mx + uy * h, my - ux * h)]


def _agrees(src: Path, result: Path, d: float) -> bool:
    """Cross-check against Clipper; without Clipper, check orientation only."""
    if result.is_ccw != src.is_ccw:
        return False
    from convmill.geometry import polygon as poly
    if not poly.available():
        return True
    from convmill.geometry.contour import TESS_TOL
    src_pts = src.sample(TESS_TOL)[:-1]
    rings = poly.offset_ring(src_pts, d)
    if len(rings) != 1:
        return False
    ring = rings[0]
    mine = result.sample(TESS_TOL)
    return _max_dist(mine[::max(1, len(mine) // 400)], ring) < CHECK_TOL and \
        _max_dist(ring[::max(1, len(ring) // 400)], mine) < CHECK_TOL


def _max_dist(points, poly_pts):
    segs = list(zip(poly_pts, poly_pts[1:] + poly_pts[:1]))
    worst = 0.0
    for x, y in points:
        best = math.inf
        for (x0, y0), (x1, y1) in segs:
            dx, dy = x1 - x0, y1 - y0
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / L2))
            best = min(best, math.hypot(x - x0 - t * dx, y - y0 - t * dy))
            if best < 1e-7:
                break
        worst = max(worst, best)
    return worst
