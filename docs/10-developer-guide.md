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
  watchdog_proc.py      the watchdog pair: two processes that watch Edge Burn and each other (standard library only)
  preview_worker.py     the low-priority process that renders file-card pictures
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
  Logs to `watchdog.log`. If it dies, `Grbl._keep_watchdog_alive()` starts a new one within a second and resends
  the job state.
- `main._excepthook`: an unhandled error during a job sends the kill sequence first (PySide6 routes exceptions
  from Qt slots here; the app keeps running, the job is left in *fault*).

### The laser re-arm rule
`Grbl._arm_expiry()` runs on every UI beat. Once the laser has been unable to burn for `rearm_after_s` (≤ 5 s) —
the controller not in Run/Jog, or the job held, cooling or stalled — the arming lapses. A job held that long is
faulted as `paused` (feed hold, then reset at standstill), so the controller has nothing queued that its own resume
button could restart. `Streamer.may_fire` (wired to `Grbl.armed`) is asked before every job line that can fire; a
`False` faults the job as `not_armed` instead of sending. `RT_RESUME` with the arming gone asks the prompt first.

### The watchdog pair
`laser_safety.WatchdogProcess` writes a heartbeat into `~/.edge_burn/run/<pid>/hb.bin` (a memory-mapped
`[counter u64][length u32][JSON]`, counter odd while writing) and starts `watchdog_proc.py --role A` and `--role B`.
Each registers in `wd-<role>.json` (a second one for a role exits), watches Edge Burn's process (a handle on
Windows, a pidfd on Linux) and the heartbeat counter, and restarts its partner through `spawn()` (a spawn lock
prevents doubles). On an incident the first to create `action.lock` acts; the other takes over only if that one
dies before writing `done`. Edge Burn calls `ensure()` from the UI beat and from the stall-watchdog thread.

### Preview cards
`explorer.PreviewWorker` runs `preview_worker.py` as a separate process (it lowers its own priority) and sends it
one file at a time, smallest first, with a 90 s timeout. `explorer.PreviewCache` keeps one folder per visited folder
under `~/.edge_burn/previews/`, PNGs named `<name hash>-<size>-<mtime ns>-<scheme hash>`, errors as `.err` JSON, and
`workdays.json`; at start it deletes folders not visited on the last `preview_keep_days` work days. The window only
blits the PNGs (`thumb()` is a stat() and a dictionary look-up).

### Keeping the UI thread light
Python threads share one interpreter lock, and **PySide6 holds it for the whole of every Qt C++ call**. A long
draw call in *any* thread therefore freezes the UI thread, the streamer and the watchdog heartbeat; past 2 s the
stall watchdog stops the job. Rules that follow from this:
- No heavy work while `Grbl._laser_may_be_on()`: the main window refuses to open files (`_not_while_burning`)
  and defers `_recompile` (`_recompile_stale`).
- Previews run in their own process (above), capped at `PREVIEW_MAX_POINTS`.
- The canvas batches big designs (`BULK_MIN` = 400 shapes): plain shapes are drawn by one `BulkLayer` item from
  `QLineF` lists (Qt strokes one giant `QPainterPath` ~80× slower) with `DeviceCoordinateCache`; the individual
  `ShapeItem`s get `ItemHasNoContents` but still do hit tests, selection and dragging. Selected, hovered,
  out-of-bed and open-path shapes draw themselves on top. Order labels and travel lines of big designs are drawn
  into a cached overlay pixmap (`_overlay_pixmap`); the job box uses bounding boxes cached per `_geo_gen`.
- Imports refuse files over `MAX_POINTS` / `MAX_SHAPES` / `MAX_LINES` (`svg_import.TooBig`) before the expensive
  parse. Big XML is fed to the parser in 1 MB chunks (one parse call would hold the lock for seconds). Previews pass
  `cancel=` so they stop when a job starts.
- `MainWindow` sets `sys.setswitchinterval(0.001)`: with a busy background thread, every Qt call the UI thread
  makes can otherwise wait up to 5 ms to get the lock back (the network sweep froze the window for 15 s this way).
