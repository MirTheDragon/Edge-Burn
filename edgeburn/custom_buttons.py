"""Custom G-code buttons, like LaserGRBL's: your own one-click commands (air assist, go to a corner,
a focus dot…). Every line goes through the normal send path, so anything that could switch the laser on
still gets the laser-on prompt, and nothing that fires runs while a job is running.

Placeholders: {bed_w} {bed_h} {cx} {cy} (bed centre), {x} {y} (current work position), {f} (jog feed).
"""
from __future__ import annotations

import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QPushButton, QLabel, QDialog, QVBoxLayout, QFormLayout,
                               QLineEdit, QPlainTextEdit, QComboBox, QDialogButtonBox, QMenu, QListWidget,
                               QListWidgetItem, QFileDialog, QMessageBox)

from . import theme

KINDS = [("button", "Button: runs its G-code"), ("toggle", "Two-state: ON code, then OFF code")]
ENABLE = [("connected", "When connected"), ("idle", "When connected and idle"), ("always", "Always")]

DEFAULTS = [
    {"name": "AIR", "tip": "Air assist on / off (M8 / M9)", "kind": "toggle", "gcode": "M8", "gcode_off": "M9",
     "enable": "connected"},
    {"name": "CENTRE", "tip": "Move to the middle of the bed, laser off", "kind": "button",
     "gcode": "$J=G90 G21 X{cx} Y{cy} F{f}", "gcode_off": "", "enable": "idle"},
]


def expand(code: str, ctx: dict) -> list[str]:
    out = []
    for ln in code.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith(";"):
            continue
        for k, v in ctx.items():
            ln = ln.replace("{" + k + "}", f"{v:g}" if isinstance(v, (int, float)) else str(v))
        out.append(ln)
    return out


