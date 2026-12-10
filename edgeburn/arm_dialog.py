"""The laser arming dialog: nothing that can switch the laser on is sent until you've confirmed here.

Confirming takes a deliberate mouse action: tick both checks, then drag the goggles onto the face. There is
no default button; Enter, Return and Space do nothing and Esc cancels (laser stays off).
"""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, QPointF, QRectF, QTimer, QVariantAnimation, QEasingCurve, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QFont, QLinearGradient, QRadialGradient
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
        return QPointF(self.width() - 120, 92)

    def _eyes(self):
        c = self._face_c()
        return QPointF(c.x(), c.y() - 7)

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
        return QRectF(p.x() - 46, p.y() - 16, 92, 32)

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
            p.drawEllipse(QRectF(e.x() - 52, e.y() - 24, 104, 48))
        p.end()

    def _draw_face(self, p, dim):
        """A plain front-on head: real proportions (eyes halfway down the head), jaw, ears, brows, lips."""
        c = self._face_c()
        x0, y0 = c.x(), c.y()
        skin = QColor(222, 178, 146) if not dim else QColor(128, 112, 104)
        shade = skin.darker(118)
        line = skin.darker(150)
        hair = QColor(52, 38, 30) if not dim else QColor(86, 78, 74)
        shirt = QColor(theme.BG3)

        def P(dx, dy):
            return QPointF(x0 + dx, y0 + dy)

        # shoulders + shirt
        sh = QPainterPath(P(-92, 100))
        sh.cubicTo(P(-88, 74), P(-56, 66), P(-26, 62))
        sh.lineTo(P(26, 62))
        sh.cubicTo(P(56, 66), P(88, 74), P(92, 100))
        sh.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(shirt)
        p.drawPath(sh)
        # neck, with the shadow under the jaw
        nk = QPainterPath(P(-21, 30))
        nk.cubicTo(P(-20, 48), P(-24, 60), P(-30, 66))
        nk.quadTo(P(0, 74), P(30, 66))
        nk.cubicTo(P(24, 60), P(20, 48), P(21, 30))
        nk.closeSubpath()
        p.setBrush(skin.darker(108))
        p.drawPath(nk)
        sd = QPainterPath(P(-21, 38))
        sd.quadTo(P(0, 62), P(21, 38))
        sd.lineTo(P(21, 30))
        sd.lineTo(P(-21, 30))
        sd.closeSubpath()
        p.setBrush(shade)
        p.drawPath(sd)
        # collar
        p.setPen(QPen(QColor(theme.LINE), 2))
        p.setBrush(Qt.NoBrush)
        col = QPainterPath(P(-30, 66))
        col.quadTo(P(0, 80), P(30, 66))
        p.drawPath(col)

        # ears (behind the head outline)
        for s in (-1, 1):
            ear = QPainterPath(P(s * 42, -14))
            ear.cubicTo(P(s * 54, -22), P(s * 58, -2), P(s * 52, 10))
            ear.cubicTo(P(s * 49, 18), P(s * 44, 20), P(s * 41, 14))
            ear.closeSubpath()
            p.setPen(QPen(line, 1.2))
            p.setBrush(skin.darker(104))
            p.drawPath(ear)
            inner = QPainterPath(P(s * 45, -9))
            inner.cubicTo(P(s * 52, -12), P(s * 53, 2), P(s * 48, 9))
            p.setPen(QPen(shade.darker(108), 1.4, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawPath(inner)

        # head outline: crown, temples, cheekbones, jaw angle, chin
        head = QPainterPath(P(0, -72))
        head.cubicTo(P(30, -72), P(46, -52), P(46, -22))                 # crown → temple
        head.cubicTo(P(46, -4), P(45, 10), P(41, 24))                    # cheekbone
        head.cubicTo(P(37, 38), P(26, 50), P(14, 56))                    # jaw
        head.cubicTo(P(7, 59), P(-7, 59), P(-14, 56))                    # chin
        head.cubicTo(P(-26, 50), P(-37, 38), P(-41, 24))
        head.cubicTo(P(-45, 10), P(-46, -4), P(-46, -22))
        head.cubicTo(P(-46, -52), P(-30, -72), P(0, -72))
        g = QRadialGradient(P(-8, -10), 70)
        g.setColorAt(0, skin.lighter(106))
        g.setColorAt(0.7, skin)
        g.setColorAt(1, shade)
        p.setPen(QPen(line, 1.4))
        p.setBrush(g)
        p.drawPath(head)

        # hair: covers the crown, hairline across the forehead, sideburns down to the ears
        hp = QPainterPath(P(-47, -14))
        hp.cubicTo(P(-50, -62), P(-26, -80), P(2, -79))
        hp.cubicTo(P(32, -79), P(52, -60), P(47, -14))
        hp.lineTo(P(43, -16))
        hp.cubicTo(P(43, -34), P(36, -44), P(24, -46))
        hp.cubicTo(P(10, -42), P(-6, -50), P(-22, -46))
        hp.cubicTo(P(-36, -44), P(-43, -32), P(-43, -16))
        hp.closeSubpath()
        p.setPen(Qt.NoPen)
        p.setBrush(hair)
        p.drawPath(hp)

        # eyebrows
        p.setPen(QPen(hair, 3.2, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        for s in (-1, 1):
            br = QPainterPath(P(s * 9, -19))
            br.cubicTo(P(s * 16, -24), P(s * 26, -24), P(s * 31, -19))
            p.drawPath(br)

        # eyes: almond shape, iris, pupil, upper lid line
        e = self._eyes()
        for s in (-1, 1):
            ex = e.x() + s * 20
            ey = e.y()
            alm = QPainterPath(QPointF(ex - 10, ey))
            alm.cubicTo(QPointF(ex - 5, ey - 7), QPointF(ex + 5, ey - 7), QPointF(ex + 10, ey))
            alm.cubicTo(QPointF(ex + 5, ey + 5), QPointF(ex - 5, ey + 5), QPointF(ex - 10, ey))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(244, 240, 234))
            p.drawPath(alm)
            p.save()
            p.setClipPath(alm)
            p.setBrush(QColor(92, 64, 42) if not dim else QColor(90, 86, 84))
            p.drawEllipse(QPointF(ex, ey - 0.5), 4.6, 4.6)
            p.setBrush(QColor(18, 16, 16))
            p.drawEllipse(QPointF(ex, ey - 0.5), 2.0, 2.0)
            p.setBrush(QColor(255, 255, 255, 200))
            p.drawEllipse(QPointF(ex + 1.6, ey - 2.0), 1.0, 1.0)
            p.restore()
            lid = QPainterPath(QPointF(ex - 11, ey + 0.5))
            lid.cubicTo(QPointF(ex - 5, ey - 7.5), QPointF(ex + 5, ey - 7.5), QPointF(ex + 11, ey + 0.5))
            p.setPen(QPen(line.darker(130), 1.6, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawPath(lid)
            crease = QPainterPath(QPointF(ex - 8, ey - 6))
            crease.quadTo(QPointF(ex, ey - 11), QPointF(ex + 8, ey - 6))
            p.setPen(QPen(shade, 1.0))
            p.drawPath(crease)

        # nose: bridge shadow, tip, nostrils
        p.setPen(QPen(shade, 1.4, Qt.SolidLine, Qt.RoundCap))
        bridge = QPainterPath(P(-5, -6))
        bridge.cubicTo(P(-6, 4), P(-8, 10), P(-9, 16))
        p.drawPath(bridge)
        p.setPen(QPen(line, 1.6, Qt.SolidLine, Qt.RoundCap))
        tip = QPainterPath(P(-10, 17))
        tip.cubicTo(P(-8, 22), P(-4, 20), P(0, 22))
        tip.cubicTo(P(4, 20), P(8, 22), P(10, 17))
        p.drawPath(tip)

        # lips; he smiles once the goggles are on
        smile = 3.5 if self.t > 0.97 else 0.0
        upper = QPainterPath(P(-14, 34 - smile))
        upper.cubicTo(P(-8, 30), P(-3, 30), P(0, 31.5))
        upper.cubicTo(P(3, 30), P(8, 30), P(14, 34 - smile))
        upper.cubicTo(P(6, 35), P(-6, 35), P(-14, 34 - smile))
        lower = QPainterPath(P(-14, 34 - smile))
        lower.cubicTo(P(-6, 35 + smile * 0.6), P(6, 35 + smile * 0.6), P(14, 34 - smile))
        lower.cubicTo(P(8, 41), P(-8, 41), P(-14, 34 - smile))
        lip = QColor(184, 116, 104) if not dim else QColor(120, 100, 96)
        p.setPen(Qt.NoPen)
        p.setBrush(lip.darker(112))
        p.drawPath(upper)
        p.setBrush(lip)
        p.drawPath(lower)
        p.setPen(QPen(lip.darker(150), 1.2, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        mid = QPainterPath(P(-14, 34 - smile))
        mid.cubicTo(P(-6, 35 + smile * 0.6), P(6, 35 + smile * 0.6), P(14, 34 - smile))
        p.drawPath(mid)
        # chin shadow
        p.setPen(QPen(shade, 1.2, Qt.SolidLine, Qt.RoundCap))
        ch = QPainterPath(P(-6, 47))
        ch.quadTo(P(0, 49), P(6, 47))
        p.drawPath(ch)

    def _draw_goggles(self, p, dim):
        """Safety goggles with oval orange lenses in one wrap-round frame."""
        g = self._goggle_pos()
        on = self.t > 0.97
        frame_c = QColor(26, 26, 30)
        # strap round the head once on
        if on:
            p.setPen(QPen(frame_c, 6, Qt.SolidLine, Qt.FlatCap))
            p.drawLine(QPointF(g.x() - 48, g.y() - 1), QPointF(g.x() - 44, g.y()))
            p.drawLine(QPointF(g.x() + 44, g.y()), QPointF(g.x() + 48, g.y() - 1))
        else:
            p.setPen(QPen(frame_c, 4, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            strap = QPainterPath(QPointF(g.x() - 44, g.y()))
            strap.cubicTo(QPointF(g.x() - 50, g.y() + 22), QPointF(g.x() + 50, g.y() + 22), QPointF(g.x() + 44, g.y()))
            p.drawPath(strap)
        # frame: two ovals joined by a bridge
        frame = QPainterPath()
        for s in (-1, 1):
            frame.addEllipse(QPointF(g.x() + s * 21, g.y()), 24, 14.5)
        frame.addRoundedRect(QRectF(g.x() - 8, g.y() - 7, 16, 7), 3, 3)
        frame = frame.simplified()
        p.setPen(QPen(QColor(96, 96, 106) if not dim else QColor(70, 70, 76), 1.4))
        p.setBrush(frame_c)
        p.drawPath(frame)
        # lenses
        lens = QColor(LENS) if not dim else QColor(120, 90, 70)
        for s in (-1, 1):
            cx = g.x() + s * 21
            r = QRectF(cx - 20.5, g.y() - 11, 41, 22)
            grad = QLinearGradient(r.topLeft(), r.bottomRight())
            c1 = QColor(lens.lighter(112))
            c1.setAlpha(230)
            c2 = QColor(lens.darker(150))
            c2.setAlpha(240)
            grad.setColorAt(0, c1)
            grad.setColorAt(1, c2)
            p.setPen(Qt.NoPen)
            p.setBrush(grad)
            p.drawEllipse(r)
            p.setBrush(QColor(255, 255, 255, 80))                       # glint
            p.drawEllipse(QRectF(cx - 13, g.y() - 7.5, 12, 4))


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
