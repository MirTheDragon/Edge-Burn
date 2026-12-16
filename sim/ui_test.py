"""Full interface test: drives the real Edge Burn window with mouse/keyboard events, checks the results,
measures how long each animation frame takes, and records a video of the whole run.

python sim/ui_test.py <project folder> [out_dir]
"""
from __future__ import annotations

import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
SRC = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, "ui_project")
OUT = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.join(os.path.dirname(HERE), "ui_test_out")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
home = tempfile.mkdtemp()
import pathlib  # noqa: E402
pathlib.Path.home = classmethod(lambda cls: pathlib.Path(home))
import json  # noqa: E402
(pathlib.Path(home) / ".edge_burn").mkdir()
(pathlib.Path(home) / ".edge_burn" / "app.json").write_text(json.dumps({"auto_connect": False}))
PROJ = os.path.join(home, "proj")
shutil.copytree(SRC, PROJ)

from PySide6.QtCore import Qt, QPoint, QPointF, QElapsedTimer, QEvent  # noqa: E402
from PySide6.QtGui import QPainter, QColor, QFont, QMouseEvent, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from edgeburn.theme import QSS  # noqa: E402
from edgeburn import model  # noqa: E402

# auto-answer confirmations (recorded so we can check they were asked)
asked = []
QMessageBox.question = staticmethod(lambda parent, title, text, *a, **k: (asked.append(title), QMessageBox.Yes)[1])
_orig_exec = QMessageBox.exec


def _box_exec(self):
    asked.append(self.windowTitle())
    for b in self.buttons():
        if b.text().startswith("Save as"):
            b.click()
            return 0
    return _orig_exec(self)


QMessageBox.exec = _box_exec

app = QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(QSS)
from edgeburn.main_window import MainWindow  # noqa: E402

w = MainWindow()
w.resize(1600, 960)
w.show()

os.makedirs(OUT, exist_ok=True)
frames_dir = os.path.join(OUT, "frames")
shutil.rmtree(frames_dir, ignore_errors=True)
os.makedirs(frames_dir)
results: list[tuple[str, bool, str]] = []
timing: dict[str, list[float]] = {}
caption = [""]
nframe = [0]


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)


