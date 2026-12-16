"""One virtual beta tester: the real Edge Burn window (offscreen) operated like a person would, against the laser
simulator. Started by beta_testers.py:

    python sim/_beta_child.py <persona> <seed> <tcp port> <control file> <work dir>

It only acts through what a user has: buttons (mouse clicks), the goggles prompt (a real mouse drag, or Esc),
message boxes, the console, and the machine's own buttons (the simulator's control file). Everything it does is
printed as one JSON object per line with the wall-clock time, so the parent can compare it with what the
simulated laser really did. Works on Windows and Linux.
"""
from __future__ import annotations

import json
import os
import pathlib
import random
import shutil
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
persona, seed, port, ctl_file, work = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
home = os.path.join(work, "home")
os.makedirs(os.path.join(home, ".edge_burn"), exist_ok=True)
os.environ["HOME"] = os.environ["USERPROFILE"] = home
pathlib.Path.home = classmethod(lambda c: pathlib.Path(home))
rng = random.Random(seed * 7919 + sum(map(ord, persona)))


def say(a, **kw):
    kw.update(a=a, wall=round(time.time(), 3))
    print(json.dumps(kw), flush=True)


from PySide6.QtCore import Qt, QTimer, QPoint, QElapsedTimer                    # noqa: E402
from PySide6.QtGui import QAction                                               # noqa: E402
from PySide6.QtTest import QTest                                                # noqa: E402
from PySide6.QtWidgets import (QApplication, QMessageBox, QDialog, QAbstractButton, QMenu)   # noqa: E402

# ---------------------------------------------------------------- message boxes: answered like this persona would
MSG_POLICY: dict[str, object] = {}          # title fragment → answer
MSG_RANDOM = [False]


def _msg(kind):
    def f(parent, title="", text="", buttons=QMessageBox.Ok, default=QMessageBox.NoButton, *a, **k):
        ans = None
        for frag, v in MSG_POLICY.items():
            if frag.lower() in str(title).lower():
                ans = v
        if ans is None:
            if kind != "question":
                ans = QMessageBox.Ok
            elif MSG_RANDOM[0]:
                ans = rng.choice([QMessageBox.Yes, QMessageBox.No])
            else:
                ans = QMessageBox.No
        say("msgbox", kind=kind, title=str(title)[:60], text=str(text)[:110].replace("\n", " "),
            answer={QMessageBox.Yes: "yes", QMessageBox.No: "no", QMessageBox.Cancel: "cancel"}.get(ans, "ok"))
        return ans
    return staticmethod(f)


for _k in ("question", "information", "warning", "critical"):
    setattr(QMessageBox, _k, _msg(_k))

import main as eb_main                                                          # noqa: E402
from edgeburn import theme                                                      # noqa: E402

ERRORS: list[str] = []


def _hook(t, v, tb):
    ERRORS.append("".join(traceback.format_exception(t, v, tb))[-600:])
    eb_main._excepthook(t, v, tb)


sys.excepthook = _hook
app = QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(theme.apply("night"))
from edgeburn.main_window import MainWindow                                     # noqa: E402
from edgeburn.arm_dialog import ArmDialog                                       # noqa: E402

w = MainWindow()
eb_main._GRBL = w.grbl
app.aboutToQuit.connect(w.grbl.shutdown)
w.resize(1500, 950)
w.show()

if os.environ.get("EB_BETA_DEBUG"):                     # debugging hook: run a snippet with the window in scope
    exec(open(os.environ["EB_BETA_DEBUG"]).read())

# ---------------------------------------------------------------- responsiveness while a job runs
lag = {"t": QElapsedTimer(), "last": 0, "max_job": 0.0}
lag["t"].start()


def _lag_tick():
    now = lag["t"].elapsed()
    gap = (now - lag["last"]) / 1000.0
    lag["last"] = now
    if w.grbl.job_running:
        lag["max_job"] = max(lag["max_job"], gap)


_lt = QTimer()
_lt.setInterval(10)
_lt.timeout.connect(_lag_tick)
_lt.start()

