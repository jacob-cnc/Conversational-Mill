"""Independent engagement check of a finished adaptive path.

Re-cuts the material on a second bitmap (different cell size and origin from
the walker's) along the final, arc-fitted moves, and measures the rim
engagement at every sample. It shares only the rasteriser with the walker,
so a walker bug, or a fit that strays, shows up here rather than on the
machine.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from convmill.geometry.adaptive.raster import Grid
from convmill.geometry.path import Line

RIM = 120


@dataclass
class CheckResult:
    max_deg: float = 0.0
    p95_deg: float = 0.0
    link_deg: float = 0.0          # worst engagement on a stay-down link
    samples: int = 0
    over: list = None              # engagement of every sample (degrees), for diagnostics
    max_at: tuple = None           # (x, y) of the worst sample
    lap_depth: float = 0.0         # deepest radial cut of the boundary laps (inch)
    links: list = None             # worst engagement of each stay-down link, in order


def sample_path(path, ds):
    pts = []
    for seg in path.segments:
        if isinstance(seg, Line):
            n = max(1, int(math.ceil(seg.length / ds)))
            t = np.arange(1, n + 1) / n
            pts.append(np.column_stack([seg.x0 + (seg.x1 - seg.x0) * t,
                                        seg.y0 + (seg.y1 - seg.y0) * t]))
        else:
            n = max(1, int(math.ceil(abs(seg.sweep) * seg.r / ds)))
            a = seg.a0 + seg.sweep * np.arange(1, n + 1) / n
            pts.append(np.column_stack([seg.cx + seg.r * np.cos(a), seg.cy + seg.r * np.sin(a)]))
    return np.vstack(pts) if pts else np.empty((0, 2))


def check(walk_rings, material_rings, radius, cell, items, ds, core=None,
          box_rings=None) -> CheckResult:
    """``items``: ordered ("seed", (cx, cy, rh)) | ("cut", Path) | ("lap", Path)
    | ("link", (a, b)). Cuts are measured as engagement angle; laps (the
    finishing-like boundary clean-up) as radial depth of cut.

    Engagement is read from the material the walker's centres can reach
    (``walk_rings``); the band beyond it, thinner than a cell, is measured
    only as lap depth on the full material (``material_rings``)."""
    h = cell * 0.8
    # box_rings: what the grid must cover (the tool-centre region) when the
    # material is only part of it (stock, rest)
    g = Grid.around(box_rings or material_rings, radius + 2 * h, h)
    g.x0 += 0.37 * h
    g.y0 += 0.21 * h
    mat = g.fill(walk_rings)
    full = g.fill(material_rings)
    a = np.linspace(0, 2 * math.pi, RIM, endpoint=False)
    ca, sa = np.cos(a), np.sin(a)
    rim = max(radius - 0.75 * h, 0.5 * radius)
    res = CheckResult(links=[])
    if core is not None:
        return _native(core, g, mat, full, radius, rim, items, ds, res)
    found = []
    worst = -1.0

    def measure(xy):
        x = xy[:, 0:1] + rim * ca[None, :]
        y = xy[:, 1:2] + rim * sa[None, :]
        return g.lookup(mat, x, y).sum(axis=1) * (360.0 / RIM)

    for kind, what in items:
        if kind == "seed":
            cx, cy, rh = what
            g.stamp_disc(mat, cx, cy, radius + rh)
            g.stamp_disc(full, cx, cy, radius + rh)
            continue
        if kind == "link":
            (x0, y0), (x1, y1) = what
            n = max(2, int(math.dist(what[0], what[1]) / ds) + 1)
            t = np.linspace(0, 1, n)
            xy = np.column_stack([x0 + (x1 - x0) * t, y0 + (y1 - y0) * t])
            one = float(measure(xy).max())
            res.links.append(one)
            res.link_deg = max(res.link_deg, one)
            continue
        xy = sample_path(what, ds)
        if kind == "lap":
            radii = np.arange(rim, 0.5 * radius, -0.5 * h)
            for k in range(len(xy)):
                for r in radii:
                    x = xy[k, 0] + r * ca
                    y = xy[k, 1] + r * sa
                    if not g.lookup(full, x, y).any():
                        break
                    res.lap_depth = max(res.lap_depth, radius - r + 0.5 * h)
                g.stamp_disc(mat, xy[k, 0], xy[k, 1], radius)
                g.stamp_disc(full, xy[k, 0], xy[k, 1], radius)
            continue
        for k in range(len(xy)):
            e = measure(xy[k:k + 1])[0]
            if e > worst:
                worst, res.max_at = e, (float(xy[k, 0]), float(xy[k, 1]))
            found.append(e)
            g.stamp_disc(mat, xy[k, 0], xy[k, 1], radius)
            g.stamp_disc(full, xy[k, 0], xy[k, 1], radius)
    if found:
        arr = np.asarray(found)
        res.max_deg = float(arr.max())
        res.p95_deg = float(np.percentile(arr, 95))
        res.samples = len(arr)
        res.over = arr
    return res


def _native(core, g, mat, full, radius, rim, items, ds, res):
    kinds, data = [], []
    for kind, what in items:
        if kind == "seed":
            kinds.append(0)
            data.append(np.asarray(what, dtype=float))
        elif kind == "link":
            (x0, y0), (x1, y1) = what
            n = max(2, int(math.dist(what[0], what[1]) / ds) + 1)
            t = np.linspace(0, 1, n)
            kinds.append(1)
            data.append(np.column_stack([x0 + (x1 - x0) * t, y0 + (y1 - y0) * t]))
        else:
            kinds.append(3 if kind == "lap" else 2)
            data.append(np.ascontiguousarray(sample_path(what, ds)))
    out = core.check_samples(np.ascontiguousarray(mat, dtype=np.uint8),
                             np.ascontiguousarray(full, dtype=np.uint8),
                             g.x0, g.y0, g.h, radius, rim, kinds, data)
    arr = np.asarray(out["eng"])
    res.link_deg, res.lap_depth = float(out["link_deg"]), float(out["lap_depth"])
    res.links = [float(v) for v in out.get("links", [])]
    res.max_at = out["max_at"]
    if len(arr):
        res.max_deg, res.p95_deg = float(arr.max()), float(np.percentile(arr, 95))
        res.samples, res.over = len(arr), arr
    return res
