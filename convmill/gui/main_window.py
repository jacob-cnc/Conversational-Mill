"""The workspace window: program/geometry/setup | viewport | parameters,
with findings, schedule and output below the viewport.

Sized for the 15.6 inch 1920 x 1080 shop screens first (C5): the default
layout shows the operation tree, viewport, parameters and primary actions
without resizing.
"""

from __future__ import annotations

import os

from PyQt5.QtCore import QSettings, Qt, QTimer
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (QAction, QApplication, QComboBox, QFileDialog, QInputDialog, QLabel, QMainWindow, QMenu,
                             QMessageBox, QPlainTextEdit, QSplitter, QTabWidget, QToolButton,
                             QWidget, QVBoxLayout, QHBoxLayout, QPushButton)

from convmill import APP_NAME, __version__
from convmill.app import edits, handoff, storage, templates
from convmill.app.workspace import GenerationBlocked, OutputConflict, Workspace
from convmill.core import registry
from convmill.core.persistence import JobFileError
from convmill.core.units import fmt
from convmill.geometry import pattern
from convmill.geometry.features import GeometryIncomplete
from convmill.gui import inspect, style
from convmill.gui.inspector import Inspector
from convmill.gui.link_bridge import LinkBridge
from convmill.gui.material_view import MaterialBar
from convmill.gui.panels import FindingsPanel, GeometryPanel, ProgramPanel, SetupPanel
from convmill.gui.viewport import Viewport
from convmill.gui.worker import Planner
from convmill.planning.schedule import describe

AUTOSAVE_MS = 60_000
SCOPES = (("selected", "Selected toolpaths"), ("through", "Through selection"),
          ("all", "Whole program"))


def _example_job_ids() -> set:
    """Job ids of the bundled examples (read once)."""
    global _EXAMPLE_IDS
    if _EXAMPLE_IDS is None:
        import glob
        import json
        from convmill.gui.app import resource
        _EXAMPLE_IDS = set()
        for path in glob.glob(resource("examples", "*.json")):
            try:
                with open(path, encoding="utf-8") as fh:
                    _EXAMPLE_IDS.add(str(json.load(fh).get("id")))
            except (OSError, ValueError, AttributeError):
                pass
    return _EXAMPLE_IDS


_EXAMPLE_IDS = None


