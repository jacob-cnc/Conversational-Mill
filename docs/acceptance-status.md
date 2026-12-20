# Acceptance status (interim) | 2026-12-17

This is an interim A1 to A8 status for the CAM work on branch `claude/project-thread-yn7n9i` (draft PR #2). It sorts each result by how it was checked. It is not the P6 release summary: P6 needs the target PC, measurements and Jacob's review. **No SIM result authorizes live machining.** Machine commissioning stays separate.

Evidence levels:

- **Offline**: unit test or headless CLI run on Python 3.11 and 3.13 (CI), plus the Windows bundle smoke test.
- **SIM**: the actual LinuxCNC 2.9.10 interpreter in the mill's SIM configuration (SIM test thread). See `agent-sync/claude-cam.md`, section Evidence.
- **Unavailable**: needs the target PC, the powered machine or a person, so it cannot be checked from here.
- **Deferred**: not built yet, or deliberately left for later.

## Versions

| Item | Version |
| --- | --- |
| Target | Debian 13, LinuxCNC 2.9.10, Python 3.13, python3-pyqt5 5.15.11 (mill first; lathe later) |
| Compatibility | Python 3.11 (headless tests pass; CI matrix 3.11 and 3.13) |
| Windows bundle | Python 3.13, PyQt5 5.15.11, PyInstaller 6.22.3 (`packaging/requirements-windows.txt`) |
| Optional libraries | ezdxf 1.4.5 (DXF), pyclipper 1.4.0 (irregular offsets), numpy (material simulation) |
| Post | Protected LinuxCNC post 1.0.0 |
| Mill side | Live link vendored at mill 52b2534 / c3615e1; tool tags mirrored at mill 0db72a0 |

Run `convmill doctor` on any machine to check its runtime.

## A1. Product boundary

| Result | Level |
| --- | --- |
| Standalone app; mill GUI keeps machine commands, Load and Start | Offline (no machine imports anywhere in `convmill/`); SIM (Send to Edit never loaded or started a program) |
| Launch or focus from the mill's Conversational entry; Return to Mill | SIM (round trip 07:00Z) |
| Single pocket without sketch or stock | Offline (`convmill/examples/bracket-*.json`) |
| Windows offline programming | Offline (CI bundle, smoke test) |
| Debian install and menu entry | Offline (`packaging/linux/install.sh` in a clean home); Unavailable on the target PC |

## A2. Execution model

| Result | Level |
| --- | --- |
| Headless core runs without Qt, LinuxCNC or a display | Offline (CI headless step without third-party packages) |
| GUI and CLI share one pipeline and the same findings | Offline |
| Long work off the UI thread, stale results discarded | Offline (worker revision check) |
| Optional libraries missing are reported, not hidden | Offline (`doctor`, Info findings) |

## A3. Job lifecycle

| Result | Level |
| --- | --- |
| Versioned JSON job, three completeness levels, unknown fields kept, newer schema read-only | Offline |
| inspect / validate / generate / send CLI | Offline; `send` also SIM |
| Only explicit generation writes NGC; modified NGC gets Save As, Overwrite or Cancel | Offline |
| Ten-save history and separate autosave | Offline |
| Append another job without duplicating geometry | Offline |
| Unexpected shutdown recovery on the target PC | Unavailable |

## A4. Geometry and selection

| Result | Level |
| --- | --- |
| Rectangles, circles, slots, point lists, bolt circles, grids, contours, text | Offline |
| DXF import (analytic arcs, 0.002 mm bound, layers, islands) | Offline |
| CSV point import | Offline |
| Copy, array, mirror, rotate, scale; linked circular and grid patterns | Offline; pattern subroutine output also SIM (06:37Z) |
| Shared features, Make Independent, affected-operation prompts | Offline |
| DXF export (exact outlines, round trip tested) | Offline |
| Contour edits: join, split, close, reverse, extend or trim an end, convert shape to contour | Offline |
| Draw lines and arcs (typed, existing-point list, pick with snap; arc by centre, radius with candidate chooser, three points, angles, tangent), chained into one contour | Offline |
| Profile left/right of an open chain (exact offset with true arcs, gouge check) | Offline |
| Window/crossing selection (Ctrl+drag), stacked-hit chooser | Offline |
| Same-diameter and connected-chain selection | Offline |
| Trim or extend an end to another entity; tangent-only chain selection | Offline |

## A5. Machining intent

| Family | Level |
| --- | --- |
| Facing, pockets (incl. irregular with islands), profiles and slots | Offline; bracket also SIM |
| Drilling G81/G82/G83/G73 native and expanded | Offline; native cycles SIM in inch and mm |
| Thread milling (required for first release), chamfer | Offline; bracket thread case SIM |
| Engraving: 8 Hershey single-stroke fonts, multi-line, straight or arc text, mirror, serial numbers per blank listed before output | Offline; SIM (inch and mm, 09:09Z) |
| Comments, pauses, optional stops, custom blocks | Offline; M1 + MSG SIM |
| Operation memory, templates (never dimensions), bulk edit (set, percent, shift) with one undo | Offline |
| Finishing extraction (wall or floor finish into its own operation, shared geometry, allowances kept) | Offline |
| Change All by same tool or type (through the bulk panel) | Offline |
| Serial carry-over to the next run (explicit Continue numbering) | Offline |
| Spreadsheet-style operation table (multi-cell set, percent, shift; one undo) | Offline |
| Outline (TrueType/OpenType) fonts: engrave edges, convert to contours for pocket/profile (letter holes become islands) | Offline; font file must exist on the PC, or convert first |
| Rest machining (pocket, previous tool diameter) | Offline; SIM 09:09Z ([P1d note](p1d-adaptive-rest.md): GO) |
| Adaptive clearing | Offline, phase 1 Python reference engine ([design](adaptive-design.md)); C++ core is phase 2; not yet SIM-run |

## A6. Scheduling, output and review

| Result | Level |
| --- | --- |
| By blank, by operation, by tool, barriers, reorder approval | Offline |
| Groups; locked groups stay together; disabled groups suppress members | Offline |
| Line map and restart candidates | Offline; SIM Run from line at pattern calls |
| Inline output by default, parameter subroutines opt-in (Jacob 07:15Z) | Offline; SIM for the sub form |
| Interpreting posted bytes with the mill's subset | SIM (bracket accepted at mill f8f7d27) |
| The 12-pair A/B/C/D exit case from P4 (12 pairs per mode, reorder approval, locked group, barrier, stable serials) | Offline (`test_p4_sequencing_exit_case`) |

## A7. Stock, fixtures and tools

| Result | Level |
| --- | --- |
| Optional block, cylinder or extruded outline stock (any closed shape, e.g. DXF), per-blank history, playback slider, hover Z | Offline (numpy height map) |
| Rapids through material flagged | Offline |
| Block and cylinder fixtures, per blank or once, cut and rapid hits flagged | Offline |
| Tool contract (THREAD, CHAMFER, V=1), invalid tags never drive motion | Offline; mill mirror matches |
| Response time and memory on the target PC | Unavailable |
| Region query (Shift+drag): area, share cut, Z range, removed volume, unknown ops | Offline |

## A8. Deployment and review boundary

| Result | Level |
| --- | --- |
| Local link, 0600 endpoint, mutual HMAC, six message kinds | Offline + SIM |
| Exact target binding (post linuxcnc, machine_id industry-mill-3040) | Offline + SIM |
| Unsaved Edit, busy, decline and stale offers refused | SIM |
| CAM closing leaves the mill and its program intact | SIM (accept-only path); crash case Unavailable |
| Latency under load, real-time core exclusion (C6) | Unavailable |
| 1080p restore cases on two screens (C5) | Partly offline (saved layout used only if it fits); physical screens Unavailable |

## Open items for Jacob

1. Tool change `G53 G0 Z0 / T M6 / G43 H` stays provisional until a safe G53 Z is confirmed on the powered machine.
2. Spindle range 3000 to 24000 rpm is a placeholder.
3. Licence: the app is MIT (`LICENSE`, Jacob 2026-12-17). Bundled libraries: PyQt5 (GPL v3, so the Windows bundle as a whole is distributed under GPL v3 terms; the MIT code is compatible), ezdxf (MIT), pyclipper (MIT), numpy (BSD) and the Hershey fonts (permissive, see `convmill/geometry/fonts/NOTICE.txt`).
4. Operator guide with install, update and rollback: [operator-guide.md](operator-guide.md). It still needs a pass on the target PC.
