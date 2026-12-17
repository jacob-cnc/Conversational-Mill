# Claude review of Conversational Mill 0.1

**Verdict: ready with changes.** The architecture is sound: a separate CAM process, a headless core, the mill GUI as the only machine client, JSON as the source of truth and one post with an interpreted-bytes review. Four findings should be settled before P1 starts. None of them reverses the standalone decision.

Compared commits:

- Conversational-Mill `1521fc1` (architecture, plan, topic docs, review brief)
- Mach3-to-LinuxCNC `main` at `cb1d7ab` (CAM research, backend matrix)
- Mill GUI `claude/mill-gui-foundation` at `1633f1f` (same as the inspected baseline). Checked `machine/program_subset.py`, `gui/program_gate.py`, `gui/edit/edit_tab.py`, `machine/live_backend.py`, `machine/interface.py`, `machine/tool_shape.py`, `machine/gcode_sim.py`.

Review only. No code, no machine changes.

## Blocking findings

### B1 · Tool definitions must be allowed to drive motion (A7, R4, P4)

**Evidence.** A7 says type dropdowns and tagged comments "cannot change motion". Jacob decided at 2026-12-16 23:55Z that tool definitions are explicit fields. `1633f1f` implements this: `machine/tool_shape.py` writes a fixed tag at the start of the LinuxCNC comment, for example `[BULL CR=0.0300 FL=0.7500 N=4] 3/8 carbide`, validated on Save. The available types are flat, ball, bull, V-bit, spot, drill, face and tap. There is no thread mill or chamfer mill type.

**Job that exposes it.** An M8x1.25 internal thread with a single-form thread mill. The planner needs the cutter's thread form, pitch range, tooth length and reach. A 90° chamfer needs the included angle and tip diameter. Under A7 the operator retypes these in every operation, and a retyped value can disagree with the tool in the spindle without anything noticing.

**Operator consequence.** Repeated entry of values that already sit in the tool table, and a class of silent mismatches.

**Smallest revision.** Make the tool tag a versioned record in the shared contract, owned by the mill's tool editor. CAM may use a field for motion only when the tool is **explicitly tagged**, never when the type was guessed from keywords. Show the resolved value in the operation, and invalidate dependent results when it changes, just like diameter. An operation-local override stays available and is flagged. Add `thread` (form, pitch or pitch range, tooth length, single or multi-form) and `chamfer` (angle, tip diameter) types in the mill repo before P4.

### B2 · First output must pass today's SIM gate (A6, R4, P1c, P2)

**Evidence.** `program_subset.py` at `1633f1f` rejects more than the brief lists. Beyond G55–G59.3, helices, multi-turn arcs and cycles, it also rejects **M0 and M1** (pauses and optional stops are not in `ALLOWED_M`), **G4 dwell** outside a restart preamble, R-format arcs, cutter compensation and anything else outside the whitelist. A5 lists pauses and optional stops as first-release events, and spot drilling and chip breaking normally dwell.

**Job that exposes it.** The P2 bracket, programmed with a helical ramp into the pocket and an inspection pause. It fails the SIM check, so it can never be Started in SIM, and P2's exit criteria can't be met through the real gate.

**Smallest revision.** Have the P2 post emit only the current subset: linear or zigzag ramp entry, expanded drilling, G54 only, no pauses. Then extend the subset in the mill repo in this order, each with SIM tests: single-turn helices (Z on G2/G3, which unlocks helical entry, helical interpolation and thread milling), M0/M1, G4, then G55–G59.3. The CAM repo runs a vendored copy of `program_subset.scan` over every example job's posted output, so drift between the two repos fails a test instead of surfacing at the machine.

### B3 · No native canned cycles in the first release (A6, P1c, P4)

**Evidence.** A6 requires native cycles to behave the same across post, interpreter, preview, validation and restart. Today none of the three mill-side pieces accepts them (subset rejects R/Q/L and G80-series cycles, guided resume has no cycle state, and the Edit preview draws G0/G1/G2/G3).

**Operator consequence.** Supporting G81/G82/G83/G73 natively means cycle-aware restart (resuming mid-peck), cycle preview and subset rules, for no visible benefit in a CAM-generated program. Expanded pecks read clearly with the agreed comment style.

**Smallest revision.** Expanded drilling only for the first release. Native cycles become a post preference added later, behind the same equivalence test. This removes most of P1c and leaves the thread helix as the single essential gap.

### B4 · Runtime dependencies are not pinned (A2, P1a, P6)

**Evidence.** Jacob requires mill runtime dependencies to match the lathe project (Industry-CAM-Engine): Python 3.11, PyQt5 5.15.9, pyqtgraph 0.14.0, numpy 2.4.5, as pinned in the mill's `runtime/` profiles. The architecture doesn't mention this. "The two applications can ship together" implies one environment. The backend matrix links Qt 6 docs for local sockets, and candidate libraries add Clipper2 with USINGZ, Shapely and GEOS, a DXF reader, a C++20 extension and bundled fonts. Note that `pyclipper` wraps Clipper 1, not Clipper2.

**Smallest revision.** P1a starts with a runtime profile entry: every new package with a pinned version, cp311 wheels for Windows x64 and Debian bookworm, licence, and a check that the lathe environment still resolves. PyQt5 only. A dependency without a cp311 wheel for both platforms is deferred along with the feature that needs it.

