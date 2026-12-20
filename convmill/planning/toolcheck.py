"""Tool geometry against the cut: does this cutter suit this toolpath?

Uses only explicit tool tag fields (B1): untagged or invalid tool data never
decides anything here beyond the native table diameter. Returns
``(severity, code, message)`` tuples; validation turns them into findings.

Checks:
- the cutter type can do the toolpath (a drill cannot side-cut a pocket);
- the depth per pass and the total wall depth against the flute length;
- what a ball or bull nose end leaves at the floor;
- a drill's point length, and the drill against a hole drawn as a circle;
- a helix entry wide enough to leave a core standing.
"""

from __future__ import annotations

import math

from convmill.planning.builder import depth_levels
from convmill.tools.contract import (BALL, BULL, CHAMFER, DRILL, EXPLICIT, FACE, FLAT, LABELS,
                                     SPOT, TAP, THREAD, VBIT)

ERROR, WARNING, INFO = "error", "warning", "info"

SIDE_CUTTERS = {FLAT, BALL, BULL, FACE}
WALL_OPS = {"pocket", "profile"}
FLOOR_OPS = {"pocket", "face"}
POINT_DRILLS = {DRILL, SPOT}


def point_length(tool) -> float:
    """Length of a drill's conical point (tip to full diameter), or 0 when the
    tool has no explicit point angle."""
    if tool is None or tool.status != EXPLICIT or tool.kind not in POINT_DRILLS:
        return 0.0
    a = tool.fields.get("A")
    if not a or not tool.diameter:
        return 0.0
    return (tool.diameter / 2) / math.tan(math.radians(a / 2))


def per_pass(ctx, stepdown_bottom=None) -> float:
    bottom = ctx.bottom_z if stepdown_bottom is None else stepdown_bottom
    step = getattr(ctx.params, "stepdown", None)
    levels = depth_levels(ctx.surface_z, bottom, step)
    tops = [ctx.surface_z] + levels[:-1]
    return max((t - z for t, z in zip(tops, levels)), default=0.0)


