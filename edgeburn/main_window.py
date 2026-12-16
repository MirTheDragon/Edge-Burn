"""Main window — LaserGRBL-style layout: control column on the left, work area on the right."""
from __future__ import annotations

import os
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QSize, QRectF
from PySide6.QtGui import QAction, QShortcut, QKeySequence, QColor, QTextCharFormat, QFont, QPixmap, QPainter, QIcon
from PySide6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QGridLayout, QComboBox,
                               QPushButton, QLabel, QLineEdit, QProgressBar, QSpinBox, QPlainTextEdit,
                               QTabWidget, QTreeWidget, QTreeWidgetItem, QSlider, QFileDialog, QMessageBox,
                               QAbstractItemView, QSplitter, QListWidget, QListWidgetItem, QFrame, QMenu, QDialog)

from . import theme
from .canvas import Canvas
from dataclasses import asdict
from .model import (Shape, Preset, load_app, save_app, diagnose, repair, join_shapes, auto_order,
                    save_project, load_project, active_profile, profile_presets, ORDER_MODES)
from .svg_import import import_svg, export_svg, next_name
from .doc import Doc
from .explorer import FileExplorer
from .layers import LayersPanel
from .widgets import SlidePanel, EdgeHandle
from .preview import PreviewBar
from .gcode import compile_job
from .gcode_import import load_gcode, EXTS as GC_EXTS, PRESET as GC_PRESET
from .grbl import Grbl
from .protocol import RT_HOLD, RT_RESUME
import re as _re
_M3_RE = _re.compile(r"(?<![A-Za-z0-9])[Mm]0*3(?![0-9])")
from .transport import endpoint_label
from .dialogs import PresetDialog, GrblSettingsDialog, AppSettingsDialog, ProfilesDialog, FaultDialog, AlignDialog
from .numpad import NumpadJog

VERSION = "1.8.0"


