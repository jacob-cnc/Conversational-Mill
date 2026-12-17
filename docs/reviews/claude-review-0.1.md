# Claude review of Conversational Mill 0.1

**Verdict: ready with changes.** The architecture is sound: a separate CAM process, a headless core, the mill GUI as the only machine client, JSON as the source of truth and one post with an interpreted-bytes review. Four findings should be settled before P1 starts. None of them reverses the standalone decision.

## Jacob's disposition (2026-12-17 03:31Z)

| Item | Disposition |
| --- | --- |
| B1 tool fields drive motion | **Agreed** |
| B2 first output inside today's SIM subset | **Rejected.** Expand the SIM check as needed for the CAM scope. B2 is rewritten below as required mill-side work |
| B3 no native canned cycles | **Decided 03:42Z: native cycles.** The post emits G73/G81/G82/G83. The mill-side subset, preview and Run-from-line work under B3, plus the rs274 equivalence test, become required P1c items |
| B4 pinned runtime | **Decided 03:37Z: Debian 13 on both PCs, mill first.** Mill commissions on Debian 13, Python 3.13, LinuxCNC 2.9.10, PyQt5. The lathe follows later from a rollback disk image. CAM targets Python 3.13 and still runs on 3.11 until the lathe moves |
| C3 smaller P2 demo | **Rejected.** P2 keeps its full scope. C3 is withdrawn |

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

### B2 · Mill-side SIM work the CAM scope requires (A6, R4, P1c) · revised

**Evidence.** `program_subset.py` at `1633f1f` rejects more than the brief lists. Beyond G55–G59.3, helices, multi-turn arcs and cycles, it also rejects **M0 and M1** (pauses and optional stops are not in `ALLOWED_M`), **G4 dwell** outside a restart preamble, R-format arcs and cutter compensation. A5 lists pauses and optional stops as first-release events, and spot drilling and chip breaking normally dwell.

**Disposition.** Jacob: expand the SIM check as needed for the new scope. The P2 post is not restricted to today's subset.

**Revision.** P1c becomes a concrete mill-repo work list, each item with SIM tests against real LinuxCNC: single-turn helices (Z on G2/G3: helical entry, helical interpolation, thread milling), M0/M1, G4, G55–G59.3, and G73/G81/G82/G83 canned cycles (B3). Items needed by the P2 bracket land before the P2 exit. The CAM repo runs a vendored copy of `program_subset.scan` over every example job's posted output, so drift between the two repos fails a test instead of surfacing at the machine.

### B3 · Native canned cycles: what the mill needs (A6, P1c, P4) · decided: native

**The question.** Can the mill GUI handle LinuxCNC canned cycles? LinuxCNC itself can. The SIM check's interpreter step (`machine/program_check.py`) runs the real `rs274` interpreter, which accepts G73/G81/G82/G83 and expands them into canonical moves. Three pieces of our own mill code can't handle them yet:

| Piece | Today at `1633f1f` | Work to support cycles |
| --- | --- | --- |
| Subset scan (`program_subset.py`) | Rejects G73/G8x, R, Q, L, and P outside a restart preamble | Small. Allow G73/G81/G82/G83, G98/G99, R, Q, P (G82 dwell) in absolute mode. Keep L repeats and G91 cycles out |
| Preview and backplot (`gcode_sim.py`, used by Edit and Run, and by the Windows offline mock) | Draws G0–G3 and helices (Z is already interpolated along arcs). Reports G73/G8x as unsupported and draws no drilling moves for them | Medium. Expand each cycle into its retract, rapid-to-R, feed and peck moves following G98/G99 and the modal R/Q/P. Estimate: about 150 lines plus tests |
| Run from line (`resume.py`) | Refuses when a cycle is active at the chosen line | Medium. Restore the cycle's modal state in the preamble so the program can restart at any hole. A restart mid-peck is not possible (one line is the whole hole), so the unit is the hole |

**Equivalence test.** In SIM, compare our `gcode_sim` expansion with `rs274`'s canonical output for every cycle, both units, G98 and G99. That proves the preview matches LinuxCNC rather than our reading of the manual.

**Tradeoff.** Native cycles give short, readable programs that an operator can adjust at the machine, such as changing Q. Expanded drilling avoids the three rows above. Both are workable. Native cycles are about one focused mill-side change set plus the equivalence test. My earlier reservation was the cost of those three pieces, not a LinuxCNC limitation.

