"""Drawing edits on contours (A4): join, split, close, reverse, extend or
trim an end, and turning an analytic shape into an editable contour.

Pure functions over ``Line``/``Arc`` tuples; they never round, so lines
and arcs stay exact. ``convmill.app.edits`` applies them to job features.
"""

from __future__ import annotations

import math

from convmill.geometry.path import Arc, Line

JOIN_TOL = 1e-6          # inch: ends closer than this are the same point


class EditError(ValueError):
    pass


def reverse(segs) -> tuple:
    return tuple(s.reversed() for s in reversed(segs))


def _close(a, b, tol=JOIN_TOL) -> bool:
    return math.dist(a, b) <= tol


def join(a, b, tol: float = JOIN_TOL) -> tuple:
    """(segments, closed): ``b`` appended to ``a`` where their ends meet,
    either way round; closed when the result ends where it starts."""
    if not a or not b:
        raise EditError("both chains need segments")
    for first, second in ((a, b), (a, reverse(b)), (reverse(a), b), (reverse(a), reverse(b))):
        if _close(first[-1].end, second[0].start, tol):
            out = tuple(first) + tuple(second)
            return out, _close(out[-1].end, out[0].start, tol)
    raise EditError("the chains do not share an end point")


def close(segs) -> tuple:
    """Add the straight line from the end back to the start."""
    if _close(segs[-1].end, segs[0].start):
        return tuple(segs)
    (x0, y0), (x1, y1) = segs[-1].end, segs[0].start
    return tuple(segs) + (Line(x0, y0, x1, y1),)


def split(segs, closed: bool, vertex: int) -> list:
    """Open at a vertex (0 = start of segment 0). A closed chain becomes one
    open chain starting there; an open chain becomes two."""
    n = len(segs)
    if closed:
        if not 0 <= vertex < n:
            raise EditError(f"vertex must be 0 to {n - 1}")
        return [tuple(segs[vertex:]) + tuple(segs[:vertex])]
    if not 0 < vertex < n:
        raise EditError(f"an open chain splits at vertex 1 to {n - 1}")
    return [tuple(segs[:vertex]), tuple(segs[vertex:])]


def extend(segs, at: str, distance: float) -> tuple:
    """Lengthen (distance > 0) or shorten (< 0) the chain at its "start" or
    "end", along the end segment (a line keeps its direction, an arc its
    circle). Shortening cannot remove a whole segment."""
    segs = list(segs)
    i = 0 if at == "start" else len(segs) - 1
    s = segs[i] if at == "end" else segs[i].reversed()
    if isinstance(s, Line):
        L = s.length
        if L + distance <= 1e-9:
            raise EditError("that would trim the whole end segment")
        k = (L + distance) / L
        s = Line(s.x0, s.y0, s.x0 + (s.x1 - s.x0) * k, s.y0 + (s.y1 - s.y0) * k)
    else:
        sweep = abs(s.sweep) + distance / s.r
        if sweep <= 1e-9:
            raise EditError("that would trim the whole end arc")
        if sweep >= 2 * math.pi:
            raise EditError("the end arc would wrap past a full circle")
        s = Arc(s.cx, s.cy, s.r, s.a0, math.copysign(sweep, s.sweep))
    segs[i] = s if at == "end" else s.reversed()
    return tuple(segs)
