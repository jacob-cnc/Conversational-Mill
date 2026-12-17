"""Profiling: follow an offset of a closed shape at stepped depths.

Each level enters along a straight lead normal to the contour, runs the full
loop and leaves along the same lead. An optional finish pass at full depth
removes the wall allowance.
"""

from __future__ import annotations

from convmill.planning.builder import Builder, PlanError, depth_levels
from convmill.planning.context import shape
from convmill.planning.moves import CUT, LEAD, PLUNGE, WALL, Spindle
from convmill.planning.strategies.common import (approach, climb_ccw, leave, oriented,
                                                 outward_normal)


def plan(ctx) -> list:
    b = Builder()
    for f in ctx.features:
        _profile(b, ctx, shape(ctx, f), f.name)
    return b.moves


def contour(b: Builder, ctx, region, name: str, side: str, offset: float, direction: str,
            levels, feed: float, purpose: str, lead=None) -> None:
    """Shared by profile and chamfer: loops of one offset contour."""
    inside = side == "inside"
    target = region.offset(-offset if inside else offset)
    if target is None:
        raise PlanError("tool_too_large", f"{name}: the tool does not fit inside")
    base = target.path()                       # CCW
    nx, ny = outward_normal(base)
    sx, sy = base.start
    lead = ctx.tool_radius if lead is None else lead
    if inside:
        lead = min(lead, max(target.inradius - 1e-4, 0.0))
        lx, ly = sx - nx * lead, sy - ny * lead
    else:
        lx, ly = sx + nx * lead, sy + ny * lead
    path = oriented(base, climb_ccw(direction, inside))
    first = b.z is None or (b.x, b.y) != (lx, ly)
    if first:
        approach(b, ctx, lx, ly)
    for z in levels:
        b.feed(z=z, f=ctx.feed_plunge, purpose=PLUNGE)
        b.feed(sx, sy, f=feed, purpose=LEAD)
        b.follow(path, f=feed, purpose=purpose)
        b.feed(lx, ly, f=feed, purpose=LEAD)


def _profile(b: Builder, ctx, region, name: str) -> None:
    p = ctx.params
    rt = ctx.tool_radius
    allow = p.allowance or 0.0
    off = 0.0 if p.side == "on" else rt + allow
    side = "outside" if p.side == "on" else p.side
    levels = depth_levels(ctx.surface_z, ctx.bottom_z, p.stepdown)
    contour(b, ctx, region, name, side, off, p.direction, levels, ctx.feed_xy, CUT, p.lead)
    if p.finish_pass and p.side != "on":
        rpm = p.wall_override.resolve_rpm(ctx.rpm)
        if rpm and abs(rpm - ctx.rpm) > 1e-6:
            b.moves.append(Spindle(rpm))
        contour(b, ctx, region, name, side, rt, p.direction, [ctx.bottom_z],
                p.wall_override.resolve_feed(ctx.feed_xy), WALL, p.lead)
        if rpm and abs(rpm - ctx.rpm) > 1e-6:
            b.moves.append(Spindle(ctx.rpm))
    leave(b, ctx)
