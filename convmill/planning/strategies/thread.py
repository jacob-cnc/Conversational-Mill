"""Thread milling with an explicitly tagged thread mill (mandatory, A5).

Single-form tools (ROWS=1) follow one continuous helix over the thread
length, one single-turn G2/G3 per pitch. Multi-form tools cut the whole
length in one helical turn when their teeth span it.

Direction: with an M3 spindle, climb milling runs CCW inside a hole and CW
around a boss. A right-hand thread rises while turning CCW, so the climb
direction decides whether the helix runs bottom-up or top-down.

Feeds are given at the cutting edge; the centre-line feed of the helix is
scaled by (path radius / cut radius), which matters for small internal
threads.
"""

from __future__ import annotations

import math

from convmill.planning.builder import Builder, PlanError
from convmill.planning.context import points
from convmill.planning.moves import LEAD, PLUNGE, WALL, CUT, Spindle
from convmill.planning.strategies.common import climb_ccw, leave
from convmill.tools.contract import EXPLICIT, THREAD

ISO_EXT_MINOR = 1.22687      # d3 = d - 1.22687 P (60 deg, external)
ISO_INT_MINOR = 1.08253      # D1 = D - 1.08253 P (60 deg, internal)


def geometry(ctx) -> dict:
    """Validated thread geometry, or PlanError. Shared with validation."""
    p, tool = ctx.params, ctx.tool
    if tool is None or tool.status != EXPLICIT or tool.kind != THREAD:
        state = "untagged" if tool and tool.status == "untagged" else (
            f"invalid: {tool.problem}" if tool and tool.problem else "not a thread mill")
        raise PlanError("tool_fields",
                        f"T{ctx.op.tool} must be tagged as a thread mill with its form "
                        f"and tooth data in the mill's tool table ({state})")
    if not p.major_diameter or not p.pitch:
        raise PlanError("incomplete", "needs major diameter and pitch")
    P = p.pitch
    form = tool.fields.get("A")
    if abs(form - p.form_angle) > 0.5:
        raise PlanError("tool_mismatch",
                        f"T{tool.number} has a {form:g} deg form; the thread is {p.form_angle:g} deg")
    rows = int(tool.fields.get("ROWS"))
    if rows > 1:
        if abs(tool.fields.get("P") - P) > 1e-4:
            raise PlanError("tool_mismatch",
                            f"T{tool.number} is a multi-form mill for pitch "
                            f"{tool.fields.get('P'):.4f} in, not {P:.4f} in")
    else:
        lo, hi = tool.fields.get("PMIN"), tool.fields.get("PMAX")
        if (lo and P < lo - 1e-6) or (hi and P > hi + 1e-6):
            raise PlanError("tool_mismatch",
                            f"pitch {P:.4f} in is outside T{tool.number}'s range")
    rt = tool.diameter / 2
    if p.internal:
        cut = p.cut_diameter or p.major_diameter
        other = p.major_diameter - ISO_INT_MINOR * P if abs(p.form_angle - 60) < 0.5 else None
        radius = cut / 2 - rt
        if other is not None and tool.diameter >= other - 1e-6:
            raise PlanError("tool_too_large",
                            f"T{tool.number} ({tool.diameter:.4f} in) does not fit the "
                            f"{other:.4f} in minor diameter")
        if radius <= 1e-4:
            raise PlanError("tool_too_large", "the thread mill is too large for this thread")
    else:
        if p.cut_diameter:
            cut = p.cut_diameter
        elif abs(p.form_angle - 60) < 0.5:
            cut = p.major_diameter - ISO_EXT_MINOR * P
        else:
            raise PlanError("incomplete", "external non-60 deg threads need a cut diameter")
        other = p.major_diameter
        radius = cut / 2 + rt
    depth = abs(cut - other) / 2 if other else 0.0
    ofs = tool.fields.get("OFS", 0.0) or 0.0
    length = ctx.surface_z - ctx.bottom_z
    if rows > 1 and ctx.bottom_z + (rows - 1) * P + 1e-6 < ctx.surface_z:
        raise PlanError("unsupported",
                        "the thread is longer than the tool's tooth span; stepped "
                        "multi-form threading is not supported yet")
    tl = tool.fields.get("TL")
    if rows == 1 and tl and tl > P * 1.5:
        ctx.notes.append("single-form TL is longer than 1.5 pitches: check ROWS")
    reach = tool.fields.get("RCH")
    tip_low = ctx.bottom_z - ofs
    if reach and ctx.surface_z - tip_low > reach + 1e-6:
        raise PlanError("reach", f"the thread needs {ctx.surface_z - tip_low:.4f} in of reach; "
                                 f"T{tool.number} has {reach:.4f} in")
    return {"cut": cut, "radius": radius, "depth": depth, "ofs": ofs, "rows": rows,
            "length": length, "pitch": P, "rt": rt}


def plan(ctx) -> list:
    p = ctx.params
    g = geometry(ctx)
    P, R, ofs = g["pitch"], g["radius"], g["ofs"]
    ccw = climb_ccw(p.direction, inside=p.internal)
    rising = ccw == (p.hand == "right")
    feed = p.wall_override.resolve_feed(ctx.feed_xy)
    scale = R / (g["cut"] / 2)
    helix_feed = feed * scale
    # Tooth Z span: single form travels bottom .. surface + P/2 (clean top).
    bottom_tip = ctx.bottom_z - ofs
    if g["rows"] > 1:
        span = P
    else:
        span = (ctx.surface_z + P / 2) - ctx.bottom_z
    z_low, z_high = bottom_tip, bottom_tip + span
    z_start, z_end = (z_low, z_high) if rising else (z_high, z_low)
    passes = max(int(p.radial_passes or 1), 1)
    radii = [R - (g["depth"] * (1 - i / passes) if p.internal else -g["depth"] * (1 - i / passes))
             for i in range(1, passes + 1)]
    if p.spring_pass:
        radii.append(R)
    rpm = p.wall_override.resolve_rpm(ctx.rpm)
    b = Builder()
    if rpm and abs(rpm - ctx.rpm) > 1e-6:
        b.moves.append(Spindle(rpm))
    for f in ctx.features:
        for cx, cy in points(ctx, f):
            for r in radii:
                if p.internal:
                    ax, ay = cx, cy
                else:
                    ax, ay = cx + r + g["rt"] + 0.05, cy
                if b.z is not None and b.z < ctx.retract_z:
                    b.rapid_z(ctx.retract_z)
                b.rapid_xy(ax, ay)
                b.rapid_z(ctx.retract_z, purpose="position")
                b.rapid_z(ctx.feed_start_z, purpose="position")
                b.feed(z=z_start, f=ctx.feed_plunge, purpose=PLUNGE)
                b.feed(cx + r, cy, f=feed * 0.5, purpose=LEAD)
                b.helix(cx, cy, r, z_start, z_end, P, ccw=ccw, f=helix_feed,
                        purpose=WALL if r == R else CUT)
                b.feed(ax, ay, f=feed * 0.5, purpose=LEAD)
                b.rapid_z(ctx.retract_z)
    if rpm and abs(rpm - ctx.rpm) > 1e-6:
        b.moves.append(Spindle(ctx.rpm))
    leave(b, ctx)
    return b.moves
