"""Machining operation parameters (A5). Intent only: no moves, no G-code.

Shared fields (tool, heights, XY/plunge feed and RPM) live on the Operation
record. These records hold what is specific to each kind. ``None`` is a
value the operator has not entered yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from convmill.core.record import (ANGLE, BOOL, CHOICE, COUNT, FEED, LENGTH, PERCENT, RPM,
                                  TIME, Record, fld, NONE)
from convmill.core.registry import register_operation

POINT_FEATURES = ("points", "bolt_circle", "grid", "circle")
REGION_FEATURES = ("rectangle", "circle", "slot", "contour")

DIRECTIONS = ("climb", "conventional")
OVERRIDE_MODES = ("inherit", "percent", "absolute")


@dataclass
class Override(Record):
    """Feed and RPM for one move purpose: inherited, a percentage or absolute."""
    feed_mode: str = fld("inherit", label="Feed", unit=CHOICE, choices=OVERRIDE_MODES)
    feed_percent: Optional[float] = fld(None, label="Feed %", unit=PERCENT, minimum=0)
    feed: Optional[float] = fld(None, label="Feed", unit=FEED, minimum=0)
    rpm_mode: str = fld("inherit", label="RPM", unit=CHOICE, choices=OVERRIDE_MODES)
    rpm_percent: Optional[float] = fld(None, label="RPM %", unit=PERCENT, minimum=0)
    rpm: Optional[float] = fld(None, label="RPM", unit=RPM, minimum=0)

    def resolve_feed(self, base: Optional[float]) -> Optional[float]:
        if self.feed_mode == "absolute":
            return self.feed
        if self.feed_mode == "percent":
            return None if base is None or self.feed_percent is None else base * self.feed_percent / 100
        return base

    def resolve_rpm(self, base: Optional[float]) -> Optional[float]:
        if self.rpm_mode == "absolute":
            return self.rpm
        if self.rpm_mode == "percent":
            return None if base is None or self.rpm_percent is None else base * self.rpm_percent / 100
        return base


def _ov():
    return fld(factory=Override, record=Override, form=True)


@dataclass
class DrillParams(Record):
    cycle: str = fld("standard", label="Cycle", unit=CHOICE,
                     choices=("standard", "spot", "peck", "chip_break"),
                     help="standard G81 (G82 with dwell), spot G82, peck G83, chip break G73")
    peck_depth: Optional[float] = fld(None, label="Peck depth", unit=LENGTH, minimum=0)
    dwell: float = fld(0.0, label="Dwell at bottom", unit=TIME, minimum=0)
    depth_ref: str = fld("tip", label="Bottom Z is", unit=CHOICE,
                         choices=("tip", "full_diameter"),
                         help="tip: the drill point stops at Bottom Z. full_diameter: the "
                              "hole is full size down to Bottom Z, so the point goes deeper "
                              "by its length (needs the drill's point angle A in the tool "
                              "table)")
    return_to: str = fld("initial", label="Return between holes", unit=CHOICE,
                         choices=("initial", "r_plane"),
                         help="initial = G98 (retract height), r_plane = G99 (feed start)")


@dataclass
class PocketParams(Record):
    mode: str = fld("pocket", label="Cut", unit=CHOICE, choices=("pocket", "boss"),
                    help="pocket: clear inside the boundary, leaving any islands. boss: "
                         "keep the shapes standing and clear around them, out to a "
                         "boundary shape or by the Boss margin")
    boss_margin: Optional[float] = fld(None, label="Boss margin (blank = tool diameter)",
                                       unit=LENGTH, minimum=0,
                                       help="Boss without a boundary shape: the width of the "
                                            "band cleared around the kept shapes (at least "
                                            "the tool diameter)")
    roles: dict = fld({}, unit=NONE, form=False,
                      help="feature id -> boundary or keep; others decided by containment")
    strategy: str = fld("offset", label="Clearing", unit=CHOICE, choices=("offset", "adaptive"),
                        help="offset: rings stepping out from the middle. adaptive: an "
                             "engagement-limited path for deep cuts at a small radial step "
                             "(uses Adaptive load and Engagement limit, not Stepover). With "
                             "stock set up, adaptive cuts nothing outside it and enters "
                             "from the air where the pocket runs past the stock edge")
    stepover: float = fld(40.0, label="Stepover (% of tool)", unit=PERCENT, minimum=1)
    stepdown: Optional[float] = fld(None, label="Depth per pass", unit=LENGTH, minimum=0)
    direction: str = fld("climb", label="Direction", unit=CHOICE, choices=DIRECTIONS)
    entry: str = fld("helix", label="Entry", unit=CHOICE, choices=("helix", "ramp", "plunge"))
    entry_angle: float = fld(3.0, label="Ramp/helix angle", unit=ANGLE, minimum=0.1)
    helix_diameter: Optional[float] = fld(None, label="Helix diameter (blank = auto)",
                                          unit=LENGTH, minimum=0)
    wall_allowance: float = fld(0.0, label="Wall allowance", unit=LENGTH, minimum=0)
    floor_allowance: float = fld(0.0, label="Floor allowance", unit=LENGTH, minimum=0)
    wall_finish: bool = fld(False, label="Wall finish pass", unit=BOOL)
    floor_finish: bool = fld(False, label="Floor finish pass", unit=BOOL)
    rest_from: Optional[float] = fld(None, label="Rest: previous tool diameter",
                                     unit=LENGTH, minimum=0,
                                     help="Cut only what a tool of this diameter left in "
                                          "the corners (rest machining). Blank: the whole "
                                          "pocket")
    passes: str = fld("all", label="Passes", unit=CHOICE, choices=("all", "finish_only"),
                      help="finish_only: only the ticked finish passes, after a roughing "
                           "toolpath on the same geometry (Extract finish makes one)")
    adaptive_load: float = fld(10.0, label="Adaptive load (% of tool)", unit=PERCENT, minimum=1,
                               help="Radial width of a straight cut at the target engagement. "
                                    "10% of the diameter is about 37 deg of engagement")
    adaptive_limit: Optional[float] = fld(None, label="Engagement limit (blank = 1.5 x target)",
                                          unit=ANGLE, minimum=1,
                                          help="The adaptive path never wraps more of the "
                                               "tool than this; checked independently")
    adaptive_tolerance: float = fld(0.0005, label="Adaptive arc fit tolerance", unit=LENGTH,
                                    minimum=0.00005)
    link_max: Optional[float] = fld(None, label="Max stay-down link (blank = 4 x tool)",
                                    unit=LENGTH, minimum=0,
                                    help="Between passes over floor this toolpath already "
                                         "cleared, the tool stays down at the cutting feed "
                                         "for links up to this long. Longer ones hop: up by "
                                         "Link lift, rapid across, feed back down. 0: always "
                                         "hop")
    link_lift: float = fld(0.005, label="Link lift", unit=LENGTH, minimum=0.001,
                           help="How far the tool rises off the cleared floor for a hop "
                                "inside this toolpath, so it never drags across the "
                                "finished floor at rapid. Separate from Feed start and "
                                "Retract Z")
    entry_override: Override = _ov()
    wall_override: Override = _ov()
    floor_override: Override = _ov()


@dataclass
class ProfileParams(Record):
    side: str = fld("outside", label="Side", unit=CHOICE,
                    choices=("outside", "inside", "on", "left", "right"),
                    help="Closed shapes: outside, center (on) or inside. Open lines and "
                         "arcs: side 1 (left of the drawn direction), center, side 2 "
                         "(right). The preview marks the sides while the toolpath is "
                         "selected")
    direction: str = fld("climb", label="Direction", unit=CHOICE, choices=DIRECTIONS)
    stepdown: Optional[float] = fld(None, label="Depth per pass", unit=LENGTH, minimum=0)
    allowance: float = fld(0.0, label="Wall allowance", unit=LENGTH, minimum=0)
    finish_pass: bool = fld(False, label="Finish pass (removes allowance)", unit=BOOL)
    passes: str = fld("all", label="Passes", unit=CHOICE, choices=("all", "finish_only"),
                      help="finish_only: only the ticked finish passes, after a roughing "
                           "toolpath on the same geometry (Extract finish makes one)")
    lead: Optional[float] = fld(None, label="Lead length (blank = tool radius)", unit=LENGTH,
                                minimum=0)
    entry: str = fld("plunge", label="Entry", unit=CHOICE, choices=("plunge", "ramp"),
                     help="plunge: straight down at the lead point each pass. ramp: down "
                          "along the contour at the ramp angle (no centre-cutting needed, "
                          "kinder to the cutter); closed shapes only")
    entry_angle: float = fld(3.0, label="Ramp angle", unit=ANGLE, minimum=0.1)
    tabs: int = fld(0, label="Holding tabs", unit=COUNT, minimum=0,
                    help="Bridges left at the bottom of a closed cut-out so the part stays "
                         "in the sheet. 0 = none")
    tab_width: Optional[float] = fld(0.25, label="Tab width", unit=LENGTH, minimum=0,
                                     help="Length of material left along the part edge")
    tab_height: Optional[float] = fld(0.03, label="Tab height", unit=LENGTH, minimum=0,
                                      help="Thickness left above Bottom Z")
    wall_override: Override = _ov()


@dataclass
class FaceParams(Record):
    stepover: float = fld(60.0, label="Stepover (% of tool)", unit=PERCENT, minimum=1)
    stepdown: Optional[float] = fld(None, label="Depth per pass", unit=LENGTH, minimum=0)
    along: str = fld("x", label="Passes along", unit=CHOICE, choices=("x", "y"))
    edge_overlap: float = fld(10.0, label="Edge overlap (% of tool)", unit=PERCENT, minimum=0)
    floor_override: Override = _ov()


@dataclass
class ThreadParams(Record):
    internal: bool = fld(True, label="Internal thread", unit=BOOL)
    major_diameter: Optional[float] = fld(None, label="Major diameter", unit=LENGTH, minimum=0)
    pitch: Optional[float] = fld(None, label="Pitch", unit=LENGTH, minimum=0,
                                 help="Distance per turn (1 / TPI for inch threads)")
    form_angle: float = fld(60.0, label="Form angle", unit=ANGLE)
    hand: str = fld("right", label="Hand", unit=CHOICE, choices=("right", "left"))
    direction: str = fld("climb", label="Direction", unit=CHOICE, choices=DIRECTIONS)
    cut_diameter: Optional[float] = fld(None, label="Cut diameter (blank = from form)",
                                        unit=LENGTH, minimum=0,
                                        help="Internal: major. External: minor (60 deg form)")
    radial_passes: int = fld(1, label="Radial passes", unit=COUNT, minimum=1)
    spring_pass: bool = fld(False, label="Spring pass", unit=BOOL)
    wall_override: Override = _ov()


@dataclass
class ChamferParams(Record):
    side: str = fld("outside", label="Edge", unit=CHOICE, choices=("outside", "inside"))
    width: Optional[float] = fld(None, label="Chamfer width", unit=LENGTH, minimum=0)
    tip_clearance: float = fld(0.01, label="Tip below chamfer", unit=LENGTH, minimum=0)
    direction: str = fld("climb", label="Direction", unit=CHOICE, choices=DIRECTIONS)


@dataclass
class EngraveParams(Record):
    stepdown: Optional[float] = fld(None, label="Depth per pass", unit=LENGTH, minimum=0,
                                    help="Blank: full depth in one pass")
    order: str = fld("shortest", label="Stroke order", unit=CHOICE,
                     choices=("shortest", "as_drawn"),
                     help="shortest: nearest stroke next, either way round")


register_operation("drill", DrillParams, "Drill", feature_kinds=POINT_FEATURES)
register_operation("pocket", PocketParams, "Pocket", feature_kinds=REGION_FEATURES)
register_operation("profile", ProfileParams, "Profile", feature_kinds=REGION_FEATURES)
register_operation("face", FaceParams, "Facing", feature_kinds=("rectangle", "circle"))
register_operation("thread_mill", ThreadParams, "Thread mill", feature_kinds=POINT_FEATURES)
register_operation("chamfer", ChamferParams, "Chamfer", feature_kinds=REGION_FEATURES)
register_operation("engrave", EngraveParams, "Engrave", feature_kinds=("text", "contour"))
