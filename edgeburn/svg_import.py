"""SVG ⇄ Edge Burn.

Import: shapes in mm (Y up), plus the layer/group tree. Geometry comes from svgelements, which resolves units,
viewBox and transforms. Inkscape attributes (layer labels, hidden layers, locks) and Edge Burn's own data-ec-*
attributes are read from the raw XML first, because svgelements cascades them onto children and drops hidden
elements.

Export: an Inkscape-compatible SVG with the bed as the page, layers kept, and cut presets/order stored as
data-ec-* attributes, so a saved layout reopens exactly as it was saved.
"""
from __future__ import annotations

import io
import math
import re
import sys
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from svgelements import (SVG, Path, Shape as SvgShape, Group, Move, Line, Close, CubicBezier,
                         QuadraticBezier, Arc)

from .model import Shape, bbox, is_closed
from .doc import Doc, GroupNode

PX_TO_MM = 25.4 / 96.0
MAX_POINTS = 1_000_000      # bigger files are refused with a clear message instead of using GBs of memory
MAX_SHAPES = 30_000         # separate shapes (each one is an object in the editor: ~20 KB, and work to draw)
PREVIEW_MAX_POINTS = 500_000  # preview cards: lower, so browsing a folder never costs more than a few 100 MB
MAX_DEPTH = 5000            # group nesting


class Cancelled(Exception):
    """import_svg(cancel=…) said stop (e.g. a preview, when a job starts)."""


class TooBig(ValueError):
    """The file would need more points (or memory) than Edge Burn allows. Message is shown to the user."""

    def __init__(self, points: int, limit: int, what: str = "points"):
        self.points, self.limit = points, limit
        how = {"points": "Simplify it in your design program (Inkscape: Path ▸ Simplify), or split it into smaller files.",
               "separate shapes": "Combine shapes in your design program (Inkscape: Path ▸ Combine), or split the file.",
               }.get(what, "Split the job into smaller files in the program that made it.")
        super().__init__(f"too detailed: about {points:,} {what} (Edge Burn's limit is {limit:,}). {how}")


_NUM = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
_CMD = re.compile(r"[MLHVCSQTAZmlhvcsqtaz]")


def _point_fn(seg):
    """Fast evaluator for a curve segment (svgelements' point() costs ~25 µs a call; this ~1 µs)."""
    try:
        if isinstance(seg, CubicBezier):
            x0, y0 = float(seg.start.x), float(seg.start.y)
            x1, y1 = float(seg.control1.x), float(seg.control1.y)
            x2, y2 = float(seg.control2.x), float(seg.control2.y)
            x3, y3 = float(seg.end.x), float(seg.end.y)

            def f(t):
                u = 1.0 - t
                a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
                return a * x0 + b * x1 + c * x2 + d * x3, a * y0 + b * y1 + c * y2 + d * y3
            return f
        if isinstance(seg, QuadraticBezier):
            x0, y0 = float(seg.start.x), float(seg.start.y)
            x1, y1 = float(seg.control.x), float(seg.control.y)
            x2, y2 = float(seg.end.x), float(seg.end.y)

            def f(t):
                u = 1.0 - t
                a, b, c = u * u, 2 * u * t, t * t
                return a * x0 + b * x1 + c * x2, a * y0 + b * y1 + c * y2
            return f
        if isinstance(seg, Arc) and not (seg.start == seg.end and seg.sweep == 0):
            t0, sw = float(seg.get_start_t()), float(seg.sweep)
            rot = float(seg.get_rotation())
            a, b = float(seg.rx), float(seg.ry)
            cx, cy = float(seg.center.x), float(seg.center.y)
            cr, sr = math.cos(rot), math.sin(rot)
            sx, sy, ex, ey = float(seg.start.x), float(seg.start.y), float(seg.end.x), float(seg.end.y)

            def f(t):
                if t <= 0.0:
                    return sx, sy
                if t >= 1.0:
                    return ex, ey
                ang = t0 + sw * t
                ct, st = math.cos(ang), math.sin(ang)
                return cx + a * ct * cr - b * st * sr, cy + a * ct * sr + b * st * cr
            return f
    except Exception:
        pass

    def slow(t):
        q = seg.point(t)
        return float(q.x), float(q.y)
    return slow
CURVE_TOL_MM = 0.01        # max distance between the true curve and its straight segments (beam is ~0.08 mm)
MIN_SEG_MM = 0.05


