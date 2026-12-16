"""Preview cards: the cache rules and the worker process.

    python sim/preview_cache_test.py

- cards are kept only for visited folders, one cache folder each, one PNG per file version;
- a folder's cards are deleted once Edge Burn was used on PREVIEW_KEEP_DAYS (10) days without it being opened —
  many starts on one day count once, days without work don't count;
- cards of deleted files go when the folder is opened; a changed file shows its old (dated) card until the new one;
- the worker is its own process, renders smallest file first, and survives broken files.
"""
import os
import pathlib
import shutil
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
home = tempfile.mkdtemp()
os.environ["HOME"] = home
pathlib.Path.home = classmethod(lambda c: pathlib.Path(home))
passed = 0


def check(name, ok, detail=""):
    global passed
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        sys.exit(1)
    passed += 1


from PySide6.QtWidgets import QApplication            # noqa: E402
app = QApplication(sys.argv)
from edgeburn.explorer import PreviewCache, PreviewWorker   # noqa: E402

root = pathlib.Path(tempfile.mkdtemp()) / "previews"
proj, other = tempfile.mkdtemp(), tempfile.mkdtemp()


def svg(path, n, extra=""):
    pathlib.Path(path).write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" '
                                  'viewBox="0 0 100 100">' + "".join(
                                      f'<rect x="{i % 90}" y="{(i * 7) % 90}" width="5" height="5" fill="none" '
                                      f'stroke="#000"/>' for i in range(n)) + extra + "</svg>")


def day(n):                                            # an imaginary calendar: work day n
    return f"2027-01-{n:02d}"


# ------------------------------------------------------------------ 1. work-day eviction
c = PreviewCache(root, today=day(1))
c.visit(proj, [])
c.visit(other, [])
check("visited folders get a cache folder each", c.dir_for(proj).exists() and c.dir_for(other).exists())
for _ in range(5):                                     # five starts on the same day
    c = PreviewCache(root, today=day(1))
check("many starts on one day count as one work day", c.days.count(day(1)) == 1 and len(c.days) == 1)
for n in range(2, 11):                                 # nine more work days; 'other' is opened on day 5
    c = PreviewCache(root, today=day(n))
    if n == 5:
        c.visit(other, [])
check("after 9 more work days without opening it, a folder's cards are still there", c.dir_for(proj).exists())
c = PreviewCache(root, today=day(20))                  # days 11–19 nobody worked: they don't count
check("…the 10th work day without it deletes them (days off don't count)", not c.dir_for(proj).exists())
check("a folder opened more recently keeps its cards", c.dir_for(other).exists())

# ------------------------------------------------------------------ 2. versions and deleted files
shutil.rmtree(root, ignore_errors=True)
c = PreviewCache(root, today=day(1))
f1 = os.path.join(proj, "a.svg")
svg(f1, 5)
st = os.stat(f1)
k1 = c.key(f1, st, "scheme")
png1, _ = c.files(f1, k1)
c.visit(proj, ["a.svg"])
png1.write_bytes(b"png v1")
time.sleep(0.02)
svg(f1, 9)                                             # the file changes
k2 = c.key(f1, os.stat(f1), "scheme")
check("a changed file gets a new card key", k2 != k1)
check("…and its old card is found to show (dated) meanwhile", c.older(f1, k2) == png1)
c.files(f1, k2)[0].write_bytes(b"png v2")
c.prune_versions(f1, k2)
check("once the new card exists, older versions are removed", not png1.exists() and c.files(f1, k2)[0].exists())
c.visit(proj, [])                                      # a.svg was deleted
check("cards of files no longer in the folder go when it is opened", not c.files(f1, k2)[0].exists())

# ------------------------------------------------------------------ 3. the worker process
w = PreviewWorker()
order = []
w.done.connect(lambda p, k, res: order.append((os.path.basename(p), res)))
files = {"big.svg": 900, "small.svg": 3, "mid.svg": 80}
for name, n in files.items():
    svg(os.path.join(proj, name), n)
bad = os.path.join(proj, "broken.svg")
pathlib.Path(bad).write_text("<svg><rect")
outs = {}
for name in list(files) + ["broken.svg"]:
    path = os.path.join(proj, name)
    st = os.stat(path)
    outs[name] = os.path.join(proj, name + ".png")
    w.request(path, st.st_size, f"k-{name}", outs[name], {"colors": {}, "bg": "#141418"})
end = time.monotonic() + 60
while len(order) < 4 and time.monotonic() < end:
    app.processEvents()
    time.sleep(0.01)
names = [n for n, _ in order]
check("all four requests answered", len(order) == 4, str(names))
by_size = sorted(names, key=lambda n: os.path.getsize(os.path.join(proj, n)))
check("smallest file first", names == by_size, f"{names} (by size: {by_size})")
check("cards are PNG files", all(os.path.exists(outs[n]) and open(outs[n], "rb").read(4) == b"\x89PNG" for n in files))
res = dict(order)["broken.svg"]
check("a broken file is reported, not fatal", not res.get("ok") and "valid SVG" in res.get("error", ""), res.get("error"))
check("the worker is a separate process", w.proc is not None and w.proc.processId() not in (0, os.getpid()))
w.stop()
print(f"\n{passed} checks passed")
