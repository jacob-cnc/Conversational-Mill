"""Bitmap of the material still to cut, for the adaptive engine.

Cells are square, ``h`` inches on a side, row = y, column = x. A cell is
"in" a polygon set when its centre is (even-odd rule over all rings), so
outer rings and holes can be passed together.
"""

from __future__ import annotations

import math

import numpy as np


class Grid:
    def __init__(self, x0: float, y0: float, h: float, nx: int, ny: int):
        self.x0, self.y0, self.h, self.nx, self.ny = x0, y0, h, nx, ny

    @classmethod
    def around(cls, rings, margin: float, h: float) -> "Grid":
        xs = [x for r in rings for x, _ in r]
        ys = [y for r in rings for _, y in r]
        x0, y0 = min(xs) - margin, min(ys) - margin
        nx = int(math.ceil((max(xs) + margin - x0) / h)) + 1
        ny = int(math.ceil((max(ys) + margin - y0) / h)) + 1
        return cls(x0, y0, h, nx, ny)

    def zeros(self) -> np.ndarray:
        return np.zeros((self.ny, self.nx), dtype=bool)

    def fill(self, rings) -> np.ndarray:
        """Cells whose centre lies inside ``rings`` (even-odd)."""
        toggle = np.zeros((self.ny, self.nx + 1), dtype=np.int32)
        rows = np.arange(self.ny)
        yc = self.y0 + (rows + 0.5) * self.h
        for ring in rings:
            pts = np.asarray(ring, dtype=float)
            if len(pts) < 3:
                continue
            a, b = pts, np.roll(pts, -1, axis=0)
            for (xa, ya), (xb, yb) in zip(a, b):
                if ya == yb:
                    continue
                lo, hi = (ya, yb) if ya < yb else (yb, ya)
                sel = (yc >= lo) & (yc < hi)
                if not sel.any():
                    continue
                r = rows[sel]
                x = xa + (yc[sel] - ya) * (xb - xa) / (yb - ya)
                c = np.ceil((x - self.x0) / self.h - 0.5).astype(int)
                np.clip(c, 0, self.nx, out=c)
                np.add.at(toggle, (r, c), 1)
        return (np.cumsum(toggle, axis=1)[:, :self.nx] % 2).astype(bool)

    def index(self, x, y):
        """Integer (row, col) arrays and an in-grid mask for point arrays."""
        c = np.floor((np.asarray(x) - self.x0) / self.h).astype(int)
        r = np.floor((np.asarray(y) - self.y0) / self.h).astype(int)
        ok = (c >= 0) & (c < self.nx) & (r >= 0) & (r < self.ny)
        return np.where(ok, r, 0), np.where(ok, c, 0), ok

    def lookup(self, mask: np.ndarray, x, y) -> np.ndarray:
        r, c, ok = self.index(x, y)
        return mask[r, c] & ok

    def stamp_disc(self, mask: np.ndarray, x: float, y: float, radius: float,
                   value: bool = False) -> None:
        """Set every cell whose centre lies within ``radius`` of (x, y)."""
        h = self.h
        c0 = max(int(math.floor((x - radius - self.x0) / h)), 0)
        c1 = min(int(math.ceil((x + radius - self.x0) / h)), self.nx - 1)
        r0 = max(int(math.floor((y - radius - self.y0) / h)), 0)
        r1 = min(int(math.ceil((y + radius - self.y0) / h)), self.ny - 1)
        if c0 > c1 or r0 > r1:
            return
        cx = self.x0 + (np.arange(c0, c1 + 1) + 0.5) * h - x
        cy = self.y0 + (np.arange(r0, r1 + 1) + 0.5) * h - y
        inside = cy[:, None] ** 2 + cx[None, :] ** 2 <= radius * radius
        mask[r0:r1 + 1, c0:c1 + 1][inside] = value
