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

# ---- file browser cards use the main window's colours
from PySide6.QtGui import QColor                              # noqa: E402
demo = str(HERE.parent / "docs" / "demo_plate.svg")
w2.open_from_explorer(demo)
settle(0.5)
w2.explorer.set_folder(os.path.dirname(demo))


def card_colours(path):
    end = time.time() + 20
    while time.time() < end:
        c = w2.explorer.cache.get(path)
        if c and c[1] == w2.explorer.scheme_key:
            return c[2]
        w2.explorer.thumb(path)
        settle(0.1)
    return None


def has_colour(img, hexcol):
    want = QColor(hexcol)
    for y in range(0, img.height(), 1):
        for x in range(0, img.width(), 1):
            c = img.pixelColor(x, y)
            if abs(c.red() - want.red()) + abs(c.green() - want.green()) + abs(c.blue() - want.blue()) < 24:
                return True
    return False


for name in ("night", "studio"):
    w2.set_theme(name)
    settle(0.3)
    img = card_colours(demo)
    used = {w2.canvas.color_of[s.id] for s in w2.visible_shapes()
            if s.id in w2.canvas.color_of and w2.preset_map()[s.preset].mode != "skip"}
    check(f"{name}: file card is drawn in the canvas's group colours", img is not None and used
          and all(has_colour(img, c) for c in used), str(used))
    check(f"{name}: …on the theme's background", img is not None and
          img.pixelColor(1, 1).name() == theme.PALETTES[name]["BG0"].lower())
w2.act_color_by_group.setChecked(False)
settle(0.3)
img = card_colours(demo)
check("by style: the card follows the style colours", img is not None and has_colour(img, w2.preset_map()["Cut"].color)
      and not has_colour(img, theme.GROUPS[1]))
w2.act_color_by_group.setChecked(True)
w2.explorer.list.viewport().grab().save(os.path.join(home, "card.png"))
print(f"\n{passed} checks passed")
