"""A small network of fake devices for testing Discover lasers (needs the listed IPs on a local interface)."""
import http.server
import socket
import subprocess
import sys
import threading
import os

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = sys.argv[1] if len(sys.argv) > 1 else "192.0.2"


def web(host, port, title, esp800=None):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/command") and esp800:
                body = esp800
            elif self.path.startswith("/command"):
                self.send_response(404); self.end_headers(); return
            else:
                body = f"<html><head><title>{title}</title></head><body>{title}</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer((host, port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def echo(host, port, banner=b"Welcome to RouterOS\r\nlogin: "):
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((host, port))
    s.listen(4)

    def loop():
        while True:
            c, _ = s.accept()
            try:
                c.sendall(banner)
                c.settimeout(2)
                while c.recv(100):
                    c.sendall(b"?\r\n")
            except OSError:
                pass
            c.close()
    threading.Thread(target=loop, daemon=True).start()


procs = [subprocess.Popen([sys.executable, os.path.join(HERE, "laser_sim.py"), "tcp", "--host", f"{BASE}.57",
                           "--port", "8080"]),
         subprocess.Popen([sys.executable, os.path.join(HERE, "laser_sim.py"), "tcp", "--host", f"{BASE}.58",
                           "--port", "23"])]
web(f"{BASE}.58", 80, "FluidNC WebUI")
web(f"{BASE}.59", 80, "ESP3D WebUI", esp800="FW version:2.08 # FW target:grbl-embedded # FW HW:Direct SD # hostname:mks")
web(f"{BASE}.60", 80, "Router admin")
echo(f"{BASE}.60", 23)
print("zoo up", flush=True)
try:
    for p in procs:
        p.wait()
except KeyboardInterrupt:
    pass
