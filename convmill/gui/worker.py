"""Background planning. Each request plans a private copy of the job and the
result is dropped if a newer edit arrived meanwhile (A2: stale completions
are discarded)."""

from __future__ import annotations

import threading
import traceback

from PyQt5.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal

from convmill.core.model import Job
from convmill.planning import cancel
from convmill.planning.pipeline import plan_job
from convmill.simulation.toolpath import strokes
from convmill.validation.rules import validate


class _Signals(QObject):
    done = pyqtSignal(int, object)


class _Task(QRunnable):
    def __init__(self, token, job_data, profile, tools, signals):
        super().__init__()
        self.token, self.job_data, self.profile, self.tools = token, job_data, profile, tools
        self.signals = signals
        self.cancelled = threading.Event()

    def run(self):
        if self.cancelled.is_set():
            return                                # superseded before it started
        try:
            with cancel.watching(self.cancelled):
                job = Job.from_dict(self.job_data)
                plan = plan_job(job, self.profile, self.tools)
                findings = validate(job, self.profile, self.tools, plan)
                clear = job.clearance_z if job.clearance_z is not None else 0.5
                drawn = {oid: strokes(moves, start=(None, None, clear))
                         for oid, moves in plan.op_moves.items()}
                from convmill.simulation import playback
                # Move-by-move preview (gui/playback_bar.py), on the plan's clock.
                plan.preview_timeline = playback.build(
                    plan, self.profile.rapid_feed if self.profile else 39.0, clear,
                    total=plan.seconds)
            self.signals.done.emit(self.token, (plan, findings, drawn, None))
        except cancel.PlanCancelled:
            return                                # a newer edit is planning
        except Exception:                      # report, never crash the UI
            self.signals.done.emit(self.token, (None, [], {}, traceback.format_exc()))


class Planner(QObject):
    ready = pyqtSignal(object, object, object, object)   # plan, findings, strokes, error

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)          # C6: keep CAM light on the controller
        self.token = 0
        self._cancel = None
        self.signals = _Signals()
        self.signals.done.connect(self._done)

    def request(self, job, profile, tools) -> None:
        self.token += 1
        if self._cancel is not None:
            self._cancel.set()                    # stop the stale plan early
        task = _Task(self.token, job.to_dict(), profile, tools, self.signals)
        self._cancel = task.cancelled
        self.pool.start(task)

    def _done(self, token, result):
        if token != self.token:
            return                                # stale: a newer edit is planning
        self.ready.emit(*result)

    def cancel(self) -> None:
        """Stop the plan in progress and ignore any result still to come."""
        self.token += 1
        if self._cancel is not None:
            self._cancel.set()

    def wait(self, ms: int = 5000) -> None:
        self.pool.waitForDone(ms)
