"""Simulated GRBL 1.1 laser controller and link models (USB serial / WiFi telnet) with fault injection.

Models the parts that matter for streaming failures:
- 128-byte RX buffer: non-realtime bytes are dropped on overflow. Realtime bytes (? ! ~ 0x18) are picked
  out on arrival.
- 80-character line buffer. Lines are parsed only when the 15-block planner has room, and 'ok' is sent once
  the line is planned.
- Motion at the programmed feed. Feed hold decelerates (~40 ms) to Hold:0.
- M4 laser: burns only while moving on G1 with S>0. Every burned segment is recorded in real machine space.
- Soft reset keeps the position when idle or hold-complete, and gives ALARM:3 when moving. A power or DTR
  reset zeroes the believed position while the head stays where it is, so a resume without homing burns in
  the wrong place.
- Homing ($H) re-references the believed position to the physical one.

Ground truth for safety checks (independent of what the host believes):
- beam: is the laser emitting right now. M4 in laser mode: only while moving on a burn move. M3 in laser mode
  (constant power): also while standing still after a burn move, until S0 / M5 / hold / reset. Laser mode off
  ($32=0): whenever M3/M4 is active with S>0, moving or not, hold or not. A frozen controller keeps its output.
- still_beam: every interval the beam was on with the head not moving (the fire hazard), beam_on_s, beam_log.
Firmware variants (constructor arguments; the defaults are the classic behaviour): buffer sizes, $10 status
options (MPos/WPos, Bf field), how often WCO is reported, feed-hold deceleration from an acceleration value.
"""
from __future__ import annotations

import math
import random
import re
from collections import deque

TOKEN = re.compile(r"([A-Z])([-+]?(?:\d+\.?\d*|\.\d+))")
KNOWN = set("GMXYZSFNPL")


