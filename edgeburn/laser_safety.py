"""Laser safety: what counts as "laser on", and watchdogs that switch the laser off when the software fails.

Layers, from the inside out:
1. Arming gate (in grbl.py): nothing that can light the laser is sent until you've confirmed in the goggles
   dialog. Arming ends when the job ends, stops, faults or disconnects, and on HOLD.
2. Job end: an explicit laser-off is sent and checked against the controller's status report.
3. Idle monitor: if the controller reports the laser on while no job is running, it is switched off.
4. Stall watchdog (a thread in this process): if the UI thread stops responding during a job, the thread
   writes feed hold + reset + M5 straight to the OS connection, without going through Qt.
5. Watchdog process (watchdog_proc.py): a separate small process. If Edge Burn crashes, is killed, or freezes
   completely during a job, it opens the connection itself and switches the laser off.
6. App exit, unhandled errors and Windows shutdown send laser-off on the way out.
7. Machine side: Edge Burn burns in GRBL laser mode with M4 (dynamic power), and the controller is never
   more than ~3 s of motion ahead. If the PC dies outright, motion stops within seconds and in M4 the laser
   power falls to zero when the head stops. Arming warns when $32 (laser mode) is off.
"""
from __future__ import annotations

import ctypes
import os
import re
import socket
import sys
import threading
import time

KILL_HOLD = b"!"        # feed hold: decelerate to a stop (laser mode switches the laser off in hold)
KILL_RESET = b"\x18"    # soft reset at standstill: spindle/laser off, position kept
KILL_M5 = b"M5\n"       # and an explicit laser off once GRBL is back

_M34 = re.compile(r"(?<![A-Z])M0*[34](?!\d)")
_M5 = re.compile(r"(?<![A-Z])M0*5(?!\d)")
_S = re.compile(r"(?<![A-Z])S\s*([-+]?\d*\.?\d+)")
_MOVE = re.compile(r"(?<![A-Z])G0*[123](?!\d)")


def _clean(line: str) -> str:
    line = re.sub(r"\(.*?\)", "", line.split(";")[0])
    return line.upper().replace(" ", "")


def line_fires(line: str, spindle_on: bool) -> bool:
    """Could this G-code line switch the laser on? Conservative: any M3/M4 counts (even with S0, because
    the next move with an S value would fire), and so does a power value or a burn move while M3/M4 is on."""
    c = _clean(line)
    if not c or c.startswith("$") or c.startswith("["):
        return False
    if _M34.search(c):
        return True
    if spindle_on and (_S.search(c) or _MOVE.search(c)) and not _M5.search(c):
        m = _S.search(c)
        return not (m and float(m.group(1)) == 0 and not _MOVE.search(c))
    return False


def line_turns_off(line: str) -> bool:
    return bool(_M5.search(_clean(line)))


def program_fires(lines) -> bool:
    return any(_M34.search(_clean(ln)) for ln in lines)


# ---------------------------------------------------------------- raw OS writes (no Qt, any thread)
def raw_write(handle, data: bytes) -> bool:
    """Write bytes straight to an open connection's OS handle. Used from the watchdog thread while the
    UI thread (and Qt with it) may be frozen. handle = ("tcp", socket fd) or ("serial", fd / Windows HANDLE)."""
    if not handle:
        return False
    kind, h = handle
    try:
        if kind == "tcp":
            s = socket.socket(fileno=h)
            try:
                end = time.monotonic() + 1.0
                view = memoryview(data)
                while view and time.monotonic() < end:
                    try:
                        n = s.send(view)
                        view = view[n:]
                    except (BlockingIOError, InterruptedError):
                        time.sleep(0.005)
                return not view
            finally:
                s.detach()                       # don't close Qt's socket
        if kind == "serial":
            if sys.platform == "win32":
                return _win_overlapped_write(h, data)
            os.write(h, data)
            return True
    except OSError:
        return False
    return False


def _win_overlapped_write(h: int, data: bytes) -> bool:
    """Qt opens COM ports for overlapped I/O, so a plain WriteFile needs an OVERLAPPED with an event."""
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p),
                    ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD), ("hEvent", wintypes.HANDLE)]

    k32.CreateEventW.restype = wintypes.HANDLE
    k32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_char_p, wintypes.DWORD,
                              ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(OVERLAPPED)]
    k32.GetOverlappedResult.argtypes = [wintypes.HANDLE, ctypes.POINTER(OVERLAPPED),
                                        ctypes.POINTER(wintypes.DWORD), wintypes.BOOL]
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    ov = OVERLAPPED()
    ov.hEvent = k32.CreateEventW(None, True, False, None)
    done = wintypes.DWORD(0)
    try:
        ok = k32.WriteFile(wintypes.HANDLE(h), data, len(data), ctypes.byref(done), ctypes.byref(ov))
        if not ok:
            if ctypes.get_last_error() != 997:            # ERROR_IO_PENDING
                return False
            k32.WaitForSingleObject(ov.hEvent, 1500)
            if not k32.GetOverlappedResult(wintypes.HANDLE(h), ctypes.byref(ov), ctypes.byref(done), False):
                return False
        return done.value == len(data)
    finally:
        k32.CloseHandle(ov.hEvent)


def kill_sequence(write) -> bool:
    """Feed hold, let the head decelerate, reset at standstill (laser off, position kept), then M5."""
    ok = write(KILL_HOLD)
    time.sleep(0.45)
    ok = write(KILL_RESET) and ok
    time.sleep(0.35)
    write(KILL_M5)
    return ok


