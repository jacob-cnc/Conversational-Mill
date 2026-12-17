"""Resolve an operation's effective inputs before planning.

Everything a strategy may use is resolved here, once, so the GUI, the CLI
and validation see the same effective values (A5: show resolved values).
Missing inputs raise ``PlanError("incomplete", ...)`` naming each field.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from convmill.core.model import Job, Operation
from convmill.geometry import pattern
from convmill.geometry.features import GeometryIncomplete
from convmill.planning.builder import PlanError
from convmill.profiles.profile import MachineProfile
from convmill.tools.contract import EXPLICIT, ToolRecord
from convmill.tools.table import ToolSnapshot


NO_XY_FEED = {"drill"}       # drilling feeds along Z only


@dataclass
class OpContext:
    job: Job
    op: Operation
    features: list
    profile: MachineProfile
    tool: Optional[ToolRecord] = None
    surface_z: float = 0.0
    bottom_z: float = 0.0
    feed_start_z: float = 0.0
    retract_z: float = 0.0
    feed_xy: float = 0.0
    feed_plunge: float = 0.0
    rpm: float = 0.0
    notes: list = field(default_factory=list)      # resolution notes (shown as warnings)
    info: list = field(default_factory=list)       # plain information (shown as info)
    repeat: Optional[tuple] = None                 # (pattern, [(dx, dy)...]) translation pattern
    serial_index: int = 0                          # blank being planned (serial numbers)

    @property
    def tool_radius(self) -> float:
        return (self.tool.diameter or 0.0) / 2 if self.tool else 0.0

    @property
    def params(self):
        return self.op.params

    def explicit(self, key: str, default=None):
        """An explicit tool field, or ``default``. Untagged or invalid tool
        data never reaches a strategy through here."""
        if self.tool and self.tool.status == EXPLICIT:
            return self.tool.fields.get(key, default)
        return default


def resolve(job: Job, op: Operation, profile: MachineProfile,
            tools: Optional[ToolSnapshot]) -> OpContext:
    missing = []
    features = []
    spec = op.spec
    if spec is None:
        raise PlanError("unknown_kind", f"{op.kind!r} is not supported by this version")
    repeat = None
    for fid in op.feature_ids:
        f = job.feature(fid)
        if f is None:
            raise PlanError("missing_feature", f"refers to geometry {fid} that no longer exists")
        inst = [f]
        if f.kind == "pattern":
            try:
                inst = pattern.instances(job, f)
            except GeometryIncomplete as e:
                raise PlanError("incomplete", f"{f.name} needs {', '.join(e.fields)}")
            if len(op.feature_ids) == 1 and pattern.translation_only(f.params):
                repeat = (f, pattern.offsets(job, f))
        kind = inst[0].kind
        if spec.feature_kinds and kind not in spec.feature_kinds:
            raise PlanError("wrong_feature",
                            f"{spec.label} cannot use {f.name} ({kind.replace('_', ' ')})")
        features.extend(inst)
    ctx = OpContext(job, op, features, profile)
    ctx.repeat = repeat
    if spec.category == "event":
        return ctx
    if not features:
        missing.append("geometry")
    if op.tool is None:
        missing.append("tool")
    else:
        rec = tools.get(op.tool) if tools else None
        if rec is None:
            if op.tool_seen and op.tool_seen.get("diameter"):
                from convmill.tools.contract import make_record
                rec = make_record(op.tool, op.tool_seen["diameter"], None, "")
                ctx.notes.append(f"T{op.tool} not in the tool table: using the diameter "
                                 "recorded when the operation was programmed")
            else:
                raise PlanError("unknown_tool", f"T{op.tool} is not in the tool table")
        if not rec.diameter:
            raise PlanError("tool_diameter", f"T{op.tool} has no diameter in the tool table")
        ctx.tool = rec
    h, c = op.heights, op.cutting
    if h is None or h.surface_z is None:
        missing.append("Surface Z")
    if h is None or h.bottom_z is None:
        missing.append("Bottom Z")
    needed = (("XY feed", c.feed_xy if c else None),
              ("plunge feed", c.feed_plunge if c else None),
              ("spindle RPM", c.rpm if c else None))
    for name, val in needed:
        if name == "XY feed" and op.kind in NO_XY_FEED:
            continue
        if not val:
            missing.append(name)
    if missing:
        raise PlanError("incomplete", "needs " + ", ".join(missing))
    ctx.surface_z, ctx.bottom_z = h.surface_z, h.bottom_z
    fs, rt = h.feed_start.resolve(h.surface_z), h.retract.resolve(h.surface_z)
    if fs is None or rt is None:
        raise PlanError("incomplete", "needs feed start and retract heights")
    ctx.feed_start_z, ctx.retract_z = fs, rt
    ctx.feed_xy, ctx.feed_plunge, ctx.rpm = c.feed_xy or 0.0, c.feed_plunge, c.rpm
    if ctx.bottom_z > ctx.surface_z + 1e-9:
        raise PlanError("heights", "Bottom Z is above Surface Z")
    if ctx.feed_start_z < ctx.surface_z - 1e-9:
        raise PlanError("heights", "feed start is below the surface")
    if ctx.retract_z < ctx.feed_start_z - 1e-9:
        raise PlanError("heights", "retract is below the feed start")
    clear = job.clearance_z
    if clear is not None and ctx.retract_z > clear + 1e-9:
        raise PlanError("heights", "retract is above the job clearance Z")
    return ctx


def shape(ctx: OpContext, feature):
    from convmill.geometry.features import shape_of
    try:
        return shape_of(feature)
    except GeometryIncomplete as e:
        raise PlanError("incomplete", f"{feature.name} {e}") from e


def points(ctx: OpContext, feature):
    from convmill.geometry.features import points_of
    try:
        return points_of(feature)
    except GeometryIncomplete as e:
        raise PlanError("incomplete", f"{feature.name} {e}") from e
