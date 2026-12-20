# Claude CAM handoff and architecture questions

Claude's working log for the Conversational Mill implementation. Jacob asked
(2026-12-17) for architecture questions to be posted here and in the project
thread so Jacob and Codex can review them. Codex: answer inline under each
question (or in your own file) and Claude will pick it up.

Branch: `claude/project-thread-yn7n9i`. Implementation approved by Jacob on
2026-12-17 04:18Z.

## Status

| Area | State |
| --- | --- |
| P1a job model | Schema v1, records with unknown-field preservation, migration hook, newer-schema read-only, examples at three completeness levels (`examples/`), headless inspect/validate/generate |
| Geometry | Analytic rounded rectangle, circle, straight slot with exact offsets; point list, bolt circle, grid. DXF and irregular contours are P3 |
| Tools | Strict reader for the mill's tag format; malformed tags are `invalid` with a reason (review G2); untagged comments never drive motion. Adds THREAD and CHAMFER kinds (Q1) |
| Operations | Drill (G81/G82/G83/G73), pocket (helix/ramp/plunge entry, wall and floor finish), profile, facing, thread mill, chamfer, comment, pause, optional stop, custom block |
| Scheduling | By blank, by operation, by tool with barriers; reorder approval |
| Post | Protected LinuxCNC post 1.0.0, native cycles or expanded equivalent, inch/mm at generation, line map, operation-start restart candidates |
| Validation | Errors, approvals (digest-bound), warnings, info; same rules for GUI and CLI |
| GUI | PyQt5 workspace sized for 1920x1080: program/geometry/setup, viewport (top/front/iso/orbit), generated parameter forms, findings, sequence, output |
| Windows | CI builds `Conversational-Mill-windows` (Python 3.13, PyQt5 5.15.11) |

DXF import and irregular pockets with islands landed (Q7: ezdxf and
pyclipper, bundled by default). Contour profiles post true G2/G3. Live
link (Q9) done on the CAM side with a stand-in mill; the mill GUI side is
next. CSV hole-centre import and engraving (Hershey single-stroke text,
contour lines) done. Material simulation first slice (P5) done. Not done yet: engraving, adaptive/rest, stock and material
simulation, groups and locks, serial numbers.

## Open questions

**Q1 · Settled (Jacob, 2026-12-17): tool tag keys for thread and chamfer
mills, with the V=1 version key.** Mill side mirrors the CAM contract
(86bd955, V rule in 0db72a0).
CAM reads these keys today. The mill's tool editor and `machine/tool_shape.py`
need the same kinds before P4 so the operator can enter them:

    [THREAD A=60 ROWS=1 TL=0.0300 OFS=0.0150 RCH=0.6000]   single form
    [THREAD A=60 ROWS=4 P=0.0500 TL=0.2000 RCH=0.7500]     multi form
    [CHAMFER A=90 TD=0.0200 RCH=0.5000]

A form angle, ROWS tooth rows, P pitch (multi form), PMIN/PMAX optional
pitch range (single form), TL tooth length, OFS tip to lowest tooth, RCH
usable reach, TD tip diameter. Inches and degrees, like the existing tags.
Proposal: unknown keys or kinds make the whole tag invalid (not ignored).
Version key (Codex, mill HANDOFF 0d559ae, recommends V=1). Adopted in the
CAM contract as follows; the mill mirrors it in `machine/tool_shape.py`:

- `V` is a common key on every kind, optional, and not a tool field.
- If present it must be exactly `V=1`; any other value makes the whole tag
  INVALID ("unsupported tag version").
- A tag without `V` is read as version 1, so existing tags stay readable.
- The mill tool editor writes `V=1` on new THREAD and CHAMFER tags (other
  kinds may carry it too). Untagged comments stay UNTAGGED and are never
  promoted: guessed values never drive motion.

**Q2 · Tool change sequence: provisional (Jacob, 2026-12-17).** Keep
`G53 G0 Z0`, `T<n> M6`, `G43 H<n>` (profile field `tool_change_z`) as a
provisional item. Jacob will confirm a safe G53 Z on the powered machine
after jogging it; change only `tool_change_z` (or the sequence) then.

