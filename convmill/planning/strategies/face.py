"""Facing: zigzag rows across the boundary's bounding box at stepped depths.

Each row runs from fully outside the material to fully outside the other
side, and the step between rows happens outside the material.
"""

from __future__ import annotations

import math

from convmill.planning.builder import Builder, depth_levels
from convmill.planning.context import shape
from convmill.planning.moves import CUT, FLOOR, LINK, PLUNGE, Spindle


def plan(ctx) -> list:
    p = ctx.params
    b = Builder()
    rt = ctx.tool_radius
    d = 2 * rt
    step = max(p.stepover, 1.0) / 100 * d
    edge = (p.edge_overlap or 0.0) / 100 * d
    clear = 0.5 * rt + 0.02
    levels = depth_levels(ctx.surface_z, ctx.bottom_z, p.stepdown)
    for f in ctx.features:
        x0, y0, x1, y1 = shape(ctx, f).bounds()
        if p.along == "y":
            x0, y0, x1, y1 = y0, x0, y1, x1
        first, last = y0 + rt - edge, y1 - rt + edge
        if last <= first:
            rows = [(y0 + y1) / 2]
        else:
            n = int(math.ceil((last - first) / step - 1e-9)) + 1
            rows = [first + (last - first) * i / (n - 1) for i in range(n)] if n > 1 else [first]
        a, z_b = x0 - rt - clear, x1 + rt + clear

        def xy(u, v):
            return (v, u) if p.along == "y" else (u, v)

        for li, z in enumerate(levels):
            b.mark_pass(li + 1, len(levels), z, "FACING")
            final = li == len(levels) - 1
            feed = p.floor_override.resolve_feed(ctx.feed_xy) if final else ctx.feed_xy
            rpm = p.floor_override.resolve_rpm(ctx.rpm) if final else ctx.rpm
            if b.z is not None:
                b.rapid_z(ctx.retract_z, purpose="retract")
            b.rapid_xy(*xy(a, rows[0]))
            b.rapid_z(ctx.retract_z, purpose="position")
            b.rapid_z(ctx.feed_start_z, purpose="position")
            if rpm and abs(rpm - ctx.rpm) > 1e-6:
                b.moves.append(Spindle(rpm))
            b.feed(z=z, f=ctx.feed_plunge, purpose=PLUNGE)
            here = a
            for i, row in enumerate(rows):
                if i:
                    b.feed(*xy(here, row), f=feed, purpose=LINK)
                there = z_b if here == a else a
                b.feed(*xy(there, row), f=feed, purpose=FLOOR if final and len(levels) > 1 else CUT)
                here = there
            if rpm and abs(rpm - ctx.rpm) > 1e-6:
                b.moves.append(Spindle(ctx.rpm))
    b.rapid_z(ctx.retract_z, purpose="retract")
    return b.moves
