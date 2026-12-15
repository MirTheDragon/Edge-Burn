"""Child process for stress_svg_test.py and crash_matrix_test.py: the real Edge Burn window (offscreen),
driven by a scenario. Prints one JSON object per line ("phase" results) so a parent that kills it on a
timeout or loses it to an out-of-memory kill still has everything up to that point.

    python sim/_stress_child.py preview <file>
    python sim/_stress_child.py open <file>
    python sim/_stress_child.py job <events.json> <burns.txt> <port> [browse_folder] [--fault KIND]
"""
from __future__ import annotations

import json
import os
import pathlib
import resource
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
home = os.environ.get("EB_TEST_HOME") or tempfile.mkdtemp()
os.environ["HOME"] = home
os.environ["USERPROFILE"] = home
pathlib.Path.home = classmethod(lambda c: pathlib.Path(home))
(pathlib.Path(home) / ".edge_burn").mkdir(exist_ok=True)


def out(**kw):
    kw["rss_peak_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    print(json.dumps(kw), flush=True)


from PySide6.QtCore import QTimer, QElapsedTimer               # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox        # noqa: E402

DIALOGS: list[str] = []
for _n in ("critical", "warning", "information", "question"):   # never block on a message box
    setattr(QMessageBox, _n, staticmethod(lambda *a, _n=_n, **k: (DIALOGS.append(f"{_n}: {a[2] if len(a) > 2 else ''}"[:160]),
                                                                     QMessageBox.No)[1]))

import main as eb_main                                          # noqa: E402  (the real excepthook)
from edgeburn import theme                                      # noqa: E402
import edgeburn.svg_import as _si                               # noqa: E402
import edgeburn.gcode_import as _gi                             # noqa: E402

IMPORTS: list[dict] = []                                        # every import the app does, and how it went


def _wrap(mod, name):
    real = getattr(mod, name)

    def w(path, *a, **k):
        t = time.perf_counter()
        try:
            r = real(path, *a, **k)
            IMPORTS.append({"file": os.path.basename(path), "ok": True, "s": round(time.perf_counter() - t, 2)})
            return r
        except BaseException as e:
            IMPORTS.append({"file": os.path.basename(path), "ok": False, "s": round(time.perf_counter() - t, 2),
                            "error": f"{type(e).__name__}: {str(e)[:120]}"})
            raise
    setattr(mod, name, w)


_wrap(_si, "import_svg")
_wrap(_gi, "load_gcode")

sys.excepthook = eb_main._excepthook
app = QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(theme.apply("night"))
from edgeburn.main_window import MainWindow                     # noqa: E402

w = MainWindow()
eb_main._GRBL = w.grbl
import atexit                                                   # noqa: E402
atexit.register(lambda: (w.explorer.pool.clear(), w.explorer.pool.waitForDone(3000)))
app.aboutToQuit.connect(w.grbl.shutdown)
w.resize(1500, 950)
w.show()


class Lag:
    """UI responsiveness: a 10 ms timer on the UI thread; the longest gap between two ticks is how long the
    window (and the streamer, and the watchdog heartbeat) was frozen."""

    def __init__(self):
        self.t = QElapsedTimer()
        self.t.start()
        self.last = 0
        self.max = 0.0
        self.over = {0.25: 0, 1.0: 0, 2.0: 0}
        self.timer = QTimer()
        self.timer.setInterval(10)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    def tick(self):
        self.wall = time.monotonic()
        now = self.t.elapsed()
        gap = (now - self.last) / 1000.0
        self.last = now
        self.max = max(self.max, gap)
        for k in self.over:
            if gap > k:
                self.over[k] += 1

    def reset(self):
        self.last = self.t.elapsed()
        self.max = 0.0
        self.over = {k: 0 for k in self.over}

    def report(self):
        return {"ui_max_gap_s": round(self.max, 3), "freezes_over_0.25s": self.over[0.25],
                "freezes_over_1s": self.over[1.0], "freezes_over_2s": self.over[2.0]}


def pump(sec, until=None):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.002)
        if until and until():
            return True
    return bool(until and until())