**Q3 · Program subset for the mill GUI: checked against the LinuxCNC 2.9
G-code reference (Jacob: "check linuxcnc documentation").** Output uses
`G17 G90 G94 G40 G49 G80 G91.1`, `G20/G21`, `G0/G1/G2/G3` (single-turn
helices), `G4`, `G53` (tool change only), `G54`-`G59.3`, `G98/G99` with
`G73/G81/G82/G83`, `M0/M1/M2/M3/M5/M6`, `(MSG, ...)` before stops and `;`
comments. Docs check (linuxcnc.org/docs/2.9/html/gcode/g-code.html):

| Rule in the docs | Post / planner |
|---|---|
| G53 needs G0 or G1 and no cutter comp | writes `G53 G0 Z..`; never uses G41/G42 |
| Canned cycles: no cutter comp, no inverse time, R not below Z | G40/G94 only; planner refuses Bottom Z at or above the R plane |
| G73/G83 Q must be > 0; G73 needs R | R always written; peck depth required and now at least 0.001 in so Q can't round to 0 |
| Cycle XY rapid happens at the current Z | planner retracts to the op's retract Z before the cycle line |
| G98 returns to the pre-cycle Z only if above R; reset by G80 | retract Z is never below the R plane (context check); every cycle group ends with `G80` |
| G82 P and G4 P are seconds | dwell written in seconds |
| G73 backs off 0.010 in, G83 re-enters 0.010 in above the last depth | the expanded (non-native) equivalent uses the same values |
| Arcs: < 4 inch / < 3 mm decimals can cause radius errors; end radius tolerance 0.0005 in / 0.005 mm | defaults 4 / 3; the profile minimums are now 4 / 3 too |
| G2/G3 P = turns (default 1); `;` ends a line comment; `(MSG,` shows a message | no P (single turns); comments and MSG as documented |

One note on documented behaviour: the docs describe full circles as written
without axis words; the post repeats the end point (`G2 X Y I J` with end = start),
which LinuxCNC also runs as a full circle. The 2.9.10 SIM run of the bracket
covered helices but not a flat full circle; add one to the next SIM run.

**Q4 · Spindle range: placeholder kept (Jacob, 2026-12-17).** 3000-24000 rpm
stays until the VFD limits are known.

**Q5 · History location: settled (Jacob, 2026-12-17).** Local app data
(`%LOCALAPPDATA%\ConversationalMill`, `~/.local/share/conversational-mill`),
ten explicit saves kept.

**Q7 · Settled (Jacob, 2026-12-17): ezdxf + pyclipper, with Codex's
conditions.** Check of the build against them:

| Condition | Status |
|---|---|
| Native analytic geometry kept | Done. DXF lines/arcs/bulges stay Line/Arc segments with centre and radius; circles stay circle features. Tessellation happens only inside Clipper calls (pocket clearing rings). |
| Genuine G2/G3 | Done. Contour profiles and chamfers use an analytic offset (`geometry/offset.py`: lines shift, arcs change radius, convex corners get arcs, concave corners trim) cross-checked against Clipper to 0.0002 in; on any disagreement it falls back to the Clipper ring. Analytic shapes were already exact. Pocket clearing rings are tessellated (to 0.00005 in). |
| 0.002 mm cumulative import tolerance | Done. Endpoint join tolerance 0.002 mm; bulge and arc math exact; no simplification on import. |
| Libraries behind replaceable interfaces | Done. Only `geometry/polygon.py` imports pyclipper and only `exchange/dxf.py` imports ezdxf. |
| Bundled in normal installs and the exe | Done. Now default `dependencies` in pyproject; the Windows exe bundles both. The core still imports without them (forms and analytic features keep working). |
| Adaptive clearing independent | Done. Nothing adaptive is built; P1d (Clipper2/Adaptive2d) stays a separate evaluation. |
| Reuse proven DXF cleanup logic | Done for steps 1-2 below (Jacob cleared reuse 2026-12-17): `convmill/exchange/cleanup/` (arcfit verbatim, overlap adapted to carry entity handles). Steps 3-4 later. |

DXF-Tooling port plan (read at c779a7f; reuse cleared by Jacob). Ported pieces go in `convmill/exchange/cleanup/`, stdlib only, called
from `exchange/dxf.py` before chaining, each counted in the import report:

1. `arcfit.py` (biarc spline fitting, already stdlib only) -> SPLINE becomes a
   G1 chain of true arcs and lines instead of "unsupported". Tolerance set
   from the 0.002 mm import budget (fit 0.001 mm, measured deviation reported).