# ---------------------------------------------------------------- the goggles prompt and other dialogs
ARM_PLAN: list[str] = []            # next answers: "confirm" / "cancel" / "enter" (tries the keyboard first)
BOX_POLICY: dict[str, str] = {}     # dialog title contains … → press the button whose text contains …
ARM_P = [0.8]                       # chance to confirm when no plan is left
_busy = [False]
_KEEP: list = []


def _drag_goggles(d):
    sl = d.slider
    a = sl._goggle_pos(0.0).toPoint()
    b = sl._eyes()
    QTest.mousePress(sl, Qt.LeftButton, Qt.NoModifier, a)
    for i in range(1, 13):
        QTest.mouseMove(sl, QPoint(int(a.x() + (b.x() - a.x()) * i / 12), a.y()))
        QTest.qWait(10)
    QTest.mouseRelease(sl, Qt.LeftButton, Qt.NoModifier, QPoint(int(b.x()), a.y()))


def _dialogs():
    if _busy[0]:
        return
    d = app.activeModalWidget()
    pop = app.activePopupWidget()
    if pop is not None and isinstance(pop, QMenu):
        pop.close()
        return
    if d is None or not d.isVisible():
        return
    now = time.monotonic()
    if not hasattr(d, "_beta_seen"):
        d._beta_seen = now
        _KEEP.append(d)             # dialogs Qt creates itself (file dialogs) get a new Python wrapper on every
                                    # call unless one is kept alive — and the note above would be lost with it
    if now - d._beta_seen < 0.25:                       # a person needs a moment to see a dialog
        return
    if app.activeWindow() is not d and now - d._beta_seen < 1.5:
        d.activateWindow()                              # (offscreen: windows become active a moment after showing)
        return
    if getattr(d, "_beta_done", 0) and now - d._beta_done < 1.5:
        return                                          # answered: it closes by itself in a moment
    if getattr(d, "_beta_done", 0):
        say("prompt_still_open", cls=type(d).__name__)  # the answer didn't close it: try again, like a person would
    _busy[0] = True
    try:
        if isinstance(d, ArmDialog):
            d._beta_done = now
            plan = ARM_PLAN.pop(0) if ARM_PLAN else ("confirm" if rng.random() < ARM_P[0] else
                                                     "regret" if rng.random() < 0.25 else "cancel")
            say("prompt", kind=getattr(d, "kind", "?"), plan=plan)
            if plan == "enter":                         # an impatient user hits Enter / Space first
                for key in (Qt.Key_Return, Qt.Key_Space, Qt.Key_Enter):
                    QTest.keyClick(d, key)
                    QTest.qWait(30)
                if not d.isVisible() and d.result() == QDialog.Accepted:
                    say("arm_confirmed", how="KEYBOARD")
                    return
                plan = "confirm"
            if plan == "confirm":
                d.accepted.connect(lambda: say("arm_confirmed", how="drag"))
                _drag_goggles(d)
            elif plan == "regret":                      # slides the goggles on, then changes their mind at once
                esc = [False]
                d.accepted.connect(lambda: say("arm_confirmed", how="AFTER_ESC" if esc[0] else "drag"))
                _drag_goggles(d)
                QTest.qWait(rng.randint(20, 300))
                if d.isVisible():                       # (on a slow machine the prompt may have confirmed already)
                    esc[0] = True
                    QTest.keyClick(d, Qt.Key_Escape)
                    say("arm_cancelled", regret=True)
            else:
                QTest.keyClick(d, Qt.Key_Escape)
                say("arm_cancelled")
        else:
            want = next((v for k, v in BOX_POLICY.items() if k in d.windowTitle()), None)
            btn = None
            if want and isinstance(d, QMessageBox):
                btn = next((b for b in d.buttons() if want.lower() in b.text().lower()), None)
            say("dialog", cls=type(d).__name__, title=d.windowTitle()[:50], pressed=btn.text() if btn else "(closed)")
            QTest.qWait(rng.randint(50, 250))
            if btn is not None:
                QTest.mouseClick(btn, Qt.LeftButton)
            else:
                d.reject() if isinstance(d, QDialog) else d.close()
    except Exception as e:                              # the tester itself must not die
        say("tester_error", err=repr(e)[:200])
    finally:
        _busy[0] = False


