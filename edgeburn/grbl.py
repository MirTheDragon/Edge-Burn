"""Qt-side controller link: transports + protocol Streamer + auto-discovery, auto-reconnect, journal, sleep block."""
from __future__ import annotations

import json
import sys
import time

from PySide6.QtCore import QObject, QTimer, Signal

from .protocol import (Streamer, JobProgram, RT_RESET, RT_STATUS, RT_HOLD, RT_RESUME, RT_JOG_CANCEL,
                       GRBL_ERRORS, GRBL_ALARMS)
from .transport import Scanner, make_transport, endpoint_label
from .model import CONFIG_DIR
from .laser_safety import (line_fires, line_turns_off, program_fires, StallWatchdog, WatchdogProcess,
                           kill_sequence, raw_write)

RT_FEED_100, RT_FEED_P10, RT_FEED_M10, RT_FEED_P1, RT_FEED_M1 = b"\x90", b"\x91", b"\x92", b"\x93", b"\x94"
RT_PWR_100, RT_PWR_P10, RT_PWR_M10, RT_PWR_P1, RT_PWR_M1 = b"\x99", b"\x9a", b"\x9b", b"\x9c", b"\x9d"
JOURNAL = CONFIG_DIR / "journal.json"

GRBL_SETTINGS = {
    0: "Step pulse (µs)", 1: "Step idle delay (ms)", 2: "Step port invert mask", 3: "Direction invert mask",
    4: "Step enable invert", 5: "Limit pins invert", 6: "Probe pin invert", 10: "Status report mask",
    11: "Junction deviation (mm)", 12: "Arc tolerance (mm)", 13: "Report inches", 20: "Soft limits",
    21: "Hard limits", 22: "Homing cycle", 23: "Homing dir invert mask", 24: "Homing feed (mm/min)",
    25: "Homing seek (mm/min)", 26: "Homing debounce (ms)", 27: "Homing pull-off (mm)",
    30: "Max spindle / laser S", 31: "Min spindle / laser S", 32: "Laser mode",
    100: "X steps/mm", 101: "Y steps/mm", 102: "Z steps/mm",
    110: "X max rate (mm/min)", 111: "Y max rate (mm/min)", 112: "Z max rate (mm/min)",
    120: "X accel (mm/s²)", 121: "Y accel (mm/s²)", 122: "Z accel (mm/s²)",
    130: "X max travel (mm)", 131: "Y max travel (mm)", 132: "Z max travel (mm)",
}


class _SleepBlock:
    """Keep Windows from sleeping while a job runs (a sleeping laptop drops USB and WiFi)."""
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001

    def set(self, on: bool):
        if sys.platform != "win32":
            return
        try:
            import ctypes
            flags = self.ES_CONTINUOUS | (self.ES_SYSTEM_REQUIRED if on else 0)
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
        except Exception:
            pass


