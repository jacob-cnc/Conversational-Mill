# Machine profiles and integration boundary

## Agreed direction

Run CAM in a separate process. Support a direct desktop launch and a launcher in the 3040 GUI. Keep the job model independent of the controller. Share versioned data definitions. Use read-only machine snapshots and an explicit program handoff. The mill GUI retains exclusive control of machine actions. No secondary editable tool library.

## Proposed ownership for discussion

| Owner | Examples | Lifetime |
| --- | --- | --- |
| Job | Geometry, feature IDs, operations, selected tool references, work offset order, generated revision | Saved with the part |
| Machine profile | Stable ID, revision, supported axes, configured travel, spindle limits, post identity and supported features | Versioned per target |
| Connected session | Current tool dimensions, active offsets, availability, machine identity and freshness | Refresh on connection and changes |
| Controller GUI | Tool and offset edits, program acceptance, loading, execution and live state checks | Never delegated to CAM |

Start with a single curated 3040 profile. Keep profile data separate from controller-specific posting rules. A capability needs support from the machine, the post and the receiving application's review path. LinuxCNC interpreter support alone does not establish readiness. The current 3040 SIM review subset needs work for thread helices, multiple offsets and native cycles.

## Decision to discuss

Should an operator be able to create a job without picking a machine? Proposed default: allow untargeted geometry and operation drafts. Choose a profile before controller-specific output. Use the connected 3040 automatically for a new job launched at the mill. Offline, permit generation for an explicitly selected saved profile, label unverified data and repeat reconciliation on connection.

Example: a saved project references T5 at 6 mm. The connected machine reports T5 at 10 mm. Keep the draft and existing output intact, highlight dependent operations and offer an explicit tool reassignment. Never silently rewrite the tool table or carry a previous approval across a target change.
