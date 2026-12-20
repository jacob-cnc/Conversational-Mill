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

CORE_NEEDED = (0, 2)         # walk() with pass starts (open sides, rest)


def _core_version(mod) -> tuple:
    try:
        return tuple(int(v) for v in str(getattr(mod, "VERSION", "0")).split(".")[:2])
    except ValueError:
        return (0, 0)


if native is not None and _core_version(native) < CORE_NEEDED:   # pragma: no cover
    native = None            # an older build: the Python engine is used instead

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
    material_area: float = 0.0      # material the walker had to cut (sq in)
    air_starts: int = 0             # pass starts offered outside the material
    left_area: float = 0.0          # reachable material the walker did not cut (sq in)
    cell: float = 0.0
    seconds: float = 0.0
    notes: list = field(default_factory=list)


def _rings_key(reg):
    if reg is None:
        return None
    return tuple(tuple((round(x, 7), round(y, 7)) for x, y in r) for r in reg.rings())


def _key(base, p, stock, cleared):
    return _rings_key(base), p, _rings_key(stock), _rings_key(cleared), engine_name()


def plan(base, p: AdaptiveParams, stock=None, cleared=None) -> AdaptiveResult:
    """``stock``: the blank's outline (Region) when known; nothing outside it
    is cut, and where the pocket runs past it the tool enters from the air.
    ``cleared``: floor a previous tool already cut to this depth (rest
    machining); only what is left is cut, entered from the cleared floor."""
    if not available():
        raise RuntimeError(unavailable_reason())
    key = _key(base, p, stock, cleared)
    if key in _CACHE:
        return _CACHE[key]
    res = _plan(base, p, stock, cleared)
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = res
    return res


def _limit_material(reg, stock, cleared):
    if stock is not None:
        reg = poly.boolean(reg, stock, "intersect")
    if cleared is not None and not reg.empty:
        reg = poly.boolean(reg, cleared, "minus")
    return reg


def _plan(base, p: AdaptiveParams, stock=None, cleared=None) -> AdaptiveResult:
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
    inner = poly.offset(rough, -0.75 * h)
    # what the walker's allowed centres can reach; the thin band beyond it
    # (under one cell) is the boundary laps' job, checked as radial depth
    walk = poly.boolean(reach, poly.offset(inner, R), "intersect")
    limited = stock is not None or cleared is not None
    if limited:
        reach = _limit_material(reach, stock, cleared)
        walk = _limit_material(walk, stock, cleared)
        solid = _limit_material(walls, stock, cleared)     # every wall the laps may touch
    mat_rings = list(reach.rings())
    walk_rings = list(walk.rings())
    allowed = grid.fill(list(inner.rings()))
    material = grid.fill(walk_rings)
    res.material_area = float(material.sum()) * h * h
    if limited and not material.any():
        res.notes.append("adaptive: nothing left to cut inside the stock")
        res.seconds = time.perf_counter() - t0
        return res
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
                    side=1 if p.climb else -1, keep_side=limited)
    engine = engine_name()
    res.engine = engine
    core = native if engine == "native" else None
    starts = None
    if limited:
        solid_mask = grid.fill(list(solid.rings())) if not solid.empty else grid.zeros()
        starts = _air_starts(grid, allowed, solid_mask, material, wp)
        res.air_starts = len(starts)
    out, clear_line = run_walker(grid, material, allowed, wp, _widest(rough), core, starts)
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
    # tolerance, so the fitted arcs can never stray past the wall allowance.
    # With stock or a cleared floor, only the stretches that run along a
    # wall still standing are lapped.
    for ring in poly.offset(rough, -p.tolerance).rings():
        ring = ring if p.climb else list(reversed(ring))
        runs = [ring + [ring[0]]]
        if limited:
            runs = _lap_runs(grid, solid_mask, ring, R, step)
        for run in runs:
            here = _end(res) or run[0]
            if math.dist(run[0], run[-1]) < 1e-9:           # whole ring: start nearest
                i = poly.nearest_index(run[:-1], *here)
                run = poly.rotate_to(run[:-1], i)
                run = run + [run[0]]
            lap = fit.fit(run, p.tolerance, core)
            link = "down" if clear_line(here, run[0]) else "lift"
            if link == "down":
                items.append(("link", (here, run[0])))
            items.append(("lap", lap))
            res.laps.append(AdaptivePass(lap, link))
    res.left_area = float(out.left_cells) * h * h
    chk = check.check(walk_rings, mat_rings, R, h, items, step / 2, core,
                      box_rings=rings if limited else None)
    res.max_deg, res.p95_deg, res.link_deg, res.max_at = (chk.max_deg, chk.p95_deg,
                                                          chk.link_deg, chk.max_at)
    res.lap_depth = chk.lap_depth
    res.seconds = time.perf_counter() - t0
    return res


