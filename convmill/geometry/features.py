"""Feature kinds: the editable, analytic geometry an operation refers to.

Patterns stay editable (a bolt circle keeps its diameter and count). Ordered
points or shapes are derived on demand for planning and preview.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from convmill.core.record import ANGLE, COUNT, LENGTH, NONE, Record, fld
from convmill.core.registry import register_feature
from convmill.geometry.shapes import Circle, RoundedRect, Shape, Stadium


@dataclass
class PointsParams(Record):
    points: list = fld([], label="Points (X, Y)", unit=NONE)


@dataclass
class BoltCircleParams(Record):
    center_x: Optional[float] = fld(0.0, label="Centre X", unit=LENGTH)
    center_y: Optional[float] = fld(0.0, label="Centre Y", unit=LENGTH)
    diameter: Optional[float] = fld(None, label="Bolt circle dia", unit=LENGTH, minimum=0)
    count: Optional[int] = fld(None, label="Holes", unit=COUNT, minimum=1)
    start_angle: float = fld(0.0, label="Start angle", unit=ANGLE)


@dataclass
class GridParams(Record):
    origin_x: Optional[float] = fld(0.0, label="First X", unit=LENGTH)
    origin_y: Optional[float] = fld(0.0, label="First Y", unit=LENGTH)
    columns: Optional[int] = fld(2, label="Columns", unit=COUNT, minimum=1)
    rows: Optional[int] = fld(2, label="Rows", unit=COUNT, minimum=1)
    pitch_x: Optional[float] = fld(None, label="X pitch", unit=LENGTH)
    pitch_y: Optional[float] = fld(None, label="Y pitch", unit=LENGTH)


@dataclass
class RectangleParams(Record):
    center_x: Optional[float] = fld(0.0, label="Centre X", unit=LENGTH)
    center_y: Optional[float] = fld(0.0, label="Centre Y", unit=LENGTH)
    width: Optional[float] = fld(None, label="Width (X)", unit=LENGTH, minimum=0)
    height: Optional[float] = fld(None, label="Height (Y)", unit=LENGTH, minimum=0)
    corner_radius: float = fld(0.0, label="Corner radius", unit=LENGTH, minimum=0)
    angle: float = fld(0.0, label="Rotation", unit=ANGLE)


@dataclass
class CircleParams(Record):
    center_x: Optional[float] = fld(0.0, label="Centre X", unit=LENGTH)
    center_y: Optional[float] = fld(0.0, label="Centre Y", unit=LENGTH)
    diameter: Optional[float] = fld(None, label="Diameter", unit=LENGTH, minimum=0)


@dataclass
class SlotParams(Record):
    x1: Optional[float] = fld(None, label="Start X", unit=LENGTH)
    y1: Optional[float] = fld(None, label="Start Y", unit=LENGTH)
    x2: Optional[float] = fld(None, label="End X", unit=LENGTH)
    y2: Optional[float] = fld(None, label="End Y", unit=LENGTH)
    width: Optional[float] = fld(None, label="Width", unit=LENGTH, minimum=0)


@dataclass
class ContourParams(Record):
    """A chain of lines and arcs (DXF import or drawing). Not edited by form."""
    closed: bool = fld(True, label="Closed", unit=NONE, form=False)
    segments: list = fld([], unit=NONE, form=False)


register_feature("points", PointsParams, "Point list", "points")
register_feature("bolt_circle", BoltCircleParams, "Bolt circle", "points")
register_feature("grid", GridParams, "Hole grid", "points")
register_feature("rectangle", RectangleParams, "Rectangle", "region")
register_feature("circle", CircleParams, "Circle", "region")
register_feature("slot", SlotParams, "Straight slot", "region")
register_feature("contour", ContourParams, "Contour", "region")


class GeometryIncomplete(ValueError):
    """A feature is missing values it needs. Carries the field names."""

    def __init__(self, fields):
        self.fields = tuple(fields)
        super().__init__("missing " + ", ".join(self.fields))


def _need(p: Record, *names):
    missing = [n for n in names if getattr(p, n) is None]
    if missing:
        raise GeometryIncomplete(missing)


def points_of(feature) -> list:
    """Ordered (x, y) centres. Region features yield their centre."""
    p, k = feature.params, feature.kind
    if k == "points":
        out = []
        for i, pt in enumerate(p.points):
            if not (isinstance(pt, (list, tuple)) and len(pt) >= 2
                    and all(isinstance(v, (int, float)) for v in pt[:2])):
                raise GeometryIncomplete([f"point {i + 1}"])
            out.append((float(pt[0]), float(pt[1])))
        return out
    if k == "bolt_circle":
        _need(p, "center_x", "center_y", "diameter", "count")
        n, r = int(p.count), p.diameter / 2
        return [(p.center_x + r * math.cos(math.radians(p.start_angle) + math.tau * i / n),
                 p.center_y + r * math.sin(math.radians(p.start_angle) + math.tau * i / n))
                for i in range(n)]
    if k == "grid":
        _need(p, "origin_x", "origin_y", "columns", "rows")
        cols, rows = int(p.columns), int(p.rows)
        if cols > 1:
            _need(p, "pitch_x")
        if rows > 1:
            _need(p, "pitch_y")
        out = []
        for j in range(rows):        # serpentine keeps rapids short
            xs = range(cols) if j % 2 == 0 else range(cols - 1, -1, -1)
            for i in xs:
                out.append((p.origin_x + i * (p.pitch_x or 0.0),
                            p.origin_y + j * (p.pitch_y or 0.0)))
        return out
    return [shape_of(feature).center]


def shape_of(feature) -> Shape:
    p, k = feature.params, feature.kind
    if k == "rectangle":
        _need(p, "center_x", "center_y", "width", "height")
        return RoundedRect(p.center_x, p.center_y, p.width, p.height,
                           min(p.corner_radius or 0.0, p.width / 2, p.height / 2), p.angle or 0.0)
    if k == "circle":
        _need(p, "center_x", "center_y", "diameter")
        return Circle(p.center_x, p.center_y, p.diameter / 2)
    if k == "slot":
        _need(p, "x1", "y1", "x2", "y2", "width")
        return Stadium(p.x1, p.y1, p.x2, p.y2, p.width / 2)
    if k == "contour":
        from convmill.geometry.contour import Contour, segment_from_dict
        if not p.segments:
            raise GeometryIncomplete(["segments"])
        return Contour(tuple(segment_from_dict(d) for d in p.segments), bool(p.closed))
    raise GeometryIncomplete([f"{feature.kind} has no closed shape"])


def outline_of(feature, tol: float = 0.01) -> Optional[list]:
    """Polylines that draw a feature (outlines, text strokes), or None for a
    feature drawn as points."""
    if feature.kind in ("rectangle", "circle", "slot", "contour"):
        return [shape_of(feature).path().sample(tol)]
    if feature.kind == "text":
        from convmill.geometry.text import strokes_of
        return strokes_of(feature.params)
    return None


from convmill.geometry import pattern as _pattern  # noqa: E402,F401  (registers "pattern")
from convmill.geometry import text as _text  # noqa: E402,F401  (registers "text")
