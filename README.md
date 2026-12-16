<p align="center">
  <img src="edgeburn/assets/icon.png" width="104" alt="Edge Burn icon">
</p>

<h1 align="center">Edge Burn</h1>

<p align="center">
  <b>Laser control for GRBL machines, built around getting the cut right the first time.</b><br>
  by <a href="https://edgekinetica.com">Edge Kinetica</a>
</p>

<p align="center">
  <a href="../../actions/workflows/system-test.yml"><img alt="System test on Windows and Linux" src="../../actions/workflows/system-test.yml/badge.svg"></a>
  <img alt="Windows 10/11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-1a1a1f?style=flat-square&logo=windows&logoColor=white">
  <img alt="GRBL 1.1" src="https://img.shields.io/badge/GRBL-1.1%20%C2%B7%20FluidNC%20%C2%B7%20ESP3D-e3122b?style=flat-square">
  <img alt="USB and WiFi" src="https://img.shields.io/badge/link-USB%20%2B%20WiFi-e3122b?style=flat-square">
  <img alt="Python 3.12, Qt 6" src="https://img.shields.io/badge/Python%203.12-Qt%206-1a1a1f?style=flat-square&logo=qt&logoColor=white">
</p>

![Edge Burn main window with a layered job loaded](docs/img/main.png)

Edge Burn is a desktop program for diode and CO₂ lasers running **GRBL**, such as the Atomstack A10, MKS DLC32 and
FluidNC boards. It uses the familiar LaserGRBL layout, but it's built around **editing and checking the job before it
burns**, and around **not losing a plate** when something goes wrong mid-cut:

- **Edit the layout:** open an SVG, then move shapes, fix broken paths, restack layers and groups like in Inkscape,
  and give each shape a cut style (engrave, score, cut, double cut…).
- **Check before you cut:** a live, colour-coded preview of the actual toolpath, and a bed check that won't let the
  head leave the bed.
- **Cut parts to size:** kerf compensation puts the beam on the right side of the line, so parts and holes come
  out at their drawn size. Overcut makes sure every loop closes.
- **Arm before it burns:** the laser can only switch on after a red warning to close the machine and put goggles on,
  and a deliberate drag of the goggles onto the Edge Burn avatar's face. Watchdogs stop the laser if the software
  freezes or crashes.
- **Stream safely:** a cable dropout or WiFi glitch is detected, the job stops cleanly, and it **resumes from the
  exact point it stopped**, with the laser off on the way there.
- **Find the laser automatically:** over USB or WiFi, including a network-wide "Discover lasers" scan and one-click
  WiFi setup for ESP32 laser boards.
- **Everything LaserGRBL does for vector work:** open and run existing G-code files, power-vs-speed and cutting test
  plates, custom G-code buttons, run from a chosen point, auto-cooling breaks, a laser-hours counter, $$ import /
  export, sounds and your own keyboard shortcuts.

It's a native Windows program (its own window, no browser) and comes as a single-file installer.

> **📖 Full documentation: the [Edge Burn handbook](docs/README.md)**, from installing and a step-by-step
> [first test on your laser](docs/02-first-test-on-your-laser.md) to the [G-code reference](docs/08-gcode-reference.md)
> and the [developer guide](docs/10-developer-guide.md). What changed in each version: [CHANGELOG](CHANGELOG.md).
>
> **Status:** tested extensively against a simulated GRBL laser (300+ automated checks, 17 link-failure scenarios),
> not yet on a real machine. Please follow the [first-test checklist](docs/02-first-test-on-your-laser.md) for your
> first session.

---

