"""Draw the stock outlines of simulation/surface.py with QPainter.

Every Z level is a flat-shaded prism, lowest first: its walls that face the
viewer (far to near), then its top face, then a thin edge line along the
top. Shapes are antialiased vector paths, so pocket walls, bores and the
part's edge stay sharp at any zoom, as in the lathe's section view.
"""

from __future__ import annotations

import math

import numpy as np
from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF

TOP = np.array((196, 204, 214), dtype=np.float64)          # uncut
CUT_EDGE = np.array((120, 170, 220), dtype=np.float64)     # just below the top
DEEP = np.array((214, 120, 40), dtype=np.float64)          # at stock bottom
WALL = np.array((186, 194, 204), dtype=np.float64)         # side walls
EDGE = QColor(22, 26, 32)
XRAY = QColor(150, 205, 255)                               # see-through outlines
XRAY_STEP = 0.03                                           # of the stock height: a real step
LIGHT = np.array((-0.45, 0.55, 0.70))                       # world X, Y, Z, from the operator's left
LIGHT = LIGHT / np.linalg.norm(LIGHT)
SMOOTH_COS = math.cos(math.radians(35))                    # wall shading: same curve
SHADE_STEP = 1.5                                           # wall shade quantum (of 255)
TOP_SHADE = 0.55 + 0.45 * LIGHT[2]


def _poly(xy) -> QPolygonF:
    """QPolygonF filled straight from an (n, 2) float array."""
    n = len(xy)
    poly = QPolygonF(n)
    ptr = poly.data()
    ptr.setsize(16 * n)
    np.frombuffer(ptr, dtype=np.float64).reshape(n, 2)[:] = xy
    return poly


def level_color(z, surf):
    span = max(surf.top - surf.bottom, 1e-9)
    d = min(max((surf.top - z) / span, 0.0), 1.0)
    if d < 1e-4:
        return TOP
    return CUT_EDGE + (DEEP - CUT_EDGE) * d


class Camera:
    """Viewport.project / to_screen for arrays."""

    def __init__(self, width, height, yaw, pitch, scale, pan):
        a, p = math.radians(yaw), math.radians(pitch)
        self.ca, self.sa, self.cp, self.sp = math.cos(a), math.sin(a), math.cos(p), math.sin(p)
        self.w, self.h, self.scale, self.pan = width, height, scale, pan

    def screen(self, xy, z):
        x, y = xy[:, 0], xy[:, 1]
        xr = x * self.ca - y * self.sa
        yr = x * self.sa + y * self.ca
        out = np.empty((len(xy), 2))
        out[:, 0] = self.w / 2 + (xr - self.pan[0]) * self.scale
        out[:, 1] = self.h / 2 - (yr * self.sp + z * self.cp - self.pan[1]) * self.scale
        return out

    def toward_viewer(self):
        """Horizontal world direction pointing at the viewer."""
        return np.array((-self.sa, -self.ca))


def paint(p: QPainter, surf, cam: Camera) -> None:
    """Draw ``surf`` with ``p`` (antialiasing on) through ``cam``."""
    span = max(surf.top - surf.bottom, 1e-9)
    walls = cam.cp > 1e-3
    px = 1.0 / max(cam.scale, 1e-9)                       # one pixel in world units
    lap = 0.75 * px / max(cam.cp, 1e-3)                    # wall overlap hides seams
    view = cam.toward_viewer()
    for lv in surf.levels:
        if not lv.loops:
            continue
        col = level_color(lv.z, surf)
        if walls:
            _walls(p, lv, cam, view, lap)
        face = QPainterPath()
        face.setFillRule(Qt.OddEvenFill)
        scr = [cam.screen(loop, lv.z) for loop in lv.loops]
        for s in scr:
            face.addPolygon(_poly(s))
            face.closeSubpath()
        c = col * TOP_SHADE
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(int(c[0]), int(c[1]), int(c[2]))))
        p.drawPath(face)
        # Edge line: strong where the step is tall on screen, faint on
        # the fine terraces of a slope.
        step = lv.z - lv.below
        step_px = step * cam.scale * cam.cp if walls else step / span * 60
        alpha = int(150 * min(1.0, step_px / 4.0))
        edge = QColor(EDGE)
        edge.setAlpha(alpha)
        pen = QPen(edge, 1.0)
        pen.setCosmetic(True)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        for s in scr:
            p.drawPolygon(_poly(s))


def _wall_geom(lv):
    """Camera-free wall data of one level, all loops end to end, kept on the
    level: points, the next point of each, outward normals, segment lengths
    and smoothed normals for shading (a traced curve's cell-sized wiggles do
    not stripe the wall, sharp corners stay sharp)."""
    g = getattr(lv, "_walls", None)
    if g is not None:
        return g
    sizes = np.array([len(lp) for lp in lv.loops], dtype=np.int64)
    P = np.concatenate(lv.loops) if lv.loops else np.zeros((0, 2))
    start = np.repeat(np.cumsum(sizes) - sizes, sizes)
    size = np.repeat(sizes, sizes)
    q = np.arange(len(P)) - start
    nxt = start + (q + 1) % size
    d = P[nxt] - P
    ln = np.hypot(d[:, 0], d[:, 1])
    u = d / np.maximum(ln, 1e-12)[:, None]
    nrm = np.column_stack([u[:, 1], -u[:, 0]])                 # outward (material on the left)
    ds = np.zeros_like(d)
    for k, w in zip(range(-4, 5), (1, 2, 3, 4, 5, 4, 3, 2, 1)):
        j = start + (q + k) % size
        near = np.sum(u * u[j], axis=1) > SMOOTH_COS
        ds += np.where(near[:, None], w * d[j], 0.0)
    ls = np.maximum(np.hypot(ds[:, 0], ds[:, 1]), 1e-12)
    sn = np.column_stack([ds[:, 1], -ds[:, 0]]) / ls[:, None]
    g = (P, nxt, nrm, ln, sn, q == 0)
    lv._walls = g
    return g


