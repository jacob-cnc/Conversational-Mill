"""Reference adaptive walker (pure Python + numpy).

Clean-room design for Conversational Mill (docs/adaptive-design.md): the
material left is a bitmap; at each short step the tool turns until the
angle of its rim that meets material is as close to the target as the turn
limit allows, never above the limit. The tool centre never leaves the
allowed region (the pocket shrunk by tool radius, wall allowance and a
safety margin of under one cell). Every step is stamped out of the bitmap.

A pass ends when the tool runs out of material or cannot keep under the
limit. The next pass starts from a point the tool has already visited (so
its disc is clear) next to remaining material; if none is left, a new helix
seed is placed in the largest remaining patch.

This file is the oracle for the later C++ core: keep its inner loop free of
Python objects and its state explicit.
"""

from __future__ import annotations

from convmill.planning import cancel
import math
from dataclasses import dataclass, field

import numpy as np

from convmill.geometry.adaptive.raster import Grid

RIM = 96                  # rim samples per engagement measure
FAN = 21                  # candidate headings per step
MAX_TURN = math.radians(35.0)
WIDE_TURN = math.radians(75.0)
STARVE = 0.12             # fraction of the target below which a step "starves"
STARVE_STEPS = 3
OVER_WEIGHT = 0.25         # between target and limit, prefer pushing on to turning away
START_MIN = 0.6           # a pass starts only where this share of the target is waiting
SIDE_MIN = 0.5            # keep_side: above this share of the target, material on the cut side
MAX_SEEDS = 60
MAX_STEPS = 400_000


@dataclass
class WalkParams:
    radius: float                # tool radius
    target: float                # engagement target, radians
    limit: float                 # engagement limit, radians
    step: float                  # step length
    helix_radius: float          # radius of the seed helix path
    side: int = 1                # +1: material on the right (climb, M3)
    keep_side: bool = False      # refuse steps that cut with material on the other side


@dataclass
class Pass:
    points: list                 # [(x, y), ...] at depth
    seed: bool = False           # starts with a helix seed at points[0]'s centre
    seed_centre: tuple = None
    seed_radius: float = 0.0
    link: str = "lift"           # how the tool gets here: "down" (stays at depth) or "lift"
    eng: list = field(default_factory=list)   # walker engagement per step (radians)
    end: str = ""                # why the pass ended


@dataclass
class WalkResult:
    passes: list = field(default_factory=list)
    left_cells: int = 0          # reachable cells still uncut
    cell: float = 0.0
    steps: int = 0
    notes: list = field(default_factory=list)


