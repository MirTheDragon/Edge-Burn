# 3. Laser safety

Edge Burn treats switching the laser on as the most important decision in the program. Three ideas run through it:
1. **Nothing can switch the laser on without a deliberate confirmation**, every time.
2. **Every way out switches it off:** job finished, stopped, failed, disconnected, app closed, app crashed, PC frozen.
3. **More than one watcher**, so that if one layer fails, another still turns the laser off.

None of this replaces goggles, an enclosure and staying with the machine.

---

## The laser-on prompt
### When it appears
| Situation | Prompt title |
|---|---|
| **RUN** (also Run from here / Run from line) | *Start the job — laser on?* |
| **Resume** after an interruption | *Resume the job — laser on?* |
| **RESUME** after HOLD | *Continue after HOLD — laser on?* (the lid may have been opened) |
| **Continuing after an auto-cooling break** (in the default *ask* mode) | *Continue after HOLD — laser on?*, with *Continue the job after the cooling break* in the details |
| A **console command or custom button** that could fire the laser (`M3`/`M4`, or a move with power while the laser is enabled) | *Send a laser-on command?* |

### What it shows
- The job details: file name, styles with power, speed and passes, estimated time, and the starting point for
  run-from.
- A red warning: *Close the machine (enclosure / lid shut) or clear the work area, and make sure everyone in the
  room is wearing laser goggles rated for this laser.*
- If GRBL's laser mode is off (`$32=0`), an orange warning explains why it should be on.
- The Edge Burn avatar, with the goggles parked on the right and an arrow pointing to her face.

### How to confirm
**Drag the goggles all the way onto her face.**
- Let go before about 93 % of the way and they slide back. Nothing happens.
- From 93 % they glide the rest of the way, lock on, show **LASER ARMED**, and the job starts.
- **Enter, Return, Space and every other key do nothing.** No button is a default button, and none of the
  dialog's controls can take keyboard focus.
- **Esc** or **Cancel — laser stays off** closes the prompt and sends nothing.

### When the confirmation ends
Being armed ends, and the next laser-on needs the prompt again, when:
- the plate is finished (Edge Burn also sends an explicit `M5`);
- the job is stopped, or interrupted by an error, alarm or dropout;
- you press **HOLD**;
- the connection closes;
- you send `M5` yourself;
- an auto-cooling break starts (in *ask* mode);
- **the laser has been unable to burn for more than 5 s**, for any reason: held, a cooling break (even in
  *automatic* mode), the machine stopped on its own (door switch, hold button), the link stalled, or the head
  standing still after a console command. Continuing then always needs the prompt again.

### The laser never comes back on by itself
Edge Burn treats the laser as deadly, so it never restarts after a pause without you confirming:
- **The 5 s rule** above. `rearm_after_s` in `app.json` can make it shorter, never longer.
- **A job held for more than 5 s is stopped for good**: the controller's queue is flushed (feed hold, then reset at
  standstill), so not even the machine's own resume button can restart it. It stays resumable from exactly where it
  stopped, after the prompt.
- **The streamer checks too.** Before every line that can fire, it checks the laser is armed. If the arming has
  lapsed by any path, the job pauses as an interruption instead of firing.
- After a freeze, Edge Burn stops the job before it streams anything more (see the table below).
`sim/rearm_test.py` tests every one of these against the simulated laser, measuring every burned segment.

### The beam must go dark when the head stops
If the PC dies or the cable is pulled, nothing on the PC can act. Then only the machine itself keeps things safe:
with GRBL **laser mode** on (`$32=1`) and the laser switched on with `M4`, the beam is off whenever the head isn't
moving. Two things break that, and Edge Burn checks both before every job:
- **Laser mode is off (`$32=0`).** Edge Burn asks the controller for `$32` at every job start, not only when it
  connects: the value can change behind its back (a `$32=0` typed in the console, a settings reset, another
  program). If laser mode is off, the job doesn't start. Edge Burn offers to switch it on (`$32=1`); press RUN again
  afterwards. If the controller doesn't answer the settings request, it asks, and the default answer is No.
