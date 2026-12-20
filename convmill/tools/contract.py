"""The explicit tool field contract (review decision B1).

The mill's LinuxCNC tool table is the only editable tool source. Its comment
may begin with a fixed tag written by the mill's tool editor:

    [BULL CR=0.0300 FL=0.7500 N=4] 3/8 carbide          (inches, degrees)

This module reads that tag *strictly*. Only a tag that parses completely and
passes the field checks is ``EXPLICIT`` and may inform a toolpath beyond the
native table diameter. A malformed tag is ``INVALID`` with a reason (never
silently zeroed), and a comment without a tag is ``UNTAGGED``: a keyword guess
may label it for display but never drives motion.

Kinds and keys follow the mill parser (machine/tool_shape.py at 1633f1f) and
add two kinds for P4, proposed to the mill in agent-sync/claude-cam.md:

    THREAD  A form angle, ROWS tooth rows (1 = single form), P pitch
            (multi form), PMIN/PMAX pitch range (single form, optional),
            TL tooth length, OFS tip to lowest tooth, RCH usable reach
    CHAMFER A included angle, TD tip diameter, RCH usable reach
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Optional

EXPLICIT, INVALID, UNTAGGED = "explicit", "invalid", "untagged"

FLAT, BALL, BULL, VBIT, SPOT, DRILL, FACE, TAP, THREAD, CHAMFER = (
    "flat", "ball", "bull", "vbit", "spot", "drill", "face", "tap", "thread", "chamfer")
LABELS = {FLAT: "Flat end mill", BALL: "Ball end mill", BULL: "Bull nose end mill",
          VBIT: "V-bit", SPOT: "Spot drill", DRILL: "Drill", FACE: "Face mill",
          TAP: "Tap", THREAD: "Thread mill", CHAMFER: "Chamfer mill"}
KINDS = tuple(LABELS)

# Allowed keys per kind; FL, N and V are common to all.
# V is the tag format version: optional, and when present it must be exactly 1.
# A tag without V is read as version 1, so older tags stay readable. The mill's
# tool editor writes V=1 on new THREAD and CHAMFER tags. V is not a tool field.
TAG_VERSION = 1
_COMMON = {"FL", "N", "V"}
KEYS = {FLAT: set(), BALL: set(), BULL: {"CR"}, VBIT: {"A"}, SPOT: {"A"},
        DRILL: {"A"}, FACE: set(), TAP: set(),
        THREAD: {"A", "ROWS", "P", "PMIN", "PMAX", "TL", "OFS", "RCH"},
        CHAMFER: {"A", "TD", "RCH"}}
REQUIRED = {BULL: {"CR"}, THREAD: {"A", "ROWS", "TL"}, CHAMFER: {"A"}}

_TAG = re.compile(r"^\[([^\]]*)\]\s?")
_KV = re.compile(r"^([A-Z]+)=([0-9]+(?:\.[0-9]*)?|\.[0-9]+)$")


@dataclass(frozen=True)
class ToolFields:
    kind: str
    values: dict = field(default_factory=dict)   # key -> float, inches/degrees

    def get(self, key: str, default=None):
        return self.values.get(key, default)


@dataclass(frozen=True)
class ToolRecord:
    number: int
    diameter: Optional[float]          # native table D, inches
    length: Optional[float]            # native table Z offset, inches
    comment: str
    status: str                        # EXPLICIT | INVALID | UNTAGGED
    fields: Optional[ToolFields]       # only when EXPLICIT
    note: str = ""                     # operator text after the tag
    problem: str = ""                  # why INVALID
    guess: str = ""                    # keyword guess for display only

    @property
    def kind(self) -> Optional[str]:
        return self.fields.kind if self.fields else None

    @property
    def label(self) -> str:
        d = f"D{self.diameter:.4f}" if self.diameter else "D?"
        what = LABELS.get(self.kind, "") if self.kind else (
            f"{LABELS.get(self.guess, 'tool')}? (untagged)" if self.status == UNTAGGED
            else "invalid tag")
        return f"T{self.number} {what} {d}".replace("  ", " ")

    def as_seen(self) -> dict:
        """What an operation records when it is programmed with this tool."""
        return {"diameter": self.diameter, "status": self.status,
                "kind": self.kind, "fields": dict(self.fields.values) if self.fields else {}}


def parse_tag(comment: str) -> tuple:
    """(status, fields, note, problem)."""
    comment = comment or ""
    m = _TAG.match(comment)
    if not m:
        return UNTAGGED, None, comment, ""
    note = comment[m.end():]
    tokens = m.group(1).split()
    if not tokens:
        return INVALID, None, note, "empty tag"
    kind = tokens[0].lower()
    if kind not in KINDS:
        return INVALID, None, note, f"unknown tool type {tokens[0]!r}"
    values = {}
    for tok in tokens[1:]:
        kv = _KV.match(tok)
        if not kv:
            return INVALID, None, note, f"malformed field {tok!r}"
        key, raw = kv.groups()
        if key not in KEYS[kind] | _COMMON:
            return INVALID, None, note, f"{key} is not a {LABELS[kind]} field"
        if key in values:
            return INVALID, None, note, f"{key} given twice"
        values[key] = float(raw)
    version = values.pop("V", TAG_VERSION)
    if version != TAG_VERSION:
        return INVALID, None, note, f"unsupported tag version V={raw_version(version)}"
    problem = check_fields(kind, values)
    if problem:
        return INVALID, None, note, problem
    return EXPLICIT, ToolFields(kind, values), note, ""


def raw_version(v: float) -> str:
    return str(int(v)) if v == int(v) else str(v)


def check_fields(kind: str, v: dict, diameter: Optional[float] = None) -> str:
    missing = sorted(REQUIRED.get(kind, set()) - set(v))
    if missing:
        return f"{LABELS[kind]} needs {', '.join(missing)}"
    for key, val in v.items():
        if not math.isfinite(val) or val < 0:
            return f"{key} must be a positive number"
    if "A" in v and not 0 < v["A"] < 180:
        return "angle must be between 0 and 180 degrees"
    if "N" in v and (v["N"] != int(v["N"]) or v["N"] > 16):
        return "flute count must be a whole number 0-16"
    if kind == THREAD:
        rows = v["ROWS"]
        if rows != int(rows) or rows < 1:
            return "ROWS must be a whole number of at least 1"
        if rows > 1 and not v.get("P"):
            return "a multi-form thread mill needs its pitch P"
        if not v["TL"] > 0:
            return "tooth length TL must be positive"
        if "PMIN" in v and "PMAX" in v and v["PMIN"] > v["PMAX"]:
            return "PMIN is larger than PMAX"
    return ""


_GUESS = ((BALL, ("ball",)), (BULL, ("bull", "corner rad")), (THREAD, ("thread",)),
          (CHAMFER, ("chamfer",)), (VBIT, ("v-bit", "vbit", "v bit", "engrav")),
          (SPOT, ("spot",)), (DRILL, ("drill",)), (FACE, ("face", "fly", "shell")),
          (TAP, ("tap",)))


def guess_kind(comment: str) -> str:
    text = (comment or "").lower()
    for kind, words in _GUESS:
        if any(re.search(rf"\b{re.escape(w)}", text) for w in words):
            return kind
    return FLAT


def make_record(number: int, diameter, length, comment: str) -> ToolRecord:
    status, fields, note, problem = parse_tag(comment)
    d = float(diameter) if diameter is not None and math.isfinite(diameter) and diameter > 0 else None
    if status == EXPLICIT and fields.kind == BULL and d and fields.get("CR") > d / 2 + 1e-9:
        status, fields, problem = INVALID, None, "corner radius is more than half the diameter"
    return ToolRecord(number, d, length, comment, status, fields, note, problem,
                      guess_kind(note if status != UNTAGGED else comment))
