# 5. Running a job

---

## The machine controls (left panel)
| Control | Does |
|---|---|
| **Connect / Disconnect** | opens or closes the link. Edge Burn also connects by itself at start-up |
| **Jog arrows** | move the head by the chosen step (0.1–100 mm) at the jog speed. Laser off |
| **Step / speed** | jog step size and speed (mm/min) |
| **POWER OVERRIDE / SPEED OVERRIDE** | scale a running job's power and speed live (GRBL's realtime overrides). They never switch the laser on by themselves |
| **RESET 100%** | puts both overrides back to 100 % |
| **Theme switch** | Night / Studio |
| **Coordinates (DRO)** | the work position (WPOS) and machine position (MPOS) |
| **NUMPAD** | numpad jog on / off (also **Ctrl+5**) |

The bottom toolbar: **RESET** (soft reset, Ctrl-X), **HOME** (`$H`), **UNLOCK** (`$X`), **FRAME**,
**ZERO XY** (set the current position as X0 Y0), **ORIGIN** (go to X0 Y0), **$$** (GRBL settings), **FIT**,
**PREVIEW**, and **▶ RUN · ❚❚ HOLD · ■ STOP**.

### Numpad jog
| Key | Action |
|---|---|
| **Ctrl+5** | numpad jog on / off. A red frame shows it's on |
| 1–9 | tap: one step · hold: keep moving until released |
| 5 | tap: home (`$H`) · tap again while homing: stop |
| + / − | jog speed up / down |
| * / / | step size up / down |

While it's on, numpad keys never type into text fields. NumLock can be on or off.

---

## Setting the origin
Jobs are positioned from the **work origin** (X0 Y0), the front-left corner of the bed as drawn.
- **With homing switches:** press **HOME**, and keep the work origin at the bed corner.
- **Without homing:** jog the head to the front-left corner of your material and press **ZERO XY**.
- **ORIGIN** returns the head to X0 Y0.

If the controller is reset (power glitch, some USB reconnects), the position is unknown. Edge Burn then refuses to
run until you home, or zero again on the same spot.

---

## Frame
**FRAME** traces the bounding box of the visible job with the laser **off** (`M5` first), at the jog speed (at least
1000 mm/min). Use it to check the job fits the material. It runs the bed check first.

---

## Run
1. **RUN.** Edge Burn compiles the job, runs the bed check, and checks the controller:
   - the position must be known (homed or zeroed);
   - no other job can be running or interrupted;
   - if any shapes have open paths, the laser-on prompt says how many.
2. **The laser-on prompt** shows the file, the styles with power, speed and passes, and the estimated time. Drag the
   goggles onto her face. See [chapter 3](03-laser-safety.md).
3. The job streams. The progress bar and the rolling console show where it is. The
   canvas shows the laser position.
4. At the end, Edge Burn sends `M5`, the laser counts as switched off, and the status bar says **Job complete**. A
   chime plays, if sounds are on.

### The rolling console
The Console tab shows the G-code as it streams, like a terminal:
- new lines appear at the bottom, older ones scroll up and fade;
- each line is coloured like the object it belongs to (layer or style colour);
- ▶ marks the line executing now, ✓ the acknowledged ones, · the queued ones;
- scroll back to look at earlier lines.

The same view follows the cut preview.

---

## HOLD, RESUME and STOP
| Button | Does |
|---|---|
| **❚❚ HOLD** | GRBL feed hold (`!`): the head decelerates and stops, the laser goes dark. Arming ends |
| **▶ RESUME** | continue after HOLD. **Needs the laser-on prompt**, because the lid may have been opened |
| **■ STOP** | ends the job: hold, then reset, the laser off. The job can't be resumed |

---

## Run from a chosen point
LaserGRBL's *run from position*, two ways:
- **From an object:** right-click it ▸ **Run from here**. The job starts at that object's first path.
- **From a line:** *Grbl ▸ Run from line*, then enter a line number. Numbering is as in *Export G-code* and in the
  console stream.

