"""G-code stream terminal: the job's lines roll up like a terminal as the preview plays or the laser runs.

Newest line at the bottom, older lines scroll up and fade to grey. Every line is coloured by the style of
the object it belongs to (travel moves dimmed, setup lines neutral). During a real run the marker column
shows what the controller is doing:
    ▶  executing (estimated from GRBL's planner report)
    ·  sent, waiting in the controller's buffer
    ✓  done
It paints only the visible rows, so it keeps up with GRBL at full speed.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QRectF, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import QWidget

from . import theme
from .paintguard import guard

FADE_ROWS = 14            # rows over which older lines fade to the dim grey


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                  int(a.blue() + (b.blue() - a.blue()) * t))


class StreamView(QWidget):
    followChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(120)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.NoFocus)
        f = QFont("Consolas")
        f.setStyleHint(QFont.Monospace)
        f.setPointSizeF(9.5)
        self.font_ = f
        self.fm = QFontMetricsF(f)
        self.row_h = self.fm.height() + 2
        self.lines: list[str] = []
        self.colors: list[QColor | None] = []     # per line: style colour, None = setup/footer
        self.names: list[str] = []                # per line: object name ("" = none)
        self.head = -1                            # newest line shown at the bottom
        self.exec_line = -1                       # run mode: line executing (estimate)
        self.acked = 0                            # run mode: lines acknowledged by the controller
        self.mode = ""                            # "", "preview", "run"
        self.scroll_back = 0                      # rows scrolled up by the user (0 = follow)
        self._dirty = False
        self._timer = QTimer(self)                # repaint at most ~30 times a second
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._flush)
        self._timer.start()
        self.restyle()

    def restyle(self):
        """Colours from the current theme (called again when the theme switches)."""
        self.bg = QColor(theme.BG0)
        self.dim = QColor(theme.TEXT_DIM)
        self.text = QColor(theme.TEXT)
        self.travel = QColor(theme.TRAVEL)
        self.setup = QColor(theme.INFO) if theme.NAME == "studio" else QColor(110, 170, 190)
        self.update()

    # ------------------------------------------------------------------ data
    def load(self, lines, line_si, shape_colors, shape_names):
        self.lines = list(lines)
        line_si = list(line_si)[:len(self.lines)]
        line_si += [-1] * (len(self.lines) - len(line_si))      # one entry per line, whatever the caller passed
        self.colors = [QColor(shape_colors[i]) if 0 <= i < len(shape_colors) else None for i in line_si]
        self.names = [shape_names[i] if 0 <= i < len(shape_names) else "" for i in line_si]
        self.head = -1
        self.exec_line = -1
        self.acked = 0
        self.mode = ""
        self.scroll_back = 0
        self._dirty = True

    def clear(self):
        self.load([], [], [], [])

    def set_preview(self, line: int):
        """Preview: everything up to `line` has been 'sent'; `line` is being cut."""
        self.mode = "preview"
        self.head = min(line, len(self.lines) - 1)
        self.exec_line = self.head
        self.acked = self.head
        self._dirty = True

    def set_run(self, sent: int, acked: int, executing: int):
        """Real run: sent = lines handed to the controller, acked = acknowledged, executing = estimate."""
        self.mode = "run"
        self.head = min(sent, len(self.lines)) - 1
        self.acked = acked
        self.exec_line = executing
        self._dirty = True

    def _flush(self):
        if self._dirty:
            self._dirty = False
            self.update()

    # ------------------------------------------------------------------ scrolling back
    def wheelEvent(self, e):
        rows = -e.angleDelta().y() // 40
        old = self.scroll_back
        self.scroll_back = max(0, min(self.head, self.scroll_back - rows))
        if (old == 0) != (self.scroll_back == 0):
            self.followChanged.emit(self.scroll_back == 0)
        self.update()

    def mouseDoubleClickEvent(self, e):
        if self.scroll_back:
            self.scroll_back = 0
            self.followChanged.emit(True)
            self.update()

    # ------------------------------------------------------------------ paint
    def _line_color(self, i: int) -> QColor:
        ln = self.lines[i]
        c = self.colors[i] if i < len(self.colors) else None
        if c is None:
            return self.setup                       # header, footer, M-codes
        if ln.startswith("G0"):
            return _mix(c, self.travel, 0.65)       # travel: a hint of the object's colour
        return c.lighter(115)

    @guard
    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), self.bg)
        p.setFont(self.font_)
        w, h = self.width(), self.height()
        rows = max(1, int((h - 4) // self.row_h))
        if self.head < 0 or not self.lines:
            p.setPen(self.dim)
            p.drawText(QRectF(10, 0, w - 20, h), Qt.AlignCenter,
                       "G-code appears here as the preview plays or the laser runs")
            return
        bottom = self.head - self.scroll_back
        n_w = self.fm.horizontalAdvance("0" * len(str(len(self.lines)))) + 6
        x_mark = 6
        x_num = x_mark + self.fm.horizontalAdvance("▶") + 6
        x_bar = x_num + n_w
        x_code = x_bar + 8
        name_w = max(0.0, min(150.0, w * 0.3))
        y = h - 4 - self.row_h
        for r in range(rows):
            i = bottom - r
            if i < 0:
                break
            age = (self.exec_line - i) if self.mode == "run" else r + self.scroll_back
            base = self._line_color(i)
            if self.mode == "run" and i > self.exec_line:
                fade = 0.0                          # still in the controller's buffer: full colour
            else:
                fade = min(1.0, max(0, age - 2) / FADE_ROWS)     # newest lines stay at full colour
            col = _mix(base, self.dim, 0.75 * fade) if i != self.exec_line else base
            if i == self.exec_line:
                hl = QColor(base)
                hl.setAlpha(38)
                p.fillRect(QRectF(0, y, w, self.row_h), hl)
                col = base.lighter(135)
            # marker
            if self.mode == "run":
                mark, mc = ("▶", base.lighter(140)) if i == self.exec_line else \
                           ("·", self.text) if i > self.exec_line else ("✓", _mix(self.dim, self.bg, 0.3))
            else:
                mark, mc = ("▶", base.lighter(140)) if i == self.exec_line else ("", self.dim)
            if mark:
                p.setPen(mc)
                p.drawText(QRectF(x_mark, y, 14, self.row_h), Qt.AlignVCenter | Qt.AlignLeft, mark)
            # line number
            p.setPen(_mix(self.dim, self.bg, 0.25 + 0.4 * fade))
            p.drawText(QRectF(x_num, y, n_w - 6, self.row_h), Qt.AlignVCenter | Qt.AlignRight, str(i + 1))
            # style colour bar
            if i < len(self.colors) and self.colors[i] is not None:
                bc = QColor(self.colors[i])
                bc.setAlphaF(1.0 - 0.6 * fade)
                p.fillRect(QRectF(x_bar, y + 3, 3, self.row_h - 6), bc)
            # code
            p.setPen(col)
            code_w = w - x_code - name_w - 8
            p.drawText(QRectF(x_code, y, code_w, self.row_h), Qt.AlignVCenter | Qt.AlignLeft,
                       self.fm.elidedText(self.lines[i], Qt.ElideRight, code_w))
            # object name, only where it changes (keeps the column readable)
            nm = self.names[i] if i < len(self.names) else ""
            if nm and (i == 0 or self.names[i - 1] != nm or r == rows - 1):
                p.setPen(_mix(col, self.dim, 0.5))
                p.drawText(QRectF(w - name_w - 6, y, name_w, self.row_h), Qt.AlignVCenter | Qt.AlignRight,
                           self.fm.elidedText(nm, Qt.ElideLeft, name_w))
            y -= self.row_h
        if self.scroll_back:
            p.setPen(QColor(theme.WARN))
            p.drawText(QRectF(0, 2, w - 8, self.row_h), Qt.AlignRight | Qt.AlignVCenter,
                       f"scrolled back {self.scroll_back} lines · double-click to follow")