- `Grbl._wake_check()` sits in front of every way into the streamer (data in, tick): a gap of more than 2 s that
  began with the laser on means the app was frozen mid-job, so the job is stopped before streaming on. Starting or
  resuming a job resets it (compiling a big job can take seconds).
- The planned next step is to move the streamer into its own process, so nothing the window does can delay it.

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
| `python sim/order_equiv_test.py` | the fast auto order and kerf loop depths give exactly the original results (`sim/reference/`) |
| `python sim/rearm_test.py` | the laser never comes back without the prompt: holds, machine holds, stalls, cooling, console, streamer gate |
| `python sim/preview_cache_test.py` | preview cards: work-day eviction, versions, the worker process (smallest first) |
| `python sim/blindspot_fuzz.py --seeds 100` | random faults on 8 kinds of controller firmware, judged by safety rules instead of expected results → `BLINDSPOTS.md` |
| `python sim/beta_testers.py` | 18 sessions of five virtual beta testers clicking through the real window, judged from the simulator's ground truth → `BETA_TESTERS.md` |
| `python sim/paintguard_test.py` | a failing paint handler neither crashes the app nor stops a job: 8 checks |
| `python sim/signal_args_check.py` | static: no button's `clicked(bool)` lands in a slot parameter; no undefined names (pyflakes) |
| `python sim/crash_matrix_test.py` | the real app crashed / killed / frozen / closed mid-cut in 28 ways → `CRASH_MATRIX.md` (on Windows: the 16 WiFi cases) |
| `python sim/stress_svg_test.py` | huge and hostile files in the Files tab, the editor and during a job → `STRESS_TEST.md` |
| `python sim/benchmark.py` | speed of every stage, streaming line rates, canvas frame times → `BENCHMARK.md` |
| **`python sim/system_test.py`** | **all of the above in one go** (add `--bench` for the benchmark, `--quick` for a short run) → `SYSTEM_TEST.md` |

Run `python sim/system_test.py --bench` before every release. Each report compares itself with the previous run
(`sim/*_results.json`), so a change in behaviour or speed stands out.

### Windows and Linux on every push
`.github/workflows/system-test.yml` runs `python main.py --selftest` and `python sim/system_test.py --ci --quick` on
GitHub's `windows-latest` and `ubuntu-latest` machines (Python 3.12, the version the installer ships) after every
push to `main`. The test harness is the same on both: `sim/_plat.py` hides the differences (ending a process
without warning, freezing and thawing one, a native crash, peak memory). On Windows three parts are skipped and
listed as such (`POSIX_ONLY` in `system_test.py`): the USB cases need a pseudo serial port, the stress test a
per-process memory limit. `--ci` leaves the committed reports alone, writes `SYSTEM_TEST_<system>.md`, and prints
the output of any failed part into the log.

