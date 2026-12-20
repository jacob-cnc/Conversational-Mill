"""Cutting data: material suggestions and checks of entered speeds and feeds."""

import json
import os

import pytest

from conftest import EXAMPLES
from convmill.app.edits import apply_cut_data
from convmill.app.workspace import Workspace
from convmill.cli import main as cli
from convmill.core.model import Job
from convmill.core.persistence import job_from_data
from convmill.operations.machining import DrillParams, PocketParams, ProfileParams
from convmill.planning import cutdata
from convmill.profiles.profile import MachineProfile
from convmill.tools.contract import make_record


def profile(max_feed=39.0, lo=3000.0, hi=24000.0):
    return MachineProfile(name="test", max_feed=max_feed, spindle_min=lo, spindle_max=hi)


def flat(d=0.25, n=3, fl=0.75):
    return make_record(1, d, 1.0, f"[FLAT FL={fl:.4f} N={n}] carbide")


def bracket(material="aluminum_6061"):
    ws = Workspace.open(os.path.join(EXAMPLES, "bracket.json"))
    ws.load_tools(os.path.join(EXAMPLES, "tool.tbl"))
    ws.job.material = material
    return ws


def test_chip_load_interpolates_between_published_points():
    al = cutdata.MATERIALS["aluminum_6061"]
    assert cutdata.interp_by_diameter(al.chip, 0.25) == pytest.approx(0.002)
    assert 0.001 < cutdata.interp_by_diameter(al.chip, 0.1875) < 0.002
    assert cutdata.interp_by_diameter(al.chip, 0.0625) == pytest.approx(0.0005)
    assert cutdata.interp_by_diameter(al.chip, 2.0) == pytest.approx(0.008)   # capped at 2x


def test_chip_thinning():
    assert cutdata.chip_thinning(0.5) == 1.0
    assert cutdata.chip_thinning(1.0) == 1.0
    assert cutdata.chip_thinning(0.1) == pytest.approx(1 / (2 * (0.1 * 0.9) ** 0.5))
    assert cutdata.chip_thinning(0.001) == cutdata.MAX_THINNING
    assert cutdata.engagement_angle(0.1) == pytest.approx(36.87, abs=0.01)


def test_suggestion_without_material_or_diameter_is_none():
    assert cutdata.suggest("unspecified", flat(), "pocket", PocketParams(), profile()) is None
    assert cutdata.suggest("aluminum_6061", None, "pocket", PocketParams(), profile()) is None


def test_pocket_suggestion_holds_chip_load_at_the_feed_limit():
    s = cutdata.suggest("aluminum_6061", flat(), "pocket", PocketParams(), profile())
    assert s.feed_xy == pytest.approx(39.0)
    # chip load kept: rpm came down instead of the chip thinning out
    assert s.feed_xy / (s.rpm * 3) == pytest.approx(0.002, rel=0.02)
    assert any("rpm lowered" in x for x in s.limits)
    assert s.stepdown == pytest.approx(0.0625)
    assert s.feed_plunge < s.feed_xy


def test_fast_machine_uses_surface_speed():
    s = cutdata.suggest("aluminum_6061", flat(), "pocket", PocketParams(), profile(max_feed=400))
    assert 600 <= s.sfm <= 1000
    assert s.feed_xy == pytest.approx(s.rpm * 3 * 0.002, rel=0.01)
    assert not s.limits


def test_small_cutter_capped_by_spindle_maximum():
    s = cutdata.suggest("aluminum_6061", flat(d=0.0625, n=2, fl=0.19), "profile",
                        ProfileParams(), profile())
    assert s.rpm == 24000
    assert any("spindle maximum" in x for x in s.limits)
    assert s.stepdown <= 0.9 * 0.19 + 1e-9


def test_adaptive_gets_thinning_and_deeper_passes():
    p = PocketParams(strategy="adaptive", adaptive_load=10.0)
    s = cutdata.suggest("aluminum_6061", flat(), "pocket", p, profile(max_feed=400))
    off = cutdata.suggest("aluminum_6061", flat(), "pocket", PocketParams(), profile(max_feed=400))
    assert s.thinning == pytest.approx(1.667, abs=0.01)
    assert s.feed_xy > off.feed_xy
    assert s.stepdown > off.stepdown
    assert s.stepdown <= 0.9 * 0.75 + 1e-9                 # flute length bounds it


