"""Pocketing: concentric offset clearing from the middle out.

Region shapes are analytic and convex, so every loop is an exact offset of
the boundary. The medial line (or centre point) is cut first, then loops
step outward. Entry happens at the medial start by helix, ramp or plunge.
"""

from __future__ import annotations

import math

from convmill.geometry.path import EPS
from convmill.planning.builder import Builder, PlanError, depth_levels
from convmill.planning.context import shape
from convmill.planning.moves import FLOOR, LINK, PLUNGE, RAMP, WALL, CUT, Spindle
from convmill.planning.strategies.common import approach, climb_ccw, leave, oriented


def plan(ctx) -> list:
    b = Builder()
    if getattr(ctx.params, "strategy", "offset") == "adaptive":
        from convmill.planning.strategies.adaptive import plan_adaptive
        plan_adaptive(b, ctx)
        return b.moves
    if (len(ctx.features) > 1 or any(f.kind == "contour" for f in ctx.features)
            or getattr(ctx.params, "rest_from", None)
            or getattr(ctx.params, "mode", "pocket") == "boss"):
        from convmill.planning.strategies.area import plan_pocket
        plan_pocket(b, ctx)              # irregular boundary or islands
        return b.moves
    for f in ctx.features:
        _pocket(b, ctx, shape(ctx, f), f.name)
    return b.moves


def _loops(rough, step):
    loops = []
    k = 0
    while True:
        s = rough.offset(-k * step)
        if s is None or s.inradius <= 1e-6:
            break
        loops.append(s)
        k += 1
    return list(reversed(loops))       # innermost first


def _pocket(b: Builder, ctx, region, name: str) -> None:
    p = ctx.params
    rt = ctx.tool_radius
    wa, fa = p.wall_allowance or 0.0, p.floor_allowance or 0.0
    rough = region.offset(-(rt + wa))
    if rough is None:
        raise PlanError("tool_too_large",
                        f"{name}: the tool (plus wall allowance) does not fit")
    step = max(p.stepover, 1.0) / 100.0 * 2 * rt
    loops = _loops(rough, step)
    medial_shape = rough.offset(-rough.inradius + 1e-12) if rough.inradius > EPS else rough
    medial = medial_shape.centerline() if medial_shape else None
    ccw = climb_ccw(p.direction, inside=True)
    if medial is not None and not ccw:
        medial = medial.reversed()
    entry_xy = medial.start if medial else rough.center

    rough_floor = ctx.bottom_z + fa
    levels = depth_levels(ctx.surface_z, rough_floor, p.stepdown)
    gap = ctx.feed_start_z - ctx.surface_z
    entry_feed = p.entry_override.resolve_feed(
        ctx.feed_plunge if p.entry == "plunge" else ctx.feed_xy)
    entry_rpm = p.entry_override.resolve_rpm(ctx.rpm)

    approach(b, ctx, *entry_xy)
    prev = ctx.surface_z
    floor = p.floor_finish and fa > 1e-9
    if p.passes == "finish_only":
        if not (floor or p.wall_finish):
            raise PlanError("incomplete", f"{name}: finish only, but no finish pass is ticked")
        levels = []                           # roughing is another operation
        if not floor:                         # down over the roughed floor
            b.rapid_z(min(rough_floor + gap, ctx.feed_start_z), purpose="position")
            b.feed(z=rough_floor, f=ctx.feed_plunge, purpose=LINK)
    for i, z in enumerate(levels, 1):
        b.mark_pass(i, len(levels), z)
        if b.z > prev + gap + 1e-9:
            b.rapid_z(prev + gap, purpose="position")
        _set_rpm(b, entry_rpm, ctx.rpm)
        _entry(b, ctx, rough, medial, entry_xy, prev + gap, z, entry_feed)
        _set_rpm(b, ctx.rpm, ctx.rpm)
        _clear_level(b, medial, loops, ccw, ctx.feed_xy, CUT, rt)
        prev = z
        if z != levels[-1]:
            b.rapid_z(min(z + gap, ctx.feed_start_z), purpose="position")
            b.rapid_xy(*entry_xy)

    if floor:
        ff = p.floor_override.resolve_feed(ctx.feed_xy)
        b.rapid_z(min(rough_floor + gap, ctx.feed_start_z), purpose="position")
        b.rapid_xy(*entry_xy)
        _set_rpm(b, entry_rpm, ctx.rpm)
        _entry(b, ctx, rough, medial, entry_xy, rough_floor + gap, ctx.bottom_z, entry_feed)
        _set_rpm(b, p.floor_override.resolve_rpm(ctx.rpm), ctx.rpm)
        _clear_level(b, medial, loops, ccw, ff, FLOOR, rt)

    if p.wall_finish:
        finish = region.offset(-rt)
        path = oriented(finish.path(), ccw)
        wf = p.wall_override.resolve_feed(ctx.feed_xy)
        _set_rpm(b, p.wall_override.resolve_rpm(ctx.rpm), ctx.rpm)
        back = (b.x, b.y)
        b.feed(*path.start, f=wf, purpose=WALL)
        b.follow(path, f=wf, purpose=WALL, edge=(rt, ccw))
        b.feed(*back, f=wf, purpose=WALL)
    _set_rpm(b, ctx.rpm, ctx.rpm)
    leave(b, ctx)


