# Postprocessor and program readability

## Agreed first release

Use a common ordered representation of positioning, cutting moves, arcs, helices, tool changes, feed and spindle changes, work offsets, drilling cycles, pauses and operation identifiers. Preserve operation intent through planning. Use native LinuxCNC cycles where supported and equivalent expanded moves otherwise. Preview the actual posted revision for final review.

Ship one protected LinuxCNC post. Include native G73/G81/G82/G83 with G98/G99 on the 3040 and verified expanded fallback where needed. Export restart candidates bound to the posted revision. The receiving GUI independently evaluates each request under the [SIM and restart contract](review-decisions.md#sim-coverage-and-restart). Allow profile preferences for header, tool list, operation comments, runtime estimate, line numbers, validated numerical precision, supported arc formats and use of supported canned cycles. Output units follow the GUI at generation. Keep controller capabilities separate from presentation settings. Defer user-executable posts.

Header and footer customization is limited to presentation and informational comments. Emit user text as inert comments, including every line of multiline text. Keep required program setup and termination under post control. Place user G-code only in named custom blocks in the operation tree. Never treat an imported header or footer as executable text.

## Proposed mill comment style

Adapt the lathe [writer](https://github.com/jacob-cnc/Industry-CAM-Engine/blob/ff97050/outputs/gcode_writer.py) and [Bearing Sleeves example](https://github.com/jacob-cnc/Industry-CAM-Engine/blob/ff97050/reference/CAD%20Reference/Engine%20Output/Conv%20Tests/Bearing%20Sleeves.ngc). Keep semicolon comments, prominent section dividers, numbered passes and short inline explanations at meaningful transitions. When enabled, use line numbers spaced by ten. Avoid narrating every segment.

Illustrative comments only, with no motion commands.

```text
; Conversational Mill - Bracket OP1 - Revision 7
; Units: inch
; Machine: 3040 | Post: LinuxCNC
; Work offsets: G54, G55 | Order: By tool
;
; === TOOL LIST ===
; T3  End mill  D0.25000
;
; === OP 04 | Bearing pocket | G55 | T3 ===
; Feature: P12 | Placement: 2 of 2
; Surface Z: 0.00000 | Bottom Z: -0.50000
; === ROUGHING | PASS 2 OF 4 ===
; === WALL FINISH ===
; === END OP 04 | G55 ===
```

Include generation date, post and profile versions, operation summary and optional estimated time in the full header. Group effective feeds and RPM by move purpose. Label surface, feed start, retract and target separately. Include the resolved serial when applicable. Omit irrelevant fields. Keep stable operation and placement IDs in the revision's line map even when comments are disabled. Unlike the lathe's [header reader](https://github.com/jacob-cnc/Industry-CAM-Engine/blob/ff97050/outputs/program_header.py), keep the JSON authoritative for editable stock and setup data.

## Agreed manual events and reusable templates

Support comments, mandatory pauses, optional stops and custom G-code blocks as named operations. Provide an inline syntax-highlighted editor for custom blocks. Allow renaming, reordering, duplication, suppression and grouping. Preserve authored text separately from generated sections.

Let the operator choose once per program, once per work offset or once per tool group. Show the resolved count and each occurrence in the sequence preview. Mandatory pauses and custom blocks are sequencing barriers by default. Tool grouping must not move operations across a barrier. Allow explicit movable status while respecting locked groups. An inspection between roughing and finishing must stay between them.

Export named custom blocks as reusable templates through the existing conversational JSON format. Retain the event name, type, content, frequency and barrier setting. Import an independent editable copy into the operation tree. Recompute occurrences for the destination job. Never import approvals or execute content on import.

## Agreed preview coverage

| Interpreter result | Review behavior |
| --- | --- |
| Fully interpreted | Include modeled effects in preview and simulation |
| Partially interpreted | Identify which checks or effects are unavailable |
| Unresolved state | Mark downstream results incomplete from the first affected operation. Never assume the incoming state survived unchanged |

Keep editing and inspection available in every case. Preserve the controller's independent program review.

## Agreed units in reusable blocks

The GUI unit toggle selects output units at generation. Preserve custom G-code verbatim, including on import and after display unit changes. Store each block's unit designation in the job and template. Inch and metric blocks flag a mismatch with the selected output units. Unspecified units require review before generation. Unit-independent blocks skip this warning. Never automatically convert manual G-code.
