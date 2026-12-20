"""Checked suggestions shown beside the fields that cause a finding
(convmill/assist/suggest.py).

After each plan, the findings that have a field to change are checked in
the background: the job is planned again with the suggested value and the
value is kept only if the finding clears and nothing new appears. Each kept
value shows as an "Accept <value>" button beside its field (in the
inspector, or in Setup for Clearance Z); one click writes it in as one
undo step. The Findings fix buttons offer the same checked values.

Attaches to the window without changing the inspector or the panels: it
decorates them after they are rebuilt.
"""

from __future__ import annotations

import threading

from PyQt5.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal
from PyQt5.QtWidgets import QGroupBox, QLineEdit, QPushButton

from convmill.assist import suggest as S
from convmill.core.model import Job
from convmill.planning import cancel

GROUPS = {"heights": "Heights", "cutting": "Feeds and speed", "params": "settings"}
BUTTON_CSS = ("QPushButton#suggest { background: #2a7f76; color: #e6e9ec; padding: 2px 8px; }"
              "QPushButton#suggest:hover { background: #3fb6a8; color: #0e1513; }")


class _Signals(QObject):
    done = pyqtSignal(int, object)


class _Task(QRunnable):
    def __init__(self, token, job_data, profile, tools, plan, findings, signals):
        super().__init__()
        self.args = (job_data, profile, tools, plan, findings)
        self.token, self.signals = token, signals
        self.cancelled = threading.Event()

    def run(self):
        if self.cancelled.is_set():
            return
        job_data, profile, tools, plan, findings = self.args
        try:
            with cancel.watching(self.cancelled):
                found = S.suggest(Job.from_dict(job_data), profile, tools, plan, findings)
        except cancel.PlanCancelled:
            return
        except Exception:                  # noqa: BLE001  suggestions are optional
            found = []
        self.signals.done.emit(self.token, found)


class FieldSuggest:
    def __init__(self, win):
        self.win = win
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(1)
        self.token, self._cancel = 0, None
        self.busy = False                             # a check is running
        self.checked: dict = {}                       # finding key -> Checked
        self.signals = _Signals()
        self.signals.done.connect(self._done)
        self.buttons: list = []
        win.planner.ready.connect(self._planned)
        insp, setup = win.inspector, win.setup
        show_op, fill = insp.show_operation, setup.fill

        def show_operation(*a, **k):
            show_op(*a, **k)
            self.decorate()

        def setup_fill(*a, **k):
            fill(*a, **k)
            self.decorate()
        insp.show_operation = show_operation
        setup.fill = setup_fill

    # -- background checks -------------------------------------------------
    def _planned(self, plan, findings, _strokes, error):
        self.cancel()
        self.checked = {}
        self.busy = not error and plan is not None and not self.win.ws.report.read_only \
            and any(S.candidates_possible(f) for f in findings)
        self.decorate()
        self._refresh_fixes()
        if not self.busy:
            return
        task = _Task(self.token, plan.job.to_dict(), self.win.ws.profile, self.win.ws.tools,
                     plan, findings, self.signals)
        self._cancel = task.cancelled
        self.pool.start(task)

    def _done(self, token, found):
        if token != self.token:
            return                                    # an edit arrived meanwhile
        self.busy = False
        self.checked = {S.key(c.finding): c for c in found}
        self.decorate()
        self._refresh_fixes()

    def cancel(self):
        self.token += 1
        self.busy = False
        if self._cancel is not None:
            self._cancel.set()

    def shutdown(self, ms: int = 10000):
        self.cancel()
        self.pool.waitForDone(ms)

    def for_finding(self, finding):
        return self.checked.get(S.key(finding)) if finding is not None else None

    def suggestions(self) -> list:
        return [s for c in self.checked.values() for s in c.suggestions]

    # -- buttons beside the fields -------------------------------------------
    def decorate(self):
        for b in self.buttons:
            try:
                b.hide()
                b.deleteLater()
            except RuntimeError:                      # its form was rebuilt already
                pass
        self.buttons = []
        win = self.win
        subject = win.inspector.subject or ("", "")
        done = set()
        for s in self.suggestions():
            if (s.subject, s.path) in done:
                continue
            edit = None
            if s.subject == "job":
                form = getattr(win.setup, "form", None)
                edit = form.editors.get(s.path[-1]) if form is not None else None
            elif subject == ("op", s.subject):
                edit = find_editor(win.inspector, s.path)
            if edit is None or edit.parentWidget() is None:
                continue
            done.add((s.subject, s.path))
            self._button(edit, s)

    def _button(self, edit, s):
        units = self.win.ws.job.display_units
        b = QPushButton(f"Accept {s.text(units)}")
        b.setObjectName("suggest")
        b.setStyleSheet(BUTTON_CSS)
        b.setProperty("inspectKey", "suggest_" + "_".join(s.path))
        b.setToolTip(f"Checked by planning the job again: {s.label} {s.text(units)} clears\n"
                     f"{s.message}\nwithout raising anything new. Click to write it in.")
        b.clicked.connect(lambda _=False, s=s: self.accept(s))
        edit.parentWidget().layout().addWidget(b)
        self.buttons.append(b)

    def accept(self, s) -> bool:
        """Write a suggestion in as one undo step (if the field still holds
        the value it was checked against)."""
        w = self.win
        now = S.read(w.ws.job, s.subject, s.path)
        if now != s.current:
            w.statusBar().showMessage(f"{s.label} changed since it was checked; "
                                      "checking again", 6000)
            w.refresh()
            return False
        w.ws.checkpoint()
        text = s.apply(w.ws.job)
        self.checked = {}
        w._fill_lists()
        w.edited()
        w._show_inspector(keep_scroll=True)
        w.statusBar().showMessage(text, 8000)
        return True

    def _refresh_fixes(self):
        ff = getattr(self.win, "finding_fixes", None)
        if ff is not None:
            ff.refresh()


def find_editor(root, path):
    """The number box for ``path`` (e.g. heights.retract.value) in the inspector."""
    boxes = [g for g in root.findChildren(QGroupBox)
             if g.property("inspectKey") == GROUPS.get(path[0])]
    for box in boxes:
        scope = box
        for name in path[1:-1]:
            inner = [g for g in scope.findChildren(QGroupBox) if g.property("inspectKey") == name]
            if not inner:
                scope = None
                break
            scope = inner[0]
        if scope is None:
            continue
        for e in scope.findChildren(QLineEdit):
            if e.property("inspectKey") == path[-1]:
                return e
    return None


def attach(win) -> FieldSuggest:
    return FieldSuggest(win)
