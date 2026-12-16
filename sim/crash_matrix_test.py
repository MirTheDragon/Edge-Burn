"""Crash matrix: the real Edge Burn, mid-cut on the simulated laser, is crashed, killed, frozen and closed in
every way we know of. For each case the simulated controller tells us how long the laser kept burning after
the fault, which safety layer switched it off, and what state the machine was left in.

    python sim/crash_matrix_test.py                 all scenarios (~10 min; on Windows the WiFi ones — the USB
                                                    cases need a pseudo serial port, which Windows doesn't have)
    python sim/crash_matrix_test.py kill9 sigstop   only scenarios whose id contains one of these words
    python sim/crash_matrix_test.py --list          show the table

Writes CRASH_MATRIX.md (the report) and sim/crash_matrix_results.json (compared with the previous run, so a
change in behaviour after a software update stands out). Exits 1 if any scenario fails its expectation.

ADDING A CASE: add a fault to crash_faults.py (if it's a new kind of failure), then one row to SCENARIOS
below: id, fault, link ("wifi" / "usb"), and what must happen:
    dark   the laser must stop burning within this many seconds of the fault (None: must keep burning)
    m5     the controller must end with the laser switched off (M5) and the job stopped
    alive  the app must survive the fault (True), or be gone (False), or either (None)
    user   "nobody": run the app as an unprivileged user, so the USB port is locked to it the way Windows
           always locks COM ports (root on Linux bypasses that lock)
    gap    text for a known limitation shown in the report (the case still has to meet its expectation)
"""
from __future__ import annotations

import json
import os
import pathlib
import queue
import subprocess
import sys
import tempfile
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from crash_faults import KINDS                                           # noqa: E402
import _plat                                                             # noqa: E402

PY = sys.executable
USB_EXCL_GAP = ("USB + completely frozen app: the port stays locked to the frozen app, so the watchdog process "
                "can't open it (always so on Windows). The machine side ends burning: Edge Burn queues at most "
                "~3 s of moves and splits burn moves into pieces of at most 1 s, and in laser mode the beam is off "
                "when the head stops. When the app wakes up it stops the job (hold, reset, M5) before streaming on.")

SCENARIOS = [
    # id                    fault            link    expectations
    dict(id="baseline_wifi", fault="none", link="wifi", dark=None, m5=False, alive=True),
    dict(id="kill9_wifi", fault="kill9", link="wifi", dark=1.5, m5=True, alive=False),
    dict(id="kill9_usb", fault="kill9", link="usb", dark=1.5, m5=True, alive=False),
    dict(id="segfault_wifi", fault="segfault", link="wifi", dark=1.5, m5=True, alive=False),
    dict(id="segfault_usb", fault="segfault", link="usb", dark=1.5, m5=True, alive=False),
    dict(id="hard_exit_wifi", fault="hard_exit", link="wifi", dark=1.5, m5=True, alive=False),
    dict(id="exception_wifi", fault="exception", link="wifi", dark=1.0, m5=True, alive=True),
    dict(id="exception_usb", fault="exception", link="usb", dark=1.0, m5=True, alive=True),
    dict(id="memory_error_wifi", fault="memory_error", link="wifi", dark=1.0, m5=True, alive=True),
    dict(id="freeze_sleep_wifi", fault="freeze_sleep", link="wifi", dark=3.0, m5=True, alive=True),
    dict(id="freeze_sleep_usb", fault="freeze_sleep", link="usb", dark=3.0, m5=True, alive=True),
    dict(id="freeze_gil_wifi", fault="freeze_gil", link="wifi", dark=5.0, m5=True, alive=True),
    dict(id="freeze_gil_usb", fault="freeze_gil", link="usb", dark=5.0, m5=True, alive=True),
    dict(id="sigstop_wifi", fault="sigstop", link="wifi", dark=5.0, m5=True, alive=None),
    dict(id="sigstop_usb", fault="sigstop", link="usb", dark=5.0, m5=True, alive=None, bypass=True),
    dict(id="sigstop_cont_wifi", fault="sigstop_cont", link="wifi", dark=5.0, m5=True, alive=True),
    dict(id="os_shutdown_wifi", fault="os_shutdown", link="wifi", dark=1.0, m5=True, alive=False),
    dict(id="os_shutdown_usb", fault="os_shutdown", link="usb", dark=1.0, m5=True, alive=False),
    dict(id="close_yes_usb", fault="close_yes", link="usb", dark=1.0, m5=True, alive=False),
    dict(id="close_yes_wifi", fault="close_yes", link="wifi", dark=1.0, m5=True, alive=False),
    dict(id="close_no_wifi", fault="close_no", link="wifi", dark=None, m5=False, alive=True),
    dict(id="watchdog_killed_wifi", fault="watchdog_killed", link="wifi", dark=1.5, m5=True, alive=False),
    dict(id="watchdogs_killed_wifi", fault="watchdogs_killed", link="wifi", dark=1.5, m5=True, alive=False),
    dict(id="frozen_watchdog_killed_wifi", fault="frozen_watchdog_killed", link="wifi", dark=5.0, m5=True,
         alive=None),
    dict(id="frozen_watchdog_killed_usb", fault="frozen_watchdog_killed", link="usb", dark=5.0, m5=True,
         alive=None, bypass=True),
    dict(id="kill9_usb_locked", fault="kill9", link="usb", user="nobody", dark=1.5, m5=True, alive=False),
    dict(id="freeze_gil_usb_locked", fault="freeze_gil", link="usb", user="nobody", dark=5.0, m5=True,
         alive=True, gap=USB_EXCL_GAP),
    dict(id="sigstop_cont_usb_locked", fault="sigstop_cont", link="usb", user="nobody", dark=5.0, m5=True,
         alive=True, gap=USB_EXCL_GAP),
]

