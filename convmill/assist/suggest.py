"""Checked value suggestions for the fields behind a finding.

When a finding is caused by one parameter (a Retract too low for the
stock, a spindle speed outside the machine's range, ...), ``suggest``
proposes a value for that field. A suggestion is kept only after the job
was planned and validated again with the value written in, and

* the finding it targets is gone (no other finding of the same kind on
  the same toolpath takes its place), and
* nothing new needs attention: every error, open approval or warning
  after the change was already there before it.

So an Accept button never trades one problem for another, and a finding
whose cause is not a field (for example a rapid that is part of the
toolpath's own linking) gets no suggestion at all; ``Checked.tried``
records which fields were tried for it, so the window can say so.

Headless: the GUI runs ``suggest`` in the background after each plan
(gui/field_suggest.py) and shows each value beside its field.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from convmill.core.model import Job
from convmill.planning import cancel

MAX_CHECKS = 8                       # replans per round (each is a full plan + validate)
LIFT = 0.05                          # inch above the stock a raised height aims for
FIELD_LABELS = {
    ("clearance_z",): "Clearance Z",
    ("heights", "retract", "value"): "Retract",
    ("heights", "feed_start", "value"): "Feed start",
    ("heights", "surface_z"): "Surface Z",
    ("heights", "bottom_z"): "Bottom Z",
    ("cutting", "rpm"): "Spindle RPM",
    ("cutting", "feed_xy"): "XY feed",
    ("cutting", "feed_plunge"): "Plunge feed",
    ("params", "stepover"): "Stepover",
    ("params", "stepdown"): "Depth per pass",
}
LENGTHS = {("clearance_z",), ("heights", "retract", "value"),
           ("heights", "feed_start", "value"), ("heights", "surface_z"),
           ("heights", "bottom_z"), ("params", "stepdown")}


@dataclass
class Suggestion:
    """A value for one field that was checked to clear one finding."""
    subject: str                     # operation id, or "job" for job fields
    path: tuple                      # field path from the operation (or job)
    value: float                     # model units (inch, in/min, rpm, %)
    current: Optional[float]
    code: str                        # the finding it clears
    message: str

    @property
    def label(self) -> str:
        return FIELD_LABELS.get(self.path, self.path[-1])

    def text(self, units: str = "inch") -> str:
        """The value as the field shows it."""
        return show(self.path, self.value, units)

    def apply(self, job: Job) -> str:
        write(job, self.subject, self.path, self.value)
        op = job.operation(self.subject)
        who = f"{op.name}: " if op is not None else ""
        return f"{who}{self.label} set to {self.text(job.display_units)}"


CODES = ("rapid_in_stock", "heights", "rpm_range", "feed_limit", "stepover", "full_depth")


@dataclass
class Checked:
    """What ``suggest`` found for one finding."""
    finding: object
    suggestions: list = field(default_factory=list)
    tried: list = field(default_factory=list)       # field labels tried that did not clear it
    toolpath: bool = False          # the toolpath itself is at fault: no field to change

    def note(self) -> str:
        """Why no value is offered, or ""."""
        if self.suggestions:
            return ""
        if self.toolpath:
            return "No setting causes this: the toolpath's own move is at fault"
        if self.tried:
            return f"Checked: changing {' or '.join(self.tried)} does not clear this"
        return ""


def candidates_possible(finding) -> bool:
    return finding.code in CODES and not getattr(finding, "accepted", False)


def key(finding) -> tuple:
    return (finding.code, finding.subject, finding.message)


# -- reading and writing fields ---------------------------------------------
def _owner(job, subject):
    return job if subject == "job" else job.operation(subject)


def read(job, subject, path):
    obj = _owner(job, subject)
    for name in path:
        if obj is None:
            return None
        obj = getattr(obj, name, None)
    return obj


def write(job, subject, path, value) -> None:
    obj = _owner(job, subject)
    for name in path[:-1]:
        obj = getattr(obj, name)
    setattr(obj, path[-1], value)


def show(path, value, units) -> str:
    if path in LENGTHS:
        return f"{value * 25.4:.2f} mm" if units == "mm" else f"{value:.4f}".rstrip("0").rstrip(".") + " in"
    if path == ("cutting", "rpm"):
        return f"{value:.0f} rpm"
    if path in (("cutting", "feed_xy"), ("cutting", "feed_plunge")):
        return f"{value * 25.4:.0f} mm/min" if units == "mm" else f"{value:g} in/min"
    if path == ("params", "stepover"):
        return f"{value:g} %"
    return f"{value:g}"


def _step(units) -> float:
    """The rounding step for lengths: 0.01 in, or 0.1 mm."""
    return 0.1 / 25.4 if units == "mm" else 0.01


def up(z: float, units: str) -> float:
    s = _step(units)
    return round(math.ceil(z / s - 1e-6) * s, 6)


def down(z: float, units: str) -> float:
    s = _step(units)
    return round(math.floor(z / s + 1e-6) * s, 6)


def _zref_value(op, which: str, z: float) -> Optional[float]:
    """The ZRef value that puts ``which`` (retract / feed_start) at Z ``z``."""
    ref = getattr(op.heights, which)
    if ref.mode == "absolute":
        return z
    if op.heights.surface_z is None:
        return None
    return round(z - op.heights.surface_z, 6)


def _zref_z(op, which: str) -> Optional[float]:
    return getattr(op.heights, which).resolve(op.heights.surface_z)


# -- candidates ---------------------------------------------------------------
def candidates(finding, job, plan, profile=None, collisions=None) -> list:
    """[(subject, path, value)] worth checking for ``finding``, best first."""
    code, oid = finding.code, finding.subject
    op = job.operation(oid)
    units = job.display_units
    out = []
    clear = job.clearance_z if job.clearance_z is not None else 0.5

    def raise_retract(z):
        if op is None or op.heights is None:
            return
        z = up(z, units)
        if z > clear + 1e-9:          # retract may not pass the clearance plane
            return
        v = _zref_value(op, "retract", z)
        if v is not None:
            out.append((oid, ("heights", "retract", "value"), v))

    def raise_clearance(z):
        out.append(("job", ("clearance_z",), up(max(z, clear), units)))

    if code == "rapid_in_stock" and op is not None:
        c = _collision_for(finding, collisions)
        if c is None:
            return []
        want = c.stock_top + LIFT
        if c.param == "clearance_z":
            raise_clearance(c.value if c.value is not None else want)
        elif c.param == "retract":
            raise_retract(c.value if c.value is not None else want)
            if not out:                     # it would pass Clearance Z: raise that instead
                raise_clearance(want)
        elif c.param == "feed_start":
            v = _zref_value(op, "feed_start", up(c.value if c.value is not None else want, units))
            if v is not None:
                out.append((oid, ("heights", "feed_start", "value"), v))
        elif c.param == "surface_z":
            out.append((oid, ("heights", "surface_z"), up(c.value, units)))
        else:                               # unclear and above the surface: try heights
            raise_retract(want)
            if want > clear:
                raise_clearance(want)
    elif code == "heights" and op is not None and op.heights is not None:
        m = finding.message
        rt, fs = _zref_z(op, "retract"), _zref_z(op, "feed_start")
        if "above the job clearance" in m and rt is not None:
            v = _zref_value(op, "retract", down(clear, units))
            if v is not None:
                out.append((oid, ("heights", "retract", "value"), v))
            out.append(("job", ("clearance_z",), up(rt, units)))
        elif "retract is below the feed start" in m and fs is not None:
            v = _zref_value(op, "retract", up(fs, units))
            if v is not None:
                out.append((oid, ("heights", "retract", "value"), v))
        elif "feed start is below the surface" in m and op.heights.surface_z is not None:
            v = _zref_value(op, "feed_start", up(op.heights.surface_z + LIFT, units))
            if v is not None:
                out.append((oid, ("heights", "feed_start", "value"), v))
    elif code == "rpm_range" and op is not None and profile is not None and op.cutting.rpm:
        rpm = min(max(op.cutting.rpm, profile.spindle_min), profile.spindle_max)
        out.append((oid, ("cutting", "rpm"), float(round(rpm))))
    elif code == "feed_limit" and op is not None and profile is not None:
        cap = profile.max_feed
        name = ("cutting", "feed_plunge") if "plunge feed" in finding.message \
            else ("cutting", "feed_xy")
        out.append((oid, name, float(cap)))
    elif code == "stepover" and op is not None:
        from convmill.assist.fixes import _default
        d = _default(op.params, "stepover")
        out.append((oid, ("params", "stepover"), float(d if d is not None else 100.0)))
    elif code == "full_depth" and op is not None and plan is not None:
        ctx = plan.contexts.get(oid)
        if ctx is not None and ctx.tool_radius:
            out.append((oid, ("params", "stepdown"), down(ctx.tool_radius, units) or ctx.tool_radius))
    seen, uniq = set(), []
    for s, p, v in out:
        if (s, p) in seen or v is None:
            continue
        if read(job, s, p) is not None and abs(read(job, s, p) - v) < 1e-9:
            continue                         # already that value: it can't be the fix
        seen.add((s, p))
        uniq.append((s, p, v))
    return uniq


def _toolpath_fault(c, job) -> bool:
    """A rapid below the toolpath's surface that no height names: the
    toolpath's own linking is at fault, not a setting (adaptive thread,
    PR 18), so no field is offered."""
    if c.param:
        return False
    op = job.operation(c.op_id)
    surface = op.heights.surface_z if op is not None and op.heights is not None else None
    return surface is not None and c.z < surface - 1e-6


def _collision_for(finding, collisions):
    for c in collisions or ():
        if c.op_id == finding.subject and c.fix and finding.message.startswith(c.fix):
            return c
    return None


# -- checking -----------------------------------------------------------------
def _attention(findings) -> set:
    return {(f.severity, f.code, f.subject) for f in findings
            if f.severity in ("error", "warning") or (f.severity == "approval" and not f.accepted)}


def clears(finding, before, after) -> bool:
    """True when ``finding`` is gone in ``after`` and nothing needing
    attention is new."""
    if any(key(f) == key(finding) for f in after):
        return False
    same = lambda fs: sum(1 for f in fs if (f.code, f.subject) == (finding.code, finding.subject))
    if same(after) >= same(before):
        return False                      # another one of the same kind took its place
    return _attention(after) <= _attention(before)


def check(job: Job, profile, tools, subject, path, value):
    """Plan and validate a copy of ``job`` with the value written in."""
    from convmill.planning.pipeline import plan_job
    from convmill.validation.rules import validate
    trial = Job.from_dict(job.to_dict())
    write(trial, subject, path, value)
    plan = plan_job(trial, profile, tools)
    return validate(trial, profile, tools, plan)


def wanted(findings) -> list:
    """The findings worth a suggestion: blocking ones first, then warnings."""
    order = {"error": 0, "approval": 1, "warning": 2}
    fs = [f for f in findings if f.severity in order and not f.accepted]
    return sorted(fs, key=lambda f: order[f.severity])


def suggest(job: Job, profile, tools, plan, findings, max_checks: int = MAX_CHECKS) -> list:
    """[Checked] for the findings that have a field to change. Each check
    replans the job, so at most ``max_checks`` are run per call."""
    if profile is None:
        return []
    collisions = None
    if any(f.code == "rapid_in_stock" for f in findings) and plan is not None:
        from convmill.simulation.material import stock_collisions
        collisions = stock_collisions(plan)          # cached on the plan
    out, budget = [], max_checks
    for f in wanted(findings):
        if f.code not in CODES:
            continue
        if f.code == "rapid_in_stock":
            c = _collision_for(f, collisions)
            if c is not None and _toolpath_fault(c, job):
                out.append(Checked(f, toolpath=True))
                continue
        cands = candidates(f, job, plan, profile, collisions)
        if not cands:
            continue
        done = Checked(f)
        for subject, path, value in cands:
            if budget <= 0:
                break
            budget -= 1
            try:
                after = check(job, profile, tools, subject, path, value)
            except cancel.PlanCancelled:
                raise                         # a newer edit is planning
            except Exception:                 # noqa: BLE001  a failed trial suggests nothing
                after = None
            if after is not None and clears(f, findings, after):
                done.suggestions.append(Suggestion(subject, path, value, read(job, subject, path),
                                                   f.code, f.message))
                break                 # one checked value per finding is enough
            done.tried.append(FIELD_LABELS.get(path, path[-1]))
        out.append(done)
        if budget <= 0:
            break
    return out
