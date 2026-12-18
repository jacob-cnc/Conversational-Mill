"""Import DXF: choose units, layers and placement, then commit as one undo step."""

from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout)

from convmill.core.units import MM_PER_IN
from convmill.exchange.dxf import DxfOptions, DxfReport


class DxfDialog(QDialog):
    def __init__(self, report: DxfReport, display_units: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Import DXF")
        self.setMinimumWidth(520)
        self.display_units = display_units
        lay = QVBoxLayout(self)
        info = QLabel(report.path)
        info.setObjectName("muted")
        info.setWordWrap(True)
        lay.addWidget(info)
        form = QFormLayout()
        self.units = QComboBox()
        self.units.addItem("Inch", "inch")
        self.units.addItem("Millimetre", "mm")
        if report.units:
            self.units.setCurrentIndex(0 if report.units == "inch" else 1)
            form.addRow("Drawing units", self.units)
            form.addRow("", QLabel(f"(from the file: {report.units})"))
        else:
            self.units.insertItem(0, "Choose...", None)
            self.units.setCurrentIndex(0)
            form.addRow("Drawing units", self.units)
            form.addRow("", QLabel("The file does not say. Choose before importing."))
        unit = "in" if display_units == "inch" else "mm"
        self.dx = QLineEdit("0")
        self.dy = QLineEdit("0")
        self.rot = QLineEdit("0")
        self.mirror = QCheckBox("Mirror in X")
        form.addRow(f"Move X ({unit})", self.dx)
        form.addRow(f"Move Y ({unit})", self.dy)
        form.addRow("Rotate (deg)", self.rot)
        form.addRow("", self.mirror)
        lay.addLayout(form)
        lay.addWidget(QLabel("Layers"))
        self.layers = QListWidget()
        for name, n in sorted(report.layers.items()):
            it = QListWidgetItem(f"{name}  ({n})")
            it.setData(Qt.UserRole, name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.layers.addItem(it)
        self.layers.setFixedHeight(160)
        lay.addWidget(self.layers)
        if report.unsupported:
            kinds = ", ".join(f"{k} x{v}" for k, v in sorted(report.unsupported.items()))
            w = QLabel(f"Not imported (unsupported): {kinds}")
            w.setWordWrap(True)
            w.setStyleSheet("color: #e0b84a;")
            lay.addWidget(w)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Import")
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.options = None

    def _num(self, edit) -> float:
        try:
            return float(edit.text() or 0)
        except ValueError:
            return 0.0

    def _ok(self):
        units = self.units.currentData()
        if units is None:
            self.units.setFocus()
            return
        scale = 1 / MM_PER_IN if self.display_units == "mm" else 1.0
        layers = {self.layers.item(i).data(Qt.UserRole) for i in range(self.layers.count())
                  if self.layers.item(i).checkState() == Qt.Checked}
        self.options = DxfOptions(units=units, layers=layers,
                                  offset_x=self._num(self.dx) * scale,
                                  offset_y=self._num(self.dy) * scale,
                                  rotate_deg=self._num(self.rot),
                                  mirror_x=self.mirror.isChecked())
        self.accept()
