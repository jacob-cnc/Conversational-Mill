"""Spreadsheet-style operation table (bottom tab "Table").

One row per operation, the columns of ``convmill.app.op_table``. Select
several cells in one column and type: the value goes into all of them as
one undo step (Enter or click away to apply). Cells that do not apply to
an operation are grey and cannot be edited.
"""

from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QBrush, QColor
from PyQt5.QtWidgets import (QAbstractItemView, QHeaderView, QLabel, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

from convmill.app import op_table as T
from convmill.core.units import suffix
from convmill.gui import style

ROLE_ID = Qt.UserRole + 1
LEAD = 3                                    # #, on, kind before the editable columns


class OperationTable(QWidget):
    edit = pyqtSignal(list, str)            # [(op id, column key)], typed text
    toggled = pyqtSignal(str, bool)         # op id, enabled
    activated = pyqtSignal(str)             # op id (double-click on # or kind)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.table = QTableWidget(0, LEAD + len(T.COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked
                                   | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.AnyKeyPressed)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeToContents)
        h.setSectionResizeMode(LEAD, QHeaderView.Interactive)   # name: wide, resizable
        h.setStretchLastSection(True)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.itemChanged.connect(self._changed)
        self.table.cellDoubleClicked.connect(self._double)
        lay.addWidget(self.table, 1)
        hint = QLabel("Select cells in one column and type to change them all: a value, "
                      "120% of each, or +=0.01 / -=0.01 to shift. Empty clears. "
                      "One undo step.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self._filling = False
        self.job = None
        self.units = "inch"

    def fill(self, job, units: str) -> None:
        if self.table.state() == QAbstractItemView.EditingState:
            return                            # never pull a cell out from under the operator
        self.job, self.units = job, units
        self._filling = True
        self.table.setHorizontalHeaderLabels(
            ["#", "On", "Type"] + [self._header(c) for c in T.COLUMNS])
        self.table.setRowCount(len(job.operations))
        grey = QBrush(QColor(style.PANEL_ALT))
        for r, op in enumerate(job.operations):
            num = QTableWidgetItem(f"{r + 1:02d}")
            num.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            num.setData(ROLE_ID, op.id)
            self.table.setItem(r, 0, num)
            on = QTableWidgetItem()
            on.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            on.setCheckState(Qt.Checked if op.enabled else Qt.Unchecked)
            self.table.setItem(r, 1, on)
            spec = op.spec
            kind = QTableWidgetItem(spec.label if spec else op.kind)
            kind.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.table.setItem(r, 2, kind)
            for c, col in enumerate(T.COLUMNS, start=LEAD):
                it = QTableWidgetItem(T.text_of(col, op, units))
                if col.applies(op):
                    it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
                    if col.kind != "text":
                        it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                else:
                    it.setFlags(Qt.ItemIsEnabled)
                    it.setBackground(grey)
                self.table.setItem(r, c, it)
        if self.table.columnWidth(LEAD) < 200:
            self.table.setColumnWidth(LEAD, 220)
        self._filling = False

    def _header(self, col) -> str:
        s = suffix(col.kind, self.units)
        return f"{col.label} ({s})" if s else col.label

    def _op_id(self, row: int) -> str:
        return self.table.item(row, 0).data(ROLE_ID)

    def _changed(self, item):
        if self._filling:
            return
        r, c = item.row(), item.column()
        if c == 1:
            self.toggled.emit(self._op_id(r), item.checkState() == Qt.Checked)
            return
        if c < LEAD:
            return
        key = T.COLUMNS[c - LEAD].key
        rows = {i.row() for i in self.table.selectedItems() if i.column() == c}
        rows.add(r)
        cells = [(self._op_id(i), key) for i in sorted(rows)
                 if self.table.item(i, c).flags() & Qt.ItemIsEditable]
        self.edit.emit(cells, item.text())

    def _double(self, r, c):
        if c in (0, 2):
            self.activated.emit(self._op_id(r))