class CustomButtonDialog(QDialog):
    def __init__(self, btn: dict | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Custom button")
        b = dict(btn or {"name": "", "tip": "", "kind": "button", "gcode": "", "gcode_off": "", "enable": "connected"})
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.name = QLineEdit(b["name"])
        self.name.setMaxLength(14)
        self.tip = QLineEdit(b.get("tip", ""))
        self.kind = QComboBox()
        for k, label in KINDS:
            self.kind.addItem(label, k)
        self.kind.setCurrentIndex([k for k, _ in KINDS].index(b.get("kind", "button")))
        self.enable = QComboBox()
        for k, label in ENABLE:
            self.enable.addItem(label, k)
        self.enable.setCurrentIndex([k for k, _ in ENABLE].index(b.get("enable", "connected")))
        self.code = QPlainTextEdit(b.get("gcode", ""))
        self.code.setPlaceholderText("one command per line, e.g. M8")
        self.code.setFixedHeight(90)
        self.code_off = QPlainTextEdit(b.get("gcode_off", ""))
        self.code_off.setPlaceholderText("OFF code, e.g. M9")
        self.code_off.setFixedHeight(70)
        f.addRow("Label", self.name)
        f.addRow("Tooltip", self.tip)
        f.addRow("Type", self.kind)
        f.addRow("Enabled", self.enable)
        f.addRow("G-code", self.code)
        self.off_lbl = QLabel("OFF G-code")
        f.addRow(self.off_lbl, self.code_off)
        lay.addLayout(f)
        hint = QLabel("Placeholders: {bed_w} {bed_h} {cx} {cy} (bed centre) {x} {y} (current position) {f} (jog feed).\n"
                      "Commands that can switch the laser on ask for the laser-on prompt, like everything else.")
        hint.setProperty("role", "sub")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.kind.currentIndexChanged.connect(self._kind)
        self._kind()

    def _kind(self):
        on = self.kind.currentData() == "toggle"
        self.code_off.setVisible(on)
        self.off_lbl.setVisible(on)

    def _ok(self):
        if not self.name.text().strip() or not self.code.toPlainText().strip():
            QMessageBox.information(self, "Custom button", "Give the button a label and some G-code.")
            return
        self.accept()

    def result_button(self) -> dict:
        return {"name": self.name.text().strip().upper(), "tip": self.tip.text().strip(),
                "kind": self.kind.currentData(), "gcode": self.code.toPlainText().strip(),
                "gcode_off": self.code_off.toPlainText().strip(), "enable": self.enable.currentData()}


class CustomButtonsManager(QDialog):
    """List, add, edit, reorder, import and export custom buttons."""

    def __init__(self, buttons: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Custom buttons")
        self.buttons = [dict(b) for b in buttons]
        lay = QVBoxLayout(self)
        t = QLabel("CUSTOM BUTTONS")
        t.setProperty("role", "title")
        lay.addWidget(t)
        row = QHBoxLayout()
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _it: self._edit())
        row.addWidget(self.list, 1)
        col = QVBoxLayout()
        for text, fn in (("Add…", self._add), ("Edit…", self._edit), ("Remove", self._remove), ("▲", lambda: self._move(-1)),
                         ("▼", lambda: self._move(1)), ("Import…", self._import), ("Export…", self._export)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            col.addWidget(b)
        col.addStretch()
        row.addLayout(col)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._fill()

    def _fill(self, sel=None):
        self.list.clear()
        for b in self.buttons:
            it = QListWidgetItem(f"{b['name']}   ·   {b['gcode'].splitlines()[0] if b['gcode'] else ''}"
                                 + ("   ⇄ " + b["gcode_off"].splitlines()[0] if b.get("kind") == "toggle" and b.get("gcode_off") else ""))
            it.setToolTip(b.get("tip", ""))
            self.list.addItem(it)
        if sel is not None and 0 <= sel < self.list.count():
            self.list.setCurrentRow(sel)

    def _add(self):
        d = CustomButtonDialog(None, self)
        if d.exec():
            self.buttons.append(d.result_button())
            self._fill(len(self.buttons) - 1)

    def _edit(self):
        i = self.list.currentRow()
        if i < 0:
            return
        d = CustomButtonDialog(self.buttons[i], self)
        if d.exec():
            self.buttons[i] = d.result_button()
            self._fill(i)

    def _remove(self):
        i = self.list.currentRow()
        if i >= 0:
            del self.buttons[i]
            self._fill(min(i, len(self.buttons) - 1))

    def _move(self, d):
        i = self.list.currentRow()
        j = i + d
        if 0 <= i < len(self.buttons) and 0 <= j < len(self.buttons):
            self.buttons[i], self.buttons[j] = self.buttons[j], self.buttons[i]
            self._fill(j)

    def _import(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Import custom buttons", "", "Edge Burn buttons (*.json)")
        if not fn:
            return
        try:
            data = json.load(open(fn, encoding="utf-8"))
            new = [b for b in data.get("buttons", data) if isinstance(b, dict) and b.get("name") and b.get("gcode")]
        except (OSError, ValueError, AttributeError) as e:
            QMessageBox.critical(self, "Import failed", str(e))
            return
        for b in new:
            b.setdefault("kind", "button"); b.setdefault("enable", "connected"); b.setdefault("tip", ""); b.setdefault("gcode_off", "")
        self.buttons += new
        self._fill(len(self.buttons) - 1)

    def _export(self):
        fn, _ = QFileDialog.getSaveFileName(self, "Export custom buttons", "edge_burn_buttons.json", "Edge Burn buttons (*.json)")
        if fn:
            with open(fn, "w", encoding="utf-8") as f:
                json.dump({"buttons": self.buttons}, f, indent=2)


class CustomButtonBar(QWidget):
    """The strip of custom buttons above the machine toolbar."""
    changed = Signal(list)                      # buttons edited → save

    def __init__(self, buttons: list[dict], run, context, parent=None):
        super().__init__(parent)
        self.buttons = [dict(b) for b in buttons]
        self.run = run                          # run(lines) -> bool
        self.context = context                  # context() -> placeholder dict
        self.on_state: dict[int, bool] = {}
        self.widgets: list[QPushButton] = []
        self.state = {"connected": False, "idle": False}
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(8, 3, 8, 3)
        self.lay.setSpacing(4)
        theme.styled(self, lambda: f"background: {theme.BG1};")
        self._build()

    def _build(self):
        while self.lay.count():
            it = self.lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.widgets = []
        cap = QLabel("CUSTOM")
        cap.setProperty("role", "caption")
        self.lay.addWidget(cap)
        for i, b in enumerate(self.buttons):
            w = QPushButton(b["name"])
            w.setProperty("mini", True)
            w.setToolTip((b.get("tip") or "") + ("\n" if b.get("tip") else "") + b["gcode"]
                         + (f"\nOFF: {b['gcode_off']}" if b.get("kind") == "toggle" else "")
                         + "\nright-click to edit")
            w.setCheckable(b.get("kind") == "toggle")
            w.setChecked(self.on_state.get(i, False))
            w.clicked.connect(lambda _c=False, k=i: self.press(k))
            w.setContextMenuPolicy(Qt.CustomContextMenu)
            w.customContextMenuRequested.connect(lambda pos, k=i: self._menu(k))
            self.lay.addWidget(w)
            self.widgets.append(w)
        add = QPushButton("+")
        add.setProperty("mini", True)
        add.setFixedWidth(26)
        add.setToolTip("Add a custom G-code button")
        add.clicked.connect(self.add)
        self.lay.addWidget(add)
        self.lay.addStretch()
        self.update_state(**self.state)

    def update_state(self, connected: bool, idle: bool):
        self.state = {"connected": connected, "idle": idle}
        for b, w in zip(self.buttons, self.widgets):
            en = b.get("enable", "connected")
            w.setEnabled(en == "always" or (connected and (en == "connected" or idle)))

    def press(self, k: int) -> bool:
        b = self.buttons[k]
        turning_off = b.get("kind") == "toggle" and self.on_state.get(k, False)
        code = b.get("gcode_off", "") if turning_off else b["gcode"]
        ok = self.run(expand(code, self.context()))
        if b.get("kind") == "toggle":
            if ok:
                self.on_state[k] = not turning_off
            self.widgets[k].setChecked(self.on_state.get(k, False))
        return ok

    def add(self):
        d = CustomButtonDialog(None, self)
        if d.exec():
            self.buttons.append(d.result_button())
            self._build()
            self.changed.emit(self.buttons)

    def set_buttons(self, buttons):
        self.buttons = [dict(b) for b in buttons]
        self.on_state = {}
        self._build()

    def _menu(self, k):
        m = QMenu(self)
        m.addAction("Edit…", lambda: self._edit(k))
        m.addAction("Remove", lambda: self._remove(k))
        if k > 0:
            m.addAction("Move left", lambda: self._swap(k, k - 1))
        if k < len(self.buttons) - 1:
            m.addAction("Move right", lambda: self._swap(k, k + 1))
        m.exec(self.widgets[k].mapToGlobal(self.widgets[k].rect().bottomLeft()))

    def _edit(self, k):
        d = CustomButtonDialog(self.buttons[k], self)
        if d.exec():
            self.buttons[k] = d.result_button()
            self._build()
            self.changed.emit(self.buttons)

    def _remove(self, k):
        del self.buttons[k]
        self.on_state = {}
        self._build()
        self.changed.emit(self.buttons)

    def _swap(self, a, b):
        self.buttons[a], self.buttons[b] = self.buttons[b], self.buttons[a]
        self.on_state = {}
        self._build()
        self.changed.emit(self.buttons)
