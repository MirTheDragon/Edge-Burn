"""Simulated GRBL laser you can connect Edge Burn to, over TCP (WiFi-like) or a serial port (USB-like).

  python sim/laser_sim.py tcp  --host 0.0.0.0 --port 8080 --latency 12 --jitter 10
  python sim/laser_sim.py serial                      (Linux/macOS: prints the pseudo-serial port to open)

TCP mode behaves like an Atomstack / MKS DLC32 ESP32 board: raw GRBL on port 8080, one client at a time
(a new connection replaces the old one), WiFi-like latency with occasional spikes, ESP3D [ESPxxx] commands.
Serial mode paces bytes at 115200 baud in both directions.
"""
from __future__ import annotations

import argparse
import os
import random
import select
import socket
import sys
import time
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim_grbl import SimGrbl  # noqa: E402
import _plat  # noqa: E402


def _dump_events(a, dev, now_sim, state):
    """--events FILE: the sim's safety log as JSON, refreshed ~4x a second (for the watchdog tests)."""
    if not a.events or now_sim - state.get("t", -1) < a.dump_interval:
        return
    state["t"] = now_sim
    import json
    tmp = a.events + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"now": now_sim, "events": dev.events, "burns": len(dev.burns), "last_burn_t": dev.last_burn_t,
                   "spindle": dev.modal["spindle"], "S": dev.modal["S"], "state": dev.state,
                   "starves": dev.starves, "pos": dev.belief,
                   # ground truth for safety checks
                   "beam": dev.beam, "beam_on_s": round(dev.beam_on_s, 3), "still_beam": dev.still_beam[-200:],
                   "still_total": dev.still_total(), "beam_log": dev.beam_log[-4000:],
                   "moving": dev.cur is not None and not (dev.hold and dev.state == "Hold:0"),
                   "wall0": state.setdefault("wall0", time.time() - now_sim), "wco": dev.wco,
                   "settings": {str(k): v for k, v in dev.settings.items()}}, f)
    _plat.replace_file(tmp, a.events)
    if a.burns and now_sim - state.get("tb", -9) >= 1.0:       # --burns FILE: every burned segment (plate check)
        state["tb"] = now_sim
        with open(a.burns + ".tmp", "w") as f:
            f.write(repr(dev.burns))
        _plat.replace_file(a.burns + ".tmp", a.burns)


def _control(a, dev, t, state):
    """--control FILE: each new line is an event from the machine side, applied once:
    hold / resume (the machine's own buttons, a door switch), stall N (no bytes either way for N s, link kept)."""
    if not a.control or t - state.get("ct", -1) < 0.05:
        return
    state["ct"] = t
    try:
        lines = open(a.control).read().splitlines()
    except OSError:
        return
    for ln in lines[state.get("cn", 0):]:
        w = ln.split()
        if not w:
            continue
        if w[0] == "hold":
            dev.receive(b"!", t)
            dev.events.append((round(t, 3), "machine_hold"))
        elif w[0] == "resume":
            dev.receive(b"~", t)
            dev.events.append((round(t, 3), "machine_resume"))
        elif w[0] == "stall":
            state["stall_until"] = t + float(w[1])
            dev.events.append((round(t, 3), "stall"))
        elif w[0] == "freeze":                       # firmware hangs for N s: outputs stay as they were
            dev.frozen = True
            state["thaw"] = t + float(w[1])
            dev.events.append((round(t, 3), "freeze"))
        elif w[0] == "brownout":                     # controller resets by itself (power dip)
            dev.power_reset(t)
            dev.events.append((round(t, 3), "brownout"))
    if dev.frozen and t >= state.get("thaw", 1e18):
        dev.frozen = False
    state["cn"] = len(lines)


VARIANTS = {            # firmware / machine variants (parameter sets, not copies of named firmware)
    "classic": {},
    "sparse_status": {"wco_every": 10},                       # WCO only in every 10th report, like real GRBL
    "factory_status": {"s10": 1, "wco_every": 10},            # GRBL's default $10=1: no Bf field until it's set
    "no_bf": {"bf": False, "wco_every": 10},                  # firmware that never reports buffer state
    "wpos": {"s10": 2, "wco_every": 10},                      # reports work position instead of machine position
    "big_buffers": {"rx": 1024, "planner": 35},
    "slow_decel": {"accel": 150.0},                           # heavy gantry: a feed hold takes up to ~0.7 s
    "laser_mode_off": {"laser_mode": False},                  # $32=0
}


def make_dev(a, **kw):
    v = dict(VARIANTS.get(a.variant, {}))
    v.update(kw)
    return SimGrbl(**v)


