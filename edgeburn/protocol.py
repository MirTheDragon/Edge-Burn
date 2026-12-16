"""Transport-independent GRBL protocol core with failsafes.

The same Streamer runs behind the USB and WiFi transports in the app and behind the simulated controller in
sim/, so what the failure simulation exercises is exactly the code that drives the laser.

Failsafes
---------
* Character-counting flow control. RX buffer size and planner depth are learned from the controller's Bf
  status field. An optional safe mode sends one line at a time.
* Executing-line tracking. Every status report snapshots which job line is being burned, from the acked-line
  count minus the planner blocks still queued (Bf).
* Fault handling. A G-code error, alarm, unexpected reset, dead link, lost ack or ack desync stops streaming.
  When the link is alive the streamer sends a feed hold, waits for the machine to stop, then soft-resets to
  flush the RX buffer and planner. A reset after a completed hold keeps the machine position.
* Path-level resume. The interrupted job is rebuilt from the start of the toolpath that was being burned
  (safe re-entry: travel with laser off, restore modal state, M8 if air assist was on).
* Reconnect check. After a link drop the controller is flushed (a partial line in its buffer must never be
  completed by new bytes). The position is only trusted if no power/DTR reset is detected.
* Lookahead cap. The controller is never more than ~3 s of motion ahead of the burn point, which bounds what
  runs unsupervised after a link loss and how much is re-traced after a position-lost recovery.
* Exact re-entry. When the position is trusted, the stop point is located from the head position (end of a
  line, or part-way along a segment after a hold). When it isn't, the last position reported before the fault
  is used instead.
* Guards. A watchdog catches links that are silent (no data within a timeout). A lost-ack detector catches a
  controller that is idle and empty while acks are still owed. A desync guard catches a controller holding
  more bytes than we think are in flight.
"""
from __future__ import annotations

import bisect
import re
from collections import deque
from dataclasses import dataclass, asdict
from typing import Callable

from .laser_safety import line_fires

STATUS_RE = re.compile(r"^<([^|>]+)\|(.*)>$")
SETTING_RE = re.compile(r"^\$(\d+)=([-\d.]+)")
MOTION_RE = re.compile(r"^G[01]\b.*[XY]", re.I)
XY_RE = re.compile(r"([XY])([-+]?[\d.]+)")

RT_RESET, RT_STATUS, RT_HOLD, RT_RESUME, RT_JOG_CANCEL = b"\x18", b"?", b"!", b"~", b"\x85"

GRBL_ERRORS = {
    1: "Expected command letter", 2: "Bad number format", 3: "Invalid $ statement", 4: "Negative value",
    5: "Homing not enabled", 8: "Not idle", 9: "Locked (alarm) — unlock with $X or home",
    10: "Soft limits need homing", 14: "Line too long", 15: "Jog target exceeds travel",
    20: "Unsupported command", 22: "Feed rate not set", 33: "Invalid target",
}
GRBL_ALARMS = {
    1: "Hard limit triggered", 2: "Soft limit — target outside travel", 3: "Reset while moving",
    4: "Probe fail", 5: "Probe fail", 6: "Homing fail: reset", 7: "Homing fail: door",
    8: "Homing fail: pull-off", 9: "Homing fail: switch not found",
}
POS_LOST_ALARMS = {1, 3, 6, 7, 8, 9}


@dataclass
class PathInfo:
    start_line: int
    x: float
    y: float
    air: bool = False
    shape: str = ""
    s: str = "0"          # laser S and feed of this path, re-applied when resuming mid-path
    f: str = "1000"


