# Conversational Mill | Operator guide

This guide is for the person programming parts for the 3040 mill. The mill GUI loads and runs programs; this app only writes them. **Nothing here has been qualified on the powered machine yet.** Treat every program as unproven until it has been reviewed in the mill and air-cut.

## 1. Start

| Where | How |
| --- | --- |
| Mill PC (Debian 13) | Use the mill GUI's **Conversational** button, or the menu entry *Conversational Mill*, or run `convmill` |
| Windows PC | *Conversational Mill.cmd* on the desktop (offline only), or *Conversational Mill (latest)*, which fetches the newest build of a branch at each start (`packaging/windows/install-latest.ps1`; needs Git and Python 3.13; its log is `%LOCALAPPDATA%\ConversationalMill\latest\update.log`) |
| Example to explore | **Examples › Bracket (fully programmed)**, or `convmill --demo` |

The status bar shows the units, the tool data source, and either **offline** or **mill connected**. Press **F12** to show each element's code, which helps when you report a problem.

## 2. Screen layout

- **Left:** **Program** (the toolpath list; drag to reorder, untick to suppress), **Geometry** and **Setup**.
- **Middle:** the viewport. **Top**, **Front**, **Iso** and **Fit** change the view; mouse wheel zooms, drag pans, right-drag orbits. Under the view buttons: the **Material** row and the **playback** row (below).
- **Right:** the inspector, which edits whatever is selected.
- **Bottom:** **Findings** (what blocks output or needs your approval), **Table** (all toolpaths as a spreadsheet), **Sequence** and **Program output**.

## 3. A part from scratch

1. **+ Geometry** › choose a shape (rectangle, circle, slot, points, bolt circle, grid, text). Enter the dimensions you know. Blank fields are fine for now.
2. **+ Toolpath** › choose the type. It uses the selected geometry. A new toolpath copies the tool and cutting values from the last one of the same type. It never copies dimensions or depths.
3. In the inspector set the **tool**, **Surface Z** and **Bottom Z**, and the feeds and spindle speed.
4. Check **Findings**. Errors block output. Approvals (such as reordering, or corners the tool cannot reach) need **Accept**. Warnings and Info are for reading.
5. **Generate program** (Ctrl+G) posts the program in the job's display units and shows it in **Program output**. It asks nothing and writes nothing.
6. **Save** (Ctrl+S) writes the job (`.json`) and its program (`.ngc`, same name, or where Save As last put it) over the files already there. **Save As** asks for the job file and then the program file, so each can have its own name; cancel the second to save the job only. If findings block the program, Save writes the job only and says why. A saved job remembers its tool table and loads it again when reopened.
7. **Send to Edit** (mill connected) offers the file to the mill's Edit screen. The mill asks you there. It never loads or starts the program by itself.

## 4. Tools

The mill's LinuxCNC tool table is the only tool list. On Windows use **Tool table...** on the toolbar with a copy of it. A job with no table of its own (and no table you loaded before) opens with the bundled standard table: end mills 1/16" to 1/2", chamfer mills, spot drills, thread mills and common inch and metric drills. Its Z offsets are 0, so touch each tool off on the mill. Tool shapes come only from the explicit tags the mill's tool editor writes, such as `[FLAT N=3]`, `[THREAD ...]` and `[CHAMFER ...]`. An untagged tool gives a diameter only. Edit tools in the mill, never here.

A ready-to-go table ships with the app (`convmill/tools/standard.tbl`, list it with `convmill tooltable`, copy it with `convmill tooltable -o tool.tbl`): square carbide end mills T1-T11 from 1/16 to 1/2, chamfer mills T20-T25 (90, 60 and 82 deg), spot drills T28-T29, single-form thread mills T40-T44 for #2-56 to 1/2-13 and M3 to M12, inch drills from T100 (fractional, number and letter sizes for every tap and clearance hole in the hole wizard) and metric drills from T200. Every Z offset is 0: put the table in the mill's LinuxCNC config and touch each tool off there before running. `--tools standard` uses it from the command line.

## 5. Geometry tools