### The blind-spot fuzzer
The 17 failure scenarios in `run_failures.py` each have an expected result. `sim/blindspot_fuzz.py` has none: it
draws one or two faults at random moments (drops, stalls, brown-outs, lost and duplicated replies, corrupted lines,
a frozen controller, the machine's own hold button), runs the real streamer through them on each firmware variant,
and checks rules that must hold whatever happens:
- no stray burn of 1 mm or more, and nothing burned outside the plate's paths;
- the job is never stuck: it finishes or ends in a state the operator can resume from;
- "finished" means at least 99.9 % of the plate is cut;
- the beam is never on while the head stands still (ground truth, below), except while the controller itself is frozen;
- at the end the beam is off and the controller has `M5`.

`--only SEED:VARIANT` replays one run with its event log. A failure is a blind spot: fix it, then add the seed's
scenario to `run_failures.py` if it deserves a permanent place.

### Firmware variants and the ground-truth beam
`sim_grbl.SimGrbl` takes `laser_mode`, `accel`, `rx`, `planner`, `s10` (`$10` status options), `bf`, `wco_every`
and keeps a `settings` dict that `$n=v` changes. `laser_sim.VARIANTS` names eight combinations: `classic`,
`sparse_status`, `factory_status` (`$10=1`), `no_bf`, `wpos`, `big_buffers`, `slow_decel`, `laser_mode_off`.
The simulator also keeps the truth about the beam, independent of what Edge Burn believes: `beam`, `beam_log` (every
on/off with its time), `beam_on_s`, and `still_beam` (every interval the beam was on while the head stood still;
`M3`, `$32=0` and a frozen controller produce these). Safety checks in the fuzzer and the beta testers read only
this.

### Virtual beta testers
`sim/beta_testers.py` starts the simulated laser and the real window (`sim/_beta_child.py`), and lets a persona
drive it with real mouse and key events — including dragging the goggles in the laser-on prompt:

| Persona | What they do |
|---|---|
| `beginner` | follows the handbook slowly, cancels the prompt once, presses HOLD, resumes |
| `impatient` | Enter and Space on every dialog, double-clicks RUN, HOLD / RESUME / STOP at random |
| `walkaway` | starts the job and leaves; the machine's hold button is pressed, the link stalls |
| `power` | runs a G-code file with `M3`, switches theme and opens files mid-job, uses the console focus beam |
| `chaos` | random buttons, menu actions, keys and prompt answers |

The oracle (`judge`) never looks at Edge Burn's own state. From the simulator's ground truth and the tester's log
it checks: no beam without a prompt the tester confirmed (also after any pause longer than the re-arm time), no
confirmation by keyboard or after Esc, no beam with the head standing still (except an `M3` file run as written and
the focus beam for at most 7 s), beam off and `M5` at the end, no error in `crash.log`, the window never
unresponsive for more than 1 s during a job, and the plate complete when the persona saw the job through.
Add a persona as a function in `_beta_child.py` and a row in `SESSIONS`.

### The crash matrix: running and extending it
`sim/crash_matrix_test.py` starts the simulated laser (`laser_sim.py`, WiFi or USB), starts the real window in a
child process (`sim/_stress_child.py job … --fault KIND`), runs the test plate, waits until the laser is really
burning, and injects the fault (`sim/crash_faults.py`). The simulated controller's event log then says how long the
laser kept burning, whether a hold / reset arrived, and the final spindle state; `watchdog.log` and `crash.log` in
the child's home say which layer acted.

- Run one or a few: `python sim/crash_matrix_test.py kill9 freeze` (ids containing those words). `--list` shows all.
- **New kind of failure:** add it to `KINDS` and `inject()` in `crash_faults.py` (it runs on the app's UI thread).
- **New case:** add a row to `SCENARIOS`: `fault`, `link` (`wifi`/`usb`), `dark` (seconds the laser may keep
  burning, or `None` if the job must carry on), `m5` (controller must end with the laser off), `alive` (app must
  survive / die / either), optionally `user="nobody"` to lock the USB port to the app the way Windows does, and
  `gap` for a known limitation shown in the report.
- A full run writes `CRASH_MATRIX.md` and `sim/crash_matrix_results.json`; a case that flips between runs is marked.

### Stress files
`python sim/make_huge_svgs.py DIR [--scale S]` writes the hostile files (200,000 paths, a 5-million-point polyline,
3,000 nested groups, an 80 MB embedded bitmap, an XML entity bomb, a truncated file, a 4-million-line G-code file
…). `--scale 0.05` makes a quick set.

### The simulator
`sim/sim_grbl.py` is a GRBL 1.1 model: a 127-byte receive buffer, a 15-block planner (each block at its feed rate;
no acceleration), status reports with
`Bf:`, `A:` and `WCO`, laser mode, alarms, check mode, jogging (G90 / G91 / G53), and a record of every burn segment
and laser event. It also records **starvation**: moments mid-job when the laser is enabled but the planner is
empty because the host didn't send lines fast enough (`starves`). `laser_sim.py --events FILE --burns FILE` writes
its event log and burn record for tests. `sim/laser_sim.py tcp --port 8080` (or `serial`) runs it as a laser you can connect Edge Burn to.
`sim/tcp_sim_server.py PORT DROP_AFTER` can drop the link mid-job. `sim/net_zoo.py` fakes a network of boards for
Discover.

Plates are checked by coverage: every intended burn segment must be within 0.08 mm of an actual burn, and stray burns
are measured (`run_failures.evaluate`).

## Building the Windows installer
`installer/build.sh` builds `EdgeBurnSetup-1.8.0.exe` **on Linux**; no Windows machine is needed. It needs Python 3,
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
