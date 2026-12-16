"""The laser arming dialog: nothing that can switch the laser on is sent until you've confirmed here.

Confirming takes a deliberate mouse action: tick both checks, then drag the goggles onto her face. There is
no default button; Enter, Return and Space do nothing and Esc cancels (laser stays off).
"""
from __future__ import annotations


from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, QVariantAnimation, QEasingCurve, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QFont, QPixmap, QPolygonF
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QWidget,
                               QFrame)

from . import theme
from .paintguard import guard

class GogglesSlider(QWidget):
    """Drag the goggles onto her face. Only a mouse drag that ends on the eyes arms the laser.

    Two layers drawn by the artist in the same frame: her face, and the goggles exactly where they sit on it.
    The goggles start offset to the right by the length of the slide; dragging them back lines them up."""
    armed = Signal()
    GOG = QRectF(235, 182, 204, 107)         # goggles' box inside the 570 × 512 layer images

    def __init__(self, parent=None):
        super().__init__(parent)
        import os
        here = os.path.join(os.path.dirname(__file__), "assets")
        self.face = QPixmap(os.path.join(here, "arm_face.png"))
        self.gog = QPixmap(os.path.join(here, "arm_goggles.png"))
        self.setFixedHeight(230)
        self.setMinimumWidth(480)
        self.setFocusPolicy(Qt.NoFocus)                 # never reachable by keyboard
        self.setMouseTracking(True)
        self.t = 0.0                                    # 0 = goggles parked right, 1 = on the eyes
        self._drag = None
        self.locked = False
        self.anim = QVariantAnimation(self)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self._set_t)
        self._confirm_t = QTimer(self)                  # owned by this widget: it dies with the prompt
        self._confirm_t.setSingleShot(True)
        self._confirm_t.setInterval(420)
        self._confirm_t.timeout.connect(self._confirm)

    # geometry ------------------------------------------------------------
    def _scale(self):
        return self.height() / 512.0

    def _layer_rect(self):
        s = self._scale()
        return QRectF(8, 0, 570 * s, 512 * s)

    def _slide(self):
        """Length of the slide: from the eyes to the right edge, less a margin."""
        r, s = self._layer_rect(), self._scale()
        right_of_goggles = r.x() + (self.GOG.x() + self.GOG.width()) * s
        return max(120.0, self.width() - 16 - right_of_goggles)

    def _offset(self, t=None):
        t = self.t if t is None else t
        return self._slide() * (1.0 - t)

    def _goggle_rect(self, t=None):
        r, s = self._layer_rect(), self._scale()
        g = self.GOG
        return QRectF(r.x() + g.x() * s + self._offset(t), r.y() + g.y() * s, g.width() * s, g.height() * s)

    def _goggle_pos(self, t=None):
        return self._goggle_rect(t).center()

    def _start(self):
        return self._goggle_pos(0.0)

    def _eyes(self):
        return self._goggle_pos(1.0)

    def _set_t(self, v):
        self.t = float(v)
        self.update()

    # input -----------------------------------------------------------------
    def mousePressEvent(self, e):
        if not self.isEnabled() or self.locked or e.button() != Qt.LeftButton:
            return
        if self._goggle_rect().adjusted(-10, -10, 10, 10).contains(e.position()):
            self.anim.stop()
            self._drag = e.position().x() - self._goggle_pos().x()

    def mouseMoveEvent(self, e):
        over = self.isEnabled() and not self.locked and self._goggle_rect().contains(e.position())
        self.setCursor(Qt.ClosedHandCursor if self._drag is not None else Qt.OpenHandCursor if over else Qt.ArrowCursor)
        if self._drag is None:
            return
        a, b = self._start().x(), self._eyes().x()
        self.t = max(0.0, min(1.0, (e.position().x() - self._drag - a) / (b - a)))
        self.update()

    def mouseReleaseEvent(self, e):
        if self._drag is None:
            return
        self._drag = None
        self.setCursor(Qt.ArrowCursor)
        if self.t >= 0.93:
            self.locked = True
            self._animate(1.0, 160)
            self._confirm_t.start()                     # confirm once the goggles have settled
        else:
            self._animate(0.0, 380)                     # not on the eyes: slides back, nothing happens

    def _confirm(self):
        # The prompt may have been closed (Esc, window close) while the goggles settled: then nothing is confirmed.
        if self.locked and self.isVisible():
            self.armed.emit()

    def keyPressEvent(self, e):
        e.ignore()

    def _animate(self, to, ms):
        self.anim.stop()
        self.anim.setDuration(ms)
        self.anim.setStartValue(self.t)
        self.anim.setEndValue(to)
        self.anim.start()

    def reset(self):
        self.locked = False
        self._animate(0.0, 200)

    # drawing ---------------------------------------------------------------
    @guard
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        dim = not self.isEnabled()
        p.fillRect(self.rect(), QColor(theme.BG1))
        r = self._layer_rect()
        start, eyes = self._goggle_rect(0.0), self._goggle_rect(1.0)
        # the slide: a drawn arrow from the parked goggles towards her eyes
        y = start.bottom() + 14
        x0, x1 = eyes.right() + 14, start.right()
        f = QFont(self.font())
        f.setPointSizeF(9)
        p.setFont(f)
        if self.locked:
            p.setPen(QPen(QColor(theme.LINE), 2, Qt.DashLine))
            p.drawLine(QPointF(x0, y), QPointF(x1, y))
            msg, col = "LASER ARMED", QColor(theme.RED)
        else:
            ac = QColor(theme.TEXT_DIM if dim else theme.SEL)
            head = 12.0
            p.setPen(QPen(ac, 3, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x0 + head, y), QPointF(x1, y))
            p.setPen(Qt.NoPen)
            p.setBrush(ac)
            p.drawPolygon(QPolygonF([QPointF(x0, y), QPointF(x0 + head * 1.4, y - head * 0.75),
                                     QPointF(x0 + head * 1.4, y + head * 0.75)]))
            p.setBrush(Qt.NoBrush)
            msg, col = "drag the goggles onto her face", QColor(theme.TEXT_DIM if dim else theme.TEXT)
        p.setPen(col)
        p.drawText(QRectF(x0, y + 10, x1 - x0, 22), Qt.AlignCenter, msg)
        p.setOpacity(0.35 if dim else 1.0)
        p.drawPixmap(r, self.face, QRectF(self.face.rect()))
        p.drawPixmap(r.translated(self._offset(), 0), self.gog, QRectF(self.gog.rect()))
        p.setOpacity(1.0)
        # where they go, while dragging
        if self._drag is not None and not self.locked:
            p.setPen(QPen(QColor(theme.RED), 1.5, Qt.DotLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(eyes.adjusted(-6, -6, 6, 6), 10, 10)
        p.end()


class ArmDialog(QDialog):
    """Ask before anything can switch the laser on. Accepts only through the goggles slider."""

    TITLES = {"run": "Start the job — laser on?", "resume": "Resume the job — laser on?",
              "continue": "Continue after HOLD — laser on?", "manual": "Send a laser-on command?"}

    def __init__(self, kind: str, detail: str = "", laser_mode=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Laser safety")
        self.setModal(True)
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        t = QLabel("⚠  POWER ON THE LASER")
        t.setProperty("role", "title")
        t.setStyleSheet(f"color: {theme.RED}; font-size: 17px; letter-spacing: 2px;")
        lay.addWidget(t)
        sub = QLabel(self.TITLES.get(kind, "Laser on?"))
        sub.setStyleSheet(f"color: {theme.TEXT}; font-size: 13px;")
        lay.addWidget(sub)
        if detail:
            d = QLabel(detail)
            d.setWordWrap(True)
            d.setTextInteractionFlags(Qt.NoTextInteraction)
            d.setStyleSheet(f"background: {theme.BG0}; border: 1px solid {theme.LINE}; border-radius: 4px;"
                            f" padding: 8px; color: {theme.TEXT_DIM}; font-family: Consolas, monospace;")
            lay.addWidget(d)
        if laser_mode is False:
            w = QLabel("⚠ GRBL laser mode is OFF ($32=0). In laser mode the laser goes dark whenever the head "
                       "stops, which is what keeps it safe if this PC freezes or crashes. Set $32=1 in Grbl ▸ "
                       "Settings before cutting.")
            w.setWordWrap(True)
            w.setStyleSheet(f"color: {theme.WARN};")
            lay.addWidget(w)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        lay.addWidget(line)
        self.warning = QLabel("⚠  Close the machine (enclosure / lid shut) or clear the work area, and make sure "
                              "everyone in the room is wearing laser goggles rated for this laser.")
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet(f"color: {theme.RED}; font-size: 13px; font-weight: bold;")
        lay.addWidget(self.warning)
        self.slider = GogglesSlider()
        self.slider.armed.connect(self.accept)
        lay.addWidget(self.slider)
        row = QHBoxLayout()
        hint = QLabel("Esc or Cancel keeps the laser off.")
        hint.setProperty("role", "sub")
        row.addWidget(hint)
        row.addStretch()
        self.cancel = QPushButton("Cancel — laser stays off")
        self.cancel.setAutoDefault(False)
        self.cancel.setDefault(False)
        self.cancel.setFocusPolicy(Qt.NoFocus)
        self.cancel.clicked.connect(self.reject)
        row.addWidget(self.cancel)
        lay.addLayout(row)

    def showEvent(self, e):
        super().showEvent(e)
        # take the keyboard at once, so Esc cancels this prompt and can't go to a shortcut of the window behind it
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.ActiveWindowFocusReason)

    def keyPressEvent(self, e):
        # no keyboard way to arm: Enter / Return / Space do nothing; Esc cancels (laser off)
        if e.key() == Qt.Key_Escape:
            self.reject()
            return
        e.accept()
