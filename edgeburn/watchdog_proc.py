"""Edge Burn laser watchdog: one of a pair of separate processes that switch the laser off if Edge Burn dies or
freezes mid-job — and that keep each other alive.

    watchdog_proc.py --run DIR --app-pid PID --role A|B

Edge Burn writes a heartbeat into DIR/hb.bin (a small memory-mapped file, see Heartbeat below) four times a
second: a counter, "job running?" and where the laser is connected. Each watchdog:
  - watches Edge Burn's process: if it ends during a job (crash, killed, Windows tearing it down), or the
    heartbeat counter stops for HANG_S during a job (frozen), it opens the laser connection itself and sends
    feed hold, reset and M5;
  - watches its partner (role A watches B and B watches A): if the partner is gone while Edge Burn is still
    there (running or frozen), it starts a new one. Edge Burn restarts missing watchdogs too.
Only one of them acts on an incident: the first to create DIR/action.lock; the other takes over only if that one
dies before it has finished. A USB port only frees up once Edge Burn is gone, so for a frozen app it keeps
retrying; over WiFi, ESP32 boards let the newest client take over, so it gets through straight away.
Only the standard library is used, so it starts fast and has nothing to break. Log: ~/.edge_burn/watchdog.log
"""
import json
import mmap
import os
import socket
import struct
import subprocess
import sys
import time

HANG_S = 4.0
HB_SIZE = 4096
LOG = os.path.join(os.path.expanduser("~"), ".edge_burn", "watchdog.log")
ROLE = "?"


def log(msg):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8", errors="replace") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + f"[{ROLE}] " + msg + "\n")
    except Exception:       # logging must never stop the watchdog: it is called right before the laser-off sequence
        pass


def _replace(tmp, dst):
    """os.replace, retried: on Windows it fails while another process (the partner watchdog, the app) is reading
    the target. Those reads take microseconds."""
    for i in range(15):
        try:
            os.replace(tmp, dst)
            return True
        except OSError:
            time.sleep(0.02)
    return False


# ---------------------------------------------------------------------------------------------- processes
def pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        h = k32.OpenProcess(0x00100000 | 0x1000, False, int(pid))       # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            return k32.WaitForSingleObject(h, 0) == 0x102              # WAIT_TIMEOUT: still running
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        with open(f"/proc/{int(pid)}/stat", encoding="utf-8") as f:                     # a zombie has ended
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


class AppWatch:
    """Edge Burn's process, held by handle where the OS allows it (no confusion with a reused PID)."""

    def __init__(self, pid: int):
        self.pid, self.h, self.fd = pid, None, None
        if sys.platform == "win32":
            import ctypes
            self.k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self.h = self.k32.OpenProcess(0x00100000, False, int(pid))      # SYNCHRONIZE
        elif hasattr(os, "pidfd_open"):
            try:
                self.fd = os.pidfd_open(int(pid))
            except OSError:
                self.fd = None

    def alive(self) -> bool:
        if self.h:
            return self.k32.WaitForSingleObject(self.h, 0) == 0x102
        if self.fd is not None:
            import select
            r, _, _ = select.select([self.fd], [], [], 0)
            return not r                                                    # readable = it has ended
        return pid_alive(self.pid)


def spawn(run: str, app_pid: int, role: str) -> bool:
    """Start a watchdog for `role`, unless one is registered and alive or another start is under way."""
    reg = os.path.join(run, f"wd-{role}.json")
    try:
        if pid_alive(json.load(open(reg, encoding="utf-8")).get("pid", 0)):
            return False
    except (OSError, ValueError):
        pass
    lock = os.path.join(run, f"spawn-{role}.lock")
    try:
        if time.time() - os.path.getmtime(lock) > 3.0:
            os.remove(lock)                                                 # a start that never registered
    except OSError:
        pass
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
    except OSError:
        return False
    exe = sys.executable
    if sys.platform == "win32" and exe.lower().endswith("python.exe"):
        alt = exe[:-10] + "pythonw.exe"
        exe = alt if os.path.exists(alt) else exe
    flags = (0x08000000 | 0x00000200) if sys.platform == "win32" else 0     # no window, own process group
    try:
        subprocess.Popen([exe, "-E", "-s", os.path.abspath(__file__), "--run", run, "--app-pid", str(app_pid),
                          "--role", role], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=flags, start_new_session=sys.platform != "win32")
        return True
    except OSError:
        try:
            os.remove(lock)
        except OSError:
            pass
        return False