def frame():
    img = w.grab().toImage().scaledToWidth(1280, Qt.SmoothTransformation)
    p = QPainter(img)
    if caption[0]:
        f = QFont("DejaVu Sans")
        f.setPixelSize(17)
        f.setBold(True)
        p.setFont(f)
        r = img.rect().adjusted(0, img.height() - 44, 0, 0)
        p.fillRect(r, QColor(8, 8, 10, 225))
        p.setPen(QColor("#e3122b"))
        p.drawText(r.adjusted(16, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, "TEST  ")
        p.setPen(QColor("#f2f2f5"))
        p.drawText(r.adjusted(80, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, caption[0])
    p.end()
    img.save(os.path.join(frames_dir, f"f{nframe[0]:05d}.jpg"), "JPG", 88)
    nframe[0] += 1


def run(sec, rec=True, until=None):
    """Spin the event loop for sec seconds, recording ~25 fps."""
    end = time.monotonic() + sec
    last = 0.0
    while time.monotonic() < end:
        app.processEvents()
        if rec and time.monotonic() - last >= 0.04:
            frame()
            last = time.monotonic()
        if until and until():
            break
        time.sleep(0.002)


def say(text, hold=0.6):
    caption[0] = text
    print("\n== " + text, flush=True)
    run(hold)


def timed_repaints(label, n_until, step, record=True):
    """Advance an animation frame by frame and time what Qt really does for it: event handling, layout and
    repainting the regions that changed (frame capture for the video is outside the timing)."""
    t = QElapsedTimer()
    out = []
    k = 0
    while not n_until() and k < 2000:
        step()
        t.start()
        app.processEvents()
        out.append(t.nsecsElapsed() / 1e6)
        if record:
            frame()
        k += 1
    timing.setdefault(label, []).extend(out)
    return out


def slide_fps(panel, label):
    """Unrecorded slide out + in at real speed: how many frames the 240 ms animation actually gets."""
    steps = []
    panel.widthChanged.connect(lambda v: steps.append(time.monotonic()))
    t = QElapsedTimer()
    costs = []
    for _ in range(2):
        panel.toggle()
        end = time.monotonic() + 0.6
        while time.monotonic() < end:
            t.start()
            app.processEvents()
            ms = t.nsecsElapsed() / 1e6
            if ms > 0.5:
                costs.append(ms)
            time.sleep(0.001)
    panel.widthChanged.disconnect()
    panel.widthChanged.connect(lambda _: w._place_dro())
    timing[label] = costs
    return len(steps) / 2


def click_card(name):
    ex = w.explorer
    path = os.path.join(PROJ, name)
    r = ex.card_rect(path)
    if r is None:
        return False
    ex.list.scrollToItem(next(ex.list.item(i) for i in range(ex.list.count())
                              if ex.list.item(i).data(Qt.UserRole) == path))
    run(0.15)
    r = ex.card_rect(path)
    QTest.mouseClick(ex.list.viewport(), Qt.LeftButton, Qt.NoModifier, r.center())
    run(0.5)
    return True


def tree_item(name):
    for it in w.layers._all_items():
        if it.text(0) == name:
            return it
    return None


def click_tree(name, col=0, mods=Qt.NoModifier):
    run(0.5)                      # clicks a person makes, not a double-click
    it = tree_item(name)
    t = w.layers.tree
    t.scrollToItem(it)
    r = t.visualItemRect(it)
    x = sum(t.columnWidth(c) for c in range(col)) + (t.columnWidth(col) // 2 if col else 40)
    QTest.mouseClick(t.viewport(), Qt.LeftButton, mods, QPoint(x, r.center().y()))
    run(0.25)


def canvas_pt(x, y):
    return w.canvas.mapFromScene(QPointF(x, y))


def drag_canvas(p0, p1, steps=12):
    vp = w.canvas.viewport()

    def ev(t, pos, btns):
        e = QMouseEvent(t, QPointF(pos), QPointF(vp.mapToGlobal(pos)), Qt.LeftButton, btns, Qt.NoModifier)
        QApplication.sendEvent(vp, e)
    ev(QEvent.MouseButtonPress, p0, Qt.LeftButton)
    for i in range(1, steps + 1):
        pos = QPoint(p0.x() + (p1.x() - p0.x()) * i // steps, p0.y() + (p1.y() - p0.y()) * i // steps)
        ev(QEvent.MouseMove, pos, Qt.LeftButton)
        run(0.03)
    ev(QEvent.MouseButtonRelease, p1, Qt.NoButton)
    run(0.3)


# ====================================================================== the test
run(0.8)
say("Project explorer: open a folder of vector files")
w.explorer.set_folder(PROJ)
run(20, until=lambda: w.explorer.list.count() >= 5 and w.explorer.previews_settled() and
    all(w.explorer.card(w.explorer.list.item(i).data(Qt.UserRole)) is not None for i in range(w.explorer.list.count())))
run(0.6)
files = [w.explorer.list.item(i).data(Qt.UserRole) for i in range(w.explorer.list.count())]
check("explorer lists vector files as cards", len(files) == 5, f"{len(files)} cards")
check("subfolder shown as chip", w.explorer.dirs.count() == 1 and w.explorer.dirs.isVisible())
check("natural sort (cut1, cut2 before layered)",
      [os.path.basename(f) for f in files][:2] == ["cut1.svg", "cut2.svg"])
check("thumbnails rendered", all(w.explorer.card(f) is not None for f in files), f"{len(w.explorer.cache)} thumbs")

say("Click cards to switch between files")
for name in ("cut1.svg", "panels.svg", "layered.svg", "panels.svg"):
    click_card(name)
    run(0.5)
check("clicking a card opens it", os.path.basename(w.current_file) == "panels.svg" and len(w.shapes) == 48,
      f"{os.path.basename(w.current_file)}, {len(w.shapes)} shapes")


def inner_first_ok():
    """Every shape that sits inside another must come earlier in the cut order."""
    vis = w.visible_shapes()
    idx = {s.id: i for i, s in enumerate(vis)}
    bad = 0
    for a in vis:
        for b in vis:
            if a is not b and model.contains(a, b) and idx[b.id] > idx[a.id]:
                bad += 1
    return bad


check("import auto-ordered: holes before their panel", inner_first_ok() == 0)

say("Auto order: bottom → top, right → left")
w.order_cb.setCurrentIndex(w.order_cb.findData("bottom_rl"))
w.engrave_first.setChecked(False)
w.auto_order()
run(0.8)
vis = w.visible_shapes()
first = vis[0].bbox()
check("bottom-right part is cut first", first[1] < 20 and first[0] > 200, f"first shape bbox {first[:2]}")
check("inner-before-outer held after re-order", inner_first_ok() == 0)

say("Live cut preview at 5×: watch the sort order")
QTest.mouseClick(w.preview_btn, Qt.LeftButton)
run(0.4)
check("preview bar slid in", w.preview_bar.maximumHeight() == w.preview_bar.full_h)
bar = w.preview_bar
bar.set_playing(False)
bar.speed = 5
bar.grp.button(5).setChecked(True)
T = bar.T
prev_t = [0.0]


def step5():
    bar.seek(bar.t + 0.033 * 5)


timed_repaints("preview 5× frame", lambda: bar.t >= min(T, 14.0), step5)
check("5× preview advances the head", w.canvas.sim["k"] > 0 and sum(p.elementCount() for p in w.canvas.sim["burn"].values()) > 0,
      f"t={bar.t:.1f}s of {T:.0f}s")
order_seen = []
for seg in w.job.timeline:
    if seg[0] and (not order_seen or order_seen[-1] != seg[7]):
        order_seen.append(seg[7])
check("preview follows the cut order exactly", order_seen == sorted(order_seen), f"{len(order_seen)} shapes")

say("Live cut preview at 10×")
bar.grp.button(10).click()
check("speed 10× selected", bar.speed == 10)
timed_repaints("preview 10× frame", lambda: bar.t >= min(T, 40.0), lambda: bar.seek(bar.t + 0.033 * 10))
say("Scrub the timeline back and forth")
for frac in (0.8, 0.3, 0.95, 0.5):
    bar.slider.setValue(int(frac * 10000))
    bar.seek(frac * T)
    run(0.25)
check("scrubbing backwards rebuilds the burn path", abs(bar.t - 0.5 * T) < 0.01 and w.canvas.sim["k"] > 0)
bar.set_playing(True)
run(1.2)
check("real-time playback runs", bar.playing and bar.t > 0.5 * T)
w.canvas.setFocus()
QTest.keyClick(w.canvas, Qt.Key_Escape)
run(0.6)
check("Esc closes preview, bar slides away", not w.preview_btn.isChecked() and w.preview_bar.maximumHeight() == 0
      and w.canvas.sim is None)

say("Sliding panels: hide the left panel")
lp, rp = w.left_panel, w.right_panel
lp.toggle()
timed_repaints("left panel slide", lambda: lp.anim.state() != lp.anim.State.Running and lp.width() == 0,
               lambda: None)
check("left panel slides closed", lp.width() == 0)
say("…and the layers panel")
rp.toggle()
timed_repaints("right panel slide", lambda: rp.anim.state() != rp.anim.State.Running and rp.width() == 0,
               lambda: None)
check("layers panel slides closed", rp.width() == 0)
check("canvas takes the freed space", w.canvas.width() > 1450, f"canvas {w.canvas.width()} px")
w.canvas.fit()
run(0.6)
say("Bring both panels back (keyboard Ctrl+[ and Ctrl+])")
QTest.keyClick(w, Qt.Key_BracketLeft, Qt.ControlModifier)
run(0.1)
QTest.keyClick(w, Qt.Key_BracketRight, Qt.ControlModifier)
timed_repaints("both panels slide in", lambda: lp.anim.state() != lp.anim.State.Running and
               rp.anim.state() != rp.anim.State.Running, lambda: None)
check("panels restored to full width", lp.width() == lp.full and rp.width() == rp.full)
check("DRO stays in the canvas corner", w.dro.x() + w.dro.width() <= w.canvas.width() and
      w.dro.x() > w.canvas.width() * 0.6)
w.canvas.fit()
run(0.6)

say("Edit: move a part on the canvas → layout becomes unsaved")
probe = next(s for s in w.shapes if s.bbox()[0] < 20 and s.bbox()[1] > 100)
pb = probe.bbox()
p0 = canvas_pt(pb[0], (pb[1] + pb[3]) / 2)
part = w.canvas.itemAt(p0).shape_ref
b = part.bbox()
x0 = part.x
vp = w.canvas.viewport()
QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, p0)
for i in range(1, 16):
    QTest.mouseMove(vp, p0 + QPoint(4 * i, -2 * i))
    run(0.03)
QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, p0 + QPoint(60, -30))
run(0.4)
check("dragging moves the shape", abs(part.x - x0) > 3, f"dx={part.x - x0:.1f} mm")
check("explorer card shows unsaved", w.dirty and w.explorer.dirty and w.windowTitle().endswith("*"))
check("save button names the next file", w.explorer.save_btn.text() == "Save as panels2.svg",
      w.explorer.save_btn.text())

say("Switch file with unsaved changes → offered 'Save as panels2.svg'")
asked.clear()
click_card("cut2.svg")
run(0.8)
check("asked before discarding changes", "Unsaved changes" in asked)
check("saved as next number", os.path.exists(os.path.join(PROJ, "panels2.svg")))
check("then opened the clicked file", os.path.basename(w.current_file) == "cut2.svg")
run(10, until=lambda: w.explorer.previews_settled())

say("Reopen panels2.svg: position, presets and order come back")
click_card("panels2.svg")
moved = [s for s in w.shapes if abs(s.bbox()[0] - (b[0] + part.x - x0)) < 0.2]
check("moved part reloaded at its new position", bool(moved))

say("Save as next again → panels3.svg")
w.shapes[0].x += 1
w._mark_dirty()
QTest.mouseClick(w.explorer.save_btn, Qt.LeftButton)
run(0.8)
check("increment: panels2 → panels3", os.path.basename(w.current_file) == "panels3.svg")
w.shapes[0].x += 1
w._mark_dirty()
w.current_file = os.path.join(PROJ, "plate.svg")
w._update_title()
check("no number → adds 2", w.explorer.save_btn.text() == "Save as plate2.svg", w.explorer.save_btn.text())
w.current_file = os.path.join(PROJ, "panels3.svg")
w.dirty = False
w._update_title()

say("Delete a file from the explorer (with Yes confirm)")
asked.clear()
w.delete_file(os.path.join(PROJ, "cut2.svg"))
run(0.8)
check("delete asks for confirmation", "Delete file" in asked)
check("file removed and card gone", not os.path.exists(os.path.join(PROJ, "cut2.svg")) and
      w.explorer.card_rect(os.path.join(PROJ, "cut2.svg")) is None)

say("Layers: open the Inkscape file with layers & groups")
click_card("layered.svg")
run(0.4)
names = [it.text(0) for it in w.layers._all_items()]
check("layers + nested group imported", names[:3] == ["Cut outlines", "panelA", "holes A"], ", ".join(names[:6]))
check("hidden Inkscape layer stays hidden and out of the job",
      not w.doc.groups["layer3"].visible and all(s.name != "note" for s in w.visible_shapes()))
n_before = len(w.visible_shapes())

say("Hide the Engrave layer with the eye")
click_tree("Engrave", 1)
check("eye toggles layer off", not w.doc.groups["layer2"].visible and len(w.visible_shapes()) == n_before - 1)
check("hidden layer's shapes leave the canvas", not w.canvas.items_by_id[
    next(s.id for s in w.shapes if s.name == "logo")].isVisible())
click_tree("Engrave", 1)
check("eye toggles back on", len(w.visible_shapes()) == n_before)

say("Lock a layer: its objects can't be selected or dragged")
click_tree("Cut outlines", 2)
pa = next(s for s in w.shapes if s.name == "panelA")
it = w.canvas.items_by_id[pa.id]
check("locked → not selectable", not (it.flags() & it.GraphicsItemFlag.ItemIsSelectable))
click_tree("Cut outlines", 2)
it = w.canvas.items_by_id[pa.id]
check("unlock restores", bool(it.flags() & it.GraphicsItemFlag.ItemIsSelectable))

say("Select a group → all its objects select on the canvas")
click_tree("holes A")
sel = set(w.canvas.selected_ids())
holes = {s.id for s in w.shapes if s.name.startswith("holeA")}
check("group selection selects its objects", sel == holes, f"{len(sel)} selected")

say("Group panelA + panelB (Ctrl+G), rename, ungroup")
click_tree("panelA")
click_tree("panelB", 0, Qt.ControlModifier)
QTest.keyClick(w.layers.tree, Qt.Key_G, Qt.ControlModifier)
run(0.4)
newg = [g for g in w.doc.groups.values() if g.kind == "group" and g.name == "Group"]
check("Ctrl+G makes a group", len(newg) == 1 and len(w.doc.shape_ids_under(newg[0].id)) == 2)
gi = tree_item("Group")
gi.setText(0, "Side panels")
run(0.3)
check("rename by editing", w.doc.groups[newg[0].id].name == "Side panels")
click_tree("Side panels")
QTest.keyClick(w.layers.tree, Qt.Key_G, Qt.ControlModifier | Qt.ShiftModifier)
run(0.4)
check("Ctrl+Shift+G ungroups", newg[0].id not in w.doc.groups and tree_item("panelA") is not None)

say("Move an object to another layer (drag & drop in the tree)")
t = w.layers.tree
src = tree_item("logo")
dst = tree_item("Cut outlines")
t.setCurrentItem(src)
parent_item = src.parent()
parent_item.removeChild(src)
dst.addChild(src)
t._Tree__dummy = None
w.layers._tree_to_doc()
run(0.4)
logo = next(s for s in w.shapes if s.name == "logo")
check("object moved into 'Cut outlines'", w.doc.parent[logo.id] == "layer1")

say("Apply a preset to a whole layer")
click_tree("Cut outlines")
w.layers.preset_cb.setCurrentText("Score")
w.layers.apply_preset()
run(0.4)
ids = w.doc.shape_ids_under("layer1")
check("every object in the layer got the preset", all(next(s for s in w.shapes if s.id == i).preset == "Score"
                                                      for i in ids), f"{len(ids)} objects")

say("New layer via button")
before = len(w.doc.groups)
w.layers.new_layer()
run(0.3)
check("+ Layer adds a layer on top", len(w.doc.groups) == before + 1 and
      w.doc.groups[w.doc.children[None][0]].name.startswith("Layer"))

say("Save keeps layers → reopen → same tree")
w.save_next()
saved = w.current_file
run(0.4)
w.load_svg(saved, confirmed=True)
run(0.4)
check("layers survive save + reopen", any(g.name == "Notes (hidden)" and not g.visible for g in w.doc.groups.values())
      and next(s for s in w.shapes if s.name == "logo").preset == "Score")

say("Numpad jog mode indicator (Ctrl+5)")
QTest.keyClick(w.canvas, Qt.Key_5, Qt.ControlModifier | Qt.KeypadModifier)
run(0.5)
check("Ctrl+5 turns numpad jog on", w.numpad.enabled and "NUMPAD" in w.sb_jog.text())
QTest.keyClick(w.canvas, Qt.Key_5, Qt.ControlModifier | Qt.KeypadModifier)
run(0.3)

say("Align on a cut corner: pick a corner on the canvas")
w.align_dialog()
run(0.4)
pa = next(s for s in w.shapes if s.name == "panelA")
bx = pa.bbox()
w.canvas.start_pick()
pt = canvas_pt(bx[0] + 0.5, bx[3] - 0.4)
QTest.mouseClick(w.canvas.viewport(), Qt.LeftButton, Qt.NoModifier, pt)
run(0.6)
check("click snaps to the nearest corner", w.align_dlg.pt is not None and
      abs(w.align_dlg.pt[0] - bx[0]) < 0.01 and abs(w.align_dlg.pt[1] - bx[3]) < 0.01,
      f"{w.align_dlg.pt}")
w.align_dlg.reject()
run(0.4)

say("Real-speed slide timing (not recorded)")
fps_l = slide_fps(lp, "left panel slide (real speed)")
fps_r = slide_fps(rp, "layers panel slide (real speed)")
check("left panel slide is smooth", fps_l >= 10, f"{fps_l:.0f} frames in 240 ms")
check("layers panel slide is smooth", fps_r >= 10, f"{fps_r:.0f} frames in 240 ms")
run(0.5)
say("Explorer scroll + thumbnails for the whole folder")
ex = w.explorer
timed_repaints("explorer scroll", lambda: ex.list.verticalScrollBar().value() >= ex.list.verticalScrollBar().maximum(),
               lambda: ex.list.verticalScrollBar().setValue(ex.list.verticalScrollBar().value() + 12))
caption[0] = "Done"
run(1.0)

# ====================================================================== report
lines = ["# Edge Burn — interface test", "",
         f"{sum(ok for _, ok, _ in results)}/{len(results)} checks passed.", "",
         "| # | check | result | detail |", "|---|---|---|---|"]
for i, (n, ok, d) in enumerate(results, 1):
    lines.append(f"| {i} | {n} | {'PASS' if ok else '**FAIL**'} | {d} |")
lines += ["", "## Frame times (ms per frame: event handling + layout + repaint of what changed, 1600×960)", "",
          "| animation | frames | median | 95th pct | max |", "|---|---|---|---|---|"]
for k, v in timing.items():
    if v:
        s = sorted(v)
        lines.append(f"| {k} | {len(v)} | {statistics.median(s):.1f} | {s[int(len(s) * 0.95) - 1]:.1f} | "
                     f"{s[-1]:.1f} |")
lines += ["", "A frame budget of 16.7 ms is 60 fps. These numbers come from software rendering in a headless "
              "test VM (no GPU), so a Windows desktop will normally be faster."]
open(os.path.join(OUT, "UI_TEST.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("\n".join(lines[-12:]))
mp4 = os.path.join(OUT, "ui_test.mp4")
import shutil as _sh
if _sh.which("ffmpeg"):                                   # the video is a nicety; the report above is the result
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "25", "-i", os.path.join(frames_dir, "f%05d.jpg"),
                    "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-crf", "24", mp4])
    print("video:", mp4, "frames:", nframe[0])
else:
    print("no ffmpeg here: video skipped; frames:", nframe[0])
