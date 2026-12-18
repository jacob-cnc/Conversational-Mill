"""Import hole centres from CSV (P3: "equivalent centers from forms, DXF,
array, CSV and JSON").

``scan`` reads the text once and guesses the layout: delimiter (comma,
semicolon, tab or spaces), whether the first row is a header, which
columns hold X and Y (headers named X/Y, else the first two numeric
columns) and an optional group column (e.g. hole size or name) that splits
the points into one feature per group. Semicolon files may use a decimal
comma. ``load`` applies the operator's choices and returns points features
in inches with row numbers kept in ``feature.source``; rows that do not
read are listed, never guessed.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from typing import Optional

from convmill.core.model import Feature
from convmill.core.units import MM_PER_IN

X_NAMES = ("x", "xpos", "x_pos", "posx", "centerx", "centrex", "center_x", "centre_x", "cx")
Y_NAMES = ("y", "ypos", "y_pos", "posy", "centery", "centrey", "center_y", "centre_y", "cy")
GROUP_NAMES = ("group", "name", "size", "dia", "diameter", "tool", "type", "hole", "layer")
_NUM = re.compile(r"^[+-]?(\d+([.,]\d*)?|[.,]\d+)([eE][+-]?\d+)?$")


@dataclass
class CsvReport:
    path: str = ""
    delimiter: str = ","
    decimal_comma: bool = False
    header: bool = False
    columns: list = field(default_factory=list)     # names (or "Column n")
    rows: list = field(default_factory=list)        # (row number, [cells]) data rows
    x_col: Optional[int] = None
    y_col: Optional[int] = None
    group_col: Optional[int] = None
    notes: list = field(default_factory=list)


@dataclass
class CsvOptions:
    units: str = "inch"            # what one CSV unit means
    x_col: int = 0
    y_col: int = 1
    group_col: Optional[int] = None
    offset_x: float = 0.0          # inch, added after scaling
    offset_y: float = 0.0
    name: str = "CSV points"


@dataclass
class CsvResult:
    points: int = 0
    duplicates: int = 0
    skipped: list = field(default_factory=list)     # (row number, reason)


def scan(text: str, path: str = "") -> CsvReport:
    rep = CsvReport(path=path)
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        rep.notes.append("The file has no rows.")
        return rep
    rep.delimiter = _delimiter(lines)
    table = list(_split(text, rep.delimiter))
    rep.decimal_comma = rep.delimiter != "," and _decimal_comma(table)
    first = table[0][1]
    rep.header = not all(_number(c, rep.decimal_comma) is not None for c in first[:2]) \
        and any(c.strip() for c in first)
    width = max(len(cells) for _, cells in table)
    if rep.header:
        rep.columns = [c.strip() or f"Column {i + 1}" for i, c in enumerate(first)]
        rep.columns += [f"Column {i + 1}" for i in range(len(rep.columns), width)]
        rep.rows = table[1:]
    else:
        rep.columns = [f"Column {i + 1}" for i in range(width)]
        rep.rows = table
    keys = [re.sub(r"(inch|in|mm)$", "", re.sub(r"[\s\-_()\[\]]", "", c.lower()))
            for c in rep.columns]
    rep.x_col = next((i for i, k in enumerate(keys) if k in X_NAMES), None)
    rep.y_col = next((i for i, k in enumerate(keys) if k in Y_NAMES), None)
    numeric = [i for i in range(width) if _mostly_numeric(rep.rows, i, rep.decimal_comma)]
    if rep.x_col is None or rep.y_col is None:
        rest = [i for i in numeric if i not in (rep.x_col, rep.y_col)]
        if rep.x_col is None and rest:
            rep.x_col = rest.pop(0)
        if rep.y_col is None and rest:
            rep.y_col = rest.pop(0)
    if rep.x_col is None or rep.y_col is None:
        rep.notes.append("Could not find two numeric columns for X and Y.")
    rep.group_col = next((i for i, k in enumerate(keys) if k in GROUP_NAMES
                          and i not in (rep.x_col, rep.y_col)), None) if rep.header else None
    if rep.header and any(re.search(r"\bmm\b", c.lower()) for c in rep.columns):
        rep.notes.append("A column header mentions mm: check the CSV units.")
    return rep


def load(rep: CsvReport, opts: CsvOptions) -> tuple:
    """(features, CsvResult): one points feature per group (or one)."""
    div = MM_PER_IN if opts.units == "mm" else 1.0      # divide: 25.4 mm reads as 1.0 exactly
    res = CsvResult()
    groups: dict = {}
    seen: set = set()
    for row, cells in rep.rows:
        try:
            x = _cell(cells, opts.x_col, rep.decimal_comma, "X")
            y = _cell(cells, opts.y_col, rep.decimal_comma, "Y")
        except ValueError as e:
            res.skipped.append((row, str(e)))
            continue
        p = (x / div + opts.offset_x, y / div + opts.offset_y)
        key = (round(p[0], 6), round(p[1], 6))
        if key in seen:
            res.duplicates += 1
            continue
        seen.add(key)
        g = ""
        if opts.group_col is not None and opts.group_col < len(cells):
            g = cells[opts.group_col].strip()
        pts, rows = groups.setdefault(g, ([], []))
        pts.append(list(p))
        rows.append(row)
        res.points += 1
    feats = []
    for g, (pts, rows) in groups.items():
        name = f"{opts.name} {g}".strip() if g else opts.name
        f = Feature.new("points", name, points=pts)
        f.source = {"from": "csv", "path": rep.path, "rows": rows, "units": opts.units,
                    **({"group": g} if g else {})}
        feats.append(f)
    return feats, res


def read(path: str) -> CsvReport:
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        return scan(fh.read(), path)


# -- helpers -----------------------------------------------------------------
def _delimiter(lines) -> str:
    sample = lines[:20]
    for d in ("\t", ";", ","):
        counts = {ln.count(d) for ln in sample}
        if len(counts) == 1 and counts != {0}:
            return d
    for d in ("\t", ";", ","):
        if all(d in ln for ln in sample):
            return d
    return " "


def _split(text: str, delim: str):
    n = 0
    if delim == " ":
        for raw in text.splitlines():
            n += 1
            if raw.strip() and not raw.lstrip().startswith("#"):
                yield n, raw.split()
        return
    for cells in csv.reader(io.StringIO(text), delimiter=delim):
        n += 1
        if any(c.strip() for c in cells) and not cells[0].lstrip().startswith("#"):
            yield n, cells


def _decimal_comma(table) -> bool:
    cells = [c.strip() for _, row in table[1:21] for c in row]
    with_comma = [c for c in cells if _NUM.match(c) and "," in c]
    with_dot = [c for c in cells if _NUM.match(c) and "." in c]
    return bool(with_comma) and not with_dot


def _number(cell: str, decimal_comma: bool) -> Optional[float]:
    c = cell.strip()
    if not _NUM.match(c):
        return None
    if "," in c:
        if not decimal_comma:
            return None
        c = c.replace(",", ".")
    try:
        return float(c)
    except ValueError:
        return None


def _mostly_numeric(rows, i, decimal_comma) -> bool:
    vals = [_number(cells[i], decimal_comma) for _, cells in rows[:50] if i < len(cells)]
    return bool(vals) and sum(v is not None for v in vals) >= 0.8 * len(vals)


def _cell(cells, i, decimal_comma, axis) -> float:
    if i is None or i >= len(cells) or not cells[i].strip():
        raise ValueError(f"no {axis} value")
    v = _number(cells[i], decimal_comma)
    if v is None:
        raise ValueError(f"{axis} {cells[i].strip()!r} is not a number")
    return v
