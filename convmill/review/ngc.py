"""Read a LinuxCNC program for offline review: motion per line, findings,
a summary, and the changes an edit made (no Qt).

Covers what the mill post writes and the edits people make to it: G0/G1/
G2/G3 (G17, IJK in G91.1 or R), G90/G91, G20/G21, G54-G59.3, G53, canned
drilling cycles G73/G81/G82/G83/G85/G89 with G98/G99, G80, tool changes,
spindle, dwell and comments. Anything else is reported as "not
interpreted" rather than guessed. Positions are in inch, in the active work
offset (placements overlay, as in the CAM preview).
"""

from __future__ import annotations

import difflib
import math
import re
from dataclasses import dataclass, field
from typing import Optional

MM = 1 / 25.4
ARC_TOL = 0.0005          # inch: start/end radius mismatch LinuxCNC rejects (approx.)

KNOWN_G = {0, 1, 2, 3, 4, 10, 17, 18, 19, 20, 21, 28, 30, 40, 43, 49, 53, 54, 55, 56,
           57, 58, 59, 59.1, 59.2, 59.3, 61, 61.1, 64, 73, 80, 81, 82, 83, 84, 85, 89,
           90, 90.1, 91, 91.1, 92, 92.1, 92.2, 93, 94, 98, 99, 43.1, 41, 42, 41.1, 42.1}
KNOWN_M = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 30, 48, 49, 50, 51, 52, 53, 60}
CYCLES = {73, 81, 82, 83, 85, 89}
OFFSETS = {54: "G54", 55: "G55", 56: "G56", 57: "G57", 58: "G58", 59: "G59",
           59.1: "G59.1", 59.2: "G59.2", 59.3: "G59.3"}
_WORD = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")


@dataclass
class Finding:
    line: int              # 1-based
    severity: str          # "error", "warning" or "info"
    message: str
    code: str = ""         # short stable key ("no_feed", "arc_radius", ...)


@dataclass
class Segment:
    line: int              # 1-based source line
    kind: str              # "rapid", "cut" or "plunge"
    points: list           # [(x, y, z), ...] inch
    feed: Optional[float]  # inch/min, None for rapids
    tool: Optional[int]
    offset: str


@dataclass
class ToolUse:
    number: Optional[int]
    first_line: int
    last_line: int = 0
    rpm: set = field(default_factory=set)
    feeds: set = field(default_factory=set)     # inch/min
    z_min: Optional[float] = None
    offsets: set = field(default_factory=set)


@dataclass
class Reading:
    units: str = ""                              # program units, "inch" / "mm" / ""
    segments: list = field(default_factory=list)
    findings: list = field(default_factory=list)
    tools: list = field(default_factory=list)    # ToolUse in program order
    extents: Optional[tuple] = None              # (xmin, ymin, zmin, xmax, ymax, zmax) of feeds
    feed_length: float = 0.0                     # inch
    rapid_length: float = 0.0
    seconds: float = 0.0                         # feeds at F, rapids at the rapid rate
    end_line: int = 0                            # line of M2/M30 (0 = none)
    line_count: int = 0

    def segments_at(self, line: int) -> list:
        return [s for s in self.segments if s.line == line]

    def counts(self) -> dict:
        out = {"error": 0, "warning": 0, "info": 0}
        for f in self.findings:
            out[f.severity] = out.get(f.severity, 0) + 1
        return out


@dataclass
class Limits:
    """What the reader compares against (all optional; inch, in/min, rpm)."""
    max_feed: float = 0.0
    spindle_max: float = 0.0
    rapid_feed: float = 0.0
    tools: Optional[set] = None                  # tool numbers in the tool table
    radius: Optional[dict] = None                # tool number -> radius (inch)


_TOOL_LINE = re.compile(r"CAM_TOOL_V1\s+T(\d+)\b.*?\bUNIT=(\w+).*?\bDIA=([\d.]+)")


def _tool_lines(lines) -> dict:
    """Tool diameters (inch) from the post's structured CAM_TOOL_V1 comments."""
    out = {}
    for t in lines[:200]:
        m = _TOOL_LINE.search(t)
        if m:
            k = MM if m.group(2).lower().startswith("mm") else 1.0
            out[int(m.group(1))] = float(m.group(3)) * k
    return out


