"""Hole wizard: one form for the holes every job has.

The operator says what the hole is for (a clearance hole, a thread, a
counterbored or countersunk screw) and where the holes are. The wizard
proposes the whole sequence (spot, drill or helical bore, thread mill,
counterbore, chamfer or countersink) with tools picked from the tool table,
depths worked out from the tool geometry, and a plain reason for every
choice and every gap. Nothing is written until ``apply``; the result is
ordinary geometry and toolpaths the operator can edit afterwards, kept
together in one group.

Rules the wizard keeps:

* Dimensions come from the operator or the size table, never from a
  template or a previous job.
* A tool is only picked when its table data fits (diameter in range, a
  tagged angle or pitch where the toolpath depends on it). Otherwise the
  tool stays blank and the reason says what is missing.
* Feeds and speeds are copied only from a toolpath in this job that uses
  the same tool for the same kind of cut; otherwise they stay blank.

Headless: no Qt. Inches throughout.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from convmill.app import edits
from convmill.assist import hole_sizes
from convmill.core.model import Cutting, Feature, Job, Operation
from convmill.core.record import LENGTH
from convmill.core.units import INCH, fmt, suffix, to_display
from convmill.tools.contract import (CHAMFER, DRILL, EXPLICIT, FLAT, SPOT, THREAD, UNTAGGED,
                                     VBIT)

PURPOSES = ("clearance", "tapped", "counterbore", "countersink", "plain")
PURPOSE_LABELS = {"clearance": "Clearance hole for a screw",
                  "tapped": "Threaded hole (thread milled)",
                  "counterbore": "Counterbored socket head screw",
                  "countersink": "Countersunk flat head screw",
                  "plain": "Plain hole of a given diameter"}
LAYOUTS = ("points", "bolt_circle", "grid")

BREAKTHROUGH = 0.02         # past the bottom of the stock on through holes
DRILL_ANGLE = 118.0         # used when a drill has no tagged point angle
SPOT_ANGLE = 90.0
PECK_RATIO = 3.0            # deeper than 3 x D: chip break; deeper than 5 x D: full peck
DRILL_TOL = 0.0015          # a plain hole's drill may differ by this much


@dataclass
class HoleRequest:
    purpose: str = "clearance"
    size: str = "1/4-20"            # hole_sizes key (all purposes but plain)
    fit: str = "normal"             # clearance holes: close | normal
    diameter: Optional[float] = None  # plain holes (and an explicit override)
    layout: str = "points"
    points: list = field(default_factory=lambda: [(0.0, 0.0)])
    bolt_circle: dict = field(default_factory=dict)  # center_x, center_y, diameter, count, start_angle
    grid: dict = field(default_factory=dict)         # origin_x, origin_y, columns, rows, pitch_x, pitch_y
    surface_z: float = 0.0
    through: bool = True
    thickness: Optional[float] = None   # through holes: stock thickness at the hole
    depth: Optional[float] = None       # blind: full-diameter depth; tapped: thread depth
    cbore_depth: Optional[float] = None  # blank: from the size table
    spot: bool = True
    chamfer: Optional[float] = None     # edge chamfer width (not for countersinks)
    name: str = ""


@dataclass
class Step:
    """One toolpath the wizard will make."""
    kind: str                       # drill | thread_mill | pocket | chamfer
    name: str
    geometry: str                   # "hole" or "cbore": which circle set it machines
    tool: Optional[int]
    surface_z: float
    bottom_z: float
    params: dict = field(default_factory=dict)
    why: str = ""                   # the reason for the tool and depth, one line
    gap: str = ""                   # what is missing (tool blank etc.)


@dataclass
class HolePlan:
    title: str
    hole_diameter: float
    cbore_diameter: Optional[float]
    centres: list
    steps: list = field(default_factory=list)
    notes: list = field(default_factory=list)       # warnings for the whole set
    errors: list = field(default_factory=list)      # nothing can be made until fixed

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self, units: str = INCH) -> list:
        """Readable lines for the wizard's review box and the status bar."""
        L = _lengths(units)
        out = [f"{self.title}: {len(self.centres)} hole(s), "
               f"D{L(self.hole_diameter)}"
               + (f", counterbore D{L(self.cbore_diameter)}" if self.cbore_diameter else "")]
        for i, s in enumerate(self.steps, 1):
            t = f"T{s.tool}" if s.tool is not None else "no tool"
            out.append(f"{i}. {s.name} ({t}) to Z{L(s.bottom_z, False)}: {s.why}")
            if s.gap:
                out.append(f"   Missing: {s.gap}")
        out += [f"Note: {n}" for n in self.notes]
        out += [f"Cannot make: {e}" for e in self.errors]
        return out


