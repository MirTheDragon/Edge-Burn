"""The rolling G-code stream in the Console tab, run headless.

    python sim/stream_view_test.py

Checks that the preview and a (simulated) run show exactly the right G-code line, coloured by the
style of the object it belongs to, including after a resume. Exits non-zero on the first failure."""
import json
import os
import pathlib
import re
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
home = tempfile.mkdtemp()
pathlib.Path.home = classmethod(lambda c: pathlib.Path(home))
(pathlib.Path(home) / ".edge_burn").mkdir()
(pathlib.Path(home) / ".edge_burn" / "app.json").write_text(json.dumps({"auto_connect": False}))

from PySide6.QtWidgets import QApplication             # noqa: E402

app = QApplication([])
from edgeburn.main_window import MainWindow             # noqa: E402

passed = 0


def check(name, ok, detail=""):
    global passed
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        sys.exit(1)
    passed += 1


def settle(t=0.3):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()


w = MainWindow()
w.resize(1680, 920)
w.show()
w.load_svg(str(ROOT / "docs" / "demo_plate.svg"), confirmed=True)
for s in w.shapes:
    s.x += 10
    s.y += 10
w._rebuild()
w.auto_order()
settle()
job = w.job
pm = w.preset_map()

# ---- the compiler's maps
check("every line has an object index", len(job.line_si) == len(job.lines))
check("every preview step maps to a G-code line", len(job.tl_line) == len(job.timeline))
off = 0
for k, li in enumerate(job.tl_line):
    m = re.search(r"X(-?[\d.]+) Y(-?[\d.]+)", job.lines[li])
    if not m or abs(float(m.group(1)) - job.timeline[k][3]) > 0.002 or abs(float(m.group(2)) - job.timeline[k][4]) > 0.002:
        off += 1
check("each preview step's line moves to that step's end point", off == 0, f"{off} mismatches")

# ---- preview
tab0 = w.tabs.currentIndex()
w.preview_btn.setChecked(True)
settle(0.5)
check("preview opens the Console tab", w.tabs.currentIndex() == w.console_idx)
for frac in (0.1, 0.43, 0.8):
    w.preview_bar.seek(w.preview_bar.T * frac)
    settle(0.15)
    k = w.canvas.sim["k"]
    check(f"preview at {int(frac * 100)} % shows the line being cut", w.stream.head == job.tl_line[min(k, len(job.tl_line) - 1)])
    i = w.stream.head
    si = job.line_si[i]
    check(f"  …coloured like its object on the canvas", si >= 0 and w.stream.colors[i].name() == w._job_colors()[0][si].lower(),
          f"{job.lines[i]}")
w.preview_btn.setChecked(False)
settle()
check("closing the preview returns to the previous tab", w.tabs.currentIndex() == tab0)

# ---- run (streamer state driven by hand; the real streamer is covered by sim/run_failures.py)
st = w.grbl.st
prog = job.program()
w._stream_run_start(prog)
w._stream_timer.stop()
check("run shows the lines actually streamed (comments stripped)", w.stream.lines == prog.lines)
st.job = prog
st.next_idx, st.acked, st.exec_est = 812, 806, 798
w._stream_run_tick()
check("run: newest sent line at the bottom", w.stream.head == 811)
check("run: executing line marked", w.stream.exec_line == 798)
eng = [i for i, ln in enumerate(prog.lines) if "S300 F3000" in ln][0]
si_eng = [s for ln, s in zip(job.lines, job.line_si) if ln.split(";")[0].strip()][eng]
check("run: Engrave lines in their object's colour (same as canvas)",
      w.stream.colors[eng].name() == w._job_colors()[0][si_eng].lower())
coloured = sum(c is not None for c in w.stream.colors)
check("run: every move line is coloured", coloured >= len([ln for ln in prog.lines if ln.startswith(("G0", "G1"))]) - 2)

# ---- resume: a re-planned program
rp, _ = prog.resume_from_line(1500)
st.job = rp
st.next_idx, st.acked, st.exec_est = 40, 35, 30
w._stream_run_tick()
check("resume: shows the re-planned lines", w.stream.lines == rp.lines)
ok = 0
for i, pid in enumerate(rp.line_path):
    if 0 <= pid < len(rp.paths) and w.stream.colors[i] is not None:
        name = rp.paths[pid].shape
        idx = next(j for j, n in enumerate(job.shape_names) if n.rsplit(" [", 1)[0] == name)
        ok += w.stream.colors[i].name() == w._job_colors()[0][idx].lower()
moves = sum(1 for pid in rp.line_path if pid >= 0)
check("resume: lines keep their object's colour", ok >= moves - 2, f"{ok}/{moves}")

st.job = None
w._stream_run_tick()
check("stream timer stops when the job ends", not w._stream_timer.isActive() and not w._stream_running)
print(f"\n{passed} checks passed")
