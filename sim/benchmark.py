"""Edge Burn benchmark: how fast each part is, and where the limits are.

    python sim/benchmark.py [--quick]

Writes BENCHMARK.md and sim/benchmark_results.json (the previous run's numbers are shown next to the new
ones, so a slowdown after a change stands out). Nothing here can fail: it measures.

1. Pipeline: SVG import, repair, auto order, kerf, G-code generation, for designs of 100 … 10,000 shapes
2. Curves and G-code files: flattening speed, G-code import speed
3. Streaming (simulated time): the streamer's own CPU cost per line, and the line rate it reaches over USB and
   WiFi against the rate the machine needs for short segments — where dense curves starve the controller
4. Window: startup, canvas redraws with growing designs, live preview frames, memory
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import random
import resource
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QUICK = "--quick" in sys.argv
R: dict = {}


def timed(fn, *a, repeat=1, **k):
    best, out = 1e9, None
    for _ in range(repeat):
        t = time.perf_counter()
        out = fn(*a, **k)
        best = min(best, time.perf_counter() - t)
    return best, out


# ================================================================ 1. pipeline
def design_svg(path, n, curves=0.3, seed=1):
    rnd = random.Random(seed)
    side = max(60.0, math.sqrt(n) * 9)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{side:.0f}mm" height="{side:.0f}mm" '
             f'viewBox="0 0 {side:.0f} {side:.0f}">']
    for i in range(n):
        x, y = rnd.uniform(5, side - 12), rnd.uniform(5, side - 12)
        if rnd.random() < curves:
            parts.append(f'<circle cx="{x + 3:.2f}" cy="{y + 3:.2f}" r="{rnd.uniform(1, 3):.2f}" fill="none" stroke="#000"/>')
        else:
            s = rnd.uniform(2, 6)
            parts.append(f'<path d="M{x:.2f} {y:.2f}h{s:.2f}v{s:.2f}h-{s:.2f}z" fill="none" stroke="#000"/>')
    parts.append("</svg>")
    pathlib.Path(path).write_text("\n".join(parts))


def bench_pipeline():
    from edgeburn.svg_import import import_svg
    from edgeburn.model import repair, auto_order, Preset
    from edgeburn.gcode import compile_job
    P = {"Cut": Preset("Cut", mode="line", speed=1500, priority=40),
         "Kerf": Preset("Kerf", mode="line", speed=1500, kerf=0.15, priority=40),
         "Engrave": Preset("Engrave", mode="fill", speed=3000, interval=0.3, priority=10)}
    rows = []
    for n in ((100, 1000) if QUICK else (100, 1000, 10000)):
        f = os.path.join(tempfile.gettempdir(), f"eb_bench_{n}.svg")
        design_svg(f, n)
        t_imp, (shapes, _, _) = timed(import_svg, f)
        t_rep, (shapes2, _) = timed(repair, shapes, 0.5)
        for s in shapes2:
            s.preset = "Cut"
        t_ord, ordered = timed(auto_order, shapes2, P)
        t_gc, job = timed(compile_job, ordered, P, 1000, 6000)
        for s in ordered:
            s.preset = "Kerf"
        t_kerf, jk = timed(compile_job, ordered, P, 1000, 6000)
        for s in ordered[: max(1, n // 10)]:
            s.preset = "Engrave"
        t_fill, jf = timed(compile_job, ordered, P, 1000, 6000)
        t_prog, prog = timed(job.program)
        pts = sum(len(pl) for s in shapes for pl in s.polys)
        rows.append({"shapes": n, "points": pts, "import_s": round(t_imp, 3), "repair_s": round(t_rep, 3),
                     "order_s": round(t_ord, 3), "gcode_s": round(t_gc, 3), "gcode_kerf_s": round(t_kerf, 3),
                     "gcode_fill10pct_s": round(t_fill, 3), "program_s": round(t_prog, 3), "lines": len(job.lines),
                     "lines_per_s": int(len(job.lines) / max(t_gc, 1e-9))})
        print("pipeline", rows[-1], flush=True)
    R["pipeline"] = rows


# ================================================================ 2. curves + G-code import
def bench_curves_gcode():
    from svgelements import Path
    from edgeburn.svg_import import _adaptive, _point_fn
    rnd = random.Random(2)
    segs = []
    for i in range(300 if QUICK else 2000):
        d = "M0 0 " + ("C%.1f %.1f %.1f %.1f %.1f %.1f" % tuple(rnd.uniform(-200, 200) for _ in range(6)) if i % 2
                       else "A%.1f %.1f 0 1 1 %.1f %.1f" % (rnd.uniform(20, 400), rnd.uniform(20, 400),
                                                           rnd.uniform(-300, 300), rnd.uniform(-300, 300)))
        segs += [s for s in Path(d) if type(s).__name__ in ("CubicBezier", "Arc")]
    t, outs = timed(lambda: [_adaptive(s) for s in segs])
    npts = sum(len(o) for o in outs)
    t_slow, _ = timed(lambda: [s.point(k / 50) for s in segs[:200] for k in range(51)])
    t_fast, _ = timed(lambda: [f(k / 50) for f in [_point_fn(s) for s in segs[:200]] for k in range(51)])
    R["curves"] = {"segments": len(segs), "points": npts, "flatten_s": round(t, 3),
                   "points_per_s": int(npts / max(t, 1e-9)),
                   "eval_speedup_vs_svgelements": round(t_slow / max(t_fast, 1e-9), 1)}
    print("curves", R["curves"], flush=True)
    from edgeburn.gcode_import import load_gcode
    f = os.path.join(tempfile.gettempdir(), "eb_bench.nc")
    n = 50_000 if QUICK else 300_000
    with open(f, "w") as fh:
        fh.write("G21 G90\nM4 S0\n")
        for i in range(n):
            row, col = divmod(i, 2000)
            fh.write(f"G1 X{(col if row % 2 == 0 else 1999 - col) * 0.1:.2f} Y{row * 0.1:.2f} S{(i * 37) % 1000} F6000\n")
        fh.write("M5\n")
    t, imp = timed(load_gcode, f)
    R["gcode_import"] = {"lines": n, "seconds": round(t, 2), "lines_per_s": int(n / t)}
    print("gcode import", R["gcode_import"], flush=True)


# ================================================================ 3. streaming
def stream_run(link_kind, seg_mm, feed, seconds=8.0):
    from sim_grbl import SimGrbl, Link
    from edgeburn.protocol import Streamer
    from edgeburn.model import Shape, Preset
    from edgeburn.gcode import compile_job
    n = max(20, int(seconds * feed / 60 / seg_mm))
    pl, x, y, d = [], 10.0, 10.0, 1
    per_row = max(2, int(80 / seg_mm))
    for i in range(n + 1):
        pl.append((x, y))
        if (i + 1) % per_row == 0:
            y += seg_mm
            d = -d
        else:
            x += seg_mm * d
    cj = compile_job([Shape("zig", [pl], "Cut")], {"Cut": Preset("Cut", mode="line", power=50, speed=feed)},
                     1000, 6000)
    job = cj.program()
    est = cj.timeline[-1][6] if cj.timeline else n * seg_mm / feed * 60     # burn + travel, at the feeds asked
    rng = random.Random(3)
    dev = SimGrbl(homing=False)
    link = Link(link_kind, rng)
    dev.out = link.dev_send
    T = [0.0]
    st = Streamer(link.host_send, lambda: T[0], link_timeout=5.0, failsafe=True)
    st.link_opened(reconnect=False)
    DT = 0.002
    started = None
    nt = 0.0
    wall = time.perf_counter()
    cpu = time.process_time()
    while T[0] < 600:
        link.deliver(T[0], lambda b: dev.receive(b, T[0]), st.feed)
        dev.step(T[0], DT)
        if T[0] >= nt:
            st.tick()
            nt += 0.01
        if started is None and st.reconnect_stage == "ready" and st.flush_stage in ("done", "none") \
                and st.status["state"].startswith("Idle") and T[0] > 0.3:
            st.start(job)
            started = T[0]
        if started is not None and st.job_state == "none" and st.job is None:
            break
        T[0] += DT
    took = T[0] - (started or 0)
    ideal = est
    starves = dev.starves
    return {"link": link_kind, "segment_mm": seg_mm, "feed": feed, "segments": n,
            "needed_lines_per_s": round(feed / 60 / seg_mm), "achieved_lines_per_s": round(n / max(took, 1e-9)),
            "speed_pct": round(100 * ideal / max(took, 1e-9)), "starved_s": round(sum(g for _, g in starves), 2),
            "sim_wall_s": round(time.perf_counter() - wall, 2), "cpu_s": round(time.process_time() - cpu, 2)}


def bench_streaming():
    rows = []
    grid = [(0.1, 6000), (1.0, 6000)] if QUICK else \
        [(s, f) for f in (1500, 6000) for s in (0.05, 0.1, 0.25, 1.0)]
    for link in ("usb", "wifi"):
        for seg, feed in grid:
            r = stream_run(link, seg, feed)
            rows.append(r)
            print("stream", r, flush=True)
    R["streaming"] = rows
    # the streamer's own CPU cost per line (no link limits): feed acks as fast as possible
    from edgeburn.protocol import Streamer, JobProgram
    sent = []
    st = Streamer(lambda b: sent.append(b), lambda: time.monotonic(), link_timeout=1e9, failsafe=False)
    st.link_opened(reconnect=False)
    st.feed(b"\r\nGrbl 1.1h ['$' for help]\r\n")
    st.feed(b"<Idle|MPos:0.000,0.000,0.000|Bf:15,128|FS:0,0>\r\n")
    for _ in range(50):
        st.tick()
    n = 20000 if QUICK else 100000
    lines = [f"G1 X{i % 100 * 0.1:.3f} Y{i // 100 * 0.1:.3f} S500 F3000" for i in range(n)]
    prog = JobProgram(lines, [0] * n, [], "bench")
    t = time.perf_counter()
    st.start(prog)
    acks = 0
    while st.job is not None and acks < n + 50:
        st.feed(b"ok\r\n")
        acks += 1
        if acks % 500 == 0:
            st.feed(b"<Run|MPos:0.000,0.000,0.000|Bf:10,100|FS:3000,500>\r\n")
            st.tick()
    dt = time.perf_counter() - t
    R["streamer_cpu"] = {"lines": n, "seconds": round(dt, 2), "max_lines_per_s": int(acks / max(dt, 1e-9)),
                         "us_per_line": round(dt / max(acks, 1) * 1e6, 1)}
    print("streamer cpu", R["streamer_cpu"], flush=True)


# ================================================================ 4. window
def bench_startup():
    # first, from a small parent: on Linux a forked child's peak-memory counter starts at the parent's size
    t0 = time.perf_counter()
    p = subprocess.run([sys.executable, str(HERE / "_stress_child.py"), "open", str(HERE / "test_plate.svg")],
                       capture_output=True, env=dict(os.environ, EB_TEST_HOME=tempfile.mkdtemp()), timeout=300)
    first = None
    for line in p.stdout.decode().splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d["phase"] == "started" and first is None:
            first = (time.perf_counter() - t0, d["rss_peak_mb"])
    R["startup"] = {"window_ready_s": round(first[0] - 0.5, 2) if first else None,
                    "memory_mb": first[1] if first else None}
    print("startup", R["startup"], flush=True)


def bench_window():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    import edgeburn.canvas as C
    from edgeburn.model import Shape, Preset
    rnd = random.Random(1)
    P = {"Cut": Preset("Cut", mode="line")}
    rows = []
    for n in ((300, 2000) if QUICK else (300, 2000, 10000, 50000)):
        sh = []
        for i in range(n):
            x, y, s = rnd.uniform(0, 390), rnd.uniform(0, 390), rnd.uniform(0.5, 8)
            sh.append(Shape(f"s{i}", [[(x, y), (x + s, y), (x + s, y + s), (x, y + s), (x, y)]], "Cut"))
        cv = C.Canvas()
        cv.resize(1200, 800)
        cv.show()
        app.processEvents()
        t_set, _ = timed(cv.set_shapes, sh, P)
        cv.fit(animate=False)
        app.processEvents()
        cv.viewport().repaint()
        t = time.perf_counter()
        for k in range(10):
            cv.set_laser(k * 7, k * 7)
            cv.viewport().repaint()
        t_head = (time.perf_counter() - t) / 10
        t = time.perf_counter()
        cv.scale(1.25, 1.25)
        cv.viewport().repaint()
        t_zoom = time.perf_counter() - t
        tl = [(1, x0, y0, x1, y1, i * 0.01, i * 0.01 + 0.01, i % n) for i, (x0, y0, x1, y1) in
              enumerate((pl[j][0], pl[j][1], pl[j + 1][0], pl[j + 1][1]) for s in sh[:2000] for pl in s.polys
                        for j in range(len(pl) - 1))]
        cv.sim_load(tl, ["#e3122b"] * n)
        t = time.perf_counter()
        for k in range(10):
            cv.sim_set_time(tl[-1][6] * (k + 1) / 10)
            cv.viewport().repaint()
        t_prev = (time.perf_counter() - t) / 10
        cv.sim_stop()
        rows.append({"shapes": n, "load_s": round(t_set, 3), "head_move_frame_s": round(t_head, 4),
                     "zoom_frame_s": round(t_zoom, 3), "preview_frame_s": round(t_prev, 4),
                     "batched": cv.bulk is not None})
        print("canvas", rows[-1], flush=True)
        cv.deleteLater()
        app.processEvents()
    R["canvas"] = rows


def report(prev):
    def was(path, key, fmt="{}"):
        p = prev
        try:
            for k in path:
                p = p[k]
            return f" ({fmt.format(p[key])})"
        except (KeyError, IndexError, TypeError):
            return ""
    L = ["# Benchmark", "", f"{time.strftime('%Y-%m-%d %H:%M')} · {sys.platform} · Python {sys.version.split()[0]} · "
         f"{os.cpu_count()} CPU cores · generated by `python sim/benchmark.py`. Numbers in brackets: the previous run.", "",
         "Measured on the 2-core cloud test machine (a desktop PC is typically 1.5–3× faster per core).", "",
         "## 1. From SVG to G-code", "", "| Shapes | Points | Import | Repair | Auto order | G-code | with kerf | 10 % fill | Lines | Lines/s |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(R.get("pipeline", [])):
        L.append(f"| {r['shapes']:,} | {r['points']:,} | {r['import_s']} s{was(['pipeline', i], 'import_s')} | "
                 f"{r['repair_s']} s | {r['order_s']} s{was(['pipeline', i], 'order_s')} | {r['gcode_s']} s | "
                 f"{r['gcode_kerf_s']} s | {r['gcode_fill10pct_s']} s | {r['lines']:,} | {r['lines_per_s']:,} |")
    c, g = R.get("curves", {}), R.get("gcode_import", {})
    L += ["", "## 2. Curves and G-code files", "",
          f"- Curve flattening: {c.get('points_per_s', 0):,} points/s ({c.get('segments')} Bézier curves and arcs → "
          f"{c.get('points', 0):,} points within 0.01 mm). Curve maths is {c.get('eval_speedup_vs_svgelements')}× faster "
          f"than the SVG library's own.",
          f"- G-code import: {g.get('lines_per_s', 0):,} lines/s ({g.get('lines', 0):,} lines in {g.get('seconds')} s)"
          f"{was(['gcode_import'], 'lines_per_s', '{:,}')}.", "",
          "## 3. Streaming", "",
          f"The streamer itself handles about **{R.get('streamer_cpu', {}).get('max_lines_per_s', 0):,} lines/s** "
          f"({R.get('streamer_cpu', {}).get('us_per_line')} µs per line of CPU), far more than any link can carry. "
          "Below, a zig-zag of equal short segments streams to the simulated controller (USB at 115200 baud; WiFi "
          "with ~6–20 ms latency). *Speed* is how fast the job ran compared with the feed rate asked for; under "
          "100 % the controller was waiting for lines (starved), which shows as stutter and darker spots.", "",
          "| Link | Segment | Feed | Machine needs | Achieved | Speed | Starved |", "|---|---|---|---|---|---|---|"]
    for r in R.get("streaming", []):
        L.append(f"| {r['link'].upper() if r['link'] == 'usb' else 'WiFi'} | {r['segment_mm']} mm | {r['feed']} mm/min | "
                 f"{r['needed_lines_per_s']:,} lines/s | {r['achieved_lines_per_s']:,} lines/s | {r['speed_pct']} % | {r['starved_s']} s |")
    L += ["", "The simulator has no acceleration, so real corners are a bit slower still; the link limits are what matter here.", "",
          "## 4. Window", "",
          f"- Start-up to a ready window: {R.get('startup', {}).get('window_ready_s')} s, "
          f"{R.get('startup', {}).get('memory_mb')} MB (offscreen, test machine).", "",
          "| Shapes on the canvas | Load | Laser head moves (per frame) | Zoom step | Live preview frame | Batched |",
          "|---|---|---|---|---|---|"]
    for i, r in enumerate(R.get("canvas", [])):
        L.append(f"| {r['shapes']:,} | {r['load_s']} s | {r['head_move_frame_s'] * 1000:.0f} ms"
                 f"{was(['canvas', i], 'head_move_frame_s', '{:.4f} s')} | {r['zoom_frame_s'] * 1000:.0f} ms | "
                 f"{r['preview_frame_s'] * 1000:.0f} ms | {'yes' if r['batched'] else 'no'} |")
    (ROOT / "BENCHMARK.md").write_text("\n".join(L) + "\n")


def main():
    res = HERE / "benchmark_results.json"
    prev = json.load(open(res)) if res.exists() else {}
    t = time.perf_counter()
    bench_startup()
    bench_pipeline()
    bench_curves_gcode()
    bench_streaming()
    bench_window()
    R["total_s"] = round(time.perf_counter() - t, 1)
    R["peak_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    report(prev)
    json.dump(R, open(res, "w"), indent=1)
    print(f"benchmark done in {R['total_s']} s → BENCHMARK.md")


if __name__ == "__main__":
    main()
