"""Review / Edit program: an offline window for reading, checking and hand
editing a posted program (no mill connection needed).

Left: the program text, editable, with line numbers, G-code colours and
gutter marks for changed lines (bar) and findings (dot). Right: a backplot
of the text as edited (convmill/review/ngc.py reads it, so an edit shows at
once), with the motion of the cursor's line highlighted; below it Checks,
Changes (against the generated program), Summary and a review Checklist.

Save edited writes a separate .ngc. It refuses the job's own program file,
because Save regenerates that file from the job and would drop the edits.
Nothing here changes the job.
"""

from __future__ import annotations

import os
from typing import Optional

from PyQt5.QtCore import QRect, QRegularExpression, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import (QColor, QKeySequence, QPainter, QSyntaxHighlighter, QTextCharFormat,
                         QTextCursor, QTextDocument)
from PyQt5.QtWidgets import (QAction, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                             QPlainTextEdit, QPushButton, QSplitter, QTabWidget, QTextEdit,
                             QToolBar, QVBoxLayout, QWidget)

from convmill.gui import style
from convmill.gui.viewport import Viewport
from convmill.review import ngc
from convmill.simulation.toolpath import Stroke

EDIT_MARK = "; HAND-EDITED copy"


class Syntax(QSyntaxHighlighter):
    """Comments muted, G/M codes accent, axis words warm, T/S/F/H light."""
    _rx = QRegularExpression(r"(?i)(\([^)]*\)|;.*)|\b([GM]\d+(?:\.\d)?)|"
                             r"\b([XYZIJKR][-+.0-9]+)|\b([TSFHPQDN][-+.0-9]+)")

    def __init__(self, doc):
        super().__init__(doc)
        self.formats = []
        for color in (style.MUTED, style.ACCENT, style.WARN, "#8fc7ff"):
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            self.formats.append(f)

    def highlightBlock(self, text):
        it = self._rx.globalMatch(text)
        while it.hasNext():
            m = it.next()
            for g in range(1, 5):
                if m.capturedStart(g) >= 0:
                    self.setFormat(m.capturedStart(g), m.capturedLength(g), self.formats[g - 1])
                    break