| Task | How |
| --- | --- |
| Import a drawing | **+ Geometry › Import DXF...**: pick units, layers, offset, rotation and mirror. Text becomes editable engraving text |
| Draw a line or an arc | **+ Geometry › Line...** or **Arc...**. Type X and Y, choose an existing point from the list, or press **Pick** and click in the view (it snaps to the marked points; Esc cancels). Arcs: start/end/centre, start/end/radius (all possible arcs are drawn: click the one you mean), three points, centre/radius/angles, or tangent to the previous segment. **Add** keeps the dialog open and the next segment continues from the end, as one open contour; it closes itself when you get back to the start |
| Cut along a drawn line or arc | Add a **Profile** to it and click the picture of the side: **Side 1** (left of the drawn direction), **Center** or **Side 2** (right). While that toolpath is selected the preview shades the chosen side and marks 1 and 2 beside the line, with an arrow for the drawn direction. For a closed shape the pictures are **Outside**, **Center** and **Inside**. Climb or conventional picks the travel direction |
| Pocket with islands, or a boss | Add a **Pocket** with the outer shape and every shape inside it. Under **Cut**, click **Pocket** (clear inside, leave the inner shapes standing) or **Boss** (keep the shapes and clear around them, out to a shape marked Boundary or by the Boss margin). Each shape has a picture choice: **Auto** (outermost is the boundary, a shape inside it is kept), **Boundary** or **Keep** |
| Hole positions from a list | **+ Geometry › Import CSV points...** |
| Start an everyday job | **Wizards › New job from a starter...**: *Plate* (face the top, cut the outline, optionally leaving a skin so the part stays held) or *Rectangular pocket*. Enter the stock size, where zero is (front left corner or centre, Z0 on top) and the cut. Tools come from the tool table with the reason listed; add holes after with the hole wizard |
| What a toolpath does | **F1** (or **Wizards › Toolpath help...**): for the selected toolpath, what it cuts, what to enter, what the planner accepts, what you should see and what goes wrong most often, with the bracket example's values |
| Holes for screws in one go | **Wizards › Hole wizard...**: say what the hole is for (clearance, thread milled, counterbored socket head, countersunk flat head, or a plain diameter), pick the screw size (#2-56 to 1/2-20, M3 to M12), the layout (centres, bolt circle or grid; a selected point set fills it in) and the depth. The review lists every toolpath it will make: spot, drill (or a helical bore with an end mill when no drill fits), thread mill, counterbore, countersink or edge chamfer, with the tool it picked from the tool table and why. A tool it can't pick stays blank with the reason. **Create** adds the circles (a linked pattern for bolt circles and grids) and the toolpaths as one group and one undo step. Sizes are common shop values: check them against the print |
| Copies, arrays, mirror, scale, circular pattern | Select a shape, then **Duplicate...** in the inspector. A linked pattern is edited as one item |
| Change a drawn line or arc | Select the contour: the view marks its start (green), end (red) and direction (arrow). Pick the **Segment** number, then **Edit…** to redraw it by its numbers (arcs by start, end and centre, by radius with the four-arc chooser, or by angles), or **Flip arc** to bulge it the other way between the same ends. A neighbouring line follows a moved end |
| Edit a contour | Inspector › **Contour**: Reverse direction, Close with a line, Open or Split at a vertex, Extend or Trim an end (± distance), Join with another open chain. **Convert to contour** first for a rectangle, circle or slot |
| Trim or extend to another shape | Inspector › **Contour** › **To** (pick the shape) › **Start** or **End**: the end runs along its line or arc to the nearest meeting point |
| Select a smooth chain | **Select tangent chain** picks the pieces joined without a corner; **Select connected chain** takes every touching piece |
| Outline lettering | Text › Font **outline**, then **Font file…** (a .ttf or .otf). Engrave follows the letter edges. **Convert to contours** makes the letters into contours to pocket or profile; the job then no longer needs the font file, which the mill PC may not have |
| Select several shapes | Ctrl+drag. Left to right takes shapes wholly inside the box; right to left takes anything it touches. Where shapes overlap, a click asks which one you mean |
| Send geometry to CAD | **+ Geometry › Export geometry as DXF...** (the selection, or everything) |

## 6. Toolpath tools

| Task | How |
| --- | --- |
| Compare and change values side by side | Bottom tab **Table**: one row per toolpath (tool, Surface/Bottom Z, feeds, spindle, depth per pass, stepover, wall allowance). Select cells in one column and type: a value, `120%`, `+=0.01` or `-=0.01`; empty clears. One undo step |
| Edit many at once | Select several toolpaths (Ctrl or Shift-click), or use **Change all with same tool / same type**. Set feeds, RPM or Z to a value, a percentage or a shift. Undo reverts it in one step |
| Separate finish pass | Tick a wall or floor finish, then **Extract wall finish** or **Extract floor finish** |
| Corners a larger tool left | Pocket › **Rest: previous tool diameter** |
| Deep pocket at a light load (adaptive) | Pocket › **Clearing: adaptive**. Set **Adaptive load** (radial width, default 10% of the tool, about 37°) and, if needed, **Engagement limit** (blank = 1.5 × target). Leave **Depth per pass** blank to cut the full depth in one level. The Findings list shows the measured maximum engagement and which engine ran. With the C++ core a 3 in pocket takes about 1 s; without it (Python engine) about 9 s |
| Keep toolpaths together | Select them › **Group these N toolpaths**. **Keep together (lock)** keeps them in order on each blank |
| Setup sheet for the machine | **Wizards › Setup sheet...** (or `convmill sheet job.json --tools tool.tbl -o sheet.html`): one printable page with the work offsets, where X0 Y0 Z0 sit on the stock, stock size and material, clamps, each tool with its deepest cut and the stick-out it needs, the toolpath order with Z and time, and anything still open. No tool offsets: the mill owns those |
| Fix a finding | Select it in **Findings**: up to three buttons appear beside it. Some make the exact change they name (*Set spindle to 24000 rpm*, *Cut in passes of 0.1250 in*, *Add rest toolpath with T3*, *Use suggested speed and feeds*) as one undo step; others take you to the field to change (*Change tool*, *Edit Bottom Z*) or open the tool table, material or hole wizard |
| Reuse settings | **Save as template...**, then **+ Toolpath › From template**. Templates never carry dimensions |
| Merge another job | **Append** |

## 7. Engraving

A **Text** shape takes one or more lines in a single-stroke font (sans, roman, times, script, gothic, plus bold versions). The layout can be a straight line or an arc around a centre: *outside* reads clockwise across the top of a ring, *inside* reads anticlockwise across the bottom. Tick **Serial number** to give every blank its own number. `{SN}` marks where the number goes, and Findings lists every number before you generate. Use an **Engrave** toolpath to cut it.

## 8. Several blanks (work offsets)

In **Setup**, enable the work offsets G54 to G59.3, one per blank. Choose the order: by blank, by toolpath, or by tool. By tool groups tool changes and asks for approval when that changes your order.

## 9. Step through the program (playback)

The playback row steps through the planned program move by move, in the order the posted program runs, tool changes and drilling cycles included.

- Drag the slider to any moment, or press **▶** (speed 1x to 500x). **◀** and **▶|** step one move; **|◀** and **▶▶** jump to the start of a toolpath. With the view focused: Left/Right arrow step, Space plays or pauses, Page Up/Down jump between toolpaths. Picking a toolpath in the Program list while playing back jumps to it.
- The path cut so far is drawn in its colours, the rest faint, and the tool (its diameter and flute length, pointed for drills, spot drills, V-bits and chamfer mills) where it is. The line shows the toolpath, work offset, tool, what the move is (cut, entry, plunge, rapid...) with its feed, the position and the time into the program on the same clock as the run-time estimate.
- With **Material** on, the stock is cut as the tool moves. The material slider hides meanwhile, and Shift+drag box queries use the moment shown.
- After **Generate program**, the **Program output** tab selects the block of the toolpath being played.
- At the right end of the slider (the default) the view shows the whole program as before.

## 10. Stock and material simulation (optional)

**Setup › Simulate material** sets a block or round bar, or **Use as stock outline** on any closed shape. Then tick **Material** above the viewport and drag the slider to step through the toolpaths. The stock is drawn shaded in every view, so pockets, bores and walls read in **Iso** and **Front** as well as **Top**; a cut through the stock shows as a hole.

- The info line flags rapids through material and cuts into **fixtures** (clamps you add in Setup).
- Shift+drag a box in the top view to see what is left inside it.
- The simulation is a coarse height map: **it cannot prove clearance**.

## 10a. Review and hand-edit the program (Edit NGC, Ctrl+E)

Works offline; no mill connection needed (Send to Edit is the one that needs the mill).

1. Press **Edit NGC**. If the program is not generated yet it is generated first (preview only, nothing is written).
2. The window shows the program text on the left and a backplot of the text **as edited** on the right. Move the cursor and that line's motion is highlighted. Top / Front / Iso / Fit as in the main view.
3. Edit freely (Undo/Redo, Ctrl+F find, Ctrl+H replace, Replace all is one Undo). About a third of a second after you stop typing, the program is read again:
   - **Checks**: feed moves with no F or the spindle off, F above the machine max, S above the spindle max, arcs whose end is off the circle or with no centre, rapids through material nothing has cut yet (stock top taken as Z0), unknown G/M codes, tools not in the tool table, cutting without G43, code after M2, missing G20/G21 or M2. Click a check (or press F8) to jump to its line. A dot in the gutter marks a line with a check.
   - **Changes**: every edit against the program as opened; a green bar in the gutter marks changed lines.
   - **Summary**: tools in order with speeds, feeds, deepest Z and work offsets, the cutting extents and a motion time.
   - **Checklist**: things to confirm before running, filled in from the program. Tick them as you review (practice aid; not saved).
4. **Save edited as** writes a separate `.ngc` (default `<program>-edited.ngc`) with a first line saying it is a hand edit. It refuses the job's own program file, because Save in the main window rewrites that file from the job and would lose the edits. To keep a change for good, change the job and generate again.
5. **Open NGC** reviews any other program file the same way.

The reader is an offline aid, not LinuxCNC: parameters, O-words, G28/G30/G92 and cutter compensation are flagged as "not interpreted". LinuxCNC SIM or the mill's Edit tab stays the final check. Same checks from a terminal: `python -m convmill review program.ngc --tools tool.tbl`.

## 11. Saving and recovery

- **Save** keeps the job (`.json`). Every save also goes into a ten-version history in the app data folder.
- After a crash, the next start offers to recover the unsaved work as a draft, naming the job, its file and when it was autosaved. Your saved file stays unchanged. The draft counts as unsaved work (closing it asks first), and **Save** offers its original file. If several jobs were recovered, one is offered per start; the others wait.
- Accepting an approval is a change to save: closing the job asks first.
- If an NGC file was edited by hand, generating again asks before replacing it (Save As, Overwrite or Cancel).

App data: `~/.local/share/conversational-mill` (Linux), `%LOCALAPPDATA%\ConversationalMill` (Windows).

## 12. Install, update and roll back

**Mill PC (Debian 13):**

```text
sudo apt install python3-venv python3-pyqt5 python3-numpy
git -C ~/Conversational-Mill pull                 # or unpack a release
~/Conversational-Mill/packaging/linux/install.sh  # install or update
convmill doctor                                    # check the runtime
```

- **Roll back:** check out the previous commit or tag, then run `install.sh` again. `install.sh --uninstall` removes the app and keeps your jobs, history and templates.
- **Mill INI:** `[DISPLAY] CONVERSATIONAL_CAM = ~/.local/bin/convmill`.

**Windows:** unzip the *Conversational-Mill-windows* build over the old folder. To roll back, keep the previous zip and unzip it again. Jobs are plain JSON and open in either version. A newer job opens read-only in an older app.

## 13. If something goes wrong

An unexpected error no longer closes the app: it shows a message, the app keeps running (save your job), and the details go to `logs/errors.log` in the app data folder (Windows `%LOCALAPPDATA%\ConversationalMill`, Debian `~/.local/share/conversational-mill`). A hard crash leaves `logs/fatal.log`, and the next start says so. Send the file with a note of what you were doing.

## 14. Limits to keep in mind

- The tool change sequence (`G53 G0 Z0`, `T M6`, `G43 H`) is **provisional** until a safe G53 height is confirmed on the machine.
- The spindle range 3000 to 24000 rpm is a placeholder.
- Pattern subroutines are opt-in, per machine profile. Inline output is the default.
- Adaptive clearing: no rest machining or stock awareness yet; without the C++ core (`convmill doctor` says) it is several times slower (see [adaptive design](adaptive-design.md)).
