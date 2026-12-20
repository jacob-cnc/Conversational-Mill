"""Units. The model is always double-precision inches (A5).

Display conversion happens only at the edges: forms, readouts and the post.
Values are never rounded in the model.
"""

from __future__ import annotations

from typing import Optional

from convmill.core.record import ANGLE, COUNT, FEED, LENGTH, PERCENT, RPM, TIME

MM_PER_IN = 25.4
INCH, MM = "inch", "mm"
UNITS = (INCH, MM)

DISPLAY_DECIMALS = {INCH: 5, MM: 4}       # A5 default display precision


def to_display(value: Optional[float], kind: str, units: str) -> Optional[float]:
    """Model value (inch based) to what the operator sees."""
    if value is None:
        return None
    if units == MM and kind in (LENGTH, FEED):
        return value * MM_PER_IN
    return value


def from_display(value: Optional[float], kind: str, units: str) -> Optional[float]:
    if value is None:
        return None
    if units == MM and kind in (LENGTH, FEED):
        return value / MM_PER_IN
    return value


def suffix(kind: str, units: str) -> str:
    if kind == LENGTH:
        return "in" if units == INCH else "mm"
    if kind == FEED:
        return "in/min" if units == INCH else "mm/min"
    return {RPM: "rpm", ANGLE: "deg", TIME: "s", PERCENT: "%", COUNT: ""}.get(kind, "")


def decimals(kind: str, units: str) -> int:
    if kind == LENGTH:
        return DISPLAY_DECIMALS[units]
    if kind == FEED:
        return 2 if units == INCH else 1
    if kind in (RPM, COUNT):
        return 0
    return 3


def fmt(value: Optional[float], kind: str, units: str, with_suffix: bool = True) -> str:
    if value is None:
        return "unset"
    v = to_display(value, kind, units)
    text = f"{v:.{decimals(kind, units)}f}"
    s = suffix(kind, units)
    return f"{text} {s}" if with_suffix and s else text
