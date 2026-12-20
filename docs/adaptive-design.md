# Adaptive clearing: design study | 2026-12-17

Status: **approved 2026-12-17 09:20Z** (Jacob: Python reference, then C++
core). Phase 1 is built: `convmill/geometry/adaptive/` and
`planning/strategies/adaptive.py`; see "Phase 1 as built" at the end.

## Why this note exists

- The P1d note (`docs/p1d-adaptive-rest.md`) proposed deferring adaptive, or
  wrapping FreeCAD's LGPL `Adaptive2d` as a plug-in.
- Codex then recorded (agent-sync/codex-cam.md, dbfe2f2) that Jacob wanted
  adaptive this run, starting from FreeCAD Adaptive2d.
- On 2026-12-17 09:14Z Jacob chose a **home-grown engine** instead. He asked
  us to consider a C++ core and to learn from open-source adaptive work
  without infringing its licences. This note replaces the FreeCAD-first
  plan, and the "rejected alternative" line in the P1d note.

## What "adaptive" has to mean for us

These are the goals for the 3040, a light router-spindle machine:

1. **Engagement limit.** The tool never wraps more than a set angle of uncut
   material, such as 40° to 90°. It also never cuts a full-width slot,
   except where the operator allows it (for example, the entry helix).
2. **Full flute depth in one pass** where the tool allows it, at a small
   radial step. Multi-depth is still offered for weak setups.
3. **Smooth motion.** No sharp reversals in the cut. Links stay down inside
   cleared material where that is safe, and lift otherwise.
4. **Native arcs.** Output is G2/G3 plus lines, within a stated tolerance.
   No 0.001 in point clouds.
5. **Islands, open sides and optional stock**, the same inputs as today's
   irregular pocket (`planning/strategies/area.py`).
6. **Proof, not promise.** A separate checker re-simulates the final
   arc-fitted path and reports the measured maximum engagement. Tests fail if
   the limit is exceeded. If the engine is missing, the operation says so; it
   never silently falls back to rings (C8).

## Homebrew approaches compared (thought experiment)

