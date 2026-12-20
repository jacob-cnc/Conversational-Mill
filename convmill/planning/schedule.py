"""Scheduling (A6): repeat a programmed part over ordered work offsets.

Order modes:

    by_blank      every operation on blank 1, then blank 2 ...
    by_operation  operation 1 on every blank, then operation 2 ...
    by_tool       per barrier segment, all work for a tool on every blank
                  before the next tool (fewest tool changes)

Events (comments, pauses, optional stops, custom blocks) are emitted once
per placement or once per program. Barrier events split the program into
segments; tool grouping never moves work across a barrier.

Tool grouping also never moves work on holes ahead of the drilling that
makes them: a toolpath (other than another drill) on the same holes as an
earlier drill or helical bore stays after it on each blank, in a later group
for its tool if need be. Drill-to-drill order changes still need the
reorder approval.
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
    off = {m for g in job.groups if not g.enabled for m in g.members}
    ops = [o for o in job.operations if o.enabled and o.id not in off]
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
    units = _units(job, ops)
    if mode == "by_operation":
        for unit in units:                     # a locked group runs blank by blank
            for i in range(n):
                for op in unit:
                    if not (_once(op) and i):
                        out.append(occ(op, i))
        return out
    if mode == "by_tool":
        for segment, barrier in _segments(units):
            for group in _tool_groups(segment, job):
                for i in range(n):
                    for unit in group:
                        for op in unit:
                            if _once(op) and i:
                                continue
                            out.append(occ(op, i))
            if barrier is not None:
                for i in (range(1) if _once(barrier) else range(n)):
                    out.append(occ(barrier, i))
        return out
    # by_blank (default); a locked group's members still run together
    flat = [op for unit in units for op in unit]
    for i in range(n):
        for op in flat:
            if _once(op) and i:
                continue
            out.append(occ(op, i))
    return out


def _units(job: Job, ops) -> list:
    """Ops as scheduling units: a locked group's enabled members form one
    unit at its first member's place (barrier events never join a unit)."""
    locked = {}
    for g in job.groups:
        if g.lock:
            for m in g.members:
                locked[m] = g.id
    units, by_group = [], {}
    for op in ops:
        gid = locked.get(op.id)
        if gid is None or _is_barrier(op):
            units.append([op])
        elif gid in by_group:
            by_group[gid].append(op)
        else:
            by_group[gid] = [op]
            units.append(by_group[gid])
    return units


def _segments(units):
    seg = []
    for unit in units:
        if len(unit) == 1 and _is_barrier(unit[0]):
            yield seg, unit[0]
            seg = []
        else:
            seg.append(unit)
    yield seg, None


def _tool_groups(segment, job=None):
    """Units grouped by tool in order of first use (a locked group counts by
    its first machining member). A non-barrier event travels with the next
    machining unit (or the last group at the segment end). A unit on holes
    made by an earlier unit joins a group after that unit's group."""
    groups: dict = {}
    order = []
    pending = []
    made = []                                  # (group index, hole set) of hole makers
    latest = {}                                # tool -> key of its newest group
    for op in segment:                         # op: a unit (list of operations)
        machining = [o for o in op if not o.is_event]
        if not machining:
            pending.append(op)
            continue
        tool = machining[0].tool
        holes = set().union(*(_holes(job, o) for o in machining)) if job else set()
        needs = any(o.kind != "drill" for o in machining)    # drills order by approval
        after = max((g for g, h in made if holes & h), default=-1) if needs else -1
        key = latest.get(tool)
        if key is None or order.index(key) < after:
            key = (tool, len(order))
            groups[key] = []
            order.append(key)
            latest[tool] = key
        groups[key].extend(pending + [op])
        pending = []
        if job and any(_makes_holes(job, o) for o in machining):
            made.append((order.index(key), holes))
    if pending:
        if order:
            groups[order[-1]].extend(pending)
        else:
            return [pending]
    return [groups[k] for k in order]


def _makes_holes(job, op) -> bool:
    if op.kind == "drill":
        return True
    return op.kind == "pocket" and any(
        (f := job.feature(fid)) is not None and f.kind in ("circle", "pattern")
        for fid in op.feature_ids)


def _holes(job, op) -> set:
    """Hole centres an operation works on (rounded), for drill-first order."""
    from convmill.geometry import pattern
    from convmill.geometry.features import GeometryIncomplete, points_of
    out = set()
    for fid in op.feature_ids:
        f = job.feature(fid)
        if f is None:
            continue
        try:
            inst = pattern.instances(job, f) if f.kind == "pattern" else [f]
            for g in inst:
                if g.kind in ("points", "bolt_circle", "grid", "circle"):
                    out |= {(round(x, 4), round(y, 4)) for x, y in points_of(g)}
        except (GeometryIncomplete, ValueError, TypeError, AttributeError):
            out.add(("feature", fid))
    return out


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