def _lengths(units: str):
    places = 4 if units == INCH else 3

    def L(v: float, unit: bool = True) -> str:
        text = f"{to_display(v, LENGTH, units):.{places}f}"
        return f"{text} {suffix(LENGTH, units)}" if unit else text
    return L


# -- layout -----------------------------------------------------------------
def centres(req: HoleRequest) -> list:
    if req.layout == "bolt_circle":
        b = req.bolt_circle
        n, r = int(b.get("count") or 0), (b.get("diameter") or 0.0) / 2
        a0 = math.radians(b.get("start_angle") or 0.0)
        return [(b.get("center_x", 0.0) + r * math.cos(a0 + math.tau * i / n),
                 b.get("center_y", 0.0) + r * math.sin(a0 + math.tau * i / n))
                for i in range(n)] if n > 0 and r > 0 else []
    if req.layout == "grid":
        g = req.grid
        cols, rows = int(g.get("columns") or 1), int(g.get("rows") or 1)
        return [(g.get("origin_x", 0.0) + i * (g.get("pitch_x") or 0.0),
                 g.get("origin_y", 0.0) + j * (g.get("pitch_y") or 0.0))
                for j in range(rows) for i in range(cols)]
    return [(float(x), float(y)) for x, y in req.points]


def _layout_errors(req: HoleRequest) -> list:
    if req.layout == "bolt_circle":
        b = req.bolt_circle
        if not b.get("diameter") or not b.get("count"):
            return ["the bolt circle needs a diameter and a hole count"]
    elif req.layout == "grid":
        g = req.grid
        if (g.get("columns") or 1) > 1 and not g.get("pitch_x"):
            return ["the grid needs an X pitch"]
        if (g.get("rows") or 1) > 1 and not g.get("pitch_y"):
            return ["the grid needs a Y pitch"]
    elif not req.points:
        return ["enter at least one hole centre"]
    return []


# -- tool choice ------------------------------------------------------------
def _tools(snapshot) -> list:
    return [] if snapshot is None else [snapshot.tools[k] for k in sorted(snapshot.tools)]


def _kind(rec) -> Optional[str]:
    """Tagged kind, or the display guess for an untagged comment."""
    if rec.status == EXPLICIT:
        return rec.kind
    return rec.guess if rec.status == UNTAGGED else None


def _angle(rec, default: float) -> float:
    if rec is not None and rec.status == EXPLICIT and rec.fields.get("A"):
        return rec.fields.get("A")
    return default


def _pick_drill(tools, lo: float, hi: float, target: float):
    """Closest drill with a diameter in [lo, hi]. Tagged drills first."""
    found = [t for t in tools if t.diameter and lo - 1e-9 <= t.diameter <= hi + 1e-9
             and _kind(t) == DRILL]
    found.sort(key=lambda t: (t.status != EXPLICIT, abs(t.diameter - target)))
    return found[0] if found else None


def _pick_flat(tools, max_d: float, min_d: float = 0.0):
    """Largest flat end mill not over ``max_d`` (rigid, fewest passes)."""
    found = [t for t in tools if t.diameter and min_d <= t.diameter <= max_d + 1e-9
             and _kind(t) == FLAT]
    found.sort(key=lambda t: (-t.diameter, t.status != EXPLICIT))
    return found[0] if found else None


def _pick_spot(tools):
    found = [t for t in tools if t.diameter and _kind(t) == SPOT]
    found.sort(key=lambda t: (t.status != EXPLICIT, t.diameter))
    return found[0] if found else None


