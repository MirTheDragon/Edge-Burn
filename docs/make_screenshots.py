"""Regenerates the README screenshots in docs/img/ by driving the real app headless.

    python docs/make_demo_plate.py && python docs/make_screenshots.py

Uses a throwaway settings folder, so your own presets and recent folders are never touched."""
import json
import os
import pathlib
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

from PySide6.QtCore import QPoint, QTimer, Qt                              # noqa: E402
from PySide6.QtGui import QPainter, QColor, QPen                            # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox              # noqa: E402

app = QApplication([])
from edgeburn.theme import QSS                                              # noqa: E402
app.setStyleSheet(QSS)
import edgeburn.main_window as mw                                          # noqa: E402

OUT = HERE / "img"
OUT.mkdir(exist_ok=True)
W, H = 1680, 920


def settle(sec=0.4):
    t = time.time()
    while time.time() - t < sec:
        app.processEvents()


def save(pm, name):
    pm.save(str(OUT / name))
    print("saved", name, pm.width(), "x", pm.height())


def over(base, widget, gpos):
    """Paint a popup/dialog grab onto a window grab, with a thin outline so it reads as on top."""
    pm = base.copy()
    p = QPainter(pm)
    local = w.mapFromGlobal(gpos)
    shot = widget.grab()
    p.drawPixmap(local, shot)
    p.setPen(QPen(QColor(0, 0, 0, 160), 1))
    p.drawRect(local.x() - 1, local.y() - 1, shot.width() + 1, shot.height() + 1)
    p.end()
    return pm


popup = {}


class PopupMenu(QMenu):
    def exec(self, pos=None, *a):
        popup["menu"] = self
        popup["pos"] = pos
        self.popup(pos)


mw.QMenu = PopupMenu
w = mw.MainWindow()
w.resize(W, H)
w.move(0, 0)
w.show()
w.explorer.set_folder(str(ROOT / "sim" / "ui_project"))
w.load_svg(str(HERE / "demo_plate.svg"), confirmed=True)
for s in w.shapes:                              # leave a margin from the bed corner
    s.x += 10
    s.y += 10
for p in w.presets:
    if p.name in ("Cut", "Double Cut"):
        p.kerf, p.overcut = 0.12, 0.5
w._rebuild()
w.auto_order()
w.canvas.fit(animate=False)
settle(1.2)                                     # thumbnails load in the background
save(w.grab(), "main.png")


def by(n):
    return next(s for s in w.shapes if s.name == n)


# ---- right-click menu on a multi-selection, Style submenu open
ids = [by(n).id for n in ("tag 1", "tag 2", "tag 3")]
w.canvas.select_ids(ids)
w._canvas_sel_changed(ids)
settle()
it = w.canvas.items_by_id[by("tag 2").id]
anchor = w.canvas.viewport().mapToGlobal(w.canvas.mapFromScene(it.mapToScene(it.boundingRect().center())))
w.context_menu(anchor, "canvas", True)
settle()
menu = popup["menu"]
base = w.grab()
shot = over(base, menu, menu.pos())
style = next(a for a in menu.actions() if a.text() == "Style").menu()
sa = next(a for a in menu.actions() if a.text() == "Style")
menu.setActiveAction(sa)
style.popup(menu.pos() + QPoint(menu.sizeHint().width() - 2, menu.actionGeometry(sa).y() - 4))
settle()
shot = over(shot, style, style.pos())
save(shot.copy(anchor.x() - 520, anchor.y() - 330, 1060, 640), "context_menu.png")
style.close()
menu.close()
settle()

# ---- colour-coded cut preview
w.canvas.scene().clearSelection()
w.preview_btn.setChecked(True)
settle(0.6)
w.preview_bar.seek(w.preview_bar.T * 0.62)
settle(0.4)
save(w.grab(), "preview.png")
con = w.tabs.widget(w.console_idx)
ctl = con.mapTo(w, QPoint(0, 0))
save(w.grab().copy(ctl.x(), ctl.y(), con.width(), min(con.height(), 470)), "stream.png")
w.preview_btn.setChecked(False)
settle(0.4)

# ---- bed check: push the hex panel over the edge and catch the dialog
hexes = [by("hex panel").id, by("hex window").id, by("hex score").id]
for sid in hexes:
    w.canvas.items_by_id[sid].moveBy(40, 0)
w.canvas.shapeMoved.emit()
w._recompile()
w.canvas.fit(animate=False)
settle(0.6)


def grab_dialog():
    for tl in app.topLevelWidgets():
        if isinstance(tl, QMessageBox) and tl.isVisible():
            settle(0.2)
            gp = w.mapToGlobal(QPoint((W - tl.width()) // 2, (H - tl.height()) // 2 - 60))
            tl.move(gp)
            settle(0.2)
            save(over(w.grab(), tl, gp), "bed_check.png")
            tl.reject()
            return
    QTimer.singleShot(50, grab_dialog)


QTimer.singleShot(50, grab_dialog)
w._bed_check("run")
for sid in hexes:
    w.canvas.items_by_id[sid].moveBy(-40, 0)
w.canvas.shapeMoved.emit()
w._recompile()
settle()

# ---- presets with kerf / overcut, and the kerf test
from edgeburn.dialogs import PresetDialog, KerfTestDialog       # noqa: E402
d = PresetDialog(w.presets, w)
d.show()
settle(0.4)
save(d.grab(), "presets.png")
d.close()
k = KerfTestDialog(w.presets, "Cut", w)
k.show()
k.measured.setValue(19.88)
settle(0.3)
save(k.grab(), "kerf_test.png")
k.close()

# ---- layers panel close-up with a group open
w.canvas.scene().clearSelection()
gid = next(g for g, n in w.doc.groups.items() if n.name == "gear holes")
w.canvas.select_ids(w.doc.shape_ids_under(gid))
w._canvas_sel_changed(w.doc.shape_ids_under(gid))
settle(0.4)
panel = w.layers
tl = panel.mapTo(w, QPoint(0, 0))
save(w.grab().copy(tl.x(), tl.y(), panel.width(), min(panel.height(), 560)), "layers.png")
# ---- Studio theme + the theme switch's hover preview
from edgeburn import theme                                       # noqa: E402
w.canvas.scene().clearSelection()
w.theme_sw.set_name("studio")
settle(0.8)
save(w.grab(), "studio.png")
w.theme_sw.preview.active = "studio"
w.theme_sw.preview.show()
settle(0.2)
save(w.theme_sw.preview.grab(), "theme_switch.png")
w.theme_sw.preview.hide()
w.theme_sw.set_name("night")
settle(0.4)
print("done")
