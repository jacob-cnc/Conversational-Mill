"""Job edits shared by GUI and CLI-side tools. Callers checkpoint for undo.

Operation memory (A5): a new operation copies the tool, cutting values,
overrides, stepover, depth of cut, entry and allowances from the last
operation of the same type in this job. Dimensions, geometry, XY start and
Surface/Bottom Z are never inherited.
"""

from __future__ import annotations

from typing import Optional

from convmill.core import registry
from convmill.core.ids import new_id
from convmill.core.model import Feature, Heights, Job, Operation, Placement, WORK_OFFSETS

NOT_INHERITED = {
    "thread_mill": {"major_diameter", "pitch", "cut_diameter", "internal", "hand"},
    "chamfer": {"width"},
    "pocket": {"roles"},              # per feature: never carried to other geometry
}


def add_feature(job: Job, kind: str, **values) -> Feature:
    k = registry.feature_kind(kind)
    existing = {f.name for f in job.features}
    n = 1
    while f"{k.label} {n}" in existing:
        n += 1
    f = Feature.new(kind, f"{k.label} {n}", **values)
    job.features.append(f)
    return f


def _profile_side_for(job: Job, op: Operation) -> None:
    """Open lines and arcs can't be cut outside/inside, and closed shapes
    have no left/right: pick the nearest side that fits the geometry."""
    feats = [job.feature(fid) for fid in op.feature_ids]
    feats = [f for f in feats if f is not None]
    if not feats:
        return
    open_ = [f.kind == "contour" and not f.params.closed for f in feats]
    side = op.params.side
    if all(open_) and side in ("outside", "inside"):
        op.params.side = "left"
    elif not any(open_) and side in ("left", "right"):
        op.params.side = "outside"


def add_segment(job: Job, seg, chain_to: Optional[str] = None, name: str = "",
                tol: float = 0.0005) -> Feature:
    """Add a drawn line or arc (geometry/sketch.py). With ``chain_to`` (an
    open contour whose end is the segment's start) it is appended to that
    contour, which closes when the chain gets back to its start; otherwise
    it becomes a new open contour named Line n / Arc n."""
    import math
    from convmill.geometry.contour import segment_to_dict
    from convmill.geometry.path import Line
    if chain_to is not None:
        f = job.feature(chain_to)
        if f is None or f.kind != "contour" or f.params.closed or not f.params.segments:
            raise ValueError("Can only continue an open contour")
        segs = list(_segments(f))
        if math.dist(segs[-1].end, seg.start) > tol:
            raise ValueError(f"{f.name} ends at ({segs[-1].end[0]:.4f}, {segs[-1].end[1]:.4f}), "
                             "not at this start point")
        segs.append(seg)
        closed = math.dist(seg.end, segs[0].start) <= tol
        f.params.segments = [segment_to_dict(x) for x in segs]
        f.params.closed = closed
        return f
    label = "Line" if isinstance(seg, Line) else "Arc"
    existing = {f.name for f in job.features}
    n = 1
    while f"{label} {n}" in existing:
        n += 1
    f = Feature.new("contour", name or f"{label} {n}", closed=False,
                    segments=[segment_to_dict(seg)])
    f.source = {"from": "sketch"}
    job.features.append(f)
    return f


def add_operation(job: Job, kind: str, feature_ids=(), after: Optional[str] = None) -> Operation:
    spec = registry.operation_kind(kind)
    compatible = [fid for fid in feature_ids
                  if (f := job.feature(fid)) is not None
                  and (not spec.feature_kinds or f.kind in spec.feature_kinds)]
    op = Operation.new(kind, feature_ids=compatible)
    source = next((o for o in reversed(job.operations) if o.kind == kind), None)
    if source is not None and spec.category == "machining":
        op.tool = source.tool
        op.tool_seen = dict(source.tool_seen) if source.tool_seen else None
        op.cutting = type(source.cutting).from_dict(source.cutting.to_dict())
        h = source.heights
        op.heights = Heights(feed_start=h.feed_start.clone(), retract=h.retract.clone())
        skip = NOT_INHERITED.get(kind, set())
        data = source.params.to_dict()
        fresh = op.params.to_dict()
        for key in skip:
            data[key] = fresh.get(key)
        op.params = type(op.params).from_dict(data)
    if kind == "profile":
        _profile_side_for(job, op)
    names = {o.name for o in job.operations}
    base = op.name
    n = 2
    while op.name in names:
        op.name = f"{base} {n}"
        n += 1
    index = len(job.operations)
    if after is not None:
        index = next((i + 1 for i, o in enumerate(job.operations) if o.id == after), index)
    job.operations.insert(index, op)
    return op


