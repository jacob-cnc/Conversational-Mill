"""Parameter forms generated from record field metadata.

Numeric fields show values in the display units with no expressions or
suffix parsing (A5). A field the operator did not touch is never rewritten,
so unrounded model values survive display rounding. Blank means unset.
"""

from __future__ import annotations

import dataclasses

from PyQt5.QtCore import QTimer, pyqtSignal
from PyQt5.QtGui import QDoubleValidator, QIntValidator
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout,
                             QLabel, QLineEdit, QPlainTextEdit, QWidget)

from convmill.core.record import (BOOL, CHOICE, COUNT, LENGTH, NONE, TEXT, Record)
from convmill.core.units import decimals, from_display, suffix, to_display

LIVE_COMMIT_MS = 600


class CommitTextEdit(QPlainTextEdit):
    """Plain text editor that commits once, when focus leaves it."""

    committed = pyqtSignal(str)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.committed.emit(self.toPlainText())


PRETTY = {
    "by_blank": "Complete blank", "by_operation": "Toolpath", "by_tool": "Tool",
    "surface": "Above surface", "absolute": "Absolute Z", "inherit": "Inherit",
    "percent": "Percent", "r_plane": "R plane (G99)", "initial": "Retract (G98)",
    "chip_break": "Chip break (G73)", "peck": "Peck (G83)", "standard": "Standard (G81)",
    "spot": "Spot (G82)", "unit_independent": "Unit independent",
    "placement": "Work offset", "program": "Program",
}


def pretty(value) -> str:
    return PRETTY.get(value, str(value).replace("_", " ").capitalize())


