"""Adaptive (engagement-limited) pocket clearing (docs/adaptive-design.md).

The 2D path comes from ``geometry.adaptive``: helix seeds, walker passes
whose engagement stays under the limit, and boundary laps. It is computed
once per operation and cut at every depth level; with no depth per pass the
whole depth is cut in one level, which is what adaptive is for. Wall and
floor finishes are the same as for the ring strategy.
"""

from __future__ import annotations

import math

from convmill.geometry import adaptive
from convmill.geometry import polygon as poly
from convmill.geometry.path import Arc
from convmill.planning.builder import Builder, PlanError, depth_levels
from convmill.planning.moves import Comment, CUT, FLOOR, LINK, PLUNGE, RAMP, WALL
from convmill.planning.strategies.area import (_goto_ring, _lap, _rpm, _travel,  # noqa: F401
                                              pocket_region, split_islands)
from convmill.planning.strategies.common import leave

CHECK_SLACK = 5.0        # degrees: the check's own resolution


def params_of(ctx) -> adaptive.AdaptiveParams:
    p = ctx.params
    return adaptive.AdaptiveParams(
        tool_radius=ctx.tool_radius,
        load=max(p.adaptive_load, 1.0) / 100.0,
        limit_deg=p.adaptive_limit or None,
        wall_allowance=p.wall_allowance or 0.0,
        climb=p.direction == "climb",
        helix_radius=(p.helix_diameter / 2.0) if p.helix_diameter else None,
        tolerance=p.adaptive_tolerance or 0.0005)


def plan_adaptive(b: Builder, ctx) -> None:
    if not adaptive.available():
        raise PlanError("unavailable", adaptive.unavailable_reason())
    p = ctx.params
    if p.rest_from:
        raise PlanError("unsupported", "adaptive clearing with rest machining is not "
                                       "supported yet: use the offset strategy for rest")
    rt = ctx.tool_radius
    if rt <= 0:
        raise PlanError("incomplete", "the tool diameter is needed for adaptive clearing")
    wa, fa = p.wall_allowance or 0.0, p.floor_allowance or 0.0
    base = pocket_region(ctx)                   # pocket/boss and boundary/keep roles
    ap = params_of(ctx)
    res = adaptive.plan(base, ap)
    if not res.passes:
        raise PlanError("tool_too_large", "the tool (plus wall allowance) does not fit")
    if res.max_deg > res.limit_deg + CHECK_SLACK:
        raise PlanError("adaptive_overload",
                        f"the engagement check measured {res.max_deg:.0f} deg against a "
                        f"limit of {res.limit_deg:.0f} deg near X{res.max_at[0]:.4f} "
                        f"Y{res.max_at[1]:.4f}; this is an engine fault, please report it")
    if res.link_deg > CHECK_SLACK:
        raise PlanError("adaptive_link",
                        f"a stay-down link meets material ({res.link_deg:.0f} deg); "
                        "this is an engine fault, please report it")
    ctx.notes += res.notes
    if res.lap_depth > ap.load * 2 * rt + 1e-9:
        ctx.notes.append(f"adaptive: the boundary clean-up cuts up to {res.lap_depth:.4f} in "
                         f"deep, more than the load width {ap.load * 2 * rt:.4f} in")
    ctx.info.append(
        f"adaptive ({res.engine} engine, {res.seconds:.1f} s): target {res.target_deg:.0f} deg, "
        f"limit {res.limit_deg:.0f} deg, measured max {res.max_deg:.0f} deg "
        f"(95% under {res.p95_deg:.0f} deg); {sum(1 for q in res.passes if q.path)} passes, "
        f"{sum(1 for q in res.passes + res.laps if q.link == 'lift')} lifts; clean-up depth "
        f"{res.lap_depth:.4f} in")

    b.moves.append(Comment(
        f"adaptive: {res.engine} engine, target {res.target_deg:.0f} deg, limit "
        f"{res.limit_deg:.0f} deg, checked max {res.max_deg:.0f} deg"))
    rough = poly.offset(base, -(rt + wa))
    climb = p.direction == "climb"
    angle = math.radians(max(p.entry_angle, 0.5))
    gap = ctx.feed_start_z - ctx.surface_z
    entry_feed = p.entry_override.resolve_feed(ctx.feed_xy)
    rough_floor = ctx.bottom_z + fa
    floor = p.floor_finish and fa > 1e-9
    if p.passes == "finish_only":
        if not (floor or p.wall_finish):
            raise PlanError("incomplete", "finish only, but no finish pass is ticked")
    else:
        prev = ctx.surface_z
        levels = depth_levels(ctx.surface_z, rough_floor, p.stepdown)
        for i, z in enumerate(levels, 1):
            b.mark_pass(i, len(levels), z)
            _level(b, ctx, res, rough, prev, z, gap, angle, entry_feed, ctx.feed_xy, CUT, climb)
            prev = z
    if floor:
        rpm = p.floor_override.resolve_rpm(ctx.rpm)
        _rpm(b, rpm, ctx.rpm)
        _level(b, ctx, res, rough, rough_floor, ctx.bottom_z, gap, angle, entry_feed,
               p.floor_override.resolve_feed(ctx.feed_xy), FLOOR, climb)
        _rpm(b, ctx.rpm, rpm)
    if p.wall_finish:
        final = poly.offset(base, -rt)
        rpm = p.wall_override.resolve_rpm(ctx.rpm)
        _rpm(b, rpm, ctx.rpm)
        wf = p.wall_override.resolve_feed(ctx.feed_xy)
        zw = ctx.bottom_z if floor else rough_floor
        above = min(zw + gap, ctx.feed_start_z)
        for ring in final.rings():
            ring = ring if climb else list(reversed(ring))
            _goto_ring(b, ctx, rough, ring, zw, above, wf)
            _lap(b, ring, wf, WALL)
        _rpm(b, ctx.rpm, rpm)
    leave(b, ctx)


