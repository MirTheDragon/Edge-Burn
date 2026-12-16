"""Work-area canvas: grid + rulers like LaserGRBL, draggable shapes, broken-path markers, laser crosshair."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, QRectF, QPointF, QLineF, Signal, QVariantAnimation, QEasingCurve, QTimer
from PySide6.QtGui import (QPixmap, QPainter, QPen, QColor, QPainterPath, QBrush, QFont, QTransform,
                           QPainterPathStroker, QRadialGradient)
from PySide6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsItem, QGraphicsPathItem

from . import theme
from .model import Shape, Preset, is_closed
from .paintguard import guard


class ShapeItem(QGraphicsPathItem):
    def __init__(self, shape: Shape, canvas: "Canvas"):
        super().__init__()
        self.shape_ref = shape
        self.canvas = canvas
        self.setFlags(QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemIsMovable |
                      QGraphicsItem.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.hover = False
        self.rebuild()

    def rebuild(self):
        """Build the painter paths once; paint() only draws them (no per-frame path construction)."""
        path = QPainterPath()
        self.closed_path = QPainterPath()
        self.open_path = QPainterPath()
        self.open_ends = []
        for pl in self.shape_ref.polys:
            if len(pl) < 2:
                continue
            sub = QPainterPath()
            sub.moveTo(*pl[0])
            for p in pl[1:]:
                sub.lineTo(*p)
            path.addPath(sub)
            if is_closed(pl):
                self.closed_path.addPath(sub)
            else:
                self.open_path.addPath(sub)
                self.open_ends += [pl[0], pl[-1]]
        self.closed_path.setFillRule(Qt.OddEvenFill)
        self.setPath(path)
        self.setPos(self.shape_ref.x, self.shape_ref.y)
        self._hit = None
        n = sum(len(pl) for pl in self.shape_ref.polys)
        self.huge = n > HUGE_ITEM
        self._lines = ([QLineF(a[0], a[1], b[0], b[1]) for pl in self.shape_ref.polys for a, b in zip(pl, pl[1:])]
                       if self.huge else None)

    def shape(self):  # wider hit area so thin lines are easy to grab
        if self.huge:                          # stroking a 100,000-point path on every hover takes seconds
            if self._hit is None:
                p = QPainterPath()
                p.addRect(self.path().boundingRect())
                self._hit = (0, p)
            return self._hit[1]
        z = round(max(self.canvas.zoom(), 1e-6), 3)
        if self._hit is None or self._hit[0] != z:
            st = QPainterPathStroker()
            st.setWidth(max(2.0, 6.0 / z))
            self._hit = (z, st.createStroke(self.path()) + self.closed_path)
        return self._hit[1]

    def _fill_area(self):
        return self.closed_path

    def boundingRect(self):
        return super().boundingRect().adjusted(-2, -2, 2, 2)

    def hoverEnterEvent(self, e):
        self.hover = True
        self.canvas._bulk_item_changed(self)
        self.update()

    def hoverLeaveEvent(self, e):
        self.hover = False
        self.canvas._bulk_item_changed(self)
        self.update()

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.shape_ref.x = self.pos().x()
            self.shape_ref.y = self.pos().y()
            self.canvas.shapeMoved.emit()
            self.canvas._geo_gen += 1
            if not self.isSelected():
                self.canvas._bulk_soon()               # moved by code: the batched drawing must follow
        elif change == QGraphicsItem.ItemSelectedHasChanged:
            self.canvas._bulk_item_changed(self, selection=True)
        return super().itemChange(change, value)

    def look(self):
        """(colour, skip) exactly as paint() picks them."""
        preset = self.canvas.presets.get(self.shape_ref.preset)
        skip = preset is not None and preset.mode == "skip"
        col = theme.style_color(preset.color) if preset else theme.TEXT
        if not skip and self.shape_ref.id in self.canvas.color_of:
            col = self.canvas.color_of[self.shape_ref.id]
        return col, skip, bool(preset and preset.mode == "fill")

    def plain(self) -> bool:
        """Drawn by the canvas' batched layer (big designs) instead of by itself: nothing special about it."""
        if self.isSelected() or self.hover or self.shape_ref.id in self.canvas.out_ids:
            return False
        if self.open_ends:
            c = self.canvas
            preset = c.presets.get(self.shape_ref.preset)
            skip = preset is not None and preset.mode == "skip"
            if not (skip or not c.show_issues or c.no_move):
                return False                           # open-path warnings are drawn per item
        return True

    @guard
    def paint(self, painter: QPainter, option, widget=None):
        z = self.canvas.zoom()
        preset = self.canvas.presets.get(self.shape_ref.preset)
        skip = preset is not None and preset.mode == "skip"
        col = QColor(theme.style_color(preset.color) if preset else theme.TEXT)
        if not skip and self.shape_ref.id in self.canvas.color_of:      # colour by layer / group
            col = QColor(self.canvas.color_of[self.shape_ref.id])
        sel = self.isSelected()
        out = self.shape_ref.id in self.canvas.out_ids
        if out:                                   # leaves the bed: own colour + halo
            col = QColor(theme.OUT)
            halo = QColor(theme.OUT)
            halo.setAlpha(70)
            painter.setPen(QPen(halo, 7 / z))
            painter.drawPath(self.closed_path)
            if self.open_ends:
                painter.drawPath(self.open_path)
        # fill hint for engrave shapes
        if preset and preset.mode == "fill" and not self.huge:
            c = QColor(col)
            c.setAlpha(45)
            painter.fillPath(self.closed_path, QBrush(c, Qt.Dense5Pattern if not sel else Qt.Dense4Pattern))
        if sel:
            glow = QPen(QColor(theme.SEL), 5 / z)
            glow.setCosmetic(False)
            c = QColor(theme.SEL)
            c.setAlpha(90)
            glow.setColor(c)
            painter.setPen(glow)
            painter.drawLines(self._lines) if self.huge else painter.drawPath(self.path())
        w = (2.2 if sel or self.hover else 1.3) / z
        pen = QPen(col, w)
        if skip:
            pen.setStyle(Qt.DotLine)
        painter.setPen(pen)
        if self.huge:                              # Qt strokes one giant path ~80x slower than segment lists
            painter.drawLines(self._lines)
            return
        painter.drawPath(self.closed_path)
        if self.open_ends:
            if skip or not self.canvas.show_issues or self.canvas.no_move:
                painter.drawPath(self.open_path)
            else:
                painter.setPen(QPen(QColor(theme.WARN), w * 1.4, Qt.DashLine))
                painter.drawPath(self.open_path)
                r = 4 / z
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(theme.WARN))
                for e in self.open_ends:
                    painter.drawRect(QRectF(e[0] - r / 2, e[1] - r / 2, r, r))
                painter.setBrush(Qt.NoBrush)


