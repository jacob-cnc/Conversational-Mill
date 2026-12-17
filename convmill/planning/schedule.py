"""Scheduling (A6): repeat a programmed part over ordered work offsets.

Order modes:

    by_blank      every operation on blank 1, then blank 2 ...
    by_operation  operation 1 on every blank, then operation 2 ...
    by_tool       per barrier segment, all work for a tool on every blank
                  before the next tool (fewest tool changes)

Events (comments, pauses, optional stops, custom blocks) are emitted once
per placement or once per program. Barrier events split the program into
segments; tool grouping never moves work across a barrier.
"""

from __future__ import annotations

from dataclasses import dataclass

from convmill.core.model import Job


@dataclass(frozen=True)
class Occurrence:
    op_id: str
    placement_id: str
    work_offset: str
    placement_index: int          # 0-based among active placements
    placement_count: int

    @property
    def key(self) -> str:
        return f"{self.op_id}@{self.placement_id}"


def _enabled_ops(job: Job, only=None) -> list:
    ops = [o for o in job.operations if o.enabled]
    if only is not None:
        ops = [o for o in ops if o.id in only]
    return ops


def _is_barrier(op) -> bool:
    return op.is_event and bool(getattr(op.params, "barrier", False))


def _once(op) -> bool:
    return op.is_event and getattr(op.params, "frequency", "placement") == "program"


def schedule(job: Job, only=None) -> list:
    """Ordered occurrences. ``only`` restricts to a set of operation IDs."""
    places = job.active_placements()
    ops = _enabled_ops(job, only)
    n = len(places)

    def occ(op, i):
        p = places[i]
        return Occurrence(op.id, p.id, p.work_offset, i, n)

    out = []
    if not places or not ops:
        return out
    mode = job.order_mode
    if mode == "by_operation":
        for op in ops:
            for i in (range(1) if _once(op) else range(n)):
                out.append(occ(op, i))
        return out
    if mode == "by_tool":
        for segment, barrier in _segments(ops):
            for group in _tool_groups(segment):
                for i in range(n):
                    for op in group:
                        if _once(op) and i:
                            continue
                        out.append(occ(op, i))
            if barrier is not None:
                for i in (range(1) if _once(barrier) else range(n)):
                    out.append(occ(barrier, i))
        return out
    # by_blank (default)
    for i in range(n):
        for op in ops:
            if _once(op) and i:
                continue
            out.append(occ(op, i))
    return out


def _segments(ops):
    seg = []
    for op in ops:
        if _is_barrier(op):
            yield seg, op
            seg = []
        else:
            seg.append(op)
    yield seg, None


def _tool_groups(segment):
    """Group by tool in order of first use. A non-barrier event travels with
    the next machining operation (or the last group at the segment end)."""
    groups: dict = {}
    order = []
    pending = []
    for op in segment:
        if op.is_event:
            pending.append(op)
            continue
        key = op.tool
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].extend(pending + [op])
        pending = []
    if pending:
        if order:
            groups[order[-1]].extend(pending)
        else:
            return [pending]
    return [groups[k] for k in order]


def reordered(job: Job, occurrences: list) -> bool:
    """True when some blank sees its operations in a different order than
    authored (by_tool grouping across intervening tools)."""
    authored = [o.id for o in _enabled_ops(job)]
    per = {}
    for oc in occurrences:
        per.setdefault(oc.placement_id, []).append(oc.op_id)
    for seq in per.values():
        expected = [oid for oid in authored if oid in seq]
        if seq != expected:
            return True
    return False


def describe(job: Job, occurrences: list) -> list:
    """Human-readable resolved schedule lines (A6: show before posting)."""
    lines = []
    for k, oc in enumerate(occurrences, 1):
        op = job.operation(oc.op_id)
        tool = f"T{op.tool}" if op.tool is not None and not op.is_event else "--"
        lines.append(f"{k:3d}. {oc.work_offset:<6} {tool:<4} {op.name}")
    return lines
