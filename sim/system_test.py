"""Full system test: every test suite, the auto-order regression, the crash matrix, the huge-file stress test
and (optionally) the benchmark, with one summary report.

    python sim/system_test.py                  everything except the benchmark (~30 min on a 2-core machine)
    python sim/system_test.py --bench          … and the benchmark
    python sim/system_test.py --quick          small stress files, skip the slowest parts (~15 min)
    python sim/system_test.py crash stress     only the parts whose name contains one of these words

Writes SYSTEM_TEST.md. Exits 1 if any part fails. Linux (the USB parts need pseudo-terminals); the Windows UI
test runs separately on Windows (sim/ui_test.py).
"""
from __future__ import annotations

import os
import pathlib
import re
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
PY = sys.executable
QUICK = "--quick" in sys.argv


def checks(out: str):
    m = re.findall(r"(\d+)\s*(?:/\s*\d+\s*)?checks? passed", out)
    return int(m[-1]) if m else None


# (name, command, timeout s, how to judge: returns (ok, summary))
def judge_checks(code, out):
    n = checks(out)
    return code == 0 and n is not None, f"{n} checks passed" if n is not None else "no result line"


PART_START = [0.0]


def judge_ui(code, out):
    fresh = ROOT / "ui_test_out" / "UI_TEST.md"           # written by this run (the root copy is the committed one)
    if not fresh.exists() or fresh.stat().st_mtime < PART_START[0]:
        return False, "the UI test wrote no report in this run"
    txt = fresh.read_text()
    (ROOT / "UI_TEST.md").write_text(txt)                  # keep the committed copy current
    m = re.search(r"(\d+)/(\d+) checks passed", txt)
    return bool(m and m.group(1) == m.group(2)), m.group(0) if m else "no result line"


def judge_e2e(code, out):
    fin = "finished: True" in out
    m = re.search(r"coverage ([\d.]+)%\s+stray ([\d.]+) mm", out)
    ok = fin and m and float(m.group(1)) >= 99.9 and float(m.group(2)) == 0.0
    return bool(ok), (f"plate coverage {m.group(1)} %, stray {m.group(2)} mm" if m else "did not finish")


def _sim_table(txt):
    return [ln for ln in txt.splitlines() if ln.startswith("| ") and "Scenario" not in ln]


try:                                    # the committed failure-simulation results are the baseline
    _SIM_BASE = _sim_table(subprocess.run(["git", "show", "HEAD:SIMULATION.md"], capture_output=True,
                                          cwd=str(ROOT), text=True).stdout)
except OSError:
    _SIM_BASE = []


def judge_failures(code, out):
    now = _sim_table((ROOT / "SIMULATION.md").read_text()) if (ROOT / "SIMULATION.md").exists() else []
    if not _SIM_BASE:
        return code == 0 and bool(now), f"{len(now)} scenarios (no committed baseline to compare)"
    changed = [b.split("|")[1].strip() for b, n in zip(_SIM_BASE, now) if b != n] + \
        (["row count"] if len(now) != len(_SIM_BASE) else [])
    return code == 0 and not changed, (f"{len(now)} scenarios, results identical to the committed baseline"
                                       if not changed else "CHANGED: " + "; ".join(changed))


def judge_tail(code, out):
    last = [ln for ln in out.strip().splitlines() if ln.strip()][-1:] or ["(no output)"]
    return code == 0, last[0][:160]


