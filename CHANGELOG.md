# Changelog

All versions so far are tested against the simulated laser; none has yet been run on a real machine. From v1.6.1 the
installer file carries the version (`EdgeBurnSetup-1.6.1.exe`); before that it was always `EdgeBurnSetup-1.0.0.exe`.

## v1.7.0 – 2026-12-16
- **The laser never comes back on by itself.** Once it has been unable to burn for more than 5 s (held, a cooling
  break even in *automatic* mode, the machine stopped on its own, a stalled link, the head standing still after a
  console command), continuing needs the goggles prompt again. A job held longer than that is stopped for good: the
  controller's queue is flushed, so not even the machine's own resume button can restart it, and it stays
  resumable. The streamer itself now refuses to send any line that can fire unless the laser is armed.
  `rearm_after_s` in `app.json` can only make the 5 s shorter. Tested in `sim/rearm_test.py`.
- **Watchdog pair.** Two watchdog processes watch Edge Burn and each other, through a heartbeat in a small shared
  file. If one dies, its partner starts a new one within half a second, even while Edge Burn is frozen. Edge Burn
  restarts them too, from its window and from its watchdog thread. Only one acts on an incident, and the other takes
  over if that one dies midway. The crash matrix has 3 new cases (28 in all).
- **Preview cards come from their own process.** A low-priority worker process renders each card once into a small
  picture, smallest file first. The window only shows the pictures, so huge files can't freeze it, and previews
  keep coming during a job. A changed file keeps its old card, marked *updating…*, until the new one is ready.
- **Preview cache per visited folder.** Cards are kept only for folders you open. A folder's cards are deleted once
  Edge Burn was used on 10 different days without opening it (many starts on one day count once; days off don't
  count). `preview_keep_days` in `app.json`.
