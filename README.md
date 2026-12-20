# Conversational Mill

Standalone, general-purpose conversational milling CAM for 2.5D work. The first supported machine will be the **3040 mill running LinuxCNC**. This repository currently contains planning documents only.

## Design review 0.2

1. [Formal architecture specification](docs/architecture.md)
2. [Phased implementation plan and acceptance criteria](docs/implementation-plan.md)
3. [Claude review brief and open decisions](docs/claude-review.md)

The [review dispositions](docs/review-decisions.md) update the design after Claude review of 0.1. Implementation awaits Jacob's approval.

## Operator workflow

Launch directly for offline programming or select Conversational in the mill GUI to open or focus the same workspace. Create geometry from forms, basic drawing, DXF or structured imports. Edit operations, review a selected operation or sequence and generate a full program. The editable JSON and generated NGC remain separate. Send to Edit requests review in the mill GUI. It never loads or starts the machine.

## Project ownership

This repository owns CAM planning, the application, job schema, geometry, planning and preview interfaces, posts and the shared integration contract. [Mach3-to-LinuxCNC](https://github.com/jacob-cnc/Mach3-to-LinuxCNC) owns the 3040 machine GUI, controller access, tool edits, program checks and execution. The two applications can ship together.

## Planning record

The agreed requirements and research below are pinned to the original review for traceability. The standalone decision above supersedes the embedded UI proposal. Record subsequent CAM decisions here and link machine-specific integration changes from the mill repository.

- [Conversational requirements and operation catalog](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/conversational.md)
- [Backend capability matrix and adaptive feasibility](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/backend-capabilities.md)
- [DXF reuse](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/dxf-reuse.md)
- [Stock research](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/stock-research.md)
- [Machine profiles and integration boundary](docs/machine-profiles.md)
- [Postprocessor and program readability](docs/postprocessor.md)
- [Lessons from the lathe CAM](docs/lathe-lessons.md)
- [Project portability, recovery and revision history](docs/project-portability.md)

Implementation, library adoption and release readiness remain subject to review. Thread milling is required for the first release. Adaptive clearing and rest machining are high-priority candidates, assessed independently.
