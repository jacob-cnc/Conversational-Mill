"""Picture choosers: pick an option by clicking a small drawing of it.

Used where a word is easy to misread and a picture is not: which side of a
line or shape the tool runs on, pocket or boss, and whether a shape in a
pocket is the boundary or a piece to keep. Like the arc chooser, every
option is drawn and the operator clicks the one they mean.

Drawings share one vocabulary: the geometry is a light solid line, the tool
centre path is the accent colour, dashed, with the tool as a circle on it,
material that gets cut is hatched, and a travel arrow shows the drawn
direction of an open line.
"""

from __future__ import annotations

import math

from PyQt5.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import QHBoxLayout, QToolButton, QWidget

from convmill.gui import style

W, H = 74, 58          # picture size


def _geom(p):
    p.setPen(QPen(QColor(style.TEXT), 1.6))
    p.setBrush(Qt.NoBrush)


def _path(p):
    p.setPen(QPen(QColor(style.ACCENT), 1.6, Qt.DashLine))
    p.setBrush(Qt.NoBrush)


def _tool(p, x, y, r=6):
    p.setPen(QPen(QColor(style.ACCENT), 1.4))
    p.setBrush(QColor(style.ACCENT_DIM))
    p.drawEllipse(QPointF(x, y), r, r)


def _hatch(p, path: QPainterPath):
    p.save()
    p.setClipPath(path)
    p.setPen(QPen(QColor(style.WARN), 1))
    for k in range(-H, W + H, 6):
        p.drawLine(QPointF(k, 0), QPointF(k + H, H))
    p.restore()


def _arrow(p, x0, y, x1):
    p.setPen(QPen(QColor(style.TEXT), 1.6))
    p.drawLine(QPointF(x0, y), QPointF(x1, y))
    p.drawLine(QPointF(x1, y), QPointF(x1 - 6, y - 4))
    p.drawLine(QPointF(x1, y), QPointF(x1 - 6, y + 4))


# -- the drawings ---------------------------------------------------------
def line_side(side):
    def draw(p):
        y = H / 2 + 4
        off = {"left": -9, "on": 0, "right": 9}[side]      # left of travel is up
        _path(p)
        p.drawLine(QPointF(10, y + off), QPointF(W - 10, y + off))
        _arrow(p, 10, y, W - 10)
        _tool(p, W / 2, y + off)
        p.setPen(QColor(style.MUTED))
        p.drawText(QRectF(0, y - 26, 12, 14), Qt.AlignCenter, "1")
        p.drawText(QRectF(0, y + 10, 12, 14), Qt.AlignCenter, "2")
    return draw


def shape_side(side):
    def draw(p):
        r = QRectF(22, 15, 30, 28)
        _geom(p)
        p.drawRect(r)
        d = {"outside": 8, "on": 0, "inside": -7}[side]
        _path(p)
        q = r.adjusted(-d, -d, d, d)
        p.drawRoundedRect(q, max(d, 0), max(d, 0))
        _tool(p, q.right(), q.center().y(), 5)
    return draw


def pocket_mode(mode):
    def draw(p):
        outer = QRectF(10, 8, W - 20, H - 16)
        c = QPointF(W / 2, H / 2)
        inner = QPainterPath()
        inner.addEllipse(c, 11, 11)
        if mode == "pocket":
            region = QPainterPath()
            region.addRect(outer)
            _hatch(p, region)
            _geom(p)
            p.drawRect(outer)
        else:                                      # boss: the shape stands, around it is cut
            region = QPainterPath()
            region.addRect(outer)
            region = region.subtracted(inner)
            _hatch(p, region)
            p.setPen(QPen(QColor(style.MUTED), 1, Qt.DashLine))
            p.drawRect(outer)
            p.setPen(QPen(QColor(style.TEXT), 1.6))
            p.setBrush(QColor(style.PANEL if hasattr(style, "PANEL") else style.BG))
            p.drawPath(inner)
    return draw


