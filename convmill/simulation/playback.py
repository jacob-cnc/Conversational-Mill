"""The whole program as a timeline of motion, for move-by-move preview (no Qt).

Built from ``plan.moves`` (the ordered program the post writes), so the
order, tool changes and drilling cycles match the posted file. Each step is
one straight piece of motion with its start and end time; arcs and helices
are split into short chords. Times use the same rules as the run-time
estimate (planning/estimate.py): feed moves at their feed, rapids at the
profile's rapid rate, a fixed allowance per tool change. It is a preview
of the planned path, not a replay of the posted bytes.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from typing import Optional

from convmill.geometry.path import arc_steps
from convmill.planning.estimate import TOOL_CHANGE_S
from convmill.planning.moves import (ArcMove, Begin, Dwell, DrillCycle, End, Feed, Rapid,
                                     Spindle, ToolChange)
from convmill.posts.expand import expand


@dataclass
class Step:
    p0: tuple                      # (x, y, z) inch, active work offset
    p1: tuple
    kind: str                      # "rapid", a feed purpose, "tool_change" or "dwell"
    feed: Optional[float]          # in/min (None for rapids and pauses)
    t0: float                      # seconds from program start
    t1: float
    occ: int                       # index into plan.occurrences (-1 outside any)
    move: int = -1                 # index into plan.moves this piece comes from


@dataclass
class Timeline:
    steps: list = field(default_factory=list)
    occurrences: list = field(default_factory=list)   # plan.occurrences
    occ_steps: dict = field(default_factory=dict)     # occ index -> (first, last + 1)
    tools: dict = field(default_factory=dict)         # occ index -> tool number or None
    rpm: dict = field(default_factory=dict)           # occ index -> rpm or None
    _t0: list = field(default_factory=list, repr=False)

    @property
    def total(self) -> float:
        return self.steps[-1].t1 if self.steps else 0.0

    def index_at(self, t: float) -> int:
        """The step running at time ``t`` (the last one at or after the end)."""
        if not self.steps:
            return -1
        if not self._t0:
            self._t0 = [s.t0 for s in self.steps]
        return max(0, min(bisect.bisect_right(self._t0, t) - 1, len(self.steps) - 1))

    def position(self, t: float) -> tuple:
        """(x, y, z) of the tool tip at time ``t``."""
        i = self.index_at(t)
        if i < 0:
            return (0.0, 0.0, 0.0)
        s = self.steps[i]
        span = s.t1 - s.t0
        k = 0.0 if span <= 0 else max(0.0, min(1.0, (t - s.t0) / span))
        return tuple(a + (b - a) * k for a, b in zip(s.p0, s.p1))

    def first_step_of_move(self, move: int) -> Optional[int]:
        """The first step made from plan.moves[move], or the next move that
        has one."""
        for i, s in enumerate(self.steps):
            if s.move >= move:
                return i
        return None

    def occurrence_start(self, occ: int) -> Optional[float]:
        rng = self.occ_steps.get(occ)
        return self.steps[rng[0]].t0 if rng else None

    def occurrence_end(self, occ: int) -> Optional[float]:
        rng = self.occ_steps.get(occ)
        return self.steps[rng[1] - 1].t1 if rng else None


def build(plan, rapid_ipm: float = 39.0, clearance: float = 0.5, tol: float = 0.002,
          total: Optional[float] = None) -> Timeline:
    """Timeline of ``plan.moves``. The tool starts above X0 Y0 at the
    clearance height; after a tool change it is at the same X/Y (the post
    lifts it to the tool change height). ``total``: stretch the clock to
    this many seconds (the plan's estimate), so both read the same."""
    tl = Timeline(occurrences=list(plan.occurrences))
    occ_index = {id(oc): i for i, oc in enumerate(plan.occurrences)}
    pos = [0.0, 0.0, clearance]
    t = 0.0
    occ = -1
    tool = rpm = None
    rapid_ipm = max(rapid_ipm or 0.0, 1e-6)

    def add(p1, kind, feed, seconds=None):
        nonlocal t
        p0 = tuple(pos)
        p1 = tuple(p1)
        if seconds is None:
            d = math.dist(p0, p1)
            if d <= 1e-12:
                return
            seconds = d / (rapid_ipm if feed is None else max(feed, 1e-6)) * 60
        tl.steps.append(Step(p0, p1, kind, feed, t, t + seconds, occ, mi))
        t += seconds
        pos[:] = p1

    def linear(m, kind, feed):
        p1 = (pos[0] if m.x is None else m.x, pos[1] if m.y is None else m.y,
              pos[2] if m.z is None else m.z)
        add(p1, kind, feed)

    mi = -1
    for mi, m in enumerate(plan.moves):
        if isinstance(m, Begin):
            occ = occ_index.get(id(m.occurrence), -1)
            if occ < 0:                       # an equal occurrence object
                occ = next((i for i, oc in enumerate(plan.occurrences)
                            if oc == m.occurrence), -1)
            tl.tools[occ], tl.rpm[occ] = tool, rpm      # until this one changes them
            first = len(tl.steps)
            tl.occ_steps[occ] = (first, first)
        elif isinstance(m, End):
            if occ in tl.occ_steps:
                tl.occ_steps[occ] = (tl.occ_steps[occ][0], len(tl.steps))
            occ = -1
        elif isinstance(m, ToolChange):
            tool = m.number
            if occ >= 0:
                tl.tools[occ] = m.number
            add(pos, "tool_change", None, TOOL_CHANGE_S)
        elif isinstance(m, Spindle):
            rpm = m.rpm
            if occ >= 0:
                tl.rpm[occ] = m.rpm
        elif isinstance(m, Dwell):
            add(pos, "dwell", None, max(m.seconds, 0.0))
        elif isinstance(m, Rapid):
            linear(m, "rapid", None)
        elif isinstance(m, Feed):
            linear(m, m.purpose, m.feed)
        elif isinstance(m, DrillCycle):
            for e in expand(m):
                if isinstance(e, Rapid):
                    linear(e, "rapid", None)
                elif isinstance(e, Feed):
                    linear(e, "plunge", e.feed)
                elif isinstance(e, Dwell):
                    add(pos, "dwell", None, max(e.seconds, 0.0))
        elif isinstance(m, ArcMove):
            x, y, z = pos
            cx, cy = x + m.i, y + m.j
            r = math.hypot(m.i, m.j)
            a0 = math.atan2(y - cy, x - cx)
            a1 = math.atan2(m.y - cy, m.x - cx)
            sweep = ((a0 - a1) if m.cw else (a1 - a0)) % (2 * math.pi)
            if sweep < 1e-9:
                sweep = 2 * math.pi
            if m.cw:
                sweep = -sweep
            z1 = z if m.z is None else m.z
            n = max(1, arc_steps(r, abs(sweep), tol))
            for k in range(1, n + 1):
                a = a0 + sweep * k / n
                p = (cx + r * math.cos(a), cy + r * math.sin(a), z + (z1 - z) * k / n)
                if k == n:
                    p = (m.x, m.y, z1)
                add(p, m.purpose, m.feed)
    if total and tl.steps and tl.total > 0:
        # Show the same clock as the run-time estimate in the summary; the
        # two differ only in small approximations (start point, pecks).
        k = total / tl.total
        for st in tl.steps:
            st.t0, st.t1 = st.t0 * k, st.t1 * k
    return tl
