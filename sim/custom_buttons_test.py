"""Custom G-code buttons against the simulated laser over WiFi.   python sim/custom_buttons_test.py"""
import json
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
(cfgdir / "app.json").write_text(json.dumps({"link_pref": "wifi", "wifi_host": "127.0.0.1:2327", "auto_connect": True}))
passed = 0


def check(name, ok, detail=""):
    global passed
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        srv.kill()
        sys.exit(1)
    passed += 1


srv = subprocess.Popen([sys.executable, os.path.join(HERE, "tcp_sim_server.py"), "2327", "0"])
time.sleep(0.5)
from PySide6.QtWidgets import QApplication, QMessageBox   # noqa: E402
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
from edgeburn.theme import QSS                            # noqa: E402
from edgeburn.main_window import MainWindow               # noqa: E402
from edgeburn.custom_buttons import expand, CustomButtonsManager   # noqa: E402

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


bar = w.custom_bar
check("default buttons: AIR (two-state) and CENTRE", [b["name"] for b in bar.buttons] == ["AIR", "CENTRE"])
check("buttons are disabled until connected", not any(x.isEnabled() for x in bar.widgets))
check("placeholders expand", expand("$J=G90 X{cx} Y{cy} F{f}\n; note\n\nM8", {"cx": 200, "cy": 150.5, "f": 3000})
      == ["$J=G90 X200 Y150.5 F3000", "M8"])
ok = pump(15, lambda: w.grbl.is_open() and w.grbl.st.reconnect_stage == "ready" and w.grbl.st.flush_stage in ("done", "none"))
check("connected to the simulated laser", ok)
pump(1.0, lambda: bar.widgets[1].isEnabled())
check("enabled when connected; the idle-only one once the machine reports Idle",
      bar.widgets[0].isEnabled() and bar.widgets[1].isEnabled())
sent = []
w.grbl.log.connect(lambda t, k: sent.append(t) if k == "tx" else None)
bar.press(0)
pump(0.5)
check("AIR on sends M8 and stays pressed", any("M8" in s for s in sent) and bar.widgets[0].isChecked(), str(sent[-3:]))
bar.press(0)
pump(0.5)
check("…pressed again sends M9 and pops out", any("M9" in s for s in sent) and not bar.widgets[0].isChecked())
w.jog_feed.setValue(6000)
bar.press(1)
pump(15.0, lambda: abs(w._dro_last[0][0] - float(w.profile["bed_w"]) / 2) < 0.01)
check("CENTRE jogs to the middle of the bed", abs(w._dro_last[0][0] - float(w.profile["bed_w"]) / 2) < 0.01,
      str(w._dro_last))
# a laser-firing button asks for the laser-on prompt; declining sends nothing
asked = []
w.grbl.request_arm = lambda kind, detail: (asked.append((kind, detail)), False)[1]
bar.buttons.append({"name": "DOT", "tip": "focus dot", "kind": "toggle", "gcode": "M3 S10", "gcode_off": "M5",
                    "enable": "idle"})
bar._build()
n = len(sent)
pump(0.6)
r = bar.press(2)
pump(0.3)
check("a button that fires the laser asks for the laser-on prompt", asked and asked[0][0] == "manual")
check("…declined: nothing sent, button not pressed", not r and not any("M3" in s for s in sent[n:])
      and not bar.widgets[2].isChecked())
w.grbl.request_arm = lambda kind, detail: (asked.append((kind, detail)), True)[1]
r = bar.press(2)
pump(0.4)
check("…accepted: sent, and the laser counts as armed", r and any("M3 S10" in s for s in sent) and w.grbl.armed)
bar.press(2)
pump(0.4)
check("…off again: M5 sent and disarmed", any(s.strip().endswith("M5") for s in sent[-4:]) and not w.grbl.armed)
# while a job runs, laser buttons are refused
w.grbl.st.job_state = "running"
r = bar.press(2)
w.grbl.st.job_state = "none"
check("laser buttons are refused while a job runs", not r)
# saved with the app settings; manager import/export
bar.changed.emit(bar.buttons)
check("buttons are saved", [b["name"] for b in json.load(open(cfgdir / "app.json"))["custom_buttons"]] == ["AIR", "CENTRE", "DOT"])
mgr = CustomButtonsManager(bar.buttons, w)
fn = os.path.join(home, "b.json")
from PySide6.QtWidgets import QFileDialog                 # noqa: E402
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (fn, ""))
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (fn, ""))
mgr._export()
mgr._import()
check("export → import round trip", [b["name"] for b in mgr.buttons] == ["AIR", "CENTRE", "DOT", "AIR", "CENTRE", "DOT"])
w.grab().save(os.path.join(home, "cb.png"))
srv.kill()
w.grbl.shutdown()
print(f"\n{passed} checks passed")
