"""Operator setup sheet (lathe lesson 7): one printable page that says how
to set the job up at the machine.

From the job and its plan only: units, machine, work offsets and blanks,
where X0 Y0 Z0 sit on the stock, stock size and material, clamps, the tool
list with the stick-out each tool needs, the toolpath order with depths and
times, and anything still open (errors, unaccepted approvals, warnings).
No tool offsets or wear: the mill owns those.

Headless: returns HTML text. Every value that comes from the job is escaped.
"""

from __future__ import annotations

import datetime as _dt
from html import escape
from typing import Optional

from convmill.core.record import LENGTH
from convmill.core.units import INCH, suffix, to_display
from convmill.planning.moves import ArcMove, DrillCycle, Feed
from convmill.planning import estimate
from convmill.tools.contract import LABELS

STICKOUT_MARGIN = 0.1          # above the deepest cut, for the holder nut


def _L(v, units, unit=True):
    if v is None:
        return ""
    text = f"{to_display(v, LENGTH, units):.{4 if units == INCH else 3}f}"
    return f"{text} {suffix(LENGTH, units)}" if unit else text


def lowest_z(moves) -> Optional[float]:
    """Deepest planned cutting Z (tool tip) of a toolpath's moves."""
    zs = [m.z for m in moves if isinstance(m, (Feed, ArcMove, DrillCycle))
          and getattr(m, "z", None) is not None]
    return min(zs) if zs else None


def _time(s: float) -> str:
    s = int(round(s))
    return f"{s // 60}:{s % 60:02d}" if s < 3600 else f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def datum_text(job, units: str = INCH) -> list:
    """Where the program zero sits on the stock, in words."""
    st = job.stock
    if not st.enabled or None in (st.x_min, st.x_max, st.y_min, st.y_max):
        return ["No stock is set in Setup, so the sheet cannot say where X0 Y0 sits on "
                "the part. Touch off where the drawing's origin is."]
    out = []
    for axis, lo, hi, low_word, high_word in (("X", st.x_min, st.x_max, "left", "right"),
                                              ("Y", st.y_min, st.y_max, "front", "back")):
        if abs(lo) < 1e-9:
            out.append(f"{axis}0 is the {low_word} edge of the stock")
        elif abs(hi) < 1e-9:
            out.append(f"{axis}0 is the {high_word} edge of the stock")
        elif abs(lo + hi) < 1e-9:
            out.append(f"{axis}0 is the centre of the stock")
        elif lo < 0 < hi:
            out.append(f"{axis}0 is {_L(-lo, units)} from the {low_word} edge")
        else:
            side = low_word if lo > 0 else high_word
            out.append(f"{axis}0 is {_L(min(abs(lo), abs(hi)), units)} outside the "
                       f"{side} edge")
    if st.top_z is not None and abs(st.top_z) < 1e-9:
        out.append("Z0 is the top of the stock")
    elif st.bottom_z is not None and abs(st.bottom_z) < 1e-9:
        out.append("Z0 is the bottom of the stock (the table or parallels)")
    elif st.top_z is not None:
        out.append(f"Z0 is {_L(abs(st.top_z), units)} {'below' if st.top_z > 0 else 'above'} "
                   "the top of the stock")
    return out


def tool_rows(job, plan, tools, units: str = INCH) -> list:
    """(T, description, diameter, deepest cut, stick-out, used by) per tool in order."""
    rows = {}
    for oc in plan.occurrences:
        op = job.operation(oc.op_id)
        if op.is_event or op.tool is None:
            continue
        ctx = plan.contexts.get(op.id)
        r = rows.setdefault(op.tool, {"ops": [], "depth": 0.0, "ctx": ctx})
        if op.name not in r["ops"]:
            r["ops"].append(op.name)
        if ctx is not None:
            low = lowest_z(plan.op_moves.get(op.id) or [])
            low = ctx.bottom_z if low is None else min(low, ctx.bottom_z)
            r["depth"] = max(r["depth"], ctx.surface_z - low)
    out = []
    for t, r in rows.items():
        rec = tools.get(t) if tools is not None else None
        if rec is None and r["ctx"] is not None:
            rec = r["ctx"].tool
        if rec is not None:
            kind = LABELS.get(rec.kind) if rec.kind else (rec.guess and LABELS.get(rec.guess))
            desc = " ".join(x for x in (kind or "", rec.note or rec.comment or "") if x).strip()
            dia = rec.diameter
            fl = rec.fields.get("FL") if rec.fields else None
        else:
            desc, dia, fl = "not in the tool table", None, None
        stick = r["depth"] + STICKOUT_MARGIN
        warn = (f" (flutes {_L(fl, units)}: shorter than the cut)"
                if fl and fl + 1e-9 < r["depth"] else "")
        out.append((t, desc or "-", _L(dia, units), _L(r["depth"], units),
                    f"at least {_L(stick, units)}{warn}", ", ".join(r["ops"])))
    return out


def sequence_rows(job, plan, units: str = INCH) -> list:
    seen, out = set(), []
    rapid = plan.profile.rapid_feed if plan.profile else 30.0
    for oc in plan.occurrences:
        if oc.op_id in seen:
            continue
        seen.add(oc.op_id)
        op = job.operation(oc.op_id)
        if op.is_event:
            out.append(("", op.name, "", "", ""))
            continue
        ctx = plan.contexts.get(op.id)
        moves = plan.op_moves.get(op.id) or []
        low = lowest_z(moves) if ctx is not None else None
        z = (f"{_L(ctx.surface_z, units, False)} to "
             f"{_L(ctx.bottom_z if low is None else low, units, False)}"
             if ctx is not None else "not planned")
        t = _time(estimate.seconds(moves, rapid)) if moves else ""
        out.append((f"T{op.tool}" if op.tool is not None else "", op.name, z,
                    ", ".join(dict.fromkeys(p.work_offset for p in job.active_placements())), t))
    return out


