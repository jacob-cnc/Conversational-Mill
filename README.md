# Conversational Mill

Standalone, general-purpose conversational milling CAM for 2.5D work. The first supported machine is the **3040 mill running LinuxCNC**. The mill GUI ([Mach3-to-LinuxCNC](https://github.com/jacob-cnc/Mach3-to-LinuxCNC)) stays the only machine client: this application never loads or starts a program.

## Run it

```text
python -m convmill                       # workspace (needs PyQt5)
python -m convmill --demo                # open the bracket example as an unsaved draft
python -m convmill inspect  examples/bracket.json
python -m convmill validate examples/bracket.json --tools examples/tool.tbl
python -m convmill generate examples/bracket.json --tools examples/tool.tbl --units inch -o bracket.ngc
```

The headless core (everything except `convmill/gui`) uses only the Python standard library and runs on Python 3.11 and 3.13. The GUI needs PyQt5 5.15 (Debian 13: `python3-pyqt5`). On Windows, CI builds a self-contained bundle (artifact `Conversational-Mill-windows`), or run `packaging\build_windows.bat`.

Tests are intentionally light: `python -m pytest -q`.

### Visual debug codes (F12)

F12 shows a short code (`P3`, `I22`) on every panel and control so a change
request can name the element; Shift+F12 opens a legend. Codes are kept in
`convmill/gui/inspect_codes.json`, append-only, so a code never changes meaning.

```text
python -m convmill --demo --inspect-sheet DIR    # every tab with/without codes + names.txt
python -m convmill.gui.inspect --update-codes    # register codes for new elements (commit the json)
```

## Layout

| Package | Owns |
| --- | --- |
| `convmill/core` | Records, job schema v1, units (inches internally), persistence, digests |
| `convmill/geometry` | Analytic shapes with exact offsets, feature kinds and point patterns |
| `convmill/tools` | LinuxCNC tool table reading and the strict explicit tool field contract |
| `convmill/operations` | Typed machining intent and manual events (no motion, no G-code) |
| `convmill/planning` | Input resolution, scheduling, strategies, move representation, estimates |
| `convmill/posts` | The protected LinuxCNC post and expanded cycle equivalents |
| `convmill/validation` | Findings and approvals shared by GUI and CLI |
| `convmill/profiles` | Protected factory profiles and user copies |
| `convmill/simulation` | Planned path preview data |
| `convmill/app` | The workspace service, edits, local storage |
| `convmill/gui` | PyQt5 workspace |

Implementation status and open architecture questions: [agent-sync/claude-cam.md](agent-sync/claude-cam.md).

## Design documents

1. [Architecture specification](docs/architecture.md)
2. [Phased implementation plan and acceptance criteria](docs/implementation-plan.md)
3. [Review decisions 0.2](docs/review-decisions.md)
4. [Machine profiles and integration boundary](docs/machine-profiles.md)
5. [Postprocessor and program readability](docs/postprocessor.md)
6. [Project portability, recovery and revision history](docs/project-portability.md)
7. Reviews: [0.1](docs/reviews/claude-review-0.1.md), [0.2](docs/reviews/claude-review-0.2.md)

## Planning record

The agreed requirements and research are pinned to the original review for traceability:

- [Conversational requirements and operation catalog](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/conversational.md)
- [Backend capability matrix and adaptive feasibility](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/backend-capabilities.md)
- [DXF reuse](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/dxf-reuse.md)
- [Stock research](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/stock-research.md)