def _walls(p, lv, cam, view, lap) -> None:
    """Viewer-facing walls of one level, far to near. A run of facing
    segments is monotone across the screen, so it is one polygon shaded by
    a horizontal gradient with a flat band per segment."""
    P, nxt, nrm, ln, sn, first = _wall_geom(lv)
    if not len(P):
        return
    facing = (ln > 1e-12) & (nrm @ view > 1e-6)
    if not facing.any():
        return
    right = np.array((cam.ca, -cam.sa))                 # screen right, in world X/Y
    key = view * 0.55 - right * 0.835                    # light from the viewer's front left
    shade = 0.36 + 0.40 * np.clip(sn @ key, 0.0, 1.0) + 0.08 * np.clip(sn @ view, 0.0, 1.0)
    level = np.clip(np.round(shade * 255 / SHADE_STEP), 0, None).astype(np.int64)
    top = cam.screen(P, lv.z)
    bot = cam.screen(P, lv.below - lap)
    depth = P @ view
    begin = facing & (first | ~np.r_[False, facing[:-1]])
    stop = facing & (np.r_[first[1:], True] | ~np.r_[facing[1:], False])
    runs = []
    for a, b in zip(np.flatnonzero(begin).tolist(), (np.flatnonzero(stop) + 1).tolist()):
        idx = np.r_[np.arange(a, b), nxt[b - 1]]
        runs.append((float(depth[a:b].mean()), a, b, idx))
    runs.sort(key=lambda r: r[0])                    # farthest from the viewer first
    for _, a, b, idx in runs:
        tp, bt = top[idx], bot[idx[::-1]]
        xs = tp[:, 0]
        x0, x1 = float(xs.min()), float(xs.max())
        lev = level[a:b]
        if x1 - x0 < 0.5 or lev.min() == lev.max():
            brush = QBrush(_wall_color(int(lev[len(lev) // 2])))
        else:
            gr = QLinearGradient(QPointF(x0, 0.0), QPointF(x1, 0.0))
            ts = (xs - x0) / (x1 - x0)
            ta, tb = np.minimum(ts[:-1], ts[1:]), np.maximum(ts[:-1], ts[1:])
            change = np.r_[True, lev[1:] != lev[:-1]] | np.r_[lev[:-1] != lev[1:], True]
            for i in np.flatnonzero(change & (tb - ta > 1e-6)).tolist():
                c = _wall_color(int(lev[i]))
                gr.setColorAt(min(max(float(ta[i]) + 1e-6, 0.0), 1.0), c)
                gr.setColorAt(min(max(float(tb[i]) - 1e-6, 0.0), 1.0), c)
            brush = QBrush(gr)
        pen = QPen(brush, 1.0)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(brush)
        p.drawPolygon(_poly(np.vstack([tp, bt])))


_WALL_COLORS = {}


def _wall_color(level: int) -> QColor:
    c = _WALL_COLORS.get(level)
    if c is None:
        v = np.clip(WALL * level * SHADE_STEP / 255.0, 0, 255).astype(int)
        c = _WALL_COLORS[level] = QColor(int(v[0]), int(v[1]), int(v[2]))
    return c


def xray(p: QPainter, surf, cam: Camera, strength: float) -> None:
    """See-through aid: the outlines of every real step (floors, hole
    rims and bottoms, the stock's edge) drawn over the stock, stronger as
    the stock gets more transparent, so holes and floors hidden behind
    material can be judged."""
    if surf is None or surf.empty or strength <= 0:
        return
    span = max(surf.top - surf.bottom, 1e-9)
    col = QColor(XRAY)
    col.setAlpha(int(40 + 170 * min(max(strength, 0.0), 1.0)))
    pen = QPen(col, 1.0)
    pen.setCosmetic(True)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    for lv in surf.levels:
        if not lv.loops or (lv.z - lv.below) / span < XRAY_STEP:
            continue
        for loop in lv.loops:
            p.drawPolygon(_poly(cam.screen(loop, lv.z)))
            if cam.cp > 1e-3:
                p.drawPolygon(_poly(cam.screen(loop, lv.below)))


def image(surf, width, height, yaw, pitch, scale, pan, dpr=1.0) -> QImage:
    """The stock seen from the viewport camera, on a transparent image at
    the screen's device pixel ratio."""
    dpr = max(float(dpr), 1.0)
    w, h = max(int(round(width * dpr)), 1), max(int(round(height * dpr)), 1)
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    if surf is not None and not surf.empty:
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        paint(p, surf, Camera(w, h, yaw, pitch, scale * dpr, pan))
        p.end()
    img.setDevicePixelRatio(dpr)
    return img
