"""Edit several operations at once (P3 bulk change): feeds and spindle as
absolute values or percentages, Z heights set or shifted. Applying is one
undo step; operations with a blank value are skipped and listed, never
guessed."""

from __future__ import annotations

from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import (QComboBox, QGridLayout, QLabel, QLineEdit, QPushButton,
                             QVBoxLayout, QWidget)

from convmill.app.edits import BULK_FIELDS
from convmill.core.units import fmt, from_display, suffix

LABELS = {"feed_xy": "XY feed", "feed_plunge": "Plunge feed", "rpm": "Spindle",
          "surface_z": "Surface Z", "bottom_z": "Bottom Z"}
MODE_LABELS = {"keep": "Keep", "set": "Set to", "percent": "Percent of", "shift": "Shift by"}


class BulkPanel(QWidget):
    apply = pyqtSignal(object)            # [(field, mode, value inch/rpm)]

    def __init__(self, ops, units: str, parent=None):
        super().__init__(parent)
        self.units = units
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        names = QLabel(", ".join(o.name for o in ops))
        names.setWordWrap(True)
        names.setObjectName("muted")
        lay.addWidget(names)
        grid = QGridLayout()
        grid.addWidget(QLabel("Now"), 0, 1)
        self.rows = {}
        for r, (name, (rec, kind, modes)) in enumerate(BULK_FIELDS.items(), start=1):
            vals = {getattr(getattr(o, rec), name) for o in ops if getattr(o, rec) is not None}
            now = ("mixed" if len(vals) > 1 else
                   fmt(next(iter(vals)), kind, units) if vals and None not in vals else "blank")
            mode = QComboBox()
            mode.addItem(MODE_LABELS["keep"], "keep")
            for m in modes:
                mode.addItem(MODE_LABELS[m], m)
            mode.setProperty("inspectKey", f"bulk_{name}_mode")
            edit = QLineEdit()
            edit.setEnabled(False)
            edit.setProperty("inspectKey", f"bulk_{name}")
            unit = QLabel("")
            mode.currentIndexChanged.connect(
                lambda _i, m=mode, e=edit, u=unit, k=kind: self._mode(m, e, u, k))
            grid.addWidget(QLabel(LABELS[name]), r, 0)
            grid.addWidget(QLabel(now), r, 1)
            grid.addWidget(mode, r, 2)
            grid.addWidget(edit, r, 3)
            grid.addWidget(unit, r, 4)
            self.rows[name] = (mode, edit, kind)
        lay.addLayout(grid)
        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        lay.addWidget(self.error)
        btn = QPushButton(f"Apply to {len(ops)} operations")
        btn.setProperty("inspectKey", "bulk_apply")
        btn.clicked.connect(self._apply)
        lay.addWidget(btn)
        self.button = btn

    def _mode(self, mode, edit, unit, kind):
        m = mode.currentData()
        edit.setEnabled(m != "keep")
        unit.setText("%" if m == "percent" else ("" if m == "keep" else suffix(kind, self.units)))

    def changes(self) -> list:
        out = []
        for name, (mode, edit, kind) in self.rows.items():
            m = mode.currentData()
            if m == "keep":
                continue
            text = edit.text().strip().replace(",", ".")
            try:
                v = float(text)
            except ValueError:
                raise ValueError(f"{LABELS[name]}: enter a number") from None
            if m != "percent":
                v = from_display(v, kind, self.units)
            if m in ("set", "percent") and kind in ("feed", "rpm") and v < 0:
                raise ValueError(f"{LABELS[name]} cannot be negative")
            out.append((name, m, v))
        return out

    def _apply(self):
        try:
            ch = self.changes()
        except ValueError as e:
            self.error.setText(str(e))
            return
        if not ch:
            self.error.setText("Choose at least one change.")
            return
        self.error.setText("")
        self.apply.emit(ch)