class _Cleared:
    """Coarse X/Y grid of the deepest Z cut so far, per work offset, from
    feed moves swept by the tool radius. Uncut cells count as stock at Z0."""
    CELL = 0.04
    TOL = 0.002

    def __init__(self):
        self.grids = {}

    def _samples(self, pts):
        for a, b in zip(pts, pts[1:]):
            d = math.dist(a[:2], b[:2])
            k = max(1, int(d / (self.CELL / 2)))
            for i in range(k + 1):
                t = i / k
                yield (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t,
                       a[2] + (b[2] - a[2]) * t)

    def mark(self, offset, pts, rad):
        if min(p[2] for p in pts) >= 0:
            return
        g = self.grids.setdefault(offset, {})
        c = self.CELL
        reach = int(rad / c)
        disk = [(i, j) for i in range(-reach, reach + 1) for j in range(-reach, reach + 1)
                if (i * i + j * j) * c * c <= rad * rad + 1e-12]
        last = None
        for x, y, z in self._samples(pts):
            if z >= 0:
                continue
            ci, cj = round(x / c), round(y / c)
            if (ci, cj, round(z, 3)) == last:
                continue
            last = (ci, cj, round(z, 3))
            for i, j in disk:
                key = (ci + i, cj + j)
                if g.get(key, 0.0) > z:
                    g[key] = z

    def through(self, offset, a, b):
        """First point of a rapid a->b below the cut floor, else None."""
        if min(a[2], b[2]) >= -self.TOL:
            return None
        g = self.grids.get(offset, {})
        c = self.CELL
        for x, y, z in self._samples([a, b]) if a[:2] != b[:2] else [b]:
            if z < g.get((round(x / c), round(y / c)), 0.0) - self.TOL:
                return (x, y, z)
        return None


def _strip(text: str):
    """(code, comment, problem) for one line; comments in () and after ;."""
    code, comment, depth, buf = [], [], 0, []
    i = 0
    while i < len(text):
        c = text[i]
        if depth == 0 and c == ";":
            comment.append(text[i + 1:])
            break
        if c == "(":
            if depth:
                return "".join(code), " ".join(comment), "nested '(' in a comment"
            depth, buf = 1, []
        elif c == ")" and depth:
            depth = 0
            comment.append("".join(buf))
        elif depth:
            buf.append(c)
        else:
            code.append(c)
        i += 1
    if depth:
        return "".join(code), " ".join(comment), "comment '(' is never closed"
    return "".join(code), " ".join(comment), ""


def _words(code: str):
    """[(letter, value)] and leftover text that is not a word."""
    s = code.strip()
    if s.startswith("/"):                         # block delete: read it as normal
        s = s[1:]
    out = []
    rest = _WORD.sub(lambda m: (out.append((m.group(1).upper(), float(m.group(2)))), " ")[1], s)
    return out, rest.strip()


def _num(v: float) -> float:
    return round(v, 4)


