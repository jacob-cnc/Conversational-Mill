# Conversational Mill | Architecture specification 0.2

**Design baseline for review · 2026-12-16**

Audience: Jacob and Claude. This document consolidates product decisions. The [delivery plan](implementation-plan.md) proposes sequencing and acceptance criteria. [Open decisions](claude-review.md) remain proposals. Implementation requires Jacob's approval after review.

## A1. Product boundary

Build a general-purpose, standalone 2.5D conversational milling application. The 3040 running LinuxCNC is the first target. Support Windows offline programming and Linux offline or connected use. Launch directly or focus the existing workspace from the mill's top-level Conversational entry. Keep Return to Mill visible. The mill GUI alone owns machine commands, tool and offset edits, Load and Start.

The primary workflow is a machinist entering known dimensions. A single pocket needs no sketch, stock definition, assembly, fixture or finished solid. Drawing, DXF and structured input converge on the same editable geometry. The operator may save incomplete work. The workspace presents the operation tree or grid, a shared viewport and contextual parameters. The same project survives switching views.

## A2. Execution model and ownership

Use modular Python with optional compiled geometry engines. The PyQt front end and command line are clients of the same headless application services. Core workflows must run without Qt, LinuxCNC, HAL, a display server or a live machine. Keep optional features discoverable when their libraries are unavailable and explain the limitation locally.

| Module | Owns | Boundary |
| --- | --- | --- |
| core | IDs, job, units, schema versions, persistence, recovery and undo | No controller, rendering or engine dependencies |
| geometry | Analytic entities, transforms, topology and tolerances | Encapsulates third-party kernel types |
| exchange | DXF, CSV, JSON append and templates | Produces drafts and import reports through core edits |
| operations | Typed operation intent, passes, parameter inheritance and selection contracts | Independent of post syntax |
| planning | Scheduling, strategy adapters, transitions and ordered moves | No controller commands or file writes |
| simulation | Interpreted playback, material snapshots and coverage queries | Distinguishes estimates from qualified inputs |
| validation | Findings, approvals, invalidation and capability checks | Same decision rules for every client |
| posts | Controller-specific encoding, supported cycles, output mapping | Consumes resolved intent, never silently replans |
| integration | Profiles, snapshot adapter and review handoff | Optional local connection, no runtime dependency in the core |
| gui | PyQt workspace, viewport, forms, table and dialogs | One model shared with the CLI |

The application service coordinates these modules. It captures a revision before long work, runs expensive tasks outside the UI thread, supports cancellation and discards stale completions. Geometry and operation definitions must not import the GUI or a vendor post. The conceptual records below define meaning, not a frozen JSON field layout.

| Record | Required meaning |
| --- | --- |
| Job | Stable identity, schema and application versions, units, origin, features, operations, groups, placement order, optional stock, fixtures and retract plane |
| Feature | Stable ID, analytic definition or pattern, position, orientation, source and layer provenance, optional engraving curves |
| Operation | ID, order, name, enabled status, referenced features, passes, tool reference, heights, entry selection, cutting modes and values |
| Group | Ordered members, suppression, optional sequence lock |
| Target snapshot | Profile ID and revision, post version, available native tool and setup data, session and freshness |
| Scheduled occurrence | Operation, pass, blank, work offset, tool grouping and any resolved serial or manual event |
| Move | Source occurrence, semantic purpose, coordinate frame, geometric intent, effective feed and RPM, incoming and outgoing state |
| Finding | Severity, reason, affected records, verification coverage and inputs deciding validity |
| Generated revision | Input identity excluding derived metadata, resolved settings, target identity, line-to-source map and output byte digest |

## A3. Job lifecycle and headless use

Use a self-contained versioned JSON job and matching NGC output. Publish a JSON Schema and examples for geometry-only, partially programmed and fully programmed drafts. CLI entry points are **inspect**, **validate** and **generate**. Inspect reports job contents, dependencies and units. Validate returns the same scoped findings as the GUI. Generate requires a target and produces complete output only. Proposed headless policy: require explicit output units, return unresolved approvals to the caller and refuse silent overwrites. No CLI machine commands.

Save updates the draft. Save As creates an independent copy for Op 2. Keep editable geometry and settings, never transfer simulated stock or trust old approvals. Preserve unrounded values and incomplete operations through reopen. Apply [migration, custom block compatibility, recovery and ten-save history](project-portability.md). Keep autosave separate from explicit saves.

