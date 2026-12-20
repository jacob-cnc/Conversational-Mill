"""Plain-language machining intent for one planned operation.

The program comments, and any client that wants the same summary, describe
what the operator asked for in shop terms: the cutter, the speeds and what
they mean for the chip, how deep and how wide each cut is, and what is left
for finishing. Lengths and feeds are passed through ``n`` (the post's number
formatter, which also converts units); everything else is unit free.
"""

from __future__ import annotations

from convmill.planning import cutdata
from convmill.planning.builder import depth_levels
from convmill.planning.toolcheck import point_length
from convmill.tools.contract import EXPLICIT, LABELS

CYCLE_CODE = {"standard": "G81", "spot": "G82", "peck": "G83", "chip_break": "G73"}


def lines(ctx, n, material_id=None, chip=None, metric=False) -> list:
    """Comment lines for one operation. ``chip`` formats a chip load (finer
    than ``n``); it defaults to ``n``."""
    op, p, tool = ctx.op, ctx.params, ctx.tool
    out = []
    if tool is not None:
        out.append("Tool: " + tool_line(tool, n))
    out.append(speed_line(ctx, n, chip or n, metric))
    out.extend(_overrides(ctx, n))
    kind = op.kind
    depth = ctx.surface_z - ctx.bottom_z
    if kind == "drill":
        out.append(_drill(ctx, n))
    elif kind in ("pocket", "profile", "face", "engrave"):
        bottom = ctx.bottom_z + (getattr(p, "floor_allowance", 0.0) or 0.0)
        levels = depth_levels(ctx.surface_z, bottom, getattr(p, "stepdown", None))
        each = (ctx.surface_z - bottom) / len(levels) if levels else depth
        text = f"Depth {n(depth)}"
        if len(levels) > 1:
            text += f", {len(levels)} passes of {n(each)}"
        else:
            text += ", one pass"
        out.append(text + _width(ctx, n))
        leave = _leave(ctx, n)
        if leave:
            out.append(leave)
        if kind == "profile" and getattr(p, "tabs", 0):
            out.append(f"Tabs: {p.tabs} x {n(p.tab_width or 0)} wide, "
                       f"{n(p.tab_height or 0)} high (top Z{n(ctx.bottom_z + (p.tab_height or 0))})")
    return [x for x in out if x]


def tool_line(tool, n) -> str:
    kind = LABELS.get(tool.kind, "untagged tool" if tool.kind is None else "tool")
    parts = [f"T{tool.number} {kind} D{n(tool.diameter)}" if tool.diameter else
             f"T{tool.number} {kind}"]
    if tool.status == EXPLICIT:
        f = tool.fields
        if f.get("N"):
            parts.append(f"{int(f.get('N'))} flute")
        if f.get("FL"):
            parts.append(f"flute length {n(f.get('FL'))}")
        if f.get("CR"):
            parts.append(f"corner R{n(f.get('CR'))}")
        if f.get("A"):
            parts.append(f"{f.get('A'):g} deg")
    return " | ".join(parts)


def speed_line(ctx, n, chip_fmt=None, metric=False) -> str:
    c = chip_fmt or n
    op, tool = ctx.op, ctx.tool
    drilling = op.kind == "drill"
    feed = ctx.feed_plunge if drilling else ctx.feed_xy
    parts = [f"S{ctx.rpm:.0f}"]
    got = cutdata.actual(tool, ctx.rpm, feed, op.kind, op.params)
    if got is not None:
        sfm, chip, flutes, th = got
        parts[0] += f" ({sfm * 0.3048:.0f} m/min)" if metric else f" ({sfm:.0f} SFM)"
        if drilling:
            parts.append(f"Feed {n(feed)} ({c(chip)}/rev)")
        else:
            nominal = chip * th
            per = f"{c(nominal)}/tooth"
            if th > 1.0 + 1e-6:
                per += f", {c(chip)} after thinning"
            parts.append(f"Feed {n(feed)} ({per})")
    elif feed:
        parts.append(f"Feed {n(feed)}")
    if not drilling and ctx.feed_plunge:
        parts.append(f"Plunge {n(ctx.feed_plunge)}")
    return " | ".join(parts)


