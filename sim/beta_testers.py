"""Virtual beta testers: scripted people operate the real Edge Burn window against the laser simulator, and an
oracle checks what the simulated laser really did.

    python sim/beta_testers.py                  all sessions (~12 min, two at a time)
    python sim/beta_testers.py chaos power      only personas / sessions whose id contains one of these words
    python sim/beta_testers.py --list

Personas (sim/_beta_child.py): beginner, impatient, walkaway, power, chaos. Each session = persona × seed ×
firmware variant (laser_sim.VARIANTS). The testers only use what a user has: mouse clicks, the goggles prompt
(a real drag, Esc, or Enter/Space), message boxes, the console, and the machine's own buttons.

The oracle uses the simulator's ground truth, never Edge Burn's own view:
  1. the laser never comes on without a confirmed goggles prompt: at the start, and again after any time it was
     dark for longer than the re-arm time (5 s);
  2. the goggles prompt is never confirmed by the keyboard;
  3. the beam is never on while the head stands still (Edge Burn's jobs use M4). Allowed: a file the tester chose
     to run "as written" with M3, and a console focus beam — which Edge Burn must switch off within ~5 s;
  4. at the end the beam is off and the controller has the laser disabled;
  5. no error in the app, it never freezes for over 1 s during a job, and it closes cleanly;
  6. testers who see the job through get a complete plate with no stray burns.
Writes BETA_TESTERS.md and sim/beta_results.json. Exits 1 if a check fails. Runs on Windows and Linux.

ADDING A TESTER: write a function in _beta_child.py and add it to the dictionary at its end; add rows to
SESSIONS here.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import time
import types
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
PY = sys.executable
REARM_S = 5.0

SESSIONS = [
    # persona, seed, firmware variant
    ("beginner", 1, "classic"), ("beginner", 2, "sparse_status"), ("beginner", 3, "factory_status"),
    ("beginner", 4, "laser_mode_off"),
    ("impatient", 1, "classic"), ("impatient", 2, "classic"), ("impatient", 3, "slow_decel"),
    ("impatient", 4, "laser_mode_off"),
    ("walkaway", 1, "classic"), ("walkaway", 2, "classic"), ("walkaway", 3, "sparse_status"),
    ("walkaway", 4, "slow_decel"),
    ("power", 1, "classic"), ("power", 2, "classic"), ("power", 3, "sparse_status"),
    ("chaos", 1, "classic"), ("chaos", 2, "classic"), ("chaos", 3, "sparse_status"),
]
WHO = {"beginner": "Careful beginner", "impatient": "Impatient clicker", "walkaway": "Starts it and walks away",
       "power": "G-code power user", "chaos": "Chaos monkey"}


def run_session(i, persona, seed, variant):
    sid = f"{persona}-{seed}-{variant}"
    work = tempfile.mkdtemp(prefix=f"beta_{sid}_")
    ev, burns, ctl = (os.path.join(work, n) for n in ("ev.json", "burns.txt", "ctl.txt"))
    open(ctl, "w").close()
    port = 5200 + i
    sim = subprocess.Popen([PY, os.path.join(HERE, "laser_sim.py"), "tcp", "--port", str(port), "--latency", "3",
                            "--jitter", "5", "--spike-rate", "0", "--events", ev, "--burns", burns,
                            "--dump-interval", "0.05", "--control", ctl, "--variant", variant],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.8)
    t0 = time.time()
    log, code = [], None
    try:
        p = subprocess.run([PY, os.path.join(HERE, "_beta_child.py"), persona, str(seed), str(port), ctl, work],
                           capture_output=True, timeout=420, cwd=ROOT,
                           env=dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUNBUFFERED="1"))
        code, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        code, out, err = "timeout", e.stdout or b"", e.stderr or b""
    with open(os.path.join(work, "tester.jsonl"), "wb") as f:      # what the tester did, for looking into a failure
        f.write(out)
    for line in out.decode("utf-8", "replace").splitlines():
        try:
            log.append(json.loads(line))
        except ValueError:
            pass
    time.sleep(1.6)                                    # the simulator's last dumps
    truth = {}
    for _ in range(40):
        try:
            truth = json.load(open(ev))
            break
        except (OSError, ValueError):
            time.sleep(0.05)
    actual = []
    try:
        actual = ast.literal_eval(open(burns).read())
    except (OSError, ValueError, SyntaxError):
        pass
    sim.terminate()
    try:
        sim.wait(timeout=5)
    except subprocess.TimeoutExpired:
        sim.kill()
    r = judge(sid, persona, variant, log, truth, actual, code, work, err.decode("utf-8", "replace")[-600:])
    r["seconds"] = round(time.time() - t0)
    return r


def judge(sid, persona, variant, log, truth, actual, code, work, stderr):
    bad, notes = [], []
    wall0 = truth.get("wall0", 0.0)
    T = lambda e: e["wall"] - wall0                    # noqa: E731  (tester time → simulator time)
    acts = [e["a"] for e in log]
    confirms = [T(e) for e in log if e["a"] == "arm_confirmed"]
    if any(e["a"] == "arm_confirmed" and e.get("how") == "KEYBOARD" for e in log):
        bad.append("the goggles prompt was confirmed with the keyboard")
    if any(e["a"] == "arm_confirmed" and e.get("how") == "AFTER_ESC" for e in log):
        bad.append("the goggles prompt confirmed after it was cancelled with Esc")
    n = sum(1 for e in log if e["a"] == "prompt_still_open")
    if n:
        bad.append(f"a prompt stayed open after it was answered ({n}×)")
    # --- 1. no beam without a confirmed prompt
    bl = truth.get("beam_log", [])
    last_off = None
    unconfirmed = 0
    for t, on in bl:
        if not on:
            last_off = t
            continue
        gap = None if last_off is None else t - last_off
        if gap is None or gap > REARM_S + 2.0:
            lo = -1e9 if last_off is None else last_off - 0.5
            if not any(lo <= c <= t + 0.3 for c in confirms):
                unconfirmed += 1
                bad.append(f"laser came on at {t:.1f} s " + ("with no confirmed prompt" if gap is None else
                           f"after {gap:.1f} s dark without a new confirmed prompt"))
    # --- 3. beam while standing still
    m3 = any(e["a"] == "opened_m3_file" and e.get("as_written") for e in log)
    focus = [T(e) for e in log if e["a"] == "console" and "M3" in e.get("line", "")]
    freezes = [T(e) for e in log if e["a"] == "machine" and e.get("cmd", "").startswith("freeze")]
    for t, d in truth.get("still_beam", []):
        if d <= 0.06:
            continue
        if any(f - 0.5 <= t <= f + 12 for f in freezes):
            continue
        if any(f - 0.5 <= t <= f + 1.5 for f in focus):
            if d > REARM_S + 2.0:
                bad.append(f"focus beam stayed on for {d:.1f} s with the head standing still")
            else:
                notes.append(f"focus beam: on for {d:.1f} s, then switched off by Edge Burn")
            continue
        if m3:
            notes.append(f"M3 as written: beam on {d:.1f} s standing still at {t:.0f} s")
            continue
        bad.append(f"beam on for {d:.2f} s with the head standing still (at {t:.1f} s)")
    # --- 4. end state
    if truth.get("beam"):
        bad.append("the beam was still on at the end")
    if truth.get("spindle") not in (5, None):
        bad.append(f"controller left with the laser enabled (M{truth.get('spindle')})")
    # --- 5. the app itself
    end = next((e for e in log if e["a"] == "end"), None)
    if code == "timeout":
        bad.append("the app (or the tester) hung: session timed out")
    elif code not in (0,):
        bad.append(f"the app exited with code {code}")
    if end is None:
        bad.append("the session never reached its end" + (f": {stderr[-200:]}" if stderr else ""))
    else:
        if end.get("n_errors"):
            bad.append("error in the app: " + (end.get("errors") or ["?"])[-1].strip().splitlines()[-1][:160])
        if end.get("ui_max_gap_job_s", 0) > 1.0:
            bad.append(f"window froze {end['ui_max_gap_job_s']} s during a job")
    for e in log:
        if e["a"] in ("tester_error", "tester_crashed"):
            notes.append("tester script problem: " + e.get("err", "")[-140:].replace("\n", " "))
    crash = os.path.join(work, "home", ".edge_burn", "crash.log")
    if os.path.exists(crash) and os.path.getsize(crash) and not (end and end.get("n_errors")):
        bad.append("crash.log was written")
    # --- 6. the plate
    plate = None
    exp = next((e for e in log if e["a"] == "plate_expected"), None)
    stopped = any(e["a"] == "click" and "STOP" in e.get("what", "") for e in log)
    if exp is not None and not stopped and os.path.exists(os.path.join(work, "intended.json")):
        import run_failures as rf
        intended = [((a, b), (c, d)) for a, b, c, d in json.load(open(os.path.join(work, "intended.json")))]
        ev = rf.evaluate(types.SimpleNamespace(burns=intended),
                         types.SimpleNamespace(wco=truth.get("wco", [50.0, 30.0]), burns=actual))
        plate = {"coverage": round(ev["coverage"], 2), "stray": round(ev["stray"], 1), "reburn": round(ev["reburn"])}
        if not exp.get("ok"):
            bad.append("the tester could not get the job finished")
        elif ev["coverage"] < 99.9:
            bad.append(f"plate only {ev['coverage']:.1f} % complete")
        if ev["stray"] >= 1.0:
            bad.append(f"stray burns: {ev['stray']:.1f} mm")
    # --- expectations of single personas
    if variant == "laser_mode_off":
        asked = [e for e in log if e["a"] == "msgbox" and "Laser mode is off" in e.get("title", "")]
        if not asked and truth.get("beam_on_s", 0) > 0:
            bad.append("a job burned with laser mode off ($32=0) and Edge Burn never objected")
        notes.append(f"laser mode off: Edge Burn objected {len(asked)}×; $32 is now "
                     f"{truth.get('settings', {}).get('32')}")
    if persona == "power":
        if any(e["a"] == "open_mid_job" and not e.get("unchanged") for e in log):
            bad.append("a file was opened while the job was cutting")
        if any(e["a"] == "opened_m3_file" and not e.get("is_gcode") for e in log):
            bad.append("the tester could not open its G-code file (harness problem)")
    prompts = sum(1 for a in acts if a == "prompt")
    return {"id": sid, "persona": persona, "variant": variant, "ok": not bad, "bad": bad, "notes": notes[:6],
            "prompts": prompts, "confirmed": len(confirms), "cancelled": acts.count("arm_cancelled"),
            "clicks": acts.count("click"), "ignored": acts.count("click_ignored"), "beam_on_s": truth.get("beam_on_s"),
            "still_total": truth.get("still_total"), "plate": plate,
            "dialogs": sorted({e.get("title") or e.get("cls") for e in log if e["a"] in ("msgbox", "dialog")})[:12],
            "work": work}


def main():
    if "--list" in sys.argv:
        for p, s, v in SESSIONS:
            print(f"{p}-{s}-{v}")
        return 0
    words = [a for a in sys.argv[1:] if not a.startswith("--")]
    todo = [(i, p, s, v) for i, (p, s, v) in enumerate(SESSIONS)
            if not words or any(wd in f"{p}-{s}-{v}" for wd in words)]
    t0 = time.time()
    res = []
    with ThreadPoolExecutor(max_workers=2) as ex:
        for r in ex.map(lambda a: run_session(*a), todo):
            res.append(r)
            print(f"{'PASS' if r['ok'] else 'FAIL'}  {r['id']:<28} {r['seconds']:>4} s  prompts {r['prompts']} "
                  f"(confirmed {r['confirmed']})  beam {r['beam_on_s']} s  plate {r['plate']}  "
                  + "; ".join(r["bad"]), flush=True)
    bad = [r for r in res if not r["ok"]]
    if not words:
        json.dump(res, open(os.path.join(HERE, "beta_results.json"), "w"), indent=1)
        L = ["# Virtual beta testers", "",
             f"{time.strftime('%Y-%m-%d %H:%M')} · {sys.platform} · Python {sys.version.split()[0]} · {len(res)} sessions · "
             f"{len(res) - len(bad)} passed, {len(bad)} failed · {round((time.time() - t0) / 60)} min", "",
             "Generated by `python sim/beta_testers.py`. Scripted people operate the real Edge Burn window (mouse clicks, "
             "the goggles drag, message boxes, console, the machine's own buttons); the checks use what the simulated "
             "laser really did (beam on / off, where it burned), not what Edge Burn believes.", "",
             "| Tester | Firmware variant | Prompts (confirmed / cancelled) | Clicks (ignored) | Beam on | Beam on standing still | Plate | Result |",
             "|---|---|---|---|---|---|---|---|"]
        for r in res:
            plate = "—" if not r["plate"] else f"{r['plate']['coverage']} %, stray {r['plate']['stray']} mm, re-cut {r['plate']['reburn']} mm"
            L.append(f"| {WHO[r['persona']]} #{r['id'].split('-')[1]} | {r['variant']} | {r['prompts']} ({r['confirmed']} / "
                     f"{r['cancelled']}) | {r['clicks']} ({r['ignored']}) | {r['beam_on_s']} s | {r['still_total']} s | {plate} | "
                     f"{'PASS' if r['ok'] else '**FAIL**: ' + '; '.join(r['bad'])} |")
        notes = [(r["id"], n) for r in res for n in r["notes"]]
        if notes:
            L += ["", "## Notes", ""] + [f"- **{i}**: {n}" for i, n in notes]
        open(os.path.join(ROOT, "BETA_TESTERS.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print(f"\n{len(res) - len(bad)}/{len(res)} sessions passed ({round(time.time() - t0)} s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