def duplicate_operation(job: Job, oid: str) -> Operation:
    """Duplicate Operation reuses geometry (A4)."""
    src = job.operation(oid)
    copy = Operation.from_dict(src.to_dict())
    copy.id = new_id("op")
    copy.name = f"{src.name} copy"
    job.operations.insert(job.operations.index(src) + 1, copy)
    return copy


def _segments(f):
    from convmill.geometry.contour import segment_from_dict
    return tuple(segment_from_dict(d) for d in f.params.segments or [])


def _set_segments(f, segs, closed: bool) -> None:
    from convmill.geometry.contour import segment_to_dict
    f.params.segments = [segment_to_dict(s) for s in segs]
    f.params.closed = closed


def replace_segment(job: Job, fid: str, index: int, seg, tol: float = 0.0005) -> Feature:
    """Swap one line or arc of a contour for a redrawn one (Edit segment).
    Where an end moved, a neighbouring line follows it; a neighbouring arc
    can't stretch, so that end must stay put. A one-segment contour whose
    ends meet becomes closed, as when it was drawn."""
    import math
    from convmill.geometry.path import Line
    f = job.feature(fid)
    if f is None or f.kind != "contour":
        raise ValueError("pick a contour")
    segs, closed = list(_segments(f)), bool(f.params.closed)
    n = len(segs)
    if not 0 <= index < n:
        raise ValueError(f"{f.name} has no segment {index + 1}")
    old = segs[index]
    segs[index] = seg
    for at, nb in (("start", index - 1), ("end", index + 1)):
        if n == 1 or (not closed and not 0 <= nb < n):
            continue                               # a free end
        nb %= n
        was, now = (old.start, seg.start) if at == "start" else (old.end, seg.end)
        if math.dist(was, now) <= tol:
            continue
        other = segs[nb]
        if not isinstance(other, Line):
            raise ValueError(f"segment {nb + 1} is an arc, so the {at} of segment "
                             f"{index + 1} has to stay where it was")
        segs[nb] = (Line(other.x0, other.y0, *now) if at == "start"
                    else Line(*now, other.x1, other.y1))
        if segs[nb].length <= tol:
            raise ValueError(f"segment {nb + 1} would shrink to nothing")
    if n == 1 and not closed and math.dist(seg.start, seg.end) <= tol:
        closed = True
    _set_segments(f, segs, closed)
    return f


def to_contour(job: Job, fid: str) -> Feature:
    """Turn a rectangle, circle or slot into an editable contour in place
    (same id, so operations keep it); the shape is unchanged."""
    from convmill.geometry.features import shape_of
    f = job.feature(fid)
    if f.kind not in ("rectangle", "circle", "slot"):
        raise ValueError(f"{f.name} is not a rectangle, circle or slot")
    path = shape_of(f).path()
    cls = registry.feature_kind("contour").params
    f.kind, f.params = "contour", cls()
    _set_segments(f, path.segments, True)
    return f