class BulkLayer(QGraphicsItem):
    """Big designs (BULK_MIN shapes or more): every plain shape is drawn as part of a few combined paths, one per
    look (colour / skip / fill), cached as a picture. A redraw then costs the same however many shapes there are:
    the laser head moving during a job, panning, the live preview. Selected, hovered, out-of-bed and open-path
    shapes still draw themselves on top. Never takes clicks; the shapes underneath still do (hit tests)."""

    def __init__(self, canvas):
        super().__init__()
        self.canvas = canvas
        self.groups: list = []
        self.rect = QRectF()
        self.setZValue(-1)
        self.setCacheMode(QGraphicsItem.DeviceCoordinateCache)
        self.setAcceptedMouseButtons(Qt.NoButton)
        self.setAcceptHoverEvents(False)

    def boundingRect(self):
        return self.rect

    def shape(self):
        return QPainterPath()                          # never hit

    @guard
    def paint(self, painter: QPainter, option, widget=None):
        # one drawLines() per look: Qt strokes a single giant QPainterPath ~80x slower than a list of segments
        z = max(self.canvas.zoom(), 1e-6)
        for col, skip, fills, lines in self.groups:
            c = QColor(col)
            if fills:
                f = QColor(c)
                f.setAlpha(45)
                brush = QBrush(f, Qt.Dense5Pattern)
                for fp in fills:
                    painter.fillPath(fp, brush)
            pen = QPen(c, 1.3 / z)
            if skip:
                pen.setStyle(Qt.DotLine)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawLines(lines)


BULK_MIN = 400          # below this every shape draws itself, as it always did
BULK_POINTS = 60_000    # … or this many points in all (one huge traced shape is as heavy as thousands)
HUGE_ITEM = 20_000      # a shape with more points draws from segment lists and is picked by its outline box


