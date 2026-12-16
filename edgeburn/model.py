"""Job model: shapes made of polylines (mm, Y up), cut presets, repair and ordering helpers."""
from __future__ import annotations

import json
import math
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path

Point = tuple[float, float]
Polyline = list[Point]

CLOSE_TOL = 0.01      # mm: start/end closer than this counts as closed


# --------------------------------------------------------------------------- presets
@dataclass
class Preset:
    name: str
    mode: str = "line"          # "line" | "fill" | "skip"
    power: float = 100.0        # % of max S
    speed: float = 600.0        # mm/min
    passes: int = 1
    interval: float = 0.1       # fill line spacing, mm
    angle: float = 0.0          # fill angle, degrees
    air: bool = False           # M8 air assist
    color: str = "#e3122b"
    priority: int = 50          # used by auto-order: low runs first
    kerf: float = 0.0           # beam width, mm (line mode, closed paths). 0 = no compensation
    kerf_mode: str = "part"     # "part": keep what's inside outlines / around holes; "pocket": the opposite
    overcut: float = 0.0        # keep burning this far past the start of a closed path, mm

    @staticmethod
    def from_dict(d: dict) -> "Preset":
        known = {k: d[k] for k in Preset.__dataclass_fields__ if k in d}
        return Preset(**known)


DEFAULT_PRESETS = [
    Preset("Engrave", mode="fill", power=30, speed=3000, passes=1, interval=0.1, color="#9a9aa6", priority=10),
    Preset("Score", mode="line", power=20, speed=2000, passes=1, color="#f2f2f5", priority=20),
    Preset("Cut", mode="line", power=100, speed=400, passes=1, color="#e3122b", priority=40, overcut=0.5),
    Preset("Double Cut", mode="line", power=100, speed=400, passes=2, color="#ff6a1a", priority=45, overcut=0.5),
    Preset("Ignore", mode="skip", color="#3a3a44", priority=99),
]

CONFIG_DIR = Path.home() / ".edge_burn"


def _migrate_old_config():
    """Carry settings, machine profiles and presets over from the Edge Cutter days."""
    old = Path.home() / ".edge_cutter"
    if old.is_dir() and not CONFIG_DIR.exists():
        import shutil
        try:
            shutil.copytree(old, CONFIG_DIR)
        except OSError:
            pass


_migrate_old_config()
PRESET_FILE = CONFIG_DIR / "presets.json"      # legacy (v0.1), migrated into the first machine profile
APP_FILE = CONFIG_DIR / "app.json"


def default_profile(name="My laser", bed_w=400.0, bed_h=400.0) -> dict:
    return {"name": name, "bed_w": bed_w, "bed_h": bed_h, "s_max": 1000, "rapid": 3000.0, "homing": True,
            "default_preset": "Cut", "presets": [asdict(p) for p in DEFAULT_PRESETS]}


DEFAULT_APP = {
    "baud": 115200, "rx_buffer": 127, "last_dir": "", "join_tol": 0.5,
    "link_pref": "auto", "wifi_host": "", "auto_connect": True, "safe_mode": False,
    "timeout_usb": 2.0, "timeout_wifi": 5.0,
    "order_mode": "bottom_rl", "order_band": 25.0, "order_engrave_first": True,
    "jog_feed": 1000, "jog_step": 10.0,
    "profiles": [], "active_profile": "",
}


def load_app() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_APP))
    try:
        cfg.update(json.loads(APP_FILE.read_text(encoding="utf-8")))
    except Exception:
        pass
    if not cfg["profiles"]:
        prof = default_profile(bed_w=float(cfg.get("bed_w", 400.0)), bed_h=float(cfg.get("bed_h", 400.0)))
        prof["s_max"] = int(cfg.get("s_max", 1000))
        try:
            legacy = json.loads(PRESET_FILE.read_text(encoding="utf-8"))
            if legacy:
                prof["presets"] = legacy
        except Exception:
            pass
        cfg["profiles"] = [prof]
    names = [p["name"] for p in cfg["profiles"]]
    if cfg.get("active_profile") not in names:
        cfg["active_profile"] = names[0]
    return cfg


