"""Faults the crash matrix injects into a running Edge Burn (see crash_matrix_test.py).

Each kind is something that really happens to a desktop app on a laser PC. inject() runs on the UI thread
of the app under test (sim/_stress_child.py), mid-job, with the laser burning.
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _plat                                                      # noqa: E402

KINDS = {
    "none": "nothing (baseline: the laser keeps burning)",
    "kill9": "killed from outside (Task Manager 'End task', out-of-memory killer)",
    "segfault": "native crash inside a library (access violation / SIGSEGV)",
    "hard_exit": "process exits at once, no cleanup (os._exit)",
    "exception": "unhandled Python error in an event handler",
    "memory_error": "memory runs out inside an event handler (MemoryError)",
    "freeze_sleep": "UI thread blocked in a call that waits (other threads still run)",
    "freeze_gil": "UI thread stuck in native code holding Python's lock (watchdog thread can't run)",
    "sigstop": "whole app frozen (suspended: debugger, OS hang) — every thread stops",
    "sigstop_cont": "whole app frozen 8 s, then wakes up again",
    "os_shutdown": "Windows shuts down / logs off: the session-end hook runs, then the OS ends the process",
    "close_yes": "window closed, operator answers 'Stop it and exit' = Yes",
    "close_no": "window closed, operator answers No (job must carry on)",
    "watchdog_killed": "watchdog A killed, then the app is killed 3 s later",
    "watchdogs_killed": "both watchdogs killed, then the app is killed 3 s later",
    "frozen_watchdog_killed": "watchdog A killed and the whole app frozen at the same moment",
}


def _later(app, fn, ms=0):
    from PySide6.QtCore import QTimer
    QTimer.singleShot(ms, fn)


def inject(kind: str, w, app):
    freeze_s = float(os.environ.get("EB_FREEZE_S", 20))
    if kind == "none":
        return
    if kind == "kill9":
        _plat.hard_kill_self()
    elif kind == "segfault":
        _plat.native_crash()
    elif kind == "hard_exit":
        os._exit(3)
    elif kind == "exception":
        def boom():
            raise RuntimeError("injected test error in an event handler")
        _later(app, boom)
    elif kind == "memory_error":
        def hog():
            bytearray(1 << 46)                                # 64 TiB: refused at once → MemoryError
        _later(app, hog)
    elif kind == "freeze_sleep":
        time.sleep(freeze_s)
    elif kind == "freeze_gil":
        t = time.perf_counter()
        sum(range(4_000_000))                                 # measure this machine first
        per = (time.perf_counter() - t) / 4_000_000
        sum(range(int(freeze_s / per)))                       # one C loop, never releases Python's lock
    elif kind in ("sigstop", "sigstop_cont"):
        _plat.suspend_self()                                  # the parent thaws us (or kills us)
    elif kind == "os_shutdown":           # main.py connects commitDataRequest (session end) to grbl.shutdown
        w.grbl.shutdown()
        os._exit(0)                       # Windows then ends the process
    elif kind in ("close_yes", "close_no"):
        from PySide6.QtWidgets import QMessageBox
        ans = QMessageBox.Yes if kind == "close_yes" else QMessageBox.No
        QMessageBox.question = staticmethod(lambda *a, **k: ans)
        w._confirm_discard = lambda: True
        w.close()
        if kind == "close_yes":                               # last window closed: the app exits
            _later(app, app.quit)
            app.exec()
            print('{"phase": "exited"}', flush=True)
            os._exit(0)
    elif kind in ("watchdog_killed", "watchdogs_killed", "frozen_watchdog_killed"):
        import json
        before = w.grbl.wdp.pids()
        for role in (("A", "B") if kind == "watchdogs_killed" else ("A",)):
            if before.get(role):
                _plat.hard_kill(before[role])
        print(json.dumps({"phase": "watchdog_proc_killed", "pids": before}), flush=True)
        if kind == "frozen_watchdog_killed":
            _plat.suspend_self()                            # the parent kills us at the end of the window
            return

        def then_crash():
            print(json.dumps({"phase": "before_app_kill", "watchdog_alive": w.grbl.wdp.alive(),
                              "watchdog_pids": w.grbl.wdp.pids(), "killed_pids": before}), flush=True)
            _plat.hard_kill_self()
        _later(app, then_crash, 3000)
    else:
        raise ValueError(f"unknown fault kind {kind!r}")
