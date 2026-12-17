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
pyclipper, bundled by default). Contour profiles post true G2/G3. Not done yet: P1b live mill connection (Send to Edit stays
disabled offline), CSV import, engraving, adaptive/rest, stock and material
simulation, groups and locks, serial numbers.

## Open questions

**Q1 · Tool tag keys for thread and chamfer mills (mill tool editor).** Mill side
implemented exactly as below in Mach3-to-LinuxCNC 86bd955 (no V= key);
waiting on Jacob's confirmation.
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

**Q2 · Tool change sequence.** The post writes `G53 G0 Z0`, `T<n> M6`,
`G43 H<n>` (profile field `tool_change_z`). Does that match the mill's
manual tool change prompt and its program check, or should the post leave
the retract to the mill's M6 handling?

**Q3 · Handoff to the mill GUI: the program subset it must accept.** Output uses `G17 G90 G94 G40
G49 G80 G91.1`, `G20/G21`, `G0/G1/G2/G3` (single-turn helices), `G4`,
`G53` (tool change only), `G54`-`G59.3`, `G98/G99` with
`G73/G81/G82/G83`, `M0/M1/M2/M3/M5/M6`, `(MSG, ...)` before stops and `;`
comments. The mill's current subset lacks the cycles, G98/G99 and MSG.
Native-cycle support is next in the mill GUI foundation thread; this list
is the exact target. Cycles are absolute mode only, no L repeats, Q > 0,
P dwell in seconds for G82, and every cycle block group ends with `G80`.
Arcs use incremental I/J (G91.1) and each helix block turns at most 360 deg.

**Q4 · 3040 spindle range.** The factory profile uses 3000-24000 rpm as a
placeholder and flags out-of-range values as errors. What does the VFD
allow?

**Q5 · History and recovery location.** Proposed default: local app data
(`%LOCALAPPDATA%\ConversationalMill` on Windows,
`~/.local/share/conversational-mill` on Debian), keyed by job identity and
file location. Ten explicit saves are kept. OK as the default?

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
| Reuse proven DXF cleanup logic | **Planned, waiting on Jacob's licence word** (DXF-Tooling c779a7f has no licence file; nothing copied yet). Port plan below. |

DXF-Tooling port plan (read at c779a7f; no code copied until Jacob clears
reuse). Ported pieces go in `convmill/exchange/cleanup/`, stdlib only, called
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

**Q6 · Settled (coordinator, 2026-12-17).** Both Windows bundles use Python
3.13 with PyQt5 5.15.11 (mill 1cd4360). 5.15.9 crashes on 3.13.

## Evidence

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

- 2026-12-17: Q1 tag version key V (optional, must be 1, absent = 1).
- 2026-12-17: Q7 conditions check: analytic contour offsets (G2/G3), DXF
  handles in feature source, ezdxf/pyclipper default dependencies.
- 2026-12-17: first implementation (headless core, LinuxCNC post, CLI, GUI,
  Windows CI build).
