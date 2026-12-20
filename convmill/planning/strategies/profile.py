"""Profiling: follow an offset of a shape at stepped depths.

Each level of a closed shape enters along a straight lead normal to the
contour, runs the full loop and leaves along the same lead. An optional
finish pass at full depth removes the wall allowance.

Open chains (drawn lines and arcs, open DXF contours) are cut "on" the line,
or beside it with side "left"/"right" of the drawn direction: the chain is
offset by the tool radius plus allowance, keeping true arcs. With an M3
spindle the material is right of travel when the tool runs on the left, so
"left" climbs going forward and "right" climbs going backward; every level
runs the same way, retracting between levels.
"""

from __future__ import annotations

from convmill.geometry.contour import Contour
from convmill.geometry.path import Arc, Line, Path
from convmill.planning.builder import Builder, PlanError, depth_levels
from convmill.planning.context import shape
from convmill.planning.moves import CUT, LEAD, PLUNGE, RAMP, WALL, Spindle
from convmill.planning.strategies import tabs
from convmill.planning.strategies.common import (approach, climb_ccw, leave, oriented,
                                                 outward_normal)


def plan(ctx) -> list:
    b = Builder()
    for f in ctx.features:
        _profile(b, ctx, shape(ctx, f), f.name)
    return b.moves


def contour(b: Builder, ctx, region, name: str, side: str, offset: float, direction: str,
            levels, feed: float, purpose: str, lead=None) -> None:
    """Shared by profile and chamfer: loops of offset contours."""
    inside = side == "inside"
    if isinstance(region, Contour):
        for path, room in _contour_targets(region, name, side, offset):
            _loops(b, ctx, path, room, inside, direction, levels, feed, purpose, lead)
        return
    target = region.offset(-offset if inside else offset)
    if target is None:
        raise PlanError("tool_too_large", f"{name}: the tool does not fit inside")
    _loops(b, ctx, target.path(), target.inradius, inside, direction, levels, feed, purpose,
           lead)


def _contour_targets(region, name, side, offset):
    """Offset paths of a general contour (Clipper), or its exact path when
    the offset is zero or the contour is open."""
    if not region.closed or offset <= 1e-12:
        if not region.closed and side != "outside" and offset > 1e-12:
            raise PlanError("open_contour", f"{name} is open: cut it 'on', 'left' or "
                                            "'right' (outside and inside need a closed shape)")
        return [(region.path(), 0.0)]
    from convmill.geometry import polygon as poly
    from convmill.geometry.offset import offset_closed
    exact = offset_closed(region.path(), -offset if side == "inside" else offset)
    if exact is not None:
        return [(exact, 0.0)]                 # true arcs: G2/G3 in the post
    if not poly.available():
        raise PlanError("unavailable", "this offset needs the pyclipper package")
    rings = poly.offset_ring(region.polygon(), -offset if side == "inside" else offset)
    if not rings:
        raise PlanError("tool_too_large", f"{name}: the tool does not fit inside")
    out = []
    for ring in rings:
        pts = ring + ring[:1]
        segs = tuple(Line(x0, y0, x1, y1) for (x0, y0), (x1, y1) in zip(pts, pts[1:])
                     if (x0, y0) != (x1, y1))
        path = Path(segs, True)
        if not path.is_ccw:
            path = path.reversed()
        out.append((path, 0.0))
    return out


def _loops(b, ctx, base, room, inside, direction, levels, feed, purpose, lead) -> None:
    """Cut a closed CCW path (or an open one, 'on') at each level."""
    if not base.closed:
        _open_chain(b, ctx, base, levels, feed, purpose)
        return
    nx, ny = outward_normal(base)
    sx, sy = base.start
    lead = ctx.tool_radius if lead is None else lead
    if inside:
        limit = room - 1e-4 if room > 0 else 0.5 * ctx.tool_radius
        lead = min(lead, max(limit, 0.0))
        lx, ly = sx - nx * lead, sy - ny * lead
    else:
        lx, ly = sx + nx * lead, sy + ny * lead
    path = oriented(base, climb_ccw(direction, inside))
    cuts, tab_top = _tabs(ctx, path)
    edge = ((ctx.tool_radius, path.is_ccw == inside)
            if ctx.op.kind == "profile" and getattr(ctx.params, "side", "") != "on" else None)
    ramp = (ctx.op.kind == "profile" and purpose == CUT
            and getattr(ctx.params, "entry", "plunge") == "ramp")
    total, first = len(levels), 1
    if ramp:
        rest = _ramp_levels(b, ctx, path, levels, cuts, tab_top, feed, purpose, inside, lead,
                            edge)
        first += len(levels) - len(rest)
        levels = rest
        if not levels:
            return
    if b.z is None or (b.x, b.y) != (lx, ly):
        approach(b, ctx, lx, ly)
    for i, z in enumerate(levels, first):
        b.mark_pass(i, total, z, _label(purpose))
        b.feed(z=z, f=ctx.feed_plunge, purpose=PLUNGE)
        b.feed(sx, sy, f=feed, purpose=LEAD)
        tabs.follow_with_tabs(b, path, cuts, z, tab_top, f=feed, plunge=ctx.feed_plunge,
                              purpose=purpose, edge=edge)
        b.feed(lx, ly, f=feed, purpose=LEAD)

