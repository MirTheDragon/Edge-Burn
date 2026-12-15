"""Project explorer: a folder (local or network drive) of vector files shown as preview cards."""
from __future__ import annotations

import hashlib
import os
import re
import time

from PySide6.QtCore import (Qt, Signal, QObject, QRunnable, QThreadPool, QSize, QRect, QRectF, QTimer,
                            QFileSystemWatcher, QPointF)
from PySide6.QtGui import QImage, QPainter, QColor, QPen, QFont, QPixmap, QIcon, QFontMetrics, QAction
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QListWidget,
                               QListWidgetItem, QStyledItemDelegate, QStyle, QFileDialog, QMenu, QLabel,
                               QAbstractItemView)

from . import theme
from .model import CONFIG_DIR

EXTS = (".svg", ".eburn", ".ecut", ".nc", ".gcode", ".gc", ".ngc", ".tap", ".cnc")
THUMB = QSize(176, 118)
CARD = QSize(196, 178)
ROLE_PATH = Qt.UserRole
ROLE_KIND = Qt.UserRole + 1         # "dir" | "file" | "up"
ROLE_META = Qt.UserRole + 2
THUMB_DIR = CONFIG_DIR / "thumbs"


def natural_key(s: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


# ------------------------------------------------------------------ thumbnails (background threads)
class _ThumbSignals(QObject):
    ready = Signal(str, float, QImage, str)
    cancelled = Signal(str)


class _ThumbJob(QRunnable):
    def __init__(self, path, mtime, scheme, sig, cancel=None):
        super().__init__()
        self.path, self.mtime, self.scheme, self.sig = path, mtime, scheme, sig
        self.key = ""
        self.cancel = cancel or (lambda: False)     # a job started: stop and try again after it

    def run(self):
        img = QImage(THUMB, QImage.Format_ARGB32_Premultiplied)
        sc_ = self.scheme
        img.fill(QColor(sc_.get("bg", theme.BG0)))
        try:
            if self.path.lower().endswith((".nc", ".gcode", ".gc", ".ngc", ".tap", ".cnc")):
                from .gcode_import import load_gcode, PREVIEW_MAX_LINES
                imp = load_gcode(self.path, max_lines=PREVIEW_MAX_LINES)
                shapes, doc = imp.shapes, imp.doc
            elif self.path.lower().endswith((".eburn", ".ecut")):
                from .model import load_project
                shapes, doc = load_project(self.path)
            else:
                from .svg_import import import_svg, PREVIEW_MAX_POINTS
                shapes, _, doc = import_svg(self.path, max_points=PREVIEW_MAX_POINTS, cancel=self.cancel)
            polys = []
            colors, skip = sc_.get("colors", {}), sc_.get("skip", ())
            node = doc.node_colors(list(sc_["groups"])) if sc_.get("by_group") and sc_.get("groups") else {}
            for s in shapes:
                if not doc.visible(s.id, s.visible):
                    continue
                pre = getattr(s, "preset", "")
                col = theme.style_color(colors.get(pre, theme.SEL))
                if pre not in skip and s.id in node:            # same colours as the main window
                    col = node[s.id]
                polys += [(col, pl) for pl in s.world()]
            pts = [p for _, pl in polys for p in pl]
            if pts:
                x0 = min(p[0] for p in pts); x1 = max(p[0] for p in pts)
                y0 = min(p[1] for p in pts); y1 = max(p[1] for p in pts)
                pad = 8
                sc = min((THUMB.width() - 2 * pad) / max(x1 - x0, 1e-6), (THUMB.height() - 2 * pad) / max(y1 - y0, 1e-6))
                ox = (THUMB.width() - (x1 - x0) * sc) / 2
                oy = (THUMB.height() - (y1 - y0) * sc) / 2
                # decimate to the card's pixels first: a Qt draw call holds Python's lock for its whole length, so
                # one huge drawPolyline here would freeze the window (and the laser watchdog's heartbeat) for seconds
                H = THUMB.height()
                lines = {}
                for col, pl in polys:
                    out, lx, ly = [], None, None
                    for x, y in pl:
                        px, py = ox + (x - x0) * sc, H - (oy + (y - y0) * sc)
                        if lx is None or abs(px - lx) + abs(py - ly) >= 0.6:
                            out.append(QPointF(px, py))
                            lx, ly = px, py
                    if len(out) == 1:
                        out.append(QPointF(out[0].x() + 0.5, out[0].y()))
                    lines.setdefault(col, []).append(out)
                p = QPainter(img)
                p.setRenderHint(QPainter.Antialiasing)
                for col, pls in lines.items():
                    p.setPen(QPen(QColor(col), 1.1))
                    for pts2 in pls:
                        p.drawPolyline(pts2)
                p.end()
        except Exception as e:
            from .svg_import import TooBig, Cancelled
            if isinstance(e, Cancelled):
                try:
                    self.sig.cancelled.emit(self.path)
                except RuntimeError:
                    pass
                return
            p = QPainter(img)
            p.setPen(QColor(theme.WARN))
            txt = "too big to preview\n— opens if under the limit —" if isinstance(e, TooBig) else "can't preview"
            if isinstance(e, TooBig) and (e.points > 1_000_000 or "shapes" in str(e)):
                txt = f"too big to open\n{e.points / 1e6:.1f} M {'lines' if 'lines' in str(e) else 'points'}"
            p.drawText(img.rect(), Qt.AlignCenter, txt)
            p.end()
        try:
            THUMB_DIR.mkdir(parents=True, exist_ok=True)
            img.save(str(_thumb_file(self.path, self.mtime, self.key)))
        except Exception:
            pass
        try:
            self.sig.ready.emit(self.path, self.mtime, img, self.key)
        except RuntimeError:                     # the window closed while this preview was being made
            pass


def _thumb_file(path, mtime, key=""):
    h = hashlib.sha1(f"{os.path.abspath(path)}|{mtime}|{key}".encode()).hexdigest()[:20]
    return THUMB_DIR / f"{h}.png"


# ------------------------------------------------------------------ card painting
class CardDelegate(QStyledItemDelegate):
    def __init__(self, explorer):
        super().__init__(explorer)
        self.ex = explorer

    def sizeHint(self, option, index):
        kind = index.data(ROLE_KIND)
        return QSize(CARD.width(), 40) if kind in ("dir", "up") else CARD

    def paint(self, p: QPainter, opt, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = opt.rect.adjusted(3, 3, -3, -3)
        kind = index.data(ROLE_KIND)
        path = index.data(ROLE_PATH)
        hover = bool(opt.state & QStyle.State_MouseOver)
        sel = bool(opt.state & QStyle.State_Selected)
        current = path and self.ex.current and os.path.normcase(path) == os.path.normcase(self.ex.current)
        rad = theme.RADIUS + 1
        border = theme.SEL if current else (theme.SEL_DARK if sel or hover else theme.LINE)
        p.setPen(QPen(QColor(border), 2 if current else 1))
        p.setBrush(QColor(theme.BG3 if hover else theme.BG2))
        p.drawRoundedRect(QRectF(r).adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
        p.setBrush(Qt.NoBrush)
        name = os.path.basename(path) if path else ""
        f = QFont(p.font())
        if kind in ("dir", "up"):
            p.setPen(QColor(theme.SEL))
            f.setPointSizeF(10)
            p.setFont(f)
            p.drawText(r.adjusted(10, 0, -6, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       "▲  .." if kind == "up" else f"▸  {name}")
            p.restore()
            return
        img = self.ex.thumb(path)
        tr = QRect(r.x() + (r.width() - THUMB.width()) // 2, r.y() + 6, THUMB.width(), THUMB.height())
        from PySide6.QtGui import QPainterPath
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(tr), theme.RADIUS, theme.RADIUS)
        p.save()
        p.setClipPath(clip)
        if img is not None:
            p.drawImage(tr, img)
        else:
            p.fillRect(tr, QColor(theme.BG0))
            p.setPen(QColor(theme.TEXT_DIM))
            p.drawText(tr, Qt.AlignCenter, "preview after the job" if path in self.ex.deferred else "…")
        p.restore()
        y = tr.bottom() + 6
        f.setPointSizeF(9.5)
        f.setBold(bool(current))
        p.setFont(f)
        p.setPen(QColor(theme.WHITE if current else theme.TEXT))
        fm = QFontMetrics(f)
        p.drawText(QRect(r.x() + 8, y, r.width() - 16, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(name, Qt.ElideMiddle, r.width() - 16))
        meta = index.data(ROLE_META) or ""
        if current and self.ex.dirty:
            meta = "● unsaved changes"
        f2 = QFont(f)
        f2.setBold(False)
        f2.setPointSizeF(8)
        p.setFont(f2)
        p.setPen(QColor(theme.WARN if (current and self.ex.dirty) else theme.TEXT_DIM))
        p.drawText(QRect(r.x() + 8, y + 17, r.width() - 16, 16), Qt.AlignLeft | Qt.AlignVCenter, meta)
        if current:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.SEL))
            p.drawRoundedRect(QRectF(r.x() + 1, r.y() + 8, 3, r.height() - 16), 1.5, 1.5)
            p.setBrush(Qt.NoBrush)
        p.restore()


# ------------------------------------------------------------------ the explorer
class FileExplorer(QWidget):
    openRequested = Signal(str)
    addRequested = Signal(str)
    deleteRequested = Signal(str)
    folderChanged = Signal(str)
    quickChanged = Signal(list, list)          # pinned, recent
    saveNextRequested = Signal()

    RECENT_MAX = 8

    def __init__(self, folder: str = "", colors: dict | None = None, parent=None,
                 pinned: list | None = None, recent: list | None = None):
        super().__init__(parent)
        self.pinned: list[str] = list(pinned or [])
        self.recent: list[str] = list(recent or [])
        self.folder = ""
        self.current = ""
        self.dirty = False
        self.scheme = {"colors": dict(colors or {}), "skip": [], "by_group": False, "groups": [], "bg": theme.BG0}
        self.scheme_key = repr(sorted(self.scheme.items()))
        self.cache: dict[str, tuple[float, str, QImage]] = {}
        self.pending: set[str] = set()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)            # one preview at a time: bounded memory, the UI thread keeps up
        self.busy = lambda: False                 # set by the window: True while the laser may be on
        self.deferred: set[str] = set()           # previews held back during a job
        self.sig = _ThumbSignals()
        self.sig.ready.connect(self._thumb_ready)
        self.sig.cancelled.connect(self._thumb_cancelled)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 6, 4, 4)
        lay.setSpacing(5)
        lay.addWidget(self._build_quick())
        row = QHBoxLayout()
        up = QPushButton("▲")
        up.setFixedWidth(30)
        up.setToolTip("Parent folder")
        up.clicked.connect(self.go_up)
        self.path_le = QLineEdit()
        self.path_le.setPlaceholderText("folder (local or network drive) — Enter to open")
        self.path_le.returnPressed.connect(lambda: self.set_folder(self.path_le.text().strip(), remember=True))
        br = QPushButton("…")
        br.setFixedWidth(30)
        br.setToolTip("Browse for folder")
        br.clicked.connect(self.browse)
        self.pin_btn = QPushButton("☆")
        self.pin_btn.setFixedWidth(30)
        self.pin_btn.setToolTip("Pin this folder to Quick Access")
        self.pin_btn.clicked.connect(self.toggle_pin)
        rf = QPushButton("⟳")
        rf.setFixedWidth(30)
        rf.setToolTip("Refresh")
        rf.clicked.connect(lambda: self.refresh(force=True))
        for w in (up, self.path_le, self.pin_btn, br, rf):
            row.addWidget(w)
        lay.addLayout(row)

        self.dirs = QListWidget()
        self.dirs.setFlow(QListWidget.LeftToRight)
        self.dirs.setWrapping(False)
        self.dirs.setSpacing(3)
        self.dirs.setFixedHeight(34)
        self.dirs.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.dirs.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        theme.styled(self.dirs, lambda: f"QListWidget {{ background: {theme.BG1}; border: none; }}"
                                f"QListWidget::item {{ background: {theme.BG2}; border: 1px solid {theme.LINE}; "
                                f"padding: 3px 8px; color: {theme.TEXT}; border-radius: {theme.RADIUS}px; }}"
                                f"QListWidget::item:hover {{ border: 1px solid {theme.SEL}; }}")
        self.dirs.itemClicked.connect(lambda it: self.set_folder(it.data(ROLE_PATH)))
        lay.addWidget(self.dirs)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setSpacing(2)
        self.list.setUniformItemSizes(False)
        self.list.setWrapping(True)
        self.list.setMouseTracking(True)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.verticalScrollBar().setSingleStep(18)
        self.list.setItemDelegate(CardDelegate(self))
        theme.styled(self.list, lambda: f"QListWidget {{ background: {theme.BG0}; border: 1px solid {theme.LINE}; }}")
        self.list.itemClicked.connect(self._clicked)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        from PySide6.QtGui import QShortcut, QKeySequence
        for key, fn in (("Delete", self._del_current), ("Return", self._open_current)):
            sc = QShortcut(QKeySequence(key), self.list)
            sc.setContext(Qt.WidgetShortcut)
            sc.activated.connect(fn)
        lay.addWidget(self.list, 1)

        bot = QHBoxLayout()
        self.save_btn = QPushButton("Save as next")
        self.save_btn.setProperty("accent", True)
        self.save_btn.setToolTip("Save the current layout as a new file with the next number (Ctrl+S)")
        self.save_btn.clicked.connect(self.saveNextRequested.emit)
        self.info = QLabel("")
        self.info.setProperty("role", "sub")
        bot.addWidget(self.info, 1)
        bot.addWidget(self.save_btn)
        lay.addLayout(bot)

        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(lambda _: self._refresh_soon())
        self.poll = QTimer(self, interval=4000)        # network drives don't always send change events
        self.poll.timeout.connect(lambda: self.refresh(quiet=True))
        self.poll.start()
        self._soon = QTimer(self, singleShot=True, interval=250)
        self._soon.timeout.connect(lambda: self.refresh(quiet=True))
        self._sig_listing = None
        if folder:
            self.set_folder(folder)

    # -------------------------------------------------------------- folder
    def browse(self):
        d = QFileDialog.getExistingDirectory(self, "Project folder", self.folder or os.path.expanduser("~"))
        if d:
            self.set_folder(d, remember=True)

    def go_up(self):
        if self.folder:
            parent = os.path.dirname(os.path.normpath(self.folder))
            if parent and parent != self.folder:
                self.set_folder(parent)

    # -------------------------------------------------------------- quick access (pinned + recent)
    def _build_quick(self):
        from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem, QHeaderView
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        head = QPushButton("QUICK ACCESS  ▾")
        head.setProperty("mini", True)
        head.setCheckable(True)
        head.setChecked(True)
        theme.styled(head, lambda: f"QPushButton {{ text-align: left; color: {theme.SEL}; border: none; "
                           f"background: transparent; letter-spacing: 2px; }}"
                           f"QPushButton:hover {{ color: {theme.SEL_HOT}; }}")
        self.quick = QTreeWidget()
        self.quick.setHeaderHidden(True)
        self.quick.setColumnCount(2)
        self.quick.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.quick.header().setStretchLastSection(True)
        self.quick.setIndentation(12)
        self.quick.setRootIsDecorated(True)
        self.quick.setAnimated(True)
        self.quick.setMouseTracking(True)
        self.quick.setContextMenuPolicy(Qt.CustomContextMenu)
        self.quick.customContextMenuRequested.connect(self._quick_menu)
        self.quick.itemClicked.connect(self._quick_clicked)
        theme.styled(self.quick, lambda: f"QTreeWidget {{ background: {theme.BG1}; border: 1px solid {theme.LINE}; }}"
                                 f"QTreeWidget::item {{ padding: 1px 2px; }}"
                                 f"QTreeWidget::item:hover {{ background: {theme.BG3}; }}")
        self.q_pin = QTreeWidgetItem(["★  PINNED", ""])
        self.q_rec = QTreeWidgetItem(["◷  RECENT", ""])
        for it in (self.q_pin, self.q_rec):
            it.setFlags(Qt.ItemIsEnabled)
            it.setForeground(0, QColor(theme.TEXT_DIM))
            f = it.font(0)
            f.setPointSizeF(8)
            f.setLetterSpacing(QFont.AbsoluteSpacing, 1.5)
            it.setFont(0, f)
            self.quick.addTopLevelItem(it)
        head.toggled.connect(lambda on: (self.quick.setVisible(on),
                                         head.setText("QUICK ACCESS  ▾" if on else "QUICK ACCESS  ▸")))
        v.addWidget(head)
        v.addWidget(self.quick)
        self._fill_quick()
        return box

    def _fill_quick(self):
        from PySide6.QtWidgets import QTreeWidgetItem
        for parent, paths in ((self.q_pin, self.pinned), (self.q_rec, [r for r in self.recent if r not in self.pinned])):
            parent.takeChildren()
            for pth in paths:
                name = os.path.basename(os.path.normpath(pth)) or pth
                it = QTreeWidgetItem([name, os.path.dirname(os.path.normpath(pth))])
                it.setData(0, ROLE_PATH, pth)
                it.setToolTip(0, pth)
                it.setToolTip(1, pth)
                it.setForeground(1, QColor(theme.TEXT_DIM))
                here = self.folder and os.path.normcase(os.path.normpath(pth)) == os.path.normcase(self.folder)
                if here:
                    it.setForeground(0, QColor(theme.SEL))
                exists = os.path.isdir(pth)
                if not exists:
                    it.setForeground(0, QColor(theme.TEXT_DIM))
                    it.setToolTip(0, pth + "  (not reachable right now)")
                parent.addChild(it)
            parent.setExpanded(True)
            parent.setText(1, "" if paths else "—")
        rows = 2 + len(self.pinned) + len([r for r in self.recent if r not in self.pinned])
        self.quick.setFixedHeight(min(190, 8 + rows * 19))
        if hasattr(self, "pin_btn"):
            pinned_here = bool(self.folder) and any(os.path.normcase(os.path.normpath(p)) == os.path.normcase(self.folder)
                                                    for p in self.pinned)
            self.pin_btn.setText("★" if pinned_here else "☆")
            self.pin_btn.setToolTip("Unpin this folder" if pinned_here else "Pin this folder to Quick Access")

    def _quick_clicked(self, it, col):
        pth = it.data(0, ROLE_PATH)
        if pth:
            if os.path.isdir(pth):
                self.set_folder(pth, remember=True)
            else:
                self.info.setText("folder not reachable (network drive offline?)")

    def _quick_menu(self, pos):
        it = self.quick.itemAt(pos)
        pth = it.data(0, ROLE_PATH) if it else None
        if not pth:
            return
        m = QMenu(self)
        if pth in self.pinned:
            m.addAction("Unpin", lambda: self.unpin(pth))
        else:
            m.addAction("Pin", lambda: self.pin(pth))
            m.addAction("Remove from recent", lambda: self.forget(pth))
        m.exec(self.quick.viewport().mapToGlobal(pos))

    def _norm(self, p):
        return os.path.normpath(p)

    def pin(self, p):
        p = self._norm(p)
        if p not in self.pinned:
            self.pinned.append(p)
        self._quick_changed()

    def unpin(self, p):
        p = self._norm(p)
        self.pinned = [x for x in self.pinned if os.path.normcase(x) != os.path.normcase(p)]
        self._quick_changed()

    def toggle_pin(self):
        if not self.folder:
            return
        if any(os.path.normcase(x) == os.path.normcase(self.folder) for x in self.pinned):
            self.unpin(self.folder)
        else:
            self.pin(self.folder)

    def forget(self, p):
        self.recent = [x for x in self.recent if os.path.normcase(x) != os.path.normcase(self._norm(p))]
        self._quick_changed()

    def remember(self, p=None):
        """Put a folder at the top of Recent (keeps the last RECENT_MAX)."""
        p = self._norm(p or self.folder)
        if not p:
            return
        self.recent = [p] + [x for x in self.recent if os.path.normcase(x) != os.path.normcase(p)]
        self.recent = self.recent[: self.RECENT_MAX]
        self._quick_changed()

    def _quick_changed(self):
        self._fill_quick()
        self.quickChanged.emit(list(self.pinned), list(self.recent))

    def set_folder(self, folder: str, remember: bool = False):
        if not folder or not os.path.isdir(folder):
            self.info.setText("folder not found")
            return
        if self.folder and self.folder in self.watcher.directories():
            self.watcher.removePath(self.folder)
        self.pool.clear()                         # previews queued for the old folder: not needed any more
        self.pending.clear()
        self.deferred.clear()
        self.folder = os.path.normpath(folder)
        self.path_le.setText(self.folder)
        self.watcher.addPath(self.folder)
        self._sig_listing = None
        self.refresh(force=True)
        if remember:
            self.remember()
        else:
            self._fill_quick()
        self.folderChanged.emit(self.folder)

    def _refresh_soon(self):
        self._soon.start()

    def _listing(self):
        dirs, files = [], []
        try:
            with os.scandir(self.folder) as it:
                for e in it:
                    if e.name.startswith("."):
                        continue
                    try:
                        if e.is_dir():
                            dirs.append((e.name, 0, 0))
                        elif e.name.lower().endswith(EXTS):
                            st = e.stat()
                            files.append((e.name, st.st_mtime, st.st_size))
                    except OSError:
                        pass
        except OSError:
            return None
        dirs.sort(key=lambda d: natural_key(d[0]))
        files.sort(key=lambda f: natural_key(f[0]))
        return dirs, files

    def refresh(self, force=False, quiet=False):
        if not self.folder:
            return
        lst = self._listing()
        if lst is None:
            self.info.setText("folder unavailable (network?)")
            return
        sig = repr(lst)
        if sig == self._sig_listing and not force:
            return
        self._sig_listing = sig
        dirs, files = lst
        scroll = self.list.verticalScrollBar().value()
        self.list.clear()
        self.dirs.clear()
        for name, _, _ in dirs:
            it = QListWidgetItem(f"▸ {name}")
            it.setData(ROLE_PATH, os.path.join(self.folder, name))
            self.dirs.addItem(it)
        self.dirs.setVisible(bool(dirs))
        for name, mtime, size in files:
            it = QListWidgetItem()
            path = os.path.join(self.folder, name)
            it.setData(ROLE_KIND, "file")
            it.setData(ROLE_PATH, path)
            it.setData(ROLE_META, f"{time.strftime('%d %b %H:%M', time.localtime(mtime))}  ·  {size / 1024:.0f} kB")
            it.setSizeHint(CARD)
            it.setToolTip(path)
            self.list.addItem(it)
        self.list.verticalScrollBar().setValue(scroll)
        for name, _, _ in files:                   # prefetch previews in the background
            self.thumb(os.path.join(self.folder, name))
        self.info.setText(f"{len(files)} file(s)" + (f" · {len(dirs)} folder(s)" if dirs else ""))

    # -------------------------------------------------------------- thumbnails
    def thumb(self, path):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return None
        sk = self.scheme_key
        c = self.cache.get(path)
        if c and c[0] == mtime and c[1] == sk:
            return c[2]
        f = _thumb_file(path, mtime, sk)
        if f.exists():
            img = QImage(str(f))
            if not img.isNull():
                self.cache[path] = (mtime, sk, img)
                return img
        key = f"{path}|{mtime}|{sk}"
        if self.busy():                           # laser on: previews wait (they compete with the streamer)
            self.deferred.add(path)
            return c[2] if c else None
        if key not in self.pending:
            self.pending.add(key)
            job = _ThumbJob(path, mtime, dict(self.scheme), self.sig, cancel=lambda: self.busy())
            job.key = sk
            self.pool.start(job)
        return c[2] if c else None                     # old picture until the new one is ready

    def set_scheme(self, colors: dict, skip=(), by_group=False, groups=(), bg=None):
        """Card previews use the same colours as the main window: preset colours, or the layer / group
        colours of the current theme. A change re-renders the cards (each colour scheme is cached)."""
        sch = {"colors": dict(colors), "skip": sorted(skip), "by_group": bool(by_group),
               "groups": list(groups), "bg": bg or theme.BG0}
        key = repr(sorted(sch.items()))
        if key == self.scheme_key:
            return
        self.scheme, self.scheme_key = sch, key
        self.list.viewport().update()

    @property
    def colors(self):
        return self.scheme["colors"]

    @colors.setter
    def colors(self, v):
        self.set_scheme(v, self.scheme["skip"], self.scheme["by_group"], self.scheme["groups"], self.scheme["bg"])

    def _thumb_cancelled(self, path):
        """A preview stopped because a job started: make it after the job."""
        self.pending = {k for k in self.pending if not k.startswith(path + "|")}
        self.deferred.add(path)
        self.list.viewport().update()

    def resume_previews(self):
        """The job ended: make the previews that were held back."""
        if self.deferred and not self.busy():
            self.deferred.clear()
            self.list.viewport().update()

    def _thumb_ready(self, path, mtime, img, key=""):
        self.pending.discard(f"{path}|{mtime}|{key}")
        if key == self.scheme_key or path not in self.cache:
            self.cache[path] = (mtime, key, img)
        self.list.viewport().update()

    # -------------------------------------------------------------- interaction
    def set_current(self, path: str, dirty: bool = False):
        self.current = path or ""
        self.dirty = dirty
        self.list.viewport().update()

    def set_dirty(self, dirty: bool):
        if dirty != self.dirty:
            self.dirty = dirty
            self.list.viewport().update()

    def _clicked(self, it):
        kind, path = it.data(ROLE_KIND), it.data(ROLE_PATH)
        if kind in ("dir", "up"):
            self.set_folder(path)
        elif path and os.path.normcase(path) != os.path.normcase(self.current or ""):
            self.openRequested.emit(path)

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        if not it or it.data(ROLE_KIND) != "file":
            return
        path = it.data(ROLE_PATH)
        m = QMenu(self)
        m.addAction("Open", lambda: self.openRequested.emit(path))
        m.addAction("Add to current job", lambda: self.addRequested.emit(path))
        if os.name == "nt":
            m.addAction("Show in Explorer", lambda: os.system(f'explorer /select,"{path}"'))
        m.addSeparator()
        m.addAction("Delete…", lambda: self.deleteRequested.emit(path))
        m.exec(self.list.viewport().mapToGlobal(pos))

    def _del_current(self):
        it = self.list.currentItem()
        if it and it.data(ROLE_KIND) == "file":
            self.deleteRequested.emit(it.data(ROLE_PATH))

    def _open_current(self):
        it = self.list.currentItem()
        if it:
            self._clicked(it)

    def card_rect(self, path):
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(ROLE_PATH) == path:
                return self.list.visualItemRect(it)
        return None