class Grbl(QObject):
    log = Signal(str, str)
    status = Signal(object)
    connected = Signal(bool, str)            # up?, label
    progress = Signal(int, int)
    job_done = Signal(bool)
    settings_read = Signal(object)
    fault = Signal(object)
    event = Signal(str, object)
    scan_state = Signal(bool, str)           # scanning?, message
    found = Signal(object)

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg
        self.t0 = time.monotonic()
        self.transport = None
        self.endpoint: dict | None = None
        self.user_disconnect = True
        self.reconnecting = False
        self.sleep = _SleepBlock()
        self.st = Streamer(self._write, self._clock, rx_size=int(cfg.get("rx_buffer", 127)),
                           safe_mode=bool(cfg.get("safe_mode", False)))
        self.st.may_fire = lambda: self.armed       # the streamer's last line of defence
        self.st.on_log = lambda t, k: self.log.emit(t, k)
        self.st.on_status = lambda s: self.status.emit(s)
        self.st.on_progress = lambda a, t: self.progress.emit(a, t)
        self.st.on_event = self._on_event
        self.st.on_settings = self._on_settings
        self.tick = QTimer(self, interval=20)
        self.tick.timeout.connect(self._tick)
        self.tick.start()
        self._gate_t = time.monotonic()              # last time the UI thread reached the streamer
        self.jtimer = QTimer(self, interval=1000)
        self.jtimer.timeout.connect(self._write_journal)
        self.jtimer.start()
        self.retry = QTimer(self, interval=1500)
        self.retry.timeout.connect(self._try_reconnect)
        self.scanner = Scanner()
        self.scanner.found.connect(self._scan_found)
        self.scanner.progress.connect(lambda m: self.scan_state.emit(True, m))
        self.scanner.finished.connect(self._scan_finished)
        self._autoconnect_after_scan = False
        self.homing = False
        # ---- laser safety: arming gate + watchdogs (see laser_safety.py)
        self.armed = False
        self._dark_since: float | None = None    # since when the laser couldn't burn (arming lapses after this)
        self.request_arm = None                  # UI hook: callable(kind, detail) -> bool (the goggles dialog)
        self.held = False
        self._manual_laser = False               # laser switched on by a console command
        self._idle_off_t = 0.0
        self.stall = StallWatchdog()
        self.stall.start()
        self.wdp = WatchdogProcess()
        if cfg.get("watchdog_process", True):
            self.wdp.start()
            self.stall.also = self._ensure_watchdogs_thread     # restarts them even with the UI frozen
        self._beats = 0
        self.beat_timer = QTimer(self, interval=100)
        self.beat_timer.timeout.connect(self._beat)
        self.beat_timer.start()
        self._trip_reported = None

    def _clock(self):
        return time.monotonic() - self.t0

    def _write(self, b: bytes):
        if self.transport:
            self.transport.write(b)

    # ------------------------------------------------------------------ connection
    def is_open(self) -> bool:
        return self.st.link_up

    def scan(self, autoconnect=True):
        if self.scanner.active:
            return
        pref = self.cfg.get("link_pref", "auto")
        hosts = [self.cfg.get("wifi_host", ""), "fluidnc.local", "grblesp.local"]
        self._autoconnect_after_scan = autoconnect
        self.scan_state.emit(True, "scanning for laser…")
        self.scanner.scan(usb=pref in ("auto", "usb", "wifi_first"), wifi=pref in ("auto", "wifi", "wifi_first"),
                          baud=int(self.cfg.get("baud", 115200)), hosts=hosts, stop_on_first=autoconnect)

    def _scan_found(self, ep):
        self.found.emit(ep)
        self.log.emit(f"found laser: {endpoint_label(ep)}  {ep.get('info', '')}", "info")

    def _scan_finished(self, results):
        self.scan_state.emit(False, f"{len(results)} laser(s) found" if results else "no laser found")
        if self._autoconnect_after_scan and results and not self.is_open():
            self.connect_to(results[0])

    def connect_to(self, ep: dict):
        self.disconnect(user=False)
        self.endpoint = dict(ep)
        self.user_disconnect = False
        self._open(reconnect=False)

    def _open(self, reconnect: bool):
        ep = self.endpoint
        t = make_transport(ep)
        self.transport = t
        t.data.connect(self._feed)
        t.opened.connect(lambda: self._opened(t, reconnect))
        t.closed.connect(lambda r: self._closed(t, r))
        if not t.open():
            self.transport = None
            if not reconnect:
                self.log.emit(f"cannot open {endpoint_label(ep)}", "err")
            return False
        return True

    def _opened(self, t, reconnect):
        if t is not self.transport:
            return
        self.reconnecting = False
        self.retry.stop()
        self.st.link_timeout = float(self.cfg.get("timeout_usb", 2.0) if t.kind == "usb"
                                     else self.cfg.get("timeout_wifi", 5.0))
        self.st.link_opened(reconnect=reconnect)
        self.log.emit(f"{'re' if reconnect else ''}connected: {t.label()}", "info")
        if self.endpoint["kind"] == "wifi":
            self.cfg["wifi_host"] = f"{self.endpoint['host']}:{self.endpoint.get('tcp_port', 23)}"
        self.connected.emit(True, t.label())
        QTimer.singleShot(1500, self.read_settings)

    def _closed(self, t, reason):
        if t is not self.transport:
            return
        self.transport = None
        self.st.link_closed(reason)
        self._manual_laser = False
        self.disarm("connection lost")
        self._update_watch()
        self.connected.emit(False, reason)
        if not self.user_disconnect:
            self.log.emit(f"link lost ({reason}) — reconnecting…", "err")
            self.reconnecting = True
            self.retry.start()

    def _try_reconnect(self):
        if self.user_disconnect or self.transport is not None:
            self.retry.stop()
            return
        ep = self.endpoint
        if ep["kind"] == "usb":
            # Windows may bring the adapter back under the same or a new COM name
            from PySide6.QtSerialPort import QSerialPortInfo
            names = [p.portName() for p in QSerialPortInfo.availablePorts()]
            if ep["port"] not in names:
                if not self.scanner.active and len(names) > 0:
                    self.scanner.scan(usb=True, wifi=False, baud=int(ep.get("baud", 115200)))
                    self.scanner.finished.connect(self._reconnect_scan_done)
                return
        self._open(reconnect=True)

    def _reconnect_scan_done(self, results):
        try:
            self.scanner.finished.disconnect(self._reconnect_scan_done)
        except (RuntimeError, TypeError):
            pass
        usb = [r for r in results if r["kind"] == "usb"]
        if usb and self.transport is None and not self.user_disconnect:
            self.endpoint = usb[0]
            self._open(reconnect=True)

    def disconnect(self, user=True):
        if user:
            self._stop_before_close("disconnecting")
        self.user_disconnect = True
        self.retry.stop()
        self.reconnecting = False
        if self.transport:
            t = self.transport
            t.close()
        if user:
            self.connected.emit(False, "disconnected")

    # ------------------------------------------------------------------ commands
    def send(self, line: str, log_as: str | None = None) -> bool:
        """Manual / console commands. Anything that could switch the laser on needs arming first."""
        if line_fires(line, self._manual_laser):
            if self.st.job_state != "none":
                self.log.emit("laser commands can't be sent while a job is running or interrupted", "err")
                return False
            if not self._ensure_armed("manual", line):
                return False
            self._manual_laser = True
            self._update_watch()
        elif line_turns_off(line):
            self._manual_laser = False
            if self.st.job_state == "none":
                self.disarm("laser switched off")
            self._update_watch()
        self.st.send(line, log_as)
        return True

    def realtime(self, b: bytes) -> bool:
        if b == RT_HOLD and self.st.job_state == "running":
            self.held = True
            self.disarm("job held")
        elif b == RT_RESUME and self.st.job_state == "running" and not self.armed and not self.held \
                and self.st.cool_state != "waiting":
            # e.g. the machine itself held (door, hold button) and the arming lapsed: confirm before it fires
            if not self._ensure_armed("continue", "Continue the job — the laser was stopped for a while"):
                return False
        elif b == RT_RESUME and self.st.cool_state == "waiting":
            if not self._ensure_armed("continue", "Continue the job after the cooling break"):
                return False
            self.st.cool_resume()
            return True
        elif b == RT_RESUME and self.held:
            # continuing switches the laser back on: confirm again (the lid may have been opened)
            if not self._ensure_armed("continue", "Continue the job after HOLD"):
                return False
            self.held = False
        self.st.realtime(b)
        return True

    # ------------------------------------------------------------------ laser safety
    def _ensure_armed(self, kind: str, detail: str = "") -> bool:
        if self.armed:
            return True
        if self.request_arm is not None and self.request_arm(kind, detail):
            self.armed = True
            self.log.emit("LASER ARMED — goggles on, enclosure closed", "info")
            return True
        self.log.emit(f"laser not armed — {kind} cancelled", "err")
        return False

    def rearm_after_s(self) -> float:
        """How long the laser may be unable to burn before continuing needs the goggles prompt again (≤ 5 s)."""
        try:
            return max(0.0, min(5.0, float(self.cfg.get("rearm_after_s", 5.0))))
        except (TypeError, ValueError):
            return 5.0

    def _arm_expiry(self):
        """Runs on every UI beat. The laser is treated as deadly: once it has been unable to burn for longer than
        rearm_after_s (held, cooling break, stalled, machine stopped), the arming lapses, so nothing brings it back
        without the prompt. A job that is held that long is also stopped for good (the controller's queue is
        flushed), so not even the machine's own resume button can restart it."""
        state = self.st.status.get("state", "")
        job = self.st.job_state == "running"
        able = state.startswith(("Run", "Jog")) and (self._manual_laser or (job and not self.held
                                                                              and not self.st.cool_state))
        now = time.monotonic()
        if able or not (self.armed or job or self._manual_laser):
            self._dark_since = None
            return
        if self._dark_since is None:
            self._dark_since = now
            return
        dark = now - self._dark_since
        if dark < self.rearm_after_s():
            return
        self._dark_since = None
        if job and (self.held or state.startswith(("Hold", "Door"))):
            self.st._fault("paused", f"the job was held for {dark:.0f} s — stopped for good; resume asks again")
            self.held = False
        if self._manual_laser:
            # a console / custom-button laser command with the head standing still (focusing with M3 keeps the
            # beam ON while it stands): it gets rearm_after_s per confirmation, then it is switched off
            self.laser_off(f"the head stood still for {dark:.0f} s after a manual laser command — laser switched off")
        elif self.armed:
            self.disarm(f"the laser was off for {dark:.0f} s — it needs the goggles prompt before it comes back on")

    def disarm(self, why: str = ""):
        if self.armed:
            self.armed = False
            self.log.emit(f"laser disarmed{': ' + why if why else ''}", "info")
            self.event.emit("disarmed", why)

    def laser_off(self, why: str = ""):
        """Explicit laser off through the normal stream (M5), e.g. when a plate is finished."""
        if self.st.link_up:
            self.st.send("M5")
        self._manual_laser = False
        self.disarm(why)
        self._update_watch()

    def _laser_may_be_on(self) -> bool:
        return self.st.job_state == "running" or self._manual_laser

    def _update_watch(self):
        on = self._laser_may_be_on() and self.transport is not None
        if on and not self.stall.watching:
            self.stall.watch(self.transport.raw_handle())
        elif not on and self.stall.watching:
            self.stall.unwatch()
        if self.wdp.job != on or (on and self.wdp.ep != self.endpoint):
            self.wdp.set_job(on, self.endpoint if on else None)

    # ------------------------------------------------------------------ waking up from a freeze
    def _feed(self, data: bytes):
        self._wake_check()
        self.st.feed(data)

    def _tick(self):
        self._wake_check()
        self.st.tick()

    def _wake_check(self):
        """Every way into the streamer passes here first. If the UI thread was away longer than the stall limit
        during a job (the app was suspended, or stuck in native code), the controller ran unsupervised: stop the
        job (feed hold, reset, M5, straight to the link) before streaming on. Without this, the queued 'ok's that
        arrive on waking would make the streamer send more burn moves before the stall watchdog's stop lands."""
        now = time.monotonic()
        gap = now - getattr(self, "_gate_t", now)
        was_on = getattr(self, "_gate_on", False)       # only a gap that began with the laser on counts
        self._gate_t = now
        self._gate_on = on = self._laser_may_be_on()
        if gap <= StallWatchdog.STALL_S or not on or not was_on:
            return
        why = f"Edge Burn was frozen for {gap:.1f} s during the job"
        tripped = self.stall.tripped
        already = bool(tripped and time.time() - tripped.get("t", 0) < gap + 2)   # the thread already stopped it
        self.stall.unwatch()
        if not already and self.transport is not None:
            try:
                h = self.transport.raw_handle()
            except Exception:
                h = None
            if h:
                kill_sequence(lambda b: raw_write(h, b))
            else:
                self.st.realtime(RT_RESET)
        self.st._fault("app_frozen", why, hold=False)
        self.wake_stops = getattr(self, "wake_stops", 0) + 1
        if tripped:
            self._trip_reported = tripped                # one report, not two
        self.disarm("watchdog")
        self.log.emit(f"WATCHDOG: {why} — the job was stopped (feed hold, reset, laser off) before streaming on",
                      "err")
        self.event.emit("watchdog", {"why": why, "sent": True, "t": time.time()})
        self._gate_t = time.monotonic()

    def _beat(self):
        """UI-thread heartbeat for the watchdogs (if this stops, they act)."""
        self.stall.beat()
        self._arm_expiry()
        self._beats += 1
        if self._beats % 2 == 0:
            self._keep_watchdog_alive()
            self.wdp.beat()
        self._update_watch()
        t = self.stall.tripped
        if t and t is not self._trip_reported:
            self._trip_reported = t
            self.disarm("watchdog")
            self.log.emit(f"WATCHDOG: {t['why']} — sent feed hold, reset and laser off", "err")
            self.event.emit("watchdog", t)
        # idle monitor: the controller says the laser is on, but nothing should be burning
        acc = self.st.status.get("acc", "")
        if (self.st.link_up and not self._laser_may_be_on() and self.st.job_state == "none"
                and ("S" in acc or "C" in acc) and time.monotonic() - self._idle_off_t > 2.0):
            self._idle_off_t = time.monotonic()
            self.st.send("M5")
            self.log.emit("laser was on with no job running — switched off (M5)", "err")
            self.event.emit("laser_forced_off", acc)

    def _keep_watchdog_alive(self):
        """A watchdog process died (killed, crashed, antivirus…): start a new one at once. It reads the current
        job from the shared heartbeat, so a crash a moment later is still caught. (Its partner restarts it too.)"""
        if not self.cfg.get("watchdog_process", True) or not self.wdp.started:
            return
        started = self.wdp.ensure() + getattr(self, "_wdp_thread_started", [])
        self._wdp_thread_started = []
        if started:
            self._wdp_restarts = getattr(self, "_wdp_restarts", 0) + len(started)
            self.log.emit(f"laser watchdog {', '.join(started)} had stopped — restarted",
                          "err" if self._laser_may_be_on() else "info")

    def _ensure_watchdogs_thread(self):
        """From the stall-watchdog thread (no Qt calls here): restart missing watchdogs, report on the next beat."""
        started = self.wdp.ensure()
        if started:
            self._wdp_thread_started = getattr(self, "_wdp_thread_started", []) + started

    def _stop_before_close(self, why: str):
        """The connection is about to close. If anything could still burn (a job, a stop still in progress, a
        controller holding with moves queued), stop it for good first: feed hold, reset, M5, written straight to
        the link (a queued command would never go out). Otherwise still send M5 the same way."""
        if self.transport is None:
            return
        st = self.st
        state = st.status.get("state", "")
        risky = (self._laser_may_be_on() or st.flush_stage in ("holding", "flushing")
                 or bool(getattr(st, "expect_reset", False)) or state.startswith(("Run", "Hold", "Jog")))
        try:
            h = self.transport.raw_handle()
        except Exception:
            h = None
        if risky and h:
            self.log.emit(f"{why}: feed hold, reset and laser off", "err")
            kill_sequence(lambda b: raw_write(h, b))
        elif risky and st.link_up:
            st.realtime(RT_RESET)
        elif st.link_up and h:
            raw_write(h, b"M5\n")
        elif st.link_up:
            st.send("M5")

    def shutdown(self):
        """App exit / Windows shutdown: make sure the laser is off, then stand the watchdog process down."""
        self._stop_before_close("closing during a job" if self._laser_may_be_on() else "closing")
        self.stall.unwatch()
        self.wdp.stop()

    def read_settings(self):
        if self.st.link_up and self.st.job_state != "running":
            self.st.read_settings()

    def home(self):
        self.homing = True
        self.st.send("$H")

    def stop_homing(self):
        """Abort a homing cycle (soft reset → ALARM:6; home again or $X afterwards)."""
        self.homing = False
        self.st.realtime(RT_RESET)

    @property
    def job_running(self):
        return self.st.job_state == "running"

    def run_job(self, program: JobProgram, detail: str = "") -> bool:
        if program_fires(program.lines) and not self._ensure_armed("run", detail):
            return False
        self.held = False
        self.st.cool_on = float(self.cfg.get("cool_on_min", 0) or 0) * 60.0 if self.cfg.get("cool_enabled") else 0.0
        self.st.cool_off = float(self.cfg.get("cool_off_s", 60) or 0)
        self._gate_t, self._gate_on = time.monotonic(), False
        self.st.start(program)
        self.sleep.set(True)
        self._write_journal()
        self._update_watch()
        return True

    def resume(self, detail: str = "") -> bool:
        ok, why = self.st.can_resume()
        if not ok:
            return False
        if not self._ensure_armed("resume", detail or "Resume the interrupted job"):
            return False
        self._gate_t, self._gate_on = time.monotonic(), False
        ok = self.st.resume()
        if ok:
            self.held = False
            self.sleep.set(True)
            self._update_watch()
        else:
            self.disarm("resume refused")
        return ok

    def abort(self):
        self.st.abort()
        self.sleep.set(False)
        self._clear_journal()
        self.held = False
        self.disarm("job stopped")
        self._update_watch()

    def soft_reset(self):
        if self.st.job_state == "running":
            self.abort()
        else:
            self.st.realtime(RT_RESET)

    def set_power_override(self, target: int):
        target = max(10, min(200, int(target)))
        self.realtime(RT_PWR_100)
        self._step(target - 100, RT_PWR_P10, RT_PWR_M10, RT_PWR_P1, RT_PWR_M1)

    def set_feed_override(self, target: int):
        target = max(10, min(200, int(target)))
        self.realtime(RT_FEED_100)
        self._step(target - 100, RT_FEED_P10, RT_FEED_M10, RT_FEED_P1, RT_FEED_M1)

    def _step(self, delta, p10, m10, p1, m1):
        tens, ones = divmod(abs(delta), 10)
        big, small = (p10, p1) if delta > 0 else (m10, m1)
        self.realtime(big * tens + small * ones)

    # ------------------------------------------------------------------ events
    def _on_event(self, kind, d):
        if kind == "fault":
            self._write_journal()
            self.held = False
            self.disarm("job interrupted")
            self._update_watch()
            self.fault.emit(d)
        elif kind == "job_done":
            self.sleep.set(False)
            if self.st.job is None:
                self._clear_journal()
            self.held = False
            self.laser_off("plate finished — laser off")
            self.job_done.emit(True)
        elif kind == "aborted":
            self.sleep.set(False)
            self.held = False
            self.disarm("job stopped")
            self._update_watch()
            self.job_done.emit(False)
        elif kind == "link_dead":
            if self.transport:
                self.transport.close()      # → _closed → reconnect loop
                if not self.user_disconnect:
                    self.reconnecting = True
                    self.retry.start()
        elif kind == "homed":
            self.homing = False
        elif kind == "cooling":
            ph = d.get("phase")
            if ph == "cooling":
                self.log.emit(f"cooling break: laser off for {d.get('seconds', 0):g} s", "info")
                if self.cfg.get("cool_ask", True):
                    self.disarm("cooling break")
            elif ph == "done":
                if not self.cfg.get("cool_ask", True) and self.armed:
                    self.st.cool_resume()          # automatic, and the break was short enough to stay armed
                else:
                    QTimer.singleShot(0, self._cool_continue)
            elif ph == "resumed":
                self.log.emit("cooling break over — continuing", "info")
        self.event.emit(kind, d)

    def _cool_continue(self):
        if self.st.cool_state != "waiting":
            return
        if self._ensure_armed("continue", "Continue the job after the cooling break"):
            self.st.cool_resume()
        else:
            self.log.emit("cooling break: waiting — press RESUME to continue", "info")
            self.event.emit("cooling", {"phase": "waiting"})

    def _on_settings(self, d: dict):
        self.settings_read.emit(d)
        try:
            v10 = int(float(d.get(10, "1")))
            if not v10 & 2 and self.st.job_state != "running":
                self.log.emit(f"enabling buffer reporting ($10={v10 | 2}) — needed for exact resume tracking", "info")
                self.st.send(f"$10={v10 | 2}")
            if 20 in d and int(float(d[20])) == 0:
                self.log.emit("tip: soft limits are off ($20=0). With homing, $20=1 blocks any move outside the "
                              "bed — including a corrupted coordinate.", "info")
        except ValueError:
            pass

    # ------------------------------------------------------------------ journal
    def _write_journal(self):
        cp = self.st.checkpoint()
        if not cp or self.st.job_state == "none":
            return
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            cp["endpoint"] = self.endpoint
            cp["time"] = time.time()
            tmp = JOURNAL.with_suffix(".tmp")
            tmp.write_text(json.dumps(cp), encoding="utf-8")
            tmp.replace(JOURNAL)
        except OSError:
            pass

    def _clear_journal(self):
        try:
            JOURNAL.unlink()
        except OSError:
            pass

    @staticmethod
    def read_journal() -> dict | None:
        try:
            return json.loads(JOURNAL.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def restore_journal(self, cp: dict):
        self.st.load_checkpoint(cp)
        self.fault.emit(dict(self.st.fault))

    def discard_journal(self):
        self._clear_journal()
