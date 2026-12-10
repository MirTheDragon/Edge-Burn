"""Run from an object / a line, move-laser-here, and auto-cooling breaks, on the simulated laser over WiFi.
    python sim/run_from_test.py"""
import ast
import json
import math
import os
import pathlib
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
home = tempfile.mkdtemp()
os.environ["HOME"] = home
os.environ["USERPROFILE"] = home
pathlib.Path.home = classmethod(lambda cls: pathlib.Path(home))
cfgdir = pathlib.Path(home) / ".edge_burn"
cfgdir.mkdir()
(cfgdir / "app.json").write_text(json.dumps({"link_pref": "wifi", "wifi_host": "127.0.0.1:2329", "auto_connect": True}))
passed = 0
BURNS = os.path.join(HERE, "tcp_sim_burns.log")


def check(name, ok, detail=""):
    global passed
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        srv.kill()
        sys.exit(1)
    passed += 1


def start_server():
    with open(BURNS, "w") as f:            # don't inherit an earlier run's burn log
        f.write("[]")
    s = subprocess.Popen([sys.executable, os.path.join(HERE, "tcp_sim_server.py"), "2329", "0"])
    time.sleep(0.5)
    return s


srv = start_server()
from PySide6.QtWidgets import QApplication, QMessageBox, QInputDialog   # noqa: E402
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
from edgeburn.theme import QSS                                          # noqa: E402
from edgeburn.main_window import MainWindow                             # noqa: E402
from run_failures import SegIndex, samples                              # noqa: E402

app = QApplication(sys.argv)
app.setStyleSheet(QSS)
w = MainWindow()
w.show()


def pump(sec, until=None):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.002)
        if until and until():
            return True
    return False


def connected():
    return w.grbl.is_open() and w.grbl.st.reconnect_stage == "ready" and w.grbl.st.flush_stage in ("done", "none")


check("connected", pump(15, connected))
w.load_svg(os.path.join(HERE, "test_plate.svg"), confirmed=True)
for p in w.presets:
    p.speed = 6000
    p.interval = 0.8
w.repair_all()
w.auto_order()
w._recompile()
arm = []
w.grbl.request_arm = lambda kind, detail: (arm.append((kind, detail)), True)[1]
wco = None


def burned():
    try:
        return ast.literal_eval(open(BURNS).read())
    except (OSError, ValueError, SyntaxError):
        return []


def wait_done(sec=120):
    return pump(sec, lambda: w.grbl.st.job_state == "none" and w.grbl.st.job is None and not w.grbl.job_running)


def segs_for(sis):
    return [(a[1], a[2], a[3], a[4]) for a in w.job.timeline if a[0] and a[7] in sis]


def coverage(intended, actual, off):
    ii = [(x0 + off[0], y0 + off[1], x1 + off[0], y1 + off[1]) for x0, y0, x1, y1 in intended]
    ai = SegIndex(actual) if actual else None
    tot = cov = 0.0
    for x, y, wgt in samples(ii):
        tot += wgt
        if ai and ai.near(x, y, 0.08):
            cov += wgt
    return cov / tot * 100 if tot else 100.0


def stray_len(intended, actual, off):
    ii = SegIndex([(x0 + off[0], y0 + off[1], x1 + off[0], y1 + off[1]) for x0, y0, x1, y1 in intended])
    return sum(wgt for x, y, wgt in samples(actual) if not ii.near(x, y, 0.12))


# ---- run from an object in the middle of the order
order_ids = [sid for sid in w.job.shape_ids]
k = len(order_ids) // 2
sid = order_ids[k]
n0 = len(burned())
w.run_from_object(sid)
check("run from object: job started", w.grbl.st.job is not None, f"state {w.grbl.st.job_state}, pos_trusted {w.grbl.st.pos_trusted}")
check("run from object asks for the laser-on prompt, naming the start", arm and arm[-1][0] == "run"
      and "starting from" in arm[-1][1], str(arm[-1:]))
check("run from object finished", wait_done())
pump(1.0)
b = burned()[n0:]
off = tuple(w.grbl.st.status["wco"][:2])
after = segs_for(set(range(k, len(order_ids))))
before = segs_for(set(range(0, k)))
check(f"everything from object {k + 1} on is cut ({coverage(after, b, off):.2f}%)", coverage(after, b, off) >= 99.9)
check("nothing before it is touched", stray_len(after, b, off) < 1.0, f"{stray_len(after, b, off):.2f} mm")

