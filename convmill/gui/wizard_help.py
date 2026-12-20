"""Toolpath help (convmill/assist/help.py): five questions per toolpath kind."""

from __future__ import annotations

from html import escape

from PyQt5.QtWidgets import QDialog, QHBoxLayout, QListWidget, QTextBrowser

from convmill.assist import help as H
from convmill.core import registry


class HelpDialog(QDialog):
    def __init__(self, kind: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Toolpath help")
        self.resize(820, 520)
        lay = QHBoxLayout(self)
        self.list = QListWidget()
        self.list.setMaximumWidth(180)
        self.kinds = H.kinds()
        for k in self.kinds:
            spec = registry.operation_kind(k)
            self.list.addItem(spec.label if spec else k)
        self.text = QTextBrowser()
        lay.addWidget(self.list)
        lay.addWidget(self.text, 1)
        self.list.currentRowChanged.connect(self._show)
        self.list.setCurrentRow(self.kinds.index(kind) if kind in self.kinds else 0)

    def _show(self, row: int) -> None:
        if row < 0:
            return
        k = self.kinds[row]
        spec = registry.operation_kind(k)
        parts = [f"<h2>{escape(spec.label if spec else k)}</h2>"]
        for q, a in H.topic(k):
            parts.append(f"<h4>{escape(q)}</h4><p>{escape(a)}</p>")
        self.text.setHtml("".join(parts))
