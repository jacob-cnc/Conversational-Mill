"""Fit a dense polyline with lines and arcs inside a tolerance.

Greedy: from the current point, grow the span as far as one line or one
circular arc (through the span's first, middle and last points) keeps every
point of the span within ``tol``. Span ends are original points, so pieces
join exactly and the result is a continuous chain of exact G1/G2/G3 moves.
"""

from __future__ import annotations

import math

import numpy as np

from convmill.geometry.path import Arc, Line, Path

MAX_R = 1000.0          # inch: flatter than this is a line


def _circle(a, m, b):
    ax, ay = a
    bx, by = m
    cx, cy = b
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-14:
        return None
    sa, sb, sc = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ux = (sa * (by - cy) + sb * (cy - ay) + sc * (ay - by)) / d
    uy = (sa * (cx - bx) + sb * (ax - cx) + sc * (bx - ax)) / d
    return ux, uy, math.hypot(ax - ux, ay - uy)


def _line_ok(p, tol):
    a, b = p[0], p[-1]
    d = b - a
    L = math.hypot(*d)
    if L < 1e-12:
        return bool(np.all(np.hypot(*(p - a).T) <= tol))
    t = np.clip(((p - a) @ d) / (L * L), 0.0, 1.0)
    q = a + t[:, None] * d
    return bool(np.all(np.hypot(*(p - q).T) <= tol))


def _arc_of(p, tol):
    """Arc through p[0], p[mid], p[-1] fitting every point, or None."""
    if len(p) < 3:
        return None
    m = len(p) // 2
    c = _circle(p[0], p[m], p[-1])
    if c is None or c[2] > MAX_R:
        return None
    cx, cy, r = c
    if np.any(np.abs(np.hypot(p[:, 0] - cx, p[:, 1] - cy) - r) > tol):
        return None
    ang = np.unwrap(np.arctan2(p[:, 1] - cy, p[:, 0] - cx))
    steps = np.diff(ang)
    if not (np.all(steps > -1e-12) or np.all(steps < 1e-12)):
        return None                       # doubles back: not one arc
    sweep = ang[-1] - ang[0]
    if abs(sweep) >= 2 * math.pi - 1e-6 or abs(sweep) < 1e-9:
        return None
    return Arc(float(cx), float(cy), float(r), float(ang[0]), float(sweep))


def fit(points, tol: float, core=None) -> Path:
    """Lines and arcs through a dense list of (x, y) points. ``core``: the
    C++ module, which does the same in native code."""
    if core is not None:
        segs = []
        for t in core.fit_polyline(np.asarray(points, dtype=float), tol):
            segs.append(Line(*t[1:]) if t[0] == "L" else Arc(*t[1:]))
        return Path(tuple(segs), False)
    p = _densify(np.asarray(points, dtype=float), max(20 * tol, 0.005))
    keep = np.concatenate([[True], np.hypot(*np.diff(p, axis=0).T) > 1e-9])
    p = p[keep]
    segs = []
    i, n = 0, len(p)
    while i < n - 1:
        best_j, best = i + 1, None
        j = i + 2
        step = 1
        lo_fail = None
        # gallop then bisect on the span end
        while j < n:
            piece = _piece(p[i:j + 1], tol)
            if piece is None:
                lo_fail = j
                break
            best_j, best = j, piece
            step *= 2
            j = i + 1 + step
        if lo_fail is None and j >= n and best_j < n - 1:
            piece = _piece(p[i:n], tol)
            if piece is not None:
                best_j, best, lo_fail = n - 1, piece, None
            else:
                lo_fail = n - 1
        if lo_fail is not None:
            lo, hi = best_j, lo_fail
            while hi - lo > 1:
                mid = (lo + hi) // 2
                piece = _piece(p[i:mid + 1], tol)
                if piece is None:
                    hi = mid
                else:
                    lo, best = mid, piece
            best_j = lo
        if best is None:
            best = Line(p[i][0], p[i][1], p[best_j][0], p[best_j][1])
        segs.append(_snap(best, p[i], p[best_j]))
        i = best_j
    return Path(tuple(segs), False)


def _densify(p, ds):
    """Extra points on long segments, so checking the points checks the
    whole span (a circle through a square's corners must not pass)."""
    out = [p[:1]]
    for a, b in zip(p[:-1], p[1:]):
        n = int(math.ceil(math.dist(a, b) / ds))
        if n > 1:
            t = (np.arange(1, n + 1) / n)[:, None]
            out.append(a + (b - a) * t)
        else:
            out.append(b[None, :])
    return np.vstack(out)


def _piece(span, tol):
    if _line_ok(span, tol):
        return Line(span[0][0], span[0][1], span[-1][0], span[-1][1])
    return _arc_of(span, tol)


def _snap(seg, a, b):
    if isinstance(seg, Line):
        return Line(float(a[0]), float(a[1]), float(b[0]), float(b[1]))
    return seg