class SimGrbl:
    RX = 128
    PLANNER = 15
    RAPID = 6000.0

    def __init__(self, homing=True, soft_limits=None, ip="192.168.1.57", *, laser_mode=True, accel=None,
                 rx=None, planner=None, s10=3, bf=True, wco_every=1, hold_laser_off=True, banner=None):
        self.RX = rx or self.RX
        self.PLANNER = planner or self.PLANNER
        self.settings = {10: s10, 30: 1000, 32: 1 if laser_mode else 0, 130: 400, 131: 400}
        self.accel = accel                  # mm/s²: feed hold takes speed/accel to stop (None: 40 ms)
        self.bf = bf                        # firmware can report Bf: at all
        self.wco_every = max(1, wco_every)  # WCO only in every n-th status report (real GRBL: 10 or 30)
        self.hold_laser_off = hold_laser_off
        self.banner_text = banner or "Grbl 1.1h ['$' for help]"
        self.beam = False                   # ground truth: is the laser emitting
        self.beam_log: list[tuple] = []     # (t, 1/0) transitions
        self.beam_on_s = 0.0
        self.still_beam: list[tuple] = []   # (t_start, seconds): beam on while the head stood still
        self._still = None
        self._m3_on = False
        self._reports = 0
        self.homing = homing
        self.check_mode = False
        self.ip = ip
        self.wifi = {"sta_ssid": "", "mode": "AP"}
        self.soft_limits = soft_limits      # (xmax, ymax) machine travel, or None
        self.out = lambda b: None
        self.wco = [50.0, 30.0]          # work offset persists (EEPROM), like G10 L20
        self.phys = [0.0, 0.0]           # where the head really is
        self.belief = [0.0, 0.0]         # what GRBL thinks (MPos)
        self.burns: list[tuple] = []
        self.events: list[tuple] = []    # (t, kind): hold, resume, reset, M3/M4/M5 — for safety tests
        self.last_burn_t = None          # sim time the laser last burned
        self.t_now = 0.0
        self.powered = True
        self.frozen = False
        self.starves: list[tuple] = []   # (t, seconds) the head sat waiting for moves mid-job (host too slow)
        self._gap = 0.0
        self._boot()

    # ---------------------------------------------------------------- state
    def _boot(self, alarm=False):
        self.rx = bytearray()
        self.line = bytearray()
        self.planner = deque()
        self.cur = None
        self.hold = False
        self.hold_t = 0.0
        self.state = "Alarm" if alarm else "Idle"
        self.modal = {"motion": 0, "S": 0.0, "F": 0.0, "spindle": 5}
        self.homing_until = None
        self.want_status = False
        self.boot_until = None
        self.hold_decel = 0.04
        self._m3_on = False

    def banner(self):
        self.out(b"\r\n" + self.banner_text.encode() + b"\r\n")
        if self.state == "Alarm":
            self.out(b"[MSG:'$H'|'$X' to unlock]\r\n")

    def power_reset(self, t, boot_time=1.6):
        """Brown-out / DTR auto-reset: buffers lost, believed position zeroed, head physically unmoved."""
        self._boot(alarm=self.homing)
        self.belief = [0.0, 0.0]
        self.boot_until = t + boot_time

    def soft_reset(self):
        moving = self.cur is not None and not (self.hold and self.state == "Hold:0")
        self._boot(alarm=moving)
        if moving:
            self.events.append((self.t_now, "alarm3"))     # reset while moving: position can't be trusted
            self.out(b"ALARM:3\r\n")
        self.banner()

    # ---------------------------------------------------------------- input
    def receive(self, data: bytes, t: float):
        self.t_now = t
        if not self.powered or self.frozen or (self.boot_until and t < self.boot_until):
            return
        for b in data:
            c = bytes([b])
            if c == b"?":
                self.want_status = True
            elif c == b"!":
                self.events.append((t, "hold"))
                if self.cur or self.planner:
                    if not self.hold:
                        self.hold, self.hold_t, self.state = True, t, "Hold:1"
                        v = (self.cur["feed"] / 60.0) if self.cur else 0.0
                        self.hold_decel = max(0.04, v / self.accel) if self.accel else 0.04
            elif c == b"~":
                if self.hold:
                    self.hold = False
                    self.state = "Run" if (self.cur or self.planner) else "Idle"
            elif c == b"\x18":
                self.events.append((t, "reset"))
                self.soft_reset()
            elif b == 0x85:                            # jog cancel: stop and drop queued jog motions
                if self.cur and self.cur.get("jog"):
                    self.cur = None
                self.planner = deque(x for x in self.planner if not x.get("jog"))
                if self.state == "Jog":
                    self.state = "Idle"
            elif b >= 0x80:
                pass                                   # overrides: ignored in sim
            else:
                if len(self.rx) < self.RX - 1:
                    self.rx.append(b)
                # else: overflow — byte silently lost (real GRBL behaviour)

    # ---------------------------------------------------------------- protocol loop
    def _parse(self, text: str):
        """Returns ('ok', action) or ('error', code)."""
        s = text.upper().replace(" ", "")
        if not s:
            return "ok", None
        if text.startswith("[ESP"):                    # ESP3D-style WiFi commands (Atomstack / MKS DLC32)
            return "ok", ("esp", text.strip())
        if s.startswith("$"):
            if s == "$I":
                return "ok", ("info",)
            if s == "$G":
                return "ok", ("gstate",)
            if s == "$C":
                return "ok", ("check",)
            if s == "$H":
                return ("error", 5) if not self.homing else ("ok", ("home",))
            if s == "$X":
                return "ok", ("unlock",)
            if s == "$$":
                return "ok", ("settings",)
            if s.startswith("$J="):
                if self.state not in ("Idle", "Jog"):
                    return "error", 8
                toks = [(m.group(1), float(m.group(2))) for m in TOKEN.finditer(s[3:])]
                w = {k: v for k, v in toks if k != "G"}
                gs = [v for k, v in toks if k == "G"]
                w["_abs"] = 53 if 53 in gs else 90 if 90 in gs else 91
                return "ok", ("jog", w)
            m = re.match(r"^\$(\d+)=([-\d.]+)$", s)
            if m:
                return "ok", ("setting", int(m.group(1)), float(m.group(2)))
            return "error", 3
        if self.state == "Alarm":
            return "error", 9
        pos = 0
        words = []
        for m in TOKEN.finditer(s):
            if m.start() != pos:
                return "error", 1 if s[pos].isalpha() else 2
            words.append((m.group(1), float(m.group(2))))
            pos = m.end()
        if pos != len(s):
            ch = s[pos]
            return "error", (20 if ch.isalpha() and ch not in KNOWN else 1 if ch.isalpha() else 2)
        for w, v in words:
            if w not in KNOWN:
                return "error", 20
        return "ok", ("gcode", words)

    def _apply(self, words):
        """Returns a motion block or None."""
        target = list(self.belief)
        has_xy = False
        g10 = False
        for w, v in words:
            if w == "G":
                if v in (0, 1):
                    self.modal["motion"] = int(v)
                elif v == 10:
                    g10 = True
            elif w == "M":
                if v in (3, 4, 5):
                    if self.modal["spindle"] != int(v):
                        self.events.append((self.t_now, f"M{int(v)}"))
                    self.modal["spindle"] = int(v)
                elif v == 2:
                    self.modal.update(spindle=5, motion=0)
            elif w == "S":
                self.modal["S"] = v
            elif w == "F":
                self.modal["F"] = v
            elif w == "X":
                target[0] = v + self.wco[0]; has_xy = True
            elif w == "Y":
                target[1] = v + self.wco[1]; has_xy = True
        if not has_xy:                        # a spindle / power change with no move (M3 can light up standing still)
            sp, S = self.modal["spindle"], self.modal["S"]
            if sp == 5 or S <= 0:
                self._m3_on = False
            elif sp == 3 and self.modal["motion"] == 1 and self.cur is None and not self.planner:
                self._m3_on = True
        if g10 or not has_xy:
            return None
        if math.hypot(target[0] - self._plan_end()[0], target[1] - self._plan_end()[1]) < 1e-6:
            return None
        if self.soft_limits and not (0 <= target[0] <= self.soft_limits[0] and 0 <= target[1] <= self.soft_limits[1]):
            return "softlimit"
        g1 = self.modal["motion"] == 1
        feed = self.modal["F"] if g1 else self.RAPID
        laser = g1 and self.modal["spindle"] in (3, 4) and self.modal["S"] > 0
        start = self._plan_end()
        return {"start": start, "end": target, "feed": max(feed, 1.0), "laser": laser, "done": 0.0}

    def _plan_end(self):
        if self.planner:
            return list(self.planner[-1]["end"])
        if self.cur:
            return list(self.cur["end"])
        return list(self.belief)

    def _beam_set(self, on: bool, t: float, dt: float, moving: bool):
        if on != self.beam:
            self.beam = on
            self.beam_log.append((round(t, 3), int(on)))
        if on:
            self.beam_on_s += dt
            self.last_burn_t = t
        if on and not moving:
            if self._still is None:
                self._still = [t, 0.0]
            self._still[1] += dt
        elif self._still is not None:
            if self._still[1] > 0.004:
                self.still_beam.append((round(self._still[0], 3), round(self._still[1], 3)))
            self._still = None

    def still_total(self) -> float:
        return round(sum(d for _, d in self.still_beam) + (self._still[1] if self._still else 0.0), 3)

    def step(self, t: float, dt: float):
        self.t_now = t
        if not self.powered:
            self._beam_set(False, t, dt, False)
            return
        if self.frozen:                               # firmware hang: the output stays as it was
            self._beam_set(self.beam, t, dt, False)
            return
        if self.boot_until:
            if t < self.boot_until:
                return
            self.boot_until = None
            self.banner()
        moved = moved_laser = False
        # consume RX into the line buffer and plan complete lines
        while self.homing_until is None:
            if b"\n" not in self.line:
                if not self.rx:
                    break
                c = self.rx.pop(0)
                if c == 0x0D:
                    continue
                self.line.append(c)
                if len(self.line) > 80 and c != 0x0A:
                    self.line = bytearray()
                    self.out(b"error:14\r\n")
                continue
            text = self.line[:-1].decode("ascii", "replace")
            kind, act = self._parse(text)
            if kind == "error":
                self.line = bytearray()
                self.out(f"error:{act}\r\n".encode())
                continue
            if act and act[0] == "gcode" and self.check_mode:
                self._apply(act[1])                      # parsed and validated, never moved
                self.planner.clear()
                self.line = bytearray()
                self.out(b"ok\r\n")
                continue
            if act and act[0] == "gcode":
                if len(self.planner) + (1 if self.cur else 0) >= self.PLANNER:
                    break                                # planner full: wait, keep line
                blk = self._apply(act[1])
                if blk == "softlimit":                   # GRBL: hold, flush, ALARM:2, position kept
                    self.planner.clear(); self.cur = None; self.rx = bytearray(); self.line = bytearray()
                    self.state = "Alarm"
                    self.out(b"ALARM:2\r\n")
                    break
                if blk:
                    self.planner.append(blk)
            elif act and act[0] == "home":
                self.homing_until = t + 2.0
                self.state = "Home"
                self.line = bytearray()
                break                                    # 'ok' is sent when the cycle completes
            elif act and act[0] == "jog":
                w = act[1]
                if len(self.planner) + (1 if self.cur else 0) >= self.PLANNER:
                    break
                e = self._plan_end()
                if w.get("_abs") == 91:
                    tgt = [e[0] + w.get("X", 0.0), e[1] + w.get("Y", 0.0)]
                else:                                  # G90: work coordinates, G53: machine coordinates
                    off = (0.0, 0.0) if w["_abs"] == 53 else self.wco
                    tgt = [w["X"] + off[0] if "X" in w else e[0], w["Y"] + off[1] if "Y" in w else e[1]]
                self.planner.append({"start": e, "end": tgt, "feed": w.get("F", 1000.0), "laser": False,
                                     "done": 0.0, "jog": True})
                self.state = "Jog"
            elif act and act[0] == "info":
                self.out(f"[VER:1.1h.20211015:]\r\n[OPT:VL,{self.PLANNER},{self.RX}]\r\n".encode())
            elif act and act[0] == "gstate":
                self.out(f"[GC:G{self.modal['motion']} G54 G17 G21 G90 G94 M{self.modal['spindle']} M9 T0 "
                         f"F{self.modal['F']:g} S{self.modal['S']:g}]\r\n".encode())
            elif act and act[0] == "check":
                if self.check_mode:
                    self.check_mode = False
                    self.out(b"[MSG:Disabled]\r\nok\r\n")
                    self.line = bytearray()
                    self.soft_reset()                     # GRBL resets on leaving check mode
                    continue
                self.check_mode = True
                self.state = "Check"
                self.out(b"[MSG:Enabled]\r\n")
            elif act and act[0] == "esp":
                cmd = act[1]
                num, _, arg = cmd[4:].partition("]")
                if num == "111":
                    self.out((self.ip if self.wifi["mode"] == "STA" else "192.168.4.1").encode() + b"\r\n")
                elif num == "100":
                    self.wifi["sta_ssid"] = arg
                elif num == "110":
                    self.wifi["mode"] = arg or self.wifi["mode"]
                elif num == "800":
                    self.out(b"FW version:1.1h # FW target:grbl-embedded # hostname:atomstack # "
                             b"webcommunication: Sync: 8848\r\n")
                elif num == "444":
                    self.out(b"[MSG:Restart ongoing]\r\n")
            elif act and act[0] == "unlock":
                if self.state == "Alarm":
                    self.state = "Idle"
            elif act and act[0] == "settings":
                self.out("".join(f"${k}={v:g}\r\n" for k, v in self.settings.items()).encode())
            elif act and act[0] == "setting":
                self.settings[act[1]] = act[2]
            self.line = bytearray()
            self.out(b"ok\r\n")
        if self.homing_until is not None and t >= self.homing_until:
            self.homing_until = None
            self.phys = [0.0, 0.0]
            self.belief = [0.0, 0.0]
            self.state = "Idle"
            self.out(b"ok\r\n")
        # motion
        if self.hold and self.state == "Hold:1" and t - self.hold_t >= self.hold_decel:
            self.state = "Hold:0"
        moving_allowed = not (self.hold and self.state == "Hold:0") and self.homing_until is None
        if moving_allowed:
            budget = dt
            while budget > 1e-12:
                if self.cur is None:
                    if not self.planner:
                        break
                    self.cur = self.planner.popleft()
                    self._m3_on = bool(self.cur["laser"])
                    if self._gap > 0 and self.modal["spindle"] in (3, 4):     # the head waited for this block
                        self.starves.append((round(t, 3), round(self._gap, 3)))
                        self._gap = 0.0
                    if self.state not in ("Hold:1",):
                        self.state = "Jog" if self.cur.get("jog") else "Run"
                b = self.cur
                L = math.hypot(b["end"][0] - b["start"][0], b["end"][1] - b["start"][1])
                v = b["feed"] / 60.0
                remain = L * (1 - b["done"])
                d = min(remain, v * budget)
                frac0 = b["done"]
                b["done"] += d / L if L > 0 else 1
                moved = moved or d > 0
                if b["laser"] and d > 0:
                    moved_laser = True
                    p0 = self._lerp(b, frac0)
                    p1 = self._lerp(b, b["done"])
                    off = (self.phys[0] - self.belief[0], self.phys[1] - self.belief[1])
                    self.burns.append((p0[0] + off[0], p0[1] + off[1], p1[0] + off[0], p1[1] + off[1]))
                    self.last_burn_t = self.t_now
                pn = self._lerp(b, b["done"])
                dx, dy = pn[0] - self.belief[0], pn[1] - self.belief[1]
                self.belief = pn
                self.phys = [self.phys[0] + dx, self.phys[1] + dy]
                budget -= d / v if v > 0 else budget
                if b["done"] >= 1 - 1e-9:
                    self.cur = None
                else:
                    break
            if self.check_mode:
                self.state = "Check"
            elif self.cur is None and not self.planner and self.state in ("Run", "Hold:1", "Jog"):
                self.state = "Idle"
        if self.hold and self.cur is None and not self.planner:
            self.hold = False
            self.state = "Idle"
        # starvation: laser mode on (M3/M4), not held, nothing to do — the host isn't feeding moves fast enough.
        # Only gaps that end with new motion count (the wait for M5 at the end of a job doesn't).
        waiting = (self.modal["spindle"] in (3, 4) and not self.hold and self.homing_until is None
                   and self.state != "Alarm" and self.cur is None and not self.planner)
        if waiting:
            self._gap += dt
        elif self.cur is None and self.planner:
            pass                                       # recorded when the block is pulled (above)
        else:
            if self._gap > 0 and self.cur is not None and self.modal["spindle"] in (3, 4):
                self.starves.append((round(t, 3), round(self._gap, 3)))
            self._gap = 0.0
        # ground truth: is the laser emitting (see the module docstring)
        sp, S = self.modal["spindle"], self.modal["S"]
        if moved_laser:
            on = True
        elif self.state == "Alarm" or self.homing_until is not None:
            on = False
        elif int(self.settings.get(32, 1)) != 1:
            on = sp in (3, 4) and S > 0
        elif sp == 3:
            on = self._m3_on and S > 0 and not (self.state == "Hold:0" and self.hold_laser_off)
        else:
            on = False
        self._beam_set(on, t, dt, moved)
        if self.want_status:
            self.want_status = False
            self._reports += 1
            pa = self.PLANNER - len(self.planner) - (1 if self.cur else 0)
            ra = self.RX - len(self.rx)
            feed = self.cur["feed"] if self.cur and self.state == "Run" else 0
            acc = {3: "|A:S", 4: "|A:C"}.get(self.modal["spindle"], "") if self.modal["S"] > 0 else ""
            s10 = int(self.settings.get(10, 3))
            if s10 & 1:
                pos = f"MPos:{self.belief[0]:.3f},{self.belief[1]:.3f},0.000"
            else:
                pos = f"WPos:{self.belief[0] - self.wco[0]:.3f},{self.belief[1] - self.wco[1]:.3f},0.000"
            bf = f"|Bf:{pa},{ra}" if (self.bf and s10 & 2) else ""
            wco = (f"|WCO:{self.wco[0]:.3f},{self.wco[1]:.3f},0.000"
                   if self.wco_every == 1 or self._reports % self.wco_every == 1 else "")
            self.out(f"<{self.state}|{pos}{bf}|FS:{feed:.0f},{self.modal['S']:.0f}{wco}{acc}>\r\n".encode())

    @staticmethod
    def _lerp(b, f):
        return [b["start"][0] + (b["end"][0] - b["start"][0]) * f, b["start"][1] + (b["end"][1] - b["start"][1]) * f]