def contour_edit(job: Job, fid: str, action: str, value=None) -> list:
    """Apply a drawing edit to a contour feature (A4). Returns the features
    created or changed. ``action``: reverse, flip (value = arc number from
    1: mirror it across its chord), close, split (value = vertex),
    extend_start / extend_end (value = inch, negative trims), join (value =
    the other contour's id; it is merged in and removed, its operations
    moved to the result)."""
    from convmill.geometry import edit as E
    f = job.feature(fid)
    if f is None or f.kind != "contour":
        raise ValueError("pick a contour")
    segs, closed = _segments(f), bool(f.params.closed)
    if not segs:
        raise ValueError(f"{f.name} has no segments")
    if action == "reverse":
        _set_segments(f, E.reverse(segs), closed)
        return [f]
    if action == "flip":
        from convmill.geometry.path import Arc
        from convmill.geometry.sketch import SketchError, flip_arc
        i = int(value) - 1
        if not 0 <= i < len(segs) or not isinstance(segs[i], Arc):
            raise ValueError(f"segment {int(value)} is not an arc")
        try:
            new = list(segs)
            new[i] = flip_arc(segs[i])
        except SketchError as e:
            raise ValueError(str(e)) from None
        _set_segments(f, new, closed)
        return [f]
    if action == "close":
        _set_segments(f, E.close(segs), True)
        return [f]
    if action in ("extend_start", "extend_end"):
        if closed:
            raise ValueError("open the contour first (split it at a vertex)")
        _set_segments(f, E.extend(segs, action.split("_")[1], float(value)), False)
        return [f]
    if action in ("to_entity_start", "to_entity_end"):
        if closed:
            raise ValueError("open the contour first (split it at a vertex)")
        other = job.feature(value)
        if other is None or other.id == f.id:
            raise ValueError("pick the entity to trim or extend to")
        from convmill.geometry.features import GeometryIncomplete, shape_of
        try:
            shp = shape_of(other)
        except GeometryIncomplete:
            raise ValueError(f"{other.name} has no lines or arcs to meet") from None
        bsegs = shp.segments if other.kind == "contour" else shp.path().segments
        new, _ = E.to_entity(segs, action.rsplit("_", 1)[1], bsegs)
        _set_segments(f, new, False)
        return [f]
    if action == "split":
        parts = E.split(segs, closed, int(value))
        _set_segments(f, parts[0], False)
        out = [f]
        if len(parts) > 1:
            g = Feature.from_dict(f.to_dict())
            g.id, g.name = new_id("f"), f"{f.name} (split)"
            _set_segments(g, parts[1], False)
            job.features.insert(job.features.index(f) + 1, g)
            out.append(g)
        return out
    if action == "join":
        other = job.feature(value)
        if other is None or other.kind != "contour" or other.id == f.id:
            raise ValueError("pick another contour to join")
        if closed or other.params.closed:
            raise ValueError("only open chains can be joined")
        if any(g.kind == "pattern" and g.params.source == other.id for g in job.features):
            raise ValueError(f"{other.name} is repeated by a pattern; join it the other way round")
        joined, now_closed = E.join(segs, _segments(other))
        _set_segments(f, joined, now_closed)
        for o in job.operations:
            if other.id in o.feature_ids:
                o.feature_ids = [f.id if i == other.id else i for i in o.feature_ids]
                o.feature_ids = list(dict.fromkeys(o.feature_ids))
        job.features.remove(other)
        return [f]
    raise ValueError(f"unknown edit {action}")


def text_to_contours(job: Job, fid: str) -> list:
    """Lay a text out and add each letter loop (outline fonts) or stroke
    (single-stroke fonts) as a contour feature, so pockets and profiles can
    cut it and the job no longer needs the font file. The text stays."""
    import math
    from convmill.geometry.text import strokes_of
    f = job.feature(fid)
    if f is None or f.kind != "text":
        raise ValueError("pick a text")
    if f.params.serial.enabled:
        raise ValueError("a serial-numbered text differs per blank; turn the serial "
                         "number off to convert it")
    out = []
    for n, pts in enumerate(strokes_of(f.params), 1):
        pts = [q for i, q in enumerate(pts) if i == 0 or math.dist(q, pts[i - 1]) > 1e-9]
        closed = len(pts) > 3 and math.dist(pts[0], pts[-1]) <= 1e-9
        segs = [{"t": "L", "x0": a[0], "y0": a[1], "x1": b[0], "y1": b[1]}
                for a, b in zip(pts, pts[1:])]
        if not segs:
            continue
        g = Feature.new("contour", f"{f.name} loop {n}" if closed else f"{f.name} stroke {n}",
                        closed=closed, segments=segs)
        g.source = {"from": "text", "text": f.id}
        out.append(g)
    if not out:
        raise ValueError(f"{f.name} has nothing to convert")
    i = job.features.index(f) + 1
    job.features[i:i] = out
    return out


