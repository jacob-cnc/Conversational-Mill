"""The shared viewport: live geometry plus planned toolpaths.

One orthographic camera with yaw and pitch covers top, front and isometric
views. Left drag pans, right drag orbits, the wheel zooms about the cursor,
double click fits. Drawing uses QPainter only (no OpenGL), which keeps the
Windows bundle small and works on the Debian controller without GL drivers.
"""

from __future__ import annotations

import math

from PyQt5.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import QWidget

from convmill.geometry.features import GeometryIncomplete, outline_of, points_of
from convmill.geometry.pattern import base_id

from convmill.gui import style

SNAP_PX = 12.0
VIEWS = {"top": (0.0, 90.0), "front": (0.0, 0.0), "iso": (-35.0, 32.0)}
LEGEND = (("rapid", "Rapid"), ("cut", "Cut"), ("plunge", "Plunge"), ("ramp", "Entry"),
          ("lead", "Lead"), ("wall_finish", "Wall finish"), ("floor_finish", "Floor finish"))


class Viewport(QWidget):
    hovered = pyqtSignal(float, float)        # world X, Y (top view only)
    pickedFeature = pyqtSignal(str)
    regionPicked = pyqtSignal(float, float, float, float)   # Shift+drag box, top view
    featuresBoxed = pyqtSignal(list)                         # Ctrl+drag window/crossing
    pointPicked = pyqtSignal(float, float, str)   # pick mode: world X, Y, snap label ("" = free)
    pickCancelled = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(400, 300)
        self.features = []
        self.strokes = {}                # op id -> [Stroke]
        self.selected_ops = set()
        self.selected_features = set()
        self.scope_label = ""
        self.yaw, self.pitch = VIEWS["top"]
        self.scale = 120.0
        self.pan = (0.0, 0.0)
        self._drag = None
        self._fitted = False
        self.units = "inch"
        self.show_rapids = True
        self.material = None              # (QImage, x0, y0, x1, y1) drawn under the top view
        self._box = None                  # Shift+drag region in world X/Y (top view)
        self._sel = None                  # Ctrl+drag selection box, screen points
        self.snaps = None                 # pick mode: [(label, x, y)] or None
        self._snap_hot = None             # snap under the cursor
        self.sketch = []                  # preview polylines [(points, kind)] kind: main/alt/mark
        self.side_hint = []               # selected op: [(points, closed, side)] (top view)

    # -- data ------------------------------------------------------------
    def set_content(self, features, strokes, selected_ops=(), selected_features=(), scope=""):
        self.features = list(features)
        self.strokes = dict(strokes)
        self.selected_ops = set(selected_ops)
        self.selected_features = set(selected_features)
        self.scope_label = scope
        if not self._fitted and (self.features or self.strokes):
            self.fit()
            self._fitted = True
        self.update()

    def set_material(self, image: "QImage | None", extent=None) -> None:
        self.material = (image, *extent) if image is not None else None
        self.update()

    def set_view(self, name: str) -> None:
        self.yaw, self.pitch = VIEWS[name]
        self.fit()

    @property
    def view_name(self) -> str:
        for k, v in VIEWS.items():
            if (self.yaw, self.pitch) == v:
                return k
        return "orbit"

    # -- projection ------------------------------------------------------
    def project(self, x, y, z):
        a, p = math.radians(self.yaw), math.radians(self.pitch)
        xr = x * math.cos(a) - y * math.sin(a)
        yr = x * math.sin(a) + y * math.cos(a)
        return xr, yr * math.sin(p) + z * math.cos(p)

    def to_screen(self, u, v) -> QPointF:
        return QPointF(self.width() / 2 + (u - self.pan[0]) * self.scale,
                       self.height() / 2 - (v - self.pan[1]) * self.scale)

    def pt(self, x, y, z=0.0) -> QPointF:
        return self.to_screen(*self.project(x, y, z))

    def _all_points(self):
        for f in self.features:
            try:
                lines = outline_of(f)
                if lines is not None:
                    for line in lines:
                        for x, y in line:
                            yield (x, y, 0.0)
                else:
                    for x, y in points_of(f):
                        yield (x, y, 0.0)
            except (GeometryIncomplete, ArithmeticError, TypeError, ValueError):
                continue                       # drawn once its values make sense
        for strokes in self.strokes.values():
            for s in strokes:
                if s.kind == "rapid":
                    continue
                for p in s.points[:: max(1, len(s.points) // 16)] + s.points[-1:]:
                    yield p

    def fit(self) -> None:
        pts = [self.project(*p) for p in self._all_points()]
        if not pts:
            self.pan, self.scale = (0.0, 0.0), 120.0
            self.update()
            return
        us, vs = [p[0] for p in pts], [p[1] for p in pts]
        w, h = max(max(us) - min(us), 0.2), max(max(vs) - min(vs), 0.2)
        self.pan = ((max(us) + min(us)) / 2, (max(vs) + min(vs)) / 2)
        self.scale = 0.82 * min(self.width() / w, self.height() / h)
        self.update()

    # -- painting --------------------------------------------------------
    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(style.BG))
        if self.view_name == "top":
            self._grid(p)
            if self.material is not None:
                img, x0, y0, x1, y1 = self.material
                a, b = self.pt(x0, y1), self.pt(x1, y0)
                p.drawImage(QRectF(a, b), img)
        self._axes(p)
        self._geometry(p)
        box = self._box
        if box is not None:
            p.setPen(QPen(QColor(style.ACCENT), 1, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(self.pt(*box[0]), self.pt(*box[1])).normalized())
        if self._sel is not None:
            a, b = self._sel
            crossing = b.x() < a.x()
            p.setPen(QPen(QColor(style.WARN if crossing else style.ACCENT), 1,
                          Qt.DashLine if crossing else Qt.SolidLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(QPointF(a), QPointF(b)).normalized())
        self._paths(p)
        self._side_hint(p)
        self._sketch(p)
        self._overlay(p)
        p.end()

    # -- point picking and drawing preview (Geometry > Line / Arc) ---------
    def start_pick(self, snaps) -> None:
        """Next left click in the top view picks a point: the nearest snap
        within SNAP_PX, else the clicked position. Esc cancels."""
        self.snaps = list(snaps)
        self._snap_hot = None
        if self.view_name != "top":
            self.set_view("top")
        self.setCursor(Qt.CrossCursor)
        self.setFocus()
        self.update()

    def stop_pick(self) -> None:
        self.snaps = None
        self._snap_hot = None
        self.unsetCursor()
        self.update()

    def set_side_hint(self, items) -> None:
        """Show which side the selected operation cuts: a shaded band on
        that side of each shape, the drawn direction, and 1 / 2 beside open
        lines (matching the Side 1 / Side 2 pictures)."""
        self.side_hint = list(items)
        self.update()

    def _side_hint(self, p: QPainter) -> None:
        if not self.side_hint or self.view_name != "top":
            return
        band = 9.0                                   # px each side
        for pts, closed, side in self.side_hint:
            q = [self.pt(x, y) for x, y in pts]
            q = [a for i, a in enumerate(q) if i == 0 or (a - q[i - 1]).manhattanLength() > 0.5]
            if len(q) < 2:
                continue
            if closed:
                area = sum(a.x() * b.y() - b.x() * a.y() for a, b in zip(q, q[1:] + q[:1]))
                if area > 0:                         # screen y is down: make it CCW on screen
                    q = q[::-1]
                k = {"outside": 1, "inside": -1}.get(side, 0)
            else:
                k = {"left": -1, "right": 1}.get(side, 0)   # screen normal points right
            if side is not None:                     # a toolpath's side: shaded band
                off = _offset_screen(q, k * band / 2 if k else 0.0, closed)
                col = QColor(style.ACCENT)
                col.setAlpha(90)
                pen = QPen(col, band if k else band * 1.2, Qt.SolidLine, Qt.FlatCap,
                           Qt.RoundJoin)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawPolyline(QPolygonF(off + (off[:1] if closed else [])))
            else:                                    # a contour alone: start and end
                p.setPen(Qt.NoPen)
                for pt, colr in ((q[0], "#4caf50"), (q[-1], "#e05555")):
                    if closed and colr == "#e05555":
                        continue
                    p.setBrush(QColor(colr))
                    p.drawEllipse(pt, 5, 5)
            # drawn direction: an arrow halfway along the path
            m, d = _halfway(q)
            L = math.hypot(d.x(), d.y()) or 1.0
            ux, uy = d.x() / L, d.y() / L
            nx, ny = -uy, ux                         # screen right of travel (y down)
            p.setPen(QPen(QColor(style.TEXT), 2))
            tip = m + QPointF(ux * 8, uy * 8)
            for s_ in (1, -1):
                p.drawLine(tip, tip + QPointF(-ux * 8 + s_ * nx * 5, -uy * 8 + s_ * ny * 5))
            if not closed and side is not None:
                f = QFont(self.font())
                f.setBold(True)
                p.setFont(f)
                for label, sgn, chosen in (("1", -1, side == "left"), ("2", 1, side == "right")):
                    c = m + QPointF(nx * 22 * sgn, ny * 22 * sgn)
                    p.setPen(QPen(QColor(style.ACCENT if chosen else style.MUTED), 1.5))
                    p.setBrush(QColor(style.ACCENT_DIM) if chosen else QColor(style.BG))
                    p.drawEllipse(c, 9, 9)
                    p.setPen(QColor(style.TEXT))
                    p.drawText(QRectF(c.x() - 9, c.y() - 9, 18, 18), Qt.AlignCenter, label)
                p.setBrush(Qt.NoBrush)

    def set_sketch(self, items) -> None:
        self.sketch = list(items)
        self.update()

    def _snap_at(self, pos):
        best, bd = None, SNAP_PX
        for snap in self.snaps or ():
            q = self.pt(snap[1], snap[2])
            d = math.hypot(q.x() - pos.x(), q.y() - pos.y())
            if d <= bd:
                best, bd = snap, d
        return best

    def _sketch(self, p: QPainter) -> None:
        for pts, kind in self.sketch:
            if kind == "mark":
                c = self.pt(*pts[0])
                p.setPen(QPen(QColor(style.ACCENT), 1.5))
                p.drawLine(c + QPointF(-6, -6), c + QPointF(6, 6))
                p.drawLine(c + QPointF(-6, 6), c + QPointF(6, -6))
                continue
            pen = QPen(QColor(style.ACCENT if kind == "main" else style.MUTED),
                       2.2 if kind == "main" else 1, Qt.SolidLine if kind == "main" else Qt.DashLine)
            p.setPen(pen)
            p.drawPolyline(QPolygonF([self.pt(x, y) for x, y in pts]))
            if kind == "main" and len(pts) > 1:       # green start, red end
                for (x, y), col in ((pts[0], "#4caf50"), (pts[-1], "#e05555")):
                    p.setBrush(QColor(col))
                    p.drawEllipse(self.pt(x, y), 3.5, 3.5)
                p.setBrush(Qt.NoBrush)
        if self.snaps is None:
            return
        p.setPen(QPen(QColor(style.WARN), 1.2))
        p.setBrush(Qt.NoBrush)
        for _, x, y in self.snaps:
            c = self.pt(x, y)
            p.drawPolygon(QPolygonF([c + QPointF(0, -4), c + QPointF(4, 0), c + QPointF(0, 4),
                                     c + QPointF(-4, 0)]))
        hot = self._snap_hot
        if hot is not None:
            c = self.pt(hot[1], hot[2])
            p.setPen(QPen(QColor(style.ACCENT), 2))
            p.drawRect(QRectF(c.x() - 6, c.y() - 6, 12, 12))
            p.drawText(QRectF(c.x() + 9, c.y() - 20, 320, 16), Qt.AlignLeft, hot[0])
        p.setPen(QColor(style.ACCENT))
        p.drawText(QRectF(12, 44, 700, 18), Qt.AlignLeft,
                   "Click a point (snaps to marked points) or Esc to cancel")

    def _grid(self, p: QPainter) -> None:
        step = _nice_step(60 / max(self.scale, 1e-6))
        u0 = self.pan[0] - self.width() / 2 / self.scale
        u1 = self.pan[0] + self.width() / 2 / self.scale
        v0 = self.pan[1] - self.height() / 2 / self.scale
        v1 = self.pan[1] + self.height() / 2 / self.scale
        p.setPen(QPen(QColor(style.GRID), 1))
        k = math.floor(u0 / step)
        while k * step <= u1:
            a = self.to_screen(k * step, v0)
            p.drawLine(QPointF(a.x(), 0), QPointF(a.x(), self.height()))
            k += 1
        k = math.floor(v0 / step)
        while k * step <= v1:
            a = self.to_screen(u0, k * step)
            p.drawLine(QPointF(0, a.y()), QPointF(self.width(), a.y()))
            k += 1

    def _axes(self, p: QPainter) -> None:
        o = self.pt(0, 0, 0)
        L = 50 / self.scale
        for (x, y, z), col in (((L, 0, 0), style.AXIS_X), ((0, L, 0), style.AXIS_Y),
                               ((0, 0, L), style.ACCENT)):
            e = self.pt(x, y, z)
            if (e - o).manhattanLength() < 2:
                continue
            p.setPen(QPen(QColor(col), 2))
            p.drawLine(o, e)

    def _geometry(self, p: QPainter) -> None:
        for f in self.features:
            sel = f.id in self.selected_features or base_id(f.id) in self.selected_features
            pen = QPen(QColor(style.GEOMETRY_SEL if sel else style.GEOMETRY), 2 if sel else 1.2)
            if not sel:
                pen.setColor(QColor(207, 214, 221, 150))
            p.setPen(pen)
            try:
                lines = outline_of(f, 0.002)
                if lines is not None:
                    for pts in lines:
                        p.drawPolyline(QPolygonF([self.pt(x, y) for x, y in pts]))
                else:
                    for x, y in points_of(f):
                        c = self.pt(x, y)
                        p.drawEllipse(c, 4, 4)
                        p.drawLine(c + QPointF(-7, 0), c + QPointF(7, 0))
                        p.drawLine(c + QPointF(0, -7), c + QPointF(0, 7))
            except (GeometryIncomplete, ArithmeticError, TypeError, ValueError):
                continue                       # drawn once its values make sense

    def _paths(self, p: QPainter) -> None:
        any_sel = bool(self.selected_ops)
        order = sorted(self.strokes, key=lambda k: k in self.selected_ops)
        for oid in order:
            focus = not any_sel or oid in self.selected_ops
            for s in self.strokes[oid]:
                if s.kind == "rapid" and not self.show_rapids:
                    continue
                col = QColor(style.PATH.get(s.kind, style.PATH["cut"]))
                if not focus:
                    col = _mix(col, QColor(style.BG), 0.28)
                width = 1.0 if s.kind == "rapid" else (1.8 if focus else 1.0)
                pen = QPen(col, width)
                if s.kind == "rapid":
                    pen.setStyle(Qt.DashLine)
                p.setPen(pen)
                p.drawPolyline(QPolygonF([self.pt(*q) for q in s.points]))

    def _overlay(self, p: QPainter) -> None:
        f = QFont(self.font())
        f.setPointSizeF(9)
        p.setFont(f)
        p.setPen(QColor(style.MUTED))
        view = {"top": "Top (XY)", "front": "Front (XZ)", "iso": "Isometric"}.get(
            self.view_name, "Orbit")
        p.drawText(QRectF(12, 8, 600, 18), Qt.AlignLeft,
                   f"{view}   {self.scope_label}".rstrip())
        p.drawText(QRectF(12, 26, 600, 18), Qt.AlignLeft,
                   "Planned path. The mill's LinuxCNC review checks the posted program.")
        x, y = 12, self.height() - 22
        for key, label in LEGEND:
            p.setPen(QPen(QColor(style.PATH[key]), 3, Qt.DashLine if key == "rapid" else Qt.SolidLine))
            p.drawLine(QPointF(x, y + 7), QPointF(x + 18, y + 7))
            p.setPen(QColor(style.MUTED))
            p.drawText(QRectF(x + 22, y, 90, 16), Qt.AlignLeft | Qt.AlignVCenter, label)
            x += 22 + p.fontMetrics().horizontalAdvance(label) + 16
        # scale bar
        step = _nice_step(100 / max(self.scale, 1e-6))
        px = step * self.scale
        bx, by = self.width() - 20 - px, self.height() - 16
        p.setPen(QPen(QColor(style.MUTED), 2))
        p.drawLine(QPointF(bx, by), QPointF(bx + px, by))
        txt = f"{step * 25.4:g} mm" if self.units == "mm" else f"{step:g} in"
        p.drawText(QRectF(bx, by - 18, px, 16), Qt.AlignCenter, txt)

    # -- interaction -----------------------------------------------------
    def wheelEvent(self, e):
        factor = 1.0015 ** e.angleDelta().y()
        pos = e.pos()
        u = self.pan[0] + (pos.x() - self.width() / 2) / self.scale
        v = self.pan[1] - (pos.y() - self.height() / 2) / self.scale
        self.scale = max(2.0, min(self.scale * factor, 200000.0))
        self.pan = (u - (pos.x() - self.width() / 2) / self.scale,
                    v + (pos.y() - self.height() / 2) / self.scale)
        self.update()

    def _world(self, pos) -> tuple:
        return (self.pan[0] + (pos.x() - self.width() / 2) / self.scale,
                self.pan[1] - (pos.y() - self.height() / 2) / self.scale)

    def mousePressEvent(self, e):
        if self.snaps is not None and e.button() == Qt.LeftButton:
            snap = self._snap_at(e.pos())
            x, y = (snap[1], snap[2]) if snap else self._world(e.pos())
            self.stop_pick()
            self.pointPicked.emit(x, y, snap[0] if snap else "")
            return
        if e.button() == Qt.LeftButton and e.modifiers() & Qt.ControlModifier:
            self._sel = (e.pos(), e.pos())
            self._drag = None
            return
        if (self.view_name == "top" and e.button() == Qt.LeftButton
                and e.modifiers() & Qt.ShiftModifier):
            w = self._world(e.pos())
            self._box = (w, w)
            self._drag = None
            return
        self._drag = (e.button(), e.pos(), self.pan, self.yaw, self.pitch)

    def mouseMoveEvent(self, e):
        if self._sel is not None:
            self._sel = (self._sel[0], e.pos())
            self.update()
            return
        if self._box is not None:
            self._box = (self._box[0], self._world(e.pos()))
            self.update()
            return
        if self.snaps is not None:
            hot = self._snap_at(e.pos())
            if hot != self._snap_hot:
                self._snap_hot = hot
                self.update()
        if self._drag is None:
            if self.view_name == "top":
                u = self.pan[0] + (e.x() - self.width() / 2) / self.scale
                v = self.pan[1] - (e.y() - self.height() / 2) / self.scale
                self.hovered.emit(u, v)
            return
        button, start, pan, yaw, pitch = self._drag
        d = e.pos() - start
        if button == Qt.RightButton:
            self.yaw = yaw - d.x() * 0.4
            self.pitch = max(-5.0, min(90.0, pitch + d.y() * 0.4))
        else:
            self.pan = (pan[0] - d.x() / self.scale, pan[1] + d.y() / self.scale)
        self.update()

    def mouseReleaseEvent(self, e):
        if self._sel is not None:
            a, b = self._sel
            self._sel = None
            self.update()
            if abs(b.x() - a.x()) > 3 and abs(b.y() - a.y()) > 3:
                self.featuresBoxed.emit(self._boxed(a, b))
            return
        box = self._box
        if box is not None:
            self._box = None
            self.update()
            (ax, ay), (bx, by) = box
            if abs(bx - ax) * self.scale > 3 and abs(by - ay) * self.scale > 3:
                self.regionPicked.emit(ax, ay, bx, by)
            return
        moved = self._drag and (e.pos() - self._drag[1]).manhattanLength() > 3
        self._drag = None
        if not moved and e.button() == Qt.LeftButton:
            hits = self._hits(e.pos())
            if len(hits) == 1:
                self.pickedFeature.emit(hits[0][0])
            elif hits:                             # stacked: let the operator choose
                from PyQt5.QtWidgets import QMenu
                menu = QMenu(self)
                menu.setProperty("inspectKey", "pick_chooser")
                for fid, name in hits:
                    menu.addAction(name, lambda f=fid: self.pickedFeature.emit(f))
                menu.popup(self.mapToGlobal(e.pos()))

    def mouseDoubleClickEvent(self, _e):
        self.fit()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.snaps is not None:
            self.stop_pick()
            self.pickCancelled.emit()
            return
        key = {Qt.Key_T: "top", Qt.Key_F: "front", Qt.Key_I: "iso"}.get(e.key())
        if key:
            self.set_view(key)
        else:
            super().keyPressEvent(e)

    def _screen_points(self, f) -> list:
        try:
            lines = outline_of(f)
            pts = [q for line in lines for q in line] if lines is not None else points_of(f)
        except (GeometryIncomplete, ArithmeticError, TypeError, ValueError):
            return []
        return [self.pt(x, y) for x, y in pts]

    def _names(self) -> dict:
        names = {}
        for f in self.features:
            b = base_id(f.id)
            if f.id == b or b not in names:
                names[b] = f.name.split(" #")[0] if f.id != b else f.name
        return names

    def _hits(self, pos, radius: float = 9.0) -> list:
        """[(base feature id, name)] within ``radius`` pixels, nearest first."""
        best = {}
        for f in self.features:
            for q in self._screen_points(f):
                d = math.hypot(q.x() - pos.x(), q.y() - pos.y())
                if d < radius and d < best.get(base_id(f.id), radius):
                    best[base_id(f.id)] = d
        names = self._names()
        return [(fid, names.get(fid, fid)) for fid in sorted(best, key=best.get)]

    def _pick(self, pos):
        hits = self._hits(pos)
        return hits[0][0] if hits else None

    def _boxed(self, a, b) -> list:
        """Window (dragged left to right): features wholly inside. Crossing
        (right to left): features with any part inside."""
        rect = QRectF(QPointF(a), QPointF(b)).normalized()
        crossing = b.x() < a.x()
        out = []
        for f in self.features:
            pts = self._screen_points(f)
            if not pts:
                continue
            inside = [rect.contains(q) for q in pts]
            if (any(inside) if crossing else all(inside)):
                fid = base_id(f.id)
                if fid not in out:
                    out.append(fid)
        return out


def _halfway(q):
    """The point halfway along a screen polyline and the travel there."""
    lens = [math.hypot((b - a).x(), (b - a).y()) for a, b in zip(q, q[1:])]
    goal, run = sum(lens) / 2, 0.0
    for (a, b), L in zip(zip(q, q[1:]), lens):
        if run + L >= goal and L > 0:
            t = (goal - run) / L
            return a + (b - a) * t, b - a
        run += L
    return q[-1], q[-1] - q[-2]


def _offset_screen(q, d, closed):
    """Shift a screen polyline ``d`` px to the right of travel (mitred)."""
    if abs(d) < 1e-9:
        return q
    n = len(q)
    out = []
    for i in range(n):
        dirs = []
        for a, b in ((q[i - 1], q[i]) if (i > 0 or closed) else (None, None),
                     (q[i], q[(i + 1) % n]) if (i < n - 1 or closed) else (None, None)):
            if a is None:
                continue
            v = b - a
            L = math.hypot(v.x(), v.y())
            if L > 1e-9:
                dirs.append((v.x() / L, v.y() / L))
        if not dirs:
            out.append(q[i])
            continue
        tx, ty = sum(x for x, _ in dirs), sum(y for _, y in dirs)
        L = math.hypot(tx, ty) or 1.0
        tx, ty = tx / L, ty / L
        nx, ny = -ty, tx                       # right of travel on screen (y down)
        cos_half = max(0.35, nx * -dirs[0][1] + ny * dirs[0][0]) if len(dirs) > 1 else 1.0
        out.append(q[i] + QPointF(nx * d / cos_half, ny * d / cos_half))
    return out


def _nice_step(raw: float) -> float:
    if raw <= 0:
        return 1.0
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    """Opaque blend (overlapping passes must not add up to full brightness)."""
    return QColor(int(a.red() * t + b.red() * (1 - t)), int(a.green() * t + b.green() * (1 - t)),
                  int(a.blue() * t + b.blue() * (1 - t)))
