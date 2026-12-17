"""Geometry > Line / Arc: draw single lines and arcs by numbers or by picking.

Every point can be typed (X, Y), chosen from a list of existing points
(feature points, centres, contour ends, arc centres) or picked in the view,
where the click snaps to the nearest marked point. The dialog stays open
beside the view: Add puts the segment in the job (one undo step) and the
next segment continues from its end, so a chain of lines and arcs builds up
as one open contour that profiles can cut on, left or right of it.

Arcs follow the rule of the lathe GUI's arc entry: where the numbers allow
more than one arc (end points plus a radius), all of them are drawn and the
operator clicks the one they mean; the dialog never guesses. The maths is
in geometry/sketch.py.
"""

from __future__ import annotations

import math

from PyQt5.QtCore import QPointF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import (QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel,
                             QLineEdit, QPushButton, QVBoxLayout, QWidget)

from convmill.core.units import LENGTH, from_display, suffix, to_display
from convmill.geometry import sketch as K
from convmill.geometry.path import Arc
from convmill.gui import style

LINE_MODES = (("ends", "Start and end"), ("polar", "Start, length and angle"))
ARC_MODES = (("center", "Start, end and centre"), ("radius", "Start, end and radius"),
             ("three", "Three points (start, on arc, end)"),
             ("angles", "Centre, radius, start and end angle"),
             ("tangent", "Tangent to the previous segment, to an end point"))
NEW = "__new__"


def _num(text: str):
    text = text.strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        raise K.SketchError(f"'{text}' is not a number") from None


class PointRow(QWidget):
    """X and Y boxes, a list of existing points and a Pick button."""
    changed = pyqtSignal()
    pickRequested = pyqtSignal(object)

    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self.setProperty("inspectKey", f"sketch_point_{key}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.x, self.y = QLineEdit(), QLineEdit()
        for w, ph in ((self.x, "X"), (self.y, "Y")):
            w.setPlaceholderText(ph)
            w.setMinimumWidth(90)
            w.setMaximumWidth(120)
            w.textEdited.connect(lambda _t: self.changed.emit())
            lay.addWidget(w)
        self.snap = QComboBox()
        self.snap.setMinimumWidth(170)
        self.snap.setToolTip("Use an existing point: feature points, centres, contour ends")
        self.snap.activated.connect(self._snapped)
        lay.addWidget(self.snap)
        self.pick = QPushButton("Pick")
        self.pick.setToolTip("Click the point in the view (snaps to marked points; Esc cancels)")
        self.pick.clicked.connect(lambda: self.pickRequested.emit(self))
        lay.addWidget(self.pick)
        self.units = "inch"
        self.points = []

    def set_snaps(self, points, units):
        self.points, self.units = points, units
        self.snap.clear()
        self.snap.addItem("Existing point...", None)
        for i, (label, x, y) in enumerate(points):
            self.snap.addItem(f"{label}  ({self._fmt(x)}, {self._fmt(y)})", i)

    def _fmt(self, v):
        return f"{to_display(v, LENGTH, self.units):.{4 if self.units == 'inch' else 3}f}"

    def _snapped(self, index):
        i = self.snap.itemData(index)
        if i is not None:
            _, x, y = self.points[i]
            self.set_point(x, y)
        self.snap.setCurrentIndex(0)

    def set_point(self, x, y):
        self.x.setText(self._fmt(x))
        self.y.setText(self._fmt(y))
        self.changed.emit()

    def point(self):
        x, y = _num(self.x.text()), _num(self.y.text())
        if x is None or y is None:
            return None
        return (from_display(x, LENGTH, self.units), from_display(y, LENGTH, self.units))

    def set_locked(self, locked: bool):
        for w in (self.x, self.y, self.snap, self.pick):
            w.setEnabled(not locked)


class ArcChooser(QWidget):
    """Every arc the numbers allow, drawn small: click the one you mean."""
    chosen = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("inspectKey", "sketch_arc_chooser")
        self.setMinimumSize(260, 150)
        self.cands, self.current = [], None
        self.setToolTip("Click the arc you mean (green start, red end)")

    def set_candidates(self, cands, current):
        self.cands, self.current = cands, current
        self.update()

    def _frame(self):
        pts = [q for _, _, a in self.cands for q in a.sample(0.01)]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        w, h = max(max(xs) - min(xs), 1e-6), max(max(ys) - min(ys), 1e-6)
        k = 0.85 * min(self.width() / w, self.height() / h)
        cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        return lambda x, y: QPointF(self.width() / 2 + (x - cx) * k,
                                    self.height() / 2 - (y - cy) * k)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(style.BG))
        if not self.cands:
            p.setPen(QColor(style.MUTED))
            p.drawText(self.rect(), Qt.AlignCenter, "Enter start, end and radius")
            return
        to = self._frame()
        order = sorted(self.cands, key=lambda c: (c[0], c[1]) == self.current)
        for d, s, a in order:
            sel = (d, s) == self.current
            p.setPen(QPen(QColor(style.ACCENT if sel else style.MUTED), 2.4 if sel else 1,
                          Qt.SolidLine if sel else Qt.DashLine))
            p.drawPolyline(QPolygonF([to(x, y) for x, y in a.sample(0.005)]))
        a = self.cands[0][2]
        for (x, y), col in ((a.start, "#4caf50"), (a.end, "#e05555")):
            p.setBrush(QColor(col))
            p.setPen(Qt.NoPen)
            p.drawEllipse(to(x, y), 4, 4)
        p.setPen(QColor(style.TEXT))
        if self.current:
            way = "half circle" if len(self.cands) == 2 else f"{self.current[1]} way"
            p.drawText(8, 16, f"{self.current[0].upper()}, {way}")

    def mousePressEvent(self, e):
        if not self.cands:
            return
        to = self._frame()
        best, bd = None, math.inf
        for d, s, a in self.cands:
            for x, y in a.sample(0.005):
                q = to(x, y)
                dd = math.hypot(q.x() - e.pos().x(), q.y() - e.pos().y())
                if dd < bd:
                    best, bd = (d, s), dd
        if best:
            self.chosen.emit(*best)


