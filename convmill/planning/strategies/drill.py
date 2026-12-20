"""Drilling: native LinuxCNC cycle intent (G81/G82/G83/G73).

The plan keeps the cycle as one ``DrillCycle`` so a post can emit it natively
or expand it into equivalent moves for a target without cycles.
"""

from __future__ import annotations

from convmill.planning.builder import Builder, PlanError
from convmill.planning.context import points
from convmill.planning.moves import DrillCycle


def plan(ctx) -> list:
    p = ctx.params
    pts = []
    for f in ctx.features:
        pts.extend(points(ctx, f))
    if not pts:
        raise PlanError("incomplete", "no hole positions")
    if p.cycle in ("peck", "chip_break") and not p.peck_depth:
        raise PlanError("incomplete", "needs a peck depth")
    if p.cycle in ("peck", "chip_break") and p.peck_depth < 0.001:
        # LinuxCNC rejects Q <= 0; a tiny Q would round to zero in the post.
        raise PlanError("params", "peck depth must be at least 0.001 in (0.025 mm)")
    if ctx.bottom_z >= ctx.feed_start_z:
        raise PlanError("heights", "Bottom Z must be below the feed start (R plane)")
    b = Builder()
    b.rapid_xy(*pts[0])
    b.rapid_z(ctx.retract_z, purpose="position")
    b.moves.append(DrillCycle(
        kind=p.cycle, points=tuple(pts), z=ctx.bottom_z, r=ctx.feed_start_z,
        initial_z=ctx.retract_z, return_to=p.return_to, feed=ctx.feed_plunge,
        peck=p.peck_depth if p.cycle in ("peck", "chip_break") else None,
        dwell=p.dwell if p.cycle in ("standard", "spot") else 0.0))
    last = pts[-1]
    b.x, b.y = last
    b.z = ctx.retract_z if p.return_to == "initial" else ctx.feed_start_z
    b.rapid_z(ctx.retract_z)
    return b.moves