# ---- run from a line number (as exported)
lines = w.job.lines
p_line = next(i for i, ln in enumerate(lines) if w.job.line_si[i] == k + 2) + 1        # 1-based
QInputDialog.getInt = staticmethod(lambda *a, **kw: (p_line, True))
n0 = len(burned())
w.run_from_line()
check("run from line finished", wait_done())
pump(1.0)
b = burned()[n0:]
after = segs_for(set(range(k + 2, len(order_ids))))
check(f"run from line {p_line}: the rest is cut ({coverage(after, b, off):.2f}%) and nothing earlier",
      coverage(after, b, off) >= 99.9 and stray_len(after, b, off) < 1.0)

# ---- move laser here
w.jog_feed.setValue(6000)
w.move_laser_to(120.0, 80.0)
pump(10, lambda: abs(w._dro_last[0][0] - 120) < 0.01 and abs(w._dro_last[0][1] - 80) < 0.01)
check("move laser here jogs to the clicked point", abs(w._dro_last[0][0] - 120) < 0.01 and abs(w._dro_last[0][1] - 80) < 0.01)
w.move_laser_to(-50.0, 9999.0)
pump(20, lambda: abs(w._dro_last[0][1] - float(w.profile["bed_h"])) < 0.01)
check("…clamped to the bed", abs(w._dro_last[0][0]) < 0.01 and abs(w._dro_last[0][1] - float(w.profile["bed_h"])) < 0.01)

# ---- auto-cooling, automatic continue
ev = []
w.grbl.event.connect(lambda kind, d: ev.append((round(time.monotonic(), 2), d.get("phase"))) if kind == "cooling" else None)
w.cfg.update(cool_enabled=True, cool_on_min=0.05, cool_off_s=1.5, cool_ask=False)
n0 = len(burned())
arm.clear()
t0 = time.monotonic()
w.run_job()
check("job with auto-cooling finished", wait_done(180))
pump(1.0)
b = burned()[n0:]
phases = [p for _, p in ev]
check("cooling breaks happened", phases.count("cooling") >= 1 and phases.count("resumed") == phases.count("cooling"),
      str(phases))
cool_t = [t for t, p in ev if p == "cooling"]
res_t = [t for t, p in ev if p == "resumed"]
check("…each lasted the set time", all(1.3 <= r - c <= 3.5 for c, r in zip(cool_t, res_t)),
      str([round(r - c, 2) for c, r in zip(cool_t, res_t)]))
allsegs = segs_for(set(range(len(order_ids))))
check(f"plate still complete and clean ({coverage(allsegs, b, off):.2f}%)", coverage(allsegs, b, off) >= 99.9
      and stray_len(allsegs, b, off) < 1.0)
check("automatic mode asked only once (at the start)", [a[0] for a in arm] == ["run"], str([a[0] for a in arm]))

# ---- auto-cooling, ask before continuing
ev.clear()
arm.clear()
w.cfg.update(cool_ask=True)
n0 = len(burned())
w.run_job()
check("ask mode: job finished", wait_done(180))
pump(1.0)
b = burned()[n0:]
n_breaks = [p for _, p in ev].count("cooling")
check("ask mode: the laser-on prompt was shown after each break", [a[0] for a in arm] == ["run"] + ["continue"] * n_breaks
      and n_breaks >= 1, str([a[0] for a in arm]))
check(f"ask mode: plate complete ({coverage(allsegs, b, off):.2f}%)", coverage(allsegs, b, off) >= 99.9)

# declined after the break: waits; RESUME continues
ev.clear()
arm.clear()
answers = iter([True, False])
w.grbl.request_arm = lambda kind, detail: (arm.append((kind, detail)), next(answers, True))[1]
n0 = len(burned())
w.run_job()
pump(60, lambda: w.grbl.st.cool_state == "waiting" and ("waiting" in [p for _, p in ev]))
check("declined after a break: the job waits, laser off, RESUME offered",
      w.grbl.st.cool_state == "waiting" and w.pause_btn.isChecked() and not w.grbl.armed)
w.pause_btn.setChecked(False)                     # operator presses RESUME → laser-on prompt again
check("RESUME → laser-on prompt → continues", wait_done(180) and arm[-1][0] == "continue")
w.cfg.update(cool_enabled=False)
srv.kill()
w.grbl.shutdown()
print(f"\n{passed} checks passed")
