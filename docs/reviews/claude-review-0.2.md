# Claude follow-up review of Conversational Mill 0.2

**Verdict: ready for owner review.** The 0.2 dispositions in `2167622` carry every decision from [review 0.1](claude-review-0.1.md) and Jacob's answers correctly. Codex also added two worthwhile refinements: tool-field provenance beyond a tag flag, and the G98 return plane across a cycle change. Nothing below blocks P1. The items are gaps to schedule.

Compared: Conversational-Mill `2167622`, Mach3-to-LinuxCNC `main` at `9cb6c0d`, mill GUI `claude/mill-gui-foundation` (tool parser and SIM tooling).

## Remaining gaps

| # | Ref | Gap | Smallest fix |
| --- | --- | --- | --- |
| G1 | P1c, B2/B3 | P1c requires evidence "on LinuxCNC 2.9.10", but the SIM harness and `tools/check_mill_runtime.py` are still built for 2.9.6 on Python 3.11. Cycle and helix results recorded today would be on the wrong version | Make moving the SIM harness to 2.9.10 on Python 3.13 the first P1c item, ahead of any cycle or helix evidence. This is mill-repo work |
| G2 | B1 | Codex found that the parser returns a tagged result after a numeric failure. There's a second defect: `dict(kv.split("=") ...)` in `machine/tool_shape.py::parse_comment` sits outside the `try`, so a tag item without `=` (for example `[BULL CR]`) raises an uncaught `ValueError` while the tool table is being read | Fix both in the mill before P4, with malformed-tag tests, as part of the provenance work |
| G3 | Runtime | Commissioning was retargeted twice in parallel. Codex's `9cb6c0d` marked the pin, source list and checker as legacy, while [mill PR 4](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/pull/4) ports them to trixie. The trixie repository is signed by a new 2025 key (`0CE3E444 25B11F87 1BBCC6F5 E43B5A8E 78CC2927`), so the old key and source list fail outright | PR 4 now merges `9cb6c0d` and keeps Codex's additions: the simulated-transaction review, the LinuxCNC image option, the 15.6-inch checks and the CAM-load latency checks. Use PR 4 as the single commissioning baseline |
| G4 | C2, vendoring | CAM vendors the mill's subset and preview logic, and both are about to change substantially for P1c (helices, M0/M1, G4, G55+ and cycles) | Vendor from a reviewed mill commit after the P1c changes land. Until then, P2 can generate output but can't claim subset parity |

## Agreed without change

Runtime target and temporary Python 3.11 compatibility for CAM. Separate CAM environment. The display requirement for 15.6-inch 1920 × 1080 screens: the mill GUI already plans for the panel, with `lathe_window_plan(1920, 1040)` set to maximize. The connection message set. Restart candidates evaluated by the mill, with no automatic approval. The cycle evidence matrix. Worker limits and latency under load. The C8 packaging gate.
