"""Laser safety, tested against the laser simulator over WiFi (TCP) and USB (pseudo-serial).

    python sim/laser_safety_test.py            (Linux/macOS: the USB part needs a pty)

1. Arming gate: nothing that can light the laser is sent unless the operator armed it; HOLD disarms;
   continuing asks again; a finished plate gets laser off and disarms; console laser commands ask too.
2. Idle monitor: laser reported on with no job → switched off.
3. Stall watchdog: the UI thread freezes mid-job → the watchdog thread stops the laser.
4. Watchdog process: Edge Burn is killed mid-job → the separate watchdog process stops the laser.
Each failure case is also run without that watchdog, to show what the machine-side failsafe (M4 laser
mode + ~3 s lookahead cap) does on its own. Exits non-zero on the first failed check.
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
os.environ["USERPROFILE"] = home              # Windows: keep the watchdog's log in the test folder
pathlib.Path.home = classmethod(lambda c: pathlib.Path(home))
(pathlib.Path(home) / ".edge_burn").mkdir()

PY = sys.executable
passed = 0
_procs = []
import atexit                                                                   # noqa: E402
atexit.register(lambda: [p.kill() for p in _procs if p.poll() is None])
results = []


def check(name, ok, detail=""):
    global passed
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        sys.exit(1)
    passed += 1


def start_sim(mode, tag, port=0):
    ev = os.path.join(home, f"ev_{tag}.json")
    args = [PY, str(HERE / "laser_sim.py"), mode, "--events", ev]
    namef = os.path.join(home, f"name_{tag}")
    if mode == "tcp":
        args += ["--port", str(port), "--latency", "2", "--jitter", "2", "--spike-rate", "0"]
    else:
        args += ["--name-file", namef]
    p = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _procs.append(p)
    time.sleep(0.6)
    if mode == "tcp":
        ep = {"kind": "wifi", "host": "127.0.0.1", "tcp_port": port}
    else:
        ep = {"kind": "usb", "port": open(namef).read().strip(), "baud": 115200}
    return p, ev, ep


def sim_state(ev):
    for _ in range(20):
        try:
            return json.load(open(ev))
        except (OSError, ValueError):
            time.sleep(0.05)
    return {}


# ---------------------------------------------------------------- Qt side
from PySide6.QtCore import QCoreApplication                                  # noqa: E402
app = QCoreApplication(sys.argv)
from edgeburn.grbl import Grbl                                                # noqa: E402
from edgeburn.protocol import RT_HOLD, RT_RESUME                              # noqa: E402
from edgeburn.gcode import compile_job                                        # noqa: E402
from edgeburn.model import Shape, Preset                                      # noqa: E402


def pump(sec, until=None):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.002)
        if until and until():
            return True
    return bool(until and until())


def job(size=60.0, loops=40, speed=1500):
    """A long-ish cutting job: nested squares, laser on most of the time."""
    polys = []
    for i in range(loops):
        d = i * 0.7
        polys.append([(d, d), (size - d, d), (size - d, size - d), (d, size - d), (d, d)])
    sh = Shape("squares", polys, "Cut", 20, 20, "sq")
    return compile_job([sh], {"Cut": Preset("Cut", mode="line", power=80, speed=speed, passes=1)}).program()


def connect(ep, watchdog_process=True):
    g = Grbl({"auto_connect": False, "watchdog_process": watchdog_process})
    g.connect_to(ep)
    ok = pump(10, lambda: g.is_open() and g.st.status.get("state"))
    g.send("$H")
    pump(3, lambda: g.st.status.get("state", "").startswith("Home"))
    pump(8, lambda: g.st.status.get("state", "").startswith("Idle") and g.st.pos_trusted)
    return g, ok


# ================================================================ 1. arming gate (WiFi)
sim, ev, ep = start_sim("tcp", "gate", 2401)
g, ok = connect(ep)
check("connected to the simulated laser", ok and g.st.status.get("state", "").startswith("Idle"))
prog = job(loops=6, speed=4000)

g.request_arm = None
check("no arming hook → job refused", g.run_job(prog) is False and g.st.job_state == "none")
asked = []
g.request_arm = lambda k, d: (asked.append(k), False)[1]
check("operator cancels the goggles dialog → job refused", g.run_job(prog) is False and asked == ["run"])
pump(0.6)
s = sim_state(ev)
check("…and the laser never came on", s.get("burns", 0) == 0 and s.get("spindle") == 5, str({k: s.get(k) for k in ("burns", "spindle", "S", "state")}) + str(s.get("events"))[-200:])

g.request_arm = lambda k, d: (asked.append(k), True)[1]
check("operator arms → job starts", g.run_job(prog) is True and g.armed)
pump(4, lambda: sim_state(ev).get("burns", 0) > 0)
check("laser burning", sim_state(ev).get("burns", 0) > 0)
g.realtime(RT_HOLD)
check("HOLD disarms", not g.armed and g.held)
pump(0.8)
t_hold = sim_state(ev)
g.request_arm = lambda k, d: (asked.append(k), False)[1]
check("continue after HOLD asks again; refusing keeps it held", g.realtime(RT_RESUME) is False and asked[-1] == "continue")
pump(1.0)
s2 = sim_state(ev)
check("…no burning while held", s2.get("burns") == t_hold.get("burns"), f"{t_hold.get('burns')} → {s2.get('burns')}")
g.request_arm = lambda k, d: (asked.append(k), True)[1]
check("arming again continues the job", g.realtime(RT_RESUME) is True and g.armed)
done = pump(40, lambda: g.st.job_state == "none")
check("job finishes", done)
pump(1.5)
s = sim_state(ev)
check("plate finished → laser off (M5) and disarmed", s.get("spindle") == 5 and not g.armed,
      f"spindle M{s.get('spindle')}, last events {[e[1] for e in s.get('events', [])][-3:]}")

asked.clear()
g.request_arm = lambda k, d: (asked.append(k), False)[1]
check("console 'M3 S100' asks; refused → not sent", g.send("M3 S100") is False and asked == ["manual"])
pump(0.5)
check("…laser stayed off", sim_state(ev).get("spindle") == 5)
check("console G0 / $$ / M5 pass without asking", g.send("G0 X5 Y5") and g.send("M5") and asked == ["manual"])
g.request_arm = lambda k, d: (asked.append(k), True)[1]
check("console 'M4 S50' armed → sent", g.send("M4 S50") is True and g.armed)
pump(0.6)
check("…controller has the laser enabled", sim_state(ev).get("spindle") == 4)
check("console 'M5' → laser off and disarmed", g.send("M5") and not g.armed)
pump(0.6)
check("…controller laser off", sim_state(ev).get("spindle") == 5)

# ---------------------------------------------------------------- 2. idle monitor
g.st.send("M4 S300")                      # behind the gate's back (another program, a firmware glitch…)
off = pump(4, lambda: sim_state(ev).get("spindle") == 5)
check("idle monitor: laser on with no job → switched off", off)
g.shutdown()
g.disconnect()
pump(0.5)
sim.terminate()


# ================================================================ 3. stall watchdog (thread)
def stall_case(mode, port, watchdog_on):
    sim, ev, ep = start_sim(mode, f"stall_{mode}_{watchdog_on}", port)
    g, _ = connect(ep, watchdog_process=False)
    if not watchdog_on:
        g.stall.STALL_S = 1e9
    g.request_arm = lambda k, d: True
    g.run_job(job())
    pump(2.5)
    before = sim_state(ev)
    t_freeze_sim = before.get("now", 0)
    time.sleep(6.0)                       # the UI thread freezes: no events, no streaming
    after = sim_state(ev)
    pump(1.5)
    evs = [e for e in after.get("events", []) if e[0] >= t_freeze_sim]
    hold = next((t for t, k in evs if k == "hold"), None)
    last = after.get("last_burn_t") or 0
    tripped = g.stall.tripped
    g.request_arm = None
    g.abort()
    g.shutdown()
    g.disconnect()
    pump(0.3)
    sim.terminate()
    return {"burn_after_freeze_s": round(last - t_freeze_sim, 2), "hold_after_s": round(hold - t_freeze_sim, 2) if hold else None,
            "reset": any(k == "reset" for _, k in evs), "tripped": bool(tripped)}


USB_OK = os.name == "posix"           # the simulated USB laser needs a pseudo-terminal (Linux/macOS)
for mode, port in (("tcp", 2402),) + ((("serial", 0),) if USB_OK else ()):
    on = stall_case(mode, port, True)
    off = stall_case(mode, port + 1 if port else 0, False)
    label = "WiFi" if mode == "tcp" else "USB"
    results.append((f"UI freeze ({label})", on, off))
    check(f"{label}: frozen UI → watchdog thread sends hold + reset", on["tripped"] and on["hold_after_s"] is not None
          and on["reset"], str(on))
    check(f"{label}: laser dark within 3 s of the freeze", on["burn_after_freeze_s"] <= 3.0, str(on))
    check(f"{label}: without the thread, M4 + lookahead cap still end burning (slower)", off["burn_after_freeze_s"] <= 4.5,
          str(off))

# ================================================================ 4. watchdog process (app killed)
CHILD = r'''
import os, sys, time, json, pathlib
sys.path.insert(0, sys.argv[1]); os.environ["QT_QPA_PLATFORM"] = "offscreen"
pathlib.Path.home = classmethod(lambda c: pathlib.Path(os.environ["HOME"]))
from PySide6.QtCore import QCoreApplication
app = QCoreApplication([])
from edgeburn.grbl import Grbl
from edgeburn.gcode import compile_job
from edgeburn.model import Shape, Preset
ep = json.loads(sys.argv[2]); wd = sys.argv[3] == "1"
g = Grbl({"auto_connect": False, "watchdog_process": wd}); g.connect_to(ep)
def pump(s, until=None):
    e = time.monotonic() + s
    while time.monotonic() < e:
        app.processEvents(); time.sleep(0.002)
        if until and until(): return
pump(10, lambda: g.is_open() and g.st.status.get("state"))
g.send("$H"); pump(3, lambda: g.st.status.get("state", "").startswith("Home"))
pump(8, lambda: g.st.status.get("state", "").startswith("Idle") and g.st.pos_trusted)
polys = [[(i*.7, i*.7), (60-i*.7, i*.7), (60-i*.7, 60-i*.7), (i*.7, 60-i*.7), (i*.7, i*.7)] for i in range(40)]
prog = compile_job([Shape("sq", polys, "Cut", 20, 20, "sq")], {"Cut": Preset("Cut", power=80, speed=1500)}).program()
g.request_arm = lambda k, d: True
g.run_job(prog)
pump(2.5)
print("CRASH", flush=True)
os._exit(1)                                # Edge Burn dies: no cleanup, no shutdown hooks
'''


def crash_case(mode, port, watchdog_on):
    sim, ev, ep = start_sim(mode, f"crash_{mode}_{watchdog_on}", port)
    cp = subprocess.Popen([PY, "-c", CHILD, str(ROOT), json.dumps(ep), "1" if watchdog_on else "0"],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=dict(os.environ))
    line = cp.stdout.readline().decode()
    t_crash = sim_state(ev).get("now", 0)
    cp.wait(timeout=10)
    time.sleep(7.0)
    s = sim_state(ev)
    evs = [e for e in s.get("events", []) if e[0] >= t_crash - 0.2]
    sim.terminate()
    return {"crashed": "CRASH" in line, "burn_after_crash_s": round((s.get("last_burn_t") or 0) - t_crash, 2),
            "reset_after_s": next((round(t - t_crash, 2) for t, k in evs if k == "reset"), None),
            "spindle_end": s.get("spindle")}


for mode, port in (("tcp", 2410),) + ((("serial", 0),) if USB_OK else ()):
    on = crash_case(mode, port, True)
    off = crash_case(mode, port + 1 if port else 0, False)
    label = "WiFi" if mode == "tcp" else "USB"
    results.append((f"App killed ({label})", on, off))
    check(f"{label}: app killed mid-job → watchdog process resets the controller", on["crashed"] and on["reset_after_s"] is not None, str(on))
    check(f"{label}: laser dark within 1.5 s of the crash, laser left off (M5)",
          on["burn_after_crash_s"] <= 1.5 and on["spindle_end"] == 5, str(on))
    check(f"{label}: without the process, M4 + lookahead cap end burning on their own", off["burn_after_crash_s"] <= 4.5, str(off))

print("\nSummary — seconds the laser kept burning after the failure:")
print(f"{'failure':<22} {'with watchdog':>14} {'machine-side only':>18}")
for name, on, off in results:
    a = on.get("burn_after_freeze_s", on.get("burn_after_crash_s"))
    b = off.get("burn_after_freeze_s", off.get("burn_after_crash_s"))
    print(f"{name:<22} {a:>14.2f} {b:>18.2f}")
print(f"\n{passed} checks passed  ({sys.platform}, Python {sys.version.split()[0]})")
if not USB_OK:
    print("USB cases skipped here (no pseudo-terminal on Windows); they run on Linux.")