def save_app(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = APP_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    tmp.replace(APP_FILE)


def active_profile(cfg: dict) -> dict:
    return next(p for p in cfg["profiles"] if p["name"] == cfg["active_profile"])


def profile_presets(profile: dict) -> list[Preset]:
    ps = [Preset.from_dict(d) for d in profile.get("presets", [])]
    return ps or [Preset(**asdict(p)) for p in DEFAULT_PRESETS]


def load_presets() -> list[Preset]:
    return profile_presets(active_profile(load_app()))


# --------------------------------------------------------------------------- geometry
def dist(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def is_closed(pl: Polyline, tol: float = CLOSE_TOL) -> bool:
    return len(pl) > 2 and dist(pl[0], pl[-1]) <= tol


def poly_length(pl: Polyline) -> float:
    return sum(dist(pl[i], pl[i + 1]) for i in range(len(pl) - 1))


def poly_area(pl: Polyline) -> float:
    a = 0.0
    for i in range(len(pl) - 1):
        a += pl[i][0] * pl[i + 1][1] - pl[i + 1][0] * pl[i][1]
    return abs(a) / 2


def bbox(polys: list[Polyline]) -> tuple[float, float, float, float] | None:
    xs = [p[0] for pl in polys for p in pl]
    ys = [p[1] for pl in polys for p in pl]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


@dataclass
class Shape:
    name: str
    polys: list[Polyline]                 # local coordinates, mm
    preset: str = "Cut"
    x: float = 0.0                        # placement offset, mm
    y: float = 0.0
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    visible: bool = True                  # own visibility (layers/groups can also hide it)
    locked: bool = False

    def world(self) -> list[Polyline]:
        return [[(px + self.x, py + self.y) for px, py in pl] for pl in self.polys]

    def open_count(self) -> int:
        return sum(1 for pl in self.polys if not is_closed(pl))

    def bbox(self):
        b = bbox(self.polys)                    # same numbers as bbox(world()), without copying every point
        return None if b is None else (b[0] + self.x, b[1] + self.y, b[2] + self.x, b[3] + self.y)

    def to_dict(self):
        return {"id": self.id, "name": self.name, "preset": self.preset, "x": self.x, "y": self.y,
                "visible": self.visible, "locked": self.locked,
                "polys": [[list(p) for p in pl] for pl in self.polys]}

    @staticmethod
    def from_dict(d):
        return Shape(name=d["name"], preset=d.get("preset", "Cut"), x=d.get("x", 0), y=d.get("y", 0),
                     id=d.get("id", uuid.uuid4().hex[:8]), visible=d.get("visible", True),
                     locked=d.get("locked", False),
                     polys=[[tuple(p) for p in pl] for pl in d["polys"]])


# --------------------------------------------------------------------------- diagnostics / repair
@dataclass
class Issue:
    shape_id: str
    kind: str          # "open", "gap", "tiny", "duplicate"
    text: str
    point: Point | None = None


def diagnose(shapes: list[Shape], join_tol: float) -> list[Issue]:
    issues: list[Issue] = []
    for s in shapes:
        for pl in s.world():
            if len(pl) < 2 or poly_length(pl) < 0.05:
                issues.append(Issue(s.id, "tiny", f"{s.name}: tiny fragment", pl[0] if pl else None))
                continue
            if not is_closed(pl):
                g = dist(pl[0], pl[-1])
                if g <= join_tol:
                    issues.append(Issue(s.id, "gap", f"{s.name}: gap {g:.3f} mm (auto-closable)", pl[0]))
                else:
                    issues.append(Issue(s.id, "open", f"{s.name}: open path, ends {g:.1f} mm apart", pl[0]))
    # duplicate shapes: identical geometry at identical place
    seen: dict[tuple, str] = {}
    for s in shapes:
        key = tuple(tuple((round(x, 2), round(y, 2)) for x, y in pl) for pl in s.world())
        if key in seen:
            issues.append(Issue(s.id, "duplicate", f"{s.name}: duplicate of {seen[key]} (would cut twice)"))
        else:
            seen[key] = s.name
    return issues


def _join_polys(polys: list[Polyline], tol: float) -> tuple[list[Polyline], int]:
    """Chain open polylines whose endpoints meet within tol, then close near-closed ones."""
    closed = [pl for pl in polys if is_closed(pl)]
    open_ = [list(pl) for pl in polys if not is_closed(pl) and len(pl) >= 2]
    fixes = 0
    changed = True
    while changed:
        changed = False
        for i in range(len(open_)):
            a = open_[i]
            best = None
            for j in range(len(open_)):
                if i == j:
                    continue
                b = open_[j]
                for d, mode in ((dist(a[-1], b[0]), "ab"), (dist(a[-1], b[-1]), "ab_r"),
                                (dist(a[0], b[-1]), "ba"), (dist(a[0], b[0]), "ra_b")):
                    if d <= tol and (best is None or d < best[0]):
                        best = (d, j, mode)
            if best:
                _, j, mode = best
                b = open_[j]
                if mode == "ab":
                    merged = a + b[1:] if dist(a[-1], b[0]) < CLOSE_TOL else a + b
                elif mode == "ab_r":
                    merged = a + b[::-1]
                elif mode == "ba":
                    merged = b + a
                else:
                    merged = a[::-1] + b
                open_ = [p for k, p in enumerate(open_) if k not in (i, j)] + [merged]
                fixes += 1
                changed = True
                break
    result = list(closed)
    for pl in open_:
        g = dist(pl[0], pl[-1])
        if CLOSE_TOL < g <= tol and len(pl) > 2:
            pl = pl + [pl[0]]
            fixes += 1
        elif g <= CLOSE_TOL and len(pl) > 2:
            pl = pl[:-1] + [pl[0]]
        result.append(pl)
    return result, fixes


def repair(shapes: list[Shape], tol: float) -> tuple[list[Shape], list[str]]:
    """Join/close gaps inside each shape, drop tiny fragments and duplicate shapes."""
    log: list[str] = []
    out: list[Shape] = []
    seen = set()
    for s in shapes:
        polys = [pl for pl in s.polys if len(pl) >= 2 and poly_length(pl) >= 0.05]
        dropped = len(s.polys) - len(polys)
        if dropped:
            log.append(f"{s.name}: removed {dropped} tiny fragment(s)")
        polys, fixes = _join_polys(polys, tol)
        if fixes:
            log.append(f"{s.name}: joined/closed {fixes} gap(s)")
        if not polys:
            log.append(f"{s.name}: empty after cleanup, removed")
            continue
        s.polys = polys
        key = tuple(tuple((round(x, 2), round(y, 2)) for x, y in pl) for pl in s.world())
        if key in seen:
            log.append(f"{s.name}: duplicate removed")
            continue
        seen.add(key)
        out.append(s)
    out, cross = _join_across(out, tol)
    log += cross
    return out, log


def _join_across(shapes: list[Shape], tol: float) -> tuple[list[Shape], list[str]]:
    """Merge separate shapes whose open ends meet (e.g. one outline exported as several lines)."""
    ends = []   # (shape index, point)
    for i, s in enumerate(shapes):
        for pl in s.world():
            if not is_closed(pl):
                ends += [(i, pl[0]), (i, pl[-1])]
    parent = list(range(len(shapes)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for a in range(len(ends)):
        for b in range(a + 1, len(ends)):
            ia, ib = ends[a][0], ends[b][0]
            if ia != ib and dist(ends[a][1], ends[b][1]) <= tol:
                parent[find(ia)] = find(ib)
    groups: dict[int, list[int]] = {}
    for i in range(len(shapes)):
        groups.setdefault(find(i), []).append(i)
    log, out, done = [], [], set()
    for i, s in enumerate(shapes):
        if i in done:
            continue
        g = groups[find(i)]
        if len(g) == 1:
            out.append(s)
            continue
        members = [shapes[k] for k in g]
        merged, fixes = join_shapes(members, tol)
        merged.name = members[0].name
        done.update(g)
        out.append(merged)
        log.append(f"joined {len(g)} separate pieces into '{merged.name}' "
                   f"({merged.open_count()} open path(s) left)")
    return out, log


def join_shapes(shapes: list[Shape], tol: float) -> tuple[Shape, int]:
    """Merge several shapes (e.g. a cut outline split into separate SVG lines) into one, then join gaps."""
    polys = [pl for s in shapes for pl in s.world()]
    base = shapes[0]
    merged, fixes = _join_polys(polys, tol)
    return Shape(name=base.name + "+", polys=merged, preset=base.preset), fixes


ORDER_MODES = {
    "bottom_rl": "Bottom → top, right → left",
    "bottom_lr": "Bottom → top, left → right",
    "top_lr": "Top → bottom, left → right",
    "top_rl": "Top → bottom, right → left",
    "left_bu": "Left → right, bottom → top",
    "right_bu": "Right → left, bottom → top",
    "nearest": "Shortest travel (nearest next)",
}


def point_in_poly(pt: Point, pl: Polyline) -> bool:
    x, y = pt
    inside = False
    n = len(pl)
    for i in range(n - 1):
        (x1, y1), (x2, y2) = pl[i], pl[i + 1]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


class _Geo:
    """Per-shape geometry for containment tests, computed once (world copy, closed loops, areas, sample)."""
    __slots__ = ("big", "big_area", "max_closed", "sample")

    def __init__(self, s: Shape):
        world = s.world()
        loops = [pl for pl in world if is_closed(pl)]
        self.big = max(loops, key=poly_area) if loops else None
        self.big_area = poly_area(self.big) if loops else 0.0
        self.max_closed = max((poly_area(pl) for pl in loops), default=0)
        pts = [p for pl in world for p in pl]
        self.sample = pts[::max(1, len(pts) // 40)]


def _box_in(ob, ib) -> bool:
    return ob[0] <= ib[0] and ob[1] <= ib[1] and ob[2] >= ib[2] and ob[3] >= ib[3]


def _geo_contains(go: _Geo, gi: _Geo) -> bool:
    if go.big is None or go.big_area <= gi.max_closed:
        return False
    big = go.big
    return all(point_in_poly(p, big) for p in gi.sample)


def contains(outer: Shape, inner: Shape) -> bool:
    """True if every point of inner lies inside one of outer's closed loops (true geometry, not bounding box)."""
    ob, ib = outer.bbox(), inner.bbox()
    if not ob or not ib or not _box_in(ob, ib):
        return False
    return _geo_contains(_Geo(outer), _Geo(inner))


def _containment(shapes: list[Shape], boxes: list) -> list[list[int]]:
    """outers[j] = indexes of the shapes that contain shape j. A coarse grid over the bounding boxes finds the
    candidates, so this stays close to linear for files with thousands of parts (it was all-pairs)."""
    n = len(shapes)
    outers: list[list[int]] = [[] for _ in range(n)]
    valid = [i for i in range(n) if boxes[i]]
    if len(valid) < 2:
        return outers
    x0 = min(boxes[i][0] for i in valid); y0 = min(boxes[i][1] for i in valid)
    x1 = max(boxes[i][2] for i in valid); y1 = max(boxes[i][3] for i in valid)
    cell = max(x1 - x0, y1 - y0, 1e-6) / 64.0
    grid: dict[tuple[int, int], list[int]] = {}
    wide: list[int] = []                                   # shapes spanning many cells: checked against all
    for i in valid:
        b = boxes[i]
        ca, cb = int((b[0] - x0) / cell), int((b[2] - x0) / cell)
        ra, rb = int((b[1] - y0) / cell), int((b[3] - y0) / cell)
        if (cb - ca + 1) * (rb - ra + 1) > 256:
            wide.append(i)
            continue
        for cx in range(ca, cb + 1):
            for cy in range(ra, rb + 1):
                grid.setdefault((cx, cy), []).append(i)
    geo: dict[int, _Geo] = {}

    def g(i):
        r = geo.get(i)
        if r is None:
            r = geo[i] = _Geo(shapes[i])
        return r

    for j in valid:
        b = boxes[j]
        cands = grid.get((int((b[0] - x0) / cell), int((b[1] - y0) / cell)), [])
        for i in (cands + wide) if wide else cands:
            if i != j and _box_in(boxes[i], b) and _geo_contains(g(i), g(j)):
                outers[j].append(i)
    return outers


class _NearestGrid:
    """Ready shapes by position, for the "nearest" order: exact nearest-centre query, ties by original index."""

    def __init__(self, cell: float):
        self.cell = max(cell, 1e-6)
        self.cells: dict[tuple[int, int], set] = {}
        self.pts: dict[int, tuple[float, float]] = {}

    def _k(self, p):
        return int(math.floor(p[0] / self.cell)), int(math.floor(p[1] / self.cell))

    def add(self, i, p):
        self.pts[i] = p
        self.cells.setdefault(self._k(p), set()).add(i)

    def remove(self, i):
        p = self.pts.pop(i)
        c = self.cells[self._k(p)]
        c.discard(i)
        if not c:
            del self.cells[self._k(p)]

    def nearest(self, pos):
        if not self.pts:
            return None
        kx, ky = self._k(pos)
        best = None
        r = 0
        while True:
            for cx in range(kx - r, kx + r + 1):
                for cy in (range(ky - r, ky + r + 1) if cx in (kx - r, kx + r) else (ky - r, ky + r)):
                    for i in self.cells.get((cx, cy), ()):
                        q = self.pts[i]
                        d = math.hypot(pos[0] - q[0], pos[1] - q[1])
                        if best is None or (d, i) < best:
                            best = (d, i)
            if best is not None and r * self.cell > best[0]:      # every unseen point is farther
                return best[1]
            r += 1


def auto_order(shapes: list[Shape], presets: dict[str, Preset], mode: str = "bottom_rl",
               engrave_first: bool = True, band: float = 25.0) -> list[Shape]:
    """Spatial sweep in the chosen direction, with these rules, in this order:
    1. a shape is never cut before every shape inside it is done (parts can't drop or shift early);
    2. optionally, all fill-engraving runs before any line work;
    3. among the shapes that are free to go, lower style priority ("Order" in the style editor) runs first,
       so e.g. Score (20) comes before Cut (40).
    Ties go to the earlier shape in the list. Runs in about n·log n (heaps of ready shapes)."""
    import heapq
    if not shapes:
        return []
    n = len(shapes)
    boxes = [s.bbox() for s in shapes]
    outers = _containment(shapes, boxes)
    pending = [0] * n                                      # inner shapes not cut yet
    for j in range(n):
        for i in outers[j]:
            pending[i] += 1

    def group(s):
        p = presets.get(s.preset)
        return (0 if (engrave_first and p and p.mode == "fill") else 1, p.priority if p else 50)

    def sweep_key(b):
        cx = (b[0] + b[2]) / 2
        cy = (b[1] + b[3]) / 2
        bx, by = math.floor(b[1] / band), math.floor(b[0] / band)
        return {
            "bottom_rl": (bx, -cx), "bottom_lr": (bx, cx),
            "top_lr": (-math.floor(b[3] / band), cx), "top_rl": (-math.floor(b[3] / band), -cx),
            "left_bu": (by, cy), "right_bu": (-math.floor(b[2] / band), cy),
        }.get(mode, (bx, -cx))

    zero = (0, 0, 0, 0)
    groups = [group(s) for s in shapes]
    centre = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b in (bb or zero for bb in boxes)]
    nearest = mode == "nearest"
    heaps: dict[tuple, list] = {}
    grids: dict[tuple, _NearestGrid] = {}
    if nearest:
        valid = [b for b in boxes if b]
        span = max((max(b[2] for b in valid) - min(b[0] for b in valid)) if valid else 1.0,
                   (max(b[3] for b in valid) - min(b[1] for b in valid)) if valid else 1.0)
        cell = max(span / max(1.0, math.sqrt(n)), 1e-3)

    def release(i):
        gk = groups[i]
        if nearest:
            if gk not in grids:
                grids[gk] = _NearestGrid(cell)
            grids[gk].add(i, centre[i])
        else:
            heapq.heappush(heaps.setdefault(gk, []), (sweep_key(boxes[i] or zero), i))

    for i in range(n):
        if pending[i] == 0:
            release(i)
    out: list[Shape] = []
    done = [False] * n
    pos = (0.0, 0.0)
    while len(out) < n:
        live = [gk for gk, h in (grids.items() if nearest else heaps.items()) if (h.pts if nearest else h)]
        if live:
            gk = min(live)
            if nearest:
                nxt = grids[gk].nearest(pos)
                grids[gk].remove(nxt)
            else:
                nxt = heapq.heappop(heaps[gk])[1]
        else:                                              # containment cycle (can't happen; be safe)
            rest = [i for i in range(n) if not done[i]]
            gk = min(groups[i] for i in rest)
            rest = [i for i in rest if groups[i] == gk]
            nxt = min(rest, key=(lambda i: (math.hypot(pos[0] - centre[i][0], pos[1] - centre[i][1]), i))
                      if nearest else (lambda i: (sweep_key(boxes[i] or zero), i)))
        done[nxt] = True
        out.append(shapes[nxt])
        for i in outers[nxt]:
            pending[i] -= 1
            if pending[i] == 0 and not done[i]:
                release(i)
        if boxes[nxt]:
            pos = centre[nxt]
    return out


# --------------------------------------------------------------------------- project files
def save_project(path: str, shapes: list[Shape], doc=None) -> None:
    Path(path).write_text(json.dumps({"format": "edgeburn/2", "shapes": [s.to_dict() for s in shapes],
                                      "doc": doc.to_dict() if doc else None}), encoding="utf-8")


def load_project(path: str):
    from .doc import Doc
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    shapes = [Shape.from_dict(d) for d in data["shapes"]]
    doc = Doc.from_dict(data["doc"]) if data.get("doc") else Doc()
    doc.sync([s.id for s in shapes])
    return shapes, doc
