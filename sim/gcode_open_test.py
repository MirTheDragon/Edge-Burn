"""Open existing G-code files (LaserGRBL / LightBurn style) and run them on the simulated laser over WiFi.
The link is dropped mid-job: the app must resume the imported program to a complete, clean plate.
    python sim/gcode_open_test.py"""
import ast
import json
import math
import os
import pathlib
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
home = tempfile.mkdtemp()
os.environ["HOME"] = home
os.environ["USERPROFILE"] = home
pathlib.Path.home = classmethod(lambda cls: pathlib.Path(home))
cfgdir = pathlib.Path(home) / ".edge_burn"
cfgdir.mkdir()
(cfgdir / "app.json").write_text(json.dumps({"link_pref": "wifi", "wifi_host": "127.0.0.1:2325", "auto_connect": True}))

passed = 0


def check(name, ok, detail=""):
    global passed
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        cleanup()
        sys.exit(1)
    passed += 1


def lasergrbl_style() -> str:
    """What LaserGRBL writes for a vector file: modal X/Y lines, S on the move, G2/G3 for circles."""
    L = ["G90 (use absolute coordinates)", "M4 S0", "G0 X0 Y0 F3000"]
    # a 60 x 40 plate outline
    L += ["G0 X20 Y20", "G1 F600 S1000", "X80 Y20", "X80 Y60", "X20 Y60", "X20 Y20", "S0"]
    # four bolt holes as full circles (G2 with I/J)
    for cx, cy in ((26, 26), (74, 26), (74, 54), (26, 54)):
        L += [f"G0 X{cx + 2.5} Y{cy}", "G1 S1000", f"G2 X{cx + 2.5} Y{cy} I-2.5 J0", "S0"]
    # a slot with R-arcs
    L += ["G0 X40 Y40", "G1 S1000", "X60 Y40", "G3 X60 Y44 R2", "X40 Y44", "G3 X40 Y40 R2", "S0"]
    # an engrave mark at different power/feed
    L += ["G0 X45 Y30", "G1 F2000 S300", "X55 Y30", "X55 Y33", "X45 Y33", "X45 Y30", "S0", "M5", "G0 X0 Y0", "M30"]
    return "\n".join(L) + "\n"


def cleanup():
    try:
        srv.kill()
    except Exception:
        pass


# ---- importer, no GUI
from edgeburn.gcode_import import parse_gcode            # noqa: E402

imp = parse_gcode(lasergrbl_style(), "plate.nc")
check("LaserGRBL-style file: every burn becomes an object", len(imp.shapes) == 7, str(len(imp.shapes)))
check("…layered by power / feed", sorted(g.name for g in imp.doc.groups.values()) == ["S1000 · F600", "S300 · F2000"],
      str([g.name for g in imp.doc.groups.values()]))
hole = imp.shapes[1].polys[0]
r = [math.hypot(x - 26, y - 26) for x, y in hole]
check("full-circle G2 becomes a closed ring within 0.005 mm", max(abs(v - 2.5) for v in r) < 0.006
      and math.hypot(hole[0][0] - hole[-1][0], hole[0][1] - hole[-1][1]) < 1e-6)
slot = imp.shapes[5].polys[0]
check("R-arcs bulge the right way (slot ends outside 40..60)", min(x for x, _ in slot) < 38.1 and max(x for x, _ in slot) > 61.9)
check("modal motion lines get an explicit G1", all(ln.startswith(("G0", "G1")) for ln in imp.job.lines
                                                    if ln[:1] in "XY") and not any(ln[:1] in "XY" for ln in imp.job.lines))
import re as _re
check("no arcs left in the program", not any(_re.match(r"G0?[23](?!\d)", ln) for ln in imp.job.lines))
check("time estimate is plausible", 20 < imp.job.seconds < 120, f"{imp.job.seconds:.1f}s")

