"""Run-time estimate from planned moves (an estimate, not a qualification)."""

from __future__ import annotations

import math

from convmill.planning.moves import ArcMove, DrillCycle, Dwell, Feed, Rapid, ToolChange

TOOL_CHANGE_S = 30.0


def seconds(moves, rapid_ipm: float, start=(0.0, 0.0, 0.0)) -> float:
    x, y, z = start
    t = 0.0
    for m in moves:
        if isinstance(m, (Rapid, Feed)):
            nx = x if m.x is None else m.x
            ny = y if m.y is None else m.y
            nz = z if m.z is None else m.z
            d = math.dist((x, y, z), (nx, ny, nz))
            rate = rapid_ipm if isinstance(m, Rapid) else max(m.feed, 1e-6)
            t += d / rate * 60
            x, y, z = nx, ny, nz
        elif isinstance(m, ArcMove):
            r = math.hypot(m.i, m.j)
            cx, cy = x + m.i, y + m.j
            a0 = math.atan2(y - cy, x - cx)
            a1 = math.atan2(m.y - cy, m.x - cx)
            sweep = (a0 - a1) if m.cw else (a1 - a0)
            sweep %= 2 * math.pi
            if sweep < 1e-9:
                sweep = 2 * math.pi
            nz = z if m.z is None else m.z
            t += math.hypot(r * sweep, nz - z) / max(m.feed, 1e-6) * 60
            x, y, z = m.x, m.y, nz
        elif isinstance(m, DrillCycle):
            depth = m.r - m.z
            for px, py in m.points:
                t += math.dist((x, y), (px, py)) / rapid_ipm * 60
                t += depth / max(m.feed, 1e-6) * 60 * (1.5 if m.peck else 1.0)
                t += depth / rapid_ipm * 60 + m.dwell
                x, y = px, py
        elif isinstance(m, ToolChange):
            t += TOOL_CHANGE_S
        elif isinstance(m, Dwell):
            t += m.seconds
    return t
