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


# -- trim or extend to another entity ------------------------------------
def _on_segment(s, p, tol=1e-7) -> bool:
    if isinstance(s, Line):
        dx, dy = s.x1 - s.x0, s.y1 - s.y0
        L2 = dx * dx + dy * dy
        t = ((p[0] - s.x0) * dx + (p[1] - s.y0) * dy) / L2 if L2 else 0.0
        return -tol <= t <= 1 + tol
    a = math.atan2(p[1] - s.cy, p[0] - s.cx)
    d = ((a - s.a0) if s.sweep > 0 else (s.a0 - a)) % (2 * math.pi)
    return d <= abs(s.sweep) + tol / max(s.r, 1e-9) or d >= 2 * math.pi - tol / max(s.r, 1e-9)


def _moves_to(s, p) -> list:
    """Signed distances along the end segment ``s`` (travel ends at s.end)
    that bring its end onto ``p`` (on its line or circle): positive extends,
    negative trims. A trim never removes the whole segment."""
    if isinstance(s, Line):
        L = s.length
        tx, ty = (s.x1 - s.x0) / L, (s.y1 - s.y0) / L
        d = (p[0] - s.x1) * tx + (p[1] - s.y1) * ty
        return [d] if d > -L + 1e-9 else []
    sign = 1 if s.sweep > 0 else -1
    a_end = s.a0 + s.sweep
    a = math.atan2(p[1] - s.cy, p[0] - s.cx)
    fwd = ((a - a_end) * sign) % (2 * math.pi)
    out = []
    if fwd < 2 * math.pi - abs(s.sweep) - 1e-9:
        out.append(fwd * s.r)
    back = 2 * math.pi - fwd
    if back < abs(s.sweep) - 1e-9:
        out.append(-back * s.r)
    return out


def to_entity(segs, at: str, boundary) -> tuple:
    """Trim or extend the chain's ``at`` end ("start"/"end") along its end
    line or arc to the nearest point where it meets ``boundary`` (a tuple of
    Line/Arc). Nearest means the smallest change in length either way."""
    from convmill.geometry.offset import _xs
    segs = list(segs)
    s = segs[-1] if at == "end" else segs[0].reversed()
    best, touching = None, False
    for b in boundary:
        for p in _xs(s, b):
            if not _on_segment(b, p):
                continue
            for d in _moves_to(s, p):
                touching |= abs(d) <= 1e-9
                if abs(d) > 1e-9 and (best is None or abs(d) < abs(best)):
                    best = d
    if best is None and touching:
        raise EditError("that end already lies on the entity")
    if best is None:
        raise EditError("the end does not meet that entity, however far it is extended")
    return extend(segs, at, best), best


def tangent_at_join(a, b, tol_deg: float = 1.0) -> bool:
    """True when segment ``a`` ending where ``b`` starts runs on smoothly."""
    from convmill.geometry.sketch import end_tangent
    t0 = end_tangent(a)
    t1 = end_tangent(b.reversed())
    t1 = (-t1[0], -t1[1])                     # start direction of b
    return t0[0] * t1[0] + t0[1] * t1[1] >= math.cos(math.radians(tol_deg))