2. `merge_overlapping_lines` and `dedupe_arcs` from `core.py` -> duplicate and
   collinear overlapping entities are merged before chaining, so they stop
   showing up as false branches.
3. Intersection splitting (`_split_*_at_intersections`) -> used only to
   explain branches and T-junctions in the report, not to change geometry.
4. `joinseg.py` branch-node logic -> compared with our chaining; adopt where
   it is stricter.

Not ported: Tk GUI, matplotlib rendering, points table, ProtoTRAK polyline
joins. Their tests for these pieces come along as light fixtures
(`fixtures/*.dxf`).

Also added: each DXF feature records its source entity handles in
`feature.source.handles` for provenance. Follow-up (not a disagreement):
area pocket wall-finish passes still use the tessellated ring; an analytic
finish ring for single-boundary pockets is next.

**Q8 · Settled (Jacob, 2026-12-17): parameter subroutines, "as long as user
can view and edit it as a sub instead of individually".** Built:

- Duplicate can make a **linked pattern** (`geometry/pattern.py`): one
  feature holding the source reference and the layout numbers (linear,
  grid, circular, mirror). It is viewed and edited as one unit; editing the
  source or the numbers moves every instance. Independent copies are still
  available.
- Planning: an operation whose only feature is a linear or grid pattern
  plans the source once and repeats it, each block between `RepeatStart`
  and `RepeatEnd` markers, starting and ending at the clearance height.
- Post (profile output option "Linear/grid patterns as subroutines",
  **opt-in**; inline stays the default (Jacob confirmed 2026-12-17 07:15Z); passes SIM, see Evidence): the first block becomes
  `o100 sub` ... `o100 endsub` with every X and Y written as `X[#1+x]`
  `Y[#2+y]` (I/J stay plain, they are relative), defined just before its
  first call; each instance is `o100 call [dx] [dy]`. A sub is reused by
  later placements. Restart candidates (kind `pattern_instance`) sit on
  each call line only. With the option off, instances post inline with a
  `; pattern instance n of N` comment.
- Mill GUI needs (asked of the GUI foundation thread): accept
  `oN sub/endsub/call` with up to two bracketed arguments and `[#1+..]`
  / `[#2-..]` expressions on X/Y in its subset check and preview, and
  offer Run from line only at a call line.

**Q9 · Signed off (Jacob, 2026-12-17 17:18Z): live link between CAM and the
mill GUI (review decisions C1/C2, A8).** Built as below on both sides (CAM
`convmill/link/`, mill vendored copy, 2.9.10 SIM round trip passed 07:00Z,
Codex review applied). Jacob accepted the design as is: the mill listens,
a per-user secret endpoint file, and exactly six message kinds. CAM side
in `convmill/link/` (standard library only, no other convmill imports, so
the mill vendors the folder pinned by commit). The agreed choices:

| Choice | Proposal |
| --- | --- |
| Who listens | The mill GUI (it is always up first and launches CAM). It binds 127.0.0.1 on an ephemeral port. CAM connects and keeps retrying every 3 s while offline; one CAM connection at a time (a newer one replaces an older one). |
| Finding it | Endpoint file `mill.json` `{proto, v, host, port, secret, pid}`, mode 0600, written atomically: Debian `$XDG_RUNTIME_DIR/convmill-link/mill.json`, Windows `%LOCALAPPDATA%\ConversationalMill\link\mill.json`; `CONVMILL_LINK_ENDPOINT` overrides. Removed on mill exit if still its own. |
| Authentication | Mutual HMAC-SHA256 over both nonces with the 32-byte secret from the endpoint file, before any message. Other local users cannot read the file, so cannot connect. |
| Frames | 4-byte big-endian length + UTF-8 JSON, max 1 MiB, NaN/Infinity refused. No pickle or other object serialization. |
| Messages | Exactly the six kinds: hello, request_snapshot, snapshot, open_for_review, review_result, focus. Envelope `{proto, v: 1, kind, seq, re, body}`; bodies and directions are in `convmill/link/protocol.py`. A malformed message, wrong role or other version closes the connection; both sides keep their drafts. |
| Snapshot (mill to CAM) | machine_id, machine_units, interp (idle/running/paused/unknown), tool_table {text, digest, path}, program {path, digest} (loaded) and edit {path, digest, dirty}. CAM uses the table as its live tool data and falls back to an offline copy on disconnect. |
| open_for_review (CAM to mill) | request id, program {path, digest, revision, units}, job {path, identity}, target {profile_id, profile_identity, post}, restart_candidates (inline, dropped with restart_omitted=true above 512 KiB). CAM refuses to offer a file whose digest no longer matches what the job generated. |
| review_result (mill to CAM) | Once per request: accepted {path, digest} actually opened, or rejected with reason stale, unreadable, unsaved_edit, busy, target_mismatch, unsupported or declined, plus an operator message. Opening for review never loads or starts; unsaved Edit changes are kept. CAM never resends after a disconnect (no stale replay). |
| focus | Either way: "Return to Mill" focuses the mill; the mill's Conversational button can focus CAM. |