Treat external JSON as data. Import geometry, operations or both. Preserve destination setup and existing work. Remap IDs and internal references once. Bind operations-only imports to selected compatible geometry. Retain cutting data by default with independent options to clear feeds, RPM or tool assignments. Reconcile missing tools and diameter conflicts. Preview rotation, reflection, picked placement, XY translation and explicit Z shift. Cancel without changes or commit as one undo step. Never import trusted approvals.

Only explicit full generation writes NGC. Compare existing output to the last generated digest, check unsaved Edit content and recheck before replacement. Offer Save As, Overwrite or Cancel for modified output. Keep manual edits independent. Never reconstruct operations from NGC. An interrupted save cannot silently identify mismatched JSON and NGC as current.

## A4. Geometry and selection

Forms create native features automatically. Geometry is stored independently of operations. Editing a shared feature shows all affected operations and updates them by default. Make Independent copies it. Duplicate Operation reuses geometry. Duplicate Feature copies it. Deleting an operation retains geometry. Show affected references before deleting geometry. No sketch constraints or persistent edge offsets. Use a common origin and independent coordinates.

Support points, lines, arcs, circles, rectangles, slots, chains, closed contours, text and construction geometry. Include move, copy, mirror, rotate, arrays, bolt circles, trim, extend, join, split and independent offsets. Keep pattern definitions editable. Derive ordered centers or edges once for downstream use.

Preserve native DXF circles even when intersections create selectable sub-arcs. Support layer filtering, origin placement, rotation, mirroring, source IDs, planar polylines and supported block transforms. Highlight unsupported geometry, unresolved gaps and branches. No silent closure or loss. Bound cumulative import deviation to **0.002 mm or less** in physical units. Preserve analytic geometry where possible and flag an unverified fit. Screen pick radius and simulation resolution are separate quantities.

Default to centers for drilling, regions with islands for pocketing, boundaries for profiles, curves or text for engraving and entities for drawing. Permit overrides, tangent and connected chains, window/crossing selection, same diameter, layer and point table selection. Offer a hover or tap chooser for stacked hits. Export selected or complete geometry as DXF. CSV supports repeated data such as centers. Defer STEP/STP exchange, 3D modeling and surfacing. A future external FreeCAD exporter may use the same JSON.

## A5. Programming and machining intent

| Initial catalog | Coverage |
| --- | --- |
| Facing | Rectangular, circular and arbitrary boundaries |
| Pockets | Rectangular, circular, irregular, multiple islands |
| Profiles and slots | Inside, outside and open contours, straight, angled and curved slots |
| Drilling | Spot, standard, peck, chip breaking |
| Interpolation and threads | Circular and helical milling, **mandatory thread milling** |
| Chamfer | Internal, external and selected edges |
| Engraving | Single-stroke and outline fonts, DXF, straight and circular text, serialization |
| Events | Connected line and arc events, comments, pauses, optional stops and named custom blocks |

Adaptive clearing and rest machining are high-priority, independently deferrable candidates. No dedicated hole-finishing category. Defer trochoidal slots, in-program probing, arbitrary text baselines and CSV variable text. The 3040 cannot tap.

**Editing.** Show sequence, name, tool, pass children and status. Allow rename, reorder, drag, duplicate, suppress, delete, group, multi-select and JSON export. Combine roughing and optional finishes. Extract a wall or floor finish once into a new operation sharing geometry with independent effective settings. Keep roughing allowances. Undo bulk actions, imports and transformations in one step.

**Defaults.** Copy applicable tool, cutting values, overrides, stepover, depth of cut, entry and allowances once from the last same-type operation in this project. Never silently inherit dimensions, geometry, XY start or bottom Z. Require surface definition or explicit reuse where applicable. Provide reusable JSON templates, a shared table and Change All for scoped bulk edits. Show resolved values and recheck affected results.

**Units.** Internally retain double-precision inches. Numeric fields follow displayed units with no expressions or suffixes. Resolve pending edits in their original units. Default display precision is five inch or four metric decimals. Capture the GUI units once at Generate. A later toggle cannot rewrite existing output. Validate post rounding independently of display precision.

**Positioning.** Per-toolpath Surface Z and absolute Bottom Z describe the feature. Feed Start and Retract each select an independent distance above the first face or an absolute Z. Default to face-relative settings unless inheriting the optional common retract plane. Show effective elevations. Highlight changes when the face changes. Stock never drives these fields. Distinguish local retracts, between-operation travel, placement transfers and tool changes. Support automatic, typed or picked XY starts. Explain an infeasible entry without silently relocating it.

