"""Copy, array, pattern and mirror features (Duplicate with options).

A ``Xform`` is a 2D similarity: uniform scale, optional mirror, rotation,
then shift: ``p' = R(angle) * (mirror ? (x, -y) : (x, y)) * scale + (dx, dy)``.
Scaling multiplies every size (widths, diameters, radii, spacing). Every feature kind
maps exactly: centres and endpoints move, arcs keep their radius (sweep
flips under a mirror), rotations add to a rectangle's angle or a bolt
circle's start angle. A hole grid stays a grid under translation;
turned or mirrored it becomes a point list (needs its values filled in).

Pattern builders return the transforms for the copies only (the original
stays where it is).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from convmill.core.ids import new_id
from convmill.core.model import Feature


@dataclass(frozen=True)
class Xform:
    dx: float = 0.0
    dy: float = 0.0
    angle: float = 0.0        # degrees, CCW, applied after the mirror
    mirror: bool = False      # reflect across the X axis (y -> -y) first
    scale: float = 1.0        # uniform, about the origin, applied first

    def point(self, x: float, y: float) -> tuple:
        x, y = x * self.scale, y * self.scale
        if self.mirror:
            y = -y
        a = math.radians(self.angle)
        c, s = math.cos(a), math.sin(a)
        return (c * x - s * y + self.dx, s * x + c * y + self.dy)

    def direction(self, deg: float) -> float:
        """Map a direction angle (degrees)."""
        d = -deg if self.mirror else deg
        return d + self.angle

    def then(self, other: "Xform") -> "Xform":
        """This transform followed by ``other``."""
        ox, oy = other.point(self.dx, self.dy)
        mirror = self.mirror != other.mirror
        angle = (-self.angle if other.mirror else self.angle) + other.angle
        return Xform(ox, oy, angle, mirror, self.scale * other.scale)

    def to_dict(self) -> dict:
        return {"dx": self.dx, "dy": self.dy, "angle": self.angle, "mirror": self.mirror,
                "scale": self.scale}


def about(cx: float, cy: float, inner: Xform) -> Xform:
    """``inner`` (rotation and/or mirror) about the point (cx, cy)."""
    return Xform(-cx, -cy).then(inner).then(Xform(cx, cy))


def scaled(factor: float, cx: float = 0.0, cy: float = 0.0) -> Xform:
    """Uniform scale about the point (cx, cy)."""
    if not factor > 0:
        raise ValueError("scale must be greater than zero")
    return about(cx, cy, Xform(scale=factor))


def mirror_about_x(y0: float = 0.0) -> Xform:
    """Mirror across the horizontal line y = y0 (the X axis when y0 = 0)."""
    return Xform(0.0, 2 * y0, 0.0, True)


def mirror_about_y(x0: float = 0.0) -> Xform:
    """Mirror across the vertical line x = x0 (the Y axis when x0 = 0)."""
    return Xform(2 * x0, 0.0, 180.0, True)


# -- patterns (copies only) ----------------------------------------------
def linear(count: int, dx: float, dy: float) -> list:
    return [Xform(i * dx, i * dy) for i in range(1, count + 1)]


def grid(columns: int, rows: int, dx: float, dy: float) -> list:
    return [Xform(i * dx, j * dy) for j in range(rows) for i in range(columns)
            if (i, j) != (0, 0)]


def circular(count: int, cx: float, cy: float, step_deg: float,
             place: "Xform | None" = None) -> list:
    """``count`` instances in total, including the original. ``place`` (see
    onto_circle) first puts the original on the circle; the copies follow it."""
    first = place or Xform()
    return [first.then(about(cx, cy, Xform(angle=i * step_deg))) for i in range(1, count)]


def polar(x: float, y: float, cx: float, cy: float) -> tuple:
    """(distance, angle in degrees) of the point (x, y) from (cx, cy)."""
    return math.hypot(x - cx, y - cy), math.degrees(math.atan2(y - cy, x - cx))


def onto_circle(x: float, y: float, cx: float, cy: float,
                radius: "float | None" = None, start_deg: "float | None" = None) -> Xform:
    """Moves the point (x, y), a feature's centre, onto the circle about
    (cx, cy): turned about the centre to ``start_deg`` (so the feature keeps
    its attitude to the circle), then pushed out to ``radius``. None keeps
    the current angle or distance. A point at the centre has no direction,
    so it goes out along ``start_deg`` (or +X) without turning."""
    d, a = polar(x, y, cx, cy)
    if d < 1e-9:
        a = start_deg or 0.0
        r = radius or 0.0
        return Xform(cx + r * math.cos(math.radians(a)) - x,
                     cy + r * math.sin(math.radians(a)) - y)
    t = Xform()
    if start_deg is not None and abs(start_deg - a) > 1e-12:
        t = about(cx, cy, Xform(angle=start_deg - a))
        a = start_deg
    if radius is not None:
        push = radius - d
        t = t.then(Xform(push * math.cos(math.radians(a)), push * math.sin(math.radians(a))))
    return t


# -- applying -------------------------------------------------------------
def _norm(deg: float) -> float:
    deg = math.fmod(deg, 360.0)
    return deg + 360.0 if deg < 0 else deg


def transform_feature(f: Feature, t: Xform) -> Feature:
    """A new feature (new id) that is ``f`` moved by ``t``. Missing values
    stay missing, so an incomplete feature copies as incomplete."""
    g = Feature.from_dict(f.to_dict())
    g.id = new_id("f")
    p, k = g.params, g.kind

    k_s = t.scale

    def size(*names):
        for n in names:
            v = getattr(p, n)
            if v is not None:
                setattr(p, n, v * k_s)

    def pt(xn, yn):
        x, y = getattr(p, xn), getattr(p, yn)
        if x is None or y is None:
            return
        nx, ny = t.point(x, y)
        setattr(p, xn, nx)
        setattr(p, yn, ny)

    if k == "points":
        p.points = [list(t.point(float(q[0]), float(q[1]))) + list(q[2:]) for q in p.points]
    elif k == "bolt_circle":
        pt("center_x", "center_y")
        size("diameter")
        p.start_angle = _norm(t.direction(p.start_angle or 0.0))
    elif k == "grid":
        if not t.mirror and abs(math.remainder(t.angle, 360.0)) < 1e-9:
            pt("origin_x", "origin_y")             # a moved or scaled grid stays a grid
            size("pitch_x", "pitch_y")
        else:
            from convmill.geometry.features import points_of
            g.kind = "points"
            g.params = _points_params([t.point(*q) for q in points_of(f)])
    elif k in ("rectangle", "circle"):
        pt("center_x", "center_y")
        if k == "circle":
            size("diameter")
        if k == "rectangle":
            size("width", "height", "corner_radius")
            p.angle = _norm(t.direction(p.angle or 0.0)) % 180.0   # a rectangle repeats every 180
    elif k == "slot":
        pt("x1", "y1")
        pt("x2", "y2")
        size("width")
    elif k == "contour":
        segs = []
        for s in p.segments:
            if s.get("t") == "A":
                cx, cy = t.point(s["cx"], s["cy"])
                a0 = math.radians(t.direction(math.degrees(s["a0"])))
                sweep = -s["sweep"] if t.mirror else s["sweep"]
                segs.append({**s, "cx": cx, "cy": cy, "r": s["r"] * k_s, "a0": a0,
                             "sweep": sweep})
            else:
                x0, y0 = t.point(s["x0"], s["y0"])
                x1, y1 = t.point(s["x1"], s["y1"])
                segs.append({**s, "x0": x0, "y0": y0, "x1": x1, "y1": y1})
        p.segments = segs
    elif k == "text":
        pt("x", "y")
        size("height")
        size("arc_radius")
        # a reflection reads as mirrored text turned half a turn
        # (on an arc the angle is a position, so it just follows the point)
        turn = 180.0 if t.mirror and getattr(p, "layout", "line") != "arc" else 0.0
        p.angle = _norm(t.direction(p.angle or 0.0) + turn)
        if t.mirror:
            p.mirror = not p.mirror
    else:                                         # pragma: no cover - new kinds must add a case
        raise ValueError(f"cannot transform {k}")
    return g


def _points_params(pts):
    from convmill.core import registry
    cls = registry.feature_kind("points").params
    return cls(points=[[x, y] for x, y in pts])
