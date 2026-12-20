"""Right-hand contextual parameters for the selected operation or feature."""

from __future__ import annotations

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QComboBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                             QLabel, QListWidget, QListWidgetItem, QPushButton, QScrollArea,
                             QVBoxLayout, QWidget)

from convmill.core import registry
from convmill.core.record import LENGTH
from convmill.core.units import fmt
from convmill.gui import style
from convmill.gui.forms import RecordForm

ROLE_ID = Qt.UserRole


class Inspector(QScrollArea):
    changing = pyqtSignal()
    changed = pyqtSignal(bool)        # True when the panel must be rebuilt
    request = pyqtSignal(str, str)    # (action, id)
    bulk = pyqtSignal(object, object)  # (op ids, changes)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.ws = None
        self.subject = None
        self._restore = None
        self.verticalScrollBar().rangeChanged.connect(lambda *_: self._restore_scroll())
        self.show_empty()

    def _restore_scroll(self):
        if self._restore and self._restore[0] is not None \
                and self._restore[0] == self.subject:
            self.verticalScrollBar().setValue(self._restore[1])

    def _host(self):
        # The old panel may hold the widget whose signal asked for this
        # rebuild: QScrollArea.setWidget would delete it at once, under the
        # running signal (a hard crash). Keep it parented and delete it from
        # the event loop instead.
        # Rebuilding the same subject (a field edit, a replan) keeps the
        # scroll position; a different subject starts at the top.
        bar = self.verticalScrollBar()
        # (A list refresh can pass through the empty panel on the way back to
        # the same subject, so an empty panel keeps what was recorded.)
        if self.subject is not None and (self._restore is None
                                         or self._restore[0] != self.subject):
            self._restore = (self.subject, bar.value())   # not mid-rebuild already
        token = self._restore
        QTimer.singleShot(0, self._restore_scroll)
        QTimer.singleShot(400, lambda: self._restore is token and setattr(self, "_restore", None))
        old = self.takeWidget()
        if old is not None:
            old.hide()
            old.setParent(self)
            old.deleteLater()
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(10)
        self.setWidget(w)
        return lay

    def show_empty(self):
        lay = self._host()
        t = QLabel("Select a toolpath or a feature")
        t.setObjectName("muted")
        lay.addWidget(t)
        tip = QLabel("Add geometry from forms (Geometry menu), then add toolpaths that use "
                     "it. Every field can stay blank until you know it.")
        tip.setWordWrap(True)
        tip.setObjectName("muted")
        lay.addWidget(tip)
        lay.addStretch(1)
        self.subject = None

    def show_bulk(self, ws, ops):
        from convmill.gui.bulk_panel import BulkPanel
        lay = self._host()
        self._title(lay, f"{len(ops)} toolpaths", "Bulk edit")
        panel = BulkPanel(ops, ws.job.display_units)
        ids = [o.id for o in ops]
        panel.apply.connect(lambda ch: self.bulk.emit(ids, ch))
        lay.addWidget(panel)
        gb = QPushButton(f"Group these {len(ops)} toolpaths")
        gb.setToolTip("Groups are organizational; lock one to keep its toolpaths together "
                      "in every order mode")
        gb.setProperty("inspectKey", "group_ops")
        gb.clicked.connect(lambda: self.request.emit("group_ops", ",".join(ids)))
        lay.addWidget(gb)
        lay.addStretch(1)
        self.subject = ("bulk", tuple(ids))

    def _title(self, lay, title, badge):
        row = QHBoxLayout()
        t = QLabel(title)
        t.setObjectName("title")
        row.addWidget(t, 1)
        b = QLabel(badge)
        b.setObjectName("badge")
        row.addWidget(b)
        lay.addLayout(row)

    def _form(self, record, units, skip=(), pictures=None):
        form = RecordForm(record, units, skip=skip, pictures=pictures)
        form.changing.connect(self.changing)
        form.changed.connect(lambda name: self.changed.emit(name in ("name", "kind", "layout")))
        return form

    def _pattern_editor(self, ws, f, units):
        """Source picker, layout and only the numbers that layout uses; the
        pattern is edited as one unit (Jacob, 2026-12-17)."""
        from convmill.geometry import pattern
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("Repeats"))
        src = QComboBox()
        src.setProperty("inspectKey", "source")
        for g in ws.job.features:
            if g.kind != "pattern":
                src.addItem(g.name, g.id)
        src.setCurrentIndex(max(src.findData(f.params.source), 0))

        def pick(_i):
            if src.currentData() != f.params.source:
                self.changing.emit()
                f.params.source = src.currentData()
                self.changed.emit(True)
        src.currentIndexChanged.connect(pick)
        row.addWidget(src, 1)
        edit = QPushButton("Edit source")
        edit.setProperty("inspectKey", "edit_source")
        edit.clicked.connect(lambda: self.request.emit("select_feature", f.params.source))
        row.addWidget(edit)
        v.addLayout(row)
        v.addWidget(self._form(f.params, units, skip=pattern.hidden_fields(f.params)))
        try:
            n = len(pattern.xforms(f.params))
            note = f"{n} instances including the source."
            if pattern.translation_only(f.params):
                note += " Can post as one subroutine called per instance."
        except Exception as e:                      # noqa: BLE001 - shown to the user
            note = f"Incomplete: {e}"
        t = QLabel(note)
        t.setWordWrap(True)
        t.setObjectName("muted")
        v.addWidget(t)
        return box

    def _group(self, lay, title, widget, key=None):
        box = QGroupBox(title)
        box.setProperty("inspectKey", key or title)   # F12 names (gui/inspect.py)
        inner = QVBoxLayout(box)
        inner.setContentsMargins(8, 6, 8, 8)
        inner.addWidget(widget)
        lay.addWidget(box)
        return box

    # -- operation -------------------------------------------------------
    def show_operation(self, ws, op, ctx=None, findings=()):
        self.ws, self.subject = ws, ("op", op.id)
        units = ws.job.display_units
        lay = self._host()
        spec = op.spec
        self._title(lay, op.name, spec.label if spec else op.kind)
        if spec is None:
            t = QLabel("This toolpath type is not supported by this version. It is kept "
                       "unchanged and is not planned.")
            t.setWordWrap(True)
            lay.addWidget(t)
            lay.addStretch(1)
            return
        lay.addWidget(self._form(op, units))
        for f in findings:
            done = " (accepted)" if f.accepted else ""
            msg = QLabel(f"{f.severity.upper()}{done}: {f.message}")
            msg.setWordWrap(True)
            msg.setStyleSheet(f"color: {style.SEVERITY[f.severity]};")
            lay.addWidget(msg)
        if spec.category == "machining":
            self._group(lay, "Geometry", self._geometry_picker(ws, op))
            self._group(lay, "Tool", self._tool_picker(ws, op))
            self._group(lay, "Heights", self._form(op.heights, units))
            self._group(lay, "Feeds and speed", self._form(op.cutting, units))
        self._group(lay, spec.label + " settings",
                    self._form(op.params, units, pictures=self._pictures(ws, op)),
                    key="settings")
        if ctx is not None:
            self._group(lay, "Effective values", self._effective(ctx, units))
        grp = ws.job.group_of(op.id)
        if grp is not None:
            box = QWidget()
            v = QVBoxLayout(box)
            v.setContentsMargins(0, 0, 0, 0)
            v.addWidget(self._form(grp, units))
            names = [ws.job.operation(m).name for m in grp.members if ws.job.operation(m)]
            members = QLabel(", ".join(names))
            members.setWordWrap(True)
            members.setObjectName("muted")
            v.addWidget(members)
            ub = QPushButton("Ungroup")
            ub.setProperty("inspectKey", "ungroup")
            ub.clicked.connect(lambda: self.request.emit("ungroup", grp.id))
            v.addWidget(ub)
            self._group(lay, "Group", box, key="group")
        acts = (("Duplicate", "duplicate_op"), ("Delete", "delete_op"))
        if spec.category == "machining":
            acts += (("Save as template...", "template_op"),)
        from convmill.app.edits import finishes_of
        for which in finishes_of(op):
            acts += ((f"Extract {which} finish", f"extract_{which}"),)
        # Two buttons per row: four in one row would not fit the inspector
        # and were cut off at its right edge.
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        for i, (label, act) in enumerate(acts):
            b = QPushButton(label)
            b.setProperty("inspectKey", act)
            b.clicked.connect(lambda _=False, a=act: self.request.emit(a, op.id))
            grid.addWidget(b, i // 2, i % 2)
        lay.addLayout(grid)
        if spec.category == "machining":
            lay.addWidget(QLabel("Change all with"))
            row = QHBoxLayout()
            same = (("same tool", "like_tool"), (f"same type ({spec.label})", "like_kind"))
            for label, act in same[0 if op.tool is not None else 1:]:
                b = QPushButton(label)
                b.setProperty("inspectKey", act)
                b.setToolTip("Select these toolpaths and edit them together")
                b.clicked.connect(lambda _=False, a=act: self.request.emit(a, op.id))
                row.addWidget(b)
            row.addStretch(1)
            lay.addLayout(row)
        lay.addStretch(1)

    def _pictures(self, ws, op) -> dict:
        """Picture choosers for this operation's settings (gui/pictures.py),
        fitted to its geometry: line sides for open chains, shape sides for
        closed shapes."""
        from convmill.gui import pictures as P
        feats = [f for f in (ws.job.feature(i) for i in op.feature_ids) if f is not None]
        is_open = [f.kind == "contour" and not f.params.closed for f in feats]
        if op.kind in ("profile", "chamfer"):
            return {"side": P.side_options(any(is_open), not all(is_open) or not feats)}
        if op.kind == "pocket":
            return {"mode": P.POCKET_MODES}
        return {}

    def _geometry_picker(self, ws, op):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lst = QListWidget()
        lst.setProperty("inspectKey", "features")
        lst.setFixedHeight(min(28 * max(len(ws.job.features), 2), 150))
        allowed = op.spec.feature_kinds
        for f in ws.job.features:
            kind = f.kind
            if kind == "pattern":                      # judged by what it repeats
                src = ws.job.feature(f.params.source)
                kind = src.kind if src is not None else kind
            if allowed and kind not in allowed:
                continue
            it = QListWidgetItem(f.name)
            it.setData(ROLE_ID, f.id)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if f.id in op.feature_ids else Qt.Unchecked)
            shared = len(ws.job.users_of(f.id))
            if shared > 1 and f.id in op.feature_ids:
                it.setText(f"{f.name}   (shared by {shared} toolpaths)")
            lst.addItem(it)

        def changed(_item):
            ids = [lst.item(i).data(ROLE_ID) for i in range(lst.count())
                   if lst.item(i).checkState() == Qt.Checked]
            ordered = [x for x in op.feature_ids if x in ids] + \
                      [x for x in ids if x not in op.feature_ids]
            if ordered != op.feature_ids:
                self.changing.emit()
                op.feature_ids = ordered
                self.changed.emit(False)
        lst.itemChanged.connect(changed)
        lay.addWidget(lst)
        if not lst.count():
            t = QLabel("No compatible geometry yet. Add some from the Geometry menu.")
            t.setObjectName("muted")
            t.setWordWrap(True)
            lay.addWidget(t)
        shared = [fid for fid in op.feature_ids if len(ws.job.users_of(fid)) > 1]
        if op.kind == "pocket" and (len(op.feature_ids) > 1 or op.params.mode == "boss"):
            lay.addWidget(self._roles(ws, op))
        if shared:
            b = QPushButton("Make geometry independent")
            b.setToolTip("Give this toolpath its own copy of shared geometry")
            b.clicked.connect(lambda: self.request.emit("independent", op.id))
            lay.addWidget(b)
        return w

    def _roles(self, ws, op):
        """Per shape: boundary (the wall the pocket clears up to) or keep
        (an island left standing). Auto follows nesting: outermost is the
        boundary, a shape inside it is kept, one inside that is cut again."""
        from convmill.gui.pictures import ROLES, PictureChoice
        box = QWidget()
        box.setProperty("inspectKey", "roles")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 6, 0, 0)
        roles = dict(op.params.roles or {})
        for fid in op.feature_ids:
            f = ws.job.feature(fid)
            if f is None:
                continue
            v.addWidget(QLabel(f.name))
            pick = PictureChoice(ROLES, roles.get(fid, ""), scale=0.9)
            pick.setProperty("inspectKey", "role_pick")

            def chosen(val, fid=fid):
                new = dict(op.params.roles or {})
                if val:
                    new[fid] = val
                else:
                    new.pop(fid, None)
                self.changing.emit()
                op.params.roles = new
                self.changed.emit(False)
            pick.chosen.connect(chosen)
            v.addWidget(pick)
        return box

    def _tool_picker(self, ws, op):
        w = QWidget()
        lay = QFormLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        combo = QComboBox()
        combo.setProperty("inspectKey", "tool")
        combo.addItem("Not set", None)
        tools = ws.tools.tools if ws.tools else {}
        units = ws.job.display_units
        for n in sorted(tools):
            combo.addItem(_tool_label(tools[n], units), n)
        if op.tool is not None and op.tool not in tools:
            seen = op.tool_seen or {}
            d = seen.get("diameter")
            was = f", was D {fmt(d, LENGTH, units)}" if d else ""
            combo.addItem(f"T{op.tool} (not in table{was})", op.tool)
        combo.setCurrentIndex(max(combo.findData(op.tool), 0))

        def pick(_i):
            n = combo.currentData()
            if n != op.tool:
                self.changing.emit()
                op.tool = n
                ws.record_tool(op)
                self.changed.emit(True)
        combo.currentIndexChanged.connect(pick)
        lay.addRow("Tool", combo)
        rec = ws.tools.get(op.tool) if ws.tools and op.tool is not None else None
        if rec is not None:
            used = ", ".join(_field_text(k, v, units)
                             for k, v in (rec.fields.values.items() if rec.fields else []))
            state = {"explicit": "explicit fields", "untagged": "untagged (diameter only)",
                     "invalid": f"invalid tag: {rec.problem}"}[rec.status]
            info = QLabel(f"D {fmt(rec.diameter, LENGTH, ws.job.display_units)} · {state}"
                          + (f"\n{used}" if used else ""))
            info.setObjectName("muted")
            info.setWordWrap(True)
            lay.addRow("", info)
        return w

    def _effective(self, ctx, units):
        w = QWidget()
        lay = QFormLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        for label, v in (("Surface Z", ctx.surface_z), ("Bottom Z", ctx.bottom_z),
                         ("Feed start Z", ctx.feed_start_z), ("Retract Z", ctx.retract_z)):
            lay.addRow(label, QLabel(fmt(v, LENGTH, units)))
        if ctx.tool is not None:
            lay.addRow("Tool diameter", QLabel(fmt(ctx.tool.diameter, LENGTH, units)))
        for note in ctx.notes:
            n = QLabel(note)
            n.setWordWrap(True)
            n.setObjectName("muted")
            lay.addRow(n)
        return w

    def _contour_info(self, f, units):
        from convmill.geometry.features import GeometryIncomplete, shape_of
        w = QWidget()
        lay = QFormLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        segs = f.params.segments or []
        arcs = sum(1 for s in segs if s.get("t") == "A")
        lay.addRow("Segments", QLabel(f"{len(segs)} ({arcs} arcs)"))
        lay.addRow("Closed", QLabel("yes" if f.params.closed else "no (open chain)"))
        try:
            x0, y0, x1, y1 = shape_of(f).bounds()
            lay.addRow("Size", QLabel(f"{fmt(x1 - x0, LENGTH, units)} x {fmt(y1 - y0, LENGTH, units)}"))
            lay.addRow("From", QLabel(f"X {fmt(x0, LENGTH, units, False)}  Y {fmt(y0, LENGTH, units, False)}"))
        except GeometryIncomplete:
            pass
        src = f.source or {}
        if src.get("from") == "dxf":
            lay.addRow("Source", QLabel(f"DXF layer {src.get('layer', '?')}"))
        lay.addRow(self._contour_edits(f, units))
        return w

    def _contour_edits(self, f, units):
        """Drawing edits (A4): each applies at once and is one undo step."""
        from PyQt5.QtWidgets import QLineEdit, QSpinBox
        from convmill.core.units import from_display
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 4, 0, 0)

        def button(text, key, action, value=lambda: ""):
            b = QPushButton(text)
            b.setProperty("inspectKey", key)
            b.clicked.connect(lambda: self.request.emit(f"cedit:{action}:{value()}", f.id))
            return b
        row = QHBoxLayout()
        rev = button("Reverse direction", "cedit_reverse", "reverse")
        rev.setToolTip("Run the contour the other way: the green start and red end swap "
                       "and the arrow turns round. The shape stays the same; use Flip arc "
                       "or Edit segment to change an arc")
        row.addWidget(rev)
        if not f.params.closed:
            row.addWidget(button("Close with a line", "cedit_close", "close"))
        row.addStretch(1)
        v.addLayout(row)
        n = len(f.params.segments or [])
        if n:
            row = QHBoxLayout()
            seg = QSpinBox()
            seg.setProperty("inspectKey", "cedit_segment")
            seg.setRange(1, n)
            seg.setToolTip("Segments count from the green start")
            row.addWidget(QLabel("Segment"))
            row.addWidget(seg)
            row.addWidget(QLabel(f"of {n}"))
            ed = QPushButton("Edit…")
            ed.setProperty("inspectKey", "cedit_edit_segment")
            ed.setToolTip("Redraw this line or arc by its numbers (arcs by centre or radius)")
            ed.clicked.connect(lambda: self.request.emit(f"edit_segment:{seg.value() - 1}", f.id))
            row.addWidget(ed)
            flip = button("Flip arc", "cedit_flip", "flip", lambda: seg.value())
            flip.setToolTip("Mirror this arc across the line between its ends: same ends and "
                            "radius, bulging the other way")
            row.addWidget(flip)

            def arc_here(_v=None):
                d = (f.params.segments or [{}])[seg.value() - 1]
                flip.setEnabled(d.get("t") == "A")
            seg.valueChanged.connect(arc_here)
            arc_here()
            row.addStretch(1)
            v.addLayout(row)
        if n:
            row = QHBoxLayout()
            spin = QSpinBox()
            spin.setProperty("inspectKey", "cedit_vertex")
            lo = 0 if f.params.closed else 1
            spin.setRange(lo, max(lo, n - 1))
            row.addWidget(QLabel("At vertex"))
            row.addWidget(spin)
            row.addWidget(button("Open here" if f.params.closed else "Split here",
                                 "cedit_split", "split", lambda: spin.value()))
            row.addStretch(1)
            v.addLayout(row)
        if not f.params.closed:
            row = QHBoxLayout()
            dist = QLineEdit()
            dist.setProperty("inspectKey", "cedit_distance")
            dist.setPlaceholderText("± distance")
            dist.setToolTip("Positive extends the chosen end along its line or arc, "
                            "negative trims it")
            dist.setMaximumWidth(110)

            def inch():
                try:
                    return from_display(float(dist.text()), LENGTH, units)
                except ValueError:
                    return ""
            row.addWidget(dist)
            row.addWidget(QLabel("mm" if units == "mm" else "in"))
            row.addWidget(button("Start", "cedit_extend_start", "extend_start", inch))
            row.addWidget(button("End", "cedit_extend_end", "extend_end", inch))
            row.addStretch(1)
            v.addLayout(row)
            targets = [g for g in self.ws.job.features if g.id != f.id
                       and g.kind in ("rectangle", "circle", "slot", "contour")]
            if targets:
                row = QHBoxLayout()
                to = QComboBox()
                to.setProperty("inspectKey", "cedit_to_pick")
                to.setToolTip("Trim or extend the chosen end along its line or arc to where "
                              "it meets this shape (the nearest meeting point)")
                for g in targets:
                    to.addItem(g.name, g.id)
                row.addWidget(QLabel("To"))
                row.addWidget(to, 1)
                row.addWidget(button("Start", "cedit_to_start", "to_entity_start",
                                     lambda: to.currentData()))
                row.addWidget(button("End", "cedit_to_end", "to_entity_end",
                                     lambda: to.currentData()))
                v.addLayout(row)
            others = [g for g in self.ws.job.features
                      if g.kind == "contour" and g.id != f.id and not g.params.closed]
            if others:
                row = QHBoxLayout()
                pick = QComboBox()
                pick.setProperty("inspectKey", "cedit_join_pick")
                for g in others:
                    pick.addItem(g.name, g.id)
                row.addWidget(QLabel("Join with"))
                row.addWidget(pick, 1)
                row.addWidget(button("Join", "cedit_join", "join", lambda: pick.currentData()))
                v.addLayout(row)
        return box

    # -- feature ---------------------------------------------------------
    def show_feature(self, ws, f):
        self.ws, self.subject = ws, ("feature", f.id)
        units = ws.job.display_units
        lay = self._host()
        k = registry.feature_kind(f.kind)
        self._title(lay, f.name, k.label if k else f.kind)
        lay.addWidget(self._form(f, units))
        if f.kind == "contour":
            self._group(lay, "Contour", self._contour_info(f, units))
        elif f.kind == "pattern":
            self._group(lay, "Pattern", self._pattern_editor(ws, f, units), key="pattern")
        elif k is not None:
            self._group(lay, "Dimensions", self._form(f.params, units))
        repeats = [g for g in ws.job.features
                   if g.kind == "pattern" and g.params.source == f.id]
        if repeats:
            t = QLabel("Repeated by: " + ", ".join(g.name for g in repeats)
                       + "\nEditing this geometry moves every instance.")
            t.setWordWrap(True)
            t.setObjectName("muted")
            lay.addWidget(t)
        if f.kind == "text" and f.params.serial.enabled:
            from convmill.app.edits import next_serial_start
            used = (ws.job.generated or {}).get("serials", {}).get(f.id)
            nxt = next_serial_start(ws.job, f.id)
            if used:
                t = QLabel(f"Last program engraved {used['first']} to {used['last']}.")
                t.setObjectName("muted")
                lay.addWidget(t)
            if nxt is not None:
                b = QPushButton(f"Continue numbering (next run starts at {nxt})")
                b.setProperty("inspectKey", "serial_continue")
                b.clicked.connect(lambda: self.request.emit("serial_continue", f.id))
                lay.addWidget(b)
        users = ws.job.users_of(f.id)
        text = ("Used by: " + ", ".join(o.name for o in users)) if users else \
            "Not used by any toolpath yet."
        if len(users) > 1:
            text += "\nEditing this geometry updates every toolpath listed."
        t = QLabel(text)
        t.setWordWrap(True)
        t.setObjectName("muted")
        lay.addWidget(t)
        acts = (("Duplicate…", "duplicate_feature"), ("Delete", "delete_feature"))
        if f.kind in ("rectangle", "circle", "slot", "contour"):
            acts += (("Use as stock outline", "stock_outline"),)
        if f.kind in ("rectangle", "circle", "slot"):
            acts += (("Convert to contour", "to_contour"),)
        if f.kind == "circle":
            acts += (("Select same diameter", "select_same_diameter"),)
        if f.kind == "text":
            acts += (("Convert to contours", "text_to_contours"),)
            if f.params.font == "outline":
                acts += (("Font file…", "pick_font_file"),)
        if f.kind == "contour":
            acts += (("Select connected chain", "select_chain"),
                     ("Select tangent chain", "select_tangent_chain"))
        grid = QGridLayout()                      # two a row: never wider than the panel
        for i, (label, act) in enumerate(acts):
            b = QPushButton(label)
            b.setProperty("inspectKey", act)
            b.clicked.connect(lambda _=False, a=act: self.request.emit(a, f.id))
            grid.addWidget(b, i // 2, i % 2)
        grid.setColumnStretch(2, 1)
        lay.addLayout(grid)
        lay.addStretch(1)


_NOT_LENGTH = {"A", "N", "ROWS", "V"}     # tool tag keys that are angles or counts


def _field_text(key, value, units) -> str:
    """One tool tag field for the panel, lengths in the display units
    (the tag itself keeps inches)."""
    if key in _NOT_LENGTH:
        return f"{key}={value:g}" + ("°" if key == "A" else "")
    return f"{key}={fmt(value, LENGTH, units)}"


def _tool_label(rec, units) -> str:
    """'T1 Flat end mill D 6.350 mm': the table's tool with its diameter in
    the job's display units."""
    from convmill.tools.contract import LABELS, UNTAGGED
    what = LABELS.get(rec.kind, "") if rec.kind else (
        f"{LABELS.get(rec.guess, 'tool')}? (untagged)" if rec.status == UNTAGGED
        else "invalid tag")
    d = f"D {fmt(rec.diameter, LENGTH, units)}" if rec.diameter else "D?"
    return f"T{rec.number} {what} {d}".replace("  ", " ")