**Cutting parameters.** Independent XY and plunge feed and RPM. Ramp/helix, wall and floor finish each support inherited, percentage or absolute feed and RPM independently. Keep actual values visible. Classify moves by purpose. A Z change alone does not mean plunge. A cleared value stays unset.

**Engraving.** Store editable text, font identity and portable resolved curves. Support multiline, spacing, height, alignment, rotation, mirroring, bold where available and reversal. Bundle licensed stroke fonts. Require explicit replacement for missing fonts on changed text. Resolve prefix, start, increment, padding and suffix per blank at generation. Show every assignment before review. No machine counter.

## A6. Scheduling, output and review

Program a part once. Repeat it over ordered work offsets by complete blank, operation or tool. Preserve authored order by default. Show the exact move across intervening tools and require explicit approval before reordering. Group locks keep enabled members together. Default groups are organizational. Honor [manual events, barrier rules, frequencies, block units and post conventions](postprocessor.md). Display the resolved schedule including repeated operations, serials and intervening events before posting.

One common pipeline serves all clients. Resolve inputs and dependencies, schedule occurrences, plan movements, encode a candidate, interpret its actual bytes and map results to source records. Distinguish intended geometry from the interpreted result. Native G73/G81/G82/G83 are first-release requirements for the 3040. Preserve expanded equivalents for unsupported targets. Native cycles require equivalent behavior across the post, interpreter, preview, validation and restart. Otherwise use a verified expanded equivalent or identify the unsupported case.

Live Geometry responds to edits. Toolpath and Simulation run on demand for selected operation, through selection or entire program. Partial scopes stay in memory, label missing predecessor assumptions and never replace production output. Show rapid and cutting motion, direction, centerline, highlighted operations, placements and estimated time. Review and playback belong to the precise revision displayed.

| Finding | Required response |
| --- | --- |
| Information | Passive status for unavailable optional features |
| Warning | Visible limitation without stopping valid work |
| Approval | Explain a questionable but valid choice and its impact. Allow explicit acceptance tied to relevant inputs |
| Error | Block only the invalid result, preserve drafts and independent previews |

Allow exact-fit slots, intentional overlap, extension beyond stock and repeat cuts where valid. Flag unreachable internal radii and show residual corners before acceptance. Without stock, show geometric reach only. No acknowledgement supplies missing geometry or waives machine checks. Invalidating changes include affected geometry, native tool dimensions, active settings, placement, ordering and target changes. Preserve unrelated decisions when their inputs are unchanged.

## A7. Stock, fixtures and tools

Stock is optional. Without it allow programming, path preview and output, and state that removal is unavailable. Support blocks, round stock and extruded closed DXF outlines. Each blank has separate state. Optional blocks, cylinders and extruded fixtures may repeat locally or appear once globally. Report unavailable cross-placement checks. Defer fixture libraries, detailed models, imported solids and previously simulated stock as input.

Plan for playback, queryable remaining material and later optional stock-aware planning. Use interpreted moves, per-operation snapshots and playback seek. Keep stock representation replaceable. Expose resolution, coverage, uncertainty and unknown states. A coarse height map or illustrative cutter cannot establish clearance or justify skipping cuts. Evaluate tiled heights first and compare polygon sections independently.

LinuxCNC's tool table remains the only editable tooling source. Use the [validated tool contract](review-decisions.md#tool-fields) for native dimensions and explicit versioned fields. Guessed types, drawing defaults and malformed tags cannot drive motion or qualify stock. Keep operation overrides visible and flag conflicts. Do not require a complete assembly.

## A8. Deployment and review boundary

Follow [machine profiles](machine-profiles.md) for target selection and protected defaults. Keep a common read-only data contract across processes. CAM offers an output path, digest, job revision and target identity to Edit. The mill rechecks freshness and preserves unsaved edits. Return the actual accepted identity or explicit rejection. Never auto-load, auto-start, replay stale requests or silently replace the active program. Offline work remains available after disconnection.

The [0.2 integration decisions](review-decisions.md) govern runtime, window placement, shared code, SIM coverage and restart candidates. The [research index](../README.md#planning-record) preserves source reviews and earlier examples. This specification and the linked topic documents govern current product scope. Review proposals separately before treating them as requirements.
