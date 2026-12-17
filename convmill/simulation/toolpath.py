"""Planned moves to drawable 3D polylines (preview, no Qt).

This draws the *planned* path. It is labelled as such in the GUI: the exact
posted bytes are interpreted by the mill's LinuxCNC review, not here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from convmill.planning.moves import ArcMove, DrillCycle, Feed, Rapid
from convmill.posts.expand import expand


@dataclass
class Stroke:
    kind: str           # "rapid" or a feed purpose
    points: list        # [(x, y, z), ...]


def strokes(moves, start=(None, None, None), tol: float = 0.002) -> list:
    out: list = []
    x, y, z = start

    def add(kind, pts):
        if out and out[-1].kind == kind and out[-1].points[-1] == pts[0]:
            out[-1].points.extend(pts[1:])
        else:
            out.append(Stroke(kind, pts))

    for m in moves:
        if isinstance(m, DrillCycle):
            for e in expand(m):
                if not isinstance(e, (Rapid, Feed)):
                    continue
                pts, (x, y, z) = _linear(e, x, y, z)
                if pts:
                    add("rapid" if isinstance(e, Rapid) else "plunge", pts)
            continue
        if isinstance(m, (Rapid, Feed)):
            pts, (x, y, z) = _linear(m, x, y, z)
            if pts:
                add("rapid" if isinstance(m, Rapid) else m.purpose, pts)
        elif isinstance(m, ArcMove):
            if None in (x, y, z):
                x, y = m.x, m.y
                continue
            cx, cy = x + m.i, y + m.j
            r = math.hypot(m.i, m.j)
            a0 = math.atan2(y - cy, x - cx)
            a1 = math.atan2(m.y - cy, m.x - cx)
            sweep = (a0 - a1) if m.cw else (a1 - a0)
            sweep %= 2 * math.pi
            if sweep < 1e-9:
                sweep = 2 * math.pi
            if m.cw:
                sweep = -sweep
            z1 = z if m.z is None else m.z
            n = max(4, int(abs(sweep) * r / max(tol, 1e-4) ** 0.5 / 4) + 4)
            n = min(n, 256)
            pts = [(cx + r * math.cos(a0 + sweep * k / n), cy + r * math.sin(a0 + sweep * k / n),
                    z + (z1 - z) * k / n) for k in range(n + 1)]
            add(m.purpose, pts)
            x, y, z = m.x, m.y, z1
    return out


def _linear(m, x, y, z):
    nx = x if m.x is None else m.x
    ny = y if m.y is None else m.y
    nz = z if m.z is None else m.z
    if None in (x, y, z) or None in (nx, ny, nz):
        return [], (nx, ny, nz)
    if (nx, ny, nz) == (x, y, z):
        return [], (x, y, z)
    return [(x, y, z), (nx, ny, nz)], (nx, ny, nz)
