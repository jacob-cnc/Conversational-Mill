# Project portability and recovery

## First-release decisions

Record the JSON schema version and originating application version. Migrate compatible older fields in memory. Explain changed or unsupported features and preserve the original file until explicit save. Open newer unsupported projects for inspection without destructive writes. Preserve unknown operation data. Never silently drop an operation.

| Missing dependency | Behavior |
| --- | --- |
| Original DXF or template | Use the embedded geometry or independent operation copy |
| Original font | Use stored engraving curves for unchanged lettering. Request an explicit replacement before rebuilding affected text |
| Machine profile | Keep editing available and allow reassignment before generation |
| Referenced tool | Identify affected operations for reconciliation |
| Unsupported operation | Preserve the source record and explain the incompatibility |

Apply the [custom block unit policy](postprocessor.md#agreed-units-in-reusable-blocks) to imported templates and reopened jobs.

## Recovery and revision history

Keep background recovery snapshots, including incomplete operations and unsaved projects. Offer recovery after an unexpected shutdown. Restore into a draft while preserving the last explicit save. Provide recent-project history. Neither autosave nor recovery regenerates, replaces or loads an NGC file.

Keep the last ten explicitly saved JSON revisions per project by default. Make retention configurable. Autosaves do not consume revision slots. Restoring a revision opens an editable draft and leaves the current saved pair intact until explicit action.

**Proposed storage default.** Keep history and recovery in the local application data directory, keyed by project identity and location to distinguish same-named files. Only the JSON and NGC pair normally travel between workstations. The operator has not selected a storage location yet.