def _adaptive(seg, tol_mm=None):
    """Flatten a curve/arc with as few lines as possible while staying within CURVE_TOL_MM of the true curve.
    Fewer lines = less to stream: dense curves no longer starve a slow WiFi link."""
    tol = (tol_mm or CURVE_TOL_MM) / PX_TO_MM
    minseg = MIN_SEG_MM / PX_TO_MM
    out = []

    pt = _point_fn(seg)

    def rec(t0, p0, t1, p1, depth):
        tm = (t0 + t1) / 2
        pm = pt(tm)
        # deviation of the curve midpoint (and quarter points) from the chord
        def dev(q):
            vx, vy = p1[0] - p0[0], p1[1] - p0[1]
            L = (vx * vx + vy * vy) ** 0.5
            if L < 1e-12:
                return ((q[0] - p0[0]) ** 2 + (q[1] - p0[1]) ** 2) ** 0.5
            return abs((q[0] - p0[0]) * vy - (q[1] - p0[1]) * vx) / L
        err = max(dev(pm), dev(pt((t0 + tm) / 2)), dev(pt((tm + t1) / 2)))
        chord = ((p1[0] - p0[0]) ** 2 + (p1[1] - p0[1]) ** 2) ** 0.5
        if depth < 18 and (depth < 2 or err > tol) and chord > minseg:
            rec(t0, p0, tm, pm, depth + 1)
            rec(tm, pm, t1, p1, depth + 1)
        else:
            out.append(p1)

    rec(0.0, pt(0.0), 1.0, pt(1.0), 0)
    return out
INK = "{http://www.inkscape.org/namespaces/inkscape}"
SODI = "{http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd}"
SHAPE_TAGS = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}


def _flatten(path: Path) -> list[list[tuple[float, float]]]:
    polys, cur, start = [], [], None
    for seg in path:
        if isinstance(seg, Move):
            if len(cur) > 1:
                polys.append(cur)
            cur = [(float(seg.end.x), float(seg.end.y))]
            start = cur[0]
        elif isinstance(seg, Close):
            if cur and start is not None:
                cur.append(start)
                polys.append(cur)
            cur = []
        elif isinstance(seg, Line):
            if not cur:
                cur = [(float(seg.start.x), float(seg.start.y))]
                start = cur[0]
            cur.append((float(seg.end.x), float(seg.end.y)))
        else:
            if not cur:
                cur = [(float(seg.start.x), float(seg.start.y))]
                start = cur[0]
            cur += _adaptive(seg)
    if len(cur) > 1:
        polys.append(cur)
    return polys


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _hidden(el) -> bool:
    if el.get("display") == "none" or el.get("visibility") in ("hidden", "collapse"):
        return True
    return bool(re.search(r"display\s*:\s*none", el.get("style", "")))