def _ramp_levels(b, ctx, path, levels, cuts, tab_top, feed, purpose, inside, lead,
                 edge=None) -> list:
    """Ramp entry: from the path start, ramp down along the loop at the ramp
    angle (wrapping as often as needed), cut a full loop at depth, and ramp
    on to the next level from wherever that loop ended, without leaving the
    cut. Levels below the tab top are returned for the plunge loops (a ramp
    would cut through the tabs); the cutter has then left the cut."""
    import math as _m
    T = path.length
    if T < 1e-6:
        raise PlanError("entry_infeasible", "the contour is too short to ramp on; use plunge")
    ramped = [z for z in levels if not (cuts and z < tab_top - 1e-9)]
    rest = levels[len(ramped):]
    if not ramped:
        return rest
    tan = _m.tan(_m.radians(max(ctx.params.entry_angle, 0.1)))
    if b.z is None or (b.x, b.y) != path.start:
        approach(b, ctx, *path.start)
    b.feed(z=ctx.surface_z, f=ctx.feed_plunge, purpose=PLUNGE)
    loop, prev = path, ctx.surface_z
    n = len(levels)
    for i, z in enumerate(ramped, 1):
        b.mark_pass(i, n, z, _label(purpose))
        L = (prev - z) / tan
        remaining, zz = L, prev
        while remaining > 1e-9:
            part = min(T, remaining)
            segs = loop.segments if part >= T - 1e-9 else tabs.pieces(loop, [(0.0, part)])[0][0]
            for seg in segs:
                zz -= seg.length * tan
                _seg(b, seg, max(zz, z), feed, RAMP, edge)
            remaining -= part
        loop = _rotated(loop, L % T)
        b.feed(z=z, f=feed, purpose=RAMP)          # rounding only
        b.follow(loop, f=feed, purpose=purpose, edge=edge)
        prev = z
    tx, ty = _tangent(loop.segments[0])
    nx, ny = (ty, -tx) if loop.is_ccw else (-ty, tx)   # outward: right of travel on CCW
    if inside:
        nx, ny = -nx, -ny
    d = ctx.tool_radius if lead is None else min(lead, ctx.tool_radius)
    b.feed(b.x + nx * d, b.y + ny * d, f=feed, purpose=LEAD)
    if rest:
        leave(b, ctx)
    return rest


def _seg(b, seg, z, feed, purpose, edge=None) -> None:
    from convmill.planning.builder import edge_feed
    if isinstance(seg, Line):
        b.feed(seg.x1, seg.y1, z, f=feed, purpose=purpose)
    else:
        b.arc(seg, z, f=edge_feed(seg, feed, *edge) if edge else feed, purpose=purpose)


def _rotated(path, s: float):
    """The same closed loop starting ``s`` along it."""
    if s <= 1e-9:
        return path
    first = tabs.pieces(path, [(0.0, s)])
    head = [seg for segs, _ in first[:1] for seg in segs]
    tail = [seg for segs, _ in first[1:] for seg in segs]
    return Path(tuple(_merged(tail + head)), True)


def _merged(segs) -> list:
    """Rejoin straight pieces split by earlier rotations (one G1 per edge)."""
    out = []
    for seg in segs:
        if out and isinstance(seg, Line) and isinstance(out[-1], Line):
            a = out[-1]
            cross = (a.x1 - a.x0) * (seg.y1 - seg.y0) - (a.y1 - a.y0) * (seg.x1 - seg.x0)
            dot = (a.x1 - a.x0) * (seg.x1 - seg.x0) + (a.y1 - a.y0) * (seg.y1 - seg.y0)
            if abs(cross) < 1e-12 and dot > 0:
                out[-1] = Line(a.x0, a.y0, seg.x1, seg.y1)
                continue
        if out and isinstance(seg, Arc) and isinstance(out[-1], Arc):
            a = out[-1]
            if (abs(a.cx - seg.cx) < 1e-9 and abs(a.cy - seg.cy) < 1e-9
                    and abs(a.r - seg.r) < 1e-9 and (a.sweep > 0) == (seg.sweep > 0)
                    and abs(a.sweep + seg.sweep) <= 2 * 3.141592653589793):
                out[-1] = Arc(a.cx, a.cy, a.r, a.a0, a.sweep + seg.sweep)
                continue
        out.append(seg)
    return out