def role(kind):
    def draw(p):
        outer = QRectF(10, 8, W - 20, H - 16)
        c = QPointF(W / 2, H / 2)
        inner = QPainterPath()
        inner.addEllipse(c, 11, 11)
        region = QPainterPath()
        region.addRect(outer)
        if kind == "keep":
            region = region.subtracted(inner)
        _hatch(p, region)
        _geom(p)
        p.drawRect(outer)
        p.setPen(QPen(QColor(style.ACCENT), 2.4))      # the shape this choice is about
        p.setBrush(Qt.NoBrush)
        if kind == "boundary":
            p.drawRect(outer)
        else:
            p.drawPath(inner)
    return draw


def auto_role(p):
    outer = QRectF(10, 8, W - 20, H - 16)
    region = QPainterPath()
    region.addRect(outer)
    inner = QPainterPath()
    inner.addEllipse(QPointF(W / 2, H / 2), 11, 11)
    _hatch(p, region.subtracted(inner))
    p.setPen(QPen(QColor(style.MUTED), 1.6, Qt.DotLine))
    p.setBrush(Qt.NoBrush)
    p.drawRect(outer)
    p.drawPath(inner)


# option sets: (value, caption, drawing) ------------------------------------
# Side 1 is left of the drawn direction, side 2 right of it; the preview
# marks the same 1 and 2 beside the line while the operation is selected.
LINE_SIDES = [("left", "Side 1", line_side("left")), ("on", "Center", line_side("on")),
              ("right", "Side 2", line_side("right"))]
SHAPE_SIDES = [("outside", "Outside", shape_side("outside")),
               ("on", "Center", shape_side("on")), ("inside", "Inside", shape_side("inside"))]
POCKET_MODES = [("pocket", "Pocket", pocket_mode("pocket")), ("boss", "Boss", pocket_mode("boss"))]
ROLES = [("", "Auto", auto_role), ("boundary", "Boundary", role("boundary")),
         ("keep", "Keep", role("keep"))]


class _Pic(QToolButton):
    def __init__(self, value, caption, draw, scale=1.0, parent=None):
        super().__init__(parent)
        self.value, self.caption, self.draw, self.k = value, caption, draw, scale
        self.setCheckable(True)
        self.setFixedSize(QSize(int(W * scale) + 8, int(H * scale) + 24))
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        p.setPen(QPen(QColor(style.ACCENT if on else style.GRID), 2 if on else 1))
        p.setBrush(QColor(style.ACCENT_DIM).darker(250) if on else QColor(style.BG))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)
        p.save()
        p.translate(4, 4)
        p.scale(self.k, self.k)
        p.setClipRect(QRectF(0, 0, W, H))
        self.draw(p)
        p.restore()
        p.setPen(QColor(style.TEXT if on else style.MUTED))
        p.drawText(QRectF(0, H * self.k + 4, self.width(), 18), Qt.AlignCenter, self.caption)


class PictureChoice(QWidget):
    """A row of drawn options; ``chosen(value)`` when one is clicked."""
    chosen = pyqtSignal(str)

    def __init__(self, options, value, parent=None, scale=1.3):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.buttons = []
        for v, caption, draw in options:
            b = _Pic(v, caption, draw, scale)
            b.setChecked(v == value)
            b.setProperty("inspectKey", f"pick_{v or 'auto'}")
            b.clicked.connect(lambda _=False, v=v: self._click(v))
            lay.addWidget(b)
            self.buttons.append(b)
        lay.addStretch(1)
        self.value = value

    def _click(self, v):
        for b in self.buttons:
            b.setChecked(b.value == v)
        if v != self.value:
            self.value = v
            self.chosen.emit(v)


def side_options(open_chain: bool, closed_shape: bool) -> list:
    """Profile sides that fit the operation's geometry (both when mixed)."""
    if open_chain and not closed_shape:
        return LINE_SIDES
    if closed_shape and not open_chain:
        return SHAPE_SIDES
    return SHAPE_SIDES + [o for o in LINE_SIDES if o[0] != "on"]


__all__ = ["PictureChoice", "side_options", "POCKET_MODES", "ROLES", "math"]
