"""Validation shared by every client (A6). Same rules for GUI and CLI.

``validate`` takes the plan the caller already built (so previews and
findings describe the same revision) and returns findings. It never edits
the job: accepting an approval is an explicit separate edit.
"""

from __future__ import annotations

from typing import Optional

from convmill.core import digest
from convmill.core.model import Job
from convmill.geometry.features import GeometryIncomplete, shape_of
from convmill.planning import cutdata, toolcheck
from convmill.planning.pipeline import ProgramPlan, serial_assignments
from convmill.planning.schedule import reordered
from convmill.profiles.profile import MachineProfile
from convmill.tools.contract import EXPLICIT, INVALID, UNTAGGED
from convmill.tools.table import ToolSnapshot
from convmill.validation.findings import APPROVAL, ERROR, INFO, WARNING, Finding, sort


def validate(job: Job, profile: Optional[MachineProfile], tools: Optional[ToolSnapshot],
             plan: Optional[ProgramPlan]) -> list:
    out: list = []
    add = out.append
    if profile is None:
        add(Finding(ERROR, "no_profile", "Select a machine profile to generate output"))
    if not job.active_placements():
        add(Finding(ERROR, "no_placement", "Enable at least one work offset"))
    if not [o for o in job.operations if o.enabled]:
        add(Finding(INFO, "empty", "No enabled toolpaths yet"))
    if tools is None:
        add(Finding(INFO, "no_tools", "No tool table loaded: tool diameters come from "
                                      "values recorded when each toolpath was programmed"))
    elif not tools.connected:
        add(Finding(INFO, "tools_offline", f"Tool data is an offline copy ({tools.source or 'file'})"))

    if plan is not None:
        for oid, err in plan.errors.items():
            op = job.operation(oid)
            add(Finding(ERROR, err.code, f"{op.name}: {err}", oid))
        for oid, ctx in plan.contexts.items():
            for note in ctx.notes:
                add(Finding(WARNING, "note", f"{ctx.op.name}: {note}", oid))
            for note in ctx.info:
                add(Finding(INFO, "info", f"{ctx.op.name}: {note}", oid))
        if job.order_mode == "by_tool" and reordered(job, plan.occurrences):
            order = [oc.key for oc in plan.occurrences]
            add(Finding(APPROVAL, "reorder",
                        "Grouping by tool changes the authored order on each blank. "
                        "Review the sequence before accepting.", "job",
                        inputs=digest.of(order)))
        for oid, rows in serial_assignments(plan).items():
            text = ", ".join(f"{wo} {' / '.join(t)}" for wo, t in rows)
            add(Finding(INFO, "serials", f"{job.operation(oid).name} serial numbers: {text}", oid))
        _stock_rules(plan, add)
        if plan.unverified_after is not None:
            add(Finding(WARNING, "custom_block",
                        "Custom G-code is written verbatim; its effects on later "
                        "toolpaths are not verified. Spindle and work offset are "
                        "restated after it."))

    machining = [o for o in job.operations if o.enabled and not o.is_event]
    if machining and cutdata.material(job.material) is None:
        add(Finding(INFO, "no_material", "Choose the workpiece material in the job setup to "
                                         "check speeds and feeds against it"))
    for op in job.operations:
        if not op.enabled:
            continue
        _op_rules(job, op, profile, tools, plan, add)

    used = {fid for o in job.operations for fid in o.feature_ids}
    used |= {job.feature(fid).params.source for fid in list(used)
             if job.feature(fid) is not None and job.feature(fid).kind == "pattern"}
    for f in job.features:
        if f.id not in used:
            add(Finding(INFO, "unused_feature", f"{f.name} is not used by any toolpath", f.id))

    accepted = {(a.code, a.subject): a.inputs for a in job.approvals}
    for f in out:
        if f.severity == APPROVAL and accepted.get((f.code, f.subject)) == f.inputs:
            f.accepted = True
    return sort(out)