class _Gutter(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def paintEvent(self, event):
        ed = self.editor
        p = QPainter(self)
        p.fillRect(event.rect(), QColor(style.PANEL))
        block = ed.firstVisibleBlock()
        current = ed.textCursor().blockNumber()
        h = ed.fontMetrics().height()
        while block.isValid():
            top = round(ed.blockBoundingGeometry(block).translated(ed.contentOffset()).top())
            if top > event.rect().bottom():
                break
            n = block.blockNumber() + 1
            if n in ed.changed:
                p.fillRect(QRect(0, top, 3, h), QColor(style.ACCENT))
            sev = ed.marks.get(n)
            if sev:
                p.setBrush(QColor(style.SEVERITY.get(sev, style.INFO)))
                p.setPen(Qt.NoPen)
                p.drawEllipse(6, top + h // 2 - 3, 7, 7)
            p.setPen(QColor(style.TEXT if n - 1 == current else style.MUTED))
            p.drawText(QRect(0, top, self.width() - 6, h), Qt.AlignRight | Qt.AlignVCenter,
                       str(n))
            block = block.next()


class CodeEdit(QPlainTextEdit):
    """Program text with line numbers and change/finding marks."""

    def __init__(self):
        super().__init__()
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        f = self.font()
        f.setFamily("Consolas" if os.name == "nt" else "DejaVu Sans Mono")
        f.setStyleHint(f.Monospace)
        self.setFont(f)
        self.changed: set = set()
        self.marks: dict = {}            # line -> worst severity
        self.syntax = Syntax(self.document())
        self.gutter = _Gutter(self)
        self.blockCountChanged.connect(self._margin)
        self.updateRequest.connect(lambda *_: self.gutter.update())
        self.cursorPositionChanged.connect(self._current)
        self._margin()

    def _margin(self, *_):
        w = 22 + self.fontMetrics().horizontalAdvance("9") * max(4, len(str(self.blockCount())))
        self.setViewportMargins(w, 0, 0, 0)
        cr = self.contentsRect()
        self.gutter.setGeometry(QRect(cr.left(), cr.top(), w, cr.height()))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._margin()

    def _current(self):
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(QColor(style.PANEL_ALT))
        sel.format.setProperty(QTextCharFormat.FullWidthSelection, True)
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        self.setExtraSelections([sel])
        self.gutter.update()

    def line(self) -> int:
        return self.textCursor().blockNumber() + 1

    def go_to(self, line: int):
        block = self.document().findBlockByNumber(max(0, line - 1))
        if not block.isValid():
            return
        c = QTextCursor(block)
        self.setTextCursor(c)
        self.centerCursor()
        self.setFocus()


class FindBar(QWidget):
    """Find / Replace for the program text (Ctrl+F, Ctrl+H)."""
    closed = pyqtSignal()

    def __init__(self, editor: CodeEdit):
        super().__init__()
        self.editor = editor
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 2, 4, 2)
        self.find_box = QLineEdit()
        self.find_box.setPlaceholderText("Find (e.g. F24, T1 M6, Z-0.55)")
        self.find_box.returnPressed.connect(self.next)
        self.replace_box = QLineEdit()
        self.replace_box.setPlaceholderText("Replace with")
        self.info = QLabel("")
        self.info.setObjectName("muted")
        row.addWidget(self.find_box, 2)
        for text, slot in (("Next", self.next), ("Previous", lambda: self.next(back=True))):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, s=slot: s())
            row.addWidget(b)
        row.addWidget(self.replace_box, 2)
        for text, slot in (("Replace", self.replace), ("Replace all", self.replace_all)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, s=slot: s())
            row.addWidget(b)
        row.addWidget(self.info)
        x = QPushButton("Close")
        x.clicked.connect(self.hide)
        row.addWidget(x)

    def open(self, replace=False):
        self.show()
        sel = self.editor.textCursor().selectedText()
        if sel and "\u2029" not in sel:
            self.find_box.setText(sel)
        (self.replace_box if replace and self.find_box.text() else self.find_box).setFocus()
        self.find_box.selectAll()

    def next(self, back=False) -> bool:
        text = self.find_box.text()
        if not text:
            return False
        flags = QTextDocument.FindBackward if back else QTextDocument.FindFlags()
        if self.editor.find(text, flags):
            self.info.setText("")
            return True
        c = self.editor.textCursor()                  # wrap around once
        c.movePosition(QTextCursor.End if back else QTextCursor.Start)
        self.editor.setTextCursor(c)
        ok = self.editor.find(text, flags)
        self.info.setText("" if ok else "Not found")
        return ok

    def replace(self):
        c = self.editor.textCursor()
        if c.hasSelection() and c.selectedText().lower() == self.find_box.text().lower():
            c.insertText(self.replace_box.text())
        self.next()

    def replace_all(self) -> int:
        text, new = self.find_box.text(), self.replace_box.text()
        if not text:
            return 0
        doc = self.editor.document()
        c = QTextCursor(doc)
        c.beginEditBlock()                             # one Undo for the lot
        k = 0
        found = doc.find(text, 0)
        while not found.isNull():
            found.insertText(new)
            k += 1
            found = doc.find(text, found.position())
        c.endEditBlock()
        self.info.setText(f"Replaced {k}")
        return k


def _checklist(r: ngc.Reading) -> list:
    """Things to confirm before running, filled in from the program."""
    tools = " ".join(dict.fromkeys(f"T{t.number}" for t in r.tools)) or "none"
    offsets = " ".join(sorted({s.offset for s in r.segments})) or "G54"
    deepest = f"Z{r.extents[2]:.4f}".rstrip("0").rstrip(".") if r.extents else "-"
    if r.units == "mm" and r.extents:
        deepest = f"Z{r.extents[2] * 25.4:.3f}".rstrip("0").rstrip(".")
    rpms = sorted({v for t in r.tools for v in t.rpm})
    return [
        f"Units: the program says {r.units or 'nothing (no G20/G21)'}; the drawing agrees",
        f"Work offsets {offsets} are set on the mill for this setup",
        f"Tools {tools} are in the spindle table with measured lengths",
        "After each tool change the first move is a rapid well above the part",
        "Spindle speeds " + (", ".join(f"S{v:g}" for v in rpms) or "(none)") +
        " and feeds suit the material and tools",
        f"Deepest cut {deepest} matches the drawing and leaves the vise/fixture clear",
        "Every line in Checks is fixed or understood",
        "The program ends with M5 and M2 (or M30) and parks Z up",
        "Edited lines (green bar) were each read twice",
    ]