def use_as_stock_outline(job: Job, fid: str) -> None:
    """Make a closed geometry feature the stock outline (A7) and fit the
    stock X/Y box around it; Z top and bottom are kept."""
    from convmill.simulation.material import outline_box
    st = job.stock
    old = (st.shape, st.outline, st.enabled)
    st.shape, st.outline, st.enabled = "outline", fid, True
    try:
        st.x_min, st.y_min, st.x_max, st.y_max = outline_box(st, job)
    except ValueError:
        st.shape, st.outline, st.enabled = old
        raise


def next_serial_start(job: Job, fid: str):
    """The First number that continues after the last generated program, or
    None when this text's serials were not in it (or have changed since)."""
    used = (job.generated or {}).get("serials", {}).get(fid)
    f = job.feature(fid)
    if not used or f is None or f.kind != "text" or not f.params.serial.enabled:
        return None
    s = f.params.serial
    if used.get("start") != s.start:
        return None                      # already moved on, or edited by hand
    return (s.start or 0) + (s.increment or 1) * int(used["blanks"])


def continue_serials(job: Job, fid: str) -> int:
    """Set the text's First number so the next run carries on (explicit,
    never automatic: the operator decides when a run is done)."""
    nxt = next_serial_start(job, fid)
    if nxt is None:
        raise ValueError("No generated program used these serial numbers yet")
    job.feature(fid).params.serial.start = nxt
    return nxt


def same_diameter(job: Job, fid: str, tol: float = 1e-6) -> list:
    """Circle features with this circle's diameter (A4 selection)."""
    f = job.feature(fid)
    d = getattr(f.params, "diameter", None) if f is not None and f.kind == "circle" else None
    if d is None:
        return [fid]
    return [g.id for g in job.features if g.kind == "circle"
            and g.params.diameter is not None and abs(g.params.diameter - d) <= tol]


def connected_chain(job: Job, fid: str, tol: float = 1e-6, tangent: bool = False) -> list:
    """Contours linked end to end with this one (A4 chain selection), so a
    drawing split into pieces can be picked, joined or machined together.
    With ``tangent`` only smooth joins (no corner, within 1 degree) count."""
    import math
    from convmill.geometry.edit import tangent_at_join
    ends = {}
    for g in job.features:
        if g.kind == "contour" and g.params.segments:
            segs = _segments(g)
            ends[g.id] = segs

    def links(a, b):
        for sa in (a[0].reversed(), a[-1]):          # each end, travelling outwards
            for sb in (b[0], b[-1].reversed()):      # each end of b, travelling inwards
                if math.dist(sa.end, sb.start) <= tol and \
                        (not tangent or tangent_at_join(sa, sb)):
                    return True
        return False

    if fid not in ends:
        return [fid]
    out, todo = [fid], [fid]
    while todo:
        cur = todo.pop()
        for gid, segs in ends.items():
            if gid not in out and links(ends[cur], segs):
                out.append(gid)
                todo.append(gid)
    return out


def like_operations(job: Job, oid: str, by: str) -> list:
    """Change All scope (A5): ids of the machining operations sharing this
    one's tool (``by="tool"``) or kind (``by="kind"``), in program order."""
    src = job.operation(oid)
    if src is None or src.is_event:
        return []
    key = (lambda o: o.tool) if by == "tool" else (lambda o: o.kind)
    if key(src) is None:
        return [oid]
    return [o.id for o in job.operations if not o.is_event and key(o) == key(src)]


