"""Left-hand lists (program, geometry, setup) and the findings panel."""

from __future__ import annotations

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QBrush, QColor
from PyQt5.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView,
                             QLabel, QListWidget, QListWidgetItem, QPushButton, QTableWidget,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QCheckBox,
                             QLineEdit)

from convmill.core.model import WORK_OFFSETS
from convmill.gui import style
from convmill.gui.forms import RecordForm

ROLE_ID = Qt.UserRole


class ProgramPanel(QWidget):
    """Operation tree: order, enable, name, tool and status."""

    selected = pyqtSignal(list)            # op ids
    reordered = pyqtSignal(list)           # new op id order
    toggled = pyqtSignal(str, bool)
    action = pyqtSignal(str, str)          # (action, op id)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["", "#", "Operation", "Tool", "", "Grp"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setDragDropMode(QAbstractItemView.InternalMove)
        self.tree.setDefaultDropAction(Qt.MoveAction)
        h = self.tree.header()
        h.setStretchLastSection(False)
        for col, mode in ((0, QHeaderView.ResizeToContents), (1, QHeaderView.ResizeToContents),
                          (2, QHeaderView.Stretch), (3, QHeaderView.ResizeToContents),
                          (4, QHeaderView.ResizeToContents), (5, QHeaderView.ResizeToContents)):
            h.setSectionResizeMode(col, mode)
        self.tree.itemSelectionChanged.connect(
            lambda: self.selected.emit([i.data(0, ROLE_ID) for i in self.tree.selectedItems()]))
        self.tree.itemChanged.connect(self._changed)
        self.tree.model().rowsMoved.connect(self._moved)
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        for label, act in (("Up", "up"), ("Down", "down"), ("Duplicate", "duplicate"),
                           ("Delete", "delete")):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, a=act: self._act(a))
            row.addWidget(b)
        lay.addLayout(row)
        self._filling = False

    def _act(self, act):
        for i in self.tree.selectedItems()[:1]:
            self.action.emit(act, i.data(0, ROLE_ID))

    def fill(self, job, status: dict, selected=()):
        self._filling = True
        self.tree.clear()
        for n, op in enumerate(job.operations, 1):
            tool = "" if op.is_event or op.tool is None else f"T{op.tool}"
            sev = status.get(op.id, "")
            mark = {"error": "!", "approval": "?", "warning": "~"}.get(sev, "")
            grp = job.group_of(op.id)
            glabel = "" if grp is None else \
                f"G{job.groups.index(grp) + 1}" + ("L" if grp.lock else "")
            it = QTreeWidgetItem(["", f"{n:02d}", op.name, tool, mark, glabel])
            it.setData(0, ROLE_ID, op.id)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsDragEnabled)
            it.setFlags(it.flags() & ~Qt.ItemIsDropEnabled)
            it.setCheckState(0, Qt.Checked if op.enabled else Qt.Unchecked)
            if sev:
                it.setForeground(4, QBrush(QColor(style.SEVERITY[sev])))
            if grp is not None:
                it.setForeground(5, QBrush(QColor(style.MUTED)))
                it.setToolTip(5, f"{grp.name}{' (locked: runs together)' if grp.lock else ''}"
                                 f"{'' if grp.enabled else ' (suppressed)'}")
            if not op.enabled or (grp is not None and not grp.enabled):
                for c in range(1, 4):
                    it.setForeground(c, QBrush(QColor(style.MUTED)))
            if op.is_event:
                it.setForeground(2, QBrush(QColor(style.APPROVE if op.enabled else style.MUTED)))
            self.tree.addTopLevelItem(it)
            if op.id in selected:
                it.setSelected(True)
        self._filling = False

    def _changed(self, item, col):
        if not self._filling and col == 0:
            self.toggled.emit(item.data(0, ROLE_ID), item.checkState(0) == Qt.Checked)

    def _moved(self, *_):
        if not self._filling:
            ids = [self.tree.topLevelItem(i).data(0, ROLE_ID)
                   for i in range(self.tree.topLevelItemCount())]
            self.reordered.emit(ids)


