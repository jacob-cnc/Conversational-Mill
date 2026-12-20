"""Holding tabs for profile cut-outs.

A tab is a short bridge of material left at the bottom of a closed profile
so the part stays attached to the sheet until it is cut free by hand. Below
the tab top (Bottom Z + tab height) the cutter climbs over each tab: it
feeds straight up at the start of the tab span, crosses at the tab top and
feeds back down at the end. Above the tab top every level cuts the full
loop.

Tabs are spaced evenly by length along the tool path, starting half a
spacing from the path start so none sits on the lead in, and each moves to
the nearest straight edge within half a spacing (a tab on a corner is hard
to clean up). The span the tool
centre lifts over is the tab width plus the tool diameter, so the material
left is the tab width along the part edge (exact on straight edges, close
on arcs).
"""

from __future__ import annotations

from convmill.geometry.path import Arc, Line, Path
from convmill.planning.builder import PlanError

TAB = "tab"


def spans(path: Path, count: int, width: float, tool_d: float) -> list:
    """[(start length, end length)] of each lifted span along ``path``."""
    if count <= 0:
        return []
    total = path.length
    span = width + tool_d
    spacing = total / count
    if span >= spacing - tool_d:
        raise PlanError("tabs", f"{count} tabs of {width:.4f} in do not fit on this "
                                f"{total:.4f} in path: use fewer or narrower tabs")
    straight = []                               # (lo, hi) mids that keep a span on one line
    pos = 0.0
    for seg in path.segments:
        if isinstance(seg, Line) and seg.length >= span:
            straight.append((pos + span / 2, pos + seg.length - span / 2))
        pos += seg.length
    out = []
    for k in range(count):
        mid = spacing * (k + 0.5)
        best = None
        for lo, hi in straight:                 # prefer a straight edge nearby
            m = min(max(mid, lo), hi)
            if abs(m - mid) < spacing / 2 and (best is None or abs(m - mid) < abs(best - mid)):
                best = m
        if best is not None and (not out or best - span / 2 > out[-1][1] + tool_d):
            mid = best
        out.append((mid - span / 2, mid + span / 2))
    return out


def _cut_segment(seg, t0: float, t1: float):
    """The part of ``seg`` between lengths t0 and t1 along it."""
    L = seg.length
    if isinstance(seg, Line):
        def at(t):
            u = t / L if L else 0.0
            return (seg.x0 + (seg.x1 - seg.x0) * u, seg.y0 + (seg.y1 - seg.y0) * u)
        (x0, y0), (x1, y1) = at(t0), at(t1)
        return Line(x0, y0, x1, y1)
    sign = 1 if seg.sweep > 0 else -1
    a0 = seg.a0 + sign * t0 / seg.r
    return Arc(seg.cx, seg.cy, seg.r, a0, sign * (t1 - t0) / seg.r)


def pieces(path: Path, cuts: list) -> list:
    """Split ``path`` at the span boundaries: [(segments, on_tab)] in order."""
    marks = sorted({0.0, path.length} | {t for s in cuts for t in s})
    out = []
    for a, b in zip(marks, marks[1:]):
        if b - a < 1e-9:
            continue
        on_tab = any(s0 - 1e-9 <= a and b <= s1 + 1e-9 for s0, s1 in cuts)
        segs = []
        pos = 0.0
        for seg in path.segments:
            L = seg.length
            lo, hi = max(a, pos), min(b, pos + L)
            if hi - lo > 1e-9:
                segs.append(_cut_segment(seg, lo - pos, hi - pos))
            pos += L
        out.append((segs, on_tab))
    return out


def follow_with_tabs(b, path: Path, cuts: list, z: float, tab_top: float, *, f: float,
                     plunge: float, purpose: str, edge=None) -> None:
    """Follow ``path`` at ``z``, climbing to ``tab_top`` over each span."""
    from convmill.planning.builder import edge_feed
    if not cuts or z >= tab_top - 1e-9:
        b.follow(path, f=f, purpose=purpose, edge=edge)
        return
    for segs, on_tab in pieces(path, cuts):
        if on_tab:
            b.feed(z=tab_top, f=plunge, purpose=TAB)
        for seg in segs:
            if isinstance(seg, Line):
                b.feed(seg.x1, seg.y1, f=f, purpose=TAB if on_tab else purpose)
            else:
                b.arc(seg, f=edge_feed(seg, f, *edge) if edge else f,
                      purpose=TAB if on_tab else purpose)
        if on_tab:
            b.feed(z=z, f=plunge, purpose=TAB)


def check(count: int, width, height, depth: float) -> None:
    if count < 0 or count != int(count):
        raise PlanError("tabs", "tab count must be a whole number")
    if count and (not width or width <= 0):
        raise PlanError("incomplete", "needs a tab width")
    if count and (not height or height <= 0):
        raise PlanError("incomplete", "needs a tab height")
    if count and height >= depth - 1e-9:
        raise PlanError("tabs", f"tab height {height:.4f} in is not less than the cut "
                                f"depth {depth:.4f} in")

