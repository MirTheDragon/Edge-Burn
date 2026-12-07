"""Runs Edge Burn's Link test against simulated lasers: WiFi (found by network sweep) and USB (serial port).

python sim/link_test_run.py --wifi-host 192.0.2.57      (laser_sim.py tcp must be listening there on 8080)
python sim/link_test_run.py --serial /dev/pts/3         (laser_sim.py serial)
"""
import argparse
import json
import os
import pathlib
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ap = argparse.ArgumentParser()
ap.add_argument("--serial", default="")
ap.add_argument("--wifi-host", default="", help="only used to label the run; discovery must find it by itself")
ap.add_argument("--job", default=os.path.join(HERE, "ui_project", "panels.svg"))
ap.add_argument("--out", default="")
ap.add_argument("--synthetic", action="store_true", help="stream the dense synthetic job instead")
a = ap.parse_args()

home = tempfile.mkdtemp()
pathlib.Path.home = classmethod(lambda cls: pathlib.Path(home))
(pathlib.Path(home) / ".edge_burn").mkdir()
(pathlib.Path(home) / ".edge_burn" / "app.json").write_text(json.dumps(
    {"auto_connect": False, "link_pref": "usb" if a.serial else "wifi", "wifi_host": ""}))

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
QMessageBox.question = staticmethod(lambda *x, **k: QMessageBox.Yes)
from edgeburn.theme import QSS  # noqa: E402
from edgeburn.main_window import MainWindow  # noqa: E402
from edgeburn.linktest import LinkTest  # noqa: E402

app = QApplication(sys.argv)
app.setStyleSheet(QSS)
w = MainWindow()
w.resize(1500, 900)
w.show()


def run(sec, until=None):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.002)
        if until and until():
            return True
    return False


w.load_svg(a.job, confirmed=True)
run(0.5)
if a.serial:
    w.grbl.connect_to({"kind": "usb", "port": a.serial, "baud": 115200})
    run(8, lambda: w.grbl.st.link_up and w.grbl.st.reconnect_stage == "ready")
lt = LinkTest(w)
if a.synthetic:
    lt.use_job.setChecked(False)
lt.show()
lt.start()
ok = run(240, lambda: lt.done_flag)
report = lt.out.toPlainText()
print(report)
if a.out:
    open(a.out, "w").write(report + "\n")
    lt.grab().save(a.out.replace(".md", ".png"))
print("\nLINKTEST", "FINISHED" if ok else "TIMEOUT")
