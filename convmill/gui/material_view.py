"""Material simulation controls: a toggle, a step slider (raw stock, then
after each operation), a blank choice, and the height map as an image
under the top view. The simulation runs off the GUI thread."""

from __future__ import annotations

from PyQt5.QtCore import QObject, QRunnable, QThreadPool, Qt, pyqtSignal
from PyQt5.QtGui import QImage
from PyQt5.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QSlider, QWidget

from convmill.simulation import material as M

TOP = (196, 204, 214)        # uncut stock
DEEP = (214, 120, 40)        # cut to the stock bottom
CUT_EDGE = (120, 170, 220)   # just below the top


class _Signals(QObject):
    done = pyqtSignal(int, object)


class _Task(QRunnable):
    def __init__(self, token, plan, clearance, signals):
        super().__init__()
        self.token, self.plan, self.clearance, self.signals = token, plan, clearance, signals

    def run(self):
        try:
            res = M.simulate(self.plan, self.clearance)
        except Exception as e:                   # noqa: BLE001 - shown, never crashes the UI
            res = M.MaterialResult(notes=[f"Simulation failed: {e}"])
        self.signals.done.emit(self.token, res)


class MaterialBar(QWidget):
    """The control row; emits ``image`` for the viewport and ``status``."""

    image = pyqtSignal(object, object)          # QImage or None, extent
    status = pyqtSignal(str)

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
        row.addWidget(self.info, 1)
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

    @property
    def on(self) -> bool:
        return self.toggle.isChecked()

    def plan_changed(self, plan, clearance) -> None:
        self._plan, self._clearance = plan, clearance
        if self.on:
            self._start()

    def _toggled(self, on):
        if on:
            self._start()
        else:
            self.token += 1
            self.result = None
            self.slider.setEnabled(False)
            self.blank.setVisible(False)
            self.info.setText("")
            self.image.emit(None, None)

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
        if not res.blanks:
            self.slider.setEnabled(False)
            self.info.setText(" ".join(res.notes))
            self.image.emit(None, None)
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
        if not res or not res.blanks:
            return
        b = res.blanks[max(self.blank.currentIndex(), 0)]
        step = self.slider.value()
        z = b.snapshots[step - 1].z if step > 0 else None
        g = res.grid
        self.image.emit(_image(z, b.present, g), (g.x0, g.y0, g.x0 + g.nx * g.cell,
                                                  g.y0 + g.ny * g.cell))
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

    def region(self, x0: float, y0: float, x1: float, y1: float):
        """(stats, step label, target op name) for the box at the shown step, or None."""
        res = self.result
        if not self.on or not res or not res.blanks:
            return None
        bi, step = max(self.blank.currentIndex(), 0), self.slider.value()
        target, name = None, ""
        if step > 0:
            snap = res.blanks[bi].snapshots[step - 1]
            job = self._plan.job if self._plan is not None else None
            op = job.operation(snap.op_id) if job is not None else None
            if op is not None and op.heights is not None:
                target, name = op.heights.bottom_z, op.name
        label = "raw stock" if step == 0 else f"after {step}: {res.blanks[bi].snapshots[step - 1].label}"
        return res.region(bi, step, x0, y0, x1, y1, target), label, name

    def remaining(self, x: float, y: float):
        res = self.result
        if not self.on or not res or not res.blanks:
            return None
        return res.remaining(max(self.blank.currentIndex(), 0), self.slider.value(), x, y)


def _image(z, present, g):
    """RGBA image of the height map, row 0 at the top (max Y)."""
    import numpy as np
    depth = 0.0 if z is None else (g.top - z) / max(g.top - g.bottom, 1e-9)
    depth = np.clip(np.zeros(present.shape) + depth, 0.0, 1.0)
    cut = depth > 1e-4 / max(g.top - g.bottom, 1e-9)
    rgba = np.zeros(present.shape + (4,), dtype=np.uint8)
    for c in range(3):
        ramp = CUT_EDGE[c] + (DEEP[c] - CUT_EDGE[c]) * depth
        rgba[..., c] = np.where(cut, ramp, TOP[c]).astype(np.uint8)
    rgba[..., 3] = np.where(present, np.where(cut, 235, 120), 0)
    through = depth >= 1.0 - 1e-6
    rgba[through & present, 3] = 40                  # cut through: mostly see-through
    rgba = np.ascontiguousarray(rgba[::-1])
    img = QImage(rgba.data, g.nx, g.ny, 4 * g.nx, QImage.Format_RGBA8888)
    return img.copy()                                # own the pixels
