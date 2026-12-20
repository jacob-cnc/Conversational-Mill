"""The bundled ready-to-go tool table: every line tagged, and enough tools
for every size and purpose the hole wizard offers."""

import pytest

from convmill.app.workspace import Workspace
from convmill.assist import hole_sizes, holes
from convmill.cli import main as cli
from convmill.core.model import Job
from convmill.tools.contract import CHAMFER, DRILL, EXPLICIT, FLAT, SPOT, THREAD
from convmill.tools.table import read_standard, records, standard_table_path


def test_every_tool_is_tagged_and_numbered_by_kind():
    snap = read_standard()
    assert not snap.problems
    recs = records(snap)
    assert all(t.status == EXPLICIT for t in recs), [t.number for t in recs if t.problem]
    kinds = {t.number: t.kind for t in recs}
    flats = sorted(t.diameter for t in recs if t.kind == FLAT)
    # 1/16 .. 1/2: every 1/32 to 1/4, then every 1/16.
    assert flats == pytest.approx([n / 32 for n in range(2, 9)] + [n / 16 for n in range(5, 9)])
    assert all(kinds[n] == FLAT for n in range(1, 12))
    assert {kinds[n] for n in range(20, 26)} == {CHAMFER}
    assert {kinds[n] for n in (28, 29)} == {SPOT}
    assert {kinds[n] for n in range(40, 45)} == {THREAD}
    assert all(k == DRILL for n, k in kinds.items() if n >= 100)
    assert {t.fields.get("A") for t in recs if t.kind == CHAMFER} == {60, 82, 90}
    assert all(t.length == 0 for t in recs)         # touched off on the mill
    for t in recs:
        if t.kind == THREAD:                         # single-form rules
            assert t.fields.get("TL") <= 1.5 * t.fields.get("PMIN")


def _ws():
    ws = Workspace(Job.new())
    ws.tools = read_standard()
    return ws


@pytest.mark.parametrize("key", hole_sizes.keys())
@pytest.mark.parametrize("purpose", ["tapped", "clearance", "counterbore", "countersink"])
def test_wizard_finds_a_tool_for_every_step(key, purpose):
    # Through a plate up to 2 x the screw diameter (a usual tapped depth).
    thick = min(0.5, 2 * hole_sizes.get(key).major)
    req = holes.HoleRequest(purpose=purpose, size=key, thickness=thick, chamfer=0.01
                            if purpose in ("tapped", "clearance") else None)
    p = holes.plan(req, read_standard())
    assert p.ok, p.errors
    gaps = [(s.name, s.gap) for s in p.steps if s.tool is None or s.gap]
    assert not gaps, gaps
    kinds = [s.kind for s in p.steps]
    assert "drill" in kinds and "pocket" not in kinds[:2]   # a real drill, not a bore
    if purpose == "tapped":
        size = hole_sizes.get(key)
        drill = next(s for s in p.steps if s.name.endswith(" drill"))
        d = read_standard().get(drill.tool).diameter
        assert abs(d - size.tap_drill) <= 0.004


@pytest.mark.parametrize("key", ["#4-40", "1/4-20", "1/2-13", "M3", "M6", "M12"])
def test_wizard_holes_make_a_clean_program(key, tmp_path):
    ws = _ws()
    req = holes.HoleRequest(purpose="tapped", size=key, through=False, depth=0.25,
                            layout="points", points=[(0.5, 0.5), (1.5, 0.5)])
    holes.apply(ws.job, holes.plan(req, ws.tools), req, ws.tools)
    for op in ws.job.operations:
        if op.cutting is not None:
            op.cutting.feed_xy = op.cutting.feed_xy or 20.0
            op.cutting.feed_plunge = op.cutting.feed_plunge or 8.0
            op.cutting.rpm = op.cutting.rpm or 12000.0
    _plan, found = ws.check()
    assert [f for f in found if f.severity == "error"] == []
    out = tmp_path / "holes.ngc"
    ws.generate(str(out), "inch")
    assert "M6" in out.read_text()


def test_cli_lists_and_writes_the_table(tmp_path, capsys):
    assert cli(["tooltable"]) == 0
    assert "T44 Thread mill" in capsys.readouterr().out
    out = tmp_path / "tool.tbl"
    assert cli(["tooltable", "-o", str(out)]) == 0
    assert out.read_text() == open(standard_table_path()).read()
    assert cli(["tooltable", "-o", str(out)]) == 2        # no silent overwrite
