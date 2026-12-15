# 8. G-code reference

What Edge Burn sends to the controller, and why. Everything here is visible in the console stream and in
*Export G-code*.

---

## A compiled job
```gcode
; Edge Burn // Edge Kinetica
G21 G90 G94          ; millimetres, absolute positions, feed in mm/min
M5                   ; laser off
M4 S0                ; laser mode, dynamic power, at zero
; panel A [Cut] 100% F400 x1
G0 X20 Y20           ; travel to the start (laser dark: G0 never burns in laser mode)
G1 X80 Y20 S1000 F400  ; first burn move carries power and speed
G1 X80 Y60           ; following moves keep them (modal)
G1 X20 Y60
G1 X20 Y20
G1 X20.5 Y20         ; overcut: 0.5 mm past the start of the closed loop
; hole B [Cut] 100% F400 x2
; pass 1/2
G0 X40 Y35
G1 X45 Y35 S1000 F400
…
; pass 2/2
…
M9                   ; air off, if it was on
M5                   ; laser off
G0 X0 Y0             ; back to the origin
M2                   ; end of program
```

### Rules
- **`M4`, dynamic laser mode.** With GRBL laser mode on (`$32=1`), power scales with the actual speed, so corners
  and starts don't burn darker, and the laser is dark whenever the head stops. Travel uses `G0`, which never burns in
  laser mode.
- **Power:** `S = power % ÷ 100 × Max S`. With Max S 1000, 30 % is `S300`.
- **Number format:** up to 3 decimals, trailing zeros removed (`20.5`, not `20.500`). Moves that would round to the
  same point are dropped, because zero-length moves make no planner block and would throw off line tracking.
- **Comments** name each object and its style, and each pass and repeat. They are stripped before streaming (GRBL
  doesn't need them), and kept in exported files.
- **Air assist:** `M8` before the first object whose style has *Air* on, `M9` when a style without it follows, and at
  the end.
- **Curves** are already straight segments within 0.01 mm of the true curve (from the SVG import). No arcs are sent.
- **Long burn moves are split** into equal pieces of at most 1 s at their feed rate (25 mm at 1500 mm/min) on the
  same line. GRBL runs collinear pieces at full speed, so the cut is unchanged, but no single queued move can keep
  the laser burning long after the PC stops talking to the controller. G-code files from other programs run exactly
  as written and are not split.
- **Kerf** offsets are already applied to the coordinates. **Overcut** is an extra stretch along the start of the
  loop.
- **Fill** styles become back-and-forth hatch lines at the style's interval and angle, starting from the end nearest
  the head.

### Resume and run-from
When a job resumes after an interruption, or starts from a chosen point, Edge Burn sends a small header first:
```gcode
G21 G90 G94
M5
M4 S0
G0 X…  Y…            ; travel to the exact restart point, laser dark
M8                   ; if air assist was on there
```
then continues with the job's own lines from that point, with the path's power and feed added to the first move.
A restart in the middle of a straight cut starts at the exact point where the head stopped.

---

## Opening existing G-code
Imported files are normalised (see [chapter 6](06-tools.md#g-code-files)):

| Input | Output |
|---|---|
| `X10 Y20` after a `G1` | `G1 X10 Y20` |
| `G2 X10 Y0 I-5 J0` | many `G1` moves, ≤ 0.005 mm from the arc |
| `G3 X.. Y.. R2` | the same, centre worked out from the radius |
| `G20` + inch coordinates | millimetre coordinates |
| `G91` + relative moves | absolute coordinates |
| `$H`, `$32=1`… | dropped (noted) |
| `G92`, `G28`, `G30`, `G53`, `G54–G59`, `G10` | passed through unchanged (flagged) |
| `M2` / `M30` | `M5`; the rest of the file is ignored |

The program then starts with `; imported from <file> by Edge Burn (absolute mm, arcs as G1)` and `G21 G90`, and
ends with `M5` and `M9`.

A move counts as a **burn** (for the preview, bed check, objects and laser hours) when it is a `G1`/`G2`/`G3` move
with the laser enabled (`M3`/`M4`) and S above 0.

---

## Commands Edge Burn uses
| Command | When |
|---|---|
| `?` | status report, about every 0.2 s |
| `!` · `~` | feed hold · resume (HOLD / RESUME) |
| `Ctrl-X` (0x18) | soft reset (RESET, STOP, clean stop after an error) |
| `0x85` | jog cancel |
| `$J=…` | jogging, Move laser here, CENTRE button |
| `$H` · `$X` | home · unlock |
| `$$` · `$N=v` | read / write settings |
| `$I` | firmware build info |
| `$C` | check mode (Link test) |
| `$10=…` | buffer reporting (the value-2 bit added to your setting), set automatically so lost acknowledgements can be detected |
| `G10 L20 P1 X0 Y0` | ZERO XY |
| `[ESP100]` `[ESP101]` `[ESP110]STA` `[ESP444]RESTART` | WiFi setup on ESP3D-style boards |
| `$Sta/SSID=…` `$Sta/Password=…` `$WiFi/Mode=STA` `$System/Control=RESTART` | WiFi setup on FluidNC |

### Laser-off sequence (watchdogs)
When a watchdog acts, it writes directly to the link, bypassing everything else:
```
!          feed hold: the head decelerates and stops
(0.45 s)
Ctrl-X     soft reset: the planner is emptied, the spindle/laser is switched off
(0.35 s)
M5         laser off, in case the reset was ignored
```

---

## How streaming works
GRBL has a 127-byte receive buffer. Edge Burn uses **character counting**: it keeps sending as long as the bytes not
yet acknowledged fit in the buffer, so the planner never runs dry on dense curves. On top of that:
- a **lookahead cap** keeps the controller no more than about 3 s of motion ahead (plus at most two 1 s burn
  moves; long moves are split, see above);
- each `ok` or `error` is matched to its line; GRBL's buffer report (`Bf:`) is used to catch lost or duplicate
  acknowledgements;
- the executing line is estimated from the acknowledged lines and the planner's fill, which drives the ▶ marker in
  the console and the exact resume point.
