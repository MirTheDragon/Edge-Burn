"""The auto_order() used up to v1.6.0 (all-pairs containment, O(n²)–O(n³)). Kept as the reference that the
fast version must match exactly: sim/order_equiv_test.py."""
import math
from edgeburn.model import Shape, Preset, dist, is_closed, poly_area, point_in_poly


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


