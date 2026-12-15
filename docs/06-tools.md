# 6. Tools

---

## G-code files
*File ▸ Open G-code file* (**Ctrl+Shift+O**), or click a `.nc` / `.gcode` card in the Files tab. Supported:
`.nc`, `.gcode`, `.gc`, `.ngc`, `.tap`, `.cnc`, from LaserGRBL, LightBurn, Inkscape's laser plugins and others.

**The file runs exactly as written**, and gets everything an Edge Burn job gets: the cut preview, the rolling
stream, the bed check, the laser-on prompt, the watchdogs, and resume after a dropout.

### What happens on loading
G-code files of more than **2 million lines** are refused with a message (each line costs about 1 KB of memory once loaded; `max_gcode_lines` in `app.json`).

The file is put into one consistent form, so all of the above works on it:

| In the file | Becomes |
|---|---|
| modal moves (`X10 Y20` without a G word) | `G0` / `G1` written on every move |
| arcs `G2` / `G3` (I/J or R) | short `G1` moves within **0.005 mm** of the true arc |
| inches (`G20`) | millimetres |
| relative moves (`G91`) | absolute positions |
| `$` commands (`$H`, `$32=1`…) | dropped, with a note in the console |
| `G92`, `G28`, `G30`, `G53`, `G54–59`, `G10` | passed through unchanged, flagged: the preview and bed check may not match what they do |
| `M2` / `M30` | end of the program; anything after is ignored |
| power `S`, feed `F`, `M3` / `M4` / `M5`, air `M7` / `M8` / `M9`, dwell `G4` | kept as written |

Notes and warnings go to the console. If the file uses an S higher than the machine's Max S, you're told that GRBL
will clamp it to full power.

### On the canvas
- Each continuous burn becomes an object, in a layer per **power and feed** (e.g. *S1000 · F600*), so each setting
  gets its own colour.
- Large numbers of single-stroke hatch lines with the same setting become one *fill* object.
- Objects can be **selected but not moved**: the file runs as written.
- The Issues tab and the cut-order tags are switched off (open paths are normal in G-code).

### Changing a G-code file
*Edit ▸ Convert G-code to editable shapes* turns it into a normal layout. Each power / feed setting becomes a style
(*G-code S1000 F600*: line mode, one pass, power = S ÷ Max S). After that, it's an ordinary job, compiled by
Edge Burn. Commands that would edit the file (delete, restyle, hide, reorder, repair, move onto bed) offer this
conversion when you use them. Saving a G-code file as an SVG layout also converts it first.

---

## Test patterns
*Tools ▸ Test patterns.* Each pattern opens as a generated G-code job (*Export G-code* keeps it), so it gets the
preview, the bed check and the laser-on prompt before anything burns. Labels are drawn in a single-stroke font at
a low *label power*, and the *Material* text you type is burned in as well. Your settings are remembered.

### Power vs speed
A grid of squares: power across (columns), speed up (rows).
- **Engrave:** each square is filled with a back-and-forth hatch at the chosen density (lines/mm).
- **Lines:** each square is outlined only, for scoring or cutting tests.
- Defaults: 10–100 % in 8 steps, 500–3000 mm/min in 5 steps, 8 mm squares, 6 lines/mm (about 15 minutes).

### Cutting test
Squares at one power: speed across, number of passes up. **The fastest square that drops out is your cut
setting.** Defaults: 100 %, 200–800 mm/min in 5 steps, 1–4 passes, 10 mm squares.

### Shake test
A mechanical check, as in LaserGRBL. It burns a small cross, shakes one axis back and forth with the laser off at
a high feed over growing distances, returns, and burns the cross again. **If the two crosses don't line up, the
axis is losing steps:** loose belt, pulley grub screw, acceleration (`$120`/`$121`) too high, or motor current too
low.

### Common settings
| Setting | Meaning |
|---|---|
| Start at X / Y | where the plate's lower-left corner goes (default 10, 10) |
| Label power / speed | how labels are marked (default 15 %, 1500 mm/min) |
| Material (label) | burned under the grid, e.g. *3 mm birch plywood* |

