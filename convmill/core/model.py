"""The job model (A2/A3). Inches throughout. ``None`` means "not entered".

A job holds geometry (features) independently of operations. Operations
reference features by ID, so editing a shared feature updates every user and
deleting an operation keeps its geometry. Incomplete values stay ``None``
through save and reopen.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from convmill import __version__
from convmill.core import registry
from convmill.core.ids import new_id
from convmill.core.record import (BOOL, CHOICE, FEED, LENGTH, NONE, RPM, TEXT, Record, fld)
from convmill.core.units import INCH, UNITS
from convmill.planning.cutdata import CHOICES as MATERIAL_CHOICES, UNSPECIFIED

SCHEMA = "conversational-mill/job"
SCHEMA_VERSION = 1

WORK_OFFSETS = ("G54", "G55", "G56", "G57", "G58", "G59", "G59.1", "G59.2", "G59.3")
ORDER_MODES = ("by_blank", "by_operation", "by_tool")
ORDER_LABELS = {"by_blank": "Complete blank", "by_operation": "Toolpath",
                "by_tool": "Tool"}
Z_MODES = ("surface", "absolute")


@dataclass
class ZRef(Record):
    """A height either a distance above the operation's surface or absolute."""
    mode: str = fld("surface", label="Reference", unit=CHOICE, choices=Z_MODES)
    value: Optional[float] = fld(None, label="Value", unit=LENGTH)

    def resolve(self, surface_z: Optional[float]) -> Optional[float]:
        if self.value is None:
            return None
        if self.mode == "absolute":
            return self.value
        return None if surface_z is None else surface_z + self.value


@dataclass
class Heights(Record):
    surface_z: Optional[float] = fld(None, label="Surface Z", unit=LENGTH,
                                     help="Top of this feature (absolute)")
    bottom_z: Optional[float] = fld(None, label="Bottom Z", unit=LENGTH,
                                    help="Final depth (absolute)")
    feed_start: ZRef = fld(factory=lambda: ZRef("surface", 0.05), record=ZRef,
                           label="Feed start", help="Where rapid ends and feed begins")
    retract: ZRef = fld(factory=lambda: ZRef("surface", 0.2), record=ZRef,
                        label="Retract", help="Local retract between moves")


@dataclass
class Cutting(Record):
    feed_xy: Optional[float] = fld(None, label="XY feed", unit=FEED, minimum=0)
    feed_plunge: Optional[float] = fld(None, label="Plunge feed", unit=FEED, minimum=0)
    rpm: Optional[float] = fld(None, label="Spindle", unit=RPM, minimum=0)


def _feature_params(feature: "Feature"):
    k = registry.feature_kind(feature.kind)
    return k.params if k else None


def _op_params(op: "Operation"):
    k = registry.operation_kind(op.kind)
    return k.params if k else None


@dataclass
class Feature(Record):
    id: str = fld("", form=False)
    kind: str = fld("", form=False)
    name: str = fld("", label="Name", unit=TEXT)
    params: object = fld(None, form=False)
    source: dict = fld(factory=dict, form=False)   # provenance (form, dxf layer, csv row)

    polymorphic = {"params": _feature_params}

    @classmethod
    def new(cls, kind: str, name: str = "", **values) -> "Feature":
        k = registry.feature_kind(kind)
        if k is None:
            raise KeyError(f"unknown feature kind {kind!r}")
        return cls(id=new_id("f"), kind=kind, name=name or k.label,
                   params=k.params(**values), source={"from": "form"})


@dataclass
class Operation(Record):
    id: str = fld("", form=False)
    kind: str = fld("", form=False)
    name: str = fld("", label="Name", unit=TEXT)
    enabled: bool = fld(True, label="Enabled", unit=BOOL)
    feature_ids: list = fld([], form=False)
    tool: Optional[int] = fld(None, label="Tool", unit=NONE)
    heights: Optional[Heights] = fld(None, record=Heights, form=False)
    cutting: Optional[Cutting] = fld(None, record=Cutting, form=False)
    params: object = fld(None, form=False)
    tool_seen: Optional[dict] = fld(None, form=False)   # tool data when last programmed

    polymorphic = {"params": _op_params}

    @property
    def spec(self) -> Optional[registry.OpKind]:
        return registry.operation_kind(self.kind)

    @property
    def is_event(self) -> bool:
        s = self.spec
        return bool(s and s.category == "event")

    @classmethod
    def new(cls, kind: str, name: str = "", feature_ids=(), **values) -> "Operation":
        k = registry.operation_kind(kind)
        if k is None:
            raise KeyError(f"unknown toolpath kind {kind!r}")
        machining = k.category == "machining"
        return cls(id=new_id("op"), kind=kind, name=name or k.label,
                   feature_ids=list(feature_ids),
                   heights=Heights() if machining else None,
                   cutting=Cutting() if machining else None,
                   params=k.params(**values))


@dataclass
class Placement(Record):
    id: str = fld("", form=False)
    work_offset: str = fld("G54", label="Work offset", unit=CHOICE, choices=WORK_OFFSETS)
    label: str = fld("", label="Label", unit=TEXT)
    enabled: bool = fld(True, label="Enabled", unit=BOOL)


