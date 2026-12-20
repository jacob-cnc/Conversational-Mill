"""Help for each toolpath kind (lathe lesson 7), on the same five questions:

1. What will this cut?
2. What do I enter?
3. What does the planner accept?
4. What should I see?
5. What goes wrong most often?

Example values are read from the shipped bracket example when it has a
toolpath of that kind, so Help never keeps a second copy of numbers that
can drift. Headless: plain text sections.
"""

from __future__ import annotations

import os
from typing import Optional

QUESTIONS = ("What will this cut?", "What do I enter?", "What does the planner accept?",
             "What should I see?", "What goes wrong most often?")

TOPICS = {
    "drill": (
        "Holes at points: a point list, bolt circle, grid, or the centre of a circle. "
        "Spot, standard (G81, G82 with a dwell), peck (G83) or chip break (G73) cycles.",
        "The tool, Surface Z and Bottom Z (the drill tip, so add the point length for a "
        "full-diameter depth), the plunge feed and spindle speed, and a peck depth for peck "
        "or chip break. The hole wizard works all of this out for screw holes.",
        "Bottom Z must be below the feed start (the R plane), and a peck depth must be at "
        "least 0.001 in. Retract is never below the R plane.",
        "A marker at each hole in the travel order, the cycle in the Program output and "
        "one G80 after each group of holes.",
        "Bottom Z set to the full-diameter depth, so the hole is short by the drill point; "
        "and a deep hole without pecking. Spot first so small drills start true."),
    "pocket": (
        "Everything inside a closed shape down to Bottom Z, leaving any islands standing. "
        "As a boss, it keeps the shapes and clears around them. Offset rings or adaptive "
        "clearing, with optional wall and floor finish passes and rest machining.",
        "The tool, Surface Z, Bottom Z, depth per pass, stepover, entry (helix, ramp or "
        "plunge), feeds and spindle speed.",
        "The tool must fit the shape (and the helix must fit for a helix entry). Corners "
        "tighter than the tool radius are allowed but you are asked to accept the material "
        "left there; the Findings fix button can add a rest toolpath with a smaller tool.",
        "Rings stepping out from the middle, a helix or ramp at each level, and finish "
        "passes last. Turn on Material to see what stays in the corners.",
        "No depth per pass on a deep pocket (the full depth in one go), a stepover over "
        "50 % in a hard material, and a corner radius smaller than the tool."),
    "profile": (
        "Along a shape's outline: outside, inside or on it for closed shapes; side 1, "
        "centre or side 2 for open lines and arcs. True arcs, lead in and out.",
        "The tool, the side (click the picture), Surface Z, Bottom Z, depth per pass, "
        "wall allowance and finish pass, feeds and spindle speed.",
        "An open chain cannot be cut inside or outside; an inside profile needs corners "
        "the tool can reach. The gouge check refuses offsets that would cut the part.",
        "The tool path offset from the outline by the tool radius, with an arrow for the "
        "travel direction. While selected, the view shades the side being cut.",
        "The wrong side picked (the part comes out a tool diameter small), a through cut "
        "with nothing holding the part (leave a skin), and flutes shorter than the depth."),
    "face": (
        "The top of the stock flat, in rows along X or Y that start and end outside the "
        "material.",
        "A rectangle or circle at least the size of the stock, the tool, Surface Z, "
        "Bottom Z (a few thousandths below), stepover and feeds.",
        "Any face mill or flat end mill. Rows step over outside the material.",
        "Parallel rows across the whole shape, overlapping its edges by the edge overlap.",
        "A facing shape smaller than the stock, which leaves a ridge at the edges."),
    "thread_mill": (
        "Internal or external threads by helical interpolation, one turn per pitch for a "
        "single-form tool or one turn for a multi-form tool.",
        "A tool tagged as a thread mill in the mill's tool table (form angle, rows, tooth "
        "length, tip offset), the major diameter, pitch, hand, Surface Z and Bottom Z (the "
        "lowest full thread). The hole wizard fills these from the screw size.",
        "The tool's form angle and pitch must match the thread and it must fit the minor "
        "diameter. Multi-form threads longer than the teeth are not supported yet.",
        "A helix in each hole, entering from the centre with a short lead.",
        "A drilled hole too shallow for the tool tip (it hits the floor) and an untagged "
        "tool. Keep the drill ahead of the thread in the order."),
    "chamfer": (
        "An edge break along a shape's outline with a chamfer mill, V-bit or spot drill, "
        "or a countersink on a hole edge.",
        "A tagged tool (its angle and tip diameter), the edge (inside or outside), the "
        "chamfer width and Surface Z.",
        "The tool must be big enough at the surface for the chamfer width.",
        "One pass along the edge at the depth that gives the width for the tool angle.",
        "An 82 deg screw head countersunk with a 90 deg tool (the head sits proud), and "
        "Surface Z not set to the top of the edge being chamfered."),
    "engrave": (
        "Single-stroke text or lines, along the strokes at a fixed depth.",
        "The text or contour, the tool (usually a V-bit or small end mill), Surface Z, "
        "Bottom Z and depth per pass (blank cuts the full depth at once).",
        "Text and contours; strokes are ordered nearest-next unless you keep the drawn "
        "order.",
        "The strokes of the letters, with rapids between them.",
        "Text taller than the space, and a depth the V-bit makes much wider than expected."),
}


def _example(kind: str) -> Optional[str]:
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "examples", "bracket.json")
    try:
        from convmill.core.persistence import job_from_data
        import json
        with open(path, encoding="utf-8") as fh:
            job, _ = job_from_data(json.load(fh))
    except (OSError, ValueError):
        return None
    op = next((o for o in job.operations if o.kind == kind), None)
    if op is None:
        return None
    h = op.heights
    bits = [f"\"{op.name}\""]
    if op.tool is not None:
        bits.append(f"T{op.tool}")
    if h is not None and h.surface_z is not None and h.bottom_z is not None:
        bits.append(f"Surface Z {h.surface_z:.4f}, Bottom Z {h.bottom_z:.4f} in")
    step = getattr(op.params, "stepdown", None)
    if step:
        bits.append(f"{step:.4f} in per pass")
    c = op.cutting
    if c is not None and c.rpm:
        bits.append(f"{c.rpm:.0f} rpm")
    return ("In the bracket example (Examples › Bracket): " + ", ".join(bits)
            + ". Open it to see this toolpath set up.")


def kinds() -> list:
    return list(TOPICS)


def topic(kind: str) -> list:
    """[(question, answer), ...] for a toolpath kind, with the example last."""
    answers = TOPICS.get(kind)
    if answers is None:
        return []
    out = list(zip(QUESTIONS, answers))
    ex = _example(kind)
    if ex:
        out.append(("Example", ex))
    return out
