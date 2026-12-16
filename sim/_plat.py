"""What the test harness needs from the operating system, the same on Linux and Windows: end a process without
warning, freeze and thaw one, crash natively, read peak memory. Test-only; the app has its own code for both
systems (edgeburn/watchdog_proc.py, edgeburn/laser_safety.py).

    Linux                     Windows
    SIGKILL                   TerminateProcess             (Task Manager "End task")
    SIGSTOP / SIGCONT         NtSuspendProcess / Resume    (what a debugger or a hung system does)
    read address 0            raise(SIGSEGV) twice         (the C runtime then ends the process, exit code 3)
"""
from __future__ import annotations

import os
import signal
import sys
import time

WINDOWS = sys.platform == "win32"

if WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _nt = ctypes.WinDLL("ntdll")
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.GetCurrentProcess.restype = wintypes.HANDLE
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _nt.NtSuspendProcess.argtypes = [wintypes.HANDLE]
    _nt.NtResumeProcess.argtypes = [wintypes.HANDLE]
    _TERMINATE, _SUSPEND_RESUME = 0x0001, 0x0800

    def _with(pid: int, access: int, fn):
        h = _k32.OpenProcess(access, False, int(pid))
        if not h:
            raise OSError(ctypes.get_last_error(), f"OpenProcess({pid}) failed")
        try:
            return fn(h)
        finally:
            _k32.CloseHandle(h)

    def hard_kill(pid: int):
        if int(pid) > 4:                                     # 0 and 4 are the system's own
            _with(pid, _TERMINATE, lambda h: _k32.TerminateProcess(h, 137))

    def hard_kill_self():
        _k32.TerminateProcess(_k32.GetCurrentProcess(), 137)
        time.sleep(5)                                        # not reached

    def suspend(pid: int):
        _with(pid, _SUSPEND_RESUME, _nt.NtSuspendProcess)

    def resume(pid: int):
        try:
            _with(pid, _SUSPEND_RESUME, _nt.NtResumeProcess)
        except OSError:
            pass                                             # already gone

    def suspend_self():
        _nt.NtSuspendProcess(_k32.GetCurrentProcess())       # every thread stops here until someone resumes us

    def native_crash():
        import faulthandler
        faulthandler._sigsegv()                              # raise(SIGSEGV): no Python cleanup, no handlers run

    def peak_rss_mb() -> int:
        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        pmc = PMC()
        pmc.cb = ctypes.sizeof(PMC)
        try:
            fn = _k32.K32GetProcessMemoryInfo
            fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            if fn(_k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return round(pmc.PeakWorkingSetSize / (1024 * 1024))
        except (AttributeError, OSError):
            pass
        return 0

    def fine_timers():
        """Windows sleeps and select() timeouts are ~16 ms long by default; the simulator needs 1 ms."""
        try:
            ctypes.WinDLL("winmm").timeBeginPeriod(1)
        except OSError:
            pass

else:
    import ctypes
    import resource

    def hard_kill(pid: int):
        if int(pid) > 1:                                     # 0 and -1 would mean whole process groups
            os.kill(int(pid), signal.SIGKILL)

    def hard_kill_self():
        os.kill(os.getpid(), signal.SIGKILL)

    def suspend(pid: int):
        if int(pid) > 1:
            os.kill(int(pid), signal.SIGSTOP)

    def resume(pid: int):
        try:
            if int(pid) > 1:
                os.kill(int(pid), signal.SIGCONT)
        except OSError:
            pass

    def suspend_self():
        os.kill(os.getpid(), signal.SIGSTOP)

    def native_crash():
        ctypes.string_at(0)                                  # read address 0: SIGSEGV

    def peak_rss_mb() -> int:
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)

    def fine_timers():
        pass


def end_quietly(proc):
    """Stop a helper process we started (the simulator): ask, then insist."""
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def read_json(path, tries=60):
    """A file another process rewrites all the time (the simulator's state): retry through the rewrites."""
    import json
    for _ in range(tries):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            time.sleep(0.02)
    return {}


def replace_file(tmp, dst):
    """os.replace that copes with Windows refusing while a reader has the target open: skip this update."""
    try:
        os.replace(tmp, dst)
        return True
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False