def _pick_thread(tools, size: hole_sizes.ScrewSize, minor: float, depth: float, L):
    ok, why_not = [], []
    for t in tools:
        if not (t.diameter and t.status == EXPLICIT and t.kind == THREAD):
            continue
        f = t.fields
        if abs((f.get("A") or 0) - 60) > 0.5:
            why_not.append(f"T{t.number} is not a 60 deg form")
            continue
        if int(f.get("ROWS") or 1) > 1:
            if abs((f.get("P") or 0) - size.pitch) > 1e-4:
                why_not.append(f"T{t.number} is for another pitch")
                continue
        else:
            lo, hi = f.get("PMIN"), f.get("PMAX")
            if (lo and size.pitch < lo - 1e-6) or (hi and size.pitch > hi + 1e-6):
                why_not.append(f"T{t.number}'s pitch range does not cover {L(size.pitch)}")
                continue
        if t.diameter >= minor - 0.005:
            why_not.append(f"T{t.number} (D{L(t.diameter)}) does not fit the "
                           f"D{L(minor)} minor diameter")
            continue
        reach = f.get("RCH")
        if reach and reach + 1e-6 < depth + (f.get("OFS") or 0.0):
            why_not.append(f"T{t.number} reaches only {L(reach)}")
            continue
        ok.append(t)
    ok.sort(key=lambda t: -t.diameter)      # stiffest that fits
    return (ok[0] if ok else None), why_not


def _pick_chamfer(tools, angle: Optional[float], edge_d: float, width: float, L):
    """A tagged chamfer mill, V-bit or spot drill big enough for the chamfer.
    With ``angle`` (countersinks) the included angle must match."""
    out, why_not = [], []
    for t in tools:
        if not (t.diameter and t.status == EXPLICIT and t.kind in (CHAMFER, VBIT, SPOT)):
            continue
        a = t.fields.get("A")
        if angle is not None and abs(a - angle) > 0.5:
            why_not.append(f"T{t.number} is {a:g} deg, not {angle:g} deg")
            continue
        td = t.fields.get("TD", 0.0) or 0.0
        need = td / 2 + (width / math.tan(math.radians(a / 2)) + 0.01) * math.tan(math.radians(a / 2))
        if need > t.diameter / 2 + 1e-9:
            why_not.append(f"T{t.number} is too small for a {L(width)} chamfer")
            continue
        out.append(t)
    out.sort(key=lambda t: ({CHAMFER: 0, SPOT: 1, VBIT: 2}[t.kind], t.diameter))
    return (out[0] if out else None), why_not


def _tip(diameter: float, angle: float) -> float:
    return (diameter / 2) / math.tan(math.radians(angle / 2))


def _drill_cycle(depth: float, d: float) -> dict:
    if depth <= PECK_RATIO * d + 1e-9:
        return {"cycle": "standard"}
    peck = round(max(d, 0.02), 4)
    return {"cycle": "chip_break" if depth <= 5 * d else "peck", "peck_depth": peck}