class Walker:
    def __init__(self, grid: Grid, material: np.ndarray, allowed: np.ndarray,
                 p: WalkParams):
        self.g, self.mat, self.ok, self.p = grid, material, allowed, p
        a = np.linspace(0, 2 * math.pi, RIM, endpoint=False)
        self.ca, self.sa = np.cos(a), np.sin(a)
        self.rim_r = max(p.radius - 0.6 * grid.h, 0.5 * p.radius)
        self.visited = np.empty((0, 2))          # pass-start candidates
        self.res = WalkResult(cell=grid.h)

    # -- measures --------------------------------------------------------
    def engagement(self, xs, ys) -> np.ndarray:
        """Rim angle (radians) meeting material, for arrays of centres."""
        return self._rim(xs, ys).sum(axis=1) * (2 * math.pi / RIM)

    def _rim(self, xs, ys):
        x = np.asarray(xs)[:, None] + self.rim_r * self.ca[None, :]
        y = np.asarray(ys)[:, None] + self.rim_r * self.sa[None, :]
        return self.g.lookup(self.mat, x, y)

    def wrong_side(self, xs, ys, th) -> np.ndarray:
        """True where the material on the rim lies on the other side of the
        heading from the cut side (climb would turn into conventional)."""
        hit = self._rim(xs, ys)
        mx = (hit * self.ca[None, :]).sum(axis=1)
        my = (hit * self.sa[None, :]).sum(axis=1)
        return (np.cos(th) * my - np.sin(th) * mx) * self.p.side > 0

    def allowed(self, xs, ys) -> np.ndarray:
        return self.g.lookup(self.ok, xs, ys)

    def clear_line(self, a, b) -> bool:
        """True when the tool can feed straight from a to b at depth: the
        centre stays allowed and the disc meets no material on the way."""
        n = max(2, int(math.dist(a, b) / self.g.h) + 1)
        t = np.linspace(0.0, 1.0, n)
        xs, ys = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        if not self.allowed(xs, ys).all():
            return False
        for f in (0.3, 0.65, 1.0):
            r = f * self.rim_r
            x = xs[:, None] + r * self.ca[None, ::2]
            y = ys[:, None] + r * self.sa[None, ::2]
            if self.g.lookup(self.mat, x, y).any():
                return False
        return True

    def stamp(self, x, y):
        self.g.stamp_disc(self.mat, x, y, self.p.radius)

    # -- main ------------------------------------------------------------
    def run(self, seed_xy, starts=None) -> WalkResult:
        """``starts``: centres already clear of material (air beside the
        stock, or floor a previous tool cleared). When given, the first
        passes start from them, entered straight down, and a helix seed is
        placed only for material they cannot reach."""
        x, y = seed_xy
        here = None
        if starts is not None and len(starts):
            self._remember(np.asarray(starts, dtype=float).reshape(-1, 2))
            here = (x, y)
        for _ in range(MAX_SEEDS):
            if here is None:
                self.res.passes.append(self._seed(x, y))
                here = self.res.passes[-1].points[-1]
            while self.res.steps < MAX_STEPS:
                cancel.check()
                start = self._next_start(*here)
                if start is None:
                    break
                k, sx, sy, heading = start
                link = "down" if self.clear_line(here, (sx, sy)) else "lift"
                ps = self._walk(sx, sy, heading)
                ps.link = link
                if len(ps.points) < 2 or max(ps.eng) < STARVE * self.p.target:
                    self.visited = np.delete(self.visited, k, axis=0)   # dead end
                else:
                    self._remember(np.asarray(ps.points[1:]))
                if len(ps.points) < 2:
                    continue
                self.res.passes.append(ps)
                here = ps.points[-1]
            if self.res.steps >= MAX_STEPS:
                self.res.notes.append("adaptive: step budget reached, material may be left")
                break
            nxt = self._reseed()
            if nxt is None:
                break
            x, y = nxt
            here = None
        return self._finish()

    def _finish(self):
        self.res.left_cells = int(self.mat.sum())
        return self.res

    def _seed(self, x, y) -> Pass:
        """Helix at (x, y): clears a disc of radius + helix radius."""
        rh = self.p.helix_radius
        a = np.linspace(0, 2 * math.pi, 48, endpoint=False)
        while rh > 0.02 * self.p.radius:
            if self.allowed(x + rh * np.cos(a), y + rh * np.sin(a)).all():
                break
            rh *= 0.7
        else:
            rh = 0.0
        self.g.stamp_disc(self.mat, x, y, self.p.radius + rh)
        ring = [(x + rh * math.cos(t), y + rh * math.sin(t)) for t in a] if rh else [(x, y)]
        self._remember(np.asarray(ring + [(x, y)]))
        start = (x + rh, y)
        return Pass([start], seed=True, seed_centre=(x, y), seed_radius=rh)

    def _remember(self, pts):
        self.visited = np.vstack([self.visited, pts])

    def _next_start(self, cx, cy):
        """Nearest visited point with material just beyond its rim, and the
        heading that puts that material on the chosen side."""
        if not len(self.visited):
            return None
        # prune points with nothing near: material only ever shrinks
        far = self.p.radius + 1.5 * self.p.step
        v = self.visited
        x = v[:, 0:1] + far * self.ca[None, :]
        y = v[:, 1:2] + far * self.sa[None, :]
        hit = self.g.lookup(self.mat, x, y)
        live = hit.sum(axis=1) * (2 * math.pi / RIM) >= START_MIN * self.p.target
        self.visited = v = v[live]
        hit = hit[live]
        if not len(v):
            return None
        k = int(np.argmin(np.hypot(v[:, 0] - cx, v[:, 1] - cy)))
        mx = (self.ca * hit[k]).sum()
        my = (self.sa * hit[k]).sum()
        if abs(mx) + abs(my) < 1e-9:
            mx, my = self.ca[hit[k]][0], self.sa[hit[k]][0]
        heading = math.atan2(my, mx) + self.p.side * math.pi / 2
        return k, float(v[k, 0]), float(v[k, 1]), heading

    def _walk(self, x, y, heading) -> Pass:
        p = self.p
        pts = [(x, y)]
        fan = np.linspace(-MAX_TURN, MAX_TURN, FAN)          # + turns toward material
        wide = np.linspace(-WIDE_TURN, WIDE_TURN, 2 * FAN - 1)   # slide along a wall
        tries = ((fan, p.step), (fan, 0.5 * p.step), (wide, p.step), (wide, 0.5 * p.step))
        around = np.linspace(-math.pi, math.pi, 4 * FAN, endpoint=False)
        first = ((around, p.step), (around, 0.5 * p.step))
        prev_d = 0.0
        why = "budget"
        eng = []
        pending = []
        while self.res.steps < MAX_STEPS:
            best = None
            for deltas, s in (first if not pts[1:] and not pending else tries):
                th = heading - p.side * deltas
                qx, qy = x + s * np.cos(th), y + s * np.sin(th)
                ok = self.allowed(qx, qy) & self.allowed(x + 0.5 * s * np.cos(th),
                                                          y + 0.5 * s * np.sin(th))
                if not ok.any():
                    continue
                # the worse of the step's middle and end: a sharp turn sweeps
                # material that the end point alone would not show
                e = np.maximum(self.engagement(x + 0.5 * s * np.cos(th), y + 0.5 * s * np.sin(th)),
                               self.engagement(qx, qy))
                ok &= e <= p.limit
                # keep the cutting side (open sides, rest): entered from the
                # air, a pass would happily follow a face the wrong way round
                # and peel conventional; a closed pocket spirals out from its
                # seed and keeps its side without this
                if p.keep_side:
                    ok &= (e < SIDE_MIN * p.target) | ~self.wrong_side(qx, qy, th)
                if not ok.any():
                    continue
                over = e > p.target
                cost = np.where(over, OVER_WEIGHT * (e - p.target), p.target - e) + 0.05 * p.target * np.abs(deltas - prev_d) / MAX_TURN
                cost[~ok] = np.inf
                k = int(np.argmin(cost))
                best = (qx[k], qy[k], th[k], e[k], deltas[k])
                break
            if best is None:
                why = "blocked"
                break
            nx, ny, th, e, d = best
            x, y, heading, prev_d = float(nx), float(ny), float(th), float(d)
            self.res.steps += 1
            if e < STARVE * p.target:
                # air or a sliver: held back, cut only if real material follows
                pending.append((x, y, float(e)))
                if len(pending) >= STARVE_STEPS:
                    why = "starved"
                    break
                continue
            for qx_, qy_, qe in pending + [(x, y, float(e))]:
                px, py = pts[-1]
                self.stamp(0.5 * (px + qx_), 0.5 * (py + qy_))
                self.stamp(qx_, qy_)
                pts.append((qx_, qy_))
                eng.append(qe)
            pending = []
        # a held-back tail is dropped: it was never stamped, so the bitmap
        # still shows whatever sliver it would have touched
        return Pass(pts, eng=eng[:len(pts) - 1], end=why)

    def _reseed(self):
        """Centre for a new helix: the allowed point whose disc holds the
        most remaining material (deepest inside the largest patch)."""
        if self.mat.sum() * self.g.h ** 2 < (0.25 * self.p.radius) ** 2:
            return None
        rr, cc = np.nonzero(self.ok)
        if not len(rr):
            return None
        stride = max(1, int(self.p.step / self.g.h))
        sel = (rr % stride == 0) & (cc % stride == 0)
        rr, cc = rr[sel], cc[sel]
        xs = self.g.x0 + (cc + 0.5) * self.g.h
        ys = self.g.y0 + (rr + 0.5) * self.g.h
        score = np.zeros(len(xs))
        for f in (0.35, 0.7, 0.95):
            x = xs[:, None] + f * self.p.radius * self.ca[None, ::2]
            y = ys[:, None] + f * self.p.radius * self.sa[None, ::2]
            score += self.g.lookup(self.mat, x, y).sum(axis=1)
        k = int(np.argmax(score))
        if score[k] < 0.5 * len(self.ca[::2]):        # no patch big enough to need a seed
            return None
        return float(xs[k]), float(ys[k])


