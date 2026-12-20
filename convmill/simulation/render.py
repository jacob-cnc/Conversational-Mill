"""Shaded picture of the material height map for any view (numpy, no Qt).

The viewport draws with QPainter only (no OpenGL, see gui/viewport.py), so
the stock is drawn here as an image: every cell top and the side walls
between cells of different height are splatted into a depth buffer from the
same orthographic camera the viewport uses, then lit from one direction.
Walls show where material steps down, so pockets, bores and the part's
outer edge read in the iso and front views as they do on the machine.

Like the simulation itself this is a picture of a coarse height map: it
cannot prove clearance.
"""

from __future__ import annotations

import math

try:
    import numpy as np
except ImportError:                      # pragma: no cover - optional dependency
    np = None

TOP = np.array((196, 204, 214), dtype=np.float32) if np is not None else None   # uncut
CUT_EDGE = np.array((120, 170, 220), dtype=np.float32) if np is not None else None
DEEP = np.array((214, 120, 40), dtype=np.float32) if np is not None else None   # at stock bottom
WALL = np.array((186, 194, 204), dtype=np.float32) if np is not None else None  # side walls
MAX_SIDE = 360                           # cells per side drawn (the map is resampled)
LIGHT = (-0.45, 0.55, 0.70)              # world X, Y, Z, roughly from the operator's left