# -- the plan ---------------------------------------------------------------
def plan(req: HoleRequest, tools=None, units: str = INCH) -> HolePlan:
    """What ``apply`` will make, with tools and reasons, worded in the
    display ``units``. Never edits the job."""
    L = _lengths(units)
    size = hole_sizes.get(req.size) if req.purpose != "plain" else None
    errors = _layout_errors(req)
    if req.purpose not in PURPOSES:
        errors.append(f"unknown hole purpose {req.purpose!r}")
    if req.purpose != "plain" and size is None:
        errors.append(f"unknown screw size {req.size!r}")
    if req.purpose == "plain" and not req.diameter:
        errors.append("enter the hole diameter")
    if req.through and not req.thickness:
        errors.append("enter the stock thickness for a through hole")
    if not req.through and not req.depth:
        errors.append("enter the hole depth" if req.purpose != "tapped" else
                      "enter the thread depth")
    if req.chamfer is not None and req.chamfer < 0:
        errors.append("the chamfer width cannot be negative")
    pts = [] if errors else centres(req)
    title = req.name or _title(req, size, units)
    if errors:
        return HolePlan(title, req.diameter or 0.0, None, pts, errors=errors)

    tl = _tools(tools)
    notes = []
    if tools is None:
        notes.append("No tool table is loaded, so every tool is left blank. Load the "
                     "tool table and run the wizard again to have tools picked.")
    top = req.surface_z

    # Hole diameter and the range a drill may be in.
    if req.purpose == "tapped":
        d, lo, hi = size.tap_drill, size.tap_drill - 0.003, size.tap_drill + 0.004
        why_d = f"tap drill for {size.label} (about 75 % thread)"
    elif req.purpose == "plain":
        d = req.diameter
        lo, hi = d - DRILL_TOL, d + DRILL_TOL
        why_d = "the diameter you entered"
    else:
        d = req.diameter or (size.close if req.fit == "close" else size.normal)
        lo, hi = size.close - 0.001, size.normal + 0.010
        why_d = f"{req.fit} clearance for {size.label}"
    cbore_d = size.cbore_dia if req.purpose == "counterbore" else None
    cbore_z = (req.cbore_depth or size.cbore_depth) if cbore_d else None

    # Depths (full diameter) for the hole itself.
    if req.purpose == "tapped":
        thread_depth = req.thickness if req.through else req.depth
    if req.through:
        full_depth = req.thickness + BREAKTHROUGH
    elif req.purpose == "tapped":
        full_depth = None                  # set once the thread mill is known
    else:
        full_depth = req.depth

    steps = []
    p = HolePlan(title, d, cbore_d, pts, steps, notes)

    # Thread mill first (its offset decides how deep the drill goes).
    thread = None
    if req.purpose == "tapped":
        thread, why_not = _pick_thread(tl, size, d, thread_depth, L)
        ofs = thread.fields.get("OFS", 0.0) if thread else 0.0
        if full_depth is None:
            full_depth = thread_depth + (ofs or 0.0) + max(2 * size.pitch, 0.03)

    # Spot.
    drill = _pick_drill(tl, lo, hi, d)
    bore = None if drill else _pick_flat(tl, 0.8 * d, 0.3 * d)
    if req.spot and bore is not None:
        notes.append("No spot drill step: an end mill bores the hole, so there is no "
                     "drill point to start true.")
    if req.spot and bore is None:
        spot = _pick_spot(tl)
        a = _angle(spot, SPOT_ANGLE)
        combined = bool(req.chamfer and req.purpose not in ("countersink", "counterbore"))
        want = d + 2 * req.chamfer if combined else 0.9 * d
        if spot is not None and spot.diameter and want > spot.diameter:
            if combined:
                combined = False
                want = 0.9 * d
            want = min(want, spot.diameter)
        sz = _tip(want, a)
        why = (f"spot to D{L(want)}, which also makes the {L(req.chamfer)} edge chamfer"
               if combined else f"spot to D{L(want)} so the drill starts true")
        if spot is not None and spot.status != EXPLICIT:
            why += f" (T{spot.number} has no tagged angle: {SPOT_ANGLE:g} deg assumed)"
        steps.append(Step("drill", f"{title} spot", "hole", spot.number if spot else None,
                          top, top - sz, {"cycle": "spot", "dwell": 0.0}, why,
                          "" if spot else "No spot drill in the tool table."))
        if combined:
            req = _without_chamfer(req)

    # Drill or helical bore.
    if drill is not None:
        a = _angle(drill, DRILL_ANGLE)
        z = top - full_depth - _tip(drill.diameter, a)
        why = (f"T{drill.number} D{L(drill.diameter)} is the {why_d}; "
               f"{L(full_depth)} at full diameter plus the {a:g} deg point")
        steps.append(Step("drill", f"{title} drill", "hole", drill.number, top, z,
                          _drill_cycle(full_depth, drill.diameter), why))
    elif bore is not None:
        why = (f"no drill near D{L(d)}; T{bore.number} (D{L(bore.diameter)}) "
               "bores it with a helix")
        stepdown = round(0.5 * bore.diameter, 4)
        steps.append(Step("pocket", f"{title} bore", "hole", bore.number, top, top - full_depth,
                          {"entry": "helix", "stepdown": stepdown}, why +
                          f", {L(stepdown)} per pass"))
    else:
        steps.append(Step("drill", f"{title} drill", "hole", None, top,
                          top - full_depth - _tip(d, DRILL_ANGLE),
                          _drill_cycle(full_depth, d), why_d,
                          f"No drill from D{L(lo)} to D{L(hi)} and no end mill small "
                          f"enough to bore it: add one to the tool table."))

    # Thread.
    if req.purpose == "tapped":
        gap = "" if thread else ("No usable thread mill: " + "; ".join(why_not)
                                 if why_not else "No thread mill in the tool table.")
        steps.append(Step("thread_mill", f"{title} thread", "hole",
                          thread.number if thread else None, top, top - thread_depth,
                          {"internal": True, "major_diameter": size.major,
                           "pitch": size.pitch, "form_angle": 60.0, "hand": "right"},
                          f"{size.label}, {L(thread_depth)} of thread", gap))
        if not req.through and full_depth > thread_depth:
            notes.append(f"The drill goes {L(full_depth - thread_depth)} past the "
                         "thread so the thread mill's tip clears the bottom.")

    # Counterbore.
    if cbore_d:
        mill = _pick_flat(tl, 0.8 * cbore_d, 0.25 * cbore_d)
        stepdown = round(0.5 * mill.diameter, 4) if mill else None
        why = (f"socket head counterbore D{L(cbore_d)} x {L(cbore_z)} deep"
               + (f", T{mill.number} at {L(stepdown)} per pass" if mill else ""))
        steps.append(Step("pocket", f"{title} counterbore", "cbore",
                          mill.number if mill else None, top, top - cbore_z,
                          {"entry": "helix", "stepdown": stepdown}, why,
                          "" if mill else f"No flat end mill under D{L(0.8 * cbore_d)}."))
        if mill is None and cbore_z is not None and full_depth < cbore_z:
            notes.append("The counterbore is deeper than the hole.")

    # Countersink or edge chamfer.
    if req.purpose == "countersink":
        width = (size.csk_dia - d) / 2
        tool, why_not = _pick_chamfer(tl, size.csk_angle, d, width, L)
        steps.append(Step("chamfer", f"{title} countersink", "hole",
                          tool.number if tool else None, top, top,
                          {"side": "inside", "width": round(width, 4)},
                          f"{size.csk_angle:g} deg flat head, D{L(size.csk_dia)} at the "
                          "surface (head flush)",
                          "" if tool else ("No matching countersink tool: "
                                           + "; ".join(why_not) if why_not
                                           else "No chamfer mill in the tool table.")))
    elif req.chamfer:
        edge = "cbore" if cbore_d else "hole"
        tool, why_not = _pick_chamfer(tl, None, cbore_d or d, req.chamfer, L)
        steps.append(Step("chamfer", f"{title} chamfer", edge,
                          tool.number if tool else None, top, top,
                          {"side": "inside", "width": req.chamfer},
                          f"{L(req.chamfer)} edge break",
                          "" if tool else ("; ".join(why_not) or
                                           "No chamfer mill in the tool table.")))

    if req.through:
        notes.append(f"Through holes go {L(BREAKTHROUGH)} below the stock "
                     "bottom: check the part sits on parallels or a spoilboard.")
    return p