def run_tcp(a):
    _plat.fine_timers()
    dev = make_dev(a, homing=True, ip=a.host if a.host not in ("0.0.0.0", "") else "192.168.1.57")
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((a.host, a.port))
    srv.listen(4)
    srv.setblocking(False)
    rng = random.Random(1)
    client = None
    to_dev: deque = deque()          # (due, bytes)
    to_host: deque = deque()
    out = bytearray()
    dev.out = lambda b: out.extend(b)
    t0 = last = time.monotonic()

    def lat():
        d = a.latency + rng.uniform(0, a.jitter)
        if rng.random() < a.spike_rate:
            d += a.spike
        return d / 1000.0

    dump_state = {}
    print(f"laser sim listening on {a.host}:{a.port}", flush=True)
    while True:
        now = time.monotonic()
        socks = [srv] + ([client] if client else [])
        r, _, _ = select.select(socks, [], [], 0.001)
        if srv in r:
            c, addr = srv.accept()
            if client:
                client.close()                         # ESP32 boards: one client, newest wins
            client = c
            client.setblocking(False)
            to_dev.clear()
            to_host.clear()
            print(f"client {addr}", flush=True)
        if client and client in r:
            try:
                data = client.recv(4096)
            except OSError:
                data = b""
            if not data:
                client.close()
                client = None
            else:
                due = max(now + lat(), to_dev[-1][0] if to_dev else 0)
                to_dev.append((due, data))
        _control(a, dev, now - t0, dump_state)
        stalled = now - t0 < dump_state.get("stall_until", -1)
        while to_dev and to_dev[0][0] <= now and not stalled:
            dev.receive(to_dev.popleft()[1], now - t0)
        dev.step(now - t0, max(now - last, 1e-4))
        _dump_events(a, dev, now - t0, dump_state)
        last = now
        if out:
            due = max(now + lat(), to_host[-1][0] if to_host else 0)
            to_host.append((due, bytes(out)))
            out.clear()
        while to_host and to_host[0][0] <= now and not stalled:
            chunk = to_host.popleft()[1]
            if client:
                try:
                    client.sendall(chunk)
                except OSError:
                    pass


def _others_have_open(name) -> bool:
    """Does any process but this one have the serial port `name` open? (Linux /proc; own processes are enough.)"""
    me = str(os.getpid())
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or pid == me:
            continue
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                try:
                    if os.readlink(f"/proc/{pid}/fd/{fd}") == name:
                        return True
                except OSError:
                    pass
        except OSError:
            pass
    return False


def run_serial(a):
    import tty
    m, s = os.openpty()
    tty.setraw(m)
    tty.setraw(s)
    name = os.ttyname(s)
    if a.share_pty:                                   # let an unprivileged app user open it (exclusive-lock tests)
        os.chmod(name, 0o666)
    root = os.geteuid() == 0
    if root:
        os.close(s)                   # like a real USB port: only the app holds it (else Linux keeps its lock)
        s = None
    # Without root we keep our own handle on the port: an exclusive lock (TIOCEXCL) set by the app outlives the app
    # on a pty, and an unprivileged process can't re-open a locked port to unlock it. Through this handle we can,
    # once no other process has the port open any more (see the loop).
    print(f"SERIAL {name}", flush=True)
    if a.name_file:
        with open(a.name_file, "w") as f:
            f.write(name)
    dev = SimGrbl(homing=True)
    out = bytearray()
    dev.out = lambda b: out.extend(b)
    BPS = a.baud / 10.0
    t0 = last = time.monotonic()
    rx_free = tx_free = t0
    excl_clear_t = 0.0
    inq: deque = deque()
    dump_state = {}
    os.set_blocking(m, False)
    while True:
        now = time.monotonic()
        if s is not None and now - excl_clear_t > 0.2:
            excl_clear_t = now
            if not _others_have_open(name):            # the app is gone: a real port forgets its lock now
                try:
                    import fcntl
                    import termios
                    fcntl.ioctl(s, termios.TIOCNXCL)
                except OSError:
                    pass
        r, _, _ = select.select([m], [], [], 0.001)
        if m in r:
            try:
                data = os.read(m, 4096)
            except OSError:
                data = b""
                # nobody has the port open (the app died). A real USB serial device forgets an exclusive lock
                # (TIOCEXCL) on its last close; a pty keeps it while our end is open, so clear it ourselves.
                if now - excl_clear_t > 0.2:
                    excl_clear_t = now
                    try:
                        import fcntl
                        import termios
                        fd = os.open(name, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
                        fcntl.ioctl(fd, termios.TIOCNXCL)
                        os.close(fd)
                    except OSError:
                        pass
                time.sleep(0.002)
            for b in data:                             # each byte arrives after its time on the wire
                rx_free = max(rx_free, now) + 1 / BPS
                inq.append((rx_free, bytes([b])))
        while inq and inq[0][0] <= now:
            dev.receive(inq.popleft()[1], now - t0)
        dev.step(now - t0, max(now - last, 1e-4))
        _dump_events(a, dev, now - t0, dump_state)
        last = now
        if out and tx_free <= now:
            n = max(1, int((now - tx_free) * BPS) + 1) if tx_free < now else 1
            chunk = bytes(out[:n])
            del out[:n]
            try:
                os.write(m, chunk)
            except OSError:
                pass
            tx_free = now + len(chunk) / BPS


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["tcp", "serial"])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--latency", type=float, default=8.0, help="one-way base latency ms")
    ap.add_argument("--jitter", type=float, default=12.0, help="extra random latency ms")
    ap.add_argument("--spike", type=float, default=150.0, help="occasional WiFi spike ms")
    ap.add_argument("--spike-rate", type=float, default=0.02)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--name-file", default="")
    ap.add_argument("--events", default="", help="write the safety event log (JSON) here")
    ap.add_argument("--burns", default="", help="write every burned segment here (Python literal, ~1/s)")
    ap.add_argument("--dump-interval", type=float, default=0.25, help="seconds between --events refreshes")
    ap.add_argument("--share-pty", action="store_true", help="serial: make the port openable by any user")
    ap.add_argument("--control", default="",
                    help="tcp: file of machine-side events (hold / resume / stall N / freeze N / brownout)")
    ap.add_argument("--variant", default="classic", choices=sorted(VARIANTS), help="firmware / machine variant")
    a = ap.parse_args()
    run_tcp(a) if a.mode == "tcp" else run_serial(a)
