"""Project explorer: a folder (local or network drive) of vector files shown as preview cards."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
import os
import re
import time

from PySide6.QtCore import (Qt, Signal, QObject, QSize, QRect, QRectF, QTimer,
                            QFileSystemWatcher, QPointF)
from PySide6.QtGui import QImage, QPainter, QColor, QPen, QFont, QPixmap, QIcon, QFontMetrics, QAction
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QListWidget,
                               QListWidgetItem, QStyledItemDelegate, QStyle, QFileDialog, QMenu, QLabel,
                               QAbstractItemView)

from . import theme
from .model import CONFIG_DIR
from .paintguard import guard
from .fsutil import replace as _replace

EXTS = (".svg", ".eburn", ".ecut", ".nc", ".gcode", ".gc", ".ngc", ".tap", ".cnc")
THUMB = QSize(176, 118)
CARD = QSize(196, 178)
ROLE_PATH = Qt.UserRole
ROLE_KIND = Qt.UserRole + 1         # "dir" | "file" | "up"
ROLE_META = Qt.UserRole + 2


def natural_key(s: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


# ------------------------------------------------------------------ card pictures: a cache and a worker process
PREVIEW_DIR = CONFIG_DIR / "previews"
PREVIEW_KEEP_DAYS = 10          # a folder's cards go once you've worked on this many days without opening it


def _h(text: str, n: int = 16) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:n]


class PreviewCache:
    """Card pictures, kept only for folders you open in the Files tab: one cache folder per visited folder, one PNG
    per file version (name + size + modification time + colour scheme). They are temporary: at each start, the
    cards of folders not opened on the last PREVIEW_KEEP_DAYS days that Edge Burn was used are deleted (days, not
    sessions: many starts on one day count once; days without work don't count)."""

    def __init__(self, root=PREVIEW_DIR, keep_days: int = PREVIEW_KEEP_DAYS, today: str | None = None):
        self.root = Path(root)
        self.keep_days = max(1, int(keep_days))
        import datetime
        self.today = today or datetime.date.today().isoformat()
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            days_f = self.root / "workdays.json"
            try:
                days = json.load(open(days_f, encoding="utf-8"))
            except (OSError, ValueError):
                days = []
            if self.today not in days:
                days.append(self.today)
                days = sorted(set(days))[-400:]
                tmp = str(days_f) + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(days, f)
                _replace(tmp, days_f)
            self.days = days
            self.evict()
            old = CONFIG_DIR / "thumbs"                # the single shared cache of earlier versions
            if old.exists() and self.root == PREVIEW_DIR:
                import shutil
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            self.days = [self.today]

    def evict(self) -> list:
        """Delete the cards of folders not opened on any of the last keep_days work days."""
        import shutil
        gone = []
        for d in self.root.iterdir() if self.root.exists() else []:
            if not d.is_dir():
                continue
            try:
                last = json.load(open(d / "folder.json", encoding="utf-8")).get("last_day", "")
            except (OSError, ValueError):
                last = ""
            if sum(1 for day in self.days if day > last) >= self.keep_days:
                shutil.rmtree(d, ignore_errors=True)
                gone.append(d.name)
        return gone

    def dir_for(self, folder: str) -> Path:
        return self.root / _h(os.path.normcase(os.path.abspath(folder)))

    def visit(self, folder: str, names=None):
        """Opening a folder: mark it used today, and drop cards of files that are no longer there."""
        d = self.dir_for(folder)
        try:
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / "folder.json.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"folder": os.path.abspath(folder), "last_day": self.today}, f)
            _replace(tmp, d / "folder.json")
            if names is not None:
                keep = {_h(n, 12) for n in names}
                for f in d.iterdir():
                    if f.suffix in (".png", ".err") and f.name.split("-", 1)[0] not in keep:
                        f.unlink(missing_ok=True)
        except OSError:
            pass

    def key(self, path: str, st, scheme_key: str) -> str:
        return f"{_h(os.path.basename(path), 12)}-{st.st_size}-{st.st_mtime_ns}-{_h(scheme_key, 8)}"

    def files(self, path: str, key: str) -> tuple[Path, Path]:
        d = self.dir_for(os.path.dirname(path))
        return d / f"{key}.png", d / f"{key}.err"

    def older(self, path: str, key: str):
        """The newest card of an earlier version of this file (shown, dated, until the new one is ready)."""
        d = self.dir_for(os.path.dirname(path))
        try:
            cands = [f for f in d.glob(_h(os.path.basename(path), 12) + "-*.png") if f.stem != key]
        except OSError:
            return None
        return max(cands, key=lambda f: f.stat().st_mtime) if cands else None

    def prune_versions(self, path: str, key: str):
        d = self.dir_for(os.path.dirname(path))
        for f in d.glob(_h(os.path.basename(path), 12) + "-*"):
            if f.stem != key and f.suffix in (".png", ".err"):
                f.unlink(missing_ok=True)


def _cfg_keep_days() -> int:
    try:
        return int(json.load(open(CONFIG_DIR / "app.json", encoding="utf-8")).get("preview_keep_days", PREVIEW_KEEP_DAYS))
    except (OSError, ValueError, TypeError, AttributeError):
        return PREVIEW_KEEP_DAYS


def _card_error_text(e: dict) -> str:
    if e.get("too_big"):
        from .svg_import import MAX_POINTS
        if e.get("what") == "shapes" or (e.get("points") or 0) > MAX_POINTS:
            return f"too big to open\n{(e.get('points') or 0) / 1e6:.1f} M {e.get('what', 'points')}"
        return "too big to preview\n— opens if under the limit —"
    if "too long" in (e.get("error") or ""):
        return "too slow to preview"
    return "can't preview"


class PreviewWorker(QObject):
    """Runs preview_worker.py as a separate, low-priority process and feeds it one file at a time, smallest first.
    Its own process, so rendering can never freeze the window or delay the laser streamer."""
    done = Signal(str, str, dict)              # path, key, result

    TIMEOUT_S = 90.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc = None
        self.queue: dict[str, tuple] = {}      # path → (size, key, out, scheme)
        self.current = None                    # (id, path, key, size)
        self.n = 0
        self.renders = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._timeout)
        self._buf = b""

    def request(self, path, size, key, out, scheme):
        if self.current and self.current[1] == path and self.current[2] == key:
            return
        self.queue[path] = (size, key, out, scheme)
        QTimer.singleShot(0, self._next)

    def clear(self):
        self.queue.clear()

    def busy_with(self, path) -> bool:
        return path in self.queue or bool(self.current and self.current[1] == path)

    def _start(self):
        from PySide6.QtCore import QProcess
        self.proc = QProcess(self)
        exe = sys.executable
        if sys.platform == "win32" and exe.lower().endswith("python.exe"):
            alt = exe[:-10] + "pythonw.exe"
            exe = alt if os.path.exists(alt) else exe
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._ended)
        self.proc.start(exe, ["-E", "-s", os.path.join(os.path.dirname(os.path.abspath(__file__)), "preview_worker.py")])
        self._buf = b""

    def _next(self):
        if self.current or not self.queue:
            return
        from PySide6.QtCore import QProcess
        if self.proc is None or self.proc.state() == QProcess.NotRunning:
            self._start()
        path = min(self.queue, key=lambda k: self.queue[k][0])              # smallest file first
        size, key, out, scheme = self.queue.pop(path)
        self.n += 1
        self.current = (self.n, path, key, size)
        req = {"id": self.n, "path": path, "out": str(out), "scheme": scheme}
        self.proc.write((json.dumps(req) + "\n").encode())
        self.timer.start(int(self.TIMEOUT_S * 1000))

    def _read(self):
        self._buf += bytes(self.proc.readAllStandardOutput())
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            try:
                res = json.loads(line)
            except ValueError:
                continue
            if self.current and res.get("id") == self.current[0]:
                self._finish(res)

    def _finish(self, res):
        self.timer.stop()
        _, path, key, size = self.current
        self.current = None
        self.renders += 1
        if size > 5_000_000 or self.renders % 200 == 0:
            self._restart()                                                # give the big file's memory back
        self.done.emit(path, key, res)
        QTimer.singleShot(0, self._next)

    def _restart(self):
        if self.proc is not None:
            p, self.proc = self.proc, None
            try:
                p.finished.disconnect(self._ended)
            except (RuntimeError, TypeError):
                pass
            p.kill()
            p.waitForFinished(1000)
            p.deleteLater()

    def _timeout(self):
        if self.current:
            self._restart()
            self._finish({"ok": False, "error": "took too long to preview"})

    def _ended(self, *a):
        if self.current:                                                   # crashed on this file
            self._finish({"ok": False, "error": "the preview worker stopped on this file"})

    def stop(self):
        self.queue.clear()
        self.current = None
        self.timer.stop()
        self._restart()


