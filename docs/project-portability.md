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

## Lathe job format (reviewed 2026-12-20)

Jacob: use the lathe's project file format if it maps cleanly to milling, otherwise not. Compared with Conversational-Lathe @ 24eb3e7 (`convlathe/model/document.py`), it does not map cleanly, so the mill keeps its own schema:

- The lathe stores millimetres, diameters and radius/Z sections (OD/ID sides); the mill stores inches in X/Y/Z work coordinates with work offsets per blank.
- The lathe keeps a project tool list in the job; on the mill the LinuxCNC tool table is the only tool list (no project tools).
- Both already share the same practices: one JSON job plus a separate NGC, unknown keys kept, atomic save, schema version with migration, history and recovery. The mill also opens newer schemas read-only, where the lathe refuses them.

The one shared piece is recognition: the mill reads the lathe's `envelope.product` and says "this is a Conversational Lathe job" instead of "not a job file".
