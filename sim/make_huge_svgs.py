"""Make a folder of very large and hostile vector files for stress tests.

    python sim/make_huge_svgs.py <folder> [--scale 1.0]

Each file attacks a different weak spot of an SVG pipeline. --scale shrinks or grows them all
(0.1 makes a quick set for development). Existing files with the same name are replaced.
"""
from __future__ import annotations

import math
import os
import random
import sys

HEAD = ('<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" viewBox="0 0 {w} {h}">\n')
TAIL = "</svg>\n"

# name -> one line saying what it attacks (shown in the report)
FILES = {
    "paths_200k.svg": "200,000 separate small paths (element count)",
    "giant_path_1M.svg": "one path with 1,000,000 line segments (one huge d attribute)",
    "polyline_5M.svg": "one polyline with 5,000,000 points (memory per point)",
    "beziers_100k.svg": "100,000 cubic curves (curve flattening)",
    "circles_huge_radius.svg": "20,000 circles 2 m across, far off the bed (flattening at large radius)",
    "layers_5000.svg": "5,000 Inkscape layers × 20 paths (layer tree size)",
    "nested_groups_3000.svg": "groups nested 3,000 deep (recursion)",
    "embedded_image_80MB.svg": "an 80 MB base64 bitmap and three paths (dead weight)",
    "entity_bomb.svg": "XML 'billion laughs' entity expansion (memory bomb)",
    "truncated_60MB.svg": "60 MB file cut off mid-element (broken download)",
    "engrave_4M_lines.nc": "4,000,000-line G-code file (image engraving from another program)",
    "near_limit_25k_shapes.svg": "25,000 separate shapes (just under the 30,000 limit: must open and work)",
    "near_limit_path_900k.svg": "one path with 900,000 segments (just under the 1,000,000-point limit)",
}


def _w(path, chunks):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for c in chunks:
            f.write(c)


def paths(n):
    yield HEAD.format(w=400, h=400)
    rnd = random.Random(1)
    buf = []
    for i in range(n):
        x, y = rnd.uniform(0, 390), rnd.uniform(0, 390)
        s = rnd.uniform(0.5, 8)
        buf.append(f'<path id="p{i}" d="M{x:.2f} {y:.2f}h{s:.2f}v{s:.2f}h-{s:.2f}z" fill="none" stroke="#000"/>\n')
        if len(buf) >= 5000:
            yield "".join(buf)
            buf = []
    yield "".join(buf)
    yield TAIL


def giant_path(n):
    yield HEAD.format(w=400, h=400)
    yield '<path fill="none" stroke="#000" d="M200 200'
    buf = []
    for i in range(n):                                   # a dense spiral of short segments
        a = i * 0.01
        r = 5 + 190 * i / n
        buf.append(f" L{200 + r * math.cos(a):.3f} {200 + r * math.sin(a):.3f}")
        if len(buf) >= 20000:
            yield "".join(buf)
            buf = []
    yield "".join(buf)
    yield '"/>\n' + TAIL


def polyline(n):
    yield HEAD.format(w=400, h=400)
    yield '<polyline fill="none" stroke="#000" points="'
    buf = []
    for i in range(n):                                   # zig-zag raster, like a traced photo
        row, col = divmod(i, 5000)
        x = col * 0.078 if row % 2 == 0 else (4999 - col) * 0.078
        buf.append(f"{x:.3f},{row * 0.39 % 400:.3f} ")
        if len(buf) >= 20000:
            yield "".join(buf)
            buf = []
    yield "".join(buf)
    yield '"/>\n' + TAIL


def beziers(n):
    yield HEAD.format(w=400, h=400)
    rnd = random.Random(2)
    buf = []
    for i in range(n):
        x, y = rnd.uniform(10, 390), rnd.uniform(10, 390)
        buf.append(f'<path d="M{x:.2f} {y:.2f}c{rnd.uniform(-9, 9):.2f} {rnd.uniform(-9, 9):.2f} '
                   f'{rnd.uniform(-9, 9):.2f} {rnd.uniform(-9, 9):.2f} {rnd.uniform(-9, 9):.2f} '
                   f'{rnd.uniform(-9, 9):.2f}" fill="none" stroke="#000"/>\n')
        if len(buf) >= 5000:
            yield "".join(buf)
            buf = []
    yield "".join(buf)
    yield TAIL


def circles(n):
    yield HEAD.format(w=400, h=400)
    rnd = random.Random(3)
    buf = []
    for i in range(n):
        buf.append(f'<circle cx="{rnd.uniform(-5000, 5000):.1f}" cy="{rnd.uniform(-5000, 5000):.1f}" r="1000" '
                   f'fill="none" stroke="#000"/>\n')
        if len(buf) >= 2000:
            yield "".join(buf)
            buf = []
    yield "".join(buf)
    yield TAIL