# Run as root (the test VM), Linux lets the watchdog open a serial port that is locked to a frozen app; an ordinary
# user can't, exactly like on Windows. The two rows marked bypass=True freeze the app for good: without root the
# test then ends the frozen app after the observation window, as an operator would, and the watchdog must switch
# the laser off as soon as the port is free.
IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0
FROZEN_GAP = ("USB + app frozen for good, run without root: the port stays locked to the frozen app (always so on "
              "Windows), so the watchdog can't open it. The machine side ends burning (laser mode, at most ~3 s of "
              "queued moves). The laser-off sequence follows as soon as the frozen app is ended — here by the test, "
              "after the observation window.")

FREEZE_S = 10.0          # how long the freeze faults last
WINDOW_S = 9.0           # how long we watch after the fault (freezes: until after they end)


def sim_state(ev):
    return _plat.read_json(ev, 40)


def _end_helpers(home):
    """End the watchdog processes a scenario left behind (found through their run folder), so one scenario can't
    act on the next one's simulator."""
    run = os.path.join(home, ".edge_burn", "run")
    if not os.path.isdir(run):
        return
    for d in os.listdir(run):
        for f in ("wd-A.json", "wd-B.json"):
            try:
                with open(os.path.join(run, d, f)) as fh:
                    pid = int(json.load(fh).get("pid", 0))
                if pid > 1:                                  # never 0 or -1: those mean "every process"
                    _plat.hard_kill(pid)
            except (OSError, ValueError, OverflowError):
                pass