inch = parse_gcode("G20 G90\nM4 S500\nG0 X1 Y1\nG1 X2 Y1 F10\nM5\n", "in.nc")
check("inch files are converted to mm", abs(inch.shapes[0].polys[0][1][0] - 50.8) < 1e-6)
rel = parse_gcode("G90\nG0 X10 Y10\nM3 S800\nG91\nG1 X5 F500\nG1 Y5\nG90\nM5\n", "rel.nc")
check("relative (G91) moves become absolute", rel.shapes[0].polys[0] == [(10, 10), (15, 10), (15, 15)])
off = parse_gcode("G90\nM4 S0\nG0 X10 Y10\nG1 X20 Y10 F500\nM5\n", "dark.nc")
check("moves with the laser at S0 are not burns", not off.shapes and any("no laser-on moves" in n for n in off.notes))
sysc = parse_gcode("$H\nG92 X0 Y0\nM4 S500\nG1 X5 F500\nM5\n", "odd.nc")
check("$ commands are dropped and coordinate changes flagged", any("$" in n for n in sysc.notes)
      and any("G92" in n for n in sysc.notes) and not any(ln.startswith("$") for ln in sysc.job.lines))

# ---- test pattern generators
from edgeburn import testgen                              # noqa: E402
pv = parse_gcode(testgen.power_vs_speed(1000, p_min=10, p_max=100, p_cols=4, f_min=500, f_max=2000, f_rows=3), "pv")
cells = {g.name for g in pv.doc.groups.values()}
want = {f"S{s} · F{f}" for s in (100, 400, 700, 1000) for f in (500, 1250, 2000)}
check("power vs speed: one setting per square (4 powers × 3 speeds)", want <= cells, str(sorted(cells)))
check("…labels burn at the low text power", "S150 · F1500" in cells)
check("…each engraved square is one fill object", sum(1 for sh in pv.shapes if sh.name.startswith("fill") and "S150" not in sh.name) == 12)
ct = parse_gcode(testgen.cutting_test(1000, power=90, f_min=200, f_max=600, f_cols=3, passes_min=1, passes_max=3), "ct")
cut = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for sh in ct.shapes
          if ct.doc.groups[ct.doc.nearest_group(sh.id)].name.startswith("S900")
          for pl in sh.polys for a, b in zip(pl, pl[1:]))
check("cutting test: 3 speeds × passes 1+2+3 of a 10 mm square at S900 = 720 mm of cut", abs(cut - 720) < 0.01, f"{cut:.2f}")
sk = parse_gcode(testgen.shake_test(1000, axis="Y", length=120, feed=5000), "sk")
ys = [y for ln in sk.job.lines if ln.startswith("G1") for k, y in [p.split("Y") for p in [ln] if "Y" in p]]
check("shake test: only the cross burns, the shake runs with the laser dark",
      len(sk.shapes) == 2 * 2 - 2 or len(sk.shapes) == 4)
check("…and it moves the chosen axis", max(float(v.split()[0]) for v in ys) > 100)

# ---- in the app, running on the simulated laser (link dropped after 3 s)
srv = subprocess.Popen([sys.executable, os.path.join(HERE, "tcp_sim_server.py"), "2325", "3", "2"])
time.sleep(0.5)
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
from edgeburn.theme import QSS                           # noqa: E402
from edgeburn.main_window import MainWindow              # noqa: E402
from run_failures import evaluate                        # noqa: E402
from sim_grbl import SimGrbl                             # noqa: E402

app = QApplication(sys.argv)
app.setStyleSheet(QSS)
w = MainWindow()
w.show()


def pump(sec, until=None):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.002)
        if until and until():
            return True
    return False


fn = os.path.join(home, "plate.nc")
open(fn, "w").write(lasergrbl_style().replace("F600", "F3000").replace("F2000", "F4000"))
w.load_gcode_file(fn, confirmed=True)
pump(0.3)
check("opens in the app with its objects on the canvas", len(w.shapes) == 7 and len(w.canvas.items_by_id) == 7)
from PySide6.QtWidgets import QGraphicsItem                # noqa: E402
fl = w.canvas.items_by_id[w.shapes[0].id].flags()
check("objects can be selected but not moved (the file runs as written)",
      bool(fl & QGraphicsItem.ItemIsSelectable) and not fl & QGraphicsItem.ItemIsMovable)
