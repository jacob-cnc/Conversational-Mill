"""The protected LinuxCNC post (postprocessor.md).

Consumes a complete ``ProgramPlan`` and encodes it. It never replans: the
moves it receives are the moves it writes. Output units are chosen at
generation. Native G73/G81/G82/G83 are used when the profile allows them,
otherwise the verified expanded equivalent from ``posts.expand``.

The result carries a line map from every occurrence to its line range and
restart candidates at operation boundaries. The mill evaluates restart
requests itself; a candidate is only an offer.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field

from convmill import __version__
from convmill.core.model import ORDER_LABELS
from convmill.core.units import MM, MM_PER_IN
from convmill.planning.moves import (CUT, FLOOR, LEAD, LINK, PLUNGE, RAMP, WALL, ArcMove,
                                     Begin, Comment, Custom, DrillCycle, Dwell, End, Feed, Pass,
                                     Rapid, RepeatEnd, RepeatStart, Spindle, Stop, ToolChange,
                                     WorkOffset)
from convmill.posts.expand import expand

POST_ID = "linuxcnc"
POST_VERSION = "1.1.0"

CYCLE_CODE = {"standard": "G81", "spot": "G82", "peck": "G83", "chip_break": "G73"}
PURPOSE_NOTES = {RAMP: "entry", WALL: "wall finish", FLOOR: "floor finish", "tab": "over tab"}


class PostError(ValueError):
    pass


@dataclass
class PostResult:
    text: str
    units: str
    line_map: list = field(default_factory=list)
    restart_candidates: list = field(default_factory=list)
    post: dict = field(default_factory=dict)
    move_lines: list = field(default_factory=list)   # per plan move: 1-based line (its first
    #   code line, else its first comment line) or None when nothing was written


class LinuxCNCPost:
    id = POST_ID
    version = POST_VERSION
    label = "LinuxCNC"

    def encode(self, plan, units: str, revision: int = 1, now=None) -> PostResult:
        if plan.partial:
            raise PostError("partial previews are never posted")
        if plan.errors:
            raise PostError("the program has toolpaths that cannot be planned")
        if not plan.occurrences:
            raise PostError("nothing to post")
        return _Writer(plan, units, revision, now).run()


class _Writer:
    def __init__(self, plan, units, revision, now):
        self.plan, self.job, self.profile = plan, plan.job, plan.profile
        self.prefs = self.profile.output
        self.units = units
        self.scale = MM_PER_IN if units == MM else 1.0
        self.dec = self.prefs.decimals_mm if units == MM else self.prefs.decimals_inch
        self.revision = revision
        self.now = now or _dt.datetime.now().astimezone()
        self.lines: list = []
        self.motion = None
        self.f = None
        self.pos = [None, None, None]
        self.purpose = None
        self.op_kind = None
        self.native = self.prefs.native_cycles and self.profile.has("native_drill_cycles")
        self.line_map, self.restarts = [], []
        self.op_number = {o.id: i + 1 for i, o in enumerate(self.job.operations)}
        self.state = {"tool": None, "wcs": None, "rpm": None}
        self.subs = bool(getattr(self.prefs, "subroutines", False))
        self.param = False            # writing a subroutine body: X/Y as [#1+x] [#2+y]
        self.skip = False             # a repeated instance already covered by a call
        self.sub_numbers: dict = {}   # repeat key -> o-word number
        self._body_start = 0

    # -- formatting ------------------------------------------------------
    def n(self, v: float) -> str:
        text = f"{v * self.scale:.{self.dec}f}".rstrip("0").rstrip(".")
        return "0" if text in ("-0", "") else text

    def chip(self, v: float) -> str:
        """A chip load: one decimal finer than coordinates."""
        return f"{v * self.scale:.{self.dec + 1}f}".rstrip("0").rstrip(".") or "0"

    def tool_record(self, tool) -> str:
        """``CAM_TOOL_V1 T4 UNIT=inch KIND=spot DIA=0.25 A=90 SRC=explicit``:
        what this program assumed about the tool, in output units, for an
        advisory comparison with the controller's table (lathe Q14: never a
        gate). Keys: UNIT, KIND (tag kind or untagged/invalid), DIA, the tag's
        fields (lengths converted, A in degrees, N a count) and SRC."""
        from convmill.tools.contract import EXPLICIT
        kind = tool.kind if tool.status == EXPLICIT else tool.status
        words = [f"CAM_TOOL_V1 T{tool.number}", f"UNIT={'mm' if self.units == MM else 'inch'}",
                 f"KIND={kind}"]
        if tool.diameter:
            words.append(f"DIA={self.n(tool.diameter)}")
        if tool.status == EXPLICIT:
            for key in sorted(tool.fields.values):
                v = tool.fields.values[key]
                words.append(f"{key}={v:g}" if key in ("A", "N", "ROWS") else
                             f"{key}={self.n(v)}")
        words.append(f"SRC={tool.status}")
        return " ".join(words)

    def msg(self, text: str) -> str:
        """An operator message; parentheses would end it early."""
        return f"(MSG, {ascii_text(text).replace('(', '[').replace(')', ']')})"

    def tool_message(self, number: int) -> str:
        ctx = next((c for c in self.plan.contexts.values()
                    if c.op.tool == number and c.tool), None)
        if ctx is None:
            return f"Load T{number}"
        return f"Load T{number}: {_tool_text(ctx.tool, self.n)}".replace("  ", " ")

    def coord(self, axis: str, v: float) -> str:
        """An axis word; inside a subroutine body X and Y add the call's shift."""
        if self.param and axis in "XY":
            text = self.n(v)
            ref = "#1" if axis == "X" else "#2"
            body = f"{ref}-{text[1:]}" if text.startswith("-") else f"{ref}+{text}"
            return f"{axis}[{body}]"
        return f"{axis}{self.n(v)}"

    def emit(self, text: str) -> None:
        self.lines.append(text)

    def comment(self, text: str) -> None:
        for part in str(text).splitlines() or [""]:
            self.emit(f"; {ascii_text(part)}".rstrip())

    # -- program ---------------------------------------------------------
    def run(self) -> PostResult:
        self.header()
        self.emit("G17 G90 G94 G40 G49 G80 G91.1")
        self.emit("G20" if self.units != MM else "G21")
        self.move_index = []                 # per plan move: 0-based first line or None
        for m in self.plan.moves:
            before = len(self.lines)
            self.move(m)
            new = range(before, len(self.lines))
            code = next((k for k in new if not self.lines[k].startswith((";", "("))), None)
            self.move_index.append(code if code is not None else (before if new else None))
        self.emit("G80")
        self.emit("M5")
        if self.profile.tool_change_z:
            self.emit(self.profile.tool_change_z)
        self.emit("M2")
        text = self.number_lines()
        return PostResult(text, self.units, self.line_map, self.restarts,
                          {"id": POST_ID, "version": POST_VERSION},
                          [None if i is None else i + 1 for i in self.move_index])

    def number_lines(self) -> str:
        if not self.prefs.line_numbers:
            return "\n".join(self.lines) + "\n"
        out, k = [], 0
        for line in self.lines:
            if line.startswith(";") or not line.strip():
                out.append(line)
            else:
                k += 10
                out.append(f"N{k} {line}")
        return "\n".join(out) + "\n"

    def header(self) -> None:
        job, prof = self.job, self.profile
        self.comment(f"Conversational Mill - {job.name} - Revision {self.revision}")
        if not self.prefs.header:
            return
        # No wall-clock time: the same job and settings give the same bytes.
        # The generation time is kept in the job's generation record instead.
        self.comment(f"Conversational Mill {__version__} | Post LinuxCNC {POST_VERSION}")
        self.comment(f"Units: {'mm' if self.units == MM else 'inch'}")
        self.comment(f"Machine: {prof.name} (profile rev {prof.revision})")
        from convmill.planning.cutdata import material
        mat = material(getattr(job, "material", None))
        self.comment(f"Material: {mat.label if mat else 'not specified'}")
        offsets = ", ".join(p.work_offset for p in job.active_placements())
        self.comment(f"Work offsets: {offsets} | Order: {ORDER_LABELS.get(job.order_mode)}")
        if self.prefs.runtime_estimate:
            m, s = divmod(int(round(self.plan.seconds)), 60)
            self.comment(f"Estimated time: {m} min {s:02d} s (estimate)")
        if job.notes:
            self.comment("Notes:")
            for line in job.notes.splitlines():
                self.comment(f"  {line}")
        if self.prefs.tool_list:
            self.comment("")
            self.comment("=== TOOL LIST ===")
            for t in self.plan.tools_used():
                ctx = next((c for c in self.plan.contexts.values()
                            if c.op.tool == t and c.tool), None)
                self.comment(f"T{t:<3d} {_tool_text(ctx.tool, self.n) if ctx else ''}".rstrip())
            if getattr(self.prefs, "tool_records", True):
                for t in self.plan.tools_used():
                    ctx = next((c for c in self.plan.contexts.values()
                                if c.op.tool == t and c.tool), None)
                    if ctx is not None:
                        self.comment(self.tool_record(ctx.tool))
        self.comment("")

    # -- moves -----------------------------------------------------------
    def move(self, m) -> None:
        if self.skip and not isinstance(m, RepeatEnd):
            return
        if isinstance(m, RepeatStart):
            self.repeat_start(m)
        elif isinstance(m, RepeatEnd):
            self.repeat_end(m)
        elif isinstance(m, Begin):
            self.begin(m.occurrence)
        elif isinstance(m, End):
            self.end(m.occurrence)
        elif isinstance(m, WorkOffset):
            self.emit(m.code)
            self.state["wcs"] = m.code
        elif isinstance(m, ToolChange):
            if self.profile.tool_change_z:
                self.emit(self.profile.tool_change_z)
                self.pos[2] = None
            self.emit(self.msg(self.tool_message(m.number)))
            self.emit(f"T{m.number} M6")
            self.emit(f"G43 H{m.number}")
            self.state["tool"] = m.number
            self.motion = None
        elif isinstance(m, Spindle):
            if m.rpm:
                self.emit(f"S{m.rpm:.0f} {'M4' if m.reverse else 'M3'}")
            else:
                self.emit("M5")
            self.state["rpm"] = m.rpm
        elif isinstance(m, Comment):
            if self.prefs.operation_comments or m.section:
                self.comment(m.text)
        elif isinstance(m, Stop):
            if m.message:
                self.emit(self.msg(m.message))
            self.emit("M1" if m.optional else "M0")
        elif isinstance(m, Custom):
            self.comment("--- custom block (verbatim) ---")
            for line in m.text.splitlines():
                self.emit(line)
            self.comment("--- end custom block ---")
            self.motion, self.f, self.pos = None, None, [None, None, None]
        elif isinstance(m, Rapid):
            self.linear("G0", m.x, m.y, m.z, None)
        elif isinstance(m, Feed):
            self.note_purpose(m.purpose)
            self.linear("G1", m.x, m.y, m.z, m.feed)
        elif isinstance(m, ArcMove):
            self.note_purpose(m.purpose)
            self.arc(m)
        elif isinstance(m, DrillCycle):
            self.cycle(m)
        elif isinstance(m, Dwell):
            self.emit(f"G4 P{m.seconds:g}")
        elif isinstance(m, Pass):
            if self.prefs.operation_comments:
                self.comment(f"=== {m.label} | PASS {m.index} OF {m.count} | "
                             f"Z{self.n(m.z)} ===")
                self.purpose = None
        else:
            raise PostError(f"unknown move {type(m).__name__}")

    def note_purpose(self, purpose: str) -> None:
        if purpose != self.purpose:
            self.purpose = purpose
            note = PURPOSE_NOTES.get(purpose)
            if purpose == WALL and self.op_kind == "thread_mill":
                note = "thread"
            if note and self.prefs.operation_comments:
                self.comment(note)

    def words(self, x, y, z) -> list:
        out = []
        for axis, v, i in (("X", x, 0), ("Y", y, 1), ("Z", z, 2)):
            if v is None:
                continue
            if self.pos[i] is None or self.n(v) != self.n(self.pos[i]):
                out.append(self.coord(axis, v))
            self.pos[i] = v
        return out

    def linear(self, code, x, y, z, feed) -> None:
        w = self.words(x, y, z)
        if not w:
            return
        if code == "G1" and (self.f is None or self.n(feed) != self.n(self.f)):
            w.append(f"F{self.n(feed)}")
            self.f = feed
        prefix = code if self.motion != code else ""
        self.motion = code
        self.emit(" ".join(([prefix] if prefix else []) + w))

    def arc(self, m: ArcMove) -> None:
        code = "G2" if m.cw else "G3"
        w = self.words(m.x, m.y, m.z)
        full_turn = not [s for s in w if s[0] in "XY"]
        w = [s for s in w]
        if full_turn:   # a full circle repeats the end point explicitly
            w = [self.coord("X", m.x), self.coord("Y", m.y)] + [s for s in w if s[0] == "Z"]
        w += [f"I{self.n(m.i)}", f"J{self.n(m.j)}"]
        if self.f is None or self.n(m.feed) != self.n(self.f):
            w.append(f"F{self.n(m.feed)}")
            self.f = m.feed
        self.motion = code
        self.emit(" ".join([code] + w))

    def cycle(self, c: DrillCycle) -> None:
        if not self.native:
            self.comment("drilling (expanded equivalent of "
                         f"{CYCLE_CODE[c.kind]})")
            for m in expand(c):
                self.move(m)
            return
        code = CYCLE_CODE[c.kind]
        if c.kind == "standard" and c.dwell:
            code = "G82"
        ret = "G98" if c.return_to == "initial" else "G99"
        x, y = c.points[0]
        words = [ret, code, self.coord("X", x), self.coord("Y", y), f"Z{self.n(c.z)}",
                 f"R{self.n(c.r)}"]
        if c.peck:
            words.append(f"Q{self.n(c.peck)}")
        if code == "G82":
            words.append(f"P{c.dwell:g}")
        words.append(f"F{self.n(c.feed)}")
        self.emit(" ".join(words))
        for x, y in c.points[1:]:
            self.emit(f"{self.coord('X', x)} {self.coord('Y', y)}")
        self.emit("G80")
        last = c.points[-1]
        self.pos = [last[0], last[1], c.initial_z if c.return_to == "initial" else c.r]
        self.motion, self.f = None, c.feed

    # -- patterns ----------------------------------------------------------
    def repeat_start(self, m: RepeatStart) -> None:
        if not self.subs:
            if self.prefs.operation_comments:
                self.comment(f"pattern instance {m.index} of {m.count}")
            return
        if m.key in self.sub_numbers:       # body already written: just call it
            self.call(m)
            self.skip = True
            return
        self.sub_numbers[m.key] = 100 + len(self.sub_numbers)
        self.comment(f"pattern: {m.count} instances, one subroutine (#1 = X shift, "
                     f"#2 = Y shift)")
        self._body_start = len(self.lines)
        self._first = m
        self.param = True
        self.motion, self.f, self.pos = None, None, [None, None, None]

    def repeat_end(self, m: RepeatEnd) -> None:
        if not self.subs:
            return
        if self.skip:
            self.skip = False
            return
        o = self.sub_numbers[m.key]
        body = self.lines[self._body_start:]
        del self.lines[self._body_start:]
        self.emit(f"o{o} sub")
        start = self._body_start               # the body moved down one line
        self.move_index = [i + 1 if i is not None and i >= start else i
                           for i in self.move_index]
        self.lines.extend(body)
        self.emit(f"o{o} endsub")
        self.param = False
        self.call(self._first)

    def call(self, m: RepeatStart) -> None:
        o = self.sub_numbers[m.key]
        # Run from line may resume at a call (one whole instance), never inside the sub.
        self.restarts.append({"line": len(self.lines) + 1, "op_id": m.key.split(":")[0],
                              "kind": "pattern_instance", "instance": m.index,
                              "requires": {"tool": self.state["tool"],
                                           "work_offset": self.state["wcs"],
                                           "units": self.units}})
        self.emit(f"o{o} call [{self.n(m.dx)}] [{self.n(m.dy)}]")
        self.motion, self.f, self.pos = None, None, [None, None, None]

    # -- sections and the line map ---------------------------------------
    def begin(self, oc) -> None:
        op = self.job.operation(oc.op_id)
        self.purpose = None
        self.op_kind = op.kind
        self._start = len(self.lines) + 1
        num = self.op_number[op.id]
        if self.prefs.operation_comments:
            tool = f" | T{op.tool}" if op.tool is not None and not op.is_event else ""
            self.comment("")
            self.comment(f"=== TOOLPATH {num:02d} | {op.name} | {oc.work_offset}{tool} ===")
            if oc.placement_count > 1:
                self.comment(f"Placement: {oc.placement_index + 1} of {oc.placement_count}")
            ctx = self.plan.contexts.get(op.id)
            if ctx and not op.is_event:
                names = ", ".join(self.job.feature(fid).name for fid in op.feature_ids
                                  if self.job.feature(fid) is not None)
                self.comment(f"Feature: {names}")
                self.comment(f"Surface Z: {self.n(ctx.surface_z)} | Bottom Z: "
                             f"{self.n(ctx.bottom_z)} | Feed start Z: "
                             f"{self.n(ctx.feed_start_z)} | Retract Z: {self.n(ctx.retract_z)}")
                from convmill.planning.intent import lines
                for line in lines(ctx, self.n, getattr(self.job, "material", None),
                                  self.chip, self.units == MM):
                    self.comment(line)
        self._restart_line = self._start
        # Each operation states its own motion mode and feed, so it reads
        # (and restarts) on its own instead of leaning on the previous one.
        self.motion, self.f = None, None

    def end(self, oc) -> None:
        op = self.job.operation(oc.op_id)
        num = self.op_number[op.id]
        if self.prefs.operation_comments and not op.is_event:
            self.comment(f"=== END OP {num:02d} | {oc.work_offset} ===")
        entry = {"op_id": oc.op_id, "placement_id": oc.placement_id,
                 "work_offset": oc.work_offset, "first_line": self._start,
                 "last_line": len(self.lines)}
        self.line_map.append(entry)
        if not op.is_event:
            self.restarts.append({"line": self._start, "op_id": oc.op_id,
                                  "placement_id": oc.placement_id,
                                  "kind": "operation_start",
                                  "requires": {"tool": op.tool, "work_offset": oc.work_offset,
                                               "units": self.units}})