def _set_rpm(b: Builder, rpm, base) -> None:
    current = getattr(b, "rpm", base)
    if rpm and abs(rpm - current) > 1e-6:
        b.moves.append(Spindle(rpm))
        b.rpm = rpm


def _clear_level(b, medial, loops, ccw, feed, purpose, rt=0.0) -> None:
    if medial is not None:
        b.feed(*medial.start, f=feed, purpose=LINK)
        b.follow(medial, f=feed, purpose=purpose)
    for loop in loops:
        path = oriented(loop.path(), ccw)
        b.feed(*path.start, f=feed, purpose=purpose)
        b.follow(path, f=feed, purpose=purpose, edge=(rt, ccw) if rt else None)


def _entry(b, ctx, rough, medial, xy, z_from, z_to, feed) -> None:
    p = ctx.params
    rt = ctx.tool_radius
    ex, ey = xy
    if p.entry == "plunge":
        b.feed(z=z_to, f=feed, purpose=PLUNGE)
        return
    angle = math.radians(max(p.entry_angle, 0.1))
    if p.entry == "ramp":
        if medial is None or medial.length < 0.5 * rt:
            raise PlanError("entry_infeasible",
                            "ramp entry needs a straight run of at least half the tool "
                            "diameter inside the pocket; use helix or plunge")
        end = medial.end
        legs = [end, (ex, ey)]
        z = z_from
        k = 0
        drop_per_leg = medial.length * math.tan(angle)
        while z > z_to + 1e-9:
            z = max(z - drop_per_leg, z_to)
            tx, ty = legs[k % 2]
            b.feed(tx, ty, z, f=feed, purpose=RAMP)
            k += 1
        if (b.x, b.y) != (ex, ey):
            b.feed(ex, ey, f=feed, purpose=RAMP)
        return
    # helix
    room = rough.inradius if medial is None else _medial_room(rough)
    rh = p.helix_diameter / 2 if p.helix_diameter else min(0.5 * rt, room)
    if room < 0.05 * rt or rh > room + 1e-9:
        raise PlanError("entry_infeasible",
                        "helix entry does not fit: the pocket is only "
                        f"{2 * (room + rt):.4f} in across the tool path. Use plunge or "
                        "a smaller tool")
    rh = max(rh, 1e-4)
    pitch = 2 * math.pi * rh * math.tan(angle)
    b.feed(ex + rh, ey, f=feed, purpose=RAMP)
    b.helix(ex, ey, rh, z_from, z_to, pitch, ccw=True, f=feed, purpose=RAMP)
    b.helix(ex, ey, rh, z_to, z_to, 1.0, ccw=True, f=feed, purpose=RAMP)   # clean-up turn
    b.feed(ex, ey, f=feed, purpose=RAMP)


def _medial_room(rough) -> float:
    return rough.inradius