lag = Lag()
lag.wall = time.monotonic()
if os.environ.get("EB_FREEZE_SAMPLER"):          # debugging: what every thread was doing during UI freezes
    import collections
    import threading
    import traceback
    FREEZES = collections.Counter()
    _main_id = threading.main_thread().ident

    def _sampler():
        dumped = 0.0
        while True:
            time.sleep(0.02)
            gap = time.monotonic() - lag.wall
            if gap > 0.4 and time.monotonic() - dumped > 0.5:
                dumped = time.monotonic()
                frames = sys._current_frames()
                for tid, fr in frames.items():
                    if tid == threading.get_ident():
                        continue
                    st = traceback.extract_stack(fr)[-6:]
                    key = ("MAIN " if tid == _main_id else "THREAD ") + " <- ".join(
                        f"{os.path.basename(f.filename)}:{f.lineno}:{f.name}" for f in reversed(st))
                    FREEZES[key] += 1
    threading.Thread(target=_sampler, daemon=True).start()
    atexit_dump = lambda: print(json.dumps({"phase": "freeze_samples", "top": FREEZES.most_common(12)}), flush=True)
pump(0.5)
out(phase="started", startup_ok=True)
mode = sys.argv[1]

# ---------------------------------------------------------------- preview card in the Files tab
if mode == "preview":
    path = os.path.abspath(sys.argv[2])
    folder = tempfile.mkdtemp()
    os.symlink(path, os.path.join(folder, os.path.basename(path)))
    ready = []
    w.explorer.sig.ready.connect(lambda p, m, img, k: ready.append(time.perf_counter()))
    lag.reset()
    t0 = time.perf_counter()
    w.tabs.setCurrentIndex(0)
    w.explorer.set_folder(folder)
    done = pump(float(os.environ.get("EB_PREVIEW_TIMEOUT", 900)), lambda: ready)
    imp = IMPORTS[-1] if IMPORTS else {}
    out(phase="preview", done=done, seconds=round((ready[0] if ready else time.perf_counter()) - t0, 2),
        parsed=imp.get("ok"), error=imp.get("error"), **lag.report())
    if os.environ.get("EB_FREEZE_SAMPLER"):
        atexit_dump()

# ---------------------------------------------------------------- open in the editor, draw, compile
elif mode == "open":
    path = os.path.abspath(sys.argv[2])
    lag.reset()
    t0 = time.perf_counter()
    w.open_from_explorer(path)                     # what a double-click on the card does
    t_open = time.perf_counter() - t0
    mine = [r for r in IMPORTS if r["file"] == os.path.basename(path)]
    imp = mine[0] if mine else {}
    n_shapes = len(w.shapes)
    n_pts = sum(len(pl) for s in w.shapes for pl in s.polys)
    out(phase="open", seconds=round(t_open, 2), parsed=imp.get("ok"), error=imp.get("error"),
        shapes=n_shapes, points=n_pts, dialogs=DIALOGS[-2:])
    if n_shapes:
        t0 = time.perf_counter()
        pump(0.05)
        w.canvas.viewport().repaint()
        out(phase="draw", seconds=round(time.perf_counter() - t0, 2))
        t0 = time.perf_counter()
        w.canvas.scale(1.6, 1.6)
        w.canvas.viewport().repaint()
        out(phase="zoom_redraw", seconds=round(time.perf_counter() - t0, 2))
        t0 = time.perf_counter()
        w._recompile()
        lines = len(w.job.lines) if w.job else 0
        out(phase="compile", seconds=round(time.perf_counter() - t0, 2), gcode_lines=lines,
            est_job_min=round(w.job.timeline[-1][6] / 60, 1) if w.job and w.job.timeline else 0)
        t0 = time.perf_counter()
        w.preview_btn.setChecked(True)                 # live cut preview: builds the timeline view
        w.preview_bar.seek(w.job.timeline[-1][6] / 2 if w.job and w.job.timeline else 0)
        w.canvas.viewport().repaint()
        pump(0.3)
        out(phase="preview_mode", seconds=round(time.perf_counter() - t0, 2))
    out(phase="end", **lag.report())
    if os.environ.get("EB_FREEZE_SAMPLER"):
        atexit_dump()

