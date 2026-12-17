"""Duplicate with options: copy with offset, linear array, grid array,
circular pattern, mirror about the X or Y axis (Jacob, 2026-12-17).

The dialog only collects numbers; geometry/transform.py builds the copies
and app/edits.pattern_feature adds them as one undo step.
"""

from __future__ import annotations

from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                             QFormLayout, QLabel, QSpinBox, QStackedWidget, QVBoxLayout,
                             QWidget)

from convmill.core.units import LENGTH, from_display, suffix, to_display
from convmill.geometry import transform as T
from convmill.geometry.pattern import centre_of

MODES = (("copy", "Copy with offset"), ("linear", "Linear array"), ("grid", "Grid array"),
         ("circular", "Circular pattern"), ("mirror", "Mirror"), ("scale", "Scale"))


class PatternDialog(QDialog):
    def __init__(self, feature, units: str, used_by: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Duplicate {feature.name}")
        self.setMinimumWidth(440)
        self.units = units
        lay = QVBoxLayout(self)
        self.mode = QComboBox()
        for key, label in MODES:
            self.mode.addItem(label, key)
        top = QFormLayout()
        top.addRow("Duplicate as", self.mode)
        lay.addLayout(top)

        self.pages = QStackedWidget()
        lay.addWidget(self.pages)
        u = suffix(LENGTH, units)

        def length(v=0.0):
            s = QDoubleSpinBox()
            s.setRange(-10000, 10000)
            s.setDecimals(4 if units == "inch" else 3)
            s.setSuffix(f" {u}")
            s.setValue(v)
            s.valueChanged.connect(self._summary)
            return s

        def count(v, lo=1):
            s = QSpinBox()
            s.setRange(lo, 500)
            s.setValue(v)
            s.valueChanged.connect(self._summary)
            return s

        def angle(lo, hi, v):
            s = QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(3)
            s.setSuffix(" deg")
            s.setValue(v)
            s.valueChanged.connect(self._summary)
            return s

        def page(rows):
            w = QWidget()
            f = QFormLayout(w)
            for label, widget in rows:
                f.addRow(label, widget)
            self.pages.addWidget(w)

        self.copy_dx, self.copy_dy = length(), length()
        page((("Offset X", self.copy_dx), ("Offset Y", self.copy_dy)))
        self.lin_n, self.lin_dx, self.lin_dy = count(3), length(1.0), length()
        page((("Copies", self.lin_n), ("Spacing X", self.lin_dx), ("Spacing Y", self.lin_dy)))
        self.grid_c, self.grid_r = count(3), count(2)
        self.grid_dx, self.grid_dy = length(1.0), length(1.0)
        page((("Columns", self.grid_c), ("Rows", self.grid_r),
              ("Spacing X", self.grid_dx), ("Spacing Y", self.grid_dy)))
        # Circle size (radius or diameter) and start angle start at where the
        # original sits now and follow the centre until the user types one
        # (Jacob, 2026-12-17: "circular patterns needs a field to define rad
        # or dia"). Changing them moves the original onto the circle too.
        self.origin = centre_of(feature)
        self.cir_n = count(6, lo=2)
        self.cir_cx, self.cir_cy = length(), length()
        self.cir_size_as = QComboBox()
        self.cir_size_as.addItem("Radius", "radius")
        self.cir_size_as.addItem("Diameter", "diameter")
        self.cir_size = length()
        self.cir_size.setMinimum(0)
        self.cir_start = angle(-360, 360, 0)
        self.cir_total = angle(-360, 360, 360)
        self._size_touched = False
        self.cir_size.valueChanged.connect(self._size_edited)
        self.cir_start.valueChanged.connect(self._size_edited)
        self.cir_size_as.currentIndexChanged.connect(self._size_as_changed)
        self.cir_cx.valueChanged.connect(self._follow_centre)
        self.cir_cy.valueChanged.connect(self._follow_centre)
        page((("Instances (with original)", self.cir_n), ("Centre X", self.cir_cx),
              ("Centre Y", self.cir_cy), ("Size as", self.cir_size_as),
              ("Radius", self.cir_size), ("Start angle", self.cir_start),
              ("Total angle", self.cir_total)))
        self._size_label = self.pages.widget(self.pages.count() - 1).layout() \
            .labelForField(self.cir_size)
        self._follow_centre()
        self.mir_axis = QComboBox()
        self.mir_axis.addItem("About the X axis (flip Y)", "x")
        self.mir_axis.addItem("About the Y axis (flip X)", "y")
        self.mir_at = length()
        self.mir_axis.currentIndexChanged.connect(self._summary)
        page((("Mirror", self.mir_axis), ("Axis at", self.mir_at)))
        self.sc_pct = QDoubleSpinBox()
        self.sc_pct.setRange(0.1, 10000)
        self.sc_pct.setDecimals(2)
        self.sc_pct.setSuffix(" %")
        self.sc_pct.setValue(200)
        self.sc_pct.valueChanged.connect(self._summary)
        cx, cy = self.origin
        self.sc_cx, self.sc_cy = length(to_display(cx, LENGTH, units)), \
            length(to_display(cy, LENGTH, units))
        page((("Scale", self.sc_pct), ("About X", self.sc_cx), ("About Y", self.sc_cy)))

        self.linked = QCheckBox("Linked pattern: edit as one, post as a subroutine "
                                "(linear and grid)")
        self.linked.setChecked(True)
        self.linked.toggled.connect(self._summary)
        lay.addWidget(self.linked)
        self.add_ops = QCheckBox(f"Use it in the {used_by} operation(s) using the original")
        self.add_ops.setChecked(used_by > 0)
        self.add_ops.setEnabled(used_by > 0)
        lay.addWidget(self.add_ops)
        self.info = QLabel()
        self.info.setObjectName("muted")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.mode.currentIndexChanged.connect(self.pages.setCurrentIndex)
        self.mode.currentIndexChanged.connect(self._summary)
        self._summary()

    # -- circle size -------------------------------------------------------
    def _set_quietly(self, box, value):
        box.blockSignals(True)
        box.setValue(value)
        box.blockSignals(False)

    def _follow_centre(self, *_):
        """Until the user sets a size, show the original's own distance and
        angle from the centre, so OK keeps it where it is."""
        if self._size_touched:
            return
        d, a = T.polar(*self.origin, self._len(self.cir_cx), self._len(self.cir_cy))
        if self.cir_size_as.currentData() == "diameter":
            d *= 2
        self._set_quietly(self.cir_size, to_display(d, LENGTH, self.units))
        self._set_quietly(self.cir_start, round(a, 3))
        self._summary()

    def _size_edited(self, *_):
        self._size_touched = True
        self._summary()

    def _size_as_changed(self, *_):
        """Same circle, other measure: the number doubles or halves."""
        dia = self.cir_size_as.currentData() == "diameter"
        self._size_label.setText("Diameter" if dia else "Radius")
        self._set_quietly(self.cir_size, self.cir_size.value() * (2 if dia else 0.5))
        self._summary()

    def circle_radius(self) -> float:
        r = self._len(self.cir_size)
        return r / 2 if self.cir_size_as.currentData() == "diameter" else r

    def _placement(self):
        """Moves the original onto the circle; None while the user has not
        set a size or angle (the original stays put)."""
        if not self._size_touched:
            return None
        return T.onto_circle(*self.origin, self._len(self.cir_cx), self._len(self.cir_cy),
                             self.circle_radius(), self.cir_start.value())

    def original_move(self):
        """For separate copies: the move that puts the original on the circle
        (None when it stays where it is)."""
        if self.mode.currentData() != "circular":
            return None
        return self._placement()

    def _len(self, box) -> float:
        return from_display(box.value(), LENGTH, self.units)

    def label(self) -> str:
        return self.mode.currentData()

    def xforms(self) -> list:
        m = self.mode.currentData()
        if m == "copy":
            return [T.Xform(self._len(self.copy_dx), self._len(self.copy_dy))]
        if m == "linear":
            return T.linear(self.lin_n.value(), self._len(self.lin_dx), self._len(self.lin_dy))
        if m == "grid":
            return T.grid(self.grid_c.value(), self.grid_r.value(),
                          self._len(self.grid_dx), self._len(self.grid_dy))
        if m == "circular":
            n, total = self.cir_n.value(), self.cir_total.value()
            step = total / n if abs(abs(total) - 360) < 1e-9 else total / (n - 1)
            return T.circular(n, self._len(self.cir_cx), self._len(self.cir_cy), step,
                              self._placement())
        if m == "scale":
            return [T.scaled(self.sc_pct.value() / 100.0, self._len(self.sc_cx),
                             self._len(self.sc_cy))]
        at = self._len(self.mir_at)
        return [T.mirror_about_x(at) if self.mir_axis.currentData() == "x" else T.mirror_about_y(at)]

    def is_linked(self) -> bool:
        return self.linked.isChecked() and self.mode.currentData() != "copy"

    def pattern_values(self) -> dict:
        """PatternParams values for the linked choice (inch)."""
        m = self.mode.currentData()
        if m == "linear":
            return {"layout": "linear", "count": self.lin_n.value() + 1,
                    "spacing_x": self._len(self.lin_dx), "spacing_y": self._len(self.lin_dy)}
        if m == "grid":
            return {"layout": "grid", "columns": self.grid_c.value(), "rows": self.grid_r.value(),
                    "spacing_x": self._len(self.grid_dx), "spacing_y": self._len(self.grid_dy)}
        if m == "circular":
            values = {"layout": "circular", "count": self.cir_n.value(),
                      "center_x": self._len(self.cir_cx), "center_y": self._len(self.cir_cy),
                      "total_angle": self.cir_total.value(),
                      "size_as": self.cir_size_as.currentData()}
            if self._size_touched:
                size, start = self._len(self.cir_size), self.cir_start.value()
            else:                                   # exact, so the source does not creep
                size, start = T.polar(*self.origin, values["center_x"], values["center_y"])
                if values["size_as"] == "diameter":
                    size *= 2
            values.update(size=size, start_angle=start)
            return values
        if m == "scale":
            return {"layout": "scale", "scale_percent": self.sc_pct.value(),
                    "center_x": self._len(self.sc_cx), "center_y": self._len(self.sc_cy)}
        return {"layout": "mirror", "axis": self.mir_axis.currentData(),
                "axis_at": self._len(self.mir_at)}

    def _summary(self, *_):
        if not hasattr(self, "info"):               # still building the dialog
            return
        self.linked.setEnabled(self.mode.currentData() != "copy")
        n = len(self.xforms())
        if self.is_linked():
            self.info.setText(f"Creates one pattern with {n + 1} instances (the original "
                              "plus copies). Change its numbers or the original later and "
                              "every instance follows.")
        else:
            self.info.setText(f"Creates {n} separate cop{'y' if n == 1 else 'ies'}. Undo "
                              "removes them all at once.")

