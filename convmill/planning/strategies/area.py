"""Region clearing for irregular pockets and pockets with islands.

Used when a pocket refers to a general contour or to several closed features
(the largest boundaries are outer walls, features inside them are islands).
Offsets come from Clipper (``geometry.polygon``).

Per depth level the rings are cut inside-out. The first ring of each
connected area enters by ramping along the ring itself from just above the
previous floor, so the entry always starts over cleared material and never
needs a relocated plunge. Moves between rings stay at depth only when the
straight link stays inside the cleared region; otherwise the tool lifts and
travels at a height that is clear for that line.
"""

from __future__ import annotations

import math

from convmill.geometry import polygon as poly
from convmill.geometry.contour import Contour, point_in_polygon
from convmill.geometry.features import GeometryIncomplete, shape_of
from convmill.planning import cancel
from convmill.planning.builder import Builder, PlanError, depth_levels
from convmill.planning.moves import CUT, FLOOR, LINK, RAMP, WALL, Spindle
from convmill.planning.strategies.common import leave

SAMPLE = 0.005


def outline(shape) -> list:
    if isinstance(shape, Contour):
        if not shape.closed:
            raise PlanError("open_contour", "a pocket boundary must be a closed contour")
        return shape.polygon()
    return Contour(shape.path().segments, True).polygon()


def split_islands(features) -> tuple:
    """(outers, islands, names) by containment of each feature's centre."""
    shapes = []
    for f in features:
        try:
            shapes.append((f, shape_of(f)))
        except GeometryIncomplete as e:
            raise PlanError("incomplete", f"{f.name} {e}") from e
    rings = [(f, s, outline(s)) for f, s in shapes]
    rings.sort(key=lambda r: -abs(poly._area(r[2])))
    outers, islands = [], []
    for f, s, ring in rings:
        cx, cy = ring[0]
        inside = [o for o in outers if point_in_polygon(cx, cy, o)]
        (islands if len(inside) % 2 else outers).append(ring)
    return outers, islands


def pocket_region(ctx):
    """The area a pocket operation clears (a polygon Region), from its
    features, their roles and the pocket/boss mode.

    Pocket: boundaries minus the shapes to keep. A feature's role is
    "boundary" or "keep" when the operator set one (PocketParams.roles),
    otherwise it follows containment (outermost is a boundary, inside it a
    kept island, inside that a boundary again...).

    Boss: every feature not marked boundary is kept standing; the cleared
    area runs out to the boundary features, or, without any, to the kept
    shapes grown by the boss margin (default: the tool diameter)."""
    p = ctx.params
    roles = dict(getattr(p, "roles", None) or {})
    mode = getattr(p, "mode", "pocket")
    rings = []
    for f in ctx.features:
        try:
            rings.append((f, outline(shape_of(f))))
        except GeometryIncomplete as e:
            raise PlanError("incomplete", f"{f.name} {e}") from e
    if mode == "boss":
        bounds = [r for f, r in rings if roles.get(f.id) == "boundary"]
        keep = [r for f, r in rings if roles.get(f.id) != "boundary"]
        if not keep:
            raise PlanError("incomplete", "a boss needs at least one shape to keep")
        kept = poly.region(keep, [])
        if bounds:
            outer = poly.region(bounds, [])
        else:
            margin = p.boss_margin if p.boss_margin else 2 * ctx.tool_radius
            if margin < 2 * ctx.tool_radius - 1e-9:
                raise PlanError("tool_too_large",
                                f"the boss margin ({margin:.4f} in) is narrower than the "
                                f"tool ({2 * ctx.tool_radius:.4f} in)")
            outer = poly.offset(kept, margin)      # cleared band is exactly the margin
        region = poly.boolean(outer, kept, "minus")
        if region.empty:
            raise PlanError("incomplete", "the boundary does not reach around the kept shapes")
        return region
    auto = [(f, r) for f, r in rings if f.id not in roles]
    auto.sort(key=lambda fr: -abs(poly._area(fr[1])))
    outers = [r for f, r in rings if roles.get(f.id) == "boundary"]
    islands = [r for f, r in rings if roles.get(f.id) == "keep"]
    for f, ring in auto:                         # largest first: nesting depth decides
        cx, cy = ring[0]
        if sum(point_in_polygon(cx, cy, o) for o in outers) % 2:
            islands.append(ring)
        else:
            outers.append(ring)
    if not outers:
        raise PlanError("incomplete", "a pocket needs a boundary: every shape is marked keep")
    return poly.region(outers, islands)


