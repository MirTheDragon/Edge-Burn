"""Assemble the Windows payload for the Edge Burn installer.

  stage/
    Edge Burn.exe     launcher (installer/launcher.c)
    app/              main.py + edgeburn/ package + docs
    runtime/          CPython 3.12 for Windows (conda-forge build) + PySide6 (only the Qt parts Edge Burn uses)

Then verifies statically that every DLL any bundled module needs is either bundled or part of Windows.
usage: python build_payload.py <winpy dir> <wheels dir> <launcher exe> <stage dir>
"""
import fnmatch
import os
import re
import shutil
import subprocess
import sys
import zipfile

WINPY, WHEELS, LAUNCHER, STAGE = sys.argv[1:5]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RT = os.path.join(STAGE, "runtime")
APP = os.path.join(STAGE, "app")

shutil.rmtree(STAGE, ignore_errors=True)
os.makedirs(RT)

# ---------------------------------------------------------------- runtime
SKIP_TOP = {"include", "libs", "Tools", "Scripts", "info", "share", "conda-meta", "etc", "Library", "tcl"}
SKIP_LIB = {"test", "idlelib", "tkinter", "turtledemo", "lib2to3", "ensurepip", "venv", "pydoc_data",
            "site-packages", "__phello__", "unittest"}
for name in os.listdir(WINPY):
    src = os.path.join(WINPY, name)
    if name in SKIP_TOP or name.endswith(".pdb"):
        continue
    if os.path.isdir(src):
        if name == "Lib":
            os.makedirs(os.path.join(RT, "Lib"))
            for sub in os.listdir(src):
                if sub in SKIP_LIB:
                    continue
                s2 = os.path.join(src, sub)
                d2 = os.path.join(RT, "Lib", sub)
                (shutil.copytree if os.path.isdir(s2) else shutil.copy2)(s2, d2)
        else:
            shutil.copytree(src, os.path.join(RT, name),
                            ignore=shutil.ignore_patterns("*.pdb", "_tkinter*", "tcl*", "tk*"))
    else:
        shutil.copy2(src, os.path.join(RT, name))
# conda keeps zlib/openssl/ffi/expat/sqlite/lzma/bz2 DLLs in Library/bin: put them next to python.exe
for f in os.listdir(os.path.join(WINPY, "Library", "bin")):
    if f.lower().endswith(".dll") and not f.lower().startswith(("tcl", "tk")):
        shutil.copy2(os.path.join(WINPY, "Library", "bin", f), os.path.join(RT, f))
os.makedirs(os.path.join(RT, "Lib", "site-packages"))
# the app ships its own Python: ignore user site / env, compile on first run
with open(os.path.join(RT, "Lib", "site-packages", "README.txt"), "w") as f:
    f.write("Edge Burn bundled packages: PySide6 (Qt for Python), shiboken6, svgelements, pyclipper (Clipper by Angus Johnson, Boost licence).\n")

# ---------------------------------------------------------------- PySide6 (trimmed)
SP = os.path.join(RT, "Lib", "site-packages")
KEEP_PYD = {"QtCore", "QtGui", "QtWidgets", "QtNetwork", "QtSerialPort", "QtSvg"}
KEEP_QT = {"Qt6Core", "Qt6Gui", "Qt6Widgets", "Qt6Network", "Qt6SerialPort", "Qt6Svg"}
KEEP_PLUGINS = {"platforms/qwindows.dll", "styles/*", "imageformats/qico.dll", "imageformats/qsvg.dll",
                "imageformats/qjpeg.dll", "iconengines/*", "tls/*", "networkinformation/*"}