def finishes_of(op) -> list:
    """Finish passes an operation can hand to a separate operation (A5):
    "wall" and/or "floor" that are ticked and not already extracted."""
    p = op.params
    if getattr(p, "passes", None) != "all":
        return []
    if op.kind == "pocket":
        out = ["wall"] if p.wall_finish else []
        if p.floor_finish and (p.floor_allowance or 0) > 0:
            out.append("floor")
        return out
    if op.kind == "profile" and p.finish_pass and p.side != "on":
        return ["wall"]
    return []


def extract_finish(job: Job, oid: str, which: str) -> Operation:
    """Move one finish pass into a new operation right after the roughing
    one (A5). Both share the geometry and keep their allowances; the new
    operation cuts only that finish (passes = finish_only), with the
    finish's own feed and RPM as its base values, so either can be edited
    without touching the other."""
    src = job.operation(oid)
    if which not in finishes_of(src):
        raise ValueError(f"{src.name} has no {which} finish to extract")
    from convmill.operations.machining import Override
    new = Operation.from_dict(src.to_dict())
    new.id = new_id("op")
    new.name = f"{src.name} {which} finish"
    p, q = src.params, new.params
    q.passes = "finish_only"
    if src.kind == "pocket":
        q.wall_finish, q.floor_finish = which == "wall", which == "floor"
        if which == "wall":
            p.wall_finish = False
        else:
            p.floor_finish = False
        ov_name = "wall_override" if which == "wall" else "floor_override"
    else:
        p.finish_pass = False
        ov_name = "wall_override"
    ov = getattr(q, ov_name)
    new.cutting.feed_xy = ov.resolve_feed(src.cutting.feed_xy)
    new.cutting.rpm = ov.resolve_rpm(src.cutting.rpm)
    setattr(q, ov_name, Override())
    job.operations.insert(job.operations.index(src) + 1, new)
    for g in job.groups:
        if oid in g.members:
            g.members.insert(g.members.index(oid) + 1, new.id)
    return new


def duplicate_feature(job: Job, fid: str) -> Feature:
    src = job.feature(fid)
    copy = Feature.from_dict(src.to_dict())
    copy.id = new_id("f")
    copy.name = f"{src.name} copy"
    copy.source = {"from": "copy", "of": src.id}
    job.features.insert(job.features.index(src) + 1, copy)
    return copy


def pattern_feature(job: Job, fid: str, xforms, label: str, add_to_ops: bool = True,
                    move_source=None) -> list:
    """Copies of a feature, one per transform (geometry/transform.py).

    ``move_source`` (a transform) then moves the original itself, e.g. onto
    the circle of a circular pattern; the copies' transforms are relative to
    where the original was.

    Copies go right after the original, named "<name> (2)", "(3)"...; with
    ``add_to_ops`` every operation that used the original also gets them,
    so an array is machined without re-picking geometry.
    """
    from convmill.geometry.transform import transform_feature
    src = job.feature(fid)
    copies = []
    for i, t in enumerate(xforms, start=2):
        c = transform_feature(src, t)
        c.name = f"{src.name} ({i})"
        c.source = {"from": label, "of": src.id, "transform": t.to_dict()}
        copies.append(c)
    if move_source is not None:
        move_feature(job, fid, move_source)
    at = job.features.index(src) + 1
    job.features[at:at] = copies
    if add_to_ops:
        for op in job.users_of(fid):
            k = op.feature_ids.index(fid) + 1
            op.feature_ids[k:k] = [c.id for c in copies]
    return copies


def move_feature(job: Job, fid: str, xform) -> Feature:
    """Moves a feature in place (same id, so operations keep it)."""
    from convmill.geometry.transform import transform_feature
    f = job.feature(fid)
    moved = transform_feature(f, xform)
    f.kind, f.params = moved.kind, moved.params        # a turned grid becomes points
    return f


