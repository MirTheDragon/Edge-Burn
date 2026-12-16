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
check("inline-styled widgets follow", bool(pv) and theme.PALETTES["studio"]["SEL"] in pv[0].styleSheet())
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
        c = w2.explorer.card(path)
        if c is not None and not isinstance(c, dict):
            return c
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
check("by style: the card follows the style colours", img is not None and has_colour(img, theme.style_color(w2.preset_map()["Cut"].color))
      and not has_colour(img, theme.GROUPS[1]))
w2.act_color_by_group.setChecked(True)


# ---- Studio keeps red out of the canvas, the layers list and the file cards (both colour modes)
def _is_red(c) -> bool:
    h, sat, val = c.hsvHueF(), c.hsvSaturationF(), c.valueF()
    return h >= 0 and (h < 0.045 or h > 0.93) and sat > 0.45 and val > 0.3


def red_pixels(img):
    """Red pixels (every second one sampled). A pixel only counts with a red neighbour to its left or right: where
    text is drawn with sub-pixel antialiasing (some Linux font setups), every vertical stroke gets a one-pixel
    reddish fringe, which is not a red thing in the picture. Lines, fills and symbols are wider than that."""
    n = 0
    w = img.width()
    for y in range(0, img.height(), 2):
        for x in range(0, w, 2):
            c = img.pixelColor(x, y)
            if _is_red(c) and ((x > 0 and _is_red(img.pixelColor(x - 1, y))) or
                               (x + 1 < w and _is_red(img.pixelColor(x + 1, y)))):
                n += 1
                _RED_SEEN.append((c.name(), x, y))
    return n


_RED_SEEN: list = []


def red_where():
    """Which colours, and where: for a failing 'no red' check."""
    if not _RED_SEEN:
        return ""
    from collections import Counter
    cols = Counter(c for c, _, _ in _RED_SEEN).most_common(3)
    xs, ys = [x for _, x, _ in _RED_SEEN], [y for _, _, y in _RED_SEEN]
    return f"; colours {cols}, within x {min(xs)}–{max(xs)}, y {min(ys)}–{max(ys)}"


w2.set_theme("studio")
for by_group in (True, False):
    w2.act_color_by_group.setChecked(by_group)
    settle(0.3)
    w2.canvas.scene().clearSelection()
    w2.canvas.scene().items()[0].setSelected(True) if w2.canvas.scene().items() else None
    card_colours(demo)
    settle(0.3)
    mode = "group" if by_group else "style"
    for nm, wid in (("canvas", w2.canvas.viewport()), ("layers list", w2.layers),
                    ("file cards", w2.explorer.list.viewport()), ("file browser", w2.explorer),
                    ("coordinate box", w2.dro)):
        for _try in range(10):                          # repainting after a theme switch may take a moment
            _RED_SEEN.clear()
            img = wid.grab().toImage()
            n = red_pixels(img)
            if n == 0:
                break
            settle(0.3)
        check(f"studio, colour by {mode}: no red in the {nm}", n == 0,
              f"{n} red pixels of {img.width()}x{img.height()} after {_try + 1} looks{red_where()}")
w2.act_color_by_group.setChecked(True)
w2.set_theme("night")
settle(0.3)
check("night still uses red for shapes and selection", red_pixels(w2.canvas.viewport().grab().toImage()) > 0)
w2.explorer.list.viewport().grab().save(os.path.join(home, "card.png"))
print(f"\n{passed} checks passed")
