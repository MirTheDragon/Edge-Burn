"""Discover lasers: sweep the local network and USB for anything that is, or could be, a laser controller.

Network, for every IPv4 interface's /24 plus the usual laser access-point subnets:
  TCP 23    telnet GRBL (FluidNC, Grbl_ESP32, grblHAL, ESP3D)
  TCP 8080  raw GRBL socket (Atomstack, MKS DLC32 and similar ESP32 boards)
  TCP 80/81 web UI. ESP3D / FluidNC / Grbl_ESP32 pages are recognised, and ESP3D answers [ESP800] over HTTP
            without taking the board's single GRBL connection.
  hostnames fluidnc.local, grblesp.local, esp3d.local, atomstack.local …
  MAC       after the sweep the PC's ARP table is read: Espressif (ESP32/ESP8266) chips are flagged as possible
            laser boards even when no laser service answered.
USB: every serial port; GRBL is asked for status; CH340 / CP210x / FTDI / ESP32-USB chips are flagged.

Only laser controllers (GRBL answered or a laser web UI) and boards that could be one (ESP chip, laser USB
chip) are shown. Routers, printers and phones are left out unless "show everything" is ticked.
"""
from __future__ import annotations

import concurrent.futures as cf
import ipaddress
import re
import socket
import subprocess
import sys
import time
import urllib.request

from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
                               QTableWidgetItem, QHeaderView, QCheckBox, QProgressBar, QAbstractItemView,
                               QApplication)

from . import theme

PORTS = (23, 8080, 80, 81)
GRBL_PORTS = (23, 8080)
MDNS_NAMES = ("fluidnc.local", "grblesp.local", "esp3d.local", "atomstack.local", "grblhal.local",
              "laser.local", "mks.local")
WEB_SIGNS = {  # text in a web page → what it is
    "fluidnc": "FluidNC web UI", "grbl_esp32": "Grbl_ESP32 web UI", "esp3d": "ESP3D web UI",
    "grblhal": "grblHAL web UI", "laserbox": "LaserBox web UI", "atomstack": "Atomstack web UI",
    "mks dlc": "MKS DLC32 web UI", "lasergrbl": "laser controller web UI", "grbl": "GRBL web UI",
}
# Espressif Systems MAC prefixes (ESP8266 / ESP32 / -S2 / -S3 / -C3 …): a hint, not proof
ESPRESSIF_OUI = set("""
240AC4 246F28 24A160 24B2DE 24D7EB 2462AB 30AEA4 30C6F7 3C61 3C71BF 4C11AE 5CCF7F 600194 68C63A 7CDFA1
807D3A 84CCA8 84F3EB 8CAAB5 9097D5 98F4AB A020A6 A4CF12 A848FA AC67B2 B4E62D BCDDC2 BCFF4D C44F33 C45BBE
C8C9A3 CC50E3 D8A01D D8BFC0 DC4F22 E09806 E868E7 E8DB84 EC94CB ECFABC F008D1 F4CFA2 083AF2 0CB815 10521C
34865D 40F520 483FDA 48E729 58BF25 70B8F6 7821 84 7C9EBD 7C87CE 943CC6 94B97E A8032A B8D61A C049EF D48AFC
E05A1B E0E2E6 E465B8 EC6260 F412FA 34B472 3485 18 48275E 58CF79 60550F 64B708 68B6B3 744DBD 84F703 A0764E
C04E30 DC5475 ECDA3B F09E9E 1091A8 1C9DC2 3C8427 404CCA 543204 64E833 806599 8CCE4E A0A3B3 B48A0A C82E18
CC8DA2 D4D4DA E89F6D 2CF432 3CE90E 4022D8 4827E2 48CA43 543614 70041D 7C2C67 8CBFEA 9C9C1F A0B765 C8F09E
D4F98D E831CD F0F5BD
""".split())
USB_CHIPS = {(0x1A86, 0x7523): "CH340", (0x1A86, 0x55D4): "CH9102", (0x1A86, 0x7522): "CH340K",
             (0x10C4, 0xEA60): "CP210x", (0x0403, 0x6001): "FTDI", (0x0403, 0x6015): "FTDI",
             (0x2341, None): "Arduino", (0x303A, None): "ESP32 native USB", (0x0483, 0x5740): "STM32 VCP"}