def _without_chamfer(req: HoleRequest) -> HoleRequest:
    from dataclasses import replace
    return replace(req, chamfer=None)


def _title(req: HoleRequest, size, units: str = INCH) -> str:
    if req.purpose == "plain":
        if not req.diameter:
            return "Hole"
        return f"D{fmt(req.diameter, LENGTH, units, with_suffix=False).rstrip('0')} hole"
    word = {"clearance": "clearance", "tapped": "tapped", "counterbore": "c'bore",
            "countersink": "c'sink"}.get(req.purpose, "hole")
    return f"{size.key} {word}" if size else "Hole"


# -- apply ------------------------------------------------------------------
@dataclass
class Applied:
    features: list
    operations: list
    group: object


def apply(job: Job, p: HolePlan, req: HoleRequest, tools=None, profile=None) -> Applied:
    """Make the geometry, toolpaths and group. One call per undo step
    (the caller checkpoints first). With a workpiece material set and the
    cutting-data engine available, blank feeds and speed are suggested from
    the material and tool."""
    if not p.ok:
        raise ValueError("; ".join(p.errors))
    feats = {"hole": _circles(job, req, p.hole_diameter, p.title)}
    if p.cbore_diameter:
        feats["cbore"] = _circles(job, req, p.cbore_diameter, f"{p.title} counterbore")
    made_features = [f for used, made in feats.values() for f in made]
    made = []
    for s in p.steps:
        op = Operation.new(s.kind, name=_unique_op(job, s.name),
                           feature_ids=[f.id for f in feats[s.geometry][0]])
        op.tool = s.tool
        op.heights.surface_z = s.surface_z
        op.heights.bottom_z = round(s.bottom_z, 6)
        data = {**op.params.to_dict(), **{k: v for k, v in s.params.items() if v is not None}}
        op.params = type(op.params).from_dict(data)
        op.cutting = _cutting_for(job, s.kind, s.tool)
        rec = tools.get(s.tool) if tools is not None and s.tool is not None else None
        op.tool_seen = rec.as_seen() if rec else None
        job.operations.append(op)
        made.append(op)
        if s.tool is not None and not (op.cutting.feed_xy or op.cutting.rpm):
            _suggest(job, op, tools, profile)
    group = edits.make_group(job, [o.id for o in made], name=_unique_group(job, p.title))
    return Applied(made_features, made, group)


