"""Night ⇄ Studio theme switch, run headless.  python sim/theme_test.py"""
import json
import os
import pathlib
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
home = tempfile.mkdtemp()
pathlib.Path.home = classmethod(lambda c: pathlib.Path(home))
cfgdir = pathlib.Path(home) / ".edge_burn"
cfgdir.mkdir()
(cfgdir / "app.json").write_text(json.dumps({"auto_connect": False}))

from PySide6.QtWidgets import QApplication, QLabel          # noqa: E402
app = QApplication([])
from edgeburn import theme                                  # noqa: E402
app.setStyleSheet(theme.apply("night"))
from edgeburn.main_window import MainWindow                 # noqa: E402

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
w.show()
settle()
night_qss = app.styleSheet()
check("starts in Night", theme.NAME == "night" and w.theme_sw.name == "night")
check("switch sits under RESET 100%", w.theme_sw.isVisible() and w.theme_sw.parentWidget() is not None)
w.theme_sw.set_name("studio")
settle(0.5)
check("switching to Studio restyles the app", theme.NAME == "studio" and app.styleSheet() != night_qss
      and theme.RED == theme.PALETTES["studio"]["RED"])
check("stream view follows", w.stream.bg.name() == theme.PALETTES["studio"]["BG0"].lower())
pv = [lb for lb in w.preview_bar.findChildren(QLabel) if "CUT PREVIEW" in lb.text()]
check("inline-styled widgets follow", bool(pv) and theme.PALETTES["studio"]["RED"] in pv[0].styleSheet())
check("choice is saved", json.load(open(cfgdir / "app.json")).get("theme") == "studio")
w.close()
settle()
w2 = MainWindow()
w2.show()
settle()
check("restart comes back in Studio", theme.NAME == "studio" and w2.theme_sw.name == "studio")
w2.theme_sw.set_name("night")
settle(0.4)
check("back to Night is exactly the original look", app.styleSheet() == night_qss)
w2.theme_sw.enterEvent(None)
settle(0.1)
check("hover shows the preview of both themes", w2.theme_sw.preview.isVisible())
w2.theme_sw.leaveEvent(None)
check("…and hides it again", not w2.theme_sw.preview.isVisible())
print(f"\n{passed} checks passed")
