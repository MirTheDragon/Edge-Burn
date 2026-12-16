"""Failure-mode simulation: the real Edge Burn Streamer driving a simulated GRBL over USB and WiFi links.

Every scenario runs twice:
  naive  — LaserGRBL-style streaming: character counting, errors ignored, no watchdog, no resume
  edge   — Edge Burn failsafes + automatic recovery (reconnect, home if needed, resume from path start)

Outcome is judged on the plate: what was burned (in real machine space) against what should have been.
  coverage  % of the intended burn length that got burned
  stray     mm burned where nothing should be (ruins the part)
  reburn    extra mm burned on top of correct lines (harmless on cuts, slightly darker on engraving)

Usage: python sim/run_failures.py [--quick]
"""
from __future__ import annotations

import math
import os
import random
import sys
import time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from edgeburn.svg_import import import_svg               # noqa: E402
from edgeburn.model import repair, auto_order, Preset     # noqa: E402
from edgeburn.gcode import compile_job                    # noqa: E402
from edgeburn.protocol import Streamer                    # noqa: E402
from sim_grbl import SimGrbl, Link                          # noqa: E402

DT = 0.002


def make_job():
    shapes, _, _ = import_svg(os.path.join(HERE, "test_plate.svg"))
    shapes, _ = repair(shapes, 0.5)
    presets = {p.name: p for p in [
        Preset("Engrave", mode="fill", power=30, speed=3000, interval=0.4, priority=10),
        Preset("Cut", mode="line", power=100, speed=1500, priority=40),
        Preset("Double Cut", mode="line", power=100, speed=1500, passes=2, priority=45)]}
    for s in shapes:
        s.preset = {"logo": "Engrave", "slot_a": "Double Cut"}.get(s.name, "Cut")
    shapes = auto_order(shapes, presets)
    return compile_job(shapes, presets, s_max=1000, rapid=6000)


# ------------------------------------------------------------------ scenarios
def corrupt_detectable(data: bytes) -> bytes:
    return data.replace(b"X", b"Q", 1)                      # unsupported word -> error:20


def _retarget_x(data: bytes, fn) -> bytes:
    import re
    m = re.search(rb"X(-?[\d.]+)", data)
    if not m:
        return data
    new = f"{fn(float(m.group(1))):.3f}".encode()
    return data[:m.start(1)] + new + data[m.end(1):]


def corrupt_inbed(data: bytes) -> bytes:        # digit error that still lands on the bed
    return _retarget_x(data, lambda v: v + 40 if v < 300 else v - 40)


def corrupt_outbed(data: bytes) -> bytes:       # digit error that lands beyond the machine's travel
    return _retarget_x(data, lambda v: v + 900)


SCENARIOS = [
    dict(id="usb_clean", link="usb", title="USB, no faults"),
    dict(id="wifi_clean", link="wifi", title="WiFi, normal jitter"),
    dict(id="usb_unplug", link="usb", title="USB cable drop 3 s mid-cut (controller keeps power, no auto-reset)",
         drop=(0.45, 3.0), detect="os"),
    dict(id="usb_unplug_dtr_home", link="usb", title="USB drop 3 s, Arduino auto-resets on reconnect, has homing",
         drop=(0.45, 3.0), detect="os", dtr=True, homing=True),
    dict(id="usb_unplug_dtr_nohome", link="usb", title="USB drop 3 s, Arduino auto-resets, NO homing switches",
         drop=(0.45, 3.0), detect="os", dtr=True, homing=False),
    dict(id="wifi_drop", link="wifi", title="WiFi drops 4 s mid-cut", drop=(0.5, 4.0), detect="watchdog"),
    dict(id="wifi_stall_short", link="wifi", title="WiFi stall 1.5 s (TCP survives)", stall=(0.4, 1.5)),
    dict(id="wifi_stall_long", link="wifi", title="WiFi stall 9 s (beyond watchdog)", stall=(0.4, 9.0)),
    dict(id="brownout", link="usb", title="Controller brown-out reset mid-cut (PSU/EMI), has homing",
         brownout=0.55, homing=True),
    dict(id="corrupt_err", link="usb", title="Corrupted byte → controller rejects line (error:20)",
         fault=dict(dir="h2d", t=0.5, match=b"G1 X", fn=corrupt_detectable)),
    dict(id="corrupt_err_safe", link="usb", title="Same, with Safe mode (one line in flight)", safe=True,
         fault=dict(dir="h2d", t=0.5, match=b"G1 X", fn=corrupt_detectable)),
    dict(id="corrupt_inbed", link="usb", title="Corrupted digit, still valid G-code, lands on the bed",
         soft_limits=(460, 460), fault=dict(dir="h2d", t=0.5, match=b"G1 X", fn=corrupt_inbed)),
    dict(id="corrupt_outbed", link="usb", title="Corrupted digit lands off the bed, soft limits OFF",
         fault=dict(dir="h2d", t=0.5, match=b"G1 X", fn=corrupt_outbed)),
    dict(id="corrupt_outbed_sl", link="usb", title="Corrupted digit lands off the bed, soft limits ON ($20=1)",
         soft_limits=(460, 460), fault=dict(dir="h2d", t=0.5, match=b"G1 X", fn=corrupt_outbed)),
    dict(id="lost_ok", link="usb", title="One 'ok' lost on the way back",
         fault=dict(dir="d2h", t=0.5, match=b"ok\r\n", fn=lambda d: b"")),
    dict(id="dup_ok", link="usb", title="One 'ok' duplicated (sender over-fills RX buffer)",
         fault=dict(dir="d2h", t=0.5, match=b"ok\r\n", fn=lambda d: d + d)),
    dict(id="app_crash", link="wifi", title="Laptop sleeps / app crashes mid-job, restart 10 s later, has homing",
         crash=(0.5, 10.0), homing=True),
]