def _circles(job: Job, req: HoleRequest, diameter: float, name: str) -> list:
    """One circle at the first centre, plus a linked pattern for bolt circles
    and grids (edit the pattern to move every hole), or a copy per centre of
    a point list. Returns (features to machine, every feature made)."""
    pts = centres(req)
    x0, y0 = pts[0]
    base = Feature.new("circle", _unique_feature(job, name), center_x=round(x0, 6),
                       center_y=round(y0, 6), diameter=round(diameter, 6))
    base.source = {"from": "hole wizard", "purpose": req.purpose, "size": req.size}
    job.features.append(base)
    if len(pts) == 1:
        return [base], [base]
    if req.layout == "bolt_circle":
        b = req.bolt_circle
        pat = edits.make_pattern(job, base.id, use_in_ops=False, layout="circular",
                                 count=int(b["count"]), center_x=b.get("center_x", 0.0),
                                 center_y=b.get("center_y", 0.0), size_as="diameter",
                                 size=b["diameter"], start_angle=b.get("start_angle", 0.0),
                                 total_angle=360.0)
        return [pat], [base, pat]
    if req.layout == "grid":
        g = req.grid
        pat = edits.make_pattern(job, base.id, use_in_ops=False, layout="grid",
                                 columns=int(g.get("columns") or 1), rows=int(g.get("rows") or 1),
                                 spacing_x=g.get("pitch_x") or 0.0,
                                 spacing_y=g.get("pitch_y") or 0.0)
        return [pat], [base, pat]
    # Free point list: an exact copy per centre.
    from convmill.geometry.transform import Xform
    copies = edits.pattern_feature(job, base.id, [Xform(dx=x - x0, dy=y - y0) for x, y in pts[1:]],
                                   "hole wizard", add_to_ops=False)
    return [base] + copies, [base] + copies


def _cutting_for(job: Job, kind: str, tool: Optional[int]) -> Cutting:
    if tool is not None:
        src = next((o for o in reversed(job.operations)
                    if o.kind == kind and o.tool == tool and o.cutting is not None
                    and (o.cutting.feed_xy or o.cutting.rpm)), None)
        if src is not None:
            return Cutting.from_dict(src.cutting.to_dict())
    return Cutting()


def _suggest(job: Job, op: Operation, tools, profile) -> None:
    """Feeds and speed from the cutting-data engine, when it is present and
    the job names a material (the wizard keeps its own depth per pass)."""
    fill = getattr(edits, "apply_cut_data", None)
    if fill is None or getattr(job, "material", "unspecified") in ("", "unspecified", None):
        return
    try:
        fill(job, op.id, tools, profile, fields=("rpm", "feed_xy", "feed_plunge"))
    except (TypeError, ValueError, KeyError):
        pass                        # no suggestion: the feeds stay blank and validation says so


def _unique_op(job, base):
    names = {o.name for o in job.operations}
    name, n = base, 2
    while name in names:
        name, n = f"{base} {n}", n + 1
    return name


def _unique_feature(job, base):
    names = {f.name for f in job.features}
    name, n = base, 2
    while name in names:
        name, n = f"{base} {n}", n + 1
    return name


def _unique_group(job, base):
    names = {g.name for g in job.groups}
    name, n = base, 2
    while name in names:
        name, n = f"{base} {n}", n + 1
    return name