def layers(n, per=20):
    yield HEAD.format(w=400, h=400).replace(
        "<svg ", '<svg xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" ', 1)
    rnd = random.Random(4)
    for li in range(n):
        out = [f'<g inkscape:groupmode="layer" inkscape:label="Layer {li}" id="layer{li}">\n']
        for _ in range(per):
            x, y = rnd.uniform(0, 395), rnd.uniform(0, 395)
            out.append(f'<path d="M{x:.2f} {y:.2f}l3 0l0 3z" fill="none" stroke="#000"/>\n')
        out.append("</g>\n")
        yield "".join(out)
    yield TAIL


def nested(depth):
    yield HEAD.format(w=400, h=400)
    yield '<g transform="translate(0.05,0.05)">' * depth
    yield '<path d="M10 10h50v50h-50z" fill="none" stroke="#000"/>'
    yield "</g>" * depth
    yield "\n" + TAIL


def embedded_image(mb):
    yield HEAD.format(w=400, h=400).replace(
        "<svg ", '<svg xmlns:xlink="http://www.w3.org/1999/xlink" ', 1)
    yield '<image x="0" y="0" width="400" height="400" xlink:href="data:image/png;base64,'
    block = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg" * 100
    total = mb * 1024 * 1024
    done = 0
    while done < total:
        yield block
        done += len(block)
    yield '"/>\n'
    yield '<path d="M10 10h100v100h-100z" fill="none" stroke="#000"/>\n'
    yield '<circle cx="200" cy="200" r="50" fill="none" stroke="#000"/>\n'
    yield '<path d="M300 300l50 0l-25 40z" fill="none" stroke="#000"/>\n'
    yield TAIL


def entity_bomb():
    ents = ['<!ENTITY lol "lol">']
    for i in range(1, 10):
        prev = "lol" if i == 1 else f"lol{i - 1}"
        ents.append(f'<!ENTITY lol{i} "' + f"&{prev};" * 10 + '">')
    yield ('<?xml version="1.0"?>\n<!DOCTYPE svg [\n' + "\n".join(ents) + "\n]>\n"
           '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100">\n'
           '<title>&lol9;</title><path d="M0 0h10v10z"/>\n</svg>\n')


def truncated(mb):
    total = mb * 1024 * 1024
    yield HEAD.format(w=400, h=400)
    rnd = random.Random(5)
    done = 0
    while done < total:
        buf = "".join(f'<path d="M{rnd.uniform(0, 390):.2f} {rnd.uniform(0, 390):.2f}h4v4h-4z" stroke="#000"/>\n'
                      for _ in range(2000))
        yield buf
        done += len(buf)
    yield '<path d="M10 10 L20 2'                       # cut off here: no closing quote, no </svg>


def gcode(n):
    yield "; huge engraving job\nG21 G90\nM4 S0\n"
    buf = []
    for i in range(n):
        row, col = divmod(i, 4000)
        x = col * 0.1 if row % 2 == 0 else (3999 - col) * 0.1
        buf.append(f"G1 X{x:.2f} Y{row * 0.1 % 400:.2f} S{(i * 37) % 1000} F6000\n")
        if len(buf) >= 20000:
            yield "".join(buf)
            buf = []
    yield "".join(buf)
    yield "M5\n"


def make(folder, scale=1.0):
    os.makedirs(folder, exist_ok=True)
    s = lambda n: max(1, int(n * scale))           # noqa: E731
    gens = {
        "paths_200k.svg": lambda: paths(s(200_000)),
        "giant_path_1M.svg": lambda: giant_path(s(1_000_000)),
        "polyline_5M.svg": lambda: polyline(s(5_000_000)),
        "beziers_100k.svg": lambda: beziers(s(100_000)),
        "circles_huge_radius.svg": lambda: circles(s(20_000)),
        "layers_5000.svg": lambda: layers(s(5000)),
        "nested_groups_3000.svg": lambda: nested(3000),            # depth is the attack; don't scale it
        "embedded_image_80MB.svg": lambda: embedded_image(max(1, int(80 * scale))),
        "entity_bomb.svg": lambda: entity_bomb(),
        "truncated_60MB.svg": lambda: truncated(max(1, int(60 * scale))),
        "engrave_4M_lines.nc": lambda: gcode(s(4_000_000)),
        "near_limit_25k_shapes.svg": lambda: paths(s(25_000)),
        "near_limit_path_900k.svg": lambda: giant_path(s(900_000)),
    }
    out = []
    for name, g in gens.items():
        p = os.path.join(folder, name)
        _w(p, g())
        out.append((name, os.path.getsize(p), FILES[name]))
    return out


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else "huge_svgs"
    scale = float(sys.argv[sys.argv.index("--scale") + 1]) if "--scale" in sys.argv else 1.0
    for name, size, what in make(folder, scale):
        print(f"{size / 1e6:9.1f} MB  {name:<26} {what}")
