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
        cfg.update(json.loads(APP_FILE.read_text()))
    except Exception:
        pass
    if not cfg["profiles"]:
        prof = default_profile(bed_w=float(cfg.get("bed_w", 400.0)), bed_h=float(cfg.get("bed_h", 400.0)))
        prof["s_max"] = int(cfg.get("s_max", 1000))
        try:
            legacy = json.loads(PRESET_FILE.read_text())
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
    tmp.write_text(json.dumps(cfg, indent=2))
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
        return bbox(self.world())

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


def contains(outer: Shape, inner: Shape) -> bool:
    """True if every point of inner lies inside one of outer's closed loops (true geometry, not bounding box)."""
    ob, ib = outer.bbox(), inner.bbox()
    if not ob or not ib or not (ob[0] <= ib[0] and ob[1] <= ib[1] and ob[2] >= ib[2] and ob[3] >= ib[3]):
        return False
    loops = [pl for pl in outer.world() if is_closed(pl)]
    if not loops:
        return False
    pts = [p for pl in inner.world() for p in pl]
    step = max(1, len(pts) // 40)
    sample = pts[::step]
    big = max(loops, key=poly_area)
    if poly_area(big) <= max((poly_area(pl) for pl in inner.world() if is_closed(pl)), default=0):
        return False
    return all(point_in_poly(p, big) for p in sample)


def auto_order(shapes: list[Shape], presets: dict[str, Preset], mode: str = "bottom_rl",
               engrave_first: bool = True, band: float = 25.0) -> list[Shape]:
    """Spatial sweep in the chosen direction, with these rules, in this order:
    1. a shape is never cut before every shape inside it is done (parts can't drop or shift early);
    2. optionally, all fill-engraving runs before any line work;
    3. among the shapes that are free to go, lower style priority ("Order" in the style editor) runs first,
       so e.g. Score (20) comes before Cut (40)."""
    if not shapes:
        return []
    inside: dict[str, set] = {s.id: set() for s in shapes}     # s.id -> ids of shapes inside s
    for a in shapes:
        for b in shapes:
            if a is not b and contains(a, b):
                inside[a.id].add(b.id)

    def group(s):
        p = presets.get(s.preset)
        return (0 if (engrave_first and p and p.mode == "fill") else 1, p.priority if p else 50)

    def sweep_key(s):
        b = s.bbox() or (0, 0, 0, 0)
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        bx, by = math.floor(b[1] / band), math.floor(b[0] / band)
        return {
            "bottom_rl": (bx, -cx), "bottom_lr": (bx, cx),
            "top_lr": (-math.floor(b[3] / band), cx), "top_rl": (-math.floor(b[3] / band), -cx),
            "left_bu": (by, cy), "right_bu": (-math.floor(b[2] / band), cy),
        }.get(mode, (bx, -cx))

    done: set = set()
    out: list[Shape] = []
    remaining = list(shapes)
    pos = (0.0, 0.0)
    while remaining:
        ready = [s for s in remaining if inside[s.id] <= done or
                 all(i in done or i not in {r.id for r in remaining} for i in inside[s.id])]
        if not ready:                     # containment cycle (identical shapes) — fall back
            ready = remaining
        g = min(group(s) for s in ready)
        ready = [s for s in ready if group(s) == g]
        if mode == "nearest":
            def d(s):
                b = s.bbox() or (0, 0, 0, 0)
                return dist(pos, ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
            nxt = min(ready, key=d)
        else:
            nxt = min(ready, key=sweep_key)
        out.append(nxt)
        done.add(nxt.id)
        remaining.remove(nxt)
        b = nxt.bbox()
        if b:
            pos = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    return out


# --------------------------------------------------------------------------- project files
def save_project(path: str, shapes: list[Shape], doc=None) -> None:
    Path(path).write_text(json.dumps({"format": "edgeburn/2", "shapes": [s.to_dict() for s in shapes],
                                      "doc": doc.to_dict() if doc else None}))


def load_project(path: str):
    from .doc import Doc
    data = json.loads(Path(path).read_text())
    shapes = [Shape.from_dict(d) for d in data["shapes"]]
    doc = Doc.from_dict(data["doc"]) if data.get("doc") else Doc()
    doc.sync([s.id for s in shapes])
    return shapes, doc
