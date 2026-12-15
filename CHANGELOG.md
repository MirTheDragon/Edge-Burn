# Changelog

All versions so far are tested against the simulated laser; none has yet been run on a real machine. The installer
file is still named `EdgeBurnSetup-1.0.0.exe`.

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
