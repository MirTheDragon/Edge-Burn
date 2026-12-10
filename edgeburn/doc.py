"""Document structure: Inkscape-style layers and groups over the flat list of shapes.

The tree (layers/groups/shapes, drawing order) is separate from the cut order (MainWindow.shapes), as in
Inkscape where z-order and machine order are different things.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, asdict


@dataclass
class GroupNode:
    id: str
    name: str
    kind: str = "layer"          # "layer" | "group"
    visible: bool = True
    locked: bool = False


class Doc:
    def __init__(self):
        self.groups: dict[str, GroupNode] = {}
        self.children: dict[str | None, list[str]] = {None: []}
        self.parent: dict[str, str | None] = {}
        self.saved_order = False      # file carried Edge Burn's own cut order

    # ------------------------------------------------------------------ building
    def add_group(self, g: GroupNode, parent: str | None = None, index: int | None = None):
        self.groups[g.id] = g
        self.children.setdefault(g.id, [])
        self._insert(g.id, parent, index)

    def add_shape(self, sid: str, parent: str | None = None, index: int | None = None):
        self._insert(sid, parent, index)

    def _insert(self, nid, parent, index):
        lst = self.children.setdefault(parent, [])
        if index is None or index > len(lst):
            lst.append(nid)
        else:
            lst.insert(index, nid)
        self.parent[nid] = parent

    def is_group(self, nid) -> bool:
        return nid in self.groups

    def detach(self, nid):
        p = self.parent.pop(nid, None)
        lst = self.children.get(p, [])
        if nid in lst:
            lst.remove(nid)
        return p

    def move(self, nid, new_parent, index=None):
        if new_parent == nid or (new_parent and nid in self.ancestors(new_parent)):
            return False
        self.detach(nid)
        self._insert(nid, new_parent, index)
        return True

    def remove(self, nid):
        """Remove a node and everything under it. Returns removed shape ids."""
        removed = []
        for c in list(self.children.get(nid, [])):
            removed += self.remove(c)
        self.detach(nid)
        if nid in self.groups:
            del self.groups[nid]
            self.children.pop(nid, None)
        else:
            removed.append(nid)
        return removed

    # ------------------------------------------------------------------ queries
    def ancestors(self, nid) -> list[str]:
        out = []
        p = self.parent.get(nid)
        while p is not None:
            out.append(p)
            p = self.parent.get(p)
        return out

    def shape_ids_under(self, nid) -> list[str]:
        if nid not in self.groups:
            return [nid]
        out = []
        for c in self.children.get(nid, []):
            out += self.shape_ids_under(c)
        return out

    def node_colors(self, palette: list[str]) -> dict[str, str]:
        """Colour per node for "colour by layer / group": every layer and group takes the next palette
        colour in tree order (top to bottom); a shape takes the colour of the group it sits in."""
        out: dict[str, str] = {}
        k = 0

        def walk(nid, inherited):
            nonlocal k
            if nid in self.groups:
                col = palette[k % len(palette)] if palette else inherited
                k += 1
                out[nid] = col
                for c in self.children.get(nid, []):
                    walk(c, col)
            elif inherited:
                out[nid] = inherited

        for c in self.children.get(None, []):
            walk(c, None)
        return out

    def nearest_group(self, nid) -> str | None:
        p = self.parent.get(nid)
        return p if p in self.groups else None

    def all_shape_ids(self) -> list[str]:
        out = []
        for c in self.children.get(None, []):
            out += self.shape_ids_under(c)
        return out

    def visible(self, sid, own: bool = True) -> bool:
        return own and all(self.groups[a].visible for a in self.ancestors(sid))

    def locked(self, sid, own: bool = False) -> bool:
        return own or any(self.groups[a].locked for a in self.ancestors(sid))

    def top_layer(self) -> str | None:
        for c in self.children.get(None, []):
            if c in self.groups and self.groups[c].kind == "layer":
                return c
        return None

    # ------------------------------------------------------------------ maintenance
    def sync(self, shape_ids: list[str], default_parent: str | None = None):
        """Drop ids of shapes that no longer exist; put new shapes in default_parent."""
        live = set(shape_ids)
        for nid in [n for n in list(self.parent) if n not in self.groups and n not in live]:
            self.detach(nid)
        if default_parent not in self.groups:
            default_parent = self.top_layer()
        for sid in shape_ids:
            if sid not in self.parent:
                self.add_shape(sid, default_parent)

    def new_layer(self, name=None) -> GroupNode:
        n = sum(1 for g in self.groups.values() if g.kind == "layer") + 1
        g = GroupNode("g_" + uuid.uuid4().hex[:8], name or f"Layer {n}", "layer")
        self.add_group(g, None, 0)
        return g

    def group(self, ids: list[str], name="Group") -> GroupNode | None:
        if not ids:
            return None
        parent = self.parent.get(ids[0])
        siblings = self.children.get(parent, [])
        index = min((siblings.index(i) for i in ids if i in siblings), default=None)
        g = GroupNode("g_" + uuid.uuid4().hex[:8], name, "group")
        self.add_group(g, parent, index)
        for i in ids:
            if i != g.id and g.id not in self.ancestors(i):
                self.move(i, g.id)
        return g

    def ungroup(self, gid):
        if gid not in self.groups:
            return
        parent = self.parent.get(gid)
        idx = self.children.get(parent, []).index(gid)
        for k, c in enumerate(list(self.children.get(gid, []))):
            self.move(c, parent, idx + k)
        self.detach(gid)
        del self.groups[gid]
        self.children.pop(gid, None)

    def to_dict(self):
        return {"groups": [asdict(g) for g in self.groups.values()],
                "children": {("" if k is None else k): v for k, v in self.children.items()}}

    @staticmethod
    def from_dict(d) -> "Doc":
        doc = Doc()
        for g in d.get("groups", []):
            doc.groups[g["id"]] = GroupNode(**g)
        for k, v in d.get("children", {}).items():
            key = None if k == "" else k
            doc.children[key] = list(v)
            for c in v:
                doc.parent[c] = key
        doc.children.setdefault(None, [])
        return doc