def run_walker(grid: Grid, material, allowed, p: WalkParams, seed, core=None, starts=None):
    """Run the walker with the Python reference or the C++ ``core`` module.
    Returns the result and a stay-down test on the final bitmap."""
    st = np.ascontiguousarray(np.empty((0, 2)) if starts is None else starts,
                              dtype=np.float64).reshape(-1, 2)
    if core is None:
        w = Walker(grid, material, allowed, p)
        return w.run(seed, st), w.clear_line
    mat = np.ascontiguousarray(material, dtype=np.uint8)
    ok = np.ascontiguousarray(allowed, dtype=np.uint8)
    raw = core.walk(mat, ok, grid.x0, grid.y0, grid.h, p.radius, p.target, p.limit, p.step,
                    p.helix_radius, p.side, float(seed[0]), float(seed[1]), st,
                    bool(p.keep_side))
    res = WalkResult(cell=grid.h, steps=int(raw["steps"]), left_cells=int(raw["left_cells"]),
                     notes=list(raw["notes"]))
    for d in raw["passes"]:
        pts = [tuple(q) for q in np.asarray(d["points"]).tolist()]
        if d["seed"] is not None:
            cx, cy, rh = d["seed"]
            res.passes.append(Pass(pts, seed=True, seed_centre=(cx, cy), seed_radius=rh))
        else:
            res.passes.append(Pass(pts, link=d["link"], eng=list(d["eng"]), end=d["end"]))

    def clear_line(a, b):
        return bool(core.clear_lines(mat, ok, grid.x0, grid.y0, grid.h, p.radius,
                                     [(a[0], a[1], b[0], b[1])])[0])
    return res, clear_line