class GeometryPanel(QWidget):
    selected = pyqtSignal(list)
    action = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setAlternatingRowColors(True)
        self.list.itemSelectionChanged.connect(
            lambda: self.selected.emit([i.data(ROLE_ID) for i in self.list.selectedItems()]))
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        for label, act in (("Duplicate…", "duplicate"), ("Delete", "delete")):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, a=act: self._act(a))
            row.addWidget(b)
        lay.addLayout(row)

    def _act(self, act):
        for i in self.list.selectedItems()[:1]:
            self.action.emit(act, i.data(ROLE_ID))

    def fill(self, job, selected=()):
        self.list.blockSignals(True)
        self.list.clear()
        from convmill.core import registry
        for f in job.features:
            users = len(job.users_of(f.id))
            k = registry.feature_kind(f.kind)
            label = k.label if k else f.kind
            pats = [g.name for g in job.features
                    if g.kind == "pattern" and g.params.source == f.id]
            use = f"used by {users}" + (f" · in {', '.join(pats)}" if pats else "")
            if f.kind == "pattern":
                src = job.feature(f.params.source)
                label = f"{f.params.layout.title()} pattern of {src.name if src else '?'}"
            it = QListWidgetItem(f"{f.name}\n    {label} · {use}")
            it.setData(ROLE_ID, f.id)
            if not users and not pats:
                it.setForeground(QBrush(QColor(style.MUTED)))
            self.list.addItem(it)
            if f.id in selected:
                it.setSelected(True)
        self.list.blockSignals(False)