def read(text: str, limits: Optional[Limits] = None, units_hint: str = "inch") -> Reading:
    lim = limits or Limits()
    r = Reading()
    lines = text.splitlines()
    r.line_count = len(lines)
    add = lambda n, sev, msg, code="": r.findings.append(Finding(n, sev, msg, code))

    scale = MM if units_hint == "mm" else 1.0
    units_set = ""
    absolute, arc_abs, plane = True, False, 17
    motion: Optional[float] = None
    x = y = z = None
    feed: Optional[float] = None
    rpm, spindle_on = 0.0, False
    selected: Optional[int] = None
    tool: Optional[int] = None
    tlo = False
    offset = "G54"
    retract_mode = 98
    cycle_r: Optional[float] = None
    cycle_z: Optional[float] = None
    highest = None
    use: Optional[ToolUse] = None
    ext = [math.inf] * 3 + [-math.inf] * 3
    reported = set()                              # (code) once-per-program findings
    ended = False
    cleared = _Cleared()
    radius = dict(lim.radius or {})
    for t, d in _tool_lines(lines).items():
        radius.setdefault(t, d / 2)

    def once(code, n, sev, msg):
        if code not in reported:
            reported.add(code)
            add(n, sev, msg, code)

    def seg(n, kind, pts, f):
        nonlocal use
        if len(pts) < 2:
            return
        r.segments.append(Segment(n, kind, pts, f, tool, offset))
        length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
        if kind == "rapid":
            r.rapid_length += length
            if lim.rapid_feed > 0:
                r.seconds += length / lim.rapid_feed * 60
        else:
            cleared.mark(offset, pts, radius.get(tool, 0.0))
            r.feed_length += length
            if f:
                r.seconds += length / f * 60
            for p in pts:
                for k in range(3):
                    ext[k] = min(ext[k], p[k])
                    ext[k + 3] = max(ext[k + 3], p[k])
            if use is not None:
                zmin = min(p[2] for p in pts)
                use.z_min = zmin if use.z_min is None else min(use.z_min, zmin)
                if f:
                    use.feeds.add(_num(f))
                use.offsets.add(offset)
                use.last_line = n

    def feed_checks(n):
        if feed is None or feed <= 0:
            once("no_feed", n, "error",
                 "Feed move with no feed rate set (F). LinuxCNC refuses it.")
        if not spindle_on:
            once("spindle_off", n, "error", "Feed move with the spindle off (no M3/M4).")
        if tool is None:
            once("no_tool", n, "warning", "Cutting before any tool change (T.. M6).")
        elif not tlo:
            once(f"no_tlo:{tool}", n, "warning",
                 f"Cutting with T{tool} and no tool length offset (G43 H{tool}).")

    for n, raw in enumerate(lines, 1):
        code, comment, problem = _strip(raw)
        if problem:
            add(n, "error", problem.capitalize() + ".", "comment")
        if not code.strip():
            continue
        if ended:
            once("after_end", n, "warning",
                 "Code after the program end (M2/M30) is never run.")
            continue
        if "#" in code or re.search(r"(?i)\bo\s*[<\d]", code) or "[" in code:
            add(n, "warning", "Parameters, expressions or O-words: not interpreted here "
                "(review this line in LinuxCNC SIM).", "not_read")
            continue
        words, rest = _words(code)
        if rest:
            add(n, "error", f"Not G-code: '{rest}'.", "syntax")
        seen = {}
        gs, ms = [], []
        for letter, val in words:
            if letter == "G":
                gs.append(round(val, 1))
            elif letter == "M":
                ms.append(int(val))
            elif letter == "N":
                continue
            elif letter in seen:
                add(n, "error", f"{letter} appears twice on one line.", "duplicate")
            else:
                seen[letter] = val
        for g in gs:
            if g not in KNOWN_G:
                add(n, "error", f"G{g:g} is not a LinuxCNC G-code.", "unknown_g")
        for m in ms:
            if m not in KNOWN_M and not 100 <= m <= 199:
                add(n, "error", f"M{m} is not a LinuxCNC M-code.", "unknown_m")
        if len([g for g in gs if g in (0, 1, 2, 3, 73, 80, 81, 82, 83, 84, 85, 89)]) > 1:
            add(n, "error", "Two motion codes on one line.", "two_motions")

        # modal settings first, as LinuxCNC orders them
        for g in gs:
            if g in (20, 21):
                new = "inch" if g == 20 else "mm"
                if units_set and units_set != new:
                    add(n, "warning", f"Units change to {new} mid-program.", "units_change")
                units_set = new
                scale = 1.0 if g == 20 else MM
            elif g == 90:
                absolute = True
            elif g == 91:
                absolute = False
            elif g == 90.1:
                arc_abs = True
            elif g == 91.1:
                arc_abs = False
            elif g in (17, 18, 19):
                plane = int(g)
            elif g in OFFSETS:
                offset = OFFSETS[g]
            elif g in (98, 99):
                retract_mode = int(g)
            elif g == 43:
                h = seen.get("H")
                if h is not None and selected is not None and tool is not None and int(h) != tool:
                    add(n, "warning", f"G43 H{int(h)} with T{tool} in the spindle: "
                        "the length offset is another tool's.", "h_mismatch")
                tlo = True
            elif g == 49:
                tlo = False
            elif g == 80:
                motion = None
            elif g in (93,):
                add(n, "warning", "Inverse-time feed (G93): feeds are not read here.", "g93")
            elif g in (41, 42, 41.1, 42.1):
                add(n, "warning", "Cutter compensation: the drawn path is the programmed "
                    "path, not the compensated one.", "comp")
        if "F" in seen:
            feed = seen["F"] * scale
            reported.discard("no_feed")
            if seen["F"] <= 0:
                add(n, "error", "F0: no feed rate.", "f0")
            elif lim.max_feed > 0 and feed > lim.max_feed * 1.0001:
                add(n, "warning", f"F{seen['F']:g} is above the machine's max feed "
                    f"({lim.max_feed / scale:g}); LinuxCNC will clamp it.", "feed_max")
        if "S" in seen:
            rpm = seen["S"]
            if lim.spindle_max > 0 and rpm > lim.spindle_max:
                add(n, "warning", f"S{rpm:g} is above the spindle max ({lim.spindle_max:g}).",
                    "rpm_max")
        if "T" in seen:
            selected = int(seen["T"])
            if lim.tools is not None and selected not in lim.tools and selected != 0:
                add(n, "warning", f"T{selected} is not in the tool table.", "tool_missing")
        for m in ms:
            if m == 6:
                if selected is None:
                    add(n, "error", "M6 with no tool selected (T..).", "m6_no_t")
                else:
                    tool, tlo = selected, False
                    use = ToolUse(tool, n)
                    r.tools.append(use)
            elif m in (3, 4):
                spindle_on = True
                reported.discard("spindle_off")
                if rpm <= 0:
                    add(n, "warning", "Spindle on with no speed (S).", "no_rpm")
                if use is not None and rpm:
                    use.rpm.add(rpm)
            elif m == 5:
                spindle_on = False
            elif m in (2, 30):
                r.end_line, ended = n, True
        if "T" in seen and 6 not in ms and n < len(lines):
            nxt = next((l for l in lines[n:n + 3] if _strip(l)[0].strip()), "")
            if not re.search(r"(?i)\bM0*6\b", _strip(nxt)[0]):
                add(n, "info", f"T{selected} selected without M6 here (prepares the tool "
                    "only).", "t_no_m6")

        # motion
        moves = [g for g in gs if g in (0, 1, 2, 3) or g in CYCLES or g == 84]
        if moves:
            motion = moves[0]
        if 53 in gs:                                  # machine coordinates, this line only
            if "Z" in seen and z is not None:
                z = highest if highest is not None else z
            continue
        if any(g in (10, 28, 30, 92) for g in gs):
            if any(g in (28, 30, 92) for g in gs):
                add(n, "warning", "G28/G30/G92: not drawn; check this line in SIM.", "not_read")
            continue
        if 4 in gs:
            p = seen.get("P", 0.0)
            r.seconds += p
            continue
        has_axis = any(k in seen for k in "XYZ")
        if not has_axis or motion is None:
            if has_axis and motion is None:
                add(n, "error", "Axis words with no motion mode (after G80 or at start).",
                    "no_motion")
            continue

        def target(k, cur):
            if k not in seen:
                return cur
            v = seen[k] * scale
            if absolute or cur is None:
                return v
            return cur + v

        nx, ny, nz = target("X", x), target("Y", y), target("Z", z)
        if motion in CYCLES or motion == 84:
            if motion == 84:
                add(n, "warning", "G84 tapping: drawn as a straight feed in and out.", "g84")
            if "R" in seen:
                cycle_r = seen["R"] * scale if absolute else (z or 0) + seen["R"] * scale
            if "Z" in seen:
                cycle_z = nz
            if cycle_r is None or cycle_z is None:
                add(n, "error", "Canned cycle without R or Z.", "cycle_rz")
                x, y = nx, ny
                continue
            feed_checks(n)
            start_z = z if z is not None else cycle_r
            clear = max(start_z, cycle_r) if retract_mode == 98 else cycle_r
            px, py = (nx if nx is not None else 0.0), (ny if ny is not None else 0.0)
            if x is not None and y is not None and (px, py) != (x, y):
                seg(n, "rapid", [(x, y, start_z), (px, py, start_z)], None)
            if start_z > cycle_r:
                seg(n, "rapid", [(px, py, start_z), (px, py, cycle_r)], None)
            seg(n, "plunge", [(px, py, cycle_r), (px, py, cycle_z)], feed)
            seg(n, "rapid", [(px, py, cycle_z), (px, py, clear)], None)
            if seen.get("P") and motion in (82, 89):
                r.seconds += seen["P"]
            if use is not None:
                use.last_line = n
            x, y, z = px, py, clear
            continue
        if None in (x, y, z) and motion != 0:
            missing = "".join(k for k, v in zip("XYZ", (nx, ny, nz)) if v is None)
            if missing:
                add(n, "warning", f"First move leaves {missing} unknown: drawn from the "
                    "first known position.", "unknown_start")
        if None in (x, y, z):
            x, y, z = nx, ny, nz
            if z is not None:
                highest = z if highest is None else max(highest, z)
            continue
        if motion == 0:
            hit = cleared.through(offset, (x, y, z), (nx, ny, nz))
            if hit is not None:
                add(n, "warning", f"Rapid at Z{hit[2] / scale:.4g} goes through material no "
                    f"earlier cut removed (near X{hit[0] / scale:.4g} Y{hit[1] / scale:.4g}; "
                    "stock top taken as Z0). Use G1 or retract first.", "rapid_stock")
            seg(n, "rapid", [(x, y, z), (nx, ny, nz)], None)
        elif motion == 1:
            feed_checks(n)
            kind = "plunge" if (nx, ny) == (x, y) and nz < z else "cut"
            seg(n, kind, [(x, y, z), (nx, ny, nz)], feed)
        else:
            feed_checks(n)
            if plane != 17:
                add(n, "warning", f"Arc in G{plane}: not drawn here.", "arc_plane")
                pts = [(x, y, z), (nx, ny, nz)]
            else:
                pts = _arc(n, motion == 2, (x, y, z), (nx, ny, nz), seen, scale, arc_abs, add)
            seg(n, "cut", pts, feed)
        x, y, z = nx, ny, nz
        highest = z if highest is None else max(highest, z)

    if not r.end_line:
        add(max(1, r.line_count), "warning", "No program end (M2 or M30).", "no_end")
    if not units_set:
        add(1, "warning", "No G20/G21: the program runs in whatever units the mill is in.",
            "no_units")
    r.units = units_set
    if ext[0] != math.inf:
        r.extents = tuple(ext)
    r.findings.sort(key=lambda f: (f.line, {"error": 0, "warning": 1}.get(f.severity, 2)))
    return r


