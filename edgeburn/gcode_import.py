"""Open existing G-code files (.nc / .gcode / .gc / .ngc / .tap), e.g. from LaserGRBL, LightBurn or Inkscape.

The file is normalised to what the rest of Edge Burn already understands: absolute millimetres, explicit
G0/G1 on every motion line, arcs (G2/G3) flattened to short G1 segments (chord error ≤ 0.005 mm, far below
the beam width). Power, feed, spindle and air commands are kept as written. The result is a normal Job, so
the cut preview, the console stream, the bed check, the laser-on prompt, the watchdogs, pause/resume and
export all work on it exactly as on a job built from shapes.

Each continuous burn becomes one object on the canvas, grouped into layers by its power and feed, so you
can see what the file will do before it runs.
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field

from .doc import Doc, GroupNode
from .gcode import Job
from .model import Shape
from .protocol import PathInfo

EXTS = (".nc", ".gcode", ".gc", ".ngc", ".tap", ".cnc")
ARC_TOL = 0.005                  # mm chord error when flattening arcs
WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
PRESET = "G-code"                # pseudo style for objects that come from a G-code file


def _f(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _strip(line: str) -> str:
    line = re.sub(r"\(.*?\)", "", line)
    return line.split(";")[0].strip().upper()


def _arc_points(x0, y0, x1, y1, cx, cy, cw):
    r = math.hypot(x0 - cx, y0 - cy)
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    sweep = a1 - a0
    if cw:
        if sweep >= -1e-9:
            sweep -= 2 * math.pi
    else:
        if sweep <= 1e-9:
            sweep += 2 * math.pi
    if r < 1e-6:
        return [(x1, y1)]
    step = 2 * math.acos(max(-1.0, min(1.0, 1 - ARC_TOL / r))) if r > ARC_TOL else math.pi / 2
    n = max(2, int(math.ceil(abs(sweep) / max(step, 1e-4))))
    pts = [(cx + r * math.cos(a0 + sweep * k / n), cy + r * math.sin(a0 + sweep * k / n)) for k in range(1, n)]
    pts.append((x1, y1))
    return pts


@dataclass
class Imported:
    job: Job
    shapes: list[Shape]
    doc: Doc
    notes: list[str] = field(default_factory=list)
    settings: dict[str, tuple[float, float]] = field(default_factory=dict)   # layer id → (S, F)
    s_max_seen: float = 0.0


def parse_gcode(text: str, name: str = "G-code", rapid: float = 3000.0) -> Imported:
    out: list[str] = [f"; imported from {name} by Edge Burn (absolute mm, arcs as G1)", "G21 G90"]
    notes: list[str] = []
    mode = 0
    absolute = True
    inch = False
    x = y = z = 0.0
    s = 0.0
    feed = 1000.0
    spindle = None             # "M3" / "M4" / None
    air = False
    segs = []                  # (burn, x0, y0, x1, y1, feed, s, out_line)
    warned = set()
    ended = False

    def warn(key, msg):
        if key not in warned:
            warned.add(key)
            notes.append(msg)

    for lineno, raw in enumerate(text.splitlines(), 1):
        if ended:
            break
        ln = _strip(raw)
        if not ln or ln.startswith("%"):
            continue
        if ln.startswith("$"):
            warn("$", f"skipped GRBL system commands ($…) found in the file (first on line {lineno})")
            continue
        words = WORD.findall(ln)
        if not words:
            continue
        g = [float(v) for k, v in words if k == "G"]
        m = [int(float(v)) for k, v in words if k == "M"]
        val = {k: float(v) for k, v in words if k not in ("G", "M")}
        if any(c in (28, 30, 92, 53, 10) or 54 <= c <= 59 for c in g):
            warn("coord", f"line {lineno}: {raw.strip()} changes or uses other coordinates — passed through as written; "
                          f"the preview and bed check may not match what the machine does")
            out.append(ln)
            continue
        pre = []                                       # non-motion words for this line
        for c in g:
            ci = int(c)
            if c in (0, 1, 2, 3):
                mode = ci
            elif c == 20:
                inch = True
            elif c == 21:
                inch = False
            elif c == 90:
                absolute = True
            elif c == 91:
                absolute = False
            elif c == 4:
                p = val.get("P", 0.0)
                pre.append(f"G4 P{_f(p)}")
            elif c in (18, 19):
                warn("plane", "arcs in the XZ / YZ plane are not supported — treated as straight lines")
            elif c in (17, 94, 40, 49, 80, 61, 64, 91.1, 90.1):
                pass
            elif c == 93:
                warn("g93", "inverse-time feed (G93) is not supported — times in the preview will be wrong")
                pre.append("G93")
        for mc in m:
            if mc in (3, 4):
                spindle = f"M{mc}"
                pre.append(f"M{mc}")
            elif mc == 5:
                spindle = None
                pre.append("M5")
            elif mc in (7, 8):
                air = True
                pre.append(f"M{mc}")
            elif mc == 9:
                air = False
                pre.append("M9")
            elif mc in (2, 30):
                pre.append("M5")
                spindle = None
                ended = True
            elif mc == 6:
                pass
            else:
                pre.append(f"M{mc}")
        sc = 25.4 if inch else 1.0
        has_motion = any(k in val for k in "XYZIJR") and not any(c == 4 for c in g)
        if "S" in val:
            s = val["S"]
        if "F" in val:
            feed = val["F"] * sc
        if not has_motion:
            if "S" in val:
                pre.append(f"S{_f(s)}")
            if "F" in val:
                pre.append(f"F{_f(feed)}")
            if pre:
                out.append(" ".join(pre))
            continue
        if pre:
            out.append(" ".join(pre))
        tx, ty, tz = x, y, z
        if "X" in val:
            tx = val["X"] * sc if absolute else x + val["X"] * sc
        if "Y" in val:
            ty = val["Y"] * sc if absolute else y + val["Y"] * sc
        if "Z" in val:
            tz = val["Z"] * sc if absolute else z + val["Z"] * sc
        extra = ""
        if "S" in val:
            extra += f" S{_f(s)}"
        if "F" in val:
            extra += f" F{_f(feed)}"
        zpart = f" Z{_f(tz)}" if "Z" in val else ""
        burn = mode in (1, 2, 3) and spindle is not None and s > 0
        if mode in (2, 3) and ("I" in val or "J" in val or "R" in val):
            if "R" in val:
                r = val["R"] * sc
                dx, dy = tx - x, ty - y
                d = math.hypot(dx, dy)
                if d < 1e-9 or abs(r) < d / 2 - 1e-6:
                    warn("rarc", f"line {lineno}: arc radius too small — drawn as a straight line")
                    pts = [(tx, ty)]
                else:
                    h = math.sqrt(max(r * r - d * d / 4, 0.0))
                    mx, my = (x + tx) / 2, (y + ty) / 2
                    sgn = (1 if mode == 3 else -1) * (1 if r > 0 else -1)
                    cx, cy = mx - sgn * h * dy / d, my + sgn * h * dx / d
                    pts = _arc_points(x, y, tx, ty, cx, cy, mode == 2)
            else:
                cx, cy = x + val.get("I", 0.0) * sc, y + val.get("J", 0.0) * sc
                pts = _arc_points(x, y, tx, ty, cx, cy, mode == 2)
            px, py = x, y
            for k, (qx, qy) in enumerate(pts):
                out.append(f"G1 X{_f(qx)} Y{_f(qy)}" + (zpart + extra if k == 0 else ""))
                segs.append((burn, px, py, qx, qy, feed, s, len(out) - 1))
                px, py = qx, qy
        else:
            code = "G0" if mode == 0 else "G1"
            if ("X" in val or "Y" in val):
                out.append(f"{code} X{_f(tx)} Y{_f(ty)}{zpart}{extra}")
                segs.append((burn if mode else False, x, y, tx, ty, feed, s, len(out) - 1))
            else:
                out.append(f"{code}{zpart}{extra}".strip())
        x, y, z = tx, ty, tz
    out += ["M5", "M9"]

    # ---- burn runs → objects, layers per power/feed
    runs: list[list] = []
    prev = None
    for sg in segs:
        if sg[0]:
            if prev is not None and prev[0] and runs and runs[-1][-1] is prev \
                    and math.hypot(prev[3] - sg[1], prev[4] - sg[2]) < 1e-6:
                runs[-1].append(sg)
            else:
                runs.append([sg])
        prev = sg
    doc = Doc()
    doc.saved_order = True
    shapes: list[Shape] = []
    settings: dict[str, tuple[float, float]] = {}
    layer_of: dict[tuple, str] = {}
    job = Job()
    job.lines = out
    job.line_path = [-1] * len(out)
    job.line_si = [-1] * len(out)
    obj_of_run: list[int] = []
    fill_obj: dict[tuple, int] = {}
    air_before = _air_states(out)                          # one pass (was a rescan per run: quadratic)
    for i, run in enumerate(runs):
        key = (round(run[0][6], 3), round(run[0][5], 1))
        if key not in layer_of:
            gid = f"gc{len(layer_of) + 1}"
            layer_of[key] = gid
            settings[gid] = key
            doc.add_group(GroupNode(gid, f"S{_f(key[0])} · F{_f(key[1])}", "layer"))
        pts = [(run[0][1], run[0][2])] + [(sg[3], sg[4]) for sg in run]
        single = len(run) == 1 and len(runs) > 60          # hatch / raster lines: one fill object per setting
        if single and key in fill_obj:
            oi = fill_obj[key]
            shapes[oi].polys.append(pts)
        else:
            oi = len(shapes)
            sh = Shape(name=(f"fill S{_f(key[0])} F{_f(key[1])}" if single else f"path {len(shapes) + 1}"),
                       polys=[pts], preset=PRESET)
            shapes.append(sh)
            doc.add_shape(sh.id, layer_of[key])
            if single:
                fill_obj[key] = oi
            job.shape_names.append(f"{sh.name} [S{_f(key[0])} F{_f(key[1])}]")
            job.shape_ids.append(sh.id)
            job.shape_colors.append("#f2f2f5")
            job.shape_styles.append(doc.groups[layer_of[key]].name)
        obj_of_run.append(oi)
        first, last = run[0][7], run[-1][7]
        for li in range(first, last + 1):
            job.line_path[li] = i
            job.line_si[li] = oi
        job.paths.append(PathInfo(start_line=first, x=run[0][1], y=run[0][2], air=air_before[first],
                                  shape=shapes[oi].id, s=_f(run[0][6]), f=_f(run[0][5])))
    # ---- timeline, preview, totals
    run_of_line = job.line_si
    t = 0.0
    next_run = {}
    nxt = -1
    for sg in reversed(segs):
        if sg[0]:
            nxt = run_of_line[sg[7]]
        next_run[id(sg)] = nxt
    for sg in segs:
        burn, x0, y0, x1, y1, fd, _s, li = sg
        d = math.hypot(x1 - x0, y1 - y0)
        rate = max(fd, 1.0) if (burn or _is_g1(out[li])) else rapid
        dt = d / rate * 60.0
        si = run_of_line[li] if burn else next_run[id(sg)]
        job.timeline.append((burn, x0, y0, x1, y1, t, t + dt, si))
        job.tl_line.append(li)
        t += dt
        if burn:
            job.burn_mm += d
            job.burns.append(((x0, y0), (x1, y1)))
        else:
            job.travel_mm += d
            if d > 1e-9:
                job.preview.append(("travel", [(x0, y0), (x1, y1)]))
    for sh in shapes:
        for pl in sh.polys:
            job.preview.append(("burn", pl))
    job.seconds = t
    job.notes = list(notes)
    if not runs:
        notes.append("no laser-on moves found (no M3/M4 with S above 0 on G1/G2/G3 moves)")
    return Imported(job, shapes, doc, notes, settings, max((k[0] for k in layer_of), default=0.0))


def _is_g1(line: str) -> bool:
    return line.startswith("G1")


def _air_states(lines) -> list[bool]:
    """air_before[i]: is air assist on when line i starts (M7/M8 on, M9 off), for every line in one pass."""
    out = []
    on = False
    for ln in lines:
        out.append(on)
        if "M" in ln:
            w = ln.split()
            if "M8" in w or "M7" in w:
                on = True
            elif "M9" in w:
                on = False
    out.append(on)
    return out


def _air_at(lines, idx) -> bool:
    return _air_states(lines[:idx])[-1]


MAX_LINES = 2_000_000          # ~1 KB of memory per line once imported; bigger files are refused
PREVIEW_MAX_LINES = 500_000


def load_gcode(path: str, rapid: float = 3000.0, max_lines: int | None = None) -> Imported:
    from .svg_import import TooBig
    limit = max_lines or MAX_LINES
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()
    n = text.count("\n") + 1
    if n > limit:
        raise TooBig(n, limit, "lines")
    return parse_gcode(text, os.path.basename(path), rapid)
