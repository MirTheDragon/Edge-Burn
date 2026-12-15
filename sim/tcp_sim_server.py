"""Simulated GRBL laser on a TCP port (like FluidNC telnet), for end-to-end tests of the real app.

python sim/tcp_sim_server.py [port] [drop_after_s] [down_s]
drop_after_s: once a job is streaming, cut the client connection after this many seconds (0 = never),
then refuse connections for down_s seconds.
"""
import socket
import sys
import time
import select
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim_grbl import SimGrbl  # noqa: E402

port = int(sys.argv[1]) if len(sys.argv) > 1 else 2323
drop_after = float(sys.argv[2]) if len(sys.argv) > 2 else 0
down_s = float(sys.argv[3]) if len(sys.argv) > 3 else 3

dev = SimGrbl(homing=True)
srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", port))
srv.listen(4)
srv.setblocking(False)
client = None
t0 = time.monotonic()
job_start = None
dropped = False
down_until = 0
outbuf = bytearray()
dev.out = lambda b: outbuf.extend(b)
last = time.monotonic()
BURNS = os.path.join(os.path.dirname(__file__), "tcp_sim_burns.log")
open(BURNS, "w").write("[]")
while True:
    now = time.monotonic()
    r, _, _ = select.select([srv] + ([client] if client else []), [], [], 0.001)
    if srv in r:
        c, _ = srv.accept()
        if now < down_until:
            c.close()
        else:
            if client:
                client.close()
            client = c
            client.setblocking(False)
    if client and client in r:
        try:
            data = client.recv(4096)
        except OSError:
            data = b""
        if not data:
            client.close(); client = None
        else:
            dev.receive(data, now - t0)
            if job_start is None and b"M4 S0" in data:
                job_start = now
    dt = now - last
    last = now
    dev.step(now - t0, max(dt, 1e-4))
    if outbuf and client:
        try:
            client.sendall(bytes(outbuf))
        except OSError:
            pass
        outbuf.clear()
    elif outbuf:
        outbuf.clear()
    if drop_after and job_start and not dropped and now - job_start > drop_after and client:
        dropped = True
        client.close(); client = None
        down_until = now + down_s
        print("server: connection dropped", flush=True)
    if int(now * 2) != int((now - dt) * 2):
        with open(BURNS + ".tmp", "w") as tmpf:              # atomic: readers never see a half-written file
            tmpf.write(repr(dev.burns))
        os.replace(BURNS + ".tmp", BURNS)
