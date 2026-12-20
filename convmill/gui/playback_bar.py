"""Move-by-move playback of the planned program: a time slider with step
and play controls. At the right end (the default) the preview shows the
whole program as before; anywhere else it shows the path cut so far, the
tool where it is at that moment and what it is doing."""

from __future__ import annotations

from PyQt5.QtCore import QElapsedTimer, Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QSlider, QWidget

from convmill.core.record import FEED, LENGTH
from convmill.core.units import fmt

SPEEDS = (("1x", 1.0), ("5x", 5.0), ("20x", 20.0), ("100x", 100.0), ("500x", 500.0))
KIND = {"rapid": "Rapid", "cut": "Cut", "plunge": "Plunge", "ramp": "Entry", "lead": "Lead",
        "link": "Link", "wall_finish": "Wall finish", "floor_finish": "Floor finish",
        "tool_change": "Tool change", "dwell": "Dwell"}


def clock(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


PAUSES = ("tool_change", "dwell")     # steps with no motion
PAUSE_WALL_S = 0.5                    # wall-clock seconds each takes while playing


def pause_note(timeline, step) -> str:
    """A short on-screen note for a step with no motion, else ""."""
    if step.kind == "tool_change":
        tool = timeline.tools.get(step.occ) if step.occ >= 0 else None
        return f"Tool change{f' to T{tool}' if tool is not None else ''}"
    if step.kind == "dwell":
        return f"Dwell {step.t1 - step.t0:.1f} s"
    return ""


class PlaybackBar(QWidget):
    moved = pyqtSignal()                     # time changed (or playback turned off)

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 0, 6, 2)
        row.setSpacing(4)
        self.timeline = None
        self.job = None
        self.units = "inch"
        self.t = 0.0

        def button(text, tip, slot, key):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setProperty("inspectKey", key)
            b.setFixedWidth(44)
            b.clicked.connect(slot)
            row.addWidget(b)
            return b
        self.b_prev_op = button("|◀", "Start of this toolpath, or the one before (Page Up in the view)", self.prev_op,
                                "play_prev_op")
        self.b_back = button("◀", "One move back (Left arrow in the view)", self.step_back, "play_back")
        self.b_play = button("▶", "Play from here, or from the start when at the end (Space in the view)", self.toggle_play, "play_play")
        self.b_fwd = button("▶|", "One move forward (Right arrow in the view)", self.step_fwd, "play_fwd")
        self.b_next_op = button("▶▶", "Start of the next toolpath (Page Down in the view)", self.next_op, "play_next_op")
        self.speed = QComboBox()
        self.speed.setProperty("inspectKey", "play_speed")
        self.speed.setToolTip("Playback speed")
        for label, k in SPEEDS:
            self.speed.addItem(label, k)
        self.speed.setCurrentIndex(2)
        row.addWidget(self.speed)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setProperty("inspectKey", "play_slider")
        self.slider.setToolTip("Drag to any moment of the program. At the right end the whole "
                               "program is shown.")
        self.slider.setMinimumWidth(160)
        self.slider.setRange(0, 0)
        self.slider.valueChanged.connect(self._slid)
        row.addWidget(self.slider, 1)
        self.info = QLabel("")
        self.info.setObjectName("muted")
        self.info.setMinimumWidth(120)
        row.addWidget(self.info, 4)
        self._timer = QTimer(self, interval=33)
        self._timer.timeout.connect(self._tick)
        self._clock = QElapsedTimer()
        self.set_timeline(None, None)

    # -- state -------------------------------------------------------------
    @property
    def active(self) -> bool:
        """True while a moment before the end is shown."""
        tl = self.timeline
        return bool(tl and tl.steps) and self.t < tl.total - 1e-9

    def set_timeline(self, timeline, job, units: str = "inch") -> None:
        """A new plan. Keeps the same moment if it still exists, else the end."""
        was_active, t = self.active, self.t
        self.timeline, self.job, self.units = timeline, job, units
        ok = bool(timeline and timeline.steps)
        for w in (self.b_prev_op, self.b_back, self.b_play, self.b_fwd, self.b_next_op,
                  self.slider, self.speed):
            w.setEnabled(ok)
        if not ok:
            self.pause()
            self.t = 0.0
            self.slider.blockSignals(True)
            self.slider.setRange(0, 0)
            self.slider.blockSignals(False)
            self.info.setText("Playback: nothing planned yet")
            self.moved.emit()
            return
        self.slider.blockSignals(True)
        self.slider.setRange(0, int(timeline.total * 10))      # 0.1 s ticks
        self.slider.blockSignals(False)
        self.seek(min(t, timeline.total) if was_active else timeline.total)

    def seek(self, t: float) -> None:
        tl = self.timeline
        if not tl or not tl.steps:
            return
        self.t = max(0.0, min(t, tl.total))
        self.slider.blockSignals(True)
        self.slider.setValue(int(round(self.t * 10)))
        self.slider.blockSignals(False)
        self._describe()
        self.moved.emit()

    def _slid(self, v):
        self.seek(v / 10.0 if v < self.slider.maximum() else self.timeline.total)

    def current(self):
        """(step index, step, fraction through it) at the shown moment."""
        tl = self.timeline
        i = tl.index_at(self.t)
        s = tl.steps[i]
        span = s.t1 - s.t0
        return i, s, (0.0 if span <= 0 else max(0.0, min(1.0, (self.t - s.t0) / span)))

    # -- controls ------------------------------------------------------------
    def step_fwd(self):
        tl = self.timeline
        if not tl or not tl.steps:
            return
        self.pause()
        i, s, k = self.current()
        if k < 1.0 and self.t < s.t1:
            self.seek(s.t1)
        elif i + 1 < len(tl.steps):
            self.seek(tl.steps[i + 1].t1)

    def step_back(self):
        tl = self.timeline
        if not tl or not tl.steps:
            return
        self.pause()
        i, s, k = self.current()
        if k > 0.0 and self.t > s.t0 + 1e-9:
            self.seek(s.t0)
        elif i > 0:
            self.seek(tl.steps[i - 1].t0)
        else:
            self.seek(0.0)

    def _starts(self):
        tl = self.timeline
        return sorted(t for t in (tl.occurrence_start(k) for k in tl.occ_steps) if t is not None)

    def next_op(self):
        if not self.timeline:
            return
        self.pause()
        later = [t for t in self._starts() if t > self.t + 1e-6]
        self.seek(later[0] if later else self.timeline.total)

    def prev_op(self):
        if not self.timeline:
            return
        self.pause()
        earlier = [t for t in self._starts() if t < self.t - 0.05]
        self.seek(earlier[-1] if earlier else 0.0)

    def seek_occurrence(self, occ: int) -> None:
        t = self.timeline.occurrence_start(occ) if self.timeline else None
        if t is not None:
            self.pause()
            self.seek(t)

    def toggle_play(self):
        if self._timer.isActive():
            self.pause()
            return
        tl = self.timeline
        if not tl or not tl.steps:
            return
        if not self.active:
            self.seek(0.0)                         # from the end: start again
        self.b_play.setText("❚❚")
        self._clock.start()
        self._timer.start()

    def pause(self):
        self._timer.stop()
        self.b_play.setText("▶")

    def _tick(self):
        dt = self._clock.restart() / 1000.0
        rate = self.speed.currentData() or 1.0
        _i, s, _k = self.current()
        if s.kind in PAUSES and s.t1 > s.t0:
            # Tool changes and dwells play through in about half a second
            # (the bar and the view still say what is happening).
            rate = max(rate, (s.t1 - s.t0) / PAUSE_WALL_S)
        t = self.t + dt * rate
        if t >= self.timeline.total:
            self.pause()
            t = self.timeline.total - 1e-6        # stop on the last move, still shown
        self.seek(t)

    # -- text ----------------------------------------------------------------
    def _describe(self):
        tl = self.timeline
        if not self.active:
            self.info.setText(f"Whole program · {clock(tl.total)} · drag or ▶ to step through")
            return
        i, s, k = self.current()
        parts = [f"{clock(self.t)} / {clock(tl.total)}"]    # first: never cut off
        if s.occ >= 0:
            oc = tl.occurrences[s.occ]
            op = self.job.operation(oc.op_id) if self.job else None
            num = ([o.id for o in self.job.operations].index(oc.op_id) + 1) if op else 0
            parts.append(f"{num:02d} {op.name if op else oc.op_id}")
            if oc.placement_count > 1:
                parts.append(oc.work_offset)
            tool = tl.tools.get(s.occ)
            if tool is not None:
                parts.append(f"T{tool}")
        what = KIND.get(s.kind, s.kind.replace("_", " ").capitalize())
        if s.feed:
            what += f" F{fmt(s.feed, FEED, self.units, with_suffix=False)}"
        parts.append(what)
        x, y, z = (a + (b - a) * k for a, b in zip(s.p0, s.p1))
        parts.append(" ".join(f"{ax}{fmt(v, LENGTH, self.units, with_suffix=False)}"
                              for ax, v in (("X", x), ("Y", y), ("Z", z))))
        self.info.setToolTip("  ·  ".join(parts))
        self.info.setText("  ·  ".join(parts))