def _tangent(seg) -> tuple:
    import math as _m
    if isinstance(seg, Line):
        L = seg.length or 1.0
        return ((seg.x1 - seg.x0) / L, (seg.y1 - seg.y0) / L)
    s = 1 if seg.sweep > 0 else -1
    return (-_m.sin(seg.a0) * s, _m.cos(seg.a0) * s)


def _tabs(ctx, path) -> tuple:
    """(lifted spans, tab top Z) for a profile with holding tabs."""
    p = ctx.params
    count = getattr(p, "tabs", 0) or 0
    if ctx.op.kind != "profile" or not count:
        return [], ctx.bottom_z
    tabs.check(count, p.tab_width, p.tab_height, ctx.surface_z - ctx.bottom_z)
    return (tabs.spans(path, int(count), p.tab_width, 2 * ctx.tool_radius),
            ctx.bottom_z + p.tab_height)


def _label(purpose: str) -> str:
    return "WALL FINISH" if purpose == WALL else "PROFILE"


def _open_chain(b, ctx, path, levels, feed, purpose) -> None:
    """An open chain cut 'on' the line, zig-zagging between levels."""
    if b.z is None or (b.x, b.y) != path.start:
        approach(b, ctx, *path.start)
    forward = True
    for i, z in enumerate(levels, 1):
        b.mark_pass(i, len(levels), z, _label(purpose))
        p = path if forward else path.reversed()
        b.feed(z=z, f=ctx.feed_plunge, purpose=PLUNGE)
        b.follow(p, f=feed, purpose=purpose)
        forward = not forward


def _open_side(b: Builder, ctx, region, name, side, offset, direction, levels, feed,
               purpose) -> None:
    """An open chain cut beside the line, every level the same way."""
    from convmill.geometry.offset import offset_open
    path = offset_open(region.path(), offset if side == "right" else -offset)
    if path is None:
        raise PlanError("tool_too_large", f"{name}: the tool does not fit beside this chain "
                                          f"(a corner is tighter than the tool radius)")
    forward = (side == "left") == (direction == "climb")
    if not forward:
        path = path.reversed()
    for i, z in enumerate(levels, 1):
        b.mark_pass(i, len(levels), z, _label(purpose))
        if b.z is None or (b.x, b.y) != path.start:
            approach(b, ctx, *path.start)
        b.feed(z=z, f=ctx.feed_plunge, purpose=PLUNGE)
        b.follow(path, f=feed, purpose=purpose)


def _profile(b: Builder, ctx, region, name: str) -> None:
    p = ctx.params
    rt = ctx.tool_radius
    allow = p.allowance or 0.0
    if p.side in ("left", "right"):
        if not (isinstance(region, Contour) and not region.closed):
            raise PlanError("closed_shape", f"{name} is closed: use outside or inside "
                                            "(left and right are for open lines and arcs)")
        levels = depth_levels(ctx.surface_z, ctx.bottom_z, p.stepdown)
        if p.passes == "finish_only" and not p.finish_pass:
            raise PlanError("incomplete", f"{name}: finish only, but there is no finish pass")
        if p.passes != "finish_only":
            _open_side(b, ctx, region, name, p.side, rt + allow, p.direction, levels,
                       ctx.feed_xy, CUT)
        if p.finish_pass:
            rpm = p.wall_override.resolve_rpm(ctx.rpm)
            if rpm and abs(rpm - ctx.rpm) > 1e-6:
                b.moves.append(Spindle(rpm))
            _open_side(b, ctx, region, name, p.side, rt, p.direction, [ctx.bottom_z],
                       p.wall_override.resolve_feed(ctx.feed_xy), WALL)
            if rpm and abs(rpm - ctx.rpm) > 1e-6:
                b.moves.append(Spindle(ctx.rpm))
        leave(b, ctx)
        return
    off = 0.0 if p.side == "on" else rt + allow
    side = "outside" if p.side == "on" else p.side
    levels = depth_levels(ctx.surface_z, ctx.bottom_z, p.stepdown)
    if p.passes == "finish_only":
        if not (p.finish_pass and p.side != "on"):
            raise PlanError("incomplete", f"{name}: finish only, but there is no finish pass")
    else:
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
