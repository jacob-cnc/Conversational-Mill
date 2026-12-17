"""The shared operation table (A5): one row per operation, the values an
operator compares and changes across a program, in one grid.

Headless: the GUI table only shows ``COLUMNS`` and sends typed text to
``apply``. Typing into several selected cells of one column changes them
all in one step. What can be typed:

- a number: set it (display units)
- ``120%``: percent of each cell's current value
- ``+=0.01`` / ``-=0.01``: shift each cell's current value
- nothing: clear the value (fields that may be blank only)

A cell that does not apply to an operation (an event has no tool) or has
no current value for a percent or shift is skipped and reported, never
guessed (same rule as the bulk panel).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from convmill.core.record import COUNT, FEED, LENGTH, PERCENT, RPM, TEXT
from convmill.core.units import fmt, from_display


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    kind: str
    get: Callable
    set: Callable
    applies: Callable
    nullable: bool = True
    tip: str = ""


def _rec(name, field):
    return (lambda op: getattr(getattr(op, name), field),
            lambda op, v: setattr(getattr(op, name), field, v),
            lambda op: getattr(op, name, None) is not None)


def _param(*names):
    def which(op):
        p = getattr(op, "params", None)
        return next((n for n in names if hasattr(p, n)), None)
    return (lambda op: getattr(op.params, which(op)),
            lambda op, v: setattr(op.params, which(op), v),
            lambda op: not op.is_event and which(op) is not None)


def _set_name(op, v):
    op.name = v


def _set_tool(op, v):
    op.tool = None if v is None else int(round(v))


COLUMNS = (
    Column("name", "Operation", TEXT, lambda op: op.name, _set_name, lambda op: True,
           nullable=False),
    Column("tool", "Tool", COUNT, lambda op: op.tool, _set_tool,
           lambda op: not op.is_event, tip="Tool number in the mill's table"),
    Column("surface_z", "Surface Z", LENGTH, *_rec("heights", "surface_z")),
    Column("bottom_z", "Bottom Z", LENGTH, *_rec("heights", "bottom_z")),
    Column("feed_xy", "XY feed", FEED, *_rec("cutting", "feed_xy")),
    Column("feed_plunge", "Plunge", FEED, *_rec("cutting", "feed_plunge")),
    Column("rpm", "Spindle", RPM, *_rec("cutting", "rpm")),
    Column("stepdown", "Depth/pass", LENGTH, *_param("stepdown", "peck_depth"),
           tip="Depth per pass (peck depth for drilling)"),
    Column("stepover", "Stepover %", PERCENT, *_param("stepover"), nullable=False),
    Column("allowance", "Wall allow.", LENGTH, *_param("wall_allowance", "allowance"),
           nullable=False),
)
BY_KEY = {c.key: c for c in COLUMNS}


def text_of(col: Column, op, units: str) -> str:
    if not col.applies(op):
        return ""
    v = col.get(op)
    if col.kind == TEXT:
        return v or ""
    if v is None:
        return ""
    if col.kind == COUNT:
        return str(int(v))
    return fmt(v, col.kind, units, with_suffix=False)


class EntryError(ValueError):
    pass


def parse(text: str):
    """("set", v) / ("percent", p) / ("shift", d) / ("clear", None) from what was typed."""
    t = text.strip().replace(",", ".")
    if not t:
        return "clear", None
    try:
        if t.endswith("%"):
            return "percent", float(t[:-1])
        if t.startswith(("+=", "-=")):
            d = float(t[2:])
            return "shift", d if t[0] == "+" else -d
        return "set", float(t)
    except ValueError:
        raise EntryError(f"Not a number: {text!r} (use 12.5, 120%, +=0.01 or -=0.01)")


def check(cells, text: str) -> None:
    """Raise EntryError if ``text`` cannot go into these cells."""
    if any(k == "name" for _, k in cells):
        if not text.strip():
            raise EntryError("An operation needs a name")
    else:
        parse(text)


def apply(job, cells, text: str, units: str) -> tuple:
    """Write ``text`` into every (op id, column key) cell. Returns
    (changed count, [skipped "op: reason"])."""
    changed, skipped = 0, []
    check(cells, text)
    if any(k == "name" for _, k in cells):
        for oid, key in cells:
            if key == "name":
                op = job.operation(oid)
                if op is not None and op.name != text.strip():
                    op.name = text.strip()
                    changed += 1
        return changed, skipped
    mode, value = parse(text)
    for oid, key in cells:
        op, col = job.operation(oid), BY_KEY[key]
        if op is None:
            continue
        if not col.applies(op):
            skipped.append(f"{op.name}: no {col.label.lower()}")
            continue
        cur = col.get(op)
        if mode == "clear":
            if not col.nullable:
                skipped.append(f"{op.name}: {col.label.lower()} cannot be blank")
                continue
            new = None
        elif mode == "set":
            new = from_display(value, col.kind, units)
        elif cur is None:
            skipped.append(f"{op.name}: {col.label.lower()} is blank, nothing to "
                           f"{'scale' if mode == 'percent' else 'shift'}")
            continue
        elif mode == "percent":
            new = cur * value / 100.0
        else:
            new = cur + from_display(value, col.kind, units)
        if col.kind == COUNT and new is not None and new < 0:
            skipped.append(f"{op.name}: {col.label.lower()} cannot be negative")
            continue
        if col.kind in (FEED, RPM, PERCENT) and new is not None and new < 0:
            skipped.append(f"{op.name}: {col.label.lower()} cannot be negative")
            continue
        if new != cur:
            col.set(op, new)
            changed += 1
    return changed, skipped

