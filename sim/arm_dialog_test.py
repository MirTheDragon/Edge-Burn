"""The goggles dialog can only be confirmed by a deliberate mouse drag.

    python sim/arm_dialog_test.py
"""
import os
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QPoint, QTimer                       # noqa: E402
from PySide6.QtTest import QTest                                     # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog                  # noqa: E402

app = QApplication([])
from edgeburn.theme import QSS                                       # noqa: E402
app.setStyleSheet(QSS)
from edgeburn.arm_dialog import ArmDialog                            # noqa: E402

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


def drag(sl, frac, steps=12):
    """Mouse-drag the goggles from their parking spot `frac` of the way to the eyes."""
    a = sl._goggle_pos(0.0).toPoint()
    b = sl._eyes()
    end = QPoint(int(a.x() + (b.x() - a.x()) * frac), a.y())
    QTest.mousePress(sl, Qt.LeftButton, Qt.NoModifier, a)
    for i in range(1, steps + 1):
        p = QPoint(int(a.x() + (end.x() - a.x()) * i / steps), a.y())
        QTest.mouseMove(sl, p)
        settle(0.01)
    QTest.mouseRelease(sl, Qt.LeftButton, Qt.NoModifier, end)


d = ArmDialog("run", "demo_plate.svg\nCut 100 % F400 ×1\n~15 min", laser_mode=True)
d.show()
settle()
for key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space, Qt.Key_Y):
    QTest.keyClick(d, key)
    settle(0.1)
check("Enter, Return, Space, Y do not arm", d.isVisible() and d.result() == 0)
check("slider disabled until both checks are ticked", not d.slider.isEnabled())
check("checkboxes and buttons can't take keyboard focus",
      all(w.focusPolicy() == Qt.NoFocus for w in (d.c_lid, d.c_eyes, d.cancel, d.slider)))
check("no default button", not d.cancel.isDefault() and not d.cancel.autoDefault())
drag(d.slider, 1.0)
settle(0.6)
check("dragging while disabled does nothing", d.isVisible() and not d.slider.locked)
QTest.mouseClick(d.c_lid, Qt.LeftButton)
settle(0.1)
check("one check is not enough", not d.slider.isEnabled())
QTest.mouseClick(d.c_eyes, Qt.LeftButton)
settle(0.1)
check("both checks enable the slider", d.slider.isEnabled())
drag(d.slider, 0.7)
settle(0.7)
check("a drag that stops short slides back, nothing armed", d.isVisible() and d.slider.t < 0.05 and not d.slider.locked)
QTest.mouseClick(d.c_eyes, Qt.LeftButton)
settle(0.1)
check("unticking a check disables the slider again", not d.slider.isEnabled())
QTest.mouseClick(d.c_eyes, Qt.LeftButton)
settle(0.1)
d.grab().save(str(HERE.parent / "docs" / "img" / "arm_dialog.png"))
drag(d.slider, 1.0)
settle(0.3)
d.slider.grab().save("/tmp/arm_locked.png")
settle(0.6)
check("goggles all the way onto the face arms", d.result() == QDialog.Accepted and not d.isVisible())

d2 = ArmDialog("resume", "", laser_mode=False)
d2.show()
settle()
QTest.keyClick(d2, Qt.Key_Escape)
settle()
check("Esc cancels (laser stays off)", d2.result() == QDialog.Rejected)
from PySide6.QtWidgets import QLabel                              # noqa: E402
check("$32=0 shows the laser-mode warning", any("laser mode is OFF" in lb.text() for lb in d2.findChildren(QLabel)))
d3 = ArmDialog("run", "", laser_mode=True)
check("…and not when laser mode is on", not any("laser mode is OFF" in lb.text() for lb in d3.findChildren(QLabel)))
print(f"\n{passed} checks passed")