class Run:
    def __init__(self, sc: dict, job, failsafe: bool, baseline: float | None):
        self.sc, self.job, self.failsafe = sc, job, failsafe
        self.rng = random.Random(7)
        self.t = 0.0
        self.dev = SimGrbl(homing=sc.get("homing", True), soft_limits=sc.get("soft_limits"))
        self.link = Link(sc["link"], self.rng)
        self.dev.out = self.link.dev_send
        self.baseline = baseline
        self.events: list[str] = []
        self.outcome_note = ""
        self.journal = None
        self.st = self._new_streamer()
        self.st.link_opened(reconnect=False)
        self.job_t0 = None
        self.finished = False
        self.gave_up = False
        self.down_until = None
        self.need_reconnect = False
        self.homing_sent = False
        self.resume_at = None
        self.crashed_until = None
        if "fault" in sc:
            self.fault = dict(sc["fault"])
        else:
            self.fault = None

    def _new_streamer(self):
        st = Streamer(self.link.host_send, lambda: self.t,
                      link_timeout=(2.0 if self.sc["link"] == "usb" else 5.0) if self.failsafe else 1e9,
                      safe_mode=self.sc.get("safe", False), failsafe=self.failsafe)
        st.on_event = self._ev
        st.on_log = lambda txt, k: (self.events.append(f"{self.t:7.2f} {txt}") if k == "err" else None)
        return st

    def _ev(self, kind, d):
        if kind in ("fault", "resumed", "job_done", "reconnected", "controller_reset", "warning", "link_dead",
                    "link_down"):
            self.events.append(f"{self.t:7.2f} [{kind}] {d}")
        if kind == "job_done" and (self.st.job is None or self.st.job_state == "none"):
            self.finished = True
        if kind == "link_dead" and self.failsafe:
            self.link.drop(lambda b: self.dev.receive(b, self.t), partial=False)   # abort the socket
            self.st.link_closed("watchdog")
            self.need_reconnect = True
            if self.down_until is None or self.down_until < self.t:
                self.down_until = self.t + 0.5

    def rel(self, frac):
        return self.job_t0 + frac * self.baseline

    def step_scenario(self):
        sc, t = self.sc, self.t
        if self.baseline is None or self.job_t0 is None:
            return
        if "drop" in sc and not getattr(self, "_dropped", False) and t >= self.rel(sc["drop"][0]):
            self._dropped = True
            self.link.drop(lambda b: self.dev.receive(b, t), partial=True)
            self.down_until = t + sc["drop"][1]
            if sc.get("detect") == "os":
                self.st.link_closed("port vanished")
                self.need_reconnect = self.failsafe
        if "stall" in sc and not getattr(self, "_stalled", False) and t >= self.rel(sc["stall"][0]):
            self._stalled = True
            self.link.stall_until = t + sc["stall"][1]
            self.down_until = t + sc["stall"][1]
        if "brownout" in sc and not getattr(self, "_brown", False) and t >= self.rel(sc["brownout"]):
            self._brown = True
            self.dev.power_reset(t)
        if self.fault and not self.fault.get("armed") and t >= self.rel(self.fault["t"]):
            self.fault["armed"] = True
            f = dict(self.fault)
            f["t"] = t
            self.link.faults.append(f)
        if "crash" in sc and not getattr(self, "_crash", False) and t >= self.rel(sc["crash"][0]):
            self._crash = True
            self.crashed_until = t + sc["crash"][1]
            self.link.drop(lambda b: self.dev.receive(b, t), partial=False)
            self.st = None                                   # process gone
            if not self.failsafe:
                self.gave_up = True
                self.outcome_note = "job lost with the app"

    def policy(self):
        """What the app (failsafe) or the operator (naive) does."""
        st, t = self.st, self.t
        if self.crashed_until is not None:
            if t < self.crashed_until:
                return
            self.crashed_until = None
            self.st = st = self._new_streamer()
            st.load_checkpoint(self.journal)
            self.link.restore()
            st.link_opened(reconnect=True)
            self.events.append(f"{t:7.2f} app restarted, journal restored")
            return
        if st is None:
            return
        if self.need_reconnect and (self.down_until is None or t >= self.down_until) and not self.link.up:
            self.link.restore()
            if self.sc.get("dtr"):
                self.dev.power_reset(t)
            st.link_opened(reconnect=True)
            self.need_reconnect = False
        if not self.failsafe:
            if not st.link_up and st.job_state == "fault":
                self.gave_up = True
                self.outcome_note = "connection lost — job aborted"
            return
        if st.job_state == "fault":
            ok, why = st.can_resume()
            if ok:
                if self.resume_at is None:
                    self.resume_at = t + 1.0                  # operator/auto confirm delay
                elif t >= self.resume_at:
                    self.resume_at = None
                    self.homing_sent = False
                    st.resume()
            elif "home" in why or "position was lost" in why:
                if not self.dev.homing:
                    self.gave_up = True
                    self.outcome_note = "stopped safely: position lost and no homing — operator must decide"
                elif not self.homing_sent and st.reconnect_stage == "ready" and st.flush_stage not in (
                        "holding", "flushing"):
                    self.homing_sent = True
                    st.send("$H")
                    self.events.append(f"{t:7.2f} homing to recover position")
                elif self.homing_sent and st.status["state"].startswith("Idle") and not st.inflight:
                    st.mark_homed()
            elif "unlock" in why:
                st.send("$X")

    def run(self, tmax):
        next_tick = 0.0
        next_pol = 0.0
        next_journal = 0.0
        while self.t < tmax and not self.finished and not self.gave_up:
            st = self.st
            self.link.deliver(self.t, lambda b: self.dev.receive(b, self.t),
                              (st.feed if st else (lambda b: None)))
            self.dev.step(self.t, DT)
            if st and self.t >= next_tick:
                st.tick()
                next_tick += 0.01
            if self.job_t0 is None and st and st.reconnect_stage == "ready" and st.flush_stage in ("done", "none") \
                    and st.status["state"].startswith("Idle") and self.t > 0.5:
                st.start(self.job.program())
                self.job_t0 = self.t
            if self.t >= next_pol:
                self.step_scenario()
                self.policy()
                next_pol += 0.05
            if st and self.t >= next_journal and st.job is not None:
                cp = st.checkpoint()
                if cp:
                    self.journal = cp
                next_journal += 1.0
            self.t += DT
        return self