- **A G-code file from another program uses `M3`** (constant power). With `M3` the beam stays on at full power when
  the head stops. Edge Burn asks: run the file with `M4` instead (recommended), or as written. As written, the
  laser-on prompt carries a warning, and you should stay at the machine.
- **The focus beam.** `M3 S…` typed in the console lights the beam with the head standing still; that is what it is
  for. Edge Burn switches it off again (`M5`) after 5 s, and the next laser command needs the prompt.

The simulator measures this with a ground-truth beam model (how long the beam is on while the head stands still):

| Job | PC dies / cable pulled | Link stalls 9 s | 1 s hiccup |
|---|---|---|---|
| Edge Burn job (`M4`), laser mode on | 0 s | 0 s | 0 s |
| File with `M3`, or any job with laser mode off | **stays on** until the controller is reset | about 7 s | 0 s |

### What the prompt guards
Every line goes through one choke point before it reaches the laser:
- While a job runs, laser commands typed in the console are **refused** (the job owns the laser).
- Otherwise, a line that could fire the laser (`M3`, `M4`, or `S` above 0 with a move while the laser is enabled)
  needs the prompt, unless you are already armed.
- The power and speed sliders are **overrides** of a running job's own power and speed. They never switch the laser
  on by themselves.

---

## The watchers
| What fails | Who notices | What happens | Time until dark (simulated) |
|---|---|---|---|
| Edge Burn's window **freezes** (busy, deadlocked) | a **watchdog thread** inside Edge Burn, fed a heartbeat every 0.1 s by the window | after 2 s without a heartbeat during a job, it writes directly to the open connection: feed hold `!`, wait 0.45 s, reset `Ctrl-X`, wait 0.35 s, `M5` | about 2 s |
| Edge Burn **crashes** or is **killed** | a **pair of watchdog processes** (A and B) started with Edge Burn, reading a heartbeat Edge Burn writes into a small shared file | when Edge Burn's process ends during a job, or the heartbeat stops for 4 s, the first of the two opens its own connection to the laser (USB or WiFi) and sends the same stop sequence, retrying for up to 20 s; the other takes over if that one dies midway | about 0.2 s |
| Edge Burn **freezes completely** (every thread stops, or it hangs inside native code) | the watchdog pair | the heartbeat stops: after 4 s they send the stop sequence. Over USB that only works once the frozen app lets go of the port (Windows locks COM ports to one program), so there the machine side below ends burning, and Edge Burn stops the job the moment it wakes up | under 5 s |
| A **watchdog process** is killed or crashes | its partner, and Edge Burn | the partner starts a new one within half a second, even while Edge Burn is frozen; Edge Burn does too (from its window and from its watchdog thread). The new one reads the running job from the shared heartbeat | — |
| An **unhandled error** in Edge Burn during a job | the error handler | sends the stop sequence before showing the error. Errors in *drawing* code are the exception: they are logged once and the job carries on, because the code that controls the laser hasn't failed | immediately |
| Windows **shuts down / logs off** | the app's session-end hook | laser off before Windows ends the process | immediately |
| The laser reports it's **on with no job running** | the idle monitor (reads the `A:S`/`A:C` field of GRBL's status) | sends `M5` and tells you | under 2 s |
| The **PC dies** outright, or the cable is pulled | nothing on the PC can act | GRBL **laser mode** (`$32=1`): the beam is off whenever the head stops; Edge Burn never queues more than about 3 s of moves and splits burn moves into pieces of at most 1 s. (G-code files from other programs run as written: a long move in one of those runs to its end) | about 3 s |
| Edge Burn **wakes up** after freezing mid-job | Edge Burn, before it streams anything more | stops the job (feed hold, reset, `M5`) and keeps it resumable, instead of carrying on unsupervised | — |
| You **close** Edge Burn or **disconnect** during a job or while it's still stopping | the exit / disconnect path | writes feed hold, reset, `M5` straight to the link before the connection closes, so nothing stays queued in the controller | immediately |

