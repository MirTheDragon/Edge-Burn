"""Sliding side panels and edge handles."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QVariantAnimation, QEasingCurve, QPoint, QRect, QObject, QEvent
from PySide6.QtGui import QPainter, QColor, QPen, QFont, QKeyEvent
from PySide6.QtWidgets import QWidget, QSizePolicy, QDoubleSpinBox, QApplication

from . import theme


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

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.BG3 if self.hover else theme.BG1))
        p.setPen(QPen(QColor(theme.RED if self.hover else theme.RED_DARK), 1))
        x = 0 if self.panel.side == "left" else self.width() - 1
        p.drawLine(x, 0, x, self.height())
        open_ = self.panel.expanded
        left_arrow = (self.panel.side == "left") == open_
        f = QFont()
        f.setPointSize(9)
        p.setFont(f)
        p.setPen(QColor(theme.RED if self.hover else theme.TEXT_DIM))
        p.drawText(self.rect(), Qt.AlignCenter, "‹" if left_arrow else "›")


class DecimalKeyFix(QObject):
    """App-wide: in decimal number boxes, both '.' and ',' type the system's decimal separator.

    With Danish (and most European) number formats Qt expects '19,88', so the full stop on the main
    keyboard was silently dropped and 19.88 became 198."""

    def eventFilter(self, obj, ev):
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