class Canvas(QGraphicsView):
    shapeMoved = Signal()
    selectionChangedSig = Signal(list)       # list of shape ids
    cursorPos = Signal(float, float)
    picked = Signal(float, float)
    resized = Signal()
    contextMenuAt = Signal(object, bool)     # global QPoint, clicked on an object

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene_ = QGraphicsScene(self)
        self.setScene(self.scene_)
        self.setRenderHints(QPainter.Antialiasing)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setCacheMode(QGraphicsView.CacheBackground)          # grid is drawn once per zoom/scroll, not per frame
        self.setOptimizationFlags(QGraphicsView.DontSavePainterState)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        theme.styled(self, lambda: f"background: {theme.BG0}; border: none;")
        self.bed_w, self.bed_h = 400.0, 400.0
        self.presets: dict[str, Preset] = {}
        self.no_move = False
        self._color_of: dict[str, str] = {}    # shape id → colour when colouring by layer / group
        self.items_by_id: dict[str, ShapeItem] = {}
        self.out_ids: dict[str, float] = {}    # shape id -> mm outside the bed
        self.sim_legend: list[tuple[str, str]] = []   # (style, colour) shown during the preview
        self.sim_now: tuple[str, str] = ("", "")       # (what's being cut, colour)
        self.order: list[Shape] = []
        self.laser = (0.0, 0.0)
        self.show_order = True
        self.show_travel = True
        self.show_issues = True
        self.preview_paths = None       # compiled job preview
        self._pan = None
        self.doc = None
        self.sim = None                 # live cut preview state
        self.pick_mode = False
        self.pick_point = None
        self.fit_anim = QVariantAnimation(self)
        self.fit_anim.setDuration(320)
        self.fit_anim.setEasingCurve(QEasingCurve.InOutCubic)
        self.fit_anim.valueChanged.connect(lambda r: self.fitInView(r, Qt.KeepAspectRatio))
        import os as _os
        from PySide6.QtGui import QPixmap
        self.watermark = QPixmap(_os.path.join(_os.path.dirname(__file__), "assets", "logo_full.png"))
        self._wm_cache = {}
        self.bulk: BulkLayer | None = None
        self._geo_gen = 0                       # bumps when shapes / visibility / positions change
        self._fg_cache = {}                     # per-frame overlay work, cached per geometry generation
        self._bulk_timer = QTimer(self)
        self._bulk_timer.setSingleShot(True)
        self._bulk_timer.setInterval(0)
        self._bulk_timer.timeout.connect(self._bulk_rebuild)
        self.scene_.selectionChanged.connect(self._sel_changed)
        self.scale(1, -1)               # machine Y up
        self._update_scene_rect()

    def _watermark(self, side: int) -> QPixmap:
        """The full logo for the empty canvas: in its own red in Night; in the theme's selection colour in
        Studio, which keeps red off the canvas."""
        key = (theme.NAME, side)
        if key not in self._wm_cache:
            pm = self.watermark.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            if getattr(theme, "STYLE_RED", ""):
                from PySide6.QtGui import QPainter as _P
                tinted = QPixmap(pm.size())
                tinted.fill(Qt.transparent)
                p = _P(tinted)
                p.drawPixmap(0, 0, pm)
                p.setCompositionMode(_P.CompositionMode_SourceIn)
                p.fillRect(tinted.rect(), QColor(theme.SEL))
                p.end()
                pm = tinted
            self._wm_cache = {key: pm}
        return self._wm_cache[key]

    @property
    def color_of(self) -> dict[str, str]:
        return self._color_of

    @color_of.setter
    def color_of(self, v):
        self._color_of = v
        self._bulk_soon()

    # ------------------------------------------------------------------ batched drawing (big designs)
    def _bulk_active(self) -> bool:
        return len(self.items_by_id) >= BULK_MIN or getattr(self, "_n_points", 0) >= BULK_POINTS

    def _bulk_soon(self):
        self._geo_gen += 1
        if self.bulk is not None or self._bulk_active():
            self._bulk_timer.start()

    def _bulk_item_changed(self, it, selection=False):
        """Hover / selection changed on one item. Hover: it draws itself on top of the batch while hovered.
        Selection: it draws itself at once, and the batch is rebuilt next turn (selected shapes leave it)."""
        if self.bulk is None:
            return
        it.setFlag(QGraphicsItem.ItemHasNoContents, it.isVisible() and it.plain() and not selection)
        if selection:
            self._bulk_timer.start()

    def _bulk_rebuild(self):
        self._bulk_timer.stop()
        self._geo_gen += 1
        if not self._bulk_active():
            if self.bulk is not None:
                for it in self.items_by_id.values():
                    it.setFlag(QGraphicsItem.ItemHasNoContents, False)
                if self.bulk.scene() is self.scene_:
                    self.scene_.removeItem(self.bulk)
                self.bulk = None
            return
        if self.bulk is None or self.bulk.scene() is not self.scene_:
            self.bulk = BulkLayer(self)
            self.scene_.addItem(self.bulk)
        groups: dict[tuple, list] = {}
        rect = QRectF()
        for it in self.items_by_id.values():
            plain = it.isVisible() and it.plain()
            it.setFlag(QGraphicsItem.ItemHasNoContents, plain)
            if not plain:
                continue
            col, skip, fill = it.look()
            g = groups.get((col, skip))
            if g is None:
                g = groups[(col, skip)] = [[], []]
            pos = it.pos()
            ox, oy = pos.x(), pos.y()
            if fill and not it.closed_path.isEmpty():
                g[0].append(it.closed_path.translated(pos))
            lines = g[1]
            for pl in it.shape_ref.polys:
                for (x0, y0), (x1, y1) in zip(pl, pl[1:]):
                    lines.append(QLineF(x0 + ox, y0 + oy, x1 + ox, y1 + oy))
            rect = rect.united(it.sceneBoundingRect())
        self.bulk.prepareGeometryChange()
        self.bulk.groups = [(k[0], k[1], v[0], v[1]) for k, v in groups.items()]
        self.bulk.rect = rect.adjusted(-5, -5, 5, 5)
        self.bulk.setOpacity(0.28 if self.sim else 1.0)
        self.bulk.update()

    # ------------------------------------------------------------------ api
    def zoom(self) -> float:
        return abs(self.transform().m11())

    def set_bed(self, w, h):
        self.bed_w, self.bed_h = w, h
        self.resetCachedContent()
        self._update_scene_rect()
        self.viewport().update()

    def _update_scene_rect(self):
        m = max(self.bed_w, self.bed_h) * 2
        self.scene_.setSceneRect(-m, -m, 3 * m, 3 * m)

    def set_shapes(self, shapes: list[Shape], presets: dict[str, Preset]):
        self._geo_gen += 1
        self._n_points = sum(len(pl) for s in shapes for pl in s.polys)
        self.presets = presets
        self.order = shapes
        self.scene_.blockSignals(True)
        selected = {i for i, it in self.items_by_id.items() if it.isSelected()}
        self.scene_.clear()
        self.bulk = None                               # scene.clear() deleted it
        self.items_by_id = {}
        for s in shapes:
            it = ShapeItem(s, self)
            self.scene_.addItem(it)
            self.items_by_id[s.id] = it
            if s.id in selected:
                it.setSelected(True)
        self.apply_doc()
        self.scene_.blockSignals(False)
        self._bulk_rebuild()
        self.viewport().update()

    def visible_shape(self, s) -> bool:
        return self.doc.visible(s.id, s.visible) if self.doc else s.visible

    def apply_doc(self):
        """Visibility / lock from layers onto the canvas items."""
        self._geo_gen += 1
        for sid, it in self.items_by_id.items():
            s = it.shape_ref
            vis = self.visible_shape(s)
            locked = self.doc.locked(sid, s.locked) if self.doc else s.locked
            it.setVisible(vis)
            flags = QGraphicsItem.ItemSendsGeometryChanges
            if not locked:
                flags |= QGraphicsItem.ItemIsSelectable
                if not self.no_move:                 # G-code files: select, but never move
                    flags |= QGraphicsItem.ItemIsMovable
            elif it.isSelected():
                it.setSelected(False)
            it.setFlags(flags)
            it.setOpacity(0.28 if self.sim else 1.0)
        if self.bulk is not None:
            self._bulk_rebuild()
        self.viewport().update()

    def refresh(self):
        self._geo_gen += 1
        for it in self.items_by_id.values():
            it.update()
        self._bulk_rebuild() if (self.bulk is not None or self._bulk_active()) else None
        self.viewport().update()

    def select_ids(self, ids):
        self.scene_.blockSignals(True)
        for i, it in self.items_by_id.items():
            it.setSelected(i in ids)
        self.scene_.blockSignals(False)
        if self.bulk is not None:
            self._bulk_rebuild()
        self.viewport().update()

    def selected_ids(self) -> list[str]:
        return [i for i, it in self.items_by_id.items() if it.isSelected()]

    def _sel_changed(self):
        self.selectionChangedSig.emit(self.selected_ids())

    def set_laser(self, x, y):
        self.laser = (x, y)
        self.viewport().update()

    def restyle(self):
        """Theme switched: redraw the cached background grid and everything on top."""
        self.resetCachedContent()
        for it in self.items_by_id.values():
            it.update()
        if self.bulk is not None:
            self._bulk_rebuild()
        self.viewport().update()

    def set_out_of_bed(self, out: dict):
        if out != self.out_ids:
            self.out_ids = dict(out)
            self.refresh()

    def show_rect(self, r: QRectF):
        """Animate the view to show r (scene coords) with a margin."""
        m = max(r.width(), r.height()) * 0.08 + 10
        target = r.adjusted(-m - 30, -m, m, m + 20)
        cur = self.mapToScene(self.viewport().rect()).boundingRect()
        self.fit_anim.stop()
        self.fit_anim.setStartValue(cur)
        self.fit_anim.setEndValue(target)
        self.fit_anim.start()

    def fit(self, animate: bool = True):
        vis = [s for s in self.order if self.visible_shape(s)]
        xs, ys = ([0.0, self.bed_w], [0.0, self.bed_h]) if not vis else ([0.0], [0.0])
        for s in vis:
            b = s.bbox()
            if b:
                xs += [b[0], b[2]]
                ys += [b[1], b[3]]
        r = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
        m = max(r.width(), r.height()) * 0.08 + 10
        target = r.adjusted(-m - 30, -m, m, m + 20)
        if not animate or not self.isVisible():
            self.fitInView(target, Qt.KeepAspectRatio)
            return
        cur = self.mapToScene(self.viewport().rect()).boundingRect()
        self.fit_anim.stop()
        self.fit_anim.setStartValue(cur)
        self.fit_anim.setEndValue(target)
        self.fit_anim.start()

    # ------------------------------------------------------------------ live cut preview
    def sim_load(self, timeline, colors=None):
        """colors[i]: style colour of shape i, so each burn is drawn in its style's colour."""
        self.sim = {"tl": timeline, "T": timeline[-1][6] if timeline else 0.0, "k": 0, "t": 0.0,
                    "burn": {}, "travel": QPainterPath(), "head": (0.0, 0.0), "cur": None, "si": -1,
                    "colors": list(colors or [])}
        for it in self.items_by_id.values():
            it.setOpacity(0.28)
        if self.bulk is not None:
            self.bulk.setOpacity(0.28)
        self.sim_set_time(0.0)

    def sim_stop(self):
        self.sim = None
        for it in self.items_by_id.values():
            it.setOpacity(1.0)
        if self.bulk is not None:
            self.bulk.setOpacity(1.0)
        self.viewport().update()

    def sim_set_time(self, t):
        S = self.sim
        if S is None:
            return
        tl = S["tl"]
        t = max(0.0, min(S["T"], t))
        if t < S["t"]:
            S["k"] = 0
            S["burn"] = {}
            S["travel"] = QPainterPath()
        cols = S["colors"]
        k = S["k"]
        n = len(tl)
        while k < n and tl[k][6] <= t:
            b, x0, y0, x1, y1 = tl[k][:5]
            si = tl[k][7]
            if b:
                col = cols[si] if 0 <= si < len(cols) else theme.SEL_HOT
                path = S["burn"].get(col)
                if path is None:
                    path = S["burn"][col] = QPainterPath()
            else:
                path = S["travel"]
            cp = path.currentPosition()
            if path.elementCount() == 0 or abs(cp.x() - x0) > 1e-6 or abs(cp.y() - y0) > 1e-6:
                path.moveTo(x0, y0)
            path.lineTo(x1, y1)
            k += 1
        S["k"], S["t"] = k, t
        if k < n and tl[k][5] < t:
            b, x0, y0, x1, y1, t0, t1, si = tl[k]
            f = (t - t0) / max(t1 - t0, 1e-9)
            hx, hy = x0 + (x1 - x0) * f, y0 + (y1 - y0) * f
            S["cur"] = (b, x0, y0, hx, hy)
            S["head"] = (hx, hy)
            S["si"] = si
        else:
            S["cur"] = None
            if k > 0:
                S["head"] = (tl[k - 1][3], tl[k - 1][4])
                S["si"] = tl[k - 1][7] if k < n else -1
        self.viewport().update()

    def _draw_sim(self, p: QPainter):
        S = self.sim
        tp = QPen(QColor(theme.TRAVEL), 1, Qt.DotLine)
        tp.setCosmetic(True)
        p.setPen(tp)
        p.setBrush(Qt.NoBrush)
        p.drawPath(S["travel"])
        for col, path in S["burn"].items():          # each style in its own colour
            c = QColor(col)
            g = QColor(c)
            g.setAlpha(80)
            glow = QPen(g, 6)
            glow.setCosmetic(True)
            glow.setCapStyle(Qt.RoundCap)
            glow.setJoinStyle(Qt.RoundJoin)
            p.setPen(glow)
            p.drawPath(path)
            core = QPen(c.lighter(125), 1.8)
            core.setCosmetic(True)
            core.setJoinStyle(Qt.RoundJoin)
            p.setPen(core)
            p.drawPath(path)
        cur = S["cur"]
        if cur:
            b, x0, y0, x1, y1 = cur
            si = S["si"]
            cc = QColor(S["colors"][si]).lighter(150) if b and 0 <= si < len(S["colors"]) else QColor("#ffd0d6")
            pen = QPen(cc if b else QColor(150, 150, 170, 180), 2.2 if b else 1, 
                       Qt.SolidLine if b else Qt.DotLine)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawLine(QPointF(x0, y0), QPointF(x1, y1))
        hx, hy = S["head"]
        z = self.zoom()
        r = 16 / z
        burning = bool(cur and cur[0])
        g = QRadialGradient(QPointF(hx, hy), r)
        g.setColorAt(0, QColor(255, 220, 220, 230 if burning else 90))
        g.setColorAt(0.25, QColor(255, 42, 64, 160 if burning else 40))
        g.setColorAt(1, QColor(255, 42, 64, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(hx, hy), r, r)
        cp = QPen(QColor(theme.WHITE), 1)
        cp.setCosmetic(True)
        p.setPen(cp)
        p.setBrush(Qt.NoBrush)
        a = 9 / z
        p.drawLine(QPointF(hx - a, hy), QPointF(hx - a / 3, hy))
        p.drawLine(QPointF(hx + a / 3, hy), QPointF(hx + a, hy))
        p.drawLine(QPointF(hx, hy - a), QPointF(hx, hy - a / 3))
        p.drawLine(QPointF(hx, hy + a / 3), QPointF(hx, hy + a))

    # ------------------------------------------------------------------ point picking (align)
    def start_pick(self):
        self.pick_mode = True
        self.setCursor(Qt.CrossCursor)

    def _nearest_vertex(self, sp):
        best = None
        for s in self.order:
            if not self.visible_shape(s):
                continue
            for pl in s.world():
                for x, y in pl:
                    vp = self.mapFromScene(QPointF(x, y))
                    d = (vp.x() - sp.x()) ** 2 + (vp.y() - sp.y()) ** 2
                    if best is None or d < best[0]:
                        best = (d, x, y)
        if best and best[0] <= 22 ** 2:
            return best[1], best[2]
        return None

    def nudge(self, dx, dy):
        for it in self.items_by_id.values():
            if it.isSelected():
                it.moveBy(dx, dy)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.resized.emit()

    # ------------------------------------------------------------------ interaction
    def wheelEvent(self, e):
        f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        if 0.05 < self.zoom() * f < 200:
            self.scale(f, f)

    def mousePressEvent(self, e):
        if self.pick_mode and e.button() == Qt.LeftButton:
            v = self._nearest_vertex(e.position())
            if v:
                self.pick_point = v
                self.pick_mode = False
                self.setCursor(Qt.ArrowCursor)
                self.picked.emit(*v)
                self.viewport().update()
            return
        if e.button() in (Qt.MiddleButton, Qt.RightButton):
            self._pan = e.position()
            self._press_at = e.position()            # right click (no drag) opens the context menu
            self.setCursor(Qt.ClosedHandCursor)
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        p = self.mapToScene(e.position().toPoint())
        self.cursorPos.emit(p.x(), p.y())
        if self._pan is not None:
            d = e.position() - self._pan
            self._pan = e.position()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(d.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(d.y()))
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._pan is not None and e.button() in (Qt.MiddleButton, Qt.RightButton):
            self._pan = None
            self.setCursor(Qt.ArrowCursor)
            start = getattr(self, "_press_at", None)
            if e.button() == Qt.RightButton and start is not None and \
                    (e.position() - start).manhattanLength() < 5:
                self._context_click(e)
            return
        super().mouseReleaseEvent(e)

    def _context_click(self, e):
        """Right click: act on the object under the cursor, keeping a multi-selection it belongs to."""
        self.context_scene = self.mapToScene(e.position().toPoint())
        hit = None
        for it in self.items(e.position().toPoint()):
            if isinstance(it, ShapeItem) and it.isVisible():
                hit = it
                break
        if hit is not None and not hit.isSelected():
            if hit.flags() & QGraphicsItem.ItemIsSelectable:
                self.scene().clearSelection()
                hit.setSelected(True)
        self.contextMenuAt.emit(e.globalPosition().toPoint(), hit is not None)

    def keyPressEvent(self, e):
        step = 10.0 if e.modifiers() & Qt.ShiftModifier else 1.0
        if e.modifiers() & Qt.ControlModifier:
            step = 0.1
        k = e.key()
        moves = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, step), Qt.Key_Down: (0, -step)}
        if k in moves and self.selected_ids():
            self.nudge(*moves[k])
            return
        super().keyPressEvent(e)

    # ------------------------------------------------------------------ painting
    def _grid_step(self):
        px_per_mm = self.zoom()
        for s in (1, 2, 5, 10, 20, 50, 100, 200, 500):
            if s * px_per_mm >= 40:
                return s
        return 1000

    @guard
    def drawBackground(self, painter: QPainter, rect: QRectF):
        painter.fillRect(rect, QColor(theme.BG0))
        z = self.zoom()
        step = self._grid_step()
        minor = step / 5
        # bed
        bed = QRectF(0, 0, self.bed_w, self.bed_h)
        painter.fillRect(bed, QColor(theme.BED_FILL))
        for s, col in ((minor, theme.GRID_MINOR), (step, theme.GRID_MAJOR)):
            if s * z < 6:
                continue
            pen = QPen(QColor(col), 0)
            painter.setPen(pen)
            x = math.floor(rect.left() / s) * s
            while x < rect.right():
                painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
                x += s
            y = math.floor(rect.top() / s) * s
            while y < rect.bottom():
                painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
                y += s
        pen = QPen(QColor(theme.BED_EDGE), 0)
        painter.setPen(pen)
        painter.drawRect(bed)
        # axes
        painter.setPen(QPen(QColor(theme.AXIS), 0))
        painter.drawLine(QPointF(0, rect.top()), QPointF(0, rect.bottom()))
        painter.drawLine(QPointF(rect.left(), 0), QPointF(rect.right(), 0))

    def _fg_boxes(self):
        """(burned bounding boxes, order-label anchors) — recomputed only when the geometry changed, not per frame."""
        key = (self._geo_gen, id(self.order), len(self.order), id(self.presets))
        c = self._fg_cache.get("boxes")
        if c and c[0] == key:
            return c[1], c[2]
        allb, labels = [], []
        for s in self.order:
            pre = self.presets.get(s.preset)
            skip = bool(pre and pre.mode == "skip")
            if not self.visible_shape(s):
                continue
            b = s.bbox()
            if b and not skip:
                allb.append(b)
            if b and s.polys and s.polys[0] and not skip:
                labels.append((s.id, b[0], b[3]))
        self._fg_cache["boxes"] = (key, allb, labels)
        return allb, labels

    def _big(self) -> bool:
        return len(self.order) >= BULK_MIN

    def _overlay_pixmap(self, vw, vh):
        """Big designs: travel lines and order numbers drawn once into a picture, reused until the view or the
        design changes, so a moving laser head doesn't redraw thousands of lines and labels every frame."""
        t = self.transform()
        dpr = self.viewport().devicePixelRatioF()
        key = (self._geo_gen, id(self.preview_paths), self.show_order, self.show_travel, self.no_move,
               (t.m11(), t.m22(), t.dx(), t.dy()), self.horizontalScrollBar().value(),
               self.verticalScrollBar().value(), vw, vh, dpr, theme.NAME, id(self.color_of),
               tuple(self.mapToScene(0, 0).toTuple()))
        c = self._fg_cache.get("overlay")
        if c and c[0] == key:
            return c[1]
        pm = QPixmap(int(vw * dpr), int(vh * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        if self.preview_paths and self.show_travel and not self.sim:
            p.setTransform(self.viewportTransform())
            path = QPainterPath()
            for kind, pl in self.preview_paths:
                if kind == "travel":
                    path.moveTo(*pl[0])
                    path.lineTo(*pl[1])
            p.setPen(QPen(QColor(theme.TRAVEL), 0, Qt.DotLine))
            p.drawPath(path)
            p.resetTransform()
        if self.show_order and not self.no_move and not self.sim:
            self._draw_labels(p, vw, vh, active=-2)
        p.end()
        self._fg_cache["overlay"] = (key, pm)
        return pm

    def _draw_labels(self, painter, vw, vh, active=-2, only=None):
        """Order numbers in screen space. Big designs: only those on screen, none if too many to read."""
        f = QFont("Consolas")
        f.setPointSizeF(8.5)
        painter.setFont(f)
        _, labels = self._fg_boxes()
        big = self._big()
        pts = []
        for n, (sid, x, y) in enumerate(labels):
            if only is not None and n != only:
                continue
            sp = self.mapFromScene(QPointF(x, y))
            if big and not (-30 <= sp.x() <= vw + 30 and -20 <= sp.y() <= vh + 30):
                continue
            pts.append((n, sid, sp))
            if big and only is None and len(pts) > 800:
                return                                   # thousands of labels on screen: unreadable, skip
        for n, sid, sp in pts:
            box = QRectF(sp.x() - 2, sp.y() - 16, 22 if n + 1 < 10 else 28, 14)
            hot = n == active
            painter.setPen(Qt.NoPen)
            own = self.color_of.get(sid)
            painter.setBrush(QColor(theme.SEL) if hot else QColor(own).darker(240) if own else QColor(theme.SEL_DARK))
            if own and not hot:
                painter.setPen(QPen(QColor(own).darker(130), 1))
            painter.drawRoundedRect(box, 3, 3)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QColor(theme.WHITE))
            painter.drawText(box, Qt.AlignCenter, str(n + 1))

    @guard
    def drawForeground(self, painter: QPainter, rect: QRectF):
        z = self.zoom()
        big = self._big()
        # job bounding box (dashed, like LaserGRBL)
        allb, _ = self._fg_boxes()
        if allb:
            x0 = min(b[0] for b in allb); y0 = min(b[1] for b in allb)
            x1 = max(b[2] for b in allb); y1 = max(b[3] for b in allb)
            pen = QPen(QColor(theme.JOBBOX), 0, Qt.DashLine)
            painter.setPen(pen)
            for x in (x0, x1):
                painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            for y in (y0, y1):
                painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            tol = 1e-3                    # ignore float specks from save/load round trips
            out = bool(self.out_ids) or x0 < -tol or y0 < -tol or x1 > self.bed_w + tol or y1 > self.bed_h + tol
            self._job_box = (x0, y0, x1, y1, out)
        else:
            self._job_box = None

        if self.sim:
            self._draw_sim(painter)
        # travel lines between shapes (order preview); big designs: in the cached overlay below
        elif self.preview_paths and not big:
            for kind, pl in self.preview_paths:
                if kind == "travel" and self.show_travel:
                    painter.setPen(QPen(QColor(theme.TRAVEL), 0, Qt.DotLine))
                    painter.drawLine(QPointF(*pl[0]), QPointF(*pl[1]))

        # alignment target
        if self.pick_point:
            px, py = self.pick_point
            rr = 10 / z
            pp = QPen(QColor(theme.WARN), 1.5)
            pp.setCosmetic(True)
            painter.setPen(pp)
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPointF(px, py), rr, rr)
            painter.drawEllipse(QPointF(px, py), rr * 0.3, rr * 0.3)
            painter.drawLine(QPointF(px - rr * 1.6, py), QPointF(px + rr * 1.6, py))
            painter.drawLine(QPointF(px, py - rr * 1.6), QPointF(px, py + rr * 1.6))
        # laser crosshair
        lx, ly = self.laser
        r = 14 / z
        painter.setPen(QPen(QColor(theme.LASER), 2 / z))
        painter.drawLine(QPointF(lx - r, ly), QPointF(lx + r, ly))
        painter.drawLine(QPointF(lx, ly - r), QPointF(lx, ly + r))
        painter.drawEllipse(QPointF(lx, ly), r * 0.45, r * 0.45)

        # screen-space overlays
        painter.save()
        painter.resetTransform()
        vw, vh = self.viewport().width(), self.viewport().height()
        f = QFont("Consolas")
        f.setPointSizeF(8.5)
        painter.setFont(f)
        if big:
            painter.drawPixmap(0, 0, self._overlay_pixmap(vw, vh))
            if self.sim and self.show_order and not self.no_move:
                self._draw_labels(painter, vw, vh, active=self.sim["si"], only=self.sim["si"])
        elif self.show_order and not self.no_move:      # G-code files: the order is the file's own
            self._draw_labels(painter, vw, vh, active=self.sim["si"] if self.sim else -2)
        if not self.order and not self.watermark.isNull():
            side = int(min(vw, vh) * 0.32)
            pm = self._watermark(side)
            painter.setOpacity(0.10)
            painter.drawPixmap(int((vw - pm.width()) / 2), int((vh - pm.height()) / 2) - 20, pm)
            painter.setOpacity(1.0)
            painter.setPen(QColor(theme.TEXT_DIM))
            painter.drawText(QRectF(0, (vh + side) / 2, vw, 24), Qt.AlignCenter,
                             "Open a file from the FILES tab, or File ▸ Open SVG")
        # rulers
        rw = 46
        painter.fillRect(QRectF(0, 0, rw, vh), QColor(theme.BG0))
        painter.fillRect(QRectF(0, vh - 22, vw, 22), QColor(theme.BG0))
        painter.setPen(QPen(QColor(theme.RULER_LINE), 1))
        painter.drawLine(rw, 0, rw, vh - 22)
        painter.drawLine(rw, vh - 22, vw, vh - 22)
        step = self._grid_step()
        tl = self.mapToScene(0, 0)
        br = self.mapToScene(vw, vh)
        painter.setPen(QColor(theme.RULER_TEXT))
        x = math.floor(tl.x() / step) * step
        while x <= br.x():
            sx = self.mapFromScene(QPointF(x, 0)).x()
            if sx > rw + 10:
                painter.drawText(QRectF(sx - 30, vh - 20, 60, 18), Qt.AlignCenter, f"{x:g}")
            x += step
        ylo, yhi = min(tl.y(), br.y()), max(tl.y(), br.y())
        y = math.floor(ylo / step) * step
        while y <= yhi:
            sy = self.mapFromScene(QPointF(0, y)).y()
            if sy < vh - 30:
                painter.drawText(QRectF(0, sy - 9, rw - 6, 18), Qt.AlignRight | Qt.AlignVCenter, f"{y:g}")
            y += step
        painter.setPen(QColor(theme.SEL))
        painter.drawText(QRectF(0, vh - 20, rw, 18), Qt.AlignCenter, "mm")
        # job box size / bounds warning
        if self._job_box:
            x0, y0, x1, y1, out = self._job_box
            txt = f"JOB  {x1 - x0:.1f} × {y1 - y0:.1f} mm   @ X{x0:.1f} Y{y0:.1f}"
            if out:
                n = len(self.out_ids)
                txt += (f"   ⚠ {n} OBJECT{'S' if n != 1 else ''} OUTSIDE BED" if n else "   ⚠ OUTSIDE BED")
            painter.setPen(QColor(theme.WARN if out else theme.TEXT_DIM))
            painter.drawText(QRectF(rw + 10, 6, 500, 16), Qt.AlignLeft, txt)
        if self.sim and self.sim_legend:              # style colours used in the preview
            y = 26
            for name, col in self.sim_legend:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(col))
                painter.drawRoundedRect(QRectF(rw + 10, y + 3, 10, 10), 2, 2)
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QColor(theme.TEXT))
                painter.drawText(QRectF(rw + 26, y, 300, 16), Qt.AlignLeft | Qt.AlignVCenter, name)
                y += 17
            if self.sim_now[0]:
                painter.setPen(QColor(self.sim_now[1]).lighter(130))
                painter.drawText(QRectF(rw + 10, y + 6, 500, 16), Qt.AlignLeft | Qt.AlignVCenter, self.sim_now[0])
        painter.restore()