# ---------------------------------------------------------------- a real job on the simulated laser
elif mode == "job":
    ev_file, burns_file, port = sys.argv[2], sys.argv[3], int(sys.argv[4])
    browse = sys.argv[5] if len(sys.argv) > 5 and not sys.argv[5].startswith("--") else ""
    fault = sys.argv[sys.argv.index("--fault") + 1] if "--fault" in sys.argv else ""
    speed = float(os.environ.get("EB_JOB_SPEED", 1500))
    ep = {"kind": "wifi", "host": "127.0.0.1", "tcp_port": port} if port else \
        {"kind": "usb", "port": open(os.environ["EB_SERIAL_NAME_FILE"]).read().strip(), "baud": 115200}
    w.grbl.connect_to(ep)
    ok = pump(15, lambda: w.grbl.is_open() and w.grbl.st.status.get("state"))
    w.grbl.send("$H")
    pump(4, lambda: w.grbl.st.status.get("state", "").startswith("Home"))
    homed = pump(10, lambda: w.grbl.st.status.get("state", "").startswith("Idle") and w.grbl.st.pos_trusted)
    w.load_svg(os.environ.get("EB_JOB_FILE") or os.path.join(HERE, "test_plate.svg"), confirmed=True)
    for p in w.presets:
        p.speed = speed
        p.interval = 0.5
    w.repair_all()
    w.auto_order()
    w._recompile()
    if os.environ.get("EB_EXPLORER_DIR"):                 # where the Files tab points while the job starts
        w.explorer.set_folder(os.environ["EB_EXPLORER_DIR"])
    prog = w.job.program()
    w.grbl.request_arm = lambda kind, detail: True       # the operator slides the goggles on (tested elsewhere)
    events = []
    w.grbl.event.connect(lambda k, d: events.append([round(time.monotonic(), 2), k]))
    started = w.grbl.run_job(prog)
    w._stream_run_start(prog)
    t_start = time.monotonic()
    out(phase="job_started", connected=ok, homed=homed, started=started, lines=len(prog.lines),
        est_s=round(w.job.timeline[-1][6], 1) if w.job.timeline else 0)
    lag.reset()
    if browse:
        pump(2.0)
        w.tabs.setCurrentIndex(0)
        w.explorer.set_folder(browse)                    # the operator browses a folder of huge files mid-cut
        pump(1.0)
        out(phase="browsing", folder=browse, files=len(os.listdir(browse)), previews_started=len(IMPORTS),
            deferred=len(w.explorer.deferred))
    if os.environ.get("EB_TRY_OPEN"):                    # the operator double-clicks a big file mid-cut
        pump(2.0)
        n_before, d_before = len(w.shapes), len(DIALOGS)
        t0 = time.perf_counter()
        w.open_from_explorer(os.environ["EB_TRY_OPEN"])
        out(phase="try_open", seconds=round(time.perf_counter() - t0, 2), refused=len(w.shapes) == n_before,
            message=(DIALOGS[d_before:] or [""])[0])
    if fault:
        def sim_state():
            try:
                return json.load(open(ev_file))
            except (OSError, ValueError):
                return {}
        pump(20, lambda: (sim_state().get("burns") or 0) > 50)          # wait until the laser is really burning
        pump(float(os.environ.get("EB_FAULT_AFTER", 1.0)))
        st0 = sim_state()
        out(phase="fault", kind=fault, t=round(time.monotonic() - t_start, 2), laser_on=w.grbl._laser_may_be_on(),
            sim_now=st0.get("now"), burns=st0.get("burns"), last_burn_t=st0.get("last_burn_t"),
            watchdog_pid=w.grbl.wdp.p.pid if w.grbl.wdp.p else None)
        import crash_faults
        crash_faults.inject(fault, w, app)
        pump(0.6)                                        # (after a freeze: let the app react to waking up)
        out(phase="after_fault", alive=True, job_state=w.grbl.st.job_state, armed=w.grbl.armed,
            watchdog_tripped=bool(w.grbl.stall.tripped), wake_stops=getattr(w.grbl, "wake_stops", 0))
    finished = pump(float(os.environ.get("EB_JOB_TIMEOUT", 300)),
                    lambda: w.grbl.st.job_state == "none" and w.grbl.st.job is None)
    if not finished and os.environ.get("EB_JOB_STOP_AFTER"):
        out(phase="stopping", note="job longer than the test window: STOP pressed")
    pump(0.6)
    st = w.grbl.stall
    out(phase="job_end", finished=finished, seconds=round(time.monotonic() - t_start, 1),
        job_state=w.grbl.st.job_state, stall_max_gap_s=round(st.max_gap, 3),
        wake_stops=getattr(w.grbl, "wake_stops", 0),
        watchdog_tripped=bool(st.tripped), watchdog_why=(st.tripped or {}).get("why"),
        events=[k for _, k in events][-12:], imports=IMPORTS[-15:], **lag.report())
    if browse and finished:                              # held-back previews must follow once the laser is off
        n0 = len(IMPORTS)
        pump(float(os.environ.get("EB_AFTER_JOB_S", 90)), lambda: len(IMPORTS) - n0 >= min(3, len(os.listdir(browse))))
        out(phase="after_job_previews", made=len(IMPORTS) - n0, deferred_left=len(w.explorer.deferred), **lag.report())
    if os.environ.get("EB_FREEZE_SAMPLER"):
        atexit_dump()
    if "--hold-open" in sys.argv:
        pump(3600)
    w.grbl.shutdown()