def test_stainless_drill_at_spindle_minimum_is_flagged_hot():
    drill = make_record(2, 0.201, 1.8, "[DRILL A=118] #7")
    s = cutdata.suggest("stainless_steel", drill, "drill", DrillParams(), profile())
    assert s.rpm == 3000
    assert s.feed_xy is None
    assert any("above the recommended maximum" in x for x in s.limits)


def test_untagged_tool_states_its_assumptions():
    t = make_record(7, 0.5, 1.0, "face mill (untagged)")
    s = cutdata.suggest("mild_steel", t, "face", None, profile())
    assert any("no tool type tag" in a for a in s.assumptions)
    assert any("2 flutes assumed" in a for a in s.assumptions)


@pytest.mark.parametrize("rpm,feed,code", [
    (18000, 24, "chip_light"),     # 0.00044 in/tooth: rubbing
    (6000, 39, None),              # about 0.0022: fine
    (3000, 39, "chip_heavy"),      # 0.0043: twice the suggestion
])
def test_assess_entered_values(rpm, feed, code):
    a = cutdata.assess("aluminum_6061", flat(), "pocket", PocketParams(), rpm, feed, 10)
    codes = [c for c, _ in a.problems]
    assert codes == ([code] if code else [])


def test_assess_surface_speed_too_high_in_steel():
    a = cutdata.assess("mild_steel", flat(n=4), "profile", ProfileParams(), 24000, 39, 10)
    assert "sfm_high" in [c for c, _ in a.problems]


def test_validation_warns_with_a_suggestion_only_when_material_is_set():
    ws = bracket("unspecified")
    _, findings = ws.check()
    assert "no_material" in {f.code for f in findings}
    assert not [f for f in findings if f.code.startswith("chip_")]
    ws = bracket()
    _, findings = ws.check()
    light = [f for f in findings if f.code == "chip_light"]
    assert light and "Suggested start" in light[0].message
    assert all(f.severity == "warning" for f in light)          # never blocks output


def test_apply_cut_data_clears_the_warning():
    ws = bracket()
    plan, _ = ws.check()
    pocket = next(o for o in ws.job.operations if o.name == "Bearing pocket")
    s = apply_cut_data(ws.job, pocket.id, ws.tools, ws.profile)
    assert pocket.cutting.rpm == s.rpm and pocket.cutting.feed_xy == s.feed_xy
    assert pocket.params.stepdown == s.stepdown
    _, findings = ws.check()
    assert not [f for f in findings if f.subject == pocket.id and f.code.startswith("chip_")]


def test_material_round_trips_and_unknown_value_is_kept():
    job = Job.new()
    assert job.material == "unspecified"
    data = job.to_dict()
    data["material"] = "unobtainium_v9"
    again, _ = job_from_data(data)
    assert again.to_dict()["material"] == "unobtainium_v9"
    assert cutdata.material(again.material) is None


def test_cli_suggest(tmp_path, capsys):
    with open(os.path.join(EXAMPLES, "bracket.json")) as fh:
        data = json.load(fh)
    path = tmp_path / "job.json"
    path.write_text(json.dumps(data))
    tbl = os.path.join(EXAMPLES, "tool.tbl")
    assert cli(["suggest", str(path), "--tools", tbl]) == 1          # no material yet
    data["material"] = "acetal_delrin"
    path.write_text(json.dumps(data))
    capsys.readouterr()
    assert cli(["suggest", str(path), "--tools", tbl, "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["material"] == "acetal_delrin" and out["toolpaths"]
    assert cli(["suggest", str(path), "--tools", tbl, "--apply"]) == 0
    saved = json.loads(path.read_text())
    first = next(o for o in saved["operations"] if o["name"] == "Bearing pocket")
    assert first["cutting"]["rpm"] == next(r["rpm"] for r in out["toolpaths"]
                                           if r["name"] == "Bearing pocket")
