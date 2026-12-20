# Conversational Mill

Standalone, general-purpose conversational milling CAM for 2.5D work. The first supported machine is the **3040 mill running LinuxCNC**. The mill GUI ([Mach3-to-LinuxCNC](https://github.com/jacob-cnc/Mach3-to-LinuxCNC)) stays the only machine client: this application never loads or starts a program.

## Run it

```text
python -m convmill                       # workspace (needs PyQt5)
python -m convmill --demo                # open the bracket example as an unsaved draft
python -m convmill inspect  convmill/examples/bracket.json
python -m convmill validate convmill/examples/bracket.json --tools convmill/examples/tool.tbl
python -m convmill generate convmill/examples/bracket.json --tools convmill/examples/tool.tbl --units inch -o bracket.ngc
python -m convmill send     convmill/examples/bracket.json      # Send to Edit (running mill GUI), prints its answer
python -m convmill doctor                              # check Python, PyQt5 and optional libraries
```

The headless core (everything except `convmill/gui`) uses only the Python standard library and runs on Python 3.11 and 3.13. The GUI needs PyQt5 5.15 (Debian 13: `python3-pyqt5`). On Windows, CI builds a self-contained bundle (artifact `Conversational-Mill-windows`), or run `packaging\build_windows.bat`.

### Install on the mill PC (Debian 13)

```text
sudo apt install python3-venv python3-pyqt5 python3-numpy
packaging/linux/install.sh          # per user, no root; --uninstall removes it
```

This makes a venv that uses Debian's PyQt5 5.15.11 and numpy (Debian 13 forbids pip into the system Python), pip-installs this checkout with ezdxf and pyclipper, links `~/.local/bin/convmill`, adds a menu entry, runs `convmill doctor`, and prints the line for the mill INI (`[DISPLAY] CONVERSATIONAL_CAM = ~/.local/bin/convmill`). Offline, it installs without ezdxf/pyclipper and `doctor` says what is off. Jobs, history and templates live in `~/.local/share/conversational-mill` and survive an uninstall.

Tests are intentionally light: `python -m pytest -q`.

### Live link to the mill

CAM connects to the mill GUI by itself when the mill is running (local,
authenticated; contract in `convmill/link/protocol.py`). The mill's tool
table then arrives live, and **Send to Edit** asks the mill's Edit tab to
open the last generated program for review; it never loads or starts it.
`--offline` skips the link. Without a mill, a stand-in shows the flow:

```text
python -m convmill.link.testmill --tools convmill/examples/tool.tbl   # in one terminal
python -m convmill --demo                                     # in another
```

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
| `convmill/app` | The workspace service, edits, local storage, Send to Edit |
| `convmill/link` | Live link contract and transport (stdlib only; the mill vendors it) |
| `convmill/gui` | PyQt5 workspace |

Implementation status and open architecture questions: [agent-sync/claude-cam.md](agent-sync/claude-cam.md).

## Design documents

- [Operator guide](docs/operator-guide.md): using the app, install, update and rollback
- [P1d adaptive and rest feasibility](docs/p1d-adaptive-rest.md): rest GO (done), adaptive deferred
- [Acceptance status (interim)](docs/acceptance-status.md): A1 to A8 results by evidence level (offline, SIM, unavailable, deferred)

1. [Architecture specification](docs/architecture.md)
2. [Phased implementation plan and acceptance criteria](docs/implementation-plan.md)
3. [Review decisions 0.2](docs/review-decisions.md)
4. [Machine profiles and integration boundary](docs/machine-profiles.md)
5. [Postprocessor and program readability](docs/postprocessor.md)
6. [Project portability, recovery and revision history](docs/project-portability.md)
7. [Lessons from the lathe CAM](docs/lathe-lessons.md)
8. Reviews: [0.1](docs/reviews/claude-review-0.1.md), [0.2](docs/reviews/claude-review-0.2.md)

## Planning record

The agreed requirements and research are pinned to the original review for traceability:

- [Conversational requirements and operation catalog](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/conversational.md)
- [Backend capability matrix and adaptive feasibility](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/backend-capabilities.md)
- [DXF reuse](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/dxf-reuse.md)
- [Stock research](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/d2f2af8/docs/cam/stock-research.md)

## Licence

MIT, see [LICENSE](LICENSE). The Hershey fonts keep their own notice ([NOTICE.txt](convmill/geometry/fonts/NOTICE.txt)). The Windows bundle includes PyQt5, which is GPL v3.