def make_pattern(job: Job, fid: str, use_in_ops: bool = True, **values) -> Feature:
    """A linked pattern of a feature, edited as one unit. With ``use_in_ops``
    the operations that machined the source machine the pattern instead
    (its first instance is the source, so nothing is cut twice)."""
    src = job.feature(fid)
    existing = {f.name for f in job.features}
    n = 1
    while f"{src.name} pattern{'' if n == 1 else f' {n}'}" in existing:
        n += 1
    pat = Feature.new("pattern", f"{src.name} pattern{'' if n == 1 else f' {n}'}",
                      source=src.id, **values)
    job.features.insert(job.features.index(src) + 1, pat)
    if use_in_ops:
        for op in job.users_of(fid):
            op.feature_ids = [pat.id if x == fid else x for x in op.feature_ids]
    return pat


def make_independent(job: Job, oid: str, fid: str) -> Feature:
    """Give one operation its own copy of a shared feature."""
    copy = duplicate_feature(job, fid)
    op = job.operation(oid)
    op.feature_ids = [copy.id if x == fid else x for x in op.feature_ids]
    return copy


def delete_operation(job: Job, oid: str) -> None:
    """Deleting an operation keeps its geometry (A4)."""
    job.operations = [o for o in job.operations if o.id != oid]
    job.approvals = [a for a in job.approvals if a.subject != oid]
    for g in job.groups:
        if oid in g.members:
            g.members.remove(oid)
    job.groups = [g for g in job.groups if g.members]


def delete_feature(job: Job, fid: str) -> list:
    """Remove a feature and its references. Returns the affected operations
    (callers show them first and checkpoint before calling)."""
    affected = job.users_of(fid)
    for op in affected:
        op.feature_ids = [x for x in op.feature_ids if x != fid]
    job.features = [f for f in job.features if f.id != fid]
    return affected


def move_operation(job: Job, oid: str, new_index: int) -> None:
    op = job.operation(oid)
    job.operations.remove(op)
    job.operations.insert(max(0, min(new_index, len(job.operations))), op)


def add_placement(job: Job) -> Placement:
    used = {p.work_offset for p in job.placements}
    code = next((c for c in WORK_OFFSETS if c not in used), "G54")
    p = Placement(id=new_id("pl"), work_offset=code, label=f"Blank {len(job.placements) + 1}")
    job.placements.append(p)
    return p


# -- bulk edit (P3: "change feeds in bulk, absolute and percentage, undo once") --
BULK_FIELDS = {                     # field -> (record, unit kind, modes)
    "feed_xy": ("cutting", "feed", ("set", "percent")),
    "feed_plunge": ("cutting", "feed", ("set", "percent")),
    "rpm": ("cutting", "rpm", ("set", "percent")),
    "surface_z": ("heights", "length", ("set", "shift")),
    "bottom_z": ("heights", "length", ("set", "shift")),
}


def bulk_edit(job: Job, op_ids, changes) -> tuple:
    """Apply ``changes`` [(field, mode, value)] to the machining operations
    in ``op_ids``. Modes: set (absolute), percent (of the current value),
    shift (add, for Z). Values are inches / per minute / rpm. Returns
    (changed op ids, [(op name, why skipped)]); an operation whose current
    value is blank is skipped for percent and shift, never guessed."""
    changed, skipped = [], []
    for oid in op_ids:
        op = job.operation(oid)
        if op is None or op.is_event:
            continue
        touched = False
        for name, mode, value in changes:
            rec_name, _kind, modes = BULK_FIELDS[name]
            if mode not in modes:
                raise ValueError(f"{name} cannot be changed by {mode}")
            rec = getattr(op, rec_name)
            cur = getattr(rec, name)
            if mode == "set":
                new = value
            elif cur is None:
                skipped.append((op.name, f"{name.replace('_', ' ')} is blank"))
                continue
            elif mode == "percent":
                new = cur * value / 100.0
            else:
                new = cur + value
            if new is not None and rec_name == "cutting" and new < 0:
                skipped.append((op.name, f"{name.replace('_', ' ')} would be negative"))
                continue
            if new != cur:
                setattr(rec, name, new)
                touched = True
        if touched:
            changed.append(oid)
    return changed, skipped