The head travels there with the laser off, power and feed are restored, and the job carries on to the end. The
laser-on prompt shows *▶ starting from …*. Use it to redo the end of a job, or to skip parts that are already cut.

---

## Move the laser by clicking
Right-click an empty spot on the canvas ▸ **Move laser here**. The head jogs there with the laser off, kept inside
the bed. Available when connected and no job is running.

---

## Auto-cooling
Diode lasers last longer with breaks during long jobs. *Tools ▸ Connection & app settings ▸ Auto-cooling*:

| Setting | Default | Meaning |
|---|---|---|
| Give the laser a break during long jobs | off | turns auto-cooling on |
| Burn for | 10 min | job time between breaks |
| Then cool for | 60 s | length of each break |
| After the break | **Ask with the laser-on prompt** | or *Continue automatically* |

How a break works:
1. When the burn time is up, Edge Burn stops feeding lines **at the next gap between paths**, never in the middle
   of a cut.
2. The controller finishes what it has, then Edge Burn sends `M5`.
3. The status bar counts down: *Cooling break: laser off, continuing in 0:42*.
4. After the break:
   - **Ask** (default): the laser-on prompt appears. If you aren't there, the job waits with the laser off, and
     **▶ RESUME** continues when you're back.
   - **Automatically:** the laser mode the job was using (`M4` or `M3`) is restored and the job continues. Your
     original confirmation for the job covers it.

---

## Interruptions and resume
If the link drops, the controller raises an alarm, rejects a line, resets itself, or Edge Burn was closed during a
job, the **Job interrupted** window opens. It says what happened and re-checks every quarter second what can be done:

| Button | Use it when |
|---|---|
| **Resume** | the position is known. Edge Burn works out where the head stopped (or the last position it reported), travels there with the laser off, and continues. Needs the laser-on prompt |
| **Home ($H)** | the controller was reset: home to recover the position, then Resume |
| **Unlock ($X)** | an alarm locked the controller |
| **Align on corner…** | re-reference on a corner that is already cut. Works without homing |
| **Position is correct…** | only if you zeroed the head again on exactly the same work origin yourself |
| **Abort job** | give up on it |

Causes it recognises: the link was lost, the controller rejected a line, an alarm, a controller reset, lost data
between PC and laser, and Edge Burn closed during a job.

### Align on a cut corner
*Tools ▸ Align on a cut corner* (also offered when interrupted): click a corner on the canvas that is already cut
in the material, jog the laser's pointer exactly onto that corner, and press **Set**. The position is now exact
again, without homing.

### After a crash or power cut of the PC
The job and its progress are saved every second (`journal.json`). On the next start Edge Burn offers to restore the
job so you can resume where it stopped.

### Link watchdog and failsafes
| Failsafe | What it does |
|---|---|
| Link watchdog | no data for 2 s (USB) or 5 s (WiFi) counts as a dead link |
| Auto-reconnect | follows the USB adapter across COM-number changes, and flushes the controller so a half-received line can't be completed by new data |
| Position check | a controller reset is detected; resume waits for homing or your confirmation |
| Clean stop | errors and alarms: hold → wait for the stop → reset. No line is ever skipped |
| Lookahead cap | the controller is never more than ~3 s of motion ahead |
| Ack check | lost or duplicated acknowledgements are caught from GRBL's buffer report (`$10`, set automatically) |
| No sleep | Windows sleep is blocked while a job runs |
| Safe mode | one line in flight at a time; a rejected line is re-sent in place. Slower on dense curves; for bad links |

The 17 failure scenarios these were tested against are in [SIMULATION.md](../SIMULATION.md).

---

## Export instead of run
*File ▸ Export G-code* (**Ctrl+E**) writes exactly what RUN would stream, as `<file>.nc` with Windows line endings,
after the bed check. Any GRBL sender can run it. Edge Burn can open it again.
