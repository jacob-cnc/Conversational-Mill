"""Material simulation on a height map (P5 first slice; A7).

Optional and illustrative: a top-down grid of remaining stock heights per
blank, cut by the planned path with the tool's shape from the explicit tool
fields. It shows what the program removes and flags rapids that pass through
material. It cannot establish clearance or justify skipping a cut (A7: "a
coarse height map or illustrative cutter cannot establish clearance"): every
result carries its cell size, and operations without usable tool data are
listed as not simulated rather than guessed.

numpy is required here only (the rest of the core is standard library);
``available()`` says whether this build has it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

try:
    import numpy as np
except ImportError:                      # pragma: no cover - optional dependency
    np = None

from convmill.simulation.toolpath import strokes as to_strokes
from convmill.tools import contract as C

MAX_CELLS = 1_000_000
MIN_CELL = 0.002                         # inch
EPS = 1e-4                               # material thinner than this is ignored


def available() -> bool:
    return np is not None


@dataclass
class Cutter:
    radius: float
    kind: str                            # contract kind, or "flat (assumed)"
    exact: bool                          # shape from explicit fields

    def lift(self, d):
        """Height of the cutter surface above its tip at radial distance d."""
        r, k, f = self.radius, self.kind, self._fields
        if k == C.BALL:
            return r - np.sqrt(np.maximum(r * r - d * d, 0.0))
        if k == C.BULL:
            cr = min(f.get("CR", 0.0), r)
            flat = r - cr
            e = np.maximum(d - flat, 0.0)
            return cr - np.sqrt(np.maximum(cr * cr - e * e, 0.0))
        if k in (C.VBIT, C.SPOT, C.DRILL, C.CHAMFER):
            half = math.radians(f.get("A", 118.0 if k == C.DRILL else 90.0)) / 2
            tip = f.get("TD", 0.0) / 2 if k == C.CHAMFER else 0.0
            return np.maximum(d - tip, 0.0) / math.tan(half)
        return np.zeros_like(d)

    _fields: dict = field(default_factory=dict, repr=False)


def cutter_for(tool) -> Optional[Cutter]:
    if tool is None or not tool.diameter:
        return None
    if tool.status == C.EXPLICIT and tool.fields is not None:
        c = Cutter(tool.diameter / 2, tool.fields.kind, True)
        c._fields = dict(tool.fields.values)
        return c
    return Cutter(tool.diameter / 2, "flat (assumed)", False)


@dataclass
class Grid:
    x0: float
    y0: float
    cell: float
    nx: int
    ny: int
    top: float
    bottom: float

    def index(self, x: float, y: float):
        i, j = int((x - self.x0) / self.cell), int((y - self.y0) / self.cell)
        return (i, j) if 0 <= i < self.nx and 0 <= j < self.ny else None


@dataclass
class Snapshot:
    op_id: str
    label: str
    z: object                            # float32 array [ny, nx]


@dataclass
class BlankSim:
    work_offset: str
    present: object                      # bool array [ny, nx]: stock exists there
    snapshots: list = field(default_factory=list)   # after each operation
    rapids_in_material: list = field(default_factory=list)   # (op id, x, y, z)
    fixture_hits: list = field(default_factory=list)   # (op id, fixture name, x, y, z, rapid)


@dataclass
class MaterialResult:
    grid: Optional[Grid] = None
    blanks: list = field(default_factory=list)
    not_simulated: dict = field(default_factory=dict)        # op id -> reason
    assumed_shape: list = field(default_factory=list)        # op ids with a guessed cutter
    notes: list = field(default_factory=list)
    cutters: dict = field(default_factory=dict)              # op id -> Cutter or None
    occ_snap: dict = field(default_factory=dict)             # occurrence index -> (blank, snapshot)

    def during(self, occ: int, steps, upto: int, frac: float = 1.0, cache=None):
        """Height map part way through occurrence ``occ`` (an index into
        plan.occurrences): the stock after the earlier toolpaths on that
        blank, cut by ``steps[:upto]`` plus ``frac`` of ``steps[upto]``
        (playback steps, simulation/playback.py). ``cache`` is a dict this
        call keeps so moving forward continues from the last answer.
        Returns (blank index, height map) or None."""
        if occ not in self.occ_snap or self.grid is None:
            return None
        bi, si = self.occ_snap[occ]
        b, g = self.blanks[bi], self.grid
        op_id = b.snapshots[si].op_id
        cut = self.cutters.get(op_id)
        before = b.snapshots[si - 1].z if si > 0 else None
        if cut is None:
            return bi, b.snapshots[si].z
        c = cache if cache is not None else {}
        if c.get("occ") == occ and c.get("upto", 1 << 60) <= upto:
            z, done = c["z"], c["upto"]
        else:
            z = (before.copy() if before is not None
                 else np.full((g.ny, g.nx), g.top, dtype=np.float32))
            done = 0
        xs = g.x0 + (np.arange(g.nx) + 0.5) * g.cell
        ys = g.y0 + (np.arange(g.ny) + 0.5) * g.cell
        scratch = BlankSim(b.work_offset, b.present)
        from convmill.simulation.toolpath import Stroke
        run = [Stroke(s.kind if s.kind != "tool_change" else "rapid", [s.p0, s.p1])
               for s in steps[done:upto]]
        if run:
            _run(z, b.present, g, xs, ys, run, cut, op_id, scratch)
        c.update(occ=occ, upto=upto, z=z)
        if 0 <= upto < len(steps) and frac > 0:
            s = steps[upto]
            mid = tuple(a + (bb - a) * frac for a, bb in zip(s.p0, s.p1))
            zz = z.copy()
            _run(zz, b.present, g, xs, ys, [Stroke(s.kind, [s.p0, mid])], cut, op_id, scratch)
            return bi, zz
        return bi, z.copy()             # the cache keeps cutting its own array

    def remaining(self, blank: int, step: int, x: float, y: float,
                  z_now=None) -> Optional[float]:
        """Stock top at (x, y) after ``step`` operations (0 = raw stock);
        None outside the stock."""
        b = self.blanks[blank]
        ij = self.grid.index(x, y)
        if ij is None or not b.present[ij[1], ij[0]]:
            return None
        z = z_now if z_now is not None else (b.snapshots[step - 1].z if step > 0 else None)
        return float(z[ij[1], ij[0]]) if z is not None else self.grid.top

    def region(self, blank: int, step: int, x0: float, y0: float, x1: float, y1: float,
               target_z: Optional[float] = None, z_now=None) -> RegionStats:
        """Stock statistics inside the box after ``step`` operations. Only
        cells whose centre lies in the box count; the answer is as coarse
        as the grid (``cell``)."""
        import numpy as np
        g, b = self.grid, self.blanks[blank]
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        st = RegionStats((x0, y0, x1, y1), cell=g.cell)
        xs = g.x0 + (np.arange(g.nx) + 0.5) * g.cell
        ys = g.y0 + (np.arange(g.ny) + 0.5) * g.cell
        inside = (((ys >= y0) & (ys <= y1))[:, None] & ((xs >= x0) & (xs <= x1))[None, :]
                  & b.present)
        n = int(inside.sum())
        if not n:
            return st
        z = z_now if z_now is not None else (
            b.snapshots[step - 1].z if step > 0 else np.full(inside.shape, g.top))
        vals = z[inside].astype(float)
        area = g.cell * g.cell
        st.stock_area = n * area
        st.cut_area = int((vals < g.top - 1e-6).sum()) * area
        st.min_z, st.max_z = float(vals.min()), float(vals.max())
        st.removed = float((g.top - vals).sum()) * area
        if target_z is not None:
            st.below_target = float((vals <= target_z + 1e-6).sum()) / n
        upto = {s.op_id for s in b.snapshots[:step]}
        st.unknown = [oid for oid in self.not_simulated if oid in upto]
        return st


@dataclass
class RegionStats:
    """What is left inside a box after some operations (P5 region query).
    Areas in square inches, Z in inches. ``unknown`` lists operations up to
    this step that were not simulated: their cuts are not in the numbers,
    so the stock may be lower there."""
    box: tuple
    stock_area: float = 0.0
    cut_area: float = 0.0               # stock area cut below the raw top
    min_z: Optional[float] = None
    max_z: Optional[float] = None
    removed: float = 0.0                # cubic inches removed inside the box
    below_target: Optional[float] = None   # fraction of stock area at or below target Z
    unknown: list = field(default_factory=list)
    cell: float = 0.0


def make_grid(stock, smallest_radius: Optional[float] = None, box=None) -> Grid:
    """Cells over ``box`` (x0, y0, x1, y1; default the stock's X/Y box)."""
    bx0, by0, bx1, by1 = box or (stock.x_min, stock.y_min, stock.x_max, stock.y_max)
    w, h = bx1 - bx0, by1 - by0
    cell = max(math.sqrt(w * h / MAX_CELLS), MIN_CELL)
    if smallest_radius:
        cell = max(min(cell, smallest_radius / 2), math.sqrt(w * h / MAX_CELLS), MIN_CELL)
    nx, ny = max(1, math.ceil(w / cell)), max(1, math.ceil(h / cell))
    return Grid(bx0, by0, cell, nx, ny, stock.top_z, stock.bottom_z)


def stock_problem(stock, job=None) -> str:
    if stock is None or not stock.enabled:
        return "No stock defined (Setup > Simulate material): material removal is unavailable."
    if stock.shape == "outline":
        try:
            _outline(stock, job)
        except ValueError as e:
            return str(e)
    vals = (stock.x_min, stock.y_min, stock.x_max, stock.y_max, stock.top_z, stock.bottom_z)
    if any(v is None for v in vals):
        return "Stock is missing values."
    if stock.x_max <= stock.x_min or stock.y_max <= stock.y_min or stock.top_z <= stock.bottom_z:
        return "Stock max must be above min, and top above bottom."
    return ""


def _outline(stock, job) -> list:
    """The stock outline as a closed polygon (inch); ValueError says why not."""
    from convmill.geometry.features import GeometryIncomplete, shape_of
    f = job.feature(stock.outline) if job is not None and stock.outline else None
    if f is None:
        raise ValueError("Stock outline: pick a closed shape (Use as stock outline).")
    if f.kind not in ("rectangle", "circle", "slot", "contour"):
        raise ValueError(f"Stock outline: {f.name} is not a closed shape.")
    try:
        path = shape_of(f).path()
    except (GeometryIncomplete, ValueError) as e:
        raise ValueError(f"Stock outline: {f.name} is incomplete ({e}).") from e
    if not path.closed:
        raise ValueError(f"Stock outline: {f.name} is open.")
    return path.sample(0.001)


def outline_box(stock, job) -> tuple:
    pts = _outline(stock, job)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def polygon_mask(poly, xs, ys):
    """Cells whose centre is inside the polygon (even-odd, scanline)."""
    P = np.asarray(poly, dtype=float)
    x0, y0 = P[:, 0], P[:, 1]
    x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
    mask = np.zeros((len(ys), len(xs)), dtype=bool)
    for j, y in enumerate(ys):
        c = ((y0 <= y) & (y1 > y)) | ((y1 <= y) & (y0 > y))
        if not c.any():
            continue
        xc = np.sort(x0[c] + (y - y0[c]) * (x1[c] - x0[c]) / (y1[c] - y0[c]))
        for a, b in zip(xc[0::2], xc[1::2]):
            mask[j, np.searchsorted(xs, a):np.searchsorted(xs, b, side="right")] = True
    return mask


def simulate(plan, clearance: float = 0.5) -> MaterialResult:
    res = MaterialResult()
    if not available():
        res.notes.append("Material simulation needs numpy, which this build lacks.")
        return res
    stock = plan.job.stock
    problem = stock_problem(stock, plan.job)
    if problem:
        res.notes.append(problem)
        return res
    cutters = {}
    for oid, ctx in plan.contexts.items():
        cutters[oid] = cutter_for(ctx.tool)
    res.cutters = cutters
    radii = [c.radius for c in cutters.values() if c]
    box = list(outline_box(stock, plan.job) if stock.shape == "outline" else
               (stock.x_min, stock.y_min, stock.x_max, stock.y_max))
    for f in getattr(plan.job, "fixtures", []) or []:
        if None not in (f.x_min, f.y_min, f.x_max, f.y_max):
            box = [min(box[0], f.x_min), min(box[1], f.y_min),
                   max(box[2], f.x_max), max(box[3], f.y_max)]
    g = res.grid = make_grid(stock, min(radii) if radii else None, tuple(box))
    xs = g.x0 + (np.arange(g.nx) + 0.5) * g.cell
    ys = g.y0 + (np.arange(g.ny) + 0.5) * g.cell
    if stock.shape == "outline":
        present = polygon_mask(_outline(stock, plan.job), xs, ys)
    elif stock.shape == "cylinder":
        cx, cy = (stock.x_min + stock.x_max) / 2, (stock.y_min + stock.y_max) / 2
        r = min(stock.x_max - stock.x_min, stock.y_max - stock.y_min) / 2
        present = (xs[None, :] - cx) ** 2 + (ys[:, None] - cy) ** 2 <= r * r
    else:
        present = ((xs[None, :] >= stock.x_min) & (xs[None, :] <= stock.x_max)
                   & (ys[:, None] >= stock.y_min) & (ys[:, None] <= stock.y_max))
    res.notes.append(f"Height map, {g.cell:.4f} in cells ({g.nx} x {g.ny}). Illustrative: "
                     "it cannot prove clearance.")
    fixtures, skipped = _fixtures(plan.job, g, xs, ys)
    res.notes += skipped
    if any(f[0].repeat == "once" for f in fixtures) and len({oc.work_offset for oc in
                                                                 plan.occurrences}) > 1:
        res.notes.append("Fixtures set to 'once' are checked at the first work offset only.")
    drawn = {}
    by_wcs: dict = {}
    for i, oc in enumerate(plan.occurrences):
        by_wcs.setdefault(oc.work_offset, []).append(oc)
        res.occ_snap[i] = (list(by_wcs).index(oc.work_offset),
                           len(by_wcs[oc.work_offset]) - 1)
    for k, (wcs, occs) in enumerate(by_wcs.items()):
        blank = BlankSim(wcs, present)
        blank_fixtures = [f for f in fixtures if f[0].repeat == "each_blank" or k == 0]
        z = np.full((g.ny, g.nx), g.top, dtype=np.float32)
        for oc in occs:
            op = plan.job.operation(oc.op_id)
            key = (oc.op_id, oc.placement_index)
            moves = plan.variants.get(key)          # per-blank moves (serial numbers)
            if moves is None:
                key, moves = oc.op_id, plan.op_moves.get(oc.op_id)
            cut = cutters.get(oc.op_id)
            if op is not None and not op.is_event and moves:
                if cut is None:
                    res.not_simulated[oc.op_id] = "no tool diameter"
                else:
                    if not cut.exact and oc.op_id not in res.assumed_shape:
                        res.assumed_shape.append(oc.op_id)
                    if key not in drawn:
                        drawn[key] = to_strokes(moves, start=(None, None, clearance))
                    _run(z, present, g, xs, ys, drawn[key], cut, oc.op_id, blank,
                         blank_fixtures)
            blank.snapshots.append(Snapshot(oc.op_id, op.name if op else oc.op_id, z.copy()))
        res.blanks.append(blank)
    return res


def _fixtures(job, g, xs, ys):
    """[(fixture, mask over the grid)] for complete fixtures; notes for the rest.
    Fixtures outside the stock box are clipped to it (the grid covers the stock)."""
    out, notes = [], []
    for f in getattr(job, "fixtures", []) or []:
        vals = (f.x_min, f.y_min, f.x_max, f.y_max, f.top_z, f.bottom_z)
        if any(v is None for v in vals) or f.x_max <= f.x_min or f.y_max <= f.y_min \
                or f.top_z <= f.bottom_z:
            notes.append(f"Fixture {f.name} is incomplete and was not checked.")
            continue
        inx = (xs >= f.x_min) & (xs <= f.x_max)
        iny = (ys >= f.y_min) & (ys <= f.y_max)
        mask = iny[:, None] & inx[None, :]
        if f.shape == "cylinder":
            cx, cy = (f.x_min + f.x_max) / 2, (f.y_min + f.y_max) / 2
            r = min(f.x_max - f.x_min, f.y_max - f.y_min) / 2
            mask &= (xs[None, :] - cx) ** 2 + (ys[:, None] - cy) ** 2 <= r * r
        if not mask.any():
            notes.append(f"Fixture {f.name} is smaller than one cell and was not checked.")
            continue
        out.append((f, mask))
    return out, notes


def _run(z, present, g, xs, ys, strokes, cut, op_id, blank, fixtures=()) -> None:
    r = cut.radius
    fix_top = max((f.top_z for f, _ in fixtures), default=None)
    for s in strokes:
        rapid = s.kind == "rapid"
        pts = s.points
        for (x0, y0, z0), (x1, y1, z1) in zip(pts, pts[1:]):
            low = min(z0, z1)
            if low >= g.top - EPS and (fix_top is None or low >= fix_top - EPS):
                continue                         # above the stock and every fixture
            i0 = max(int((min(x0, x1) - r - g.x0) / g.cell), 0)
            i1 = min(int((max(x0, x1) + r - g.x0) / g.cell) + 1, g.nx)
            j0 = max(int((min(y0, y1) - r - g.y0) / g.cell), 0)
            j1 = min(int((max(y0, y1) + r - g.y0) / g.cell) + 1, g.ny)
            if i0 >= i1 or j0 >= j1:
                continue
            X, Y = xs[None, i0:i1], ys[j0:j1, None]
            dx, dy = x1 - x0, y1 - y0
            L2 = dx * dx + dy * dy
            if L2 > 1e-18:
                t = np.clip(((X - x0) * dx + (Y - y0) * dy) / L2, 0.0, 1.0)
            else:                                # vertical: the lowest point counts
                t = np.full(np.broadcast_shapes(X.shape, Y.shape), 0.0 if z0 <= z1 else 1.0)
            d = np.hypot(X - (x0 + t * dx), Y - (y0 + t * dy))
            reach = d <= r
            tool = (z0 + t * (z1 - z0)) + cut.lift(np.minimum(d, r))
            tool = np.broadcast_to(tool, reach.shape)
            for f, mask in fixtures:
                hit = reach & mask[j0:j1, i0:i1] & (tool < f.top_z - EPS) & (tool > f.bottom_z)
                if hit.any() and not any(h[0] == op_id and h[1] == f.name
                                         for h in blank.fixture_hits):
                    jj, ii = np.argwhere(hit)[0]
                    blank.fixture_hits.append((op_id, f.name, float(xs[i0 + ii]),
                                               float(ys[j0 + jj]), float(tool[jj, ii]), rapid))
            if low >= g.top - EPS:
                continue
            inside = reach & present[j0:j1, i0:i1]
            if not inside.any():
                continue
            win = z[j0:j1, i0:i1]
            if rapid:
                hit = inside & (win > tool + EPS)
                if hit.any():
                    jj, ii = np.argwhere(hit)[0]
                    blank.rapids_in_material.append(
                        (op_id, float(xs[i0 + ii]), float(ys[j0 + jj]), float(tool[jj, ii])))
            np.minimum(win, np.where(inside, tool, win), out=win)
