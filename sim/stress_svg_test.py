"""Huge and hostile files against the real Edge Burn window: the Files tab's preview cards, opening them in
the editor, and — the safety part — browsing and opening them while a job is cutting.

    python sim/stress_svg_test.py [--scale 1.0] [--folder DIR] [--quick]

--scale shrinks the generated files (0.05 for a quick run). Writes STRESS_TEST.md and
sim/stress_results.json. Exits 1 if an expectation fails:
  preview card   finished within 120 s, the window never froze for more than 2 s (1–2 s is reported as WARN:
                 previews run only while the laser is off; moving them to their own process is planned),
                 peak memory under 2.5 GB
  open           opened, or refused with a clear message; never a crash; peak memory under 4 GB
  during a job   the job finishes, no watchdog trip, no freeze over 1 s, controller never starved > 0.5 s,
                 opening a file is refused with an explanation, held-back previews are made after the job
"""
from __future__ import annotations

import json
import os
import pathlib
import resource
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import make_huge_svgs                                                   # noqa: E402

PY = sys.executable
MEM_CAP = 6 << 30            # address-space cap per child, so a runaway can't take the whole test machine down


def _cap():
    resource.setrlimit(resource.RLIMIT_AS, (MEM_CAP, MEM_CAP))


def child(args, env=None, timeout=900):
    e = dict(os.environ, QT_QPA_PLATFORM="offscreen", EB_TEST_HOME=tempfile.mkdtemp(), **(env or {}))
    t0 = time.monotonic()
    try:
        p = subprocess.run([PY, str(HERE / "_stress_child.py")] + args, capture_output=True, env=e,
                           timeout=timeout, preexec_fn=_cap, cwd=str(ROOT))
        out, code = p.stdout, p.returncode
    except subprocess.TimeoutExpired as x:
        out, code = x.stdout or b"", "timeout"
    phases = {}
    for line in out.decode(errors="replace").splitlines():
        try:
            d = json.loads(line)
            phases[d.pop("phase")] = d
        except ValueError:
            pass
    return phases, code, round(time.monotonic() - t0, 1)


def peak(ph):
    return max((d.get("rss_peak_mb", 0) for d in ph.values()), default=0)


