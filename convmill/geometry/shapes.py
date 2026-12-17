"""Analytic closed shapes with exact offsets.

Every first-release region shape is a rounded rectangle, a circle or a
stadium (straight slot). Each is convex, so an offset is the same kind of
shape and stays analytic: no polygon kernel, no tolerance loss. Irregular
contours arrive with DXF in P3 behind the same ``Shape`` interface.

``offset(d)``: positive grows the shape, negative shrinks it. ``None`` means
the offset shape vanished; a shape with zero width degenerates to its
centre line (``centerline``) which pocketing uses for its last pass.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from convmill.geometry.path import EPS, Arc, Line, Path, rotate


class Shape:
    def offset(self, d: float) -> Optional["Shape"]:
        raise NotImplementedError

    def path(self) -> Path:
        """Closed, counter-clockwise, starting at the midpoint of the -Y side."""
        raise NotImplementedError

    def centerline(self) -> Optional[Path]:
        """Medial line for a shape whose inward offset collapses to a line."""
        return None

    @property
    def center(self) -> tuple:
        raise NotImplementedError

    @property
    def inradius(self) -> float:
        """Largest inward offset before the shape vanishes."""
        raise NotImplementedError

    @property
    def min_corner_radius(self) -> float:
        """Smallest concave-from-inside corner radius (for reach checks)."""
        raise NotImplementedError

    def bounds(self) -> tuple:
        xs, ys = zip(*self.path().sample(0.002))
        return (min(xs), min(ys), max(xs), max(ys))


@dataclass(frozen=True)
class Circle(Shape):
    cx: float
    cy: float
    r: float

    def offset(self, d):
        r = self.r + d
        return Circle(self.cx, self.cy, r) if r > EPS else None

    def path(self):
        return Path((Arc(self.cx, self.cy, self.r, -math.pi / 2, 2 * math.pi),))

    @property
    def center(self):
        return (self.cx, self.cy)

    @property
    def inradius(self):
        return self.r

    @property
    def min_corner_radius(self):
        return self.r


@dataclass(frozen=True)
class RoundedRect(Shape):
    cx: float
    cy: float
    w: float
    h: float
    r: float = 0.0          # corner radius
    angle: float = 0.0      # degrees, about the centre

    def offset(self, d):
        w, h = self.w + 2 * d, self.h + 2 * d
        if w < -EPS or h < -EPS or (w <= EPS and h <= EPS):
            return None
        return RoundedRect(self.cx, self.cy, max(w, 0.0), max(h, 0.0),
                           max(self.r + d, 0.0), self.angle)

    @property
    def center(self):
        return (self.cx, self.cy)

    @property
    def inradius(self):
        return min(self.w, self.h) / 2

    @property
    def min_corner_radius(self):
        return self.r

    def centerline(self):
        if min(self.w, self.h) > EPS:
            return None
        half = max(self.w, self.h) / 2
        if self.w >= self.h:
            pts = [(self.cx - half, self.cy), (self.cx + half, self.cy)]
        else:
            pts = [(self.cx, self.cy - half), (self.cx, self.cy + half)]
        a = math.radians(self.angle)
        (x0, y0), (x1, y1) = (rotate(x, y, self.cx, self.cy, a) for x, y in pts)
        return Path((Line(x0, y0, x1, y1),), closed=False)

    def path(self):
        r = min(self.r, self.w / 2, self.h / 2)
        hw, hh = self.w / 2, self.h / 2
        cx, cy = self.cx, self.cy
        segs = []
        # Start mid bottom edge, go CCW: bottom, right, top, left.
        corners = [(hw - r, -hh + r, -math.pi / 2), (hw - r, hh - r, 0.0),
                   (-hw + r, hh - r, math.pi / 2), (-hw + r, -hh + r, math.pi)]
        x, y = 0.0, -hh
        for ccx, ccy, a0 in corners:
            sx, sy = ccx + r * math.cos(a0), ccy + r * math.sin(a0)
            if math.hypot(sx - x, sy - y) > EPS:
                segs.append(("L", x, y, sx, sy))
            if r > EPS:
                segs.append(("A", ccx, ccy, r, a0))
            x, y = ccx + r * math.cos(a0 + math.pi / 2), ccy + r * math.sin(a0 + math.pi / 2)
        if math.hypot(x, y + hh) > EPS:
            segs.append(("L", x, y, 0.0, -hh))
        a = math.radians(self.angle)
        out = []
        for s in segs:
            if s[0] == "L":
                x0, y0 = rotate(cx + s[1], cy + s[2], cx, cy, a)
                x1, y1 = rotate(cx + s[3], cy + s[4], cx, cy, a)
                out.append(Line(x0, y0, x1, y1))
            else:
                ax, ay = rotate(cx + s[1], cy + s[2], cx, cy, a)
                out.append(Arc(ax, ay, s[3], s[4] + a, math.pi / 2))
        return Path(tuple(out))


@dataclass(frozen=True)
class Stadium(Shape):
    """Straight slot: the set of points within ``r`` of segment p0-p1."""
    x0: float
    y0: float
    x1: float
    y1: float
    r: float

    def offset(self, d):
        r = self.r + d
        if r > EPS:
            return Stadium(self.x0, self.y0, self.x1, self.y1, r)
        if r > -EPS and self._len > EPS:
            return Stadium(self.x0, self.y0, self.x1, self.y1, 0.0)
        return None

    @property
    def _len(self):
        return math.hypot(self.x1 - self.x0, self.y1 - self.y0)

    @property
    def center(self):
        return ((self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2)

    @property
    def inradius(self):
        return self.r

    @property
    def min_corner_radius(self):
        return self.r

    def centerline(self):
        if self.r > EPS:
            return None
        return Path((Line(self.x0, self.y0, self.x1, self.y1),), closed=False)

    def path(self):
        L = self._len
        if L <= EPS:
            return Circle(self.x0, self.y0, self.r).path()
        ux, uy = (self.x1 - self.x0) / L, (self.y1 - self.y0) / L
        nx, ny = uy, -ux            # right-hand normal
        a = math.atan2(uy, ux)
        r = self.r
        mx, my = self.center
        # start at the midpoint of the right side, run toward p1, CCW
        p_r0 = (self.x0 + nx * r, self.y0 + ny * r)
        p_r1 = (self.x1 + nx * r, self.y1 + ny * r)
        p_l1 = (self.x1 - nx * r, self.y1 - ny * r)
        p_l0 = (self.x0 - nx * r, self.y0 - ny * r)
        start = (mx + nx * r, my + ny * r)
        return Path((Line(*start, *p_r1), Arc(self.x1, self.y1, r, a - math.pi / 2, math.pi),
                     Line(*p_l1, *p_l0), Arc(self.x0, self.y0, r, a + math.pi / 2, math.pi),
                     Line(*p_r0, *start)))
