# Claude review brief | Conversational Mill 0.2

**Follow-up review only.** Compare the [0.2 dispositions](review-decisions.md) against [Claude review 0.1](https://github.com/jacob-cnc/Conversational-Mill/blob/5a54ba1/docs/reviews/claude-review-0.1.md). Only report remaining gaps or regressions. Please return findings before implementation. Do not start a feature branch, modify machine controls, run hardware or treat this as release authorization. Jacob will approve the implementation handoff separately.

## Reading order

1. [Architecture A1–A8](architecture.md) and its linked topic decisions.
2. [Delivery P0–P6](implementation-plan.md) and the [operation capability matrix](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/backend-capabilities.md).
3. At the current machine GUI head, check the equivalents of [tool readback](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/1633f1f/machine/live_backend.py#L392-L416), [Edit replacement](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/1633f1f/gui/edit/edit_tab.py#L459), [program review](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/1633f1f/gui/program_gate.py) and [SIM subset](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/1633f1f/machine/program_subset.py#L1-L24). Record the compared commits. The inspected baseline is 1633f1f.

## Questions for review

| ID | Decision or risk | Recommendation to evaluate | Needed before |
| --- | --- | --- | --- |
| R1 | What belongs in the shared package? | Versioned data records and validation only. One user-local connection for snapshots and Edit review, no controller commands | P1b |
| R2 | How does a headless caller resolve missing display context? | Require explicit output units, target and destination. Return approval-required and conflict findings without unattended acceptance | P1a |
| R3 | How should profile or post changes affect existing results? | Preserve drafts, identify stale output by digest and relevant input revisions, recheck before handoff | P1a |
| R4 | Can the 3040 review thread milling, offsets and cycles? | Verify P1c includes native cycles, repeat holes, restart candidates and the expanded fallback. Identify unverified cases | P1c |
| R5 | Can a local retract override a shared plane? | Distinguish a job default from a minimum for transfers. Review in the relevant coordinate frames. Escalate confirmed fixture conflicts separately from intentional stock overlap | P2 |
| R6 | How do locked groups, events and serials interact? | Treat a lock as one unit per blank, bind serials before ordering, expose ambiguous event counts and keep preview/regeneration from consuming numbers | P4 |
| R7 | Can optional geometry engines stay isolated? | Assess C++20 and Clipper2Z packaging, reuse rights, actual tolerance semantics and fit with optional stock. Keep a nonadaptive baseline | P1d |
| R8 | Are recovery and migration boundaries sufficient? | Use local application data by default, preserve the initial file, avoid silently overwriting an edited NGC or newer unsupported record | P2 |

## Requested response

Prioritize blocking findings, then recommended changes and questions for Jacob. For each finding include the A/P/R reference, evidence or a concrete job that exposes the issue, operator consequence and smallest viable revision. Identify existing components worth sharing and overlapping work to avoid. Give a verdict of ready for owner review, ready with changes or blocked. Record it in a linked review or the existing mill handoff. No implementation assignment is implied.
