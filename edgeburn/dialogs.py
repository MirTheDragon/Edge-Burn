"""Preset editor, GRBL $$ settings editor, app settings."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem, QPushButton,
                               QComboBox, QDoubleSpinBox, QSpinBox, QCheckBox, QColorDialog, QHeaderView,
                               QLabel, QFormLayout, QDialogButtonBox, QMessageBox, QLineEdit)

from .model import Preset
from .grbl import GRBL_SETTINGS
from . import theme

PRESET_COLS = ["Name", "Mode", "Power %", "Speed mm/min", "Passes", "Interval mm", "Angle °", "Air", "Color", "Order",
               "Kerf mm", "Kerf side", "Overcut mm"]


class PresetDialog(QDialog):
    def __init__(self, presets: list[Preset], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Cut presets")
        self.resize(1320, 400)
        lay = QVBoxLayout(self)
        t = QLabel("CUT PRESETS")
        t.setProperty("role", "title")
        lay.addWidget(t)
        sub = QLabel("Line = follow the vector  ·  Fill = hatch engrave inside closed shapes  ·  "
                     "Skip = never burn. Order = auto-order priority (low runs first).\n"
                     "Kerf = beam width: closed cuts are offset by half of it so parts come out at their drawn size "
                     "(Part: outlines grow, holes shrink · Pocket: the opposite, for the opening a part fits into). "
                     "Overcut = burn past the start of a closed cut so it always closes.")
        sub.setWordWrap(True)
        sub.setProperty("role", "sub")
        lay.addWidget(sub)
        self.table = QTableWidget(0, len(PRESET_COLS))
        self.table.setHorizontalHeaderLabels(PRESET_COLS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        lay.addWidget(self.table)
        for p in presets:
            self._add_row(p)
        row = QHBoxLayout()
        add = QPushButton("+ Add")
        add.clicked.connect(lambda: self._add_row(Preset(f"Preset {self.table.rowCount() + 1}")))
        dup = QPushButton("Duplicate")
        dup.clicked.connect(self._dup)
        rem = QPushButton("Remove")
        rem.clicked.connect(self._remove)
        row.addWidget(add); row.addWidget(dup); row.addWidget(rem); row.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)

    def _add_row(self, p: Preset):
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(p.name))
        mode = QComboBox(); mode.addItems(["line", "fill", "skip"]); mode.setCurrentText(p.mode)
        self.table.setCellWidget(r, 1, mode)
        def dspin(v, lo, hi, dec, step):
            s = QDoubleSpinBox(); s.setRange(lo, hi); s.setDecimals(dec); s.setSingleStep(step); s.setValue(v)
            return s
        self.table.setCellWidget(r, 2, dspin(p.power, 0, 100, 1, 1))
        self.table.setCellWidget(r, 3, dspin(p.speed, 1, 100000, 0, 50))
        ps = QSpinBox(); ps.setRange(1, 50); ps.setValue(p.passes)
        self.table.setCellWidget(r, 4, ps)
        self.table.setCellWidget(r, 5, dspin(p.interval, 0.01, 5, 3, 0.01))
        self.table.setCellWidget(r, 6, dspin(p.angle, -180, 180, 1, 15))
        air = QCheckBox(); air.setChecked(p.air)
        self.table.setCellWidget(r, 7, air)
        cb = QPushButton(p.color)
        cb.setStyleSheet(f"background: {p.color}; color: #000; border: 1px solid {theme.LINE};")
        cb.clicked.connect(lambda _=False, b=cb: self._pick(b))
        self.table.setCellWidget(r, 8, cb)
        pr = QSpinBox(); pr.setRange(0, 999); pr.setValue(p.priority)
        self.table.setCellWidget(r, 9, pr)
        kf = dspin(p.kerf, 0, 2, 3, 0.01)
        kf.setToolTip("Beam width in mm. Measure it with Tools ▸ Kerf test, or set 0 for no compensation.")
        self.table.setCellWidget(r, 10, kf)
        side = QComboBox(); side.addItems(["part", "pocket"]); side.setCurrentText(p.kerf_mode)
        side.setToolTip("part: the piece you keep is drawn (outlines grow, holes shrink)\n"
                        "pocket: the opening is drawn, e.g. where an inlay or press-fit part goes")
        self.table.setCellWidget(r, 11, side)
        oc = dspin(p.overcut, 0, 10, 2, 0.1)
        oc.setToolTip("Keep cutting this far past the start of a closed path so the end always closes.")
        self.table.setCellWidget(r, 12, oc)

    def _pick(self, b: QPushButton):
        c = QColorDialog.getColor(QColor(b.text()), self)
        if c.isValid():
            b.setText(c.name())
            b.setStyleSheet(f"background: {c.name()}; color: #000; border: 1px solid {theme.LINE};")

    def _row_preset(self, r) -> Preset:
        w = self.table.cellWidget
        return Preset(name=self.table.item(r, 0).text().strip(), mode=w(r, 1).currentText(),
                      power=w(r, 2).value(), speed=w(r, 3).value(), passes=w(r, 4).value(),
                      interval=w(r, 5).value(), angle=w(r, 6).value(), air=w(r, 7).isChecked(),
                      color=w(r, 8).text(), priority=w(r, 9).value(), kerf=w(r, 10).value(),
                      kerf_mode=w(r, 11).currentText(), overcut=w(r, 12).value())

    def _dup(self):
        r = self.table.currentRow()
        if r >= 0:
            p = self._row_preset(r)
            p.name += " copy"
            self._add_row(p)

    def _remove(self):
        r = self.table.currentRow()
        if r >= 0 and self.table.rowCount() > 1:
            self.table.removeRow(r)

    def _accept(self):
        names = [self._row_preset(r).name for r in range(self.table.rowCount())]
        if any(not n for n in names) or len(set(names)) != len(names):
            QMessageBox.warning(self, "Presets", "Preset names must be unique and not empty.")
            return
        self.accept()

    def result_presets(self) -> list[Preset]:
        return [self._row_preset(r) for r in range(self.table.rowCount())]


class GrblSettingsDialog(QDialog):
    """Shows $$ values; edited rows are written back as $N=value."""

    def __init__(self, grbl, parent=None):
        super().__init__(parent)
        self.grbl = grbl
        self.setWindowTitle("GRBL configuration")
        self.resize(560, 640)
        lay = QVBoxLayout(self)
        t = QLabel("GRBL CONFIGURATION")
        t.setProperty("role", "title")
        lay.addWidget(t)
        self.info = QLabel("Reading $$ …")
        self.info.setProperty("role", "sub")
        lay.addWidget(self.info)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["#", "Parameter", "Value"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.itemChanged.connect(self._mark)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        rd = QPushButton("Read")
        rd.clicked.connect(self.grbl.read_settings)
        ex = QPushButton("Export…")
        ex.setToolTip("Save these settings to a text file ($N=value per line)")
        ex.clicked.connect(lambda: self.export_settings())
        im = QPushButton("Import…")
        im.setToolTip("Load settings from a file into the table; check them, then Write changes")
        im.clicked.connect(lambda: self.import_settings())
        wr = QPushButton("Write changes")
        wr.setProperty("accent", True)
        wr.clicked.connect(self._write)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(rd); row.addWidget(ex); row.addWidget(im); row.addStretch(); row.addWidget(wr); row.addWidget(close)
        lay.addLayout(row)
        self.original: dict[int, str] = {}
        self._loading = False
        grbl.settings_read.connect(self._fill)
        grbl.read_settings()

    def _fill(self, d: dict):
        self._loading = True
        self.original = dict(d)
        self.table.setRowCount(0)
        for k in sorted(d):
            r = self.table.rowCount()
            self.table.insertRow(r)
            a = QTableWidgetItem(f"${k}"); a.setFlags(Qt.ItemIsEnabled)
            b = QTableWidgetItem(GRBL_SETTINGS.get(k, "")); b.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 0, a); self.table.setItem(r, 1, b)
            self.table.setItem(r, 2, QTableWidgetItem(d[k]))
        self.info.setText(f"{len(d)} settings read. Edit values, then Write changes.  "
                          f"$32=1 enables laser mode (required for M4 dynamic power).")
        self._loading = False

    def _mark(self, item):
        if self._loading or item.column() != 2:
            return
        k = int(self.table.item(item.row(), 0).text()[1:])
        changed = item.text().strip() != self.original.get(k)
        item.setForeground(QColor(theme.WARN if changed else theme.TEXT))

    def values(self) -> dict[int, str]:
        out = {}
        for r in range(self.table.rowCount()):
            out[int(self.table.item(r, 0).text()[1:])] = self.table.item(r, 2).text().strip()
        return out

    def export_settings(self, fn: str | None = None):
        from PySide6.QtWidgets import QFileDialog
        if not fn:
            fn, _ = QFileDialog.getSaveFileName(self, "Export GRBL settings", "grbl_settings.txt", "Text (*.txt *.nc)")
        if not fn:
            return
        with open(fn, "w", encoding="utf-8") as f:
            f.write("; GRBL settings exported by Edge Burn\n")
            for k, v in sorted(self.values().items()):
                f.write(f"${k}={v}    ; {GRBL_SETTINGS.get(k, '')}\n")
        self.info.setText(f"Exported {self.table.rowCount()} settings to {fn}")

    def import_settings(self, fn: str | None = None):
        """Read $N=value lines into the table (marked as changed). Nothing is sent until Write changes."""
        import re
        from PySide6.QtWidgets import QFileDialog
        if not fn:
            fn, _ = QFileDialog.getOpenFileName(self, "Import GRBL settings", "", "Text (*.txt *.nc *.gcode);;All files (*)")
        if not fn:
            return
        vals = {}
        for ln in open(fn, encoding="utf-8", errors="replace"):
            m = re.match(r"\s*\$(\d+)\s*=\s*([-+]?[\d.]+)", ln)
            if m:
                vals[int(m.group(1))] = m.group(2)
        rows = {int(self.table.item(r, 0).text()[1:]): r for r in range(self.table.rowCount())}
        n = unknown = 0
        for k, v in vals.items():
            if k in rows:
                it = self.table.item(rows[k], 2)
                if it.text().strip() != v:
                    it.setText(v)
                    n += 1
            else:
                unknown += 1
        self.info.setText(f"Imported {len(vals)} settings, {n} differ from the controller (shown in orange). "
                          f"Check them, then Write changes." + (f" {unknown} not on this controller, skipped." if unknown else ""))

    def _write(self):
        changes = []
        for r in range(self.table.rowCount()):
            k = int(self.table.item(r, 0).text()[1:])
            v = self.table.item(r, 2).text().strip()
            if v != self.original.get(k):
                try:
                    float(v)
                except ValueError:
                    QMessageBox.warning(self, "GRBL", f"${k}: '{v}' is not a number")
                    return
                changes.append((k, v))
        if not changes:
            return
        txt = "\n".join(f"${k}={v}" for k, v in changes)
        if QMessageBox.question(self, "Write to controller", f"Write these settings?\n\n{txt}") != QMessageBox.Yes:
            return
        for k, v in changes:
            self.grbl.send(f"${k}={v}")
        self.grbl.read_settings()


class AppSettingsDialog(QDialog):
    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edge Burn settings")
        self.cfg = dict(cfg)
        lay = QFormLayout(self)
        t = QLabel("CONNECTION & SAFETY")
        t.setProperty("role", "title")
        lay.addRow(t)
        def dspin(v, lo, hi, dec=1):
            s = QDoubleSpinBox(); s.setRange(lo, hi); s.setDecimals(dec); s.setValue(float(v)); return s
        self.pref = QComboBox()
        self.prefs = [("auto", "Auto — USB first, then WiFi"), ("wifi_first", "Auto — WiFi first, then USB"),
                      ("usb", "USB only"), ("wifi", "WiFi only")]
        for k, v in self.prefs:
            self.pref.addItem(v, k)
        self.pref.setCurrentIndex(max(0, [k for k, _ in self.prefs].index(cfg.get("link_pref", "auto"))))
        self.autoc = QCheckBox("Find and connect to the laser on start-up")
        self.autoc.setChecked(bool(cfg.get("auto_connect", True)))
        self.host = QLineEdit(cfg.get("wifi_host", ""))
        self.host.setPlaceholderText("e.g. 192.168.1.40 or fluidnc.local (port 23)")
        self.baud = QComboBox()
        self.baud.addItems(["115200", "250000", "230400", "57600", "921600"])
        self.baud.setCurrentText(str(cfg.get("baud", 115200)))
        self.safe = QCheckBox("Safe mode: one line in flight (slower on dense curves, errors retried in place)")
        self.safe.setChecked(bool(cfg.get("safe_mode", False)))
        self.tu = dspin(cfg.get("timeout_usb", 2.0), 0.5, 30)
        self.tw = dspin(cfg.get("timeout_wifi", 5.0), 1, 60)
        self.rx = QSpinBox(); self.rx.setRange(32, 4096); self.rx.setValue(int(cfg["rx_buffer"]))
        self.tol = dspin(cfg["join_tol"], 0.01, 10, 2)
        self.band = dspin(cfg.get("order_band", 25.0), 1, 1000)
        lay.addRow("Connection", self.pref)
        lay.addRow("", self.autoc)
        lay.addRow("WiFi host", self.host)
        lay.addRow("USB baud", self.baud)
        lay.addRow("", self.safe)
        lay.addRow("USB link timeout (s)", self.tu)
        lay.addRow("WiFi link timeout (s)", self.tw)
        lay.addRow("Max RX buffer (bytes)", self.rx)
        t2 = QLabel("EDITING")
        t2.setProperty("role", "title")
        lay.addRow(t2)
        lay.addRow("Repair: join gaps up to (mm)", self.tol)
        lay.addRow("Auto order: row band (mm)", self.band)
        t3 = QLabel("AUTO-COOLING")
        t3.setProperty("role", "title")
        lay.addRow(t3)
        self.cool = QCheckBox("Give the laser a break during long jobs (between paths, never mid-cut)")
        self.cool.setChecked(bool(cfg.get("cool_enabled", False)))
        self.cool_on = dspin(cfg.get("cool_on_min", 10), 1, 240)
        self.cool_off = dspin(cfg.get("cool_off_s", 60), 5, 3600, 0)
        self.cool_ask = QComboBox()
        self.cool_ask.addItem("Ask with the laser-on prompt (safest)", True)
        self.cool_ask.addItem("Continue automatically", False)
        self.cool_ask.setCurrentIndex(0 if cfg.get("cool_ask", True) else 1)
        lay.addRow("", self.cool)
        lay.addRow("Burn for (min)", self.cool_on)
        lay.addRow("Then cool for (s)", self.cool_off)
        lay.addRow("After the break", self.cool_ask)
        t4 = QLabel("SOUNDS")
        t4.setProperty("role", "title")
        lay.addRow(t4)
        self.sounds = QCheckBox("Play a sound when a job finishes, fails, or the laser connects / disconnects")
        self.sounds.setChecked(bool(cfg.get("sounds", True)))
        lay.addRow("", self.sounds)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        lay.addRow(bb)

    def result_cfg(self) -> dict:
        self.cfg.update(link_pref=self.pref.currentData(), auto_connect=self.autoc.isChecked(),
                        wifi_host=self.host.text().strip(), baud=int(self.baud.currentText()),
                        safe_mode=self.safe.isChecked(), timeout_usb=self.tu.value(), timeout_wifi=self.tw.value(),
                        rx_buffer=self.rx.value(), join_tol=self.tol.value(), order_band=self.band.value(),
                        cool_enabled=self.cool.isChecked(), cool_on_min=self.cool_on.value(),
                        cool_off_s=self.cool_off.value(), cool_ask=self.cool_ask.currentData(),
                        sounds=self.sounds.isChecked())
        return self.cfg


class ProfilesDialog(QDialog):
    """Machine profiles: bed size, power scale, rapid rate, homing, default preset, and each laser's own presets."""

    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        import copy
        from .model import default_profile
        self._default_profile = default_profile
        self.setWindowTitle("Machine profiles")
        self.resize(720, 420)
        self.profiles = copy.deepcopy(cfg["profiles"])
        self.active = cfg["active_profile"]
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        t = QLabel("MACHINES")
        t.setProperty("role", "title")
        left.addWidget(t)
        from PySide6.QtWidgets import QListWidget
        self.lst = QListWidget()
        left.addWidget(self.lst, 1)
        row = QHBoxLayout()
        for txt, fn in (("+ New", self._new), ("Duplicate", self._dup), ("Delete", self._del)):
            b = QPushButton(txt); b.clicked.connect(fn); row.addWidget(b)
        left.addLayout(row)
        lay.addLayout(left, 1)
        form = QFormLayout()
        def dspin(lo, hi, dec=1):
            s = QDoubleSpinBox(); s.setRange(lo, hi); s.setDecimals(dec); return s
        self.name = QLineEdit()
        self.bw, self.bh = dspin(10, 5000), dspin(10, 5000)
        self.smax = QSpinBox(); self.smax.setRange(1, 100000)
        self.rapid = dspin(100, 100000, 0)
        self.homing = QCheckBox("Has homing switches ($H) — allows recovery after a controller reset")
        self.defp = QComboBox()
        form.addRow("Name", self.name)
        form.addRow("Bed width X (mm)", self.bw)
        form.addRow("Bed height Y (mm)", self.bh)
        form.addRow("Max S ($30)", self.smax)
        form.addRow("Rapid rate (mm/min)", self.rapid)
        form.addRow("", self.homing)
        form.addRow("Default preset for imports", self.defp)
        note = QLabel("Each machine keeps its own cut presets: switch profile, then Edit ▸ Cut presets.")
        note.setProperty("role", "sub")
        note.setWordWrap(True)
        form.addRow(note)
        mk = QPushButton("Use this machine")
        mk.setProperty("accent", True)
        mk.clicked.connect(self._make_active)
        self.active_lbl = QLabel()
        form.addRow(mk, self.active_lbl)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok); bb.rejected.connect(self.reject)
        form.addRow(bb)
        lay.addLayout(form, 2)
        self.cur = -1
        self.lst.currentRowChanged.connect(self._select)
        self._fill(select=[p["name"] for p in self.profiles].index(self.active))

    def _fill(self, select=0):
        self.lst.blockSignals(True)
        self.lst.clear()
        for p in self.profiles:
            self.lst.addItem(("● " if p["name"] == self.active else "   ") + p["name"])
        self.lst.blockSignals(False)
        self.cur = -1
        self.lst.setCurrentRow(select)
        self._select(select)

    def _store(self):
        if 0 <= self.cur < len(self.profiles):
            p = self.profiles[self.cur]
            old = p["name"]
            p.update(name=self.name.text().strip() or old, bed_w=self.bw.value(), bed_h=self.bh.value(),
                     s_max=self.smax.value(), rapid=self.rapid.value(), homing=self.homing.isChecked(),
                     default_preset=self.defp.currentText())
            if self.active == old:
                self.active = p["name"]

    def _select(self, i):
        self._store()
        if not 0 <= i < len(self.profiles):
            return
        self.cur = i
        p = self.profiles[i]
        self.name.setText(p["name"]); self.bw.setValue(p["bed_w"]); self.bh.setValue(p["bed_h"])
        self.smax.setValue(int(p["s_max"])); self.rapid.setValue(float(p.get("rapid", 3000)))
        self.homing.setChecked(bool(p.get("homing", True)))
        self.defp.clear()
        self.defp.addItems([d["name"] for d in p.get("presets", [])])
        self.defp.setCurrentText(p.get("default_preset", "Cut"))
        self.active_lbl.setText("ACTIVE" if p["name"] == self.active else "")

    def _unique(self, base):
        names = {p["name"] for p in self.profiles}
        n, name = 2, base
        while name in names:
            name = f"{base} {n}"; n += 1
        return name

    def _new(self):
        self._store()
        self.profiles.append(self._default_profile(self._unique("New laser")))
        self._fill(len(self.profiles) - 1)

    def _dup(self):
        import copy
        self._store()
        if self.cur >= 0:
            p = copy.deepcopy(self.profiles[self.cur])
            p["name"] = self._unique(p["name"] + " copy")
            self.profiles.append(p)
            self._fill(len(self.profiles) - 1)

    def _del(self):
        if len(self.profiles) <= 1 or self.cur < 0:
            return
        p = self.profiles[self.cur]
        if QMessageBox.question(self, "Delete", f"Delete machine profile '{p['name']}' and its presets?") \
                != QMessageBox.Yes:
            return
        self.profiles.pop(self.cur)
        if self.active == p["name"]:
            self.active = self.profiles[0]["name"]
        self.cur = -1
        self._fill(0)

    def _make_active(self):
        self._store()
        self.active = self.profiles[self.cur]["name"]
        self._fill(self.cur)

    def _ok(self):
        self._store()
        names = [p["name"] for p in self.profiles]
        if len(set(names)) != len(names):
            QMessageBox.warning(self, "Profiles", "Machine names must be unique.")
            return
        self.accept()