for whl in sorted(os.listdir(WHEELS)):
    if not whl.endswith(".whl") or "numpy" in whl:
        continue
    z = zipfile.ZipFile(os.path.join(WHEELS, whl))
    addons = "addons" in whl.lower()
    for n in z.namelist():
        base = os.path.basename(n)
        if addons:                     # from Addons we only need the serial port module
            if not (base in ("QtSerialPort.pyd", "Qt6SerialPort.dll")):
                continue
        if n.startswith("PySide6/"):
            rel = n[len("PySide6/"):]
            top = rel.split("/")[0]
            if top in ("qml", "translations", "metatypes", "typesystems", "include", "glue", "scripts",
                       "examples", "resources", "doc", "lib", "Qt"):
                continue
            if rel.endswith((".pyi", ".exe", ".pdb", ".lib")) or base == "opengl32sw.dll" \
                    or base.startswith("pyside6qml"):
                continue
            if rel.endswith(".pyd") and "/" not in rel and rel[:-4] not in KEEP_PYD:
                continue
            if base.startswith("Qt6") and base.endswith(".dll") and "/" not in rel and base[:-4] not in KEEP_QT:
                continue
            if top == "plugins":
                p = "/".join(rel.split("/")[1:])
                if not any(fnmatch.fnmatch(p, k) for k in KEEP_PLUGINS):
                    continue
        if n.endswith("/"):
            continue
        out = os.path.join(SP, *n.split("/"))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with z.open(n) as src, open(out, "wb") as dst:
            shutil.copyfileobj(src, dst)

# ---------------------------------------------------------------- app
os.makedirs(APP)
shutil.copy2(os.path.join(ROOT, "main.py"), APP)
shutil.copytree(os.path.join(ROOT, "edgeburn"), os.path.join(APP, "edgeburn"),
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
if os.path.isdir(os.path.join(ROOT, "docs")):   # the handbook (markdown + its screenshots)
    shutil.copytree(os.path.join(ROOT, "docs"), os.path.join(APP, "docs"))
for doc in ("README.md", "CHANGELOG.md", "SIMULATION.md", "LINK_TEST.md", "UI_TEST.md"):
    if os.path.exists(os.path.join(ROOT, doc)):
        shutil.copy2(os.path.join(ROOT, doc), APP)
shutil.copy2(LAUNCHER, os.path.join(STAGE, "Edge Burn.exe"))

# ---------------------------------------------------------------- static DLL closure check
SYSTEM = re.compile(r"^(api-ms-win-.*|ext-ms-.*|kernel32|user32|gdi32|advapi32|shell32|ole32|oleaut32|ws2_32|"
                    r"winmm|imm32|dwmapi|uxtheme|version|shlwapi|comdlg32|comctl32|winspool\.drv|setupapi|"
                    r"crypt32|bcrypt|ncrypt|secur32|iphlpapi|dnsapi|netapi32|userenv|wtsapi32|mpr|rpcrt4|"
                    r"d3d9|d3d11|d3d12|dxgi|dcomp|d2d1|dwrite|opengl32|glu32|msimg32|usp10|hid|cfgmgr32|"
                    r"authz|ntdll|msvcrt|powrprof|winhttp|wininet|wldap32|normaliz|shcore|propsys|"
                    r"dxva2|mf.*|evr|ucrtbase|vcruntime140.*|msvcp140.*|concrt140|python3.*|"
                    r"shiboken6.*|pyside6.*|bcryptprimitives|wintrust|cryptnet|sspicli|credui|"
                    r"gdiplus|windowscodecs|davclnt|netutils|srvcli|kernelbase|combase|"
                    r"apphelp|sechost|ntmarta|wsock32|mswsock|crypt.*|dbghelp|"
                    # part of Windows 10/11: ICU (since 1903), colour management, UI Automation, MSI, Direct3D
                    r"icuuc|icuin|icu|mscms|uiautomationcore|cabinet|msi|d3dcompiler_47)(\.dll)?$", re.I)
have = {}
for dp, _, fs in os.walk(STAGE):
    for f in fs:
        if f.lower().endswith((".dll", ".pyd", ".exe")):
            have.setdefault(f.lower(), os.path.join(dp, f))
missing = {}
for name, path in have.items():
    out = subprocess.run(["x86_64-w64-mingw32-objdump", "-p", path], capture_output=True, text=True).stdout
    for dll in re.findall(r"DLL Name: (\S+)", out):
        d = dll.lower()
        if d in have or SYSTEM.match(d):
            continue
        missing.setdefault(d, []).append(os.path.relpath(path, STAGE))
size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(STAGE) for f in fs)
print(f"stage: {STAGE}  {size / 1e6:.0f} MB, {sum(len(fs) for _, _, fs in os.walk(STAGE))} files")
if missing:
    print("MISSING DLLs:")
    for d, users in sorted(missing.items()):
        print(f"  {d}  ← {', '.join(users[:4])}")
    sys.exit(1)
print("DLL check: every import is bundled or a Windows system DLL")
