"""Short notification sounds (job done, error, connected, disconnected), like LaserGRBL's.

The tones are made here (no sound files shipped) and written once to ~/.edge_burn/sounds as WAV.
Windows plays them with the standard winsound module; elsewhere QSoundEffect if available, else a beep."""
from __future__ import annotations

import math
import os
import struct
import wave

from .model import CONFIG_DIR

SR = 22050
TONES = {                       # (frequency Hz, duration s) notes
    "done": [(660, 0.12), (880, 0.12), (1320, 0.22)],
    "error": [(440, 0.18), (330, 0.18), (220, 0.32)],
    "connect": [(880, 0.07), (1320, 0.09)],
    "disconnect": [(1320, 0.07), (880, 0.09)],
}
_effects = {}


def _wav(name: str) -> str:
    d = CONFIG_DIR / "sounds"
    d.mkdir(parents=True, exist_ok=True)
    fn = d / f"{name}.wav"
    if not fn.exists():
        frames = bytearray()
        for f, dur in TONES[name]:
            n = int(SR * dur)
            for i in range(n):
                env = min(1.0, i / (SR * 0.01)) * min(1.0, (n - i) / (SR * 0.03))
                v = 0.35 * env * (math.sin(2 * math.pi * f * i / SR) + 0.25 * math.sin(4 * math.pi * f * i / SR))
                frames += struct.pack("<h", int(max(-1, min(1, v)) * 32767))
        with wave.open(str(fn), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(bytes(frames))
    return str(fn)


def play(name: str, enabled: bool = True) -> str:
    """Play a notification; returns how it was played ('winsound', 'qt', 'beep', 'off')."""
    if not enabled or name not in TONES:
        return "off"
    try:
        path = _wav(name)
    except OSError:
        path = None
    if path and os.name == "nt":
        try:
            import winsound
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return "winsound"
        except Exception:
            pass
    if path:
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtMultimedia import QSoundEffect
            eff = _effects.get(name)
            if eff is None:
                eff = QSoundEffect()
                eff.setSource(QUrl.fromLocalFile(path))
                eff.setVolume(0.6)
                _effects[name] = eff
            eff.play()
            return "qt"
        except Exception:
            pass
    try:
        from PySide6.QtWidgets import QApplication
        QApplication.beep()
    except Exception:
        pass
    return "beep"
