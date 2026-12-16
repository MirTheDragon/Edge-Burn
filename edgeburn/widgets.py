"""Sliding side panels and edge handles."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QVariantAnimation, QEasingCurve, QPoint, QPointF, QRect, QRectF, QObject, QEvent
from PySide6.QtGui import QPainter, QColor, QPen, QFont, QKeyEvent, QLinearGradient
from PySide6.QtWidgets import QWidget, QSizePolicy, QDoubleSpinBox, QApplication

from . import theme
from .paintguard import guard


class SlidePanel(QWidget):
    """Holds a fixed-width content widget and animates its own width between 0 and the content width.
    The content keeps its size while sliding (it is clipped, not squeezed), so nothing reflows mid-animation."""
    toggled = Signal(bool)
    widthChanged = Signal(int)

    def __init__(self, content: QWidget, width: int, side: str = "left", parent=None):
        super().__init__(parent)
        self.side = side
        self.content = content
        self.content.setParent(self)
        self.full = width
        self.expanded = True
        self.setFixedWidth(width)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(240)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(lambda v: self._set_w(int(v)))
        self.anim.finished.connect(self._done)

    def _set_w(self, w):
        self.setFixedWidth(max(0, w))
        self._place()
        self.widthChanged.emit(w)

    def _place(self):
        x = self.width() - self.full if self.side == "left" else 0
        self.content.setGeometry(QRect(x, 0, self.full, self.height()))

    def resizeEvent(self, e):
        self._place()
        super().resizeEvent(e)

    def _done(self):
        self.content.setVisible(self.expanded)
        self.toggled.emit(self.expanded)

    def set_expanded(self, on: bool, animate: bool = True):
        if on == self.expanded and self.anim.state() != QVariantAnimation.Running:
            return
        self.expanded = on
        self.content.setVisible(True)
        self.anim.stop()
        if not animate:
            self._set_w(self.full if on else 0)
            self._done()
            return
        self.anim.setStartValue(self.width())
        self.anim.setEndValue(self.full if on else 0)
        self.anim.start()

    def toggle(self):
        self.set_expanded(not self.expanded)

    def set_full_width(self, w: int):
        w = max(260, min(900, w))
        self.full = w
        if self.expanded and self.anim.state() != QVariantAnimation.Running:
            self._set_w(w)


class EdgeHandle(QWidget):
    """Thin strip beside a panel: click to slide the panel in/out, drag to resize it."""

    def __init__(self, panel: SlidePanel, parent=None):
        super().__init__(parent)
        self.panel = panel
        self.setFixedWidth(12)
        self.setCursor(Qt.SplitHCursor)
        self.setToolTip("Click: show/hide panel · drag: resize")
        self._press = None
        self._w0 = 0
        self._drag = False
        self.hover = False
        panel.widthChanged.connect(lambda _: self.update())

    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def mousePressEvent(self, e):
        self._press = e.globalPosition().toPoint()
        self._w0 = self.panel.full
        self._drag = False

    def mouseMoveEvent(self, e):
        if self._press is None or not self.panel.expanded:
            return
        dx = e.globalPosition().toPoint().x() - self._press.x()
        if abs(dx) > 3:
            self._drag = True
        if self._drag:
            self.panel.set_full_width(self._w0 + (dx if self.panel.side == "left" else -dx))

    def mouseReleaseEvent(self, e):
        if self._press is not None and not self._drag:
            self.panel.toggle()
        self._press = None
        self._drag = False

    @guard
    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.BG3 if self.hover else theme.BG1))
        p.setPen(QPen(QColor(theme.SEL if self.hover else theme.SEL_DARK), 1))
        x = 0 if self.panel.side == "left" else self.width() - 1
        p.drawLine(x, 0, x, self.height())
        open_ = self.panel.expanded
        left_arrow = (self.panel.side == "left") == open_
        f = QFont()
        f.setPointSize(9)
        p.setFont(f)
        p.setPen(QColor(theme.SEL if self.hover else theme.TEXT_DIM))
        p.drawText(self.rect(), Qt.AlignCenter, "‹" if left_arrow else "›")


class DecimalKeyFix(QObject):
    """App-wide: in decimal number boxes, both '.' and ',' type the system's decimal separator.

    With Danish (and most European) number formats Qt expects '19,88', so the full stop on the main
    keyboard was silently dropped and 19.88 became 198."""

    def eventFilter(self, obj, ev):
        try:
            return self._filter(obj, ev)
        except RuntimeError:                     # a widget mid-destruction: let Qt handle the event
            return False

    def _filter(self, obj, ev):
        if ev.type() == QEvent.KeyPress and ev.text() in (".", ",") and \
                not ev.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            box = obj if isinstance(obj, QDoubleSpinBox) else obj.parent() if isinstance(obj.parent(), QDoubleSpinBox) else None
            if box is not None:
                dp = box.locale().decimalPoint()
                if ev.text() != dp:
                    fixed = QKeyEvent(QEvent.KeyPress, Qt.Key_Comma if dp == "," else Qt.Key_Period,
                                      ev.modifiers(), dp)
                    QApplication.sendEvent(obj, fixed)
                    return True
        return False


# ---------------------------------------------------------------- theme switch + preview
class ThemePreview(QWidget):
    """Hover card: both themes drawn as miniature Edge Burn windows, the active one marked."""
    W, H = 236, 150

    def __init__(self, parent=None):
        super().__init__(parent, Qt.ToolTip | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(self.W * 2 + 36, self.H + 58)
        self.active = "night"

    @guard
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = theme.PALETTES[theme.NAME]
        p.setPen(QPen(QColor(pal["LINE"]), 1))
        p.setBrush(QColor(pal["BG2"]))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 6, 6)
        for i, name in enumerate(("night", "studio")):
            x = 12 + i * (self.W + 12)
            self._mini(p, QRectF(x, 12, self.W, self.H), theme.PALETTES[name], name == self.active)
            pp = theme.PALETTES[name]
            f = QFont(self.font())
            f.setPointSizeF(9)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(pp["RED"]))
            p.drawText(QRectF(x, self.H + 16, self.W, 16), Qt.AlignLeft, pp["LABEL"].upper()
                       + ("   ● current" if name == self.active else ""))
            f.setBold(False)
            f.setPointSizeF(8)
            p.setFont(f)
            p.setPen(QColor(pal["TEXT_DIM"]))
            p.drawText(QRectF(x, self.H + 32, self.W, 16), Qt.AlignLeft, pp["BLURB"])

    @staticmethod
    def _mini(p, r, c, active):
        """A tiny Edge Burn window in palette c."""
        p.save()
        p.setClipRect(r)
        p.fillRect(r, QColor(c["BG1"]))
        x, y, w, h = r.x(), r.y(), r.width(), r.height()
        # menu bar + title
        p.fillRect(QRectF(x, y, w, 10), QColor(c["BG0"]))
        p.fillRect(QRectF(x + w - 52, y + 3, 44, 4), QColor(c["RED"]))
        # left panel: tabs, file cards, buttons
        lp = QRectF(x + 4, y + 14, 62, h - 18)
        p.fillRect(lp, QColor(c["BG2"]))
        for i in range(3):
            p.fillRect(QRectF(lp.x() + 2 + i * 20, lp.y() + 2, 18, 5),
                       QColor(c["TAB"] if i == 0 else c["BG3"]))
        for i in range(2):
            for j in range(2):
                p.fillRect(QRectF(lp.x() + 3 + j * 29, lp.y() + 11 + i * 24, 27, 21), QColor(c["BG0"]))
                p.setPen(QPen(QColor(c["RED"]), 1))
                p.drawRect(QRectF(lp.x() + 8 + j * 29, lp.y() + 15 + i * 24, 14, 9))
        for i, k in enumerate(("RED", "OK", "HOLD")):
            p.setPen(QPen(QColor(c[k]), 1))
            p.setBrush(QColor(c["BG1"]))
            p.drawRoundedRect(QRectF(lp.x() + 3, lp.y() + 62 + i * 11, 56, 8), 2, 2)
        # canvas: bed, grid, shapes, rulers
        cv = QRectF(x + 70, y + 14, w - 74 - 44, h - 18)
        p.fillRect(cv, QColor(c["BG0"]))
        bed = cv.adjusted(10, 6, -6, -12)
        p.fillRect(bed, QColor(c["BED_FILL"]))
        p.setPen(QPen(QColor(c["GRID_MAJOR"]), 1))
        for i in range(1, 6):
            gx = bed.x() + bed.width() * i / 6
            p.drawLine(QPointF(gx, bed.top()), QPointF(gx, bed.bottom()))
        for i in range(1, 4):
            gy = bed.y() + bed.height() * i / 4
            p.drawLine(QPointF(bed.left(), gy), QPointF(bed.right(), gy))
        p.setPen(QPen(QColor(c["BED_EDGE"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(bed)
        p.setPen(QPen(QColor(c["JOBBOX"]), 1, Qt.DashLine))
        p.drawRect(bed.adjusted(8, 10, -10, -16))
        for col, rr in (("#e3122b", QRectF(bed.x() + 12, bed.y() + 14, 26, 18)),
                        ("#ff6a1a", QRectF(bed.x() + 44, bed.y() + 12, 22, 22)),
                        ("#f2f2f5", QRectF(bed.x() + 16, bed.y() + 40, 40, 6))):
            p.setPen(QPen(QColor(col), 1.2))
            p.drawRoundedRect(rr, 3, 3)
        p.setPen(QPen(QColor(c["TRAVEL"]), 1, Qt.DotLine))
        p.drawLine(QPointF(bed.x() + 38, bed.y() + 23), QPointF(bed.x() + 44, bed.y() + 23))
        p.setPen(QColor(c["RULER_TEXT"]))
        f = QFont(p.font())
        f.setPointSizeF(5)
        p.setFont(f)
        for i in range(4):
            p.drawText(QRectF(cv.x() + 12 + i * 22, cv.bottom() - 10, 20, 8), Qt.AlignCenter, str(i * 50))
        # layers panel
        rp = QRectF(x + w - 42, y + 14, 38, h - 18)
        p.fillRect(rp, QColor(c["BG2"]))
        for i, k in enumerate(("TEXT", "RED", "TEXT_DIM", "NUM", "STR", "TEXT")):
            p.fillRect(QRectF(rp.x() + 3 + (4 if i % 3 else 0), rp.y() + 4 + i * 9, 24, 4), QColor(c[k]))
        p.restore()
        p.setPen(QPen(QColor(c["RED"] if active else c["LINE"]), 2 if active else 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), 4, 4)


class ThemeSwitch(QWidget):
    """Slide switch: NIGHT (red, low blue light) ⇄ STUDIO (multicolour). Hover shows both."""
    changed = Signal(str)

    def __init__(self, name="night", parent=None):
        super().__init__(parent)
        self.setFixedHeight(24)
        self.setMinimumWidth(150)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("")
        self.name = name
        self.pos_t = 1.0 if name == "studio" else 0.0
        self.anim = QVariantAnimation(self, duration=220, easingCurve=QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self._set_t)
        self.preview = ThemePreview()
        self._press_x = None

    def _set_t(self, v):
        self.pos_t = float(v)
        self.update()

    def set_name(self, name, emit=True):
        if name == self.name:
            return
        self.name = name
        self.anim.stop()
        self.anim.setStartValue(self.pos_t)
        self.anim.setEndValue(1.0 if name == "studio" else 0.0)
        self.anim.start()
        self.preview.active = name
        self.preview.update()
        if emit:
            self.changed.emit(name)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press_x = e.position().x()

    def mouseReleaseEvent(self, e):
        if self._press_x is None:
            return
        dx = e.position().x() - self._press_x
        self._press_x = None
        if abs(dx) > 8:                                     # dragged the knob
            self.set_name("studio" if dx > 0 else "night")
        else:                                               # clicked
            self.set_name("night" if self.name == "studio" else "studio")

    def enterEvent(self, e):
        self.preview.active = self.name
        g = self.mapToGlobal(QPoint(0, 0))
        self.preview.move(g.x(), g.y() - self.preview.height() - 6)
        self.preview.show()
        self.preview.raise_()

    def leaveEvent(self, e):
        self.preview.hide()

    def hideEvent(self, e):
        self.preview.hide()

    @guard
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(theme.LINE), 1))
        p.setBrush(QColor(theme.BG2))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        half = r.width() / 2
        knob = QRectF(r.x() + 2 + (half - 2) * self.pos_t, r.y() + 2, half - 2, r.height() - 4)
        if self.pos_t > 0.5:
            g = QLinearGradient(knob.topLeft(), knob.topRight())
            for i, k in enumerate(("RED", "WARN", "STR", "OK", "INFO", "NUM")):
                g.setColorAt(i / 5, QColor(theme.PALETTES["studio"][k]))
            p.setBrush(g)
        else:
            p.setBrush(QColor(theme.PALETTES["night"]["RED_DARK"]))
        p.setPen(QPen(QColor(theme.RED), 1))
        p.drawRoundedRect(knob, knob.height() / 2, knob.height() / 2)
        f = QFont(self.font())
        f.setPointSizeF(7.5)
        f.setBold(True)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.2)
        p.setFont(f)
        for i, (label, on) in enumerate((("NIGHT", self.pos_t <= 0.5), ("STUDIO", self.pos_t > 0.5))):
            p.setPen(QColor("#101010") if (on and i == 1) else QColor(theme.WHITE) if on else QColor(theme.TEXT_DIM))
            p.drawText(QRectF(r.x() + i * half, r.y(), half, r.height()), Qt.AlignCenter, label)
