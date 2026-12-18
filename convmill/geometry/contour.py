"""General chains of lines and arcs (from DXF or drawing).

Segments are stored analytically. Offsetting a general contour goes through
``geometry.polygon`` (Clipper), which works on a tessellation within
``TESS_TOL``; analytic shapes keep their exact offsets in ``shapes``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from convmill.geometry.path import Arc, Line, Path
from convmill.geometry.shapes import Shape

TESS_TOL = 0.00005          # inch, chord error when tessellating arcs (1.3 um)


def segment_from_dict(d: dict):
    if d.get("t") == "A":
        return Arc(d["cx"], d["cy"], d["r"], d["a0"], d["sweep"])
    return Line(d["x0"], d["y0"], d["x1"], d["y1"])


def segment_to_dict(s) -> dict:
    if isinstance(s, Arc):
        return {"t": "A", "cx": s.cx, "cy": s.cy, "r": s.r, "a0": s.a0, "sweep": s.sweep}
    return {"t": "L", "x0": s.x0, "y0": s.y0, "x1": s.x1, "y1": s.y1}


@dataclass(frozen=True)
class Contour(Shape):
    segments: tuple
    closed: bool = True

    def path(self) -> Path:
        p = Path(self.segments, self.closed)
        if self.closed and not p.is_ccw:
            p = p.reversed()
        return p

    def polygon(self, tol: float = TESS_TOL) -> list:
        """Tessellated outline (CCW when closed), without the repeated end point."""
        pts = self.path().sample(tol)
        if self.closed and len(pts) > 1 and math.dist(pts[0], pts[-1]) < 1e-9:
            pts = pts[:-1]
        return pts

    @property
    def area(self) -> float:
        return abs(self.path().signed_area()) if self.closed else 0.0

    @property
    def center(self):
        pts = self.polygon(0.001)
        if not self.closed or len(pts) < 3:
            xs, ys = zip(*pts)
            return (sum(xs) / len(xs), sum(ys) / len(ys))
        a = cx = cy = 0.0
        for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
            c = x0 * y1 - x1 * y0
            a += c
            cx += (x0 + x1) * c
            cy += (y0 + y1) * c
        if abs(a) < 1e-12:
            return pts[0]
        return (cx / (3 * a), cy / (3 * a))

    @property
    def inradius(self) -> float:
        x0, y0, x1, y1 = self.bounds()
        return min(x1 - x0, y1 - y0) / 2          # upper bound; Clipper decides

    @property
    def min_corner_radius(self) -> float:
        """0 when the region has a sharp convex corner (unreachable from
        inside a pocket), else the smallest convex arc radius."""
        if not self.closed:
            return 0.0
        path = self.path()
        best = math.inf
        segs = path.segments
        for i, s in enumerate(segs):
            if isinstance(s, Arc) and s.ccw:
                best = min(best, s.r)
            nxt = segs[(i + 1) % len(segs)]
            t0 = _tangent(s, end=True)
            t1 = _tangent(nxt, end=False)
            cross = t0[0] * t1[1] - t0[1] * t1[0]
            dot = t0[0] * t1[0] + t0[1] * t1[1]
            if cross > 1e-6 and dot < 0.9999:
                return 0.0                         # sharp convex corner
        return best if best < math.inf else 1e9

    def offset(self, d: float) -> Optional[Shape]:
        raise NotImplementedError("general contours offset through geometry.polygon")

    def contains(self, x: float, y: float) -> bool:
        return point_in_polygon(x, y, self.polygon(0.001))


def _tangent(seg, end: bool):
    if isinstance(seg, Line):
        L = seg.length or 1.0
        return ((seg.x1 - seg.x0) / L, (seg.y1 - seg.y0) / L)
    a = seg.a0 + (seg.sweep if end else 0.0)
    s = 1 if seg.ccw else -1
    return (-math.sin(a) * s, math.cos(a) * s)


def point_in_polygon(x: float, y: float, pts: list) -> bool:
    inside = False
    n = len(pts)
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i], pts[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            xc = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
            if xc > x:
                inside = not inside
    return inside
