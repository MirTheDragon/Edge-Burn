"""End-to-end: real Qt app (offscreen) ⇄ TCP ⇄ simulated laser. The server drops the WiFi link mid-job;
the app must detect it, reconnect, and resume to a complete, clean plate."""
import os, sys, time, subprocess, tempfile, ast
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, HERE)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
home = tempfile.mkdtemp()
os.environ["HOME"] = home; os.environ["USERPROFILE"] = home
import pathlib
pathlib.Path.home = classmethod(lambda cls: pathlib.Path(home))
import json
cfgdir = pathlib.Path(home) / ".edge_burn"; cfgdir.mkdir()
(cfgdir / "app.json").write_text(json.dumps({"link_pref": "wifi", "wifi_host": "127.0.0.1:2323", "auto_connect": True}))

srv = subprocess.Popen([sys.executable, os.path.join(HERE, "tcp_sim_server.py"), "2323", "5", "3"])
time.sleep(0.5)
from PySide6.QtWidgets import QApplication, QMessageBox
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)   # no journal restore prompt
from edgeburn.theme import QSS
from edgeburn.main_window import MainWindow
from run_failures import evaluate
from sim_grbl import SimGrbl

app = QApplication(sys.argv); app.setStyleSheet(QSS)
w = MainWindow(); w.show()
def pump(sec, until=None):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents(); time.sleep(0.002)
        if until and until():
            return True
    return False
ok = pump(15, lambda: w.grbl.is_open() and w.grbl.st.reconnect_stage == "ready" and w.grbl.st.flush_stage in ("done","none"))
print("connected:", ok, w.link_lbl.text())
w.load_svg(os.path.join(HERE, "test_plate.svg"))
for p in w.presets:
    p.speed = 4000; p.interval = 0.6
w.repair_all(); w.auto_order(); w._recompile()
pump(1.0)
events = []
w.grbl.event.connect(lambda k, d: events.append((round(time.monotonic(), 2), k)))
w.grbl.log.connect(lambda t, k: print("LOG", t[:200]) if ("resume" in t or "FAULT" in t) else None)
prog = w.job.program()
arm_requests = []                         # the test plays the operator sliding the goggles on
w.grbl.request_arm = lambda kind, detail: (arm_requests.append(kind), True)[1]
assert w.grbl.run_job(prog), "job refused"
w._stream_run_start(prog)                 # the Console tab's rolling G-code view follows the real streamer
seen_heads, seen_progs = [], set()
from PySide6.QtCore import QTimer as _QT
_watch = _QT(); _watch.setInterval(100)
_watch.timeout.connect(lambda: (seen_heads.append(w.stream.head), seen_progs.add(id(w.stream.lines))))
_watch.start()
t0 = time.monotonic()
resumed = False
def step():
    global resumed
    st = w.grbl.st
    if st.job_state == "fault":
        okr, why = st.can_resume()
        if okr:
            resumed = w.grbl.resume() or resumed
    return st.job_state == "none" and w.grbl.st.job is None and resumed
done = pump(120, step)
print("finished:", done, "in", round(time.monotonic() - t0, 1), "s")
print("events:", [k for _, k in events])
pump(1.0)
import atexit                              # no preview thread may outlive the test (exit can hang)
atexit.register(lambda: (w.explorer.pool.clear(), w.explorer.pool.waitForDone(3000)))
burns = None
for _ in range(50):                         # the server rewrites this file all the time: retry a torn read
    try:
        burns = ast.literal_eval(open(os.path.join(HERE, "tcp_sim_burns.log")).read())
        break
    except (SyntaxError, ValueError, OSError):
        time.sleep(0.05)
d = SimGrbl(); d.burns = burns
r = evaluate(w.job, d)
print(f"coverage {r['coverage']:.2f}%  stray {r['stray']:.2f} mm  reburn {r['reburn']:.1f} mm")
print(f"stream view: {len(set(seen_heads))} distinct bottom lines while running, programs shown: {len(seen_progs)}, "
      f"coloured lines now: {sum(c is not None for c in w.stream.colors)}/{len(w.stream.lines)}, "
      f"still following: {w._stream_running}")
print(f"laser arming asked for: {arm_requests} · armed now: {w.grbl.armed} · watchdog process alive: {w.grbl.wdp.alive()}")
w.grab().save("/home/claude/test/e2e.png")
if w.fault_dlg: w.fault_dlg.grab().save("/home/claude/test/fault_dlg.png")
srv.kill()
