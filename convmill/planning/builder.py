"""Move builder: tracks the current point so strategies stay declarative."""

from __future__ import annotations

import math
from typing import Optional

from convmill.geometry.path import Arc, Line, Path
from convmill.planning.moves import ArcMove, Feed, Rapid


class PlanError(ValueError):
    """A strategy cannot produce a valid path. Becomes an Error finding."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class Builder:
    def __init__(self, x=None, y=None, z=None):
        self.x, self.y, self.z = x, y, z
        self.moves: list = []

    # -- positioning -----------------------------------------------------
    def mark_pass(self, index: int, count: int, z: float, label: str = "ROUGHING") -> None:
        """Note a numbered depth level for the program comments."""
        from convmill.planning.moves import Pass
        if count > 1:
            self.moves.append(Pass(index, count, z, label))

    def rapid(self, x=None, y=None, z=None, purpose: str = "position") -> None:
        x, y, z = self._fill(x, y, z)
        if (x, y, z) == (self.x, self.y, self.z):
            return
        self.moves.append(Rapid(x if x != self.x else None, y if y != self.y else None,
                                z if z != self.z else None, purpose))
        self.x, self.y, self.z = x, y, z

    def rapid_z(self, z: float, purpose: str = "retract") -> None:
        self.rapid(z=z, purpose=purpose)

    def rapid_xy(self, x: float, y: float) -> None:
        self.rapid(x=x, y=y)

    def feed(self, x=None, y=None, z=None, *, f: float, purpose: str) -> None:
        x, y, z = self._fill(x, y, z)
        if _same((x, y, z), (self.x, self.y, self.z)):
            return
        self.moves.append(Feed(x, y, z, f, purpose))
        self.x, self.y, self.z = x, y, z

    def arc(self, arc: Arc, z: Optional[float] = None, *, f: float, purpose: str) -> None:
        """Single arc (|sweep| <= 360 deg) from the current point."""
        ex, ey = arc.end
        self.moves.append(ArcMove(ex, ey, z, arc.cx - self.x, arc.cy - self.y,
                                  not arc.ccw, f, purpose))
        self.x, self.y = ex, ey
        if z is not None:
            self.z = z

    def follow(self, path: Path, *, f: float, purpose: str, z: Optional[float] = None,
               edge=None) -> None:
        """Feed along a path from its start (the builder must already be there).

        ``edge = (tool radius, material on the right of travel)`` keeps the
        cutting edge at ``f`` on arcs that wrap the cutter (see edge_feed)."""
        if z is not None:
            self.feed(z=z, f=f, purpose=purpose)
        for seg in path.segments:
            if isinstance(seg, Line):
                self.feed(seg.x1, seg.y1, f=f, purpose=purpose)
            else:
                self.arc(seg, f=edge_feed(seg, f, *edge) if edge else f, purpose=purpose)

    def helix(self, cx: float, cy: float, radius: float, z_from: float, z_to: float,
              pitch: float, *, ccw: bool, f: float, purpose: str) -> None:
        """Helix around (cx, cy) starting at angle 0 (the builder must be at
        (cx + radius, cy, z_from)). One move per turn (single-turn arcs)."""
        dz = z_to - z_from
        turns = abs(dz) / pitch if pitch > 0 and abs(dz) > 1e-9 else 1.0
        full = int(math.floor(turns + 1e-9))
        sign = 1 if ccw else -1
        z = z_from
        for _ in range(full):
            z += dz / turns
            self._turn(cx, cy, radius, sign * 2 * math.pi, z, f, purpose)
        rest = turns - full
        if rest > 1e-6:
            self._turn(cx, cy, radius, sign * 2 * math.pi * rest, z_to, f, purpose)
        if self.z != z_to:          # numerical safety
            self.z = z_to

    def _turn(self, cx, cy, radius, sweep, z, f, purpose):
        a0 = math.atan2(self.y - cy, self.x - cx)
        self.arc(Arc(cx, cy, radius, a0, sweep), z, f=f, purpose=purpose)

    def _fill(self, x, y, z):
        return (self.x if x is None else x, self.y if y is None else y,
                self.z if z is None else z)


EDGE_FEED_MIN = 0.3        # never below 30% of the programmed feed


def edge_feed(arc: Arc, f: float, tool_radius: float, material_right: bool) -> float:
    """Centre-line feed for an arc whose wall wraps around the cutter.

    Where the material is on the outside of the arc (a concave wall: inside
    a pocket or a round boss's mirror), the cutting edge travels on radius
    r + tool radius, faster than the centre-line. Slowing the centre to
    f x r / (r + R) keeps the edge, and the chip, at the programmed feed.
    Convex walls are left at ``f``."""
    concave = arc.ccw if material_right else not arc.ccw
    if not concave or tool_radius <= 0 or arc.r <= 0:
        return f
    k = arc.r / (arc.r + tool_radius)
    if k > 0.95:
        return f
    return round(f * max(k, EDGE_FEED_MIN), 3)


def _same(a, b, eps=1e-9):
    return all((p is None and q is None) or (p is not None and q is not None and abs(p - q) < eps)
               for p, q in zip(a, b))


def depth_levels(top: float, bottom: float, step: Optional[float]) -> list:
    """Evenly divided cutting levels from just below ``top`` to ``bottom``."""
    span = top - bottom
    if span <= 1e-9:
        return [bottom]
    if not step or step <= 0 or step >= span:
        return [bottom]
    n = int(math.ceil(span / step - 1e-9))
    return [top - span * (i + 1) / n for i in range(n)]
