# 10. Developer guide

Edge Burn is a Python 3.12 / PySide6 (Qt 6) desktop app. It has three dependencies: PySide6, svgelements (SVG
parsing) and pyclipper (kerf offsets).

---

## Running from source
```bash
pip install -r requirements.txt
python main.py
```
On Windows, `run.bat` does this in a local `.venv`. `python main.py --selftest` imports and exercises every module
without opening a window (the installer runs it after installing).

## Architecture
```
main.py                 start-up: splash, theme, crash hooks (laser off on an unhandled error), self-test
edgeburn/
  main_window.py        the window: menus, panels, canvas wiring, job lifecycle, run / hold / resume, colours
  canvas.py             QGraphicsView of the bed: shapes, selection, order tags, out-of-bed highlight, preview overlay
  layers.py             the Layers tree (drag & drop, visibility, locks, colour chips)
  explorer.py           Files tab: folder cards with cached previews in the theme's colours
  doc.py                the layer / group / shape tree, and per-node colours
  model.py              Shape, Preset, profiles, settings, repair / diagnose, auto order
  svg_import.py         SVG ⇄ shapes (adaptive curve flattening, Inkscape layers, data-ec-* attributes)
  gcode.py              compile shapes + styles → Job (lines, timeline, per-line object, paths for resume)
  kerf.py               kerf offsets (pyclipper) and overcut
  gcode_import.py       existing G-code → normalised Job + objects
  testgen.py            test pattern generators and the single-stroke label font
  protocol.py           GRBL protocol: Streamer (character counting, lookahead cap, faults, resume, auto-cooling),
                        JobProgram, status parsing
  transport.py          serial (QSerialPort) and TCP (QTcpSocket) links
  grbl.py               Qt side of the link: discovery, reconnect, journal, sleep block, the laser-safety gate
  laser_safety.py       laser-on detection, raw emergency writes, StallWatchdog thread, WatchdogProcess launcher
  watchdog_proc.py      the separate watchdog process (standard library only)
  arm_dialog.py         the laser-on prompt and the goggles slider
  preview.py            cut preview controller
  stream_view.py        the rolling G-code console
  custom_buttons.py     custom G-code buttons
  dialogs.py            settings, profiles, presets, kerf test, test patterns, $$, laser usage, shortcuts, fault window
  discover.py           network / USB laser discovery
  linktest.py           the Link test
  laser_usage.py        laser-on time from a program
  sounds.py             generated notification sounds
  theme.py              Night / Studio palettes, QSS, live restyling
  widgets.py, numpad.py small widgets, numpad jog
sim/                    simulator and tests (no laser needed)
installer/              Windows installer built on Linux (NSIS, MinGW launcher)
docs/                   this handbook, screenshots and their generators
```

### Data flow of a job
1. `svg_import` → `Shape`s (mm, Y up) + `Doc` tree.
2. `gcode.compile_job(shapes, presets, s_max, rapid)` → `Job`: G-code lines, and per line its path and object, a
   timeline of moves with times (for the preview, bed check and stream view), and `PathInfo` for every path (start
   line, start point, power, feed, air), which makes exact resume possible.
3. `Job.program()` → `JobProgram`: comment-free lines for streaming, with cumulative times.
4. `Grbl.run_job(program)` → the **laser-safety gate** asks for the laser-on prompt → `Streamer.start`.
5. The `Streamer` sends with character counting, tracks acks and the executing line, handles faults; the window
   follows its progress.

### The laser-safety gate
`Grbl.send()` and `Grbl.run_job()` are the only ways to the laser. `laser_safety.line_fires()` decides whether a
line could switch the laser on (`M3`/`M4`, or a move with S > 0 while the spindle is on). Firing lines need
`_ensure_armed(kind)`, which calls `request_arm` (the window shows `ArmDialog`). Disarming happens on M5, HOLD, job
end, fault, abort and disconnect.

### Watchdogs
- `StallWatchdog` (thread): the Qt event loop calls `beat()` every 100 ms; if no beat arrives for 2 s during a job,
  it writes the kill sequence straight to the OS handle of the open link (Windows overlapped `WriteFile` on the COM
  handle, or the socket descriptor).
- `WatchdogProcess`: a `pythonw` child running `watchdog_proc.py`, fed JSON heartbeats over stdin with the link
  endpoint. On EOF during a job, or 4 s without a heartbeat, it opens its own connection and sends the kill sequence.
  Logs to `watchdog.log`.

