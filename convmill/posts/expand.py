"""Expanded equivalents of the drilling cycles, for targets without them.

Follows LinuxCNC's documented cycle motion (g-code.html, G73/G81-G83):
rapid to the hole at the initial height, rapid to R, feed to depth (with
pecks), optional dwell, rapid out to the initial height (G98) or R (G99).
G83 rapids back to just above the previous peck, G73 backs off a small
distance between pecks.
"""

from __future__ import annotations

from convmill.planning.moves import Dwell, DrillCycle, Feed, PLUNGE, Rapid

PECK_CLEARANCE = 0.010     # inch, LinuxCNC's G83 re-entry clearance
CHIP_BREAK_RETRACT = 0.010  # inch, LinuxCNC's default G73 back-off


def expand(cycle: DrillCycle) -> list:
    out = []
    ret = cycle.initial_z if cycle.return_to == "initial" else cycle.r
    for k, (x, y) in enumerate(cycle.points):
        if k == 0:
            out.append(Rapid(x, y, cycle.initial_z))
        else:
            out.append(Rapid(x, y, None))
        out.append(Rapid(None, None, cycle.r))
        if cycle.peck:
            depth = cycle.r
            while depth > cycle.z + 1e-9:
                target = max(depth - cycle.peck, cycle.z)
                if depth < cycle.r:     # re-entry
                    if cycle.kind == "peck":
                        out.append(Rapid(None, None, depth + PECK_CLEARANCE))
                out.append(Feed(None, None, target, cycle.feed, PLUNGE))
                depth = target
                if depth > cycle.z + 1e-9:
                    if cycle.kind == "peck":
                        out.append(Rapid(None, None, cycle.r))
                    else:
                        out.append(Rapid(None, None, depth + CHIP_BREAK_RETRACT))
        else:
            out.append(Feed(None, None, cycle.z, cycle.feed, PLUNGE))
        if cycle.dwell:
            out.append(Dwell(cycle.dwell))
        out.append(Rapid(None, None, ret))
    return out
