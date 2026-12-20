"""Standard hole sizes for everyday screws (inches; metric sizes converted).

One table drives the hole wizard: thread major diameter and pitch, the
tap drill for about 75 % thread, close and normal clearance holes, socket
head cap screw counterbores and flat head countersinks.

These are common shop values (Machinery's Handbook style tables for unified
screws; ISO 273 clearances, ISO 4762 / ISO 10642 heads for metric). The
print always wins: every value the wizard uses stays editable on the
geometry and toolpaths it makes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

MM = 1 / 25.4


@dataclass(frozen=True)
class ScrewSize:
    key: str                  # "1/4-20", "M6"
    system: str               # "inch" | "metric"
    major: float              # thread major diameter
    pitch: float              # thread pitch (1 / TPI)
    tap_drill: float          # about 75 % thread
    close: float              # close-fit clearance hole
    normal: float             # normal-fit clearance hole
    cbore_dia: float          # socket head cap screw counterbore
    cbore_depth: float        # head sits just below the surface
    csk_dia: float            # flat head countersink diameter at the surface
    csk_angle: float          # 82 (inch flat heads) or 90 (metric)

    @property
    def label(self) -> str:
        if self.system == "metric":
            return f"M{self.major / MM:g} x {self.pitch / MM:g}"
        return self.key


def _inch(key, major, tpi, tap, close, normal, cbd, cbz, csk):
    return ScrewSize(key, "inch", major, 1.0 / tpi, tap, close, normal, cbd, cbz, csk, 82.0)


def _metric(d, p, tap, close, normal, cbd, cbz, csk):
    return ScrewSize(f"M{d:g}", "metric", d * MM, p * MM, tap * MM, close * MM, normal * MM,
                     cbd * MM, cbz * MM, csk * MM, 90.0)


SIZES = (
    #      key       major   TPI  tap     close  normal cbore  depth  csk
    _inch("#2-56",  0.0860, 56, 0.0700, 0.0890, 0.0960, 0.188, 0.094, 0.172),
    _inch("#4-40",  0.1120, 40, 0.0890, 0.1160, 0.1200, 0.219, 0.120, 0.225),
    _inch("#6-32",  0.1380, 32, 0.1065, 0.1440, 0.1470, 0.281, 0.146, 0.279),
    _inch("#8-32",  0.1640, 32, 0.1360, 0.1695, 0.1770, 0.313, 0.172, 0.332),
    _inch("#10-24", 0.1900, 24, 0.1495, 0.1960, 0.2010, 0.375, 0.198, 0.385),
    _inch("#10-32", 0.1900, 32, 0.1590, 0.1960, 0.2010, 0.375, 0.198, 0.385),
    _inch("1/4-20", 0.2500, 20, 0.2010, 0.2570, 0.2660, 0.438, 0.260, 0.507),
    _inch("1/4-28", 0.2500, 28, 0.2130, 0.2570, 0.2660, 0.438, 0.260, 0.507),
    _inch("5/16-18", 0.3125, 18, 0.2570, 0.3230, 0.3320, 0.531, 0.322, 0.635),
    _inch("5/16-24", 0.3125, 24, 0.2720, 0.3230, 0.3320, 0.531, 0.322, 0.635),
    _inch("3/8-16", 0.3750, 16, 0.3125, 0.3860, 0.3970, 0.625, 0.385, 0.762),
    _inch("3/8-24", 0.3750, 24, 0.3320, 0.3860, 0.3970, 0.625, 0.385, 0.762),
    _inch("1/2-13", 0.5000, 13, 0.4219, 0.5160, 0.5310, 0.813, 0.510, 1.009),
    _inch("1/2-20", 0.5000, 20, 0.4531, 0.5160, 0.5310, 0.813, 0.510, 1.009),
    #        d    p     tap   close normal cbore depth  csk
    _metric(3,  0.5,  2.5,  3.2,  3.4,  6.5,  3.3,  6.72),
    _metric(4,  0.7,  3.3,  4.3,  4.5,  8.0,  4.4,  8.96),
    _metric(5,  0.8,  4.2,  5.3,  5.5,  10.0, 5.4,  11.20),
    _metric(6,  1.0,  5.0,  6.4,  6.6,  11.0, 6.5,  13.44),
    _metric(8,  1.25, 6.8,  8.4,  9.0,  15.0, 8.6,  17.92),
    _metric(10, 1.5,  8.5,  10.5, 11.0, 18.0, 10.6, 22.40),
    _metric(12, 1.75, 10.2, 13.0, 13.5, 20.0, 12.6, 26.88),
)

BY_KEY = {s.key: s for s in SIZES}


def get(key: str) -> Optional[ScrewSize]:
    return BY_KEY.get(key)


def keys(system: Optional[str] = None) -> list:
    return [s.key for s in SIZES if system is None or s.system == system]
