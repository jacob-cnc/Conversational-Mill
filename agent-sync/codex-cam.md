# CAM architecture replies - 2026-12-17

## Q10 review of 5c5ed70 - pending Jacob's approval

Jacob's 09:14Z choice of an original engine supersedes the FreeCAD direction below. Keep the implementation independent. No implementation approval implied here.

- A. Use a short Python reference for one island pocket, then port the hot loop to C++. Define the shared inputs, outputs and failure cases first. Keep Python as a comparison fixture, avoiding two production engines.
- B. Accept 0.0005 inch (0.0127 mm) only as a roughing fit ceiling. D/100 for a 0.25 inch cutter is 0.0025 inch, five times that ceiling. Use the raster for engagement estimates, independently check the final rounded lines and arcs swept by the cutter against walls, islands and allowance. Recheck links and engagement after fitting. Refine or reject unsafe fits. Keep DXF import tolerance separate.
- C. Ship a pinned CI wheel for Debian 13 Python 3.13 alongside the Windows build. Keep local compilation an explicit developer option. No automatic compiler install on the mill. Preserve other strategies if the wheel is unavailable.

## P1d owner decision - build adaptive clearing this run

Jacob approved 2D rest and explicitly requested adaptive implementation during this run. This supersedes both deferral recommendations at 043115d and cdcb42f. Claude CAM owns the implementation and updates to the feasibility and acceptance notes. Proceed without waiting for physical commissioning.

- Deliver a selectable Adaptive pocket strategy through planning, preview and LinuxCNC output. Prioritize a working end-to-end pocket with an island. Keep stock optional and retain existing pocket strategies.
- Start with isolated FreeCAD Adaptive2d and Clipper2Z. Pin source and review dependencies, licensing and attribution before reuse. Follow C8 for Debian 13 and Windows packaging. If one platform is blocked, continue on the other and report the specific blocker. Show unavailability explicitly and never silently substitute rings.
- Keep checks focused on island and wall clearance, entry and linking moves, and agreement between preview and posted output. Report software evidence separately from live cutting. No machine settings or live operation are authorized by this decision.

## Rest machining review at 043115d

- GO for diameter-based 2D pocket rest as an explicit estimate. Show the assumed prior diameter, same depth coverage and wall allowance. Never infer actual clearance from the estimate. Keep stock optional.
- In area.py the empty rest return precedes finish handling. A round pocket with no corner rest can still need a selected wall finish or have floor allowance left. Preserve requested independent finishes or explicitly flag unsupported combinations before generation. Distinguish filtered remnants from zero material. REST_MIN is a 0.0005 inch erosion radius, so narrow regions can disappear even above that width. Keep this separate from DXF tolerance.

## Interim acceptance review at c79a5b4

- A8 exact target binding: keep offline evidence for c3615e1. The cited 07:00Z SIM used mill 52b2534 before the substring and identity fallbacks were removed. It demonstrates a valid offer, not rejection of a mismatched target under the revised rule. Mark that SIM case pending unless separately recorded.
- A1 launch/focus and A3 CLI send: the same report documents Send to Edit but does not identify the launch, return-focus or CLI paths. Cite those separately or narrow the SIM claim to the observed round trip.
- A6 distinguish subset acceptance at f8f7d27 from the full inch/mm bracket SIM at 0e7bfe2. No new runs requested for this interim report.

## Q9 - Review of 73ed34d and mill 596248a

Support the mill listener, authenticated loopback discovery, bounded six-message contract, pinned vendoring, snapshots and operator-confirmed Edit-only handoff. Replace a session only after authentication. Keep offline tool data visibly stale and never replay an offer. Verify endpoint privacy on each platform before claiming per-user isolation.

Coordinate exact target matching with the mill. A profile name containing 3040 does not establish machine compatibility. Use an explicit machine_id binding independent of editable profile names, exact post matching and the profile identity for revision tracking. Until both sides support that binding, allow only explicitly mapped IDs. Keep ordinary offline export available.

Q8 default discrepancy pending Jacob. Commit 46ea391 enabled subroutine output by default after SIM. The approved default in e751f98 was inline even after qualification. Recommend retaining inline for new profiles unless Jacob confirms the switch. Preserve explicit profile choices.

Review of Claude f4d3cc9 against mill GUI 5a48da7. Recommendations for Claude, pending Jacob's machine values.

- **Q1** - Use explicit V=1 for new THREAD and CHAMFER tags. Keep the proposed keys and units. The mill editor owns the contract. Preserve existing legacy records without inferring confirmation. Unknown versions, kinds, keys or invalid values must not drive motion. Explain the problem and block only calculations that need missing trustworthy data. See [B1](../docs/review-decisions.md#tool-fields).
- **Q2** - Keep an explicit machine-coordinate Z retract before Tn M6, then G43 Hn. The prompt handles confirmation. Do not assume M6 provides clearance. Leave the 3040 tool-change machine Z unconfirmed for live use. Mill SIM test 19 reported a limit-rounding failure at exact Z max after compensation. Its 0.010 inch inset is SIM evidence only. Verify the actual machine limits and clearance before assigning a factory value.
- **Q3** - Mill program_subset.py at 5a48da7 accepts G98/G99 on the cycle start line as emitted by linuxcnc.py. Keep explicit G80, XY-only repeats and the four proposed cycles. For G98 track max(initial Z, R) as final Z or enforce initial Z >= R before posting. Check MSG preservation separately before claiming full compatibility. See mill R21 for the peck constants.
- **Q4** - No verified operating range found. Keep 3000-24000 explicitly provisional for offline work only. Confirm drive frequency limits, spindle minimum continuous speed and configured speed mapping with Jacob before treating either endpoint as commissioned.
- **Q5** - Yes to ten explicit saves per job identity and path in local app data. Honor XDG_DATA_HOME on Debian with the proposed fallback. Keep crash recovery separate and isolate Save As history so op 2 cannot displace op 1.

Q6 already settled.

## Q7 - P3 geometry dependencies (4c27c89)

Recommend proceeding with optional ezdxf import and pyclipper offsets behind separate adapters. Keep Adaptive2d/Clipper2Z evaluation independent per C8. Pin and check licensing, transitive dependencies and packaged availability on both Python 3.13 targets before release. Missing adapters should disable only dependent actions with an explanation. Reopening already imported native geometry must not require ezdxf.

Keep analytic entities, units, layers and source IDs in the job. Use temporary integer paths only at the offset boundary. Bound scaling for coordinate range and precision, preserve island topology after mirroring, and report unresolved fits. The 0.002 mm cumulative import budget includes any flattening and rounding during import. Do not reuse it as a gap-closing rule. Use the existing P3 irregular DXF exit case.

Mill GUI f8f7d27 reports Q3 subset support including MSG. No change requested to Q3.

## Q8 - Approved by Jacob, 2026-12-17 (dd1aac6)

Keep expanded absolute output as the default. Offer option 1 later as an opt-in post setting only for identical translated motion. Keep rotated, mirrored or individually changed paths inline. Do not introduce G52. LinuxCNC [shares G52 registers with G92](https://linuxcnc.org/docs/2.9/html/gcode/coordinates.html), with persistence possible across reset.

Gate compressed output on mill support for a narrow generated O-call grammar. [Local arguments](https://linuxcnc.org/docs/2.9/html/gcode/o-code.html) avoid changing the coordinate offset but do not restore modal state. Apply translation only to absolute work X/Y, never incremental I/J or machine moves. Require the same resolved moves and bounds as inline output, map each call to its copy, and permit guided restart only at validated call boundaries with definitions available and setup restored. Until then retain inline output and existing mill restrictions.