def run(sc: dict, port: int) -> dict:
    tmp = tempfile.mkdtemp(prefix=f"cm_{sc['id']}_")
    os.chmod(tmp, 0o777)
    home = os.path.join(tmp, "home")
    os.makedirs(os.path.join(home, ".edge_burn"))
    for d in (home, os.path.join(home, ".edge_burn")):
        os.chmod(d, 0o777)
    ev, burns = os.path.join(tmp, "ev.json"), os.path.join(tmp, "burns.txt")
    namef = os.path.join(tmp, "port")
    sim_args = [PY, str(HERE / "laser_sim.py"), "tcp" if sc["link"] == "wifi" else "serial",
                "--events", ev, "--dump-interval", "0.05"]
    if sc["link"] == "wifi":
        sim_args += ["--port", str(port), "--latency", "3", "--jitter", "4", "--spike-rate", "0"]
    else:
        sim_args += ["--name-file", namef, "--share-pty"]
    sim = subprocess.Popen(sim_args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.7)
    if sc["link"] == "usb" and os.path.exists(namef):
        # Qt's serial-port lock file for this pty: one left behind by an earlier killed run (this matrix kills
        # apps on purpose) would stop an unprivileged app from opening the port. Windows has no such files.
        name = open(namef).read().strip()
        for d in ("/run/lock", "/var/lock"):
            lf = os.path.join(d, "LCK.." + name.replace("/dev/", "").replace("/", "_"))
            if os.path.exists(lf):
                try:
                    os.remove(lf)
                except OSError:
                    pass
    env = dict(os.environ, EB_TEST_HOME=home, EB_JOB_TIMEOUT="40", EB_FAULT_AFTER="1.0",
               EB_FREEZE_S=str(FREEZE_S), QT_QPA_PLATFORM="offscreen", EB_SERIAL_NAME_FILE=namef,
               EB_JOB_SPEED="1500", HOME=home, USERPROFILE=home)
    pre = None
    if sc.get("user") == "nobody" and IS_ROOT:        # (without root the port lock is real already)
        def pre():                                                     # noqa: F811
            os.setgid(65534)
            os.setuid(65534)
    child = subprocess.Popen([PY, str(HERE / "_stress_child.py"), "job", ev, burns,
                              str(port if sc["link"] == "wifi" else 0), "--fault", sc["fault"]],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, cwd=str(ROOT),
                             **({"preexec_fn": pre} if pre else {}))
    lines_q: queue.Queue = queue.Queue()                # the child's JSON lines, read on a thread (works the same
                                                        # on Windows, where a pipe can't be made non-blocking)
    def _reader():
        for raw in child.stdout:
            lines_q.put(raw)
    threading.Thread(target=_reader, daemon=True).start()
    phases: dict[str, dict] = {}
    t_fault = None
    fault_wall = None
    deadline = time.monotonic() + 90
    woke_at = None
    while time.monotonic() < deadline:
        while True:
            try:
                line = lines_q.get_nowait()
            except queue.Empty:
                break
            try:
                d = json.loads(line)
            except ValueError:
                continue
            phases[d["phase"]] = d
            if d["phase"] == "fault":
                t_fault = d.get("sim_now")
                fault_wall = time.monotonic()
            if d["phase"] == "before_app_kill":
                t_fault = sim_state(ev).get("now", t_fault)         # the real fault of this scenario
                fault_wall = time.monotonic()
        if fault_wall is not None:
            since = time.monotonic() - fault_wall
            if sc["fault"] == "sigstop_cont" and woke_at is None and since >= 8.0:
                _plat.resume(child.pid)
                woke_at = sim_state(ev).get("now")
            window = WINDOW_S + (FREEZE_S if sc["fault"].startswith("freeze") else 0) + \
                (8.0 if sc["fault"] == "sigstop_cont" else 0) + \
                (3.0 if sc["fault"] in ("watchdog_killed", "watchdogs_killed") else 0)
            if since >= window:
                break
        if child.poll() is not None and fault_wall is None:
            break                                                    # died before the fault: setup failure
        time.sleep(0.02)
    alive = child.poll() is None
    ended_frozen = False
    if alive and sc.get("bypass") and not IS_ROOT:
        child.kill()                                    # the operator ends the frozen app (works on a frozen one)
        child.wait(timeout=10)
        ended_frozen = True
        t_end = time.monotonic() + 15
        while time.monotonic() < t_end and sim_state(ev).get("spindle") != 5:
            time.sleep(0.1)
        time.sleep(1.5)                                 # the sequence ends ~0.4 s after its reset; then the log line
    st = sim_state(ev)
    wlog = os.path.join(home, ".edge_burn", "watchdog.log")      # read before we end the app ourselves
    clog = os.path.join(home, ".edge_burn", "crash.log")
    wtxt = open(wlog, encoding="utf-8", errors="replace").read() if os.path.exists(wlog) else ""
    ctxt = open(clog, encoding="utf-8", errors="replace").read() if os.path.exists(clog) else ""
    if alive and not ended_frozen:
        _plat.resume(child.pid)
        child.kill()
    child.wait(timeout=10)
    _end_helpers(home)
    time.sleep(0.3)
    _plat.end_quietly(sim)
    # ---------------------------------------------------------------- what happened
    r = {"id": sc["id"], "fault": sc["fault"], "link": sc["link"], "user": sc.get("user", "root"),
         "setup_ok": t_fault is not None, "alive_after": alive}
    if t_fault is None:
        r["error"] = f"never reached the fault (phases: {list(phases)})"
        return r
    last = st.get("last_burn_t") or 0.0
    r["dark_after_s"] = round(max(0.0, last - t_fault), 2)
    r["still_burning"] = (st.get("now", 0) - last) < 0.6
    evs = [e for e in st.get("events", []) if e[0] >= t_fault - 0.05]
    hold = next((e[0] for e in evs if e[1] == "hold"), None)
    reset = next((e[0] for e in evs if e[1] == "reset"), None)
    r["hold_after_s"] = round(hold - t_fault, 2) if hold is not None else None
    r["reset_after_s"] = round(reset - t_fault, 2) if reset is not None else None
    r["spindle_end"] = st.get("spindle")
    r["state_end"] = st.get("state")
    if woke_at is not None:
        r["burns_after_wake"] = round(max(0.0, last - woke_at), 2) if last > woke_at else 0.0
    who = []
    if "laser off sent" in wtxt:
        who.append("watchdog process")
    elif "ACTION" in wtxt:
        who.append("watchdog process tried (port locked)")
    if "laser switched off after the error" in ctxt:
        who.append("crash handler")
    af = phases.get("after_fault", {})
    je = phases.get("job_end", {})
    if af.get("watchdog_tripped") or je.get("watchdog_tripped"):
        who.append("stall thread")
    if je.get("wake_stops") or af.get("wake_stops"):
        who.append("Edge Burn on waking")
    if not who and reset is not None:
        who.append("app shutdown / stop")
    if not who and r["dark_after_s"] < 99 and not r["still_burning"]:
        who.append("machine side (M4 + lookahead cap)")
    if ended_frozen:
        who.append("after the frozen app was ended")
    r["switched_off_by"] = ", ".join(who) or "—"
    r["crash_log"] = bool(ctxt.strip())
    if sc["fault"] in ("watchdog_killed", "watchdogs_killed"):
        b = phases.get("before_app_kill", {})
        killed = b.get("killed_pids") or {}
        now_pids = b.get("watchdog_pids") or {}
        r["watchdog_restarted"] = bool(b.get("watchdog_alive")) and all(
            now_pids.get(k) and now_pids.get(k) != v for k, v in killed.items()
            if k in (("A", "B") if sc["fault"] == "watchdogs_killed" else ("A",)))
    if sc["fault"] == "frozen_watchdog_killed":
        r["watchdog_restarted"] = "was gone — started a new one" in wtxt
    r["_logs"] = (wtxt[-900:], ctxt[-600:])             # shown when the scenario fails; not written to the results
    return r


