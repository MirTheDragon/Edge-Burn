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


def _dump_events(a, dev, now_sim, state):
    """--events FILE: the sim's safety log as JSON, refreshed ~4x a second (for the watchdog tests)."""
    if not a.events or now_sim - state.get("t", -1) < 0.25:
        return
    state["t"] = now_sim
    import json
    tmp = a.events + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"now": now_sim, "events": dev.events, "burns": len(dev.burns), "last_burn_t": dev.last_burn_t,
                   "spindle": dev.modal["spindle"], "S": dev.modal["S"], "state": dev.state}, f)
    os.replace(tmp, a.events)


def run_tcp(a):
    dev = SimGrbl(homing=True, ip=a.host if a.host not in ("0.0.0.0", "") else "192.168.1.57")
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
        while to_dev and to_dev[0][0] <= now:
            dev.receive(to_dev.popleft()[1], now - t0)
        dev.step(now - t0, max(now - last, 1e-4))
        _dump_events(a, dev, now - t0, dump_state)
        last = now
        if out:
            due = max(now + lat(), to_host[-1][0] if to_host else 0)
            to_host.append((due, bytes(out)))
            out.clear()
        while to_host and to_host[0][0] <= now:
            chunk = to_host.popleft()[1]
            if client:
                try:
                    client.sendall(chunk)
                except OSError:
                    pass


def run_serial(a):
    import tty
    m, s = os.openpty()
    tty.setraw(m)
    tty.setraw(s)
    name = os.ttyname(s)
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
    inq: deque = deque()
    dump_state = {}
    os.set_blocking(m, False)
    while True:
        now = time.monotonic()
        r, _, _ = select.select([m], [], [], 0.001)
        if m in r:
            try:
                data = os.read(m, 4096)
            except OSError:
                data = b""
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
    a = ap.parse_args()
    run_tcp(a) if a.mode == "tcp" else run_serial(a)