---

## Custom buttons
A strip of your own one-click G-code buttons sits above the machine toolbar, as in LaserGRBL.

| Type | Behaviour |
|---|---|
| **Button** | runs its G-code |
| **Two-state** | first click runs the ON code and stays pressed; second click runs the OFF code |

Each button is enabled **always**, **when connected**, or **when connected and idle**. Two come set up:
- **AIR:** two-state, `M8` / `M9` (air assist on / off).
- **CENTRE:** moves to the middle of the bed with the laser off (`$J=G90 G21 X{cx} Y{cy} F{f}`), when idle.

**Placeholders** filled in when the button is pressed:

| Placeholder | Value |
|---|---|
| `{bed_w}`, `{bed_h}` | bed size from the machine profile |
| `{cx}`, `{cy}` | the middle of the bed |
| `{x}`, `{y}` | the current work position |
| `{f}` | the jog speed |

**Editing:** the **+** at the end of the strip adds a button. Right-click a button to *Edit*, *Remove*, *Move left*
or *Move right*. *Tools ▸ Custom buttons* lists them all, with **Import** / **Export** to a JSON file.

**Safety:** every line goes through the normal send path. A button whose code can switch the laser on (e.g. a focus
dot `M3 S10`) gets the laser-on prompt, and is refused while a job runs. If you decline the prompt, nothing is sent
and a two-state button stays up.

---

## GRBL settings ($$)
*Grbl ▸ GRBL configuration ($$)*, or the **$$** button.
- **Read** fetches all settings, each with a description.
- Edit a value in the table: it turns orange. **Write changes** sends only the changed ones.
- **Export…** saves the settings to a text file (`$N=value ; description`), a backup before you change anything.
- **Import…** loads such a file into the table and says how many differ from the controller and how many don't
  exist on it. **Nothing is sent until you press Write changes.**

---

## Laser usage
*Tools ▸ Laser usage* counts per machine profile:

| Field | Meaning |
|---|---|
| Laser on | total time on laser-on moves: finished jobs fully, stopped or interrupted jobs for the part that ran, resumed parts too |
| Jobs | finished · stopped / interrupted |
| Counting since | the date of the last reset |
| Expected module life | your module's rated life in hours (diode modules are often quoted at 5,000–10,000 h) |
| Used | the share of that life used, and about how many hours are left |

**Reset counter (new module)** starts again, keeping the life setting.

---

## Kerf test
See [chapter 4, Kerf compensation](04-designing-a-job.md#kerf-compensation).

## Link test
*Grbl ▸ Link test* reads the firmware and settings, measures the link's latency, and streams the current job in
GRBL **check mode** (`$C`): every line is sent and acknowledged as in a real job, but nothing moves and the laser
stays off. It reports the headroom: how much faster the link is than the job needs. Under about 1.5×, use the other
link.

## Discover lasers
*Grbl ▸ Discover lasers* (**Ctrl+D**) sweeps every network the PC is on (a /24 around each adapter's address,
skipping VPN ranges such as Tailscale) and every USB port, and lists laser controllers and boards that could be one:

| Checked | Identified by |
|---|---|
| TCP 23 (FluidNC, Grbl_ESP32, grblHAL) and 8080 (Atomstack, MKS DLC32) | a GRBL status reply; `$I` gives the firmware |
| TCP 80 / 81 web interfaces | page text (FluidNC, ESP3D, Grbl_ESP32, LaserBox, MKS…), and ESP3D's `[ESP800]` |
| `fluidnc.local`, `grblesp.local`, `esp3d.local`, `atomstack.local`… | name lookup |
| the PC's address table | Espressif chips flagged *could be a laser* |
| USB serial ports | GRBL reply; CH340 / CP210x / FTDI / ESP32 chips flagged |

Select one and press **Connect** or **Open web UI**. The laser already connected is listed but not probed again.

## Set up laser WiFi
See [chapter 1](01-getting-started.md#atomstack-a10-and-other-esp32-boards-putting-the-laser-on-wifi).