def island_ids(features) -> set:
    """IDs of closed features that lie inside another feature (islands)."""
    rings = []
    for f in features:
        try:
            rings.append((f.id, outline(shape_of(f))))
        except (GeometryIncomplete, PlanError):
            continue
    rings.sort(key=lambda r: -abs(poly._area(r[1])))
    out, outers = set(), []
    for fid, ring in rings:
        x, y = ring[0]
        if sum(point_in_polygon(x, y, o) for o in outers) % 2:
            out.add(fid)
        else:
            outers.append(ring)
    return out


def plan_pocket(b: Builder, ctx) -> None:
    if not poly.available():
        raise PlanError("unavailable", "irregular pockets need the optional pyclipper "
                                       "package, which is not installed")
    p = ctx.params
    rt = ctx.tool_radius
    wa, fa = p.wall_allowance or 0.0, p.floor_allowance or 0.0
    base = pocket_region(ctx)
    rough = poly.offset(base, -(rt + wa))
    if rough.empty:
        raise PlanError("tool_too_large", "the tool (plus wall allowance) does not fit")
    if p.rest_from:
        rough = _rest_centres(base, rough, rt, wa, p.rest_from / 2)
        if rough.empty:
            ctx.notes.append("rest machining: a tool of the previous diameter leaves "
                             "nothing this tool can reach")
            return
    step = max(p.stepover, 1.0) / 100.0 * 2 * rt
    levels_xy = []
    k = 0
    while True:
        cancel.check()
        r = poly.offset(rough, -k * step) if k else rough
        if r.empty or k > 2000:
            break
        levels_xy.append(r)
        k += 1
    climb = p.direction == "climb"
    rings = []                       # inside-out
    for r in reversed(levels_xy):
        for ring in r.rings():
            rings.append(ring if climb else list(reversed(ring)))
    angle = math.radians(max(p.entry_angle, 0.5))
    gap = ctx.feed_start_z - ctx.surface_z
    entry_feed = p.entry_override.resolve_feed(ctx.feed_xy)
    rough_floor = ctx.bottom_z + fa
    z_levels = depth_levels(ctx.surface_z, rough_floor, p.stepdown)

    start = rings[0][0]
    b.rapid_xy(*start)
    b.rapid_z(ctx.retract_z, purpose="position")
    b.rapid_z(ctx.feed_start_z, purpose="position")
    floor = p.floor_finish and fa > 1e-9
    if p.passes == "finish_only":
        if not (floor or p.wall_finish):
            raise PlanError("incomplete", "finish only, but no finish pass is ticked")
    else:
        prev = ctx.surface_z
        for i, z in enumerate(z_levels, 1):
            b.mark_pass(i, len(z_levels), z)
            _clear(b, ctx, rough, rings, prev, z, gap, angle, entry_feed, ctx.feed_xy, CUT)
            prev = z
    if floor:
        rpm = p.floor_override.resolve_rpm(ctx.rpm)
        _rpm(b, rpm, ctx.rpm)
        _clear(b, ctx, rough, rings, rough_floor, ctx.bottom_z, gap, angle, entry_feed,
               p.floor_override.resolve_feed(ctx.feed_xy), FLOOR)
        _rpm(b, ctx.rpm, rpm)
    if p.wall_finish:
        final = poly.offset(base, -rt)
        rpm = p.wall_override.resolve_rpm(ctx.rpm)
        _rpm(b, rpm, ctx.rpm)
        wf = p.wall_override.resolve_feed(ctx.feed_xy)
        zw = ctx.bottom_z if floor else rough_floor       # the deepest cleared floor
        above = min(zw + gap, ctx.feed_start_z)
        for ring in final.rings():
            ring = ring if climb else list(reversed(ring))
            _goto_ring(b, ctx, rough, ring, zw, above, wf)
            _lap(b, ring, wf, WALL)
        _rpm(b, ctx.rpm, rpm)
    leave(b, ctx)


REST_MIN = 0.0005          # inch: slivers thinner than this are left alone


def _rest_centres(base, rough, rt, wa, prev_r):
    """Tool-centre region for rest machining (A5): where this tool can go
    (``rough``) that is within reach of material the previous, larger tool
    could not cut. Both keep the same wall allowance."""
    if prev_r <= rt + 1e-9:
        raise PlanError("rest_tool", "rest machining needs the previous tool to be larger "
                                     "than this one")
    prev_cut = poly.offset(poly.offset(base, -(prev_r + wa)), prev_r)
    left = poly.boolean(poly.offset(base, -wa), prev_cut, "minus")
    left = poly.offset(poly.offset(left, -REST_MIN), REST_MIN)     # drop numerical slivers
    if left.empty:
        return left
    return poly.boolean(rough, poly.offset(left, rt), "intersect")


