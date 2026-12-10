"""The laser arming dialog: nothing that can switch the laser on is sent until you've confirmed here.

Confirming takes a deliberate mouse action: tick both checks, then drag the goggles onto the face. There is
no default button; Enter, Return and Space do nothing and Esc cancels (laser stays off).
"""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, QVariantAnimation, QEasingCurve, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QFont, QLinearGradient
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox, QPushButton, QWidget,
                               QFrame)

from . import theme

LENS = QColor(255, 122, 26)          # orange lenses: what goggles for blue (445–455 nm) diode lasers look like


class GogglesSlider(QWidget):
    """Drag the goggles onto the face. Only a mouse drag that ends on the eyes arms the laser."""
    armed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(190)
        self.setMinimumWidth(480)
        self.setFocusPolicy(Qt.NoFocus)                 # never reachable by keyboard
        self.setMouseTracking(True)
        self.t = 0.0                                    # 0 = goggles parked left, 1 = on the eyes
        self._drag = None
        self.locked = False
        self.anim = QVariantAnimation(self)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self._set_t)

    # geometry ------------------------------------------------------------
    def _face_c(self):
        return QPointF(self.width() - 120, 98)

    def _eyes(self):
        c = self._face_c()
        return QPointF(c.x(), c.y() - 8)

    def _start(self):
        return QPointF(70, 118)

    def _goggle_pos(self, t=None):
        t = self.t if t is None else t
        a, b = self._start(), self._eyes()
        x = a.x() + (b.x() - a.x()) * t
        y = a.y() + (b.y() - a.y()) * t - math.sin(t * math.pi) * 26      # a little lift on the way
        return QPointF(x, y)

    def _goggle_rect(self):
        p = self._goggle_pos()
        return QRectF(p.x() - 46, p.y() - 18, 92, 36)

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
            QTimer.singleShot(420, self.armed.emit)
        else:
            self._animate(0.0, 380)                     # not on the eyes: slides back, nothing happens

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
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        dim = not self.isEnabled()
        p.fillRect(self.rect(), QColor(theme.BG1))
        # track
        a, b = self._start(), self._eyes()
        track = QPainterPath(QPointF(a.x(), a.y() + 34))
        track.lineTo(b.x() - 70, a.y() + 34)
        p.setPen(QPen(QColor(theme.LINE), 2, Qt.DashLine))
        p.drawPath(track)
        p.setPen(QColor(theme.TEXT_DIM))
        f = QFont(self.font())
        f.setPointSizeF(9)
        p.setFont(f)
        if self.locked:
            msg, col = "LASER ARMED", QColor(theme.RED)
        elif dim:
            msg, col = "tick both checks first", QColor(theme.TEXT_DIM)
        else:
            msg, col = "drag the goggles onto his face  →", QColor(theme.TEXT)
        p.setPen(col)
        p.drawText(QRectF(20, a.y() + 40, b.x() - 110, 24), Qt.AlignCenter, msg)
        self._draw_face(p, dim)
        self._draw_goggles(p, dim)
        # target ring on the eyes while dragging
        if self._drag is not None and not self.locked:
            e = self._eyes()
            p.setPen(QPen(QColor(theme.RED), 1.5, Qt.DotLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(e.x() - 50, e.y() - 22, 100, 44), 10, 10)
        p.end()

    def _draw_face(self, p, dim):
        c = self._face_c()
        skin = QColor(214, 170, 136) if not dim else QColor(120, 104, 96)
        hair = QColor(46, 36, 32)
        # neck + shoulders
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.BG2))
        p.drawRoundedRect(QRectF(c.x() - 70, c.y() + 62, 140, 40), 20, 20)
        p.setBrush(skin.darker(110))
        p.drawRect(QRectF(c.x() - 16, c.y() + 44, 32, 26))
        # ears
        p.setBrush(skin.darker(106))
        p.drawEllipse(QRectF(c.x() - 52, c.y() - 12, 14, 26))
        p.drawEllipse(QRectF(c.x() + 38, c.y() - 12, 14, 26))
        # head
        p.setBrush(skin)
        p.drawEllipse(QRectF(c.x() - 44, c.y() - 58, 88, 112))
        # hair
        hp = QPainterPath()
        hp.moveTo(c.x() - 45, c.y() - 6)
        hp.cubicTo(c.x() - 52, c.y() - 70, c.x() + 52, c.y() - 74, c.x() + 45, c.y() - 6)
        hp.cubicTo(c.x() + 36, c.y() - 40, c.x() - 10, c.y() - 46, c.x() - 45, c.y() - 6)
        p.setBrush(hair if not dim else hair.lighter(140))
        p.drawPath(hp)
        # eyes (hidden behind the lenses once the goggles are on)
        e = self._eyes()
        for dx in (-17, 17):
            p.setBrush(QColor(240, 236, 230))
            p.drawEllipse(QRectF(e.x() + dx - 8, e.y() - 5, 16, 10))
            p.setBrush(QColor(40, 40, 46))
            p.drawEllipse(QRectF(e.x() + dx - 3.5, e.y() - 3.5, 7, 7))
        # nose + mouth
        p.setPen(QPen(skin.darker(135), 2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(c.x(), c.y() + 2), QPointF(c.x() - 4, c.y() + 18))
        p.drawLine(QPointF(c.x() - 4, c.y() + 18), QPointF(c.x() + 3, c.y() + 18))
        mouth = QPainterPath(QPointF(c.x() - 13, c.y() + 32))
        smile = 6 if self.t > 0.97 else 0
        mouth.quadTo(QPointF(c.x(), c.y() + 32 + smile), QPointF(c.x() + 13, c.y() + 32))
        p.setBrush(Qt.NoBrush)
        p.drawPath(mouth)

    def _draw_goggles(self, p, dim):
        g = self._goggle_pos()
        on = self.t > 0.97
        strap = QColor(30, 30, 34)
        # strap round the head once on
        if on:
            p.setPen(QPen(strap, 7, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(g.x() - 52, g.y()), QPointF(g.x() - 40, g.y()))
            p.drawLine(QPointF(g.x() + 40, g.y()), QPointF(g.x() + 52, g.y()))
        # frame
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(g.x() - 42, g.y() - 15, 84, 30), 12, 12)
        p.setPen(QPen(QColor(20, 20, 24), 2))
        p.setBrush(strap)
        p.drawPath(frame)
        # lenses
        lens = QColor(LENS) if not dim else QColor(120, 90, 70)
        for dx in (-18, 18):
            r = QRectF(g.x() + dx - 16, g.y() - 11, 32, 22)
            grad = QLinearGradient(r.topLeft(), r.bottomRight())
            c1 = QColor(lens)
            c1.setAlpha(235)
            c2 = QColor(lens.darker(140))
            c2.setAlpha(235)
            grad.setColorAt(0, c1)
            grad.setColorAt(1, c2)
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawRoundedRect(r, 9, 9)
            p.setBrush(QColor(255, 255, 255, 70))
            p.drawEllipse(QRectF(r.x() + 5, r.y() + 4, 9, 5))   # glint
        # bridge
        p.setBrush(QColor(20, 20, 24))
        p.drawRect(QRectF(g.x() - 3, g.y() - 6, 6, 8))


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
        self.c_lid = QCheckBox("The machine is closed (enclosure / lid shut), or the work area is clear")
        self.c_eyes = QCheckBox("Everyone in the room is wearing laser goggles rated for this laser")
        for c in (self.c_lid, self.c_eyes):
            c.setFocusPolicy(Qt.NoFocus)             # mouse only
            c.toggled.connect(self._checks)
            lay.addWidget(c)
        self.slider = GogglesSlider()
        self.slider.setEnabled(False)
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

    def _checks(self):
        ok = self.c_lid.isChecked() and self.c_eyes.isChecked()
        self.slider.setEnabled(ok)
        if not ok:
            self.slider.reset()

    def keyPressEvent(self, e):
        # no keyboard way to arm: Enter / Return / Space do nothing; Esc cancels (laser off)
        if e.key() == Qt.Key_Escape:
            self.reject()
            return
        e.accept()
