# Phased implementation plan 0.2

**For design review only.** Apply the [0.2 acceptance amendments](review-decisions.md) throughout. Phase 0 is the current step. Jacob authorizes implementation separately. The [specification](architecture.md) defines scope. Each exit below describes future evidence, not work already performed. The first usable demonstration is smaller than the first release.

## P0 · Design review

Read the [review brief](claude-review.md), compare against the current mill branch and return findings by requirement ID. Agree on schema ownership, connection boundary, approval rules and which decisions must precede each phase. Record the reviewed commit and Jacob's disposition. No code changes in this phase.

## P1 · Contracts and early feasibility

After approval, establish the shared contracts before building individual machining forms.

- **P1a · Job model (A2–A5).** Record the Debian 13 / Python 3.13 / LinuxCNC 2.9.10 / PyQt5 target, dependency versions, licenses and platform artifacts. Define schema v1, stable relationships, migration rules, revision identity, units, common moves, coverage and error records. Provide three small JSON examples at the agreed completeness levels. Implement headless inspect and validate first.
- **P1b · Mill interface (A8).** Pin the machine GUI baseline. Agree on the versioned snapshot and review exchange. Exercise offline launch, reconnect, changed T5 and unsaved Edit using an existing reviewed sample. No CAM machine command channel.
- **P1c - Mill SIM integration (A5-A6).** Deliver the [SIM coverage matrix](review-decisions.md#sim-coverage-and-restart) in the mill repository. Verify posted bytes, preview, subset, restart and cycle equivalence on LinuxCNC 2.9.10. Land the P2 dependencies before P2 exit. Keep unsupported forms explicit.

- **P1d · Optional feasibility (A7).** Independently evaluate FreeCAD Adaptive2d plus Clipper2Z and stock representations using the [research criteria](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/backend-capabilities.md). Review license, packaging and attribution before copying code. Record go, defer or reject for each candidate.

**Exit:** open all three draft levels headlessly without Qt or LinuxCNC, preserve IDs and incomplete values through save/reopen, and demonstrate a stale snapshot cannot replace a reviewed program. Identify an owner and resolution plan for each essential SIM gap. Before P1c sign-off, require recorded SIM results for each required form. Independent P2 development can overlap. Optional research cannot block P2.

## P2 · Usable end-to-end demonstration

Depends on P1a and the P1b contract. Build one PyQt shell over the headless services, profile selection, project recovery and a common geometry/operation editor. Use the bracket exercise as an integration check across a pocket and shared hole centers. Include approval-aware validation, full preview and the protected LinuxCNC post. Implement CLI generate through the same pipeline. Use the agreed native cycles on the 3040. Keep verified expanded equivalents for other targets. Do not shrink P2 to fit the old SIM subset.

**Exit:** create a stockless bracket without a sketch. Preview one operation while another is incomplete. Generate a complete target-specific pair from the GUI and CLI with equivalent normalized motion. Confirm generation uses the selected units, unrelated unit toggles do not modify output and partial previews create no files. Show a manual NGC conflict with Save As and Cancel. Demonstrate Send to Edit using the test adapter without loading or starting anything.

## P3 · Geometry, reuse and editing

Depends on P2. Deliver the DXF/CSV pipeline, basic drawing, selection overrides, shared ownership, templates, append, grid, undo, groups, finishing extraction and operation memory. Include portable fonts and geometry. Keep source shapes analytic where possible.

**Exit:** use an irregular DXF with an island, crossing centerline and stacked targets. Verify mm/inch parity, mirrored orientation, point retention and the 0.002 mm bound or an explicit unresolved fit. Produce equivalent centers from forms, DXF, array, CSV and JSON. Append matching operations without duplicating geometry. Change feeds in bulk, verify absolute and percentage values and undo once. Reopen without the original DXF or font.

## P4 · Required machining and sequencing

Depends on P2 and the relevant P1c findings. Use the P3 geometry contract. Add validated thread and chamfer tool records to the mill editor before P4. Prioritize thread milling before broad catalog completion. Cover the entire A5 table and [post requirements](postprocessor.md). Resolve manual event order, supported cycles, named JSON templates, purpose-based cutting overrides and all placement modes.

**Exit:** record a reviewed example for every A5 family. Demonstrate a required thread case through interpreted preview and SIM review. Check native versus expanded drilling for depths, retracts and outgoing state. For A/B on T1 and C on T2 over four offsets, show exactly 12 pairs in each mode. Add D on T1 to exercise reorder approval, a locked group, inspection barrier and stable serial assignments. Identify unsupported manual block effects without claiming complete verification.

## P5 · Material and verification

Depends on P2's interpreted revision and P4's scheduling contract. Deliver optional stock and simple fixtures, isolated blank histories, material playback, seeking and region queries. Separate geometry-only reach from actual predicted remaining stock. Assess adaptive and rest independently after P1d.

**Exit:** inspect an island, through hole, thin ridge, unmodeled cutter and shared fixture across four placements. Distinguish unknown from cleared. Verify reordered operations invalidate dependent snapshots. Document response time and memory on the target PC. Include adaptive or rest only with demonstrated coverage and packaging. Record a follow-up scope if deferred.

## P6 · Integration and release review

Depends on required P3–P5 work. Package Windows offline and Debian 13 companion launch. Verify the Python 3.13, LinuxCNC 2.9.10 and PyQt5 stack, the 1080p restore cases and latency under load per the [review decisions](review-decisions.md). Exercise profile duplication, post compatibility, project migration, unexpected shutdown recovery, changed tools, duplicate launch, lost connection, stale revision and canceling handoff. Verify exact posted bytes against the mill's interpreter, subset and restart path. Check that CAM closing or failing leaves the machine GUI and loaded program intact.

**Exit:** publish an A1–A8 acceptance summary separating offline, SIM, unavailable and deferred results. Include versions, example jobs, licenses, operator guide, installation and rollback. First release requires thread milling. No SIM result authorizes live machining. Machine commissioning remains separate.

## Delivery discipline

Keep tests proportional. Reuse the same small examples through the phases, add focused regressions for discrepancies and avoid a separate exhaustive suite for each adapter. Review each shared contract before parallel work. CAM changes belong here. Mill-side changes belong in the machine repository with a cross-linked review. No phase advances on an unverifiable dependency.
