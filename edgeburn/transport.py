"""Byte transports (USB serial, WiFi telnet) and laser auto-discovery."""
from __future__ import annotations

import socket

from PySide6.QtCore import QObject, Signal, QTimer, QIODevice
from PySide6.QtNetwork import QTcpSocket, QAbstractSocket, QNetworkInterface, QHostAddress
from PySide6.QtSerialPort import QSerialPort, QSerialPortInfo

TELNET_PORT = 23
# Port 23 is telnet (FluidNC, Grbl_ESP32, grblHAL). Port 8080 is the raw GRBL socket used by MKS DLC32-style
# ESP32 boards, which includes the Atomstack A10/A20/X20 WiFi controllers.
GRBL_TCP_PORTS = (23, 8080)
# what the PC sees when it is joined to the laser's own access point
AP_HOSTS = ("192.168.4.1", "192.168.0.1")
SKIP_PORT_WORDS = ("bluetooth", "bth", "modem")


class Transport(QObject):
    data = Signal(bytes)
    opened = Signal()
    closed = Signal(str)
    kind = "?"

    def write(self, b: bytes): ...
    def close(self): ...
    def label(self) -> str: return "?"
    def raw_handle(self):
        """(kind, OS handle) for the laser-safety watchdog, which writes 'laser off' from its own thread
        straight to the OS when the UI thread is frozen. None if not open."""
        return None


class SerialTransport(Transport):
    kind = "usb"

    def __init__(self, port: str, baud: int):
        super().__init__()
        self.port_name, self.baud = port, baud
        self.p = QSerialPort()
        self.p.readyRead.connect(lambda: self.data.emit(bytes(self.p.readAll())))
        self.p.errorOccurred.connect(self._err)
        self._closed = False

    def open(self) -> bool:
        self.p.setPortName(self.port_name)
        self.p.setBaudRate(self.baud)
        if not self.p.open(QIODevice.ReadWrite):
            return False
        # GRBL does not need DTR; keeping it low avoids some auto-reset circuits on reconnect
        self.p.setDataTerminalReady(False)
        QTimer.singleShot(0, self.opened.emit)
        return True

    def _err(self, e):
        if e in (QSerialPort.ResourceError, QSerialPort.PermissionError, QSerialPort.DeviceNotFoundError) \
                and not self._closed:
            self._finish(f"USB error: {self.p.errorString()}")

    def _finish(self, reason):
        if self._closed:
            return
        self._closed = True
        try:
            if self.p.isOpen():
                self.p.close()
        except RuntimeError:
            return
        self.closed.emit(reason)

    def write(self, b: bytes):
        if self.p.isOpen():
            self.p.write(b)

    def close(self):
        self._finish("closed")

    def label(self):
        return f"USB {self.port_name} @ {self.baud}"

    def raw_handle(self):
        try:
            return ("serial", int(self.p.handle())) if self.p.isOpen() else None
        except (RuntimeError, TypeError, ValueError):
            return None


class TcpTransport(Transport):
    kind = "wifi"

    def __init__(self, host: str, port: int = TELNET_PORT):
        # (Atomstack / MKS DLC32 boards answer on 8080)
        super().__init__()
        self.host, self.port = host, port
        self.s = QTcpSocket()
        self.s.readyRead.connect(lambda: self.data.emit(bytes(self.s.readAll())))
        self.s.connected.connect(self._on_connected)
        self.s.disconnected.connect(lambda: self._finish("WiFi connection closed"))
        self.s.errorOccurred.connect(lambda e: self._finish(f"WiFi error: {self.s.errorString()}"))
        self._closed = False
        self._timeout = QTimer(self, singleShot=True, interval=3000)
        self._timeout.timeout.connect(lambda: self._finish("WiFi connect timeout"))

    def open(self) -> bool:
        self.s.connectToHost(self.host, self.port)
        self._timeout.start()
        return True

    def _on_connected(self):
        self._timeout.stop()
        self.s.setSocketOption(QAbstractSocket.LowDelayOption, 1)
        self.s.setSocketOption(QAbstractSocket.KeepAliveOption, 1)
        self.opened.emit()

    def _finish(self, reason):
        if self._closed:
            return
        self._closed = True
        try:
            self._timeout.stop()
            self.s.abort()              # RST: drop anything still queued so stale bytes can never arrive later
        except RuntimeError:            # Qt object already gone (app shutdown)
            return
        self.closed.emit(reason)

    def write(self, b: bytes):
        if self.s.state() == QAbstractSocket.ConnectedState:
            self.s.write(b)
            self.s.flush()

    def close(self):
        self._finish("closed")

    def label(self):
        return f"WiFi {self.host}:{self.port}"

    def raw_handle(self):
        try:
            fd = int(self.s.socketDescriptor())
            return ("tcp", fd) if fd > 0 and self.s.state() == QAbstractSocket.ConnectedState else None
        except (RuntimeError, TypeError, ValueError):
            return None


