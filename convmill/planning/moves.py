"""The ordered move representation shared by planning, preview and posts.

Coordinates are inches in the active work offset. ``None`` leaves an axis
unchanged. Every cutting move names its purpose (A5: a Z change alone does
not mean plunge), so feeds stay explainable and the post can comment on
meaningful transitions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

# Purposes
PLUNGE, RAMP, CUT, WALL, FLOOR, LEAD, LINK = (
    "plunge", "ramp", "cut", "wall_finish", "floor_finish", "lead", "link")


@dataclass(frozen=True)
class Rapid:
    x: Optional[float] = None
    y: Optional[float] = None
    z: Optional[float] = None
    purpose: str = "position"        # position | retract | clearance | transfer


@dataclass(frozen=True)
class Feed:
    x: Optional[float]
    y: Optional[float]
    z: Optional[float]
    feed: float
    purpose: str = CUT


@dataclass(frozen=True)
class ArcMove:
    """Single-turn arc or helix from the current point. i, j: centre offset."""
    x: float
    y: float
    z: Optional[float]
    i: float
    j: float
    cw: bool
    feed: float
    purpose: str = CUT


@dataclass(frozen=True)
class DrillCycle:
    kind: str                         # standard | spot | peck | chip_break
    points: tuple                     # ((x, y), ...)
    z: float                          # bottom
    r: float                          # feed start (R plane)
    initial_z: float                  # height before the cycle (G98 return)
    return_to: str                    # initial | r_plane
    feed: float
    peck: Optional[float] = None
    dwell: float = 0.0


@dataclass(frozen=True)
class Dwell:
    seconds: float


@dataclass(frozen=True)
class Spindle:
    rpm: Optional[float]              # None = stop
    reverse: bool = False


@dataclass(frozen=True)
class ToolChange:
    number: int
    label: str = ""


@dataclass(frozen=True)
class WorkOffset:
    code: str


@dataclass(frozen=True)
class Comment:
    text: str
    section: bool = False


@dataclass(frozen=True)
class Stop:
    optional: bool
    message: str = ""


@dataclass(frozen=True)
class Custom:
    text: str


@dataclass(frozen=True)
class Begin:
    occurrence: object                # planning.schedule.Occurrence


@dataclass(frozen=True)
class End:
    occurrence: object


@dataclass
class PlannedOccurrence:
    occurrence: object
    moves: list = field(default_factory=list)