### B4 · Runtime stack (A2, P1a, P6) · decided: option 1

**Evidence.** The mill's `runtime/` agreement matches the lathe: Debian 12, `/usr/bin/python3` 3.11.2, LinuxCNC 2.9.6 with its own `linuxcnc` and `hal` modules, Debian PyQt5 5.15.9, NumPy 2.4.5, PyQtGraph 0.14.0. The lathe's constraint list already pins Shapely 2.1.2 and ezdxf 1.4.4, which CAM can use. The architecture doesn't mention runtime pins. The backend matrix links Qt 6 docs for local sockets, and `pyclipper` wraps Clipper 1, not Clipper2.

**Where the lag comes from.** Python 3.11 is the Debian 12 system Python, and LinuxCNC's `linuxcnc` and `hal` modules are built against it. The GUI must use the same interpreter as those modules, so the Python version follows the OS and LinuxCNC packages, not a choice of ours.

**Options for Jacob.**

1. **Upgrade both PCs to Debian 13.** Debian 13 ships Python 3.13, Qt 5.15.15 and Qt 6.8. LinuxCNC 2.9.10 (July 2026) has Debian 13 packages. PyQt5 can stay, so the GUIs need no Qt port. Pros: current OS security support, LinuxCNC fixes since 2.9.6, newer Python for CAM. Cons: the lathe is in production and has to be recommissioned (RT kernel, latency test, its own GUI and tests), and its heavier pins (cadquery-ocp, build123d, vtk) need checking for Python 3.13 builds.
2. **Stay on Debian 12 for now.** Lowest risk. Write CAM for Python 3.11+ and test on 3.13 too, so a later upgrade costs nothing.
3. **Port to PyQt6.** Largest job across both GUIs, and not needed while Debian 13 still ships Qt 5. Treat it as a separate later project.

**Revision.** Whatever the choice, P1a starts with a runtime profile entry: every new package with a pinned version, wheels for Windows x64 and the chosen Debian release, licence, and a check that the lathe environment still resolves. PyQt5 only.

## Recommended changes

**C1 · Connection (R1, A8).** Use the standard library's `multiprocessing.connection` (Unix socket on Linux, named pipe on Windows) with an auth key in a user-only file under the runtime directory, and JSON messages. Avoid `QLocalSocket`, so the CLI and headless tests use the same channel. Message set: `hello` (contract version), `snapshot`, `request_snapshot`, `open_for_review` (path, digest, job revision, target), `review_result` (accepted digest, or a rejection with a reason), `focus`. Single-instance "focus the existing workspace" uses the same channel. The mill builds the snapshot from fields it already has in `MachineSnapshot` (mode, session, units, tools with their tags, offsets, freshness, tool-source warning).

**C2 · Contract home (R1).** Put the shared records in this repo as a small pure-Python package (stdlib dataclasses plus JSON Schema, no Qt or numpy). The mill vendors a pinned copy and has a test that checks the version. A pip dependency between the two repos would couple their release cycles and their PyInstaller builds.

**C3 · Smaller first demonstration.** Withdrawn. Jacob keeps the full P2 scope.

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

## Open questions for Jacob

None. All review items have a disposition. Implementation still waits for Jacob's separate approval.

## Plan amendments for Codex

These follow from the decisions above. Codex owns `architecture.md` and `implementation-plan.md`, so they are listed here instead of edited.

- **A7:** explicitly tagged tool fields may drive motion (B1). Add thread and chamfer tool types in the mill tool editor before P4.
- **A6 and P1c:** native G73/G81/G82/G83 are first-release output. P1c lists the mill work: subset rules, `gcode_sim` cycle preview, Run from line at a hole, and an `rs274` equivalence test. It also covers helices, M0/M1, G4 and G55–G59.3 (B2, B3).
- **P1a and P6:** the runtime target is Debian 13, Python 3.13, LinuxCNC 2.9.10 and PyQt5, with Python 3.11 still supported until the lathe moves (B4).
- **P2:** unchanged scope.

## Overlap to avoid

- The mill's Edit preview and CAM's simulation shouldn't become two G-code interpreters. CAM simulates its own move list. Posted-byte checks use the mill's `program_check` and `gcode_sim`.
- The tool editor stays in the mill. CAM only reads tags and requests reassignment.
- Subset changes for B2 are mill-repo work with mill SIM tests. They aren't CAM work.
