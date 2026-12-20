"""The common planning pipeline (A6) used by preview, validation and posts.

resolve inputs -> schedule occurrences -> plan each operation once ->
assemble the program (work offsets, tool changes, spindle, transfers,
events) -> hand the ordered moves to a post.

Each operation is planned once in work coordinates and reused for every
placement. An operation that cannot be planned records its ``PlanError``;
the rest of the program still plans so previews stay available (A6: block
only the invalid result).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from convmill.core.model import Job
from convmill.planning import cancel, estimate
from convmill.planning.builder import PlanError
from convmill.planning.context import OpContext, resolve
from convmill.planning.moves import (Begin, Comment, Custom, Dwell, End, Rapid, RepeatEnd,
                                     RepeatStart, Spindle, Stop, ToolChange, WorkOffset,
                                     shifted)
from convmill.planning.schedule import Occurrence, schedule
from convmill.planning.strategies import STRATEGIES
from convmill.profiles.profile import MachineProfile
from convmill.tools.table import ToolSnapshot


@dataclass
class ProgramPlan:
    job: Job
    profile: MachineProfile
    occurrences: list = field(default_factory=list)
    moves: list = field(default_factory=list)          # the whole program, ordered
    op_moves: dict = field(default_factory=dict)       # op id -> strategy moves
    variants: dict = field(default_factory=dict)       # (op id, blank index) -> moves (serials)
    contexts: dict = field(default_factory=dict)       # op id -> OpContext
    errors: dict = field(default_factory=dict)         # op id -> PlanError
    partial: bool = False                              # a selected scope, not a program
    seconds: float = 0.0
    unverified_after: Optional[int] = None             # first occurrence after a custom block

    @property
    def complete(self) -> bool:
        return not self.errors and bool(self.occurrences)

    def tools_used(self) -> list:
        seen = []
        for oc in self.occurrences:
            op = self.job.operation(oc.op_id)
            if not op.is_event and op.tool is not None and op.tool not in seen:
                seen.append(op.tool)
        return seen


def plan_operation(job: Job, op, profile: MachineProfile,
                   tools: Optional[ToolSnapshot], index: int = 0) -> tuple:
    """(context or None, moves, PlanError or None) for one operation, as
    cut on the blank at ``index`` (only serial numbers depend on it)."""
    try:
        ctx = resolve(job, op, profile, tools)
        ctx.serial_index = index
        if op.is_event:
            return ctx, [], None
        _size_guard(ctx, profile)
        return ctx, _moves(job, ctx), None
    except PlanError as e:
        return None, [], e


def _size_guard(ctx: OpContext, profile: MachineProfile) -> None:
    """Refuse geometry far bigger than the machine before planning it: a
    mistyped size (1e6 for 1.6) would otherwise plan for minutes."""
    from convmill.geometry.features import GeometryIncomplete, outline_of, points_of
    t = profile.travel
    span = max(t.x_max - t.x_min, t.y_max - t.y_min)
    limit = 2 * span if span > 0 else 100.0
    for f in ctx.features:
        try:
            lines = outline_of(f, 0.05)
            pts = [q for ln in lines for q in ln] if lines is not None else points_of(f)
        except (GeometryIncomplete, ValueError):
            continue                          # the strategy reports what is missing
        if not pts:
            continue
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        size = max(max(xs) - min(xs), max(ys) - min(ys))
        if size > limit:
            raise PlanError("too_large", f"{f.name} is {size:.4g} in across, more than "
                                         f"twice the machine's travel ({span:g} in): "
                                         "check its size")


def _moves(job: Job, ctx: OpContext) -> list:
    strategy = STRATEGIES.get(ctx.op.kind)
    if strategy is None:
        raise PlanError("unsupported", f"no strategy for {ctx.op.kind}")
    if ctx.repeat:
        return _repeat(job, ctx, strategy)
    return strategy(ctx)


def serial_features(ctx: OpContext) -> list:
    """Text features of this operation that carry a serial number."""
    return [f for f in ctx.features
            if f.kind == "text" and getattr(f.params, "serial", None) is not None
            and f.params.serial.enabled]


def serial_assignments(plan: "ProgramPlan") -> dict:
    """op id -> [(work offset, text per serial feature...)] in blank order:
    what each blank gets, for review before output (A5)."""
    from convmill.geometry.text import text_for
    out = {}
    for oid, ctx in plan.contexts.items():
        feats = serial_features(ctx)
        if not feats:
            continue
        seen = {}
        for oc in plan.occurrences:
            if oc.op_id == oid and oc.placement_index not in seen:
                seen[oc.placement_index] = (oc.work_offset,
                                            [text_for(f.params, oc.placement_index) for f in feats])
        out[oid] = [seen[i] for i in sorted(seen)]
    return out


def _repeat(job: Job, ctx: OpContext, strategy) -> list:
    """A translation pattern: plan the source instance once and repeat it,
    each block wrapped in RepeatStart/RepeatEnd and starting and ending at
    the clearance height (so it can be a subroutine)."""
    pat, shifts = ctx.repeat
    every = ctx.features
    ctx.features = every[:1]
    try:
        base = strategy(ctx)
    finally:
        ctx.features = every
    clear = job.clearance_z if job.clearance_z is not None else 0.5
    key = f"{ctx.op.id}:{pat.id}"
    out = []
    for n, (dx, dy) in enumerate(shifts, start=1):
        out.append(RepeatStart(key, n, len(shifts), dx, dy))
        out.append(Rapid(z=clear, purpose="clearance"))
        out.extend(shifted(m, dx, dy) for m in base)
        out.append(Rapid(z=clear, purpose="clearance"))
        out.append(RepeatEnd(key, n))
    return out


def plan_job(job: Job, profile: MachineProfile, tools: Optional[ToolSnapshot],
             only=None) -> ProgramPlan:
    plan = ProgramPlan(job, profile, partial=only is not None)
    plan.occurrences = schedule(job, only)
    for oid in dict.fromkeys(oc.op_id for oc in plan.occurrences):
        cancel.check()
        op = job.operation(oid)
        ctx, moves, err = plan_operation(job, op, profile, tools)
        if err is not None:
            plan.errors[oid] = err
        else:
            plan.contexts[oid] = ctx
            plan.op_moves[oid] = moves
            if serial_features(ctx):
                _plan_serials(plan, oid, ctx)
    _assemble(plan)
    _spinup(plan)
    plan.seconds = estimate.seconds(plan.moves, profile.rapid_feed)
    return plan


def _plan_serials(plan: ProgramPlan, oid: str, ctx: OpContext) -> None:
    """Serial numbers differ per blank, so plan the operation once per blank."""
    blanks = sorted({oc.placement_index for oc in plan.occurrences if oc.op_id == oid})
    try:
        for i in blanks:
            ctx.serial_index = i
            plan.variants[(oid, i)] = _moves(plan.job, ctx)
    except PlanError as e:
        plan.errors[oid] = e
        del plan.contexts[oid], plan.op_moves[oid]
    finally:
        ctx.serial_index = 0


def _assemble(plan: ProgramPlan) -> None:
    job, out = plan.job, plan.moves
    clear = job.clearance_z if job.clearance_z is not None else 0.5
    tool = None
    rpm = None
    wcs = None
    for k, oc in enumerate(plan.occurrences):
        op = job.operation(oc.op_id)
        if oc.op_id in plan.errors:
            out.append(Begin(oc))
            out.append(Comment(f"{op.name}: not planned ({plan.errors[oc.op_id]})"))
            out.append(End(oc))
            continue
        out.append(Begin(oc))
        if wcs != oc.work_offset:
            out.append(WorkOffset(oc.work_offset))
            wcs = oc.work_offset
        if op.is_event:
            p = op.params
            if op.kind == "comment":
                out.append(Comment(p.text))
            elif op.kind in ("pause", "optional_stop"):
                out.append(Rapid(z=clear, purpose="clearance"))
                out.append(Spindle(None))
                rpm = None
                out.append(Stop(op.kind == "optional_stop", p.message))
            elif op.kind == "custom_block":
                out.append(Custom(p.text))
                rpm, wcs = None, None          # unknown after operator code
                if plan.unverified_after is None:
                    plan.unverified_after = k
            out.append(End(oc))
            continue
        ctx: OpContext = plan.contexts[oc.op_id]
        if not plan.op_moves[oc.op_id] and (oc.op_id, oc.placement_index) not in plan.variants:
            out.append(Comment(f"{op.name}: nothing to cut"))   # e.g. rest with nothing left
            out.append(End(oc))
            continue
        if tool != op.tool:
            out.append(Rapid(z=clear, purpose="clearance"))
            if rpm:
                out.append(Spindle(None))
                rpm = None
            out.append(ToolChange(op.tool, ctx.tool.label if ctx.tool else ""))
            tool = op.tool
        if rpm is None or abs(rpm - ctx.rpm) > 1e-6:
            out.append(Spindle(ctx.rpm, reverse=False))
            rpm = ctx.rpm
        out.append(Rapid(z=clear, purpose="clearance"))
        moves = plan.variants.get((oc.op_id, oc.placement_index))
        if moves is None:
            moves = plan.op_moves[oc.op_id]
        else:
            from convmill.geometry.text import text_for
            for f in serial_features(ctx):
                out.append(Comment(f"Serial {text_for(f.params, oc.placement_index)}"))
        for m in moves:
            out.append(m)
            if isinstance(m, Spindle):
                rpm = m.rpm
        out.append(Rapid(z=clear, purpose="clearance"))
        out.append(End(oc))


def _spinup(plan: ProgramPlan) -> None:
    """Wait for the spindle after each start or speed change (profile
    ``spindle_spinup``): without at-speed feedback LinuxCNC continues as soon
    as M3 is read, and the cutter would enter the work still accelerating."""
    full = getattr(plan.profile, "spindle_spinup", 0.0) or 0.0
    if full <= 0:
        return
    out, rpm = [], None
    for m in plan.moves:
        out.append(m)
        if isinstance(m, Spindle):
            if m.rpm and not rpm:
                out.append(Dwell(full))
            elif m.rpm and rpm and abs(m.rpm - rpm) > 1e-6:
                change = abs(m.rpm - rpm) / max(m.rpm, rpm)
                out.append(Dwell(round(max(0.5, full * change), 1)))
            rpm = m.rpm
        elif isinstance(m, Custom):
            rpm = None                      # unknown after operator code
    plan.moves[:] = out