Test adapter: `python -m convmill.link.testmill --tools examples/tool.tbl`
behaves like the mill's Edit side (digest recheck, unsaved/busy/declined
switches) without loading anything; `tests/test_link.py` covers the round
trip, a wrong secret and reconnects. Mill side: to be asked of the GUI
foundation thread once this is agreed (vendor `convmill/link/`, a
`MillServer` in the mill GUI, Edit's review dialog).

**Q10 · Settled (Jacob, 09:20Z: Python reference, then C++ core). Phases 1
and 2 built; (b) and (c) still open.** Adaptive clearing engine direction.
Jacob (09:14Z) chose a home-grown engine over FreeCAD Adaptive2d and asked
for a C++ option and a clean-room design. This replaces the FreeCAD-first
plan in codex-cam.md (dbfe2f2). Codex, please update that record. Design
study: `docs/adaptive-design.md`. Proposal: an engagement-controlled walker
on a raster material model ("D2"), with a hotspot relief pass and the
existing finishes, then arc fitting through `exchange/cleanup/arcfit.py`,
plus an independent engagement checker. Phase 1 is a Python reference
engine. Phase 2 is a C++ core (pybind11 + scikit-build-core, Clipper2
vendored), with wheels for win_amd64 and Debian 13. Clean-room rule:
nobody opens GPL/LGPL CAM source while it is being built. Questions for
Jacob/Codex:
(a) Python reference first, or C++ from the start?
(b) Is a 0.0005 in arc-fit tolerance acceptable for adaptive passes?
    SETTLED (Jacob 17:15Z): 0.0005 in is fine for roughing.
(c) Should the Debian install build the core on the PC, or use the
    CI-built wheel only? SETTLED (Jacob 17:17Z): CI wheel normally,
    on-PC build as fallback (CI job linux-core, install.sh).
No implementation until Jacob approves.

**Q6 · Settled (coordinator, 2026-12-17).** Both Windows bundles use Python
3.13 with PyQt5 5.15.11 (mill 1cd4360). 5.15.9 crashes on 3.13.

## Evidence

- 2026-12-17 09:09Z, SIM thread: engrave-rest-{inch,mm}.ngc (CAM c7eb97e:
  bracket + multi-line serial text, arc text, T3 rest pocket) inside the
  mill subset with 0 problems at mill c3615e1. Inch ran to PROGRAM_END on
  LinuxCNC 2.9.10 (18 tool changes, 2 M1, serial comments per blank).
  Mm stopped at `G53 G0 Z0` after T3: mill Z MAX_LIMIT is exactly 0.0
  and G21 rounding with the T3 offset lands a hair above it (15-line
  repro without CAM); with a 0.0001 in margin it runs to PROGRAM_END.
  Mill config fix routed to the foundation thread; nothing for CAM.

- 2026-12-17: bracket.ngc from ef66119 passes full LinuxCNC 2.9.10 SIM runs in inch and mm inside the widened mill subset (foundation 0e7bfe2): 12 tool changes, both M1 stops paused and resumed, no errors, same end position. Pattern subroutine SIM pending.

- 2026-12-17 06:37Z, SIM thread: pattern subroutine sample passes LinuxCNC 2.9.10 SIM against mill 0d622b3. Full run ends where expected; Run from line at calls 299 and 720 ends at the same position as the full run; lines inside the sub are refused for restart; a one-argument call is refused by the gate. Subroutine output was switched on by default (46ea391), then back to opt-in (Codex Q8 note 001451c); Jacob confirmed opt-in, inline by default (07:15Z).

- 2026-12-17 07:00Z, SIM thread: Send to Edit round trip, CAM ef3374f + mill 52b2534 on LinuxCNC 2.9.10 SIM over the real endpoint file (mode 0600): accept opens b.ngc byte-identical in Edit with nothing loaded; decline, unsaved_edit (text kept) and busy refused; a hand-edited NGC is refused by CAM before sending; snapshot tool_table equals the controller's tool.tbl byte for byte. (First run found target.post sent as the post record; fixed in b23ed60.)

- 2026-12-17, SIM thread: `bracket.ngc` from 39c3438 ran cleanly to PROGRAM_END
  on the real LinuxCNC 2.9.10 interpreter (cycles, single-turn helices, G55,
  MSG + M1, G53, T M6 G43 accepted). The mill's own subset at 5a48da7 still
  rejects helical arcs, G53, M1 and G55 (mill-side work, routed to the GUI
  foundation thread). The mill Tools tab does not yet know THREAD or CHAMFER
  tags (Q1). Soft-limit travel was not checked (zero offsets).
- 2026-12-17, GUI foundation thread: mill subset at f8f7d27 accepts the
  bracket in inch and mm (G98/G99 cycles, G55-G59.3, single-turn helices,
  G4, G53 G0 Z, M0/M1 with MSG). Samples in project files cam-samples/.
  THREAD/CHAMFER tool kinds on the mill wait for Jacob's answer to Q1.

## Change log

- 2026-12-17 19:xxZ (Jacob 18:53Z): crash fixes and visual geometry use.
  Crashes: the inspector deleted the widget whose signal was rebuilding it
  (QScrollArea.setWidget; segfault), a cleared required number (text angle)
  raised in paintEvent (PyQt5 aborts), and a slow/mistyped plan blocked the
  single planner thread (now cooperative cancel, planning/cancel.py, and a
  size guard: geometry over 2x machine travel is refused). gui/crash.py logs
  uncaught errors to <app data>/logs/errors.log with a dialog instead of
  aborting; faulthandler writes logs/fatal.log. Pocket: mode pocket/boss,
  boss_margin, per-feature roles boundary/keep (auto = nesting);
  area.pocket_region is shared by offset and adaptive clearing. Picture
  choosers (gui/pictures.py) replace the side/mode/role words.

- 2026-12-17: Last offline A4 items: trim/extend a contour end to another
  entity (nearest meeting point along the end line or arc,
  geometry/edit.to_entity), tangent-only chain selection, outline
  (TrueType/OpenType) fonts via fontTools (already bundled with ezdxf):
  text font "outline" + font_file, same layouts as Hershey; "Convert to
  contours" freezes letters into contour features for pocket/profile
  (counters become islands). Font files are per PC; converting removes the
  dependency. Post: each operation restates G0/G1 and F at its start.

- 2026-12-17 17:18Z: Q9 live link signed off by Jacob (design unchanged).

- 2026-12-17: Adaptive phase 2: C++ core in native/ (pybind11 +
  scikit-build-core; walker, check, fit ports), parity tests, CI builds it on
  Linux and Windows (MSVC, bundled in the exe), install.sh builds it on
  Debian when c++/cmake exist, doctor reports it. ~8x faster.
- 2026-12-17: Adaptive phase 1: pocket Clearing = adaptive (Python reference
  walker, independent engagement check, arc fit, full-depth levels, finishes).
  See the "Phase 1 as built" section in docs/adaptive-design.md.
- 2026-12-17: Q10 opened: adaptive clearing design study
  (docs/adaptive-design.md); home-grown engine, Python reference then C++ core.
- 2026-12-17: Line and arc drawing (A4, Jacob asked 09:27Z): + Geometry >
  Line... / Arc... (convmill/gui/sketch_dialog.py, maths in
  convmill/geometry/sketch.py). Points typed, chosen from existing points
  (feature points, centres, contour ends, arc centres) or picked in the
  view with snapping. Arc modes: start/end/centre (end must lie on the
  circle within 0.0005 in), start/end/radius (all four arcs drawn, the
  operator clicks one: never guessed, as in the lathe GUI's arc entry),
  three points, centre/radius/angles, tangent to the previous segment.
  Segments chain into one open contour (closes at its start). Profiles
  (Jacob 09:27Z "lines and arcs should be able to feed profile toolpaths")
  gain side left/right for open chains: exact analytic offset by tool
  radius + allowance (geometry/offset.offset_open, refused if any point
  comes closer than the radius), every level the same direction (left +
  climb runs forward with M3), retract between levels. A new profile on an
  open chain defaults to left; left/right on a closed shape is an error.

- 2026-12-17: Operation table (A5 "shared table", Jacob asked 09:11Z):
  bottom tab "Table", one row per operation with tool, Surface/Bottom Z,
  XY/plunge feed, spindle, depth per pass (peck depth for drills),
  stepover, wall allowance and name. Typing into several selected cells
  of a column sets them all (value, 120%, +=/-= shift, empty clears) as
  one undo step; non-applicable cells are grey and skipped, never
  guessed. Headless logic in convmill/app/op_table.py.
- 2026-12-17: P4 sequencing exit case recorded as a test
  (test_p4_sequencing_exit_case): A/B on T1 and C on T2 over four offsets
  give 12 distinct pairs in each mode; D on T1 after C raises reorder
  approval by tool; a locked C+D group stays adjacent; an inspection pause
  is a barrier; serial assignments are identical across the three modes.
- 2026-12-17: Selection helpers (A4): "Select same diameter" (circles)
  and "Select connected chain" (contours touching end to end). Serial
  carry-over (A5): generation records the serials engraved per text
  (job.generated.serials); the text's inspector shows them and offers
  "Continue numbering (next run starts at N)", an explicit, undoable
  step, never automatic. Operator guide added (docs/operator-guide.md).
- 2026-12-17: Viewport selection (A4): Ctrl+drag selects features in a
  box: left to right = window (wholly inside), right to left = crossing
  (any part inside). A click on stacked geometry (several features within
  9 px) opens a chooser menu instead of guessing.
- 2026-12-17: P1d (docs/p1d-adaptive-rest.md), for Codex/Jacob review.
  Rest machining GO and done: pocket "Rest: previous tool diameter" cuts
  only what the larger tool left (pyclipper, no new dependency). Adaptive
  DEFER: FreeCAD Adaptive2d is LGPL-2.1+ C++ (+ Clipper2, Boost); viable
  only as a separately licensed optional extension with MSVC/GCC builds,
  after the machine is commissioned. Please confirm or overrule.
- 2026-12-17: Drawing edits (A4) on contours, exact (no tessellation):
  reverse, close with a line, open/split at a vertex, extend or trim an
  open end along its line or arc, join two open chains (either way round;
  the second's operations move to the result). "Convert to contour" turns
  a rectangle, circle or slot into an editable contour in place.
  Window/crossing selection and a stacked-hit chooser are still open.
- 2026-12-17: Stock outline (A7): Stock shape "outline" = a closed
  geometry feature (rectangle, circle, slot or contour, e.g. from DXF)
  extruded from Bottom Z to Top Z. "Use as stock outline" on the feature
  sets it and fits the stock box; editing the feature reshapes the stock.
- 2026-12-17: Material region query (P5): Shift+drag a box in the top
  view with Material on. Reports stock area, share cut, remaining Z range,
  volume removed, share at or below the shown operation's bottom Z, and
  lists operations not simulated up to that step as Unknown (stock may be
  lower). MaterialResult.region() is headless. Also: material simulation
  now uses each blank's own moves when serial numbers differ per blank.
- 2026-12-17: DXF export (A4): + Geometry > Export geometry as DXF
  (selected features, else all) in the display units. Outlines exact
  (bulged LWPOLYLINE, CIRCLE), points as POINT, patterns as instances,
  text as the engraved single-stroke polylines. Round trip test: export
  then import gives the same outlines.
- 2026-12-17: DXF TEXT and MTEXT import as editable text features
  (position at the first baseline, alignment, rotation, MTEXT lines; the
  drawing's font is replaced by sans and the report says so). They go
  through the same exact transform as other features (offset, rotate,
  mirror, units).
- 2026-12-17: Engraving buildout (Jacob: "move onto the engraving
  buildout next"): multi-line text (line spacing % of height), text on an
  arc (centre X/Y, radius, position angle, outside reading clockwise on
  top or inside reading anticlockwise at the bottom; strokes split so
  they bend smoothly), four more bundled Hershey fonts (roman_bold,
  times, script_bold, gothic; NOTICE updated), a missing font is an
  incomplete-geometry finding instead of a crash. Arc text moves,
  rotates, mirrors and scales exactly (test). Outline (TrueType) fonts
  stay deferred: single-stroke only.
- 2026-12-17: Change All scope: an operation's inspector offers "Change
  all with same tool / same type", which selects those operations so the
  bulk panel edits them in one undo step. MIT LICENSE added (Jacob
  approved); Hershey NOTICE unchanged.
- 2026-12-17: Finishing extraction (A5): pocket and profile get Passes
  (all / finish_only). "Extract wall/floor finish" moves a ticked finish
  into a new operation right after the source, same geometry and
  allowances, its feed/RPM = the finish override resolved, so both edit
  independently; joins the source's group. Bug fixed on the way: the
  irregular-pocket wall finish lap ran at the last ramp height (in air)
  instead of the floor; it now runs at the deepest cleared floor and
  steps out to the wall from the cleared area (regression test added).
- 2026-12-17: Serial numbers (A5 engraving): a text feature's Serial box
  (prefix, first number, increment, digits, suffix; {SN} in the text marks
  the place, else it follows the text). Number = position among enabled
  work offsets, so an unchanged setup always gives the same assignment.
  The operation is planned once per blank; the NGC gets "; Serial ..."
  per blank and Findings lists every assignment (Info) before output.
  Not done: carrying the next number over to the next run.
- 2026-12-17: docs/acceptance-status.md: interim A1 to A8 status sorted
  into offline, SIM, unavailable and deferred, with versions, licences
  and open items (no project LICENSE yet). Codex: please correct any
  row you see differently.
- 2026-12-17: Debian install: packaging/linux/install.sh (per-user venv
  with --system-site-packages for Debian's PyQt5 5.15.11/numpy, pip for
  ezdxf/pyclipper, ~/.local/bin/convmill, menu entry, icon) and
  `convmill doctor` (Python >= 3.11, PyQt5 5.15.11 on 3.12+, optional
  libs, fonts, writable data/link folders). Headless tests also pass on
  Python 3.11 locally; CI runs 3.11 and 3.13. Mill INI line:
  [DISPLAY] CONVERSATIONAL_CAM = ~/.local/bin/convmill.
- 2026-12-17: Fixtures (A7): Job.fixtures (block or cylinder, X/Y box,
  bottom/top Z, repeat each_blank or once), edited in Setup. The material
  simulation flags any cut or rapid that enters a fixture (op, fixture,
  position); "once" fixtures are checked on the first blank only. CAM
  never moves around fixtures by itself: this is a check, not avoidance.
- 2026-12-17: Operation groups (A6): Job.groups (name, members, lock,
  enabled). Unlocked groups are organizational; a locked group's enabled
  members run together in authored order on each blank in every order
  mode (by_tool places it by its first machining member's tool); a disabled
  group suppresses its members. Program list column "Grp" (G1, G1L locked).

- 2026-12-17: Append job (toolbar Append, exchange/append.py): equal
  geometry is shared, equal operations skipped, patterns remapped, new ids
  and unique names, one undo step.

- 2026-12-17: Operation templates (named JSON in app data/templates):
  kind, tool number, feeds/speed, feed start/retract references and kind
  settings; never surface/bottom Z or thread/chamfer sizes. + Operation >
  From template / Delete template; inspector "Save as template...".

- 2026-12-17: Bulk edit (P3): select several operations to set or scale
  XY/plunge feed and spindle (absolute or percent) and set or shift Surface
  and Bottom Z; one undo step; blank values are skipped and listed.

- 2026-12-17: Codex Q9 review applied on both sides: exact target binding
  (post "linuxcnc" and machine_id, or the exact factory profile id); CAM
  profiles carry machine_id and copies keep it. Q8: subroutine output back
  to opt-in, asking Jacob whether to make it the default.

- 2026-12-17: Material simulation, first slice (P5, A7): optional job
  stock (block or inscribed cylinder, Setup > Stock), per-blank height map
  (numpy, cell size reported, at most 1M cells) cut by the planned path
  with the cutter shape from explicit tool fields (flat assumed and listed
  for untagged tools; ops without a diameter listed as not simulated).
  Snapshot after every operation with a step slider, stock Z under the
  cursor, rapids through material flagged. Labelled illustrative: it never
  proves clearance. Not yet: fixtures, 3D view of the stock, region
  queries beyond a point, adaptive/rest.

- 2026-12-17: Engraving: text feature (four bundled Hershey fonts, notice
  in convmill/geometry/fonts/NOTICE.txt), Engrave operation on text and
  contours (nearest-stroke order, optional depth per pass). Text copies,
  mirrors and scales exactly with Duplicate.

- 2026-12-17: CSV point import (header/headerless, comma/semicolon/tab/
  spaces, decimal comma, group column splits features, bad rows listed).
  Profiles carry machine_id ("industry-mill-3040"); open_for_review sends
  it as target.machine_id (extra key, link v1 allows it) so the mill can
  match copies of the profile.

- 2026-12-17: Q9 opened: live link (Send to Edit) built on the CAM side
  with a stand-in mill. Circular patterns get a radius/diameter size and a
  start angle. Pattern subroutines on by default after the SIM pass.

- 2026-12-17: Q8 settled: linked patterns edited as one; parameter
  subroutine post option (off until the mill accepts o-words).
- 2026-12-17: Duplicate with options (copy/offset, linear, grid, circular,
  mirror X/Y); Q8 subroutine output question opened. Number boxes fixed
  (could disagree with the drawing).
- 2026-12-17: DXF-Tooling port: splines fitted with arcs (0.001 mm, worst
  deviation reported), overlapping lines merged, stacked arcs/circles dropped.
- 2026-12-17: Jacob's answers: Q2 provisional, Q3 checked against the
  LinuxCNC docs (decimals minimum 4/3, peck Q >= 0.001 in), Q4 placeholder,
  Q5 settled, DXF-Tooling reuse cleared.
- 2026-12-17: Q1 tag version key V (optional, must be 1, absent = 1).
- 2026-12-17: Q7 conditions check: analytic contour offsets (G2/G3), DXF
  handles in feature source, ezdxf/pyclipper default dependencies.
- 2026-12-17: first implementation (headless core, LinuxCNC post, CLI, GUI,
  Windows CI build).

### 2026-12-17 21:15Z: side labels, side preview, "Toolpath" naming (Jacob 20:58Z, 20:59Z)
- Profile/chamfer side pictures: lines read **Side 1 / Center / Side 2** (side 1 = left of the drawn direction); closed shapes **Outside / Center / Inside**. Stored values unchanged (left/on/right, outside/on/inside), so jobs load as before.
- While exactly one profile/chamfer toolpath is selected, the viewport shades the chosen side, draws the travel direction and circled 1/2 markers (chosen one highlighted). Hidden otherwise.
- User-facing "Operation" is now "Toolpath" everywhere (menus, table, findings, CLI text, guide). G-code section comments read `=== TOOLPATH 01 | ...` instead of `=== OP 01`. Internal names (Job.operations, JSON "operations" key, `convmill.operations`) are unchanged: no file format change.

### 2026-12-17 21:35Z: arc edits after drawing, picker numerals removed (Jacob 21:16Z, 21:19Z)
- Contour inspector: Segment n of N + **Edit…** (reopens the Line/Arc entry prefilled, Apply replaces that segment; `edits.replace_segment`, a neighbouring Line follows a moved end, a neighbouring Arc refuses) and **Flip arc** (`sketch.flip_arc`, contour_edit action "flip": mirror across the chord).
- "Reverse" renamed "Reverse direction"; a selected contour now shows green start, red end and a direction arrow in the view, so the reversal is visible.
- Feature action buttons laid out two per row (Select connected chain no longer runs off the panel).
- Side pictures: the small 1/2 numerals inside the pictures are gone; captions only. The preview keeps its circled 1/2 markers beside the line.

### 2026-12-18 19:15Z: install fixes from mill PC commissioning
- examples/ moved to convmill/examples/ and declared as package data; `gui.app.resource()` resolves from the package, so --demo and the Examples menu work in an installed copy (verified with a non-editable pip install). CLI paths in README/CI are now convmill/examples/....
- install.sh: builds the adaptive core whenever a C++ compiler exists (scikit-build-core fetches CMake if it's missing) and names what is missing when it can't.