def _oui(mac: str) -> bool:
    h = re.sub(r"[^0-9A-Fa-f]", "", mac).upper()
    return h[:6] in ESPRESSIF_OUI


def local_networks() -> list[tuple[str, str]]:
    """(network, label) for every IPv4 interface, as /24 around the PC's address."""
    from PySide6.QtNetwork import QNetworkInterface, QAbstractSocket
    nets = []
    for iface in QNetworkInterface.allInterfaces():
        fl = iface.flags()
        if not (fl & QNetworkInterface.IsUp) or fl & QNetworkInterface.IsLoopBack:
            continue
        for e in iface.addressEntries():
            ip = e.ip()
            if ip.protocol() != QAbstractSocket.IPv4Protocol:
                continue
            a = ip.toString()
            if a.startswith("169.254."):
                continue
            # VPN overlays (Tailscale/CGNAT 100.64/10, point-to-point tunnels): a laser board
            # can never sit there, and sweeping them doubles the scan time
            if ipaddress.ip_address(a) in ipaddress.ip_network("100.64.0.0/10") or fl & QNetworkInterface.IsPointToPoint:
                continue
            net = str(ipaddress.ip_network(a + "/24", strict=False))
            if net not in [n for n, _ in nets]:
                nets.append((net, f"{iface.humanReadableName()} ({a})"))
    return nets


def own_addresses() -> set[str]:
    from PySide6.QtNetwork import QNetworkInterface, QAbstractSocket
    return {a.toString() for a in QNetworkInterface.allAddresses() if a.protocol() == QAbstractSocket.IPv4Protocol}


def _tcp_ping(host, port, timeout=0.45):
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return (time.perf_counter() - t0) * 1000
    except OSError:
        return None


def _grbl_probe(host, port, timeout=1.6):
    """Open the socket, ask '?', return (is_grbl, info, ping_ms list)."""
    try:
        s = socket.create_connection((host, port), timeout=1.0)
    except OSError:
        return False, "", []
    s.settimeout(0.25)
    buf = b""
    pings = []
    end = time.monotonic() + timeout
    ok = False
    try:
        for i in range(4):
            t0 = time.perf_counter()
            s.sendall(b"?")
            got = False
            while time.monotonic() < end:
                try:
                    d = s.recv(1024)
                except socket.timeout:
                    continue
                if not d:
                    break
                buf += d
                if b">" in d or b"Grbl" in buf:
                    got = True
                    break
            if got and b"<" in buf:
                pings.append((time.perf_counter() - t0) * 1000)
                ok = True
            if not got:
                break
            time.sleep(0.05)
        if ok or b"Grbl" in buf:
            try:
                s.sendall(b"$I\n")
                t1 = time.monotonic() + 0.6
                while time.monotonic() < t1:
                    try:
                        d = s.recv(1024)
                    except socket.timeout:
                        continue
                    if not d:
                        break
                    buf += d
                    if b"ok" in d:
                        break
            except OSError:
                pass
    finally:
        s.close()
    txt = buf.decode("ascii", "ignore")
    info = ""
    m = re.search(r"\[VER:([^\]]*)\]", txt)
    if m:
        info = "GRBL " + m.group(1).strip(":")
    m2 = re.search(r"(Grbl[^\r\n\[]*)", txt)
    if not info and m2:
        info = m2.group(1).strip()
    if "FluidNC" in txt:
        info = (info + " · FluidNC").strip(" ·")
    st = re.search(r"<([A-Za-z]+)", txt)
    if st:
        info = (info + f" · {st.group(1)}").strip(" ·")
    return ok or "Grbl" in txt, info or "GRBL", pings


