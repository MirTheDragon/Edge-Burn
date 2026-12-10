"""Edge Burn laser watchdog: a separate process that switches the laser off if Edge Burn dies mid-job.

Started by Edge Burn (laser_safety.WatchdogProcess) with its parent's PID. It reads JSON heartbeats on stdin:
    {"beat": <time>, "job": true/false, "ep": {connection}}      every 0.25 s
    {"bye": true}                                                normal exit: stand down
If the pipe closes without "bye" (crash, killed, Windows tearing the process down) or the beats stop for
HANG_S while a job runs (frozen), it opens the laser connection itself and sends feed hold, reset and M5.
A USB port only frees up once Edge Burn is gone, so for a frozen app it keeps retrying; over WiFi, ESP32
boards let the newest client take over, so it gets through straight away.
Only the standard library is used, so it starts fast and has nothing to break. Log: ~/.edge_burn/watchdog.log
"""
import json
import os
import socket
import sys
import threading
import time

HANG_S = 4.0
LOG = os.path.join(os.path.expanduser("~"), ".edge_burn", "watchdog.log")


def log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def _send_kill(write):
    write(b"!")
    time.sleep(0.45)
    write(b"\x18")
    time.sleep(0.6)            # GRBL reboots its parser after reset
    write(b"M5\n")
    time.sleep(0.1)


def kill_tcp(ep) -> bool:
    s = socket.create_connection((ep["host"], int(ep.get("tcp_port", 23))), timeout=2.0)
    try:
        _send_kill(lambda b: s.sendall(b))
    finally:
        s.close()
    return True


def kill_serial(ep) -> bool:
    port, baud = ep["port"], int(ep.get("baud", 115200))
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        name = port if port.startswith("\\\\.\\") else "\\\\.\\" + port
        h = k32.CreateFileW(name, 0xC0000000, 0, None, 3, 0, None)          # read/write, open existing
        if h in (None, wintypes.HANDLE(-1).value) or h == ctypes.c_void_p(-1).value:
            raise OSError(f"{port} busy or gone (error {ctypes.get_last_error()})")
        try:
            dcb = ctypes.create_string_buffer(64)
            ctypes.c_uint32.from_buffer(dcb).value = 28                       # DCBlength
            k32.BuildCommDCBW(f"baud={baud} parity=N data=8 stop=1 dtr=off rts=off", dcb)
            k32.SetCommState(wintypes.HANDLE(h), dcb)

            def w(b):
                n = wintypes.DWORD(0)
                k32.WriteFile(wintypes.HANDLE(h), b, len(b), ctypes.byref(n), None)
            _send_kill(w)
        finally:
            k32.CloseHandle(wintypes.HANDLE(h))
        return True
    import termios
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        attrs = termios.tcgetattr(fd)
        speed = getattr(termios, f"B{baud}", termios.B115200)
        attrs[4] = attrs[5] = speed
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        _send_kill(lambda b: os.write(fd, b))
    finally:
        os.close(fd)
    return True


def laser_off(ep, why, deadline_s=20.0) -> bool:
    log(f"ACTION: {why} — switching the laser off via {ep}")
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        try:
            ok = kill_serial(ep) if ep.get("kind") == "usb" else kill_tcp(ep)
            if ok:
                log("laser off sent (feed hold, reset, M5)")
                return True
        except Exception as e:                # port still held by a frozen Edge Burn, board rebooting, …
            log(f"retrying: {e}")
        time.sleep(0.5)
    log("GAVE UP: could not reach the laser")
    return False


def main():
    state = {"job": False, "ep": None, "last": time.monotonic(), "eof": False, "bye": False, "acted": False}

    def reader():
        for raw in sys.stdin.buffer:
            try:
                m = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            if m.get("bye"):
                state["bye"] = True
                return
            state["last"] = time.monotonic()
            state["job"] = bool(m.get("job"))
            if m.get("ep"):
                state["ep"] = m["ep"]
            if not state["job"]:
                state["acted"] = False
        state["eof"] = True

    threading.Thread(target=reader, daemon=True).start()
    log(f"watchdog up for Edge Burn pid {sys.argv[1] if len(sys.argv) > 1 else '?'}")
    while True:
        time.sleep(0.1)
        if state["bye"]:
            log("Edge Burn closed normally")
            return
        if state["eof"]:
            if state["job"] and state["ep"] and not state["acted"]:
                laser_off(state["ep"], "Edge Burn closed or crashed during a job")
            else:
                log("Edge Burn gone (no job running)")
            return
        if state["job"] and state["ep"] and not state["acted"] and time.monotonic() - state["last"] > HANG_S:
            state["acted"] = True
            laser_off(state["ep"], f"Edge Burn stopped responding for {HANG_S:.0f} s during a job")


if __name__ == "__main__":
    main()
