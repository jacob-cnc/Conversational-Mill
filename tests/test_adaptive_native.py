"""The C++ adaptive core against the Python reference (skipped when the core
is not built: python -m pip install ./native)."""

import math

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pyclipper")
core = pytest.importorskip("convmill_adaptive_core")

from convmill.geometry import adaptive  # noqa: E402
from convmill.geometry import polygon as poly  # noqa: E402
from convmill.geometry.adaptive.fit import fit  # noqa: E402


@pytest.fixture
def engine(monkeypatch):
    def use(name):
        monkeypatch.setattr(adaptive, "ENGINE", name)
    yield use


def _summary(res):
    out = []
    for ps in res.passes + res.laps:
        if ps.path is None:
            out.append(("seed",) + tuple(round(v, 6) for v in ps.seed))
        else:
            s, e = ps.path.segments[0].start, ps.path.segments[-1].end
            out.append((ps.link, round(s[0], 6), round(s[1], 6), round(e[0], 6), round(e[1], 6)))
    return out


@pytest.mark.parametrize("islands", [[], [[(0.55, 0.55), (0.95, 0.55), (0.95, 0.95), (0.55, 0.95)]]])
def test_native_matches_the_reference(engine, islands):
    base = poly.region([[(0, 0), (1.5, 0), (1.5, 1.5), (0, 1.5)]], islands)
    p = adaptive.AdaptiveParams(tool_radius=0.125, load=0.12)
    engine("python")
    ref = adaptive.plan(base, p)
    engine("native")
    nat = adaptive.plan(base, p)
    assert nat.engine == "native" and ref.engine == "python"
    assert _summary(nat) == _summary(ref)               # same passes, links and ends
    segs = [len(q.path.segments) for q in nat.passes + nat.laps if q.path]
    ref_segs = [len(q.path.segments) for q in ref.passes + ref.laps if q.path]
    # both fits keep the same tolerance; on another compiler or libm a near-tie
    # can split a span differently, so counts only have to be close
    assert all(abs(a - b) <= max(3, 0.1 * b) for a, b in zip(segs, ref_segs)), \
        [(a, b) for a, b in zip(segs, ref_segs) if a != b]
    assert abs(sum(segs) - sum(ref_segs)) <= 0.02 * sum(ref_segs) + 3
    assert abs(nat.max_deg - ref.max_deg) <= 3.0 + 1e-9     # checks: one rim sample
    assert nat.lap_depth == pytest.approx(ref.lap_depth, abs=1e-9)
    assert nat.left_area == pytest.approx(ref.left_area)


def test_native_fit_matches_the_reference():
    t = np.linspace(0, 4, 400)
    pts = np.column_stack([np.cos(t) * (1 + 0.1 * t), np.sin(t) * (1 + 0.1 * t)])
    pts = np.vstack([pts, [[3, 3], [3, 4], [5, 4]]])
    a = fit(pts, 0.0005)
    b = fit(pts, 0.0005, core)
    assert len(a.segments) == len(b.segments)
    for s, q in zip(a.segments, b.segments):
        assert type(s) is type(q)
        assert math.dist(s.start, q.start) < 1e-9 and math.dist(s.end, q.end) < 1e-9


def test_best_engine_is_native_when_built():
    assert adaptive.engine_name() == "native"


@pytest.mark.parametrize("case", ["open_side", "rest"])
def test_native_matches_the_reference_with_starts(engine, case):
    sq = [(0, 0), (2, 0), (2, 2), (0, 2)]
    if case == "open_side":
        base = poly.region([[(1.2, 0.5), (2.5, 0.5), (2.5, 1.5), (1.2, 1.5)]], [])
        stock, cleared = poly.region([sq], []), None
    else:
        base = poly.region([[(0, 0), (1.5, 0), (1.5, 1.0), (0, 1.0)]], [])
        stock, cleared = None, poly.offset(poly.offset(base, -0.25), 0.25)
    p = adaptive.AdaptiveParams(tool_radius=0.125, load=0.12)
    engine("python")
    ref = adaptive.plan(base, p, stock, cleared)
    engine("native")
    nat = adaptive.plan(base, p, stock, cleared)
    assert ref.air_starts and nat.air_starts == ref.air_starts
    assert _summary(nat) == _summary(ref)
    assert abs(nat.max_deg - ref.max_deg) <= 3.0 + 1e-9
    assert nat.left_area == pytest.approx(ref.left_area)
