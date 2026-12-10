"""Layers, grouping, right-click menus and the colour-coded preview, run headless.

    python sim/layers_menu_test.py

Exits non-zero on the first failed check. Uses a throwaway settings folder."""
import json
import os
import pathlib
import sys
from PySide6.QtCore import Qt
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
home = tempfile.mkdtemp()
pathlib.Path.home = classmethod(lambda c: pathlib.Path(home))
(pathlib.Path(home) / ".edge_burn").mkdir()
(pathlib.Path(home) / ".edge_burn" / "app.json").write_text(json.dumps({"auto_connect": False}))

from PySide6.QtCore import QPoint                       # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu       # noqa: E402

app = QApplication([])
import edgeburn.main_window as mw                      # noqa: E402

shown = []


class RecordingMenu(QMenu):
    """Records the menu instead of opening it."""
    def exec(self, *a):
        shown.clear()

        def walk(m, pre=""):
            for act in m.actions():
                if not act.isSeparator():
                    shown.append((pre + act.text().split("\t")[0], act.isEnabled(), act.isChecked()))
                    if act.menu():
                        walk(act.menu(), pre + act.text() + " > ")
        walk(self)


mw.QMenu = RecordingMenu
w = mw.MainWindow()
w.resize(1600, 900)
w.show()
w.load_svg(str(HERE / "ui_project" / "layered.svg"), confirmed=True)
app.processEvents()

passed = 0


def check(name, ok, detail=""):
    global passed
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        sys.exit(1)
    passed += 1


def by(n):
    return next(s for s in w.shapes if s.name == n)


def sel(*names):
    ids = [by(n).id for n in names]
    w.canvas.select_ids(ids)
    w._canvas_sel_changed(ids)
    app.processEvents()


def parent_name(n):
    p = w.doc.parent.get(by(n).id)
    return w.doc.groups[p].name if p else None


def tree_rows():
    return [i.text(0) for i in w.layers._all_items()]


# ---- group / ungroup from the canvas selection
sel("panelA", "panelB")
w.group_nodes("canvas")
g = w.doc.parent[by("panelA").id]
check("group two objects", w.doc.groups[g].kind == "group" and w.doc.parent[by("panelB").id] == g)
check("new group sits in the objects' layer", w.doc.groups[w.doc.parent[g]].name == "Cut outlines")
check("grouped objects stay selected", set(w.canvas.selected_ids()) == {by("panelA").id, by("panelB").id})
sel("panelA")
w.ungroup_nodes("canvas")
check("ungroup from one member", parent_name("panelA") == "Cut outlines" and g not in w.doc.groups)

# ---- a whole group selected on the canvas is grouped as a group (not flattened)
holes = w.doc.parent[by("holeA1").id]
sel("holeA1", "holeA2", "logo")
w.group_nodes("canvas")
outer = w.doc.parent[holes]
check("existing group nests inside the new group", w.doc.groups[outer].kind == "group" and
      w.doc.parent[by("logo").id] == outer and w.doc.parent[by("holeA1").id] == holes)
sel("holeA1")
w.ungroup_nodes("canvas")
check("ungroup removes only the nearest group", holes not in w.doc.groups and outer in w.doc.groups and
      w.doc.parent[by("holeA1").id] == outer)
sel("holeA1", "holeA2", "logo")
w.ungroup_nodes("canvas")
check("ungroup the outer group", outer not in w.doc.groups)
sel("panelA")
w.ungroup_nodes("canvas")
check("layers are never ungrouped", parent_name("panelA") == "Cut outlines")

# ---- styles
w.set_style([by("holeA1").id, by("holeA2").id], "Score")
check("restyle selection", by("holeA1").preset == by("holeA2").preset == "Score")
w.select_style("Score")
check("select all of a style", set(w.canvas.selected_ids()) == {by("holeA1").id, by("holeA2").id})

# ---- layers
sel("panelB")
w.move_nodes_to_layer("canvas", None)
lay = w.doc.parent[by("panelB").id]
check("move to a new layer", w.doc.groups[lay].kind == "layer" and lay in w.doc.children[None])
eng = next(gid for gid, gg in w.doc.groups.items() if gg.name == "Engrave")
sel("panelB")
w.move_nodes_to_layer("canvas", eng)
check("move to an existing layer", parent_name("panelB") == "Engrave")

# ---- hide from canvas, show from the Layers list
sel("panelB")
w.set_flag("canvas", "visible", False)
check("hide removes it from the job", not by("panelB").visible and by("panelB").id not in w.job.shape_ids)
it = next(i for i in w.layers._all_items() if i.text(0) == "panelB")
w.layers.tree.clearSelection()
it.setSelected(True)
app.processEvents()
w.set_flag("tree", "visible", True)
check("show again from the Layers list", by("panelB").visible and by("panelB").id in w.job.shape_ids and
      w.canvas.items_by_id[by("panelB").id].isVisible())
sel("panelA")
w.set_flag("canvas", "locked", True)
check("lock", by("panelA").locked and not w.canvas.selected_ids())
w.layers.tree.clearSelection()
next(i for i in w.layers._all_items() if i.text(0) == "panelA").setSelected(True)
w.set_flag("tree", "locked", False)
check("unlock from the Layers list", not by("panelA").locked)

