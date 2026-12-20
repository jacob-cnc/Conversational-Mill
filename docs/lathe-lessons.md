# Lessons from the lathe CAM | 2026-12-20

A read-only comparison of the lathe CAM with this project, with concrete recommendations for the mill. Nothing in a lathe repository was changed.

## What was compared

| | Lathe | Mill |
| --- | --- | --- |
| Source | [Conversational-Lathe @ 24eb3e7](https://github.com/jacob-cnc/Conversational-Lathe/tree/24eb3e76a01173740ccb43ea3b5ee151b6f7bbd3/convlathe) (`convlathe/`, about 40k lines, about 490 tests). Its `main` now holds docs only. | `convmill/` on branch `claude/project-thread-yn7n9i` ([PR #2](https://github.com/jacob-cnc/Conversational-Mill/pull/2)), about 17k lines, 63 tests. `main` holds docs only. |
| Controller | Industry lathe GUI (the controller-side rules live in `convlathe/controller/` and `integration/protocol.py`). [Industry-CAM-Controller](https://github.com/jacob-cnc/Industry-CAM-Controller) is a new offline-only foundation. | Mill GUI in [Mach3-to-LinuxCNC](https://github.com/jacob-cnc/Mach3-to-LinuxCNC), live link in `convmill/link/`. |
| Plan of record | [Owner decisions Q1–Q24](https://github.com/jacob-cnc/Conversational-Lathe/blob/24eb3e76a01173740ccb43ea3b5ee151b6f7bbd3/docs/decisions.md), [UX review 5.2](https://github.com/jacob-cnc/Conversational-Lathe/blob/24eb3e76a01173740ccb43ea3b5ee151b6f7bbd3/docs/build/ux-review-5.md). [Turning-CAM](https://github.com/jacob-cnc/Turning-CAM) is a docs-only replanning that keeps the lathe as a reference. | [architecture.md](architecture.md), [review-decisions.md](review-decisions.md) |

Both programs were generated headless from their own examples (`convlathe post examples/profile-od.json`, `convmill generate convmill/examples/bracket.json --units mm`) to compare real output.

## Already aligned (keep)

The mill already has the lathe's best foundations. These need no rework:

- Editable JSON job separate from NGC, atomic writes, ten-save history, autosave that never touches NGC, unknown keys preserved, newer schema opens read-only.
- Edited NGC is never silently overwritten (Save As, Overwrite or Cancel).
- Approvals keyed by an input digest, so they lapse only when their inputs change (lathe Q10/Q20).
- Background planning with stale results discarded.
- One headless pipeline shared by GUI and CLI; findings come from the same plan the preview shows.
- Operation memory and templates that never carry dimensions.
- Send to Edit only; the controller owns Load, Start, offsets and wear. No replay after reconnect.
- F12 inspect codes (the lathe copied this from the mill).

## Where the lathe is ahead, in priority order

### 1. Make material an authority, not an illustration

**Lathe.** A planar material section (`material/section.py`) is seeded from the declared stock with everything else *unknown*. The job planner replays every operation on it in order, so each operation receives its true incoming stock (`Plan.incoming`). `validation/checks.py` re-sweeps the plan against that state and raises findings: `RAPID_INTO_MATERIAL` and `HOLDER_COLLISION` refuse, `RAPID_UNCHECKED` warns when a rapid crosses unknown space, `START_IN_MATERIAL` refuses. The cutter envelope separates cutting components from a holder that never removes material, and an assumed holder says so. `plan/entry.py` uses the same section to place every rapid-to-feed transition at a measured air gap.

**Mill.** `simulation/material.py` is a height map that is optional and explicitly illustrative. Rapids through material and fixture hits appear only as text in `gui/material_view.py`. They never reach `validation/rules.py`, the CLI or the generate gate. Planning is stock-unaware, so feed start Z, retracts and entry ramps are chosen without knowing where material is.

**Recommendations.**

1. When stock is defined, run the simulation inside validation, not only in the GUI. Emit findings: rapid into known material → error, fixture hit on a rapid or cut → error, rapid through unsimulated area → info. Keep the cell size in the message.
2. Track three states, *material / air / unknown*, as the lathe does. Stockless jobs stay valid, but say "not checked" instead of implying clearance.
3. Give each operation its incoming height map (after earlier operations) so later work can use it: skip air passes in facing and pocketing, start ramps at the real top of material, and size rest machining from what is actually left.
4. Check the holder or shank above flute length as a non-cutting collision body when the tool tag supplies it; label it as assumed otherwise.

### 2. One output decision for every writer

**Lathe.** `output.py` computes one decision after plan, checks and post, bound to job revision, profile digest and program units. States shown to the operator: *preview available, checks pending, output blocked, ready to export, file written*. Blocked output is only ever a labelled draft (`--draft` writes `name.draft.ngc` with a banner). This fixed a real bug where Review said blocked while Export still wrote a file.

**Mill.** `Workspace.generate` checks blocking findings before posting, which is correct today, but a post that refuses something after planning has no channel back, and the GUI has no visible output state beyond the status bar.

**Recommendation.** Let the post return findings, compute one decision after it, and show the state next to Generate. Mark Review and NGC as *previous revision* as soon as an edit is committed.

### 3. Preview playback that matches the file

**Lathe.** `preview/sequence.py` builds one execution sequence from the plan, including approaches, cycle children (each G83 peck addressed by parent move and ordinal), tool changes and the final park. `preview/timing.py` plays it back by distance, so splitting a line does not change timing. `preview/stock.py` shows progressive stock at any scrub point, the same forwards and backwards. The NGC tab highlights the line for the current move, and every move maps to lines and back.

**Mill.** The viewport draws all paths at once. The material slider steps per operation. There is no NGC view and no move-level scrub, although the post already returns a line map.

**Recommendations.** Add a scrub bar and step by move, pass and toolpath; draw the tool at the cursor; add a read-only NGC panel linked both ways through the existing line map. Reuse the lathe's rule that a custom block that may move the machine breaks continuity (no connecting line drawn across it).

### 4. G-code comments: deterministic, ASCII and traceable

| | Lathe | Mill today | Recommendation |
| --- | --- | --- | --- |
| Header | Job name, revision, machine, units. No clock time. | Includes `Generated 2026-12-20 09:24 UTC`. | Drop the timestamp from the NGC (keep it in the job's `generated` record) so the same revision always gives the same bytes and digest. |
| Tool list | Machine-readable `; CAM_TOOL_V1 T1 UNIT=mm INSERT=CNMG NR=0.8 Q=2 KIND=turn_od`, advisory only. | Human table `; T4 Spot drill D6.35 ...`. | Keep the human table. Optionally add one structured line per tool (for example `; CAM_TOOL_V1 T4 UNIT=mm KIND=spot DIA=6.35 ...`) for the mill GUI to show advisory differences. The controller must never gate on it (lathe Q14). |
| Section header | `; === <job> - Rough (op_d42413283d#rough) ===` | `; === TOOLPATH 01 \| Spot mounting holes \| G54 \| T4 ===` plus heights and feeds. | Mill headers are better for operators. Add the stable operation id so restart and highlighting survive reordering. |
| Per-line purpose | Every motion line has a short tag: `; transfer`, `; pass 3 link`, `; pass 3 exit`, `; park`. | Only `; entry` and `; wall finish` markers. | Tag at least approach, entry, pass N, link, retract and park. It costs little and makes reading a crash trivial. |
| Characters | `_ascii` strips parentheses and maps Ø and °. (It maps an em dash to `?`, a small lathe bug.) | Writes names verbatim. | Map Ø, °, ±, en and em dashes and quotes explicitly, then fall back to ASCII; keep lines under 256 characters. |
| Manual tool change | `M5`, `(MSG, Change to T2 DCMT finisher)`, `M0`, `T2 M6`, `G43`. | `M5`, `G53 G0 Z0`, `T2 M6`, `G43 H2`. | Keep the mill form if the mill GUI's M6 handler prompts. Otherwise add the MSG line naming the tool and its description. (Open question 2.) |
| End | `M5`, `M30`, `%` delimiters | `M5`, `G53 G0 Z0`, `M2` | Either is valid on LinuxCNC. Match the lathe only if Jacob wants one convention across machines. |

### 5. Precision of native cycles

The lathe found that a 5 mm peck posted as `Q0.1969` drifts 5.3 µm by Z−17, and that G76 pass counts can change after rounding. It now expands what the controller will do from the posted words and adds decimals until it reproduces the plan (`drill_words`, `_g76_tie_guard`). The mill stores inches, so inch output is exact, but **mm output of inch-defined pecks and thread mill steps** can drift the same way. Add the same check to the mill post for G83/G73 Q and for thread milling helix leads.

### 6. Findings that fix themselves

**Lathe.** `gui/finding_fixes.py` turns a finding into at most three buttons (*Edit approach*, *Choose boring bar*, *Edit stock*, *Edit T…*). One collapsible review panel shows counts by severity, and related consequences are grouped under their cause (Q20).

**Mill.** Findings are text with a subject id. Recommendation: same mapping, headless and tested, for the common mill cases (stepover, rpm range, feed limit, z travel, missing tool, residual corners → *Pick smaller tool* / *Add rest toolpath*).

### 7. Help, templates and setup sheet from the same examples

**Lathe.** Help topics are organised around an operator task and answer five questions in order: what will this cut, what do I enter, what does the planner accept, what should I see, what goes wrong most often. Example values are placeholders resolved from a shipped example job, so Help and Templates open the same editable copy and no number is maintained twice. A printable HTML setup sheet lists units, datum, stock, operation order, tools with sketches and notes, with no offsets or wear.

**Mill recommendation.** A short Help catalogue on the same five questions for pocket, profile, drill, thread mill, face, chamfer and engrave, backed by examples in `convmill/examples/`. A setup sheet from the job (work offsets, blanks, fixtures, tool list, heights). This is the "helpful, not bloated" assistance the goals describe.

### 8. Units: program versus view

The lathe review found a real bug: changing the view unit re-parsed typed drafts in the new unit (Ø1.250 in became Ø1.250 mm). Its fix: store one unit internally, show *Program IN · View MM* whenever they differ, convert drafts by their original unit and use one formatter for every label and generated name. The mill stores inches and picks output units at generation. Check the mill forms for the same draft re-parse when `display_units` changes.

### 9. Smaller items worth copying

- **Crash log** (`gui/crashlog.py`): `faulthandler` plus thread and sys excepthooks to a log folder. Shop PCs crash out of sight.
- **Native replay** (`replay/native.py`): run the posted NGC through LinuxCNC's own `rs274` and compare it with the plan. Useful offline wherever LinuxCNC is installed; not machine qualification.
- **Qualification records** (`qualification.py`): a capability counts as verified only while its profile digest and code digest are unchanged.
- **Debug layers** (Ctrl+F12): move ids, contacts and findings drawn at their location.

## Differences to keep

- Geometry: 2.5D XY features and work offsets versus a single (Z, radius) section. Planners, material models and validation stay product-specific (lathe Q24).
- Tools: the mill reads the LinuxCNC tool table and strict comment tags; CAM never edits tools. The lathe may add and renumber library tools. Lathe library permissions do not extend to the mill (Q24.6).
- Scheduling: blanks, placements, order modes and barriers are mill-only.
- Spindle: the lathe spindle is manual with an encoder; the 3040 spindle is commanded.

## Controller interaction lessons

- The controller decides readiness only from executable words (`T … M6`, `M61`, `G43 H`), never from CAM comments or a companion file (`controller/readiness.py`). The mill GUI should do the same when it checks a CAM program.
- Library writes are explicit, carry the expected table revision and refuse offsets or wear. Not needed on the mill, but the pattern applies if CAM ever proposes tool tags.
- Unit mismatch between file and controller is checked at import on the controller, both directions, ignoring declarations in comments (lathe unit decision).
- Both products agreed a shared project envelope (identity, schema, app version, units, machine type, profile reference), so each can recognise the other's file without trying to read it. The lathe writes `"envelope": {"product": "conversational-lathe", "schema": 1, "app_version", "machine_type": "lathe-2axis"}`. The mill writes top-level `"schema": "conversational-mill/job"` and refuses anything else with "not a Conversational Mill job file". Recognising the lathe envelope and saying "this is a Conversational Lathe job" would be a one-line kindness; agreeing one envelope shape is a question for Jacob (6 below).

## Suggested order for mill work

1. Material findings in validation and incoming stock per operation (item 1).
2. Single output decision and visible state (item 2).
3. Preview scrub, tool at cursor and NGC panel (item 3).
4. Comment and precision fixes in the post (items 4 and 5): small, low risk.
5. Finding fix buttons, Help catalogue and setup sheet (items 6 and 7).

## Open questions for Jacob

1. Should the mill NGC drop the generation timestamp so identical jobs give identical files? (Recommended.)
2. Does the mill GUI's manual tool change prompt name the tool, or should CAM add `(MSG, Change to T2 ...)` before `M6`?
3. One end-of-program convention for both machines (`M30` with `%`), or keep `M2` on the mill?
4. Should CAM write optional structured tool lines in the mill NGC, as approved for the lathe?
5. When stock is defined, should a rapid through stock block generation (lathe behaviour) or only warn?
6. Should the mill adopt the lathe's `envelope` block (product, schema, app version, machine type) so both apps share one project envelope as Q24 proposed, with a migration for existing mill jobs?
