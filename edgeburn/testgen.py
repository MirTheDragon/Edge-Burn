"""Test plates, like LaserGRBL's generators: power vs speed, cutting test, shake test.

Each returns G-code text (absolute mm, M4 dynamic power). Edge Burn opens it like any G-code file, so it
gets the cut preview, the bed check and the laser-on prompt before anything burns. Labels are drawn in a
small single-stroke font at a low "text" power so they mark without cutting.
"""
from __future__ import annotations

# single-stroke glyphs on a 4 × 6 grid (x right, y up); each glyph = list of polylines
_G = {
    "0": [[(0, 0), (4, 0), (4, 6), (0, 6), (0, 0)], [(0, 0), (4, 6)]],
    "1": [[(1, 5), (2, 6), (2, 0)], [(1, 0), (3, 0)]],
    "2": [[(0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (0, 0), (4, 0)]],
    "3": [[(0, 6), (4, 6), (2, 3.5), (4, 2.5), (4, 1), (3, 0), (0, 0)]],
    "4": [[(3, 0), (3, 6), (0, 2), (4, 2)]],
    "5": [[(4, 6), (0, 6), (0, 3.5), (3, 3.5), (4, 2.5), (4, 1), (3, 0), (0, 0)]],
    "6": [[(4, 6), (1, 6), (0, 5), (0, 0), (4, 0), (4, 3), (0, 3)]],
    "7": [[(0, 6), (4, 6), (1, 0)]],
    "8": [[(0, 0), (4, 0), (4, 3), (0, 3), (0, 0)], [(0.5, 3), (0.5, 6), (3.5, 6), (3.5, 3)]],
    "9": [[(4, 3), (0, 3), (0, 6), (4, 6), (4, 1), (3, 0), (0, 0)]],
    "A": [[(0, 0), (0, 4), (2, 6), (4, 4), (4, 0)], [(0, 3), (4, 3)]],
    "B": [[(0, 0), (0, 6), (3, 6), (4, 5), (3, 3), (0, 3)], [(3, 3), (4, 2), (4, 1), (3, 0), (0, 0)]],
    "C": [[(4, 6), (0, 6), (0, 0), (4, 0)]],
    "D": [[(0, 0), (0, 6), (3, 6), (4, 5), (4, 1), (3, 0), (0, 0)]],
    "E": [[(4, 6), (0, 6), (0, 0), (4, 0)], [(0, 3), (3, 3)]],
    "F": [[(4, 6), (0, 6), (0, 0)], [(0, 3), (3, 3)]],
    "G": [[(4, 6), (0, 6), (0, 0), (4, 0), (4, 3), (2, 3)]],
    "H": [[(0, 0), (0, 6)], [(4, 0), (4, 6)], [(0, 3), (4, 3)]],
    "I": [[(1, 6), (3, 6)], [(2, 6), (2, 0)], [(1, 0), (3, 0)]],
    "J": [[(4, 6), (4, 1), (3, 0), (1, 0), (0, 1)]],
    "K": [[(0, 0), (0, 6)], [(4, 6), (0, 2.5)], [(1.5, 3.5), (4, 0)]],
    "L": [[(0, 6), (0, 0), (4, 0)]],
    "M": [[(0, 0), (0, 6), (2, 3), (4, 6), (4, 0)]],
    "N": [[(0, 0), (0, 6), (4, 0), (4, 6)]],
    "O": [[(0, 0), (4, 0), (4, 6), (0, 6), (0, 0)]],
    "P": [[(0, 0), (0, 6), (4, 6), (4, 3), (0, 3)]],
    "Q": [[(0, 0), (4, 0), (4, 6), (0, 6), (0, 0)], [(2.5, 1.5), (4.5, -0.5)]],
    "R": [[(0, 0), (0, 6), (4, 6), (4, 3), (0, 3), (4, 0)]],
    "S": [[(4, 6), (0, 6), (0, 3), (4, 3), (4, 0), (0, 0)]],
    "T": [[(0, 6), (4, 6)], [(2, 6), (2, 0)]],
    "U": [[(0, 6), (0, 0), (4, 0), (4, 6)]],
    "V": [[(0, 6), (2, 0), (4, 6)]],
    "W": [[(0, 6), (1, 0), (2, 4), (3, 0), (4, 6)]],
    "X": [[(0, 0), (4, 6)], [(0, 6), (4, 0)]],
    "Y": [[(0, 6), (2, 3), (4, 6)], [(2, 3), (2, 0)]],
    "Z": [[(0, 6), (4, 6), (0, 0), (4, 0)]],
    "%": [[(0, 0), (4, 6)], [(0, 6), (1, 6), (1, 5), (0, 5), (0, 6)], [(3, 1), (4, 1), (4, 0), (3, 0), (3, 1)]],
    ".": [[(1.5, 0), (2.5, 0), (2.5, 1), (1.5, 1), (1.5, 0)]],
    "-": [[(0.5, 3), (3.5, 3)]],
    "/": [[(0, 0), (4, 6)]],
    "×": [[(0.5, 1), (3.5, 4)], [(0.5, 4), (3.5, 1)]],
    ":": [[(2, 1), (2, 1.6)], [(2, 4), (2, 4.6)]],
    "=": [[(0.5, 2), (3.5, 2)], [(0.5, 4), (3.5, 4)]],
    "(": [[(3, 6), (2, 5), (2, 1), (3, 0)]],
    ")": [[(1, 6), (2, 5), (2, 1), (1, 0)]],
    " ": [],
}


def text_strokes(text: str, x: float, y: float, h: float = 3.0, anchor: str = "left") -> list[list[tuple]]:
    """Polylines for text with its baseline at y. anchor: left / center / right."""
    sc = h / 6.0
    adv = 5.5 * sc
    width = max(len(text) * adv - 1.5 * sc, 0)
    if anchor == "center":
        x -= width / 2
    elif anchor == "right":
        x -= width
    out = []
    for i, ch in enumerate(text.upper()):
        for pl in _G.get(ch, _G["-"] if ch.strip() else []):
            out.append([(x + i * adv + px * sc, y + py * sc) for px, py in pl])
    return out


def _f(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


class _G1:
    """Small G-code writer: travel with the laser dark, burn with M4 at a given S/F."""

    def __init__(self, s_max: float):
        self.s_max = s_max
        self.L = ["G21 G90", "M5", "M4 S0"]
        self.pos = None

    def s(self, pct: float) -> str:
        return _f(max(0.0, min(100.0, pct)) / 100.0 * self.s_max)

    def travel(self, x, y):
        if self.pos != (x, y):
            self.L.append(f"G0 X{_f(x)} Y{_f(y)}")
            self.pos = (x, y)

    def poly(self, pts, pct, feed):
        if len(pts) < 2:
            return
        self.travel(*pts[0])
        self.L.append(f"G1 X{_f(pts[1][0])} Y{_f(pts[1][1])} S{self.s(pct)} F{_f(feed)}")
        for x, y in pts[2:]:
            self.L.append(f"G1 X{_f(x)} Y{_f(y)}")
        self.pos = tuple(pts[-1])
        self.L.append("S0")

    def text(self, t, x, y, h, pct, feed, anchor="left"):
        for pl in text_strokes(t, x, y, h, anchor):
            self.poly(pl, pct, feed)

    def done(self, title):
        self.L += ["M5", "G0 X0 Y0"]
        return f"; {title}\n" + "\n".join(self.L) + "\n"


def _steps(a, b, n):
    return [a] if n <= 1 else [a + (b - a) * k / (n - 1) for k in range(n)]


def power_vs_speed(s_max: float, p_min=10.0, p_max=100.0, p_cols=8, f_min=500.0, f_max=3000.0, f_rows=5,
                   cell=8.0, gap=2.0, mode="fill", lines_per_mm=6.0, text_power=15.0, text_speed=1500.0,
                   ox=10.0, oy=10.0, title="") -> str:
    """Grid of squares: power across, speed up. mode "fill" engraves each square (bidirectional hatch),
    "line" just outlines it (scoring / cut lines)."""
    g = _G1(s_max)
    powers = [round(v) for v in _steps(p_min, p_max, p_cols)]
    feeds = [round(v) for v in _steps(f_min, f_max, f_rows)]
    lab_w = 14.0
    x0, y0 = ox + lab_w, oy + 8.0
    pitch = cell + gap
    for r, fd in enumerate(feeds):
        cy = y0 + r * pitch
        if mode == "fill":
            step = 1.0 / max(lines_per_mm, 0.5)
            n = max(1, int(round(cell / step)))
            for k in range(n + 1):
                y = cy + min(k * step, cell)
                fwd = k % 2 == 0
                cols = list(enumerate(powers)) if fwd else list(reversed(list(enumerate(powers))))
                for c, pw in cols:
                    xa, xb = x0 + c * pitch, x0 + c * pitch + cell
                    if not fwd:
                        xa, xb = xb, xa
                    g.poly([(xa, y), (xb, y)], pw, fd)
        else:
            for c, pw in enumerate(powers):
                xa = x0 + c * pitch
                g.poly([(xa, cy), (xa + cell, cy), (xa + cell, cy + cell), (xa, cy + cell), (xa, cy)], pw, fd)
    for c, pw in enumerate(powers):
        g.text(f"{pw:.0f}%", x0 + c * pitch + cell / 2, oy + 3.0, 2.5, text_power, text_speed, "center")
    for r, fd in enumerate(feeds):
        g.text(f"{fd:.0f}", ox + lab_w - 2.0, y0 + r * pitch + cell / 2 - 1.25, 2.5, text_power, text_speed, "right")
    top = y0 + f_rows * pitch + 2.0
    g.text("POWER %  ×  SPEED MM/MIN" + (f"  {title}" if title else ""), x0, top, 3.0, text_power, text_speed)
    if mode == "fill":
        g.text(f"FILL {lines_per_mm:g} LINES/MM", x0, top + 5.0, 2.5, text_power, text_speed)
    return g.done(f"Edge Burn power vs speed test, {len(powers)}×{len(feeds)}, {mode}")


def cutting_test(s_max: float, power=100.0, f_min=200.0, f_max=800.0, f_cols=5, passes_min=1, passes_max=4,
                 size=10.0, gap=4.0, text_power=15.0, text_speed=1500.0, ox=10.0, oy=10.0, title="") -> str:
    """Squares at one power: speed across, number of passes up. The smallest square that drops out tells
    you the fastest cut for this material."""
    g = _G1(s_max)
    feeds = [round(v) for v in _steps(f_min, f_max, f_cols)]
    rows = list(range(int(passes_min), int(passes_max) + 1))
    lab_w = 14.0
    x0, y0 = ox + lab_w, oy + 8.0
    pitch = size + gap
    for r, n in enumerate(rows):
        for c, fd in enumerate(feeds):
            xa, ya = x0 + c * pitch, y0 + r * pitch
            sq = [(xa, ya), (xa + size, ya), (xa + size, ya + size), (xa, ya + size), (xa, ya)]
            for _ in range(n):
                g.poly(sq, power, fd)
    for c, fd in enumerate(feeds):
        g.text(f"{fd:.0f}", x0 + c * pitch + size / 2, oy + 3.0, 2.5, text_power, text_speed, "center")
    for r, n in enumerate(rows):
        g.text(f"{n}X", ox + lab_w - 2.0, y0 + r * pitch + size / 2 - 1.25, 2.5, text_power, text_speed, "right")
    top = y0 + len(rows) * pitch + 2.0
    g.text(f"CUT TEST {power:.0f}%  SPEED × PASSES" + (f"  {title}" if title else ""), x0, top, 3.0,
           text_power, text_speed)
    return g.done(f"Edge Burn cutting test, power {power:.0f}%, {len(feeds)} speeds × {len(rows)} pass counts")


def shake_test(s_max: float, axis="X", length=200.0, feed=6000.0, cross_power=20.0, cross_speed=1000.0,
               ox=10.0, oy=10.0) -> str:
    """Mechanical check, after LaserGRBL: burn a small cross, shake the axis back and forth with the laser
    off at a high feed over growing distances, return and burn the cross again. If the two crosses don't
    line up, the axis lost steps (belt, pulley grub screw, acceleration or current too high)."""
    g = _G1(s_max)
    cx, cy = ox + 3.0, oy + 3.0

    def cross():
        g.poly([(cx - 3, cy), (cx + 3, cy)], cross_power, cross_speed)
        g.poly([(cx, cy - 3), (cx, cy + 3)], cross_power, cross_speed)

    cross()
    g.travel(cx, cy)
    g.L.append(f"G1 X{_f(cx)} Y{_f(cy)} S0 F{_f(feed)}")
    for trip, step in ((50, 0.5), (100, 2.0), (200, 4.0), (400, 8.0)):
        c = trip / 2
        while c < length - trip / 2:
            i = 0.0
            while i < trip / 3:
                for v in (c + i, c - i):
                    p = (cx + v, cy) if axis == "X" else (cx, cy + v)
                    g.L.append(f"G1 X{_f(p[0])} Y{_f(p[1])}")
                i += step
            c += trip
    g.L.append(f"G1 X{_f(cx)} Y{_f(cy)} F{_f(feed)}")
    g.pos = None
    cross()
    return g.done(f"Edge Burn shake test, {axis} axis, {length:g} mm at F{feed:g}")
