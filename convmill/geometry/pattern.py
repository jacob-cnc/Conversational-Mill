"""Linked patterns: one source feature placed several times, edited as one.

Jacob, 2026-12-17: duplicated geometry must be viewable and editable as one
unit, and may post as a parameter subroutine. A pattern feature keeps a
reference to its source and the layout numbers (count, spacing, centre...);
the instances are derived on demand, so editing the source or the layout
moves every instance. The first instance is the source itself.

Operations pick the pattern like any feature. Planning expands it into
instance features (ids ``<pattern id>~<n>``). Linear and grid patterns are
pure translations, so the post can write the toolpath once as a
subroutine and call it per instance.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from convmill.core.record import ANGLE, CHOICE, COUNT, LENGTH, NONE, PERCENT, Record, fld
from convmill.core.registry import register_feature
from convmill.geometry import transform as T

LAYOUTS = ("linear", "grid", "circular", "mirror", "scale")

# Fields the inspector shows for each layout (the rest are kept but hidden).
LAYOUT_FIELDS = {
    "linear": ("count", "spacing_x", "spacing_y"),
    "grid": ("columns", "rows", "spacing_x", "spacing_y"),
    "circular": ("count", "center_x", "center_y", "size_as", "size", "start_angle",
                 "total_angle"),
    "mirror": ("axis", "axis_at"),
    "scale": ("scale_percent", "center_x", "center_y"),
}


@dataclass
class PatternParams(Record):
    source: str = fld("", unit=NONE, form=False)
    layout: str = fld("linear", label="Layout", unit=CHOICE, choices=LAYOUTS)
    count: Optional[int] = fld(3, label="Instances", unit=COUNT, minimum=1,
                               help="Linear: instances including the source. "
                                    "Circular: instances around the full angle.")
    columns: Optional[int] = fld(2, label="Columns", unit=COUNT, minimum=1)
    rows: Optional[int] = fld(2, label="Rows", unit=COUNT, minimum=1)
    spacing_x: Optional[float] = fld(1.0, label="Spacing X", unit=LENGTH)
    spacing_y: Optional[float] = fld(0.0, label="Spacing Y", unit=LENGTH)
    center_x: Optional[float] = fld(0.0, label="Centre X", unit=LENGTH)
    center_y: Optional[float] = fld(0.0, label="Centre Y", unit=LENGTH)
    size_as: str = fld("radius", label="Size as", unit=CHOICE, choices=("radius", "diameter"),
                       help="Whether Size is the circle's radius or its diameter")
    size: Optional[float] = fld(None, label="Size", unit=LENGTH, minimum=0,
                                help="Radius or diameter of the circle the instances sit on. "
                                     "Blank: the source's distance from the centre.")
    start_angle: Optional[float] = fld(None, label="Start angle", unit=ANGLE,
                                       help="Where the first instance sits, measured CCW from "
                                            "+X. Blank: where the source is.")
    total_angle: float = fld(360.0, label="Total angle", unit=ANGLE)
    axis: str = fld("y", label="Mirror about", unit=CHOICE, choices=("x", "y"),
                    help="x: flip Y across a horizontal line; y: flip X across a vertical line")
    axis_at: Optional[float] = fld(0.0, label="Axis at", unit=LENGTH)
    scale_percent: Optional[float] = fld(100.0, label="Scale", unit=PERCENT, minimum=0.1,
                                         help="Size of the copy: 200 % = twice as large, "
                                              "50 % = half. Scaled about the centre point.")


register_feature("pattern", PatternParams, "Pattern", "pattern")


def hidden_fields(p: PatternParams) -> tuple:
    shown = LAYOUT_FIELDS.get(p.layout, ())
    return tuple(n for fields in LAYOUT_FIELDS.values() for n in fields if n not in shown)


def circle_radius(p: PatternParams) -> Optional[float]:
    """The circular pattern's radius (inch), or None to keep the source's."""
    if p.size is None:
        return None
    return p.size / 2 if p.size_as == "diameter" else p.size


def xforms(p: PatternParams, origin: Optional[tuple] = None) -> list:
    """Every instance's transform, the source (identity) first. ``origin`` is
    the source's centre; a circular pattern with a size or start angle needs
    it to put the first instance on the circle (without it only the count
    is right)."""
    from convmill.geometry.features import GeometryIncomplete
    ident = [T.Xform()]
    if p.layout == "linear":
        _need(p, "count", "spacing_x", "spacing_y")
        return ident + T.linear(int(p.count) - 1, p.spacing_x, p.spacing_y)
    if p.layout == "grid":
        _need(p, "columns", "rows", "spacing_x", "spacing_y")
        return ident + T.grid(int(p.columns), int(p.rows), p.spacing_x, p.spacing_y)
    if p.layout == "circular":
        _need(p, "count", "center_x", "center_y")
        n, total = int(p.count), p.total_angle or 360.0
        place = T.Xform()
        if origin is not None and (p.size is not None or p.start_angle is not None):
            place = T.onto_circle(origin[0], origin[1], p.center_x, p.center_y,
                                  circle_radius(p), p.start_angle)
        if n < 2:
            return [place]
        step = total / n if abs(abs(total) - 360) < 1e-9 else total / (n - 1)
        return [place] + T.circular(n, p.center_x, p.center_y, step, place)
    if p.layout == "mirror":
        _need(p, "axis_at")
        return ident + [T.mirror_about_x(p.axis_at) if p.axis == "x"
                        else T.mirror_about_y(p.axis_at)]
    if p.layout == "scale":
        _need(p, "scale_percent", "center_x", "center_y")
        if not p.scale_percent > 0:
            raise GeometryIncomplete(["scale above 0 %"])
        return ident + [T.scaled(p.scale_percent / 100.0, p.center_x, p.center_y)]
    raise GeometryIncomplete(["layout"])


def _need(p, *names):
    from convmill.geometry.features import GeometryIncomplete
    missing = [n for n in names if getattr(p, n) is None]
    if missing:
        raise GeometryIncomplete(missing)


def translation_only(p: PatternParams) -> bool:
    return p.layout in ("linear", "grid")


def source_of(job, f):
    from convmill.geometry.features import GeometryIncomplete
    src = job.feature(f.params.source) if job is not None else None
    if src is None:
        raise GeometryIncomplete(["source geometry"])
    if src.kind == "pattern":
        raise GeometryIncomplete(["source (a pattern cannot repeat a pattern)"])
    return src


def instances(job, f) -> list:
    """Derived instance features, source first. Ids are ``<pattern>~<n>``."""
    src = source_of(job, f)
    out = []
    for n, t in enumerate(xforms(f.params, centre_of(src)), start=1):
        g = T.transform_feature(src, t)
        g.id = f"{f.id}~{n}"
        g.name = f"{f.name} #{n}"
        g.source = {"from": "pattern", "of": f.id, "instance": n}
        out.append(g)
    return out


def offsets(job, f) -> list:
    """(dx, dy) per instance for a translation pattern, source first."""
    return [(t.dx, t.dy) for t in xforms(f.params)]


def centre_of(feature) -> tuple:
    """A feature's centre (inch): shape centre, else the middle of its
    points; the origin while it has none yet."""
    from convmill.geometry.features import GeometryIncomplete, outline_of, points_of, shape_of
    try:
        if feature.kind in ("rectangle", "circle", "slot", "contour"):
            return shape_of(feature).center
        lines = outline_of(feature)
        pts = [q for line in lines for q in line] if lines is not None else points_of(feature)
        xs, ys = [q[0] for q in pts], [q[1] for q in pts]
        return ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    except (GeometryIncomplete, ValueError, AttributeError):
        return (0.0, 0.0)


def expand(job, features) -> list:
    """Features with every pattern replaced by its instances (incomplete
    patterns are left out); for drawing and checks that need real shapes."""
    from convmill.geometry.features import GeometryIncomplete
    out = []
    for f in features:
        if f.kind != "pattern":
            out.append(f)
            continue
        try:
            out.extend(instances(job, f))
        except GeometryIncomplete:
            continue
    return out


def base_id(fid: str) -> str:
    """The pattern id of an instance id (``p~3`` -> ``p``); others unchanged."""
    return fid.split("~", 1)[0]