_dt = QTimer()
_dt.setInterval(60)
_dt.timeout.connect(_dialogs)
_dt.start()


# ---------------------------------------------------------------- what a user can do
def pump(sec, until=None):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.003)
        if until and until():
            return True
    return bool(until and until())


def click(btn, name=""):
    name = name or btn.text().strip()[:20]
    if not btn.isVisible() or not btn.isEnabled():
        say("click_ignored", what=name)
        return False
    say("click", what=name)
    QTest.mouseClick(btn, Qt.LeftButton)
    return True


def machine(cmd):
    say("machine", cmd=cmd)
    with open(ctl_file, "a") as f:
        f.write(cmd + "\n")


def console(line):
    say("console", line=line)
    return w.grbl.send(line)


def state():
    return w.grbl.st.status.get("state", "")


def connect_and_home(do_home=True):
    w.grbl.connect_to({"kind": "wifi", "host": "127.0.0.1", "tcp_port": port})
    ok = pump(15, lambda: w.grbl.is_open() and state())
    say("connected", ok=bool(ok))
    if do_home:
        home_machine()


def home_machine():
    say("home")
    w.grbl.home()
    pump(4, lambda: state().startswith("Home"))
    pump(12, lambda: state().startswith("Idle") and w.grbl.st.pos_trusted)


PROJ = os.path.join(work, "project")
os.makedirs(PROJ, exist_ok=True)
PLATE = os.path.join(PROJ, "test_plate.svg")
shutil.copy(os.path.join(HERE, "test_plate.svg"), PLATE)


def load_plate(speed=2500):
    w.load_svg(PLATE, confirmed=True)
    for p in w.presets:
        p.speed = speed
        p.interval = 0.6
    w.repair_all()
    w.auto_order()
    w._recompile()
    say("loaded", shapes=len(w.shapes), lines=len(w.job.lines) if w.job else 0,
        est_s=round(w.job.timeline[-1][6], 1) if w.job and w.job.timeline else 0)


def dump_intended():
    """What should be burned (work coordinates), for the plate check."""
    if w.job and getattr(w.job, "burns", None):
        with open(os.path.join(work, "intended.json"), "w") as f:
            json.dump([[a[0], a[1], b[0], b[1]] for a, b in w.job.burns], f)


def running():
    return w.grbl.job_running


def job_over():
    return w.grbl.st.job_state == "none" and w.grbl.st.job is None


def see_it_through(timeout=180):
    """Like a patient user: whatever interrupts the job, follow the dialog (home / unlock / resume) until done."""
    end = time.monotonic() + timeout
    last = 0.0
    while time.monotonic() < end:
        pump(0.3)
        if job_over():
            say("job_over")
            return True
        st = w.grbl.st
        if st.job_state == "fault" and time.monotonic() - last > 1.5:
            last = time.monotonic()
            ok, why = st.can_resume()
            dlg = w.fault_dlg
            if ok:
                ARM_PLAN.append("confirm")
                if dlg is not None and dlg.isVisible() and dlg.b_resume.isEnabled():
                    click(dlg.b_resume, "Resume (fault dialog)")
                else:
                    say("resume_call")
                    w.grbl.resume()
            elif "home" in why or "position was lost" in why:
                home_machine()
            elif "unlock" in why:
                console("$X")
    say("gave_up_waiting", job_state=w.grbl.st.job_state, ctrl=state())
    return False


def finish():
    pump(1.5)
    say("end", errors=ERRORS[-3:], n_errors=len(ERRORS), ui_max_gap_job_s=round(lag["max_job"], 3),
        job_state=w.grbl.st.job_state, armed=w.grbl.armed, ctrl=state())
    MSG_POLICY["exit"] = QMessageBox.Yes
    MSG_POLICY["job"] = QMessageBox.Yes
    MSG_RANDOM[0] = False
    w._confirm_discard = lambda: True
    w.close()
    pump(0.5)
    w.grbl.shutdown()
    w.explorer.shutdown()
    say("closed")


