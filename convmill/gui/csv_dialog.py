"""Import CSV hole centres: confirm columns, units and placement, preview
the first rows, then commit as one undo step (exchange/csv_points.py)."""

from __future__ import annotations

from PyQt5.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
                             QLineEdit, QTableWidget, QTableWidgetItem, QVBoxLayout)

from convmill.core.units import MM_PER_IN
from convmill.exchange.csv_points import CsvOptions, CsvReport

PREVIEW_ROWS = 8


class CsvDialog(QDialog):
    def __init__(self, report: CsvReport, display_units: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Import CSV points")
        self.setMinimumWidth(560)
        self.report, self.display_units = report, display_units
        lay = QVBoxLayout(self)
        info = QLabel(f"{report.path}\n{len(report.rows)} data row(s), "
                      f"{'header row, ' if report.header else ''}separator "
                      f"{_name(report.delimiter)}"
                      f"{', decimal comma' if report.decimal_comma else ''}")
        info.setObjectName("muted")
        info.setWordWrap(True)
        lay.addWidget(info)

        table = QTableWidget(min(PREVIEW_ROWS, len(report.rows)), len(report.columns))
        table.setHorizontalHeaderLabels(report.columns)
        table.setVerticalHeaderLabels([str(n) for n, _ in report.rows[:PREVIEW_ROWS]])
        for r, (_, cells) in enumerate(report.rows[:PREVIEW_ROWS]):
            for c, text in enumerate(cells[:len(report.columns)]):
                table.setItem(r, c, QTableWidgetItem(text))
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setMaximumHeight(220)
        table.setProperty("inspectKey", "csv_preview")
        lay.addWidget(table)

        form = QFormLayout()
        self.x_col, self.y_col = self._columns(report.x_col), self._columns(report.y_col)
        self.group_col = self._columns(report.group_col, none="(one feature)")
        form.addRow("X column", self.x_col)
        form.addRow("Y column", self.y_col)
        form.addRow("Split by", self.group_col)
        self.units = QComboBox()
        self.units.addItem("Inch", "inch")
        self.units.addItem("Millimetre", "mm")
        guess_mm = report.decimal_comma or any("mm" in n.lower() for n in report.columns)
        self.units.setCurrentIndex(1 if guess_mm or display_units == "mm" else 0)
        form.addRow("CSV units", self.units)
        unit = "in" if display_units == "inch" else "mm"
        self.dx, self.dy = QLineEdit("0"), QLineEdit("0")
        form.addRow(f"Offset X ({unit})", self.dx)
        form.addRow(f"Offset Y ({unit})", self.dy)
        self.name = QLineEdit("CSV points")
        form.addRow("Name", self.name)
        lay.addLayout(form)
        for note in report.notes:
            n = QLabel(note)
            n.setWordWrap(True)
            lay.addWidget(n)
        self.error = QLabel()
        self.error.setObjectName("error")
        lay.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Import")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.options = None

    def _columns(self, current, none=None) -> QComboBox:
        box = QComboBox()
        if none:
            box.addItem(none, None)
        for i, name in enumerate(self.report.columns):
            box.addItem(name, i)
        if current is not None:
            box.setCurrentIndex(current + (1 if none else 0))
        return box

    def _accept(self):
        x, y = self.x_col.currentData(), self.y_col.currentData()
        if x == y:
            self.error.setText("X and Y must be different columns.")
            return
        try:
            scale = MM_PER_IN if self.display_units == "mm" else 1.0
            dx = float(self.dx.text().replace(",", ".")) / scale
            dy = float(self.dy.text().replace(",", ".")) / scale
        except ValueError:
            self.error.setText("Offsets must be numbers.")
            return
        self.options = CsvOptions(units=self.units.currentData(), x_col=x, y_col=y,
                                  group_col=self.group_col.currentData(), offset_x=dx,
                                  offset_y=dy, name=self.name.text().strip() or "CSV points")
        self.accept()


def _name(d: str) -> str:
    return {",": "comma", ";": "semicolon", "\t": "tab", " ": "spaces"}.get(d, repr(d))