class Link:
    """Byte pipe with latency/bandwidth, drops, stalls, and per-message faults."""

    def __init__(self, kind: str, rng: random.Random):
        self.kind = kind
        self.rng = rng
        self.up = True
        self.h2d: deque = deque()     # (deliver_t, bytes)
        self.d2h: deque = deque()
        self.stall_until = 0.0
        self.faults: list[dict] = []   # one-shot message faults
        self.t = 0.0
        self.tx_free = 0.0

    def _latency(self):
        if self.kind == "usb":
            return 0.003
        return 0.006 + self.rng.expovariate(1 / 0.012)

    def host_send(self, data: bytes):
        if not self.up:
            return
        if b"\n" in data:
            for f in self.faults:
                if f["dir"] == "h2d" and not f.get("done") and self.t >= f["t"] and f["match"] in data:
                    f["done"] = True
                    data = f["fn"](data)
        if self.kind == "usb":                      # 115200 baud on the controller side
            start = max(self.t, self.tx_free)
            self.tx_free = start + len(data) / 11520.0
            when = self.tx_free + self._latency()
        else:
            when = self.t + self._latency()
        if self.h2d:
            when = max(when, self.h2d[-1][0])
        self.h2d.append((when, bytes(data)))

    def dev_send(self, data: bytes):
        if not self.up:
            return
        for f in self.faults:
            if f["dir"] == "d2h" and not f.get("done") and self.t >= f["t"] and data == f["match"]:
                f["done"] = True
                data = f["fn"](data)
                if not data:
                    return
        when = self.t + self._latency()
        if self.d2h:
            when = max(when, self.d2h[-1][0])
        self.d2h.append((when, data))

    def deliver(self, t, to_dev, to_host):
        self.t = t
        if not self.up or t < self.stall_until:
            return
        while self.h2d and self.h2d[0][0] <= t:
            to_dev(self.h2d.popleft()[1])
        while self.d2h and self.d2h[0][0] <= t:
            to_host(self.d2h.popleft()[1])

    def drop(self, to_dev, partial=True):
        """Link dies. Optionally the head chunk arrives half-way (half a G-code line in the controller)."""
        if partial and self.h2d:
            chunk = self.h2d[0][1]
            if len(chunk) > 4:
                to_dev(chunk[: len(chunk) // 2])
        self.h2d.clear()
        self.d2h.clear()
        self.up = False

    def restore(self):
        self.h2d.clear()
        self.d2h.clear()
        self.tx_free = self.t
        self.up = True
