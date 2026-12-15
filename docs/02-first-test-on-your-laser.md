# 2. First test on your laser

Edge Burn has been tested thoroughly against a simulated GRBL laser: over 300 automated checks, 17 link-failure
scenarios, and freeze/crash watchdog timings. **It has not yet been tested on a real machine.** This chapter walks
you through a careful first session, from nothing moving to a first cut, so that any surprise happens at low power
on scrap material.

Work through the stages in order. Each one ends with what you should see. If something differs, stop there, and see
[What to send back](#what-to-send-back).

---

## Stage 0 – Prepare
- [ ] **Goggles** rated for your laser's wavelength (blue diode lasers: 445–455 nm, OD5+) for **everyone** in the
      room.
- [ ] **Enclosure closed**, or the work area clear of people and pets.
- [ ] **Scrap material** on the bed: thin plywood or cardboard. Nothing you care about.
- [ ] **Fire safety:** a fire extinguisher or a fire blanket within reach. Never leave the machine while it runs.
- [ ] **A way to cut power:** know where the laser's power switch or plug is, and be able to reach it.
- [ ] **Focus** the laser on the scrap as the manufacturer describes.
- [ ] Install the latest **`EdgeBurnSetup-1.6.1.exe`**. Close LaserGRBL, LightBurn and the laser's own app: an ESP32
      board accepts only one client at a time.

## Stage 1 – Connect, nothing moves
1. Power the laser and plug in USB. Start Edge Burn.
2. The connection label at the top should turn to **Connected** within a few seconds, with the firmware version in
   the console. If it doesn't, press **Connect**, or try *Grbl ▸ Discover lasers* (**Ctrl+D**).
3. *Grbl ▸ Link test.* It runs the current job in GRBL's **check mode** (`$C`): every line is sent and checked, but
   nothing moves and the laser stays off. You get firmware, settings, latency and the link's headroom.

**Expected:** connected, Link test passes, headroom above 1.5×.

## Stage 2 – Check the GRBL settings
*Grbl ▸ Settings ($$)*, or press the **$$** button. Then press **Export…** and keep the file as a backup before
changing anything.

| Setting | Should be | Why |
|---|---|---|
| `$32` | **1** (laser mode) | the laser goes dark whenever the head stops, including if the PC freezes. **Most important setting.** The laser-on prompt warns in orange if it's 0 |
| `$30` | your Max S, usually **1000** | must match *Max S* in the machine profile, or power % is wrong |
| `$31` | 0 | minimum power |
| `$110`, `$111` | max X / Y speed (mm/min) | as the manufacturer set them |
| `$120`, `$121` | acceleration (mm/s²) | as the manufacturer set them |
| `$130`, `$131` | bed size in mm | used by soft limits |
| `$20` | 1 if the machine homes | soft limits: refuse moves outside the bed. Needs homing (`$22=1`) |
| `$22` | 1 if it has homing switches | homing on |
| `$10` | Edge Burn sets this itself | it needs the buffer report |

To change a value, edit it in the table (it turns orange) and press **Write changes**. Only changed values are sent.

**Expected:** `$32=1`, `$30` matches the profile.

## Stage 3 – Moves with the laser off
1. If the machine has homing switches, press **HOME**. Otherwise jog the head to the front-left corner of your
   material and press **ZERO XY**. That point is now X0 Y0.
2. Jog with the arrow buttons in the left panel. Check the head moves the right way: **+X right, +Y away from you**.
   If it's mirrored, fix the axis direction (`$3`) before going further.
3. Open `docs/demo_plate.svg` from the Files tab (or any small SVG) and move it near the origin.
4. Press **FRAME.** The head traces the job's outline with the laser **off** (Edge Burn sends `M5` first).

**Expected:** correct directions, and the frame outlines the job where you expect it on the material.

## Stage 4 – The laser-on prompt
1. Press **RUN.** The laser-on prompt appears: the job details, a red warning, and the avatar with the goggles
   parked on the right.
2. Press **Enter**, **Space** and **Y**. Nothing happens.
3. Drag the goggles only halfway and let go. They slide back; nothing happens.
4. Press **Esc** (or *Cancel — laser stays off*). The prompt closes and nothing is sent.

**Expected:** only a full drag of the goggles onto her face can start a job.

## Stage 5 – First burn at low power
1. *Edit ▸ Cut presets* (**Ctrl+P**): make a style **Test**, mode *line*, **Power 10 %**, **Speed 1000**, 1 pass.
2. Draw or import one small square (e.g. 20 mm). Right-click ▸ *Style ▸ Test*.
3. **PREVIEW** (P) to see the path, then **RUN**. Drag the goggles on.

**Expected:**
- the head travels to the square, marks it faintly, and stops;
- the console stream shows the lines being sent, with older lines fading;
- at the end, the status bar says **Job complete** and the console logs *laser disarmed: plate finished — laser off*.

## Stage 6 – HOLD and continue
1. Run the same square again at 10 %.
2. Halfway, press **HOLD.** The head stops and the laser goes dark.
3. Press **RESUME.** The laser-on prompt appears again (*Continue after HOLD*), because someone may have opened the
   lid. Drag the goggles on. The job continues from where it stopped.
4. Run it once more and press **STOP** halfway. The job ends, the laser is switched off.

**Expected:** HOLD always needs the prompt to continue. STOP ends cleanly.

## Stage 7 – Safety watchdogs (optional, at 10 % on scrap)
These check that the laser goes dark if Edge Burn itself fails. Use the 10 % Test style, keep a hand near the power
switch, and stay with the machine.

**A. Edge Burn is killed mid-job:**
1. Start a longer job at 10 % (a large square, slow speed).
2. Open Task Manager ▸ *Details*, find **Edge Burn.exe**, and press **End task**.
3. The separate watchdog process notices within a fraction of a second, connects and sends stop, reset and `M5`.
   In simulation the laser was dark after about 0.3 s.
4. In `%USERPROFILE%\.edge_burn\watchdog.log`, the watchdog writes what it did.

**B. USB unplugged mid-job:**
1. Start the job at 10 % and pull the USB cable.
2. With `$32=1` the beam stops when the head stops, within about 3 s at most (Edge Burn never queues more than
   ~3 s of moves, and splits burn moves into pieces of at most 1 s).
3. Plug it back in. Edge Burn reconnects. If the controller was reset, it asks you to home or confirm the position
   before offering to resume.

**Expected:** the laser goes dark in both cases. If it does **not** go dark in A, switch the machine off and send
the watchdog log (below).

## Stage 8 – Find your cut settings
1. *Tools ▸ Test patterns ▸ Cutting test:* squares at one power, speed across and number of passes up. Type your
   material in *Material* so it's burned onto the plate. Generate, preview, run.
2. The fastest square that drops out is your cut setting. Put it into the **Cut** style (power, speed, passes).
3. *Tools ▸ Kerf test:* cut the test square with that style, measure the piece with calipers, enter the
   measurement. Parts now come out at their drawn size.
4. For engraving, *Test patterns ▸ Power vs speed* makes a grid of filled squares.

## Stage 9 – A real job
Open your design, assign styles, **Auto order**, **PREVIEW**, **FRAME**, **RUN**. Stay with the machine.

---

## What to send back
If anything behaves differently from this chapter, send:
1. **Which stage and step**, and what you saw instead.
2. **The console:** right-click in the console ▸ select all, copy, paste into a text file.
3. **The log files** from `%USERPROFILE%\.edge_burn\`:
   - `crash.log`: if Edge Burn didn't start or crashed;
   - `watchdog.log`: anything the watchdog process did;
   - `selftest.log`: the installer's self-test;
   - `app.json`: your settings (your WiFi password is not stored in it).
4. Your **`$$` export** from stage 2.