# ------------------------------------------------------------------ evaluation
class SegIndex:
    def __init__(self, segs, cell=1.0):
        self.cell = cell
        self.g = defaultdict(list)
        self.segs = segs
        for i, (x0, y0, x1, y1) in enumerate(segs):
            for cx in range(int(math.floor(min(x0, x1) / cell)), int(math.floor(max(x0, x1) / cell)) + 1):
                for cy in range(int(math.floor(min(y0, y1) / cell)), int(math.floor(max(y0, y1) / cell)) + 1):
                    self.g[(cx, cy)].append(i)

    def near(self, x, y, tol):
        cx, cy = int(math.floor(x / self.cell)), int(math.floor(y / self.cell))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for i in self.g.get((cx + dx, cy + dy), ()):
                    x0, y0, x1, y1 = self.segs[i]
                    vx, vy = x1 - x0, y1 - y0
                    L2 = vx * vx + vy * vy
                    u = 0 if L2 == 0 else max(0, min(1, ((x - x0) * vx + (y - y0) * vy) / L2))
                    if math.hypot(x0 + u * vx - x, y0 + u * vy - y) <= tol:
                        return True
        return False


def samples(segs, step=0.25):
    for x0, y0, x1, y1 in segs:
        L = math.hypot(x1 - x0, y1 - y0)
        n = max(1, int(L / step))
        for k in range(n):
            f = (k + 0.5) / n
            yield x0 + (x1 - x0) * f, y0 + (y1 - y0) * f, L / n


