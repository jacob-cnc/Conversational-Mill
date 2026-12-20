"""Fix buttons beside the Findings list (convmill/assist/fixes.py).

``attach(window)`` adds up to three buttons under the panel's Accept and
Use current tool buttons and keeps them in step with the selected finding.
It only uses the panel's public widgets, so the panel itself is unchanged.
"""

from __future__ import annotations

from PyQt5.QtWidgets import QPushButton, QWidget

from PyQt5.QtCore import Qt

from convmill.assist import fixes as F

ROLE = Qt.UserRole                                   # FindingsPanel's item data role


class FindingFixes:
    def __init__(self, win):
        self.win = win
        panel = win.findings_panel
        side = panel.layout().itemAt(1).layout()        # Accept / Use current tool column
        self.buttons = []
        for i in range(F.MAX_FIXES):
            b = QPushButton("")
            b.setProperty("inspectKey", f"fix_{i + 1}")
            b.setVisible(False)
            b.clicked.connect(lambda _=False, i=i: self._run(i))
            side.insertWidget(side.count() - 1, b)      # above the stretch
            self.buttons.append(b)
        self.current = []
        panel.tree.itemSelectionChanged.connect(self.refresh)

    def refresh(self):
        w = self.win
        f = w.findings_panel.current()
        sug = getattr(w, "field_suggest", None)
        checked = None
        if f is not None and sug is not None:
            checked = sug.for_finding(f) or (F.PENDING if sug.busy else None)
        self.current = F.fixes_for(f, w.ws.job, w.ws.tools, w.ws.profile,
                                   w.ws.job.display_units, checked=checked) \
            if f is not None else []
        for i, b in enumerate(self.buttons):
            if i < len(self.current):
                b.setText(self.current[i].label)
                b.setToolTip(self.current[i].label)
                b.setEnabled(self.current[i].action != "note")
                b.setVisible(True)
            else:
                b.setVisible(False)

    def select_first_blocking(self) -> bool:
        """Select the first error or open approval so its fix buttons show."""
        tree = self.win.findings_panel.tree
        for i in range(tree.topLevelItemCount()):
            f = tree.topLevelItem(i).data(0, ROLE)
            if f is not None and f.blocking:
                tree.setCurrentItem(tree.topLevelItem(i))
                return True
        return False

    def _run(self, i):
        if i >= len(self.current):
            return
        fix, w = self.current[i], self.win
        if fix.action == "edit" and fix.suggestion is not None \
                and getattr(w, "field_suggest", None) is not None:
            w.field_suggest.accept(fix.suggestion)       # a checked value: same path as its field
        elif fix.action == "edit":
            w.ws.checkpoint()                          # one undo step
            text = fix.apply(w.ws.job)
            w._fill_lists()
            w.edited()
            if fix.subject and w.ws.job.operation(fix.subject):
                w._select_subject(fix.subject)
            w.statusBar().showMessage(text, 8000)
        elif fix.action == "focus":
            w._select_subject(fix.subject)
            focus_field(w.inspector, fix.field)
        elif fix.action == "window":
            if fix.target == "load_tools":
                w.load_tools()
            elif fix.target == "setup":
                w.left.setCurrentWidget(w.setup)
                focus_field(w.setup, "material")
            elif fix.target == "hole_wizard":
                w.sel_features = [fix.subject]
                w.hole_wizard()


def focus_field(root: QWidget, key: str) -> bool:
    """Put the cursor in the visible editor whose form field is ``key``."""
    for child in root.findChildren(QWidget):
        if child.property("inspectKey") == key and child.isVisible():
            child.setFocus()
            if hasattr(child, "selectAll"):
                child.selectAll()
            return True
    return False


def blocked_before_generate(win) -> bool:
    """Before Generate asks to save or for a file: if anything blocks output,
    list it, show Findings and select the first one (with its fix buttons)."""
    from PyQt5.QtWidgets import QMessageBox
    _plan, findings = win.ws.check()
    blocking = [f for f in findings if f.blocking]
    if not blocking:
        return False
    win.findings_panel.fill(findings)
    win.bottom.setCurrentWidget(win.findings_panel)
    win.finding_fixes.select_first_blocking()
    more = f"\n...and {len(blocking) - 10} more" if len(blocking) > 10 else ""
    QMessageBox.information(
        win, "Generate program",
        f"{len(blocking)} item(s) must be fixed or accepted before a program can be "
        "written. The first is selected in Findings, with buttons to fix it:\n\n"
        + "\n".join(f"- {f.message}" for f in blocking[:10]) + more)
    return True


def attach(win) -> FindingFixes:
    return FindingFixes(win)
