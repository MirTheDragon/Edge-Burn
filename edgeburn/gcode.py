"""Compile ordered shapes + presets into GRBL laser G-code (M4 dynamic power, $32=1 laser mode).

Besides the G-code text, the compiler records which toolpath every line belongs to and where each toolpath
starts. The streamer uses that to resume an interrupted job from the start of the path that was being burned.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .model import Shape, Preset, Polyline, is_closed, dist
from . import kerf as _kerf
from .protocol import JobProgram, PathInfo


@dataclass
class Job:
    lines: list[str] = field(default_factory=list)       # full text incl. comments (for export)
    line_path: list[int] = field(default_factory=list)   # path id per line, -1 = header/footer
    paths: list[PathInfo] = field(default_factory=list)
    burn_mm: float = 0.0
    travel_mm: float = 0.0
    seconds: float = 0.0
    preview: list[tuple[str, Polyline]] = field(default_factory=list)
    burns: list[tuple[tuple, tuple]] = field(default_factory=list)   # intended burn segments (for verification)
    # cut preview timeline: (burn?, x0, y0, x1, y1, t0, t1, shape_index)
    timeline: list[tuple] = field(default_factory=list)
    shape_names: list[str] = field(default_factory=list)
    shape_ids: list[str] = field(default_factory=list)    # parallel to shape_names
    shape_colors: list[str] = field(default_factory=list) # style colour per shape, for the preview
    shape_styles: list[str] = field(default_factory=list) # style name per shape
    line_si: list[int] = field(default_factory=list)      # shape index per G-code line (-1 = header/footer)
    tl_line: list[int] = field(default_factory=list)      # G-code line of each timeline segment
    notes: list[str] = field(default_factory=list)        # compile warnings (e.g. kerf collapsed a hole)

    def out_of_bed(self, bed_w: float, bed_h: float, tol: float = 0.01) -> dict[str, float]:
        """Shapes whose moves leave the bed: {shape id: worst overshoot in mm}.

        Works on the compiled moves (burns, fill hatching and the travel into each shape),
        so it checks exactly what the controller would be sent. Moves are straight lines and
        the bed is a rectangle, so checking segment end points is enough."""
        out: dict[str, float] = {}
        for burn, x0, y0, x1, y1, _t0, _t1, si in self.timeline:
            if si < 0:
                continue
            d = 0.0
            # a travel starts where the previous shape ended (already judged there), so only
            # its destination counts against this shape
            for x, y in (((x0, y0), (x1, y1)) if burn else ((x1, y1),)):
                d = max(d, -x, x - bed_w, -y, y - bed_h)
            if d > tol:
                sid = self.shape_ids[si]
                out[sid] = max(out.get(sid, 0.0), d)
        return out

    def extents(self) -> dict[str, tuple[float, float, float, float]]:
        """Per shape: the box its compiled moves cover (burns + the travel into it)."""
        ext: dict[str, list[float]] = {}
        for burn, x0, y0, x1, y1, _t0, _t1, si in self.timeline:
            if si < 0:
                continue
            e = ext.setdefault(self.shape_ids[si], [math.inf, math.inf, -math.inf, -math.inf])
            for x, y in (((x0, y0), (x1, y1)) if burn else ((x1, y1),)):
                e[0] = min(e[0], x); e[1] = min(e[1], y); e[2] = max(e[2], x); e[3] = max(e[3], y)
        return {k: tuple(v) for k, v in ext.items()}

    def program(self) -> JobProgram:
        return JobProgram.build(self.lines, self.line_path, self.paths)


MAX_BURN_BLOCK_S = 1.0     # longest burn move, in seconds at its feed: longer ones are split (see compile_job)


def _split_long(pts, max_len):
    """Split segments longer than max_len into equal pieces on the same line. GRBL runs collinear pieces at full
    speed, so the cut is unchanged; but no single queued move can keep the laser burning for long if Edge Burn
    stops talking to the controller (the machine-side failsafe relies on short queued moves)."""
    out = [pts[0]]
    for q in pts[1:]:
        a = out[-1]
        d = dist(a, q)
        n = int(math.ceil(d / max_len)) if max_len > 0 else 1
        for k in range(1, n):
            out.append((a[0] + (q[0] - a[0]) * k / n, a[1] + (q[1] - a[1]) * k / n))
        out.append(q)
    return out


def _fmt(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _rot(p, a):
    c, s = math.cos(a), math.sin(a)
    return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)


def hatch(polys: list[Polyline], interval: float, angle_deg: float) -> list[Polyline]:
    """Even-odd scanline fill of the closed polylines. Returns bidirectional hatch segments."""
    closed = [pl for pl in polys if is_closed(pl)]
    if not closed or interval <= 0:
        return []
    a = math.radians(angle_deg)
    rp = [[_rot(p, -a) for p in pl] for pl in closed]
    ys = [p[1] for pl in rp for p in pl]
    y0, y1 = min(ys), max(ys)
    edges = []
    for pl in rp:
        for i in range(len(pl) - 1):
            (xa, ya), (xb, yb) = pl[i], pl[i + 1]
            if ya != yb:
                edges.append((xa, ya, xb, yb))
    out: list[Polyline] = []
    y = y0 + interval / 2
    flip = False
    while y < y1:
        xs = []
        for xa, ya, xb, yb in edges:
            if (ya <= y < yb) or (yb <= y < ya):
                xs.append(xa + (y - ya) * (xb - xa) / (yb - ya))
        xs.sort()
        segs = [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2)]
        if flip:
            segs = [(b, a_) for a_, b in reversed(segs)]
        for xa, xb in segs:
            if abs(xb - xa) > 1e-6:
                out.append([_rot((xa, y), a), _rot((xb, y), a)])
        flip = not flip
        y += interval
    return out


def _order_paths(paths: list[Polyline], start) -> list[Polyline]:
    """Greedy nearest neighbour; open paths may be reversed, closed loops may start at any vertex."""
    remaining = list(paths)
    out = []
    pos = start
    while remaining:
        best = None
        for i, pl in enumerate(remaining):
            if is_closed(pl):
                j = min(range(len(pl) - 1), key=lambda k: dist(pos, pl[k]))
                cand = (dist(pos, pl[j]), i, pl[j:-1] + pl[:j] + [pl[j]])
            else:
                d0, d1 = dist(pos, pl[0]), dist(pos, pl[-1])
                cand = (d0, i, pl) if d0 <= d1 else (d1, i, pl[::-1])
            if best is None or cand[0] < best[0]:
                best = cand
        _, i, pl = best
        out.append(pl)
        pos = pl[-1]
        remaining.pop(i)
    return out


def compile_job(shapes: list[Shape], presets: dict[str, Preset], s_max: int = 1000,
                rapid: float = 3000.0, origin=(0.0, 0.0), repeat: int = 1) -> Job:
    job = Job()
    L, LP = job.lines, job.line_path

    cur_si = [-1]

    def emit(text, pid=-1):
        L.append(text)
        LP.append(pid)
        job.line_si.append(cur_si[0])

    for t in ("; Edge Burn // Edge Kinetica", "G21 G90 G94", "M5", "M4 S0"):
        emit(t)
    pos = origin
    air_on = False
    T = [0.0]

    # geometry once per shape; kerf compensation needs every burned closed loop to tell outlines
    # from holes, including holes that are separate objects
    burned = [s for s in shapes if presets.get(s.preset) and presets[s.preset].mode != "skip"]
    worlds = {s.id: s.world() for s in burned}
    if any(presets[s.preset].mode == "line" and presets[s.preset].kerf > 0 for s in burned):
        all_loops = [pl for s in burned for pl in worlds[s.id] if is_closed(pl)]
        comp, notes = _kerf.compensate(
            [worlds[s.id] for s in burned],
            [presets[s.preset].kerf if presets[s.preset].mode == "line" else 0.0 for s in burned],
            [presets[s.preset].kerf_mode for s in burned], all_loops)
        for s, polys in zip(burned, comp):
            worlds[s.id] = polys
        for n in sorted(set(notes)):
            job.notes.append(f"kerf: {n}")

    def tl(burn, a, b, rate, si):
        d = dist(a, b)
        if d <= 0:
            return
        t1 = T[0] + d / max(rate, 1) * 60
        job.timeline.append((burn, a[0], a[1], b[0], b[1], T[0], t1, si))
        job.tl_line.append(len(L) - 1)          # the line just emitted for this move
        T[0] = t1

    for rep in range(max(1, repeat)):
        if repeat > 1:
            emit(f"; repeat {rep + 1}/{repeat}")
        for shape in shapes:
            p = presets.get(shape.preset)
            if p is None or p.mode == "skip":
                continue
            world = worlds[shape.id]
            if p.mode == "fill":
                paths = hatch(world, p.interval, p.angle)
                if paths and dist(pos, paths[-1][-1]) < dist(pos, paths[0][0]):
                    paths = [pl[::-1] for pl in reversed(paths)]
            else:
                paths = _order_paths(world, pos)
            if not paths:
                continue
            si = len(job.shape_names)
            cur_si[0] = si
            job.shape_names.append(f"{shape.name} [{p.name}]")
            job.shape_ids.append(shape.id)
            job.shape_colors.append(p.color)
            job.shape_styles.append(p.name)
            if p.air != air_on:
                emit("M8" if p.air else "M9")
                air_on = p.air
            s_val = _fmt(max(0.0, min(100.0, p.power)) / 100.0 * s_max)
            emit(f"; {shape.name} [{p.name}] {p.power:g}% F{p.speed:g} x{p.passes}")
            for n in range(max(1, p.passes)):
                if p.passes > 1:
                    emit(f"; pass {n + 1}/{p.passes}")
                for pl in paths:
                    if p.mode == "line" and p.overcut > 0:
                        pl = _kerf.overcut(pl, p.overcut)
                    # drop consecutive points that would format identically (zero-length moves make no
                    # planner block, which would throw off executing-line tracking)
                    pts = [pl[0]]
                    for q in pl[1:]:
                        if _fmt(q[0]) != _fmt(pts[-1][0]) or _fmt(q[1]) != _fmt(pts[-1][1]):
                            pts.append(q)
                    if len(pts) < 2:
                        continue
                    pts = _split_long(pts, max(p.speed, 1) / 60.0 * MAX_BURN_BLOCK_S)
                    pid = len(job.paths)
                    job.paths.append(PathInfo(start_line=len(L), x=pts[0][0], y=pts[0][1], air=air_on,
                                              shape=shape.name, s=s_val, f=_fmt(p.speed)))
                    if _fmt(pos[0]) != _fmt(pts[0][0]) or _fmt(pos[1]) != _fmt(pts[0][1]):
                        emit(f"G0 X{_fmt(pts[0][0])} Y{_fmt(pts[0][1])}", pid)
                        job.travel_mm += dist(pos, pts[0])
                        job.preview.append(("travel", [pos, pts[0]]))
                        tl(False, pos, pts[0], rapid, si)
                    for k, q in enumerate(pts[1:]):
                        if k == 0:
                            emit(f"G1 X{_fmt(q[0])} Y{_fmt(q[1])} S{s_val} F{_fmt(p.speed)}", pid)
                        else:
                            emit(f"G1 X{_fmt(q[0])} Y{_fmt(q[1])}", pid)
                        job.burns.append((pts[k], q))
                        tl(True, pts[k], q, p.speed, si)
                    seg = sum(dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
                    job.burn_mm += seg
                    job.seconds += seg / max(p.speed, 1) * 60
                    job.preview.append(("burn", pts))
                    pos = pts[-1]
    job.seconds += job.travel_mm / max(rapid, 1) * 60
    cur_si[0] = -1
    if job.timeline:
        tl(False, pos, origin, rapid, -1)
    if air_on:
        emit("M9")
    if job.tl_line and job.timeline and job.timeline[-1][7] == -1:
        job.tl_line[-1] = len(L) + 1            # the return travel is the "G0 X0 Y0" emitted below
    for t in ("M5", "G0 X%s Y%s" % (_fmt(origin[0]), _fmt(origin[1])), "M2"):
        emit(t)
    return job