# ---- cut order
sel("panelA")
w.order_selected("last")
check("cut last", w.shapes[-1].name == "panelA")
w.order_selected("first")
check("cut first", w.shapes[0].name == "panelA")

# ---- menus
sel("panelA", "panelB")
w.context_menu(QPoint(0, 0), "canvas", True)
labels = [t for t, _e, _c in shown]
for need in ("Style", "Group", "Ungroup", "Move to layer", "Join into one shape", "Cut order", "Hide", "Lock", "Delete"):
    check(f"canvas menu has {need}", need in labels, str(labels))
check("menu style submenu lists every preset", all(any(t.endswith(p.name) and "Style" in t for t in labels)
                                                     for p in w.presets))
check("Ungroup greyed out outside groups", ("Ungroup", False, False) in shown)
w.canvas.scene().clearSelection()
app.processEvents()
w.layers.tree.clearSelection()
next(i for i in w.layers._all_items() if i.text(0) == "Engrave").setSelected(True)
app.processEvents()
w.context_menu(QPoint(0, 0), "tree", True)
check("Layers-list menu acts on the whole layer", shown[0][0].startswith(f"{len(w.doc.shape_ids_under(eng))} object"), f"{shown[0][0]!r} vs {len(w.doc.shape_ids_under(eng))} {[i.text(0) for i in w.layers.tree.selectedItems()]}")
w.canvas.scene().clearSelection()
w.layers.tree.clearSelection()
app.processEvents()
w.context_menu(QPoint(0, 0), "canvas", False)
check("empty-canvas menu", [t for t, _e, _c in shown] == ["Select all", "Auto-order now", "New layer", "Fit view", "Preview cut"])

# ---- the layers list mirrors the doc after all that
order = []


def rec(p):
    for c in w.doc.children.get(p, []):
        order.append(w.doc.groups[c].name if c in w.doc.groups else next(s.name for s in w.shapes if s.id == c))
        rec(c)


rec(None)
check("Layers list matches the document", tree_rows() == order, f"{tree_rows()} vs {order}")

# ---- colour by layer / group (default)
from edgeburn import theme
w.preview_btn.setChecked(False)
w.set_color_by_group(True)
app.processEvents()
gcol = w.doc.node_colors(list(theme.GROUPS))
groups = list(w.doc.groups)
check("every layer / group gets a colour", all(g in gcol for g in groups))
check("…and neighbours differ", len({gcol[g] for g in groups[:min(len(groups), len(theme.GROUPS))]}) ==
      min(len(groups), len(theme.GROUPS)))
vis = [s for s in w.visible_shapes() if w.preset_map()[s.preset].mode != "skip"]
check("canvas shapes take their group's colour",
      all(w.canvas.color_of.get(s.id) == gcol[w.doc.nearest_group(s.id)] for s in vis if w.doc.nearest_group(s.id)))
items = {it.data(0, Qt.UserRole): it for it in w.layers._all_items()}
check("layers tree shows group names in their colour",
      all(items[g].foreground(0).color().name() == gcol[g].lower() for g in groups if g in items
          and all(w.doc.groups[a].visible for a in [g] + w.doc.ancestors(g))))
check("…and a colour chip on every row", all(not it.icon(0).isNull() for it in items.values()))
w.preview_btn.setChecked(True)
app.processEvents()
w.preview_bar.seek(w.preview_bar.T)
app.processEvents()
want = {w.canvas.color_of[s.id] for s in vis if s.id in w.canvas.color_of}
check("preview follows the group colours", set(w.canvas.sim["burn"]) == want, f"{set(w.canvas.sim['burn'])} vs {want}")
legend = dict(w.canvas.sim_legend)
check("preview legend lists the groups", all(legend.get(w.doc.groups[w.doc.nearest_group(s.id)].name)
                                            == w.canvas.color_of[s.id] for s in vis), str(legend))
w.preview_btn.setChecked(False)
old_theme = theme.NAME
w.set_theme("studio" if old_theme == "night" else "night")
app.processEvents()
check("theme switch recolours the groups", w.canvas.color_of.get(vis[0].id) == w.doc.node_colors(list(theme.GROUPS))[vis[0].id])
w.set_theme(old_theme)

# ---- colour by style (View menu toggle off)
w.act_color_by_group.setChecked(False)
app.processEvents()
w.set_style([by("logo").id], "Engrave")
w.set_style([by("panelB").id], "Double Cut")
w.preview_btn.setChecked(True)
app.processEvents()
w.preview_bar.seek(w.preview_bar.T)
app.processEvents()
pm = w.preset_map()
want = {pm[s.preset].color for s in w.visible_shapes() if pm[s.preset].mode != "skip"}
check("by style: preview draws each style in its own colour", set(w.canvas.sim["burn"]) == want,
      f"{set(w.canvas.sim['burn'])} vs {want}")
legend = dict(w.canvas.sim_legend)
check("by style: legend lists the styles with their colours",
      all(legend.get(p) == pm[p].color for p in ("Engrave", "Double Cut", "Cut", "Score")), str(legend))
w.preview_btn.setChecked(False)
w.act_color_by_group.setChecked(True)
print(f"\n{passed} checks passed")