@dataclass
class Stock(Record):
    """Optional blank for material simulation (A7/P5). Programming, preview
    and output never need it. A cylinder is the round bar inscribed in the
    X/Y box (diameter = the shorter side), axis vertical. An outline is a
    closed geometry feature (e.g. an imported DXF profile) extruded; the X/Y
    box then just bounds it."""
    enabled: bool = fld(False, label="Simulate material", unit=BOOL)
    shape: str = fld("block", label="Stock shape", unit=CHOICE,
                     choices=("block", "cylinder", "outline"),
                     help="outline: a closed shape extruded from Bottom Z to Top Z "
                          "(choose it with 'Use as stock outline' on the geometry)")
    outline: str = fld("", form=False)                 # feature id for shape "outline"
    x_min: Optional[float] = fld(-0.25, label="X min", unit=LENGTH)
    y_min: Optional[float] = fld(-0.25, label="Y min", unit=LENGTH)
    x_max: Optional[float] = fld(4.25, label="X max", unit=LENGTH)
    y_max: Optional[float] = fld(3.25, label="Y max", unit=LENGTH)
    top_z: Optional[float] = fld(0.0, label="Top Z", unit=LENGTH)
    bottom_z: Optional[float] = fld(-0.5, label="Bottom Z", unit=LENGTH)


@dataclass
class Fixture(Record):
    """A clamp, vise jaw or plate the cutter must not touch (material
    simulation only, A7). A block or a vertical cylinder inscribed in its
    X/Y box, from Bottom Z to Top Z, in work coordinates. "each_blank"
    repeats it at every work offset; "once" is checked at the first offset
    only (other offsets' positions are not known to CAM)."""
    name: str = fld("Clamp", label="Name", unit=TEXT)
    shape: str = fld("block", label="Shape", unit=CHOICE, choices=("block", "cylinder"))
    x_min: Optional[float] = fld(None, label="X min", unit=LENGTH)
    y_min: Optional[float] = fld(None, label="Y min", unit=LENGTH)
    x_max: Optional[float] = fld(None, label="X max", unit=LENGTH)
    y_max: Optional[float] = fld(None, label="Y max", unit=LENGTH)
    top_z: Optional[float] = fld(None, label="Top Z", unit=LENGTH)
    bottom_z: Optional[float] = fld(-1.0, label="Bottom Z", unit=LENGTH)
    repeat: str = fld("each_blank", label="Repeat", unit=CHOICE, choices=("each_blank", "once"))


@dataclass
class Group(Record):
    """Operations kept together (A6). Unlocked groups are organizational;
    a locked group's enabled members run together, in authored order, on
    each blank, whatever the order mode. A disabled group suppresses its
    members."""
    id: str = fld("", form=False)
    name: str = fld("Group", label="Name", unit=TEXT)
    members: list = fld(factory=list, form=False)     # op ids
    lock: bool = fld(False, label="Keep together (lock)", unit=BOOL)
    enabled: bool = fld(True, label="Enabled", unit=BOOL)


@dataclass
class Approval(Record):
    """An operator's acceptance of a finding, valid only while its inputs match."""
    code: str = fld("", form=False)
    subject: str = fld("", form=False)        # operation id or "job"
    inputs: str = fld("", form=False)         # digest of the deciding inputs
    note: str = fld("", form=False)


@dataclass
class Job(Record):
    schema: str = fld(SCHEMA, form=False)
    schema_version: int = fld(SCHEMA_VERSION, form=False)
    app_version: str = fld(__version__, form=False)
    id: str = fld("", form=False)
    name: str = fld("Untitled", label="Job name", unit=TEXT)
    notes: str = fld("", label="Notes", unit=TEXT)
    display_units: str = fld(INCH, label="Units", unit=CHOICE, choices=UNITS)
    profile_id: str = fld("", form=False)
    order_mode: str = fld("by_blank", label="Order", unit=CHOICE, choices=ORDER_MODES)
    clearance_z: Optional[float] = fld(0.5, label="Clearance Z", unit=LENGTH,
                                       help="Absolute Z for travel between toolpaths")
    material: str = fld(UNSPECIFIED, label="Workpiece material", unit=CHOICE,
                        choices=MATERIAL_CHOICES,
                        help="Used to suggest and check speeds and feeds. It never "
                             "changes a value you entered")
    stock: Stock = fld(factory=Stock, record=Stock, form=True)
    groups: list = fld(factory=list, record=Group, many=True, form=False)
    fixtures: list = fld(factory=list, record=Fixture, many=True, form=False)
    placements: list = fld(factory=list, record=Placement, many=True, form=False)
    features: list = fld(factory=list, record=Feature, many=True, form=False)
    operations: list = fld(factory=list, record=Operation, many=True, form=False)
    approvals: list = fld(factory=list, record=Approval, many=True, form=False)
    generated: Optional[dict] = fld(None, form=False)   # last generation record (derived)
    ui: dict = fld(factory=dict, form=False)            # view state (derived)

    @classmethod
    def new(cls, name: str = "Untitled", units: str = INCH) -> "Job":
        return cls(id=new_id("job"), name=name, display_units=units,
                   placements=[Placement(id=new_id("pl"), work_offset="G54", label="Blank 1")])

    # -- lookup helpers -------------------------------------------------
    def feature(self, fid: str) -> Optional[Feature]:
        return next((f for f in self.features if f.id == fid), None)

    def operation(self, oid: str) -> Optional[Operation]:
        return next((o for o in self.operations if o.id == oid), None)

    def users_of(self, fid: str) -> list:
        return [o for o in self.operations if fid in o.feature_ids]

    def group_of(self, oid: str):
        return next((g for g in self.groups if oid in g.members), None)

    def active_placements(self) -> list:
        return [p for p in self.placements if p.enabled]
