# Edge Burn

Laser control for GRBL machines, by Edge Kinetica. LaserGRBL-style layout, built around editing the job
before it's burned: move shapes, set the cut order, assign a cut preset per shape, find and fix broken paths.
Streaming has failsafes, and an interrupted job is resumed instead of redone.

## Install (Windows 10/11, 64-bit)
Run **`EdgeBurnSetup-1.0.0.exe`**. It's a single file that installs everything, including its own runtime, so no
Python is needed.
1. The welcome page shows Edge Burn by Edge Kinetica, with a link to edgekinetica.com.
2. Choose the install folder. The default is `C:\Program Files\Edge Burn`; Browse to pick any other.
3. Pick options:
   - Desktop shortcut.
   - Start menu shortcut.
   - Open `.eburn` projects with Edge Burn, which also adds *Open in Edge Burn* to SVG files.
4. The installer checks itself by running a self-test of the installed runtime, then offers to start Edge Burn.

Edge Burn runs as a normal Windows desktop program: its own window and taskbar icon, no browser. Uninstall it from
Settings ▸ Apps or the Start menu. Your settings, profiles and layouts in `%USERPROFILE%\.edge_burn` are kept.
If something goes wrong, startup errors are written to `%USERPROFILE%\.edge_burn\crash.log`.

**Run from source** (developers): `pip install -r requirements.txt`, then `python main.py`. `run.bat` does this in
a local `.venv`.

**Build the installer:** `installer/build.sh` builds it on Linux. It needs NSIS and MinGW, and no Windows machine.
It assembles a Windows CPython 3.12 runtime from conda-forge archives, adds the Windows Qt wheels (only the parts
Edge Burn uses), compiles the `Edge Burn.exe` launcher, checks that every DLL is bundled or part of Windows, and
packs everything with NSIS.

## Connecting
- On start-up, Edge Burn **finds the laser by itself**. It probes every USB serial port (skipping Bluetooth
  ports) by asking `?` and waiting for a GRBL answer. If that fails, it tries WiFi: first the last-used host,
  `fluidnc.local` and `grblesp.local`, then a sweep of your local network for telnet port 23 (FluidNC,
  Grbl_ESP32 and grblHAL WiFi all use it).
- Tools ▸ Connection & app settings controls the search order: USB first, WiFi first, USB only or WiFi only.
  You can also set a fixed WiFi host there.
- **Scan** lists every laser it finds. **Connect** uses the selection, or auto-detect.
- **USB vs WiFi.** On WiFi a dropout never resets the controller. On many Arduino-type USB boards,
  reconnecting the cable triggers an auto-reset, and the position is lost (recoverable only with homing).
  A long USB cable near a laser PSU is the classic source of dropouts. If your laser offers WiFi, it's usually
  the safer link for long jobs.