def _resample(z, present, max_side):
    ny, nx = z.shape
    k = max(1, math.ceil(max(nx, ny) / max_side))
    if k == 1:
        return z, present, 1
    ny2, nx2 = ny // k * k, nx // k * k
    zz = z[:ny2, :nx2].reshape(ny2 // k, k, nx2 // k, k)
    pp = present[:ny2, :nx2].reshape(ny2 // k, k, nx2 // k, k)
    # The lowest point in each block: a narrow slot must not vanish.
    zmin = np.where(pp, zz, np.inf).min(axis=(1, 3))
    pres = pp.any(axis=(1, 3))
    zmin = np.where(pres, zmin, 0.0).astype(np.float32)
    return zmin, pres, k


def render(z, present, grid, width, height, yaw, pitch, scale, pan, alpha=235,
           max_side=MAX_SIDE):
    """RGBA uint8 array [height, width, 4] of the stock seen from the
    viewport camera. ``z`` is the height map (None = raw stock); ``grid``
    the simulation grid; yaw, pitch (degrees), scale (px per inch) and pan
    as in Viewport.project / to_screen."""
    W, H = int(width), int(height)
    out = np.zeros((max(H, 1), max(W, 1), 4), dtype=np.uint8)
    if W < 2 or H < 2:
        return out
    if z is None:
        z = np.full(present.shape, grid.top, dtype=np.float32)
    zc, pres, k = _resample(np.asarray(z, dtype=np.float32), present, max_side)
    cell = grid.cell * k
    ny, nx = zc.shape
    top, bottom = grid.top, grid.bottom
    a, p = math.radians(yaw), math.radians(pitch)
    ca, sa, cp, sp = math.cos(a), math.sin(a), math.cos(p), math.sin(p)

    xs = grid.x0 + (np.arange(nx, dtype=np.float32) + 0.5) * cell
    ys = grid.y0 + (np.arange(ny, dtype=np.float32) + 0.5) * cell
    X, Y = np.meshgrid(xs, ys)

    # Lighting from the surface slope (cells next to empty space count as
    # level with their own top).
    zf = np.where(pres, zc, np.nan)
    gx = np.gradient(np.nan_to_num(zf, nan=float(bottom)), cell, axis=1)
    gy = np.gradient(np.nan_to_num(zf, nan=float(bottom)), cell, axis=0)
    gx = np.clip(gx, -4, 4)
    gy = np.clip(gy, -4, 4)
    L = np.array(LIGHT, dtype=np.float32)
    L /= np.linalg.norm(L)
    nrm = np.sqrt(gx * gx + gy * gy + 1.0)
    lam = (-gx * L[0] - gy * L[1] + L[2]) / nrm
    shade_top = 0.55 + 0.45 * np.clip(lam, 0.0, 1.0)

    depth01 = np.clip((top - zc) / max(top - bottom, 1e-9), 0.0, 1.0)
    cut = depth01 > 1e-4 / max(top - bottom, 1e-9)
    ramp = CUT_EDGE[None, None, :] + (DEEP - CUT_EDGE)[None, None, :] * depth01[..., None]
    base = np.where(cut[..., None], ramp, TOP[None, None, :])
    through = depth01 >= 1.0 - 1e-6
    keep = pres & ~through                   # cut through: nothing left to draw

    # Camera (Viewport.project): u = xr, v = yr*sin(p) + z*cos(p);
    # nearer the viewer = larger z*sin(p) - yr*cos(p).
    def proj(x, y, zz):
        xr = x * ca - y * sa
        yr = x * sa + y * ca
        u = xr
        v = yr * sp + zz * cp
        near = zz * sp - yr * cp
        px = W / 2 + (u - pan[0]) * scale
        py = H / 2 - (v - pan[1]) * scale
        return px, py, near

    pts_x, pts_y, pts_n, pts_c = [], [], [], []

    # Tops: one splat per cell, sized to cover the cell on screen.
    tx, ty, tn = proj(X[keep], Y[keep], zc[keep])
    tcol = base[keep] * shade_top[keep][:, None]
    pts_x.append(tx), pts_y.append(ty), pts_n.append(tn), pts_c.append(tcol)

    # Walls: where a neighbour is lower (or empty), a vertical run of
    # samples from this top down to the neighbour, on the shared edge.
    if cp > 1e-3:
        step = 1.0 / max(scale * cp, 1e-9)     # about one pixel of height
        for dj, di, shade in ((0, 1, 0.62), (0, -1, 0.50), (1, 0, 0.42), (-1, 0, 0.70)):
            nb = np.full_like(zc, bottom)
            nbp = np.zeros_like(pres)
            sj = slice(max(dj, 0), ny + min(dj, 0))
            si = slice(max(di, 0), nx + min(di, 0))
            tj = slice(max(-dj, 0), ny + min(-dj, 0))
            ti = slice(max(-di, 0), nx + min(-di, 0))
            nb[tj, ti] = np.where(pres[sj, si] & ~through[sj, si], zc[sj, si], bottom)
            nbp[tj, ti] = pres[sj, si]
            low = np.where(nbp, nb, bottom)
            drop = np.where(keep, zc - low, 0.0)
            m = drop > step * 0.5
            if not m.any():
                continue
            n = np.minimum(np.ceil(drop[m] / step).astype(np.int64) + 1, 4000)
            ex = X[m] + di * cell / 2
            ey = Y[m] + dj * cell / 2
            ztop = zc[m]
            rep = np.repeat(np.arange(len(n)), n)
            offs = np.arange(rep.size) - np.repeat(np.cumsum(n) - n, n)
            frac = offs / np.maximum(np.repeat(n - 1, n), 1)
            zz = ztop[rep] - frac * drop[m][rep]
            wx, wy, wn = proj(ex[rep], ey[rep], zz)
            wcol = np.broadcast_to(WALL * shade, (rep.size, 3))
            pts_x.append(wx), pts_y.append(wy), pts_n.append(wn), pts_c.append(wcol)

    px = np.concatenate(pts_x)
    py = np.concatenate(pts_y)
    pn = np.concatenate(pts_n)
    pc = np.concatenate(pts_c)
    # Splat size: a cell's footprint on screen (top), at least one pixel.
    size = max(1, min(int(math.ceil(cell * scale * 1.05)), 12))
    zbuf = np.full(H * W, -np.inf, dtype=np.float64)
    owner = np.full(H * W, -1, dtype=np.int64)
    ix0 = np.floor(px - size / 2 + 0.5).astype(np.int64)
    iy0 = np.floor(py - size / 2 + 0.5).astype(np.int64)
    order = np.argsort(pn, kind="stable")      # far to near: the nearest write wins
    ix0, iy0, pn_s = ix0[order], iy0[order], pn[order]
    for dy in range(size):
        for dx in range(size):
            ix, iy = ix0 + dx, iy0 + dy
            ok = (ix >= 0) & (ix < W) & (iy >= 0) & (iy < H)
            flat = iy[ok] * W + ix[ok]
            nn = pn_s[ok]
            better = nn >= zbuf[flat]
            # Fancy assignment keeps the last of duplicate indices, and the
            # points are sorted far to near, so the nearest one stays.
            flat, nn, idx = flat[better], nn[better], order[ok][better]
            zbuf[flat] = nn
            owner[flat] = idx
    hit = owner >= 0
    rgb = np.zeros((H * W, 3), dtype=np.float32)
    rgb[hit] = pc[owner[hit]]
    out[..., :3] = np.clip(rgb, 0, 255).reshape(H, W, 3).astype(np.uint8)
    out[..., 3] = np.where(hit, alpha, 0).reshape(H, W).astype(np.uint8)
    return out