def make_transport(ep: dict) -> Transport:
    if ep["kind"] == "usb":
        return SerialTransport(ep["port"], int(ep.get("baud", 115200)))
    return TcpTransport(ep["host"], int(ep.get("tcp_port", TELNET_PORT)))


def endpoint_label(ep: dict) -> str:
    if ep["kind"] == "usb":
        return f"USB {ep['port']}" + (f"  {ep.get('desc', '')}" if ep.get("desc") else "")
    return f"WiFi {ep['host']}" + (f":{ep['tcp_port']}" if ep.get("tcp_port", 23) != 23 else "")


# ====================================================================== discovery
class Probe(QObject):
    """Open an endpoint, ask '?', and see if a GRBL-style controller answers."""
    done = Signal(object, bool, str)          # endpoint, ok, info

    def __init__(self, ep: dict, timeout_ms: int):
        super().__init__()
        self.ep = ep
        self.buf = b""
        self.t = make_transport(ep)
        self.t.data.connect(self._data)
        self.t.opened.connect(self._opened)
        self.t.closed.connect(lambda r: self._end(False, r))
        self.timer = QTimer(self, singleShot=True, interval=timeout_ms)
        self.timer.timeout.connect(lambda: self._end(False, "no answer"))
        self.poll = QTimer(self, interval=400)
        self.poll.timeout.connect(lambda: self.t.write(b"?"))
        self.finished = False

    def start(self):
        self.timer.start()
        if not self.t.open():
            QTimer.singleShot(0, lambda: self._end(False, "cannot open"))

    def _opened(self):
        self.t.write(b"?")
        self.poll.start()

    def _data(self, b):
        self.buf += b
        txt = self.buf.decode("ascii", "ignore")
        if "<" in txt and "|" in txt and ">" in txt or "Grbl" in txt or "FluidNC" in txt:
            info = ""
            for ln in txt.splitlines():
                if ln.startswith("Grbl") or "FluidNC" in ln:
                    info = ln.strip()
            self._end(True, info or "GRBL")

    def _end(self, ok, info):
        if self.finished:
            return
        self.finished = True
        self.timer.stop()
        self.poll.stop()
        try:
            self.t.closed.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.t.close()
        self.done.emit(self.ep, ok, info)