def main():
    scale = float(sys.argv[sys.argv.index("--scale") + 1]) if "--scale" in sys.argv else 1.0
    folder = sys.argv[sys.argv.index("--folder") + 1] if "--folder" in sys.argv else \
        os.path.join(tempfile.gettempdir(), f"edgeburn_huge_{scale:g}")
    if not os.path.isdir(folder) or len(os.listdir(folder)) < len(make_huge_svgs.FILES):
        print(f"generating files in {folder} …", flush=True)
        make_huge_svgs.make(folder, scale)
    files = sorted(make_huge_svgs.FILES)
    results = {"scale": scale, "preview": [], "open": [], "job": []}
    fails = []

    def check(ok, what):
        if not ok:
            fails.append(what)
        return ok

    # ------------------------------------------------------------ 1. preview cards, one file at a time
    for f in files:
        path = os.path.join(folder, f)
        ph, code, wall = child(["preview", path], {"EB_PREVIEW_TIMEOUT": "300"}, timeout=420)
        p = ph.get("preview", {})
        r = {"file": f, "mb": round(os.path.getsize(path) / 1e6, 1), "done": p.get("done"), "s": p.get("seconds"),
             "result": "preview" if p.get("parsed") else (p.get("error") or f"exit {code}"),
             "ui_max_gap_s": p.get("ui_max_gap_s"), "peak_mb": peak(ph)}
        gap = p.get("ui_max_gap_s") or 99
        r["warn"] = 1.0 < gap <= 2.0            # idle only (previews never run while the laser may be on)
        r["ok"] = check(bool(p.get("done")) and (p.get("seconds") or 999) <= 120 and gap <= 2.0
                        and r["peak_mb"] < 2500, f"preview {f}")
        results["preview"].append(r)
        print(f"{('WARN' if r['warn'] else 'PASS') if r['ok'] else 'FAIL'} preview {f:<26} {r['s']}s gap {r['ui_max_gap_s']}s {r['peak_mb']}MB "
              f"{str(r['result'])[:60]}", flush=True)

    # ------------------------------------------------------------ 2. open in the editor
    for f in files:
        path = os.path.join(folder, f)
        ph, code, wall = child(["open", path], timeout=900)
        o = ph.get("open", {})
        r = {"file": f, "open_s": o.get("seconds"), "shapes": o.get("shapes"), "points": o.get("points"),
             "result": "opened" if o.get("parsed") else (o.get("error") or f"exit {code}"),
             "draw_s": ph.get("draw", {}).get("seconds"), "zoom_s": ph.get("zoom_redraw", {}).get("seconds"),
             "compile_s": ph.get("compile", {}).get("seconds"), "gcode_lines": ph.get("compile", {}).get("gcode_lines"),
             "preview_s": ph.get("preview_mode", {}).get("seconds"), "peak_mb": peak(ph), "exit": code}
        clean = "end" in ph and code == 0
        refused_ok = not o.get("parsed") and bool(o.get("dialogs"))
        r["ok"] = check(clean and (o.get("parsed") or refused_ok) and r["peak_mb"] < 4000, f"open {f}")
        results["open"].append(r)
        print(f"{'PASS' if r['ok'] else 'FAIL'} open    {f:<26} {r['open_s']}s draw {r['draw_s']} zoom {r['zoom_s']} "
              f"{r['peak_mb']}MB {str(r['result'])[:60]}", flush=True)

    # ------------------------------------------------------------ 3. during a job
    big_design = os.path.join(tempfile.gettempdir(), "edgeburn_10k_shapes")
    if not os.path.exists(os.path.join(big_design, "paths_200k.svg")):
        make_huge_svgs.make(big_design, 0.05)
    empty = tempfile.mkdtemp()
    cases = [
        ("test plate, browsing the huge folder mid-cut", {}, folder, ""),
        ("10,000-shape design cutting", {"EB_JOB_FILE": os.path.join(big_design, "paths_200k.svg"),
                                          "EB_EXPLORER_DIR": empty, "EB_JOB_TIMEOUT": "25", "EB_JOB_STOP_AFTER": "1"},
         "", ""),
        ("test plate, operator opens a huge file mid-cut", {"EB_TRY_OPEN": os.path.join(folder, "paths_200k.svg"),
                                                             "EB_EXPLORER_DIR": empty}, "", ""),
    ]
    for i, (title, env, browse, _) in enumerate(cases):
        tmp = tempfile.mkdtemp()
        ev, burns = os.path.join(tmp, "ev.json"), os.path.join(tmp, "burns.txt")
        port = 4700 + i
        sim = subprocess.Popen([PY, str(HERE / "laser_sim.py"), "tcp", "--port", str(port), "--latency", "4",
                                "--jitter", "6", "--spike-rate", "0", "--events", ev, "--burns", burns],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.7)
        args = ["job", ev, burns, str(port)] + ([browse] if browse else [])
        ph, code, wall = child(args, env, timeout=600)
        try:
            st = json.load(open(ev))
        except (OSError, ValueError):
            st = {}
        sim.terminate()
        je = ph.get("job_end", {})
        starves = st.get("starves", [])
        r = {"case": title, "finished": je.get("finished"), "job_s": je.get("seconds"),
             "watchdog_tripped": je.get("watchdog_tripped"), "ui_max_gap_s": je.get("ui_max_gap_s"),
             "starve_max_s": max((g for _, g in starves), default=0), "starve_total_s": round(sum(g for _, g in starves), 2),
             "burns": st.get("burns"), "peak_mb": peak(ph)}
        ok = (not je.get("watchdog_tripped")) and (je.get("ui_max_gap_s") or 99) <= 1.0 and r["starve_max_s"] <= 0.5
        if "EB_JOB_STOP_AFTER" not in env:
            ok = ok and bool(je.get("finished"))
        if browse:
            a = ph.get("after_job_previews", {})
            r["previews_held_during_job"] = ph.get("browsing", {}).get("deferred")
            r["previews_made_after_job"] = a.get("made")
            ok = ok and (a.get("made") or 0) >= 1
        if "EB_TRY_OPEN" in env:
            t = ph.get("try_open", {})
            r["open_refused"] = t.get("refused")
            r["open_message"] = t.get("message")
            ok = ok and bool(t.get("refused")) and "waits until the job" in (t.get("message") or "")
        r["ok"] = check(ok, f"job: {title}")
        results["job"].append(r)
        print(f"{'PASS' if r['ok'] else 'FAIL'} job     {title}: {json.dumps({k: v for k, v in r.items() if k not in ('case', 'ok')})}",
              flush=True)

    json.dump(results, open(HERE / "stress_results.json", "w"), indent=1)
    write_report(results, fails, folder)
    print(f"\n{'all passed' if not fails else 'FAILED: ' + ', '.join(fails)}")
    return 1 if fails else 0