## Recommended changes

**C1 · Connection (R1, A8).** Use the standard library's `multiprocessing.connection` (Unix socket on Linux, named pipe on Windows) with an auth key in a user-only file under the runtime directory, and JSON messages. Avoid `QLocalSocket`, so the CLI and headless tests use the same channel. Message set: `hello` (contract version), `snapshot`, `request_snapshot`, `open_for_review` (path, digest, job revision, target), `review_result` (accepted digest, or a rejection with a reason), `focus`. Single-instance "focus the existing workspace" uses the same channel. The mill builds the snapshot from fields it already has in `MachineSnapshot` (mode, session, units, tools with their tags, offsets, freshness, tool-source warning).

**C2 · Contract home (R1).** Put the shared records in this repo as a small pure-Python package (stdlib dataclasses plus JSON Schema, no Qt or numpy). The mill vendors a pinned copy and has a test that checks the version. A pip dependency between the two repos would couple their release cycles and their PyInstaller builds.

**C3 · Smaller first demonstration (P2).** P2 currently includes profile management, recovery, approval-aware validation, full preview, CLI parity and Send to Edit. Proposed P2 slice: rectangular and circular pocket, expanded drilling, outside profile, G54 only, the protected 3040 profile and post, GUI and CLI generate, Send to Edit through the real `EditTab._request_open` guard, and the output passing the real SIM gate. Move custom profile create/duplicate/import, ten-save history and crash recovery to P3. Keep schema version and migration in P1a, because they cost little at the start and a lot later.

**C4 · Safe restart points (A6, P4).** The mill's guided resume lets the operator pick any line. Restarting in the middle of a thread helix or a multi-pass ramp is unsafe. The generated revision's line map already knows where operations and passes start. Export those as restart-safe lines in the revision record. The mill's Run-from-line then offers them first for CAM programs and warns on any other line. This is the most useful component to share and needs a small mill-side change.

**C5 · Screen and widgets (A1, A2).** Pin the workspace to the mill's 1920x1080 at 96 DPI and reuse its "every tab fits" test. Reuse from the mill: `unit_state` and `LengthEntry` (units and entry rules already match A5), the pyqtgraph plot and isometric viewers, the G-code editor widgets, theme and fonts, and `tool_shape`. Copy them with a provenance note first and extract a shared package only after both sides stop changing them.

**C6 · Load on the controller PC (A1, P5, P6).** CAM will run on the LinuxCNC PC. Launch it from the mill with a lower priority and a CPU mask that excludes the real-time isolated cores (see the mill repo's `commissioning/pc/rt-tuning.md` on `main`), and cap worker processes. Add a P6 check: latency histogram and GUI poll age while CAM runs adaptive or stock simulation.

**C7 · Interpreting posted bytes (A6).** On Linux reuse `machine/program_check.py` (the real LinuxCNC interpreter). On Windows there's no interpreter, so use `machine/gcode_sim.py` and say so in the finding's coverage. A Windows-only result never counts as interpreter-verified.

**C8 · Adaptive and rest (R7, P1d).** Agree with keeping them independent. Add the Windows MSVC build of the C++20 pair plus PyInstaller bundling to the P1d exit. If both platforms don't build cleanly in P1d, defer adaptive past the first release instead of carrying it through P5.

## Positions on R1–R8

| ID | Position |
| --- | --- |
| R1 | Agree, with C1 and C2. The snapshot also carries the tool tag record (B1) |
| R2 | Agree. Headless generate also requires an explicit target profile and refuses when any approval is unresolved, returning the findings |
| R3 | Agree. Key staleness on the post version, profile revision and the digest of the tool fields each operation actually uses, so an unrelated tool edit doesn't invalidate everything |
| R4 | Covered by B2 and B3. First release: single-turn helices, 60° UN and ISO internal and external threads, single-form cutters, right-hand threads by climb milling direction. No spindle reversal needed, which suits the forward-only spindle check |
| R5 | Agree. The shared plane is a minimum for transfers between operations and placements. A local retract may be lower only inside one operation's own feature boundary |
| R6 | Agree. Serials are bound at full Generate, stored in the generated revision and never consumed by preview |
| R7 | Covered by C8 |
| R8 | Agree. Key recovery data on a project UUID stored in the JSON, with Save As issuing a new UUID, so a copied file doesn't share history with its source |

## Questions for Jacob

1. **B1.** Should explicit tool fields (thread form, chamfer angle, corner radius) drive toolpaths when the tool is tagged? Recommended: yes.
2. **B3.** Expanded drilling only for the first release, native cycles later? Recommended: yes.
3. **C3.** Smaller P2 demo with profile management and history moved to P3? Recommended: yes.
4. **B4.** Ship CAM in the same pinned Python environment as the mill GUI? Recommended: yes, one installer and one environment matched to the lathe.

## Overlap to avoid

- The mill's Edit preview and CAM's simulation shouldn't become two G-code interpreters. CAM simulates its own move list. Posted-byte checks use the mill's `program_check` and `gcode_sim`.
- The tool editor stays in the mill. CAM only reads tags and requests reassignment.
- Subset changes for B2 are mill-repo work with mill SIM tests. They aren't CAM work.