class FaultDialog(QDialog):
    """Shown when a job is interrupted. Re-checks every 250 ms what is possible right now."""

    def __init__(self, grbl, has_homing: bool, parent=None):
        super().__init__(parent)
        self.grbl = grbl
        self.has_homing = has_homing
        self.setWindowTitle("Job interrupted")
        self.setModal(False)
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        t = QLabel("JOB INTERRUPTED")
        t.setProperty("role", "title")
        lay.addWidget(t)
        self.what = QLabel()
        self.what.setWordWrap(True)
        lay.addWidget(self.what)
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setStyleSheet(f"color: {theme.WARN};")
        lay.addWidget(self.state)
        row = QHBoxLayout()
        self.b_resume = QPushButton("Resume")
        self.b_resume.setProperty("accent", True)
        self.b_resume.clicked.connect(self._resume)
        self.b_home = QPushButton("Home ($H)")
        self.b_home.clicked.connect(lambda: self.grbl.home())
        self.b_unlock = QPushButton("Unlock ($X)")
        self.b_unlock.clicked.connect(lambda: self.grbl.send("$X"))
        self.b_align = QPushButton("Align on corner…")
        self.b_align.setToolTip("Re-reference on a corner that is already cut — works without homing")
        self.b_align.clicked.connect(lambda: parent.align_dialog() if parent else None)
        self.b_trust = QPushButton("Position is correct…")
        self.b_trust.setToolTip("Only if you re-zeroed the head on the exact same work origin yourself")
        self.b_trust.clicked.connect(self._trust)
        self.b_abort = QPushButton("Abort job")
        self.b_abort.clicked.connect(self._abort)
        for b in (self.b_resume, self.b_home, self.b_unlock, self.b_align, self.b_trust):
            row.addWidget(b)
        row.addStretch()
        row.addWidget(self.b_abort)
        lay.addLayout(row)
        from PySide6.QtCore import QTimer
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    def refresh(self):
        st = self.grbl.st
        f = st.fault
        if not f or st.job_state != "fault":
            self.timer.stop()
            self.accept()
            return
        kinds = {"link_lost": "The connection to the laser was lost.",
                 "gcode_error": "The controller rejected a line (possible data corruption).",
                 "alarm": "The controller raised an alarm.",
                 "controller_reset": "The controller reset itself (power glitch / EMI / USB auto-reset).",
                 "ack_lost": "Data was lost between laptop and laser.",
                 "app_restart": "Edge Burn was closed while a job was running."}
        self.what.setText(f"{kinds.get(f['kind'], f['kind'])}\n{f.get('detail', '')}\n\n"
                          f"Resume point: {f.get('shape') or 'end of job'} — about {f.get('done', 0) * 100:.0f}% "
                          f"of the job. On resume the head travels there with the laser off and continues from "
                          f"where it stopped (or from the last point it is certain about).")
        ok, why = st.can_resume()
        self.b_resume.setEnabled(ok)
        alarm = st.status["state"].startswith("Alarm")
        self.b_home.setVisible(self.has_homing and (not st.pos_trusted or alarm))
        self.b_unlock.setVisible(alarm and st.pos_trusted)
        self.b_trust.setVisible(not st.pos_trusted)
        self.b_align.setVisible(not st.pos_trusted)
        link = "connected" if st.link_up else ("reconnecting…" if self.grbl.reconnecting else "disconnected")
        pos = "position OK" if st.pos_trusted else "POSITION LOST"
        txt = (f"Link: {link}  ·  machine: {st.status['state']}  ·  {pos}\n"
               + ("Ready to resume." if ok else f"Waiting: {why}"))
        if txt != self.state.text():
            self.state.setText(txt)
            self.adjustSize()

    def _resume(self):
        if self.grbl.resume():
            self.accept()

    def _trust(self):
        if QMessageBox.warning(self, "Confirm position",
                               "Only continue if the head is referenced to the SAME work origin as before "
                               "(e.g. you jogged to the corner mark and pressed Zero XY). A wrong position "
                               "will burn the rest of the job in the wrong place.\n\nMark position as correct?",
                               QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
            self.grbl.st.mark_homed()

    def _abort(self):
        if QMessageBox.question(self, "Abort", "Abort the interrupted job?") == QMessageBox.Yes:
            self.grbl.abort()
            self.accept()


class AlignDialog(QDialog):
    """Re-reference the machine on a feature that is already cut: pick its corner on the canvas, jog the
    pointer onto it, set. Exact, and independent of homing switches."""

    def __init__(self, grbl, canvas, parent=None):
        super().__init__(parent)
        self.grbl, self.canvas = grbl, canvas
        self.pt = None
        self.setWindowTitle("Align on a cut corner")
        self.setModal(False)
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        t = QLabel("ALIGN ON A CUT CORNER")
        t.setProperty("role", "title")
        lay.addWidget(t)
        steps = QLabel("1. Pick corner, then click a sharp corner of a shape that is already cut (or marked) "
                       "on the material.\n"
                       "2. Ctrl+5 for numpad jog, put the laser pointer exactly on that corner.\n"
                       "3. Set position here: the machine now knows where the job is again.")
        steps.setWordWrap(True)
        lay.addWidget(steps)
        self.pt_lbl = QLabel("No corner picked")
        self.pt_lbl.setStyleSheet(f"color: {theme.WARN}; font-family: Consolas, monospace;")
        lay.addWidget(self.pt_lbl)
        row = QHBoxLayout()
        pick = QPushButton("Pick corner")
        pick.clicked.connect(self._pick)
        self.set_btn = QPushButton("Set position here")
        self.set_btn.setProperty("accent", True)
        self.set_btn.clicked.connect(self._set)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addWidget(pick)
        row.addWidget(self.set_btn)
        row.addStretch()
        row.addWidget(close)
        lay.addLayout(row)
        canvas.picked.connect(self._picked)
        from PySide6.QtCore import QTimer
        self.timer = QTimer(self, interval=300)
        self.timer.timeout.connect(self._refresh)
        self.timer.start()
        self._refresh()

    def _pick(self):
        self.canvas.start_pick()
        self.pt_lbl.setText("Click a corner on the canvas…")

    def _picked(self, x, y):
        self.pt = (x, y)
        self.pt_lbl.setText(f"Corner: X{x:.3f}  Y{y:.3f}")
        self._refresh()

    def _refresh(self):
        st = self.grbl.st
        ok = self.pt is not None and st.link_up and st.status["state"].startswith(("Idle", "Alarm"))
        self.set_btn.setEnabled(ok)

    def _set(self):
        x, y = self.pt
        st = self.grbl.st
        if st.status["state"].startswith("Alarm"):
            self.grbl.send("$X")
        self.grbl.send(f"G10 L20 P1 X{x:.3f} Y{y:.3f}")
        st.mark_homed()
        self.grbl.log.emit(f"aligned: head is at work X{x:.3f} Y{y:.3f} (corner on the material)", "info")
        self.canvas.pick_point = None
        self.canvas.viewport().update()
        self.accept()

    def done(self, r):
        try:
            self.canvas.picked.disconnect(self._picked)
        except (RuntimeError, TypeError):
            pass
        self.canvas.pick_mode = False
        self.canvas.pick_point = None
        self.canvas.viewport().update()
        super().done(r)


class WifiSetupDialog(QDialog):
    """Put an ESP32 laser board (Atomstack A10/A20/X20, MKS DLC32, Grbl_ESP32, FluidNC) on your WiFi, over USB."""

    def __init__(self, grbl, parent=None):
        super().__init__(parent)
        import re
        self._ip_re = re.compile(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\b")
        self.grbl = grbl
        self.ip = ""
        self.setWindowTitle("Laser WiFi setup")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        t = QLabel("LASER WIFI SETUP")
        t.setProperty("role", "title")
        lay.addWidget(t)
        info = QLabel("Connect the laser by USB first. This sends your network name and password to the laser's "
                      "WiFi module, switches it to station mode, restarts it and reads back its IP address. "
                      "Atomstack and MKS DLC32 boards then take GRBL on port 8080.")
        info.setWordWrap(True)
        info.setProperty("role", "sub")
        lay.addWidget(info)
        form = QFormLayout()
        self.style_cb = QComboBox()
        self.style_cb.addItem("ESP3D commands ([ESP100]…) — Atomstack, MKS DLC32, Grbl_ESP32", "esp3d")
        self.style_cb.addItem("FluidNC ($Sta/SSID=…)", "fluidnc")
        self.ssid = QLineEdit()
        self.pwd = QLineEdit()
        self.pwd.setEchoMode(QLineEdit.Password)
        show = QCheckBox("show")
        show.toggled.connect(lambda on: self.pwd.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        pr = QHBoxLayout()
        pr.addWidget(self.pwd, 1)
        pr.addWidget(show)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(8080)
        form.addRow("Firmware", self.style_cb)
        form.addRow("WiFi name (SSID)", self.ssid)
        form.addRow("WiFi password", pr)
        form.addRow("GRBL TCP port", self.port)
        lay.addLayout(form)
        self.state = QLabel("")
        self.state.setWordWrap(True)
        self.state.setStyleSheet(f"color: {theme.WARN};")
        lay.addWidget(self.state)
        row = QHBoxLayout()
        rd = QPushButton("Read current IP")
        rd.clicked.connect(self.read_ip)
        self.apply_btn = QPushButton("Send to laser && restart WiFi")
        self.apply_btn.setProperty("accent", True)
        self.apply_btn.clicked.connect(self.apply)
        self.use_btn = QPushButton("Use WiFi from now on")
        self.use_btn.setEnabled(False)
        self.use_btn.clicked.connect(self.use)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        for b in (rd, self.apply_btn, self.use_btn):
            row.addWidget(b)
        row.addStretch()
        row.addWidget(close)
        lay.addLayout(row)
        fw = (grbl.st.firmware or "") + " " + " ".join(getattr(grbl, "banner", "") for _ in [0])
        if "FluidNC" in fw:
            self.style_cb.setCurrentIndex(1)
            self.port.setValue(23)
        grbl.log.connect(self._rx)
        self._refresh()

    def _refresh(self):
        st = self.grbl.st
        usb = st.link_up and self.grbl.endpoint and self.grbl.endpoint.get("kind") == "usb"
        self.apply_btn.setEnabled(bool(usb))
        if not usb:
            self.state.setText("Connect the laser over USB to set up WiFi.")

    def _rx(self, text, kind):
        if kind != "rx":
            return
        m = self._ip_re.search(text)
        if m and not text.startswith(("<", "[GC", "$")):
            ip = m.group(1)
            if ip.startswith(("192.168.4.", "192.168.0.1")) and ip.endswith((".1",)):
                self.state.setText(f"WiFi module answers {ip}: it is still in access-point mode "
                                   f"(join its network or finish setup).")
            else:
                self.ip = ip
                self.state.setText(f"Laser IP on your network: {ip}  →  connect to {ip}:{self.port.value()}")
                self.use_btn.setEnabled(True)

    def read_ip(self):
        if self.style_cb.currentData() == "fluidnc":
            self.grbl.send("$Sta/IP")
        else:
            self.grbl.send("[ESP111]")

    def apply(self):
        ssid, pwd = self.ssid.text().strip(), self.pwd.text()
        if not ssid:
            self.state.setText("Enter the WiFi name.")
            return
        if QMessageBox.question(self, "Laser WiFi", f"Send WiFi settings for '{ssid}' to the laser and restart its "
                                f"WiFi module? The controller restarts; USB reconnects by itself.") != QMessageBox.Yes:
            return
        g = self.grbl
        if self.style_cb.currentData() == "fluidnc":
            g.send(f"$Sta/SSID={ssid}")
            g.send(f"$Sta/Password={pwd}", log_as="$Sta/Password=********")
            g.send("$WiFi/Mode=STA")
            g.send("$System/Control=RESTART")
        else:
            g.send(f"[ESP100]{ssid}")
            g.send(f"[ESP101]{pwd}", log_as="[ESP101]********")
            g.send("[ESP110]STA")
            g.send("[ESP444]RESTART")
        self.state.setText("Settings sent; the laser is restarting. Reading its IP in a few seconds…")
        from PySide6.QtCore import QTimer
        for ms in (9000, 14000, 20000):
            QTimer.singleShot(ms, lambda: self.grbl.st.link_up and not self.ip and self.read_ip())

    def use(self):
        g = self.grbl
        g.cfg["wifi_host"] = f"{self.ip}:{self.port.value()}"
        if g.cfg.get("link_pref", "auto") == "usb":
            g.cfg["link_pref"] = "auto"
        g.cfg["link_pref"] = "wifi_first"
        from .model import save_app
        save_app(g.cfg)
        if QMessageBox.question(self, "Switch to WiFi", f"Saved {self.ip}:{self.port.value()}. Switch the connection "
                                f"to WiFi now?") == QMessageBox.Yes:
            g.connect_to({"kind": "wifi", "host": self.ip, "tcp_port": self.port.value()})
        self.accept()

    def done(self, r):
        try:
            self.grbl.log.disconnect(self._rx)
        except (RuntimeError, TypeError):
            pass
        super().done(r)


class KerfTestDialog(QDialog):
    """Measure the beam width: cut a square, measure it, and the kerf falls out.

    A square drawn N mm wide, cut with the preset's current kerf k0 by a beam w wide, comes out
    N + k0 - w mm wide. So w = N + k0 - measured, whatever kerf the preset already has."""

    def __init__(self, presets: list[Preset], current: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Kerf test")
        self.presets = {p.name: p for p in presets if p.mode == "line"}
        lay = QVBoxLayout(self)
        t = QLabel("KERF TEST")
        t.setProperty("role", "title")
        lay.addWidget(t)
        sub = QLabel("1. Add the test square and cut it with the preset below.\n"
                     "2. Measure the square you cut out with calipers, across both directions, and average.\n"
                     "3. Enter the measurement: the kerf (beam width) is worked out and can be saved to the preset.")
        sub.setProperty("role", "sub")
        sub.setWordWrap(True)
        lay.addWidget(sub)
        form = QFormLayout()
        self.preset = QComboBox()
        self.preset.addItems(list(self.presets))
        if current in self.presets:
            self.preset.setCurrentText(current)
        form.addRow("Preset", self.preset)
        self.nominal = QDoubleSpinBox(); self.nominal.setRange(5, 200); self.nominal.setDecimals(1); self.nominal.setValue(20)
        self.nominal.setSuffix(" mm")
        form.addRow("Test square", self.nominal)
        self.measured = QDoubleSpinBox(); self.measured.setRange(0, 250); self.measured.setDecimals(3)
        self.measured.setSingleStep(0.01); self.measured.setSuffix(" mm")
        form.addRow("Measured", self.measured)
        self.result = QLabel("—")
        self.result.setProperty("role", "title")
        form.addRow("Kerf", self.result)
        lay.addLayout(form)
        self.add_requested = False
        row = QHBoxLayout()
        add = QPushButton("Add test square to layout")
        add.clicked.connect(self._add)
        self.save = QPushButton("Save kerf to preset")
        self.save.setEnabled(False)
        self.save.clicked.connect(self.accept)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addWidget(add); row.addStretch(); row.addWidget(self.save); row.addWidget(close)
        lay.addLayout(row)
        for w in (self.preset, ):
            w.currentTextChanged.connect(self._calc)
        self.nominal.valueChanged.connect(self._calc)
        self.measured.valueChanged.connect(self._calc)
        self.measured.setValue(self.nominal.value())
        self._calc()

    def _add(self):
        self.add_requested = True
        self.done(2)

    def kerf(self) -> float | None:
        p = self.presets.get(self.preset.currentText())
        if not p or self.measured.value() <= 0:
            return None
        k0 = p.kerf if p.kerf_mode == "part" else -p.kerf
        return self.nominal.value() + k0 - self.measured.value()

    def _calc(self):
        k = self.kerf()
        ok = k is not None and 0 <= k <= 2
        self.result.setText("—" if k is None else (f"{k:.3f} mm" if ok else f"{k:.3f} mm (check the measurement)"))
        self.save.setEnabled(ok and k > 0)


class TestPatternDialog(QDialog):
    """Test plates like LaserGRBL's generators. The result opens as a G-code job: preview, bed check and the
    laser-on prompt all apply before anything burns."""

    def __init__(self, s_max: float, cfg: dict, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QTabWidget, QWidget
        self.setWindowTitle("Test patterns")
        self.s_max = s_max
        self.cfg = cfg
        lay = QVBoxLayout(self)
        t = QLabel("TEST PATTERNS")
        t.setProperty("role", "title")
        lay.addWidget(t)
        sub = QLabel("Generate a test plate. It opens as a job you can preview and check before cutting; "
                     "labels mark at the low text power.")
        sub.setProperty("role", "sub")
        sub.setWordWrap(True)
        lay.addWidget(sub)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)
        last = cfg.get("testgen", {})

        def ds(lo, hi, val, suf="", dec=0, step=1.0, key=None):
            w = QDoubleSpinBox()
            w.setRange(lo, hi)
            w.setDecimals(dec)
            w.setSingleStep(step)
            w.setValue(float(last.get(key, val)) if key else val)
            if suf:
                w.setSuffix(suf)
            w._key = key
            return w

        def si(lo, hi, val, key=None, suf=""):
            w = QSpinBox()
            w.setRange(lo, hi)
            w.setValue(int(last.get(key, val)) if key else val)
            if suf:
                w.setSuffix(suf)
            w._key = key
            return w

        self.fields = []
        # power vs speed
        pw = QWidget(); f = QFormLayout(pw)
        self.pv = dict(p_min=ds(1, 100, 10, " %", key="pv_pmin"), p_max=ds(1, 100, 100, " %", key="pv_pmax"),
                       p_cols=si(1, 20, 8, "pv_pcols"), f_min=ds(10, 20000, 500, " mm/min", key="pv_fmin"),
                       f_max=ds(10, 20000, 3000, " mm/min", key="pv_fmax"), f_rows=si(1, 20, 5, "pv_frows"),
                       cell=ds(3, 50, 8, " mm", 1, key="pv_cell"))
        self.pv_mode = QComboBox()
        self.pv_mode.addItem("Engrave (filled squares)", "fill")
        self.pv_mode.addItem("Lines (outlined squares)", "line")
        self.pv_mode.setCurrentIndex(0 if last.get("pv_mode", "fill") == "fill" else 1)
        self.pv["lines_per_mm"] = ds(1, 30, 6, " lines/mm", 1, key="pv_lpmm")
        f.addRow("Power from", self.pv["p_min"]); f.addRow("Power to", self.pv["p_max"])
        f.addRow("Power steps (columns)", self.pv["p_cols"])
        f.addRow("Speed from", self.pv["f_min"]); f.addRow("Speed to", self.pv["f_max"])
        f.addRow("Speed steps (rows)", self.pv["f_rows"])
        f.addRow("Square size", self.pv["cell"]); f.addRow("Squares", self.pv_mode)
        f.addRow("Fill density", self.pv["lines_per_mm"])
        self.tabs.addTab(pw, "Power vs speed")
        # cutting test
        cw = QWidget(); f = QFormLayout(cw)
        self.ct = dict(power=ds(1, 100, 100, " %", key="ct_power"), f_min=ds(10, 20000, 200, " mm/min", key="ct_fmin"),
                       f_max=ds(10, 20000, 800, " mm/min", key="ct_fmax"), f_cols=si(1, 15, 5, "ct_fcols"),
                       passes_min=si(1, 20, 1, "ct_pmin"), passes_max=si(1, 20, 4, "ct_pmax"),
                       size=ds(3, 50, 10, " mm", 1, key="ct_size"))
        f.addRow("Power", self.ct["power"]); f.addRow("Speed from", self.ct["f_min"]); f.addRow("Speed to", self.ct["f_max"])
        f.addRow("Speed steps (columns)", self.ct["f_cols"]); f.addRow("Passes from", self.ct["passes_min"])
        f.addRow("Passes to (rows)", self.ct["passes_max"]); f.addRow("Square size", self.ct["size"])
        self.tabs.addTab(cw, "Cutting test")
        # shake test
        sw = QWidget(); f = QFormLayout(sw)
        self.sh_axis = QComboBox(); self.sh_axis.addItems(["X", "Y"])
        self.sh_axis.setCurrentText(last.get("sh_axis", "X"))
        self.sh = dict(length=ds(20, 2000, 200, " mm", key="sh_len"), feed=ds(100, 30000, 6000, " mm/min", key="sh_feed"),
                       cross_power=ds(1, 100, 20, " %", key="sh_cp"), cross_speed=ds(10, 20000, 1000, " mm/min", key="sh_cs"))
        expl = QLabel("Burns a small cross, shakes the axis back and forth with the laser off, then burns the cross "
                      "again. If the two crosses don't line up, the axis is losing steps.")
        expl.setWordWrap(True)
        expl.setProperty("role", "sub")
        f.addRow(expl)
        f.addRow("Axis", self.sh_axis); f.addRow("Distance", self.sh["length"]); f.addRow("Shake feed", self.sh["feed"])
        f.addRow("Cross power", self.sh["cross_power"]); f.addRow("Cross speed", self.sh["cross_speed"])
        self.tabs.addTab(sw, "Shake test")
        self.tabs.setCurrentIndex(int(last.get("tab", 0)))
        # common
        f = QFormLayout()
        self.ox = ds(0, 2000, 10, " mm", 1, key="ox")
        self.oy = ds(0, 2000, 10, " mm", 1, key="oy")
        self.tp = ds(1, 100, 15, " %", key="tpow")
        self.ts = ds(10, 20000, 1500, " mm/min", key="tspd")
        self.title_le = QLineEdit(last.get("title", ""))
        self.title_le.setPlaceholderText("e.g. 3 mm birch plywood")
        f.addRow("Start at X", self.ox); f.addRow("Start at Y", self.oy)
        f.addRow("Label power", self.tp); f.addRow("Label speed", self.ts); f.addRow("Material (label)", self.title_le)
        lay.addLayout(f)
        bb = QDialogButtonBox()
        gen = bb.addButton("Generate", QDialogButtonBox.AcceptRole)
        bb.addButton(QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        gen.setDefault(True)
        lay.addWidget(bb)

    def result_gcode(self) -> tuple[str, str]:
        from . import testgen
        common = dict(ox=self.ox.value(), oy=self.oy.value())
        txt = dict(text_power=self.tp.value(), text_speed=self.ts.value())
        title = self.title_le.text().strip()
        tab = self.tabs.currentIndex()
        if tab == 0:
            kw = {k: (w.value()) for k, w in self.pv.items()}
            kw["p_cols"], kw["f_rows"] = int(kw["p_cols"]), int(kw["f_rows"])
            text = testgen.power_vs_speed(self.s_max, mode=self.pv_mode.currentData(), title=title, **kw, **txt, **common)
            name = "power_vs_speed_test.nc"
        elif tab == 1:
            kw = {k: (w.value()) for k, w in self.ct.items()}
            kw["f_cols"], kw["passes_min"], kw["passes_max"] = int(kw["f_cols"]), int(kw["passes_min"]), int(kw["passes_max"])
            text = testgen.cutting_test(self.s_max, title=title, **kw, **txt, **common)
            name = "cutting_test.nc"
        else:
            kw = {k: w.value() for k, w in self.sh.items()}
            text = testgen.shake_test(self.s_max, axis=self.sh_axis.currentText(), **kw, **common)
            name = f"shake_test_{self.sh_axis.currentText()}.nc"
        # remember the settings
        mem = {"tab": tab, "pv_mode": self.pv_mode.currentData(), "sh_axis": self.sh_axis.currentText(), "title": title}
        for w in list(self.pv.values()) + list(self.ct.values()) + list(self.sh.values()) + [self.ox, self.oy, self.tp, self.ts]:
            if getattr(w, "_key", None):
                mem[w._key] = w.value()
        self.cfg["testgen"] = mem
        return text, name


class LaserUsageDialog(QDialog):
    """Laser-on time per machine, jobs run, and the share of the module's expected life used."""

    def __init__(self, cfg: dict, machine: str, parent=None):
        super().__init__(parent)
        from .laser_usage import summary
        self.cfg, self.machine = cfg, machine
        self.setWindowTitle("Laser usage")
        lay = QVBoxLayout(self)
        t = QLabel("LASER USAGE")
        t.setProperty("role", "title")
        lay.addWidget(t)
        u = cfg.setdefault("laser_usage", {}).setdefault(machine, {})
        s = summary(u)
        f = QFormLayout()
        self.lbl_time = QLabel(s["hm"])
        self.lbl_time.setProperty("role", "title")
        f.addRow("Machine", QLabel(machine))
        f.addRow("Laser on", self.lbl_time)
        self.lbl_jobs = QLabel(f"{s['jobs_done']} finished · {s['jobs_stopped']} stopped / interrupted")
        f.addRow("Jobs", self.lbl_jobs)
        self.lbl_since = QLabel(s["since"])
        f.addRow("Counting since", self.lbl_since)
        self.life = QSpinBox()
        self.life.setRange(0, 100000)
        self.life.setSuffix(" h")
        self.life.setSpecialValueText("not set")
        self.life.setValue(int(s["life_h"]))
        self.life.setToolTip("Expected life of the laser module (diode modules are often quoted at 5,000–10,000 h)")
        f.addRow("Expected module life", self.life)
        self.lbl_used = QLabel("")
        f.addRow("Used", self.lbl_used)
        lay.addLayout(f)
        row = QHBoxLayout()
        rs = QPushButton("Reset counter (new module)")
        rs.clicked.connect(self._reset)
        ok = QPushButton("Close")
        ok.clicked.connect(self.accept)
        row.addWidget(rs)
        row.addStretch()
        row.addWidget(ok)
        lay.addLayout(row)
        self.life.valueChanged.connect(self._life)
        self._life(self.life.value())

    def _life(self, v):
        from .laser_usage import summary
        u = self.cfg["laser_usage"][self.machine]
        u["life_h"] = int(v)
        s = summary(u)
        self.lbl_used.setText("—" if s["used_pct"] is None else
                              f"{s['used_pct']:.1f} %  ·  about {max(0.0, s['life_h'] - s['hours']):,.0f} h left")

    def _reset(self):
        if QMessageBox.question(self, "Reset", "Reset the laser-on counter for this machine?") != QMessageBox.Yes:
            return
        import time as _t
        life = self.cfg["laser_usage"][self.machine].get("life_h", 0)
        self.cfg["laser_usage"][self.machine] = {"since": _t.strftime("%Y-%m-%d"), "seconds": 0.0, "life_h": life}
        self.lbl_time.setText("0 h 00 min")
        self.lbl_jobs.setText("0 finished · 0 stopped / interrupted")
        self.lbl_since.setText(self.cfg["laser_usage"][self.machine]["since"])
        self._life(self.life.value())


class HotkeyDialog(QDialog):
    """Change the keyboard shortcut of any menu command (LaserGRBL's hotkey manager)."""

    def __init__(self, rows: list[tuple[str, str, list[str], list[str]]], parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QKeySequenceEdit
        self.setWindowTitle("Keyboard shortcuts")
        self.resize(620, 640)
        self.rows = rows
        lay = QVBoxLayout(self)
        t = QLabel("KEYBOARD SHORTCUTS")
        t.setProperty("role", "title")
        lay.addWidget(t)
        sub = QLabel("Click a shortcut and press the new keys. Backspace clears it. "
                     "Laser-on still always needs the goggles prompt, whatever the key.")
        sub.setProperty("role", "sub")
        sub.setWordWrap(True)
        lay.addWidget(sub)
        self.table = QTableWidget(len(rows), 3)
        self.table.setHorizontalHeaderLabels(["Menu", "Command", "Shortcut"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.edits = []
        for r, (menu, name, keys, _defaults) in enumerate(rows):
            a = QTableWidgetItem(menu); a.setFlags(Qt.ItemIsEnabled)
            b = QTableWidgetItem(name); b.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 0, a)
            self.table.setItem(r, 1, b)
            e = QKeySequenceEdit()
            e.setMaximumSequenceLength(1) if hasattr(e, "setMaximumSequenceLength") else None
            if keys:
                e.setKeySequence(keys[0])
            self.table.setCellWidget(r, 2, e)
            self.edits.append(e)
        self.table.setColumnWidth(2, 170)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        rd = QPushButton("Reset all to defaults")
        rd.clicked.connect(self.reset_defaults)
        row.addWidget(rd)
        row.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)

    def reset_defaults(self):
        for e, (_m, _n, _k, defaults) in zip(self.edits, self.rows):
            e.setKeySequence(defaults[0] if defaults else "")
        self._defaults = True

    def conflicts(self) -> list[str]:
        seen, out = {}, []
        for e, (_m, name, _k, _d) in zip(self.edits, self.rows):
            k = e.keySequence().toString()
            if k:
                if k in seen:
                    out.append(f"{k}: {seen[k]} and {name}")
                seen[k] = name
        return out

    def _ok(self):
        c = self.conflicts()
        if c:
            QMessageBox.warning(self, "Keyboard shortcuts", "These keys are used twice:\n\n" + "\n".join(c))
            return
        self.accept()

    def result_hotkeys(self) -> dict:
        out = {}
        for e, (_m, name, _k, defaults) in zip(self.edits, self.rows):
            k = e.keySequence().toString()
            if (defaults[0] if defaults else "") != k:
                out[name] = [k] if k else []
            elif len(defaults) > 1:
                pass                                   # unchanged: keep all default keys
        return out
