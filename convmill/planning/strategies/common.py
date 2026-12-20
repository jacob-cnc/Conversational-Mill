"""Helpers shared by the contour strategies."""

from __future__ import annotations

import math

from convmill.geometry.path import Arc, Line, Path
from convmill.planning.builder import Builder


def oriented(path: Path, ccw: bool) -> Path:
    """``path`` is CCW as built; reverse it for clockwise travel."""
    return path if ccw else path.reversed()


def outward_normal(path: Path) -> tuple:
    """Unit outward normal at the start of a CCW closed path."""
    seg = path.segments[0]
    if isinstance(seg, Line):
        L = seg.length or 1.0
        tx, ty = (seg.x1 - seg.x0) / L, (seg.y1 - seg.y0) / L
    else:
        s = 1 if seg.ccw else -1
        tx, ty = -math.sin(seg.a0) * s, math.cos(seg.a0) * s
    return (ty, -tx)


def approach(b: Builder, ctx, x: float, y: float) -> None:
    """Over (x, y) at a safe height, down to retract, then to the feed start."""
    if b.z is not None and b.z < ctx.retract_z - 1e-9:
        b.rapid_z(ctx.retract_z, purpose="retract")
    b.rapid_xy(x, y)
    b.rapid_z(ctx.retract_z, purpose="position")
    b.rapid_z(ctx.feed_start_z, purpose="position")


def leave(b: Builder, ctx) -> None:
    b.rapid_z(ctx.retract_z, purpose="retract")


def climb_ccw(direction: str, inside: bool) -> bool:
    """With a clockwise (M3) spindle, climb milling an inside wall runs CCW
    and an outside wall runs CW."""
    climb = direction == "climb"
    return climb if inside else not climb


def closed_loop(b: Builder, path: Path, *, f: float, purpose: str) -> None:
    b.follow(path, f=f, purpose=purpose)


__all__ = ["oriented", "outward_normal", "approach", "leave", "climb_ccw", "Arc"]
