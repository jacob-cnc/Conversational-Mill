# Review decisions 0.2

Planning baseline following [Claude's review and Jacob's dispositions](https://github.com/jacob-cnc/Conversational-Mill/blob/5a54ba1/docs/reviews/claude-review-0.1.md). This supersedes conflicting 0.1 proposals. Implementation and machine release remain separate decisions. P2 retains its full scope.

## Runtime and shop displays

Target **Debian 13 Trixie, LinuxCNC 2.9.10, Python 3.13 and PyQt5**. Mill first. Jacob owns the subsequent lathe migration. The controller GUI uses the distribution interpreter and matching LinuxCNC bindings. Standalone CAM has its own environment without a LinuxCNC import requirement. Retain temporary Python 3.11 compatibility for CAM until the lathe transition. See the [mill qualification record](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/main/commissioning/pc/runtime-deps.md). Record actual installed builds, licenses and platform artifacts at P1a. Recheck at P6.

**C5. The two 15.6-inch 1920 × 1080 shop screens come first.** Use 96 logical DPI for reference layout testing. Fit the available desktop after window decorations and desktop panels. The default layout must expose primary actions, readable values, the operation tree and viewport without manual resizing. A larger screen may offer more space but must never dictate the minimum size.

Save window and splitter preferences per display configuration. Restore a valid layout for the current screen. If a display disappears or scale changes, constrain bounds to the available desktop and recover the shop layout automatically. Keep dialogs visible. Exercise fresh launch, repeated launch, return from maximized 4K at high scaling, unplugging a second screen and reconnecting to 1080p on both platforms. No resizing or layout reset by the operator on the shop screens. Resolve compromises on other displays.

## Tool fields

**B1.** The mill owns the single tool table. Native dimensions and explicitly confirmed, versioned, valid fields can inform a calculation. The current [parser](https://github.com/jacob-cnc/Mach3-to-LinuxCNC/blob/1633f1f/machine/tool_shape.py) can return a tagged result after a numeric conversion failure. Require field validation and provenance beyond a tag flag. Saving a guessed type or nominal drawing value must not silently promote it to confirmed data.

Before P4 support thread mill form, pitch or range, single/multi-form, tooth length, offset and relevant reach, and chamfer angle and tip diameter. Display consumed values, flag explicit operation overrides and invalidate affected results when a consumed field changes. Ask only for missing required values. Leave unrelated operations usable. Test malformed, legacy, explicitly confirmed and changed records.

## SIM coverage and restart

**B2, B3, C4, C7.** Expand the mill review path. The existing subset is a baseline for change, never a reason to reduce the P2 bracket. Use the actual LinuxCNC 2.9.10 interpreter on Linux SIM. Clearly identify Windows preview as local approximation. Reuse the mill's posted-byte interpretation instead of adding a third interpreter.

| P1c coverage | Required evidence |
| --- | --- |
| Single-turn helical arcs, M0/M1, G4, G54 through G59.3 | Subset, preview, state changes, supported restart boundaries and negative cases in SIM |
| Native G73/G81/G82/G83 | Compare preview with rs274 canonical moves for both units, G98/G99, individual and consecutive holes, modal values, cycle changes, cancellation and re-entry |
| Expanded fallback | Compare physical intent, dwell, retract, end position and outgoing state for equivalent representations. Refuse unrepresentable combinations |
| Restart | Compare resuming at an eligible hole with the corresponding uninterrupted sequence, including original return plane, inherited words, tooling and offsets. Reject unresolved state |

See [LinuxCNC return-mode semantics](https://linuxcnc.org/docs/stable/html/gcode/g-code.html#gcode:g98-g99). A cycle change can preserve the original G98 plane. Test that explicitly. First scope is absolute-mode drilling. Keep incremental cycles, L repeats and multi-turn arcs outside the initial accepted subset until separately reviewed.

CAM identifies **restart candidates** in the exact output's line map. The mill independently evaluates preferred, conditional and unsupported requests against current state, setup, prior machining and required operator interventions. No automatic approval at operation boundaries. Do not offer mid-peck or unresolved mid-helix recovery. Invalidate stale mappings after manual edits. Keep Load and Start separate.

## Shared components and synchronization

**C1, C2.** Use a versioned local connection with standard-library transport, authenticated local endpoints and bounded JSON byte messages. Keep executable object serialization out of the interface. Restrict requests to hello, snapshot, request_snapshot, open_for_review, review_result and focus. On disconnect or incompatible versions, preserve drafts and withhold connected actions.

| Authoritative owner | Consumer |
| --- | --- |
| Conversational-Mill | Mill GUI vendors a pinned pure-Python contract package for records and schemas |
| Mach3-to-LinuxCNC | CAM pins the subset and preview logic, tool parsing and any reused widgets. Keep UI imports outside the headless core |

For each copy record upstream repository, full commit, path, version, license, file hash and local changes. Update upstream first. Refresh from a reviewed commit, compare the diff and run shared example checks on both sides. CI verifies hashes and contract compatibility, flags newer incompatible upstream interfaces and blocks unreviewed drift. Do not import a consumer's vendored copy back into its owner.

## Resource and packaging checks

**C6.** Limit CAM worker count and priority on the controller. Exclude measured real-time cores for launcher and direct desktop starts. Compare idle and loaded latency histograms and GUI poll age with the same machine configuration. Record results before qualification.

**C8.** Check isolated C++20/Clipper2Z builds on Debian and Windows MSVC, including frozen application packaging, at P1d. Track adaptive and rest independently by platform. Keep the core release usable on both. If parity fails, defer the affected optional capability from the common release and retain a working platform candidate for separate qualification. A missing engine must stay visible and never silently change a strategy.
