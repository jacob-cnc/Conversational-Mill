"""Material simulation controls: a toggle, a step slider (raw stock, then
after each operation), a blank choice, and the height map as an image
drawn in every view (simulation/surface.py, gui/material_paint.py). The simulation runs off the GUI thread."""

from __future__ import annotations

from PyQt5.QtCore import QObject, QRunnable, QThreadPool, Qt, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QSlider,
                             QWidget)

from convmill.simulation import material as M


class _Signals(QObject):
    done = pyqtSignal(int, object)


class _Task(QRunnable):
    def __init__(self, token, plan, clearance, signals):
        super().__init__()
        self.token, self.plan, self.clearance, self.signals = token, plan, clearance, signals

    def run(self):
        try:
            res = getattr(self.plan, "material_result", None)   # validation ran it already
            if res is None or getattr(self.plan, "material_clearance", None) != self.clearance:
                res = M.simulate(self.plan, self.clearance)
        except Exception as e:                   # noqa: BLE001 - shown, never crashes the UI
            res = M.MaterialResult(notes=[f"Simulation failed: {e}"])
        self.signals.done.emit(self.token, res)


class MaterialBar(QWidget):
    """The control row; emits ``image`` for the viewport and ``status``."""

    image = pyqtSignal(object)                  # (height map, present, grid) or None
    status = pyqtSignal(str)
    fit_stock = pyqtSignal()                    # "Stock from geometry" pressed
    transparency = pyqtSignal(int)              # percent, see-through stock

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 0, 6, 2)
        self.toggle = QCheckBox("Material")
        self.toggle.setToolTip("Simulate stock removal (needs stock in Setup). Shift+drag a box in "
                               "the top view to query it. Illustrative "
                               "height map: it cannot prove clearance.")
        self.blank = QComboBox()
        self.blank.setVisible(False)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setMinimumWidth(220)
        self.slider.setRange(0, 0)
        self.slider.setEnabled(False)
        self.info = QLabel("")
        self.info.setObjectName("muted")
        row.addWidget(self.toggle)
        row.addWidget(self.blank)
        row.addWidget(self.slider)
        self.fit = QPushButton("Stock from geometry")
        self.fit.setProperty("inspectKey", "stock_fit")
        self.fit.setToolTip("Simulate a block around the drawn geometry (0.1 in each side). "
                            "Check its Top Z and Bottom Z in Setup")
        self.fit.setVisible(False)
        self.fit.clicked.connect(self.fit_stock)
        row.addWidget(self.info, 1)
        row.addWidget(self.fit)
        self.see_label = QLabel("See-through")
        self.see_label.setObjectName("muted")
        self.see = QSlider(Qt.Horizontal)
        self.see.setProperty("inspectKey", "material_transparency")
        self.see.setRange(0, 90)
        self.see.setSingleStep(5)
        self.see.setPageStep(10)
        self.see.setFixedWidth(110)
        self.see.setToolTip("Stock transparency. Raise it to look through the material at "
                            "holes and floors: from 15% their hidden outlines are drawn too.")
        self.see.valueChanged.connect(self._see_changed)
        row.addWidget(self.see_label)
        row.addWidget(self.see)
        self._show_see(False)
        self.result = None
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.token = 0
        self.signals = _Signals()
        self.signals.done.connect(self._done)
        self.toggle.toggled.connect(self._toggled)
        self.slider.valueChanged.connect(self._show)
        self.blank.currentIndexChanged.connect(self._blank_changed)
        self._plan = None
        self._clearance = 0.5
        self.follow = None          # playback: (blank index, step, height map, label)

    def _see_changed(self, v):
        self.see.setToolTip(f"Stock transparency {v}%. Raise it to look through the material "
                            "at holes and floors: from 15% their hidden outlines are drawn too.")
        self.transparency.emit(int(v))

    def _show_see(self, on: bool) -> None:
        self.see_label.setVisible(on)
        self.see.setVisible(on)

    @property
    def on(self) -> bool:
        return self.toggle.isChecked()

    def plan_changed(self, plan, clearance) -> None:
        self._plan, self._clearance = plan, clearance
        if self.on:
            self._start()

    def _toggled(self, on):
        self._show_see(on)
        if on:
            self._start()
        else:
            self.token += 1
            self.result = None
            self.slider.setEnabled(False)
            self.blank.setVisible(False)
            self.fit.setVisible(False)
            self.info.setText("")
            self.image.emit(None)

    def shutdown(self, ms: int = 10000) -> None:
        """Drop any result still to come and wait for the simulation thread,
        so it never outlives the window."""
        self.token += 1
        self.pool.waitForDone(ms)

    def _start(self):
        if self._plan is None:
            self.info.setText("Waiting for the plan...")
            return
        self.token += 1
        self.info.setText("Simulating...")
        self.pool.start(_Task(self.token, self._plan, self._clearance, self.signals))

    def _done(self, token, res):
        if token != self.token or not self.on:
            return
        self.result = res
        no_stock = bool(res.notes) and res.notes[0].startswith("No stock defined")
        self.fit.setVisible(no_stock and not res.blanks)
        if not res.blanks:
            self.slider.setEnabled(False)
            self.info.setText(" ".join(res.notes))
            self.image.emit(None)
            return
        self.blank.blockSignals(True)
        keep = self.blank.currentIndex()
        self.blank.clear()
        for b in res.blanks:
            self.blank.addItem(b.work_offset)
        self.blank.setCurrentIndex(keep if 0 <= keep < len(res.blanks) else 0)
        self.blank.setVisible(len(res.blanks) > 1)
        self.blank.blockSignals(False)
        self._blank_changed()

    def _blank_changed(self, *_):
        if not self.result or not self.result.blanks:
            return
        b = self.result.blanks[max(self.blank.currentIndex(), 0)]
        at_end = self.slider.value() == self.slider.maximum()
        self.slider.blockSignals(True)
        self.slider.setRange(0, len(b.snapshots))
        if at_end or self.slider.value() > len(b.snapshots):
            self.slider.setValue(len(b.snapshots))
        self.slider.blockSignals(False)
        self.slider.setEnabled(True)
        self._show()

    def _show(self, *_):
        res = self.result
        if not res or not res.blanks or self.follow is not None:
            return
        b = res.blanks[max(self.blank.currentIndex(), 0)]
        step = self.slider.value()
        z = b.snapshots[step - 1].z if step > 0 else None
        self.image.emit((z, b.present, res.grid))
        what = "raw stock" if step == 0 else f"after {step}: {b.snapshots[step - 1].label}"
        extra = []
        if b.rapids_in_material:
            extra.append(f"{len(b.rapids_in_material)} rapid(s) through material")
        if b.fixture_hits:
            extra.append(f"{len(b.fixture_hits)} fixture hit(s)")
        if res.not_simulated:
            extra.append(f"{len(res.not_simulated)} op(s) not simulated (no tool data)")
        if res.assumed_shape:
            extra.append(f"{len(res.assumed_shape)} op(s) with an assumed flat cutter")
        self.info.setText("  ·  ".join([what] + extra))
        self.info.setToolTip("\n".join(res.notes + [
            f"Rapid through material in {op} near X{x:.4f} Y{y:.4f} Z{zz:.4f}"
            for op, x, y, zz in b.rapids_in_material[:20]] + [
            f"{'Rapid' if rapid else 'Cut'} into fixture {name} in {op} near X{x:.4f} Y{y:.4f} Z{zz:.4f}"
            for op, name, x, y, zz, rapid in b.fixture_hits[:20]]))

    def follow_playback(self, state) -> None:
        """Playback shows a moment of its own: ``state`` is (blank index,
        toolpath step, height map, label), or None to go back to the
        slider. The slider hides meanwhile; box queries use that moment."""
        self.follow = state
        self.slider.setVisible(state is None)
        if state is None:
            self._show()
            return
        bi = state[0]
        if self.blank.currentIndex() != bi and bi < self.blank.count():
            self.blank.blockSignals(True)
            self.blank.setCurrentIndex(bi)
            self.blank.blockSignals(False)
        self.info.setText(f"Following playback: {state[3]}")

    def _at(self):
        """(blank index, toolpath step, height map override or None, label)."""
        res = self.result
        if self.follow is not None:
            return self.follow
        bi, step = max(self.blank.currentIndex(), 0), self.slider.value()
        label = "raw stock" if step == 0 else f"after {step}: {res.blanks[bi].snapshots[step - 1].label}"
        return bi, step, None, label

    def region(self, x0: float, y0: float, x1: float, y1: float):
        """(stats, step label, target op name) for the box at the shown step, or None."""
        res = self.result
        if not self.on or not res or not res.blanks:
            return None
        bi, step, z_now, label = self._at()
        target, name = None, ""
        if step > 0:
            snap = res.blanks[bi].snapshots[step - 1]
            job = self._plan.job if self._plan is not None else None
            op = job.operation(snap.op_id) if job is not None else None
            if op is not None and op.heights is not None:
                target, name = op.heights.bottom_z, op.name
        return res.region(bi, step, x0, y0, x1, y1, target, z_now), label, name

    def remaining(self, x: float, y: float):
        res = self.result
        if not self.on or not res or not res.blanks:
            return None
        bi, step, z_now, _label = self._at()
        return res.remaining(bi, step, x, y, z_now)