def _op_rules(job, op, profile, tools, plan, add) -> None:
    oid, name = op.id, op.name
    if op.is_event:
        if op.kind == "custom_block":
            units = op.params.units
            if not op.params.text.strip():
                add(Finding(ERROR, "empty_block", f"{name}: the custom block is empty", oid))
            elif units == "unspecified":
                add(Finding(APPROVAL, "block_units",
                            f"{name}: block units are unspecified. Confirm the block is "
                            "correct in either output unit.", oid,
                            inputs=digest.of([op.params.text])))
        return
    if op.spec is None:
        add(Finding(WARNING, "unsupported", f"{name}: not supported by this version; "
                                            "kept but not planned", oid))
        return
    rec = tools.get(op.tool) if tools and op.tool is not None else None
    if rec is not None:
        if rec.status == INVALID:
            add(Finding(WARNING, "tool_tag_invalid",
                        f"{name}: T{op.tool} tool fields are invalid ({rec.problem}); only "
                        "its table diameter is used", oid))
        elif rec.status == UNTAGGED and op.kind in ("thread_mill", "chamfer"):
            pass                                    # the plan error explains it
        seen = op.tool_seen or {}
        if seen.get("diameter") and rec.diameter and abs(seen["diameter"] - rec.diameter) > 1e-6:
            add(Finding(ERROR, "tool_changed",
                        f"{name}: T{op.tool} was {seen['diameter']:.4f} in when programmed and "
                        f"is now {rec.diameter:.4f} in. Accept the current tool or reassign.",
                        oid))
        elif seen.get("fields") is not None and rec.status == EXPLICIT and \
                seen.get("fields") != dict(rec.fields.values) and op.kind in ("thread_mill", "chamfer"):
            add(Finding(ERROR, "tool_changed",
                        f"{name}: T{op.tool} tool fields changed since programming. "
                        "Accept the current tool or reassign.", oid))
    p = op.params
    step = getattr(p, "stepover", None)
    if step is not None and step > 100:
        add(Finding(ERROR, "stepover", f"{name}: stepover above 100% leaves material", oid))
    c = op.cutting
    if profile is not None and c is not None:
        if c.rpm and not (profile.spindle_min <= c.rpm <= profile.spindle_max):
            add(Finding(ERROR, "rpm_range",
                        f"{name}: {c.rpm:.0f} rpm is outside the machine's "
                        f"{profile.spindle_min:.0f}-{profile.spindle_max:.0f} rpm", oid))
        for label, v in (("XY feed", c.feed_xy), ("plunge feed", c.feed_plunge)):
            if v and v > profile.max_feed + 1e-9:
                add(Finding(WARNING, "feed_limit",
                            f"{name}: {label} {v:g} in/min exceeds the machine maximum "
                            f"{profile.max_feed:g}; the controller will limit it", oid))
    ctx = plan.contexts.get(oid) if plan else None
    if ctx is None:
        return
    rt = ctx.tool_radius
    stepdown = getattr(p, "stepdown", "absent")
    depth = ctx.surface_z - ctx.bottom_z
    adaptive = op.kind == "pocket" and getattr(p, "strategy", "offset") == "adaptive"
    if (stepdown is None and depth > 2 * rt + 1e-9 and op.kind in ("pocket", "profile", "face")
            and not adaptive):
        add(Finding(WARNING, "full_depth",
                    f"{name}: no depth per pass, so the full {depth:.4f} in is cut in one "
                    "pass (deeper than the tool diameter)", oid))
    boss = op.kind == "pocket" and getattr(p, "mode", "pocket") == "boss"
    if (op.kind == "pocket" and not boss) or (op.kind == "profile" and p.side == "inside"):
        skip = set()
        if op.kind == "pocket" and len(ctx.features) > 1:
            from convmill.planning.strategies.area import island_ids
            skip = island_ids(ctx.features)       # island corners are reachable
        skip |= {fid for fid, r in (getattr(p, "roles", None) or {}).items() if r == "keep"}
        for f in ctx.features:
            if f.id in skip:
                continue
            try:
                s = shape_of(f)
            except GeometryIncomplete:
                continue
            if s.min_corner_radius + 1e-9 < rt:
                add(Finding(APPROVAL, "residual_corners",
                            f"{name}: {f.name} corners (R{s.min_corner_radius:.4f}) are tighter "
                            f"than the tool radius (R{rt:.4f}); material stays in the corners",
                            oid, inputs=digest.of([f.params.to_dict(), rt])))
    if profile is not None and ctx.bottom_z < profile.travel.z_min - profile.travel.z_max - 1e-9:
        add(Finding(WARNING, "z_travel", f"{name}: Bottom Z is deeper than the machine's "
                                         "total Z travel", oid))
    _cut_data_rules(job, op, ctx, profile, add)
    for severity, code, text in toolcheck.check(ctx):
        add(Finding(severity, code, f"{name}: {text}", oid))


def _cut_data_rules(job, op, ctx, profile, add) -> None:
    """Entered speeds and feeds against the workpiece material (warnings only:
    the operator's values stay authoritative)."""
    if ctx.tool is None or not ctx.rpm:
        return
    a = cutdata.assess(job.material, ctx.tool, op.kind, op.params, ctx.rpm,
                       ctx.feed_xy, ctx.feed_plunge)
    if a is None or not a.problems:
        return
    s = cutdata.suggest(job.material, ctx.tool, op.kind, op.params, profile)
    hint = f" Suggested start: {s.summary()}." if s else ""
    for code, text in a.problems:
        add(Finding(WARNING, code, f"{op.name}: T{op.tool} {text}.{hint}", op.id))


def _stock_rules(plan, add) -> None:
    """A rapid through stock or a move into a fixture blocks output (Jacob,
    2026-12-20), with the specific parameter change that clears it. Only
    when material simulation is on and available; the height map is
    illustrative, so passing this never proves clearance."""
    if plan.partial or not getattr(plan.job.stock, "enabled", False):
        return
    try:
        from convmill.simulation.material import stock_collisions
    except ImportError:
        return
    for c in stock_collisions(plan):
        blanks = ", ".join(getattr(c, "work_offsets", None) or [c.work_offset])
        code = "rapid_in_stock" if c.kind == "rapid_in_stock" else "fixture_collision"
        add(Finding(ERROR, code, f"{c.fix} ({blanks})", c.op_id or "job"))