def _arc(n, cw, p0, p1, w, scale, arc_abs, add):
    x0, y0, z0 = p0
    x1, y1, z1 = p1
    if "R" in w:
        rad = w["R"] * scale
        d = math.dist((x0, y0), (x1, y1))
        if d < 1e-9 or abs(rad) * 2 < d - ARC_TOL:
            add(n, "error", "Arc R is too small for the distance to the end point.",
                "arc_radius")
            return [p0, p1]
        h = math.sqrt(max(rad * rad - d * d / 4, 0.0))
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        ux, uy = (y0 - y1) / d, (x1 - x0) / d          # left normal of p0->p1
        sign = (1 if cw else -1) * (1 if rad > 0 else -1)
        cx, cy = mx - sign * h * ux, my - sign * h * uy
    elif "I" in w or "J" in w:
        i, j = w.get("I", 0.0) * scale, w.get("J", 0.0) * scale
        cx, cy = (i, j) if arc_abs else (x0 + i, y0 + j)
    else:
        add(n, "error", "Arc with no I/J or R.", "arc_center")
        return [p0, p1]
    r0 = math.dist((cx, cy), (x0, y0))
    r1 = math.dist((cx, cy), (x1, y1))
    if abs(r0 - r1) > max(ARC_TOL, 0.001 * r0):
        add(n, "error", f"Arc end point is not on the circle: radius {r0 / scale:.4f} at "
            f"the start, {r1 / scale:.4f} at the end. LinuxCNC rejects this.", "arc_radius")
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    turns = int(w.get("P", 1)) if "P" in w else 1
    if cw:
        sweep = (a0 - a1) % (2 * math.pi)
    else:
        sweep = (a1 - a0) % (2 * math.pi)
    if sweep < 1e-9:
        sweep = 2 * math.pi
    sweep += 2 * math.pi * (max(turns, 1) - 1)
    steps = max(2, min(720, int(math.ceil(sweep / 0.12))))
    out = []
    for k in range(steps + 1):
        t = k / steps
        a = a0 - sweep * t if cw else a0 + sweep * t
        out.append((cx + r0 * math.cos(a), cy + r0 * math.sin(a), z0 + (z1 - z0) * t))
    out[-1] = (x1, y1, z1)
    return out


