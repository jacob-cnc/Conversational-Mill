"""Adaptive (engagement-limited) clearing: engine facade.

``plan(base, params)`` takes the pocket region (walls and islands, before
any tool offset) and returns ordered passes as exact line/arc paths, the
link kind for each, the boundary clean-up laps and an independent
engagement check. Engines:

* ``python``: the reference walker (numpy + pyclipper), always shipped.
* ``native``: the C++ core (phase 2), used when importable.

The planner never substitutes another strategy when no engine is
available; the operation reports it instead (C8).
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Optional

from convmill.geometry import polygon as poly

try:
    import numpy as np  # noqa: F401
except ImportError:          # pragma: no cover - depends on the install
    np = None

try:                         # the C++ core (native/), optional
    import convmill_adaptive_core as native
except ImportError:          # pragma: no cover - depends on the install
    native = None

ENGINE = None                # force "python" or "native" (tests); None: best available

CELL_PER_D = 80               # bitmap cells across the tool diameter
CELL_BUDGET = 4_000_000       # cells, reference engine
_CACHE: dict = {}
_CACHE_MAX = 16


def available() -> bool:
    return np is not None and poly.available()


def engine_name() -> str:
    if not available():
        return "none"
    if ENGINE:
        return ENGINE
    return "native" if native is not None else "python"


def unavailable_reason() -> str:
    missing = [n for n, ok in (("numpy", np is not None), ("pyclipper", poly.available()))
               if not ok]
    return "adaptive clearing needs " + " and ".join(missing) + ", which is not installed"


def load_to_angle(load: float) -> float:
    """Engagement angle (radians) of a straight cut whose radial width is
    ``load`` times the tool diameter."""
    load = min(max(load, 1e-4), 1.0)
    return math.acos(1.0 - 2.0 * load)


@dataclass(frozen=True)
class AdaptiveParams:
    tool_radius: float
    load: float = 0.10              # radial width / D for the target engagement
    limit_deg: Optional[float] = None   # blank: 1.5 x target, at most 180
    wall_allowance: float = 0.0
    climb: bool = True
    helix_radius: Optional[float] = None
    step: Optional[float] = None    # walker step, blank: 4% of D
    tolerance: float = 0.0005       # arc fit

    @property
    def target(self) -> float:
        return load_to_angle(self.load)

    @property
    def limit(self) -> float:
        if self.limit_deg:
            return math.radians(self.limit_deg)
        return min(1.5 * self.target, math.pi)


@dataclass
class AdaptivePass:
    path: object                    # geometry.path.Path (open)
    link: str                       # "down": feed at depth from the previous end; "lift"
    seed: Optional[tuple] = None    # (cx, cy, helix radius) when entered by a helix


@dataclass
class AdaptiveResult:
    passes: list = field(default_factory=list)
    laps: list = field(default_factory=list)       # AdaptivePass, closed boundary rings
    engine: str = "python"
    target_deg: float = 0.0
    limit_deg: float = 0.0
    max_deg: float = 0.0            # measured by the independent check
    p95_deg: float = 0.0
    link_deg: float = 0.0
    max_at: Optional[tuple] = None
    lap_depth: float = 0.0          # radial depth of the boundary laps (inch)
    left_area: float = 0.0          # reachable material the walker did not cut (sq in)
    cell: float = 0.0
    seconds: float = 0.0
    notes: list = field(default_factory=list)


def _key(base, p):
    rings = tuple(tuple((round(x, 7), round(y, 7)) for x, y in r) for r in base.rings())
    return rings, p, engine_name()


def plan(base, p: AdaptiveParams) -> AdaptiveResult:
    if not available():
        raise RuntimeError(unavailable_reason())
    key = _key(base, p)
    if key in _CACHE:
        return _CACHE[key]
    res = _plan(base, p)
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = res
    return res


def _plan(base, p: AdaptiveParams) -> AdaptiveResult:
    from convmill.geometry.adaptive import check, fit
    from convmill.geometry.adaptive.raster import Grid
    from convmill.geometry.adaptive.walker import RIM, WalkParams, run_walker

    t0 = time.perf_counter()
    R = p.tool_radius
    rough = poly.offset(base, -(R + p.wall_allowance))
    res = AdaptiveResult(target_deg=math.degrees(p.target), limit_deg=math.degrees(p.limit))
    if rough.empty:
        return res
    rings = list(rough.rings())
    h = 2 * R / CELL_PER_D
    grid = Grid.around(rings, R + 4 * h, h)
    while grid.nx * grid.ny > CELL_BUDGET:
        h *= 1.25
        grid = Grid.around(rings, R + 4 * h, h)
    res.cell = h
    if h > 2 * R / 40:
        res.notes.append(f"adaptive: coarse bitmap ({h:.4f} in cells) for this size")
    walls = poly.offset(base, -p.wall_allowance)
    reach = poly.boolean(walls, poly.offset(rough, R - 1.5 * h), "intersect")
    mat_rings = list(reach.rings())
    inner = poly.offset(rough, -0.75 * h)
    allowed = grid.fill(list(inner.rings()))
    # what the walker's allowed centres can reach; the thin band beyond it
    # (under one cell) is the boundary laps' job, checked as radial depth
    walk_rings = list(poly.boolean(reach, poly.offset(inner, R), "intersect").rings())
    material = grid.fill(walk_rings)
    if not allowed.any():
        res.notes.append("adaptive: the pocket is too narrow for the walker; only the "
                         "boundary lap is cut")
        allowed = grid.fill(rings)
    step = p.step or max(0.04 * 2 * R, 2 * h)
    hr = p.helix_radius if p.helix_radius is not None else 0.5 * R
    # the walker keeps one rim sample under the limit, so the independent
    # check (other cells, finer rim) still reads under it
    margin = 2 * math.pi / RIM
    wp = WalkParams(radius=R, target=min(p.target, p.limit - 2 * margin),
                    limit=p.limit - margin, step=step, helix_radius=hr,
                    side=1 if p.climb else -1)
    engine = engine_name()
    res.engine = engine
    core = native if engine == "native" else None
    out, clear_line = run_walker(grid, material, allowed, wp, _widest(rough), core)
    res.notes += out.notes
    items = []
    for ps in out.passes:
        if ps.seed:
            cx, cy = ps.seed_centre
            seed = (cx, cy, ps.seed_radius)
            items.append(("seed", seed))
            res.passes.append(AdaptivePass(None, "lift", seed))
            continue
        path = fit.fit(ps.points, p.tolerance, core)
        prev = _end(res)
        if ps.link == "down" and prev is not None:
            items.append(("link", (prev, path.segments[0].start)))
        items.append(("cut", path))
        res.passes.append(AdaptivePass(path, ps.link))
    # boundary clean-up laps: the tool-centre boundary pulled in by the fit
    # tolerance, so the fitted arcs can never stray past the wall allowance
    for ring in poly.offset(rough, -p.tolerance).rings():
        ring = ring if p.climb else list(reversed(ring))
        here = _end(res) or ring[0]
        i = poly.nearest_index(ring, *here)
        ring = poly.rotate_to(ring, i)
        lap = fit.fit(ring + [ring[0]], p.tolerance, core)
        link = "down" if clear_line(here, ring[0]) else "lift"
        if link == "down":
            items.append(("link", (here, ring[0])))
        items.append(("lap", lap))
        res.laps.append(AdaptivePass(lap, link))
    res.left_area = float(out.left_cells) * h * h
    chk = check.check(walk_rings, mat_rings, R, h, items, step / 2, core)
    res.max_deg, res.p95_deg, res.link_deg, res.max_at = (chk.max_deg, chk.p95_deg,
                                                          chk.link_deg, chk.max_at)
    res.lap_depth = chk.lap_depth
    res.seconds = time.perf_counter() - t0
    return res


def _end(res):
    for ps in reversed(res.laps or res.passes):
        if ps.path is not None:
            return ps.path.segments[-1].end
        if ps.seed is not None:
            cx, cy, rh = ps.seed
            return (cx + rh, cy)
    return None


def _widest(rough):
    """A point of the tool-centre region farthest from its boundary
    (largest inscribed circle, by bisection on the inward offset)."""
    lo, hi = 0.0, 1.0
    while not poly.offset(rough, -hi).empty:
        lo, hi = hi, hi * 2
    for _ in range(24):
        mid = 0.5 * (lo + hi)
        if poly.offset(rough, -mid).empty:
            hi = mid
        else:
            lo = mid
    core = poly.offset(rough, -lo) if lo > 0 else rough
    if core.empty:
        core = rough
    outer = max((o for o, _ in core.parts), key=lambda r: abs(poly._area(r)))
    n = len(outer)
    return (sum(x for x, _ in outer) / n, sum(y for _, y in outer) / n)