def check(ctx) -> list:
    out = []
    op, tool = ctx.op, ctx.tool
    if tool is None or op.is_event:
        return out
    kind = tool.kind if tool.status == EXPLICIT else None
    name = f"T{tool.number}"
    label = LABELS.get(kind, "tool")
    depth = ctx.surface_z - ctx.bottom_z

    # -- the right kind of cutter ----------------------------------------
    if op.kind in WALL_OPS | {"face"} and kind in (DRILL, SPOT, TAP, THREAD, CHAMFER, VBIT):
        out.append((ERROR, "tool_kind",
                    f"{name} is a {label.lower()}, which cannot cut sideways for a "
                    f"{op.spec.label.lower()}. Choose an end mill"))
    if op.kind == "drill" and kind in (THREAD, CHAMFER, TAP, VBIT):
        out.append((ERROR, "tool_kind", f"{name} is a {label.lower()} and cannot drill"))
    elif op.kind == "drill" and kind in SIDE_CUTTERS:
        out.append((WARNING, "tool_kind",
                    f"{name} is an end mill used to drill: make sure it is centre cutting "
                    "and use a slow plunge"))

    # -- flute length ----------------------------------------------------
    fl = tool.fields.get("FL") if kind else None
    if fl and op.kind in WALL_OPS | {"face", "engrave"} and kind not in (THREAD,):
        bottom = ctx.bottom_z + (getattr(ctx.params, "floor_allowance", 0.0) or 0.0)
        step = per_pass(ctx, bottom)
        if step > fl + 1e-9:
            out.append((ERROR, "flute_length",
                        f"{name} has {fl:.4f} in of flute but cuts {step:.4f} in per pass: "
                        "set a smaller depth per pass"))
        elif op.kind in WALL_OPS and depth > fl + 1e-9:
            out.append((WARNING, "flute_length",
                        f"the wall is {depth:.4f} in deep and {name} has {fl:.4f} in of "
                        "flute: the shank rubs the wall above the flutes unless it is "
                        "relieved. Use a longer cutter or check the neck"))
    if fl and op.kind == "drill":
        tip_depth = depth + (point_length(tool)
                             if getattr(ctx.params, "depth_ref", "tip") == "full_diameter"
                             else 0.0)
        if tip_depth > fl + 1e-9:
            out.append((WARNING, "flute_length",
                        f"the drill goes {tip_depth:.4f} in deep and {name} has {fl:.4f} in "
                        "of flute: chips cannot leave the hole. Peck with full retracts or "
                        "use a longer drill"))

    # -- what the end shape leaves ---------------------------------------
    if op.kind in FLOOR_OPS | {"profile"} and kind == BALL:
        out.append((WARNING, "ball_floor",
                    f"{name} is a ball end mill: Bottom Z is its tip, the floor is left "
                    "scalloped between passes and the floor-to-wall corner is "
                    f"R{tool.diameter / 2:.4f}"))
    elif op.kind in FLOOR_OPS | {"profile"} and kind == BULL:
        out.append((INFO, "corner_fillet",
                    f"{name} leaves an R{tool.fields.get('CR'):.4f} fillet where the "
                    "floor meets the wall"))

    # -- drilling --------------------------------------------------------
    if op.kind == "drill" and tool.diameter:
        cycle = getattr(ctx.params, "cycle", "standard")
        tip = depth + (point_length(tool) if getattr(ctx.params, "depth_ref", "tip")
                       == "full_diameter" else 0.0)
        from convmill.planning.cutdata import peck_depth
        q = peck_depth(getattr(ctx.job, "material", None), tool.diameter)
        if cycle in ("standard", "spot") and tip > 3 * tool.diameter + 1e-9 and kind != SPOT:
            out.append((WARNING, "deep_hole",
                        f"the hole is {tip / tool.diameter:.1f} diameters deep without "
                        f"pecking: chips pack and the drill can break. Use Peck (G83) "
                        f"with a peck depth of about {q:.4f} in"))
        peck = getattr(ctx.params, "peck_depth", None)
        if cycle in ("peck", "chip_break") and peck and peck > 2 * tool.diameter + 1e-9:
            out.append((WARNING, "peck_depth",
                        f"peck depth {peck:.4f} in is over twice the drill diameter: "
                        f"about {q:.4f} in clears chips more reliably"))
    if op.kind == "drill":
        pl = point_length(tool)
        ref = getattr(ctx.params, "depth_ref", "tip")
        if pl:
            tip = ctx.bottom_z - (pl if ref == "full_diameter" else 0.0)
            full = tip + pl
            a = tool.fields.get("A")
            if kind == SPOT or getattr(ctx.params, "cycle", "") == "spot" or \
                    full > ctx.surface_z - 1e-9:
                spot = 2 * (ctx.surface_z - tip) * math.tan(math.radians(a / 2))
                spot = min(spot, tool.diameter)
                out.append((INFO, "drill_depth",
                            f"{a:g} deg point to Z{tip:.4f} leaves a {spot:.4f} in "
                            "diameter spot at the surface"))
            else:
                out.append((INFO, "drill_depth",
                            f"drill tip reaches Z{tip:.4f}; full {tool.diameter:.4f} in "
                            f"diameter to Z{full:.4f}"))
        drilling = kind == DRILL or (kind is None and getattr(ctx.params, "cycle", "") != "spot")
        for f in ctx.features if drilling else ():
            if f.kind == "circle" and getattr(f.params, "diameter", None) and tool.diameter:
                hole = f.params.diameter
                if abs(hole - tool.diameter) > 0.002 + 1e-9:
                    out.append((WARNING, "hole_size",
                                f"{f.name} is drawn {hole:.4f} in across but {name} is "
                                f"{tool.diameter:.4f} in: the hole comes out at the drill "
                                "size. Use a pocket or bore for other sizes"))

    # -- holding tabs -----------------------------------------------------
    if op.kind == "profile" and getattr(p := ctx.params, "tabs", 0):
        open_ = [f.name for f in ctx.features
                 if f.kind == "contour" and not getattr(f.params, "closed", True)]
        if open_:
            out.append((WARNING, "tabs_open",
                        f"tabs are only left on closed shapes; {', '.join(open_)} is cut "
                        "without them"))
        if p.tab_height and p.tab_height < 0.01:
            out.append((WARNING, "tabs_thin",
                        f"{p.tab_height:.4f} in tabs are very thin and may break before the "
                        "last pass ends"))

    # -- helix entry -----------------------------------------------------
    p = ctx.params
    if op.kind == "pocket" and getattr(p, "entry", "") == "helix" and \
            getattr(p, "strategy", "offset") != "adaptive" and getattr(p, "helix_diameter", None):
        if p.helix_diameter > tool.diameter + 1e-9:
            out.append((WARNING, "helix_core",
                        f"helix diameter {p.helix_diameter:.4f} in is larger than {name} "
                        f"({tool.diameter:.4f} in): a core is left standing in the middle "
                        "of the helix until the first loop removes it"))
    return out