def _f(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


class JobProgram:
    """Comment-free job lines + which toolpath each line belongs to."""

    def __init__(self, lines: list[str], line_path: list[int], paths: list[PathInfo], label: str = "job"):
        self.lines = lines
        self.line_path = line_path
        self.paths = paths
        self.label = label
        self.motion_idx = [i for i, ln in enumerate(lines) if MOTION_RE.match(ln)]
        self.motion_prefix = [0] * (len(lines) + 1)
        c = 0
        for i, ln in enumerate(lines):
            self.motion_prefix[i] = c
            if MOTION_RE.match(ln):
                c += 1
        self.motion_prefix[len(lines)] = c
        # estimated start time of every line (seconds), for the lookahead cap
        self.cum_t = [0.0] * (len(lines) + 1)
        x = y = 0.0
        feed = 1000.0
        t = 0.0
        for i, ln in enumerate(lines):
            self.cum_t[i] = t
            if MOTION_RE.match(ln):
                nx, ny = x, y
                for k, v in XY_RE.findall(ln):
                    if k == "X":
                        nx = float(v)
                    else:
                        ny = float(v)
                fm = re.search(r"F([\d.]+)", ln)
                if fm:
                    feed = float(fm.group(1))
                rate = 6000.0 if ln.startswith("G0") else max(feed, 1.0)
                t += ((nx - x) ** 2 + (ny - y) ** 2) ** 0.5 / rate * 60
                x, y = nx, ny
        self.cum_t[len(lines)] = t

    @staticmethod
    def build(text_lines: list[str], line_path: list[int], paths: list[PathInfo]) -> "JobProgram":
        lines, lp, remap = [], [], {}
        for i, (ln, pid) in enumerate(zip(text_lines, line_path)):
            remap[i] = len(lines)
            ln = ln.split(";")[0].strip()
            if ln:
                lines.append(ln)
                lp.append(pid)
        remap[len(text_lines)] = len(lines)
        new_paths = [PathInfo(remap[p.start_line], p.x, p.y, p.air, p.shape, p.s, p.f) for p in paths]
        return JobProgram(lines, lp, new_paths)

    def path_for_line(self, idx: int) -> int | None:
        """Toolpath to restart from when line idx was executing (None = only footer left)."""
        if idx < len(self.line_path) and self.line_path[idx] >= 0:
            return self.line_path[idx]
        starts = [p.start_line for p in self.paths]
        k = bisect.bisect_left(starts, idx)
        if k < len(self.paths):
            return k
        return None

    def resume_from_line(self, idx: int, entry_xy=None) -> tuple["JobProgram", int | None]:
        """Rebuild the job from line idx: travel (laser off) to the start of that segment, restore laser state,
        continue. idx is already a conservative (earlier-than-actual) estimate, so nothing is skipped."""
        pid = self.path_for_line(idx)
        header = ["G21 G90 G94", "M5", "M4 S0"]
        if pid is None:                       # all burning done: just finish safely
            body = list(self.lines[idx:])
            return JobProgram(header + ["M9"] + body, [-1] * (len(header) + 1 + len(body)), [], "finish"), None
        p = self.paths[pid]
        header.append("M8" if p.air else "M9")
        start = p.start_line
        entry = (p.x, p.y)
        if entry_xy is not None and self.line_path[idx] == pid and self.lines[idx].startswith("G1"):
            entry, start = entry_xy, idx               # head stopped part-way along this segment
        elif self.line_path[idx] == pid and idx > start and MOTION_RE.match(self.lines[idx]) \
                and self.lines[idx].startswith("G1"):
            # mid-path: the segment starts where the previous motion line of this path ended
            prev = idx - 1
            while prev >= start and not MOTION_RE.match(self.lines[prev]):
                prev -= 1
            if prev >= start:
                xy = XY_RE.findall(self.lines[prev])
                d = {k: float(v) for k, v in xy}
                entry = (d.get("X", p.x), d.get("Y", p.y))
                start = idx
        header.append(f"G0 X{_f(entry[0])} Y{_f(entry[1])}")
        body = list(self.lines[start:])
        if body and body[0].startswith("G1") and " S" not in body[0]:
            body[0] = f"{body[0]} S{p.s} F{p.f}"
        lp = [-1] * len(header) + [(v - pid if v >= 0 else -1) for v in self.line_path[start:]]
        paths = [PathInfo(max(q.start_line - start, 0) + len(header), q.x, q.y, q.air, q.shape, q.s, q.f)
                 for q in self.paths[pid:]]
        paths[0].x, paths[0].y = entry
        return JobProgram(header + body, lp, paths, f"resume@{pid}"), pid

    def to_dict(self):
        return {"lines": self.lines, "line_path": self.line_path, "paths": [asdict(p) for p in self.paths],
                "label": self.label}

    @staticmethod
    def from_dict(d):
        return JobProgram(d["lines"], d["line_path"], [PathInfo(**p) for p in d["paths"]], d.get("label", "job"))


class Streamer:
    POLL = 0.2

    @property
    def pos_trusted(self):
        return self._pos_trusted

    @pos_trusted.setter
    def pos_trusted(self, v):
        self._pos_trusted = v
        if not v and getattr(self, "fault", None):
            self.fault["pos_lost"] = True

    def __init__(self, write: Callable[[bytes], None], clock: Callable[[], float], rx_size: int = 127,
                 link_timeout: float = 2.0, safe_mode: bool = False, failsafe: bool = True,
                 lookahead_s: float = 3.0):
        self.write = write
        self.clock = clock
        self.rx_cfg = rx_size
        self.link_timeout = link_timeout
        self.safe_mode = safe_mode
        self.failsafe = failsafe                 # False = naive LaserGRBL-like behaviour (used in simulation)
        # Last line of defence: asked before every job line that can fire the laser. If it says no (the arming
        # lapsed: the laser was off for a while), the job pauses as an interruption instead of firing.
        self.may_fire: Callable[[], bool] | None = None
        self._no_bf_warned = False
        self._idle_idx = 0                  # job line at which the controller last stood idle (planner empty)
        # Count check: sync_line = every job line before it has been acknowledged, so none was lost on the way.
        # The stream pauses for that at a path boundary at least every sync_every_s of job time.
        self.sync_line = 0
        self.sync_every_s = 1.0
        # never let the controller get more than this many seconds of motion ahead of the burn point: bounds how
        # much runs unsupervised after a link loss, and how much is re-traced after a position-lost recovery
        self.lookahead_s = lookahead_s
        # callbacks
        self.on_log: Callable[[str, str], None] = lambda t, k: None
        self.on_status: Callable[[dict], None] = lambda s: None
        self.on_progress: Callable[[int, int], None] = lambda a, t: None
        self.on_event: Callable[[str, dict], None] = lambda k, d: None
        self.on_settings: Callable[[dict], None] = lambda d: None
        self.reset_link_state()
        self.job: JobProgram | None = None
        self.job_state = "none"                  # none | running | fault
        self.fault: dict | None = None
        self.pos_trusted = True
        self.last_run_wpos = None
        self.firmware = ""
        self.planner_size = 15
        self.rx_total: int | None = None
        self.status = {"state": "Disconnected", "mpos": (0.0, 0.0, 0.0), "wpos": (0.0, 0.0, 0.0),
                       "wco": (0.0, 0.0, 0.0), "feed": 0.0, "power": 0.0, "ov": (100, 100, 100), "bf": None}
        self.last_mpos_before_drop = None
        self._masked: dict[str, str] = {}
        self.total_lines_sent = 0
        self.exec_est = 0
        self.next_idx = 0
        self.acked = 0
        # auto-cooling (like LaserGRBL): after cool_on seconds of program time, stop feeding at the next path
        # boundary, let the machine finish, laser off (M5), wait cool_off seconds, then continue
        self.cool_on = 0.0
        self.cool_off = 0.0
        self.cool_state = None                   # None | "draining" | "cooling" | "waiting"
        self.cool_until = 0.0
        self._cool_mark = 0.0
        self._spindle_cmd = "M4"

    # ---------------------------------------------------------------- auto-cooling
    def _cool_due(self) -> bool:
        if not self.cool_on or not self.cool_off or self.cool_state or not self.job:
            return False
        j, i = self.job, self.next_idx
        if j.cum_t[i] - self._cool_mark < self.cool_on:
            return False
        # only between paths: never stop in the middle of a cut
        return i == 0 or j.line_path[i] != j.line_path[i - 1] or j.line_path[i] < 0

    def cool_resume(self):
        """End of a cooling break: re-enable the laser mode the program was using and carry on."""
        if self.cool_state not in ("cooling", "waiting") or self.job_state != "running":
            return False
        if self.may_fire is not None and not self.may_fire():
            return False                         # the caller asks the operator first
        self.cool_state = None
        self._cool_mark = self.job.cum_t[self.next_idx]
        self.queue.append((self._spindle_cmd, None))
        self.on_event("cooling", {"phase": "resumed"})
        self._pump()
        return True

    def _cool_tick(self, now):
        if self.cool_state == "draining":
            if not self.inflight and not self.queue and self.status.get("state") == "Idle":
                self.queue.append(("M5", None))
                self.cool_state = "cooling"
                self.cool_until = now + self.cool_off
                self.on_event("cooling", {"phase": "cooling", "seconds": self.cool_off})
                self._pump()
        elif self.cool_state == "cooling" and now >= self.cool_until:
            self.cool_state = "waiting"
            self.on_event("cooling", {"phase": "done"})

    # ================================================================== link lifecycle
    def reset_link_state(self):
        self.link_up = False
        self._rxbuf = b""
        self.queue: deque = deque()             # (line, job_idx|None)
        self.inflight: deque = deque()          # (nbytes, job_idx|None, line, t_sent)
        self.polls: deque = deque()             # send times of outstanding '?'
        self.last_rx = self.last_ok = self.last_poll = self.last_send = 0.0
        self.sync_wait = False
        self.flush_stage = "none"               # none | holding | flushing | done
        self.expect_reset = False
        self.settings_collect: dict | None = None
        self.reconnect_stage = "none"           # none | settle | ready
        self.banner_since_up = False
        self.retries = 0

    def link_opened(self, reconnect: bool):
        now = self.clock()
        self.reset_link_state()
        self.link_up = True
        self.last_rx = now
        self.up_time = now
        self.reconnect_stage = "settle"          # always settle: judge position, flush partial lines
        self.on_event("link_up", {"reconnect": reconnect})

    def link_closed(self, reason: str = "link closed"):
        if not self.link_up:
            return
        self.last_mpos_before_drop = self.status["mpos"]
        self.link_up = False
        self.queue.clear()
        self.inflight.clear()
        self.status["state"] = "Disconnected"
        self.on_status(self.status)
        if self.job_state == "running":
            self._fault("link_lost", reason)
        self.on_event("link_down", {"reason": reason})

    # ================================================================== commands
    def realtime(self, b: bytes):
        if self.link_up:
            self.write(b)

    def send(self, line: str, log_as: str | None = None):
        line = line.strip()
        if line and self.link_up:
            if log_as is not None:
                self._masked[line] = log_as
            self.queue.append((line, None))
            self._pump()

    def read_settings(self):
        self.settings_collect = {}
        self.send("$$")

    def start(self, job: JobProgram):
        if not self.link_up:
            raise RuntimeError("not connected")
        self.job = job
        self.job_state = "running"
        self.fault = None
        self.next_idx = 0
        self.sync_line = 0
        self._idle_idx = 0
        self.acked = 0
        self.exec_est = 0
        self.retries = 0
        self.cool_state = None
        self._cool_mark = 0.0
        self._spindle_cmd = "M4"
        self.on_progress(0, len(job.lines))
        self.on_event("job_started", {"label": job.label, "lines": len(job.lines)})
        self._pump()

    def can_resume(self) -> tuple[bool, str]:
        if self.job_state != "fault" or not self.fault:
            return False, "no interrupted job"
        if not self.link_up:
            return False, "waiting for controller connection"
        if self.reconnect_stage != "ready":
            return False, "checking controller after reconnect"
        if self.flush_stage in ("holding", "flushing"):
            return False, "waiting for machine to stop"
        st = self.status["state"]
        if st.startswith("Alarm"):
            return False, "controller is in alarm — home ($H) first" if not self.pos_trusted else \
                "controller is in alarm — unlock ($X)"
        if not st.startswith("Idle"):
            return False, f"machine not idle ({st})"
        if not self.pos_trusted:
            return False, "machine position was lost — home ($H) before resuming"
        return True, "ok"

    def resume(self) -> bool:
        ok, why = self.can_resume()
        if not ok:
            self.on_log(f"Resume blocked: {why}", "err")
            return False
        self._refine_resume_point()
        prog, pid = self.job.resume_from_line(self.fault["resume_line"], self.fault.get("entry"))
        info = dict(self.fault)
        shape = self.job.paths[pid].shape if pid is not None else ""
        self.start(prog)
        self.on_event("resumed", {"path": pid, "shape": shape, "from_kind": info["kind"],
                                  "line": info["resume_line"]})
        return True

    def _refine_resume_point(self):
        """Machine is idle with a trusted position, so find exactly where it stopped. Scan forward from the
        conservative estimate. The first line that ends at the head position means everything up to it is done.
        The first segment that passes through the head position (stopped by a feed hold) means re-enter right
        there. Taking the first match never skips unburned work."""
        f = self.fault
        f.pop("entry", None)
        if f.get("uncertain"):                 # the count was off: the position can't tell which lines ran
            return
        lo, hi = f["resume_line"], min(f.get("max_sent", -1), len(self.job.lines) - 1)
        if f.get("err_line") is not None:
            # The controller rejected that line, so it was never cut — whatever ran after it. The resume point may
            # move forward up to that line, never past it (the lines sent behind it may well have run: matching
            # the head position against them would skip the rejected move).
            hi = min(hi, f["err_line"] - 1)
        if hi < lo or not self.pos_trusted:
            return
        if not f.get("pos_lost"):
            lo_now = lo
            if not f.get("flushed_early") and f.get("acked"):
                # no hold/flush before the machine ran dry and no reset: every acknowledged line was planned and
                # has therefore been burned completely
                lo_now = max(lo, f["acked"] - 1)
            if self._match_position(lo_now, hi, self.status["wpos"][0], self.status["wpos"][1], "machine position"):
                return
        if f.get("last_pos"):
            # head position at the last status before the failure: it only moved forward from there
            self._match_position(lo, hi, f["last_pos"][0], f["last_pos"][1], "last known position")

    def _match_position(self, lo, hi, wx, wy, what) -> bool:
        f = self.fault
        x = y = None
        for i in range(0, hi + 1):
            ln = self.job.lines[i]
            if not MOTION_RE.match(ln):
                continue
            px, py = x, y
            for k, v in XY_RE.findall(ln):
                if k == "X":
                    x = float(v)
                else:
                    y = float(v)
            if i < lo or x is None or y is None:
                continue
            if abs(x - wx) < 0.003 and abs(y - wy) < 0.003:
                f["resume_line"] = i + 1
                self.on_log(f"resume point from {what}: end of line {i} (estimate was {lo})", "info")
                return True
            if ln.startswith("G1") and px is not None and py is not None and self._on_segment(px, py, x, y, wx, wy):
                f["resume_line"] = i
                f["entry"] = (wx, wy)
                self.on_log(f"resume point from {what}: part-way along line {i} (estimate was {lo})", "info")
                return True
        return False

    @staticmethod
    def _on_segment(x0, y0, x1, y1, px, py, tol=0.01):
        vx, vy = x1 - x0, y1 - y0
        L2 = vx * vx + vy * vy
        if L2 < 1e-12:
            return False
        u = ((px - x0) * vx + (py - y0) * vy) / L2
        if u <= 0 or u >= 1:
            return False
        return ((x0 + u * vx - px) ** 2 + (y0 + u * vy - py) ** 2) ** 0.5 <= tol

    def abort(self):
        self.cool_state = None
        was = self.job_state
        self.job = None
        self.job_state = "none"
        self.fault = None
        self.queue.clear()
        if self.link_up and was == "running":
            self.write(RT_HOLD)
            self.flush_stage = "holding"
            self.hold_t = self.clock()
            self.expect_reset = True
        self.on_event("aborted", {})

    def mark_homed(self):
        self.pos_trusted = True

    # ================================================================== sending
    def _cap(self) -> int:
        cap = self.rx_cfg
        if self.rx_total:
            cap = min(cap, self.rx_total - 1)
        return max(cap, 16)

    def _ahead_too_far(self) -> bool:
        if not self.failsafe or not self.lookahead_s:
            return False
        j = self.job
        e = min(self.exec_est, self.next_idx)
        if self.next_idx - e <= 2:            # always keep the next couple of blocks queued (smooth motion)
            return False
        return j.cum_t[self.next_idx] - j.cum_t[e] > self.lookahead_s

    def _sync_due(self) -> bool:
        """Once a second of job time: wait until every line sent has been acknowledged before sending on. If a
        line (or its 'ok') got lost on the way, that is then noticed within about a second of cutting, not at the
        end of the job. Normally the wait is one round trip on the link (the lookahead cap keeps the controller's
        planner shallow). Inside a path of very short moves, where even that could starve the planner, it waits
        for the next path boundary instead."""
        if not self.failsafe or not self.inflight or not self.sync_every_s:
            return False
        j, i = self.job, self.next_idx
        if j.cum_t[i] - j.cum_t[min(self.sync_line, i)] < self.sync_every_s:
            return False
        if i == 0 or j.line_path[i] != j.line_path[i - 1] or j.line_path[i] < 0:
            return True
        return j.cum_t[min(i + 10, len(j.cum_t) - 1)] - j.cum_t[i] >= 0.2

    PRIME_S, PRIME_LINES = 0.6, 8

    def _priming(self, j) -> bool:
        """May line j be sent while the line before it is still unanswered? Not if that line would start the moment
        it arrives: were it rejected (corrupted on the way), line j would already be cutting from the wrong place
        before a stop could reach the controller. That is the case right after the controller stood idle (job
        start, resume, a controller without buffer reports between two batches): its planner is empty. So until
        the line before j has at least PRIME_S of motion queued ahead of it, lines go one at a time, and a
        rejected line is simply sent again, exactly. Runs of very short moves stop priming after PRIME_LINES:
        there a wrong start point moves the cut by less than the moves are long."""
        if j is None or not self.failsafe or self.job is None or self.job_state != "running":
            return False
        t = self.job.cum_t
        i0 = min(self._idle_idx, j)
        if j <= i0 or t[j - 1] - t[i0] >= self.PRIME_S:
            return False
        return j - i0 < self.PRIME_LINES or t[min(j + 1, len(t) - 1)] - t[j] >= 0.02

    def _pump(self):
        if not self.link_up or self.reconnect_stage != "ready":
            return
        if self.flush_stage in ("holding", "flushing"):
            return
        now = self.clock()
        if self.job_state == "running" and self.job and not self.inflight and not self.queue:
            self.sync_line = self.next_idx                  # everything sent so far has been acknowledged
        while True:
            if not self.queue:
                if (self.job_state == "running" and self.job and self.next_idx < len(self.job.lines)
                        and not self.sync_wait and not self._ahead_too_far() and not self.cool_state
                        and not self._sync_due()):
                    if self._cool_due():
                        self.cool_state = "draining"
                        self.on_event("cooling", {"phase": "draining"})
                        break
                    ln = self.job.lines[self.next_idx]
                    if self.may_fire is not None and line_fires(ln, True) and not self.may_fire():
                        self._fault("not_armed", "the laser isn't armed any more (it was off for a while) — "
                                    "confirm with the goggles prompt to continue")
                        break
                    sp = re.search(r"\bM0?([34])\b", ln)
                    if sp:
                        self._spindle_cmd = f"M{sp.group(1)}"
                    self.queue.append((ln, self.next_idx))
                    self.next_idx += 1
                else:
                    break
            line, j = self.queue[0]
            n = len(line) + 1
            if self.inflight:
                if (self.safe_mode or self._priming(j)) and j is not None:
                    break
                if sum(x[0] for x in self.inflight) + n > self._cap():
                    break
            if self.sync_wait and j is not None:
                break
            self.queue.popleft()
            self.inflight.append((n, j, line, now))
            self.write((line + "\n").encode("ascii", "ignore"))
            self.last_send = now
            self.total_lines_sent += 1
            if j is None:
                self.on_log(self._masked.pop(line, line), "tx")

    # ================================================================== receiving
    def feed(self, data: bytes):
        self._rxbuf += data
        while b"\n" in self._rxbuf:
            raw, self._rxbuf = self._rxbuf.split(b"\n", 1)
            line = raw.decode("ascii", "ignore").strip()
            if line:
                self._handle(line)
        if len(self._rxbuf) > 512:              # garbage without newlines
            self._rxbuf = b""

    def _handle(self, line: str):
        now = self.clock()
        self.last_rx = now
        if line.startswith("<"):
            self._parse_status(line, now)
            return
        if line == "ok" or line.startswith("error"):
            self._on_ack(line, now)
            return
        if line.startswith("ALARM"):
            code = self._code(line)
            self.on_log(f"{line}  {GRBL_ALARMS.get(code, '')}", "err")
            if code in POS_LOST_ALARMS:
                self.pos_trusted = False
            if self.job_state == "running":
                self._fault("alarm", f"ALARM:{code} {GRBL_ALARMS.get(code, '')}", hold=False, flush=True)
            return
        if line.startswith("Grbl") or "FluidNC" in line:
            self._on_banner(line, now)
            return
        m = SETTING_RE.match(line)
        if m and self.settings_collect is not None:
            self.settings_collect[int(m.group(1))] = m.group(2)
        if line.startswith("[VER:"):
            self.firmware = line[5:-1]
        self.on_log(line, "rx")

    @staticmethod
    def _code(line):
        try:
            return int(line.split(":")[1].split()[0])
        except (IndexError, ValueError):
            return 0

    def _on_ack(self, line, now):
        is_err = line.startswith("error")
        if not self.inflight:
            if self.failsafe:
                self.on_log(f"unexpected '{line}' — ack desync, pausing stream until controller buffer drains",
                            "err")
                self.sync_wait = True
                self.on_event("warning", {"kind": "desync"})
            return
        n, j, txt, t_sent = self.inflight.popleft()
        self.last_ok = now
        if is_err:
            code = self._code(line)
            msg = f"{line} {GRBL_ERRORS.get(code, '')} ← '{txt}'"
            if j is not None and self.job_state == "running":
                behind = any(x[1] is not None for x in self.inflight)
                if self.failsafe and (self.safe_mode or not behind) and self.retries < 2:
                    # nothing after this line was sent, so re-sending it is exact
                    self.retries += 1
                    self.on_log(msg + f"  → resending (retry {self.retries})", "err")
                    self.queue.appendleft((txt if self.retries == 1 else self.job.lines[j], j))
                    self._pump()
                    return
                if self.failsafe:
                    self.on_log(msg, "err")
                    self._fault("gcode_error", msg, err_line=j)
                    return
                self.on_log(msg + "  (ignored)", "err")
            else:
                self.on_log(msg, "err")
        else:
            self.retries = 0
            if j is None:
                self.on_log("ok", "rx")
                if txt.upper().startswith("G10 L20") and self.job_state != "fault":
                    self.pos_trusted = True            # operator set a new work origin at the head
                if txt.upper() == "$H":
                    self.pos_trusted = True            # homing re-references the machine position
                    self.on_event("homed", {})
        if self.settings_collect is not None and txt == "$$":
            self.on_settings(self.settings_collect)
            self.settings_collect = None
        if j is not None and self.job_state == "running":
            self.acked = j + 1
            self.on_progress(self.acked, len(self.job.lines))
        self._pump()

    def _on_banner(self, line, now):
        self.on_log(line, "rx")
        self.queue = deque(q for q in self.queue if q[1] is None)
        self.inflight.clear()
        self.sync_wait = False
        self.banner_since_up = True
        if self.expect_reset:
            self.expect_reset = False
            if self.flush_stage == "flushing":
                self.flush_stage = "done"
                self.on_event("flushed", {})
            return
        # unexpected reset: power glitch, USB DTR auto-reset, watchdog, e-stop button
        if self.reconnect_stage == "settle":
            return                              # judged when the reconnect settles
        self.pos_trusted = False
        if self.job_state == "running":
            self._fault("controller_reset", "controller reset itself during the job", hold=False)
        self.on_event("controller_reset", {})

    def _parse_status(self, line, now):
        m = STATUS_RE.match(line)
        if not m:
            return
        if self.polls:
            poll_t = self.polls.popleft()
        else:
            poll_t = now
        st = self.status
        st["state"] = m.group(1)
        st["bf"] = None
        parts = m.group(2).split("|")
        # accessory state (A:S = laser on via M3, A:C = via M4). GRBL sends it alongside Ov, and leaves it
        # out of such a report when nothing is on; reports without Ov keep the last known value.
        if any(p.startswith("A:") for p in parts):
            st["acc"] = next(p[2:] for p in parts if p.startswith("A:"))
        elif any(p.startswith("Ov:") for p in parts) or "acc" not in st:
            st["acc"] = ""
        for part in parts:
            if ":" not in part:
                continue
            k, v = part.split(":", 1)
            try:
                nums = [float(x) for x in v.split(",")]
            except ValueError:
                continue
            if k == "MPos":
                st["mpos"] = tuple((nums + [0, 0, 0])[:3])
                st["wpos"] = tuple(a - b for a, b in zip(st["mpos"], st["wco"]))
            elif k == "WPos":
                st["wpos"] = tuple((nums + [0, 0, 0])[:3])
                st["mpos"] = tuple(a + b for a, b in zip(st["wpos"], st["wco"]))
            elif k == "WCO":
                st["wco"] = tuple((nums + [0, 0, 0])[:3])
                st["wpos"] = tuple(a - b for a, b in zip(st["mpos"], st["wco"]))
            elif k == "Bf" and len(nums) >= 2:
                st["bf"] = (int(nums[0]), int(nums[1]))
            elif k == "FS" and nums:
                st["feed"] = nums[0]
                st["power"] = nums[1] if len(nums) > 1 else 0
            elif k == "Ov" and len(nums) >= 3:
                st["ov"] = tuple(int(x) for x in nums[:3])
        state = st["state"]
        bf = st["bf"]
        idle = state.startswith(("Idle", "Check"))      # "Check" = GRBL $C check mode (no motion)
        inflight_bytes = sum(x[0] for x in self.inflight)
        if bf and idle:
            self.planner_size = max(self.planner_size if self.rx_total else 0, bf[0])
            if not self.inflight and not self.queue:
                self.rx_total = bf[1]

        # ---- reconnect settle: decide whether the position survived, flush any partial line
        if self.reconnect_stage == "settle" and now - self.up_time > 0.6 and not state.startswith(("Run", "Jog")):
            last = self.last_mpos_before_drop
            moved_to_zero = last is not None and abs(st["mpos"][0]) < 1e-3 and abs(st["mpos"][1]) < 1e-3 and \
                (abs(last[0]) > 0.5 or abs(last[1]) > 0.5)
            if state.startswith("Alarm") or (self.banner_since_up and moved_to_zero):
                self.pos_trusted = False
            self.reconnect_stage = "ready"
            self.expect_reset = True
            self.flush_stage = "flushing"
            self.write(RT_RESET)                # clears any half-received line in the controller
            self.on_event("reconnected", {"pos_trusted": self.pos_trusted})

        # ---- executing-line snapshot (frozen once a fault has happened)
        if self.job_state == "running" and self.job:
            self._estimate_exec(bf, idle)
            self.last_run_wpos = (st["wpos"][0], st["wpos"][1])
            if idle and not self.inflight and not self.queue and (not bf or bf[0] >= self.planner_size):
                self._idle_idx = self.next_idx          # planner empty: the next moves run the moment they arrive

        if self.failsafe and bf and self.rx_total:
            used = self.rx_total - bf[1]
            # desync guard: controller holds more bytes than we think are in flight
            # (used can never exceed what we count as unacknowledged; bytes still in transit only add margin)
            if used > inflight_bytes + 1 and not self.sync_wait:
                self.sync_wait = True
                self.on_log(f"buffer desync (controller {used} B, expected ≤{inflight_bytes} B) — pausing",
                            "err")
                self.on_event("warning", {"kind": "desync"})
            if self.sync_wait and used == 0 and bf[0] > 0 and now - self.last_ok > 0.3:
                self.inflight.clear()
                self.sync_wait = False
                self.on_log("buffer re-synchronised", "info")
            # lost-ack detector: controller idle and empty, yet acks are owed for bytes sent before the poll
            if (self.inflight and used == 0 and idle and bf[0] >= self.planner_size
                    and poll_t > self.inflight[0][3] + 0.05 and now - self.last_ok > 0.75):
                if self.job_state == "running":
                    oldest = next((x[1] for x in self.inflight if x[1] is not None), None)
                    self._fault("ack_lost", "controller idle with acks outstanding (lost data)",
                                err_line=oldest, hold=False, flush=True)
                else:
                    self.inflight.clear()
        elif self.failsafe and not bf and self.sync_wait and idle and now - self.last_ok > 1.0:
            # controllers that don't report their buffers: idle for a second means the buffer has drained
            self.inflight.clear()
            self.sync_wait = False
            self.on_log("buffer re-synchronised", "info")
        elif (self.failsafe and not bf and self.inflight and idle and self.job_state == "running"
              and poll_t > self.inflight[0][3] + 0.05 and now - self.last_ok > 1.5):
            # same check for controllers that don't report their buffers: idle, yet replies are owed
            oldest = next((x[1] for x in self.inflight if x[1] is not None), None)
            self._fault("ack_lost", "controller idle with acks outstanding (lost data)",
                        err_line=oldest, hold=False, flush=True)

        # ---- fault flow: wait for hold to complete, then flush with a soft reset
        if self.flush_stage == "holding":
            if state.startswith(("Hold:0", "Idle", "Alarm")) or now - self.hold_t > 3.0:
                if now - self.hold_t > 3.0 and not state.startswith(("Hold:0", "Idle")):
                    self.pos_trusted = False
                self.flush_stage = "flushing"
                self.expect_reset = True
                self.write(RT_RESET)

        # ---- completion
        if (self.job_state == "running" and self.job and self.acked >= len(self.job.lines) and idle
                and (bf is None or bf[0] >= self.planner_size) and poll_t > self.last_ok):
            self.job_state = "none"
            self.on_event("job_done", {"label": self.job.label})
            self.job = None
        self.on_status(st)
        self._pump()

    def _estimate_exec(self, bf, idle=False):
        job = self.job
        m = job.motion_prefix[self.acked]
        if bf:
            used = max(0, self.planner_size - bf[0])
        elif idle:
            used = 0                                           # no Bf, but Idle: everything acknowledged has run
        else:
            used = self.planner_size + 1                       # no Bf: assume planner full (conservative)
            if not self._no_bf_warned and self.acked > 30:
                self._no_bf_warned = True
                self.on_log("this controller doesn't report its buffer state (Bf in the status report, $10): Edge "
                            "Burn can't see how far ahead it is, so it sends a few seconds of moves at a time. "
                            "Expect short pauses on long lines.", "err")
        if used == 0:
            self.exec_est = self.acked
            return
        k = m - used - 1                                        # one extra block of margin
        self.exec_est = job.motion_idx[k] if k >= 0 else 0

    # ================================================================== faults
    def _fault(self, kind: str, detail: str, err_line: int | None = None, hold: bool = True, flush: bool = False):
        if self.job_state != "running":
            return
        self.job_state = "fault"
        idx = self.exec_est
        if err_line is not None:
            idx = min(idx, err_line)
        uncertain = kind == "ack_lost"
        if uncertain:
            # The count is off by one: a reply was lost, or a whole line was (then one move was skipped, and every
            # reply since has been matched to the wrong line). The two can't be told apart, so go back to the
            # last point where the count was known to be right and cut again from there.
            idx = min(idx, self.sync_line)
            detail += " — a reply or a move was lost on the way; resume cuts the last moves again so nothing is skipped"
        self.queue = deque(q for q in self.queue if q[1] is None)
        if self.link_up and self.failsafe:
            if hold:
                self.write(RT_HOLD)
                self.flush_stage = "holding"
                self.hold_t = self.clock()
            elif flush:
                self.flush_stage = "flushing"
                self.expect_reset = True
                self.write(RT_RESET)
        pid = self.job.path_for_line(idx)
        shape = self.job.paths[pid].shape if pid is not None else ""
        done = idx / max(1, len(self.job.lines))
        self.fault = {"kind": kind, "detail": detail, "resume_line": idx, "resume_path": pid, "shape": shape,
                      "done": done, "t": self.clock(), "max_sent": self.next_idx - 1,
                      "last_pos": self.last_run_wpos, "pos_lost": not self.pos_trusted,
                      "acked": self.acked, "flushed_early": bool(self.link_up and self.failsafe and hold),
                      "uncertain": uncertain, "err_line": err_line}
        self.on_log(f"FAULT [{kind}] {detail} — resume point: path {pid} ({shape}), "
                    f"{done * 100:.0f}% of job", "err")
        self.on_event("fault", dict(self.fault))

    # ================================================================== timers
    def tick(self):
        if not self.link_up:
            return
        now = self.clock()
        grace = 3.0 if self.reconnect_stage == "settle" else 0.0     # controller may be booting (DTR reset)
        if now - self.last_rx > self.link_timeout + grace:
            self.on_log(f"no data from controller for {self.link_timeout:.1f}s — link considered dead", "err")
            self.on_event("link_dead", {})
            return
        if now - self.last_poll >= self.POLL:
            if not self.polls or now - self.polls[-1] > 0.6:
                if self.polls and now - self.polls[-1] > 0.6:
                    self.polls.clear()
                self.polls.append(now)
                self.last_poll = now
                self.write(RT_STATUS)
        if self.cool_state and self.job_state == "running":
            self._cool_tick(now)
        elif self.cool_state and self.job_state != "running":
            self.cool_state = None
        if self.flush_stage == "flushing" and self.expect_reset and now - getattr(self, "hold_t", now) > 6:
            self.expect_reset = False
            self.flush_stage = "done"

    def checkpoint(self) -> dict | None:
        if not self.job:
            return None
        return {"job": self.job.to_dict(), "state": self.job_state,
                "resume_line": (self.fault or {}).get("resume_line", self.exec_est),
                "fault": self.fault, "mpos": list(self.status["mpos"]),
                "last_pos": (self.fault or {}).get("last_pos", self.last_run_wpos),
                "max_sent": (self.fault or {}).get("max_sent", self.next_idx - 1)}

    def load_checkpoint(self, cp: dict):
        self.job = JobProgram.from_dict(cp["job"])
        self.job_state = "fault"
        f = cp.get("fault") or {}
        idx = cp.get("resume_line", 0)
        pid = self.job.path_for_line(idx)
        self.fault = {"kind": f.get("kind", "app_restart"), "detail": "restored from journal",
                      "resume_line": idx, "resume_path": pid,
                      "shape": self.job.paths[pid].shape if pid is not None else "", "done": 0, "t": 0,
                      "last_pos": cp.get("last_pos"), "max_sent": cp.get("max_sent", len(self.job.lines) - 1),
                      "pos_lost": True}
        self.pos_trusted = False          # app was closed: never assume the head stayed put
