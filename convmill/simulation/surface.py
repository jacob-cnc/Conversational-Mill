"""Stock as stacked outlines for a sharp picture (numpy only, no Qt).

The height map is turned into a small set of Z levels and, for each level,
the closed outlines of the material standing at or above it (marching
squares with linear interpolation, so edges fall between cells instead of
on a cell staircase). The viewport draws every level as a flat-shaded prism
(its walls down to the level below, then its top face, then a crisp edge
line), lowest level first: viewed from above or level, nothing lower can
hide anything higher, so that order is a correct painter's order. This is
the mill's take on the lathe preview's filled section outlines: vector
shapes drawn antialiased at any zoom instead of one splat per cell.

The outlines depend only on the material, never the camera, so orbiting
and zooming only re-project them.

Like the simulation itself this is a picture of a coarse height map: it
cannot prove clearance. Continuous slopes (ball, V and chamfer cutters) are
shown as fine terraces once a job has more distinct depths than MAX_LEVELS.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

try:
    import numpy as np
except ImportError:                      # pragma: no cover - optional dependency
    np = None

MAX_LEVELS = 48                          # Z levels drawn (each one is a prism)
MAX_SIDE = 1400                          # cells per side contoured (bigger maps are resampled)
COARSE_SIDE = 450                        # while playing or dragging
COARSE_LEVELS = 24
QUANTUM = 1.0 / 4000                     # of the stock height: depths closer than this are one
SMOOTH_PASSES = 3                        # staircase smoothing of traced outlines
MIN_LOOP_CELLS = 1.5                     # outlines smaller than this many cells are specks


@dataclass
class Level:
    z: float                             # height of this level's top face
    below: float                         # its walls run from here up to z
    loops: list = field(default_factory=list)   # [array (n, 2)] world X/Y, material on the left


@dataclass
class Surface:
    levels: list                         # ascending z
    top: float                           # raw stock top
    bottom: float                        # stock bottom
    cell: float                          # cell size the outlines were traced at

    @property
    def empty(self) -> bool:
        return not any(lv.loops for lv in self.levels)


def _resample(z, present, max_side):
    ny, nx = z.shape
    k = max(1, math.ceil(max(nx, ny) / max_side))
    if k == 1:
        return z, present, 1
    ny2, nx2 = -(-ny // k) * k, -(-nx // k) * k
    zz = np.full((ny2, nx2), np.inf, dtype=np.float32)
    zz[:ny, :nx] = z
    zz[:ny, :nx][~present] = np.inf
    # The lowest point in each block: a narrow slot must not vanish.
    zmin = zz[::k, ::k].copy()
    for dj in range(k):
        for di in range(k):
            if dj or di:
                np.minimum(zmin, zz[dj::k, di::k], out=zmin)
    pres = np.isfinite(zmin)
    return np.where(pres, zmin, 0.0).astype(np.float32), pres, k


def pick_levels(zv, top, bottom, max_levels=MAX_LEVELS):
    """The Z levels to draw for the heights ``zv`` (present cells only):
    every depth that covers a real area (floors, the uncut top), then even
    steps through what is left (slopes), at most ``max_levels``."""
    span = max(top - bottom, 1e-9)
    q = span * QUANTUM
    codes = np.clip(np.round((zv - bottom) / q).astype(np.int64), 0, None)
    counts = np.bincount(codes)
    nz = np.flatnonzero(counts)
    if nz.size <= max_levels:
        return (bottom + nz * q).astype(np.float64)
    floor = max(20, int(zv.size * 0.002))
    big = nz[counts[nz] >= floor]
    big = big[np.argsort(-counts[big], kind="stable")][: max_levels * 2 // 3]
    keep = set(int(c) for c in big)
    keep.add(int(nz[-1]))                               # the highest material
    keep.add(int(nz[0]))
    room = max_levels - len(keep)
    if room > 0:
        rest = np.setdiff1d(nz, np.fromiter(keep, dtype=np.int64))
        if rest.size:
            # even steps in Z through the slopes, each snapped to a real depth
            want = np.linspace(rest[0], rest[-1], min(room, rest.size))
            at = np.clip(np.searchsorted(rest, want), 1, rest.size - 1)
            near = np.where(want - rest[at - 1] <= rest[at] - want, rest[at - 1], rest[at])
            keep.update(int(c) for c in near)
    return bottom + np.array(sorted(keep), dtype=np.float64) * q


def build(z, present, grid, max_side=MAX_SIDE, max_levels=MAX_LEVELS) -> Surface:
    """Levels and outlines for the height map ``z`` (None = raw stock) over
    ``present`` on the simulation ``grid``."""
    top, bottom = float(grid.top), float(grid.bottom)
    if z is None:
        z = np.full(present.shape, top, dtype=np.float32)
    zc, pres, k = _resample(np.asarray(z, dtype=np.float32), np.asarray(present, bool), max_side)
    cell = grid.cell * k
    span = max(top - bottom, 1e-9)
    keep = pres & (zc > bottom + span * QUANTUM)          # cut through: nothing left
    surf = Surface([], top, bottom, cell)
    if not keep.any():
        return surf
    lv = pick_levels(zc[keep].astype(np.float64), top, bottom, max_levels)
    # A cell belongs to the nearest level; the outline of "at or above
    # level k" is traced half way between level k-1 and level k.
    thr = np.empty_like(lv)
    thr[0] = (lv[0] + bottom) / 2 if lv[0] > bottom else lv[0] - span * QUANTUM
    thr[1:] = (lv[1:] + lv[:-1]) / 2
    sentinel = bottom - span                               # outside the stock
    ny, nx = zc.shape
    F = np.full((ny + 2, nx + 2), sentinel, dtype=np.float64)
    F[1:-1, 1:-1] = np.where(keep, zc, sentinel)
    loops = trace(F, thr, grid.x0 - cell / 2, grid.y0 - cell / 2, cell)
    min_area = MIN_LOOP_CELLS * cell * cell
    below = bottom
    for kk, zl in enumerate(lv):
        ring = [p for p in loops.get(kk, ()) if abs(_area(p)) >= min_area]
        surf.levels.append(Level(float(zl), float(below), ring))
        below = float(zl)
    return surf


def _area(p):
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def trace(F, thr, x0, y0, cell):
    """Closed outlines of ``F >= thr[k]`` for every k: {k: [array (n, 2)]}.
    ``F`` must be lower than every threshold along its border so all loops
    close. Corner (j, i) of F sits at (x0 + i*cell, y0 + j*cell). Loops run
    with the region on their left (outer edges counter-clockwise)."""
    H, W = F.shape
    c0, c1, c2, c3 = F[:-1, :-1], F[:-1, 1:], F[1:, 1:], F[1:, :-1]   # CCW corners
    cmin = np.minimum(np.minimum(c0, c1), np.minimum(c2, c3))
    cmax = np.maximum(np.maximum(c0, c1), np.maximum(c2, c3))
    cand = np.flatnonzero((cmin != cmax).ravel())          # flat cells cross nothing
    lo = np.searchsorted(thr, cmin.ravel()[cand], side="right")   # first threshold above the min
    hi = np.searchsorted(thr, cmax.ravel()[cand], side="right")   # thresholds at or below the max
    n = hi - lo
    sel = np.flatnonzero(n)
    if sel.size == 0:
        return {}
    cells, reps = cand[sel], n[sel]
    cid = np.repeat(cells, reps)
    kk = np.repeat(lo[sel], reps) + (np.arange(reps.sum())
                                     - np.repeat(np.cumsum(reps) - reps, reps))
    T = thr[kk]
    cj, ci = np.divmod(cid, W - 1)
    Fr = F.ravel()
    base = cj * W + ci
    vv = np.stack([Fr[base], Fr[base + 1], Fr[base + W + 1], Fr[base + W]])   # (4, m)
    b = vv >= T[None, :]
    # Edges of a cell, CCW: 0 bottom (c0-c1), 1 right (c1-c2), 2 top (c2-c3), 3 left (c3-c0).
    NH = H * W
    eid = np.stack([cj * W + ci, NH + cj * W + ci + 1, (cj + 1) * W + ci, NH + cj * W + ci])
    # crossing point on each edge (only used where the edge crosses)
    a_idx, b_idx = np.array([0, 1, 2, 3]), np.array([1, 2, 3, 0])
    va, vb = vv[a_idx], vv[b_idx]
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.clip((T[None, :] - va) / (vb - va), 0.0, 1.0)
    cx = np.array([0.0, 1.0, 1.0, 0.0])
    cy = np.array([0.0, 0.0, 1.0, 1.0])
    px = x0 + (ci[None, :] + cx[a_idx, None] + (cx[b_idx] - cx[a_idx])[:, None] * t) * cell
    py = y0 + (cj[None, :] + cy[a_idx, None] + (cy[b_idx] - cy[a_idx])[:, None] * t) * cell
    exit_ = b[a_idx] & ~b[b_idx]                           # inside -> outside going CCW
    entry = ~b[a_idx] & b[b_idx]
    saddle = entry.sum(axis=0) == 2
    centre_in = vv.mean(axis=0) >= T
    only_entry = np.argmax(entry, axis=0)
    starts, ends, sx, sy, lev = [], [], [], [], []
    for e in range(4):
        m = exit_[e]
        if not m.any():
            continue
        to = np.where(saddle[m], np.where(centre_in[m], (e + 1) % 4, (e + 3) % 4),
                      only_entry[m])
        cols = np.flatnonzero(m)
        starts.append(eid[e, cols])
        ends.append(eid[to, cols])
        sx.append(px[e, cols])
        sy.append(py[e, cols])
        lev.append(kk[cols])
    E = 2 * NH
    lev = np.concatenate(lev)
    s = np.concatenate(starts) + lev * E
    t_ = np.concatenate(ends) + lev * E
    sx, sy = np.concatenate(sx), np.concatenate(sy)
    order = np.argsort(s, kind="stable")
    s_sorted = s[order]
    pos = np.searchsorted(s_sorted, t_)
    pos = np.minimum(pos, s_sorted.size - 1)
    nxt = np.where(s_sorted[pos] == t_, order[pos], -1)    # segment that continues this one
    n = s.size
    ar = np.arange(n)
    nxt = np.where(nxt < 0, ar, nxt)
    rounds = max(1, int(math.ceil(math.log2(max(n, 2))))) + 1
    # Every segment's loop (its lowest index) and place along it, by
    # pointer jumping, so no Python loop runs per segment.
    lab, hop = ar.copy(), nxt.copy()
    for r in range(rounds):
        lab = np.minimum(lab, lab[hop])
        hop = hop[hop]
        if r >= 3 and np.array_equal(lab[nxt], lab):      # one label per loop: done
            break
    end = np.where(lab[nxt] == nxt, ar, nxt)               # cut each loop just before its root
    dist, hop = (end != ar).astype(np.int64), end.copy()
    for r in range(rounds):
        dist = dist + dist[hop]
        hop = hop[hop]
        if r >= 3 and np.array_equal(hop[hop], hop):      # every walk reached its end
            break
    pos = dist[lab] - dist
    order = np.lexsort((pos, lab))
    G, q = lab[order], pos[order]
    P = np.column_stack([sx, sy])[order]
    first = np.flatnonzero(np.r_[True, G[1:] != G[:-1]])
    size = np.diff(np.r_[first, n])
    gid = np.repeat(np.arange(first.size), size)
    _smooth(P, first[gid], size[gid], q)
    keep = _simplify(P, gid, size, cell) & (size[gid] >= 3)
    lev_g = lev[G[first]]
    out = {}
    kept_gid = gid[keep]
    Pk = P[keep]
    cuts = np.flatnonzero(np.r_[True, kept_gid[1:] != kept_gid[:-1]])
    for a, b in zip(cuts.tolist(), np.r_[cuts[1:], kept_gid.size].tolist()):
        if b - a >= 3:
            out.setdefault(int(lev_g[kept_gid[a]]), []).append(Pk[a:b])
    return out


def _smooth(P, start, size, q, passes=SMOOTH_PASSES):
    """Take the cell-sized staircase out of the traced outlines, in place
    (corners round off by about a cell, well under what a cutter leaves).
    ``P`` holds the loops one after another; ``start``/``size``/``q`` give
    each point's loop start, loop length and place in the loop."""
    m = size >= 8
    prev = start + (q - 1) % size
    nxt = start + (q + 1) % size
    for _ in range(passes):
        S = 0.5 * P + 0.25 * (P[prev] + P[nxt])
        P[m] = S[m]


def _simplify(P, gid, size, cell, rounds=10):
    """Points to keep: drop those that sit on a straight run (within a
    fraction of a cell) so straight walls are one edge and drawing stays
    light. Never two neighbours in one round; loops under 8 points stay."""
    tol = 0.3 * cell
    keep = np.ones(len(P), dtype=bool)
    for _ in range(rounds):
        idx = np.flatnonzero(keep)
        g = gid[idx]
        first = np.flatnonzero(np.r_[True, g[1:] != g[:-1]])
        cnt = np.diff(np.r_[first, idx.size])
        st, ln_g = np.repeat(first, cnt), np.repeat(cnt, cnt)
        q = np.arange(idx.size) - st
        p = P[idx]
        prev = p[st + (q - 1) % ln_g]
        nxt = p[st + (q + 1) % ln_g]
        d = nxt - prev
        ln = np.hypot(d[:, 0], d[:, 1])
        off = np.abs(d[:, 0] * (p[:, 1] - prev[:, 1]) - d[:, 1] * (p[:, 0] - prev[:, 0]))
        drop = (off < tol * np.maximum(ln, 1e-12)) & (q % 2 == 1) & (ln_g >= 8)
        if not drop.any():
            break
        keep[idx[drop]] = False
    return keep
