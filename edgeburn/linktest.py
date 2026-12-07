"""Link test: discovery, connection, latency and a full streaming test, safely.

The streaming test runs the job in GRBL check mode ($C). The controller parses and acknowledges every line exactly
as in a real job, but nothing moves and the laser never fires. That measures what the link can sustain and
whether any line is rejected, before material is at stake.
"""
from __future__ import annotations

import os
import statistics
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QPlainTextEdit, QCheckBox,
                               QApplication)

from . import theme
from .model import CONFIG_DIR
from .transport import endpoint_label

WAIT = object()


def _pct(v, q):
    s = sorted(v)
    return s[min(len(s) - 1, int(len(s) * q))] if s else 0.0


class LinkTest(QDialog):
    def __init__(self, win, parent=None):
        super().__init__(parent or win)
        self.win = win
        self.grbl = win.grbl
        self.setWindowTitle("Link test")
        self.setModal(False)
        self.resize(720, 620)
        lay = QVBoxLayout(self)
        t = QLabel("LINK TEST")
        t.setProperty("role", "title")
        lay.addWidget(t)
        sub = QLabel("Finds the laser, connects, measures latency, then streams the whole job in GRBL check mode "
                     "($C). Every line is sent and acknowledged as in a real job, but nothing moves and the laser "
                     "stays off.")
        sub.setWordWrap(True)
        sub.setProperty("role", "sub")
        lay.addWidget(sub)
        row = QHBoxLayout()
        self.use_job = QCheckBox("Stream the current job (otherwise a dense synthetic test job)")
        self.use_job.setChecked(bool(win.job and win.job.paths))
        row.addWidget(self.use_job)
        row.addStretch()
        lay.addLayout(row)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        self.out.setObjectName("console")
        lay.addWidget(self.out, 1)
        row = QHBoxLayout()
        self.status = QLabel("")
        self.status.setStyleSheet(f"color: {theme.TEXT_DIM};")
        row.addWidget(self.status, 1)
        self.run_btn = QPushButton("Run test")
        self.run_btn.setProperty("accent", True)
        self.run_btn.clicked.connect(self.start)
        copy = QPushButton("Copy report")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.out.toPlainText()))
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        for b in (self.run_btn, copy, close):
            row.addWidget(b)
        lay.addLayout(row)
        self.timer = QTimer(self, interval=10)
        self.timer.timeout.connect(self._tick)
        self.gen = None
        self.cond = None
        self.deadline = 0
        self.report: list[str] = []
        self.rx: list[tuple[float, str]] = []
        self.statuses: list[tuple[float, dict]] = []
        self.events: list[tuple[float, str, dict]] = []
        self.done_flag = False
        self.result_path = ""

    # ------------------------------------------------------------------ plumbing
    def _say(self, text, report=True):
        self.out.appendPlainText(text)
        if report:
            self.report.append(text)

    def _on_log(self, text, kind):
        if kind in ("rx", "err", "info"):
            self.rx.append((time.monotonic(), text))

    def _on_status(self, st):
        bf = st.get("bf")
        self.statuses.append((time.monotonic(), {"state": st["state"], "bf": bf}))

    def _on_event(self, kind, d):
        self.events.append((time.monotonic(), kind, dict(d) if isinstance(d, dict) else {}))

    def start(self):
        if self.gen:
            return
        self.out.clear()
        self.report = []
        self.run_btn.setEnabled(False)
        self.grbl.log.connect(self._on_log)
        self.grbl.status.connect(self._on_status)
        self.grbl.event.connect(self._on_event)
        self.gen = self._script()
        self.cond = None
        self.timer.start()

    def _finish(self):
        self.timer.stop()
        self.gen = None
        for sig, fn in ((self.grbl.log, self._on_log), (self.grbl.status, self._on_status),
                        (self.grbl.event, self._on_event)):
            try:
                sig.disconnect(fn)
            except (RuntimeError, TypeError):
                pass
        self.grbl.st.POLL = 0.2
        self.run_btn.setEnabled(True)
        self.done_flag = True

    def _tick(self):
        if self.gen is None:
            return
        try:
            if self.cond is not None:
                ok = self.cond()
                if not ok and time.monotonic() < self.deadline:
                    return
                res = bool(ok)
                self.cond = None
            else:
                res = None
            step = self.gen.send(res)
            if isinstance(step, tuple):
                self.cond, tmo = step
                self.deadline = time.monotonic() + tmo
        except StopIteration:
            self._finish()
        except Exception as e:  # pragma: no cover
            self._say(f"!! test aborted: {e}")
            self._finish()

    def _until(self, cond, timeout):
        return (cond, timeout)

    def _sleep(self, sec):
        end = time.monotonic() + sec
        return (lambda: time.monotonic() >= end, sec + 1)

    # ------------------------------------------------------------------ the test
    def _script(self):
        g, st, win = self.grbl, self.grbl.st, self.win
        cfg = win.cfg
        stamp = time.strftime("%Y-%m-%d %H:%M")
        self._say(f"# Edge Burn link test — {stamp}")
        self._say(f"machine profile: {win.profile['name']}")

        # 1 ── discovery
        self._say("\n## 1. Discovery")
        self.status.setText("searching USB ports and the network…")
        found = []
        exclude = [g.endpoint] if st.link_up and g.endpoint else []
        sc = g.scanner
        done = {"v": False}

        def fin(res):
            done["v"] = True
        sc.finished.connect(fin)
        sc.found.connect(lambda ep: found.append(ep))
        t0 = time.monotonic()
        g._autoconnect_after_scan = False
        pref = cfg.get("link_pref", "auto")
        sc.scan(usb=pref != "wifi", wifi=pref != "usb", baud=int(cfg.get("baud", 115200)),
                hosts=[h for h in (cfg.get("wifi_host", ""), "fluidnc.local", "grblesp.local") if h],
                stop_on_first=False, exclude=exclude)
        yield self._until(lambda: done["v"], 40)
        try:
            sc.finished.disconnect(fin)
            sc.found.disconnect()
            sc.found.connect(g._scan_found)
        except (RuntimeError, TypeError):
            pass
        self._say(f"search took {time.monotonic() - t0:.1f} s")
        if exclude:
            self._say(f"- {endpoint_label(exclude[0])}  (already connected, not re-probed)")
        for ep in found:
            self._say(f"- {endpoint_label(ep)}  {ep.get('info', '')}")
        if not found and not exclude:
            self._say("no laser found. Check: laser powered, USB cable (CH340 driver), or for WiFi: same network, "
                      "IP from the laser's screen or [ESP111] over USB.")
            return

        # 2 ── connect
        self._say("\n## 2. Connection")
        if not st.link_up:
            ep = found[0]
            g.connect_to(ep)
            t0 = time.monotonic()
            ok = yield self._until(lambda: st.link_up and st.reconnect_stage == "ready"
                                   and st.flush_stage in ("done", "none"), 12)
            if not ok:
                self._say(f"could not connect to {endpoint_label(ep)}")
                return
            self._say(f"connected to {endpoint_label(ep)} in {time.monotonic() - t0:.2f} s")
        else:
            self._say(f"using live connection: {endpoint_label(g.endpoint)}")
        yield self._sleep(0.6)
        kind = g.endpoint["kind"]
        self._say(f"link type: {'USB serial' if kind == 'usb' else 'WiFi TCP port ' + str(g.endpoint.get('tcp_port'))}")

        # 3 ── identify
        self._say("\n## 3. Controller")
        mark = len(self.rx)
        g.send("$I")
        yield self._until(lambda: any(t == "ok" for _, t in self.rx[mark:]), 3)
        ver = next((t for _, t in self.rx[mark:] if t.startswith("[VER")), "")
        opt = next((t for _, t in self.rx[mark:] if t.startswith("[OPT")), "")
        self._say(f"firmware: {ver or st.firmware or 'unknown'}  {opt}")
        if opt:
            try:
                parts = opt.strip("[]").split(":")[1].split(",")
                self._say(f"planner {parts[1]} blocks, RX buffer {parts[2]} bytes")
            except (IndexError, ValueError):
                pass
        settings = {}
        g.settings_read.connect(lambda d: settings.update(d))
        g.read_settings()
        yield self._until(lambda: bool(settings), 4)
        if settings:
            def sv(k, d="?"):
                return settings.get(k, d)
            self._say(f"$30 max S={sv(30)}  $32 laser mode={sv(32)}  $22 homing={sv(22)}  $20 soft limits={sv(20)}"
                      f"  $10 report={sv(10)}  travel {sv(130)}×{sv(131)} mm")
            if sv(32) not in ("1", "1.0"):
                self._say("!! laser mode is off ($32=0): power won't follow speed, corners burn. Set $32=1.")
        yield self._sleep(0.3)
        bf_seen = any(s["bf"] for _, s in self.statuses[-5:])
        self._say("buffer reporting (Bf): " + ("yes" if bf_seen else "NO — resume tracking falls back to estimates"))

        # 4 ── latency
        self._say("\n## 4. Latency")
        self.status.setText("measuring latency…")
        st.POLL = 5.0                    # keep the app's own polling out of the measurement
        yield self._sleep(0.4)
        rtt = []
        for _ in range(30):
            n = len(self.statuses)
            t0 = time.monotonic()
            st.realtime(b"?")
            ok = yield self._until(lambda: len(self.statuses) > n, 1.5)
            if ok:
                rtt.append((self.statuses[n][0] - t0) * 1000)
            yield self._sleep(0.02)
        ack = []
        for _ in range(20):
            mark = len(self.rx)
            t0 = time.monotonic()
            g.send("$G")
            ok = yield self._until(lambda: any(t == "ok" for _, t in self.rx[mark:]), 1.5)
            if ok:
                tok = next(tt for tt, t in self.rx[mark:] if t == "ok")
                ack.append((tok - t0) * 1000)
        st.POLL = 0.2
        if rtt:
            self._say(f"status round trip ('?'): median {statistics.median(rtt):.1f} ms, 95% {_pct(rtt, .95):.1f} ms, "
                      f"max {max(rtt):.1f} ms, lost {30 - len(rtt)}/30")
        if ack:
            self._say(f"command round trip ($G → ok): median {statistics.median(ack):.1f} ms, "
                      f"95% {_pct(ack, .95):.1f} ms, max {max(ack):.1f} ms, lost {20 - len(ack)}/20")

        # 5 ── streaming in check mode
        self._say("\n## 5. Streaming test (check mode — no motion, laser off)")
        if st.job_state != "none" or not st.status["state"].startswith("Idle"):
            self._say(f"skipped: machine must be idle with no job (state {st.status['state']}, job {st.job_state})")
            return
        if self.use_job.isChecked() and win.job and win.job.paths:
            job = win.job
            what = f"current job ({os.path.basename(win.current_file) or 'unsaved'})"
        else:
            job = synthetic_job(win)
            what = "synthetic dense job (30 circles + hatch fill)"
        prog = job.program()
        avg_need = len(prog.lines) / max(job.seconds, 1e-6)
        need = peak_rate(prog)
        nbytes = sum(len(x) + 1 for x in prog.lines)
        self._say(f"{what}: {len(prog.lines)} lines, {nbytes / 1024:.0f} kB, ~{job.seconds:.0f} s of motion")
        self._say(f"line rate the job needs at full speed: average {avg_need:.0f}/s, busiest second {need:.0f}/s")
        mark = len(self.rx)
        g.send("$C")
        ok = yield self._until(lambda: st.status["state"].startswith("Check")
                               or any("Enabled" in t for _, t in self.rx[mark:]), 3)
        if not ok:
            self._say("controller did not enter check mode — streaming test skipped")
            return
        yield self._sleep(0.3)
        self.status.setText("streaming in check mode…")
        ev0 = len(self.events)
        s0 = len(self.statuses)
        err0 = sum(1 for _, t in self.rx if t.startswith("error"))
        t0 = time.monotonic()
        saved_cap = st.lookahead_s
        st.lookahead_s = 0               # nothing moves in check mode: measure the raw link, not the burn pacing
        st.start(prog)
        ok = yield self._until(lambda: any(k in ("job_done", "fault") for _, k, _ in self.events[ev0:]),
                               max(60, len(prog.lines) / 20))
        el = time.monotonic() - t0
        st.lookahead_s = saved_cap
        faults = [d for _, k, d in self.events[ev0:] if k == "fault"]
        errs = sum(1 for _, t in self.rx if t.startswith("error")) - err0
        if faults:
            st.abort()
        # leave check mode (GRBL soft-resets; the position is kept)
        st.expect_reset = True
        g.send("$C")
        yield self._until(lambda: st.status["state"].startswith("Idle") and not st.inflight, 6)
        rate = len(prog.lines) / el if el > 0 else 0
        self._say(f"streamed {len(prog.lines)} lines in {el:.2f} s → {rate:.0f} lines/s, "
                  f"{nbytes / el / 1024:.1f} kB/s")
        self._say(f"rejected lines: {errs}   faults: {len(faults)}")
        for f in faults:
            self._say(f"   fault: {f.get('kind')} {f.get('detail')}")
        head = rate / need if need else 0
        self._say(f"link capacity {rate:.0f} lines/s vs busiest-second need {need:.0f} lines/s → headroom {head:.1f}×")
        self._say("\n## Verdict")
        if not ok or faults or errs:
            self._say("✗ the stream was not clean — check the cable / WiFi signal before cutting.")
        elif head >= 3:
            self._say(f"✓ link sustains {head:.1f}× what this job needs. Safe to cut over "
                      f"{'USB' if kind == 'usb' else 'WiFi'}.")
        elif head >= 1.5:
            self._say(f"~ link sustains {head:.1f}× the job's need: fine, small pauses possible on dense curves.")
        else:
            self._say(f"✗ link sustains only {head:.1f}× the job's need: the laser will stutter on dense parts. "
                      f"Use USB, move closer to the router, or raise the curve segment length.")
        if rtt and max(rtt) > 1500:
            self._say("! latency spikes over 1.5 s seen: WiFi is unstable — the watchdog may trigger mid-job.")
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            self.result_path = str(CONFIG_DIR / f"linktest_{time.strftime('%Y%m%d_%H%M%S')}.md")
            with open(self.result_path, "w", encoding="utf-8") as f:
                f.write("\n".join(self.report) + "\n")
            self._say(f"\nreport saved: {self.result_path}", report=False)
        except OSError:
            pass
        self.status.setText("done")


