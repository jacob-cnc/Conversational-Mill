"""Starter jobs: a new job for an everyday part from a few numbers.

A starter asks only what the part needs (stock size, where zero is, the
cut) and makes an ordinary job: stock for simulation, one work offset,
geometry and toolpaths with tools picked from the tool table and depths
worked out. Every choice and gap is listed, as in the hole wizard. Holes
are added afterwards with the hole wizard, so there is one way to make
them.

Starters:

    plate   face the top, then cut the outline (optionally leaving a skin
            so the part stays held)
    pocket  a rectangular pocket with corner radius, placed by its centre

Headless. Inches throughout.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from convmill.app import edits
from convmill.core.model import Job
from convmill.core.record import LENGTH
from convmill.core.units import INCH, suffix, to_display
from convmill.tools.contract import EXPLICIT, FACE, FLAT, UNTAGGED

STARTERS = (("plate", "Plate: face the top and cut the outline"),
            ("pocket", "Rectangular pocket in a block"))
ORIGINS = (("corner", "Front left corner, top of stock"),
           ("centre", "Centre of the stock, top"))


@dataclass
class StarterRequest:
    kind: str = "plate"
    name: str = ""
    units: str = INCH
    stock_x: float = 4.0
    stock_y: float = 3.0
    thickness: float = 0.5
    origin: str = "corner"
    material: str = ""
    # plate
    face_depth: float = 0.01        # 0: no facing
    part_x: Optional[float] = None  # blank: the stock minus 2 x margin
    part_y: Optional[float] = None
    margin: float = 0.125
    corner_radius: float = 0.0
    skin: float = 0.01              # 0: cut through (the part comes loose)
    # pocket
    pocket_x: float = 2.0
    pocket_y: float = 1.0
    pocket_radius: float = 0.125
    pocket_depth: float = 0.25
    pocket_cx: Optional[float] = None   # blank: stock centre
    pocket_cy: Optional[float] = None


@dataclass
class Starter:
    job: Job
    lines: list = field(default_factory=list)     # what was made and why
    gaps: list = field(default_factory=list)      # tools left blank etc.
    errors: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _lengths(units):
    places = 4 if units == INCH else 3

    def L(v):
        return f"{to_display(v, LENGTH, units):.{places}f} {suffix(LENGTH, units)}"
    return L


def _kind(t):
    return t.kind if t.status == EXPLICIT else (t.guess if t.status == UNTAGGED else None)


def _flats(tools):
    if tools is None:
        return []
    return sorted((t for t in tools.tools.values() if t.diameter and _kind(t) == FLAT),
                  key=lambda t: (-t.diameter, t.status != EXPLICIT))


def _pick_flat(tools, max_d=None, depth=None):
    """Largest flat end mill under ``max_d``, preferring flutes that reach ``depth``."""
    found = [t for t in _flats(tools) if max_d is None or t.diameter <= max_d + 1e-9]
    if depth is not None:
        reach = [t for t in found if t.fields and t.fields.get("FL")
                 and t.fields.get("FL") + 1e-9 >= depth]
        found = reach or found
    return found[0] if found else None


def _pick_face(tools):
    if tools is None:
        return None
    faces = sorted((t for t in tools.tools.values() if t.diameter and _kind(t) == FACE),
                   key=lambda t: -t.diameter)
    return faces[0] if faces else _pick_flat(tools)


def _errors(r: StarterRequest) -> list:
    out = []
    if r.kind not in dict(STARTERS):
        out.append(f"unknown starter {r.kind!r}")
    if min(r.stock_x, r.stock_y, r.thickness) <= 0:
        out.append("enter the stock size and thickness")
    if r.kind == "plate":
        px = r.part_x or r.stock_x - 2 * r.margin
        py = r.part_y or r.stock_y - 2 * r.margin
        if px <= 0 or py <= 0 or px > r.stock_x + 1e-9 or py > r.stock_y + 1e-9:
            out.append("the part must fit inside the stock")
        if r.skin >= r.thickness - r.face_depth:
            out.append("the skin is thicker than the part")
    if r.kind == "pocket":
        if r.pocket_x <= 0 or r.pocket_y <= 0 or r.pocket_depth <= 0:
            out.append("enter the pocket size and depth")
        elif r.pocket_depth >= r.thickness:
            out.append("the pocket is as deep as the stock")
        if 2 * r.pocket_radius > min(r.pocket_x, r.pocket_y) + 1e-9:
            out.append("the corner radius is larger than half the pocket width")
    return out


def build(r: StarterRequest, tools=None, profile=None) -> Starter:
    """A new job for the request. Nothing else is changed."""
    L = _lengths(r.units)
    job = Job.new(r.name or dict(STARTERS).get(r.kind, "Job").split(":")[0], r.units)
    out = Starter(job, errors=_errors(r))
    if not out.ok:
        return out
    if profile is not None:
        job.profile_id = profile.id
    if r.material and hasattr(job, "material"):
        job.material = r.material
    x0, y0 = (0.0, 0.0) if r.origin == "corner" else (-r.stock_x / 2, -r.stock_y / 2)
    cx, cy = x0 + r.stock_x / 2, y0 + r.stock_y / 2
    st = job.stock
    st.enabled, st.shape = True, "block"
    st.x_min, st.y_min, st.x_max, st.y_max = x0, y0, x0 + r.stock_x, y0 + r.stock_y
    st.top_z, st.bottom_z = 0.0, -r.thickness
    job.clearance_z = 0.5
    out.lines.append(f"Stock {L(r.stock_x)} x {L(r.stock_y)} x {L(r.thickness)}, "
                     + ("X0 Y0 at the front left corner" if r.origin == "corner"
                        else "X0 Y0 at the centre") + ", Z0 on top")
    if tools is None:
        out.gaps.append("No tool table is loaded: tools are left blank.")
    top = 0.0
    if r.face_depth > 0:
        top = _face(job, r, tools, L, out, cx, cy)
    if r.kind == "plate":
        _plate(job, r, tools, L, out, cx, cy, top)
    else:
        _pocket(job, r, tools, L, out, cx, cy, top)
    from convmill.assist.holes import _suggest
    for op in job.operations:
        if op.tool is not None:
            _suggest(job, op, tools, profile)
    return out


def _op(job, kind, fids, name, tool, surface, bottom, tools, **params):
    op = edits.add_operation(job, kind, fids)
    op.name = name
    op.tool = tool.number if tool else None
    op.tool_seen = tool.as_seen() if tool else None
    op.heights.surface_z, op.heights.bottom_z = surface, round(bottom, 6)
    for k, v in params.items():
        setattr(op.params, k, v)
    return op


def _face(job, r, tools, L, out, cx, cy):
    tool = _pick_face(tools)
    f = edits.add_feature(job, "rectangle", center_x=cx, center_y=cy,
                          width=r.stock_x, height=r.stock_y)
    f.name = "Stock top"
    _op(job, "face", [f.id], "Face top", tool, 0.0, -r.face_depth, tools,
        stepdown=None)
    out.lines.append(f"Face top: {L(r.face_depth)} off the whole stock"
                     + (f" with T{tool.number}" if tool else ""))
    if tools is not None and tool is None:
        out.gaps.append("Face top: no face mill or flat end mill in the tool table.")
    return -r.face_depth


def _plate(job, r, tools, L, out, cx, cy, top):
    px = r.part_x or r.stock_x - 2 * r.margin
    py = r.part_y or r.stock_y - 2 * r.margin
    depth = (top + r.thickness) - r.skin
    tool = _pick_flat(tools, depth=depth)
    f = edits.add_feature(job, "rectangle", center_x=cx, center_y=cy, width=px, height=py,
                          corner_radius=r.corner_radius)
    f.name = "Part outline"
    step = round(0.5 * tool.diameter, 4) if tool else None
    bottom = -r.thickness + r.skin if r.skin > 0 else -r.thickness - 0.02
    _op(job, "profile", [f.id], "Cut outline", tool, top, bottom, tools,
        side="outside", stepdown=step)
    if r.skin > 0:
        out.lines.append(f"Cut outline {L(px)} x {L(py)}: stops {L(r.skin)} above the stock "
                         "bottom so the part stays held; break it free by hand or face "
                         "the back")
    else:
        out.lines.append(f"Cut outline {L(px)} x {L(py)} through, 0.0200 in into the "
                         "spoilboard: clamp or tape the part, it comes loose")
    if tool:
        fl = tool.fields.get("FL") if tool.fields else None
        out.lines.append(f"  T{tool.number} D{L(tool.diameter)}, {L(step)} per pass"
                         + ("" if fl is None or fl + 1e-9 >= depth else
                            f"; flutes {L(fl)} are shorter than the {L(depth)} cut"))
    elif tools is not None:
        out.gaps.append("Cut outline: no flat end mill in the tool table.")


def _pocket(job, r, tools, L, out, cx, cy, top):
    pcx = cx if r.pocket_cx is None else r.pocket_cx
    pcy = cy if r.pocket_cy is None else r.pocket_cy
    max_d = 2 * r.pocket_radius if r.pocket_radius > 0 else None
    tool = _pick_flat(tools, max_d=max_d, depth=r.pocket_depth)
    corner_note = ""
    if tool is None and max_d is not None:
        tool = _pick_flat(tools, depth=r.pocket_depth)
        if tool is not None:
            corner_note = (f"no end mill fits the R{L(r.pocket_radius)} corners: "
                           f"T{tool.number} leaves material there (see Findings)")
    f = edits.add_feature(job, "rectangle", center_x=pcx, center_y=pcy, width=r.pocket_x,
                          height=r.pocket_y, corner_radius=r.pocket_radius)
    f.name = "Pocket"
    step = round(0.5 * tool.diameter, 4) if tool else None
    _op(job, "pocket", [f.id], "Pocket", tool, top, top - r.pocket_depth, tools,
        stepdown=step, entry="helix")
    out.lines.append(f"Pocket {L(r.pocket_x)} x {L(r.pocket_y)}, R{L(r.pocket_radius)} "
                     f"corners, {L(r.pocket_depth)} deep at X{L(pcx)} Y{L(pcy)}")
    if tool:
        out.lines.append(f"  T{tool.number} D{L(tool.diameter)}, helix entry, "
                         f"{L(step)} per pass")
    elif tools is not None:
        out.gaps.append("Pocket: no flat end mill in the tool table.")
    if corner_note:
        out.gaps.append("Pocket: " + corner_note)
