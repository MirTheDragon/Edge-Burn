"""A drawing error must never crash the app or stop the laser (edgeburn/paintguard.py).

    python3 sim/paintguard_test.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
home = tempfile.mkdtemp(prefix="eb_pg_")
os.environ["HOME"] = os.environ["USERPROFILE"] = home

from PySide6.QtWidgets import QApplication, QWidget          # noqa: E402
from PySide6.QtGui import QPainter, QColor                    # noqa: E402

from edgeburn import paintguard                               # noqa: E402
from edgeburn.stream_view import StreamView                   # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
paintguard.LOG = os.path.join(home, ".edge_burn", "crash.log")
checks = []


def check(name, ok, detail=""):
    checks.append((name, bool(ok)))
    print(("PASS  " if ok else "FAIL  ") + name + (f"  [{detail}]" if detail and not ok else ""))


class Broken(QWidget):
    painted = 0

    @paintguard.guard
    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#202020"))
        Broken.painted += 1
        raise IndexError("list index out of range")


unhandled = []
sys.excepthook = lambda *a: unhandled.append(a)
told = []
paintguard.on_error = lambda name, last: told.append((name, last))

w = Broken()
w.resize(120, 80)
w.show()
for _ in range(40):
    w.repaint()
    app.processEvents()
check("a failing paint handler is painted again and again without crashing", Broken.painted >= 40, Broken.painted)
check("the error never reaches the unhandled-error hook (which would switch the laser off)", not unhandled, len(unhandled))
log = open(paintguard.LOG, encoding="utf-8").read() if os.path.exists(paintguard.LOG) else ""
check("it is written to the crash log exactly once", log.count("drawing error in Broken.paintEvent") == 1 and
      log.count("Traceback") == 1, log.count("Traceback"))
check("the user is told once", len(told) == 1 and "IndexError" in told[0][1], told)
check("repeats are counted", paintguard.seen.get("Broken.paintEvent", 0) >= 40, paintguard.seen)

# the stream view with mismatched tables (the bug the virtual beta testers found): must draw, not raise
sv = StreamView()
sv.resize(400, 300)
lines = [f"G1 X{i} Y{i}" for i in range(201)]
sv.load(lines, [0] * 199, ["#ff0000"], ["shape"])           # two entries short
check("stream view pads its per-line tables to the number of lines", len(sv.colors) == len(sv.lines) == len(sv.names),
      (len(sv.colors), len(sv.names), len(sv.lines)))
sv.set_run(201, 201, 200)
sv.show()
before = dict(paintguard.seen)
for _ in range(5):
    sv.repaint()
    app.processEvents()
check("stream view paints the last lines of such a program without an error",
      paintguard.seen == before and not unhandled, paintguard.seen)
sv.colors = sv.colors[:150]                                  # even if a table is cut short behind its back
for _ in range(3):
    sv.repaint()
    app.processEvents()
check("…and with a table cut short behind its back", paintguard.seen == before and not unhandled, paintguard.seen)

bad = [n for n, ok in checks if not ok]
print(f"\n{len(checks) - len(bad)} / {len(checks)} checks passed")
sys.exit(1 if bad else 0)
