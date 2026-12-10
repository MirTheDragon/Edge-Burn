"""Layers panel: Inkscape-style tree of layers, groups and objects.

Click ◉/○ to show or hide, ■/□ to lock or unlock, double-click to rename, drag to restack or move into another
layer or group. Group / Ungroup / New layer / Delete are on the buttons, and a preset can be applied to a whole
layer. Selecting a layer or group selects every object in it on the canvas, so it moves as one.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QShortcut, QPixmap, QPainter, QIcon
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTreeWidget, QTreeWidgetItem, QPushButton,
                               QComboBox, QAbstractItemView, QLabel, QMessageBox, QHeaderView)

from . import theme
from .doc import Doc

ROLE_ID = Qt.UserRole
EYE_ON, EYE_OFF, LOCK_ON, LOCK_OFF = "◉", "○", "■", "□"



def _swatch(col: str, layer: bool, small: bool = False) -> QIcon:
    """A little colour chip for the layers tree: filled square for layers/groups, dot for shapes."""
    pm = QPixmap(12, 12)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(col))
    if small:
        p.drawEllipse(3, 3, 6, 6)
    elif layer:
        p.drawRoundedRect(1, 1, 10, 10, 2, 2)
    else:
        p.drawRoundedRect(2, 2, 8, 8, 2, 2)
    p.end()
    return QIcon(pm)

class _Tree(QTreeWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel

    def dropEvent(self, e):
        super().dropEvent(e)
        self.panel._tree_to_doc()

    def _toggle_hit(self, e):
        it = self.itemAt(e.position().toPoint())
        col = self.columnAt(int(e.position().x()))
        if it is not None and col in (1, 2) and e.button() == Qt.LeftButton:
            self.panel._clicked(it, col)
            return True
        return False

    def mousePressEvent(self, e):
        # eye / lock columns act on press, so fast repeated clicks never turn into a rename or a drag
        if not self._toggle_hit(e):
            super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if not self._toggle_hit(e):
            super().mouseDoubleClickEvent(e)


class LayersPanel(QWidget):
    changed = Signal(str)            # what changed: "structure" | "visibility" | "lock" | "rename" | "preset"
    selectShapes = Signal(list)
    contextRequested = Signal(object)  # global QPoint: right click on the tree

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc: Doc | None = None
        self.shapes = {}
        self.presets = {}
        self.color_of: dict[str, str] = {}      # node id → colour when colouring by layer / group
        self._sync = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 6, 4, 4)
        lay.setSpacing(5)
        self.tree = _Tree(self)
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Layer / object", "", "", "Preset"])
        h = self.tree.header()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, w in ((1, 26), (2, 26), (3, 84)):
            h.setSectionResizeMode(c, QHeaderView.Fixed)
            self.tree.setColumnWidth(c, w)
        h.setStretchLastSection(False)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setDragDropMode(QAbstractItemView.InternalMove)
        self.tree.setDefaultDropAction(Qt.MoveAction)
        self.tree.setAnimated(True)
        self.tree.setIndentation(14)
        self.tree.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.tree.itemChanged.connect(self._renamed)
        self.tree.itemSelectionChanged.connect(self._sel_changed)
        lay.addWidget(self.tree, 1)

        r1 = QHBoxLayout()
        r1.setSpacing(3)
        for text, tip, fn in (("+ Layer", "New layer", self.new_layer),
                              ("Group", "Group selected (Ctrl+G)", self.group),
                              ("Ungroup", "Ungroup (Ctrl+Shift+G or Ctrl+U)", self.ungroup),
                              ("▲", "Raise", lambda: self.restack(-1)),
                              ("▼", "Lower", lambda: self.restack(1)),
                              ("✕", "Delete selected layers / groups / objects (Del)", self.delete)):
            b = QPushButton(text)
            b.setProperty("mini", True)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            if text in ("▲", "▼", "✕"):
                b.setFixedWidth(28)
            r1.addWidget(b, 0 if len(text) < 3 else 1)
        lay.addLayout(r1)
        r2 = QHBoxLayout()
        cap = QLabel("PRESET")
        cap.setProperty("role", "caption")
        r2.addWidget(cap)
        self.preset_cb = QComboBox()
        r2.addWidget(self.preset_cb, 1)
        ap = QPushButton("Apply to layer")
        ap.setToolTip("Give every object in the selected layers/groups this preset")
        ap.clicked.connect(self.apply_preset)
        r2.addWidget(ap)
        lay.addLayout(r2)
        hint = QLabel("◉ show · ■ lock · double-click rename · drag to restack / move between layers")
        hint.setProperty("role", "sub")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context)
        for key, fn in (("Ctrl+G", self.group), ("Ctrl+Shift+G", self.ungroup), ("Ctrl+U", self.ungroup), ("Delete", self.delete)):
            sc = QShortcut(QKeySequence(key), self.tree)
            sc.setContext(Qt.WidgetShortcut)
            sc.activated.connect(fn)

    # ------------------------------------------------------------------ fill
    def set_doc(self, doc: Doc, shapes: list, presets: dict, selected: set | None = None):
        self.doc = doc
        self.shapes = {s.id: s for s in shapes}
        self.presets = presets
        cur = self.preset_cb.currentText()
        self.preset_cb.clear()
        self.preset_cb.addItems(list(presets))
        if cur:
            self.preset_cb.setCurrentText(cur)
        collapsed = {it.data(0, ROLE_ID) for it in self._all_items() if not it.isExpanded()}
        sel = selected if selected is not None else {it.data(0, ROLE_ID) for it in self.tree.selectedItems()}
        self._sync = True
        self.tree.clear()

        def add(parent_item, nid):
            it = QTreeWidgetItem()
            it.setData(0, ROLE_ID, nid)
            if nid in doc.groups:
                g = doc.groups[nid]
                it.setText(0, g.name)
                f = QFont(it.font(0))
                f.setBold(g.kind == "layer")
                it.setFont(0, f)
                gc = self.color_of.get(nid)
                it.setForeground(0, QColor(gc) if gc else QColor(theme.WHITE if g.kind == "layer" else theme.TEXT))
                if gc:
                    it.setIcon(0, _swatch(gc, g.kind == "layer"))
                it.setText(1, EYE_ON if g.visible else EYE_OFF)
                it.setText(2, LOCK_ON if g.locked else LOCK_OFF)
                n = len(doc.shape_ids_under(nid))
                it.setText(3, f"{n} obj")
                it.setForeground(3, QColor(theme.TEXT_DIM))
                it.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsEditable | Qt.ItemIsDragEnabled |
                            Qt.ItemIsDropEnabled)
            else:
                s = self.shapes.get(nid)
                if s is None:
                    return
                it.setText(0, s.name)
                it.setText(1, EYE_ON if s.visible else EYE_OFF)
                it.setText(2, LOCK_ON if s.locked else LOCK_OFF)
                it.setText(3, s.preset)
                if self.color_of.get(nid):
                    it.setIcon(0, _swatch(self.color_of[nid], False, small=True))
                p = presets.get(s.preset)
                if p:
                    it.setForeground(3, QColor(theme.style_color(p.color)))
                it.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsEditable | Qt.ItemIsDragEnabled)
            if nid in doc.groups:
                eff_vis = all(doc.groups[a].visible for a in [nid] + doc.ancestors(nid))
            else:
                eff_vis = doc.visible(nid, self.shapes[nid].visible)
            if not eff_vis:
                it.setForeground(0, QColor(theme.TEXT_DIM))
            for c in (1, 2):
                it.setTextAlignment(c, Qt.AlignCenter)
            it.setForeground(1, QColor(theme.SEL if it.text(1) == EYE_ON else theme.TEXT_DIM))
            it.setForeground(2, QColor(theme.WARN if it.text(2) == LOCK_ON else theme.TEXT_DIM))
            if parent_item is None:
                self.tree.addTopLevelItem(it)
            else:
                parent_item.addChild(it)
            for c in doc.children.get(nid, []) if nid in doc.groups else []:
                add(it, c)
            it.setExpanded(nid not in collapsed)
            if nid in sel:
                it.setSelected(True)

        for c in doc.children.get(None, []):
            add(None, c)
        self._sync = False

    def _all_items(self):
        out = []

        def rec(it):
            out.append(it)
            for i in range(it.childCount()):
                rec(it.child(i))
        for i in range(self.tree.topLevelItemCount()):
            rec(self.tree.topLevelItem(i))
        return out

    def select_shapes(self, ids):
        ids = set(ids)
        cur = set()
        for it in self.tree.selectedItems():
            cur.update(self.doc.shape_ids_under(it.data(0, ROLE_ID)))
        if cur == ids:
            return                     # echo of our own selection (keeps a selected layer/group selected)
        self._sync = True
        for it in self._all_items():
            nid = it.data(0, ROLE_ID)
            it.setSelected(nid in ids and nid not in self.doc.groups)
        self._sync = False

    # ------------------------------------------------------------------ interaction
    def _clicked(self, it, col):
        nid = it.data(0, ROLE_ID)
        if col == 1:
            if nid in self.doc.groups:
                self.doc.groups[nid].visible = not self.doc.groups[nid].visible
            else:
                self.shapes[nid].visible = not self.shapes[nid].visible
            self.changed.emit("visibility")
        elif col == 2:
            if nid in self.doc.groups:
                self.doc.groups[nid].locked = not self.doc.groups[nid].locked
            else:
                self.shapes[nid].locked = not self.shapes[nid].locked
            self.changed.emit("lock")

    def _renamed(self, it, col):
        if self._sync or col != 0:
            return
        nid = it.data(0, ROLE_ID)
        name = it.text(0).strip()
        if not name:
            return
        if nid in self.doc.groups:
            if self.doc.groups[nid].name != name:
                self.doc.groups[nid].name = name
                self.changed.emit("rename")
        elif nid in self.shapes and self.shapes[nid].name != name:
            self.shapes[nid].name = name
            self.changed.emit("rename")

    def _sel_changed(self):
        if self._sync:
            return
        ids = []
        for it in self.tree.selectedItems():
            ids += self.doc.shape_ids_under(it.data(0, ROLE_ID))
        self.selectShapes.emit(list(dict.fromkeys(ids)))

    def _context(self, pos):
        it = self.tree.itemAt(pos)
        if it is None:
            return
        if not it.isSelected():                 # right click outside the selection: act on that row
            self.tree.clearSelection()
            it.setSelected(True)
            self.tree.setCurrentItem(it)
        self.contextRequested.emit(self.tree.viewport().mapToGlobal(pos))

    def selected_nodes(self):
        return self._selected_nodes()

    def _selected_nodes(self):
        sel = [it.data(0, ROLE_ID) for it in self.tree.selectedItems()]
        # drop nodes whose ancestor is also selected
        s = set(sel)
        return [n for n in sel if not any(a in s for a in self.doc.ancestors(n))]

    def _tree_to_doc(self):
        """After a drag & drop, rebuild parent/children from the tree."""
        doc = self.doc

        def rec(item, parent):
            nid = item.data(0, ROLE_ID)
            if nid not in doc.groups and item.childCount():
                # dropped onto an object: Qt nested it — lift children out after it
                for i in range(item.childCount()):
                    rec(item.child(i), parent)
            doc.children.setdefault(parent, []).append(nid)
            doc.parent[nid] = parent
            if nid in doc.groups:
                doc.children[nid] = []
                for i in range(item.childCount()):
                    rec(item.child(i), nid)

        doc.children = {None: []}
        doc.parent = {}
        for g in doc.groups:
            doc.children[g] = []
        for i in range(self.tree.topLevelItemCount()):
            rec(self.tree.topLevelItem(i), None)
        self.changed.emit("structure")

    def new_layer(self):
        self.doc.new_layer()
        self.changed.emit("structure")

    def group(self):
        nodes = self._selected_nodes()
        if not nodes:
            return
        g = self.doc.group(nodes)
        self.changed.emit("structure")
        if g:
            self.set_doc(self.doc, list(self.shapes.values()), self.presets, {g.id})

    def ungroup(self):
        for n in self._selected_nodes():
            if n in self.doc.groups:
                self.doc.ungroup(n)
        self.changed.emit("structure")

    def restack(self, d):
        for n in self._selected_nodes():
            p = self.doc.parent.get(n)
            lst = self.doc.children.get(p, [])
            i = lst.index(n)
            j = max(0, min(len(lst) - 1, i + d))
            lst.insert(j, lst.pop(i))
        self.changed.emit("structure")

    def delete(self):
        nodes = self._selected_nodes()
        if not nodes:
            return
        n_obj = sum(len(self.doc.shape_ids_under(n)) for n in nodes)
        if QMessageBox.question(self, "Delete", f"Delete {len(nodes)} item(s) ({n_obj} object(s)) from the job?") \
                != QMessageBox.Yes:
            return
        self.removed = []
        for n in nodes:
            self.removed += self.doc.remove(n)
        self.changed.emit("delete")

    def apply_preset(self):
        name = self.preset_cb.currentText()
        ids = []
        for n in self._selected_nodes():
            ids += self.doc.shape_ids_under(n)
        for i in ids:
            if i in self.shapes:
                self.shapes[i].preset = name
        if ids:
            self.changed.emit("preset")