class SketchDialog(QDialog):
    """``host`` supplies: job, viewport, snap_points(), add_segment(seg, chain_to)
    and, for ``edit=(contour id, segment index)``, replace_segment(fid, i, seg):
    the same entry then redraws one existing line or arc (Apply)."""

    def __init__(self, host, kind: str = "line", parent=None, edit=None):
        super().__init__(parent)
        self.edit = edit
        self.setWindowTitle("Draw line or arc")
        self.setProperty("inspectKey", "sketch_dialog")
        self.setWindowFlags(self.windowFlags() | Qt.Tool)
        self.setMinimumWidth(560)
        self.host = host
        self.units = host.job.display_units
        self.seg = None
        self._picking = None
        lay = QVBoxLayout(self)
        grid = QGridLayout()
        lay.addLayout(grid)
        self.rows = {}

        def row(key, label, widget):
            r = grid.rowCount()
            lab = QLabel(label)
            grid.addWidget(lab, r, 0)
            grid.addWidget(widget, r, 1)
            self.rows[key] = (lab, widget)
            return widget

        self.kind = row("kind", "Draw", QComboBox())
        self.kind.addItem("Line", "line")
        self.kind.addItem("Arc", "arc")
        self.chain = row("chain", "Continue from", QComboBox())
        self.chain.setToolTip("Add to the end of an open contour, or start a new one")
        self.mode = row("mode", "Defined by", QComboBox())
        self.points = {}
        for key, label in (("start", "Start"), ("through", "Point on arc"), ("end", "End"),
                           ("centre", "Centre")):
            pr = row(key, label, PointRow(key))
            pr.changed.connect(self._update)
            pr.pickRequested.connect(self._pick)
            self.points[key] = pr
        u = suffix(LENGTH, self.units)

        def edit(key, label, tip=""):
            w = row(key, label, QLineEdit())
            w.setMaximumWidth(140)
            w.setToolTip(tip)
            w.textEdited.connect(lambda _t: self._update())
            return w

        self.radius = edit("radius", f"Radius ({u})")
        self.length = edit("length", f"Length ({u})")
        self.angle = edit("angle", "Angle (deg)", "0 is +X, 90 is +Y")
        self.a_start = edit("a_start", "Start angle (deg)", "0 is +X, 90 is +Y")
        self.a_end = edit("a_end", "End angle (deg)", "Equal to the start: full circle")
        self.direction = row("direction", "Direction", QComboBox())
        self.direction.addItem("Counter-clockwise (G3)", "ccw")
        self.direction.addItem("Clockwise (G2)", "cw")
        self.size = row("size", "Way round", QComboBox())
        self.size.addItem("Short (less than half a circle)", "short")
        self.size.addItem("Long (more than half a circle)", "long")
        for c in (self.direction, self.size):
            c.currentIndexChanged.connect(lambda _i: self._update())
        self.chooser = row("chooser", "Arc", ArcChooser())
        self.chooser.chosen.connect(self._chosen)

        self.readout = QLabel()
        self.readout.setWordWrap(True)
        lay.addWidget(self.readout)
        self.error = QLabel()
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        lay.addWidget(self.error)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.add_btn = QPushButton("Apply" if self.edit else "Add")
        self.add_btn.setObjectName("primary")
        self.add_btn.setDefault(True)
        self.add_btn.clicked.connect(self._add)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        buttons.addWidget(self.add_btn)
        buttons.addWidget(close)
        lay.addLayout(buttons)

        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.mode.currentIndexChanged.connect(lambda _i: self._layout())
        self.chain.currentIndexChanged.connect(lambda _i: self._chain_changed())
        host.viewport.pointPicked.connect(self._picked)
        host.viewport.pickCancelled.connect(self._pick_cancelled)
        self.refresh_job()
        self.kind.setCurrentIndex(1 if kind == "arc" else 0)
        self._kind_changed()
        if self.edit:
            self._load(*self.edit)

    def _load(self, fid, index):
        """Fill the boxes from an existing segment: arcs open by centre, with
        the radius, way round and angles filled too, so switching
        "Defined by" to radius or angles keeps the same arc."""
        from convmill.geometry.contour import segment_from_dict
        f = self.host.job.feature(fid)
        seg = segment_from_dict(f.params.segments[index])
        arc = isinstance(seg, Arc)
        self.kind.setCurrentIndex(1 if arc else 0)
        self.mode.setCurrentIndex(self.mode.findData("center" if arc else "ends"))
        self.points["start"].set_point(*seg.start)
        self.points["end"].set_point(*seg.end)
        if arc:
            self.points["centre"].set_point(seg.cx, seg.cy)
            fmt = self.points["start"]._fmt
            self.radius.setText(fmt(seg.r))
            self.direction.setCurrentIndex(self.direction.findData("ccw" if seg.sweep > 0
                                                                   else "cw"))
            self.size.setCurrentIndex(self.size.findData(
                "long" if abs(seg.sweep) > math.pi + 1e-9 else "short"))
            a0 = math.degrees(seg.a0)
            self.a_start.setText(f"{a0:.4f}")
            self.a_end.setText(f"{a0 + math.degrees(seg.sweep):.4f}")
        self.setWindowTitle(f"Edit segment {index + 1} of {f.name}")
        self._update()

    # -- job and chain -------------------------------------------------------
    def refresh_job(self, keep_chain=None):
        snaps = self.host.snap_points()
        for pr in self.points.values():
            pr.set_snaps(snaps, self.units)
        want = keep_chain if keep_chain is not None else self.chain.currentData()
        self.chain.blockSignals(True)
        self.chain.clear()
        self.chain.addItem("(start a new contour)", NEW)
        for f in self.host.job.features:
            if f.kind == "contour" and not f.params.closed and f.params.segments:
                self.chain.addItem(f.name, f.id)
        i = self.chain.findData(want)
        self.chain.setCurrentIndex(max(i, 0))
        self.chain.blockSignals(False)
        self._chain_changed()

    def _chain_feature(self):
        fid = self.chain.currentData()
        return None if fid in (None, NEW) else self.host.job.feature(fid)

    def _last_segment(self):
        from convmill.geometry.contour import segment_from_dict
        f = self._chain_feature()
        return segment_from_dict(f.params.segments[-1]) if f else None

    def _chain_changed(self):
        last = self._last_segment()
        if last is not None:
            self.points["start"].set_point(*last.end)
        self.points["start"].set_locked(last is not None and not self.edit)
        self._fill_modes()

    # -- modes and layout ----------------------------------------------------
    def _kind_changed(self):
        self._fill_modes()

    def _fill_modes(self):
        current = self.mode.currentData()
        modes = LINE_MODES if self.kind.currentData() == "line" else ARC_MODES
        self.mode.blockSignals(True)
        self.mode.clear()
        for key, label in modes:
            if key == "tangent" and self._last_segment() is None:
                continue
            self.mode.addItem(label, key)
        self.mode.setCurrentIndex(max(self.mode.findData(current), 0))
        self.mode.blockSignals(False)
        self._layout()

    def _visible(self):
        kind, mode = self.kind.currentData(), self.mode.currentData()
        base = {"kind", "mode"} if self.edit else {"kind", "chain", "mode"}
        if kind == "line":
            return base | ({"start", "end"} if mode == "ends" else {"start", "length", "angle"})
        return base | {
            "center": {"start", "end", "centre", "direction"},
            "radius": {"start", "end", "radius", "direction", "size", "chooser"},
            "three": {"start", "through", "end"},
            "angles": {"centre", "radius", "a_start", "a_end", "direction"},
            "tangent": {"start", "end"},
        }.get(mode, set())

    def _layout(self):
        show = self._visible()
        for key, (lab, w) in self.rows.items():
            lab.setVisible(key in show)
            w.setVisible(key in show)
        if not self.edit:
            self.setWindowTitle("Draw line" if self.kind.currentData() == "line"
                                else "Draw arc")
        self.adjustSize()
        self._update()

    # -- picking ---------------------------------------------------------------
    def _pick(self, row):
        self._picking = row
        self.host.viewport.start_pick(self.host.snap_points())
        self.error.setText("Click the point in the view (Esc cancels).")

    def _picked(self, x, y, _label):
        row, self._picking = self._picking, None
        if row is not None:
            row.set_point(x, y)
            self.raise_()
            self.activateWindow()

    def _pick_cancelled(self):
        self._picking = None
        self._update()

    # -- building ----------------------------------------------------------------
    def _chosen(self, direction, size):
        self.direction.setCurrentIndex(self.direction.findData(direction))
        self.size.setCurrentIndex(self.size.findData(size))

    def _len(self, w):
        return from_display(_num(w.text()), LENGTH, self.units)

    def build(self):
        """The segment the inputs describe, plus preview extras: (seg, alts)."""
        P = {k: r.point() for k, r in self.points.items()}
        kind, mode = self.kind.currentData(), self.mode.currentData()
        ccw = self.direction.currentData() == "ccw"
        if kind == "line":
            if mode == "polar":
                return K.line_polar(P["start"], self._len(self.length),
                                    _num(self.angle.text()) or 0.0), []
            return K.line(P["start"], P["end"]), []
        if mode == "center":
            return K.arc_center(P["start"], P["end"], P["centre"], ccw), []
        if mode == "radius":
            cands = K.radius_candidates(P["start"], P["end"], self._len(self.radius))
            seg = K.arc_radius(P["start"], P["end"], self._len(self.radius), ccw,
                               self.size.currentData())
            cur = next((d, s) for d, s, a in cands if a == seg)
            self.chooser.set_candidates(cands, cur)
            return seg, [a for _, _, a in cands if a != seg]
        if mode == "three":
            return K.arc_three(P["start"], P["through"], P["end"]), []
        if mode == "angles":
            a0, a1 = _num(self.a_start.text()), _num(self.a_end.text())
            if a0 is None or a1 is None:
                raise K.SketchError("Enter the start and end angles")
            return K.arc_angles(P["centre"], self._len(self.radius), a0, a1, ccw), []
        last = self._last_segment()
        return K.arc_tangent(P["start"], K.end_tangent(last), P["end"]), []

    def _update(self):
        if self.rows["chooser"][1].isVisible():
            self.chooser.set_candidates([], None)
        try:
            self.seg, alts = self.build()
        except K.SketchError as e:
            self.seg, alts = None, []
            self.error.setText(str(e) if self._filled() else "")
            self.readout.setText("")
        else:
            self.error.setText("")
            self.readout.setText(self._describe(self.seg))
        self.add_btn.setEnabled(self.seg is not None)
        items = [(a.sample(0.002), "alt") for a in alts]
        if self.seg is not None:
            items.append((self.seg.sample(0.002), "main"))
        for key in ("centre", "through"):
            if key in self._visible():
                try:
                    p = self.points[key].point()
                except K.SketchError:
                    p = None
                if p:
                    items.append(([p], "mark"))
        self.host.viewport.set_sketch(items)

    def _filled(self) -> bool:
        """Show errors only once something has been typed for this mode."""
        for key in self._visible():
            w = self.rows[key][1]
            if isinstance(w, PointRow) and (w.x.text().strip() or w.y.text().strip()) \
                    and key != "start":
                return True
            if isinstance(w, QLineEdit) and w.text().strip():
                return True
        return False

    def _describe(self, seg) -> str:
        f = (lambda v: f"{to_display(v, LENGTH, self.units):.4f}") if self.units == "inch" \
            else (lambda v: f"{to_display(v, LENGTH, self.units):.3f}")
        u = suffix(LENGTH, self.units)
        if isinstance(seg, Arc):
            (ex, ey) = seg.end
            return (f"{'CCW (G3)' if seg.sweep > 0 else 'CW (G2)'} arc, radius {f(seg.r)} {u}, "
                    f"{abs(math.degrees(seg.sweep)):.2f} deg, centre ({f(seg.cx)}, {f(seg.cy)}), "
                    f"ends at ({f(ex)}, {f(ey)})")
        ang = math.degrees(math.atan2(seg.y1 - seg.y0, seg.x1 - seg.x0))
        return f"Line {f(seg.length)} {u} at {ang:.2f} deg, ends at ({f(seg.x1)}, {f(seg.y1)})"

    def _add(self):
        if self.seg is None:
            return
        if self.edit:
            try:
                self.host.replace_segment(*self.edit, self.seg)
            except ValueError as e:
                self.error.setText(str(e))
                return
            self.close()
            return
        chain = self._chain_feature()
        end = self.seg.end
        try:
            f = self.host.add_segment(self.seg, chain.id if chain else None)
        except ValueError as e:
            self.error.setText(str(e))
            return
        self.refresh_job(keep_chain=f.id if not f.params.closed else NEW)
        if f.params.closed:
            self.readout.setText(f"{f.name} is now closed.")
            self.points["start"].set_point(*end)
        for key in ("end", "through", "centre"):
            self.points[key].x.clear()
            self.points[key].y.clear()
        self._update()

    def closeEvent(self, e):
        vp = self.host.viewport
        if self._picking is not None:
            vp.stop_pick()
        vp.set_sketch([])
        try:
            vp.pointPicked.disconnect(self._picked)
            vp.pickCancelled.disconnect(self._pick_cancelled)
        except TypeError:
            pass
        super().closeEvent(e)