class SetupPanel(QWidget):
    """Job settings, work offsets and the loaded tool table."""

    changing = pyqtSignal()
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(6, 6, 6, 6)
        self.form_host = QVBoxLayout()
        self.lay.addLayout(self.form_host)
        t = QLabel("Work offsets (blanks)")
        t.setObjectName("muted")
        self.lay.addWidget(t)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["On", "Offset", "Label"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setFixedHeight(150)
        self.lay.addWidget(self.table)
        row = QHBoxLayout()
        self.add_btn = QPushButton("Add offset")
        self.del_btn = QPushButton("Remove")
        row.addWidget(self.add_btn)
        row.addWidget(self.del_btn)
        row.addStretch(1)
        self.lay.addLayout(row)
        t = QLabel("Fixtures (clamps and vises, checked by the material simulation)")
        t.setObjectName("muted")
        self.lay.addWidget(t)
        frow = QHBoxLayout()
        self.fixture_pick = QComboBox()
        self.fixture_pick.currentIndexChanged.connect(self._show_fixture)
        self.fix_add_btn = QPushButton("Add fixture")
        self.fix_del_btn = QPushButton("Remove")
        self.fix_add_btn.clicked.connect(self._add_fixture)
        self.fix_del_btn.clicked.connect(self._remove_fixture)
        frow.addWidget(self.fixture_pick, 1)
        frow.addWidget(self.fix_add_btn)
        frow.addWidget(self.fix_del_btn)
        self.lay.addLayout(frow)
        self.fixture_host = QVBoxLayout()
        self.lay.addLayout(self.fixture_host)
        self.fixture_form = None
        self.units = "inch"
        t = QLabel("Tool table (read-only: edit tools in the mill)")
        t.setObjectName("muted")
        self.lay.addWidget(t)
        self.tools = QListWidget()
        self.tools.setAlternatingRowColors(True)
        self.lay.addWidget(self.tools, 1)
        self.job = None
        self.form = None

    def fill(self, job, units, snapshot):
        self.job = job
        self.units = units
        self._fill_fixtures(self.fixture_pick.currentIndex())
        if self.form is not None:          # never delete a form under its own signal
            self.form.hide()
            self.form.deleteLater()
        self.form = RecordForm(job, units)
        self.form.changing.connect(self.changing)
        self.form.changed.connect(lambda _n: self.changed.emit())
        self.form_host.addWidget(self.form)
        self.table.setRowCount(0)
        for p in job.placements:
            r = self.table.rowCount()
            self.table.insertRow(r)
            cb = QCheckBox()
            cb.setChecked(p.enabled)
            cb.toggled.connect(lambda v, pl=p: self._set(pl, "enabled", v))
            self.table.setCellWidget(r, 0, cb)
            combo = QComboBox()
            combo.addItems(WORK_OFFSETS)
            combo.setCurrentText(p.work_offset)
            combo.currentTextChanged.connect(lambda v, pl=p: self._set(pl, "work_offset", v))
            self.table.setCellWidget(r, 1, combo)
            edit = QLineEdit(p.label)
            edit.editingFinished.connect(lambda pl=p, e=edit: self._set(pl, "label", e.text()))
            self.table.setCellWidget(r, 2, edit)
        self.tools.clear()
        if snapshot is None:
            self.tools.addItem("No tool table loaded (Tools > Load tool table)")
        else:
            for n in sorted(snapshot.tools):
                rec = snapshot.tools[n]
                it = QListWidgetItem(rec.label + (f"  {rec.note.strip()}" if rec.note.strip() else ""))
                if rec.status == "invalid":
                    it.setForeground(QBrush(QColor(style.ERROR)))
                    it.setToolTip(rec.problem)
                elif rec.status == "untagged":
                    it.setForeground(QBrush(QColor(style.WARN)))
                    it.setToolTip("No explicit tool fields: only the diameter is used")
                self.tools.addItem(it)

    def _set(self, placement, name, value):
        if getattr(placement, name) == value:
            return
        self.changing.emit()
        setattr(placement, name, value)
        self.changed.emit()

    def _fill_fixtures(self, index):
        self.fixture_pick.blockSignals(True)
        self.fixture_pick.clear()
        for f in self.job.fixtures:
            self.fixture_pick.addItem(f.name or "Fixture")
        if self.job.fixtures:
            self.fixture_pick.setCurrentIndex(min(max(index, 0), len(self.job.fixtures) - 1))
        self.fixture_pick.blockSignals(False)
        self.fix_del_btn.setEnabled(bool(self.job.fixtures))
        self._show_fixture()

    def _show_fixture(self, *_):
        if self.fixture_form is not None:
            self.fixture_form.hide()
            self.fixture_form.deleteLater()
            self.fixture_form = None
        i = self.fixture_pick.currentIndex()
        if self.job is None or not 0 <= i < len(self.job.fixtures):
            return
        self.fixture_form = RecordForm(self.job.fixtures[i], self.units)
        self.fixture_form.changing.connect(self.changing)
        self.fixture_form.changed.connect(self._fixture_changed)
        self.fixture_host.addWidget(self.fixture_form)

    def _fixture_changed(self, _name=None):
        i = self.fixture_pick.currentIndex()
        if 0 <= i < len(self.job.fixtures):
            self.fixture_pick.setItemText(i, self.job.fixtures[i].name or "Fixture")
        self.changed.emit()

    def _add_fixture(self):
        from convmill.core.model import Fixture
        self.changing.emit()
        self.job.fixtures.append(Fixture(name=f"Clamp {len(self.job.fixtures) + 1}"))
        self._fill_fixtures(len(self.job.fixtures) - 1)
        self.changed.emit()

    def _remove_fixture(self):
        i = self.fixture_pick.currentIndex()
        if not 0 <= i < len(self.job.fixtures):
            return
        self.changing.emit()
        del self.job.fixtures[i]
        self._fill_fixtures(i)
        self.changed.emit()

    def selected_placement_row(self) -> int:
        return self.table.currentRow()


class FindingsPanel(QWidget):
    activated = pyqtSignal(str)            # subject id
    accept = pyqtSignal(object)            # Finding
    accept_tool = pyqtSignal(str)          # op id

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["", "Finding"])
        self.tree.setRootIsDecorated(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tree.itemDoubleClicked.connect(
            lambda it, _c: self.activated.emit(it.data(0, ROLE_ID).subject))
        self.tree.itemSelectionChanged.connect(self._sel)
        lay.addWidget(self.tree, 1)
        side = QVBoxLayout()
        self.accept_btn = QPushButton("Accept")
        self.accept_btn.setToolTip("Accept this approval. It is asked again if its inputs change.")
        self.tool_btn = QPushButton("Use current tool")
        self.accept_btn.clicked.connect(self._accept)
        self.tool_btn.clicked.connect(self._tool)
        side.addWidget(self.accept_btn)
        side.addWidget(self.tool_btn)
        side.addStretch(1)
        lay.addLayout(side)
        self._sel()

    def current(self):
        items = self.tree.selectedItems()
        return items[0].data(0, ROLE_ID) if items else None

    def _sel(self):
        f = self.current()
        self.accept_btn.setEnabled(bool(f and f.severity == "approval" and not f.accepted))
        self.tool_btn.setEnabled(bool(f and f.code == "tool_changed"))

    def _accept(self):
        f = self.current()
        if f:
            self.accept.emit(f)

    def _tool(self):
        f = self.current()
        if f:
            self.accept_tool.emit(f.subject)

    def fill(self, findings):
        self.tree.clear()
        for f in findings:
            label = f.severity.upper() + (" (accepted)" if f.accepted else "")
            it = QTreeWidgetItem([label, f.message])
            it.setData(0, ROLE_ID, f)
            it.setForeground(0, QBrush(QColor(style.MUTED if f.accepted
                                              else style.SEVERITY[f.severity])))
            it.setToolTip(1, f.message)
            self.tree.addTopLevelItem(it)
        self._sel()
