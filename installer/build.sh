#!/usr/bin/env bash
# Build EdgeBurnSetup.exe on Linux (no Windows machine needed).
# needs: python3 (+ packaging, zstandard), nsis (makensis), mingw-w64, curl
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
BUILD="${BUILD:-$HERE/../build}"
mkdir -p "$BUILD/wheels"
# 1. Windows Python 3.12 runtime (conda-forge archives, unpacked — nothing is executed)
curl -s https://conda.anaconda.org/conda-forge/win-64/current_repodata.json -o /tmp/win.json
curl -s https://conda.anaconda.org/conda-forge/noarch/current_repodata.json -o /tmp/noarch.json
rm -rf "$BUILD/winpy" && python3 "$HERE/fetch_winpy.py" "$BUILD/winpy"
# 2. Windows wheels for Qt and the SVG parser
pip download --only-binary=:all: --platform win_amd64 --python-version 3.12 --no-deps \
    "PySide6-Essentials==6.12.1" "PySide6-Addons==6.12.1" "shiboken6==6.12.1" svgelements pyclipper -d "$BUILD/wheels"
# 3. launcher exe (icon + version info)
(cd "$HERE" && x86_64-w64-mingw32-windres launcher.rc -O coff -o "$BUILD/launcher.res")
x86_64-w64-mingw32-gcc -municode -mwindows -O2 -s "$HERE/launcher.c" "$BUILD/launcher.res" -o "$BUILD/Edge Burn.exe"
# 4. payload + DLL check, 5. installer
python3 "$HERE/build_payload.py" "$BUILD/winpy" "$BUILD/wheels" "$BUILD/Edge Burn.exe" "$BUILD/stage"
cd "$HERE" && makensis -V2 -DSTAGE="$BUILD/stage" -DOUTFILE="$BUILD/EdgeBurnSetup-1.0.0.exe" edgeburn.nsi
echo "built $BUILD/EdgeBurnSetup-1.0.0.exe"
