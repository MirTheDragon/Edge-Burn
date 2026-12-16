"""Edge Burn preview worker: a separate, low-priority process that renders file-card pictures.

Started by the Files tab (explorer.PreviewWorker). It reads one JSON request per line on stdin:
    {"id": n, "path": file, "out": png path, "scheme": {colours…}}
renders the file into a small PNG (written atomically to "out") and answers one JSON line on stdout:
    {"id": n, "ok": true}   or   {"id": n, "ok": false, "error": "...", "too_big": bool, "points": n, "what": "..."}
Being its own process, nothing it does — parsing a huge file, a long draw call, garbage collection — can freeze
Edge Burn's window, its streamer or the laser watchdog (inside one process they would all share Python's lock).
It lowers its own priority, so the laser job always comes first. No Qt application is needed: it only draws into
an image (the window draws any error text itself).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

THUMB_W, THUMB_H = 176, 118
GCODE_EXTS = (".nc", ".gcode", ".gc", ".ngc", ".tap", ".cnc")


def lower_priority():
    try:
        if sys.platform == "win32":
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.SetPriorityClass(k32.GetCurrentProcess(), 0x00000040)       # IDLE_PRIORITY_CLASS
        else:
            os.nice(15)
    except Exception:
        pass


def render(path: str, out: str, scheme: dict) -> dict:
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QImage, QPainter, QPen, QColor
    from edgeburn import theme
    from edgeburn.svg_import import TooBig
    if scheme.get("theme") and scheme["theme"] != theme.NAME:
        theme.apply(scheme["theme"])          # this process has its own copy of the theme: match the window's
    try:
        if path.lower().endswith(GCODE_EXTS):
            from edgeburn.gcode_import import load_gcode, PREVIEW_MAX_LINES
            imp = load_gcode(path, max_lines=PREVIEW_MAX_LINES)
            shapes, doc = imp.shapes, imp.doc
        elif path.lower().endswith((".eburn", ".ecut")):
            from edgeburn.model import load_project
            shapes, doc = load_project(path)
        else:
            from edgeburn.svg_import import import_svg, PREVIEW_MAX_POINTS
            shapes, _, doc = import_svg(path, max_points=PREVIEW_MAX_POINTS)
    except TooBig as e:
        return {"ok": False, "too_big": True, "points": e.points, "error": str(e),
                "what": "lines" if "lines" in str(e) else "shapes" if "shapes" in str(e) else "points"}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    img = QImage(THUMB_W, THUMB_H, QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor(scheme.get("bg", theme.BG0)))
    polys = []
    colors, skip = scheme.get("colors", {}), scheme.get("skip", ())
    node = doc.node_colors(list(scheme["groups"])) if scheme.get("by_group") and scheme.get("groups") else {}
    for s in shapes:
        if not doc.visible(s.id, s.visible):
            continue
        pre = getattr(s, "preset", "")
        col = theme.style_color(colors.get(pre, theme.SEL))
        if pre not in skip and s.id in node:                    # same colours as the main window
            col = node[s.id]
        polys += [(col, pl) for pl in s.world()]
    pts = [p for _, pl in polys for p in pl]
    if pts:
        x0 = min(p[0] for p in pts); x1 = max(p[0] for p in pts)
        y0 = min(p[1] for p in pts); y1 = max(p[1] for p in pts)
        pad = 8
        sc = min((THUMB_W - 2 * pad) / max(x1 - x0, 1e-6), (THUMB_H - 2 * pad) / max(y1 - y0, 1e-6))
        ox = (THUMB_W - (x1 - x0) * sc) / 2
        oy = (THUMB_H - (y1 - y0) * sc) / 2
        lines = {}
        for col, pl in polys:                                   # decimate to the card's pixels: fast to draw
            dots, lx, ly = [], None, None
            for x, y in pl:
                px, py = ox + (x - x0) * sc, THUMB_H - (oy + (y - y0) * sc)
                if lx is None or abs(px - lx) + abs(py - ly) >= 0.6:
                    dots.append(QPointF(px, py))
                    lx, ly = px, py
            if len(dots) == 1:
                dots.append(QPointF(dots[0].x() + 0.5, dots[0].y()))
            lines.setdefault(col, []).append(dots)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        for col, pls in lines.items():
            p.setPen(QPen(QColor(col), 1.1))
            for d in pls:
                p.drawPolyline(d)
        p.end()
    tmp = out + ".tmp.png"
    if not img.save(tmp, "PNG"):
        return {"ok": False, "error": "could not write the preview"}
    from edgeburn.fsutil import replace
    replace(tmp, out)                       # (retries: the window may be reading the old picture)
    return {"ok": True}


def main():
    lower_priority()
    for raw in sys.stdin.buffer:
        try:
            req = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            continue
        if req.get("quit"):
            return
        try:
            res = render(req["path"], req["out"], req.get("scheme") or {})
        except Exception as e:                                   # never die on one bad file
            res = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
        res["id"] = req.get("id")
        sys.stdout.write(json.dumps(res) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