def peak_rate(prog, window=1.0):
    """Most lines the job asks for inside any 1 s of motion (dense curves are what starve a slow link)."""
    t = prog.cum_t[:-1]
    best = j = 0
    for i in range(len(t)):
        while t[i] - t[j] > window:
            j += 1
        best = max(best, i - j + 1)
    return best / window


def synthetic_job(win):
    """A deliberately dense job: 30 small circles plus a 0.2 mm hatch fill, flattened the way SVG imports are."""
    from .model import Shape, Preset
    from .gcode import compile_job
    import math
    shapes = []
    for i in range(6):
        for j in range(5):
            cx, cy, r = 20 + i * 30, 20 + j * 30, 10
            from .svg_import import CURVE_TOL_MM
            n = max(16, int(math.ceil(math.pi / math.acos(1 - CURVE_TOL_MM / r))))
            pl = [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n)]
            pl.append(pl[0])
            shapes.append(Shape(f"circle {i},{j}", [pl], preset="Cut"))
    sq = [(10, 170), (90, 170), (90, 210), (10, 210), (10, 170)]
    shapes.append(Shape("fill", [sq], preset="Engrave"))
    presets = {"Cut": Preset("Cut", "line", 100, 1500), "Engrave": Preset("Engrave", "fill", 30, 3000, interval=0.2)}
    return compile_job(shapes, presets, int(win.profile.get("s_max", 1000)), float(win.profile.get("rapid", 3000)))