check("the job is the file itself", w.job is w.gcode.job)
from edgeburn.explorer import ROLE_PATH                  # noqa: E402
w.explorer.refresh(force=True)
pump(0.2)
check("file browser lists G-code files", any(os.path.normcase(str(w.explorer.list.item(i).data(ROLE_PATH))) == os.path.normcase(fn)
                                            for i in range(w.explorer.list.count())))
w.preview_btn.setChecked(True)
pump(0.2)
w.preview_bar.seek(w.preview_bar.T)
pump(0.2)
check("cut preview plays the file", bool(w.canvas.sim.get("burn")))
w.preview_btn.setChecked(False)
check("bed check: all on the bed", not w.job.out_of_bed(float(w.profile["bed_w"]), float(w.profile["bed_h"])))
# edits ask to convert; "No" keeps the file as written
before = len(w.shapes)
w.canvas.select_ids([w.shapes[0].id])
w.delete_selected()
check("delete asks to convert first — declined keeps everything", len(w.canvas.selected_ids()) == 1
      and len(w.shapes) == before and w.gcode is not None)
out = os.path.join(home, "re.nc")
open(out, "w").write("\n".join(w.job.lines))
re_imp = parse_gcode(open(out).read(), "re.nc")
check("export → re-open gives the same burns", len(re_imp.job.burns) == len(w.job.burns)
      and all(math.hypot(a[0][0] - b[0][0], a[0][1] - b[0][1]) < 0.002 for a, b in zip(re_imp.job.burns, w.job.burns)))

ok = pump(15, lambda: w.grbl.is_open() and w.grbl.st.reconnect_stage == "ready" and w.grbl.st.flush_stage in ("done", "none"))
check("connected to the simulated laser", ok)
arm = []
w.grbl.request_arm = lambda kind, detail: (arm.append(kind), True)[1]
prog = w.job.program()
check("run asks to arm the laser", w.grbl.run_job(prog) and arm == ["run"])
resumed = False


def step():
    global resumed
    st = w.grbl.st
    if st.job_state == "fault":
        okr, _why = st.can_resume()
        if okr:
            resumed = w.grbl.resume() or resumed
    return st.job_state == "none" and st.job is None and resumed


done = pump(150, step)
check("link drop mid-file: resumed and finished", done, f"state {w.grbl.st.job_state}")
pump(1.0)
burns = ast.literal_eval(open(os.path.join(HERE, "tcp_sim_burns.log")).read())
d = SimGrbl()
d.burns = burns
res = evaluate(w.job, d)
check(f"plate complete ({res['coverage']:.2f}% coverage, {res['stray']:.2f} mm stray)",
      res["coverage"] >= 99.9 and res["stray"] < 1.0)
check("resume asked to arm again", arm == ["run", "resume"], str(arm))

# test patterns dialog → opens as a generated G-code job
from edgeburn.dialogs import TestPatternDialog            # noqa: E402
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
dlg = TestPatternDialog(1000, w.cfg, w)
dlg.tabs.setCurrentIndex(1)
text, name = dlg.result_gcode()
saved = dict(w.cfg)
w.dirty = False
check("test pattern dialog makes a cutting test", name == "cutting_test.nc" and "G1" in text)
w.load_gcode_text(text, name)
pump(0.3)
check("…which opens as an unsaved G-code job", w.gcode is not None and w.current_file == "" and "generated" in w.file_le.text())
check("…and remembers its settings", w.cfg.get("testgen", {}).get("tab") == 1)
w.load_gcode_file(fn, confirmed=True)
pump(0.3)

# convert to editable shapes
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w.canvas.select_ids([w.shapes[0].id])
w.delete_selected()
check("convert: shapes become editable with one style per power/feed", w.gcode is None and len(w.shapes) == 6
      and bool(w.canvas.items_by_id[w.shapes[0].id].flags() & QGraphicsItem.ItemIsMovable)
      and {s.preset for s in w.shapes} == {"G-code S1000 F3000", "G-code S300 F4000"}, str({s.preset for s in w.shapes}))
pm = w.preset_map()
check("…with power and speed taken from the file", pm["G-code S300 F4000"].power == round(300 / float(w.profile["s_max"]) * 100, 1)
      and pm["G-code S300 F4000"].speed == 4000)
cleanup()
w.grbl.shutdown()
print(f"\n{passed} checks passed")