def _rpm(b, rpm, current):
    if rpm and current and abs(rpm - current) > 1e-6:
        b.moves.append(Spindle(rpm))


def _clear(b, ctx, rough, rings, prev, z, gap, angle, entry_feed, feed, purpose):
    above = min(prev + gap, ctx.feed_start_z)
    done = []
    for ring in rings:
        i = poly.nearest_index(ring, b.x, b.y)
        target = ring[i]
        if done and _inside_line(rough, (b.x, b.y), target):
            b.feed(*target, f=feed, purpose=LINK)
            ring = poly.rotate_to(ring, i)
            _lap(b, ring, feed, purpose)
        else:
            ring = poly.rotate_to(ring, i)
            _travel(b, ctx, rough, ring[0], above)
            _ramp(b, ring, above, z, angle, entry_feed)
            _lap(b, poly.rotate_to(ring, poly.nearest_index(ring, b.x, b.y)), feed, purpose)
        done.append(ring)
    b.rapid_z(above, purpose="position")


def _travel(b, ctx, rough, xy, above):
    if b.z is not None and b.z < above:
        b.rapid_z(above, purpose="position")
    if not _inside_line(rough, (b.x, b.y), xy):
        b.rapid_z(ctx.feed_start_z, purpose="position")
    b.rapid_xy(*xy)
    if b.z > above:
        b.rapid_z(above, purpose="position")


def _goto_ring(b, ctx, rough, ring, z, above, feed):
    i = poly.nearest_index(ring, b.x, b.y)
    ring[:] = poly.rotate_to(ring, i)
    if _inside(rough, b.x, b.y) and _inside_line(rough, (b.x, b.y), ring[0]):
        if b.z > above:                       # down over cleared floor, then out
            b.rapid_z(above, purpose="position")
        if b.z > z + 1e-9:
            b.feed(z=z, f=ctx.feed_plunge, purpose=LINK)
        b.feed(*ring[0], f=feed, purpose=LINK)
    else:
        # go down over the cleared floor next to the wall, then step out
        # to it: plunging on the wall line would cut the allowance end-on
        pts = [q for r in rough.rings() for q in r]
        near = min(pts, key=lambda q: math.dist(q, ring[0])) if pts else ring[0]
        _travel(b, ctx, rough, near, above)
        b.feed(z=z, f=ctx.feed_plunge, purpose=LINK)
        b.feed(*ring[0], f=feed, purpose=LINK)


def _ramp(b, ring, z_top, z_bot, angle, feed):
    """Descend along the ring from its first point until z_bot."""
    if z_top <= z_bot + 1e-9:
        return
    slope = math.tan(angle)
    z = z_top
    pts = ring[1:] + ring[:1]
    i = 0
    guard = 0
    while z > z_bot + 1e-9 and guard < 100000:
        x, y = pts[i % len(pts)]
        d = math.dist((b.x, b.y), (x, y))
        nz = z - d * slope
        if nz <= z_bot:
            t = (z - z_bot) / max(d * slope, 1e-12)
            mx, my = b.x + (x - b.x) * t, b.y + (y - b.y) * t
            b.feed(mx, my, z_bot, f=feed, purpose=RAMP)
            return
        b.feed(x, y, nz, f=feed, purpose=RAMP)
        z = nz
        i += 1
        guard += 1


def _lap(b, ring, feed, purpose):
    """One full lap from the ring's first point."""
    b.feed(*ring[0], f=feed, purpose=purpose)
    for x, y in ring[1:] + ring[:1]:
        b.feed(x, y, f=feed, purpose=purpose)


def _inside(rough, x, y) -> bool:
    for outer, holes in rough.parts:
        if point_in_polygon(x, y, outer) and not any(point_in_polygon(x, y, h) for h in holes):
            return True
    return False


def _inside_line(rough, a, c) -> bool:
    """True when the straight XY line stays inside the tool-centre region
    (so it never crosses an island or the wall)."""
    if a[0] is None:
        return False
    n = max(2, int(math.dist(a, c) / SAMPLE))
    tol = 1e-4
    for k in range(n + 1):
        t = k / n
        x, y = a[0] + (c[0] - a[0]) * t, a[1] + (c[1] - a[1]) * t
        if not _inside(rough, x, y) and not _near_ring(rough, x, y, tol):
            return False
    return True


def _near_ring(rough, x, y, tol) -> bool:
    for ring in rough.rings():
        for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
            dx, dy = x1 - x0, y1 - y0
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / L2))
            if math.hypot(x - (x0 + t * dx), y - (y0 + t * dy)) < tol:
                return True
    return False