# -- groups (A6) ----------------------------------------------------------
def make_group(job: Job, op_ids, name: str = "", lock: bool = False):
    """Group operations (taken out of any other group). Members keep the
    job's order. Returns the group."""
    from convmill.core.model import Group
    ids = [o.id for o in job.operations if o.id in set(op_ids)]
    if not ids:
        raise ValueError("no toolpaths to group")
    for g in job.groups:
        g.members = [m for m in g.members if m not in ids]
    job.groups = [g for g in job.groups if g.members]
    taken = {g.name for g in job.groups}
    n = 1
    while not name and f"Group {n}" in taken:
        n += 1
    g = Group(id=new_id("grp"), name=name or f"Group {n}", members=ids, lock=lock)
    job.groups.append(g)
    return g


def ungroup(job: Job, gid: str) -> None:
    job.groups = [g for g in job.groups if g.id != gid]


CUT_DATA_FIELDS = ("rpm", "feed_xy", "feed_plunge", "stepdown")


def cut_data_for(job: Job, op: Operation, tools, profile):
    """The cutting data suggestion for ``op`` with its current tool, or None
    (no material, no tool, or the tool diameter is unknown)."""
    from convmill.planning import cutdata
    from convmill.tools.contract import make_record
    if op.is_event or op.tool is None:
        return None
    rec = tools.get(op.tool) if tools else None
    if rec is None and op.tool_seen and op.tool_seen.get("diameter"):
        rec = make_record(op.tool, op.tool_seen["diameter"], None, "")
    return cutdata.suggest(job.material, rec, op.kind, op.params, profile)


def apply_cut_data(job: Job, oid: str, tools, profile, fields=CUT_DATA_FIELDS):
    """Write the suggested values into an operation (one undo step: the caller
    checkpoints first). Only the named fields change. Returns the suggestion
    applied, or None when there is none."""
    op = job.operation(oid)
    s = cut_data_for(job, op, tools, profile) if op is not None else None
    if s is None:
        return None
    c = op.cutting
    if "rpm" in fields:
        c.rpm = s.rpm
    if "feed_xy" in fields and s.feed_xy is not None:
        c.feed_xy = s.feed_xy
    if "feed_plunge" in fields:
        c.feed_plunge = s.feed_plunge
    if "stepdown" in fields and s.stepdown is not None and hasattr(op.params, "stepdown"):
        op.params.stepdown = s.stepdown
    return s


STOCK_MARGIN = 0.1          # inch each side when the stock is fitted to the geometry


def fit_stock(job, margin: float = STOCK_MARGIN) -> bool:
    """Turn the material simulation on with a block around everything drawn
    (the geometry, expanded patterns included) plus ``margin``. Top Z
    becomes the highest Surface Z of the toolpaths, when any is set; Bottom
    Z keeps its value unless it would not be below the top. False when
    there is no geometry with values yet."""
    from convmill.geometry import pattern
    from convmill.geometry.features import GeometryIncomplete, outline_of, points_of
    xs, ys = [], []
    for f in pattern.expand(job, job.features):
        try:
            lines = outline_of(f, 0.002)
            pts = [q for line in lines for q in line] if lines is not None else points_of(f)
        except (GeometryIncomplete, ArithmeticError, TypeError, ValueError):
            continue
        xs += [p[0] for p in pts]
        ys += [p[1] for p in pts]
    if not xs:
        return False
    st = job.stock
    st.enabled = True
    if st.shape == "outline":
        st.shape = "block"
    st.x_min, st.x_max = min(xs) - margin, max(xs) + margin
    st.y_min, st.y_max = min(ys) - margin, max(ys) + margin
    tops = [o.heights.surface_z for o in job.operations
            if o.heights is not None and o.heights.surface_z is not None]
    if tops:
        st.top_z = max(tops)
    if st.top_z is None:
        st.top_z = 0.0
    if st.bottom_z is None or st.bottom_z >= st.top_z:
        st.bottom_z = st.top_z - 0.5
    return True
