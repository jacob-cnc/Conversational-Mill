"""Hole wizard dialog: collects the hole's purpose, size, layout and depth,
shows exactly what will be made (tools, depths and the reason for each),
and hands the request to convmill/assist/holes.py. Nothing is added until
Create; the result is one undo step.
"""

from __future__ import annotations

from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                             QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPlainTextEdit,
                             QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from convmill.assist import hole_sizes, holes
from convmill.core.units import LENGTH, MM, from_display, suffix, to_display
from convmill.geometry.features import GeometryIncomplete, points_of

LAYOUT_LABELS = (("points", "Hole centres (X, Y list)"), ("bolt_circle", "Bolt circle"),
                 ("grid", "Grid"))


class HoleWizard(QDialog):
    def __init__(self, ws, selected_features=(), parent=None):
        super().__init__(parent)
        self.setWindowTitle("Hole wizard")
        self.setMinimumWidth(620)
        self.ws = ws
        self.units = ws.job.display_units
        self.request = None
        self.result_plan = None
        lay = QVBoxLayout(self)
        u = suffix(LENGTH, self.units)

        def length(v=0.0, lo=-10000.0):
            s = QDoubleSpinBox()
            s.setRange(lo, 10000)
            s.setDecimals(4 if self.units == "inch" else 3)
            s.setSuffix(f" {u}")
            s.setValue(to_display(v, LENGTH, self.units))
            s.valueChanged.connect(self._refresh)
            return s

        what = QGroupBox("What the hole is for")
        wf = QFormLayout(what)
        self.purpose = QComboBox()
        for key in holes.PURPOSES:
            self.purpose.addItem(holes.PURPOSE_LABELS[key], key)
        self.size = QComboBox()
        system = "metric" if self.units == MM else "inch"
        for s in hole_sizes.SIZES:
            if s.system == system:
                self.size.addItem(s.label, s.key)
        for s in hole_sizes.SIZES:
            if s.system != system:
                self.size.addItem(s.label, s.key)
        self.size.setCurrentIndex(max(self.size.findData("M6" if system == "metric"
                                                         else "1/4-20"), 0))
        self.fit = QComboBox()
        self.fit.addItem("Normal fit", "normal")
        self.fit.addItem("Close fit", "close")
        self.diameter = length(0.25, lo=0)
        self.cbore_depth = length(0.0, lo=0)
        self.cbore_depth.setSpecialValueText("from the size table")
        wf.addRow("Purpose", self.purpose)
        wf.addRow("Screw size", self.size)
        wf.addRow("Clearance", self.fit)
        wf.addRow("Hole diameter", self.diameter)
        wf.addRow("Counterbore depth", self.cbore_depth)
        self._what = wf
        lay.addWidget(what)

        where = QGroupBox("Where")
        gf = QFormLayout(where)
        self.layout_box = QComboBox()
        for key, label in LAYOUT_LABELS:
            self.layout_box.addItem(label, key)
        gf.addRow("Layout", self.layout_box)
        self.pages = QStackedWidget()
        self.points = QPlainTextEdit()
        self.points.setPlaceholderText("One centre per line: X, Y")
        self.points.setFixedHeight(80)
        self.points.textChanged.connect(self._refresh)
        self.pages.addWidget(self.points)
        bc = QWidget()
        bf = QFormLayout(bc)
        self.bc_x, self.bc_y, self.bc_d = length(), length(), length(2.0, lo=0)
        self.bc_n = QSpinBox()
        self.bc_n.setRange(1, 360)
        self.bc_n.setValue(4)
        self.bc_n.valueChanged.connect(self._refresh)
        self.bc_a = QDoubleSpinBox()
        self.bc_a.setRange(-360, 360)
        self.bc_a.setSuffix(" deg")
        self.bc_a.valueChanged.connect(self._refresh)
        for label, w in (("Centre X", self.bc_x), ("Centre Y", self.bc_y),
                         ("Bolt circle diameter", self.bc_d), ("Holes", self.bc_n),
                         ("First hole angle", self.bc_a)):
            bf.addRow(label, w)
        self.pages.addWidget(bc)
        gr = QWidget()
        grf = QFormLayout(gr)
        self.g_x, self.g_y = length(), length()
        self.g_px, self.g_py = length(1.0), length(1.0)
        self.g_c, self.g_r = QSpinBox(), QSpinBox()
        for s in (self.g_c, self.g_r):
            s.setRange(1, 200)
            s.setValue(2)
            s.valueChanged.connect(self._refresh)
        for label, w in (("First X", self.g_x), ("First Y", self.g_y), ("Columns", self.g_c),
                         ("Rows", self.g_r), ("X pitch", self.g_px), ("Y pitch", self.g_py)):
            grf.addRow(label, w)
        self.pages.addWidget(gr)
        gf.addRow(self.pages)
        lay.addWidget(where)

        depth = QGroupBox("Depth")
        df = QFormLayout(depth)
        stock = ws.job.stock
        top = stock.top_z if stock.enabled and stock.top_z is not None else 0.0
        thick = (stock.top_z - stock.bottom_z) if stock.enabled and None not in (
            stock.top_z, stock.bottom_z) else 0.5
        self.surface = length(top)
        self.through = QCheckBox("Through the part")
        self.through.setChecked(True)
        self.thickness = length(thick, lo=0)
        self.depth = length(0.5, lo=0)
        df.addRow("Surface Z (top of the hole)", self.surface)
        df.addRow("", self.through)
        df.addRow("Stock thickness here", self.thickness)
        df.addRow("Depth", self.depth)
        self._depth = df
        lay.addWidget(depth)

        extra = QHBoxLayout()
        self.spot = QCheckBox("Spot drill first")
        self.spot.setChecked(True)
        self.chamfer_on = QCheckBox("Chamfer the edge")
        self.chamfer = length(0.01, lo=0)
        extra.addWidget(self.spot)
        extra.addWidget(self.chamfer_on)
        extra.addWidget(self.chamfer)
        extra.addStretch(1)
        lay.addLayout(extra)

        lay.addWidget(QLabel("What will be made"))
        self.review = QPlainTextEdit()
        self.review.setReadOnly(True)
        self.review.setMinimumHeight(170)
        lay.addWidget(self.review)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Create")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)

        for box in (self.purpose, self.size, self.fit, self.layout_box):
            box.currentIndexChanged.connect(self._refresh)
        for c in (self.through, self.spot, self.chamfer_on):
            c.toggled.connect(self._refresh)
        self._prefill(selected_features)
        self._refresh()

    # -- inputs -----------------------------------------------------------
    def _prefill(self, fids) -> None:
        """Start from selected hole positions (points, bolt circle, grid)."""
        job = self.ws.job
        feats = [job.feature(f) for f in fids]
        feats = [f for f in feats if f is not None]
        if len(feats) == 1 and feats[0].kind == "bolt_circle":
            p = feats[0].params
            if p.diameter and p.count:
                self.layout_box.setCurrentIndex(1)
                for w, v in ((self.bc_x, p.center_x), (self.bc_y, p.center_y),
                             (self.bc_d, p.diameter)):
                    w.setValue(to_display(v or 0.0, LENGTH, self.units))
                self.bc_n.setValue(int(p.count))
                self.bc_a.setValue(p.start_angle or 0.0)
                return
        if len(feats) == 1 and feats[0].kind == "grid":
            p = feats[0].params
            self.layout_box.setCurrentIndex(2)
            for w, v in ((self.g_x, p.origin_x), (self.g_y, p.origin_y),
                         (self.g_px, p.pitch_x), (self.g_py, p.pitch_y)):
                w.setValue(to_display(v or 0.0, LENGTH, self.units))
            self.g_c.setValue(int(p.columns or 1))
            self.g_r.setValue(int(p.rows or 1))
            return
        pts = []
        for f in feats:
            if f.kind in ("points", "bolt_circle", "grid", "circle"):
                try:
                    pts.extend(points_of(f))
                except GeometryIncomplete:
                    continue
        if not pts:
            pts = [(0.0, 0.0)]
        d = 4 if self.units == "inch" else 3
        self.points.setPlainText("\n".join(
            f"{to_display(x, LENGTH, self.units):.{d}f}, {to_display(y, LENGTH, self.units):.{d}f}"
            for x, y in pts))

    def _L(self, w) -> float:
        return from_display(w.value(), LENGTH, self.units)

    def _points(self):
        out, bad = [], []
        for n, line in enumerate(self.points.toPlainText().splitlines(), 1):
            if not line.strip():
                continue
            parts = line.replace(";", ",").replace("\t", ",").split(",")
            if len(parts) < 2:
                parts = line.split()
            try:
                x, y = float(parts[0]), float(parts[1])
            except (ValueError, IndexError):
                bad.append(n)
                continue
            out.append((from_display(x, LENGTH, self.units), from_display(y, LENGTH, self.units)))
        return out, bad

    def build_request(self):
        purpose = self.purpose.currentData()
        pts, bad = self._points()
        req = holes.HoleRequest(
            purpose=purpose, size=self.size.currentData(), fit=self.fit.currentData(),
            diameter=self._L(self.diameter) if purpose == "plain" else None,
            layout=self.layout_box.currentData(), points=pts,
            bolt_circle=dict(center_x=self._L(self.bc_x), center_y=self._L(self.bc_y),
                             diameter=self._L(self.bc_d), count=self.bc_n.value(),
                             start_angle=self.bc_a.value()),
            grid=dict(origin_x=self._L(self.g_x), origin_y=self._L(self.g_y),
                      columns=self.g_c.value(), rows=self.g_r.value(),
                      pitch_x=self._L(self.g_px), pitch_y=self._L(self.g_py)),
            surface_z=self._L(self.surface), through=self.through.isChecked(),
            thickness=self._L(self.thickness) if self.through.isChecked() else None,
            depth=None if self.through.isChecked() else (self._L(self.depth) or None),
            cbore_depth=self._L(self.cbore_depth) or None,
            spot=self.spot.isChecked(),
            chamfer=self._L(self.chamfer) if self.chamfer_on.isChecked() else None)
        return req, bad

    # -- live review --------------------------------------------------------
    def _show_row(self, form, widget, on):
        widget.setVisible(on)
        label = form.labelForField(widget)
        if label is not None:
            label.setVisible(on)

    def _refresh(self, *_):
        purpose = self.purpose.currentData()
        self._show_row(self._what, self.size, purpose != "plain")
        self._show_row(self._what, self.fit, purpose in ("clearance", "counterbore",
                                                         "countersink"))
        self._show_row(self._what, self.diameter, purpose == "plain")
        self._show_row(self._what, self.cbore_depth, purpose == "counterbore")
        self.pages.setCurrentIndex(self.layout_box.currentIndex())
        through = self.through.isChecked()
        self._show_row(self._depth, self.thickness, through)
        self._show_row(self._depth, self.depth, not through)
        lab = self._depth.labelForField(self.depth)
        if lab is not None:
            lab.setText("Thread depth" if purpose == "tapped" else "Depth (full diameter)")
        self.chamfer_on.setEnabled(purpose != "countersink")
        self.chamfer.setEnabled(self.chamfer_on.isChecked() and purpose != "countersink")
        req, bad = self.build_request()
        p = holes.plan(req, self.ws.tools, self.units)
        lines = p.summary(self.units)
        if bad:
            lines.insert(0, f"Cannot read hole centre line(s) {', '.join(map(str, bad))}: "
                            "use X, Y")
        self.review.setPlainText("\n".join(lines))
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(p.ok and not bad)
        self.request, self.result_plan = req, p
