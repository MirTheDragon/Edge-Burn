"""Numpad jog mode.

Ctrl+5      toggle numpad jog on/off (works with NumLock on or off)
1–9         tap = jog one step in that direction, hold = move continuously until released
5           tap = start homing ($H); tap again while homing = stop homing
+ / −       jog speed up / down
* and /     step size up / down
While jog mode is on, numpad keys never reach text fields.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QEvent, Qt, QTimer, Signal

from .protocol import RT_JOG_CANCEL

DIRS_NUM = {Qt.Key_1: (-1, -1), Qt.Key_2: (0, -1), Qt.Key_3: (1, -1), Qt.Key_4: (-1, 0), Qt.Key_6: (1, 0),
            Qt.Key_7: (-1, 1), Qt.Key_8: (0, 1), Qt.Key_9: (1, 1)}
DIRS_NAV = {Qt.Key_End: (-1, -1), Qt.Key_Down: (0, -1), Qt.Key_PageDown: (1, -1), Qt.Key_Left: (-1, 0),
            Qt.Key_Right: (1, 0), Qt.Key_Home: (-1, 1), Qt.Key_Up: (0, 1), Qt.Key_PageUp: (1, 1)}
FIVE = (Qt.Key_5, Qt.Key_Clear)
SPEEDS = [100, 250, 500, 1000, 1500, 2000, 3000, 4000, 6000]
HOLD_MS = 280          # press longer than this = continuous move
CHUNK_S = 0.12         # continuous jog is sent as short chunks, ~this long each


class NumpadJog(QObject):
    changed = Signal()

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.enabled = False
        self.key = None
        self.dir = (0, 0)
        self.continuous = False
        self.hold_timer = QTimer(self, singleShot=True, interval=HOLD_MS)
        self.hold_timer.timeout.connect(self._start_continuous)
        self.chunk_timer = QTimer(self, interval=int(CHUNK_S * 1000))
        self.chunk_timer.timeout.connect(self._send_chunk)

    # ---------------------------------------------------------------- helpers
    @property
    def grbl(self):
        return self.win.grbl

    def _feed(self):
        return self.win.jog_feed.value()

    def _step(self):
        return self.win.steps[self.win.jog_step.value()]

    def _can_move(self):
        return self.grbl.is_open() and not self.grbl.job_running and self.grbl.st.job_state != "fault"

    def toggle(self):
        self.enabled = not self.enabled
        self._stop_motion()
        self.win.log(f"numpad jog {'ON — 1-9 move, 5 home, +/- speed, * / step' if self.enabled else 'OFF'}",
                     "info")
        self.changed.emit()

    # ---------------------------------------------------------------- event filter
    def eventFilter(self, obj, ev):
        try:
            return self._filter(obj, ev)
        except RuntimeError:                     # window already destroyed: never block input
            return False

    def _filter(self, obj, ev):
        t = ev.type()
        if t not in (QEvent.KeyPress, QEvent.KeyRelease, QEvent.ShortcutOverride):
            return False
        k = ev.key()
        keypad = bool(ev.modifiers() & Qt.KeypadModifier)
        ctrl = bool(ev.modifiers() & Qt.ControlModifier)
        if k in FIVE and ctrl:
            if t == QEvent.KeyPress and not ev.isAutoRepeat():
                self.toggle()
            return True
        if not self.enabled or not keypad:
            return False
        if t == QEvent.ShortcutOverride:
            ev.accept()              # claim the key so window shortcuts / text fields don't get it
            return True
        press = t == QEvent.KeyPress
        if ev.isAutoRepeat():
            return True
        if k in DIRS_NUM or k in DIRS_NAV:
            d = DIRS_NUM.get(k) or DIRS_NAV.get(k)
            if press:
                self._press(k, d)
            elif k == self.key:
                self._release()
            return True
        if k in FIVE:
            if press:
                self._five()
            return True
        if k == Qt.Key_Plus and press:
            self._speed(+1)
            return True
        if k == Qt.Key_Minus and press:
            self._speed(-1)
            return True
        if k == Qt.Key_Asterisk and press:
            s = self.win.jog_step
            s.setValue(min(s.maximum(), s.value() + 1))
            self.changed.emit()
            return True
        if k == Qt.Key_Slash and press:
            s = self.win.jog_step
            s.setValue(max(s.minimum(), s.value() - 1))
            self.changed.emit()
            return True
        return True                  # swallow any other keypad key while jog mode is on

    # ---------------------------------------------------------------- actions
    def _press(self, k, d):
        if not self._can_move():
            return
        self._stop_motion()
        self.key, self.dir = k, d
        self.hold_timer.start()

    def _release(self):
        if self.hold_timer.isActive():          # short tap → one step
            self.hold_timer.stop()
            self._jog(self._step())
        elif self.continuous:
            self.grbl.realtime(RT_JOG_CANCEL)    # stop now and drop queued jog chunks
        self.chunk_timer.stop()
        self.continuous = False
        self.key = None

    def _start_continuous(self):
        if self.key is None or not self._can_move():
            return
        self.continuous = True
        self._send_chunk()
        self._send_chunk()                       # keep one chunk queued so motion is smooth
        self.chunk_timer.start()

    def _send_chunk(self):
        if not self.continuous:
            return
        if len(self.grbl.st.inflight) > 2:      # don't pile up more than a couple of chunks
            return
        self._jog(self._feed() / 60.0 * CHUNK_S)

    def _jog(self, dist):
        dx, dy = self.dir
        if dx and dy:
            dist /= 2 ** 0.5
        parts = []
        if dx:
            parts.append(f"X{dx * dist:.3f}")
        if dy:
            parts.append(f"Y{dy * dist:.3f}")
        self.grbl.send(f"$J=G91 G21 {' '.join(parts)} F{self._feed()}")

    def _stop_motion(self):
        if self.continuous:
            self.grbl.realtime(RT_JOG_CANCEL)
        self.hold_timer.stop()
        self.chunk_timer.stop()
        self.continuous = False
        self.key = None

    def _five(self):
        if not self.grbl.is_open() or self.grbl.job_running:
            return
        if self.grbl.homing:
            self.grbl.stop_homing()
            self.win.log("homing stopped (controller now in alarm — home again or Unlock)", "err")
        else:
            self.grbl.home()
            self.win.log("homing…  (tap 5 again to stop)", "info")
        self.changed.emit()

    def _speed(self, d):
        f = self._feed()
        i = min(range(len(SPEEDS)), key=lambda k: abs(SPEEDS[k] - f))
        i = max(0, min(len(SPEEDS) - 1, i + d))
        self.win.jog_feed.setValue(SPEEDS[i])
        self.changed.emit()
