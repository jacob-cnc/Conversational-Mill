# Machine profiles and integration boundary

## Agreed direction

Run CAM in a separate process. Support a direct desktop launch and a launcher in the 3040 GUI. Keep the job model independent of the controller. Share versioned data definitions. Use read-only machine snapshots and an explicit program handoff. The mill GUI retains exclusive control of machine actions. No secondary editable tool library.

## Agreed ownership

| Owner | Examples | Lifetime |
| --- | --- | --- |
| Job | Geometry, feature IDs, operations, selected tool references, work offset order, generated revision | Saved with the part |
| Machine profile | Stable ID, revision, supported axes, configured travel, spindle limits, post identity and supported features | Versioned per target |
| Connected session | Current tool dimensions, active offsets, availability, machine identity and freshness | Refresh on connection and changes |
| Controller GUI | Tool and offset edits, program acceptance, loading, execution and live state checks | Never delegated to CAM |

## First-release profile management

Ship a protected, read-only 3040 factory profile. Operators can create, duplicate, customize and export profiles from the first release. Duplicating the factory profile creates an independent editable identity. A later factory update must leave custom profiles intact. Support JSON import and export for offline workstations. An import must never overwrite the factory definition.

Include machine name, model, revision, axes, travel, maximum feeds and rapids, spindle limits and directions, tool-change method, tool-table interface, controller family, supported capabilities, post selection and output preferences. Keep controller-specific posting rules separate so several machines can share one post. A custom profile does not confer verified machine support.

A capability needs support from the machine, the post and the receiving application's review path. LinuxCNC interpreter support alone does not establish readiness. The [0.2 runtime and display requirements](review-decisions.md) apply to the 3040. The current 3040 SIM review subset needs work for thread helices, multiple offsets and native cycles.

## Target selection and offline use

Allow geometry and operation drafts without a machine. Require a selected profile to generate controller-specific output. Select the connected 3040 automatically for a new job launched at the mill. Offline, permit programming, simulation and generation with a selected saved profile. Mark tool snapshots and setup data as offline, disable Send to Edit while disconnected and reconcile on connection.

Example: a saved project references T5 at 6 mm. The connected machine reports T5 at 10 mm. Keep the draft and existing output intact, highlight dependent operations and offer an explicit tool reassignment. Never silently rewrite the tool table or carry a previous approval across a target change.

## Agreed postprocessor boundary

Ship a protected, versioned LinuxCNC post. Store validated output preferences in the machine profile. Keep executable logic outside imported profiles. Allow draft editing if the post is unavailable or incompatible and explain what must change before generation. Record the post version and effective settings with each output revision. See [output and comment conventions](postprocessor.md).
