"""Live cut preview bar: plays the compiled toolpath at 1×/5×/10×/20× so the cut order can be checked."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QElapsedTimer, Signal, QVariantAnimation, QEasingCurve
from PySide6.QtWidgets import QWidget, QHBoxLayout, QPushButton, QSlider, QLabel, QButtonGroup, QSizePolicy

from . import theme

SPEEDS = (1, 5, 10, 20)


def _fmt(t):
    t = max(0, t)
    return f"{int(t // 60):02d}:{t % 60:04.1f}"


class PreviewBar(QWidget):
    closed = Signal()

    def __init__(self, canvas, parent=None):
        super().__init__(parent)
        self.canvas = canvas
        self.names: list[str] = []
        self.T = 0.0
        self.t = 0.0
        self.speed = 5
        self.playing = False
        self.setObjectName("previewbar")
        theme.styled(self, lambda: f"QWidget#previewbar {{ background: {theme.BG1}; border-top: 1px solid {theme.RED}; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 10, 5)
        lay.setSpacing(6)
        tag = QLabel("CUT PREVIEW")
        theme.styled(tag, lambda: f"color: {theme.RED}; font-weight: bold; letter-spacing: 2px;")
        lay.addWidget(tag)
        self.play = QPushButton("▶")
        self.play.setFixedWidth(40)
        self.play.setToolTip("Play / pause (Space)")
        self.play.clicked.connect(self.toggle)
        lay.addWidget(self.play)
        rs = QPushButton("⏮")
        rs.setFixedWidth(34)
        rs.setToolTip("Back to start")
        rs.clicked.connect(lambda: self.seek(0))
        lay.addWidget(rs)
        self.grp = QButtonGroup(self)
        for sp in SPEEDS:
            b = QPushButton(f"{sp}×")
            b.setCheckable(True)
            b.setProperty("mini", True)
            b.setFixedWidth(48)
            b.setChecked(sp == self.speed)
            self.grp.addButton(b, sp)
            lay.addWidget(b)
        self.grp.idClicked.connect(self._speed)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 10000)
        self.slider.sliderMoved.connect(lambda v: self.seek(v / 10000 * self.T))
        self.slider.sliderPressed.connect(lambda: self._pause_for_drag(True))
        self.slider.sliderReleased.connect(lambda: self._pause_for_drag(False))
        lay.addWidget(self.slider, 1)
        self.time_lbl = QLabel("00:00.0 / 00:00.0")
        self.time_lbl.setStyleSheet("font-family: Consolas, monospace;")
        lay.addWidget(self.time_lbl)
        self.now_lbl = QLabel("")
        self.now_lbl.setTextFormat(Qt.RichText)
        self.now_lbl.setMinimumWidth(110)
        self.now_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        theme.styled(self.now_lbl, lambda: f"color: {theme.TEXT_DIM};")
        self.now_lbl.hide()          # shown on the canvas instead (the bar is too tight for it)
        lay.addWidget(self.now_lbl)
        x = QPushButton("✕")
        x.setFixedWidth(34)
        x.setToolTip("Close preview (Esc)")
        x.clicked.connect(self.closed.emit)
        lay.addWidget(x)
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._frame)
        self.clock = QElapsedTimer()
        self._was_playing = False
        # slide in/out
        self.full_h = 46
        self.setMaximumHeight(0)
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(220)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(lambda v: self.setMaximumHeight(int(v)))
        self.frame_times: list[float] = []

    def show_bar(self, on: bool):
        self.anim.stop()
        self.anim.setStartValue(self.maximumHeight())
        self.anim.setEndValue(self.full_h if on else 0)
        self.anim.start()

    def load(self, timeline, names, colors=None, styles=None):
        self.names = names
        self.colors = list(colors or [])
        self.T = timeline[-1][6] if timeline else 0.0
        self.canvas.sim_load(timeline, self.colors)
        # legend of the styles in this job, drawn on the canvas (top left) while previewing
        self.canvas.sim_legend = list(dict.fromkeys(zip(styles or [], self.colors)))
        self.seek(0)

    def _speed(self, sp):
        self.speed = sp
        self._label()

    def toggle(self):
        self.set_playing(not self.playing)

    def set_playing(self, on):
        if on and self.t >= self.T:
            self.seek(0)
        self.playing = on
        self.play.setText("❚❚" if on else "▶")
        if on:
            self.clock.start()
            self.timer.start()
        else:
            self.timer.stop()

    def _pause_for_drag(self, pressed):
        if pressed:
            self._was_playing = self.playing
            self.set_playing(False)
        elif self._was_playing:
            self.set_playing(True)

    def _frame(self):
        dt = self.clock.restart() / 1000.0
        self.frame_times.append(dt)
        self.seek(self.t + dt * self.speed)
        if self.t >= self.T:
            self.set_playing(False)

    def seek(self, t):
        self.t = max(0.0, min(self.T, t))
        self.canvas.sim_set_time(self.t)
        if not self.slider.isSliderDown():
            self.slider.blockSignals(True)
            self.slider.setValue(int(self.t / self.T * 10000) if self.T else 0)
            self.slider.blockSignals(False)
        self._label()

    on_segment = None          # callback(k): the timeline segment being cut, for the G-code stream view

    def _label(self):
        if self.on_segment and self.canvas.sim:
            self.on_segment(self.canvas.sim["k"])
        self.time_lbl.setText(f"{_fmt(self.t)} / {_fmt(self.T)}  ({self.speed}×)")
        si = self.canvas.sim["si"] if self.canvas.sim else -1
        if 0 <= si < len(self.names):
            c = self.colors[si] if si < len(self.colors) else theme.RED
            self.now_lbl.setText(f"<span style='color:{c}'>■</span> #{si + 1}  {self.names[si]}")
            self.canvas.sim_now = (f"▶ #{si + 1}  {self.names[si]}", c)
        else:
            self.now_lbl.setText("travel / done" if self.t > 0 else "")
            self.canvas.sim_now = (("travel" if self.t < self.T else "done") if self.t > 0 else "", theme.TEXT_DIM)

    def stop(self):
        self.set_playing(False)
        self.canvas.sim_stop()