## Discover lasers (Grbl ▸ Discover lasers, Ctrl+D)
Sweeps every network the PC is on (a /24 around each network adapter's address) and the USB ports, then lists only
laser controllers and boards that could be one.

| Checked | How it's identified |
|---|---|
| TCP 23 (telnet: FluidNC, Grbl_ESP32, grblHAL) and 8080 (raw: Atomstack, MKS DLC32) | GRBL answers `?` with a status report; `$I` gives the firmware |
| TCP 80 / 81 web UIs | page text recognised (FluidNC, ESP3D, Grbl_ESP32, LaserBox, MKS…), and ESP3D's `[ESP800]` read over HTTP |
| `fluidnc.local`, `grblesp.local`, `esp3d.local`, `atomstack.local` … | resolved by name |
| Hardware addresses from the PC's address table (`arp -a`) | Espressif (ESP32/ESP8266) chips flagged as "could be a laser" |
| USB serial ports | GRBL status reply; CH340 / CP210x / FTDI / ESP32-USB chips flagged |

Each find shows a ping: GRBL status round-trip, or TCP connect time. Select a laser and press **Connect**, or
**Open web UI**. The laser already connected is listed but never re-probed, because ESP32 boards accept one client
and a probe would drop the live connection. A full sweep takes about 8 s.

## First connection: Atomstack A10 (and other ESP32 WiFi boards)
1. **USB first.** Plug in the USB cable. Windows needs the CH340 driver; it usually installs itself. Edge Burn finds
   the laser on start-up (USB, 115200 baud).
2. **Run Grbl ▸ Link test.** It reads the firmware and settings, measures latency, and streams the current job in
   **check mode**: every line is sent and acknowledged, but nothing moves and the laser stays off. You get a verdict
   and a report.
3. **Put the laser on WiFi:** Grbl ▸ Set up laser WiFi.
   - Enter your WiFi name and password. The ESP32 only joins **2.4 GHz** networks.
   - Edge Burn sends `[ESP100]` / `[ESP101]` / `[ESP110]STA`, restarts the module and reads back its IP.
   - Press **Use WiFi from now on**.
4. **Run the Link test again over WiFi.** If the headroom is under ~1.5×, cut over USB instead (or move the router
   closer).
5. **Discovery after that is automatic.** WiFi scanning tries the saved address first, then the laser's own
   access-point addresses, then sweeps the network on port **8080** (Atomstack / MKS DLC32) and port **23** (telnet:
   FluidNC, Grbl_ESP32).
6. **If the `[ESP]` commands get no answer,** your board uses different firmware. Set WiFi from the laser's screen or
   the Atomstack app, then type `IP:8080` into Tools ▸ Connection settings.

ESP32 boards accept one network client at a time. While Edge Burn is connected, other programs (LightBurn, the
Atomstack app) can't use the WiFi link, and the reverse is also true.

## Failsafes (see SIMULATION.md for the tested failure modes)
- **Link watchdog:** no data for 2 s (USB) or 5 s (WiFi) counts as a dead link.
- **Auto-reconnect:** it follows the USB adapter even if Windows gives it a new COM number. After
  reconnecting it flushes the controller, so a half-received line can never be completed by new data.
- **Position check after reconnect:** a controller reset (power glitch, USB auto-reset) is detected.
  Resume is then blocked until you home (`$H`), or until you confirm the position yourself.
- **Errors and alarms stop the job cleanly:** feed hold, wait for the stop, then reset. The plate is never
  burned with a line missing.
- **Resume where it stopped:** the app works out exactly where the head stopped and travels there with the
  laser off. If the position was lost, it uses the last position reported before the fault.
- **Lookahead cap:** the controller is never more than ~3 s of motion ahead. That bounds how much runs
  unsupervised after a dropout.
- **Lost / duplicated acks** are detected from the controller's buffer report (`$10` bit 2, enabled
  automatically).
- **Journal:** the job and its progress are saved every second. If the app or the laptop dies, the next start
  offers to resume.
- **No sleep during a job:** Windows sleep is blocked while a job runs.
- **Safe mode** (settings): one line in flight at a time. A rejected line is re-sent in place without
  stopping. It's slower on dense curves.
- **Recommended:** homing switches plus soft limits (`$20=1`). The streamer can't detect a corrupted
  coordinate that still forms valid G-code. Soft limits catch any such move that leaves the bed.

## Right-click menus and selection

