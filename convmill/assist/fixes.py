"""Fix buttons for findings (lathe lesson 6: a finding should say what to do
and, where the answer is unambiguous, do it).

``fixes_for`` returns at most three ``Fix`` choices for a finding:

* ``edit``: a change the operator could type, done for them as one undo
  step (the caller checkpoints, calls ``fix.apply(job)``, then replans).
  The label states the exact value, so nothing is guessed silently.
* ``focus``: select the subject and put the cursor in the field to change.
* ``window``: a window action named by ``target`` (``load_tools``,
  ``hole_wizard``, ``setup``).

Headless and conservative: a fix is offered only when its result follows
from the finding and the job's own data (tool table, machine profile,
kind defaults). Approvals keep their Accept button; a fix never accepts.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Callable, Optional

from convmill.tools.contract import FLAT, EXPLICIT, UNTAGGED

MAX_FIXES = 3
CUT_DATA_CODES = ("chip_light", "chip_heavy", "sfm_high", "sfm_low", "rpm_low", "rpm_high")
DEPTH_CODES = ("z_travel", "flute_length", "drill_depth", "depth_ref", "heights")
TOOL_CODES = ("unknown_tool", "tool_diameter", "tool_fields", "tool_mismatch", "tool_too_large",
              "tool_too_small", "tool_kind", "tool_tag_invalid", "hole_size", "reach")


@dataclass
class Fix:
    label: str
    action: str                       # edit | focus | window | note (shown, not clickable)
    subject: str = ""                 # operation or feature id
    field: str = ""                   # focus: the inspector field (inspectKey)
    target: str = ""                  # window: the action name
    apply: Optional[Callable] = None  # edit: apply(job) -> status text
    suggestion: object = None         # edit: the checked suggest.Suggestion it writes

    def __repr__(self) -> str:        # readable in test failures
        return f"Fix({self.label!r}, {self.action})"


PENDING = object()                  # checked=PENDING: the background check has not finished


def fixes_for(finding, job, tools=None, profile=None, units: str = "inch",
              checked=None) -> list:
    """``checked``: the window's checked suggestions for this finding
    (assist/suggest.py ``Checked``, ``PENDING`` or None). When given, a
    finding that suggest.py covers gets only checked values as edit fixes
    (or a ``note`` saying why there is none), never an unchecked guess."""
    code, oid = finding.code, finding.subject
    op = job.operation(oid)
    out: list = []
    add = out.append
    from convmill.assist import suggest as S
    if checked is not None and code in S.CODES:
        if checked is not PENDING:
            for s in checked.suggestions:
                add(Fix(f"Set {s.label} to {s.text(units)}", "edit", s.subject,
                        apply=s.apply, suggestion=s))
            if checked.note():
                add(Fix(checked.note(), "note", oid))
        else:
            add(Fix("Checking which value clears this...", "note", oid))
        focus = {"stepover": ("stepover", "Edit stepover"),
                 "full_depth": ("stepdown", "Edit depth per pass")}.get(code)
        if focus is not None and op is not None:
            add(Fix(focus[1], "focus", oid, field=focus[0]))
        return out[:MAX_FIXES]

    if code == "no_tools":
        add(Fix("Load tool table...", "window", target="load_tools"))
    elif code in ("no_material",):
        add(Fix("Choose the material", "window", target="setup"))
    elif code == "unused_feature":
        f = job.feature(oid)
        if f is not None and f.kind in ("points", "bolt_circle", "grid"):
            add(Fix("Make holes here (hole wizard)...", "window", subject=oid,
                    target="hole_wizard"))
    if op is None or op.is_event:
        return out[:MAX_FIXES]

    if code == "rpm_range" and profile is not None and op.cutting.rpm:
        rpm = min(max(op.cutting.rpm, profile.spindle_min), profile.spindle_max)
        add(Fix(f"Set spindle to {rpm:.0f} rpm", "edit", oid,
                apply=_setter(oid, "cutting", "rpm", rpm, f"Spindle set to {rpm:.0f} rpm")))
    elif code == "feed_limit" and profile is not None:
        cap = profile.max_feed
        add(Fix(f"Limit feeds to {_feed(cap, units)}", "edit", oid,
                apply=_cap_feeds(oid, cap, f"Feeds limited to {_feed(cap, units)}")))
    elif code == "stepover":
        default = _default(op.params, "stepover")
        if default is not None:
            add(Fix(f"Set stepover to {default:g} %", "edit", oid,
                    apply=_setter(oid, "params", "stepover", default,
                                  f"Stepover set to {default:g} %")))
        add(Fix("Edit stepover", "focus", oid, field="stepover"))
    elif code == "full_depth":
        step = _stepdown(job, op, tools, profile)
        if step:
            add(Fix(f"Cut in passes of {_len(step, units)}", "edit", oid,
                    apply=_setter(oid, "params", "stepdown", step,
                                  f"Depth per pass set to {_len(step, units)}")))
        add(Fix("Edit depth per pass", "focus", oid, field="stepdown"))
    elif code == "residual_corners":
        rest = _rest_tool(job, op, finding, tools)
        if rest is not None:
            add(Fix(f"Add rest toolpath with T{rest.number} (D{_len(rest.diameter, units, False)})",
                    "edit", oid, apply=_add_rest(oid, rest, tools)))
        add(Fix("Change tool", "focus", oid, field="tool"))
    elif code in CUT_DATA_CODES or (code == "incomplete" and _wants_feeds(finding)):
        if _cut_data(job, op, tools, profile) is not None:
            add(Fix("Use suggested speed and feeds", "edit", oid,
                    apply=_suggested(oid, tools, profile)))
        if code == "incomplete" and op.tool is None:
            add(Fix("Choose a tool", "focus", oid, field="tool"))
        elif code == "incomplete":
            add(Fix("Edit feeds", "focus", oid, field="feed_xy"))
    elif code == "incomplete" and op.tool is None:
        add(Fix("Choose a tool", "focus", oid, field="tool"))
    elif code in TOOL_CODES:
        add(Fix("Change tool", "focus", oid, field="tool"))
    elif code in DEPTH_CODES:
        add(Fix("Edit Bottom Z", "focus", oid, field="bottom_z"))
    elif code == "tool_changed":
        pass                          # the panel's "Use current tool" button covers it
    return out[:MAX_FIXES]


# -- helpers ----------------------------------------------------------------
def _len(v: float, units: str, unit: bool = True) -> str:
    if units == "mm":
        return f"{v * 25.4:.3f}" + (" mm" if unit else "")
    return f"{v:.4f}" + (" in" if unit else "")


def _feed(v: float, units: str) -> str:
    return f"{v * 25.4:.0f} mm/min" if units == "mm" else f"{v:g} in/min"


def _default(record, name):
    f = next((f for f in dataclasses.fields(record) if f.name == name), None)
    return None if f is None or f.default is dataclasses.MISSING else f.default


def _setter(oid, part, name, value, text):
    def apply(job):
        op = job.operation(oid)
        setattr(getattr(op, part), name, value)
        return f"{op.name}: {text}"
    return apply


def _cap_feeds(oid, cap, text):
    def apply(job):
        op = job.operation(oid)
        c = op.cutting
        c.feed_xy = min(c.feed_xy, cap) if c.feed_xy else c.feed_xy
        c.feed_plunge = min(c.feed_plunge, cap) if c.feed_plunge else c.feed_plunge
        return f"{op.name}: {text}"
    return apply


def _cut_data(job, op, tools, profile):
    from convmill.app import edits
    get = getattr(edits, "cut_data_for", None)      # the cutting-data engine (PR 5)
    if get is None or op.tool is None:
        return None
    try:
        return get(job, op, tools, profile)
    except (ValueError, KeyError):
        return None


def _suggested(oid, tools, profile):
    def apply(job):
        from convmill.app import edits
        s = edits.apply_cut_data(job, oid, tools, profile)
        op = job.operation(oid)
        return f"{op.name}: " + (s.summary() if s is not None else "no suggestion")
    return apply


def _wants_feeds(finding) -> bool:
    m = finding.message.lower()
    return "feed" in m or "rpm" in m


def _tool_d(op, tools) -> Optional[float]:
    rec = tools.get(op.tool) if tools is not None and op.tool is not None else None
    if rec is not None and rec.diameter:
        return rec.diameter
    seen = op.tool_seen or {}
    return seen.get("diameter")


def _stepdown(job, op, tools, profile) -> Optional[float]:
    s = _cut_data(job, op, tools, profile)
    if s is not None and getattr(s, "stepdown", None):
        return s.stepdown
    d = _tool_d(op, tools)
    return round(0.5 * d, 4) if d else None       # half the diameter: safe on a light mill


def _rest_tool(job, op, finding, tools):
    """The largest flat end mill whose radius fits the tightest corner."""
    if tools is None or op.kind != "pocket":
        return None
    d = _tool_d(op, tools)
    import re
    m = re.search(r"corners \(R([0-9.]+)\)", finding.message)
    corner = float(m.group(1)) if m else None
    if not d or corner is None:
        return None
    fits = [t for t in tools.tools.values()
            if t.diameter and t.diameter < d - 1e-6 and t.diameter / 2 <= corner + 1e-6
            and (t.kind == FLAT if t.status == EXPLICIT else
                 t.status == UNTAGGED and t.guess == FLAT)]
    fits.sort(key=lambda t: -t.diameter)
    return fits[0] if fits else None


def _add_rest(oid, rest, tools):
    def apply(job):
        from convmill.app import edits
        from convmill.core.model import Cutting
        src = job.operation(oid)
        d = _tool_d(src, tools)
        op = edits.duplicate_operation(job, oid)
        op.name = f"{src.name} rest T{rest.number}"
        op.tool = rest.number
        op.tool_seen = rest.as_seen()
        op.params.rest_from = d
        op.cutting = Cutting()
        if getattr(op.params, "stepdown", None) and d:
            op.params.stepdown = round(op.params.stepdown * rest.diameter / d, 4)
        same = next((o for o in job.operations if o is not op and o.tool == rest.number
                     and o.kind == "pocket" and (o.cutting.feed_xy or o.cutting.rpm)), None)
        if same is not None:
            op.cutting = Cutting.from_dict(same.cutting.to_dict())
        g = job.group_of(oid)
        if g is not None:
            g.members.insert(g.members.index(oid) + 1, op.id)
        return f"Added {op.name}: cuts only what D{d:.4f} left in the corners"
    return apply