| # | Approach | Engagement control | Arcs out | Islands / stock | Compute | Build risk |
|---|---|---|---|---|---|---|
| A | **Offset rings + hotspot relief.** Today's rings at a small step, then find over-engaged spots (corners, ring-to-ring gaps) with the checker and add relief loops there | Bounded only where relief was added; peaks remain between fixes | Yes (rings are already arcs) | Yes, reuses current code | Low, Python is fine | Low |
| B | **Medial-axis trochoids** (MATHSM idea, Elber, Cohen and Drake 2005). Circles travel along the pocket's medial axis, with radius set by the local width | Bounded by the loop pitch | Yes, mostly true arcs | Islands make the medial axis branchy; the branch order is hard | Medium | Medium-high: robust medial axis of lines and arcs is hard |
| C | **Morphing spiral** (Bieterman and Sandstrom 2003; Abrahamsen 2014). One smooth spiral that grows from the centre to the wall | Smooth but not strictly limited, worst near sharp corners | Yes (lines plus arcs, G1 continuous) | One island is fine; several islands need bridges | Medium | Medium |
| D | **Engagement-controlled walker** (the "adaptive" family: Freesteel, FreeCAD, commercial). Keep a model of material left. At each small step, turn the heading until the measured engagement hits the target | Best: measured at every step | No: dense polyline, fitted to arcs afterwards | Any region and any stock shape | High: thousands of steps, several trials each | High: stuck recovery, linking, region order |
| D1 | D, with a **polygon** material model (Clipper boolean per step) | Exact area | as D | as D | Slowest, polygons grow notches | as D |
| D2 | D, with a **raster** material model (bitmap of uncut cells, engagement read on the tool's rim) | Within one cell (D/100) | as D | as D | Steady, predictable, easy to port to C++ | as D, simpler data structure |

How the thought experiment comes out:

- **A** is the cheapest real improvement. But it patches a ring strategy and
  never gives a constant load, so it isn't really adaptive. Worth keeping as
  the **cleanup pass**: the leftover cusps and corners that D leaves are the
  same "hotspots" A already fixes.
- **B** writes beautiful arcs, but cuts a lot of air (often 30% to 50% of
  the path) and needs a robust medial axis. That is a research project of
  its own.
- **C** suits open, island-free pockets, but it doesn't strictly limit
  engagement. That is goal 1, so it isn't the core.
- **D** is the only one that meets goals 1, 5 and 6 for every shape. **D2**
  (raster) is the version we can write cleanly from first principles. Its
  cost per step is flat and it ports to C++ almost line by line. It is also
  deliberately different from the polygon-area method of the LGPL/GPL
  implementations.

**Recommended algorithm: D2 walker for the bulk, an A-style relief pass for
leftovers, then the existing wall/floor finish.**

## D2 walker in more detail (our own design)

1. **Inputs:** the pocket `Region` (from `geometry/polygon.py`), tool
   diameter, engagement target and limit, step length, arc tolerance,
   optional stock region, and allowances.
2. **Tool-centre region:** shrink the pocket by tool radius plus allowance
   (Clipper). Material grid: cell size about D/100, clamped to a cell
   budget (about 16 M cells). Cells outside the stock start cleared.
3. **Seed:** pick the widest point (the largest inscribed circle, found from
   a distance transform of the grid). Helix down there and clear a starter
   circle. If the pocket has an open side or there's stock clearance, enter
   from outside instead.
4. **Walk:** at every step (about 2% to 5% of D), sample the tool's rim at a
   few hundred angles. Engagement is the angle of rim that is on uncut
   cells. Search the heading by bracketing and secant steps, starting from
   the last heading, so that engagement ≈ target. Cap the turn rate. Stamp
   the tool disc into the grid.
5. **End of a pass:** a pass ends when engagement can't reach the target
   inside the turn limit, or when the tool would leave the centre region.
   Pick the next start as the nearest uncut frontier point. Link with the
   tool down if the straight or arc link stays inside cleared cells with a
   margin; otherwise retract, rapid and re-enter.
6. **Finish:** an A-style relief pass for remaining islands of uncut cells
   larger than a threshold, then the existing wall and floor finish passes.
7. **Arc fitting:** the dense walker path goes through the same arc fitter
   the DXF import uses (`exchange/cleanup/arcfit.py`), with a tolerance of
   about 0.0005 in. Helix entries and relief loops are emitted as true arcs
   from the start.
8. **Check:** an independent re-simulation of the fitted path, with its own
   grid that shares no code with the walker. Report the maximum and the 95th
   percentile of engagement, and the length cut in air. Tests assert the
   limit holds.

## Python or a C++ core?

Quick timing on this container (throwaway benchmark, 4 cores, not kept):

- pyclipper, a tool circle intersected with a 600-vertex region: **about
  76 µs per call**. Real cleared regions grow to thousands of vertices, so
  expect several times that.
- numpy raster, rim engagement plus a disc stamp per step: **about 54 µs per
  step**.
- A 3 in × 3 in pocket with a 1/4 in tool at a 10% step is about 360 in of
  path. That's about 36,000 steps at 0.01 in, times about 4 heading trials:
  **D2 in Python is about 10 to 20 s, D1 in Python is minutes**. A 12 in ×
  12 in pocket is 16 times that.
- The same loop in C++ (no interpreter overhead, cache-friendly bitmap)
  should be one to two orders of magnitude faster. Then regenerating while
  editing feels instant.

**Recommendation:** Python reference first, then a C++ core.

- **Phase 1:** the whole D2 engine in Python with numpy. It's quicker to tune,
  becomes the **test oracle**, and remains as the fallback (labelled "slow
  engine" in the UI, never silent).
- **Phase 2:** port only the walker loop (steps 2 to 5) to C++. The Python
  side keeps seeding policy, linking decisions, arc fitting and the checker.
  Parity tests compare the two engines on fixed fixtures.
- The Python code is written C++-ready from day one: flat arrays, no Python
  objects in the inner loop, and a small, explicit state struct.

Considered and not chosen for the core:

- **Numba:** it adds about 100 MB of LLVM to the exe and compiles at first
  run.
- **Cython:** workable, but no better than C++ for this, and less reusable.
- **Rust (PyO3 + `cavalier_contours`, MIT/Apache):** arc-native offsets are
  attractive, but it adds a second toolchain. `cavalier_contours` stays on
  the list as a possible arc-exact offset library later.

### Packaging the C++ core

- **Layout:** `native/` in this repo is its own small package,
  `convmill-adaptive-core`. It has CMake, **pybind11** and
  **scikit-build-core**. Clipper2 (Boost licence) is vendored at a pinned
  tag, for the region shrink and seed.
- **Windows:** a CI job builds a `cp313-win_amd64` wheel with MSVC (cp311
  too, for the lathe PC). The PyInstaller job installs that wheel before
  freezing. The `.pyd` is picked up automatically because `convmill` imports
  it. Exe size grows by well under 1 MB.
- **Debian 13:** two routes, both kept.
  - `install.sh` builds the core in the venv when `build-essential`,
    `cmake`, `python3-dev` and `pybind11-dev` are present (all packaged in Debian).
  - Otherwise CI publishes a `cp313-manylinux_x86_64` wheel. It can be copied
    to the offline mill PC.
- **Missing core:** `convmill doctor` and the operation panel show "adaptive:
  Python engine (slow)". If numpy is also missing, adaptive is shown as
  unavailable.
- **CI:** both wheels are built on every push that touches `native/`. Parity
  tests run on both platforms (C8).

## Fit with the existing code

- **New package `convmill/geometry/adaptive/`.**
  - `engine.py` is the facade: `available()`, `engine_name()` and
    `plan(region, params) -> AdaptiveResult`.
  - `walker_py.py` is the reference engine. `check.py` is the independent
    checker.
  - Input is a `polygon.Region`. Output is a list of passes, each a
    `geometry.path.Path` of `Line`/`Arc` with a link kind (`down` or `lift`),
    plus stats.
  - The native module only sees numpy float arrays, never pyclipper or
    `Path` objects. That keeps the replaceable-interface rule: pyclipper
    could be swapped for Clipper2 bindings without touching the core.
- **Planning:** pockets get a new strategy, `adaptive`, next to the
  concentric and ring strategies in `planning/strategies/area.py`.
  - It reuses that file's entries (the helix at the seed), depth stepping,
    wall and floor finishes and rest inputs.
  - Moves are emitted as `Feed`/`ArcMove` with `CUT` and `LINK` purposes,
    and `Rapid` for lifted links. Preview, the post, the line map and
    the material sim need no changes.
- **New operation fields:**
  - engagement target and limit (degrees)
  - optimal load (stepover equivalent, % of D)
  - step length
  - keep-down link margin
  - full-depth or multi-depth
  - arc tolerance
  - minimum leftover to relieve

  All of them go through the existing field registry and F12 codes.
- **Validation:** an error when the checker's measured engagement is over
  the limit. A warning when the arc fit couldn't meet its tolerance, or when
  air-cut length is high.

## Licence hygiene (clean-room rules)

- **No copying, no paraphrasing.** No code, comments, structure or constants
  are copied or paraphrased from FreeCAD `Adaptive.cpp`, libactp/Freesteel,
  PyCAM, OpenCAMLib or any other GPL/LGPL CAM code. The implementer does not
  open those sources while the engine is being built. The P1d note
  described FreeCAD only from file metadata: path, licence header and size.
- **Allowed inputs:**
  - published papers (listed below)
  - public user documentation and descriptions of adaptive clearing
  - our own experiments
  - libraries under permissive licences: Clipper2 (BSL-1.0), pybind11
    (BSD-3), numpy (BSD-3) and, optionally, cavalier_contours (MIT/Apache).

  Each is recorded in `docs/adaptive/SOURCES.md` with the date read.
- **Licensing:** the core is MIT like the app. Third-party notices are
  bundled in the exe and the Debian install.
- **Patents:** algorithms aren't covered by copyright, but commercial
  adaptive and dynamic-milling products hold method patents. Some of the
  early ones are likely expired by now, but not all. This is a personal
  shop tool, not a product for sale, so the practical risk is low. Still,
  we design from first principles, and we write down where each idea came
  from. This is not legal advice. If the app is ever distributed
  commercially, it should get a proper review.

## Rough effort

Measured in Claude work sessions of a few hours each, plus Jacob's review.

| Phase | Scope | Size | Effort |
|---|---|---|---|
| 1 | Python D2 engine, checker, `adaptive` strategy, fields, tests on fixtures (square, L-shape, island, open side, stock) | ~1,500 to 2,000 lines | 1 to 2 sessions |
| 1b | Relief pass (A) for leftovers, tuning of links | ~400 lines | 0.5 session |
| 2 | C++ walker, pybind11 module, Windows and Debian wheels in CI, parity tests, PyInstaller wiring | ~1,200 lines C++ + build | 1 to 2 sessions; the main risk is CI |
| 3 | Tuning on the real 3040: feeds, engagement targets, chip load | n/a | after commissioning |

A person working alone would need about 2 to 4 weeks for phases 1 and 2.

## Sources (ideas only)

- G. Elber, E. Cohen, S. Drake, "MATHSM: medial axis transform toward high
  speed machining of pockets", *Computer-Aided Design* 37 (2005).
  https://gershon.cs.technion.ac.il/papers/hsm.pdf
- M. Bieterman, D. Sandstrom, "A curvilinear tool-path method for pocket
  machining", *J. Manuf. Sci. Eng.* (2003). Overview:
  https://mmsonline.com/articles/curvilinear-tool-paths-for-pocket-machining
- M. Abrahamsen, "Spiral toolpaths for high-speed machining of 2D pockets
  with or without islands" (2014). https://arxiv.org/abs/1412.5034
- Clipper2 (BSL-1.0); pyclipr, Clipper2 Python bindings (BSL-1.0):
  https://pypi.org/project/pyclipr/
- cavalier_contours (MIT/Apache-2.0):
  https://github.com/jbuckmccready/cavalier_contours
- pybind11 build guide: https://pybind11.readthedocs.io/en/stable/compiling.html;
  scikit-build-core: https://scikit-build-core.readthedocs.io/

## Decision asked

1. **Recommended:** D2 walker. Phase 1 is a Python reference. Phase 2 is
   the C++ core with pybind11, wheels for Windows and Debian.
2. D2 walker written in C++ from the start, with no Python reference engine.
   Faster at the end, slower to tune, and no oracle for testing.
3. Offset rings with hotspot relief only (approach A), in Python. Fast to
   build, but not truly adaptive.
4. Keep adaptive deferred until the machine is commissioned.

## Phase 1 as built (2026-12-17)

- **Modules.** `geometry/adaptive/` holds `raster.py` (bitmap),
  `walker.py` (reference walker), `fit.py` (lines/arcs) and `check.py`
  (independent check). `__init__.py` is the facade and caches results.
  Pockets get a **Clearing** choice (offset or adaptive), **Adaptive load**,
  **Engagement limit** and **Adaptive arc fit tolerance**.
- **Walker details found while tuning.**
  - Cell size is D/80.
  - Each step uses a ±35° fan. A ±75° fan is a fallback for sliding along a
    wall.
  - Between the target and the limit, pushing on is preferred to turning
    away.
  - Steps that cut nothing are held back and dropped if no material follows.
    They are never stamped, so the bitmap stays honest.
  - The first step of a pass may take any heading.
  - These rules took a 3 in square from 544 passes and 83 lifts to 81 passes
    and 2 lifts.
- **Laps.** Laps follow the tool-centre boundary pulled in by the fit
  tolerance, so a fitted arc never passes the wall allowance. They are
  checked as radial depth (finishing-like). The walker passes are checked
  as engagement angle.
- **Checks.** The check runs on a second bitmap with different cells. An
  error is raised if the measured maximum is more than 5° over the limit,
  or if a stay-down link meets material.
- **Measured** (1/4 in tool, 10% load: target 37°, limit 55°):

  | Pocket | Time | Max engagement | Passes | Lifts |
  |---|---|---|---|---|
  | 3 in square | ~6 s | 48° | 81 | 2 |
  | 3 in square, centred island | ~6 s | 51° | 157 | 8 |
  | L | 3 s | 57° (one sample) | 144 | 5 |
  | 0.4 in slot | 0.8 s | 45° | trochoid-like arcs with return links | |
  | 8 × 6 in | 38 s | 48° | | |

  The 8 × 6 in time is the case for the C++ core.
- **Not yet** (still true after phase 2, apart from the speed; stock and
  rest were added on 2026-12-20, see "Open sides and rest" below):
  - a busy indicator while the GUI recalculates.

## Phase 2 as built (2026-12-17)

- **Package.** `native/` builds `convmill_adaptive_core` with pybind11 and
  scikit-build-core (C++17). It holds three ports:
  - `walker.cpp` ports `walker.py`.
  - `check.cpp` ports `check.py`, with its own bitmap code shared with
    nothing.
  - `fit.cpp` ports `fit.py`.

  The facade uses the core when it imports, otherwise the Python engine. The
  INFO finding names the engine. `ENGINE` forces one, for tests.
- **Parity.** `tests/test_adaptive_native.py` checks that both engines give
  the same passes, links and pass ends, the same lap depth and leftover
  area, and check results within one rim sample. Fitted segment counts may
  differ by 2 at most, from floating-point ties.
- **Engagement fixes found by the tests:**
  - The walker reads engagement at a step's middle as well as its end, and
    stamps both. This catches sharp turns.
  - It keeps one rim sample (3.75°) under the limit, so the independent
    check (other cells, finer rim) still reads under the limit.
- **Speed** (1/4 in tool, 10% load):

  | Pocket | Python | C++ |
  |---|---|---|
  | 3 in square | 9.4 s | 1.1 s |
  | 3 in square, island | 8.6 s | 1.1 s |
  | L | 4.9 s | 0.7 s |
  | 8 × 6 in | n/a | 4.5 s (about 3.4 s of it is the walker's pass-start search, the next thing to speed up) |
- **Packaging:**
  - **CI:** the Linux job runs the tests without the core, then builds it
    and runs the adaptive and parity tests again. The Windows job builds it
    with MSVC before PyInstaller (hidden import `convmill_adaptive_core`).
  - **Debian (Jacob, 2026-12-17 17:17Z):** the CI-built wheel is the normal
    route. CI job `linux-core` builds manylinux_2_28 wheels for cp313 (mill)
    and cp311 (lathe), tests the cp313 one with the app, and uploads them as
    `convmill-adaptive-core-linux`. `install.sh` installs the matching wheel
    from next to itself or `native/wheels/`. It builds on the PC only as a
    fallback.
  - **doctor:** `convmill doctor` reports the core.

## Open sides and rest (2026-12-20)

- **Stock.** When the job's stock is set up (Setup > Simulate material:
  block, cylinder or outline), the walker's material is the pocket
  intersected with the stock. Nothing outside the stock is cut. Where the
  pocket runs past the stock edge (drawn at least one tool diameter past
  it), passes start straight down in the air beside the stock instead of
  by helix. The tool never leaves the drawn pocket: draw the boundary past
  the stock to get an open side. Vise jaws next to the stock are the
  operator's to keep out of the drawn area.
- Stock is ignored (closed pocket, as before) on a repeated pattern, and
  when the toolpath cuts below the stock bottom (outside the stock is then
  table or spoilboard, not air). Both say so in an INFO finding.
- **Rest.** `rest_from` now works with adaptive. The floor the previous,
  larger tool cleared (the offset strategy's rule) counts as air. Passes
  start on it, and only the corners it left are cut.
- **Pass starts.** The facade finds centres clear of every standing wall
  with material just past the rim, and moves each one up to the material.
  Both engines take them (`walk(..., starts, keep_side)`, core 0.2.0). An
  older core is not used, and `convmill doctor` warns.
- **Keeping the cutting side.** Entered from the air, the walker happily
  followed a face the wrong way round. A boss band came out 86%
  conventional. With stock or rest, a step whose engagement is at least
  half the target must have the material on the cut side
  (`SIDE_MIN = 0.5`). The boss band is now over 90% climb. Closed pockets
  don't use the rule: they spiral out from the seed and already keep their
  side, and the rule cost them up to 36% more path.
- **Laps.** With stock or rest, the boundary clean-up only runs where a
  wall still stands, plus one tool radius at each end. Rest laps are short
  corner runs, and the air edge of a boss band is not lapped.
- **Measured** (1/4 in tool, 12% load, Python engine / C++):

  | Case | Passes | Path | Seeds |
  |---|---|---|---|
  | 1.3 x 1 in pocket, 0.5 in off a 2 in block, closed | 33 | 29.9 in | 1 helix |
  | same, stock-aware | 46 | 28.3 in | none, climb kept |
  | boss band round a 1.4 in boss on a 2 in block | 11 | 50.8 in | none |
  | 1/4 in rest after 1/2 in, 1.5 x 1 in | 24 | 3.2 in | none |

## Smoothing before the fit (2026-12-20)

- The walker's heading search leaves a step-to-step jitter well under a
  cell. Fitted at 0.0005 in, that came out as about 21 to 25 G2/G3/G1 per
  inch, with arcs flipping direction, which is hard on LinuxCNC's blending.
- Each pass gets four relaxation rounds before the fit. A point moves at
  most 0.3 cell (about 0.001 in with a 1/4 in tool), only to an allowed
  centre, and the movement fades out over the last 12 points at each end.
  Laps are not smoothed.
- Result: 10 to 17 segments per inch, and about 30% less turning per inch.
  Engagement is unchanged.
- The independent check measures the smoothed path. If smoothing would
  push the maximum over the limit, the passes are refitted as walked. A
  stay-down link that now meets a sliver (the check reports each link,
  core 0.3.0) becomes a lift.

## Links inside the toolpath (Jacob, 2026-12-20)

- Stay-down links run at the cutting feed, up to **Max stay-down link**
  (blank = 4 x the tool diameter, 0 = always hop).
- A longer link **hops**. The tool rises by **Link lift** (default 0.005
  in), separate from Feed start and Retract Z. It rapids across, then feeds
  back down at the plunge feed. A rapid at cutting Z would drag across the
  cleared floor like a spring pass.
- The hop runs clear of the thin band at the walls that the laps cut last.
  The clearance is that band plus 0.002 in plus two cells of the material
  simulation, so the rapid-through-stock check never trips on a hop. An end
  near a wall first feeds straight in to that zone, and the far end feeds
  back out, each at most the max link. If no straight hop fits, the link
  stays a light cut at feed.
- Links that would pass through uncut material are lifted to the usual
  height above the previous level, as before.