PARTS = [
    ("suite: themes", ["theme_test.py"], 300, judge_checks),
    ("suite: layers & right-click menus", ["layers_menu_test.py"], 600, judge_checks),
    ("suite: G-code stream view", ["stream_view_test.py"], 300, judge_checks),
    ("suite: laser-on prompt (goggles)", ["arm_dialog_test.py"], 300, judge_checks),
    ("suite: LaserGRBL extras", ["extras_test.py"], 600, judge_checks),
    ("suite: open G-code files", ["gcode_open_test.py"], 600, judge_checks),
    ("suite: custom buttons", ["custom_buttons_test.py"], 300, judge_checks),
    ("suite: preview cards (cache + worker process)", ["preview_cache_test.py"], 300, judge_checks),
    ("suite: laser re-arm (no laser without the prompt)", ["rearm_test.py"], 900, judge_checks),
    ("suite: run from position", ["run_from_test.py"], 600, judge_checks),
    ("suite: laser safety & watchdogs", ["laser_safety_test.py"], 900, judge_checks),
    ("suite: UI walkthrough", ["ui_test.py"], 900, judge_ui),
    ("end-to-end: WiFi drop and resume", ["e2e_wifi_test.py"], 600, judge_e2e),
    ("simulation: 17 failure scenarios", ["run_failures.py"], 1800, judge_failures),
    ("regression: auto order = original", ["order_equiv_test.py"], 1200, judge_checks),
    ("crash matrix", ["crash_matrix_test.py"], 3600, judge_tail),
    ("stress: huge files", ["stress_svg_test.py"] + (["--scale", "0.05"] if QUICK else []), 7200, judge_tail),
    ("benchmark", ["benchmark.py"] + (["--quick"] if QUICK else []), 3600, lambda c, o: (c == 0, "see BENCHMARK.md")),
]


def main():
    words = [a for a in sys.argv[1:] if not a.startswith("--")]
    todo = [p for p in PARTS if (not words or any(w in p[0] for w in words))
            and (p[0] != "benchmark" or "--bench" in sys.argv or "bench" in words)]
    rows = []
    t_all = time.monotonic()
    for name, cmd, timeout, judge in todo:
        subprocess.run(["pkill", "-f", "tcp_sim_server"], capture_output=True)
        t = time.monotonic()
        PART_START[0] = time.time()
        try:
            p = subprocess.run([PY, str(HERE / cmd[0])] + cmd[1:], capture_output=True, timeout=timeout, cwd=str(ROOT),
                               env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
            code, out = p.returncode, p.stdout.decode(errors="replace") + p.stderr.decode(errors="replace")[-3000:]
        except subprocess.TimeoutExpired as e:
            code, out = "timeout", (e.stdout or b"").decode(errors="replace")
        ok, summary = judge(code, out) if code != "timeout" else (False, f"timed out after {timeout} s")
        rows.append((name, ok, summary, round(time.monotonic() - t)))
        print(f"{'PASS' if ok else 'FAIL'}  {name:<40} {round(time.monotonic() - t):>5} s  {summary}", flush=True)
        (HERE / "logs").mkdir(exist_ok=True)
        (HERE / "logs" / (re.sub(r"\W+", "_", name).strip("_") + ".log")).write_text(out)
    passed = sum(ok for _, ok, _, _ in rows)
    L = ["# System test", "",
         f"{time.strftime('%Y-%m-%d %H:%M')} · {sys.platform} · Python {sys.version.split()[0]} · "
         f"{passed}/{len(rows)} parts passed · {round((time.monotonic() - t_all) / 60)} min", "",
         "Generated by `python sim/system_test.py`. Everything runs against the simulated laser; detailed reports: "
         "[CRASH_MATRIX.md](CRASH_MATRIX.md), [STRESS_TEST.md](STRESS_TEST.md), [BENCHMARK.md](BENCHMARK.md), "
         "[SIMULATION.md](SIMULATION.md), [UI_TEST.md](UI_TEST.md); full output of each part in `sim/logs/`.", "",
         "| Part | Result | Time | |", "|---|---|---|---|"]
    for name, ok, summary, secs in rows:
        L.append(f"| {name} | {summary} | {secs} s | {'PASS' if ok else '**FAIL**'} |")
    if not words:
        (ROOT / "SYSTEM_TEST.md").write_text("\n".join(L) + "\n")
    print(f"\n{passed}/{len(rows)} parts passed")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