def verdict(sc, r) -> tuple[bool, list[str]]:
    why = []
    if not r.get("setup_ok"):
        return False, [r.get("error", "setup failed")]
    if sc["dark"] is None:
        if not r["still_burning"]:
            why.append("laser stopped, but this case must keep cutting")
    else:
        if r["still_burning"] or r["dark_after_s"] > sc["dark"]:
            why.append(f"laser burned {r['dark_after_s']} s after the fault (limit {sc['dark']} s)"
                       + (" and is still burning" if r["still_burning"] else ""))
    if sc["m5"] and r.get("spindle_end") != 5:
        why.append(f"controller left with M{r.get('spindle_end')} (laser enabled), expected M5")
    if sc["alive"] is not None and r["alive_after"] != sc["alive"]:
        why.append("app " + ("died" if sc["alive"] else "kept running") + " — expected the opposite")
    if r.get("burns_after_wake"):
        why.append(f"laser came back on for {r['burns_after_wake']} s after the app woke up")
    if sc["fault"] in ("watchdog_killed", "watchdogs_killed", "frozen_watchdog_killed") \
            and not r.get("watchdog_restarted"):
        why.append("the killed watchdog was not restarted")
    return not why, why


def report(rows, prev):
    lines = ["# Crash matrix", "",
             f"{time.strftime('%Y-%m-%d %H:%M')} · {sys.platform} · Python {sys.version.split()[0]} · "
             f"{sum(1 for _, _, ok, _ in rows if ok)}/{len(rows)} passed", "",
             "The real Edge Burn runs a job on the simulated laser; once the laser is burning, the fault is injected. "
             "*Dark after* is how long the simulated controller kept burning after the fault. Generated by "
             "`python sim/crash_matrix_test.py` — rerun after every change; add cases in its SCENARIOS table.", "",
             "*Stop sent* is when the controller received the reset of the stop sequence (feed hold, reset, M5). When the "
             "laser goes dark before that, the controller simply ran out of moves (Edge Burn keeps at most ~3 s queued, "
             "and in laser mode the beam is off when the head stops).", "",
             "| Scenario | Link | Fault | Must | Dark after | Stop sent | Switched off by | Controller after | App after | Result |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    gaps = []
    for sc, r, ok, why in rows:
        must = ("keep cutting" if sc["dark"] is None else f"dark ≤ {sc['dark']} s") + (", M5" if sc["m5"] else "")
        link = sc["link"].upper() if sc["link"] == "usb" else "WiFi"
        if sc.get("user") == "nobody":
            link += " (port locked)"
        dark = "—" if not r.get("setup_ok") else ("still burning" if r["still_burning"] else f"{r['dark_after_s']} s")
        ctrl = f"M{r.get('spindle_end')}, {r.get('state_end')}" if r.get("setup_ok") else "—"
        app = "running" if r.get("alive_after") else "gone"
        res = "PASS" if ok else "**FAIL**: " + "; ".join(why)
        if prev.get(sc["id"]) is not None and prev[sc["id"]] != ok:
            res += " (was " + ("PASS" if prev[sc["id"]] else "FAIL") + ")"
        stop = f"{r['reset_after_s']} s" if r.get("reset_after_s") is not None else "—"
        lines.append(f"| {sc['id']} | {link} | {KINDS[sc['fault']]} | {must} | {dark} | {stop} | "
                     f"{r.get('switched_off_by', '—')} | {ctrl} | {app} | {res} |")
        if sc.get("gap"):
            gaps.append(f"- **{sc['id']}**: {sc['gap']}")
        if sc.get("bypass") and not IS_ROOT:
            gaps.append(f"- **{sc['id']}**: {FROZEN_GAP}")
    if gaps:
        lines += ["", "## Known limitations", ""] + sorted(set(gaps))
    return "\n".join(lines) + "\n"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--list" in sys.argv:
        for sc in SCENARIOS:
            print(f"{sc['id']:<26} {KINDS[sc['fault']]}")
        return 0
    todo = [sc for sc in SCENARIOS if not args or any(a in sc["id"] for a in args)]
    if _plat.WINDOWS:
        skipped = [sc["id"] for sc in todo if sc["link"] == "usb"]
        todo = [sc for sc in todo if sc["link"] != "usb"]
        print(f"Windows: {len(skipped)} USB scenarios skipped (no pseudo serial port here); {len(todo)} WiFi scenarios run")
    res_file = HERE / "crash_matrix_results.json"
    prev = {}
    if res_file.exists():
        try:
            prev = {r["id"]: r.get("ok") for r in json.load(open(res_file))}
        except (OSError, ValueError):
            prev = {}
    rows = []
    for i, sc in enumerate(todo):
        r = run(sc, 4100 + i)
        ok, why = verdict(sc, r)
        r["ok"] = ok
        logs = r.pop("_logs", ("", ""))
        rows.append((sc, r, ok, why))
        print(f"{'PASS' if ok else 'FAIL'}  {sc['id']:<26} dark {r.get('dark_after_s', '—'):>5} s  "
              f"by {r.get('switched_off_by', '—'):<40} {'; '.join(why)}", flush=True)
        if not ok:
            for title, txt in zip(("watchdog.log", "crash.log"), logs):
                if txt.strip():
                    print(f"      --- {title} (end) ---\n      " + txt.strip().replace("\n", "\n      "), flush=True)
    if not args and not _plat.WINDOWS:                  # the committed report is the full (Linux) matrix
        (ROOT / "CRASH_MATRIX.md").write_text(report(rows, prev), encoding="utf-8")
        json.dump([r for _, r, _, _ in rows], open(res_file, "w"), indent=1)
    elif not args:
        (ROOT / "CRASH_MATRIX_windows.md").write_text(report(rows, prev), encoding="utf-8")
    failed = [sc["id"] for sc, _, ok, _ in rows if not ok]
    print(f"\n{len(rows) - len(failed)}/{len(rows)} scenarios passed" + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