def _tool_text(tool, n) -> str:
    from convmill.tools.contract import LABELS, UNTAGGED
    kind = LABELS.get(tool.kind) if tool.kind else (
        "untagged" if tool.status == UNTAGGED else "invalid tag")
    size = f"D{n(tool.diameter)}" if tool.diameter else "D?"
    note = f"  {tool.note.strip()}" if tool.note.strip() else ""
    return f"{kind}  {size}{note}"


_ASCII = {"\u00b0": " deg", "\u00d8": "D", "\u2300": "D", "\u00b1": "+/-", "\u00b5": "u",
          "\u00d7": "x", "\u2013": "-", "\u2014": "-", "\u2018": "'", "\u2019": "'",
          "\u201c": '"', "\u201d": '"', "\u2026": "...", "\u00bd": "1/2", "\u00bc": "1/4",
          "\u00be": "3/4", "\u2264": "<=", "\u2265": ">="}


def ascii_text(text: str) -> str:
    """Comments stay 7-bit ASCII: shop symbols become words, anything else
    becomes '?', so every controller and editor reads the program alike."""
    out = []
    for ch in text:
        if " " <= ch <= "~":
            out.append(ch)
        elif ch == "\t":
            out.append(" ")
        else:
            out.append(_ASCII.get(ch, "?"))
    return "".join(out)