def _level(b, ctx, res, rough, prev, z, gap, angle, entry_feed, feed, purpose, climb):
    above = min(prev + gap, ctx.feed_start_z)
    for ps in res.passes + res.laps:
        if ps.seed is not None:
            _seed(b, ctx, rough, ps.seed, above, z, angle, entry_feed, climb)
            continue
        start = ps.path.segments[0].start
        if ps.link == "down" and b.z is not None and abs(b.z - z) < 1e-9:
            b.feed(*start, f=feed, purpose=LINK)
        else:
            _travel(b, ctx, rough, start, above)
            b.feed(z=z, f=ctx.feed_plunge, purpose=LINK)      # over this level's cleared floor
        b.follow(ps.path, f=feed, purpose=purpose)
    b.rapid_z(above, purpose="position")


def _seed(b, ctx, rough, seed, above, z, angle, entry_feed, climb):
    """Helix (or straight plunge when no helix fits) down to ``z`` at a seed,
    then one flat turn to clean the floor, ending back at angle 0."""
    cx, cy, rh = seed
    if rh <= 1e-6:
        _travel(b, ctx, rough, (cx, cy), above)
        b.feed(z=z, f=ctx.feed_plunge, purpose=PLUNGE)
        return
    _travel(b, ctx, rough, (cx + rh, cy), above)
    pitch = 2 * math.pi * rh * math.tan(angle)
    b.helix(cx, cy, rh, b.z, z, pitch, ccw=climb, f=entry_feed, purpose=RAMP)
    a0 = math.atan2(b.y - cy, b.x - cx)
    rest = (-a0) % (2 * math.pi) if climb else -((a0) % (2 * math.pi))
    if abs(rest) > 1e-9 and abs(abs(rest) - 2 * math.pi) > 1e-9:
        b.arc(Arc(cx, cy, rh, a0, rest), f=entry_feed, purpose=RAMP)
    b.arc(Arc(cx, cy, rh, 0.0, 2 * math.pi if climb else -2 * math.pi), f=entry_feed,
          purpose=RAMP)
    b.x, b.y = cx + rh, cy