- Fixed: preview colours in the Studio theme (the worker now uses the window's theme), and the system test now
  reads the UI test's fresh report.

## v1.6.1 – 2026-12-15
Found by the new system test, crash matrix and huge-file stress test:
- **Watchdog false trips fixed.** A big file's preview card, or a design with thousands of shapes on the canvas,
  could freeze the window for 2–16 s mid-cut. The stall watchdog then stopped a healthy job. While the laser may be
  on, previews now wait, opening files waits and edits don't recompile. Big designs draw batched (below).
- **Watchdog process restarted if it dies.** Before, a killed watchdog process left a later crash with only the
  machine-side failsafe.
- **Auto order up to ~500× faster, same order:** 10,000 shapes went from minutes to well under a second. The cut
  order is identical to the old algorithm, checked in 546 runs (`sim/order_equiv_test.py`).
- **Big designs draw batched:** from 400 shapes the canvas draws plain shapes as one cached layer, and order
  numbers and travel lines as a cached overlay. Laser-head redraw with 50,000 shapes went from 2.9 s to 0.03 s,
  and zooming from up to 10 s to 0.2 s.
- **Size limits:** SVGs over 1 million points or 30,000 separate shapes, and G-code files over 2 million lines, are
  refused up front with a clear message instead of using 4+ GB of memory and minutes of work (`max_points` and
  `max_gcode_lines` in `app.json`). Preview cards stop at 500,000.
- **Big designs no longer stop their own job.** Pressing RUN on a design that took over 2 s to compile, or the first
  moments after any long busy spell, could have been mistaken for a frozen window (found and fixed in this round).
- **Stop on close / disconnect:** closing Edge Burn ("Stop it and exit") or disconnecting during a job now writes
  feed hold, reset and M5 straight to the link. Before, the controller could be left on feed hold with the laser
  enabled and moves still queued.
- **Waking from a freeze:** if the window was frozen during a job (suspended, stuck in native code), Edge Burn stops
  the job before streaming on, instead of briefly carrying on (the laser came back on for ~0.5 s in the test).
- **Long burn moves are split** into pieces of at most 1 s (25 mm at 1500 mm/min), so the controller never has more
  than a few seconds of burning queued, even with long lines. G-code files from other programs run as written.
- **Unhandled errors** now also stop the streamer from sending the few lines it had queued.
- **Smoother with background previews:** Python's thread switch interval is 1 ms (was 5 ms); the network sweep
  opens its sockets in small batches; big XML files are parsed in chunks; previews step aside when a job starts.
- **Files tab:** one preview at a time, decimated to the card before drawing, queued previews dropped when you
  change folder, and the card says *too big to preview* or *preview after the job*.
- **SVG import:** curves and arcs flatten up to 25× faster with identical points. Groups nested thousands deep no
  longer crash the import.
- **G-code import:** up to 22× faster on large files (the air-assist scan was quadratic).
- **Kerf compensation:** telling outlines from holes is ~100× faster on big designs (10,000 loops: 8.7 s → 0.07 s),
  with identical results (checked against the old code in `sim/order_equiv_test.py`).
- New tests: `sim/system_test.py` (everything), `sim/crash_matrix_test.py` (25 ways to crash, kill, freeze or
  close the app mid-cut), `sim/stress_svg_test.py`, `sim/benchmark.py`, `sim/order_equiv_test.py`. The laser
  simulator now records controller starvation and every burned segment.

## v1.6.0 – 2026-12-15
- **Handbook:** full documentation in [`docs/`](docs/README.md): getting started, a step-by-step first test on your
  laser, laser safety, designing and running jobs, tools, settings, G-code reference, troubleshooting, developer
  guide.
- **Auto order now honours the style's Order priority** (lower first, e.g. Score before Cut), after the
  inside-first rule and *engrave first*. The style editor already offered the setting; it had no effect before.

## v1.5.7 – 2026-12-14
- Laser-on prompt: a bold red warning (close the machine, goggles on) replaces the two checkboxes.
- A drawn arrow (red in Night, cyan in Studio) shows where to drag the goggles.

## v1.5.6 – 2026-12-14
- Laser-on prompt uses the Edge Burn avatar: her face, and the goggles as a separate layer that slides in from the
  right and lines up exactly on her eyes.

## v1.5.1 – v1.5.5 – 2026-12-14
- Full Edge Burn logo on the splash screen, the empty canvas and the About box; the small logo stays for icons.
- Dark-mode installer: dark pages, buttons, title bar and lists; red progress bar, twice as tall.
- The avatar waves hello under the progress bar while installing, and appears with her tablet on the finish page.

## v1.5.0 – 2026-12-10
LaserGRBL features for vector work:
- Open and run existing G-code files (arcs, inches and relative moves normalised), with preview, bed check,
  laser-on prompt, watchdogs and resume. Convert to editable shapes on demand.
- Test patterns: power vs speed, cutting test, shake test, with single-stroke labels.
- Custom G-code buttons (button / two-state, placeholders, import / export), through the laser-safety gate.
- Run from an object or a line; Move laser here; auto-cooling breaks (between paths only; ask or automatic).
- Laser usage counter with module life; $$ export / import; sounds; keyboard shortcut editor.

## v1.4.4 – 2026-12-10
- Studio theme: no red in the canvas, layers list, file cards or controls; cyan selection; red styles shown blue.

## v1.4.2 – v1.4.3 – 2026-12-10
- Colour by layer / group: each layer and group gets its own theme colour, followed by the canvas, layers list,
  preview, console stream and file cards. *View* toggle back to style colours.

## v1.4.0 – v1.4.1 – 2026-12-10
- **Laser safety:** nothing that can switch the laser on is sent without the laser-on prompt (no keyboard way to
  confirm); laser off at job end, stop, fault, HOLD, disconnect; idle monitor.
- **Watchdogs:** a stall-watchdog thread (2 s) and a separate watchdog process (crash / kill) write the laser-off
  sequence directly to the link.
- Night / Studio themes with a live preview switch.

## v1.3.0 – 2026-12-08
- Rolling, colour-coded G-code stream in the Console tab, in preview and during a run.

## v1.2.0 – v1.2.1 – 2026-12-07
- Right-click menus with multi-select (style, group, order, layer, lock, hide); window-wide group / ungroup.
- Colour-coded cut preview. Full README with screenshots.

## v1.1.0 – 2026-12-07
- Kerf compensation (part / pocket), overcut, kerf test; Move onto bed; decimal separator fix.

## v1.0.1 – v1.0.2 – 2026-12-07
- Fixes from the Windows interface test; bed check before Run and Frame; full-size app icon.

## v1.0.0 – 2026-12-07
- First version: SVG import and layout editing, layers and groups, styles, repair, auto order, cut preview,
  character-counting streamer with failure recovery and exact resume, USB / WiFi discovery, WiFi setup, Link test,
  project explorer, single-file Windows installer.