Right-click an object on the canvas, or a row in the Layers list, for:
- **Style ▸** set the cut style of everything selected (swatches show each style's colour);
  **Select all '<style>'** picks every visible object with that style
- **Group** (Ctrl+G) and **Ungroup** (Ctrl+U or Ctrl+Shift+G). On the canvas, selecting every
  object of a group counts as selecting the group, so groups nest instead of flattening.
  Ungroup removes the nearest group around the selection; layers are never ungrouped.
- **Move to layer ▸** any layer, or a new one
- **Join into one shape**, **Cut order ▸** (first / earlier / later / last), **Hide / Show**,
  **Lock / Unlock**, **Delete**

Multi-select with Ctrl-click or a drag box on the canvas, or Ctrl/Shift-click in the Layers list.
Right-clicking outside the selection acts on the object you clicked. Right-drag still pans.
Hidden objects can't be clicked on the canvas: show them again from the Layers list.

The cut preview draws every burn in its style's colour, with a legend in the preview bar.

## Kerf compensation and overcut (per preset, Edit ▸ Presets)

- **Kerf mm** is the beam width. Closed line cuts are offset by half of it, so the piece you keep
  comes out at the drawn size. **Part** mode (default): outlines grow and holes shrink. Holes count
  even when they're separate objects, since containment is worked out across the whole job.
  **Pocket** mode does the opposite, for the opening an inlay or press-fit part goes into.
  Open paths and fill engraving aren't touched. A hole smaller than the kerf disappears from
  the job, with a warning in the console.
- **Tools ▸ Kerf test** measures the beam width: add the test square, cut it, measure it with
  calipers, and enter the size. The kerf is worked out (it also accounts for any kerf the preset
  already has) and saved to the preset.
- **Overcut mm** keeps burning past the start of every closed cut, so the start and end overlap
  and the loop always closes. New Cut and Double Cut presets start at 0.5 mm.
  Existing presets keep 0 until you set it.
- The live preview, the bed check and the time estimate all use the compensated paths.

## Bed check

Every compiled move (burns, fill hatching and the travel into each shape) is checked against the
machine profile's bed. Objects that would take the laser outside it turn **cyan** on the canvas
as soon as they cross the edge, and the top bar shows "⚠ N OBJECTS OUTSIDE BED".
RUN and FRAME stop first with a list of those objects and how far out each goes:
- **Fix** selects them, frames them with the bed edge in view, and you drag them back.
  The cyan clears as soon as an object is fully on the bed.
- **Continue** runs or frames anyway (logged in the console).

The bed is measured from the work origin (X0 Y0), as drawn on the canvas. If you ZERO XY
somewhere other than the bed corner, the check moves with it, so GRBL soft limits
($20=1, with $130/$131 set to the bed size) remain the hardware backstop.

## Interface (v0.3)
- **Sliding panels:** click the thin strip beside a panel to slide it in or out, or drag the strip to resize.
  F7 (or Ctrl+[) toggles the left panel and F8 (or Ctrl+]) the layers panel; F7/F8 work on any keyboard layout, including Danish, where [ and ] need AltGr.
- **FILES tab (project explorer):**
  - **Quick Access** at the top, like Windows: ★ **Pinned** folders (☆ next to the path pins the current folder)
    and ◷ **Recent**, the last 8 folders you opened or saved a file in. Right-click to unpin or remove.
    Unreachable network folders are shown dimmed.
  - Point it at a folder, local or on a network drive. Every SVG and `.eburn` project file shows as a card with a
    preview, and subfolders appear as chips above the cards.
  - Click a card to switch to that file.
  - Right-click a card for Open, Add to current job, Show in Explorer, or Delete. Delete always asks first and
    is permanent.
  - **Save as next (Ctrl+S)** saves a changed layout as a new file: `cut3 → cut4` (or the next free number),
    `plate → plate2`. Ctrl+Shift+S overwrites the current file after asking.
  - Switching files with unsaved changes offers *Save as cut4 / Discard / Cancel*.
  - Saved files are normal SVGs, so Inkscape opens them. The page is the laser bed, layers are kept, and
    presets and cut order are stored inside the file.
- **LAYERS tab (right panel):** layers and groups from Inkscape SVGs, hidden layers included.
  - ◉ shows or hides an item; hidden items are left out of the job. ■ locks an item so it can't be selected or
    dragged.
  - Double-click to rename. Drag to restack or to move an object into another layer.
  - Group with Ctrl+G, ungroup with Ctrl+Shift+G or Ctrl+U (some PCs have other software holding Ctrl+Shift+G). **+ Layer** adds a layer, ✕ deletes.
  - **Apply to layer** gives every object in the selected layer one preset.
  - Selecting a layer or group selects all its objects, so they move together.
- **PREVIEW (Ctrl+Shift+P or P):** animates the real toolpath at 1×, 5×, 10× or 20×. The head glows, burned
  lines light up, and travel moves are dotted. The order number of the part being cut is highlighted. Drag the
  timeline to scrub, Space plays or pauses, Esc closes.
- **Align on a cut corner** (Tools menu, also offered when a job is interrupted): click a corner that's already
  cut, jog the pointer onto it, and press Set. This re-references the position exactly without relying on the
  homing switches.
- **NUMPAD · CTRL+5** button above the jog arrows; same as the Ctrl+5 shortcut.
- On first run, `run.bat` creates an **Edge Burn** desktop shortcut with the logo. `make_shortcut.bat`
  recreates it.

## Workflow
1. **Machine:** pick the laser profile (Tools ▸ Machine profiles). Each profile stores its bed size, max S,
   rapid rate, homing, default preset, and its **own cut presets**.
2. **File ▸ Open SVG.** The Issues tab lists open paths, gaps, fragments and duplicates. **Repair** fixes them,
   and **Join** merges the selected pieces.
3. **Arrange:** drag shapes on the canvas. Arrow keys nudge 1 mm (Shift 10 mm, Ctrl 0.1 mm).
4. **Order:** pick a mode and press **Auto order**. Modes: bottom→top right→left, bottom→top left→right,
   top→bottom either way, column sweeps, or shortest travel. A shape is *always* cut after every shape inside
   it (real geometry, not bounding boxes). "Engrave first" runs all fill engraving before any line work. Row
   band width is set in settings. You can also drag rows or use ▲▼.
5. **Presets:** select shapes, pick a preset, **Apply to selected**.
6. **Frame**, then **Run**. Live power and speed sliders work mid-job (GRBL overrides 10–200 %).

## Numpad jog
| key | action |
|---|---|
| **Ctrl+5** | numpad jog on / off (red frame + status bar tag when on) |
| 1–9 | tap = one step · hold = move until released |
| 5 | tap = home (`$H`) · tap again while homing = stop homing |
| + / − | jog speed up / down |
| * / / | step size up / down |

While it's on, numpad keys never type into text fields. It works with NumLock on or off.

## Files
- `~/.edge_burn/app.json`: settings, machine profiles and their presets. `journal.json` holds a running
  job's progress.
- `.eburn`: project file (older `.ecut` files still open). File ▸ Export G-code writes the compiled job.

## Simulation
`python sim/laser_sim.py tcp --port 8080` (or `serial`) runs a simulated laser you can point Edge Burn at.
`python sim/link_test_run.py --serial <port>` runs the Link test against it (see LINK_TEST.md).
`python sim/net_zoo.py` starts a mix of fake devices (Atomstack-, FluidNC- and ESP3D-like boards and a decoy
router) for testing Discover lasers.
`python sim/ui_test.py sim/ui_project` drives the whole window with mouse and keyboard (50 checks), measures
frame times and records `ui_test_out/ui_test.mp4`. `python sim/run_failures.py` runs the real streamer against a simulated GRBL (USB and WiFi link models) through
every failure scenario and writes `SIMULATION.md`. `python sim/e2e_wifi_test.py` runs the whole app against a
simulated WiFi laser that drops the connection mid-job.

## Code map
| file | role |
|---|---|
| `edgeburn/protocol.py` | streaming core + failsafes + resume (no Qt, shared with the simulator) |
| `installer/` | Windows installer: launcher (C), payload builder, NSIS script, artwork |
| `edgeburn/discover.py` | Discover lasers window (network + USB sweep, identification) |
| `edgeburn/linktest.py` | Link test (latency, check-mode streaming) |
| `edgeburn/transport.py` | USB serial / WiFi telnet transports, laser auto-discovery |
| `edgeburn/grbl.py` | Qt link manager: reconnect loop, journal, sleep block, `$$` handling |
| `edgeburn/numpad.py` | numpad jog mode |
| `edgeburn/model.py` | shapes, presets, machine profiles, repair, auto-order modes |
| `edgeburn/gcode.py` | compiler (with per-line toolpath map for resume) |
| `edgeburn/svg_import.py` | SVG → polylines in mm |
| `edgeburn/explorer.py` | project explorer cards, thumbnails, folder watching |
| `edgeburn/layers.py`, `doc.py` | Inkscape-style layer/group tree |
| `edgeburn/preview.py` | live cut preview bar |
| `edgeburn/widgets.py` | sliding panels and edge handles |
| `edgeburn/canvas.py`, `main_window.py`, `dialogs.py`, `theme.py` | UI |
| `sim/` | GRBL simulator, failure scenarios, end-to-end test |
