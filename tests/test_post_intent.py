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