The last line is why `$32=1` matters. With laser mode off, a job cut short leaves the laser at its last power
until the controller is reset.

Every row is tested on every update by the **crash matrix** (`sim/crash_matrix_test.py`): the real Edge Burn is
crashed, killed, frozen and closed mid-cut on the simulated laser in 28 ways, over WiFi and USB, including
killing the watchdogs, and the simulated controller measures how long the laser kept burning. Latest results:
[CRASH_MATRIX.md](../CRASH_MATRIX.md).

The watchdogs write everything they do to `%USERPROFILE%\.edge_burn\watchdog.log` (each line marked `[A]` or `[B]`).
The setting `watchdog_process` in `app.json` can switch them off for debugging. Leave it on.

---

## Streaming safety
These protect the cut itself rather than the beam:
- **Lookahead cap:** the controller is never more than about 3 s of motion ahead of Edge Burn (burn moves longer than
  1 s are split, so one long line can't break this). That bounds what runs
  unsupervised after a dropout.
- **Clean stop:** on an error or alarm, Edge Burn holds, waits for the head to stop, resets, and never skips a line.
  A line the controller rejected was never cut, so resume starts at that line, whatever ran after it.
- **One at a time after an idle:** when the controller has stood idle its queue is empty and a move runs the
  moment it arrives. The first moves after that go one at a time, so a line rejected there (corrupted on the way)
  is simply sent again; the move behind it can't start from the wrong place.
- **Count checkpoints:** about once a second of job time the streamer lets the controller answer every line sent
  so far. If a reply or a whole line is then lost on the way (the count is off by one and the two can't be told
  apart), resume goes back to the last checkpoint and cuts the last moves again: about 40 mm twice in the test,
  instead of one move silently missing from a plate reported as finished.
- **Controllers that don't report their buffer** (`Bf:` missing from the status report: `$10` without bit 1, some
  firmware builds): Edge Burn sends a few seconds of moves at a time and waits for the machine to catch up. Jobs
  run, with short pauses on long lines, and the console says so once. Set `$10=3` if your controller allows it.
- **Position check:** if the controller was reset (power glitch, USB auto-reset), resume waits for homing or your
  confirmation of the position.
- **Exact resume:** the head travels back to where it stopped with the laser off, restores power and speed, and
  continues. Resume always needs the laser-on prompt.
- **Journal:** progress is saved every second. After a crash, the next start offers to resume.
- **No sleep:** Windows sleep is blocked while a job runs.

Details: [chapter 5, Interruptions and resume](05-running-a-job.md#interruptions-and-resume).

### While a job runs, the window stays light
A window that freezes for 2 s makes the watchdog stop the job, so while the laser may be on Edge Burn avoids work
that could freeze it:
- **Opening or adding a file waits** until the job has finished (you get a message saying so). Importing a large
  file can take many seconds.
- **File-card previews** are made by a separate low-priority process, so they can't freeze the window or delay the
  streamer; they keep coming during a job.
- **Edits don't recompile** the job until it has finished: the running job keeps its own G-code and progress view.
- **Big designs draw batched**: from 400 shapes (or 60,000 points) the canvas draws them as one cached picture, so the moving laser
  head costs the same with 50,000 shapes as with 50.

---

## Hardware you should have
- **Rated goggles** for everyone in the room.
- **An enclosure** with a lid switch if possible. GRBL's safety door input (`Door` state) holds the job by itself
  when the lid opens.
- **Homing switches and soft limits** (`$22=1`, `$20=1`, `$130`/`$131` set to the bed): the hardware backstop that
  refuses any move outside the bed, whatever the G-code says.
- **Air assist** for cutting, to keep flames down.
- **A fire extinguisher or blanket**, and a way to cut the machine's power quickly.
