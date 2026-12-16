"""Auto order: the fast version (v1.6.1+) must give exactly the same cut order as the original all-pairs one
(sim/reference/auto_order_v160.py) — on real files, generated big files and random nested layouts, for every
order mode, with and without "engrave first". Also shows the speed-up.

    python sim/order_equiv_test.py
"""
import glob
import os
import tempfile
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import edgeburn.model as M                                     # noqa: E402
from edgeburn.svg_import import import_svg                      # noqa: E402
from reference.auto_order_v160 import auto_order as old         # noqa: E402
import make_huge_svgs                                           # noqa: E402

P = {"Cut": M.Preset("Cut", mode="line", priority=40), "Score": M.Preset("Score", mode="line", priority=20),
     "Engrave": M.Preset("Engrave", mode="fill", priority=10)}
MODES = ("bottom_rl", "bottom_lr", "top_lr", "top_rl", "left_bu", "right_bu", "nearest")


def rect(x, y, w, h):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]


sets = []
small = os.path.join(tempfile.gettempdir(), "edgeburn_huge_0.01")
if not os.path.isdir(small):
    make_huge_svgs.make(small, 0.01)
files = [os.path.join(HERE, "test_plate.svg")] + sorted(glob.glob(os.path.join(HERE, "ui_project", "*.svg"))) + \
    [os.path.join(small, f) for f in ("paths_200k.svg", "beziers_100k.svg", "layers_5000.svg")]
for f in files:
    sh, _, _ = import_svg(f)
    for i, s in enumerate(sh):
        s.preset = list(P)[i % 3]
    sets.append((os.path.basename(f), sh))
rnd = random.Random(9)
for k in range(30):                         # nested rectangles, ties, open paths, empty shapes, offsets
    sh = []
    for i in range(rnd.randint(1, 120)):
        x, y, w = rnd.choice([0, 10, 20, 50]) + rnd.random() * 30, rnd.random() * 200, rnd.choice([5, 10, 40, 100, 5])
        polys = [rect(x, y, w, w)] if rnd.random() < .8 else [[(x, y), (x + w, y + 3)]]
        if rnd.random() < .05:
            polys = []
        sh.append(M.Shape(f"s{i}", polys, rnd.choice(list(P)), rnd.choice([0, 0, 3.5]), 0))
    sets.append((f"random{k}", sh))
runs = bad = 0
t_old = t_new = 0.0
for name, sh in sets:
    for mode in MODES:
        for ef in (True, False):
            t = time.perf_counter()
            a = [s.id for s in old(sh, P, mode, ef, 25.0)]
            t_old += time.perf_counter() - t
            t = time.perf_counter()
            b = [s.id for s in M.auto_order(sh, P, mode, ef, 25.0)]
            t_new += time.perf_counter() - t
            runs += 1
            if a != b:
                bad += 1
                print(f"FAIL {name} mode={mode} engrave_first={ef}: order differs")
order_runs = runs
# kerf: loop depths (outline / hole) must match the original all-pairs version too
from edgeburn.kerf import loop_depths                           # noqa: E402
from reference.kerf_loop_depths_v160 import loop_depths as old_depths   # noqa: E402
from edgeburn.model import is_closed                            # noqa: E402
for name, sh in sets:
    loops = [pl for s in sh for pl in s.world() if len(pl) > 3 and is_closed(pl)]
    if not loops:
        continue
    runs += 1
    if loop_depths(loops) != old_depths(loops):
        bad += 1
        print(f"FAIL {name}: kerf loop depths differ")
big = max(len(s) for _, s in sets)
print(f"{runs - bad}/{runs} identical: {order_runs} cut orders ({len(sets)} layouts up to {big:,} shapes × "
      f"{len(MODES)} modes × 2; old {t_old:.1f} s, new {t_new:.2f} s) and {runs - order_runs} kerf layouts")
print(f"{runs - bad} checks passed")
sys.exit(1 if bad else 0)