class ReviewWindow(QMainWindow):
    """Offline review and hand editing of one program."""

    def __init__(self, text: str, source: str = "", *, units: str = "inch",
                 features=(), limits: Optional[ngc.Limits] = None,
                 protected: str = "", start_dir: str = "", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.setWindowTitle("Review / Edit program")
        self.resize(1500, 900)
        self.units = units
        self.limits = limits or ngc.Limits()
        self.features = list(features)
        self.protected = os.path.abspath(protected) if protected else ""
        self.start_dir = start_dir or os.path.expanduser("~")
        self.reading: Optional[ngc.Reading] = None
        self._line_strokes = []

        tb = QToolBar("Review")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tb)

        def act(text, slot, shortcut=None, tip=""):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            a.setToolTip(tip or text)
            tb.addAction(a)
            return a

        self.a_open = act("Open NGC...", self.open_file, "Ctrl+O",
                          "Review any .ngc file (an earlier edit, another job, a SIM copy)")
        self.a_save = act("Save edited as...", self.save_edited, "Ctrl+S",
                          "Write the edited program to its own .ngc (never the job's "
                          "program, which Save regenerates)")
        tb.addSeparator()
        self.a_undo = act("Undo", lambda: self.code.undo(), "Ctrl+Z")
        self.a_redo = act("Redo", lambda: self.code.redo(), "Ctrl+Y")
        self.a_find = act("Find/Replace", lambda: self.find_bar.open(), "Ctrl+F")
        rep = QAction(self)
        rep.setShortcut(QKeySequence("Ctrl+H"))
        rep.triggered.connect(lambda: self.find_bar.open(replace=True))
        self.addAction(rep)
        self.a_next = act("Next check", self.next_finding, "F8",
                          "Jump to the next line with a check")
        self.a_revert = act("Revert", self.revert,
                            tip="Throw away the edits and go back to the program as opened")
        tb.addSeparator()
        self.a_close = act("Close", self.close, "Ctrl+W")

        # left: code + find bar
        self.code = CodeEdit()
        self.find_bar = FindBar(self.code)
        self.find_bar.hide()
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(0)
        self.source_label = QLabel("")
        self.source_label.setObjectName("muted")
        self.source_label.setContentsMargins(6, 3, 6, 3)
        lv.addWidget(self.source_label)
        lv.addWidget(self.code, 1)
        lv.addWidget(self.find_bar)

        # right: backplot + tabs
        self.view = Viewport()
        self.view.units = units
        self.view.caption = ("Backplot of the text as edited (offline reader). LinuxCNC SIM "
                             "or the mill's Edit tab is the final check.")
        views = QWidget()
        vrow = QHBoxLayout(views)
        vrow.setContentsMargins(6, 4, 6, 0)
        for key, label in (("top", "Top"), ("front", "Front"), ("iso", "Iso")):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=key: self.view.set_view(k))
            vrow.addWidget(b)
        fit = QPushButton("Fit")
        fit.clicked.connect(self.view.fit)
        vrow.addWidget(fit)
        vrow.addStretch(1)
        self.plot_note = QLabel("Cursor line is highlighted")
        self.plot_note.setObjectName("muted")
        vrow.addWidget(self.plot_note)
        top = QWidget()
        tv = QVBoxLayout(top)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(0)
        tv.addWidget(views)
        tv.addWidget(self.view, 1)

        self.tabs = QTabWidget()
        self.checks = QListWidget()
        self.checks.setWordWrap(True)
        self.checks.itemActivated.connect(self._jump)
        self.checks.itemClicked.connect(self._jump)
        self.change_list = QListWidget()
        self.change_list.setWordWrap(True)
        self.change_list.itemActivated.connect(self._jump)
        self.change_list.itemClicked.connect(self._jump)
        self.summary = QPlainTextEdit()
        self.summary.setReadOnly(True)
        self.checklist = QListWidget()
        self.checklist.itemChanged.connect(lambda _i: self._status())
        self.tabs.addTab(self.checks, "Checks")
        self.tabs.addTab(self.change_list, "Changes")
        self.tabs.addTab(self.summary, "Summary")
        self.tabs.addTab(self.checklist, "Checklist")

        right = QSplitter(Qt.Vertical)
        right.addWidget(top)
        right.addWidget(self.tabs)
        right.setStretchFactor(0, 1)
        right.setSizes([560, 300])
        self.split = QSplitter(Qt.Horizontal)
        self.split.addWidget(left)
        self.split.addWidget(right)
        self.split.setSizes([700, 800])
        self.setCentralWidget(self.split)

        self.status = QLabel("")
        self.statusBar().addPermanentWidget(self.status)

        self._timer = QTimer(self, singleShot=True, interval=350)
        self._timer.timeout.connect(self.recheck)
        self.code.textChanged.connect(self._timer.start)
        self.code.cursorPositionChanged.connect(self._cursor)
        self.load(text, source)

    # -- content -----------------------------------------------------------
    def load(self, text: str, source: str, path: str = ""):
        """Show a program; edits are compared against this text."""
        self.original = text
        self.saved_text = text
        self.source = source
        self.path = path                         # file last saved/opened ("" = generated)
        self.source_label.setText(source)
        self.code.setPlainText(text)
        self.code.document().clearUndoRedoStacks()
        self._fresh_checklist = True
        self.recheck()
        self.view.fit()

    def text(self) -> str:
        return self.code.toPlainText()

    def dirty(self) -> bool:
        return self.text() != self.saved_text

    def recheck(self):
        self._timer.stop()
        text = self.text()
        r = ngc.read(text, self.limits, units_hint=self.units)
        self.reading = r
        chs = ngc.changes(self.original, text)
        self.code.changed = ngc.changed_lines(chs)
        marks = {}
        rank = {"error": 0, "warning": 1, "approval": 1, "info": 2}
        for f in r.findings:
            if f.line not in marks or rank[f.severity] < rank[marks[f.line]]:
                marks[f.line] = f.severity
        self.code.marks = marks
        self.code.gutter.update()

        self.checks.clear()
        for f in r.findings:
            it = QListWidgetItem(f"Line {f.line}  {f.severity}: {f.message}")
            it.setForeground(QColor(style.SEVERITY.get(f.severity, style.INFO)))
            it.setData(Qt.UserRole, f.line)
            self.checks.addItem(it)
        if not r.findings:
            it = QListWidgetItem("No problems found by the offline reader. LinuxCNC SIM "
                                 "or the mill's Edit tab is still the final check.")
            it.setForeground(QColor(style.MUTED))
            self.checks.addItem(it)
        c = r.counts()
        self.tabs.setTabText(0, f"Checks ({c['error'] + c['warning']})"
                             if c["error"] + c["warning"] else "Checks")

        self.change_list.clear()
        for ch in chs:
            before = " | ".join(ch.before)[:70]
            after = " | ".join(ch.after)[:70]
            detail = {"changed": f"{before}  ->  {after}", "added": after,
                      "removed": before}[ch.tag]
            it = QListWidgetItem(f"{ch.label()}:  {detail}")
            it.setData(Qt.UserRole, ch.new[0])
            self.change_list.addItem(it)
        if not chs:
            self.change_list.addItem("No edits yet.")
        self.tabs.setTabText(1, f"Changes ({len(chs)})" if chs else "Changes")

        self.summary.setPlainText(ngc.summary(r, self.units))
        if self._fresh_checklist:
            self._fresh_checklist = False
            self.checklist.blockSignals(True)
            self.checklist.clear()
            for item in _checklist(r):
                it = QListWidgetItem(item)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Unchecked)
                self.checklist.addItem(it)
            self.checklist.blockSignals(False)
        self._plot()
        self._status()

    def _plot(self):
        r = self.reading
        cur = self.code.line()
        strokes = {"program": [Stroke(s.kind, s.points) for s in r.segments]}
        here = [Stroke(s.kind if s.kind != "rapid" else "rapid", s.points)
                for s in r.segments_at(cur)]
        sel = ()
        if here:
            strokes["line"] = here
            sel = ("line",)
        self.view.set_content(self.features, strokes, sel, (),
                              f"Line {cur}" if here else "")

    def _cursor(self):
        if self.reading is not None:
            self._plot()
            self._status()

    def _status(self):
        r = self.reading
        if r is None:
            return
        c = r.counts()
        n = len(self.code.changed)
        done = sum(self.checklist.item(i).checkState() == Qt.Checked
                   for i in range(self.checklist.count()))
        save = "unsaved edits" if self.dirty() else ("saved" if self.path else "as generated")
        self.status.setText(
            f"  Line {self.code.line()} of {self.code.blockCount()}  \u00b7  "
            f"{n} line{'' if n == 1 else 's'} changed  \u00b7  {c['error']} errors, "
            f"{c['warning']} warnings  \u00b7  checklist {done}/{self.checklist.count()}  "
            f"\u00b7  {save}  ")
        self.setWindowTitle(("* " if self.dirty() else "") + "Review / Edit program - " +
                            (os.path.basename(self.path) if self.path else self.source))

    def _jump(self, item):
        line = item.data(Qt.UserRole)
        if line:
            self.code.go_to(int(line))

    def next_finding(self):
        if self.reading is None:
            return
        self.recheck()
        cur = self.code.line()
        lines = sorted({f.line for f in self.reading.findings})
        if not lines:
            self.statusBar().showMessage("No checks to visit.", 4000)
            return
        nxt = next((n for n in lines if n > cur), lines[0])
        self.code.go_to(nxt)
        f = next(f for f in self.reading.findings if f.line == nxt)
        self.statusBar().showMessage(f"Line {nxt}: {f.message}", 8000)

    # -- files -------------------------------------------------------------
    def _ask_keep(self) -> bool:
        """True when it is fine to drop the current text."""
        if not self.dirty():
            return True
        ans = QMessageBox.question(self, "Review / Edit program",
                                   "Save the edited program first?",
                                   QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
                                   QMessageBox.Save)
        if ans == QMessageBox.Save:
            return self.save_edited()
        return ans == QMessageBox.Discard

    def open_file(self, path: str = ""):
        if not self._ask_keep():
            return False
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open program", self.start_dir,
                                                  "LinuxCNC program (*.ngc *.nc *.tap);;"
                                                  "All files (*)")
        if not path:
            return False
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as e:
            QMessageBox.warning(self, "Open program", str(e))
            return False
        self.start_dir = os.path.dirname(path)
        self.load(text, path, path)
        return True

    def default_save_path(self) -> str:
        base = self.path or self.protected
        if base:
            stem, _ = os.path.splitext(base)
            if not stem.endswith("-edited"):
                stem += "-edited"
            return stem + ".ngc"
        return os.path.join(self.start_dir, "program-edited.ngc")

    def save_edited(self, path: str = "") -> bool:
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Save edited program as",
                                                  self.default_save_path(),
                                                  "LinuxCNC program (*.ngc)")
        if not path:
            return False
        if not path.lower().endswith((".ngc", ".nc", ".tap")):
            path += ".ngc"
        if self.protected and os.path.abspath(path) == self.protected:
            QMessageBox.information(
                self, "Save edited program",
                f"{os.path.basename(path)} is this job's own program: Save in the main "
                "window rewrites it from the job, which would lose these edits.\n\n"
                "Save the edit under another name (for example "
                f"{os.path.basename(self.default_save_path())}), or change the job and "
                "generate again so the change is kept.")
            return False
        if self.reading is not None and self.reading.counts()["error"]:
            ans = QMessageBox.question(
                self, "Save edited program",
                f"{self.reading.counts()['error']} check(s) are errors LinuxCNC is likely to "
                "refuse. Save anyway?", QMessageBox.Save | QMessageBox.Cancel,
                QMessageBox.Cancel)
            if ans != QMessageBox.Save:
                return False
        self._mark_edited()
        text = self.text()
        if not text.endswith("\n"):
            text += "\n"
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
        except OSError as e:
            QMessageBox.warning(self, "Save edited program", str(e))
            return False
        self.path = path
        self.saved_text = self.text()
        self.start_dir = os.path.dirname(path)
        self.statusBar().showMessage(f"Saved {os.path.basename(path)}", 8000)
        self._status()
        return True

    def _mark_edited(self):
        """Put one comment at the top saying this is a hand edit, so nobody
        takes it for the CAM's output later."""
        if not self.code.changed or self.text().startswith(EDIT_MARK):
            return
        src = os.path.basename(self.source) if self.source else "the generated program"
        c = QTextCursor(self.code.document())
        c.movePosition(QTextCursor.Start)
        c.insertText(f"{EDIT_MARK} of {src}: CAM Generate/Save does not keep these edits\n")
        self.recheck()

    def revert(self):
        if self.text() == self.original:
            return
        ans = QMessageBox.question(self, "Revert", "Throw away all edits since the program "
                                   "was opened?", QMessageBox.Discard | QMessageBox.Cancel,
                                   QMessageBox.Cancel)
        if ans == QMessageBox.Discard:
            c = QTextCursor(self.code.document())          # undoable, unlike setPlainText
            c.select(QTextCursor.Document)
            c.insertText(self.original)
            self.recheck()

    def closeEvent(self, e):
        if self._ask_keep():
            e.accept()
        else:
            e.ignore()