class ShapeTree(QTreeWidget):
    """Shape list; drag rows to change cut order."""

    def __init__(self, on_reorder):
        super().__init__()
        self.on_reorder = on_reorder
        self.setColumnCount(4)
        self.setHeaderLabels(["#", "Shape", "Preset", "Status"])
        self.setRootIsDecorated(False)
        self.setAlternatingRowColors(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.header().setStretchLastSection(True)
        self.setColumnWidth(0, 34)
        self.setColumnWidth(1, 150)
        self.setColumnWidth(2, 90)

    def dropEvent(self, e):
        super().dropEvent(e)
        self.on_reorder()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        import sys as _sys
        # Python hands its lock between threads every 5 ms by default; when a background thread (file previews)
        # is busy, every Qt call the UI thread makes can wait that long to get it back. 1 ms keeps the window,
        # the streamer and the watchdog heartbeat responsive.
        _sys.setswitchinterval(0.001)
        # a drawing error is logged once and never stops a job (see paintguard); tell the user where to look
        from . import paintguard as _pg
        _pg.on_error = lambda name, last: QTimer.singleShot(0, lambda: self.log(
            f"drawing error in {name}: {last} — details in crash.log; the job is not affected", "err"))
        # The importer accepts groups nested up to MAX_DEPTH deep, so every tree walk in the app (layers, colours,
        # visibility) must cope with that too. Python 3.12+ guards the C stack separately, so this only allows
        # deeper pure-Python recursion.
        from .svg_import import MAX_DEPTH
        _sys.setrecursionlimit(max(_sys.getrecursionlimit(), 3 * MAX_DEPTH + 2000))
        self.setWindowTitle(f"Edge Burn v{VERSION}")
        self.resize(1440, 900)
        self.cfg = load_app()
        if self.cfg.get("theme", "night") != theme.NAME:          # saved theme, before any widget exists
            from PySide6.QtWidgets import QApplication as _QA
            if _QA.instance() is not None:
                _QA.instance().setStyleSheet(theme.apply(self.cfg.get("theme", "night")))
        self.profile = active_profile(self.cfg)
        self.presets: list[Preset] = profile_presets(self.profile)
        self.shapes: list[Shape] = []
        self.doc = Doc()
        self.filename = ""
        self.current_file = ""
        self.dirty = False
        self.align_dlg = None
        self.job = None
        self.gcode = None                  # Imported G-code file (runs as written), or None
        self.grbl = Grbl(self.cfg)
        self.fault_dlg = None
        self._sync_tree = False
        self._recompile_stale = False      # an edit during a job: recompile once the laser is off
        self._was_busy = False

        self._build_menu()
        self._build_ui()
        self._wire_grbl()
        self._refresh_presets_combo()
        self._refresh_profiles_combo()
        self._set_connected(False, "")
        self.numpad = NumpadJog(self)
        self.numpad.changed.connect(self._numpad_changed)
        self.jog_feed.valueChanged.connect(lambda _: self._numpad_changed())
        self.jog_step.valueChanged.connect(lambda _: self._numpad_changed())
        from PySide6.QtWidgets import QApplication
        QApplication.instance().installEventFilter(self.numpad)
        from .widgets import DecimalKeyFix
        self._decimal_fix = DecimalKeyFix(self)
        QApplication.instance().installEventFilter(self._decimal_fix)
        QTimer.singleShot(0, self.canvas.fit)
        QTimer.singleShot(300, self._startup)
        self._after_job_timer = QTimer(self, interval=1000)
        self._after_job_timer.timeout.connect(self._after_job_check)
        self._after_job_timer.start()

    def _startup(self):
        cp = Grbl.read_journal()
        if cp and cp.get("job"):
            r = QMessageBox.question(
                self, "Interrupted job found",
                "Edge Burn was closed while a job was running.\n\nRestore it so you can resume where it stopped? "
                "(You'll need to home the machine or confirm the position first.)",
                QMessageBox.Yes | QMessageBox.No)
            if r == QMessageBox.Yes:
                self.grbl.restore_journal(cp)
                if cp.get("endpoint"):
                    self.grbl.connect_to(cp["endpoint"])
                return
            self.grbl.discard_journal()
        if self.cfg.get("auto_connect", True):
            self.grbl.scan(autoconnect=True)

    # =================================================================== UI
    def _build_menu(self):
        mb = self.menuBar()

        def act(menu, text, fn, sc=None):
            a = QAction(text, self)
            a.triggered.connect(fn)
            if isinstance(sc, (list, tuple)):
                a.setShortcuts([QKeySequence(k) for k in sc])
            elif sc:
                a.setShortcut(QKeySequence(sc))
            menu.addAction(a)
            return a

        m = mb.addMenu("Grbl")
        act(m, "Discover lasers (network + USB)…", self.discover, "Ctrl+D")
        act(m, "Find laser and connect", lambda: self.grbl.scan(autoconnect=not self.grbl.is_open()))
        act(m, "Connect / disconnect", self._toggle_connect)
        act(m, "GRBL configuration ($$)…", self._grbl_settings)
        act(m, "Link test (discovery, latency, safe streaming test)…", self.link_test)
        act(m, "Set up laser WiFi (over USB)…", self.wifi_setup)
        m.addSeparator()
        act(m, "Run from line…", self.run_from_line)
        m.addSeparator()
        act(m, "Home ($H)", lambda: self.grbl.send("$H"))
        act(m, "Unlock ($X)", lambda: self.grbl.send("$X"))
        act(m, "Soft reset", self.grbl.soft_reset)

        m = mb.addMenu("File")
        act(m, "Open SVG…", self.open_svg, "Ctrl+O")
        act(m, "Add SVG to job…", lambda: self.open_svg(add=True))
        act(m, "Open G-code file (.nc, .gcode…)…", self.open_gcode, "Ctrl+Shift+O")
        m.addSeparator()
        act(m, "Save as next version (cut1 → cut2)", self.save_next, "Ctrl+S")
        act(m, "Save — overwrite current file", self.save_overwrite, "Ctrl+Shift+S")
        act(m, "Save as…", self.save_as)
        m.addSeparator()
        act(m, "Open project…", self.open_project)
        act(m, "Save project…", self.save_project)
        act(m, "Export G-code…", self.export_gcode, "Ctrl+E")
        m.addSeparator()
        act(m, "Exit", self.close)

        m = mb.addMenu("Edit")
        act(m, "Cut presets…", self.edit_presets, "Ctrl+P")
        m.addSeparator()
        act(m, "Repair all (join gaps, drop fragments/duplicates)", self.repair_all, "Ctrl+R")
        act(m, "Join selected shapes into one", self.join_selected, "Ctrl+J")
        act(m, "Auto order (current mode)", self.auto_order)
        act(m, "Select all shapes", self._select_all)
        act(m, "Delete selected shapes", self.delete_selected)
        m.addSeparator()
        act(m, "Convert G-code to editable shapes", self.convert_gcode)

        m = mb.addMenu("View")
        act(m, "Fit to window", lambda: self.canvas.fit())
        act(m, "Show / hide left panel", lambda: self.left_panel.toggle(), ("F7", "Ctrl+["))
        act(m, "Show / hide layers panel", lambda: self.right_panel.toggle(), ("F8", "Ctrl+]"))
        act(m, "Live cut preview", lambda: self.preview_btn.toggle(), "Ctrl+Shift+P")
        m.addSeparator()
        for label, attr in (("Show cut order numbers", "show_order"), ("Show travel moves", "show_travel"),
                            ("Highlight broken paths", "show_issues")):
            a = QAction(label, self, checkable=True, checked=True)
            a.toggled.connect(lambda v, at=attr: (setattr(self.canvas, at, v), self.canvas.refresh()))
            m.addAction(a)
        a = QAction("Colour by layer / group (off: by style)", self, checkable=True,
                    checked=self.cfg.get("color_by_group", True))
        a.toggled.connect(self.set_color_by_group)
        m.addAction(a)
        self.act_color_by_group = a

        m = mb.addMenu("Tools")
        act(m, "Machine profiles…", self.edit_profiles)
        act(m, "Connection & app settings…", self.app_settings)
        act(m, "Numpad jog on/off (Ctrl+5)", lambda: self.numpad.toggle())
        act(m, "Align on a cut corner…", self.align_dialog)
        act(m, "Kerf test (measure beam width)…", self.kerf_test)
        act(m, "Test patterns (power vs speed, cutting, shake)…", self.test_patterns)
        act(m, "Custom buttons…", self.custom_buttons)
        act(m, "Laser usage (hours, module life)…", self.laser_usage)
        act(m, "Keyboard shortcuts…", self.edit_hotkeys)

        m = mb.addMenu("?")
        logo_path = os.path.join(os.path.dirname(__file__), "assets", "logo.png").replace("\\", "/")
        act(m, "About Edge Burn", self.about)

        for a in self._menu_actions():
            a.setProperty("default_keys", [k.toString() for k in a.shortcuts()])
        self._apply_hotkeys()
        corner = QWidget(mb)
        self._corner = corner
        cl = QHBoxLayout(corner)
        cl.setContentsMargins(0, 0, 12, 0)
        cl.setSpacing(8)
        logo = QLabel()
        from PySide6.QtGui import QPixmap
        pm = QPixmap(os.path.join(os.path.dirname(__file__), "assets", "logo.png"))
        if not pm.isNull():
            logo.setPixmap(pm.scaledToHeight(22, Qt.SmoothTransformation))
        cl.addWidget(logo)
        t = QLabel("EDGE BURN")
        t.setProperty("role", "title")
        s = QLabel("//  EDGE KINETICA")
        s.setProperty("role", "sub")
        cl.addWidget(t)
        cl.addWidget(s)
        mb.setCornerWidget(corner, Qt.TopRightCorner)

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        # ---------------------------------------------------------- left column
        left = QWidget()
        left.setObjectName("leftcontent")
        L = QVBoxLayout(left)
        L.setContentsMargins(8, 8, 8, 8)
        L.setSpacing(6)

        g = QGridLayout()
        g.setHorizontalSpacing(6)
        g.addWidget(self._cap("LASER"), 0, 0)
        self.dev_cb = QComboBox()
        self.dev_cb.setMinimumWidth(150)
        self.dev_cb.addItem("Auto-detect", None)
        self.dev_cb.setToolTip("Scan finds USB and WiFi (telnet :23) controllers")
        g.addWidget(self.dev_cb, 0, 1, 1, 3)
        rp = QPushButton("Scan")
        rp.setProperty("kind", "info")
        rp.setToolTip("Search USB ports and the local network for the laser")
        rp.clicked.connect(lambda: self.grbl.scan(autoconnect=False))
        g.addWidget(rp, 0, 4)
        self.conn_btn = QPushButton("Connect")
        self.conn_btn.setProperty("kind", "connect")
        self.conn_btn.setProperty("accent", True)
        self.conn_btn.clicked.connect(self._toggle_connect)
        g.addWidget(self.conn_btn, 0, 5)
        g.addWidget(self._cap("MACHINE"), 3, 0)
        self.prof_cb = QComboBox()
        self.prof_cb.activated.connect(self._profile_chosen)
        g.addWidget(self.prof_cb, 3, 1, 1, 4)
        pe = QPushButton("Edit…")
        pe.clicked.connect(self.edit_profiles)
        g.addWidget(pe, 3, 5)
        self.link_lbl = QLabel("● OFFLINE")
        theme.styled(self.link_lbl, lambda: f"color: {theme.TEXT_DIM}; font-size: 8pt; letter-spacing: 1px;")
        g.addWidget(self.link_lbl, 4, 1, 1, 5)

        g.addWidget(self._cap("FILE"), 1, 0)
        self.file_le = QLineEdit()
        self.file_le.setReadOnly(True)
        self.file_le.setPlaceholderText("no file — File ▸ Open SVG")
        g.addWidget(self.file_le, 1, 1, 1, 4)
        ob = QPushButton("Open")
        ob.clicked.connect(lambda: self.open_svg())
        g.addWidget(ob, 1, 5)

        g.addWidget(self._cap("JOB"), 2, 0)
        self.prog = QProgressBar()
        self.prog.setFormat("%p%")
        self.prog.setValue(0)
        g.addWidget(self.prog, 2, 1, 1, 2)
        g.addWidget(self._cap("REPEAT"), 2, 3)
        self.repeat_sb = QSpinBox()
        self.repeat_sb.setRange(1, 99)
        self.repeat_sb.setToolTip("Run the whole job this many times")
        self.repeat_sb.valueChanged.connect(lambda _: self._recompile())
        g.addWidget(self.repeat_sb, 2, 4)
        self.run_btn = QPushButton("▶ Run")
        self.run_btn.setProperty("kind", "run")
        self.run_btn.setProperty("accent", True)
        self.run_btn.clicked.connect(lambda: self.run_job())      # clicked carries a bool: never into start_line
        g.addWidget(self.run_btn, 2, 5)
        g.setColumnStretch(1, 1)
        L.addLayout(g)

        self.cmd = QLineEdit()
        self.cmd.setObjectName("cmd")
        self.cmd.setPlaceholderText("type G-code / $ command, Enter to send")
        self.cmd.returnPressed.connect(self._send_cmd)
        L.addWidget(self.cmd)

        # tabs: files / shapes / issues / console
        self.tabs = QTabWidget()
        L.addWidget(self.tabs, 1)
        self.explorer = FileExplorer(self.cfg.get("explorer_dir") or self.cfg.get("last_dir", ""),
                                     {p.name: p.color for p in self.presets},
                                     pinned=self.cfg.get("pinned_dirs", []), recent=self.cfg.get("recent_dirs", []))
        self.explorer.quickChanged.connect(self._quick_changed)
        self.explorer.busy = lambda: self.grbl._laser_may_be_on()     # no previews while the laser may be on
        self.explorer.openRequested.connect(self.open_from_explorer)
        self.explorer.addRequested.connect(lambda p: self.load_svg(p, add=True))
        self.explorer.deleteRequested.connect(self.delete_file)
        self.explorer.saveNextRequested.connect(self.save_next)
        self.explorer.folderChanged.connect(self._explorer_folder)
        self.tabs.addTab(self.explorer, "Files")

        shp = QWidget()
        sl = QVBoxLayout(shp)
        sl.setContentsMargins(4, 6, 4, 4)
        self.tree = ShapeTree(self._tree_reordered)
        self.tree.itemSelectionChanged.connect(self._tree_sel_changed)
        sl.addWidget(self.tree, 1)
        r1 = QHBoxLayout()
        r1.addWidget(self._cap("PRESET"))
        self.preset_cb = QComboBox()
        r1.addWidget(self.preset_cb, 1)
        ap = QPushButton("Apply to selected")
        ap.setProperty("accent", True)
        ap.clicked.connect(self.apply_preset)
        r1.addWidget(ap)
        ep = QPushButton("Edit…")
        ep.clicked.connect(self.edit_presets)
        r1.addWidget(ep)
        sl.addLayout(r1)
        r2 = QHBoxLayout()
        for text, fn, tip in (("▲", lambda: self.move_sel(-1), "Cut earlier"),
                              ("▼", lambda: self.move_sel(1), "Cut later"),
                              ("Auto order", self.auto_order, "Sort by the mode below; shapes inside others always "
                                                              "go first"),
                              ("Repair", self.repair_all, "Join gaps, remove fragments & duplicates"),
                              ("Join", self.join_selected, "Merge selected shapes into one and close gaps")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            if text in ("▲", "▼"):
                b.setFixedWidth(34)
            r2.addWidget(b)
        sl.addLayout(r2)
        r3 = QHBoxLayout()
        r3.addWidget(self._cap("ORDER"))
        self.order_cb = QComboBox()
        for k, v in ORDER_MODES.items():
            self.order_cb.addItem(v, k)
        i = self.order_cb.findData(self.cfg.get("order_mode", "bottom_rl"))
        self.order_cb.setCurrentIndex(max(0, i))
        self.order_cb.currentIndexChanged.connect(self._order_mode_changed)
        r3.addWidget(self.order_cb, 1)
        from PySide6.QtWidgets import QCheckBox
        self.engrave_first = QCheckBox("Engrave first")
        self.engrave_first.setChecked(bool(self.cfg.get("order_engrave_first", True)))
        self.engrave_first.toggled.connect(self._order_mode_changed)
        r3.addWidget(self.engrave_first)
        sl.addLayout(r3)
        self.tabs.addTab(shp, "Shapes")

        self.issue_list = QListWidget()
        self.issue_list.itemClicked.connect(self._issue_clicked)
        self.issues_idx = self.tabs.addTab(self.issue_list, "Issues")

        self.console = QPlainTextEdit()
        self.console.setObjectName("console")
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(3000)
        # console tab: rolling G-code stream on top, messages below
        from .stream_view import StreamView
        con = QWidget()
        cl = QVBoxLayout(con)
        cl.setContentsMargins(0, 4, 0, 0)
        cl.setSpacing(4)
        hdr = QHBoxLayout()
        t = QLabel("G-CODE STREAM")
        t.setProperty("role", "caption")
        hdr.addWidget(t)
        hdr.addStretch()
        self.stream_info = QLabel("")
        self.stream_info.setProperty("role", "sub")
        hdr.addWidget(self.stream_info)
        cl.addLayout(hdr)
        self.stream = StreamView()
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.stream)
        split.addWidget(self.console)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setChildrenCollapsible(False)
        cl.addWidget(split, 1)
        self.console_idx = self.tabs.addTab(con, "Console")
        self._stream_running = False
        self._tab_before_preview = None
        self._stream_timer = QTimer(self)
        self._stream_timer.setInterval(50)
        self._stream_timer.timeout.connect(self._stream_run_tick)

        # jog block (LaserGRBL style: feed slider · pad · step slider) + live overrides
        jog = QHBoxLayout()
        fcol = QVBoxLayout()
        self.jog_feed = QSlider(Qt.Vertical)
        self.jog_feed.setRange(100, 6000)
        self.jog_feed.setSingleStep(100)
        self.jog_feed.setValue(int(self.cfg.get("jog_feed", 1000)))
        self.jog_feed_lbl = self._cap("F1000")
        self.jog_feed_lbl.setText(f"F{self.jog_feed.value()}")
        self.jog_feed.valueChanged.connect(lambda v: self.jog_feed_lbl.setText(f"F{v}"))
        fcol.addWidget(self.jog_feed, 1, Qt.AlignHCenter)
        fcol.addWidget(self.jog_feed_lbl, 0, Qt.AlignHCenter)
        jog.addLayout(fcol)

        padcol = QVBoxLayout()
        padcol.setSpacing(4)
        self.numpad_btn = QPushButton("NUMPAD · CTRL+5")
        self.numpad_btn.setCheckable(True)
        self.numpad_btn.setProperty("mini", True)
        self.numpad_btn.setToolTip("Numpad jog: 1-9 move (tap = step, hold = continuous), 5 home / stop homing, "
                                   "+/- speed, * / step size")
        self.numpad_btn.clicked.connect(lambda: self.numpad.toggle())
        padcol.addWidget(self.numpad_btn)
        pad = QGridLayout()
        pad.setSpacing(3)
        arrows = {(0, 0): ("↖", -1, 1), (0, 1): ("↑", 0, 1), (0, 2): ("↗", 1, 1),
                  (1, 0): ("←", -1, 0), (1, 2): ("→", 1, 0),
                  (2, 0): ("↙", -1, -1), (2, 1): ("↓", 0, -1), (2, 2): ("↘", 1, -1)}
        for (r, c), (t, dx, dy) in arrows.items():
            b = QPushButton(t)
            b.setProperty("jog", True)
            b.clicked.connect(lambda _=False, x=dx, y=dy: self.jog(x, y))
            pad.addWidget(b, r, c)
        hb = QPushButton("⌂")
        hb.setProperty("jog", True)
        hb.setToolTip("Go to work origin X0 Y0")
        hb.clicked.connect(lambda: self.grbl.send("G90 G0 X0 Y0"))
        pad.addWidget(hb, 1, 1)
        padcol.addLayout(pad)
        jog.addLayout(padcol)

        scol = QVBoxLayout()
        self.jog_step = QSlider(Qt.Vertical)
        self.steps = [0.1, 0.5, 1, 5, 10, 50, 100]
        self.jog_step.setRange(0, len(self.steps) - 1)
        self.jog_step.setValue(self.steps.index(self.cfg.get("jog_step", 10)) if self.cfg.get("jog_step", 10)
                               in self.steps else 4)
        self.jog_step_lbl = self._cap("10 mm")
        self.jog_step_lbl.setText(f"{self.steps[self.jog_step.value()]:g} mm")
        self.jog_step.valueChanged.connect(lambda v: self.jog_step_lbl.setText(f"{self.steps[v]:g} mm"))
        scol.addWidget(self.jog_step, 1, Qt.AlignHCenter)
        scol.addWidget(self.jog_step_lbl, 0, Qt.AlignHCenter)
        jog.addLayout(scol)

        ov = QVBoxLayout()
        ov.setSpacing(2)
        self.pwr_lbl = self._cap("POWER OVERRIDE  100%")
        self.pwr_sl = QSlider(Qt.Horizontal)
        self.pwr_sl.setRange(10, 200)
        self.pwr_sl.setValue(100)
        self.pwr_sl.setToolTip("Scales the running job's laser power (GRBL override, 10–200%).\n"
                               "It never switches the laser on: only an armed job or command can do that.")
        self.feed_lbl = self._cap("SPEED OVERRIDE  100%")
        self.feed_sl = QSlider(Qt.Horizontal)
        self.feed_sl.setRange(10, 200)
        self.feed_sl.setValue(100)
        self.feed_sl.setToolTip("Real-time feed override (GRBL 10–200%)")
        self._ov_timer = QTimer(self, singleShot=True, interval=120)
        self._ov_timer.timeout.connect(self._push_overrides)
        self.pwr_sl.valueChanged.connect(lambda v: (self.pwr_lbl.setText(f"POWER OVERRIDE  {v}%"), self._ov_timer.start()))
        self.feed_sl.valueChanged.connect(lambda v: (self.feed_lbl.setText(f"SPEED OVERRIDE  {v}%"), self._ov_timer.start()))
        rst = QPushButton("Reset 100%")
        rst.clicked.connect(lambda: (self.pwr_sl.setValue(100), self.feed_sl.setValue(100)))
        from .widgets import ThemeSwitch
        self.theme_sw = ThemeSwitch(theme.NAME)
        self.theme_sw.changed.connect(self.set_theme)
        for w in (self.pwr_lbl, self.pwr_sl, self.feed_lbl, self.feed_sl, rst):
            ov.addWidget(w)
        ov.addSpacing(6)
        ov.addWidget(self._cap("THEME"))
        ov.addWidget(self.theme_sw)
        ov.addStretch()
        jog.addSpacing(10)
        jog.addLayout(ov, 1)

        jw = QFrame()
        self.jog_frame = jw
        jw.setObjectName("jogframe")
        jw.setLayout(jog)
        jw.setFixedHeight(196)
        L.addWidget(jw)
        self.left_panel = SlidePanel(left, int(self.cfg.get("left_w", 440)), "left")
        self.left_panel.widthChanged.connect(lambda _: self._place_dro())
        h.addWidget(self.left_panel)
        h.addWidget(EdgeHandle(self.left_panel))

        # ---------------------------------------------------------- right: canvas + toolbar
        right = QWidget()
        R = QVBoxLayout(right)
        R.setContentsMargins(0, 0, 0, 0)
        R.setSpacing(0)
        cw = QWidget()
        cwl = QVBoxLayout(cw)
        cwl.setContentsMargins(0, 0, 0, 0)
        self.canvas = Canvas()
        self.canvas.set_bed(self.profile["bed_w"], self.profile["bed_h"])
        self.canvas.shapeMoved.connect(self._on_shape_moved)
        self.canvas.selectionChangedSig.connect(self._canvas_sel_changed)
        self.canvas.cursorPos.connect(lambda x, y: self.sb_cursor.setText(f"X{x:8.2f}  Y{y:8.2f}"))
        self.canvas.resized.connect(self._place_dro)
        cwl.addWidget(self.canvas)
        # DRO overlay
        self.dro = QLabel(self.canvas)
        theme.styled(self.dro, lambda: f"background: {theme.DRO_BG}; border: 1px solid {theme.SEL_DARK};"
                               f"border-radius: {theme.RADIUS + 1}px;"
                               f"font-family: Consolas, monospace; font-size: 10pt; padding: 6px 10px;")
        self.dro.setTextFormat(Qt.RichText)
        self._set_dro((0, 0, 0), (0, 0, 0))
        R.addWidget(cw, 1)
        self.preview_bar = PreviewBar(self.canvas)
        self.preview_bar.on_segment = self._stream_preview
        self.preview_bar.closed.connect(lambda: self.preview_btn.setChecked(False))
        R.addWidget(self.preview_bar)
        # shortcuts scoped to canvas / shape list so they never steal keys from text fields
        for key, fn in (("Ctrl+G", lambda: self.group_nodes("canvas")), ("Ctrl+U", lambda: self.ungroup_nodes("canvas")),
                        ("Ctrl+Shift+G", lambda: self.ungroup_nodes("canvas"))):
            sc = QShortcut(QKeySequence(key), self.canvas)
            sc.setContext(Qt.WidgetShortcut)
            sc.activated.connect(fn)
        for w in (self.canvas, self.tree):
            for key, fn in (("Delete", self.delete_selected), ("Ctrl+A", self._select_all), ("F", self.canvas.fit)):
                sc = QShortcut(QKeySequence(key), w)
                sc.setContext(Qt.WidgetShortcut)
                sc.activated.connect(fn)

        tb = QHBoxLayout()
        tb.setContentsMargins(8, 6, 8, 6)
        tb.setSpacing(4)
        self.machine_btns = []
        for text, tip, fn in (("RESET", "Soft reset (Ctrl-X)", self.grbl.soft_reset),
                              ("HOME", "Homing cycle $H", lambda: self.grbl.send("$H")),
                              ("UNLOCK", "Kill alarm lock $X", lambda: self.grbl.send("$X")),
                              ("FRAME", "Trace job outline, laser off", self.frame_job),
                              ("ZERO XY", "Set current position as work origin", self.zero_here),
                              ("ORIGIN", "Go to work origin", lambda: self.grbl.send("G90 G0 X0 Y0")),
                              ("$$", "GRBL configuration", self._grbl_settings)):
            b = QPushButton(text)
            b.setProperty("tool", True)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            tb.addWidget(b)
            self.machine_btns.append(b)
        fit = QPushButton("FIT")
        fit.setProperty("tool", True)
        fit.clicked.connect(lambda: self.canvas.fit())
        tb.addWidget(fit)
        self.preview_btn = QPushButton("PREVIEW")
        self.preview_btn.setProperty("tool", True)
        self.preview_btn.setCheckable(True)
        self.preview_btn.setToolTip("Live cut preview: watch the laser path at 1×/5×/10×/20× (Ctrl+Shift+P)")
        self.preview_btn.toggled.connect(self.toggle_preview)
        tb.addWidget(self.preview_btn)
        tb.addStretch()
        self.run2 = QPushButton("▶ RUN")
        self.pause_btn = QPushButton("❚❚ HOLD")
        self.stop_btn = QPushButton("■ STOP")
        for b, k in ((self.run2, "run"), (self.pause_btn, "hold"), (self.stop_btn, "stop"), (self.preview_btn, "info")):
            b.setProperty("kind", k)
        for b in (self.run2, self.pause_btn, self.stop_btn):
            b.setProperty("tool", True)
            tb.addWidget(b)
        self.run2.setProperty("accent", True)
        self.stop_btn.setProperty("accent", True)
        self.run2.clicked.connect(lambda: self.run_job())
        self.pause_btn.setCheckable(True)
        self.pause_btn.toggled.connect(self._hold)
        self.stop_btn.clicked.connect(self.stop_job)
        from .custom_buttons import CustomButtonBar, DEFAULTS as CB_DEFAULTS
        self.custom_bar = CustomButtonBar(self.cfg.get("custom_buttons", CB_DEFAULTS), self._run_custom, self._custom_ctx)
        self.custom_bar.changed.connect(self._custom_changed)
        theme.styled(self.custom_bar, lambda: f"background: {theme.BG1}; border-top: 1px solid {theme.SEL_DARK};")
        R.addWidget(self.custom_bar)
        tbw = QWidget()
        tbw.setLayout(tb)
        theme.styled(tbw, lambda: f"background: {theme.BG1}; border-top: 1px solid {theme.LINE};")
        R.addWidget(tbw)
        h.addWidget(right, 1)
        # right: layers
        self.layers = LayersPanel()
        self.layers.changed.connect(self._layers_changed)
        self.layers.selectShapes.connect(self._layers_select)
        self.layers.contextRequested.connect(lambda gp: self.context_menu(gp, "tree", True))
        self.canvas.contextMenuAt.connect(lambda gp, hit: self.context_menu(gp, "canvas", hit))
        rtabs = QTabWidget()
        rtabs.addTab(self.layers, "Layers")
        rwrap = QWidget()
        rl = QVBoxLayout(rwrap)
        rl.setContentsMargins(6, 8, 6, 6)
        rl.addWidget(rtabs)
        self.right_panel = SlidePanel(rwrap, int(self.cfg.get("right_w", 350)), "right")
        self.right_panel.widthChanged.connect(lambda _: self._place_dro())
        h.addWidget(EdgeHandle(self.right_panel))
        h.addWidget(self.right_panel)
        for key, fn in (("Space", self._space), ("Escape", self._escape), ("P", lambda: self.preview_btn.toggle())):
            sc = QShortcut(QKeySequence(key), right)        # canvas, preview bar and toolbar
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

        # status bar
        sb = self.statusBar()
        self.sb_lines = QLabel("Lines: 0")
        self.sb_time = QLabel("Est: 0s")
        self.sb_burn = QLabel("Burn: 0 mm")
        self.sb_cursor = QLabel("")
        self.sb_state = QLabel("Status: Disconnected")
        self.sb_jog = QLabel("")
        for w in (self.sb_lines, self.sb_time, self.sb_burn):
            sb.addWidget(w)
        sb.addPermanentWidget(self.sb_jog)
        sb.addPermanentWidget(self.sb_cursor)
        sb.addPermanentWidget(self.sb_state)

    def _cap(self, t):
        l = QLabel(t)
        l.setProperty("role", "caption")
        return l

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_dro()

    def _place_dro(self):
        self.dro.adjustSize()
        self.dro.move(self.canvas.width() - self.dro.width() - 12, 28)

    def _set_dro(self, w, m):
        self._dro_last = (w, m)
        r, d = theme.SEL, theme.TEXT_DIM
        self.dro.setText(
            f"<table cellspacing=4><tr><td></td><td style='color:{d}'>X</td><td style='color:{d}'>Y</td></tr>"
            f"<tr><td style='color:{r}'>WPOS</td><td>{w[0]:9.3f}</td><td>{w[1]:9.3f}</td></tr>"
            f"<tr><td style='color:{d}'>MPOS</td><td style='color:{d}'>{m[0]:9.3f}</td>"
            f"<td style='color:{d}'>{m[1]:9.3f}</td></tr></table>")
        self._place_dro()

    # =================================================================== shapes
    def preset_map(self) -> dict[str, Preset]:
        pm = {p.name: p for p in self.presets}
        if any(s.preset == GC_PRESET for s in self.shapes):
            pm.setdefault(GC_PRESET, Preset(GC_PRESET, mode="line", color="#f2f2f5", priority=50))
        return pm

    def _refresh_presets_combo(self):
        cur = self.preset_cb.currentText()
        self.preset_cb.clear()
        self.preset_cb.addItems([p.name for p in self.presets])
        if cur:
            self.preset_cb.setCurrentText(cur)

    def _rebuild(self, keep_sel=None):
        """Model changed: refresh tree, canvas, issues and job stats."""
        pm = self.preset_map()
        fallback = self.presets[0].name if self.presets else ""
        for s in self.shapes:
            if s.preset not in pm:
                s.preset = fallback
        sel = set(keep_sel if keep_sel is not None else self.canvas.selected_ids())
        self.doc.sync([s.id for s in self.shapes])
        self._update_colors()
        self.canvas.no_move = self.gcode is not None
        self.canvas.doc = self.doc
        self.canvas.set_shapes(self.shapes, pm)
        self.canvas.select_ids(sel)
        self._fill_tree(sel)
        self.layers.set_doc(self.doc, self.shapes, pm, sel)
        self.explorer.set_scheme({p.name: p.color for p in self.presets},
                                 [p.name for p in self.presets if p.mode == "skip"],
                                 self.cfg.get("color_by_group", True), list(theme.GROUPS), theme.BG0)
        self._update_issues()
        self._recompile()

    # ------------------------------------------------------------- colours
    def _update_colors(self):
        """Colour by layer / group (default): every layer and group gets its own colour from the theme's
        palette and its shapes follow, on the canvas, in the layers tree, the cut preview and the console.
        Off: shapes are drawn in their style's colour as before."""
        by_group = self.cfg.get("color_by_group", True)
        col = self.doc.node_colors(list(theme.GROUPS)) if by_group else {}
        self.color_of = col
        self.canvas.color_of = {k: v for k, v in col.items() if k not in self.doc.groups}
        self.layers.color_of = col

    def _job_colors(self):
        """(colour, legend label) per job shape, following the colour mode."""
        job = self.job
        cols, labels = [], []
        for i, sid in enumerate(job.shape_ids):
            c = getattr(self, "color_of", {}).get(sid)
            if c:
                g = self.doc.nearest_group(sid)
                cols.append(c)
                labels.append(self.doc.groups[g].name if g else job.shape_styles[i])
            else:
                cols.append(theme.style_color(job.shape_colors[i]))
                labels.append(job.shape_styles[i])
        return cols, labels

    def set_color_by_group(self, on: bool):
        self.cfg["color_by_group"] = bool(on)
        save_app(self.cfg)
        self._rebuild()

    def _fill_tree(self, sel):
        self._sync_tree = True
        self.tree.clear()
        pm = self.preset_map()
        for n, s in enumerate(self.shapes, 1):
            oc = s.open_count()
            status = "OK" if oc == 0 else f"OPEN ×{oc}"
            hidden = not self.doc.visible(s.id, s.visible)
            it = QTreeWidgetItem([str(n), s.name, s.preset, "hidden" if hidden else status])
            it.setData(0, Qt.UserRole, s.id)
            it.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsDragEnabled)
            p = pm.get(s.preset)
            if p:
                it.setForeground(2, QColor(theme.style_color(p.color)))
            it.setForeground(3, QColor(theme.WARN if oc else theme.TEXT_DIM))
            self.tree.addTopLevelItem(it)
            if s.id in sel:
                it.setSelected(True)
        self._sync_tree = False

    def _tree_reordered(self):
        ids = [self.tree.topLevelItem(i).data(0, Qt.UserRole) for i in range(self.tree.topLevelItemCount())]
        byid = {s.id: s for s in self.shapes}
        self.shapes = [byid[i] for i in ids if i in byid]
        self._mark_dirty()
        self._rebuild()

    def _tree_sel_changed(self):
        if self._sync_tree:
            return
        ids = [it.data(0, Qt.UserRole) for it in self.tree.selectedItems()]
        self.canvas.select_ids(ids)

    def _canvas_sel_changed(self, ids):
        self._sync_tree = True
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            it.setSelected(it.data(0, Qt.UserRole) in ids)
        self._sync_tree = False
        self.layers.select_shapes(ids)
        if ids:
            s = next((s for s in self.shapes if s.id == ids[0]), None)
            if s:
                self.preset_cb.setCurrentText(s.preset)

    def _on_shape_moved(self):
        self._mark_dirty()
        self._recompile_later()

    def _recompile_later(self):
        if not hasattr(self, "_rc_timer"):
            self._rc_timer = QTimer(self, singleShot=True, interval=150)
            self._rc_timer.timeout.connect(self._recompile)
        self._rc_timer.start()

    def visible_shapes(self):
        return [s for s in self.shapes if self.doc.visible(s.id, s.visible)]

    def _laser_busy(self) -> bool:
        g = getattr(self, "grbl", None)
        return bool(g and g._laser_may_be_on())

    def _not_while_burning(self, what: str) -> bool:
        """True (and tells the operator) if the laser may be on: loading a file can freeze the window for
        seconds, and a frozen window makes the watchdog stop the laser mid-job."""
        if not self._laser_busy():
            return False
        msg = (f"{what} waits until the job has finished. Loading a large file can freeze the window for a while, "
               f"and the laser watchdog stops the job when the window freezes.")
        self.log(msg, "err")
        QMessageBox.information(self, "Job running", msg)
        return True

    def _after_job_check(self):
        """Runs every second: once the laser is off, catch up on what was held back during the job."""
        busy = self._laser_busy()
        if self._was_busy and not busy:
            if self._recompile_stale:
                self._recompile()
            self.explorer.resume_previews()
        self._was_busy = busy

    def _recompile(self, force: bool = False):
        if self._laser_busy() and not force:       # during a job: keep the running job's data; redo it afterwards
            self._recompile_stale = True
            return
        self._recompile_stale = False
        if self.gcode is not None:                 # a G-code file runs exactly as written
            self.job = self.gcode.job
        else:
            self.job = compile_job(self.visible_shapes(), self.preset_map(), int(self.profile["s_max"]),
                                   float(self.profile.get("rapid", 3000)), repeat=self.repeat_sb.value())
        self.canvas.preview_paths = self.job.preview
        self.canvas.set_out_of_bed(self.job.out_of_bed(float(self.profile["bed_w"]), float(self.profile["bed_h"])))
        if not self._stream_running:
            self.stream.load(self.job.lines, self.job.line_si, self._job_colors()[0], self.job.shape_names)
            self.stream_info.setText(f"{len(self.job.lines)} lines")
        if self.job.notes != getattr(self, "_last_notes", []):
            for n in self.job.notes:
                self.log(n, "err")
            self._last_notes = list(self.job.notes)
        if self.preview_btn.isChecked():
            t = self.preview_bar.t
            self.preview_bar.load(self.job.timeline, self.job.shape_names, *self._job_colors())
            self.preview_bar.seek(t)
        self.canvas.viewport().update()
        t = int(self.job.seconds)
        self.sb_lines.setText(f"Lines: {len(self.job.lines)}")
        self.sb_time.setText(f"Est: {t // 3600}h {t // 60 % 60}m {t % 60}s" if t >= 3600 else f"Est: {t // 60}m {t % 60}s")
        self.sb_burn.setText(f"Burn: {self.job.burn_mm:.0f} mm  Travel: {self.job.travel_mm:.0f} mm")

    def _update_issues(self):
        self.issue_list.clear()
        # G-code files: open paths and hatch lines are normal there, and nothing can be repaired anyway
        issues = [] if self.gcode is not None else diagnose(self.visible_shapes(), self.cfg["join_tol"])
        for iss in issues:
            it = QListWidgetItem(("⚠ " if iss.kind in ("open", "duplicate") else "• ") + iss.text)
            it.setData(Qt.UserRole, iss.shape_id)
            it.setForeground(QColor(theme.WARN if iss.kind in ("open", "duplicate") else theme.TEXT))
            self.issue_list.addItem(it)
        self.tabs.setTabText(self.issues_idx, f"Issues ({len(issues)})" if issues else "Issues")

    def _issue_clicked(self, it):
        sid = it.data(Qt.UserRole)
        self.canvas.select_ids([sid])
        self._canvas_sel_changed([sid])
        item = self.canvas.items_by_id.get(sid)
        if item:
            self.canvas.centerOn(item)

    # ------------------------------------------------------------ selection actions (menus, shortcuts)
    def _collapse(self, ids: list[str]) -> list[str]:
        """Canvas selection -> doc nodes: when every object of a group is selected, use the group."""
        sel = set(ids)
        out = []
        for sid in ids:
            node = sid
            for a in self.doc.ancestors(sid):
                g = self.doc.groups[a]
                if g.kind == "group" and set(self.doc.shape_ids_under(a)) <= sel:
                    node = a
                else:
                    break
            if node not in out:
                out.append(node)
        return out

    def _nodes(self, source: str) -> list[str]:
        nodes = self.layers.selected_nodes() if source == "tree" else self._collapse(self.canvas.selected_ids())
        s = set(nodes)
        return [n for n in nodes if not any(a in s for a in self.doc.ancestors(n))]

    def _doc_order(self) -> dict[str, int]:
        order = {}

        def rec(parent):
            for c in self.doc.children.get(parent, []):
                order[c] = len(order)
                rec(c)
        rec(None)
        return order

    def _shape_ids(self, nodes) -> list[str]:
        out = []
        for n in nodes:
            out += self.doc.shape_ids_under(n)
        return list(dict.fromkeys(out))

    def group_nodes(self, source="canvas"):
        nodes = self._nodes(source)
        if not nodes:
            return
        order = self._doc_order()
        nodes.sort(key=lambda n: order.get(n, 1 << 30))
        g = self.doc.group(nodes)
        self._mark_dirty()
        self._rebuild(keep_sel=self.doc.shape_ids_under(g.id))
        self.log(f"grouped {len(nodes)} item(s)", "info")

    def ungroup_nodes(self, source="canvas"):
        groups = []
        for n in self._nodes(source):
            if n in self.doc.groups:
                cand = [n] if self.doc.groups[n].kind == "group" else []
            else:
                cand = [a for a in self.doc.ancestors(n) if self.doc.groups[a].kind == "group"][:1]
            for g in cand:
                if g not in groups:
                    groups.append(g)
        if not groups:
            self.statusBar().showMessage("Nothing to ungroup: the selection isn't in a group (layers stay layers)", 4000)
            return
        keep = self._shape_ids(groups)
        for g in groups:
            self.doc.ungroup(g)
        self._mark_dirty()
        self._rebuild(keep_sel=keep)
        self.log(f"ungrouped {len(groups)} group(s)", "info")

    def move_nodes_to_layer(self, source, layer_id=None):
        nodes = self._nodes(source)
        if not nodes:
            return
        if layer_id is None:
            layer_id = self.doc.new_layer().id
        for n in nodes:
            if n != layer_id:
                self.doc.move(n, layer_id)
        self._mark_dirty()
        self._rebuild(keep_sel=self._shape_ids(nodes))

    def set_style(self, ids, preset_name):
        if not self._gcode_edit_ok('change a style'):
            return
        by = {s.id: s for s in self.shapes}
        for i in ids:
            if i in by:
                by[i].preset = preset_name
        self._mark_dirty()
        self._rebuild(keep_sel=list(ids))
        self.log(f"style '{preset_name}' applied to {len(ids)} object(s)", "info")

    def select_style(self, preset_name):
        ids = [s.id for s in self.visible_shapes() if s.preset == preset_name]
        self.canvas.select_ids(ids)
        self._canvas_sel_changed(ids)

    def order_selected(self, where):
        if not self._gcode_edit_ok('change the cut order'):
            return
        ids = set(self.canvas.selected_ids())
        if not ids:
            return
        if where in ("first", "last"):
            sel = [s for s in self.shapes if s.id in ids]
            rest = [s for s in self.shapes if s.id not in ids]
            self.shapes = sel + rest if where == "first" else rest + sel
            self._mark_dirty()
            self._rebuild(keep_sel=list(ids))
        else:
            self.move_sel(-1 if where == "earlier" else 1)

    def set_flag(self, source, flag, value):
        if flag == "visible" and not self._gcode_edit_ok("hide or show parts of it"):
            return
        nodes = self._nodes(source)
        by = {s.id: s for s in self.shapes}
        for n in nodes:
            if n in self.doc.groups:
                setattr(self.doc.groups[n], flag, value)
            elif n in by:
                setattr(by[n], flag, value)
        self._mark_dirty()
        self._rebuild(keep_sel=[] if flag == "visible" and not value else self._shape_ids(nodes))

    def _swatch(self, color: str):
        pm = QPixmap(14, 14)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor(theme.LINE))
        p.setBrush(QColor(color))
        p.drawRoundedRect(1, 1, 12, 12, 3, 3)
        p.end()
        return QIcon(pm)

    def context_menu(self, gpos, source="canvas", on_item=True):
        """Right-click menu for the canvas and the Layers list."""
        if self.preview_btn.isChecked():
            return
        nodes = self._nodes(source)
        ids = self._shape_ids(nodes)
        m = QMenu(self)
        if not ids and source == "canvas":
            m.addAction("Select all\tCtrl+A", self._select_all)
            m.addAction("Auto-order now", self.auto_order)
            m.addAction("New layer", lambda: (self.doc.new_layer(), self._mark_dirty(), self._rebuild()))
            m.addSeparator()
            m.addAction("Fit view\tF", self.canvas.fit)
            m.addAction("Preview cut\tP", lambda: self.preview_btn.setChecked(True))
            cp = getattr(self.canvas, "context_scene", None)
            if cp is not None:
                m.addSeparator()
                mv = m.addAction(f"Move laser here (laser off)  X{cp.x():.1f} Y{cp.y():.1f}",
                                 lambda: self.move_laser_to(cp.x(), cp.y()))
                mv.setEnabled(self.grbl.is_open() and self.grbl.st.job is None)
            m.exec(gpos)
            return
        by = {s.id: s for s in self.shapes}
        styles = {by[i].preset for i in ids if i in by}
        head = m.addAction(f"{len(ids)} object{'s' if len(ids) != 1 else ''}"
                           + (f" · {next(iter(styles))}" if len(styles) == 1 else
                              f" · {len(styles)} styles" if styles else ""))
        head.setEnabled(False)
        sm = m.addMenu("Style")
        for p in self.presets:
            a = sm.addAction(self._swatch(theme.style_color(p.color)), p.name, lambda n=p.name: self.set_style(ids, n))
            a.setCheckable(True)
            a.setChecked(styles == {p.name})
        sm.addSeparator()
        sm.addAction("Edit styles…\tCtrl+P", self.edit_presets)
        if len(styles) == 1:
            m.addAction(f"Select all '{next(iter(styles))}'", lambda st=next(iter(styles)): self.select_style(st))
        m.addSeparator()
        m.addAction("Group\tCtrl+G", lambda: self.group_nodes(source))
        in_group = any((n in self.doc.groups and self.doc.groups[n].kind == "group") or
                       any(self.doc.groups[a].kind == "group" for a in self.doc.ancestors(n)) for n in nodes)
        ug = m.addAction("Ungroup\tCtrl+U", lambda: self.ungroup_nodes(source))
        ug.setEnabled(in_group)
        lm = m.addMenu("Move to layer")
        for gid in self.doc.children.get(None, []):
            g = self.doc.groups.get(gid)
            if g and g.kind == "layer":
                lm.addAction(g.name, lambda gid=gid: self.move_nodes_to_layer(source, gid))
        lm.addSeparator()
        lm.addAction("New layer", lambda: self.move_nodes_to_layer(source, None))
        m.addSeparator()
        j = m.addAction("Join into one shape\tCtrl+J", self.join_selected)
        j.setEnabled(len(ids) >= 2)
        om = m.addMenu("Cut order")
        for label, where in (("Cut first", "first"), ("Earlier", "earlier"), ("Later", "later"), ("Cut last", "last")):
            om.addAction(label, lambda w=where: self.order_selected(w))
        m.addSeparator()
        hidden = all(not (self.doc.groups[n].visible if n in self.doc.groups else by[n].visible) for n in nodes if n in by or n in self.doc.groups)
        locked = all((self.doc.groups[n].locked if n in self.doc.groups else by[n].locked) for n in nodes if n in by or n in self.doc.groups)
        m.addAction("Show" if hidden else "Hide", lambda: self.set_flag(source, "visible", hidden))
        m.addAction("Unlock" if locked else "Lock", lambda: self.set_flag(source, "locked", not locked))
        m.addSeparator()
        if len(ids) >= 1:
            first = next((s.id for s in self.shapes if s.id in set(ids)), ids[0])
            rf = m.addAction("Run from here (start at this object)…", lambda: self.run_from_object(first))
            rf.setEnabled(self.grbl.is_open() and self.grbl.st.job is None)
            m.addSeparator()
        m.addAction("Delete\tDel", self.layers.delete if source == "tree" else self.delete_selected)
        m.exec(gpos)

    def selected_shapes(self) -> list[Shape]:
        ids = set(self.canvas.selected_ids())
        return [s for s in self.shapes if s.id in ids]

    def _select_all(self):
        self.canvas.select_ids([s.id for s in self.shapes])
        self._canvas_sel_changed([s.id for s in self.shapes])

    def apply_preset(self):
        name = self.preset_cb.currentText()
        sel = self.selected_shapes()
        if not sel:
            self.log("Select shapes first (click, Ctrl-click or drag a box on the canvas)", "info")
            return
        for s in sel:
            s.preset = name
        self._mark_dirty()
        self._rebuild()

    def move_sel(self, d):
        ids = set(self.canvas.selected_ids())
        if not ids:
            return
        idx = list(range(len(self.shapes)))
        order = idx if d < 0 else idx[::-1]
        for i in order:
            j = i + d
            if self.shapes[i].id in ids and 0 <= j < len(self.shapes) and self.shapes[j].id not in ids:
                self.shapes[i], self.shapes[j] = self.shapes[j], self.shapes[i]
        self._mark_dirty()
        self._rebuild()

    def auto_order(self):
        if not self._gcode_edit_ok('change the cut order'):
            return
        mode = self.order_cb.currentData()
        vis = self.visible_shapes()
        vis_ids = {s.id for s in vis}                  # (a list test compares whole shapes: O(n²) on big files)
        hidden = [s for s in self.shapes if s.id not in vis_ids]
        self.shapes = auto_order(vis, self.preset_map(), mode, self.engrave_first.isChecked(),
                                 float(self.cfg.get("order_band", 25))) + hidden
        self._mark_dirty()
        self._rebuild()
        self.log(f"Auto-ordered: {ORDER_MODES[mode]}"
                 f"{', engrave first' if self.engrave_first.isChecked() else ''}, inner shapes before outer", "info")

    def _order_mode_changed(self, *_):
        self.cfg["order_mode"] = self.order_cb.currentData()
        self.cfg["order_engrave_first"] = self.engrave_first.isChecked()
        save_app(self.cfg)

    def repair_all(self):
        if not self._gcode_edit_ok('repair paths'):
            return
        before = len(self.shapes)
        self.shapes, msgs = repair(self.shapes, self.cfg["join_tol"])
        for m in msgs:
            self.log("repair: " + m, "info")
        if not msgs:
            self.log("repair: nothing to fix", "info")
        else:
            self._mark_dirty()
        self._rebuild()
        left = sum(s.open_count() for s in self.shapes)
        self.statusBar().showMessage(f"Repair: {len(msgs)} change(s), {before - len(self.shapes)} shape(s) removed, "
                                     f"{left} open path(s) remain", 6000)

    def join_selected(self):
        if not self._gcode_edit_ok('join shapes'):
            return
        sel = self.selected_shapes()
        if len(sel) < 2:
            self.log("Join: select two or more shapes", "info")
            return
        merged, fixes = join_shapes(sel, self.cfg["join_tol"])
        first = self.shapes.index(sel[0])
        ids = {s.id for s in sel}
        rest = [s for s in self.shapes if s.id not in ids]
        rest.insert(min(first, len(rest)), merged)
        parent = self.doc.parent.get(sel[0].id)
        self.shapes = rest
        self.doc.sync([s.id for s in self.shapes], parent)
        self._mark_dirty()
        self.log(f"Joined {len(sel)} shapes, closed {fixes} gap(s)", "info")
        self._rebuild(keep_sel=[merged.id])

    def delete_selected(self):
        if not self._gcode_edit_ok('delete objects'):
            return
        ids = set(self.canvas.selected_ids())
        if ids:
            self.shapes = [s for s in self.shapes if s.id not in ids]
            self._mark_dirty()
            self._rebuild(keep_sel=[])

    # =================================================================== files
    def open_svg(self, add=False):
        if not add and not self._confirm_discard():
            return
        fn, _ = QFileDialog.getOpenFileName(self, "Open SVG", self.cfg.get("last_dir", ""), "SVG files (*.svg)")
        if fn:
            self.load_svg(fn, add=add, confirmed=True)

    def open_from_explorer(self, path):
        if self._not_while_burning("Opening a file"):
            return
        if path.lower().endswith(GC_EXTS):
            self.load_gcode_file(path)
            return
        if path.lower().endswith((".eburn", ".ecut")):
            if self._confirm_discard():
                self._open_project_file(path)
            return
        self.load_svg(path)

    def load_svg(self, fn, add=False, confirmed=False):
        if self._not_while_burning("Adding a file" if add else "Opening a file"):
            return
        if not add and not confirmed and not self._confirm_discard():
            return
        if add and not self._gcode_edit_ok("add an SVG to it"):
            return
        if not add:
            self.gcode = None
        try:
            shapes, notes, doc = import_svg(fn, max_points=int(self.cfg.get("max_points", 0)) or None)
        except Exception as e:
            QMessageBox.critical(self, "Import failed", str(e))
            return
        want = self.profile.get("default_preset", "Cut")
        pm = self.preset_map()
        default = want if want in pm else self.presets[0].name
        for s in shapes:
            if not (getattr(s, "_preset_from_file", False) and s.preset in pm):
                s.preset = default
        if add:
            # bring the file's layers in under unique ids
            ren = {gid: f"{gid}_{len(self.doc.groups)}" if gid in self.doc.groups else gid for gid in doc.groups}
            for gid, g in doc.groups.items():
                g.id = ren[gid]
                self.doc.groups[g.id] = g
            for parent, kids in doc.children.items():
                np = ren.get(parent, parent)
                for k in kids:
                    self.doc._insert(ren.get(k, k), np, None)
                self.doc.children.setdefault(np, [])
            self.shapes += shapes
            self._mark_dirty()
        else:
            if not doc.saved_order and shapes:
                mode = self.order_cb.currentData()
                shapes = auto_order(shapes, pm, mode, self.engrave_first.isChecked(),
                                    float(self.cfg.get("order_band", 25)))
                self.log(f"cut order: {ORDER_MODES[mode]}, inner shapes first (auto)", "info")
            self.shapes = shapes
            self.doc = doc
            self._set_current(fn, dirty=False)
        self.filename = fn
        self.cfg["last_dir"] = os.path.dirname(fn)
        save_app(self.cfg)
        self.log(f"{'Added' if add else 'Opened'} {len(shapes)} shape(s), {len(doc.groups)} layer(s)/group(s) "
                 f"from {os.path.basename(fn)}", "info")
        for n in notes:
            self.log(n, "err")
        self._rebuild(keep_sel=[])
        self.canvas.fit()
        opens = sum(s.open_count() for s in shapes)
        if opens:
            self.statusBar().showMessage(f"{opens} open path(s) found — see Issues, or Edit ▸ Repair", 8000)

    # ---------------------------------------------------------------- G-code files
    def open_gcode(self):
        if not self._confirm_discard():
            return
        fn, _ = QFileDialog.getOpenFileName(self, "Open G-code file", self.cfg.get("last_dir", ""),
                                            "G-code (*.nc *.gcode *.gc *.ngc *.tap *.cnc);;All files (*)")
        if fn:
            self.load_gcode_file(fn, confirmed=True)

    def load_gcode_file(self, fn, confirmed=False):
        """Open a G-code file from LaserGRBL, LightBurn, Inkscape… It runs exactly as written (arcs become short
        straight moves, everything in absolute mm); each burn shows as a locked object, layered by power/feed."""
        if self._not_while_burning("Opening a file"):
            return
        if not confirmed and not self._confirm_discard():
            return
        try:
            imp = load_gcode(fn, float(self.profile.get("rapid", 3000)),
                             max_lines=int(self.cfg.get("max_gcode_lines", 0)) or None)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, "Open failed", str(e))
            return
        self._show_gcode(imp, fn)

    def load_gcode_text(self, text: str, name: str):
        """Open generated G-code (test patterns) as an unsaved G-code job."""
        if not self._confirm_discard():
            return False
        from .gcode_import import parse_gcode
        imp = parse_gcode(text, name, float(self.profile.get("rapid", 3000)))
        self._show_gcode(imp, None, name)
        return True

    def test_patterns(self):
        from .dialogs import TestPatternDialog
        d = TestPatternDialog(float(self.profile.get("s_max", 1000)), self.cfg, self)
        if d.exec():
            text, name = d.result_gcode()
            save_app(self.cfg)
            if self.load_gcode_text(text, name):
                self.preview_btn.setChecked(True)

    def _show_gcode(self, imp, fn, name=None):
        self.gcode = imp
        self.shapes, self.doc = imp.shapes, imp.doc
        if fn:
            self._set_current(fn, dirty=False)
            self.filename = fn
            self.cfg["last_dir"] = os.path.dirname(fn)
            save_app(self.cfg)
        else:
            self._set_current("", dirty=False)
            self.file_le.setText(f"{name} (generated — Export G-code to keep it)")
            fn = name
        self.log(f"Opened G-code {os.path.basename(fn)}: {len(imp.shapes)} burn path(s), "
                 f"{len(imp.job.lines)} lines — runs exactly as written", "info")
        smax = float(self.profile.get("s_max", 1000))
        if imp.s_max_seen > smax:
            self.log(f"the file uses S up to {imp.s_max_seen:g} but this machine's max is S{smax:g} "
                     f"($30) — GRBL clamps it to full power", "err")
        for n in imp.notes:
            self.log(n, "err")
        self._rebuild(keep_sel=[])
        self.canvas.fit()
        self.statusBar().showMessage("G-code file: runs as written. Objects can be selected but not moved — "
                                     "Edit ▸ Convert G-code to editable shapes to change it.", 8000)

    def _gcode_edit_ok(self, what: str) -> bool:
        """In G-code mode the file runs as written, so edits need converting it to shapes first."""
        if self.gcode is None:
            return True
        r = QMessageBox.question(
            self, "G-code file",
            f"{os.path.basename(self.current_file) or 'This file'} is a G-code file and runs exactly as written.\n\n"
            f"To {what}, convert it to editable shapes: each power / feed setting becomes a style "
            f"(line mode, one pass).\n\nConvert now?")
        if r != QMessageBox.Yes:
            return False
        self.convert_gcode()
        return True

    def convert_gcode(self):
        if self.gcode is None:
            return
        imp = self.gcode
        keep = self.canvas.selected_ids()
        smax = float(self.profile.get("s_max", 1000)) or 1000.0
        pal = list(theme.GROUPS)
        names = {}
        for k, (gid, (sv, fv)) in enumerate(imp.settings.items()):
            name = f"G-code S{sv:g} F{fv:g}"
            names[gid] = name
            if name not in self.preset_map() or name == GC_PRESET:
                self.presets.append(Preset(name, mode="line", power=round(min(100.0, sv / smax * 100.0), 1),
                                           speed=fv, passes=1, color=pal[k % len(pal)] if pal else "#f2f2f5"))
        for s in self.shapes:
            g = self.doc.nearest_group(s.id)
            s.preset = names.get(g, s.preset)
        self.profile["presets"] = [asdict(p) for p in self.presets]
        save_app(self.cfg)
        self._refresh_presets_combo()
        self.gcode = None
        base = os.path.splitext(os.path.basename(self.current_file))[0] if self.current_file else "gcode"
        self._set_current("", dirty=True)
        self.file_le.setText(f"{base} (converted, unsaved)")
        self.log(f"converted to {len(self.shapes)} editable shape(s), {len(names)} new style(s)", "info")
        self._rebuild(keep_sel=keep)

    # ---------------------------------------------------------------- current file / dirty / save
    def _set_current(self, path, dirty=False):
        self.current_file = path or ""
        self.dirty = dirty
        if path:
            self.explorer.remember(os.path.dirname(os.path.abspath(path)))
        self.file_le.setText(os.path.basename(path) if path else "(unsaved layout)")
        self.explorer.set_current(self.current_file, dirty)
        if path and os.path.dirname(os.path.normpath(path)) != self.explorer.folder:
            self.explorer.set_folder(os.path.dirname(path))
        self._update_title()

    def _mark_dirty(self):
        if not self.dirty:
            self.dirty = True
            self.explorer.set_dirty(True)
            self._update_title()

    def _update_title(self):
        name = os.path.basename(self.current_file) if self.current_file else "untitled"
        self.setWindowTitle(f"Edge Burn v{VERSION} — {name}{' *' if self.dirty else ''}")
        nxt = os.path.basename(next_name(self.current_file)) if self.current_file else "…"
        self.explorer.save_btn.setText(f"Save as {nxt}")

    def _confirm_discard(self) -> bool:
        if not self.dirty or not self.shapes:
            return True
        nxt = os.path.basename(next_name(self.current_file)) if self.current_file else "a new file"
        box = QMessageBox(self)
        box.setWindowTitle("Unsaved changes")
        box.setText(f"The layout has unsaved changes"
                    f"{' to ' + os.path.basename(self.current_file) if self.current_file else ''}.")
        b_save = box.addButton(f"Save as {nxt}", QMessageBox.AcceptRole)
        b_disc = box.addButton("Discard", QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(b_save)
        box.exec()
        if box.clickedButton() is b_save:
            return self.save_next()
        return box.clickedButton() is b_disc

    def _save_to(self, path) -> bool:
        try:
            export_svg(path, self.shapes, self.doc, self.preset_map(), self.profile["bed_w"], self.profile["bed_h"])
        except OSError as e:
            QMessageBox.critical(self, "Save failed", f"Could not write {path}:\n{e}")
            return False
        self._set_current(path, dirty=False)
        self.explorer.refresh(force=True)
        self.log(f"saved {path}", "info")
        self.statusBar().showMessage(f"Saved {os.path.basename(path)}", 5000)
        return True

    def save_next(self) -> bool:
        if self.gcode is not None and not self._gcode_edit_ok("save it as an editable layout (SVG)"):
            return False
        if not self.shapes:
            return False
        if not self.current_file:
            return self.save_as()
        return self._save_to(next_name(self.current_file))

    def save_overwrite(self) -> bool:
        if self.gcode is not None and not self._gcode_edit_ok("save it as an editable layout (SVG)"):
            return False
        if not self.current_file:
            return self.save_as()
        if QMessageBox.question(self, "Overwrite",
                                f"Overwrite {os.path.basename(self.current_file)}?\n\nIt is rewritten as an Edge Burn "
                                f"layout (vectors, layers, presets, order). Text, images and styling from the "
                                f"original file are not kept.") != QMessageBox.Yes:
            return False
        return self._save_to(self.current_file)

    def save_as(self) -> bool:
        if self.gcode is not None and not self._gcode_edit_ok("save it as an editable layout (SVG)"):
            return False
        start = self.explorer.folder or self.cfg.get("last_dir", "")
        fn, _ = QFileDialog.getSaveFileName(self, "Save layout", os.path.join(start, "cut1.svg"), "SVG (*.svg)")
        if not fn:
            return False
        if not fn.lower().endswith(".svg"):
            fn += ".svg"
        return self._save_to(fn)

    def delete_file(self, path):
        name = os.path.basename(path)
        if QMessageBox.question(self, "Delete file", f"Delete {name} permanently?\n\n{path}\n\n"
                                "This can't be undone (network drives have no recycle bin).",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            os.remove(path)
        except OSError as e:
            QMessageBox.critical(self, "Delete failed", str(e))
            return
        self.log(f"deleted {path}", "info")
        if os.path.normcase(path) == os.path.normcase(self.current_file or ""):
            self._set_current("", dirty=bool(self.shapes))
        self.explorer.refresh(force=True)

    def _quick_changed(self, pinned, recent):
        self.cfg["pinned_dirs"] = pinned
        self.cfg["recent_dirs"] = recent
        save_app(self.cfg)

    def _explorer_folder(self, folder):
        self.cfg["explorer_dir"] = folder
        save_app(self.cfg)

    def save_project(self):
        if not self._gcode_edit_ok("save it as a project"):
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Save project", self.cfg.get("last_dir", ""),
                                            "Edge Burn project (*.eburn *.ecut)")
        if fn:
            if not fn.lower().endswith((".eburn", ".ecut")):
                fn += ".eburn"
            save_project(fn, self.shapes, self.doc)
            self.log(f"Saved {fn}", "info")

    def open_project(self):
        if not self._confirm_discard():
            return
        fn, _ = QFileDialog.getOpenFileName(self, "Open project", self.cfg.get("last_dir", ""),
                                            "Edge Burn project (*.eburn *.ecut)")
        if fn:
            self._open_project_file(fn)

    def _open_project_file(self, fn):
        if self._not_while_burning("Opening a project"):
            return
        self.gcode = None
        self.shapes, self.doc = load_project(fn)
        self._set_current(fn, dirty=False)
        self._rebuild(keep_sel=[])
        self.canvas.fit()

    # ---------------------------------------------------------------- layers
    def _layers_changed(self, kind):
        if self.gcode is not None and kind in ("delete", "visibility", "preset"):
            what = {"delete": "delete objects", "visibility": "hide or show parts of it", "preset": "change a style"}[kind]
            if not self._gcode_edit_ok(what):
                fn = self.current_file
                self.load_gcode_file(fn, confirmed=True)      # undo: the file runs as written
                return
        if kind == "delete":
            gone = set(getattr(self.layers, "removed", []))
            self.shapes = [s for s in self.shapes if s.id not in gone]
        self._mark_dirty()
        sel = self.canvas.selected_ids()
        self._rebuild(keep_sel=sel)

    def _layers_select(self, ids):
        self.canvas.select_ids(ids)
        self._sync_tree = True
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            it.setSelected(it.data(0, Qt.UserRole) in ids)
        self._sync_tree = False

    # ---------------------------------------------------------------- preview
    def toggle_preview(self, on):
        if on:
            self._recompile()
            if not self.job.timeline:
                self.preview_btn.setChecked(False)
                self.statusBar().showMessage("Nothing to preview", 3000)
                return
            self.preview_bar.load(self.job.timeline, self.job.shape_names, *self._job_colors())
            self.stream.load(self.job.lines, self.job.line_si, self._job_colors()[0], self.job.shape_names)
            self._tab_before_preview = self.tabs.currentIndex()
            self.tabs.setCurrentIndex(self.console_idx)
            self.preview_bar.show_bar(True)
            self.preview_bar.set_playing(True)
        else:
            self.preview_bar.stop()
            self.preview_bar.show_bar(False)
            if self._tab_before_preview is not None and not self._stream_running:
                self.tabs.setCurrentIndex(self._tab_before_preview)
            self._tab_before_preview = None

    def _space(self):
        if self.preview_btn.isChecked():
            self.preview_bar.toggle()

    def _escape(self):
        if self.preview_btn.isChecked():
            self.preview_btn.setChecked(False)
        elif self.canvas.pick_mode:
            self.canvas.pick_mode = False
            self.canvas.setCursor(Qt.ArrowCursor)

    def discover(self):
        from .discover import DiscoverDialog
        self._disc = DiscoverDialog(self)
        self._disc.show()

    def about(self):
        logo = os.path.join(os.path.dirname(__file__), "assets", "logo_full.png").replace("\\", "/")
        ek = os.path.join(os.path.dirname(__file__), "assets", "edgekinetica.png").replace("\\", "/")
        box = QMessageBox(self)
        box.setWindowTitle("About Edge Burn")
        box.setTextFormat(Qt.RichText)
        box.setText(f"<img src='{logo}' width='104'><br><b style='font-size:15pt; color:{theme.RED}'>EDGE BURN</b>"
                    f" v{VERSION}<br>Laser control for GRBL machines<br><br>by<br><img src='{ek}' width='230'><br>"
                    f"<a href='https://edgekinetica.com' style='color:{theme.RED_HOT}'>edgekinetica.com</a><br><br>"
                    f"<span style='color:{theme.TEXT_DIM}'>Drag shapes on the canvas, drag rows to change cut "
                    f"order,<br>arrows nudge 1 mm (Shift 10, Ctrl 0.1), right-drag pans, wheel zooms.</span>")
        from PySide6.QtWidgets import QLabel as _L
        for lbl in box.findChildren(_L):
            lbl.setOpenExternalLinks(True)
            lbl.setTextInteractionFlags(Qt.TextBrowserInteraction)
        box.exec()

    def link_test(self):
        from .linktest import LinkTest
        self._lt = LinkTest(self)
        self._lt.show()

    def wifi_setup(self):
        from .dialogs import WifiSetupDialog
        WifiSetupDialog(self.grbl, self).exec()

    def align_dialog(self):
        if self.align_dlg is None or not self.align_dlg.isVisible():
            self.align_dlg = AlignDialog(self.grbl, self.canvas, self)
            self.align_dlg.show()
        self.align_dlg.raise_()

    def export_gcode(self):
        """Save the compiled job as G-code (.nc by default), exactly what Run would stream."""
        self._recompile()
        if not self.job.paths:
            QMessageBox.information(self, "Export G-code", "Nothing to burn — load an SVG and assign presets.")
            return
        if not self._bed_check("export"):
            return
        if self.current_file:
            start = str(Path(self.current_file).with_suffix(".nc"))
        else:
            start = os.path.join(self.cfg.get("last_dir", ""), "job.nc")
        fn, flt = QFileDialog.getSaveFileName(self, "Export G-code", start,
                                              "G-code for GRBL (*.nc);;G-code (*.gcode);;G-code (*.gc *.ngc *.tap)")
        if not fn:
            return
        if not Path(fn).suffix:
            fn += ".gcode" if flt.startswith("G-code (*.gcode)") else ".nc"
        Path(fn).write_text("\n".join(self.job.lines) + "\n", newline="\r\n", encoding="utf-8")   # (object names in comments)
        self.log(f"Exported {len(self.job.lines)} lines, {self.sb_time.text()} → {fn}", "info")
        self.statusBar().showMessage(f"Exported {os.path.basename(fn)}", 6000)

    # =================================================================== presets / settings
    def edit_presets(self):
        d = PresetDialog(self.presets, self)
        d.setWindowTitle(f"Cut presets — {self.profile['name']}")
        if d.exec():
            old = [p.name for p in self.presets]
            self.presets = d.result_presets()
            renames = {o: n.name for o, n in zip(old, self.presets) if o != n.name}
            for s in self.shapes:
                s.preset = renames.get(s.preset, s.preset)
            self.profile["presets"] = [asdict(p) for p in self.presets]
            save_app(self.cfg)
            self._refresh_presets_combo()
            self._rebuild()

    def kerf_test(self):
        from .dialogs import KerfTestDialog
        sel = self.canvas.selected_ids()
        cur = next((s.preset for s in self.shapes if sel and s.id == sel[0]), "Cut")
        d = KerfTestDialog(self.presets, cur, self)
        r = d.exec()
        if r == 2 or d.add_requested:
            self._add_kerf_square(d.nominal.value(), d.preset.currentText())
            return
        k = d.kerf()
        if r and k is not None:
            for p in self.presets:
                if p.name == d.preset.currentText():
                    p.kerf = round(k, 3)
            self.profile["presets"] = [asdict(p) for p in self.presets]
            save_app(self.cfg)
            self._refresh_presets_combo()
            self._rebuild()
            self.log(f"kerf for '{d.preset.currentText()}' set to {k:.3f} mm", "info")

    def _add_kerf_square(self, size: float, preset: str):
        if not self._gcode_edit_ok('add a test square'):
            return
        """A test square on a free spot of the bed (right of the current job, or the front-left corner)."""
        bw, bh = float(self.profile["bed_w"]), float(self.profile["bed_h"])
        boxes = [s.bbox() for s in self.visible_shapes() if s.bbox()]
        x, y = 5.0, 5.0
        if boxes:
            x1 = max(b[2] for b in boxes)
            y0 = min(b[1] for b in boxes)
            if x1 + 5 + size <= bw:
                x, y = x1 + 5, max(0.0, y0)
        sq = [(0.0, 0.0), (size, 0.0), (size, size), (0.0, size), (0.0, 0.0)]
        sh = Shape(f"kerf test {size:g} mm", [sq], preset, x, y)
        self.shapes.append(sh)
        self.doc.add_shape(sh.id, None)
        self._mark_dirty()
        self._rebuild(keep_sel=[sh.id])
        self.statusBar().showMessage(f"Test square added at X{x:g} Y{y:g}: cut it, measure it, then open "
                                     f"Tools ▸ Kerf test again and enter the size", 12000)

    def _refresh_profiles_combo(self):
        self.prof_cb.blockSignals(True)
        self.prof_cb.clear()
        for p in self.cfg["profiles"]:
            self.prof_cb.addItem(f"{p['name']}  ·  {p['bed_w']:g}×{p['bed_h']:g}", p["name"])
        self.prof_cb.setCurrentIndex(max(0, self.prof_cb.findData(self.cfg["active_profile"])))
        self.prof_cb.blockSignals(False)

    def _profile_chosen(self, *_):
        name = self.prof_cb.currentData()
        if name and name != self.cfg["active_profile"]:
            self.cfg["active_profile"] = name
            self._apply_profile()

    def _apply_profile(self):
        save_app(self.cfg)
        self.profile = active_profile(self.cfg)
        self.presets = profile_presets(self.profile)
        names = {p.name for p in self.presets}
        for s in self.shapes:
            if s.preset not in names:
                s.preset = self.profile.get("default_preset", self.presets[0].name)
        self.canvas.set_bed(self.profile["bed_w"], self.profile["bed_h"])
        self._refresh_presets_combo()
        self._refresh_profiles_combo()
        self._rebuild()
        self.log(f"machine: {self.profile['name']} ({self.profile['bed_w']:g}×{self.profile['bed_h']:g} mm)", "info")

    def edit_profiles(self):
        d = ProfilesDialog(self.cfg, self)
        if d.exec():
            self.cfg["profiles"] = d.profiles
            self.cfg["active_profile"] = d.active
            self._apply_profile()

    def app_settings(self):
        d = AppSettingsDialog(self.cfg, self)
        if d.exec():
            self.cfg = d.result_cfg()
            self.grbl.cfg = self.cfg
            self.grbl.st.rx_cfg = int(self.cfg["rx_buffer"])
            self.grbl.st.safe_mode = bool(self.cfg["safe_mode"])
            save_app(self.cfg)
            self._rebuild()

    def _grbl_settings(self):
        if not self.grbl.is_open():
            QMessageBox.information(self, "GRBL", "Connect to the controller first.")
            return
        GrblSettingsDialog(self.grbl, self).exec()

    # =================================================================== machine
    def _wire_grbl(self):
        self.grbl.log.connect(self.log)
        self.grbl.status.connect(self._on_status)
        self.grbl.connected.connect(self._set_connected)
        self.grbl.progress.connect(self._on_progress)
        self.grbl.job_done.connect(self._on_job_done)
        self.grbl.settings_read.connect(self._on_settings)
        self.laser_mode = None                         # GRBL $32, once read
        self.grbl.request_arm = self._request_arm
        self.grbl.event.connect(self._safety_event)
        self.grbl.fault.connect(self._on_fault)
        self.grbl.scan_state.connect(self._on_scan_state)
        self.grbl.found.connect(self._on_found)
        self.grbl.event.connect(self._on_grbl_event)

    def _on_found(self, ep):
        label = endpoint_label(ep)
        for i in range(self.dev_cb.count()):
            if self.dev_cb.itemText(i) == label:
                return
        self.dev_cb.addItem(label, ep)

    def _on_scan_state(self, scanning, msg):
        if scanning:
            self.link_lbl.setText(f"◌ {msg.upper()}")
            self.link_lbl.setStyleSheet(f"color: {theme.WARN}; font-size: 8pt; letter-spacing: 1px;")
        elif not self.grbl.is_open():
            self.link_lbl.setText(f"● OFFLINE — {msg}")
            self.link_lbl.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 8pt; letter-spacing: 1px;")

    def _toggle_connect(self):
        if self.grbl.is_open() or self.grbl.reconnecting:
            if self.grbl.job_running and QMessageBox.question(
                    self, "Disconnect", "A job is running. Disconnecting interrupts it. Continue?") != QMessageBox.Yes:
                return
            self.grbl.disconnect()
            return
        ep = self.dev_cb.currentData()
        if ep is None:
            self.grbl.scan(autoconnect=True)
        else:
            self.grbl.connect_to(ep)

    # ---------------------------------------------------------------- custom buttons
    def _run_custom(self, lines: list[str]) -> bool:
        """Run a custom button's lines through the normal send path (laser-on prompt, job lock-out)."""
        if not self.grbl.is_open():
            self.statusBar().showMessage("Connect to the laser first", 3000)
            return False
        for ln in lines:
            if not self.grbl.send(ln):
                return False
        return True

    def _custom_ctx(self) -> dict:
        w = getattr(self, "_dro_last", ((0, 0, 0), (0, 0, 0)))[0]
        bw, bh = float(self.profile["bed_w"]), float(self.profile["bed_h"])
        return {"bed_w": bw, "bed_h": bh, "cx": bw / 2, "cy": bh / 2, "x": round(w[0], 3), "y": round(w[1], 3),
                "f": self.jog_feed.value()}

    def _custom_changed(self, buttons):
        self.cfg["custom_buttons"] = buttons
        save_app(self.cfg)

    def custom_buttons(self):
        from .custom_buttons import CustomButtonsManager
        d = CustomButtonsManager(self.custom_bar.buttons, self)
        if d.exec():
            self.custom_bar.set_buttons(d.buttons)
            self._custom_changed(d.buttons)

    def _set_connected(self, on, label):
        self.conn_btn.setText("Disconnect" if on or self.grbl.reconnecting else "Connect")
        self.custom_bar.update_state(on, False)
        if on != getattr(self, "_was_connected", False):
            self._was_connected = on
            self.laser_mode = None                     # a new connection: whatever was read before is void
            self._sound("connect" if on else "disconnect")
        for b in self.machine_btns + [self.run_btn, self.run2, self.pause_btn, self.stop_btn]:
            b.setEnabled(on)
        self.cmd.setEnabled(on)
        if on:
            self.link_lbl.setText(f"● {label.upper()}")
            self.link_lbl.setStyleSheet(f"color: {theme.OK}; font-size: 8pt; letter-spacing: 1px;")
        elif self.grbl.reconnecting:
            self.link_lbl.setText("◌ LINK LOST — RECONNECTING…")
            self.link_lbl.setStyleSheet(f"color: {theme.WARN}; font-size: 8pt; letter-spacing: 1px;")
        else:
            self.link_lbl.setText("● OFFLINE")
            self.link_lbl.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 8pt; letter-spacing: 1px;")

    def _on_settings(self, d):
        try:
            if 32 in d:
                self.laser_mode = int(float(d[32])) == 1
            prof = self.profile
            if 30 in d and float(d[30]) > 0 and int(float(d[30])) != int(prof["s_max"]):
                prof["s_max"] = int(float(d[30]))
                save_app(self.cfg)
                self._recompile()
                self.log(f"max S synced from controller: {prof['s_max']}", "info")
            if 130 in d and 131 in d and float(d[130]) > 0 and float(d[131]) > 0:
                w, h = float(d[130]), float(d[131])
                if abs(w - prof["bed_w"]) > 0.5 or abs(h - prof["bed_h"]) > 0.5:
                    self.log(f"controller travel is {w:g}×{h:g} mm, machine profile '{prof['name']}' says "
                             f"{prof['bed_w']:g}×{prof['bed_h']:g} — check Tools ▸ Machine profiles", "info")
            if 22 in d:
                homing = float(d[22]) != 0
                if homing != bool(prof.get("homing", True)):
                    prof["homing"] = homing
                    save_app(self.cfg)
            if 32 in d and float(d[32]) != 1:
                self.log("WARNING: $32=0 — laser mode is OFF. Enable it ($32=1) for proper laser cutting.", "err")
        except ValueError:
            pass

    def _on_fault(self, f):
        self.statusBar().showMessage(f"JOB INTERRUPTED — {f.get('kind')}", 0)
        if self.fault_dlg is None or not self.fault_dlg.isVisible():
            self.fault_dlg = FaultDialog(self.grbl, bool(self.profile.get("homing", True)), self)
            self.fault_dlg.show()
        self.fault_dlg.raise_()

    def _on_grbl_event(self, kind, d):
        if kind == "resumed":
            self.statusBar().showMessage(f"Resumed at {d.get('shape') or 'job end'}", 6000)
            self.log(f"resumed from {d.get('from_kind')} at '{d.get('shape')}'", "info")
        elif kind == "homed":
            self._numpad_changed()

    def _on_status(self, st):
        self.sb_state.setText(f"Status: {st['state']}")
        self.custom_bar.update_state(True, st["state"] == "Idle" and self.grbl.st.job is None)
        col = theme.RED_HOT if st["state"].startswith(("Alarm", "Door")) else theme.TEXT
        self.sb_state.setStyleSheet(f"color: {col};")
        self._set_dro(st["wpos"], st["mpos"])
        self.canvas.set_laser(st["wpos"][0], st["wpos"][1])
        pov, fov = st["ov"][2], st["ov"][0]
        self.pwr_lbl.setText(f"POWER {self.pwr_sl.value()}% ({pov})")
        self.feed_lbl.setText(f"SPEED {self.feed_sl.value()}% ({fov})")

    def _push_overrides(self):
        self.grbl.set_power_override(self.pwr_sl.value())
        self.grbl.set_feed_override(self.feed_sl.value())

    def _send_cmd(self):
        t = self.cmd.text().strip()
        if t:
            self.grbl.send(t)
            self.cmd.clear()

    def jog(self, dx, dy):
        s = self.steps[self.jog_step.value()]
        parts = []
        if dx:
            parts.append(f"X{dx * s:g}")
        if dy:
            parts.append(f"Y{dy * s:g}")
        self.grbl.send(f"$J=G91 G21 {' '.join(parts)} F{self.jog_feed.value()}")

    def zero_here(self):
        self.grbl.send("G10 L20 P1 X0 Y0")

    def _bed_check(self, action: str) -> bool:
        """Before anything moves the head: stop if the job leaves the bed.
        Returns True to go ahead. Fix shows the offending objects highlighted in the editor."""
        self._recompile()
        out = self.job.out_of_bed(float(self.profile["bed_w"]), float(self.profile["bed_h"]))
        if not out:
            return True
        names = {s.id: s.name for s in self.shapes}
        worst = sorted(out.items(), key=lambda kv: -kv[1])
        lines = "\n".join(f"  • {names.get(i, i)}  —  {d:.1f} mm outside" for i, d in worst[:8])
        if len(worst) > 8:
            lines += f"\n  … and {len(worst) - 8} more"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Job goes outside the bed")
        box.setText(f"{len(out)} object{'s' if len(out) != 1 else ''} would take the laser outside the "
                    f"{self.profile['bed_w']:g} × {self.profile['bed_h']:g} mm bed:")
        box.setInformativeText(f"{lines}\n\nFix shows them highlighted in the editor so you can move them back. "
                               f"Continue {action}s anyway, and the head may hit the frame.")
        movable = self._onto_bed_moves(out)
        nudge = box.addButton("Move onto bed", QMessageBox.ActionRole) if movable else None
        if nudge is not None:
            together = len(movable) > len(out) or len(set(movable.values())) == 1
            nudge.setToolTip("Shift the whole job just far enough to fit on the bed (everything moves together)"
                             if together else
                             "The whole job doesn't fit on the bed, so only the objects that stick out are "
                             "moved, each just far enough to fit")
        fix = box.addButton("Fix", QMessageBox.AcceptRole)
        cont = box.addButton(f"Continue {action}", QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(fix)
        box.exec()
        if nudge is not None and box.clickedButton() is nudge:
            self.move_onto_bed(movable)
            return False
        if box.clickedButton() is cont:
            self.log(f"{action}: continuing with {len(out)} object(s) outside the bed", "err")
            return True
        if box.clickedButton() is fix:
            self.show_out_of_bed(out)
        return False

    def _onto_bed_moves(self, out) -> dict[str, tuple[float, float]]:
        """Shifts that bring the job onto the bed: {shape id: (dx, dy)}.

        If the whole job fits on the bed, everything moves together by one shift, so holes
        and parts that are separate objects stay exactly where they are relative to each
        other. Otherwise only the objects that stick out move, each on its own; objects
        bigger than the bed are left out."""
        bw, bh = float(self.profile["bed_w"]), float(self.profile["bed_h"])
        ext = self.job.extents()
        m = 0.001                                       # land a hair inside, not exactly on the edge

        def shift(x0, y0, x1, y1):
            dx = (-x0 + m) if x0 < 0 else (bw - x1 - m) if x1 > bw else 0.0
            dy = (-y0 + m) if y0 < 0 else (bh - y1 - m) if y1 > bh else 0.0
            return dx, dy

        if ext:
            X0 = min(e[0] for e in ext.values()); Y0 = min(e[1] for e in ext.values())
            X1 = max(e[2] for e in ext.values()); Y1 = max(e[3] for e in ext.values())
            if X1 - X0 <= bw and Y1 - Y0 <= bh:
                d = shift(X0, Y0, X1, Y1)
                return {sid: d for sid in ext}
        moves = {}
        for sid in out:
            if sid in ext:
                x0, y0, x1, y1 = ext[sid]
                if x1 - x0 <= bw and y1 - y0 <= bh:
                    moves[sid] = shift(x0, y0, x1, y1)
        return moves

    def move_onto_bed(self, moves: dict[str, tuple[float, float]]):
        if not self._gcode_edit_ok('move it onto the bed'):
            return
        by_id = {s.id: s for s in self.shapes}
        for sid, (dx, dy) in moves.items():
            s = by_id.get(sid)
            if s:
                s.x += dx
                s.y += dy
        self._mark_dirty()
        self._rebuild(keep_sel=list(moves))
        far = max((max(abs(dx), abs(dy)) for dx, dy in moves.values()), default=0)
        together = len(set(moves.values())) == 1
        what = "the job" if together else f"{len(moves)} object(s)"
        self.log(f"moved {what} onto the bed (shift {far:.2f} mm)", "info")
        self.statusBar().showMessage(f"Moved {what} onto the bed, shift {far:.2f} mm", 8000)

    def show_out_of_bed(self, out=None):
        """Select and frame the objects that leave the bed (they are drawn in the OUT colour)."""
        out = out if out is not None else self.canvas.out_ids
        if not out:
            return
        if self.preview_btn.isChecked():
            self.preview_btn.setChecked(False)
        ids = list(out)
        self.canvas.select_ids(ids)
        self.layers.select_shapes(ids)
        r = QRectF(0, 0, float(self.profile["bed_w"]), float(self.profile["bed_h"]))
        for s in self.shapes:
            if s.id in out and s.bbox():
                b = s.bbox()
                r = r.united(QRectF(b[0], b[1], b[2] - b[0], b[3] - b[1]))
        self.canvas.show_rect(r)
        self.canvas.setFocus()
        self.statusBar().showMessage(f"{len(out)} object(s) outside the bed are highlighted in cyan and selected "
                                     f"— drag them back onto the bed", 12000)

    def frame_job(self):
        b = [s.bbox() for s in self.visible_shapes()
             if s.bbox() and self.preset_map().get(s.preset, Preset("")).mode != "skip"]
        if not b or not self._bed_check("frame"):
            return
        x0 = min(v[0] for v in b); y0 = min(v[1] for v in b)
        x1 = max(v[2] for v in b); y1 = max(v[3] for v in b)
        f = self.jog_feed.value()
        self.grbl.send("M5")
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)):
            self.grbl.send(f"G90 G1 X{x:.3f} Y{y:.3f} F{max(f, 1000)}")

    def run_job(self, start_line: int | None = None, start_label: str = ""):
        """Run the job; start_line (a line of the comment-free program) starts part-way, like LaserGRBL's
        "run from position": the laser travels there dark, restores power/feed and carries on."""
        if isinstance(start_line, bool):          # a button's clicked(bool) must never be read as a line number
            start_line = None
        if not self.grbl.is_open():
            return
        if self.grbl.job_running or self.grbl.st.job_state == "fault":
            self.log("A job is already running or interrupted — finish, resume or abort it first", "err")
            return
        if not self.grbl.st.pos_trusted:
            QMessageBox.warning(self, "Position unknown",
                                "The controller was reset or homing was interrupted, so the head position is "
                                "unknown.\n\nHome the machine, or jog to your origin and press ZERO XY, then run.")
            return
        self._recompile()
        if not self.job.paths:
            QMessageBox.information(self, "Run", "Nothing to burn — load an SVG and assign presets.")
            return
        if not self._bed_check("run"):
            return
        prog = self.job.program()
        if start_line is not None:
            prog, pid = prog.resume_from_line(start_line)
            if pid is None:
                QMessageBox.information(self, "Run from here", "Nothing left to burn after that point.")
                return
        # --- machine-side safety: the beam must go dark by itself when the head stops (laser mode + M4) ---
        # Ask the controller now: the value read at connect time can be stale ($32 typed in the console, a
        # settings reset, another program, a different machine on the same port).
        if self._fresh_laser_mode() is None:
            r = QMessageBox.question(
                self, "Laser mode unknown",
                "The controller didn't answer the settings request ($$), so Edge Burn can't tell whether laser mode "
                "($32) is on. If it is off, the beam stays on whenever the head stops.\n\n"
                "Run anyway? Only if you know laser mode is on.", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                self.log("job not started: laser mode ($32) could not be read", "err")
                return
        if self.laser_mode is False:
            r = QMessageBox.question(
                self, "Laser mode is off",
                "The controller's laser mode is off ($32=0). Then the beam stays on whenever the head stops: at a "
                "pause, a lost connection or a PC crash it keeps burning one spot, and nothing on this PC can stop "
                "it once the connection is gone.\n\nEdge Burn doesn't run jobs like that.\n\n"
                "Switch laser mode on now ($32=1)?", QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if r == QMessageBox.Yes:
                self.grbl.send("$32=1")
                self.grbl.read_settings()
                self.log("laser mode switched on ($32=1) — press RUN again", "info")
            else:
                self.log("job not started: laser mode is off ($32=0)", "err")
            return
        m3_as_written = False
        if self.gcode is not None and any(_M3_RE.search(ln) for ln in prog.lines):
            r = QMessageBox.question(
                self, "Constant power (M3)",
                "This G-code file switches the laser on with M3 (constant power). With M3 the beam stays on at "
                "full power if the head stops because the stream is interrupted (PC crash, cable, WiFi): it keeps "
                "burning one spot.\n\nEdge Burn's own jobs use M4, which goes dark when the head stops.\n\n"
                "Yes: run it with M4 instead (recommended)\nNo: run it as written, with M3",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel, QMessageBox.Yes)
            if r == QMessageBox.Cancel:
                return
            if r == QMessageBox.Yes:
                prog.lines = [_M3_RE.sub("M4", ln) for ln in prog.lines]
                self.log("running the file with M4 (dynamic power) instead of M3", "info")
            else:
                m3_as_written = True
                self.log("running the file as written with M3 (constant power): the beam stays on if the head "
                         "stops — stay at the machine", "err")
        pm = self.preset_map()
        opens = [] if self.gcode is not None else \
            [s.name for s in self.shapes if s.open_count() and pm[s.preset].mode != "skip"]
        if self.gcode is not None:
            summary = "  G-code file, runs as written:\n" + "\n".join(
                f"  {self.doc.groups[g].name}" for g in self.doc.children.get(None, []) if g in self.doc.groups)
        else:
            used = sorted({s.preset for s in self.shapes if pm[s.preset].mode != "skip"})
            summary = "\n".join(f"  {n}: {pm[n].power:g}%  F{pm[n].speed:g}  ×{pm[n].passes}" for n in used)
        if start_label:
            summary = f"  ▶ starting from {start_label}\n" + summary
        warn = f"\n\n⚠ {len(opens)} shape(s) have open paths." if opens else ""
        if m3_as_written:
            warn += "\n⚠ Constant power (M3): the beam stays on if the head stops. Stay at the machine."
        if self.canvas.out_ids:
            warn += f"\n⚠ {len(self.canvas.out_ids)} object(s) go outside the bed (you chose Continue)."
        bf = "" if self.grbl.st.status.get("bf") else \
            "\n⚠ Controller isn't reporting buffer state yet — resume tracking will be more conservative."
        name = os.path.basename(self.current_file) if self.current_file else "(unsaved layout)"
        detail = (f"{name}\nMachine: {self.profile['name']}  ·  link: {self.link_lbl.text()[2:]}\n{summary}"
                  f"\n{self.sb_time.text()}  ·  repeat ×{self.repeat_sb.value()}{warn}{bf}"
                  f"\nCheck focus and air assist.")
        self.pwr_sl.setValue(100)
        self.feed_sl.setValue(100)
        if not self.grbl.run_job(prog, detail):          # asks for arming (goggles dialog) first
            return
        from .laser_usage import burn_seconds
        self._usage_run = {"burn_s": burn_seconds(prog.lines), "lines": len(prog.lines), "machine": self.profile["name"]}
        self._last_progress = (0, len(prog.lines))
        self.pause_btn.setChecked(False)
        self._stream_run_start(prog)

    def _fresh_laser_mode(self):
        """Read $32 from the controller now (up to 2.5 s). True / False, or None if it didn't answer."""
        from PySide6.QtCore import QEventLoop
        from PySide6.QtWidgets import QApplication
        self.laser_mode = None
        self.grbl.read_settings()
        end = time.monotonic() + 2.5
        while self.laser_mode is None and time.monotonic() < end and self.grbl.is_open():
            QApplication.processEvents(QEventLoop.ExcludeUserInputEvents, 30)
            time.sleep(0.004)
        return self.laser_mode

    def _prog_index(self, job_line: int) -> int:
        """Line number in the job text (1-based, as exported) → index in the comment-free program."""
        k = 0
        for ln in self.job.lines[:max(job_line - 1, 0)]:
            if ln.split(";")[0].strip():
                k += 1
        return k

    def run_from_line(self):
        from PySide6.QtWidgets import QInputDialog
        self._recompile()
        n = len(self.job.lines)
        v, ok = QInputDialog.getInt(self, "Run from line", f"Start at line (1–{n}) of the G-code\n"
                                    f"(the numbering of Export G-code / the console stream):", 1, 1, n)
        if ok:
            self.run_job(self._prog_index(v), f"line {v}")

    def run_from_object(self, sid: str):
        self._recompile()
        prog = self.job.program()
        job = self.job
        for i, p in enumerate(job.paths):              # job.paths and prog.paths are the same paths, in order
            si = job.line_si[p.start_line] if p.start_line < len(job.line_si) else -1
            if 0 <= si < len(job.shape_ids) and job.shape_ids[si] == sid:
                name = next((s.name for s in self.shapes if s.id == sid), "object")
                self.run_job(prog.paths[i].start_line, f"'{name}'")
                return
        self.statusBar().showMessage("That object isn't in the job (hidden, or style set to skip)", 4000)

    def move_laser_to(self, x: float, y: float):
        """Jog to a point on the canvas, laser off (LaserGRBL's click-and-jog)."""
        if not self.grbl.is_open() or self.grbl.st.job is not None:
            return
        bw, bh = float(self.profile["bed_w"]), float(self.profile["bed_h"])
        x, y = min(max(x, 0.0), bw), min(max(y, 0.0), bh)
        self.grbl.send(f"$J=G90 G21 X{x:.3f} Y{y:.3f} F{self.jog_feed.value()}")
        self.statusBar().showMessage(f"Moving to X{x:.1f} Y{y:.1f} (laser off)", 3000)

    def _hold(self, on):
        if not self.grbl.realtime(RT_HOLD if on else RT_RESUME):
            self.pause_btn.blockSignals(True)            # continuing was not confirmed: stay held
            self.pause_btn.setChecked(True)
            self.pause_btn.blockSignals(False)
            return
        self.pause_btn.setText("▶ RESUME" if on else "❚❚ HOLD")

    def stop_job(self):
        self.grbl.abort()
        self.pause_btn.setChecked(False)
        self.log("STOP: feed hold + reset, job aborted", "err")

    def _numpad_changed(self):
        on = self.numpad.enabled
        homing = " · HOMING (5 = stop)" if self.grbl.homing else ""
        self.sb_jog.setText(f"NUMPAD JOG  F{self.jog_feed.value()}  {self.steps[self.jog_step.value()]:g} mm{homing}"
                            if on else "")
        self.sb_jog.setStyleSheet(f"color: {theme.WHITE}; background: {theme.SEL_DARK};" if on else "")
        self.jog_frame.setStyleSheet(f"QFrame#jogframe {{ border: 1px solid {theme.SEL}; "
                                     f"border-radius: {theme.RADIUS}px; }}" if on else "")
        self.numpad_btn.setChecked(on)

    def _on_progress(self, a, t):
        self.prog.setMaximum(max(t, 1))
        self.prog.setValue(a)
        self._last_progress = (a, t)

    # ------------------------------------------------------------------ G-code stream view
    def _stream_preview(self, k: int):
        """Preview time moved: k = index of the timeline segment being cut."""
        tl = self.job.tl_line
        if not tl:
            return
        line = tl[min(max(k, 0), len(tl) - 1)]
        self.stream.set_preview(line)
        self.stream_info.setText(f"preview · line {line + 1} / {len(self.job.lines)}")

    def _stream_load_program(self, prog, exact: bool):
        """Show the lines actually streamed (comments stripped). exact: prog was built from self.job just now,
        so each line's object is known exactly; otherwise (resume / crash journal) match through the
        toolpath each line belongs to."""
        job = self.job
        if exact:
            si = [s for ln, s in zip(job.lines, job.line_si) if ln.split(";")[0].strip()]
            if len(si) == len(prog.lines):          # otherwise it is a "run from here" program: match by toolpath
                self.stream.load(prog.lines, si, self._job_colors()[0], job.shape_names)
                return
        by_name = {}
        for i, nm in enumerate(job.shape_names):
            by_name.setdefault(nm.rsplit(" [", 1)[0], i)
        si = []
        for pid in prog.line_path:
            name = prog.paths[pid].shape if 0 <= pid < len(prog.paths) else ""
            si.append(by_name.get(name, -1))
        self.stream.load(prog.lines, si, self._job_colors()[0], job.shape_names)

    def _stream_run_start(self, prog):
        self._stream_load_program(prog, exact=True)
        self._stream_prog = prog
        self._stream_running = True
        self.tabs.setCurrentIndex(self.console_idx)
        self._stream_timer.start()

    def _stream_run_tick(self):
        st = self.grbl.st
        if st.job is None and not self._stream_running:
            self._stream_timer.stop()
            return
        if st.job is not None and st.job is not getattr(self, "_stream_prog", None):
            # resumed (re-planned from the stop point) or restored from the crash journal
            self._stream_load_program(st.job, exact=False)
            self._stream_prog = st.job
            self._stream_running = True
        n = len(self.stream.lines)
        self.stream.set_run(min(st.next_idx, n), min(st.acked, n), min(st.exec_est, n - 1))
        self.stream_info.setText(f"run · executing ~{st.exec_est + 1} · sent {st.next_idx} / {n}")
        if st.job is None:                          # finished or aborted: one last update, then stop
            self._stream_running = False
            self._stream_timer.stop()

    def _on_job_done(self, ok):
        self.statusBar().showMessage("Job complete" if ok else "Job stopped", 8000)
        if ok:
            self.prog.setValue(self.prog.maximum())
        self._count_usage(ok)
        if ok:
            self._sound("done")

    def _count_usage(self, completed: bool):
        """Add the laser-on time of the job that just ended (all of it, or the part that ran)."""
        from .laser_usage import record
        run = getattr(self, "_usage_run", None)
        if not run:
            return
        a, t = getattr(self, "_last_progress", (0, 1))
        frac = 1.0 if completed else (min(1.0, a / t) if t else 0.0)
        record(self.cfg, run["machine"], run["burn_s"] * frac, completed)
        save_app(self.cfg)
        self._usage_run = None

    def _sound(self, name: str):
        from .sounds import play
        play(name, bool(self.cfg.get("sounds", True)))

    # ---------------------------------------------------------------- keyboard shortcuts
    def _menu_actions(self):
        out = []
        for top in self.menuBar().actions():
            menu = top.menu()
            if not menu:
                continue
            for a in menu.actions():
                if not a.isSeparator() and a.text() and not a.menu():
                    a.setProperty("menu_name", top.text())
                    out.append(a)
        return out

    def _apply_hotkeys(self):
        saved = self.cfg.get("hotkeys", {})
        for a in self._menu_actions():
            name = a.text().split("\t")[0]
            keys = saved.get(name, a.property("default_keys") or [])
            a.setShortcuts([QKeySequence(k) for k in keys if k])

    def edit_hotkeys(self):
        from .dialogs import HotkeyDialog
        acts = self._menu_actions()
        d = HotkeyDialog([(a.property("menu_name"), a.text().split("\t")[0],
                           [k.toString() for k in a.shortcuts()], a.property("default_keys") or []) for a in acts], self)
        if d.exec():
            self.cfg["hotkeys"] = d.result_hotkeys()
            save_app(self.cfg)
            self._apply_hotkeys()

    def laser_usage(self):
        from .dialogs import LaserUsageDialog
        LaserUsageDialog(self.cfg, self.profile["name"], self).exec()
        save_app(self.cfg)

    # =================================================================== console
    def log(self, text, kind="info"):
        colors = {"tx": theme.TEXT_DIM, "rx": theme.TEXT, "info": theme.SEL, "err": theme.WARN}
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(colors.get(kind, theme.TEXT)))
        prefix = {"tx": "> ", "rx": "", "info": "// ", "err": "!! "}.get(kind, "")
        cur = self.console.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        cur.insertText(prefix + text + "\n", fmt)
        self.console.setTextCursor(cur)
        self.console.ensureCursorVisible()

    # ------------------------------------------------------------------ theme
    def set_theme(self, name: str):
        """Switch Night ⇄ Studio live: stylesheet, canvas, stream view, cards — everything."""
        from PySide6.QtWidgets import QApplication
        qss = theme.apply(name)
        QApplication.instance().setStyleSheet(qss)
        self.theme_sw.set_name(name, emit=False)
        if getattr(self, "doc", None) is not None:
            self._rebuild()                         # group colours come from the theme's palette
        self.explorer._fill_quick()
        if hasattr(self, "dro"):
            self._set_dro(*getattr(self, "_dro_last", ((0, 0, 0), (0, 0, 0))))
        self.canvas.restyle()
        self.stream.restyle()
        for w in QApplication.instance().allWidgets():
            w.update()
        self._refresh_link_label() if hasattr(self, "_refresh_link_label") else None
        if self.cfg.get("theme") != name:
            self.cfg["theme"] = name
            save_app(self.cfg)
        self.log(f"theme: {theme.PALETTES[name]['LABEL']}", "info")

    # ------------------------------------------------------------------ laser safety UI
    def _request_arm(self, kind: str, detail: str) -> bool:
        """The goggles dialog. The only way to arm the laser."""
        from .arm_dialog import ArmDialog
        if kind == "manual":
            detail = f"Console command:  {detail}"
        d = ArmDialog(kind, detail, self.laser_mode, self)
        return d.exec() == QDialog.Accepted

    def _safety_event(self, kind, d):
        if kind == "resumed" and self.grbl.st.job is not None:      # count the resumed part of the job too
            from .laser_usage import burn_seconds
            self._usage_run = {"burn_s": burn_seconds(self.grbl.st.job.lines), "lines": len(self.grbl.st.job.lines),
                               "machine": self.profile["name"]}
            self._last_progress = (0, len(self.grbl.st.job.lines))
        if kind in ("fault", "watchdog"):
            self._sound("error")
            if kind == "fault":
                self._count_usage(False)
        if kind == "watchdog":
            self.pause_btn.setChecked(False)
            QMessageBox.critical(self, "Watchdog stopped the laser",
                                 f"{d['why']}.\n\nThe watchdog sent feed hold, reset and laser off directly to "
                                 "the controller. The job is interrupted, not lost: check the plate, then "
                                 "resume from the fault panel.")
        elif kind == "laser_forced_off":
            self.statusBar().showMessage("Laser was on with no job running — switched off", 8000)
        elif kind == "cooling":
            ph = d.get("phase")
            if ph == "cooling":
                self._cool_end = time.monotonic() + float(d.get("seconds", 0))
                if not hasattr(self, "_cool_timer"):
                    self._cool_timer = QTimer(self, interval=500)
                    self._cool_timer.timeout.connect(self._cool_countdown)
                self._cool_timer.start()
            elif ph == "waiting":
                self.pause_btn.blockSignals(True)
                self.pause_btn.setChecked(True)
                self.pause_btn.setText("▶ RESUME")
                self.pause_btn.blockSignals(False)
                self.statusBar().showMessage("Cooling break over — press RESUME to continue", 0)
            elif ph == "resumed":
                if hasattr(self, "_cool_timer"):
                    self._cool_timer.stop()
                self.pause_btn.blockSignals(True)
                self.pause_btn.setChecked(False)
                self.pause_btn.setText("❚❚ HOLD")
                self.pause_btn.blockSignals(False)
                self.statusBar().clearMessage()

    def _cool_countdown(self):
        left = max(0, int(round(self._cool_end - time.monotonic())))
        if self.grbl.st.cool_state != "cooling":
            self._cool_timer.stop()
            return
        self.statusBar().showMessage(f"Cooling break: laser off, continuing in {left // 60}:{left % 60:02d}", 1000)

    def closeEvent(self, e):
        if self.grbl.job_running:
            if QMessageBox.question(self, "Exit", "A job is running. Stop it and exit?") != QMessageBox.Yes:
                e.ignore()
                return
            self.grbl.abort()
        if not self._confirm_discard():
            e.ignore()
            return
        self.cfg["left_w"] = self.left_panel.full
        self.cfg["right_w"] = self.right_panel.full
        self.cfg["jog_feed"] = self.jog_feed.value()
        self.cfg["jog_step"] = self.steps[self.jog_step.value()]
        save_app(self.cfg)
        self.grbl.shutdown()                             # laser off, watchdog process stands down
        self.grbl.disconnect()
        self.explorer.shutdown()                         # stop the preview worker process
        from PySide6.QtWidgets import QApplication
        for f in (self.numpad, self._decimal_fix):       # app-wide filters must not outlive the window
            QApplication.instance().removeEventFilter(f)
        super().closeEvent(e)
