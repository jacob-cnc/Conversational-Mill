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

FONTS = {"sans": "futural", "sans_bold": "futuram", "roman": "rowmans",
         "roman_bold": "rowmand", "times": "timesr", "script": "scripts",
         "script_bold": "scriptc", "gothic": "gothiceng"}
LAYOUTS = ("line", "arc")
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
    font: str = fld("sans", label="Font", unit=CHOICE, choices=tuple(FONTS) + ("outline",),
                    help="Single-stroke Hershey fonts; the _bold ones trace each "
                         "letter with two or three lines. outline: a TrueType/OpenType "
                         "file (below), engraved along the letter edges or converted "
                         "to contours for pocketing")
    font_file: str = fld("", label="Outline font file", unit=TEXT,
                         help="Path of a .ttf or .otf file on this PC (font = outline). "
                              "Convert to contours to keep the job independent of it")
    height: Optional[float] = fld(0.25, label="Letter height", unit=LENGTH, minimum=0,
                                  help="Height of capital letters")
    layout: str = fld("line", label="Layout", unit=CHOICE, choices=LAYOUTS,
                      help="line: straight. arc: around a circle centred on X, Y")
    x: Optional[float] = fld(0.0, label="X", unit=LENGTH,
                             help="Line: start, middle or end of the first baseline. "
                                  "Arc: circle centre")
    y: Optional[float] = fld(0.0, label="Y", unit=LENGTH,
                             help="Line: first baseline. Arc: circle centre")
    align: str = fld("left", label="Align", unit=CHOICE, choices=ALIGNS,
                     help="Where X (or the arc angle) sits on each line: its start, "
                          "middle or end")
    angle: float = fld(0.0, label="Angle", unit=ANGLE,
                       help="Line: direction of the baseline. Arc: where the text sits "
                            "around the circle (90 = top)")
    line_spacing: float = fld(150.0, label="Line spacing", unit=PERCENT, minimum=50,
                              help="Baseline to baseline, percent of the letter height "
                                   "(for text over several lines)")
    arc_radius: Optional[float] = fld(1.0, label="Arc radius", unit=LENGTH, minimum=0,
                                      help="Radius of the first baseline (arc layout)")
    arc_reading: str = fld("outside", label="Arc reading", unit=CHOICE,
                           choices=("outside", "inside"),
                           help="outside: letters stand on the circle, reading clockwise "
                                "(top of a ring). inside: letters hang inside it, reading "
                                "anticlockwise (bottom of a ring)")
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


def font_key(p: "TextParams") -> str:
    """The font() key of a text: a Hershey name, or outline:<file>."""
    return f"outline:{p.font_file}" if p.font == "outline" else p.font


@functools.lru_cache(maxsize=None)
def font(name: str) -> dict:
    """Glyphs by character for a font key (FONTS), file stem or
    outline:<path>."""
    if name.startswith("outline:"):
        from convmill.geometry.outline_font import load
        return load(name[len("outline:"):])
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
    engraved on the blank at ``index`` (serial numbers differ per blank).
    Lines of a multi-line text stack downward (on an arc: toward the
    centre for outside reading, away from it for inside reading)."""
    from convmill.geometry.features import GeometryIncomplete
    missing = [n for n in ("height", "x", "y") if getattr(p, n) is None]
    if p.layout == "arc" and p.arc_radius is None:
        missing.append("arc_radius")
    if missing:
        raise GeometryIncomplete(missing)
    text = text_for(p, index)
    if not text.strip():
        raise GeometryIncomplete(["text"])
    if not p.height > 0:
        raise GeometryIncomplete(["height above 0"])
    if p.layout == "arc" and not p.arc_radius > 0:
        raise GeometryIncomplete(["arc radius above 0"])
    if p.font == "outline" and not (p.font_file or "").strip():
        raise GeometryIncomplete(["font_file"])
    try:
        k = p.height / cap_metrics(font_key(p))[1]
    except OSError as e:
        what = p.font_file if p.font == "outline" else p.font
        raise GeometryIncomplete([f"a font installed here (\"{what}\" is missing or "
                                  f"unreadable: {e})"])
    pitch = max(p.line_spacing or 150.0, 50.0) / 100.0 * p.height
    out = []
    for n, line in enumerate(text.replace("\r", "").split("\n")):
        for stroke in _line(p, line, k):            # (u along, v up), inch, aligned
            if p.mirror:
                stroke = [(-u, v) for u, v in stroke]
            if p.layout == "arc":
                out.append(_on_arc(p, stroke, n * pitch))
            else:
                out.append(_on_line(p, stroke, n * pitch))
    return [s for s in out if len(s) > 1]


def _line(p: TextParams, line: str, k: float) -> list:
    """One line's strokes in inches, baseline at v = 0, aligned at u = 0."""
    glyphs = font(font_key(p))
    base, cap = cap_metrics(font_key(p))
    gap = (p.spacing or 0.0) / 100.0 * cap
    pen, raw = 0.0, []
    for ch in line:
        g = glyphs.get(ch) or glyphs["?"]
        for s in g.strokes:
            raw.append([(pen + x - g.left, base - y) for x, y in s])
        pen += g.right - g.left + gap
    width = pen - gap if line else 0.0
    shift = {"left": 0.0, "centre": width / 2, "right": width}[p.align]
    return [[((u - shift) * k, v * k) for u, v in st] for st in raw]


def _on_line(p: TextParams, stroke: list, drop: float) -> list:
    c, s_ = math.cos(math.radians(p.angle)), math.sin(math.radians(p.angle))
    return [(p.x + u * c - (v - drop) * s_, p.y + u * s_ + (v - drop) * c) for u, v in stroke]


def _on_arc(p: TextParams, stroke: list, drop: float) -> list:
    """Bend a stroke onto the circle. Distance along the baseline becomes
    arc length on it; segments are split so the bend stays smooth."""
    outside = p.arc_reading == "outside"
    r0 = p.arc_radius - drop if outside else p.arc_radius + drop
    if r0 <= 1e-9:
        from convmill.geometry.features import GeometryIncomplete
        raise GeometryIncomplete(["arc radius larger than the lines it holds"])
    a0 = math.radians(p.angle)
    step = max(p.height / 12.0, 1e-4)
    pts = []
    for (u0, v0), (u1, v1) in zip(stroke, stroke[1:]):
        m = max(1, int(math.ceil(math.hypot(u1 - u0, v1 - v0) / step)))
        for j in range(0 if not pts else 1, m + 1):
            t = j / m
            pts.append((u0 + (u1 - u0) * t, v0 + (v1 - v0) * t))
    out = []
    for u, v in pts:
        if outside:
            a, r = a0 - u / r0, r0 + v
        else:
            a, r = a0 + u / r0, r0 - v
        out.append((p.x + r * math.cos(a), p.y + r * math.sin(a)))
    return out


def width_of(p: TextParams) -> float:
    """Laid-out width of the line (inch), for checks and placement."""
    flat = dataclasses.replace(p, angle=0.0, x=0.0, y=0.0, align="left", mirror=False,
                               layout="line")
    xs = [pt for s in strokes_of(flat) for pt in s]
    return max(x for x, _ in xs) - min(x for x, _ in xs) if xs else 0.0
