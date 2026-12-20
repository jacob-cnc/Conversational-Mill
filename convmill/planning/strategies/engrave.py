"""Engraving: the tool follows text strokes and contour lines on the line.

Each stroke: rapid over its start, feed down, follow it, and (with a depth
per pass) come back along it one level deeper, so a stroke is finished
before the next. Strokes are taken nearest first, either way round, unless
the operator wants them as drawn.
"""

from __future__ import annotations

import math

from convmill.geometry.features import GeometryIncomplete
from convmill.planning.builder import Builder, PlanError, depth_levels
from convmill.planning.moves import CUT, PLUNGE
from convmill.planning.strategies.common import approach, leave


def plan(ctx) -> list:
    b = Builder()
    p = ctx.params
    levels = depth_levels(ctx.surface_z, ctx.bottom_z, p.stepdown)
    strokes = []
    for f in ctx.features:
        strokes.extend(_strokes(f, getattr(ctx, "serial_index", 0)))
    if not strokes:
        raise PlanError("incomplete", "nothing to engrave")
    if p.order == "shortest":
        strokes = _nearest_first(strokes)
    for stroke in strokes:
        approach(b, ctx, *stroke[0])
        forward = True
        for z in levels:
            pts = stroke if forward else stroke[::-1]
            b.feed(z=z, f=ctx.feed_plunge, purpose=PLUNGE)
            for x, y in pts[1:]:
                b.feed(x, y, f=ctx.feed_xy, purpose=CUT)
            forward = not forward
    leave(b, ctx)
    return b.moves


def _strokes(f, index: int = 0) -> list:
    try:
        if f.kind == "text":
            from convmill.geometry.text import strokes_of
            return [s for s in strokes_of(f.params, index) if len(s) > 1]
        from convmill.geometry.features import shape_of
        path = shape_of(f).path()
        return [path.sample(0.0005)]
    except GeometryIncomplete as e:
        raise PlanError("incomplete", f"{f.name} {e}") from e


def _nearest_first(strokes: list) -> list:
    """Greedy nearest neighbour from the first stroke's start; a stroke may
    be reversed when its end is closer."""
    left = list(strokes)
    out = [left.pop(0)]
    while left:
        x, y = out[-1][-1]
        best, rev, d = 0, False, math.inf
        for i, s in enumerate(left):
            for r, q in ((False, s[0]), (True, s[-1])):
                dd = math.hypot(q[0] - x, q[1] - y)
                if dd < d:
                    best, rev, d = i, r, dd
        s = left.pop(best)
        out.append(s[::-1] if rev else s)
    return out