class MainWindow(QMainWindow):
    def __init__(self, ws: Workspace, from_mill: bool = False, link: bool = False,
                 link_endpoint=None):
        super().__init__()
        self._sketch = None                     # Geometry > Line / Arc dialog
        self.link = None                        # LinkBridge when connected to the mill
        self.link_state = ("offline", "link off")
        self._pending_review = None             # request id awaiting review_result
        self.ws = ws
        self.from_mill = from_mill
        self.plan = None
        self.findings = []
        self.strokes = {}
        self.sel_ops: list = []
        self.sel_features: list = []
        self.settings = QSettings("ConversationalMill", "ConversationalMill")
        self.planner = Planner(self)
        self.planner.ready.connect(self._planned)
        self._refresh_timer = QTimer(self, singleShot=True, interval=120)
        self._refresh_timer.timeout.connect(self._replan)
        self._autosave = QTimer(self, interval=AUTOSAVE_MS)
        self._autosave.timeout.connect(self._write_recovery)
        self._autosave.start()
        self._build()
        inspect.install(self)                 # F12 codes, Shift+F12 legend
        self._inspector_stale = False
        QApplication.instance().focusChanged.connect(self._focus_changed)
        if link:
            self.link = LinkBridge(self, link_endpoint)
            self.link.message.connect(self._link_message)
            self.link.state.connect(self._link_state)
            self.link.start()
        self.reload_all()

    # -- construction ----------------------------------------------------
    def _build(self) -> None:
        self.setWindowTitle(APP_NAME)
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)

        def act(text, slot, shortcut=None, tip=""):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            if tip:
                a.setToolTip(tip)
            return a

        self.a_new = act("New", self.new_job, "Ctrl+N")
        self.a_open = act("Open", self.open_job, "Ctrl+O")
        self.a_save = act("Save", self.save_job, "Ctrl+S",
                         tip="Save the job (.json) and its program (.ngc), "
                             "over the files already there")
        self.a_save_as = act("Save As", self.save_job_as, "Ctrl+Shift+S")
        self.a_undo = act("Undo", self.undo, "Ctrl+Z")
        self.a_redo = act("Redo", self.redo, "Ctrl+Y")
        self.a_append = act("Append", self.append_job,
                            tip="Add another job's geometry and toolpaths to this one "
                                "(equal geometry is shared, equal toolpaths skipped)")
        for a in (self.a_new, self.a_open, self.a_append, self.a_save, self.a_save_as):
            tb.addAction(a)
        ex_menu = QMenu(self)
        ex_menu.addAction("Bracket (fully programmed)", lambda: self.open_example("bracket.json"))
        ex_menu.addAction("Bracket (partly programmed)",
                          lambda: self.open_example("bracket-partial.json"))
        ex_menu.addAction("Bracket (geometry only)",
                          lambda: self.open_example("bracket-geometry.json"))
        self._menu_button(tb, "Examples", ex_menu)
        tb.addSeparator()
        tb.addAction(self.a_undo)
        tb.addAction(self.a_redo)
        tb.addSeparator()

        geo_menu = QMenu(self)
        for k in registry.feature_kinds():
            if k.kind not in ("contour", "pattern"):     # made by import / Duplicate
                geo_menu.addAction(k.label, lambda kind=k.kind: self.add_feature(kind))
        geo_menu.addSeparator()
        geo_menu.addAction("Line...", lambda: self.draw("line"))
        geo_menu.addAction("Arc...", lambda: self.draw("arc"))
        geo_menu.addSeparator()
        geo_menu.addAction("Import DXF...", self.import_dxf)
        geo_menu.addAction("Import CSV points...", self.import_csv)
        geo_menu.addAction("Export geometry as DXF...", self.export_dxf)
        self._menu_button(tb, "+ Geometry", geo_menu)
        op_menu = QMenu(self)
        op_menu.aboutToShow.connect(lambda m=op_menu: self._fill_op_menu(m))
        self._fill_op_menu(op_menu)
        self._menu_button(tb, "+ Toolpath", op_menu)
        wiz_menu = QMenu(self)
        wiz_menu.addAction("New job from a starter...", self.starter_job)
        wiz_menu.addAction("Hole wizard...", self.hole_wizard)
        wiz_menu.addAction("Setup sheet...", self.setup_sheet)
        wiz_menu.addSeparator()
        self.a_help = act("Toolpath help...", self.toolpath_help, "F1",
                          tip="What each toolpath cuts, what to enter and what goes wrong")
        wiz_menu.addAction(self.a_help)
        self.addAction(self.a_help)                   # F1 works without opening the menu
        self._menu_button(tb, "Wizards", wiz_menu)
        tb.addSeparator()

        # No "Units" / "Machine" captions: the boxes say inch or mm and the
        # machine's name, and the toolbar must fit 1920 px with the primary
        # Generate button visible (it was pushed off the right edge).
        self.units_box = QComboBox()
        self.units_box.setToolTip("Display units of this job (the program's units are "
                                  "chosen when you generate)")
        self.units_box.addItem("inch", "inch")
        self.units_box.addItem("mm", "mm")
        self.units_box.currentIndexChanged.connect(self._units_changed)
        tb.addWidget(self.units_box)
        self.profile_box = QComboBox()
        self.profile_box.setToolTip("Machine profile")
        self.profile_box.setMinimumWidth(150)
        self.profile_box.currentIndexChanged.connect(self._profile_changed)
        tb.addWidget(self.profile_box)
        self.a_tools = act("Tool table...", self.load_tools,
                           tip="Load tool table: read an offline copy of the mill's LinuxCNC tool table")
        tb.addAction(self.a_tools)
        tb.widgetForAction(self.a_tools).setProperty("inspectKey", "load_tool_table")
        tb.addSeparator()
        show = QLabel(" Show: ")
        show.setToolTip("Which toolpaths the view draws")
        show.setStyleSheet(f"color: {style.MUTED};")
        show.setProperty("inspectKey", "preview")
        tb.addWidget(show)
        self.scope_box = QComboBox()
        self.scope_box.setToolTip("Which toolpaths the view draws: the whole program, "
                                  "the selected toolpaths, or everything up to the selection")
        for key, label in SCOPES:
            self.scope_box.addItem(label, key)
        self.scope_box.setCurrentIndex(2)
        self.scope_box.currentIndexChanged.connect(self._show_paths)
        tb.addWidget(self.scope_box)
        spacer = QWidget()
        spacer.setSizePolicy(spacer.sizePolicy().Expanding, spacer.sizePolicy().Preferred)
        tb.addWidget(spacer)
        self.a_review = act("Edit NGC", self.review_program, "Ctrl+E",
                            tip="Review and hand-edit the generated program offline: "
                                "backplot of the edited text, checks, changes, checklist "
                                "(no mill needed)")
        self.a_send = act("Send to Edit", self.send_to_edit,
                          tip="Offline: not connected to the mill. Send to Edit asks the mill "
                              "to review the program; it never loads or starts it. "
                              "Edit NGC works offline.")
        self.addAction(self.a_review)                 # Ctrl+E without the toolbar
        self.a_send.setEnabled(False)
        # One button for both (the toolbar must fit 1920 px): click = review
        # and edit offline; the arrow also offers Send to Edit for the mill.
        edit_menu = QMenu(self)
        edit_menu.addAction(self.a_review)
        edit_menu.addAction(self.a_send)
        self.edit_button = QToolButton()
        self.edit_button.setDefaultAction(self.a_review)
        self.edit_button.setMenu(edit_menu)
        self.edit_button.setPopupMode(QToolButton.MenuButtonPopup)
        self.edit_button.setProperty("inspectKey", "edit_ngc")
        tb.addWidget(self.edit_button)
        self.a_generate = act("Generate program", self.generate, "Ctrl+G",
                              tip="Post the program and show it in Program output "
                                  "(writes nothing; Save writes the job and program)")
        tb.addAction(self.a_generate)
        btn = tb.widgetForAction(self.a_generate)
        if isinstance(btn, QToolButton):
            btn.setObjectName("primary")
        if self.from_mill:
            self.a_return = act("Return to Mill", self.return_to_mill)
            tb.addAction(self.a_return)

        # left
        self.left = QTabWidget()
        self.program = ProgramPanel()
        self.geometry = GeometryPanel()
        self.setup = SetupPanel()
        self.left.addTab(self.program, "Program")
        self.left.addTab(self.geometry, "Geometry")
        self.left.addTab(self.setup, "Setup")
        self.program.selected.connect(self._ops_selected)
        self.program.reordered.connect(self._reordered)
        self.program.toggled.connect(self._toggled)
        self.program.action.connect(self._op_action)
        self.geometry.selected.connect(self._features_selected)
        self.geometry.action.connect(self._feature_action)
        self.setup.changing.connect(self.ws.checkpoint)
        self.setup.changed.connect(self.edited)
        self.setup.add_btn.clicked.connect(self._add_placement)
        self.setup.del_btn.clicked.connect(self._remove_placement)

        # centre
        self.viewport = Viewport()
        self.viewport.hovered.connect(self._hover)
        self.viewport.regionPicked.connect(self._region)
        self.viewport.pickedFeature.connect(self._picked)
        self.viewport.featuresBoxed.connect(self._boxed)
        views = QWidget()
        vrow = QHBoxLayout(views)
        vrow.setContentsMargins(6, 4, 6, 0)
        for key, label in (("top", "Top"), ("front", "Front"), ("iso", "Iso")):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=key: self.viewport.set_view(k))
            vrow.addWidget(b)
        fit = QPushButton("Fit")
        fit.clicked.connect(self.viewport.fit)
        vrow.addWidget(fit)
        vrow.addStretch(1)
        self.summary = QLabel("")
        self.summary.setObjectName("muted")
        vrow.addWidget(self.summary)
        centre_top = QWidget()
        ct = QVBoxLayout(centre_top)
        ct.setContentsMargins(0, 0, 0, 0)
        ct.setSpacing(0)
        ct.addWidget(views)
        self.material = MaterialBar()
        self.material.image.connect(self._material_image)
        self.material.fit_stock.connect(self.stock_from_geometry)
        self.material.toggle.toggled.connect(self._material_ticked)
        from convmill.gui.viewport import MATERIAL_TRANSPARENCY
        try:
            see = int(self.settings.value("material_transparency", MATERIAL_TRANSPARENCY))
        except (TypeError, ValueError):
            see = MATERIAL_TRANSPARENCY
        self.material.see.setValue(max(0, min(see, 90)))
        self.viewport.set_transparency(self.material.see.value())
        self.material.transparency.connect(self._transparency)
        ct.addWidget(self.material)
        from convmill.gui.playback_bar import PlaybackBar
        self.playback = PlaybackBar()
        self.playback.moved.connect(self._played)
        self.viewport.playKey.connect(lambda k: {
            "back": self.playback.step_back, "fwd": self.playback.step_fwd,
            "play": self.playback.toggle_play, "prev_op": self.playback.prev_op,
            "next_op": self.playback.next_op}[k]())
        ct.addWidget(self.playback)
        self._play_cache = {}
        self._mat_state = None
        ct.addWidget(self.viewport, 1)

        self.bottom = QTabWidget()
        self.findings_panel = FindingsPanel()
        self.findings_panel.activated.connect(self._select_subject)
        self.findings_panel.accept.connect(self._accept)
        self.findings_panel.accept_tool.connect(self._accept_tool)
        from convmill.gui.finding_fixes import attach
        self.finding_fixes = attach(self)
        self.schedule_view = QPlainTextEdit()
        self.schedule_view.setReadOnly(True)
        self.output_view = QPlainTextEdit()
        self.output_view.setReadOnly(True)
        self.output_view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.output_view.setToolTip("Click a line to show that moment in the playback")
        self.output_view.cursorPositionChanged.connect(self._output_clicked)
        from convmill.gui.op_table import OperationTable
        self.op_table = OperationTable()
        self.op_table.edit.connect(self._table_edit)
        self.op_table.toggled.connect(self._toggled)
        self.op_table.activated.connect(self._select_subject)
        self.bottom.addTab(self.findings_panel, "Findings")
        self.bottom.addTab(self.op_table, "Table")
        self.bottom.addTab(self.schedule_view, "Sequence")
        self.bottom.addTab(self.output_view, "Program output")

        self.centre = QSplitter(Qt.Vertical)
        self.centre.addWidget(centre_top)
        self.centre.addWidget(self.bottom)
        self.centre.setStretchFactor(0, 1)
        self.centre.setSizes([700, 220])

        self.inspector = Inspector()
        self.inspector.changing.connect(self.ws_checkpoint)
        self.inspector.changed.connect(self._inspector_changed)
        self.inspector.request.connect(self._inspector_request)
        self.inspector.bulk.connect(self._bulk_edit)
        from convmill.gui.field_suggest import attach as attach_suggest
        self.field_suggest = attach_suggest(self)    # checked values beside the fields

        self.split = QSplitter(Qt.Horizontal)
        self.split.addWidget(self.left)
        self.split.addWidget(self.centre)
        self.split.addWidget(self.inspector)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([360, 1110, 450])
        self.setCentralWidget(self.split)

        self.status_units = QLabel()
        self.status_hover = QLabel()
        self.status_saved = QLabel()             # program save state, kept simple
        self.status_saved.setProperty("inspectKey", "save_state")
        self.statusBar().addPermanentWidget(self.status_hover)
        self.statusBar().addPermanentWidget(self.status_saved)
        self.statusBar().addPermanentWidget(self.status_units)

    def _menu_button(self, tb, text, menu):
        b = QToolButton()
        b.setText(text)
        b.setMenu(menu)
        b.setPopupMode(QToolButton.InstantPopup)
        tb.addWidget(b)

    # -- state -------------------------------------------------------------
    def ws_checkpoint(self):
        self.ws.checkpoint()

    def reload_all(self) -> None:
        job = self.ws.job
        self.units_box.blockSignals(True)
        self.units_box.setCurrentIndex(0 if job.display_units == "inch" else 1)
        self.units_box.blockSignals(False)
        self.profile_box.blockSignals(True)
        self.profile_box.clear()
        for p in self.ws.profiles.all():
            self.profile_box.addItem(p.name, p.id)
            self.profile_box.setItemData(
                self.profile_box.count() - 1,
                f"Machine profile: {p.name}" + (" (factory, protected)" if p.protected else ""),
                Qt.ToolTipRole)
        self.profile_box.setCurrentIndex(max(self.profile_box.findData(job.profile_id), 0))
        self.profile_box.blockSignals(False)
        self.viewport.units = job.display_units
        self._fill_lists()
        self._show_inspector()
        self._title()
        self.refresh()

    def _fill_lists(self):
        status = {}
        rank = {"error": 0, "approval": 1, "warning": 2}
        for f in self.findings:
            if f.severity in rank and not f.accepted:
                cur = status.get(f.subject)
                if cur is None or rank[f.severity] < rank[cur]:
                    status[f.subject] = f.severity
        self.program.fill(self.ws.job, status, self.sel_ops)
        self.geometry.fill(self.ws.job, self.sel_features)
        self.setup.fill(self.ws.job, self.ws.job.display_units, self.ws.tools)
        self.op_table.fill(self.ws.job, self.ws.job.display_units)

    def _title(self):
        name = os.path.basename(self.ws.path) if self.ws.path else (
            f"recovered draft of {os.path.basename(self.ws.origin)}" if self.ws.origin
            else "unsaved")
        star = "*" if self.ws.dirty else ""
        ro = " [read-only]" if self.ws.report.read_only else ""
        build = getattr(self, "_build_label", None)
        if build is None:
            from convmill import build_info
            build = self._build_label = build_info()
        rev = f" ({build})" if build else ""
        self.setWindowTitle(f"{self.ws.job.name}{star} ({name}){ro} - {APP_NAME} "
                            f"{__version__}{rev}")
        self.a_undo.setEnabled(self.ws.can_undo)
        self.a_redo.setEnabled(self.ws.can_redo)
        self._show_save_state()
        tools = self.ws.tools.source if self.ws.tools else "no tool table"
        live = " (live)" if self.ws.tools and self.ws.tools.connected else ""
        mill = "mill connected" if self.link_state[0] == "connected" else "offline"
        shown = os.path.basename(tools) if self.ws.tools else tools
        if self.ws.tools and shown == "standard.tbl":
            shown = "standard table (touch off on the mill)"
        self.status_units.setText(f"  {self.ws.job.display_units}  |  tools: "
                                  f"{shown}{live}"
                                  f"  |  {mill}  ")
        self._send_enabled()

    def refresh(self):
        self._refresh_timer.start()

    def _replan(self):
        profile = self.ws.profile or self.ws.profiles.default()
        self.planner.request(self.ws.job, profile, self.ws.tools)

    def _planned(self, plan, findings, strokes, error):
        if error:
            self.statusBar().showMessage("Planning failed; see the Findings tab", 8000)
            self.findings_panel.fill([])
            self.schedule_view.setPlainText(error)
            return
        self.plan, self.findings, self.strokes = plan, findings, strokes
        self.findings_panel.fill(findings)
        n_err = sum(1 for f in findings if f.blocking)
        self.bottom.setTabText(0, f"Findings ({n_err} to resolve)" if n_err else "Findings")
        lines = describe(self.ws.job, plan.occurrences)
        m, s = divmod(int(plan.seconds), 60)
        head = [f"{len(plan.occurrences)} scheduled toolpaths · order: "
                f"{self.ws.job.order_mode.replace('_', ' ')} · estimated {m} min {s:02d} s", ""]
        self.schedule_view.setPlainText("\n".join(head + lines))
        state = "ready to generate" if plan.complete and not n_err else "incomplete"
        n_occ = len(plan.occurrences)
        self.summary.setText(f"{n_occ} toolpath{'' if n_occ == 1 else 's'} scheduled · "
                             f"est. {m}:{s:02d} · {state}")
        self.a_generate.setEnabled(not self.ws.report.read_only)
        self._fill_lists()
        self._show_paths()
        clear = self.ws.job.clearance_z if self.ws.job.clearance_z is not None else 0.5
        self.material.plan_changed(plan, clear)
        self._play_cache = {}
        self.playback.set_timeline(getattr(plan, "preview_timeline", None), self.ws.job,
                                   self.ws.job.display_units)
        if not self.playback.b_play.isEnabled() and self.ws.job.operations:
            self.playback.info.setText(
                "Playback: no tool table loaded, so nothing is planned "
                "(toolbar: Tool table...)" if self.ws.tools is None else
                "Playback: nothing planned yet (see Findings)")
        if self.inspector.subject and self.inspector.subject[0] == "op":
            ctx_changed = self.inspector.subject[1] in plan.contexts
            if ctx_changed:
                self._refresh_inspector_later()
        self._title()

    def _side_hint(self):
        """What the inspector is editing, drawn on the preview: the cutting
        side of one profile or chamfer toolpath, or the drawn direction of
        one contour (so Reverse shows). Nothing otherwise."""
        from convmill.geometry.features import GeometryIncomplete, outline_of, shape_of
        subject = self.inspector.subject or ("", "")
        if subject[0] == "feature":
            f = self.ws.job.feature(subject[1])
            if f is None or f.kind != "contour":
                return []
            try:
                from convmill.geometry.path import Path
                shp = shape_of(f)
                return [(Path(shp.segments, shp.closed).sample(0.002), bool(shp.closed), None)]
            except (GeometryIncomplete, ArithmeticError, TypeError, ValueError):
                return []
        op = self.ws.job.operation(subject[1]) if subject[0] == "op" else None
        if op is None or op.is_event or not hasattr(op.params, "side"):
            return []
        out = []
        for fid in op.feature_ids:
            f = self.ws.job.feature(fid)
            if f is None:
                continue
            try:
                lines = outline_of(f, 0.002)
                closed = not (f.kind == "contour" and not f.params.closed)
                if f.kind == "contour":                  # drawn direction, not CCW-forced
                    from convmill.geometry.path import Path
                    shp = shape_of(f)
                    lines = [Path(shp.segments, shp.closed).sample(0.002)]
            except (GeometryIncomplete, ArithmeticError, TypeError, ValueError):
                continue
            for pts in lines or []:
                out.append((pts, closed, op.params.side))
        return out

    def _show_paths(self):
        scope = self.scope_box.currentData()
        ids = [o.id for o in self.ws.job.operations]
        if scope == "selected" and self.sel_ops:
            shown = {k: v for k, v in self.strokes.items() if k in self.sel_ops}
            label = "Selected toolpaths (partial preview)"
        elif scope == "through" and self.sel_ops:
            last = max(ids.index(x) for x in self.sel_ops if x in ids)
            keep = set(ids[: last + 1])
            shown = {k: v for k, v in self.strokes.items() if k in keep}
            label = "Through selection (earlier toolpaths assumed complete)"
        else:
            shown, label = self.strokes, "Whole program"
        self.viewport.set_content(pattern.expand(self.ws.job, self.ws.job.features), shown, self.sel_ops, self.sel_features,
                                  label)
        self.viewport.set_side_hint(self._side_hint())

    def _material_ticked(self, on):
        """Ticking Material on a job without stock fits a block around the
        geometry (one undo step), so the simulation starts at once."""
        if on and not self.ws.job.stock.enabled and self.ws.job.features:
            self.stock_from_geometry()

    def stock_from_geometry(self):
        self.ws.checkpoint()
        if not edits.fit_stock(self.ws.job):
            self.ws.discard_checkpoint()
            self.statusBar().showMessage("Draw some geometry first: the stock is fitted "
                                         "around it.", 8000)
            return
        self.left.setCurrentWidget(self.setup)
        self.edited()
        st = self.ws.job.stock
        from convmill.core.units import fmt
        u = self.ws.job.display_units
        self.statusBar().showMessage(
            f"Stock: block around the geometry, Top Z {fmt(st.top_z, 'length', u)}, Bottom Z "
            f"{fmt(st.bottom_z, 'length', u)}. Check both in Setup.", 12000)

    def _transparency(self, percent):
        self.viewport.set_transparency(percent)
        self.settings.setValue("material_transparency", int(percent))

    # -- move-by-move playback --------------------------------------------------
    def _material_image(self, state):
        """The material bar's height map, unless playback shows a moment of
        its own."""
        self._mat_state = state
        self._play_cache = {}
        if self.playback.active:
            self._played()
        else:
            self.viewport.set_material(state)

    def _tool_shape(self, occ):
        tl = self.playback.timeline
        oc = tl.occurrences[occ] if 0 <= occ < len(tl.occurrences) else None
        ctx = self.plan.contexts.get(oc.op_id) if (oc and self.plan) else None
        tool = getattr(ctx, "tool", None)
        if tool is None or not tool.diameter:
            return None
        flds = getattr(tool, "fields", None)
        values = flds.values if flds is not None else {}
        length = values.get("FL") or max(tool.diameter * 3, 0.5)
        return (tool.diameter / 2, float(length), flds.kind if flds is not None else "")

    def _played(self):
        bar = self.playback
        if not bar.active:
            self.viewport.set_playback(None)
            if self.material.follow is not None:
                self.material.follow_playback(None)     # shows the slider's step again
            else:
                self.viewport.set_material(self._mat_state)
            return
        idx, step, frac = bar.current()
        tl = bar.timeline
        self.viewport.set_playback((tl, idx, frac, self._tool_shape(step.occ)))
        res = self.material.result if self.material.on else None
        if res is not None and res.blanks and self._mat_state is not None:
            first, last = tl.occ_steps.get(step.occ, (idx, idx))
            got = None
            if step.occ >= 0 and first <= idx < last and step.occ in res.occ_snap:
                got = res.during(step.occ, tl.steps[first:last], idx - first, frac,
                                 self._play_cache)
                si = res.occ_snap[step.occ][1]
                n_step = si + 1
                label = f"during {si + 1}: {res.blanks[got[0]].snapshots[si].label}" \
                    if got else ""
            else:                               # between toolpaths: the last one finished
                done = [k for k, (a, b) in tl.occ_steps.items()
                        if b <= idx and k in res.occ_snap]
                if done:
                    bi, si = res.occ_snap[max(done)]
                    got = (bi, res.blanks[bi].snapshots[si].z)
                    n_step = si + 1
                    label = f"after {si + 1}: {res.blanks[bi].snapshots[si].label}"
            if got is not None:
                bi, z = got
                self.material.follow_playback((bi, n_step, z, label))
                self.viewport.set_material((z, res.blanks[bi].present, res.grid))
        self._highlight_output(step.occ)

    def _output_current(self):
        """The program shown in Program output (its move_lines/line_map)
        when it is this job's current program, else None (no misleading
        links to stale text)."""
        shown = getattr(self, "_shown_output", None)
        if not shown or not self.output_view.toPlainText():
            return None
        from convmill.core import digest
        if shown["identity"] != digest.job_identity(self.ws.job):
            return None
        return shown

    def _highlight_output(self, occ):
        """Select the posted line of the move being played (when the post
        records them), else the block of its toolpath."""
        gen = self._output_current()
        tl = self.playback.timeline
        if gen is None or tl is None:
            return
        idx, step, _k = self.playback.current()
        lines = gen.get("move_lines")
        first = last = None
        if lines and 0 <= step.move < len(lines):
            k = step.move
            while k >= 0 and lines[k] is None:
                k -= 1
            if k >= 0:
                first = last = int(lines[k])
        if first is None:
            if occ < 0 or occ >= len(tl.occurrences):
                return
            oc = tl.occurrences[occ]
            entry = next((e for e in gen.get("line_map") or [] if e.get("op_id") == oc.op_id
                          and e.get("placement_id") == oc.placement_id), None)
            if entry is None:
                return
            first, last = int(entry["first_line"]), int(entry["last_line"])
        key = (first, last, gen.get("digest"))
        if getattr(self, "_out_shown", None) == key:
            return
        self._out_shown = key
        doc = self.output_view.document()
        a = doc.findBlockByNumber(max(first - 1, 0))
        b = doc.findBlockByNumber(max(last - 1, 0))
        if not a.isValid():
            return
        from PyQt5.QtGui import QTextCursor
        cur = QTextCursor(a)
        end = b if b.isValid() else doc.lastBlock()
        cur.setPosition(end.position() + max(end.length() - 1, 0), QTextCursor.KeepAnchor)
        self._jumping = True
        self.output_view.setTextCursor(cur)
        self._jumping = False
        self.output_view.centerCursor()

    def _output_clicked(self):
        """A click in Program output jumps playback to that line's move (or
        its toolpath's start)."""
        if getattr(self, "_jumping", False):
            return
        gen = self._output_current()
        tl = self.playback.timeline
        if gen is None or tl is None or not tl.steps:
            return
        line = self.output_view.textCursor().blockNumber() + 1
        lines = gen.get("move_lines")
        if lines:
            ks = [k for k, n in enumerate(lines) if n is not None and n <= line]
            if ks:
                i = tl.first_step_of_move(max(ks))
                if i is not None:
                    self.playback.pause()
                    self.playback.seek(tl.steps[i].t0 + 1e-6)
                    return
        for e in gen.get("line_map") or []:
            if int(e["first_line"]) <= line <= int(e["last_line"]):
                occ = next((k for k, oc in enumerate(tl.occurrences)
                            if oc.op_id == e.get("op_id")
                            and oc.placement_id == e.get("placement_id")), None)
                if occ is not None:
                    self.playback.seek_occurrence(occ)
                return

    def edited(self, rebuild: bool = True):
        if rebuild:
            self._fill_lists()
        self._title()
        self.refresh()
        if self._sketch is not None and self._sketch.isVisible():
            self._sketch.refresh_job()

    # -- drawing lines and arcs (Geometry > Line / Arc) ---------------------
    @property
    def job(self):
        return self.ws.job

    def snap_points(self):
        from convmill.geometry.sketch import snap_points
        return snap_points(self.ws.job.features)

    def add_segment(self, seg, chain_to=None):
        self.ws.checkpoint()
        try:
            f = edits.add_segment(self.ws.job, seg, chain_to)
        except ValueError:
            self.ws.discard_checkpoint()          # refused before anything changed
            raise
        self.sel_features, self.sel_ops = [f.id], []
        self.left.setCurrentWidget(self.geometry)
        self.edited()
        self._picked(f.id)
        return f

    def replace_segment(self, fid, index, seg):
        self.ws.checkpoint()
        try:
            edits.replace_segment(self.ws.job, fid, index, seg)
        except ValueError:
            self.ws.discard_checkpoint()
            raise
        self.edited()
        self._fill_lists()
        self.inspector.show_feature(self.ws, self.ws.job.feature(fid))
        self._show_paths()

    def edit_segment(self, fid, index):
        """Redraw one line or arc of a contour in the Line / Arc entry."""
        from convmill.gui.sketch_dialog import SketchDialog
        if self._sketch is not None:
            old, self._sketch = self._sketch, None
            old.destroyed.disconnect()
            old.close()
        self._sketch = SketchDialog(self, "line", self, edit=(fid, index))
        self._sketch.setAttribute(Qt.WA_DeleteOnClose)
        self._sketch.destroyed.connect(lambda *_: setattr(self, "_sketch", None))
        self._sketch.show()

    def draw(self, kind: str):
        from convmill.gui.sketch_dialog import SketchDialog
        if self._sketch is not None and self._sketch.isVisible():
            self._sketch.kind.setCurrentIndex(1 if kind == "arc" else 0)
            self._sketch.raise_()
            return
        self._sketch = SketchDialog(self, kind, self)
        self._sketch.setAttribute(Qt.WA_DeleteOnClose)
        self._sketch.destroyed.connect(lambda *_: setattr(self, "_sketch", None))
        self._sketch.show()

    # -- selection ---------------------------------------------------------
    def _ops_selected(self, ids):
        self.sel_ops = ids
        if ids:
            op = self.ws.job.operation(ids[0])
            self.sel_features = list(op.feature_ids) if op else []
        self._show_inspector()
        self._show_paths()
        bar = self.playback
        if len(ids) == 1 and bar.active and bar.timeline is not None:
            # Playing back: picking a toolpath jumps to where it starts.
            occ = next((k for k, oc in enumerate(bar.timeline.occurrences)
                        if oc.op_id == ids[0]), None)
            cur = bar.current()[1].occ
            if occ is not None and (cur < 0 or bar.timeline.occurrences[cur].op_id != ids[0]):
                bar.seek_occurrence(occ)

    def _features_selected(self, ids):
        self.sel_features = ids
        self.sel_ops = [o.id for o in self.ws.job.operations
                        if any(f in o.feature_ids for f in ids)] if ids else []
        if ids:
            self.inspector.show_feature(self.ws, self.ws.job.feature(ids[0]))
        self._show_paths()

    def _picked(self, fid):
        self.left.setCurrentWidget(self.geometry)
        self.sel_features = [fid]
        self.geometry.fill(self.ws.job, self.sel_features)
        self._features_selected([fid])

    def _boxed(self, ids):
        """Ctrl+drag in the viewport: select every feature in the box."""
        if not ids:
            self.statusBar().showMessage("Nothing in the box (drag left to right for "
                                         "wholly inside, right to left for touching).", 5000)
            return
        self.left.setCurrentWidget(self.geometry)
        self.sel_features = ids
        self.geometry.fill(self.ws.job, self.sel_features)
        self._features_selected(ids)
        self.statusBar().showMessage(f"{len(ids)} feature(s) selected", 4000)

    def _select_subject(self, subject):
        subject = pattern.base_id(subject or "")
        if self.ws.job.operation(subject):
            self.left.setCurrentWidget(self.program)
            self.sel_ops = [subject]
            self.program.fill(self.ws.job, {}, self.sel_ops)
            self._ops_selected([subject])
            self._fill_lists()
        elif self.ws.job.feature(subject):
            self._picked(subject)

    def _show_inspector(self, keep_scroll=False):
        bar = self.inspector.verticalScrollBar()
        pos = bar.value()
        subject = self.inspector.subject
        machining = [o for o in (self.ws.job.operation(i) for i in self.sel_ops)
                     if o is not None and not o.is_event]
        if len(machining) > 1:
            self.inspector.show_bulk(self.ws, machining)
        elif self.sel_ops and self.ws.job.operation(self.sel_ops[0]):
            op = self.ws.job.operation(self.sel_ops[0])
            ctx = self.plan.contexts.get(op.id) if self.plan else None
            fs = [f for f in self.findings if f.subject == op.id]
            self.inspector.show_operation(self.ws, op, ctx, fs)
        elif subject and subject[0] == "feature" and self.ws.job.feature(subject[1]):
            self.inspector.show_feature(self.ws, self.ws.job.feature(subject[1]))
        else:
            self.inspector.show_empty()
        if keep_scroll:
            QTimer.singleShot(0, lambda: bar.setValue(pos))

    def _typing_in_inspector(self) -> bool:
        w = QApplication.focusWidget()
        return w is not None and self.inspector.isAncestorOf(w)

    def _refresh_inspector_later(self):
        """Rebuild the inspector now, or once the user leaves it: a rebuild
        while a box has focus would swallow what they are typing."""
        if self._typing_in_inspector():
            self._inspector_stale = True
        else:
            self._inspector_stale = False
            self._show_inspector(keep_scroll=True)

    def _focus_changed(self, _old, new):
        if getattr(self, "_inspector_stale", False) and not (
                new is not None and self.inspector.isAncestorOf(new)):
            self._inspector_stale = False
            self._show_inspector(keep_scroll=True)

    def _inspector_changed(self, rebuild):
        self.edited(rebuild=True)
        if rebuild:
            self._show_inspector(keep_scroll=True)

    # -- edits -------------------------------------------------------------
    def add_feature(self, kind):
        self.ws.checkpoint()
        f = edits.add_feature(self.ws.job, kind)
        self.left.setCurrentWidget(self.geometry)
        self.sel_features, self.sel_ops = [f.id], []
        self._fill_lists()
        self.inspector.show_feature(self.ws, f)
        self.edited(rebuild=False)

    def _fill_op_menu(self, menu):
        """Kinds, events and saved templates (re-read each time it opens)."""
        menu.clear()
        for k in registry.operation_kinds():
            if k.category == "machining":
                menu.addAction(k.label, lambda kind=k.kind: self.add_operation(kind))
        menu.addSeparator()
        for k in registry.operation_kinds():
            if k.category == "event":
                menu.addAction(k.label, lambda kind=k.kind: self.add_operation(kind))
        menu.addSeparator()
        sub = menu.addMenu("From template")
        drop = menu.addMenu("Delete template")
        found = templates.TemplateStore().all()
        for t in found:
            label = registry.operation_kind(t["kind"]).label
            sub.addAction(f"{t['name']}  ({label})", lambda t=t: self.add_from_template(t))
            drop.addAction(t["name"], lambda n=t["name"]: self._delete_template(n))
        if not found:
            a = sub.addAction("No templates yet: select a toolpath, Save as template")
            a.setEnabled(False)
            drop.setEnabled(False)

    def add_from_template(self, t):
        self.ws.checkpoint()
        after = self.sel_ops[-1] if self.sel_ops else None
        op = templates.apply(self.ws.job, t, self.sel_features, after=after)
        if op.tool is not None and self.ws.tools:
            self.ws.record_tool(op)
        self.left.setCurrentWidget(self.program)
        self.sel_ops = [op.id]
        self._fill_lists()
        self._show_inspector()
        self.edited(rebuild=False)
        self.statusBar().showMessage(f"Added {op.name} from a template. Set its Surface and "
                                     "Bottom Z: templates never carry dimensions.", 10000)

    def _save_template(self, oid):
        op = self.ws.job.operation(oid)
        if op is None:
            return
        name, ok = QInputDialog.getText(self, "Save as template", "Template name:", text=op.name)
        name = name.strip()
        if not ok or not name:
            return
        store = templates.TemplateStore()
        if store.exists(name) and QMessageBox.question(
                self, "Save as template", f"Replace the template \"{name}\"?") != QMessageBox.Yes:
            return
        try:
            store.save(templates.from_operation(op, name))
        except (OSError, templates.TemplateError) as e:
            QMessageBox.warning(self, "Save as template", str(e))
            return
        self.statusBar().showMessage(f"Saved template \"{name}\" (tool, feeds, settings; "
                                     "no dimensions).", 8000)

    def _delete_template(self, name):
        if QMessageBox.question(self, "Delete template",
                                f"Delete the template \"{name}\"?") == QMessageBox.Yes:
            templates.TemplateStore().delete(name)

    def add_operation(self, kind):
        self.ws.checkpoint()
        after = self.sel_ops[-1] if self.sel_ops else None
        op = edits.add_operation(self.ws.job, kind, self.sel_features, after=after)
        if op.tool is not None and self.ws.tools:
            self.ws.record_tool(op)
        self.left.setCurrentWidget(self.program)
        self.sel_ops = [op.id]
        self._fill_lists()
        self._show_inspector()
        self.edited(rebuild=False)

    def hole_wizard(self):
        from convmill.gui.wizard_holes import HoleWizard
        from convmill.assist import holes
        dlg = HoleWizard(self.ws, self.sel_features, self)
        if dlg.exec_() != dlg.Accepted or not dlg.result_plan.ok:
            return
        self.ws.checkpoint()                          # one undo step
        got = holes.apply(self.ws.job, dlg.result_plan, dlg.request, self.ws.tools,
                          self.ws.profile)
        self.left.setCurrentWidget(self.program)
        self.sel_ops = [o.id for o in got.operations]
        self._fill_lists()
        self._show_inspector()
        self.edited(rebuild=False)
        blank = sum(1 for o in got.operations if o.tool is None)
        self.statusBar().showMessage(
            f"Added {got.group.name}: {len(got.operations)} toolpath(s)"
            + (f", {blank} without a tool (see Findings)" if blank else ""), 10000)

    def starter_job(self):
        from convmill.gui.wizard_starter import StarterWizard
        dlg = StarterWizard(self.ws, self)
        if dlg.exec_() != dlg.Accepted or not dlg.result.ok or not self._confirm_discard():
            return
        self._adopt(Workspace(dlg.result.job, profiles=self.ws.profiles))
        self.left.setCurrentWidget(self.program)
        self.statusBar().showMessage(f"New job {dlg.result.job.name}: "
                                     f"{len(dlg.result.job.operations)} toolpath(s). Add holes "
                                     "with Wizards › Hole wizard.", 10000)

    def toolpath_help(self):
        from convmill.gui.wizard_help import HelpDialog
        op = self.ws.job.operation(self.sel_ops[0]) if self.sel_ops else None
        HelpDialog(op.kind if op else "", self).exec_()

    def setup_sheet(self):
        """Write the operator setup sheet beside the job and open it."""
        import os
        from PyQt5.QtCore import QUrl
        from PyQt5.QtGui import QDesktopServices
        from convmill.assist import setup_sheet
        base = os.path.splitext(self.ws.path)[0] if getattr(self.ws, "path", None) else \
            os.path.join(self._dir(), self.ws.job.name or "job")
        path, _ = QFileDialog.getSaveFileName(self, "Setup sheet", base + " setup.html",
                                              "Web page (*.html)")
        if not path:
            return
        plan, findings = self.ws.check()
        gen = self.ws.job.generated or {}
        html = setup_sheet.render(self.ws.job, plan, findings, self.ws.tools,
                                  program=gen.get("path", "") if isinstance(gen, dict) else "")
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(html)
        except OSError as e:
            QMessageBox.warning(self, "Setup sheet", str(e))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        self.statusBar().showMessage(f"Setup sheet written to {path}", 8000)

    def _op_action(self, action, oid):
        job = self.ws.job
        ids = [o.id for o in job.operations]
        if oid not in ids:
            return
        if action == "delete" and not self._confirm_delete_op(job.operation(oid)):
            return
        self.ws.checkpoint()
        if action == "up":
            edits.move_operation(job, oid, ids.index(oid) - 1)
        elif action == "down":
            edits.move_operation(job, oid, ids.index(oid) + 1)
        elif action == "duplicate":
            self.sel_ops = [edits.duplicate_operation(job, oid).id]
        elif action == "delete":
            edits.delete_operation(job, oid)
            self.sel_ops = []
        self._show_inspector()
        self.edited()

    def _confirm_delete_op(self, op) -> bool:
        """Jacob, 2026-12-17: ask before a toolpath is deleted (Undo still works)."""
        box = QMessageBox(QMessageBox.Question, "Delete toolpath",
                          f"Delete the toolpath \"{op.name}\"?\n\nYou can bring it back "
                          "with Undo (Ctrl+Z).", parent=self)
        delete = box.addButton("Delete", QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        box.exec_()
        return box.clickedButton() is delete

    def _feature_action(self, action, fid):
        job = self.ws.job
        if action == "duplicate":
            from convmill.gui.pattern_dialog import PatternDialog
            f = job.feature(fid)
            dlg = PatternDialog(f, job.display_units, len(job.users_of(fid)), self)
            if dlg.exec_() != PatternDialog.Accepted:
                return
            try:
                xforms = dlg.xforms()
                if dlg.is_linked():
                    self.ws.checkpoint()
                    if dlg.original_move() is not None:     # onto the pattern's circle
                        edits.move_feature(job, fid, dlg.original_move())
                    pat = edits.make_pattern(job, fid, dlg.add_ops.isChecked(),
                                             **dlg.pattern_values())
                    self.sel_features = [pat.id]
                    self.inspector.show_feature(self.ws, pat)
                    self.edited()
                    return
                self.ws.checkpoint()
                copies = edits.pattern_feature(job, fid, xforms, dlg.label(),
                                               dlg.add_ops.isChecked(), dlg.original_move())
            except GeometryIncomplete as e:
                self.ws.drop_checkpoint_if_unchanged()   # no empty undo step
                QMessageBox.warning(self, "Duplicate", f"{f.name} needs its values first "
                                    f"({', '.join(e.fields)}) to be turned or mirrored.")
                return
            self.sel_features = [c.id for c in copies[-1:]]
        elif action == "delete":
            users = job.users_of(fid) + [g for g in job.features if g.kind == "pattern"
                                         and g.params.source == fid]
            if users:
                names = "\n".join(f"  {o.name}" for o in users)
                ok = QMessageBox.question(
                    self, "Delete geometry",
                    f"{job.feature(fid).name} is used by:\n{names}\n\nThose toolpaths will "
                    "lose this geometry. Delete it?")
                if ok != QMessageBox.Yes:
                    return
            self.ws.checkpoint()
            edits.delete_feature(job, fid)
            self.sel_features = []
            self.inspector.show_empty()
        self.edited()

    def _bulk_edit(self, ids, changes):
        self.ws.checkpoint()                        # one undo step for the whole change
        changed, skipped = edits.bulk_edit(self.ws.job, ids, changes)
        self.edited()
        self._show_inspector()
        msg = f"Changed {len(changed)} of {len(ids)} toolpaths."
        if skipped:
            lines = "\n".join(f"  {n}: {why}" for n, why in skipped[:12])
            QMessageBox.information(self, "Bulk edit", f"{msg}\n\nSkipped:\n{lines}")
        else:
            self.statusBar().showMessage(msg + " Undo reverts all of it.", 8000)

    def _inspector_request(self, action, ident):
        if action == "group_ops":
            self.ws.checkpoint()
            g = edits.make_group(self.ws.job, ident.split(","))
            self.sel_ops = [g.members[0]]
            self.edited()
            self._show_inspector()
        elif action == "ungroup":
            self.ws.checkpoint()
            edits.ungroup(self.ws.job, ident)
            self.edited()
            self._show_inspector()
        elif action == "template_op":
            self._save_template(ident)
        elif action in ("like_tool", "like_kind"):
            ids = edits.like_operations(self.ws.job, ident, action.split("_")[1])
            self.left.setCurrentWidget(self.program)
            self.program.fill(self.ws.job, {}, ids)
            self._ops_selected(ids)
            self.statusBar().showMessage(f"{len(ids)} toolpath(s) selected: edit them together "
                                         "in the panel on the right.", 6000)
        elif action in ("extract_wall", "extract_floor"):
            self.ws.checkpoint()
            new = edits.extract_finish(self.ws.job, ident, action.split("_")[1])
            self.sel_ops = [new.id]
            self.edited()
            self._show_inspector()
            self.statusBar().showMessage(
                f"{new.name}: a separate toolpath on the same geometry. Undo reverts it.", 8000)
        elif action == "duplicate_op":
            self._op_action("duplicate", ident)
        elif action == "delete_op":
            self._op_action("delete", ident)
        elif action == "serial_continue":
            self.ws.checkpoint()
            try:
                n = edits.continue_serials(self.ws.job, ident)
            except ValueError as e:
                QMessageBox.information(self, "Serial numbers", str(e))
                return
            self.edited()
            self.inspector.show_feature(self.ws, self.ws.job.feature(ident))
            self.statusBar().showMessage(f"Next run starts at {n}. Undo reverts it.", 6000)
        elif action in ("select_same_diameter", "select_chain", "select_tangent_chain"):
            if action == "select_same_diameter":
                ids = edits.same_diameter(self.ws.job, ident)
            else:
                ids = edits.connected_chain(self.ws.job, ident,
                                            tangent=action == "select_tangent_chain")
            self._boxed(ids)
        elif action.startswith("edit_segment:"):
            self.edit_segment(ident, int(action.split(":", 1)[1]))
        elif action == "to_contour" or action.startswith("cedit:"):
            self.ws.checkpoint()
            try:
                if action == "to_contour":
                    edits.to_contour(self.ws.job, ident)
                else:
                    _, what, value = action.split(":", 2)
                    if what in ("extend_start", "extend_end") and value == "":
                        raise ValueError("Enter a distance: positive extends, negative trims.")
                    edits.contour_edit(self.ws.job, ident, what, value or None)
            except ValueError as e:
                self.ws.discard_checkpoint()      # nothing changed
                QMessageBox.information(self, "Edit contour", str(e))
                return
            self.edited()
            self._fill_lists()
            if self.ws.job.feature(ident):
                self.inspector.show_feature(self.ws, self.ws.job.feature(ident))
            self._show_paths()                     # direction arrow follows at once
        elif action == "text_to_contours":
            self.ws.checkpoint()
            try:
                new = edits.text_to_contours(self.ws.job, ident)
            except (ValueError, GeometryIncomplete) as e:
                self.ws.discard_checkpoint()
                QMessageBox.information(self, "Convert to contours", str(e))
                return
            self.edited()
            self._boxed([g.id for g in new])
            self.statusBar().showMessage(
                f"{len(new)} contour(s) added. Add a pocket or profile to them; the text "
                "itself is unchanged (delete it or leave it unused).", 8000)
        elif action == "pick_font_file":
            import sys
            f = self.ws.job.feature(ident)
            start = f.params.font_file or ("C:/Windows/Fonts" if sys.platform == "win32"
                                           else "/usr/share/fonts")
            path, _ = QFileDialog.getOpenFileName(self, "Outline font", start,
                                                  "Fonts (*.ttf *.otf *.TTF *.OTF);;All files (*)")
            if not path:
                return
            self.ws.checkpoint()
            f.params.font_file = path
            self.edited()
            self.inspector.show_feature(self.ws, f)
        elif action == "stock_outline":
            self.ws.checkpoint()
            try:
                edits.use_as_stock_outline(self.ws.job, ident)
            except ValueError as e:
                QMessageBox.information(self, "Stock outline", str(e))
                return
            self.edited()
            self.statusBar().showMessage("Stock is now this outline (Setup shows the box "
                                         "around it). Turn on Material to see it.", 8000)
        elif action == "duplicate_feature":
            self._feature_action("duplicate", ident)
        elif action == "delete_feature":
            self._feature_action("delete", ident)
        elif action == "select_feature":
            if self.ws.job.feature(ident):
                self.left.setCurrentWidget(self.geometry)
                self._picked(ident)
        elif action == "independent":
            op = self.ws.job.operation(ident)
            self.ws.checkpoint()
            for fid in list(op.feature_ids):
                if len(self.ws.job.users_of(fid)) > 1:
                    edits.make_independent(self.ws.job, ident, fid)
            self._show_inspector()
            self.edited()

    def _reordered(self, ids):
        self.ws.checkpoint()
        lookup = {o.id: o for o in self.ws.job.operations}
        self.ws.job.operations = [lookup[i] for i in ids if i in lookup]
        self.edited()

    def _table_edit(self, cells, text):
        """Typing in the operation table: every selected cell of that column."""
        from convmill.app import op_table
        if not cells:
            return
        job = self.ws.job
        tools_before = {oid: job.operation(oid).tool for oid, _ in cells if job.operation(oid)}
        try:
            op_table.check(cells, text)       # refuse bad input before any undo step
        except op_table.EntryError as e:
            QMessageBox.information(self, "Toolpath table", str(e))
            self._fill_lists()
            return
        self.ws.checkpoint()
        changed, skipped = op_table.apply(job, cells, text, job.display_units)
        for oid, before in tools_before.items():
            op = job.operation(oid)
            if op.tool != before and op.tool is not None:
                self.ws.record_tool(op)
        self.edited()
        self._show_inspector(keep_scroll=True)
        msg = f"Changed {changed} value(s)."
        if skipped:
            msg += " Skipped: " + "; ".join(skipped[:4]) + (" ..." if len(skipped) > 4 else "")
        self.statusBar().showMessage(msg + " Undo reverts it.", 8000)

    def _toggled(self, oid, on):
        op = self.ws.job.operation(oid)
        if op and op.enabled != on:
            self.ws.checkpoint()
            op.enabled = on
            self.edited()

    def _add_placement(self):
        self.ws.checkpoint()
        edits.add_placement(self.ws.job)
        self.edited()

    def _remove_placement(self):
        row = self.setup.selected_placement_row()
        places = self.ws.job.placements
        if len(places) <= 1:
            return
        self.ws.checkpoint()
        del places[row if 0 <= row < len(places) else -1]
        self.edited()

    def _accept(self, finding):
        self.ws.accept(finding)
        self.edited()

    def _accept_tool(self, oid):
        op = self.ws.job.operation(oid)
        if op:
            self.ws.checkpoint()
            self.ws.record_tool(op)
            self.edited()

    def undo(self):
        if self.ws.undo():
            self._show_inspector()
            self.reload_all()

    def redo(self):
        if self.ws.redo():
            self._show_inspector()
            self.reload_all()

    def _units_changed(self, _i):
        units = self.units_box.currentData()
        if units != self.ws.job.display_units:
            self.ws.checkpoint()
            self.ws.job.display_units = units
            self.viewport.units = units
            self.reload_all()

    def _profile_changed(self, _i):
        pid = self.profile_box.currentData()
        if pid and pid != self.ws.job.profile_id:
            self.ws.checkpoint()
            self.ws.job.profile_id = pid
            self.edited()

    def _hover(self, x, y):
        u = self.ws.job.display_units
        z = self.material.remaining(x, y)
        stock = f"  stock Z {fmt(z, 'length', u, False)}" if z is not None else ""
        self.status_hover.setText(f"X {fmt(x, 'length', u, False)}  Y {fmt(y, 'length', u, False)}"
                                  f"{stock}  ")

    def _region(self, x0, y0, x1, y1):
        """Shift+drag in the top view: what is left inside the box (P5)."""
        got = self.material.region(x0, y0, x1, y1)
        if got is None:
            self.statusBar().showMessage("Turn on Material (with stock in Setup) to query a "
                                         "region: Shift+drag a box in the top view.", 6000)
            return
        st, label, target_name = got
        u = self.ws.job.display_units

        def L(v):
            return fmt(v, "length", u, False)
        area_k = 645.16 if u == "mm" else 1.0
        vol_k = 16387.064 if u == "mm" else 1.0
        a_unit, v_unit = ("mm²", "mm³") if u == "mm" else ("in²", "in³")
        lines = [f"Box X {L(st.box[0])} to {L(st.box[2])}, Y {L(st.box[1])} to {L(st.box[3])}",
                 f"Shown: {label}"]
        if not st.stock_area:
            lines.append("No stock inside this box.")
        else:
            lines += [f"Stock area: {st.stock_area * area_k:.4g} {a_unit}, "
                      f"cut so far: {100 * st.cut_area / st.stock_area:.0f}%",
                      f"Remaining Z: {L(st.min_z)} to {L(st.max_z)}",
                      f"Removed inside the box: {st.removed * vol_k:.4g} {v_unit}"]
            if st.below_target is not None:
                lines.append(f"At or below {target_name}'s bottom Z: {100 * st.below_target:.0f}%")
            if st.unknown:
                names = ", ".join(self.ws.job.operation(i).name for i in st.unknown
                                  if self.ws.job.operation(i))
                lines.append(f"Unknown: not simulated ({names}); stock may be lower.")
            lines.append(f"Grid cell {L(st.cell)}: an illustrative height map, not a "
                         "clearance check.")
        QMessageBox.information(self, "Material in region", "\n".join(lines))

    # -- files ---------------------------------------------------------------
    def _confirm_discard(self) -> bool:
        if not self.ws.dirty:
            return True
        r = QMessageBox.question(self, "Unsaved changes", "Save changes to this job first?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save_job()
        return r == QMessageBox.Discard

    def _adopt(self, ws):
        tools = self.ws.tools
        self.ws = ws
        if ws.tools is None:
            ws.tools = tools
        self.setup.changing.disconnect()
        self.setup.changing.connect(self.ws.checkpoint)
        self.sel_ops, self.sel_features = [], []
        self.viewport._fitted = False
        self.inspector.show_empty()
        self.output_view.clear()
        self.reload_all()

    def load_job_tools(self, ws) -> None:
        """Give an opened job a tool table: the one it was saved with, else
        the last one loaded with Tool table..., else the one already open
        (_adopt keeps it). Without one nothing plans and nothing plays."""
        from convmill.gui.app import resource
        example = resource("examples", "tool.tbl")
        # A job saved from a bundled example before jobs remembered their
        # table still carries the example's job id: give it the example's.
        from_example = example if str(ws.job.id) in _example_job_ids() else ""
        try:                            # the ready-to-go table (engine, PR 14)
            from convmill.tools.table import standard_table_path
            standard = standard_table_path()
        except ImportError:
            standard = ""
        for path in (ws.tool_table_hint(example),
                     self.settings.value("tool_table") or "", from_example, standard):
            if path and os.path.isfile(path):
                try:
                    ws.load_tools(path)
                    return
                except OSError:
                    continue

    def new_job(self):
        if self._confirm_discard():
            self._adopt(Workspace(profiles=self.ws.profiles))

    def open_job(self, path=None):
        if not self._confirm_discard():
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open job", self._dir(),
                                                  "Conversational Mill job (*.json)")
        if not path:
            return
        try:
            ws = Workspace.open(path, self.ws.profiles)
        except (JobFileError, OSError, ValueError, TypeError) as e:
            QMessageBox.warning(self, "Open job", f"Could not open {path}:\n{e}")
            return
        self.settings.setValue("last_dir", os.path.dirname(path))
        self.load_job_tools(ws)
        self._adopt(ws)
        if ws.report.notes:
            QMessageBox.information(self, "Opened", "\n".join(ws.report.notes))

    def append_job(self):
        from convmill.core.persistence import load_job
        from convmill.exchange.append import append_job
        path, _ = QFileDialog.getOpenFileName(self, "Append job", self._dir(),
                                              "Conversational Mill job (*.json)")
        if not path:
            return
        try:
            other, _report = load_job(path)
        except (JobFileError, OSError, ValueError, TypeError) as e:
            QMessageBox.warning(self, "Append job", f"Could not open {path}:\n{e}")
            return
        self.ws.checkpoint()                      # one undo step
        rep = append_job(self.ws.job, other)
        self.sel_ops = list(rep.operations_added)
        self.sel_features = list(rep.features_added)
        self.viewport._fitted = False
        self.edited()
        self._show_inspector()
        lines = [f"From {other.name}: {len(rep.features_added)} geometry added, "
                 f"{rep.features_reused} already here (shared); "
                 f"{len(rep.operations_added)} toolpath(s) added, "
                 f"{len(rep.operations_skipped)} already here (skipped)."] + rep.notes
        QMessageBox.information(self, "Append job", "\n".join(lines))

    def import_dxf(self):
        from convmill.exchange import dxf
        from convmill.gui.dxf_dialog import DxfDialog
        if not dxf.available():
            QMessageBox.information(self, "Import DXF", "DXF import needs the optional ezdxf "
                                    "package, which is not installed in this build.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import DXF", self._dir(),
                                              "DXF drawing (*.dxf)")
        if not path:
            return
        try:
            report = dxf.scan(path)
        except Exception as e:                    # noqa: BLE001 - shown to the operator
            QMessageBox.warning(self, "Import DXF", f"Could not read {path}:\n{e}")
            return
        dlg = DxfDialog(report, self.ws.job.display_units, self)
        if dlg.exec_() != dlg.Accepted:
            return
        feats, rep = dxf.load(path, dlg.options)
        if not feats:
            QMessageBox.information(self, "Import DXF", "Nothing to import from the chosen layers.")
            return
        self.ws.checkpoint()                      # one undo step for the whole import
        self.ws.job.features.extend(feats)
        self.sel_features, self.sel_ops = [f.id for f in feats], []
        self.left.setCurrentWidget(self.geometry)
        self.viewport._fitted = False
        self.edited()
        lines = [f"Imported {rep.circles} circle(s), {rep.closed_chains} closed and "
                 f"{rep.open_chains} open contour(s)."] + rep.notes
        QMessageBox.information(self, "Import DXF", "\n".join(lines))

    def export_dxf(self):
        from convmill.exchange import dxf
        if not dxf.available():
            QMessageBox.information(self, "Export DXF", "DXF export needs the optional ezdxf "
                                    "package, which is not installed.")
            return
        job = self.ws.job
        chosen = [job.feature(i) for i in self.sel_features if job.feature(i)]
        feats = chosen or list(job.features)
        if not feats:
            QMessageBox.information(self, "Export DXF", "There is no geometry to export.")
            return
        what = f"{len(chosen)} selected feature(s)" if chosen else "all geometry"
        path, _ = QFileDialog.getSaveFileName(self, f"Export {what} as DXF", self._dir(),
                                              "DXF drawing (*.dxf)")
        if not path:
            return
        if not path.lower().endswith(".dxf"):
            path += ".dxf"
        try:
            rep = dxf.export(job, feats, path, units=self.ws.job.display_units)
        except (OSError, dxf.DxfUnavailable) as e:
            QMessageBox.warning(self, "Export DXF", f"Could not write {path}:\n{e}")
            return
        msg = f"Wrote {rep.entities} entit{'y' if rep.entities == 1 else 'ies'} ({self.ws.job.display_units}) to {path}."
        if rep.skipped:
            msg += "\n\nLeft out (incomplete): " + ", ".join(rep.skipped)
        QMessageBox.information(self, "Export DXF", msg)

    def import_csv(self):
        from convmill.exchange import csv_points
        from convmill.gui.csv_dialog import CsvDialog
        path, _ = QFileDialog.getOpenFileName(self, "Import CSV points", self._dir(),
                                              "Point lists (*.csv *.txt *.tsv);;All files (*)")
        if not path:
            return
        try:
            report = csv_points.read(path)
        except OSError as e:
            QMessageBox.warning(self, "Import CSV", f"Could not read {path}:\n{e}")
            return
        if not report.rows:
            QMessageBox.information(self, "Import CSV", "The file has no data rows.")
            return
        dlg = CsvDialog(report, self.ws.job.display_units, self)
        if dlg.exec_() != dlg.Accepted:
            return
        feats, res = csv_points.load(report, dlg.options)
        if not feats:
            QMessageBox.information(self, "Import CSV", "No row had both an X and a Y number.")
            return
        self.ws.checkpoint()                      # one undo step for the whole import
        self.ws.job.features.extend(feats)
        self.sel_features, self.sel_ops = [f.id for f in feats], []
        self.left.setCurrentWidget(self.geometry)
        self.viewport._fitted = False
        self.edited()
        lines = [f"Imported {res.points} point(s) into {len(feats)} feature(s)."]
        if res.duplicates:
            lines.append(f"{res.duplicates} repeated point(s) left out.")
        if res.skipped:
            lines.append(f"{len(res.skipped)} row(s) skipped:")
            lines += [f"  row {n}: {why}" for n, why in res.skipped[:10]]
            if len(res.skipped) > 10:
                lines.append(f"  ... and {len(res.skipped) - 10} more")
        QMessageBox.information(self, "Import CSV", "\n".join(lines))

    def open_example(self, name):
        """Open a bundled example as an unsaved draft with its tool table."""
        if not self._confirm_discard():
            return
        from convmill.gui.app import resource
        with open(resource("examples", name), encoding="utf-8") as fh:
            ws = Workspace.from_text(fh.read())
        ws.profiles = self.ws.profiles
        ws.load_tools(resource("examples", "tool.tbl"))
        self._adopt(ws)

    def save_job(self) -> bool:
        """Save: the job file and its program, over the files already there."""
        if not self.ws.path or self.ws.report.read_only:
            return self.save_job_as()
        return self._save_pair(self.ws.path, self._program_path(self.ws.path))

    def save_job_as(self) -> bool:
        """Save As: pick the job file, then the program file (each can get
        its own name; cancelling the second saves the job only)."""
        start = self.ws.path or self.ws.origin or \
            os.path.join(self._dir(), f"{self.ws.job.name}.json")
        path, _ = QFileDialog.getSaveFileName(self, "Save job as", start,
                                              "Conversational Mill job (*.json)")
        if not path:
            return False
        if not path.lower().endswith(".json"):
            path += ".json"
        units = self.ws.job.display_units
        ngc, _ = QFileDialog.getSaveFileName(
            self, f"Save program as ({units})", os.path.splitext(path)[0] + ".ngc",
            "LinuxCNC program (*.ngc)")
        if ngc and not ngc.lower().endswith(".ngc"):
            ngc += ".ngc"
        ok = self._save_pair(path, ngc or None)
        if ok:
            self.settings.setValue("last_dir", os.path.dirname(path))
        return ok

    def save_state(self) -> str:
        """'unsaved', 'saved' (job and its current program on disk) or
        'job_only' (job saved, program missing, blocked or out of date)."""
        if self.ws.dirty or not self.ws.path:
            return "unsaved"
        try:
            ok = self.ws.program_written(self._program_path(self.ws.path),
                                         self.ws.job.display_units)
        except OSError:
            ok = False
        return "saved" if ok else "job_only"

    def _show_save_state(self):
        state = self.save_state()
        if state == "saved":
            ngc = os.path.basename(self._program_path(self.ws.path))
            text, color = f"Saved: job + {ngc}", style.ACCENT
            tip = "The job file and its program on disk match what you see."
        elif state == "job_only":
            text, color = "Job saved, program not saved", style.WARN
            tip = ("The program on disk is missing or out of date (or findings block "
                   "it). Save writes it.")
        else:
            text, color = "Not saved", style.WARN
            tip = "Changes since the last Save. Save writes the job and its program."
        self.status_saved.setText(f"  \u25cf {text}  ")
        self.status_saved.setStyleSheet(f"color: {color};")
        self.status_saved.setToolTip(tip)

    def _program_path(self, job_path: str) -> str:
        """Where Save writes the program: where this job last wrote it, else
        next to the job file with the same name."""
        gen = self.ws.job.generated or {}
        ui = self.ws.job.ui if isinstance(self.ws.job.ui, dict) else {}
        moved = ui.get("saved_as") and \
            os.path.abspath(ui["saved_as"]) != os.path.abspath(job_path)
        if gen.get("path") and not moved:
            return gen["path"]
        return os.path.splitext(job_path)[0] + ".ngc"   # new, or a copied job file

    def _save_pair(self, job_path: str, ngc_path) -> bool:
        """Write the program (when one is wanted and nothing blocks it), then
        the job file, so the job records the program it matches."""
        units = self.ws.job.display_units
        note = ""
        if ngc_path:
            try:
                if not self.ws.program_written(ngc_path, units):
                    res = self.ws.generate(ngc_path, units, overwrite=True)
                    self._show_output(res.text, res.digest)
                note = f" and {os.path.basename(ngc_path)}"
            except GenerationBlocked as e:
                n = len(e.findings)
                note = (f"; program not written: {n} finding{'' if n == 1 else 's'} "
                        "block it (see Findings)" if n else
                        "; program not written: no post for this machine")
                self.bottom.setCurrentWidget(self.findings_panel)
            except OSError as e:
                QMessageBox.warning(self, "Save program", str(e))
                note = "; program not written"
        try:
            self.ws.save(job_path)
        except OSError as e:
            QMessageBox.warning(self, "Save", str(e))
            return False
        self.statusBar().showMessage(f"Saved {os.path.basename(job_path)}{note}", 8000)
        self._title()
        return True

    def _dir(self) -> str:
        return self.settings.value("last_dir", os.path.expanduser("~"))

    def load_tools(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Load tool table", self._dir(),
                                                  "LinuxCNC tool table (*.tbl);;All files (*)")
        if not path:
            return
        try:
            self.ws.load_tools(path)
        except OSError as e:
            QMessageBox.warning(self, "Tool table", str(e))
            return
        self.settings.setValue("tool_table", path)
        self.edited()
        if self.inspector.subject:
            self._show_inspector(keep_scroll=True)

    def generate(self):
        """Post the program and show it in Program output. Writes nothing:
        Save writes the job and this program together."""
        from convmill.gui.finding_fixes import blocked_before_generate
        if blocked_before_generate(self):             # say what blocks, with its fix buttons
            return
        units = self.ws.job.display_units
        try:
            plan, res = self.ws.post_program(units)
        except GenerationBlocked as e:
            text = "\n".join(f"- {f.message}" for f in e.findings[:12]) or "No post available"
            QMessageBox.warning(self, "Generate program",
                                f"Resolve or accept these first:\n\n{text}")
            self.bottom.setCurrentWidget(self.findings_panel)
            self.finding_fixes.select_first_blocking()
            return
        from convmill.core import digest
        self._show_output(res.text, digest.sha256(res.text.encode("utf-8")),
                          getattr(res, "move_lines", None), res.line_map)
        m, s = divmod(int(plan.seconds), 60)
        where = os.path.basename(self._program_path(self.ws.path)) if self.ws.path else \
            "the job and program"
        self.statusBar().showMessage(
            f"Program ready · {units} · est. {m}:{s:02d} · not written yet: Save writes "
            f"{where}", 10000)
        self._title()

    def _show_output(self, text, out_digest, move_lines=None, line_map=None):
        """Show a posted program and remember what it belongs to, so
        playback links to it only while the job is unchanged."""
        from convmill.core import digest
        gen = self.ws.job.generated or {}
        if move_lines is None and gen.get("output_digest") == out_digest:
            move_lines, line_map = gen.get("move_lines"), gen.get("line_map")
        self._shown_output = {"identity": digest.job_identity(self.ws.job),
                              "digest": out_digest, "move_lines": move_lines,
                              "line_map": line_map}
        self._out_shown = None
        self._jumping = True
        self.output_view.setPlainText(text)
        self._jumping = False
        self.bottom.setCurrentWidget(self.output_view)
        self._highlight_output(self.playback.current()[1].occ
                               if self.playback.active else -1)

    # -- live link to the mill (Send to Edit) ----------------------------------
    def _link_state(self, state: str, detail: str):
        self.link_state = (state, detail)
        if state == "offline" and self.ws.tools is not None:
            self.ws.tools.connected = False     # keep the last table as an offline copy
        if state == "offline" and self._pending_review:
            self.statusBar().showMessage("Lost the mill before it answered; nothing was "
                                         "resent. Send again when it is back.", 10000)
            self._pending_review = None
        self._title()

    def _send_enabled(self):
        on = self.link is not None and self.link_state[0] == "connected" \
            and self._pending_review is None
        self.a_send.setEnabled(on)
        self.a_send.setToolTip(
            "Ask the mill's Edit tab to open the last generated program for review. "
            "It never loads or starts it." if on else
            f"Not available: {self.link_state[1] if self.link_state[0] != 'connected' else 'waiting for the mill'}. "
            "Edit NGC (Ctrl+E) reviews and edits the program offline.")

    def _link_message(self, msg: dict):
        kind, body = msg["kind"], msg["body"]
        if kind == "snapshot":
            if handoff.apply_snapshot(self.ws, body):
                self.edited()
                if self.inspector.subject:
                    self._show_inspector(keep_scroll=True)
            self._title()
        elif kind == "focus":
            self.showNormal()
            self.raise_()
            self.activateWindow()
        elif kind == "review_result":
            if self._pending_review != body["request"]:
                return                                  # an answer to nothing we wait for
            self._pending_review = None
            self._send_enabled()
            if body["outcome"] == "accepted":
                self.statusBar().showMessage(
                    f"Mill, {os.path.basename(body['accepted']['path'])}: {body['message']}",
                    12000)
            else:
                QMessageBox.information(self, "Send to Edit",
                                        f"The mill did not open the program "
                                        f"({body['reason']}).\n\n{body['message']}")

    def send_to_edit(self):
        if self.link is None or not self.link.connected:
            return
        try:
            body = handoff.review_request(self.ws)
        except handoff.NotSendable as e:
            QMessageBox.information(self, "Send to Edit", str(e))
            return
        try:
            self.link.send("open_for_review", body)
        except ConnectionError as e:
            QMessageBox.warning(self, "Send to Edit", f"Lost the mill: {e}")
            return
        self._pending_review = body["request"]
        self._send_enabled()
        self.statusBar().showMessage("Sent to the mill; waiting for Edit to answer...", 8000)

    def review_program(self):
        """Open the offline Review / Edit window on the program in Program
        output, generating it first (preview only, no file) when needed."""
        win = getattr(self, "_review_win", None)
        if win is not None and win.isVisible():
            win.showNormal()
            win.raise_()
            win.activateWindow()
            return win
        if self._output_current() is None:
            self.generate()
            if self._output_current() is None:
                return None                  # generate said what blocks it
        from convmill.gui.program_review import ReviewWindow
        from convmill.review.ngc import Limits
        prof = self.ws.profile
        tools = self.ws.tools.tools if self.ws.tools is not None else None
        limits = Limits(max_feed=getattr(prof, "max_feed", 0.0) or 0.0,
                        spindle_max=getattr(prof, "spindle_max", 0.0) or 0.0,
                        rapid_feed=getattr(prof, "rapid_feed", 0.0) or 0.0,
                        tools=set(tools) if tools is not None else None,
                        radius={n: t.diameter / 2 for n, t in (tools or {}).items()
                                if t.diameter})
        protected = self._program_path(self.ws.path) if self.ws.path else ""
        name = os.path.basename(protected) if protected else f"{self.ws.job.name}.ngc"
        win = ReviewWindow(self.output_view.toPlainText(),
                           f"Generated program: {name} (as shown in Program output)",
                           units=self.ws.job.display_units,
                           features=pattern.expand(self.ws.job, self.ws.job.features),
                           limits=limits, protected=protected,
                           start_dir=os.path.dirname(protected) if protected else self._dir(),
                           parent=self)
        win.setWindowFlag(Qt.Window, True)
        win.show()
        self._review_win = win
        return win

    def return_to_mill(self):
        if self.link is not None and self.link.connected:
            try:
                self.link.send("focus", {})
            except ConnectionError:
                pass
        self.showMinimized()

    def showEvent(self, e):
        super().showEvent(e)
        if not getattr(self, "_sized", False) and self.settings.value("split") is None:
            self._sized = True
            w = max(self.split.width(), 1200)
            left, right = int(w * 0.19), int(w * 0.235)
            self.split.setSizes([left, w - left - right, right])

    # -- recovery and close ------------------------------------------------
    def _write_recovery(self):
        try:
            if self.ws.dirty:
                storage.write_recovery(self.ws.job.id, self.ws.path, self.ws.recover_text())
            else:                       # back to the saved state (Undo): no stale draft
                storage.clear_recovery(self.ws.job.id, self.ws.path)
        except OSError:
            pass

    def closeEvent(self, e):
        if not self._confirm_discard():
            e.ignore()
            return
        storage.clear_recovery(self.ws.job.id, self.ws.path)
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("split", self.split.saveState())
        self.settings.setValue("centre", self.centre.saveState())
        self.planner.cancel()
        self.planner.wait(10000)         # no worker may outlive the window
        self.field_suggest.shutdown()
        self.material.shutdown()
        if self.link is not None:
            self.link.stop()
        e.accept()
