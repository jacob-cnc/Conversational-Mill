"""Append another job's geometry and operations (P3 "append matching
operations without duplicating geometry").

A feature equal to one already in the job (same kind and values) is reused,
not copied; operations follow their geometry through that mapping. An
operation equal to one already in the job (kind, tool, feeds, heights,
settings and the same geometry) is skipped. Everything appended gets new
ids and unique names, and patterns keep pointing at their (mapped) source.
Run it after a workspace checkpoint so Undo removes it in one step.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from convmill.core import digest
from convmill.core.ids import new_id
from convmill.core.model import Feature, Job, Operation


@dataclass
class AppendReport:
    features_added: list = field(default_factory=list)     # new feature ids
    features_reused: int = 0
    operations_added: list = field(default_factory=list)   # new operation ids
    operations_skipped: list = field(default_factory=list)  # names (already present)
    notes: list = field(default_factory=list)


def _fkey(f: Feature, mapping=None) -> str:
    params = f.params.to_dict() if f.params is not None else {}
    if f.kind == "pattern" and mapping:
        params = {**params, "source": mapping.get(params.get("source"), params.get("source"))}
    return digest.of([f.kind, params])


def _okey(o: Operation) -> str:
    d = o.to_dict()
    for k in ("id", "name", "enabled", "tool_seen"):
        d.pop(k, None)
    return digest.of(d)


def append_job(job: Job, other: Job) -> AppendReport:
    rep = AppendReport()
    if other.display_units != job.display_units:
        rep.notes.append(f"The other job shows {other.display_units}; values are stored in "
                         "inches, so nothing changes size.")
    if other.profile_id and job.profile_id and other.profile_id != job.profile_id:
        rep.notes.append("The other job was programmed for a different machine profile; "
                         "check feeds and speeds.")
    mapping: dict = {}
    # sources first, so patterns can map onto them
    ordered = [f for f in other.features if f.kind != "pattern"] + \
              [f for f in other.features if f.kind == "pattern"]
    existing = {}
    for f in job.features:
        existing.setdefault(_fkey(f), f.id)
    names = {f.name for f in job.features}
    for f in ordered:
        key = _fkey(f, mapping)
        if key in existing:
            mapping[f.id] = existing[key]
            rep.features_reused += 1
            continue
        g = Feature.from_dict(f.to_dict())
        g.id = new_id("f")
        if g.kind == "pattern":
            g.params.source = mapping.get(g.params.source, g.params.source)
        g.name = _unique(g.name, names)
        g.source = {**(g.source or {}), "appended_from": other.name}
        job.features.append(g)
        mapping[f.id] = g.id
        existing[_fkey(g)] = g.id
        rep.features_added.append(g.id)
    present = {_okey(o) for o in job.operations}
    op_names = {o.name for o in job.operations}
    for o in other.operations:
        c = Operation.from_dict(o.to_dict())
        c.feature_ids = [mapping.get(fid, fid) for fid in c.feature_ids]
        if _okey(c) in present:
            rep.operations_skipped.append(o.name)
            continue
        c.id = new_id("op")
        c.name = _unique(c.name, op_names)
        job.operations.append(c)
        present.add(_okey(c))
        rep.operations_added.append(c.id)
    return rep


def _unique(name: str, taken: set) -> str:
    out, n = name, 2
    while out in taken:
        out, n = f"{name} ({n})", n + 1
    taken.add(out)
    return out
