"""LinuxCNC tool table reading (read-only: the mill owns edits).

Format: ``T<n> P<pocket> D<diameter> Z<offset> ;comment``. Values are in
the machine's units (the profile says which). Records are converted to inches.
"""

from __future__ import annotations

import datetime as _dt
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


def records(snapshot: ToolSnapshot) -> list:
    return [snapshot.tools[k] for k in sorted(snapshot.tools)]


__all__ = ["ToolSnapshot", "ToolRecord", "parse_table", "read_table", "records"]