def evaluate(job, dev):
    wx, wy = dev.wco
    intended = [(a[0] + wx, a[1] + wy, b[0] + wx, b[1] + wy) for a, b in job.burns]
    actual = dev.burns
    ii = SegIndex(intended)
    ai = SegIndex(actual) if actual else None
    total = covered = 0.0
    for x, y, w in samples(intended):
        total += w
        if ai and ai.near(x, y, 0.08):
            covered += w
    burned = stray = 0.0
    for x, y, w in samples(actual):
        burned += w
        if not ii.near(x, y, 0.12):
            stray += w
    return {"coverage": covered / total * 100, "stray": stray, "reburn": max(0.0, burned - stray - covered),
            "intended": total}


def verdict(r):
    if r["stray"] >= 1.0:
        return "RUINED (stray burns)"
    if r["coverage"] >= 99.9:
        return "COMPLETE"
    return "INCOMPLETE"


def main():
    quick = "--quick" in sys.argv
    job = make_job()
    print(f"test job: {len(job.lines)} lines, {job.burn_mm:.0f} mm burn, {len(job.paths)} toolpaths")
    base = Run(SCENARIOS[0], job, True, None)
    base.run(2000)
    baseline = base.t - (base.job_t0 or 0)
    print(f"baseline job time {baseline:.1f}s (sim)")
    rows = []
    scen = SCENARIOS[:4] if quick else SCENARIOS
    for sc in scen:
        res = {}
        for mode in ("naive", "edge"):
            t0 = time.time()
            r = Run(sc, job, mode == "edge", baseline).run(baseline * 3 + 60)
            ev = evaluate(job, r.dev)
            ev["verdict"] = verdict(ev)
            ev["time"] = r.t - (r.job_t0 or 0)
            ev["note"] = r.outcome_note or ("finished" if r.finished else "did not finish (stalled)")
            ev["events"] = r.events
            res[mode] = ev
            print(f"  {sc['id']:<22} {mode:<5} cov {ev['coverage']:6.2f}%  stray {ev['stray']:6.1f} mm  "
                  f"reburn {ev['reburn']:6.1f} mm  {ev['verdict']:<22} {ev['note']}  ({time.time() - t0:.1f}s)")
        rows.append((sc, res))
    write_report(rows, job, baseline)


def write_report(rows, job, baseline):
    out = os.path.join(os.path.dirname(HERE), "SIMULATION.md")
    L = ["# Edge Burn — streaming failure simulation", "",
         f"Test plate: {job.burn_mm:.0f} mm of burn in {len(job.paths)} toolpaths (cuts, a double cut and a fill "
         f"engrave), {len(job.lines)} G-code lines, {baseline:.0f} s job. Each fault hits mid-job.", "",
         "*naive* = plain character-counting streaming like LaserGRBL (errors ignored, no watchdog, no resume). "
         "*edge* = Edge Burn failsafes with automatic recovery.", "",
         "Coverage = share of the intended burn that got burned. Stray = burn where nothing should be "
         "(ruins the part). Reburn = extra burn on top of correct lines (harmless on cuts).", "",
         "| Scenario | naive | edge | edge coverage | edge stray | edge reburn |",
         "|---|---|---|---|---|---|"]
    for sc, res in rows:
        n, e = res["naive"], res["edge"]
        L.append(f"| {sc['title']} | {n['verdict']} ({n['coverage']:.1f}%, stray {n['stray']:.1f} mm) | "
                 f"**{e['verdict']}** | {e['coverage']:.2f}% | {e['stray']:.1f} mm | {e['reburn']:.0f} mm |")
    L += ["", "## Event logs (edge)", ""]
    for sc, res in rows:
        L.append(f"### {sc['title']}")
        L.append(f"Outcome: {res['edge']['verdict']} — {res['edge']['note']}")
        L.append("```")
        L += res["edge"]["events"][:14] or ["(no events)"]
        L.append("```")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("report:", out)


if __name__ == "__main__":
    main()