def _scan_raw(data: bytes):
    """Give every element an id, record its own (non-inherited) attributes, un-hide hidden elements so the
    geometry parser keeps them. Returns (patched bytes, info by id, root info)."""
    parser = ET.XMLParser()                         # fed in 1 MB chunks: one parse call over a 60 MB file holds
    for i in range(0, len(data), 1 << 20):          # Python's lock (and freezes the window) for seconds
        parser.feed(data[i:i + (1 << 20)])
    root = parser.close()
    tree = ET.ElementTree(root)
    info: dict[str, dict] = {}
    n = 0
    est = 0                                         # rough point count, before the expensive parse
    n_shapes = 0
    depth, stack = 0, [(root, 0)]
    while stack:                                    # nesting depth, without recursion
        el, d = stack.pop()
        depth = max(depth, d)
        stack.extend((c, d + 1) for c in el)
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "path":
            d = el.get("d", "")
            est += max(sum(1 for _ in _NUM.finditer(d)) // 2, sum(1 for _ in _CMD.finditer(d)))
        elif tag in ("polyline", "polygon"):
            est += sum(1 for _ in _NUM.finditer(el.get("points", ""))) // 2
        elif tag in SHAPE_TAGS:
            est += 5
        if tag in SHAPE_TAGS:
            n_shapes += 1
        if tag not in SHAPE_TAGS and tag != "g":
            continue
        if not el.get("id"):
            n += 1
            el.set("id", f"ec_auto_{n}")
        hid = _hidden(el)
        info[el.get("id")] = {
            "label": el.get(INK + "label"), "layer": el.get(INK + "groupmode") == "layer",
            "hidden": hid or el.get("data-ec-visible") == "0",
            "locked": el.get(SODI + "insensitive") == "true" or el.get("data-ec-locked") == "1",
            "preset": el.get("data-ec-preset"), "order": el.get("data-ec-order"),
        }
        if hid:
            el.set("style", re.sub(r"display\s*:\s*none", "display:inline", el.get("style", "")))
            if el.get("display") == "none":
                el.set("display", "inline")
            if el.get("visibility") in ("hidden", "collapse"):
                el.set("visibility", "visible")
    rinfo = {"bed_h": root.get("data-ec-bed-h"), "points": est, "depth": depth, "shapes": n_shapes}
    if depth > MAX_DEPTH:
        raise ValueError(f"groups are nested {depth:,} deep (Edge Burn supports up to {MAX_DEPTH:,})")
    buf = io.BytesIO()
    tree.write(buf, encoding="utf-8", xml_declaration=True)
    return buf.getvalue(), info, rinfo


def import_svg(filename: str, max_points: int | None = None, cancel=None) -> tuple[list[Shape], list[str], Doc]:
    """max_points: refuse files that would need more (default MAX_POINTS); raises TooBig with a user message.
    cancel: optional callable, checked as shapes are made; True raises Cancelled."""
    limit = max_points or MAX_POINTS
    old_limit = sys.getrecursionlimit()
    try:
        sys.setrecursionlimit(max(old_limit, 3 * MAX_DEPTH + 2000))   # deeply nested groups (XML writer, walk)
        return _import_svg(filename, limit, cancel)
    finally:
        sys.setrecursionlimit(old_limit)


def _import_svg(filename: str, limit: int, cancel=None):
    with open(filename, "rb") as f:
        raw = f.read()
    notes: list[str] = []
    try:
        patched, info, rinfo = _scan_raw(raw)
    except ET.ParseError as e:
        raise ValueError(f"not a valid SVG: {e}")
    if cancel and cancel():
        raise Cancelled()
    if rinfo["points"] > limit:
        raise TooBig(rinfo["points"], limit)
    shape_limit = int(MAX_SHAPES * limit / MAX_POINTS)      # scales with max_points in app.json
    if rinfo["shapes"] > shape_limit:
        raise TooBig(rinfo["shapes"], shape_limit, "separate shapes")
    del raw
    svg = SVG.parse(io.BytesIO(patched), reify=True, ppi=96.0)
    del patched
    total = [0]
    shapes: list[Shape] = []
    doc = Doc()
    orders: dict[str, float] = {}
    counts: dict[str, int] = {}

    def nice(eid, el, label):
        if label:
            return label
        if eid and not eid.startswith("ec_auto_"):
            return eid
        kind = type(el).__name__.lower()
        counts[kind] = counts.get(kind, 0) + 1
        return f"{kind} {counts[kind]}"

    def walk(group, parent_id):
        for el in group:
            eid = getattr(el, "id", None)
            meta = info.get(eid, {})
            if isinstance(el, Group):
                g = GroupNode(eid, nice(eid, el, meta.get("label")), "layer" if meta.get("layer") else "group",
                              visible=not meta.get("hidden"), locked=bool(meta.get("locked")))
                doc.add_group(g, parent_id)
                walk(el, g.id)
            elif isinstance(el, SvgShape):
                if cancel and cancel():
                    raise Cancelled()
                try:
                    p = Path(el)
                    p.reify()
                except Exception as e:  # pragma: no cover
                    notes.append(f"skipped {eid}: {e}")
                    continue
                polys_px = _flatten(p)
                if not polys_px:
                    continue
                total[0] += sum(len(pl) for pl in polys_px)
                if total[0] > limit:                       # curves flatten into more points than estimated
                    raise TooBig(total[0], limit)
                polys = [[(x * PX_TO_MM, -y * PX_TO_MM) for x, y in pl] for pl in polys_px]
                sh = Shape(name=nice(eid, el, meta.get("label")), polys=polys,
                           visible=not meta.get("hidden"), locked=bool(meta.get("locked")))
                if meta.get("preset"):
                    sh.preset = meta["preset"]
                    sh._preset_from_file = True
                if meta.get("order") is not None:
                    try:
                        orders[sh.id] = float(meta["order"])
                    except ValueError:
                        pass
                shapes.append(sh)
                doc.add_shape(sh.id, parent_id)

    walk(svg, None)
    # drop empty groups (text-only, images…). Layers are kept like Inkscape does,
    # and in our own files every group was put there on purpose.
    own_file = bool(rinfo.get("bed_h"))
    for gid in [g for g in list(doc.groups) if not doc.shape_ids_under(g)]:
        if gid in doc.groups and not own_file and doc.groups[gid].kind != "layer":
            doc.remove(gid)

    if rinfo.get("bed_h"):
        # our own file: keep absolute bed positions
        bed_h = float(rinfo["bed_h"])
        for s in shapes:
            s.polys = [[(x, y + bed_h) for x, y in pl] for pl in s.polys]
    else:
        b = bbox([pl for s in shapes for pl in s.polys])
        if b:
            mx, my = b[0], b[1]
            for s in shapes:
                s.polys = [[(x - mx, y - my) for x, y in pl] for pl in s.polys]
    if shapes and len(orders) == len(shapes):
        shapes.sort(key=lambda s: orders[s.id])
        doc.saved_order = True
    return shapes, notes, doc


# ======================================================================= export
def _fmt(v):
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def export_svg(filename: str, shapes: list[Shape], doc: Doc, presets: dict, bed_w: float, bed_h: float):
    order = {s.id: i for i, s in enumerate(shapes)}
    by_id = {s.id: s for s in shapes}
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" '
           f'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
           f'xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd" '
           f'width="{_fmt(bed_w)}mm" height="{_fmt(bed_h)}mm" viewBox="0 0 {_fmt(bed_w)} {_fmt(bed_h)}" '
           f'data-ec-bed-h="{_fmt(bed_h)}" data-ec-version="1">',
           '<!-- saved by Edge Burn // Edge Kinetica: page = laser bed, mm, data-ec-* = cut settings -->']

    def shape_xml(s: Shape, indent):
        d = []
        for pl in s.world():
            if len(pl) < 2:
                continue
            pts = [(x, bed_h - y) for x, y in pl]
            closed = is_closed(pl)
            body = pts[:-1] if closed else pts
            d.append("M" + " L".join(f"{_fmt(x)},{_fmt(y)}" for x, y in body) + (" Z" if closed else ""))
        p = presets.get(s.preset)
        col = p.color if p else "#e3122b"
        attrs = [f'id={quoteattr(s.id)}', f'inkscape:label={quoteattr(s.name)}', f'd="{" ".join(d)}"',
                 f'style="fill:none;stroke:{col};stroke-width:0.2{";display:none" if not s.visible else ""}"',
                 f'data-ec-preset={quoteattr(s.preset)}', f'data-ec-order="{order.get(s.id, 0)}"']
        if s.locked:
            attrs.append('sodipodi:insensitive="true"')
        return f'{indent}<path {" ".join(attrs)}/>'

    def node(nid, indent):
        if nid in doc.groups:
            g = doc.groups[nid]
            attrs = [f'id={quoteattr(g.id)}', f'inkscape:label={quoteattr(g.name)}']
            if g.kind == "layer":
                attrs.append('inkscape:groupmode="layer"')
            if not g.visible:
                attrs.append('style="display:none"')
            if g.locked:
                attrs.append('sodipodi:insensitive="true"')
            out.append(f'{indent}<g {" ".join(attrs)}>')
            for c in doc.children.get(nid, []):
                node(c, indent + "  ")
            out.append(f"{indent}</g>")
        elif nid in by_id:
            out.append(shape_xml(by_id[nid], indent))

    for c in doc.children.get(None, []):
        node(c, "  ")
    placed = set(doc.all_shape_ids())
    for s in shapes:                      # anything not in the tree still gets saved
        if s.id not in placed:
            out.append(shape_xml(s, "  "))
    out.append("</svg>")
    tmp = filename + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    from .fsutil import replace
    replace(tmp, filename)


def next_name(path: str) -> str:
    """cut3.svg → cut4.svg (or the next free number); plate.svg → plate2.svg."""
    import os
    folder, base = os.path.split(path)
    stem, ext = os.path.splitext(base)
    m = re.match(r"^(.*?)(\d+)$", stem)
    if m:
        prefix, num, width = m.group(1), int(m.group(2)) + 1, len(m.group(2))
    else:
        prefix, num, width = stem, 2, 1
    while True:
        cand = os.path.join(folder, f"{prefix}{str(num).zfill(width)}{ext or '.svg'}")
        if not os.path.exists(cand):
            return cand
        num += 1
