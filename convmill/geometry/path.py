"""Planar paths built from lines and arcs. Analytic, inch units, no kernel.

Arcs are stored by centre, radius, start angle and signed sweep (positive is
counter-clockwise), so the post can emit exact G2/G3 and preview can sample
them at whatever resolution it likes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Union

EPS = 1e-9
TAU = 2 * math.pi


@dataclass(frozen=True)
class Line:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def start(self):
        return (self.x0, self.y0)

    @property
    def end(self):
        return (self.x1, self.y1)

    @property
    def length(self) -> float:
        return math.hypot(self.x1 - self.x0, self.y1 - self.y0)

    def reversed(self) -> "Line":
        return Line(self.x1, self.y1, self.x0, self.y0)

    def sample(self, _tol: float = 0.0) -> list:
        return [self.start, self.end]


@dataclass(frozen=True)
class Arc:
    cx: float
    cy: float
    r: float
    a0: float          # radians
    sweep: float       # radians, + is CCW

    @property
    def start(self):
        return (self.cx + self.r * math.cos(self.a0), self.cy + self.r * math.sin(self.a0))

    @property
    def end(self):
        a = self.a0 + self.sweep
        return (self.cx + self.r * math.cos(a), self.cy + self.r * math.sin(a))

    @property
    def ccw(self) -> bool:
        return self.sweep > 0

    @property
    def length(self) -> float:
        return abs(self.sweep) * self.r

    def reversed(self) -> "Arc":
        return Arc(self.cx, self.cy, self.r, self.a0 + self.sweep, -self.sweep)

    def sample(self, tol: float = 0.0005) -> list:
        n = arc_steps(self.r, abs(self.sweep), tol)
        return [(self.cx + self.r * math.cos(self.a0 + self.sweep * i / n),
                 self.cy + self.r * math.sin(self.a0 + self.sweep * i / n))
                for i in range(n + 1)]


Segment = Union[Line, Arc]


def arc_steps(r: float, sweep: float, tol: float) -> int:
    if r <= tol or sweep <= 0:
        return 1
    step = 2 * math.acos(max(-1.0, min(1.0, 1 - tol / r)))
    return max(2, min(720, int(math.ceil(sweep / max(step, 1e-3)))))


@dataclass(frozen=True)
class Path:
    segments: tuple
    closed: bool = True

    @property
    def start(self):
        return self.segments[0].start

    @property
    def end(self):
        return self.segments[-1].end

    @property
    def length(self) -> float:
        return sum(s.length for s in self.segments)

    def reversed(self) -> "Path":
        return Path(tuple(s.reversed() for s in reversed(self.segments)), self.closed)

    def sample(self, tol: float = 0.0005) -> list:
        pts = []
        for s in self.segments:
            p = s.sample(tol)
            pts.extend(p if not pts else p[1:])
        return pts

    def signed_area(self) -> float:
        pts = self.sample(0.001)
        return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))

    @property
    def is_ccw(self) -> bool:
        return self.signed_area() > 0


def rotate(x: float, y: float, cx: float, cy: float, angle_rad: float):
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    dx, dy = x - cx, y - cy
    return (cx + dx * c - dy * s, cy + dx * s + dy * c)