class Scanner(QObject):
    """Finds the laser: every USB serial port (except Bluetooth), then the WiFi hint hosts, then a sweep of the
    local /24 network for telnet (port 23)."""
    found = Signal(object)
    progress = Signal(str)
    finished = Signal(list)

    def __init__(self):
        super().__init__()
        self.active = False
        self.results: list[dict] = []
        self.probes: list[Probe] = []
        self.sockets: list[QTcpSocket] = []

    def scan(self, usb=True, wifi=True, baud=115200, hosts=(), stop_on_first=True, exclude=()):
        if self.active:
            return
        self.active = True
        # endpoints already in use are never probed: many WiFi boards accept one client only, and a second
        # connection would kick the live one
        self.exclude = [dict(e) for e in exclude if e]
        self.results = []
        self.stop_on_first = stop_on_first
        self.want_wifi = wifi
        self.hosts = [h for h in hosts if h]
        self.baud = baud
        if usb:
            self._scan_usb()
        else:
            self._scan_wifi_hints()

    def stop(self):
        self.active = False
        for s in self.sockets:
            s.abort()
        self.sockets = []
        for p in self.probes:
            p._end(False, "stopped")
        self.probes = []

    # ------------------------------------------------------------- USB
    def _scan_usb(self):
        ports = [p for p in QSerialPortInfo.availablePorts()
                 if not any(w in (p.description() + p.portName()).lower() for w in SKIP_PORT_WORDS)]
        self.progress.emit(f"scanning {len(ports)} USB port(s)…")
        eps = [{"kind": "usb", "port": p.portName(), "baud": self.baud, "desc": p.description()} for p in ports]
        self._run_probes(eps, 3200, self._scan_wifi_hints if self.want_wifi else self._finish)

    # ------------------------------------------------------------- WiFi
    def _scan_wifi_hints(self):
        if not self.active:
            return
        eps = []
        for h in list(self.hosts) + list(AP_HOSTS):
            host, _, port = h.partition(":")
            ports = [int(port)] if port else GRBL_TCP_PORTS
            for pt in ports:
                ep = {"kind": "wifi", "host": host, "tcp_port": pt}
                if ep not in eps:
                    eps.append(ep)
        if not eps:
            self._sweep()
            return
        self.progress.emit("trying known WiFi hosts…")
        self._run_probes(eps, 2500, self._sweep)

    def _sweep(self):
        if not self.active:
            return
        targets = []
        for iface in QNetworkInterface.allInterfaces():
            flags = iface.flags()
            if not (flags & QNetworkInterface.IsUp) or flags & QNetworkInterface.IsLoopBack:
                continue
            for e in iface.addressEntries():
                ip = e.ip()
                if ip.protocol() != QAbstractSocket.IPv4Protocol or e.prefixLength() < 16:
                    continue
                me = ip.toString()
                base = me.rsplit(".", 1)[0]
                targets += [f"{base}.{i}" for i in range(1, 255) if f"{base}.{i}" != me]
        targets = list(dict.fromkeys(targets))[:1024]
        if not targets:
            self._finish()
            return
        self.progress.emit(f"sweeping {len(targets)} WiFi addresses (ports {', '.join(map(str, GRBL_TCP_PORTS))})…")
        self.open_hosts = []
        self.pending = len(targets) * len(GRBL_TCP_PORTS)
        # open the sockets a batch per event-loop turn: one long loop of Qt calls freezes the window when a
        # background thread competes for Python's lock (each call can wait for a hand-over)
        self._sweep_todo = [(h, pt) for h in targets for pt in GRBL_TCP_PORTS]
        self._sweep_batch()

    def _sweep_batch(self):
        if not self.active:
            return
        batch, self._sweep_todo = self._sweep_todo[:16], self._sweep_todo[16:]
        for h, pt in batch:
            if self._excluded({"kind": "wifi", "host": h, "tcp_port": pt}):
                self.pending -= 1
                continue
            s = QTcpSocket(self)
            s.connected.connect(lambda s=s, h=h, pt=pt: self._sweep_hit(s, (h, pt)))
            s.errorOccurred.connect(lambda _e, s=s: self._sweep_miss(s))
            QTimer.singleShot(1200, lambda s=s: self._sweep_miss(s))
            s.connectToHost(h, pt)
            self.sockets.append(s)
        if self._sweep_todo:
            QTimer.singleShot(0, self._sweep_batch)
        elif self.pending == 0:
            self._finish()

    def _sweep_hit(self, s, h):
        self.open_hosts.append(h)
        self._sweep_miss(s)

    def _sweep_miss(self, s):
        if getattr(s, "_done", False):
            return
        s._done = True
        s.abort()
        self.pending -= 1
        if self.pending == 0 and self.active:
            self.sockets = []
            eps = [{"kind": "wifi", "host": h, "tcp_port": pt} for h, pt in self.open_hosts]
            if eps:
                self._run_probes(eps, 2500, self._finish)
            else:
                self._finish()

    # ------------------------------------------------------------- common
    def _excluded(self, ep):
        for x in getattr(self, "exclude", []):
            if x.get("kind") == ep["kind"] and (
                    (ep["kind"] == "usb" and x.get("port") == ep.get("port")) or
                    (ep["kind"] == "wifi" and x.get("host") == ep.get("host")
                     and int(x.get("tcp_port", 23)) == int(ep.get("tcp_port", 23)))):
                return True
        return False

    def _run_probes(self, eps, timeout, then):
        eps = [e for e in eps if not self._excluded(e)]
        if not eps:
            then()
            return
        left = {"n": len(eps)}

        def done(ep, ok, info):
            left["n"] -= 1
            if ok and self.active:
                ep = dict(ep, info=info)
                self.results.append(ep)
                self.found.emit(ep)
                if self.stop_on_first:
                    self._finish()
                    return
            if left["n"] == 0 and self.active:
                then()

        for ep in eps:
            p = Probe(ep, timeout)
            p.done.connect(done)
            self.probes.append(p)
            p.start()

    def _finish(self):
        if not self.active:
            return
        self.active = False
        for p in self.probes:
            if not p.finished:
                p._end(False, "scan finished")
        self.probes = []
        self.finished.emit(self.results)