@dataclass
class Change:
    tag: str            # "changed", "added" or "removed"
    old: tuple          # (first, last) 1-based lines in the original; (n, n-1) when none
    new: tuple          # (first, last) 1-based lines in the edited text
    before: list
    after: list

    def label(self) -> str:
        a, b = self.new
        where = f"line {a}" if a == b else f"lines {a}-{b}"
        if self.tag == "removed":
            k = self.old[1] - self.old[0] + 1
            return f"{k} line{'s' if k > 1 else ''} removed before line {a}"
        return f"{self.tag.capitalize()} {where}"


def changes(original: str, edited: str) -> list:
    a, b = original.splitlines(), edited.splitlines()
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        kind = {"replace": "changed", "insert": "added", "delete": "removed"}[tag]
        out.append(Change(kind, (i1 + 1, i2), (j1 + 1, j2), a[i1:i2], b[j1:j2]))
    return out


def changed_lines(chs) -> set:
    """Edited-text line numbers that differ from the original."""
    out = set()
    for c in chs:
        out.update(range(c.new[0], c.new[1] + 1))
    return out


def summary(r: Reading, display_units: str = "") -> str:
    """Plain text: what the program does, for the reviewer."""
    u = display_units or r.units or "inch"
    k = 25.4 if u == "mm" else 1.0
    fu = "mm/min" if u == "mm" else "in/min"
    fmt = lambda v: f"{v * k:.3f}".rstrip("0").rstrip(".")
    lines = [f"Program units: {r.units or 'not set'}   (shown in {u})", ""]
    if r.tools:
        lines.append("Tools, in program order:")
        for t in r.tools:
            rpm = ", ".join(f"S{v:g}" for v in sorted(t.rpm)) or "no S"
            feeds = ", ".join(fmt(v) for v in sorted(t.feeds)) or "-"
            zmin = fmt(t.z_min) if t.z_min is not None else "-"
            offs = " ".join(sorted(t.offsets)) or "-"
            lines.append(f"  T{t.number}  lines {t.first_line}-{t.last_line or t.first_line}"
                         f"  {rpm}  feeds {feeds} {fu}  deepest Z{zmin}  {offs}")
    else:
        lines.append("No tool changes (M6).")
    lines.append("")
    if r.extents:
        x0, y0, z0, x1, y1, z1 = r.extents
        lines.append(f"Cutting moves span X {fmt(x0)} to {fmt(x1)}, Y {fmt(y0)} to {fmt(y1)}, "
                     f"Z {fmt(z0)} to {fmt(z1)}")
    lines.append(f"Feed distance {fmt(r.feed_length)}, rapid distance {fmt(r.rapid_length)} "
                 f"({'mm' if u == 'mm' else 'in'})")
    m, s = divmod(int(round(r.seconds)), 60)
    lines.append(f"Motion time about {m} min {s:02d} s (feeds at F, rapids at the machine "
                 "rate; no tool changes or acceleration)")
    c = r.counts()
    lines.append("")
    lines.append(f"Checks: {c['error']} errors, {c['warning']} warnings, {c['info']} notes")
    return "\n".join(lines)