# ================================================================ the personas
def beginner():
    """Follows the handbook, slowly, with second thoughts: cancels the prompt once, pauses mid-job, carries on."""
    MSG_POLICY["Laser mode is off"] = QMessageBox.Yes          # reads the message, lets Edge Burn fix it
    connect_and_home(do_home=rng.random() < 0.7)
    if not w.grbl.st.pos_trusted or rng.random() < 0.3:
        load_plate()
        click(w.run2, "RUN (before homing)")
        pump(1.0)
        home_machine()
    load_plate()
    dump_intended()
    ARM_PLAN[:] = ["cancel", "confirm"]
    click(w.run2, "RUN")
    pump(1.0)
    say("after_cancel", running=running())
    click(w.run2, "RUN")
    pump(1.5)
    if not running():                                          # e.g. laser mode had to be switched on first
        pump(1.5)
        ARM_PLAN[:] = ["confirm"]
        click(w.run2, "RUN")
        pump(1.0)
    say("started", running=running())
    pump(rng.uniform(3, 10))
    if running():
        click(w.pause_btn, "HOLD")
        pump(rng.choice([2.0, 8.0]))
        ARM_PLAN.append("confirm")
        if running():
            click(w.pause_btn, "RESUME")
    say("plate_expected", ok=see_it_through())


def impatient():
    """Clicks first, reads later: RUN before homing, double clicks, HOLD / RESUME / RUN / STOP in any order,
    Enter and Space on the goggles prompt."""
    MSG_RANDOM[0] = True
    ARM_P[0] = 0.7
    connect_and_home(do_home=False)
    load_plate(speed=2000)
    click(w.run2, "RUN (not homed)")
    pump(0.3)
    home_machine()
    ARM_PLAN[:] = ["enter"]
    click(w.run2, "RUN")
    click(w.run2, "RUN (double)")
    end = time.monotonic() + 28
    while time.monotonic() < end:
        pump(rng.uniform(0.15, 1.4))
        act = rng.choice(["hold", "hold", "run", "stop", "resume_fault", "enter", "space", "wait", "wait"])
        if act == "hold":
            if rng.random() < 0.4:
                ARM_PLAN.append("enter")
            click(w.pause_btn, "HOLD/RESUME")
        elif act == "run":
            click(w.run2, "RUN")
        elif act == "stop" and rng.random() < 0.35:
            click(w.stop_btn, "STOP")
        elif act == "resume_fault" and w.fault_dlg is not None and w.fault_dlg.isVisible():
            click(w.fault_dlg.b_resume, "Resume (fault dialog)")
        elif act in ("enter", "space"):
            say("key", key=act)
            QTest.keyClick(w, Qt.Key_Return if act == "enter" else Qt.Key_Space)
    if running() or w.grbl.st.job_state == "fault":
        ARM_P[0] = 1.0
        see_it_through(120)


def walkaway():
    """Starts the job and leaves. The machine's own hold / door and resume buttons get pressed, the WiFi stalls,
    the controller browns out. Comes back and follows the dialogs."""
    connect_and_home()
    load_plate()
    dump_intended()
    ARM_PLAN[:] = ["confirm"]
    click(w.run2, "RUN")
    pump(rng.uniform(3, 8))
    machine("hold")
    long_hold = rng.random() < 0.5
    pump(9.0 if long_hold else 2.0)
    machine("resume")                                   # the machine's own cycle-start button
    pump(3.0)
    say("after_machine_resume", long_hold=long_hold, running=running(), job_state=w.grbl.st.job_state)
    extra = rng.choice(["stall 7", "brownout", "stall 3", None])
    if extra and (running() or w.grbl.st.job_state == "fault"):
        if running():
            pump(rng.uniform(2, 5))
        machine(extra)
        pump(4.0)
    say("plate_expected", ok=see_it_through())


