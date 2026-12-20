"""Edge chamfer with an explicitly tagged chamfer mill, V-bit or spot drill.

For an included angle A and tip diameter TD, a chamfer of horizontal width
w has vertical depth w / tan(A/2). The tip runs ``tip_clearance`` deeper so
the tip flat stays off the chamfer face; the tool centre then sits
(cutting radius at the surface - w) from the edge.
"""

from __future__ import annotations

import math

from convmill.planning.builder import Builder, PlanError
from convmill.planning.context import shape
from convmill.planning.moves import CUT
from convmill.planning.strategies.common import leave
from convmill.planning.strategies.profile import contour
from convmill.tools.contract import CHAMFER, EXPLICIT, SPOT, VBIT


def geometry(ctx) -> tuple:
    """(tip depth below surface, centre offset from the edge)."""
    tool = ctx.tool
    if tool is None or tool.status != EXPLICIT or tool.kind not in (CHAMFER, VBIT, SPOT):
        raise PlanError("tool_fields",
                        f"T{ctx.op.tool} must be tagged as a chamfer mill, V-bit or spot "
                        "drill with its angle in the mill's tool table")
    p = ctx.params
    if not p.width:
        raise PlanError("incomplete", "needs a chamfer width")
    half = math.radians(tool.fields.get("A") / 2)
    td = tool.fields.get("TD", 0.0) or 0.0
    depth = p.width / math.tan(half) + (p.tip_clearance or 0.0)
    r_surface = td / 2 + depth * math.tan(half)
    if r_surface > tool.diameter / 2 + 1e-9:
        raise PlanError("tool_too_small",
                        f"a {p.width:.4f} in chamfer needs a cutting diameter of "
                        f"{2 * r_surface:.4f} in; T{tool.number} is {tool.diameter:.4f} in")
    return depth, r_surface - p.width


def plan(ctx) -> list:
    p = ctx.params
    depth, offset = geometry(ctx)
    z = ctx.surface_z - depth
    b = Builder()
    for f in ctx.features:
        contour(b, ctx, shape(ctx, f), f.name, p.side, offset, p.direction, [z],
                ctx.feed_xy, CUT)
    leave(b, ctx)
    return b.moves