def _overrides(ctx, n) -> list:
    p = ctx.params
    out = []
    for attr, label in (("entry_override", "Entry"), ("wall_override", "Wall finish"),
                        ("floor_override", "Floor finish")):
        ov = getattr(p, attr, None)
        if ov is None:
            continue
        if attr == "wall_override" and ctx.op.kind == "pocket" and not p.wall_finish:
            continue
        if attr == "wall_override" and ctx.op.kind == "profile" and not p.finish_pass:
            continue
        if attr == "floor_override" and ctx.op.kind == "pocket" and not p.floor_finish:
            continue
        base_feed = ctx.feed_plunge if (attr == "entry_override" and p.entry == "plunge") \
            else ctx.feed_xy
        f, s = ov.resolve_feed(base_feed), ov.resolve_rpm(ctx.rpm)
        bits = []
        if f is not None and base_feed and abs(f - base_feed) > 1e-6:
            bits.append(f"feed {n(f)}")
        if s is not None and abs(s - ctx.rpm) > 1e-6:
            bits.append(f"S{s:.0f}")
        if bits:
            out.append(f"{label}: " + ", ".join(bits))
    return out


def _width(ctx, n) -> str:
    p, d = ctx.params, (ctx.tool.diameter if ctx.tool else 0.0) or 0.0
    kind = ctx.op.kind
    if kind == "pocket":
        if getattr(p, "strategy", "offset") == "adaptive":
            ang = cutdata.engagement_angle(p.adaptive_load / 100.0)
            return (f" | Adaptive {p.adaptive_load:g}% ({n(d * p.adaptive_load / 100)}, "
                    f"{ang:.0f} deg engagement) | {p.direction}")
        entry = p.entry + (f" {p.entry_angle:g} deg" if p.entry != "plunge" else "")
        return (f" | Stepover {p.stepover:g}% ({n(d * p.stepover / 100)}) | {p.direction} "
                f"| Entry {entry}")
    if kind == "face":
        return f" | Stepover {p.stepover:g}% ({n(d * p.stepover / 100)}) along {p.along.upper()}"
    if kind == "profile":
        side = {"on": "on the line", "left": "side 1", "right": "side 2"}.get(p.side, p.side)
        entry = f" | ramp {p.entry_angle:g} deg" if getattr(p, "entry", "plunge") == "ramp" else ""
        return f" | {side} | {p.direction}{entry}"
    return ""


def _leave(ctx, n) -> str:
    p = ctx.params
    kind = ctx.op.kind
    if kind == "pocket":
        wa, fa = p.wall_allowance or 0.0, p.floor_allowance or 0.0
        fin = [x for x, on in (("wall", p.wall_finish), ("floor", p.floor_finish)) if on]
    elif kind == "profile":
        wa, fa = p.allowance or 0.0, 0.0
        fin = ["wall"] if p.finish_pass else []
    else:
        return ""
    if not (wa or fa or fin):
        return ""
    parts = []
    if wa or fa:
        parts.append(f"Allowance wall {n(wa)} floor {n(fa)}")
    if fin:
        parts.append("Finish: " + " and ".join(fin) + " in this toolpath")
    elif wa or fa:
        parts.append("left for a later finish")
    return " | ".join(parts)


def _drill(ctx, n) -> str:
    p = ctx.params
    code = CYCLE_CODE.get(p.cycle, "")
    if p.cycle == "standard" and p.dwell:
        code = "G82"
    text = f"Cycle {code}" + ("" if p.cycle == "standard" else f" {p.cycle.replace('_', ' ')}")
    if p.peck_depth and p.cycle in ("peck", "chip_break"):
        text += f" {n(p.peck_depth)}"
    if p.dwell:
        text += f" dwell {p.dwell:g} s"
    pl = point_length(ctx.tool)
    if getattr(p, "depth_ref", "tip") == "full_diameter" and pl:
        text += f" | full diameter to Z{n(ctx.bottom_z)}, tip to Z{n(ctx.bottom_z - pl)}"
    elif pl and ctx.bottom_z + pl < ctx.surface_z - 1e-9:
        text += f" | tip to Z{n(ctx.bottom_z)}, full diameter to Z{n(ctx.bottom_z + pl)}"
    elif pl:
        text += f" | tip to Z{n(ctx.bottom_z)}"
    return text