## Contents
- [Features](#features): [laser safety](#laser-safety-arm-before-burn-watchdogs-if-anything-fails) ·
  [themes](#two-themes-night-and-studio) · [G-code files](#open-and-run-g-code-files) · [test patterns](#test-patterns) ·
  [custom buttons](#custom-buttons) · [run from a point](#run-from-a-chosen-point) · [auto-cooling](#auto-cooling)
- [Install](#install)
- [Quick start](#quick-start)
- [Connecting your laser](#connecting-your-laser)
- [Reference](#reference): [shortcuts](#keyboard-and-mouse) · [presets, kerf and overcut](#cut-styles-kerf-and-overcut) ·
  [bed check](#bed-check) · [failsafes](#streaming-failsafes) · [Discover lasers](#discover-lasers) ·
  [project explorer](#project-explorer) · [numpad jog](#numpad-jog) · [files](#files-and-settings)
- [Testing](#testing) · [Building](#building-from-source) · [Project layout](#project-layout) · [Credits](#credits)
- **[Handbook](docs/README.md)** · [Changelog](CHANGELOG.md)

---

## Features

### Laser safety: arm before burn, watchdogs if anything fails
Nothing that can switch the laser on is sent until you arm it. A red warning reminds you to close the machine and
make sure everyone has laser goggles on, and arming means **dragging the goggles onto her face** along the
arrow. There is no default
button: Enter, Return and Space do nothing, and Esc cancels with the laser off. It asks before every job, every
resume, every *continue* after HOLD, and every console command that could fire (M3/M4). Arming ends when the
plate is finished (the laser is explicitly switched off), stopped, interrupted or disconnected, and on HOLD.

<p><img src="docs/img/arm_dialog.png" width="460" alt="Laser safety dialog: red warning and the goggles slider"></p>

If the software fails mid-job, watchdogs stop the laser. Every row is tested on every update by the
[crash matrix](CRASH_MATRIX.md) (the real app, mid-cut on the simulated laser, crashed, killed, frozen and closed in
28 ways over WiFi and USB):

| Failure | What stops the laser | Laser dark after (simulated) |
|---|---|---|
| Edge Burn freezes | a watchdog thread writes feed hold, reset and M5 straight to the connection after 2 s; meanwhile the controller runs out of queued moves | < 0.5 s |
| Edge Burn freezes completely (every thread) | the watchdog processes after 4 s; the controller runs out of queued moves first; on waking, Edge Burn stops the job before streaming on | < 0.5 s |
| Edge Burn crashes or is killed | a pair of watchdog processes that also restart each other: one connects and sends the same | ~0.2 s |
| The laser was off for more than 5 s (hold, cooling, machine stop, stall) | arming lapses; continuing needs the prompt; a long hold is flushed so even the machine's resume button can't restart it; the streamer refuses burn moves unless armed | — |
| Unhandled error, closing, disconnecting, Windows shutdown | feed hold, reset and M5 written straight to the link on the way out | immediately |
| Laser reported on with no job running | idle monitor sends M5 | < 2 s |
| PC dies outright (power, blue screen) | the machine itself: GRBL laser mode with M4 goes dark when the head stops, and the controller is never more than ~3 s ahead (burn moves are split into ≤ 1 s pieces) | ~3 s |
| Laser mode off (`$32=0`), or a G-code file that uses M3 | checked before every job: with laser mode off the job doesn't start (Edge Burn offers to switch it on); for an M3 file it asks whether to run it with M4 instead | — |

The power and speed sliders are overrides for a running job (10–200 %); they never switch the laser on.


Layers and groups from Inkscape SVGs show up as a tree, hidden and locked layers included. Drag objects between layers
and groups, rename them, and show, hide or lock anything. Select several objects (Ctrl-click or drag a box) and
right-click for **Style**, **Group / Ungroup**, **Move to layer**, **Join**, **Cut order**, **Hide**, **Lock** and
**Delete**. Ctrl+G / Ctrl+U work everywhere.

<p>
  <img src="docs/img/context_menu.png" width="640" alt="Right-click menu on three selected tags, with the Style submenu open">
  <img src="docs/img/layers.png" width="210" alt="Layers panel with a group selected">
</p>

### Live, colour-coded cut preview
Plays the real toolpath at 1×, 5×, 10× or 20×. Each burn is drawn in its style's colour, and travel moves are dotted.
The legend and the part currently being cut are shown on the canvas. Drag the timeline to scrub. Use it to check
the **cut order** before you commit material.

![Cut preview at 5x with each style in its own colour](docs/img/preview.png)

### Rolling G-code stream
The Console tab shows the G-code itself, rolling up like a terminal as the preview plays or the laser runs. The
newest line is at the bottom, older lines scroll up and fade to grey, and each line is coloured by the style of the
object it belongs to (travel moves dimmed). During a real run, ▶ marks the line executing, · the lines waiting in
the controller's buffer and ✓ the ones done. It follows resumed jobs too. Scroll up to look back; double-click to
follow again.

<p><img src="docs/img/stream.png" width="420" alt="Console tab with the rolling, colour-coded G-code stream"></p>

### Smart cut order
Auto-order sorts the job bottom-to-top and right-to-left (or one of six other modes, including shortest travel), and **always cuts a shape
after everything inside it**. It uses the real geometry, not bounding boxes, so inner parts and holes never drop out
before they're cut. "Engrave first" runs all fill engraving before any line work. You can still reorder by hand.

### Bed check
Every move the laser would make is checked against the bed, including fill hatching and kerf offsets. Anything that
would leave it turns **cyan** as soon as it crosses the edge. Run and Frame stop with a list of the offending objects
and three choices: **Fix** (select them and show them), **Move onto bed** (shift the whole job just enough, keeping
everything aligned), or **Continue**.

![Bed check dialog with two objects past the bed edge highlighted in cyan](docs/img/bed_check.png)

### Parts at their drawn size: kerf compensation and overcut
Set your beam width per style, and closed cuts are offset by half of it. Outlines grow and holes shrink, so press-fit
parts fit. Holes are recognised even when they're separate objects. **Pocket** mode flips this, for the opening an
inlay goes into. **Overcut** carries on a little past the start of each loop so it always closes. A **kerf test**
measures the beam: cut a test square, measure it, and the kerf is worked out and saved.

<p>
  <img src="docs/img/presets.png" width="860" alt="Cut presets with kerf, kerf side and overcut columns">
</p>
<p>
  <img src="docs/img/kerf_test.png" width="420" alt="Kerf test dialog working out 0.120 mm from a 19.88 mm measurement">
</p>

### Broken paths found and repaired
The Issues tab lists open paths, gaps, tiny fragments and duplicates from messy SVGs. **Repair** joins the gaps and
removes the junk, and **Join** merges selected pieces into one shape.

### Streaming that survives failures
A failed cut can mean a ruined plate, so the streamer is built to fail safe. It has:
- a link watchdog;
- automatic reconnect, which follows the USB adapter even when Windows changes its COM number;
- clean stops on errors and alarms;
- detection of lost or duplicated acknowledgements;
- a cap on how far the controller runs ahead;
- a journal that survives an app or laptop crash;
- a block on Windows sleep during a job;
- resume from the exact stop point, travelling there with the laser off.

It has been tested against 17 simulated failure modes; see [SIMULATION.md](SIMULATION.md). The laser-off safety
layers are tested by the [crash matrix](CRASH_MATRIX.md).

### Finds the laser, over USB or WiFi
On start-up, Edge Burn probes the USB ports, then the network. **Discover lasers** scans every network the PC is on
and lists only laser controllers and boards that could be one, with ping times. **Set up laser WiFi** puts an
ESP32 board (Atomstack, MKS DLC32, ESP3D, FluidNC) on your WiFi in one step. **Link test** measures whether the
link is fast enough before you trust it with a long job.

### Two themes: Night and Studio
The switch under RESET 100% toggles **Night** (red on black, almost no blue light, easy on the eyes in a dark
workshop) and **Studio** (a multicolour code-editor style: run in green, hold in orange, connect and selection in cyan,
numbers in purple, the job box in yellow; red is kept for the menus, STOP and warnings only, never in the
canvas, layers list or file cards; a red style colour such as Cut is shown in blue). Hover over it to see both. Your choice is
remembered.

Every layer and group gets its own colour from the theme's palette (warm reds, oranges and ambers in Night;
the full multicolour range in Studio). Its shapes follow everywhere: on the canvas, in the layers list (with a
colour chip on each row), in the cut preview and its legend, in the console stream and on the file browser cards. The style still shows in
the PRESET column. **View → Colour by layer / group** switches back to colouring by style.

![Edge Burn in the Studio theme](docs/img/studio.png)

### Open and run G-code files
File ▸ **Open G-code file** (or click a `.nc` / `.gcode` card in the Files tab) opens files from LaserGRBL, LightBurn,
Inkscape and others. The file runs exactly as written, and gets everything a job built in Edge Burn gets: the cut
preview, the rolling stream, the bed check, the laser-on prompt, the watchdogs, and resume after a dropout.

- On loading, the file is put into one consistent form: absolute millimetres, an explicit G0 / G1 on every move, and
  arcs (G2 / G3, I/J or R) turned into short straight moves within 0.005 mm. Inch (G20) and relative (G91) files
  are converted, `$` commands are dropped, and anything that changes coordinates (G92, G28…) is flagged.
- Each continuous burn shows on the canvas as an object, in a layer per power and feed. Hatch lines with the same
  setting form one fill object. Objects can be selected but not moved, because the file runs as written.
- To change a G-code file, **Edit ▸ Convert G-code to editable shapes** turns it into a normal layout: each power /
  feed becomes a style. Editing commands offer the conversion when you need it.

### Test patterns
Tools ▸ **Test patterns** makes the same test plates as LaserGRBL. Each opens as a G-code job, so it goes through the
preview, bed check and laser-on prompt before anything burns. Labels are drawn in a single-stroke font at a low
power, and the material name you type is burned in too.

- **Power vs speed:** a grid of squares, power across and speed up, engraved or outlined.
- **Cutting test:** squares at one power, speed across and number of passes up. The fastest square that drops out
  is your cut setting.
- **Shake test:** burns a cross, shakes one axis hard with the laser off, then burns the cross again. If the two
  crosses don't line up, the axis is losing steps.

![A power vs speed test plate in the Studio theme](docs/img/test_pattern.png)

### Custom buttons
A strip of your own one-click G-code buttons sits above the machine toolbar: plain buttons, or two-state buttons
with ON and OFF code (air assist M8 / M9 comes set up). Each can be enabled always, when connected, or only when the
machine is idle. Placeholders `{cx} {cy}` (bed centre), `{bed_w} {bed_h}`, `{x} {y}` (current position) and `{f}`
(jog feed) are filled in. Right-click a button to edit, remove or move it; Tools ▸ **Custom buttons** imports and
exports them. Every line goes through the normal send path, so a button that can switch the laser on gets the
laser-on prompt, and is refused while a job runs.

### Run from a chosen point
- Right-click an object ▸ **Run from here** starts the job at that object.
- Grbl ▸ **Run from line** starts at a line of the G-code, numbered as in Export G-code and the console stream.

The laser travels there with the beam off, power and feed are restored, and the job carries on. The laser-on prompt
shows where it will start.

### Move the laser by clicking
Right-click an empty spot on the canvas ▸ **Move laser here** jogs the head there with the laser off, kept inside the
bed. It's available when connected and no job is running.

### Auto-cooling
Tools ▸ Connection & app settings ▸ **Auto-cooling** gives a diode a break during long jobs: after a set time of
burning (10 min by default) the job stops at the next gap between paths (never mid-cut), switches the laser off
(M5) and waits (60 s by default). The status bar counts down. After the break it either asks with the laser-on
prompt (the default; if you aren't there it waits, and RESUME continues) or carries on automatically.

### Laser usage and sounds
- Tools ▸ **Laser usage** counts laser-on time per machine (finished jobs fully, stopped or interrupted ones for
  the part that ran), the number of jobs, and, given the module's expected life, how much is used. **Reset** when
  you fit a new module.
- Sounds play when a job finishes, fails or is stopped by a watchdog, and when the laser connects or disconnects.
  They can be turned off in Tools ▸ Connection & app settings.

### And the rest
- **Project explorer:** every SVG in a folder (local or network drive) as a card with a preview. Pinned and
  recent folders work like Windows Quick Access. **Save as next** turns `cut3` into `cut4`.
- **Machine profiles:** bed size, max power value, rapid rate and its own cut presets per laser.
- **Power and speed overrides** during a job (10–200 %).
- **Numpad jog:** Ctrl+5 turns the numpad into a jog pad. Tap for a step, hold to move.
- **Align on a cut corner:** re-reference the position exactly from something already cut, without relying on homing
  switches.
- **GRBL configuration ($$):** read, edit and write the controller settings; **Export** saves them to a text file and
  **Import** loads a file into the table, showing what differs, before you write.
- **Keyboard shortcuts:** Tools ▸ Keyboard shortcuts changes the key of any menu command (keys used twice are
  caught), and **Reset all** restores the defaults.
- **Frame**, **Export G-code**, a G-code console, and a red/black interface with sliding panels.

---

## Install
1. Download **`EdgeBurnSetup-1.8.0.exe`** from the [Releases](../../releases) page, or
   [build it yourself](#building-from-source).
2. Run it. It's a single file that installs everything, including its own runtime, so no Python is needed.
   - The default folder is `C:\Program Files\Edge Burn`; you can pick another.
   - Options: a desktop shortcut, a Start-menu shortcut, and opening `.eburn` projects with Edge Burn (which also
     adds *Open in Edge Burn* for SVG files).
   - The installer runs a self-test of the installed program, then offers to start it.

Uninstall from Settings ▸ Apps. Your settings and profiles in `%USERPROFILE%\.edge_burn` are kept. If it ever fails
to start, the reason is written to `%USERPROFILE%\.edge_burn\crash.log`.

**Requirements:** Windows 10 or 11, 64-bit. Screen width about 1680 px or more with both side panels open; on smaller
screens, slide the panels away with F7 / F8.

---

## Quick start
1. **Pick your machine:** Tools ▸ Machine profiles. Set the bed size; each profile keeps its own cut styles.
2. **Open an SVG:** File ▸ Open, or click a card in the Files tab. Check the Issues tab and press **Repair**
   if anything is listed.
3. **Assign styles:** select shapes, right-click ▸ Style. Or select a layer and use **Apply to layer**.
4. **Arrange and order:** drag shapes into place (arrow keys nudge), then press **Auto order**.
5. **Preview** (P): watch the cut order play out. Any cyan objects are off the bed.
6. **Connect, Frame, Run.** Adjust power and speed live if needed.

---

## Connecting your laser
On start-up Edge Burn looks for the laser by itself:
- **USB first:** every serial port is asked for a GRBL status reply (Bluetooth ports are skipped).
- **Then WiFi:**
  1. the last-used address;
  2. `fluidnc.local` / `grblesp.local`;
  3. a sweep of your network on port 8080 (Atomstack, MKS DLC32) and port 23 (FluidNC, Grbl_ESP32, grblHAL).

Tools ▸ Connection settings sets the order (USB first, WiFi first, USB only or WiFi only), or a fixed address.

**USB or WiFi?** A WiFi dropout never resets the controller. On many USB boards, reconnecting the cable resets the
controller and the position is lost. A long USB cable near a laser power supply is the classic cause of dropouts. If
your laser has WiFi, it's usually the safer link for long jobs; the Link test tells you if it's fast enough.

### First connection: Atomstack A10 and other ESP32 WiFi boards
1. **Plug in USB.** Windows needs the CH340 driver, which it usually installs by itself. Edge Burn finds the laser
   (115200 baud).
2. **Grbl ▸ Link test:** reads the firmware and settings, measures latency, and streams the current job in GRBL's
   **check mode**. Every line is sent and acknowledged, but nothing moves and the laser stays off.
3. **Grbl ▸ Set up laser WiFi:** enter your WiFi name and password (ESP32 boards only join **2.4 GHz**). Edge Burn
   sends `[ESP100]` / `[ESP101]` / `[ESP110]STA`, restarts the module, reads back its IP address, and **Use WiFi from
   now on** saves it.
4. **Run the Link test again over WiFi.** If the headroom is under about 1.5×, cut over USB instead, or move the
   router closer.
5. If the `[ESP]` commands get no answer, your board runs different firmware. Set up WiFi from the laser's screen
   or app, then enter `IP:8080` in Tools ▸ Connection settings.

ESP32 boards accept one network client at a time: while Edge Burn is connected, other programs can't use the WiFi
link, and the other way round.

---

## Reference

### Keyboard and mouse
| Keys | Action |
|---|---|
| Ctrl+O · Ctrl+S · Ctrl+Shift+S | open SVG · save as next version (`cut3 → cut4`) · overwrite |
| Ctrl+Shift+O · Ctrl+E | open a G-code file · export G-code |
| Ctrl+P | cut presets (styles) |
| Ctrl+R · Ctrl+J | repair all · join selected into one shape |
| Ctrl+G · Ctrl+U (or Ctrl+Shift+G) | group · ungroup |
| Ctrl+A · Delete | select all · delete selected |
| Arrow keys | nudge 1 mm (Shift 10 mm, Ctrl 0.1 mm) |
| F | fit the view |
| P or Ctrl+Shift+P | cut preview (Space play/pause, Esc close) |
| F7 · F8 | slide the left panel · the layers panel (Ctrl+[ and Ctrl+] also work) |
| Ctrl+D | Discover lasers |
| Ctrl+5 | numpad jog on / off |
| Right click | context menu (canvas or Layers list) |
| Right drag · middle drag · wheel | pan · pan · zoom |

Every menu shortcut can be changed in Tools ▸ Keyboard shortcuts. Decimal fields accept both `.` and `,`, whatever
your Windows number format.

### Right-click menu
On a selection, on the canvas or in the Layers list:
- **Style ▸** sets the cut style (with colour swatches). **Select all '…'** picks every object with that style.
- **Group / Ungroup:** selecting every object of a group on the canvas counts as selecting the group, so groups nest
  rather than flatten. Ungroup removes the nearest group; layers are never ungrouped.
- **Move to layer ▸**, **Join into one shape**, **Cut order ▸** (first, earlier, later, last), **Hide / Show**,
  **Lock / Unlock**, **Run from here**, **Delete**.

On empty canvas: Select all, Auto-order, New layer, Fit view, Preview, and **Move laser here** (laser off). Right-clicking an object outside the
selection acts on that object. Hidden objects can't be clicked on the canvas; show them again from the Layers list.

### Layers panel
- ◉ shows or hides an item; hidden items are left out of the job. ■ locks it so it can't be selected or dragged.
- Double-click to rename. Drag to restack, or to move an object into another layer or group. Objects can't be
  dropped inside other objects, only into layers and groups.
- **+ Layer** adds a layer, ✕ deletes (after asking). **Apply to layer** gives every object in a layer one style.
- Selecting a layer or group selects all its objects, so they move together.

### Cut styles, kerf and overcut
Each machine profile has its own styles (Edit ▸ Cut presets, Ctrl+P):

| Setting | Meaning |
|---|---|
| Mode | **line** follows the vector · **fill** hatches inside closed shapes · **skip** never burns |
| Power %, Speed mm/min, Passes | per pass; uses laser mode `M4` (power scales with speed in corners) |
| Interval mm, Angle ° | fill hatching spacing and direction |
| Air | air assist on (`M8`) |
| Colour, Order | canvas and preview colour · auto-order priority (low runs first) |
| **Kerf mm** | beam width; closed line cuts are offset by half of it (0 = off) |
| **Kerf side** | **part**: outlines grow, holes shrink · **pocket**: the opposite, for openings |
| **Overcut mm** | keep cutting this far past the start of a closed loop (new Cut presets: 0.5 mm) |

Whether a loop is an outline or a hole is decided across the whole job (how many other loops surround it), so a hole
drawn as a separate object still counts. Open paths and fill engraving are never offset. A hole smaller than the kerf
disappears from the job, with a warning in the console. The preview, bed check and time estimate all use the
compensated paths.

**Measuring the kerf (Tools ▸ Kerf test):**
1. Add the test square and cut it with the style you're measuring.
2. Measure the square that fell out with calipers.
3. Enter the measurement; the kerf is worked out and saved. A kerf the style already has is taken into account.

### Bed check
Edge Burn checks every compiled move against the profile's bed: burns, fill hatching, and the travel into each shape.
Objects outside it turn cyan, and the top bar counts them. **Run** and **Frame** stop with a list showing how far
out each object goes:
- **Fix** selects them and frames them with the bed edge in view.
- **Move onto bed** shifts the whole job just far enough to fit, so separate holes stay aligned with their parts. Only
  if the job is bigger than the bed does it move objects one by one.
- **Continue** goes ahead anyway (logged).

The bed is measured from the work origin (X0 Y0), as drawn. If you set zero somewhere other than the bed corner, the
check moves with it. GRBL soft limits (`$20=1`, with `$130`/`$131` set to the bed size) stay the hardware backstop.

### Streaming failsafes
| Failsafe | What it does |
|---|---|
| Link watchdog | no data for 2 s (USB) or 5 s (WiFi) counts as a dead link |
| Auto-reconnect | follows the USB adapter across COM-number changes; flushes the controller so a half-received line can't be completed by new data |
| Position check | a controller reset (power glitch, USB auto-reset) is detected; resume waits for homing (`$H`) or your confirmation |
| Clean stop | errors and alarms trigger feed hold → wait for the stop → reset; no line is ever skipped |
| Exact resume | works out where the head stopped (or the last reported position) and travels there with the laser off |
| Lookahead cap | the controller is never more than ~3 s of motion ahead, bounding what runs unsupervised after a dropout |
| Ack check | lost or duplicated acknowledgements are caught from GRBL's buffer report (`$10`, enabled automatically) |
| Journal | job and progress saved every second; after an app or laptop crash, the next start offers to resume |
| No sleep | Windows sleep is blocked while a job runs |
| Safe mode | one line in flight at a time; a rejected line is re-sent in place (slower on dense curves) |

**Align on a cut corner** (Tools menu, also offered after an interruption): click a corner that's already cut, jog
the pointer onto it, and press Set. This re-references the position exactly. **Recommended:** homing switches plus
soft limits. The streamer can't detect a corrupted coordinate that is still valid G-code; soft limits catch any such
move that leaves the bed.

### Discover lasers
Grbl ▸ Discover lasers (Ctrl+D) sweeps every network the PC is on (a /24 around each adapter's address, skipping VPN
ranges like Tailscale) plus the USB ports, and lists only laser controllers and boards that could be one:

| Checked | Identified by |
|---|---|
| TCP 23 (telnet: FluidNC, Grbl_ESP32, grblHAL) and 8080 (raw: Atomstack, MKS DLC32) | a GRBL status reply to `?`; `$I` gives the firmware |
| TCP 80 / 81 web interfaces | page text (FluidNC, ESP3D, Grbl_ESP32, LaserBox, MKS…), and ESP3D's `[ESP800]` over HTTP |
| `fluidnc.local`, `grblesp.local`, `esp3d.local`, `atomstack.local` … | name lookup |
| hardware addresses from the PC's address table | Espressif (ESP32/ESP8266) chips flagged "could be a laser" |
| USB serial ports | GRBL reply; CH340 / CP210x / FTDI / ESP32-USB chips flagged |

Each find shows a ping. Select one and press **Connect** or **Open web UI**. The laser already connected is listed
but never re-probed, because ESP32 boards accept a single client.

### Project explorer
- Point it at a folder, local or on a network drive. Every SVG and `.eburn` file shows as a card with a preview, and
  subfolders appear as chips. Click a card to switch to it.
- **Quick Access:** ★ pinned folders and ◷ the 8 most recent; right-click to unpin or remove.
- Right-click a card: Open, Add to current job, Show in Explorer, Delete (always asks first).
- **Save as next** (Ctrl+S): `cut3 → cut4`, `plate → plate2`. Switching files with unsaved changes offers
  *Save as cut4 / Discard / Cancel*.
- Saved files are normal SVGs, so Inkscape opens them. The page is the laser bed, layers are kept, and styles and cut
  order are stored inside the file.

### Numpad jog
| Key | Action |
|---|---|
| **Ctrl+5** (or the NUMPAD button) | numpad jog on / off; a red frame shows it's on |
| 1–9 | tap = one step · hold = move until released |
| 5 | tap = home (`$H`) · tap again while homing = stop |
| + / − | jog speed up / down |
| * / / | step size up / down |

While it's on, numpad keys never type into text fields. It works with NumLock on or off.

### Files and settings
- `%USERPROFILE%\.edge_burn\app.json`: settings, machine profiles and their presets. `journal.json` holds a running
  job's progress for crash recovery.
- `.eburn`: project file. File ▸ Export G-code writes the compiled job.

---

## Testing
Everything below runs headless; no laser is needed. **`python sim/system_test.py --bench`** runs all of it and writes
[SYSTEM_TEST.md](SYSTEM_TEST.md); the latest reports are [CRASH_MATRIX.md](CRASH_MATRIX.md) (the app crashed, killed
and frozen mid-cut in 28 ways), [BLINDSPOTS.md](BLINDSPOTS.md) (random faults on 8 firmware variants),
[BETA_TESTERS.md](BETA_TESTERS.md) (virtual beta testers), [STRESS_TEST.md](STRESS_TEST.md) (huge and hostile files)
and [BENCHMARK.md](BENCHMARK.md) (speed of every stage).

| Command | What it covers |
|---|---|
| `python sim/system_test.py` | everything below in one go, with a summary report (`--bench` adds the benchmark). Runs on Linux and Windows; GitHub Actions runs it on both after every push |
| `python sim/blindspot_fuzz.py` | random faults (drops, stalls, lost and corrupted lines, a frozen controller …) on 8 kinds of controller firmware, judged by safety rules rather than expected results → [BLINDSPOTS.md](BLINDSPOTS.md) |
| `python sim/beta_testers.py` | five virtual beta testers (beginner, impatient, walk-away, power user, chaos) click through the real window in 18 sessions; an oracle checks the simulator's ground truth → [BETA_TESTERS.md](BETA_TESTERS.md) |
| `python sim/crash_matrix_test.py` | the real app, mid-cut on the simulated laser, crashed / killed / frozen / closed in 28 ways over WiFi and USB: how long the laser kept burning and which safety layer stopped it → [CRASH_MATRIX.md](CRASH_MATRIX.md) |
| `python sim/stress_svg_test.py` | huge and hostile files (200,000 paths, 5 million points, 3,000 nested groups, entity bombs …) in the Files tab, the editor and during a job → [STRESS_TEST.md](STRESS_TEST.md) |
| `python sim/benchmark.py` | import / order / G-code speed, streaming line rates over USB and WiFi, canvas frame times → [BENCHMARK.md](BENCHMARK.md) |
| `python sim/order_equiv_test.py` | the fast auto order and kerf code give exactly the original results |
| `python sim/ui_test.py sim/ui_project` | drives the whole window with mouse and keyboard: 50 checks, frame times, a video |
| `python sim/layers_menu_test.py` | layers, grouping, ungrouping, right-click menus, styles and group and style colours in canvas, list and preview: 42 checks |
| `python sim/laser_safety_test.py` | arming gate, job-end laser off, idle monitor, and the freeze / crash watchdogs against the laser simulator over WiFi and USB: 32 checks |
| `python sim/arm_dialog_test.py` | the laser-on prompt can only be confirmed by a mouse drag; no checkboxes, a red warning: 11 checks |
| `python sim/theme_test.py` | Night ⇄ Studio switch, live and remembered, file cards in the same colours, no red in Studio's content: 26 checks |
| `python sim/stream_view_test.py` | the rolling G-code stream: right line and colour in the preview, a run and after a resume: 19 checks |
| `python sim/gcode_open_test.py` | opening G-code files (modal lines, G2/G3 and R arcs, inches, G91), the test pattern generators, and running an imported file on the simulated laser through a WiFi drop and resume: 35 checks |
| `python sim/custom_buttons_test.py` | custom buttons on the simulated laser: two-state, placeholders, enable rules, the laser-on prompt for buttons that fire, import / export: 15 checks |
| `python sim/run_from_test.py` | run from an object and from a line, move-laser-here, and auto-cooling (automatic, ask, and declined then RESUME), all with complete, clean plates: 20 checks |
| `python sim/extras_test.py` | laser usage counter, $$ export / import, sounds, keyboard shortcut editor: 21 checks |
| `python sim/run_failures.py` | the real streamer against a simulated GRBL over modelled USB and WiFi links, through 17 failure scenarios → [SIMULATION.md](SIMULATION.md) |
| `python sim/e2e_wifi_test.py` | the whole app against a simulated WiFi laser that drops the connection mid-job |
| `python sim/laser_sim.py tcp --port 8080` | a simulated laser to point Edge Burn at (`serial` also works) |
| `python sim/link_test_run.py --serial <port>` | the Link test against it → [LINK_TEST.md](LINK_TEST.md) |
| `python sim/net_zoo.py` | a small network of fake devices (Atomstack-, FluidNC- and ESP3D-like boards and a decoy) for Discover lasers |
| `python docs/make_screenshots.py` | regenerates the screenshots in this README from [`docs/demo_plate.svg`](docs/demo_plate.svg) |

---

## Building from source
**Run from source:** `pip install -r requirements.txt`, then `python main.py`. `run.bat` does this in a local `.venv`.

**Build the Windows installer:** `installer/build.sh` builds it on Linux (it needs NSIS and MinGW, and no Windows
machine). It:
1. assembles a Windows CPython 3.12 runtime from conda-forge archives;
2. adds the Windows Qt wheels (only the parts Edge Burn uses) and the other dependencies;
3. compiles the `Edge Burn.exe` launcher;
4. checks that every DLL is bundled or part of Windows;
5. packs everything with NSIS.

---

## Project layout
| Path | Role |
|---|---|
| `edgeburn/protocol.py` | streaming core, failsafes and resume (no Qt; shared with the simulator) |
| `edgeburn/laser_safety.py`, `watchdog_proc.py`, `arm_dialog.py` | laser-on gate, watchdog thread and process, goggles dialog |
| `edgeburn/gcode.py` | compiler: toolpaths, per-line map for resume, bed check, extents |
| `edgeburn/kerf.py` | kerf compensation (Clipper offsets) and overcut |
| `edgeburn/gcode_import.py`, `testgen.py` | opening existing G-code files; test pattern generators and the single-stroke label font |
| `edgeburn/custom_buttons.py`, `laser_usage.py`, `sounds.py` | custom G-code buttons, laser-hours counter, notification sounds |
| `edgeburn/model.py` | shapes, presets, machine profiles, repair, auto-order modes |
| `edgeburn/svg_import.py` | SVG → polylines in mm, Inkscape layers; SVG export |
| `edgeburn/doc.py`, `layers.py` | Inkscape-style layer and group tree |
| `edgeburn/transport.py`, `grbl.py` | USB serial and WiFi transports, auto-discovery, reconnect loop, journal |
| `edgeburn/discover.py`, `linktest.py` | Discover lasers window and Link test |
| `edgeburn/canvas.py`, `preview.py`, `stream_view.py` | canvas, bed check highlight, live cut preview, rolling G-code stream |
| `edgeburn/main_window.py`, `dialogs.py`, `explorer.py`, `widgets.py`, `numpad.py`, `theme.py` | user interface |
| `installer/` | Windows launcher (C), payload builder, NSIS script, artwork |
| `sim/` | GRBL simulator, failure scenarios, UI and end-to-end tests |
| `docs/` | README screenshots, demo plate, and the scripts that make them |

---

## Credits
Built with [Qt for Python (PySide6)](https://doc.qt.io/qtforpython/) (LGPLv3),
[svgelements](https://github.com/meerk40t/svgelements) (MIT) and
[pyclipper](https://github.com/fonttools/pyclipper) (MIT), a wrapper for Angus Johnson's Clipper (Boost licence).
The test patterns, cutting test and shake test follow [LaserGRBL](https://github.com/arkypita/LaserGRBL)'s (GPLv3)
designs; no LaserGRBL code is included.
The Windows build bundles CPython (PSF licence).

Edge Burn is made by **[Edge Kinetica](https://edgekinetica.com)**.