class RecordForm(QWidget):
    """Edits one record in place. ``changing`` fires before a write (for
    undo); ``changed`` after."""

    changing = pyqtSignal()
    changed = pyqtSignal(str)

    def __init__(self, record: Record, units: str, parent=None, skip=(), title_case=True,
                 pictures=None):
        super().__init__(parent)
        self.record, self.units = record, units
        self.pictures = pictures or {}          # field -> picture options (gui/pictures.py)
        self.layout_ = QFormLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setHorizontalSpacing(10)
        self.layout_.setVerticalSpacing(6)
        # Long labels go above their field when the inspector is narrow, so
        # nothing is cut off at the right edge (no horizontal scrolling).
        self.layout_.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.editors: dict = {}
        for f in record.form_fields():
            if f.name in skip:
                continue
            meta = f.metadata
            nested = meta.get("record")
            if nested is not None and not meta.get("many"):
                sub = getattr(record, f.name)
                if sub is None:
                    continue
                box = QGroupBox(meta.get("label") or pretty(f.name))
                box.setProperty("inspectKey", f.name)      # F12 names (gui/inspect.py)
                inner = RecordForm(sub, units, box)
                inner.changing.connect(self.changing)
                inner.changed.connect(lambda n, fn=f.name: self.changed.emit(f"{fn}.{n}"))
                lay = QHBoxLayout(box)
                lay.setContentsMargins(6, 4, 6, 4)
                lay.addWidget(inner)
                self.layout_.addRow(box)
                continue
            w = self._editor(f)
            if w is None:
                continue
            w.setProperty("inspectKey", f.name)
            label = QLabel(meta.get("label") or pretty(f.name))
            label.setWordWrap(True)
            if meta.get("help"):
                label.setToolTip(meta["help"])
                w.setToolTip(meta["help"])
            if f.name in self.pictures:            # pictures get the full width
                self.layout_.addRow(label)
                self.layout_.addRow(w)
                continue
            self.layout_.addRow(label, w)

    # -- editors -----------------------------------------------------------
    def _editor(self, f):
        meta, kind = f.metadata, f.metadata.get("unit", NONE)
        value = getattr(self.record, f.name)
        if kind == BOOL:
            w = QCheckBox()
            w.setChecked(bool(value))
            w.toggled.connect(lambda v, n=f.name: self._set(n, bool(v)))
            return w
        if kind == CHOICE and f.name in self.pictures:
            from convmill.gui.pictures import PictureChoice
            allowed = meta.get("choices") or ()
            opts = [o for o in self.pictures[f.name] if o[0] in allowed]
            w = PictureChoice(opts, value)
            w.chosen.connect(lambda v, n=f.name: self._set(n, v))
            return w
        if kind == CHOICE:
            w = QComboBox()
            w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            w.setMinimumContentsLength(10)
            for c in meta.get("choices") or ():
                w.addItem(pretty(c), c)
            idx = w.findData(value)
            w.setCurrentIndex(max(idx, 0))
            w.currentIndexChanged.connect(lambda _i, n=f.name, box=w: self._set(n, box.currentData()))
            return w
        if kind == TEXT:
            if f.name in ("text", "notes"):
                w = CommitTextEdit(value or "")
                w.setFixedHeight(110 if f.name == "text" else 70)
                w.committed.connect(lambda text, n=f.name: self._set(n, text))
                return w
            w = QLineEdit(value or "")
            w.editingFinished.connect(lambda n=f.name, box=w: self._set(n, box.text()))
            return w
        if kind == NONE:
            if f.name == "points":
                w = CommitTextEdit("\n".join(
                    ", ".join(f"{to_display(v, LENGTH, self.units):.4f}" for v in pt[:2])
                    for pt in (value or [])))
                w.setPlaceholderText("X, Y per line")
                w.setFixedHeight(120)
                w.committed.connect(self._set_points)
                return w
            return None
        return self._number(f, kind, value)

    def _number(self, f, kind, value):
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        edit = QLineEdit()
        edit.setProperty("inspectKey", f.name)
        edit.setMinimumWidth(90)
        if kind == COUNT:
            edit.setValidator(QIntValidator(edit))
        else:
            v = QDoubleValidator(edit)
            v.setNotation(QDoubleValidator.StandardNotation)
            edit.setValidator(v)
        shown = self._show(value, kind)
        edit.setText(shown)
        edit.setProperty("unset", value is None and f.default is None)
        edit.setPlaceholderText("not set")
        edit.editingFinished.connect(
            lambda n=f.name, e=edit, k=kind: self._set_number(n, e, k))
        # Commit after a short pause in typing too, so the view never shows
        # a value other than the one in the box (Jacob, 2026-12-17).
        pause = QTimer(edit, singleShot=True, interval=LIVE_COMMIT_MS)
        pause.timeout.connect(
            lambda n=f.name, e=edit, k=kind: self._set_number(n, e, k, live=True))
        edit.textEdited.connect(lambda _t, t=pause: t.start())
        edit.editingFinished.connect(pause.stop)
        lay.addWidget(edit, 1)
        unit = QLabel(suffix(kind, self.units))
        unit.setObjectName("muted")
        unit.setMinimumWidth(48)
        lay.addWidget(unit)
        self.editors[f.name] = edit
        return box

    def _show(self, value, kind) -> str:
        if value is None:
            return ""
        v = to_display(value, kind, self.units)
        if kind == COUNT:
            return str(int(v))
        text = f"{v:.{decimals(kind, self.units)}f}"
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text or "0"

    # -- writes ------------------------------------------------------------
    def _set(self, name, value):
        if getattr(self.record, name) == value:
            return
        self.changing.emit()
        setattr(self.record, name, value)
        self.changed.emit(name)

    def _set_number(self, name, edit, kind, live=False):
        """Commit the box. ``live``: called after a typing pause, so a
        half-typed number is left alone instead of being reset."""
        shown = self._show(getattr(self.record, name), kind)   # the value as it is now
        text = edit.text().strip()
        if text == shown:
            return                                   # unchanged: keep the exact value
        fld_ = next(f for f in dataclasses.fields(self.record) if f.name == name)
        if text == "" and "Optional" not in str(fld_.type):
            edit.setText(shown)                      # a required number can't be blank
            return
        if text == "":
            value = None
        else:
            try:
                value = int(text) if kind == COUNT else from_display(float(text), kind, self.units)
            except ValueError:
                if not live:
                    edit.setText(shown)
                return
        meta = next(f for f in dataclasses.fields(self.record) if f.name == name).metadata
        lo = meta.get("minimum")
        if value is not None and lo is not None and to_display(value, kind, self.units) < lo:
            if not live:
                edit.setText(shown)
            return
        edit.setProperty("unset", value is None)
        edit.style().unpolish(edit)
        edit.style().polish(edit)
        self._set(name, value)

    def _set_points(self, text):
        pts = []
        for line in text.splitlines():
            parts = [p for p in line.replace(";", ",").replace("\t", ",").split(",") if p.strip()]
            if len(parts) < 2:
                continue
            try:
                pts.append([from_display(float(parts[0]), LENGTH, self.units),
                            from_display(float(parts[1]), LENGTH, self.units)])
            except ValueError:
                continue
        if pts != self.record.points:
            self._set("points", pts)
