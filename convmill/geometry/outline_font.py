"""Outline (TrueType / OpenType) fonts for text features.

A text feature with font "outline" names a .ttf/.otf file. Each glyph's
outline is flattened to closed polylines (curves within ``FLAT`` of an em)
and handed to the same layout as the Hershey fonts (line, arc, mirror,
alignment, serials), so an outline text engraves along the letter edges.
"Convert to contours" turns the laid-out loops into contour features that
pockets (letters with holes become islands) and profiles can cut.

The font file stays on the PC that has it: a job that names a file the
mill PC lacks reports it as incomplete. Converting to contours makes the
job independent of the file. fontTools comes with ezdxf; without it the
font is reported as unavailable.
"""

from __future__ import annotations

import functools
import math

FLAT = 1 / 4000            # flattening tolerance, fraction of the em


class OutlineFontError(OSError):
    pass


def available() -> bool:
    try:
        import fontTools.ttLib  # noqa: F401
    except ImportError:
        return False
    return True


def _bezier(points, tol):
    """Flatten one quadratic or cubic Bezier (incl. its start point)."""
    ctrl = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    n = max(2, min(64, int(math.ceil(math.sqrt(ctrl / max(tol, 1e-9)) / 2))))
    out = []
    deg = len(points) - 1
    for i in range(1, n + 1):
        t = i / n
        pts = list(points)
        for _ in range(deg):                   # de Casteljau
            pts = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                   for a, b in zip(pts, pts[1:])]
        out.append(pts[0])
    return out


@functools.lru_cache(maxsize=8)
def load(path: str) -> dict:
    """{char: Glyph} for the characters in the font's cmap, in font units
    with y down (as the Hershey glyphs), loops closed."""
    if not available():
        raise OutlineFontError("outline fonts need the fontTools package")
    from fontTools.pens.basePen import BasePen
    from fontTools.ttLib import TTFont
    from convmill.geometry.text import Glyph
    try:
        tt = TTFont(path, lazy=True)
    except Exception as e:                    # noqa: BLE001 - any unreadable file
        raise OutlineFontError(f"cannot read font {path}: {e}") from e
    upm = tt["head"].unitsPerEm
    tol = upm * FLAT
    gs = tt.getGlyphSet()
    cmap = tt.getBestCmap() or {}

    class Flatten(BasePen):
        def __init__(self):
            super().__init__(gs)
            self.loops, self.cur = [], []

        def _moveTo(self, p):
            self.cur = [p]

        def _lineTo(self, p):
            self.cur.append(p)

        def _qCurveToOne(self, p1, p2):
            self.cur += _bezier([self.cur[-1], p1, p2], tol)

        def _curveToOne(self, p1, p2, p3):
            self.cur += _bezier([self.cur[-1], p1, p2, p3], tol)

        def _closePath(self):
            if len(self.cur) > 2:
                if self.cur[0] != self.cur[-1]:
                    self.cur.append(self.cur[0])
                self.loops.append(self.cur)
            self.cur = []

        _endPath = _closePath

    glyphs = {}
    for code, name in cmap.items():
        if code > 0x2FFFF:
            continue
        g = gs[name]
        pen = Flatten()
        g.draw(pen)
        strokes = tuple(tuple((x, -y) for x, y in loop) for loop in pen.loops)
        glyphs[chr(code)] = Glyph(0, int(round(g.width)), strokes)
    if "H" not in glyphs:
        raise OutlineFontError(f"{path} has no capital H to measure letter height from")
    glyphs.setdefault("?", glyphs["H"])
    return glyphs