def open_items(findings) -> list:
    out = []
    for f in findings or []:
        if f.severity == "error" or (f.severity == "approval" and not f.accepted):
            out.append((f.severity, f.message))
        elif f.severity == "warning":
            out.append(("warning", f.message))
    return out


def render(job, plan, findings=None, tools=None, units: Optional[str] = None,
           program: str = "") -> str:
    units = units or job.display_units
    e = escape
    prof = plan.profile
    st = job.stock
    parts = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>Setup sheet: "
             f"{e(job.name)}</title><style>{CSS}</style></head><body>",
             f"<h1>{e(job.name)}</h1>",
             "<p class='meta'>" + " · ".join(e(x) for x in (
                 f"Units: {units}", f"Machine: {prof.name}" if prof else "",
                 f"Program: {program}" if program else "",
                 f"Printed {_dt.date.today().isoformat()}") if x) + "</p>"]
    if job.notes:
        parts.append(f"<p class='notes'>{e(job.notes)}</p>")

    parts.append("<h2>Setup</h2><table>")
    blanks = ", ".join(f"{p.work_offset} {p.label}".strip() for p in job.active_placements())
    parts.append(f"<tr><th>Work offsets</th><td>{e(blanks) or 'none enabled'}</td></tr>")
    parts.append("<tr><th>Datum</th><td>" + "<br>".join(e(x) for x in datum_text(job, units))
                 + "</td></tr>")
    if st.enabled and None not in (st.x_min, st.x_max, st.y_min, st.y_max):
        size = (f"{_L(st.x_max - st.x_min, units, False)} x {_L(st.y_max - st.y_min, units, False)}"
                + (f" x {_L(st.top_z - st.bottom_z, units)}"
                   if None not in (st.top_z, st.bottom_z) else ""))
        shape = {"block": "block", "cylinder": "round bar", "outline": "profile"}.get(st.shape, st.shape)
        parts.append(f"<tr><th>Stock</th><td>{e(size)} {e(shape)}</td></tr>")
    material = getattr(job, "material", None)
    if material and material != "unspecified":
        parts.append(f"<tr><th>Material</th><td>{e(_material_label(material))}</td></tr>")
    parts.append(f"<tr><th>Clearance Z</th><td>{e(_L(job.clearance_z, units))}</td></tr>")
    for fx in job.fixtures:
        parts.append(f"<tr><th>Clamp</th><td>{e(fx.name)}: X {e(_L(fx.x_min, units, False))} to "
                     f"{e(_L(fx.x_max, units, False))}, Y {e(_L(fx.y_min, units, False))} to "
                     f"{e(_L(fx.y_max, units, False))}, top Z {e(_L(fx.top_z, units))}</td></tr>")
    parts.append("</table>")

    parts.append("<h2>Tools</h2><table class='grid'><tr><th>Tool</th><th>Description</th>"
                 "<th>Diameter</th><th>Deepest cut</th><th>Stick-out</th><th>Used by</th></tr>")
    rows = tool_rows(job, plan, tools, units)
    for t, desc, dia, depth, stick, used in rows:
        parts.append(f"<tr><td>T{t}</td><td>{e(desc)}</td><td>{e(dia)}</td><td>{e(depth)}</td>"
                     f"<td>{e(stick)}</td><td>{e(used)}</td></tr>")
    if not rows:
        parts.append("<tr><td colspan='6'>No tools assigned yet</td></tr>")
    parts.append("</table>")

    parts.append("<h2>Order</h2><table class='grid'><tr><th>#</th><th>Tool</th>"
                 "<th>Toolpath</th><th>Z top / tip</th><th>Offsets</th><th>Time each</th></tr>")
    for i, (t, name, z, wo, tm) in enumerate(sequence_rows(job, plan, units), 1):
        parts.append(f"<tr><td>{i}</td><td>{e(t)}</td><td>{e(name)}</td><td>{e(z)}</td>"
                     f"<td>{e(wo)}</td><td>{e(tm)}</td></tr>")
    parts.append("</table>")
    if plan.seconds:
        parts.append(f"<p class='meta'>Estimated run time {e(_time(plan.seconds))} "
                     "(an estimate, not a measurement)</p>")

    items = open_items(findings)
    if items:
        parts.append("<h2>Still open</h2><ul>")
        parts += [f"<li class='{e(s)}'><b>{e(s)}</b> {e(m)}</li>" for s, m in items]
        parts.append("</ul>")
    parts.append("<p class='meta'>Tool lengths and offsets come from the mill's tool table "
                 "and are not printed here.</p></body></html>")
    return "\n".join(parts)


def _material_label(mid: str) -> str:
    try:
        from convmill.planning import cutdata
        m = cutdata.material(mid) if hasattr(cutdata, "material") else None
        return getattr(m, "label", None) or mid.replace("_", " ")
    except ImportError:
        return mid.replace("_", " ")


CSS = """
body { font: 11pt sans-serif; margin: 18mm; color: #111; }
h1 { font-size: 18pt; margin: 0 0 2mm; } h2 { font-size: 13pt; margin: 6mm 0 2mm; }
table { border-collapse: collapse; width: 100%; }
th { text-align: left; vertical-align: top; padding: 1mm 3mm 1mm 0; white-space: nowrap; }
td { padding: 1mm 3mm 1mm 0; vertical-align: top; }
table.grid th, table.grid td { border-bottom: 1px solid #bbb; }
.meta { color: #555; font-size: 9pt; } .notes { font-style: italic; }
li.error b { color: #b00; } li.approval b { color: #a60; } li.warning b { color: #a60; }
@media print { body { margin: 10mm; } }
"""