def _disc_hits(grid, mask, xs, ys, radius, n=48):
    """True for centres whose disc of ``radius`` meets ``mask`` (sampled on
    three rims and the centre)."""
    a = np.linspace(0, 2 * math.pi, n, endpoint=False)
    ca, sa = np.cos(a), np.sin(a)
    hit = grid.lookup(mask, xs, ys)
    for f in (0.35, 0.7, 1.0):
        r = f * radius
        hit |= grid.lookup(mask, xs[:, None] + r * ca[None, :],
                           ys[:, None] + r * sa[None, :]).any(axis=1)
    return hit


def _air_starts(grid, allowed, solid, material, wp):
    """Allowed centres whose disc is clear of every solid wall and stock
    (so the tool can go straight down there) with material just beyond the
    rim: where a pass can start from the air or from a cleared floor."""
    from convmill.geometry.adaptive.walker import RIM, START_MIN
    stride = max(1, int(wp.step / grid.h))
    rr, cc = np.nonzero(allowed)
    sel = (rr % stride == 0) & (cc % stride == 0)
    xs = grid.x0 + (cc[sel] + 0.5) * grid.h
    ys = grid.y0 + (rr[sel] + 0.5) * grid.h
    if not len(xs):
        return np.empty((0, 2))
    clear = ~_disc_hits(grid, solid, xs, ys, wp.radius + grid.h)
    xs, ys = xs[clear], ys[clear]
    if not len(xs):
        return np.empty((0, 2))
    # the walker's own rule for a live pass start (walker._next_start)
    a = np.linspace(0, 2 * math.pi, RIM, endpoint=False)
    ca, sa = np.cos(a), np.sin(a)
    far = wp.radius + 1.5 * wp.step
    hit = grid.lookup(material, xs[:, None] + far * ca[None, :], ys[:, None] + far * sa[None, :])
    live = hit.sum(axis=1) * (2 * math.pi / RIM) >= START_MIN * wp.target
    xs, ys, hit = xs[live], ys[live], hit[live]
    if not len(xs):
        return np.empty((0, 2))
    # move each start up to the material, keeping its disc just clear, so the
    # first step bites (a stride-grid point can stand a step or more off)
    dx, dy = (hit * ca[None, :]).sum(axis=1), (hit * sa[None, :]).sum(axis=1)
    n = np.hypot(dx, dy)
    n[n < 1e-12] = 1.0
    dx, dy = dx / n, dy / n
    best = np.zeros(len(xs))
    alive = np.ones(len(xs), dtype=bool)
    for t in np.linspace(0.0, (stride + 2) * grid.h, 9)[1:]:
        qx, qy = xs + t * dx, ys + t * dy
        alive &= grid.lookup(allowed, qx, qy) & ~_disc_hits(grid, solid, qx, qy,
                                                            wp.radius + 0.5 * grid.h)
        best = np.where(alive, t, best)
    return np.column_stack([xs + best * dx, ys + best * dy])


def _lap_runs(grid, solid, ring, R, step):
    """Stretches of a closed tool-centre ring whose disc touches a wall still
    standing, each grown by a tool radius at both ends so the lap eases on
    and off. The whole ring (closed) when it touches everywhere."""
    pts = []
    n = len(ring)
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        k = max(1, int(math.ceil(math.dist(a, b) / step)))
        for j in range(k):
            t = j / k
            pts.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    arr = np.asarray(pts)
    hit = _disc_hits(grid, solid, arr[:, 0], arr[:, 1], R + 0.5 * grid.h)
    if hit.all():
        return [list(map(tuple, arr)) + [tuple(arr[0])]]
    if not hit.any():
        return []
    grow = max(1, int(math.ceil(R / step)))
    m = len(arr)
    keep = np.zeros(m, dtype=bool)
    for i in np.nonzero(hit)[0]:
        keep[np.arange(i - grow, i + grow + 1) % m] = True
    if keep.all():
        return [list(map(tuple, arr)) + [tuple(arr[0])]]
    first = int(np.argmin(keep))                 # a gap: runs never wrap past it
    order = np.roll(np.arange(m), -first)
    runs, cur = [], []
    for i in order:
        if keep[i]:
            cur.append(tuple(arr[i]))
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return [r for r in runs if len(r) >= 2]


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
