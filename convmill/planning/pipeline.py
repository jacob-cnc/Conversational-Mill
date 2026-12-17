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
from convmill.planning import estimate
from convmill.planning.builder import PlanError
from convmill.planning.context import OpContext, resolve
from convmill.planning.moves import (Begin, Comment, Custom, End, Rapid, RepeatEnd,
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
                   tools: Optional[ToolSnapshot]) -> tuple:
    """(context or None, moves, PlanError or None) for one operation."""
    try:
        ctx = resolve(job, op, profile, tools)
        if op.is_event:
            return ctx, [], None
        strategy = STRATEGIES.get(op.kind)
        if strategy is None:
            raise PlanError("unsupported", f"no strategy for {op.kind}")
        if ctx.repeat:
            return ctx, _repeat(job, ctx, strategy), None
        return ctx, strategy(ctx), None
    except PlanError as e:
        return None, [], e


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
        op = job.operation(oid)
        ctx, moves, err = plan_operation(job, op, profile, tools)
        if err is not None:
            plan.errors[oid] = err
        else:
            plan.contexts[oid] = ctx
            plan.op_moves[oid] = moves
    _assemble(plan)
    plan.seconds = estimate.seconds(plan.moves, profile.rapid_feed)
    return plan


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
        for m in plan.op_moves[oc.op_id]:
            out.append(m)
            if isinstance(m, Spindle):
                rpm = m.rpm
        out.append(Rapid(z=clear, purpose="clearance"))
        out.append(End(oc))
