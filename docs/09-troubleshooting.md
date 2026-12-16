# 9. Troubleshooting

## Starting
| Problem | Try |
|---|---|
| Edge Burn doesn't start | read `%USERPROFILE%\.edge_burn\crash.log`. Reinstall over the old version |
| The installer's self-test failed | send `selftest.log`; usually an antivirus blocked a file. Reinstall |
| The window is too wide for the screen | slide the panels away with **F7** / **F8** |
| Text or icons look blurry | Windows display scaling; Edge Burn is DPI-aware. Restart it after changing scaling |

## Connecting
| Problem | Try |
|---|---|
| Not found over USB | check the cable is a data cable; install the **CH340** driver; close LaserGRBL / LightBurn, which may hold the port; try another USB port |
| Not found over WiFi | the PC and the laser must be on the same network; ESP32 boards only join **2.4 GHz**; try *Grbl ▸ Discover lasers* (**Ctrl+D**) and connect from there |
| Connected, but another program can't connect | ESP32 boards accept one network client at a time; disconnect Edge Burn first |
| WiFi setup gets no answer to `[ESP…]` | the board runs other firmware; set up WiFi from the laser's screen or app, then enter `IP:8080` in *Tools ▸ Connection & app settings* |
| Frequent dropouts over USB | a shorter cable, away from the laser's power supply; a ferrite core; or use WiFi |
| Frequent dropouts over WiFi | move the router closer; run the Link test; under 1.5× headroom, use USB |
| *Position unknown* when pressing RUN | the controller was reset: **HOME**, or jog to your origin and press **ZERO XY** |
| ALARM state | press **UNLOCK** (`$X`), then home. Alarm 1/2 are limits: check the job fits the bed |

## Jobs

**"too detailed: about N points (Edge Burn's limit is 1,000,000)"** (or *separate shapes*, or *lines*) — the file would need GBs of memory. Simplify
it (Inkscape: *Path ▸ Simplify*, or fewer nodes when tracing a bitmap) or split it into several files. For G-code
files the limit counts lines. You can raise `max_points` / `max_gcode_lines` in `app.json` if your PC has plenty of
memory; expect opening such files to take minutes.

**"Opening a file waits until the job has finished"** — on purpose: loading a big file can freeze the window, and a
frozen window makes the watchdog stop the cut. Open it after the job, or stop the job first.

**File cards say "too big to preview" / "updating…"** — files over 500,000 points get no preview (they still open
if under the size limit). *updating…* means the file changed and the new card is being made.

**"the laser isn't armed any more … confirm with the goggles prompt"** — the laser was unable to burn for more than
5 s (held, a cooling break, the machine stopped, the link stalled), so continuing needs the prompt. Press RESUME.

| Problem | Try |
|---|---|
| Objects show cyan / orange and RUN stops | they are outside the bed: **Move onto bed**, or fix the profile's bed size |
| Parts come out too small, holes too big | set the **kerf** with *Tools ▸ Kerf test* |
| A circle doesn't close where it starts | add **overcut** (0.5 mm in new Cut styles) |
| Parts fall out before their holes are cut | press **Auto order**: inner shapes always go first |
| Something is cut twice | the Issues tab lists **duplicates**; press **Repair** |
| Corners burn darker | check `$32=1` (laser mode); Edge Burn uses `M4` so power follows speed |
| The laser doesn't fire at all | `$32`, `$30` and the profile's Max S must agree; check the style's power isn't 0 and isn't *skip* |
| Too weak or too strong everywhere | profile **Max S** doesn't match `$30` |
| The job is mirrored | the axis direction (`$3`) is wrong for your machine |
| Shapes look jagged in the preview | they're imported within 0.01 mm of the true curve; zoom in. The machine sees the same |
| **"Laser mode is off"** when you press RUN | the controller has `$32=0`. Answer Yes to let Edge Burn set `$32=1`, then press RUN again. Edge Burn doesn't run jobs with laser mode off: the beam would stay on whenever the head stops |
| **"Laser mode unknown"** | the controller didn't answer `$$` within 2.5 s. Check the connection; run only if you know `$32=1` |
| **"Constant power (M3)"** when you run a G-code file | the file switches the laser on with `M3`. *Yes* runs it with `M4` (the beam goes dark when the head stops); *No* runs it as written |
| The job pauses briefly every few seconds; the console says the controller doesn't report its buffer state | the status report has no `Bf:` field. Set `$10=3` if the controller allows it. The job is cut correctly either way |
| After an interruption the console says "a reply or a move was lost on the way" | the count of answered lines was off by one. Resume cuts the last second of moves again so nothing is skipped |
| The console says "drawing error in … — details in crash.log" | a bug in drawing code. The job is not affected; please report it with `crash.log` |

## The laser-on prompt
| Problem | Try |
|---|---|
| Enter doesn't confirm | by design: only dragging the goggles onto her face confirms |
| The goggles slide back | drag them further: at least 93 % of the way |
| It asks again after HOLD | by design: the lid may have been opened |
| It asks for a console command | `M3`/`M4` or a powered move can switch the laser on. That always needs the prompt |
| *GRBL laser mode is OFF* warning | set `$32=1` in *Grbl ▸ GRBL configuration ($$)* |

## Auto-cooling
| Problem | Try |
|---|---|
| The job stopped and waits with the laser off | a cooling break in *ask* mode: press **▶ RESUME** and confirm |
| Breaks happen mid-cut | they don't: breaks only start at a gap between paths. A single very long path runs to its end first |

## Reporting a problem
Send:
1. what you did, what you expected, what happened instead;
2. the console text (right-click ▸ *Select All*, copy);
3. from `%USERPROFILE%\.edge_burn\`: `crash.log`, `watchdog.log`, `selftest.log`, and `app.json` (no passwords in it);
4. your GRBL settings (*$$ ▸ Export…*);
5. the file you were cutting, if you can share it.

Issues can be filed on [GitHub](https://github.com/MirTheDragon/Edge-Burn/issues).
