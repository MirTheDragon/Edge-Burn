"""Assemble a Windows CPython runtime from conda-forge package archives (download + unpack only)."""
import json, re, io, os, tarfile, zipfile, urllib.request, sys
from packaging.version import Version, InvalidVersion
from packaging.specifiers import SpecifierSet
import zstandard
OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/winpy"
pk = {}
for sub, f in (("win-64", "/tmp/win.json"), ("noarch", "/tmp/noarch.json")):
    d = json.load(open(f))
    for sec in ("packages", "packages.conda"):
        for fn, v in d.get(sec, {}).items():
            pk.setdefault(v["name"], []).append((fn, v, sub))
EXTRA = {"libpython": ("libpython-3.12.16-hfb4101e_0_cpython.conda",
                       {"name": "libpython", "version": "3.12.16", "build": "hfb4101e_0_cpython",
                        "depends": ["ucrt >=10.0.20348.0", "vc >=14.3,<15", "vc14_runtime >=14.44.35208"]}, "win-64")}
def V(s):
    try: return Version(s)
    except InvalidVersion: return Version("0")
def match(v, spec):
    parts = spec.split()
    if len(parts) == 1: return True
    ver = parts[1]; build = parts[2] if len(parts) > 2 else None
    if build and v["build"] != build: return False
    if re.match(r"^[\d.]+$", ver): return v["version"] == ver or v["version"].startswith(ver + ".")
    if ver.endswith(".*"): return v["version"].startswith(ver[:-2])
    try: return V(v["version"]) in SpecifierSet(ver.replace("a0", ""), prereleases=True)
    except Exception: return True
def best(spec):
    name = spec.split()[0]
    if name in EXTRA: return EXTRA[name]
    c = [x for x in pk.get(name, []) if match(x[1], spec)]
    if not c: raise SystemExit(f"no match {spec}")
    return max(c, key=lambda x: (V(x[1]["version"]), x[1].get("build_number", 0), x[0].endswith(".conda")))
want = ["python 3.12.16 hb12b558_0_cpython"]; chosen = {}
while want:
    s = want.pop(); n = s.split()[0]
    if n in chosen or n.startswith("__") or n == "pip": continue
    chosen[n] = best(s)
    want += [x for x in chosen[n][1].get("depends", []) if not x.split()[0].startswith("__")]
os.makedirs(OUT, exist_ok=True); os.makedirs("/tmp/condapk", exist_ok=True)
for n, (fn, v, sub) in sorted(chosen.items()):
    print(f"{n:16} {v['version']:14} {sub}/{fn}")
    p = f"/tmp/condapk/{fn}"
    if not os.path.exists(p):
        urllib.request.urlretrieve(f"https://conda.anaconda.org/conda-forge/{sub}/{fn}", p)
    if fn.endswith(".conda"):
        z = zipfile.ZipFile(p); inner = [x for x in z.namelist() if x.startswith("pkg-")][0]
        raw = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(z.read(inner)))
        tarfile.open(fileobj=raw, mode="r|").extractall(OUT, filter="data")
    else:
        tarfile.open(p, "r:bz2").extractall(OUT, filter="data")
print("extracted to", OUT)
