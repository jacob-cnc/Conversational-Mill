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
from convmill.planning.strategies.area import (_goto_ring, _inside, _inside_line, _lap,  # noqa: F401
                                              _rpm, _travel,
                                              pocket_region, split_islands)
from convmill.planning.strategies.common import leave

CHECK_SLACK = 5.0        # degrees: the check's own resolution
HOP_CLEAR = 0.002        # inch: a hop's line keeps this far beyond the laps' band
SHORT_LINK = 0.25        # x tool radius: a relocation this short is fed at depth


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


def stock_region(ctx):
    """The stock outline as a Region when the job defines usable stock, so
    the path cuts nothing outside it and enters from the air beside it.
    None (a closed pocket, as before) when there is no stock, the toolpath
    repeats on a pattern (each copy sits differently on the stock), or it
    cuts below the stock bottom (then outside the stock is the table or a
    spoilboard, not air)."""
    from convmill.simulation import material as sim
    st = getattr(ctx.job, "stock", None)
    if st is None or not st.enabled or sim.stock_problem(st, ctx.job):
        return None
    if ctx.repeat:
        ctx.info.append("adaptive: the stock outline is not used on a repeated pattern")
        return None
    if ctx.bottom_z < st.bottom_z - 1e-6:
        ctx.info.append("adaptive: cuts below the stock bottom, so outside the stock is "
                        "not treated as air")
        return None
    if st.shape == "outline":
        ring = [tuple(q) for q in sim._outline(st, ctx.job)]
        if len(ring) > 1 and math.dist(ring[0], ring[-1]) < 1e-9:
            ring = ring[:-1]
    elif st.shape == "cylinder":
        cx, cy = (st.x_min + st.x_max) / 2, (st.y_min + st.y_max) / 2
        r = min(st.x_max - st.x_min, st.y_max - st.y_min) / 2
        n = max(64, int(2 * math.pi * r / 0.01))
        ring = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n))
                for i in range(n)]
    else:
        ring = [(st.x_min, st.y_min), (st.x_max, st.y_min), (st.x_max, st.y_max),
                (st.x_min, st.y_max)]
    return poly.region([ring], [])


def rest_cleared(base, rt, wa, prev_r):
    """Floor a previous, larger tool cleared in this pocket with the same wall
    allowance (the offset strategy's rest rule, area._rest_centres)."""
    if prev_r <= rt + 1e-9:
        raise PlanError("rest_tool", "rest machining needs the previous tool to be larger "
                                     "than this one")
    return poly.offset(poly.offset(base, -(prev_r + wa)), prev_r)


def plan_adaptive(b: Builder, ctx) -> None:
    if not adaptive.available():
        raise PlanError("unavailable", adaptive.unavailable_reason())
    p = ctx.params
    rt = ctx.tool_radius
    if rt <= 0:
        raise PlanError("incomplete", "the tool diameter is needed for adaptive clearing")
    wa, fa = p.wall_allowance or 0.0, p.floor_allowance or 0.0
    base = pocket_region(ctx)                   # pocket/boss and boundary/keep roles
    ap = params_of(ctx)
    if poly.offset(base, -(rt + wa)).empty:
        raise PlanError("tool_too_large", "the tool (plus wall allowance) does not fit")
    stock = stock_region(ctx)
    cleared = None
    if p.rest_from:
        cleared = rest_cleared(base, rt, wa, p.rest_from / 2)
    res = adaptive.plan(base, ap, stock, cleared)
    if not res.passes and not res.laps:
        if cleared is not None:
            ctx.notes.append("rest machining: a tool of the previous diameter leaves "
                             "nothing this tool can reach")
        elif stock is not None:
            ctx.notes.append("adaptive: the pocket has no material inside the stock")
        else:
            raise PlanError("tool_too_large", "the tool (plus wall allowance) does not fit")
        return
    if res.air_starts:
        where = []
        if stock is not None:
            where.append("outside the stock")
        if cleared is not None:
            where.append("on the floor the previous tool cleared")
        ctx.info.append("adaptive: passes enter straight down " + " and ".join(where) +
                        " instead of by helix where they can")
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
            i = poly.nearest_index(ring, b.x, b.y)
            ring = poly.rotate_to(ring, i)
            # down inside the cleared floor, clear of the allowance, then
            # step out to the wall (see _relocate)
            _relocate(b, ctx, rough, _room(ctx, res, rough), ring[0], zw, above, wf)
            _lap(b, ring, wf, WALL)
        _rpm(b, ctx.rpm, rpm)
    leave(b, ctx)


def _level(b, ctx, res, rough, prev, z, gap, angle, entry_feed, feed, purpose, climb):
    above = min(prev + gap, ctx.feed_start_z)
    # a hop rapids just off the floor: its line must keep the tool off the
    # thin band at the walls that the laps cut last
    hop_room = _room(ctx, res, rough)
    for ps in res.passes + res.laps:
        if ps.seed is not None:
            _seed(b, ctx, rough, ps.seed, above, z, angle, entry_feed, climb)
            continue
        start = ps.path.segments[0].start
        if ps.link == "down" and b.z is not None and abs(b.z - z) < 1e-9:
            if math.dist((b.x, b.y), start) <= link_max(ctx) + 1e-9:
                b.feed(*start, f=feed, purpose=LINK)
            else:
                _long_link(b, ctx, hop_room, start, z, feed)
        else:
            _relocate(b, ctx, rough, hop_room, start, z, above, feed)
        b.follow(ps.path, f=feed, purpose=purpose)
    b.rapid_z(above, purpose="position")


