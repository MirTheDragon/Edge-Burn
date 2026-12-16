"""The laser never comes back on by itself: once it has been unable to burn for more than rearm_after_s (5 s),
continuing needs the goggles prompt again, whatever stopped it — and nothing queued can restart it.

    python sim/rearm_test.py

Runs Edge Burn's controller layer against the simulated laser over WiFi. The simulator's --control file plays
the machine's own side: a hold (door switch / hold button), its cycle-start button, and a link that stalls
without dropping. Every burned segment is recorded by the simulator, so "did the laser fire" is measured, not
assumed. Exits non-zero on the first failed check.
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
home = tempfile.mkdtemp()
os.environ["HOME"] = home
os.environ["USERPROFILE"] = home
pathlib.Path.home = classmethod(lambda c: pathlib.Path(home))
(pathlib.Path(home) / ".edge_burn").mkdir()
PY = sys.executable
passed = 0
_procs = []
import atexit                                                                   # noqa: E402
atexit.register(lambda: [p.kill() for p in _procs if p.poll() is None])


def check(name, ok, detail=""):
    global passed
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        sys.exit(1)
    passed += 1


from PySide6.QtCore import QCoreApplication                                    # noqa: E402
app = QCoreApplication(sys.argv)
from edgeburn.grbl import Grbl                                                  # noqa: E402
from edgeburn.protocol import RT_HOLD, RT_RESUME                                # noqa: E402
from edgeburn.gcode import compile_job                                          # noqa: E402
from edgeburn.model import Shape, Preset                                        # noqa: E402


def pump(sec, until=None):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.002)
        if until and until():
            return True
    return bool(until and until())


class Rig:
    """A fresh simulated laser + Edge Burn connection, homed."""
    port = 2600

    def __init__(self, cfg=None):
        Rig.port += 1
        self.ev = os.path.join(home, f"ev_{Rig.port}.json")
        self.ctl = os.path.join(home, f"ctl_{Rig.port}.txt")
        open(self.ctl, "w").close()
        self.p = subprocess.Popen([PY, str(HERE / "laser_sim.py"), "tcp", "--port", str(Rig.port), "--latency", "2",
                                   "--jitter", "2", "--spike-rate", "0", "--events", self.ev, "--dump-interval", "0.05",
                                   "--control", self.ctl], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _procs.append(self.p)
        time.sleep(0.6)
        self.g = Grbl(dict({"auto_connect": False, "watchdog_process": False}, **(cfg or {})))
        self.asked = []
        self.answer = True
        self.g.request_arm = lambda k, d: (self.asked.append(k), self.answer)[1]
        self.g.connect_to({"kind": "wifi", "host": "127.0.0.1", "tcp_port": Rig.port})
        pump(10, lambda: self.g.is_open() and self.g.st.status.get("state"))
        self.g.send("$H")
        pump(3, lambda: self.g.st.status.get("state", "").startswith("Home"))
        pump(8, lambda: self.g.st.status.get("state", "").startswith("Idle") and self.g.st.pos_trusted)

    def sim(self):
        for _ in range(40):
            try:
                return json.load(open(self.ev))
            except (OSError, ValueError):
                time.sleep(0.02)
        return {}

    def burns(self):
        return self.sim().get("burns", 0)

    def machine(self, cmd):
        with open(self.ctl, "a") as f:
            f.write(cmd + "\n")

    def start(self, prog):
        ok = self.g.run_job(prog)
        pump(6, lambda: self.burns() > 20)
        return ok and self.burns() > 20

    def close(self):
        self.g.shutdown()
        self.g.disconnect()
        pump(0.3)
        self.p.kill()


def job(loops=60, speed=1200, size=80.0):
    polys = []
    for i in range(loops):
        d = i * 0.5 * size / 80.0
        polys.append([(d, d), (size - d, d), (size - d, size - d), (d, size - d), (d, d)])
    return compile_job([Shape("squares", polys, "Cut", 20, 20, "sq")],
                       {"Cut": Preset("Cut", mode="line", power=80, speed=speed)}).program()


def burns_during(r, sec):
    b0 = r.burns()
    pump(sec)
    return r.burns() - b0


# ------------------------------------------------------------------ 1. long HOLD from Edge Burn
r = Rig()
check("job running, laser burning", r.start(job()))
r.g.realtime(RT_HOLD)
check("HOLD: disarmed at once", not r.g.armed)
check("held 7 s: the job is stopped for good (interrupted, resumable)",
      pump(7, lambda: r.g.st.job_state == "fault") and r.g.st.fault.get("kind") == "paused", r.g.st.job_state)
pump(1.0)
r.machine("resume")                                      # someone presses the machine's own cycle-start
check("machine's own resume button: nothing fires (the controller's queue was flushed)", burns_during(r, 2.0) == 0)
r.answer = False
check("RESUME asks the goggles prompt; refused → nothing", r.g.resume() is False and r.asked[-1] == "resume")
check("…and no burning", burns_during(r, 1.5) == 0)
r.answer = True
check("RESUME confirmed → the job carries on", r.g.resume() is True and pump(5, lambda: r.burns() > 0) and
      burns_during(r, 1.5) > 0)
r.close()

# ------------------------------------------------------------------ 2. short HOLD from Edge Burn
r = Rig()
check("job running", r.start(job()))
r.g.realtime(RT_HOLD)
pump(2.0)
n = len(r.asked)
r.answer = True
check("HOLD 2 s then RESUME: still asks (HOLD disarms at once), then continues",
      r.g.realtime(RT_RESUME) is True and len(r.asked) == n + 1 and r.g.st.job_state == "running")
check("…laser burns again", pump(3, lambda: burns_during(r, 0.5) > 0))
r.close()

# ------------------------------------------------------------------ 3. long hold from the machine itself
r = Rig()
check("job running", r.start(job()))
r.machine("hold")                                        # door switch / hold button on the machine
check("machine held 7 s: arming lapses and the job is stopped for good",
      pump(8, lambda: r.g.st.job_state == "fault" and not r.g.armed) and r.g.st.fault.get("kind") == "paused")
pump(1.0)
r.machine("resume")
check("machine's own resume afterwards: nothing fires", burns_during(r, 2.0) == 0)
r.answer = False
check("RESUME in Edge Burn asks first", r.g.resume() is False and r.asked[-1] == "resume")
r.close()

# ------------------------------------------------------------------ 4. short hold from the machine
r = Rig()
check("job running", r.start(job()))
r.machine("hold")
pump(2.0)
r.machine("resume")
check("machine hold 2 s + its own resume: the job simply continues (still armed)",
      pump(3, lambda: burns_during(r, 0.5) > 0) and r.g.armed and r.g.st.job_state == "running")
r.close()

# ------------------------------------------------------------------ 5. link stalls without dropping
r = Rig()
check("job running", r.start(job()))
r.machine("stall 7")
pump(8.5)
check("after a 7 s stall: arming gone, job interrupted", not r.g.armed and r.g.st.job_state == "fault",
      f"{r.g.st.job_state}, armed={r.g.armed}")
check("…and when the link comes back nothing fires by itself", burns_during(r, 3.0) == 0)
r.answer = True
pump(6, lambda: r.g.st.can_resume()[0])
check("RESUME asks and then continues", r.g.resume() is True and r.asked[-1] == "resume" and
      pump(5, lambda: burns_during(r, 0.5) > 0))
r.close()

# ------------------------------------------------------------------ 6. cooling breaks set to continue automatically
r = Rig({"cool_ask": False, "cool_enabled": True, "cool_on_min": 0.05, "cool_off_s": 8})
check("job running (cooling breaks every 3 s, 8 s long, 'continue automatically')", r.start(job(size=20)))
ok = pump(20, lambda: r.g.st.cool_state in ("cooling", "waiting"))
check("cooling break started", ok, str(r.g.st.cool_state))
n = len(r.asked)
r.answer = False
pump(10, lambda: len(r.asked) > n)
check("an 8 s break asks before the laser comes back, even in automatic mode", len(r.asked) > n and r.asked[-1] == "continue")
check("…refused: the laser stays off", burns_during(r, 2.0) == 0)
r.close()

r = Rig({"cool_ask": False, "cool_enabled": True, "cool_on_min": 0.05, "cool_off_s": 2})
check("job running (2 s cooling breaks, automatic)", r.start(job(size=20)))
pump(20, lambda: r.g.st.cool_state == "cooling")
n = len(r.asked)
pump(5, lambda: r.g.st.cool_state is None)
check("a 2 s break continues by itself (shorter than the re-arm time)", len(r.asked) == n and
      pump(3, lambda: burns_during(r, 0.5) > 0))
r.close()

# ------------------------------------------------------------------ 7. console laser after a pause
r = Rig()
check("console 'M4 S100' asks and is sent", r.g.send("M4 S100") is True and r.asked[-1] == "manual")
check("console burn move right away: no second prompt", r.g.send("G1 X10 Y10 F600") is True and r.asked.count("manual") == 1)
pump(1.0)
pump(30, lambda: r.g.st.status.get("state", "").startswith("Idle"))    # the move is done
pump(6.5)                                                                # head standing still, laser dark
s = r.sim()
check("after the head stood still > 5 s the laser is switched off by Edge Burn (M5) and disarmed",
      s.get("spindle") == 5 and not r.g.armed and not s.get("beam"), f"M{s.get('spindle')}, armed={r.g.armed}")
r.answer = False
check("the next console laser command asks again; refused → not sent",
      r.g.send("M4 S100") is False and r.asked.count("manual") == 2)
r.close()

# ------------------------------------------------------------------ 7b. focusing with M3: the beam is ON while standing
r = Rig()
r.g.send("G1 F1000")
check("console 'M3 S20' (focus beam) asks and lights the laser with the head standing still",
      r.g.send("M3 S20") is True and pump(3, lambda: r.sim().get("beam")))
pump(8.0)
s = r.sim()
check("…Edge Burn switches it off again after 5 s (measured: the beam really is off)",
      not s.get("beam") and s.get("spindle") == 5 and 3.0 < s.get("still_total", 0) < 7.5,
      f"beam stood on for {s.get('still_total')} s")
r.close()

# ------------------------------------------------------------------ 8. the streamer's own gate
r = Rig()
check("job running", r.start(job()))
r.g.armed = False                                         # arming lost without any of the normal paths
check("streamer refuses to send more burn moves: the job pauses as an interruption",
      pump(6, lambda: r.g.st.job_state == "fault") and r.g.st.fault.get("kind") == "not_armed",
      str(r.g.st.fault.get("kind") if r.g.st.fault else r.g.st.job_state))
check("…and the laser stops", pump(6, lambda: burns_during(r, 1.0) == 0))
r.close()

print(f"\n{passed} checks passed")