def write_report(R, fails, folder):
    L = ["# Stress test: huge and hostile files", "",
         f"{time.strftime('%Y-%m-%d %H:%M')} · {sys.platform} · file scale {R['scale']:g} · "
         f"{'all checks passed' if not fails else str(len(fails)) + ' failed'}", "",
         "Generated by `python sim/stress_svg_test.py` with the files from `sim/make_huge_svgs.py`. "
         "The real Edge Burn window runs offscreen; *UI freeze* is the longest time the window (and with it the "
         "streamer and the watchdog heartbeat) didn't respond. Previews are paused while the laser may be on, so "
         "a preview freeze can't stop a job; 1–2 s while idle is marked WARN.", "",
         "## Files", "", "| File | Size | What it attacks |", "|---|---|---|"]
    for f in sorted(make_huge_svgs.FILES):
        L.append(f"| {f} | {os.path.getsize(os.path.join(folder, f)) / 1e6:.1f} MB | {make_huge_svgs.FILES[f]} |")
    L += ["", "## Preview cards (Files tab)", "", "| File | Result | Time | UI freeze | Peak memory | |", "|---|---|---|---|---|---|"]
    for r in R["preview"]:
        verdict = ("WARN: window froze 1–2 s (idle)" if r.get("warn") else "PASS") if r["ok"] else "**FAIL**"
        L.append(f"| {r['file']} | {str(r['result'])[:90]} | {r['s']} s | {r['ui_max_gap_s']} s | {r['peak_mb']} MB | "
                 f"{verdict} |")
    L += ["", "## Opening in the editor", "",
          "| File | Result | Open | First draw | Zoom redraw | Compile | Peak memory | |", "|---|---|---|---|---|---|---|---|"]
    for r in R["open"]:
        res = r["result"] if r["result"] != "opened" else f"opened: {r['shapes']:,} shapes, {r['points']:,} points"
        L.append(f"| {r['file']} | {str(res)[:110]} | {r['open_s']} s | {r['draw_s'] or '—'} s | {r['zoom_s'] or '—'} s | "
                 f"{r['compile_s'] or '—'} s | {r['peak_mb']} MB | {'PASS' if r['ok'] else '**FAIL**'} |")
    L += ["", "## While a job is cutting", "", "| Case | Result | |", "|---|---|---|"]
    for r in R["job"]:
        bits = [f"job {'finished' if r['finished'] else 'ran'} ({r['job_s']} s)",
                f"watchdog {'TRIPPED' if r['watchdog_tripped'] else 'quiet'}",
                f"longest UI freeze {r['ui_max_gap_s']} s",
                f"controller starved {r['starve_total_s']} s in total (longest {r['starve_max_s']} s)",
                f"peak {r['peak_mb']} MB"]
        if "previews_made_after_job" in r:
            bits.append(f"{r['previews_held_during_job']} previews held back, {r['previews_made_after_job']} made after the job")
        if "open_refused" in r:
            bits.append("open refused with a message" if r["open_refused"] else "file OPENED mid-cut")
        L.append(f"| {r['case']} | {'; '.join(bits)} | {'PASS' if r['ok'] else '**FAIL**'} |")
    (ROOT / "STRESS_TEST.md").write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    sys.exit(main())