def _room(ctx, res, rough):
    """Tool centres where a rapid just off the floor (or at the previous
    level) cannot touch a wall: the laps' band, a margin and two cells of
    the material simulation inside the tool-centre region."""
    return poly.offset(rough, -(res.lap_depth + HOP_CLEAR + 2 * _sim_cell(ctx)))


def _sim_cell(ctx) -> float:
    """Cell size of the material simulation for this job (0 without one):
    a hop also keeps clear of what the simulation can resolve, so the
    rapid-through-stock check never trips on a hop."""
    from convmill.simulation import material as sim
    st = getattr(ctx.job, "stock", None)
    if st is None or not st.enabled or sim.stock_problem(st, ctx.job):
        return 0.0
    box = sim.outline_box(st, ctx.job) if st.shape == "outline" else None
    return sim.make_grid(st, ctx.tool_radius or None, box).cell


def link_max(ctx) -> float:
    """Longest stay-down link at the cutting feed (PocketParams.link_max)."""
    v = getattr(ctx.params, "link_max", None)
    return 8.0 * ctx.tool_radius if v is None else v


def _relocate(b, ctx, rough, room, xy, z, above, feed):
    """Move to the next pass when it cannot be reached at depth: up to just
    above the previous level, across, and back down over cleared floor.

    Passes and laps start and end right at the wall allowance, which stands
    the full depth until the wall finish. A rapid sliding along it, even
    one that only touches it within the material simulation's resolution,
    is a rapid through stock (Jacob's Bearing pocket, 2026-12-20). So an end
    near a wall first feeds at depth into ``room`` (clear of the walls by
    the laps' band and two simulation cells), and the rapid runs between
    points inside it. A move shorter than SHORT_LINK x the tool radius is fed
    at depth: it is a sliver cut, not worth a lift."""
    here = (b.x, b.y)
    at_depth = b.z is not None and abs(b.z - z) < 1e-9
    if at_depth and math.dist(here, xy) <= SHORT_LINK * ctx.tool_radius:
        b.feed(*xy, f=feed, purpose=LINK)
        return
    limit = link_max(ctx) + 1e-9
    if at_depth and not _inside(room, *here):
        p0 = _nearest_on(room, here)
        if p0 is not None and math.dist(here, p0) <= limit:
            b.feed(*p0, f=feed, purpose=LINK)
    p1 = xy
    if not _inside(room, *xy):
        q = _nearest_on(room, xy)
        if q is not None and math.dist(q, xy) <= limit:
            p1 = q
    _travel(b, ctx, room, p1, above)
    b.feed(z=z, f=ctx.feed_plunge, purpose=LINK)          # over this level's cleared floor
    if math.dist(p1, xy) > 1e-9:
        b.feed(*xy, f=feed, purpose=LINK)


def _long_link(b, ctx, room, xy, z, feed):
    """A stay-down link longer than the max: hop it. The hop runs inside
    ``room`` (clear of the laps' thin band at the walls, which a rapid would
    hit), so an end near a wall first feeds straight in to ``room`` and the
    far end feeds back out to the start, each at most the max link. If the
    hop cannot run straight inside ``room``, the whole link is fed at depth,
    as a light cut."""
    a = (b.x, b.y)
    limit = link_max(ctx) + 1e-9
    p0 = a if _inside(room, *a) else _nearest_on(room, a)
    p1 = xy if _inside(room, *xy) else _nearest_on(room, xy)
    if (p0 is not None and p1 is not None and math.dist(a, p0) <= limit and
            math.dist(p1, xy) <= limit and math.dist(p0, p1) > limit and
            _inside_line(room, p0, p1)):
        if math.dist(a, p0) > 1e-9:
            b.feed(*p0, f=feed, purpose=LINK)
        hop(b, ctx, p1, z)
        if math.dist(p1, xy) > 1e-9:
            b.feed(*xy, f=feed, purpose=LINK)
        return
    b.feed(*xy, f=feed, purpose=LINK)


def _nearest_on(room, q, inset=1e-4):
    """The point of ``room``'s boundary nearest ``q``, nudged inside."""
    best, bd = None, float("inf")
    for ring in room.rings():
        n = len(ring)
        for i in range(n):
            (x0, y0), (x1, y1) = ring[i], ring[(i + 1) % n]
            dx, dy = x1 - x0, y1 - y0
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 < 1e-18 else max(0.0, min(1.0, ((q[0] - x0) * dx + (q[1] - y0) * dy) / L2))
            p = (x0 + t * dx, y0 + t * dy)
            d = math.dist(p, q)
            if d < bd:
                best, bd = p, d
    if best is None:
        return None
    if bd > 1e-12:                    # go a hair past the boundary, away from q
        best = (best[0] + (best[0] - q[0]) / bd * inset, best[1] + (best[1] - q[1]) / bd * inset)
    return best if _inside(room, *best) else None


def hop(b, ctx, xy, z):
    """A link over floor this toolpath already cleared, too long to feed:
    up by the link lift, rapid across, feed back down (Jacob 2026-12-20: a
    rapid at cutting Z drags across the floor like a spring pass)."""
    lift = getattr(ctx.params, "link_lift", None) or 0.005
    b.rapid_z(min(z + lift, ctx.feed_start_z), purpose="position")
    b.rapid_xy(*xy)
    b.feed(z=z, f=ctx.feed_plunge, purpose=LINK)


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
