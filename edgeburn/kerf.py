"""Kerf compensation and overcut for closed cut paths.

Kerf: the beam burns away a strip about one beam-width wide, centred on the path. To get a part at
its drawn size the path must run half a kerf *outside* the part's outline and half a kerf *inside*
each hole. Whether a loop is an outline or a hole is decided by how many other closed loops in the
job surround it (0, 2, 4… = outline, 1, 3… = hole), so a hole drawn as a separate object still counts.
"pocket" mode flips that, for cutting the opening an inlay or a press-fit part goes into.

Overcut: after a closed loop gets back to its start, keep burning along it for a little longer, so
the M4 power ramp at the start and end, and any backlash, can't leave an uncut bridge.
"""
from __future__ import annotations

import pyclipper

from .model import Polyline, is_closed, dist, point_in_poly

SCALE = 100_000            # Clipper works in integers: 1 unit = 0.01 µm
ARC_TOL_MM = 0.002         # how closely rounded offset corners follow the true arc


def _bbox(pl):
    xs = [p[0] for p in pl]
    ys = [p[1] for p in pl]
    return min(xs), min(ys), max(xs), max(ys)


def loop_depths(loops: list[Polyline]) -> list[int]:
    """For each closed loop, how many of the other loops surround it. A coarse grid over the bounding boxes finds
    the candidates (a loop can only surround one whose box it contains), so this stays near-linear for files with
    thousands of loops (it was all-pairs: 15 s for 10,000)."""
    n = len(loops)
    if n == 0:
        return []
    boxes = [_bbox(pl) for pl in loops]
    areas = [abs(pyclipper.Area([(int(x * 1000), int(y * 1000)) for x, y in pl])) for pl in loops]
    x0 = min(b[0] for b in boxes); y0 = min(b[1] for b in boxes)
    x1 = max(b[2] for b in boxes); y1 = max(b[3] for b in boxes)
    cell = max(x1 - x0, y1 - y0, 1e-6) / 64.0
    grid: dict[tuple[int, int], list[int]] = {}
    wide: list[int] = []
    for j, b in enumerate(boxes):
        ca, cb = int((b[0] - x0) / cell), int((b[2] - x0) / cell)
        ra, rb = int((b[1] - y0) / cell), int((b[3] - y0) / cell)
        if (cb - ca + 1) * (rb - ra + 1) > 256:
            wide.append(j)
            continue
        for cx in range(ca, cb + 1):
            for cy in range(ra, rb + 1):
                grid.setdefault((cx, cy), []).append(j)
    depth = []
    for i, pl in enumerate(loops):
        bi = boxes[i]
        probe = pl[0]
        cands = grid.get((int((bi[0] - x0) / cell), int((bi[1] - y0) / cell)), [])
        d = 0
        for j in (cands + wide) if wide else cands:
            if i == j or areas[j] <= areas[i]:
                continue
            bj = boxes[j]
            if bj[0] <= bi[0] and bj[1] <= bi[1] and bj[2] >= bi[2] and bj[3] >= bi[3] and point_in_poly(probe, loops[j]):
                d += 1
        depth.append(d)
    return depth


def offset_loop(pl: Polyline, delta: float) -> list[Polyline]:
    """Offset one closed loop by delta mm (positive = grow). May return 0 loops (collapsed) or several."""
    path = [(round(x * SCALE), round(y * SCALE)) for x, y in pl[:-1]]
    if len(path) < 3:
        return [pl]
    if not pyclipper.Orientation(path):
        path.reverse()                      # make "positive delta" mean "outward"
    co = pyclipper.PyclipperOffset(2.0, ARC_TOL_MM * SCALE)
    co.AddPath(path, pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
    res = co.Execute(delta * SCALE)
    out = []
    start = pl[0]
    for r in res:
        if not pyclipper.Orientation(r):    # a hole created inside a thin neck: not a toolpath
            continue
        pts = [(x / SCALE, y / SCALE) for x, y in r]
        # start near where the original loop started (keeps cut order and lead points familiar)
        k = min(range(len(pts)), key=lambda i: dist(pts[i], start))
        pts = pts[k:] + pts[:k]
        # keep the original direction of travel
        if _signed_area(pl) * _signed_area(pts + [pts[0]]) < 0:
            pts = [pts[0]] + pts[1:][::-1]
        out.append(pts + [pts[0]])
    return out


def _signed_area(pl):
    return sum(pl[i][0] * pl[i + 1][1] - pl[i + 1][0] * pl[i][1] for i in range(len(pl) - 1)) / 2


def compensate(shape_loops: list[list[Polyline]], kerfs: list[float], modes: list[str],
               all_loops: list[Polyline]) -> tuple[list[list[Polyline]], list[str]]:
    """Offset the closed loops of each shape that has a kerf set.

    shape_loops[i]: shape i's polylines; kerfs[i]: beam width (0 = leave alone); modes[i]: part|pocket.
    all_loops: every closed loop of every burned shape (used to tell outlines from holes).
    Returns the new polylines per shape, plus notes about loops that vanished."""
    depth_of = {}
    if any(k > 0 for k in kerfs):
        d = loop_depths(all_loops)
        depth_of = {id(pl): d[i] for i, pl in enumerate(all_loops)}
    out, notes = [], []
    for i, polys in enumerate(shape_loops):
        k = kerfs[i]
        if k <= 0:
            out.append(polys)
            continue
        new = []
        for pl in polys:
            if not is_closed(pl):
                new.append(pl)              # open paths can't be compensated: no inside/outside
                continue
            hole = depth_of.get(id(pl), 0) % 2 == 1
            if modes[i] == "pocket":
                hole = not hole
            res = offset_loop(pl, -k / 2 if hole else k / 2)
            if not res:
                notes.append(f"a {'hole' if hole else 'loop'} smaller than the kerf vanished")
            new.extend(res)
        out.append(new)
    return out, notes


def overcut(pl: Polyline, length: float) -> Polyline:
    """Closed loop pl, continued past its start for `length` mm along its own path."""
    if length <= 0 or not is_closed(pl):
        return pl
    out = list(pl)
    need = length
    n = len(pl)
    i = 0
    while need > 1e-9:
        a, b = pl[i % (n - 1)], pl[i % (n - 1) + 1]
        d = dist(a, b)
        if d >= need:
            t = need / d
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            break
        out.append(b)
        need -= d
        i += 1
        if i > 10 * n:                       # degenerate loop
            break
    return out