## Tests
Everything runs headless (`QT_QPA_PLATFORM=offscreen` is set by the tests); no laser is needed.

| Command | Covers |
|---|---|
| `python sim/ui_test.py sim/ui_project` | drives the whole window with mouse and keyboard: 50 checks |
| `python sim/layers_menu_test.py` | layers, grouping, menus, styles, colours: 42 checks |
| `python sim/laser_safety_test.py` | arming gate, laser off at job end, idle monitor, freeze / crash watchdogs over WiFi and USB: 32 checks |
| `python sim/arm_dialog_test.py` | the laser-on prompt can only be confirmed by a mouse drag: 11 checks |
| `python sim/theme_test.py` | themes, file cards, no red in Studio's content: 26 checks |
| `python sim/stream_view_test.py` | the rolling stream in preview, run and resume: 19 checks |
| `python sim/gcode_open_test.py` | G-code import, test patterns, an imported file through a WiFi drop and resume: 35 checks |
| `python sim/custom_buttons_test.py` | custom buttons on the simulated laser: 15 checks |
| `python sim/run_from_test.py` | run from object / line, move here, auto-cooling: 20 checks |
| `python sim/extras_test.py` | laser usage, $$ export / import, sounds, shortcuts: 21 checks |
| `python sim/run_failures.py` | the streamer against a simulated GRBL through 17 failure scenarios → `SIMULATION.md` |
| `python sim/e2e_wifi_test.py` | the whole app against a simulated WiFi laser that drops mid-job |

### The simulator
`sim/sim_grbl.py` is a GRBL 1.1 model: a 127-byte receive buffer, a planner with acceleration, status reports with
`Bf:`, `A:` and `WCO`, laser mode, alarms, check mode, jogging (G90 / G91 / G53), and a record of every burn segment
and laser event. `sim/laser_sim.py tcp --port 8080` (or `serial`) runs it as a laser you can connect Edge Burn to.
`sim/tcp_sim_server.py PORT DROP_AFTER` can drop the link mid-job. `sim/net_zoo.py` fakes a network of boards for
Discover.

Plates are checked by coverage: every intended burn segment must be within 0.08 mm of an actual burn, and stray burns
are measured (`run_failures.evaluate`).

## Building the Windows installer
`installer/build.sh` builds `EdgeBurnSetup-1.0.0.exe` **on Linux**; no Windows machine is needed. It needs Python 3,
NSIS (`makensis`), MinGW-w64 and curl.
1. `fetch_winpy.py` assembles a Windows CPython 3.12 runtime from conda-forge archives (unpacked, nothing executed).
2. Windows wheels for PySide6 (only the Qt modules used), svgelements and pyclipper.
3. The `Edge Burn.exe` launcher is compiled from `launcher.c` with the icon and version info (`launcher.rc`).
4. `build_payload.py` stages the app, strips unused Qt parts, and checks that every DLL import is bundled or a
   Windows system DLL.
5. `makensis edgeburn.nsi` packs it.

### The installer script (`edgeburn.nsi`)
- Modern UI 2 pages: welcome, folder, options, installing, finish; uninstaller.
- **Dark mode:** `DarkPage` runs on every page and recolours it: DWM dark title bar, `DarkMode_Explorer` theme on push
  buttons, list and tree; classic theme plus colours on checkboxes and frames; a red progress bar.
- **Art:** `art/welcome.bmp` (logo panel, 164 × 314), `art/header.bmp` (150 × 57), `art/avatar_hello.bmp` (shown
  under the progress bar, created at run time sized to the space left), `art/avatar_done.bmp` (finish page).
  Pictures must be BMP; transparent PNGs are flattened onto the page colour `#141418`.
- After installing, it runs `main.py --selftest` and writes `selftest.log`.

## Screenshots
`python docs/make_screenshots.py` regenerates `docs/img/*` from `docs/demo_plate.svg`. `sim/arm_dialog_test.py`
writes `docs/img/arm_dialog.png`.

## Style
- Plain, readable Qt code; no QML.
- All user-visible text in plain English, without jargon.
- Anything that can switch the laser on goes through `Grbl.send` / `Grbl.run_job`. Never write to the transport
  directly, except the watchdogs' emergency path.
- New features come with a test in `sim/`.