# ---------------------------------------------------------------------------------------------- heartbeat
class Heartbeat:
    """The shared heartbeat: [counter u64][length u32][JSON]. The writer makes the counter odd while it writes
    and even when done, so a reader never takes a half-written beat."""

    def __init__(self, path: str, write: bool):
        self.path = path
        if write:
            with open(path, "wb") as f:
                f.write(b"\0" * HB_SIZE)
            self.f = open(path, "r+b")
            self.m = mmap.mmap(self.f.fileno(), HB_SIZE)
        else:
            self.f = open(path, "rb")
            self.m = mmap.mmap(self.f.fileno(), HB_SIZE, access=mmap.ACCESS_READ)
        self.seq = 0

    def write(self, d: dict):
        b = json.dumps(d).encode()[:HB_SIZE - 16]
        self.seq += 1
        struct.pack_into("<Q", self.m, 0, self.seq)
        struct.pack_into("<I", self.m, 8, len(b))
        self.m[12:12 + len(b)] = b
        self.seq += 1
        struct.pack_into("<Q", self.m, 0, self.seq)

    def read(self):
        for _ in range(20):
            s1 = struct.unpack_from("<Q", self.m, 0)[0]
            if s1 & 1:
                time.sleep(0.001)
                continue
            n = struct.unpack_from("<I", self.m, 8)[0]
            b = bytes(self.m[12:12 + min(n, HB_SIZE - 16)])
            if struct.unpack_from("<Q", self.m, 0)[0] == s1:
                try:
                    return s1, (json.loads(b) if n else {})
                except ValueError:
                    return s1, {}
        return None, {}

    def close(self):
        try:
            self.m.close()
            self.f.close()
        except (OSError, ValueError):
            pass


# ---------------------------------------------------------------------------------------------- laser off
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


def act(run, ep, why) -> None:
    """Switch the laser off for this incident — unless the partner already is. Take over if it died midway."""
    claim = os.path.join(run, "action.lock")
    end = time.monotonic() + 30.0
    while time.monotonic() < end:
        try:
            fd = os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, json.dumps({"pid": os.getpid(), "done": False}).encode())
            os.close(fd)
            laser_off(ep, why)
            with open(claim + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"pid": os.getpid(), "done": True}, f)
            _replace(claim + ".tmp", claim)
            return
        except FileExistsError:
            try:
                c = json.load(open(claim, encoding="utf-8"))
            except (OSError, ValueError):
                time.sleep(0.05)
                continue
            if c.get("done"):
                log("the partner watchdog already switched the laser off")
                return
            if not pid_alive(c.get("pid", 0)):
                log("the partner watchdog died while switching the laser off — taking over")
                try:
                    os.remove(claim)
                except OSError:
                    pass
                continue
            time.sleep(0.2)
        except OSError as e:
            log(f"claim failed ({e}) — acting anyway")
            laser_off(ep, why)
            return


# ---------------------------------------------------------------------------------------------- main loop
def main():
    global ROLE
    a = sys.argv
    run = a[a.index("--run") + 1]
    app_pid = int(a[a.index("--app-pid") + 1])
    ROLE = a[a.index("--role") + 1]
    partner = "B" if ROLE == "A" else "A"
    me = os.getpid()
    reg = os.path.join(run, f"wd-{ROLE}.json")
    try:
        other = json.load(open(reg, encoding="utf-8")).get("pid", 0)
        if other != me and pid_alive(other):
            return                                                          # this role is already covered
    except (OSError, ValueError):
        pass
    with open(reg + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"pid": me}, f)
    _replace(reg + ".tmp", reg)
    try:
        os.remove(os.path.join(run, f"spawn-{ROLE}.lock"))
    except OSError:
        pass
    app = AppWatch(app_pid)
    hb = None
    for _ in range(100):
        try:
            hb = Heartbeat(os.path.join(run, "hb.bin"), write=False)
            break
        except (OSError, ValueError):
            time.sleep(0.05)
    if hb is None:
        log("no heartbeat file — exiting")
        return
    log(f"watchdog {ROLE} up for Edge Burn pid {app_pid} (pid {me})")
    job, ep, acted = False, None, False
    last_seq, last_change = None, time.monotonic()
    next_check = 0.0
    while True:
        time.sleep(0.05)
        now = time.monotonic()
        seq, d = hb.read()
        if d.get("bye"):
            log("Edge Burn closed normally")
            return
        if not app.alive():
            if job and ep and not acted:
                act(run, ep, "Edge Burn closed or crashed during a job")
            else:
                log("Edge Burn gone" + (" (the laser was already switched off)" if acted else " (no job running)"))
            return
        if seq is not None and seq != last_seq:
            last_seq, last_change = seq, now
            job = bool(d.get("job"))
            ep = d.get("ep") or ep
            if not job:
                acted = False
        elif job and ep and not acted and now - last_change > HANG_S:
            acted = True
            act(run, ep, f"Edge Burn stopped responding for {HANG_S:.0f} s during a job")
        if now >= next_check:                                               # twice a second
            next_check = now + 0.5
            try:
                if json.load(open(reg, encoding="utf-8")).get("pid") != me:
                    log("another watchdog took this role — exiting")
                    return
            except (OSError, ValueError):
                pass
            try:
                p = json.load(open(os.path.join(run, f"wd-{partner}.json"), encoding="utf-8")).get("pid", 0)
            except (OSError, ValueError):
                p = 0
            if not pid_alive(p) and spawn(run, app_pid, partner):
                log(f"watchdog {partner} was gone — started a new one")


if __name__ == "__main__":
    main()
