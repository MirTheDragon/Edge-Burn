"""Laser usage counter, GRBL settings import/export, sounds and the keyboard shortcut editor.
    python sim/extras_test.py"""
import json
import os
import pathlib
import sys
import tempfile
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
home = tempfile.mkdtemp()
os.environ["HOME"] = home
os.environ["USERPROFILE"] = home
pathlib.Path.home = classmethod(lambda cls: pathlib.Path(home))
cfgdir = pathlib.Path(home) / ".edge_burn"
cfgdir.mkdir()
(cfgdir / "app.json").write_text(json.dumps({"auto_connect": False}))
passed = 0


def check(name, ok, detail=""):
    global passed
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        sys.exit(1)
    passed += 1


from PySide6.QtCore import QObject, Signal                # noqa: E402
from PySide6.QtGui import QKeySequence                    # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox   # noqa: E402
app = QApplication(sys.argv)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
from edgeburn.laser_usage import burn_seconds, record, summary   # noqa: E402

# ---- laser usage
prog = ["G21 G90", "M4 S0", "G0 X0 Y0", "G1 X60 Y0 S800 F600", "G1 X60 Y60", "S0", "G0 X0 Y0", "M5",
        "G1 X100 Y0 F600"]
check("burn time counts only laser-on moves", abs(burn_seconds(prog) - 12.0) < 1e-6, f"{burn_seconds(prog)}")
cfg = {}
record(cfg, "A10", 3600 * 2.5, True)
record(cfg, "A10", 1800, False)
s = summary(cfg["laser_usage"]["A10"])
check("usage adds up per machine", s["hm"] == "3 h 00 min" and s["jobs_done"] == 1 and s["jobs_stopped"] == 1)
cfg["laser_usage"]["A10"]["life_h"] = 6000
check("share of module life", abs(summary(cfg["laser_usage"]["A10"])["used_pct"] - 0.05) < 1e-9)

from edgeburn.main_window import MainWindow               # noqa: E402
w = MainWindow()
w.show()
app.processEvents()
w._usage_run = {"burn_s": 600.0, "lines": 100, "machine": w.profile["name"]}
w._last_progress = (100, 100)
w._on_job_done(True)
w._usage_run = {"burn_s": 600.0, "lines": 100, "machine": w.profile["name"]}
w._last_progress = (25, 100)
w._on_job_done(False)
u = json.load(open(cfgdir / "app.json"))["laser_usage"][w.profile["name"]]
check("a finished job adds all of it, a stopped one the part that ran", abs(u["seconds"] - 750.0) < 1e-6
      and u["jobs_done"] == 1 and u["jobs_stopped"] == 1, str(u))
from edgeburn.dialogs import LaserUsageDialog             # noqa: E402
d = LaserUsageDialog(w.cfg, w.profile["name"], w)
d.life.setValue(5000)
check("usage dialog shows time and life used", d.lbl_time.text() == "0 h 12 min" and d.lbl_used.text().startswith("0.0"),
      f"{d.lbl_time.text()} / {d.lbl_used.text()}")
d._reset()
check("reset (new module) keeps the life setting", w.cfg["laser_usage"][w.profile["name"]]["seconds"] == 0
      and w.cfg["laser_usage"][w.profile["name"]]["life_h"] == 5000)

# ---- GRBL settings export / import
from edgeburn.dialogs import GrblSettingsDialog           # noqa: E402


class FakeGrbl(QObject):
    settings_read = Signal(object)

    def __init__(self):
        super().__init__()
        self.sent = []

    def read_settings(self):
        self.settings_read.emit({0: "10", 30: "1000", 32: "1", 110: "6000", 120: "500"})

    def send(self, line):
        self.sent.append(line)
        return True


fg = FakeGrbl()
gd = GrblSettingsDialog(fg)
fn = os.path.join(home, "grbl.txt")
gd.export_settings(fn)
txt = open(fn).read()
check("export writes $N=value lines", "$30=1000" in txt and "$32=1" in txt and "$120=500" in txt)
open(fn, "w").write("; tuned\n$110=8000 ; faster\n$120=800\n$32=1\n$999=5\n")
gd.import_settings(fn)
vals = gd.values()
check("import fills the table, nothing sent yet", vals[110] == "8000" and vals[120] == "800" and not fg.sent)
check("…and says what changed / was skipped", "2 differ" in gd.info.text() and "1 not on this controller" in gd.info.text(),
      gd.info.text())
gd._write()
check("Write changes sends only the changed settings", fg.sent == ["$110=8000", "$120=800"], str(fg.sent))

# ---- sounds
from edgeburn import sounds                               # noqa: E402
how = sounds.play("done", True)
check("sounds are generated as WAV files", all((cfgdir / "sounds" / f"{n}.wav").exists() or n != "done" for n in sounds.TONES))
with wave.open(str(cfgdir / "sounds" / "done.wav")) as wf:
    check("…a real 22 kHz mono WAV of the right length", wf.getframerate() == 22050 and wf.getnchannels() == 1
          and abs(wf.getnframes() / 22050 - 0.46) < 0.01)
check(f"…and played ({how})", how in ("qt", "beep", "winsound"))
check("sounds can be switched off", sounds.play("error", False) == "off")

# ---- keyboard shortcuts
from edgeburn.dialogs import HotkeyDialog                 # noqa: E402
acts = {a.text().split("\t")[0]: a for a in w._menu_actions()}
check("menu commands keep their default keys", acts["Open SVG…"].shortcut().toString() == "Ctrl+O")
w_rows = [(a.property("menu_name"), n, [k.toString() for k in a.shortcuts()], a.property("default_keys") or [])
          for n, a in acts.items()]
hd = HotkeyDialog(w_rows, w)
names = [r[1] for r in w_rows]
hd.edits[names.index("Open SVG…")].setKeySequence(QKeySequence("Ctrl+Alt+O"))
hd.edits[names.index("Export G-code…")].setKeySequence(QKeySequence("Ctrl+Alt+O"))
check("the same key twice is caught", hd.conflicts() and "Ctrl+Alt+O" in hd.conflicts()[0])
hd.edits[names.index("Export G-code…")].setKeySequence(QKeySequence("Ctrl+E"))
check("no conflict once fixed", not hd.conflicts())
w.cfg["hotkeys"] = hd.result_hotkeys()
w._apply_hotkeys()
check("new key applied", acts["Open SVG…"].shortcut().toString() == "Ctrl+Alt+O" and w.cfg["hotkeys"] == {"Open SVG…": ["Ctrl+Alt+O"]},
      str(w.cfg["hotkeys"]))
check("two-key defaults stay when untouched", [k.toString() for k in acts["Show / hide left panel"].shortcuts()] == ["F7", "Ctrl+["])
from edgeburn.model import save_app                       # noqa: E402
save_app(w.cfg)
w.close()
w2 = MainWindow()
acts2 = {a.text().split("\t")[0]: a for a in w2._menu_actions()}
check("…and kept after a restart", acts2["Open SVG…"].shortcut().toString() == "Ctrl+Alt+O")
hd2 = HotkeyDialog([(a.property("menu_name"), n, [k.toString() for k in a.shortcuts()], a.property("default_keys") or [])
                    for n, a in acts2.items()], w2)
hd2.reset_defaults()
check("reset to defaults", hd2.result_hotkeys() == {})
print(f"\n{passed} checks passed")
