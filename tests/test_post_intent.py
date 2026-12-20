"""Program clarity: intent comments, numbered passes, spin-up dwell, ASCII."""

import os
import re

from conftest import EXAMPLES
from convmill.app.workspace import Workspace
from convmill.planning.moves import Dwell, Spindle
from convmill.posts.linuxcnc import ascii_text


def bracket(material="aluminum_6061"):
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    ws.load_tools(os.path.join(EXAMPLES, "tool.tbl"))
    ws.job.material = material
    return ws


def section(text, title):
    start = text.index(f"| {title} |")
    return text[start:text.index("=== END OP", start)]


def test_operation_header_states_the_machining_intent(tmp_path):
    ws = bracket()
    text = ws.generate(str(tmp_path / "b.ngc"), "inch").text
    assert "; Material: Aluminum 6061 / 6082" in text
    pocket = section(text, "Bearing pocket")
    assert "; Tool: T1 Flat end mill D0.25 | 3 flute | flute length 0.75" in pocket
    assert re.search(r"; S18000 \(1178 SFM\) \| Feed 24 \(0\.00044/tooth\) \| Plunge 8", pocket)
    assert "; Depth 0.25, 4 passes of 0.0625 | Stepover 40% (0.1) | climb" in pocket
    assert "Finish: wall in this toolpath" in pocket
    drill = section(text, "Drill mounting holes")
    assert "Cycle G83 peck 0.06 | tip to Z-0.55, full diameter to Z-0.4896" in drill
    assert "wall finish" not in section(text, "Thread 1/4-20")


def test_numbered_passes_in_output_units(tmp_path):
    ws = bracket()
    pocket = section(ws.generate(str(tmp_path / "b.ngc"), "mm").text, "Bearing pocket")
    marks = re.findall(r"=== ROUGHING \| PASS (\d) OF 4 \| Z(-?[\d.]+) ===", pocket)
    assert [m[0] for m in marks] == ["1", "2", "3", "4"]
    assert marks[-1][1] == "-6.35"
    assert "m/min" in pocket and "SFM" not in pocket


def test_spindle_waits_after_start_and_change():
    ws = bracket()
    plan = ws.plan()
    moves = plan.moves
    starts = [i for i, m in enumerate(moves) if isinstance(m, Spindle) and m.rpm]
    assert starts and all(isinstance(moves[i + 1], Dwell) for i in starts)
    assert moves[starts[0] + 1].seconds == ws.profile.spindle_spinup == 3.0
    prof = ws.profile.duplicate("no wait")
    prof.spindle_spinup = 0.0
    ws.profiles.profiles[prof.id] = prof
    ws.job.profile_id = prof.id
    quick = ws.plan()
    assert not [m for m in quick.moves if isinstance(m, Dwell)]
    assert quick.seconds < plan.seconds                  # the estimate counts the waits


def test_comments_are_ascii(tmp_path):
    assert ascii_text("Ø6 bore ±0.01 at 90°") == "D6 bore +/-0.01 at 90 deg"
    assert ascii_text("日本") == "??"
    ws = bracket()
    ws.job.notes = "Deburr Ø6 holes, 45° chamfer"
    text = ws.generate(str(tmp_path / "b.ngc"), "inch").text
    assert all(ord(c) < 128 for c in text)
    assert "Deburr D6 holes, 45 deg chamfer" in text


def test_same_job_gives_the_same_bytes(tmp_path):
    a = bracket().generate(str(tmp_path / "a.ngc"), "inch").text
    b = bracket().generate(str(tmp_path / "b.ngc"), "inch").text
    assert a == b
    assert "Generated" not in a and "UTC" not in a


def test_tool_change_names_the_tool_first(tmp_path):
    text = bracket().generate(str(tmp_path / "b.ngc"), "inch").text.splitlines()
    i = text.index("T2 M6")
    assert text[i - 1] == "(MSG, Load T2: Drill D0.201 #7 jobber [1/4-20 tap drill])"
    assert all(text[k - 1].startswith("(MSG, Load T") for k, line in enumerate(text)
               if line.endswith(" M6"))


def test_by_tool_keeps_threads_after_the_drill_on_the_same_holes():
    from convmill.app import edits
    from convmill.planning.schedule import reordered, schedule
    ws = Workspace()
    ws.load_tools(os.path.join(EXAMPLES, "tool.tbl"))
    job = ws.job
    edits.add_placement(job)
    other = edits.add_feature(job, "points", points=[[3.0, 1.0]])
    holes = edits.add_feature(job, "grid", origin_x=0.5, origin_y=0.5, columns=2, rows=1,
                              pitch_x=1.0)
    same = edits.add_feature(job, "points", points=[[0.5, 0.5], [1.5, 0.5]])  # equal centres
    for name, kind, tool, fid in (("Early thread", "thread_mill", 5, other.id),
                                  ("Drill", "drill", 2, holes.id),
                                  ("Thread", "thread_mill", 5, same.id)):
        op = edits.add_operation(job, kind, [fid])
        op.name, op.tool = name, tool
    job.order_mode = "by_tool"
    seq = [job.operation(oc.op_id).name for oc in schedule(job)]
    assert seq == ["Early thread"] * 2 + ["Drill"] * 2 + ["Thread"] * 2
    assert not reordered(job, schedule(job))


def test_structured_tool_lines(tmp_path):
    ws = bracket()
    text = ws.generate(str(tmp_path / "b.ngc"), "mm").text
    lines = [l for l in text.splitlines() if l.startswith("; CAM_TOOL_V1 ")]
    assert "; CAM_TOOL_V1 T4 UNIT=mm KIND=spot DIA=6.35 A=90 SRC=explicit" in lines
    assert "; CAM_TOOL_V1 T1 UNIT=mm KIND=flat DIA=6.35 FL=19.05 N=3 SRC=explicit" in lines
    assert len(lines) == len(ws.plan().tools_used())
    ws.profile.output.tool_records = False
    assert "CAM_TOOL_V1" not in ws.generate(str(tmp_path / "c.ngc"), "mm").text


def test_move_lines_point_at_the_emitted_line(tmp_path):
    from convmill.planning.moves import Feed, Rapid, ToolChange
    ws = bracket()
    res = ws.generate(str(tmp_path / "b.ngc"), "inch")
    lines = res.text.splitlines()
    ml = ws.job.generated["move_lines"]
    assert len(ml) == len(res.plan.moves)
    for m, n in zip(res.plan.moves, ml):
        if isinstance(m, ToolChange):
            assert lines[n - 1].startswith("G53")
        elif isinstance(m, Feed) and n is not None:
            assert not lines[n - 1].startswith((";", "("))


def test_move_lines_survive_subroutines(tmp_path):
    from convmill.planning.moves import Feed
    ws = bracket()
    ws.profile.output.subroutines = True
    res = ws.generate(str(tmp_path / "s.ngc"), "inch")
    lines = res.text.splitlines()
    for m, n in zip(res.plan.moves, ws.job.generated["move_lines"]):
        if isinstance(m, Feed) and n is not None:
            assert not lines[n - 1].startswith((";", "(", "o"))
