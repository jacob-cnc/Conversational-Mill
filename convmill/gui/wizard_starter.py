"""New job from a starter (convmill/assist/starters.py): stock, zero and the
cut, with a live list of what will be made. Create replaces the open job
(after the usual unsaved-changes question)."""

from __future__ import annotations

from PyQt5.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                             QGroupBox, QLabel, QLineEdit, QPlainTextEdit, QStackedWidget,
                             QVBoxLayout, QWidget)

from convmill.assist import starters
from convmill.core.units import LENGTH, from_display, suffix, to_display


class StarterWizard(QDialog):
    def __init__(self, ws, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New job from a starter")
        self.setMinimumWidth(560)
        self.ws = ws
        self.units = ws.job.display_units
        self.result = None
        u = suffix(LENGTH, self.units)
        lay = QVBoxLayout(self)

        def length(v, lo=0.0):
            s = QDoubleSpinBox()
            s.setRange(lo, 10000)
            s.setDecimals(4 if self.units == "inch" else 3)
            s.setSuffix(f" {u}")
            s.setValue(to_display(v, LENGTH, self.units))
            s.valueChanged.connect(self._refresh)
            return s

        top = QFormLayout()
        self.kind = QComboBox()
        for key, label in starters.STARTERS:
            self.kind.addItem(label, key)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Job name")
        top.addRow("Starter", self.kind)
        top.addRow("Name", self.name)
        lay.addLayout(top)

        stock = QGroupBox("Stock")
        sf = QFormLayout(stock)
        self.sx, self.sy, self.st = length(4.0), length(3.0), length(0.5)
        self.origin = QComboBox()
        for key, label in starters.ORIGINS:
            self.origin.addItem(label, key)
        self.face = length(0.01)
        self.face.setSpecialValueText("no facing")
        for label, w in (("Size X", self.sx), ("Size Y", self.sy), ("Thickness", self.st),
                         ("Zero (X0 Y0 Z0)", self.origin), ("Face off the top", self.face)):
            sf.addRow(label, w)
        lay.addWidget(stock)

        self.pages = QStackedWidget()
        plate = QWidget()
        pf = QFormLayout(plate)
        self.margin, self.radius = length(0.125), length(0.0)
        self.skin = length(0.01)
        self.skin.setSpecialValueText("cut through")
        for label, w in (("Margin to the stock edge", self.margin),
                         ("Corner radius", self.radius),
                         ("Leave a skin to hold the part", self.skin)):
            pf.addRow(label, w)
        self.pages.addWidget(plate)
        pocket = QWidget()
        kf = QFormLayout(pocket)
        self.px, self.py = length(2.0), length(1.0)
        self.pr, self.pd = length(0.125), length(0.25)
        for label, w in (("Pocket X", self.px), ("Pocket Y", self.py),
                         ("Corner radius", self.pr), ("Depth", self.pd)):
            kf.addRow(label, w)
        kf.addRow(QLabel("Centred on the stock; move it afterwards in the inspector."))
        self.pages.addWidget(pocket)
        lay.addWidget(self.pages)

        lay.addWidget(QLabel("What will be made"))
        self.review = QPlainTextEdit()
        self.review.setReadOnly(True)
        self.review.setMinimumHeight(140)
        lay.addWidget(self.review)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Create job")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        for box in (self.kind, self.origin):
            box.currentIndexChanged.connect(self._refresh)
        self.name.textChanged.connect(self._refresh)
        self._refresh()

    def _L(self, w):
        return from_display(w.value(), LENGTH, self.units)

    def request(self) -> starters.StarterRequest:
        return starters.StarterRequest(
            kind=self.kind.currentData(), name=self.name.text().strip(), units=self.units,
            stock_x=self._L(self.sx), stock_y=self._L(self.sy), thickness=self._L(self.st),
            origin=self.origin.currentData(), material=getattr(self.ws.job, "material", ""),
            face_depth=self._L(self.face), margin=self._L(self.margin),
            corner_radius=self._L(self.radius), skin=self._L(self.skin),
            pocket_x=self._L(self.px), pocket_y=self._L(self.py),
            pocket_radius=self._L(self.pr), pocket_depth=self._L(self.pd))

    def _refresh(self, *_):
        self.pages.setCurrentIndex(self.kind.currentIndex())
        self.result = starters.build(self.request(), self.ws.tools, self.ws.profile)
        r = self.result
        self.review.setPlainText("\n".join(
            r.lines + [f"Missing: {g}" for g in r.gaps] + [f"Cannot make: {e}" for e in r.errors]
            + ["Then add holes with Wizards › Hole wizard."]))
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(r.ok)