def _http_probe(host, port):
    """Returns (kind, detail) if the web page looks like a laser/CNC controller, else (None, title)."""
    base = f"http://{host}:{port}"
    try:
        req = urllib.request.Request(base + "/", headers={"User-Agent": "EdgeBurn-discover"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=1.5) as r:
            body = r.read(16384).decode("utf-8", "ignore")
            server = r.headers.get("Server", "")
    except Exception:
        return None, ""
    low = (body + " " + server).lower()
    title = re.search(r"<title>(.*?)</title>", body, re.I | re.S)
    title = title.group(1).strip()[:60] if title else ""
    kind = None
    for k, v in WEB_SIGNS.items():
        if k in low:
            kind = v
            break
    detail = title
    # ESP3D / Grbl_ESP32 command endpoint: firmware info without touching the GRBL socket
    try:
        req = urllib.request.Request(base + "/command?commandText=%5BESP800%5D")
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=1.5) as r:
            fw = r.read(2048).decode("utf-8", "ignore")
        if "FW version" in fw or "FW target" in fw:
            kind = kind or "ESP3D web UI"
            m = re.search(r"FW version:\s*([^#\n]+)", fw)
            t = re.search(r"FW target:\s*([^#\n]+)", fw)
            detail = " ".join(x for x in ((m.group(1).strip() if m else ""), (t.group(1).strip() if t else "")) if x)
    except Exception:
        pass
    return kind, detail