# ---------------------------------------------------------------- stall watchdog (thread)
class StallWatchdog(threading.Thread):
    """Switches the laser off if the UI thread stops beating during a job.

    The UI calls beat() from a 100 ms timer. While watching (a job runs), a gap longer than STALL_S means
    the app is frozen: the streamer can't react to anything, so this thread stops the machine itself."""
    STALL_S = 2.0

    def __init__(self, on_trip=None):
        super().__init__(name="laser-stall-watchdog", daemon=True)
        self._beat = time.monotonic()
        self._handle = None
        self._watching = False
        self._lock = threading.Lock()
        self.on_trip = on_trip                   # called from this thread: keep it trivial
        self.tripped: dict | None = None         # what happened, for the UI once it wakes up
        self.max_gap = 0.0

    def beat(self):
        now = time.monotonic()
        with self._lock:
            if self._watching:
                self.max_gap = max(self.max_gap, now - self._beat)
            self._beat = now

    def watch(self, handle):
        with self._lock:
            self._handle = handle
            self._watching = handle is not None
            self._beat = time.monotonic()

    def unwatch(self):
        with self._lock:
            self._watching = False
            self._handle = None

    @property
    def watching(self):
        return self._watching

    also = None            # called twice a second from this thread (Edge Burn: restart missing watchdog processes,
                           # which then still works while the UI thread is frozen)

    def run(self):
        n = 0
        while True:
            time.sleep(0.1)
            n += 1
            if self.also is not None and n % 5 == 0:
                try:
                    self.also()
                except Exception:
                    pass
            with self._lock:
                gap = time.monotonic() - self._beat
                fire = self._watching and gap > self.STALL_S
                handle = self._handle
                if fire:
                    self._watching = False
            if fire:
                ok = kill_sequence(lambda b: raw_write(handle, b))
                self.tripped = {"why": f"Edge Burn stopped responding for {gap:.1f} s during the job",
                                "sent": ok, "t": time.time()}
                if self.on_trip:
                    try:
                        self.on_trip(self.tripped)
                    except Exception:
                        pass

    def emergency_off(self, handle=None) -> bool:
        """Laser off right now, from any thread (exit hooks, crash handler)."""
        h = handle or self._handle
        return bool(h) and kill_sequence(lambda b: raw_write(h, b))


# ---------------------------------------------------------------- watchdog process (client side)
class WatchdogProcess:
    """The watchdog pair (watchdog_proc.py, roles A and B). Edge Burn writes a heartbeat into a shared file in
    ~/.edge_burn/run/<pid>/: a counter, "job running?" and where the laser is connected. Each watchdog switches the
    laser off if Edge Burn ends or freezes during a job, and restarts its partner if it disappears; Edge Burn
    restarts missing watchdogs too (ensure(), from the UI thread and from the stall-watchdog thread)."""

    ROLES = ("A", "B")

    def __init__(self):
        self.job = False
        self.ep = None
        self.hb = None
        self.run = None
        self.started = False
        self._bye = False

    # ------------------------------------------------------------ start / keep alive
    def start(self) -> bool:
        from . import watchdog_proc as wp
        base = os.path.join(os.path.expanduser("~"), ".edge_burn", "run")
        try:
            os.makedirs(base, exist_ok=True)
            for d in os.listdir(base):                       # leftovers of Edge Burns that are gone
                if d.isdigit() and int(d) != os.getpid() and not wp.pid_alive(int(d)):
                    import shutil
                    shutil.rmtree(os.path.join(base, d), ignore_errors=True)
            self.run = os.path.join(base, str(os.getpid()))
            os.makedirs(self.run, exist_ok=True)
            if self.hb is None:
                self.hb = wp.Heartbeat(os.path.join(self.run, "hb.bin"), write=True)
            self._bye = False
            self.beat()
            self.started = True
            ok = [wp.spawn(self.run, os.getpid(), r) or self._role_alive(r) for r in self.ROLES]
            return any(ok)
        except OSError:
            return False

    def _role_pid(self, role) -> int:
        import json
        try:
            return int(json.load(open(os.path.join(self.run, f"wd-{role}.json"), encoding="utf-8")).get("pid", 0))
        except (OSError, ValueError, TypeError):
            return 0

    def _role_alive(self, role) -> bool:
        from . import watchdog_proc as wp
        return bool(self.run) and wp.pid_alive(self._role_pid(role))

    def pids(self) -> dict:
        return {r: self._role_pid(r) for r in self.ROLES} if self.run else {}

    def alive(self) -> bool:
        """Both watchdogs registered and running."""
        return bool(self.run) and all(self._role_alive(r) for r in self.ROLES)

    def ensure(self) -> list:
        """Start any watchdog that is missing; returns the roles started. Safe from any thread."""
        if not self.started or self._bye or not self.run:
            return []
        from . import watchdog_proc as wp
        return [r for r in self.ROLES if not self._role_alive(r) and wp.spawn(self.run, os.getpid(), r)]

    # ------------------------------------------------------------ heartbeat
    def set_job(self, running: bool, endpoint: dict | None):
        if running and not self.job and self.run:
            try:
                os.remove(os.path.join(self.run, "action.lock"))     # a new job is a new incident
            except OSError:
                pass
        self.job, self.ep = running, (dict(endpoint) if endpoint else None)
        self.beat()

    def beat(self):
        if self.hb is not None:
            try:
                self.hb.write({"pid": os.getpid(), "job": self.job, "ep": self.ep, "bye": self._bye})
            except (OSError, ValueError):
                pass

    def stop(self):
        """Normal exit: tell the watchdogs to stand down (they won't act on Edge Burn ending)."""
        self._bye = True
        self.job = False
        self.beat()