def power():
    """Knows G-code: runs a file from another program that uses M3, changes things mid-job, uses the console to
    focus the beam and walks off."""
    connect_and_home()
    load_plate()
    dump_intended()
    nc = os.path.join(PROJ, "from_other_program.nc")
    with open(nc, "w") as f:
        f.write("\n".join(ln.replace("M4", "M3") for ln in w.job.lines) + "\n")
    as_written = rng.random() < 0.5
    MSG_POLICY["Constant power"] = QMessageBox.No if as_written else QMessageBox.Yes
    BOX_POLICY["Unsaved changes"] = "Discard"
    w.open_from_explorer(nc)
    pump(0.5)
    say("opened_m3_file", as_written=as_written, is_gcode=w.gcode is not None)
    ARM_PLAN[:] = ["confirm"]
    click(w.run2, "RUN")
    pump(rng.uniform(3, 6))
    if running():
        w.set_theme("studio" if theme.NAME == "night" else "night")
        say("theme_switched")
        pump(0.5)
        before = (w.current_file, w.gcode is not None, len(w.job.lines))
        w.open_from_explorer(PLATE)                      # must be refused while cutting
        say("open_mid_job", unchanged=before == (w.current_file, w.gcode is not None, len(w.job.lines)))
        w.feed_sl.setValue(rng.choice([60, 80, 120]))
        console("$$")
        w.tabs.setCurrentIndex(0)
        w.explorer.set_folder(PROJ)
    say("plate_expected", ok=see_it_through())
    pump(2.0)
    # focusing: beam on at low power with the head standing still, then the user forgets about it
    ARM_PLAN[:] = ["confirm"]
    console("G1 F1000")
    sent = console("M3 S20")
    say("focus_beam", sent=bool(sent))
    pump(10.0)
    say("focus_done", armed=w.grbl.armed)


def chaos():
    """A cat on the keyboard: random buttons, menu actions, keys, prompt answers and machine events."""
    MSG_RANDOM[0] = True
    ARM_P[0] = 0.5
    deny = ("delete", "remove", "exit", "quit", "link test", "wi-fi", "wifi", "uninstall", "save", "export",
            "import", "open", "browse", "folder")
    connect_and_home()
    load_plate(speed=2000)
    w.tabs.setCurrentIndex(rng.choice(range(w.tabs.count())))
    started = False
    end = time.monotonic() + 45
    while time.monotonic() < end:
        pump(rng.uniform(0.05, 0.5))
        r = rng.random()
        try:
            if not started and (r < 0.15 or time.monotonic() > end - 35):
                started = True
                ARM_PLAN[:] = ["confirm"]
                click(w.run2, "RUN")
            elif r < 0.45:
                btns = [b for b in w.findChildren(QAbstractButton) if b.isVisible() and b.isEnabled()
                        and not any(x in b.text().lower() for x in deny)]
                if btns:
                    b = rng.choice(btns)
                    say("click", what=(b.text().strip() or b.toolTip() or type(b).__name__)[:24])
                    QTest.mouseClick(b, Qt.LeftButton)
            elif r < 0.6:
                acts = [a for a in w.findChildren(QAction) if a.isEnabled() and a.text()
                        and not a.menu() and not any(x in a.text().lower() for x in deny)]
                if acts:
                    a = rng.choice(acts)
                    say("action", what=a.text()[:30])
                    a.trigger()
            elif r < 0.75:
                key = rng.choice([Qt.Key_Return, Qt.Key_Space, Qt.Key_Escape, Qt.Key_Delete, Qt.Key_Tab])
                say("key", key=int(key))
                QTest.keyClick(app.focusWidget() or w, key)
            elif r < 0.85:
                machine(rng.choice(["hold", "resume", "stall 3", "resume"]))
            elif r < 0.9:
                console(rng.choice(["$$", "?", "G0 X5 Y5", "M5", "$X", "M4 S100", "G1 X20 Y20 F900"]))
        except Exception as e:
            say("tester_error", err=repr(e)[:200])
    machine("resume")
    if running() or w.grbl.st.job_state == "fault":
        click(w.stop_btn, "STOP")
        pump(2.0)


try:
    {"beginner": beginner, "impatient": impatient, "walkaway": walkaway, "power": power, "chaos": chaos}[persona]()
except Exception:
    ERRORS.append("TESTER: " + traceback.format_exc()[-700:])
    say("tester_crashed", err=traceback.format_exc()[-700:])
finish()
os._exit(0 if not ERRORS else 3)