def _arp_table() -> dict[str, str]:
    cmds = [["arp", "-a"]] if sys.platform == "win32" else [["ip", "neigh"], ["arp", "-an"]]
    for c in cmds:
        try:
            out = subprocess.run(c, capture_output=True, text=True, timeout=4,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        except Exception:
            continue
        table = {}
        for ln in out.splitlines():
            ipm = re.search(r"(\d+\.\d+\.\d+\.\d+)", ln)
            mac = re.search(r"([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}", ln)
            if ipm and mac:
                table[ipm.group(1)] = mac.group(0).replace("-", ":").upper()
        if table:
            return table
    return {}


class DiscoverWorker(QThread):
    found = Signal(dict)
    progress = Signal(int, int, str)
    finished_scan = Signal(float)

    def __init__(self, exclude=(), usb=True, extra_hosts=(), nets=None, ports=PORTS):
        super().__init__()
        self.exclude = list(exclude)
        self.usb = usb
        self.extra_hosts = [h for h in extra_hosts if h]
        self.nets = nets
        self.ports = ports
        self.stop = False

    def _excluded(self, host, port):
        return any(e.get("kind") == "wifi" and e.get("host") == host and int(e.get("tcp_port", 23)) == port
                   for e in self.exclude)

    def run(self):
        t0 = time.monotonic()
        for e in self.exclude:                     # the laser Edge Burn is using right now
            if e.get("kind") == "usb":
                self.found.emit({"kind": "usb", "port": e["port"], "class": "laser", "what": "GRBL laser controller",
                                 "info": "connected in Edge Burn now", "ping": None})
            elif e.get("kind") == "wifi":
                self.found.emit({"kind": "wifi", "host": e["host"], "tcp_port": int(e.get("tcp_port", 23)),
                                 "class": "laser", "what": "GRBL laser controller",
                                 "info": "connected in Edge Burn now (not re-probed)",
                                 "ping": _tcp_ping(e["host"], 80) or None})
        import os
        mine = set() if os.environ.get("EDGEBURN_DISCOVER_SELF") else own_addresses()   # test hook
        nets = self.nets if self.nets is not None else [n for n, _ in local_networks()]
        hosts = []
        for n in nets:
            hosts += [str(h) for h in ipaddress.ip_network(n).hosts() if str(h) not in mine]
        for h in self.extra_hosts + list(MDNS_NAMES):
            try:
                ip = socket.gethostbyname(h.split(":")[0])
                if ip not in hosts and ip not in mine:
                    hosts.append(ip)
                    self.progress.emit(0, 1, f"resolved {h} → {ip}")
            except OSError:
                pass
        tasks = [(h, p) for h in hosts for p in self.ports]
        total = len(tasks)
        open_ports: dict[str, dict[int, float]] = {}
        done = 0
        with cf.ThreadPoolExecutor(max_workers=192) as ex:
            futs = {ex.submit(_tcp_ping, h, p): (h, p) for h, p in tasks}
            for f in cf.as_completed(futs):
                if self.stop:
                    break
                h, p = futs[f]
                ms = f.result()
                if ms is not None:
                    open_ports.setdefault(h, {})[p] = ms
                done += 1
                if done % 64 == 0 or done == total:
                    self.progress.emit(done, total, f"network: {done}/{total} probes, {len(open_ports)} hosts answered")
        arp = _arp_table()
        # identify
        jobs = []
        with cf.ThreadPoolExecutor(max_workers=24) as ex:
            for h, ports in open_ports.items():
                jobs.append(ex.submit(self._identify, h, ports, arp.get(h, "")))
            for h, mac in arp.items():
                if h not in open_ports and _oui(mac) and any(
                        ipaddress.ip_address(h) in ipaddress.ip_network(n) for n in nets):
                    jobs.append(ex.submit(self._identify, h, {}, mac))
            for f in cf.as_completed(jobs):
                for dev in f.result() or []:
                    self.found.emit(dev)
        if self.usb and not self.stop:
            self.progress.emit(total, total, "USB ports…")
            self._usb()
        self.finished_scan.emit(time.monotonic() - t0)

    def _identify(self, host, ports, mac):
        out = []
        esp = _oui(mac) if mac else False
        web = None
        for p in (80, 81):
            if p in ports:
                kind, detail = _http_probe(host, p)
                if kind:
                    web = (p, kind, detail)
                    break
        for p in GRBL_PORTS:
            if p not in ports:
                continue
            if self._excluded(host, p):
                out.append({"kind": "wifi", "host": host, "tcp_port": p, "class": "laser",
                            "what": "GRBL laser controller", "info": "connected in Edge Burn (not re-probed)",
                            "ping": ports[p], "mac": mac})
                continue
            ok, info, pings = _grbl_probe(host, p)
            if ok:
                ping = sorted(pings)[len(pings) // 2] if pings else ports[p]
                extra = f" · {web[1]} :{web[0]}" if web else ""
                out.append({"kind": "wifi", "host": host, "tcp_port": p, "class": "laser",
                            "what": "GRBL laser controller", "info": info + extra, "ping": ping, "mac": mac})
        if out:
            return out
        if web:
            return [{"kind": "web", "host": host, "tcp_port": web[0], "class": "laser-web", "what": web[1],
                     "info": web[2] or "web UI found; GRBL port not open (enable telnet / check port)",
                     "ping": ports.get(web[0]), "mac": mac}]
        if esp:
            return [{"kind": "web", "host": host, "tcp_port": None, "class": "esp",
                     "what": "ESP32/ESP8266 board (could be a laser)", "ping": min(ports.values()) if ports else None,
                     "info": "Espressif chip; open ports: " + (", ".join(map(str, sorted(ports))) or "none"),
                     "mac": mac}]
        return [{"kind": "other", "host": host, "tcp_port": None, "class": "other", "what": "other device",
                 "info": "open ports: " + ", ".join(map(str, sorted(ports))), "ping": min(ports.values()),
                 "mac": mac}]

    def _usb(self):
        from PySide6.QtSerialPort import QSerialPortInfo
        for p in QSerialPortInfo.availablePorts():
            if self.stop:
                return
            desc = (p.description() + " " + p.manufacturer()).strip()
            if any(w in (desc + p.portName()).lower() for w in ("bluetooth", "bth", "modem")):
                continue
            chip = ""
            if p.hasVendorIdentifier():
                vid, pid = p.vendorIdentifier(), p.productIdentifier() if p.hasProductIdentifier() else None
                chip = USB_CHIPS.get((vid, pid)) or USB_CHIPS.get((vid, None)) or ""
            in_use = any(e.get("kind") == "usb" and e.get("port") == p.portName() for e in self.exclude)
            if in_use:
                self.found.emit({"kind": "usb", "port": p.portName(), "class": "laser", "what": "GRBL laser controller",
                                 "info": "connected in Edge Burn (not re-probed)", "ping": None, "desc": desc})
                continue
            ok, info, pings = self._usb_grbl(p.portName())
            if ok:
                self.found.emit({"kind": "usb", "port": p.portName(), "class": "laser", "what": "GRBL laser controller",
                                 "info": f"{info} · {chip or desc}", "ping": sorted(pings)[len(pings) // 2] if pings
                                 else None, "desc": desc, "baud": 115200})
            elif chip:
                self.found.emit({"kind": "usb", "port": p.portName(), "class": "esp" if "ESP" in chip else "usbchip",
                                 "what": f"{chip} USB-serial (common on laser boards)",
                                 "info": "no GRBL answer at 115200 (busy, other baud, or not a laser)", "ping": None,
                                 "desc": desc})

    @staticmethod
    def _usb_grbl(name):
        if True:
            from PySide6.QtSerialPort import QSerialPort
            from PySide6.QtCore import QIODevice
            sp = QSerialPort()
            sp.setPortName(name)
            sp.setBaudRate(115200)
            if not sp.open(QIODevice.ReadWrite):
                return False, "", []
            sp.setDataTerminalReady(False)
            buf = b""
            pings = []
            end = time.monotonic() + 3.2          # Arduino-style boards reboot on open (~2 s)
            nxt = 0
            t0 = 0
            while time.monotonic() < end:
                if time.monotonic() >= nxt:
                    t0 = time.perf_counter()
                    sp.write(b"?")
                    sp.flush()
                    nxt = time.monotonic() + 0.4
                if sp.waitForReadyRead(50):
                    buf += bytes(sp.readAll())
                    if b">" in buf and b"<" in buf:
                        pings.append((time.perf_counter() - t0) * 1000)
                        if len(pings) >= 3:
                            break
                        buf = buf[buf.rfind(b">") + 1:] if len(pings) < 3 else buf
            sp.close()
            txt = buf.decode("ascii", "ignore")
            ok = bool(pings) or "Grbl" in txt
            m = re.search(r"(Grbl[^\r\n\[]*)", txt)
            return ok, (m.group(1).strip() if m else "GRBL"), pings
        return False, "", []


class DiscoverDialog(QDialog):
    COLS = ["", "Device", "Address", "Ping", "Firmware / evidence"]

    def __init__(self, win, parent=None):
        super().__init__(parent or win)
        self.win = win
        self.grbl = win.grbl
        self.setWindowTitle("Discover lasers")
        self.resize(980, 560)
        self.rows: list[dict] = []
        lay = QVBoxLayout(self)
        t = QLabel("DISCOVER LASERS")
        t.setProperty("role", "title")
        lay.addWidget(t)
        nets = local_networks()
        self.scope = QLabel("Scanning: " + (", ".join(f"{n} via {lbl}" for n, lbl in nets) or "no network") +
                            f"  ·  ports {', '.join(map(str, PORTS))}  ·  {', '.join(MDNS_NAMES[:3])}…  ·  USB")
        self.scope.setWordWrap(True)
        self.scope.setProperty("role", "sub")
        lay.addWidget(self.scope)
        opt = QHBoxLayout()
        self.usb_cb = QCheckBox("Probe USB ports")
        self.usb_cb.setChecked(True)
        self.all_cb = QCheckBox("Show everything that answered")
        self.all_cb.toggled.connect(self._refilter)
        opt.addWidget(self.usb_cb)
        opt.addWidget(self.all_cb)
        opt.addStretch()
        lay.addLayout(opt)
        self.bar = QProgressBar()
        self.bar.setFormat("%v / %m")
        lay.addWidget(self.bar)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 26)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.doubleClicked.connect(lambda _: self.connect_sel())
        lay.addWidget(self.table, 1)
        self.msg = QLabel("")
        self.msg.setProperty("role", "sub")
        lay.addWidget(self.msg)
        row = QHBoxLayout()
        self.scan_btn = QPushButton("Scan again")
        self.scan_btn.clicked.connect(self.scan)
        self.conn_btn = QPushButton("Connect")
        self.conn_btn.setProperty("accent", True)
        self.conn_btn.clicked.connect(self.connect_sel)
        self.web_btn = QPushButton("Open web UI")
        self.web_btn.clicked.connect(self.open_web)
        cp = QPushButton("Copy list")
        cp.clicked.connect(self.copy)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        for b in (self.scan_btn, self.conn_btn, self.web_btn, cp):
            row.addWidget(b)
        row.addStretch()
        row.addWidget(close)
        lay.addLayout(row)
        self.worker = None
        self.done = False
        QTimer.singleShot(50, self.scan)

    def scan(self):
        if self.worker and self.worker.isRunning():
            return
        self.rows = []
        self.table.setRowCount(0)
        self.done = False
        self.scan_btn.setEnabled(False)
        ex = [self.grbl.endpoint] if self.grbl.st.link_up and self.grbl.endpoint else []
        hint = self.win.cfg.get("wifi_host", "")
        self.worker = DiscoverWorker(exclude=ex, usb=self.usb_cb.isChecked(),
                                     extra_hosts=[hint.split(":")[0]] if hint else [])
        self.worker.found.connect(self._add)
        self.worker.progress.connect(self._progress)
        self.worker.finished_scan.connect(self._finished)
        self.msg.setText("searching…")
        self.worker.start()

    def _progress(self, done, total, text):
        if total:
            self.bar.setMaximum(total)
            self.bar.setValue(done)
        self.msg.setText(text)

    def _finished(self, secs):
        self.scan_btn.setEnabled(True)
        self.bar.setValue(self.bar.maximum())
        n = sum(1 for r in self.rows if r["class"] == "laser")
        m = sum(1 for r in self.rows if r["class"] in ("laser-web", "esp", "usbchip"))
        self.msg.setText(f"done in {secs:.1f} s — {n} laser controller(s), {m} possible board(s)"
                         + ("" if n or m else ". Nothing found: is the laser on, and on the same network?"))
        self.done = True

    def _add(self, dev):
        key = (dev.get("kind"), dev.get("host") or dev.get("port"), dev.get("tcp_port"))
        if any((r.get("kind"), r.get("host") or r.get("port"), r.get("tcp_port")) == key for r in self.rows):
            return
        self.rows.append(dev)
        self.rows.sort(key=lambda r: ({"laser": 0, "laser-web": 1, "esp": 2, "usbchip": 3}.get(r["class"], 9),
                                      r.get("host") or r.get("port") or ""))
        self._refilter()

    def _visible_rows(self):
        return [r for r in self.rows if self.all_cb.isChecked() or r["class"] != "other"]

    def _refilter(self):
        rows = self._visible_rows()
        self.table.setRowCount(len(rows))
        colors = {"laser": theme.RED, "laser-web": theme.WARN, "esp": theme.WARN, "usbchip": theme.TEXT_DIM,
                  "other": theme.TEXT_DIM}
        for i, r in enumerate(rows):
            if r["kind"] == "usb":
                addr = f"USB {r['port']}"
            elif r.get("tcp_port"):
                addr = f"{r['host']}:{r['tcp_port']}"
            else:
                addr = r["host"]
            if r.get("mac"):
                addr += f"   {r['mac']}"
            ping = f"{r['ping']:.0f} ms" if r.get("ping") is not None else "—"
            vals = ["●", r["what"], addr, ping, r.get("info", "")]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 0:
                    it.setForeground(QColor(colors.get(r["class"], theme.TEXT)))
                    it.setTextAlignment(Qt.AlignCenter)
                if c == 1 and r["class"] == "laser":
                    it.setForeground(QColor(theme.WHITE))
                self.table.setItem(i, c, it)

    def _selected(self):
        rows = self._visible_rows()
        i = self.table.currentRow()
        return rows[i] if 0 <= i < len(rows) else None

    def connect_sel(self):
        r = self._selected()
        if not r:
            return
        if r["class"] != "laser":
            self.msg.setText("That device didn't answer as GRBL. Open its web UI to enable the GRBL/telnet port, "
                             "or connect over USB.")
            return
        if r["kind"] == "usb":
            ep = {"kind": "usb", "port": r["port"], "baud": r.get("baud", 115200)}
        else:
            ep = {"kind": "wifi", "host": r["host"], "tcp_port": r["tcp_port"]}
            self.win.cfg["wifi_host"] = f"{r['host']}:{r['tcp_port']}"
        self.grbl.connect_to(ep)
        self.msg.setText(f"connecting to {ep.get('host') or ep.get('port')}…")

    def open_web(self):
        r = self._selected()
        if r and r.get("host"):
            from PySide6.QtGui import QDesktopServices
            from PySide6.QtCore import QUrl
            port = r["tcp_port"] if r["class"] == "laser-web" else 80
            QDesktopServices.openUrl(QUrl(f"http://{r['host']}:{port}/"))

    def copy(self):
        lines = []
        for r in self._visible_rows():
            addr = r.get("port") if r["kind"] == "usb" else f"{r['host']}:{r.get('tcp_port') or ''}"
            lines.append(f"{r['what']}\t{addr}\t{r.get('ping') or ''}\t{r.get('info', '')}\t{r.get('mac', '')}")
        QApplication.clipboard().setText("\n".join(lines))

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            self.worker.stop = True
            self.worker.wait(3000)
        super().closeEvent(e)
