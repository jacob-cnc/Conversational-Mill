"""LinuxCNC tool table reading (read-only: the mill owns edits).

Format: ``T<n> P<pocket> D<diameter> Z<offset> ;comment``. Values are in
the machine's units (the profile says which). Records are converted to inches.
"""

from __future__ import annotations

import datetime as _dt
import os
import re
from dataclasses import dataclass, field
from typing import Optional

from convmill.core.units import MM_PER_IN
from convmill.tools.contract import ToolRecord, make_record

_WORD = re.compile(r"([TPDZXYABCUVWIJQ])\s*([-+]?(?:\d+\.?\d*|\.\d+))", re.I)


@dataclass
class ToolSnapshot:
    """Tool data as last read. ``connected`` False means an offline copy."""
    tools: dict = field(default_factory=dict)     # number -> ToolRecord
    source: str = ""
    read_at: str = ""
    connected: bool = False
    problems: list = field(default_factory=list)  # unreadable lines
    digest: str = ""                              # of the mill's table text (live link)

    def get(self, number: Optional[int]) -> Optional[ToolRecord]:
        return self.tools.get(number) if number is not None else None


def parse_table(text: str, units: str = "inch", source: str = "") -> ToolSnapshot:
    scale = 1.0 / MM_PER_IN if units == "mm" else 1.0
    snap = ToolSnapshot(source=source,
                        read_at=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"))
    for lineno, raw in enumerate(text.splitlines(), 1):
        body, _, comment = raw.partition(";")
        if not body.strip():
            continue
        words = {k.upper(): float(v) for k, v in _WORD.findall(body)}
        if "T" not in words or words["T"] != int(words["T"]) or words["T"] < 0:
            snap.problems.append(f"line {lineno}: no tool number")
            continue
        n = int(words["T"])
        d = words.get("D")
        z = words.get("Z")
        snap.tools[n] = make_record(n, d * scale if d is not None else None,
                                    z * scale if z is not None else None, comment.strip())
    return snap


def read_table(path: str, units: str = "inch") -> ToolSnapshot:
    with open(path, encoding="utf-8", errors="replace") as fh:
        return parse_table(fh.read(), units, source=path)


STANDARD_NAME = "standard.tbl"


def standard_table_path() -> str:
    """The bundled ready-to-go tool table (inch).

    T1-T11 square carbide end mills 1/16 to 1/2 (by 1/32 up to 1/4, then by
    1/16); T20-T25 chamfer mills (90, 60 and 82 deg); T28-T29 90 deg spot
    drills; T40-T44 single-form 60 deg thread mills covering #2-56 to 1/2-13
    and M3 to M12; T100 on fractional, number and letter drills; T200 on metric
    drills. Together they cover every size in the hole wizard. Every Z offset
    is 0: touch each tool off on the mill before running it."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), STANDARD_NAME)


def read_standard() -> ToolSnapshot:
    return read_table(standard_table_path(), "inch")


def records(snapshot: ToolSnapshot) -> list:
    return [snapshot.tools[k] for k in sorted(snapshot.tools)]


__all__ = ["ToolSnapshot", "ToolRecord", "parse_table", "read_table", "records",
           "standard_table_path", "read_standard"]