# ------------------------------------------------------------------ card painting
class CardDelegate(QStyledItemDelegate):
    def __init__(self, explorer):
        super().__init__(explorer)
        self.ex = explorer

    def sizeHint(self, option, index):
        kind = index.data(ROLE_KIND)
        return QSize(CARD.width(), 40) if kind in ("dir", "up") else CARD

    @guard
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
        if isinstance(img, QImage):
            p.drawImage(tr, img)
            if path in self.ex.updating:                     # an earlier version's card: a new one is on its way
                f = QFont(p.font())
                f.setPointSizeF(7.5)
                p.setFont(f)
                badge = QRect(tr.right() - 62, tr.bottom() - 16, 58, 13)
                p.fillRect(badge, QColor(0, 0, 0, 150))
                p.setPen(QColor(theme.TEXT))
                p.drawText(badge, Qt.AlignCenter, "updating…")
        else:
            p.fillRect(tr, QColor(theme.BG0))
            if isinstance(img, dict):
                p.setPen(QColor(theme.WARN))
                p.drawText(tr, Qt.AlignCenter, _card_error_text(img))
            else:
                p.setPen(QColor(theme.TEXT_DIM))
                p.drawText(tr, Qt.AlignCenter, "…")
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
        self.scheme = {"colors": dict(colors or {}), "skip": [], "by_group": False, "groups": [], "bg": theme.BG0,
                       "theme": theme.NAME}
        self.scheme_key = repr(sorted(self.scheme.items()))
        self.cache: dict[str, tuple] = {}        # path → (stat signature, key, QImage | error dict, dated?)
        self.updating: set[str] = set()           # cards showing an older picture while the new one is made
        self.busy = lambda: False                 # (kept for the window; previews run in their own process now)
        self.deferred: set[str] = set()
        self.store = PreviewCache(keep_days=_cfg_keep_days())
        self.worker = PreviewWorker(self)
        self.worker.done.connect(self._thumb_ready)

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
        self.worker.clear()                       # previews queued for the old folder: not needed any more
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
        self.store.visit(self.folder, [name for name, _, _ in files])   # a visited folder: its cards are kept
        for name, _, _ in files:                   # queue previews (the worker takes the smallest file first)
            self.thumb(os.path.join(self.folder, name))
        self.info.setText(f"{len(files)} file(s)" + (f" · {len(dirs)} folder(s)" if dirs else ""))

    # -------------------------------------------------------------- thumbnails
    def thumb(self, path):
        """The card picture for this file: a QImage, an error dict (shown as text), or None (not made yet).
        Called on every paint, so cheap: one stat() and a dictionary look-up."""
        try:
            st = os.stat(path)
        except OSError:
            return None
        sig = (st.st_size, st.st_mtime_ns, self.scheme_key)
        c = self.cache.get(path)
        if c and c[0] == sig:
            return c[2]
        key = self.store.key(path, st, self.scheme_key)
        png, err = self.store.files(path, key)
        if png.exists():
            img = QImage(str(png))
            if not img.isNull():
                self.cache[path] = (sig, key, img, False)
                self.updating.discard(path)
                return img
        if err.exists():
            try:
                e = json.load(open(err, encoding="utf-8"))
                self.cache[path] = (sig, key, e, False)
                self.updating.discard(path)
                return e
            except (OSError, ValueError):
                pass
        if not self.worker.busy_with(path) or (self.worker.queue.get(path, (0, key))[1] != key):
            self.worker.request(path, st.st_size, key, png, dict(self.scheme))
        old = c[2] if c else None
        if old is None:                                       # an earlier version's card, until the new one
            f = self.store.older(path, key)
            if f is not None:
                img = QImage(str(f))
                old = None if img.isNull() else img
        if old is not None:
            self.updating.add(path)
        return old

    def set_scheme(self, colors: dict, skip=(), by_group=False, groups=(), bg=None):
        """Card previews use the same colours as the main window: preset colours, or the layer / group
        colours of the current theme. A change re-renders the cards (each colour scheme is cached)."""
        sch = {"colors": dict(colors), "skip": sorted(skip), "by_group": bool(by_group),
               "groups": list(groups), "bg": bg or theme.BG0, "theme": theme.NAME}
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

    def resume_previews(self):
        """(Previews no longer pause during a job: they run in their own low-priority process.)"""

    def _thumb_ready(self, path, key, res):
        png, err = self.store.files(path, key)
        if not res.get("ok"):
            try:
                tmp = str(err) + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(res, f)
                _replace(tmp, err)
            except OSError:
                pass
        self.store.prune_versions(path, key)
        self.cache.pop(path, None)
        self.updating.discard(path)
        self.list.viewport().update()

    def previews_settled(self) -> bool:
        """No preview waiting or being made."""
        return not self.worker.queue and not self.worker.current

    def card(self, path):
        """The finished card for the current version and colours (QImage or error dict), else None."""
        img = self.thumb(path)
        return None if path in self.updating else img

    def shutdown(self):
        """The window closes: stop the preview worker."""
        self.worker.stop()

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
