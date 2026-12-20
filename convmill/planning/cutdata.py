"""Cutting data: workpiece materials, suggested speeds and feeds, and a check
of the values an operation actually uses.

Headless and deterministic. Nothing here changes a job: ``suggest`` returns
values with the reasoning behind them, and ``assess`` describes the values
already entered. The operator's numbers stay authoritative (A5). Inches,
inches per minute and surface feet per minute throughout.

The starting points are conservative general-purpose figures for carbide
end mills and HSS drills, of the kind published by tool makers (for example
the University of Pennsylvania ME design guide's carbide end mill table:
aluminum 600+ SFM and 0.001/0.002/0.004 in per tooth at 1/8, 1/4 and 1/2 in).
Speeds sit at the low end of those ranges because the first machine is a
light gantry mill. They are a place to start a cut and listen, not a
guarantee: every suggestion says what it assumed.

Assumptions a tool tag cannot express yet are stated in each suggestion:
drills, spot drills and taps are taken as HSS, every other cutter as carbide,
and a cutter without an explicit flute count as 2 flutes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from convmill.tools.contract import (BALL, BULL, CHAMFER, DRILL, EXPLICIT, FACE, FLAT, SPOT,
                                     TAP, THREAD, VBIT)

UNSPECIFIED = "unspecified"


@dataclass(frozen=True)
class Material:
    id: str
    label: str
    sfm: tuple                 # carbide end mill surface speed (low, high)
    chip: tuple                # carbide in/tooth at 1/8, 1/4 and 1/2 in diameter
    drill_sfm: tuple           # HSS drill surface speed (low, high)
    drill_ipr: tuple           # HSS drill in/rev at 1/8, 1/4 and 1/2 in
    doc: float                 # suggested depth per pass for full-width cuts, x diameter
    plunge: float              # plunge feed as a fraction of the XY feed
    metal: bool = True
    note: str = ""


MATERIALS = {m.id: m for m in (
    Material("aluminum_6061", "Aluminum 6061 / 6082", (600, 1000), (0.0010, 0.0020, 0.0040),
             (200, 300), (0.0015, 0.0040, 0.0070), 0.25, 0.30,
             note="use air or mist to clear chips; built-up edge means too slow or too dry"),
    Material("aluminum_cast", "Aluminum cast / tooling plate", (500, 900),
             (0.0010, 0.0018, 0.0035), (180, 260), (0.0015, 0.0035, 0.0060), 0.25, 0.30),
    Material("brass", "Brass 360", (300, 500), (0.0010, 0.0020, 0.0030),
             (150, 200), (0.0015, 0.0035, 0.0060), 0.20, 0.30),
    Material("mild_steel", "Mild steel 1018 / A36", (250, 350), (0.0005, 0.0012, 0.0025),
             (80, 110), (0.0010, 0.0025, 0.0045), 0.10, 0.25,
             note="a light machine needs shallow passes; keep the stepover modest"),
    Material("stainless_steel", "Stainless 304 / 316", (150, 250), (0.0004, 0.0010, 0.0020),
             (30, 50), (0.0008, 0.0020, 0.0035), 0.08, 0.25,
             note="work hardens: never let the cutter rub or dwell"),
    Material("acetal_delrin", "Acetal (Delrin) / HDPE / nylon", (500, 900),
             (0.0015, 0.0030, 0.0060), (150, 250), (0.0020, 0.0050, 0.0090), 0.50, 0.40,
             metal=False, note="too light a chip melts plastic: keep the chip load up"),
    Material("acrylic", "Acrylic (PMMA)", (400, 700), (0.0010, 0.0025, 0.0050),
             (100, 200), (0.0015, 0.0040, 0.0070), 0.30, 0.35, metal=False,
             note="single or O-flute cutters avoid melting and chipping"),
    Material("wood_mdf", "Wood / MDF / plywood", (600, 1500), (0.0020, 0.0040, 0.0080),
             (300, 600), (0.0030, 0.0060, 0.0100), 0.50, 0.50, metal=False,
             note="dust extraction; burning means the chip load is too light"),
)}

CHOICES = (UNSPECIFIED,) + tuple(MATERIALS)

HSS_KINDS = {DRILL, SPOT, TAP}
DRILLING_OPS = {"drill"}
DEFAULT_FLUTES = 2
MAX_THINNING = 2.0              # never more than double the feed for a thin chip
PLUNGE_ANGLE_OPS = {"pocket", "profile", "face", "engrave"}


def material(mid: Optional[str]) -> Optional[Material]:
    return MATERIALS.get(mid or "")


def interp_by_diameter(values: tuple, d: float) -> float:
    """Value at diameter ``d`` from the 1/8, 1/4, 1/2 in points: linear in
    log(diameter) between them, proportional to diameter outside them (a
    1/16 cutter takes half the 1/8 chip, a 1 in one at most twice the 1/2)."""
    points = ((0.125, values[0]), (0.25, values[1]), (0.5, values[2]))
    if d <= points[0][0]:
        return values[0] * d / points[0][0]
    if d >= points[-1][0]:
        return values[2] * min(d / points[-1][0], 2.0)
    for (d0, v0), (d1, v1) in zip(points, points[1:]):
        if d <= d1:
            t = (math.log(d) - math.log(d0)) / (math.log(d1) - math.log(d0))
            return v0 + t * (v1 - v0)
    return values[2]


def chip_thinning(ae_fraction: float) -> float:
    """Radial chip thinning factor for a radial engagement of
    ``ae_fraction`` x diameter: the feed that keeps the real chip thickness
    at the nominal chip load. 1 at half the diameter or more."""
    a = min(max(ae_fraction, 1e-6), 1.0)
    if a >= 0.5:
        return 1.0
    return min(1.0 / math.sqrt(1.0 - (1.0 - 2.0 * a) ** 2), MAX_THINNING)


def engagement_angle(ae_fraction: float) -> float:
    """Degrees of the cutter in the cut for a straight pass."""
    a = min(max(ae_fraction, 0.0), 1.0)
    return math.degrees(math.acos(1.0 - 2.0 * a))


def radial_engagement(kind: str, params) -> tuple:
    """(radial engagement x diameter used for chip thinning, why).

    Only strategies whose every cut is at the stated engagement get thinning
    credit. Offset pockets and profiles start or may run at full width, so
    they are fed for a full-width slot."""
    if kind == "pocket" and getattr(params, "strategy", "offset") == "adaptive":
        load = getattr(params, "adaptive_load", 10.0) or 10.0
        return load / 100.0, f"adaptive at {load:g}% of the tool"
    if kind == "face":
        step = getattr(params, "stepover", 60.0) or 60.0
        return step / 100.0, f"facing at {step:g}% stepover"
    if kind == "pocket":
        return 1.0, "offset clearing starts with a full-width slot"
    if kind == "profile":
        return 1.0, "a profile can be at full width on its first pass"
    return 1.0, ""


@dataclass
class Suggestion:
    material: str
    rpm: float
    feed_xy: Optional[float]           # None for drilling (Z only)
    feed_plunge: float
    stepdown: Optional[float] = None   # only for kinds that take a depth per pass
    chip_load: float = 0.0             # nominal in/tooth (in/rev for drilling)
    sfm: float = 0.0                   # at the suggested rpm
    flutes: int = DEFAULT_FLUTES
    thinning: float = 1.0
    basis: list = field(default_factory=list)       # how it was derived
    assumptions: list = field(default_factory=list)  # what the tool data did not say
    limits: list = field(default_factory=list)       # where the machine capped a value

    def summary(self) -> str:
        parts = [f"{self.rpm:.0f} rpm ({self.sfm:.0f} SFM)"]
        if self.feed_xy is not None:
            parts.append(f"feed {self.feed_xy:.1f} in/min")
        parts.append(f"plunge {self.feed_plunge:.1f} in/min")
        if self.stepdown is not None:
            parts.append(f"depth per pass {self.stepdown:.4f} in")
        return ", ".join(parts)


PECK_FACTOR = {"stainless_steel": 0.3, "mild_steel": 0.5, "brass": 0.75}


def peck_depth(material_id: Optional[str], d: float) -> float:
    """A starting peck for a hole deeper than three diameters: one diameter
    in soft, free-cutting material, less in steels that pack chips."""
    return round(d * PECK_FACTOR.get(material_id or "", 1.0), 4)


def tool_material(tool) -> str:
    return "HSS" if tool is not None and tool.kind in HSS_KINDS else "carbide"


def flutes_of(tool) -> tuple:
    """(flutes, assumed?)"""
    if tool is not None and tool.status == EXPLICIT:
        n = tool.fields.get("N")
        if n:
            return int(n), False
    if tool is not None and tool.kind in (DRILL, SPOT):
        return 2, False
    return DEFAULT_FLUTES, True


def _kind_factor(kind: str, tool) -> tuple:
    """(chip load multiplier, why) for cutters that load differently."""
    tk = tool.kind if tool is not None else None
    if kind == "thread_mill" or tk == THREAD:
        return 0.5, "thread mill: half the end mill chip load"
    if kind in ("chamfer", "engrave") or tk in (VBIT, CHAMFER):
        return 0.5, "pointed cutter cuts on a small diameter: half the chip load"
    if tk == BALL:
        return 0.8, "ball end: 80% of the flat end mill chip load"
    if tk == FACE:
        return 1.0, ""
    return 1.0, ""


def suggest(material_id: Optional[str], tool, kind: str, params, profile) -> Optional[Suggestion]:
    """Starting speeds and feeds for an operation, or None when the material
    or the tool diameter is unknown."""
    mat = material(material_id)
    if mat is None or tool is None or not tool.diameter:
        return None
    d = tool.diameter
    s = Suggestion(mat.id, 0.0, None, 0.0)
    tmat = tool_material(tool)
    if tool.kind is None:
        s.assumptions.append(f"T{tool.number} has no tool type tag: treated as a "
                             f"{tmat} end mill")
    else:
        s.assumptions.append(f"{tmat} cutter (tool tags do not record tool material)")
    drilling = kind in DRILLING_OPS
    if drilling and tool.kind not in (DRILL, SPOT, None):
        s.assumptions.append("drilling with a non-drill cutter: drill data used")
    sfm_range = mat.drill_sfm if (drilling or tmat == "HSS") else mat.sfm
    target_sfm = sfm_range[0] + 0.4 * (sfm_range[1] - sfm_range[0])
    rpm = target_sfm * 12.0 / (math.pi * d)
    rpm = _clamp_rpm(s, rpm, profile, sfm_range, d)
    s.basis.append(f"{mat.label}: {sfm_range[0]}-{sfm_range[1]} SFM for {tmat}")

    if drilling:
        ipr = interp_by_diameter(mat.drill_ipr, d)
        if tool.kind == SPOT or getattr(params, "cycle", "") == "spot":
            ipr *= 0.5
            s.basis.append("spotting: half the drilling feed")
        s.chip_load, s.flutes = ipr, 2
        _set_rpm(s, _hold_chip(s, rpm, ipr, profile), d)
        s.feed_plunge = _clamp_feed(s, s.rpm * ipr, profile, "drilling feed")
        s.basis.append(f"{ipr:.4f} in/rev at {d:.4f} in diameter")
        return s

    flutes, assumed = flutes_of(tool)
    if assumed:
        s.assumptions.append(f"T{tool.number} has no flute count (N): {flutes} flutes assumed")
    s.flutes = flutes
    fz = interp_by_diameter(mat.chip, d)
    factor, why = _kind_factor(kind, tool)
    fz *= factor
    if why:
        s.basis.append(why)
    ae, ae_why = radial_engagement(kind, params)
    s.thinning = chip_thinning(ae)
    s.chip_load = fz
    per_rev = flutes * fz * s.thinning
    _set_rpm(s, _hold_chip(s, rpm, per_rev, profile), d)
    feed = s.rpm * per_rev
    s.basis.append(f"{fz:.4f} in/tooth x {flutes} flutes")
    if s.thinning > 1.0 + 1e-6:
        s.basis.append(f"{ae_why}: chip thinning x{s.thinning:.2f}")
    elif ae_why:
        s.basis.append(f"{ae_why}: fed for full width")
    s.feed_xy = _clamp_feed(s, feed, profile, "XY feed")
    s.feed_plunge = _clamp_feed(s, s.feed_xy * mat.plunge, profile, "plunge feed")
    if kind == "thread_mill":
        s.basis.append("feed is at the cutting edge (the thread toolpath adjusts its "
                       "centre-line feed)")
    if hasattr(params, "stepdown"):
        s.stepdown = suggest_stepdown(mat, tool, kind, params)
    return s


def suggest_stepdown(mat: Material, tool, kind: str, params) -> float:
    d = tool.diameter
    frac = mat.doc
    if kind == "pocket" and getattr(params, "strategy", "offset") == "adaptive":
        frac = min(4 * mat.doc, 1.5)          # light radial cut, deep axial
    elif kind == "face":
        frac = min(mat.doc, 0.1)              # facing skims
    elif kind == "engrave":
        frac = 0.25 if mat.metal else 0.5
    depth = d * frac
    fl = tool.fields.get("FL") if tool.status == EXPLICIT else None
    if fl:
        depth = min(depth, 0.9 * fl)
    return round(depth, 4)


def _clamp_rpm(s: Suggestion, rpm: float, profile, sfm_range, d) -> float:
    lo = getattr(profile, "spindle_min", 0.0) or 0.0
    hi = getattr(profile, "spindle_max", 0.0) or 0.0
    if hi and rpm > hi:
        s.limits.append(f"spindle maximum {hi:.0f} rpm: {hi * math.pi * d / 12:.0f} SFM "
                        f"instead of {sfm_range[0]}+ (feed follows the lower speed)")
        return hi
    if lo and rpm < lo:
        sfm = lo * math.pi * d / 12
        hot = sfm > sfm_range[1] * 1.15
        s.limits.append(f"spindle minimum {lo:.0f} rpm gives {sfm:.0f} SFM, "
                        + ("above the recommended maximum: expect heat and short tool "
                           "life; use a carbide or larger cutter" if hot else
                           "within range"))
        return lo
    return rpm


def _set_rpm(s: Suggestion, rpm: float, d: float) -> None:
    s.rpm = round(rpm / 100.0) * 100.0 if rpm >= 1000 else float(round(rpm))
    s.sfm = s.rpm * math.pi * d / 12.0


def _hold_chip(s: Suggestion, rpm: float, per_rev: float, profile) -> float:
    """Lower the rpm when the feed it needs is beyond the machine, so the chip
    keeps its thickness instead of thinning into rubbing (down to the spindle
    minimum). A slow light machine cuts better slower than with a thin chip."""
    top = getattr(profile, "max_feed", 0.0) or 0.0
    lo = getattr(profile, "spindle_min", 0.0) or 0.0
    if not top or rpm * per_rev <= top or rpm <= lo:
        return rpm
    lowered = max(top / per_rev, lo)
    s.limits.append(f"machine maximum feed {top:g} in/min: rpm lowered from {rpm:.0f} to "
                    f"{lowered:.0f} to keep the chip load")
    return lowered


def _clamp_feed(s: Suggestion, feed: float, profile, label: str) -> float:
    top = getattr(profile, "max_feed", 0.0) or 0.0
    if top and feed > top:
        s.limits.append(f"{label} capped at the machine maximum {top:g} in/min")
        feed = top
    return round(feed, 1) if feed >= 10 else round(feed, 2)


# -- assessment of entered values -------------------------------------------

@dataclass
class Assessment:
    sfm: float
    chip_load: float                   # effective in/tooth (in/rev for drilling)
    recommended: float                 # nominal for the material
    flutes: int
    thinning: float = 1.0
    problems: list = field(default_factory=list)   # (code, message)

    def text(self) -> str:
        unit = "in/rev" if self.flutes == 0 else "in/tooth"
        return f"{self.sfm:.0f} SFM, {self.chip_load:.4f} {unit}"


def actual(tool, rpm: float, feed: float, kind: str, params) -> Optional[tuple]:
    """(SFM, chip per tooth or per rev for drilling, flutes or 0, thinning)."""
    if tool is None or not tool.diameter or not rpm or not feed:
        return None
    sfm = rpm * math.pi * tool.diameter / 12.0
    if kind in DRILLING_OPS:
        return sfm, feed / rpm, 0, 1.0
    flutes, _ = flutes_of(tool)
    ae, _ = radial_engagement(kind, params)
    th = chip_thinning(ae)
    return sfm, feed / (rpm * flutes) / th, flutes, th


def assess(material_id: Optional[str], tool, kind: str, params, rpm: float,
           feed_xy: Optional[float], feed_plunge: Optional[float]) -> Optional[Assessment]:
    """How the entered rpm and feed compare with the material's starting
    point. None when the material or tool is unknown."""
    mat = material(material_id)
    if mat is None or tool is None or not tool.diameter or not rpm:
        return None
    drilling = kind in DRILLING_OPS
    feed = feed_plunge if drilling else feed_xy
    got = actual(tool, rpm, feed, kind, params)
    if got is None:
        return None
    sfm, chip, flutes, th = got
    d = tool.diameter
    tmat = tool_material(tool)
    if drilling:
        rec = interp_by_diameter(mat.drill_ipr, d)
        if tool.kind == SPOT or getattr(params, "cycle", "") == "spot":
            rec *= 0.5
        sfm_range = mat.drill_sfm
    else:
        rec = interp_by_diameter(mat.chip, d) * _kind_factor(kind, tool)[0]
        sfm_range = mat.drill_sfm if tmat == "HSS" else mat.sfm
    a = Assessment(sfm, chip, rec, flutes, th)
    unit = "in/rev" if drilling else "in/tooth"
    if chip < 0.35 * rec:
        a.problems.append(("chip_light",
                           f"{chip:.4f} {unit} is far below the {rec:.4f} suggested for "
                           f"{mat.label}: the cutter rubs instead of cutting"
                           + (" and work hardens the stainless" if mat.id == "stainless_steel"
                              else "") + (" and melts the chip" if not mat.metal else "")
                           + ". Raise the feed or lower the rpm"))
    elif chip > 1.8 * rec:
        a.problems.append(("chip_heavy",
                           f"{chip:.4f} {unit} is well above the {rec:.4f} suggested for "
                           f"{mat.label}: risk of a broken cutter. Lower the feed or raise "
                           "the rpm"))
    if mat.metal and sfm > 1.5 * sfm_range[1]:
        a.problems.append(("sfm_high",
                           f"{sfm:.0f} SFM is above the {sfm_range[1]} SFM limit for a "
                           f"{tmat} cutter in {mat.label}: the edge overheats. Lower the "
                           "rpm and the feed together"))
    return a
