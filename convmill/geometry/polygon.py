"""Polygon offsetting and boolean regions through Clipper (pyclipper).

Optional: when pyclipper is missing, irregular regions report themselves as
unavailable and every analytic form keeps working (A2: optional features stay
discoverable and explain the limitation).

Coordinates are scaled to integer micro-inches. Offsets use round joins, so
an inward offset of a convex corner becomes an arc, as a round tool leaves.
"""

from __future__ import annotations

import math

SCALE = 1_000_000.0          # Clipper integer units per inch
ARC_TOL = 0.00005            # inch, round-join approximation

try:
    import pyclipper  # type: ignore
except ImportError:          # pragma: no cover - depends on the install
    pyclipper = None


class GeometryUnavailable(RuntimeError):
    pass


def available() -> bool:
    return pyclipper is not None


def _need():
    if pyclipper is None:
        raise GeometryUnavailable("irregular shapes need the optional pyclipper package")


def _to(poly):
    return [(int(round(x * SCALE)), int(round(y * SCALE))) for x, y in poly]


def _from(poly):
    return [(x / SCALE, y / SCALE) for x, y in poly]


class Region:
    """Outer boundaries and holes as a Clipper PolyTree-derived list:
    ``parts`` = [(outer_ring, [hole_ring, ...]), ...], rings CCW outer, CW holes."""

    def __init__(self, parts):
        self.parts = parts

    @property
    def empty(self) -> bool:
        return not self.parts

    def rings(self):
        for outer, holes in self.parts:
            yield outer
            yield from holes


def region(outers: list, holes: list) -> Region:
    """Union of ``outers`` minus union of ``holes`` (lists of point lists)."""
    _need()
    pc = pyclipper.Pyclipper()
    for p in outers:
        pc.AddPath(_to(p), pyclipper.PT_SUBJECT, True)
    for h in holes:
        pc.AddPath(_to(h), pyclipper.PT_CLIP, True)
    tree = pc.Execute2(pyclipper.CT_DIFFERENCE, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO)
    return _tree(tree)


def offset(reg: Region, d: float) -> Region:
    """Grow (d > 0) or shrink (d < 0) a region."""
    _need()
    if reg.empty:
        return reg
    co = pyclipper.PyclipperOffset(2.0, ARC_TOL * SCALE)
    for outer, holes in reg.parts:
        co.AddPath(_to(outer), pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
        for h in holes:
            co.AddPath(_to(h), pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
    tree = co.Execute2(d * SCALE)
    return _tree(tree)


def boolean(a: Region, b: Region, op: str) -> Region:
    """``a`` intersect / minus / union ``b``."""
    _need()
    kind = {"intersect": pyclipper.CT_INTERSECTION, "minus": pyclipper.CT_DIFFERENCE,
            "union": pyclipper.CT_UNION}[op]
    if a.empty:
        return b if op == "union" else a
    if b.empty:
        return Region([]) if op == "intersect" else a
    pc = pyclipper.Pyclipper()
    for reg, role in ((a, pyclipper.PT_SUBJECT), (b, pyclipper.PT_CLIP)):
        for ring in reg.rings():
            pc.AddPath(_to(ring), role, True)
    return _tree(pc.Execute2(kind, pyclipper.PFT_EVENODD, pyclipper.PFT_EVENODD))


def area_of(reg: Region) -> float:
    return sum(abs(_area(o)) - sum(abs(_area(h)) for h in hs) for o, hs in reg.parts)


def offset_ring(poly: list, d: float) -> list:
    """Offset one closed ring; may return several rings."""
    _need()
    co = pyclipper.PyclipperOffset(2.0, ARC_TOL * SCALE)
    co.AddPath(_to(poly), pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
    return [_from(p) for p in co.Execute(d * SCALE)]


def _tree(node) -> Region:
    parts = []

    def walk(n):
        for child in n.Childs:
            if not child.IsHole:
                outer = _from(child.Contour)
                holes = []
                for h in child.Childs:
                    holes.append(_from(h.Contour))
                    walk(h)                   # islands inside holes
                parts.append((_ccw(outer, True), [_ccw(h, False) for h in holes]))
    walk(node)
    return Region(parts)


def _area(p):
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(p, p[1:] + p[:1]))


def _ccw(p, want_ccw):
    return p if (_area(p) > 0) == want_ccw else list(reversed(p))


def ring_length(p) -> float:
    return sum(math.dist(a, b) for a, b in zip(p, p[1:] + p[:1]))


def nearest_index(p, x, y) -> int:
    return min(range(len(p)), key=lambda i: (p[i][0] - x) ** 2 + (p[i][1] - y) ** 2)


def rotate_to(p, i):
    return p[i:] + p[:i]
