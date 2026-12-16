"""Edge Burn — laser control for GRBL machines, by Edge Kinetica (https://edgekinetica.com)."""
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "edgeburn", "assets")
LOG_DIR = os.path.join(os.path.expanduser("~"), ".edge_burn")


def _log_crash(text):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(os.path.join(LOG_DIR, "crash.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("\n=== %Y-%m-%d %H:%M:%S ===\n") + text)
    except OSError:
        pass


_GRBL = None      # set once the window exists, so a crash can still switch the laser off


def _excepthook(t, v, tb):
    # a desktop app has no console: unhandled errors go to ~/.edge_burn/crash.log
    _log_crash("".join(traceback.format_exception(t, v, tb)))
    # an unhandled error during a job: switch the laser off before anything else can go wrong
    try:
        g = _GRBL
        if g is not None and g._laser_may_be_on() and g.transport is not None:
            g.st._fault("crash", f"unhandled error: {t.__name__}", hold=False)   # stop feeding lines first
            g.stall.emergency_off(g.transport.raw_handle())
            _log_crash("laser switched off after the error above (feed hold, reset, M5)\n")
    except Exception:
        pass
    sys.__excepthook__(t, v, tb)


def splash_pixmap(version):
    from PySide6.QtCore import Qt, QRectF
    from PySide6.QtGui import QPixmap, QPainter, QColor, QFont, QPen, QLinearGradient
    w, h = 640, 380
    pm = QPixmap(w, h)
    pm.fill(QColor("#0f0f12"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.setPen(QPen(QColor("#6d0a14"), 2))
    p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 8, 8)
    logo = QPixmap(os.path.join(ASSETS, "logo_full.png"))
    if not logo.isNull():
        lg = logo.scaledToHeight(124, Qt.SmoothTransformation)
        p.drawPixmap(40 + (118 - lg.width()) // 2, 40, lg)
    f = QFont("Bahnschrift")
    f.setPointSize(34)
    f.setBold(True)
    f.setLetterSpacing(QFont.AbsoluteSpacing, 6)
    p.setFont(f)
    p.setPen(QColor("#e3122b"))
    p.drawText(QRectF(180, 52, 440, 60), Qt.AlignLeft | Qt.AlignVCenter, "EDGE BURN")
    f2 = QFont("Bahnschrift")
    f2.setPointSize(11)
    f2.setLetterSpacing(QFont.AbsoluteSpacing, 3)
    p.setFont(f2)
    p.setPen(QColor("#c4c4cc"))
    p.drawText(QRectF(184, 112, 440, 24), Qt.AlignLeft | Qt.AlignVCenter, f"LASER CONTROL  ·  v{version}")
    ek = QPixmap(os.path.join(ASSETS, "edgekinetica.png"))
    p.setPen(QColor("#6e6e78"))
    p.drawText(QRectF(0, 200, w, 20), Qt.AlignCenter, "by")
    if not ek.isNull():
        e = ek.scaledToWidth(270, Qt.SmoothTransformation)
        p.drawPixmap(int((w - e.width()) / 2), 226, e)
    p.setPen(QColor("#9a9aa6"))
    p.drawText(QRectF(0, h - 30, w, 20), Qt.AlignCenter, "edgekinetica.com")
    p.end()
    return pm


def main():
    sys.excepthook = _excepthook
    if sys.platform == "win32":
        try:      # own taskbar identity, so Windows shows the Edge Burn icon instead of Python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("EdgeKinetica.EdgeBurn")
        except Exception:
            pass
    from PySide6.QtWidgets import QApplication, QSplashScreen
    from PySide6.QtGui import QIcon
    from PySide6.QtCore import QTimer, Qt
    app = QApplication(sys.argv)
    app.setApplicationName("Edge Burn")
    app.setOrganizationName("Edge Kinetica")
    app.setOrganizationDomain("edgekinetica.com")
    icon = QIcon()
    for f in ("icon.ico", "icon.png"):
        if os.path.exists(os.path.join(ASSETS, f)):
            icon.addFile(os.path.join(ASSETS, f))
    app.setWindowIcon(icon)
    from edgeburn.main_window import VERSION
    splash = QSplashScreen(splash_pixmap(VERSION), Qt.WindowStaysOnTopHint)
    splash.show()
    app.processEvents()
    t0 = time.monotonic()
    from edgeburn import theme
    from edgeburn.model import load_app
    from edgeburn.main_window import MainWindow
    app.setStyle("Fusion")
    app.setStyleSheet(theme.apply(load_app().get("theme", "night")))
    w = MainWindow()
    global _GRBL
    _GRBL = w.grbl
    # Windows shutdown / logoff and any other way out: laser off first
    app.commitDataRequest.connect(lambda *_: w.grbl.shutdown())
    app.aboutToQuit.connect(w.grbl.shutdown)
    if len(sys.argv) > 1 and sys.argv[1].lower().endswith((".svg", ".eburn", ".ecut")):
        target = sys.argv[1]
        QTimer.singleShot(0, lambda: w.open_from_explorer(target))
    wait = max(0, int((1.6 - (time.monotonic() - t0)) * 1000))   # splash shows ~1.6 s in total

    def reveal():
        w.show()
        splash.finish(w)
    QTimer.singleShot(wait, reveal)
    sys.exit(app.exec())


def selftest() -> int:
    """Used by the installer: load every module the app needs, report, exit (no window)."""
    out = []
    try:
        import PySide6
        from PySide6 import QtCore, QtGui, QtWidgets, QtNetwork, QtSerialPort  # noqa: F401
        import svgelements  # noqa: F401
        import edgeburn.laser_safety, edgeburn.watchdog_proc, edgeburn.arm_dialog  # noqa: F401,E401
        import edgeburn.gcode_import, edgeburn.testgen, edgeburn.custom_buttons, edgeburn.laser_usage, edgeburn.sounds  # noqa: F401,E401
        import pyclipper  # noqa: F401
        sys.path.insert(0, HERE)
        import edgeburn.main_window, edgeburn.protocol, edgeburn.transport, edgeburn.discover  # noqa: F401,E401
        import tempfile
        import edgeburn.preview_worker as pw
        tmp = tempfile.mkdtemp()
        svg = os.path.join(tmp, "t.svg")
        with open(svg, "w") as f:                      # the preview process can draw a card on this PC
            f.write('<svg xmlns="http://www.w3.org/2000/svg" width="20mm" height="20mm" viewBox="0 0 20 20">'
                    '<rect x="2" y="2" width="16" height="16" fill="none" stroke="#000"/></svg>')
        res = pw.render(svg, os.path.join(tmp, "t.png"), {})
        if not res.get("ok"):
            raise RuntimeError(f"preview worker: {res}")
        from edgeburn.watchdog_proc import Heartbeat   # the watchdogs' shared heartbeat works here
        hb = Heartbeat(os.path.join(tmp, "hb.bin"), write=True)
        hb.write({"job": True})
        rd = Heartbeat(os.path.join(tmp, "hb.bin"), write=False)
        if rd.read()[1].get("job") is not True:
            raise RuntimeError("watchdog heartbeat file unreadable")
        rd.close()
        hb.close()
        out.append(f"ok  Python {sys.version.split()[0]}  PySide6 {PySide6.__version__}  Qt {QtCore.qVersion()}")
        code = 0
    except Exception:
        out.append(traceback.format_exc())
        code = 1
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(os.path.join(LOG_DIR, "selftest.log"), "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
    except OSError:
        pass
    print("\n".join(out))
    return code


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    try:
        main()
    except Exception:
        _log_crash(traceback.format_exc())
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox
            QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(None, "Edge Burn", "Edge Burn could not start.\n\nDetails were saved to:\n"
                                 + os.path.join(LOG_DIR, "crash.log"))
        except Exception:
            pass
        raise
