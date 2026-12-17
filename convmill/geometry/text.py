"""Single-stroke text for engraving (Hershey fonts, see fonts/NOTICE.txt).

A ``text`` feature is a line of characters at a position, height and angle.
``strokes_of`` lays it out as open polylines in inches: the tool follows
each stroke on the line, so the engraving's width is the cutter's. Fonts
ship with the app (P3: "portable fonts"), so a job reopens the same.

Hershey glyphs (.jhf): per glyph a 5-character number, a 3-character
vertex count, then that many 2-character pairs, each letter minus ``R``;
the first pair is the left and right bearing and `` R`` lifts the pen.
Glyphs are in order from ASCII 32; y points down.
"""

from __future__ import annotations

import dataclasses
import functools
import math
import os
from dataclasses import dataclass
from typing import Optional

from convmill.core.record import ANGLE, BOOL, CHOICE, COUNT, LENGTH, PERCENT, TEXT, Record, fld
from convmill.core.registry import register_feature

FONTS = {"sans": "futural", "sans_bold": "futuram", "roman": "rowmans", "script": "scripts"}
ALIGNS = ("left", "centre", "right")
_DIR = os.path.join(os.path.dirname(__file__), "fonts")


SERIAL_TOKEN = "{SN}"


@dataclass
class Serial(Record):
    """Serial numbers (A5): each blank gets its own number, resolved at
    generation as prefix + zero-padded (start + increment x blank) + suffix.
    The blank is its position among the enabled work offsets, so the same
    setup always gives the same assignment. {SN} in the text marks where
    the number goes; without it the number follows the text."""
    enabled: bool = fld(False, label="Serial number", unit=BOOL,
                        help="A different number on every blank")
    prefix: str = fld("", label="Prefix", unit=TEXT)
    start: Optional[int] = fld(1, label="First number", unit=COUNT, minimum=0)
    increment: Optional[int] = fld(1, label="Increment", unit=COUNT, minimum=1)
    padding: Optional[int] = fld(3, label="Digits", unit=COUNT, minimum=0,
                                 help="Zero padding: 3 gives 001")
    suffix: str = fld("", label="Suffix", unit=TEXT)


def serial_text(s: "Serial", index: int) -> str:
    """The serial for the blank at ``index`` (0-based)."""
    n = (s.start or 0) + (s.increment or 1) * index
    return f"{s.prefix}{str(n).zfill(s.padding or 0)}{s.suffix}"


@dataclass
class TextParams(Record):
    text: str = fld("TEXT", label="Text", unit=TEXT,
                    help="With a serial number on, {SN} marks where the number goes")
    font: str = fld("sans", label="Font", unit=CHOICE, choices=tuple(FONTS),
                    help="sans (single line), sans_bold (double line), roman, script")
    height: Optional[float] = fld(0.25, label="Letter height", unit=LENGTH, minimum=0,
                                  help="Height of capital letters")
    x: Optional[float] = fld(0.0, label="X", unit=LENGTH)
    y: Optional[float] = fld(0.0, label="Y", unit=LENGTH, help="Baseline")
    align: str = fld("left", label="Align", unit=CHOICE, choices=ALIGNS,
                     help="Where X sits on the line: its start, middle or end")
    angle: float = fld(0.0, label="Angle", unit=ANGLE)
    spacing: float = fld(0.0, label="Extra letter spacing", unit=PERCENT,
                         help="Percent of the letter height added between letters")
    mirror: bool = fld(False, label="Mirrored", unit=BOOL,
                       help="Reads correctly from the other side (molds, stamps)")
    serial: Serial = fld(factory=Serial, record=Serial, form=True)


def text_for(p: TextParams, index: int = 0) -> str:
    """The characters engraved on the blank at ``index``."""
    if not p.serial.enabled:
        return p.text
    sn = serial_text(p.serial, index)
    return p.text.replace(SERIAL_TOKEN, sn) if SERIAL_TOKEN in p.text else p.text + sn


register_feature("text", TextParams, "Text", "text")


@dataclass(frozen=True)
class Glyph:
    left: int
    right: int
    strokes: tuple            # of tuples of (x, y), font units, y down


@functools.lru_cache(maxsize=None)
def font(name: str) -> dict:
    """Glyphs by character for a font key (FONTS) or file stem."""
    stem = FONTS.get(name, name)
    with open(os.path.join(_DIR, stem + ".jhf"), encoding="ascii") as fh:
        return parse_jhf(fh.read())


def parse_jhf(data: str) -> dict:
    flat = data.replace("\r", "")
    glyphs, i, code = {}, 0, 32
    while True:
        while i < len(flat) and flat[i] == "\n":
            i += 1
        if i + 8 > len(flat):
            break
        count = int(flat[i + 5:i + 8])
        i += 8
        pairs = []
        while len(pairs) < count:
            if flat[i] == "\n":                 # long glyphs continue on the next line
                i += 1
                continue
            pairs.append(flat[i:i + 2])
            i += 2
        left, right = ord(pairs[0][0]) - 82, ord(pairs[0][1]) - 82
        strokes, cur = [], []
        for pr in pairs[1:]:
            if pr == " R":
                if cur:
                    strokes.append(tuple(cur))
                cur = []
            else:
                cur.append((ord(pr[0]) - 82, ord(pr[1]) - 82))
        if cur:
            strokes.append(tuple(cur))
        glyphs[chr(code)] = Glyph(left, right, tuple(s for s in strokes if len(s) > 1))
        code += 1
    return glyphs


@functools.lru_cache(maxsize=None)
def cap_metrics(name: str) -> tuple:
    """(baseline y, cap height) in font units, measured on 'H'."""
    ys = [y for s in font(name)["H"].strokes for _, y in s]
    return max(ys), max(ys) - min(ys)


def strokes_of(p: TextParams, index: int = 0) -> list:
    """Open polylines (lists of (x, y), inch) of the laid-out text, as
    engraved on the blank at ``index`` (serial numbers differ per blank)."""
    from convmill.geometry.features import GeometryIncomplete
    missing = [n for n in ("height", "x", "y") if getattr(p, n) is None]
    if missing:
        raise GeometryIncomplete(missing)
    text = text_for(p, index)
    if not text.strip():
        raise GeometryIncomplete(["text"])
    if not p.height > 0:
        raise GeometryIncomplete(["height above 0"])
    glyphs = font(p.font)
    base, cap = cap_metrics(p.font)
    k = p.height / cap
    gap = (p.spacing or 0.0) / 100.0 * cap
    pen, raw = 0.0, []
    for ch in text:
        g = glyphs.get(ch) or glyphs["?"]
        for s in g.strokes:
            raw.append([(pen + x - g.left, base - y) for x, y in s])
        pen += g.right - g.left + gap
    width = pen - gap
    shift = {"left": 0.0, "centre": width / 2, "right": width}[p.align]
    c, s_ = math.cos(math.radians(p.angle)), math.sin(math.radians(p.angle))
    out = []
    for stroke in raw:
        pts = []
        for u, v in stroke:
            u, v = (u - shift) * k, v * k
            if p.mirror:
                u = -u
            pts.append((p.x + u * c - v * s_, p.y + u * s_ + v * c))
        out.append(pts)
    return out


def width_of(p: TextParams) -> float:
    """Laid-out width of the line (inch), for checks and placement."""
    flat = dataclasses.replace(p, angle=0.0, x=0.0, y=0.0, align="left", mirror=False)
    xs = [pt for s in strokes_of(flat) for pt in s]
    return max(x for x, _ in xs) - min(x for x, _ in xs) if xs else 0.0
