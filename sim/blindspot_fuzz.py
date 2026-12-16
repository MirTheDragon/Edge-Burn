"""Blind-spot fuzzer: random faults at random moments, on several firmware variants, judged only by the
simulator's ground truth (where the head really burned, when the beam was really on).

    python sim/blindspot_fuzz.py [--seeds 40] [--quick]

The 17 scenarios in run_failures.py were written by the same author as the code they test, each fault at one
hand-picked moment on one firmware model. This instead draws, per seed: a link (USB / WiFi), a firmware variant
(laser_sim.VARIANTS: sparse status reports, no buffer field, work-position reports, big buffers, slow feed hold),
one or two faults, and when they strike (3 %–97 % of the job, so also during the first travel and the final
drain). Invariants, all from ground truth:
  1. no stray burn (≥ 1 mm outside the design);
  2. the run ends: plate complete, or a deliberate safe stop — never stuck;
  3. a finished plate is complete (≥ 99.9 %);
  4. the beam is never on while the head stands still (Edge Burn's own jobs use M4);
  5. afterwards the beam is off and the controller has the laser disabled.
Second part, "what the beam does when the PC goes silent", for M4 / M3 jobs and laser mode on / off.
Writes BLINDSPOTS.md and sim/blindspot_results.json. Exits 1 if an invariant fails.
"""
from __future__ import annotations

import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import run_failures as rf                                    # noqa: E402
from sim_grbl import SimGrbl                                  # noqa: E402
from laser_sim import VARIANTS                                # noqa: E402

FUZZ_VARIANTS = [v for v in VARIANTS if v != "laser_mode_off"]
KINDS = ["drop_os", "drop_os_dtr", "drop_silent", "stall", "brownout", "corrupt_err", "corrupt_outbed_sl",
         "lost_ok", "dup_ok", "garbled_ok", "crash", "freeze", "machine_hold", "none"]
_JOB = None
_BASE: dict = {}


def job():
    global _JOB
    if _JOB is None:
        _JOB = rf.make_job()
    return _JOB


class FuzzRun(rf.Run):
    """run_failures.Run on a firmware variant, plus two machine-side faults it doesn't have."""

    def __init__(self, sc, the_job, baseline, variant="classic", failsafe=True):
        super().__init__(sc, the_job, failsafe, baseline)
        self.dev = SimGrbl(homing=sc.get("homing", True), soft_limits=sc.get("soft_limits"),
                           **VARIANTS.get(variant, {}))
        self.dev.out = self.link.dev_send

    def step_scenario(self):
        super().step_scenario()
        sc, t = self.sc, self.t
        if self.baseline is None or self.job_t0 is None:
            return
        if "freeze" in sc:                                   # firmware hang, then it carries on
            f, dur = sc["freeze"]
            if not getattr(self, "_froze", False) and t >= self.rel(f):
                self._froze, self._thaw, self._froze_t = True, t + dur, t
                self.dev.frozen = True
            if getattr(self, "_froze", False) and self.dev.frozen and t >= self._thaw:
                self.dev.frozen = False
        if "machine_hold" in sc:                             # hold button / door on the machine, then its resume
            f, dur = sc["machine_hold"]
            if not getattr(self, "_mheld", False) and t >= self.rel(f):
                self._mheld, self._mres = True, t + dur
                self.dev.receive(b"!", t)
            if getattr(self, "_mheld", False) and self._mres is not None and t >= self._mres:
                self._mres = None
                self.dev.receive(b"~", t)


def scenario(rng: random.Random) -> dict:
    link = rng.choice(["usb", "wifi"])
    sc = {"link": link, "homing": rng.random() < 0.85, "kinds": []}

    def add(kind, f):
        sc["kinds"].append(f"{kind}@{f:.2f}")
        if kind == "drop_os":
            sc.update(drop=(f, rng.uniform(0.5, 8.0)), detect="os")
        elif kind == "drop_os_dtr":
            sc.update(drop=(f, rng.uniform(0.5, 6.0)), detect="os", dtr=True)
        elif kind == "drop_silent":
            sc.update(drop=(f, rng.uniform(1.0, 12.0)), detect="watchdog")
        elif kind == "stall":
            sc.update(stall=(f, rng.choice([0.3, 1.0, 1.9, 2.5, 5.5, 9.0])))
        elif kind == "brownout":
            sc.update(brownout=f)
        elif kind == "corrupt_err":
            sc.update(fault=dict(dir="h2d", t=f, match=b"G1 X", fn=rf.corrupt_detectable), safe=rng.random() < 0.3)
        elif kind == "corrupt_outbed_sl":
            sc.update(fault=dict(dir="h2d", t=f, match=b"G1 X", fn=rf.corrupt_outbed), soft_limits=(460, 460))
        elif kind == "lost_ok":
            sc.update(fault=dict(dir="d2h", t=f, match=b"ok\r\n", fn=lambda d: b""))
        elif kind == "dup_ok":
            sc.update(fault=dict(dir="d2h", t=f, match=b"ok\r\n", fn=lambda d: d + d))
        elif kind == "garbled_ok":
            sc.update(fault=dict(dir="d2h", t=f, match=b"ok\r\n", fn=lambda d: b"o\x00k\r\n"))
        elif kind == "crash":
            sc.update(crash=(f, rng.uniform(2.0, 15.0)), homing=True)
        elif kind == "freeze":
            sc.update(freeze=(f, rng.choice([0.3, 1.0, 3.0, 6.0])))
        elif kind == "machine_hold":
            sc.update(machine_hold=(f, rng.choice([0.5, 2.0, 4.0])))

    first = rng.choice(KINDS)
    f1 = rng.uniform(0.03, 0.97)
    add(first, f1)
    if rng.random() < 0.3 and f1 < 0.7 and first not in ("crash", "none"):
        soft = [k for k in ("stall", "lost_ok", "dup_ok", "corrupt_err", "freeze", "machine_hold")
                if not (k in ("lost_ok", "dup_ok", "corrupt_err") and "fault" in sc) and k not in first
                and not (k == "stall" and "drop" in sc)]
        if soft:
            add(rng.choice(soft), rng.uniform(f1 + 0.2, 0.97))
    return sc


def baseline(link, variant):
    key = (link, variant)
    if key not in _BASE:
        r = FuzzRun({"link": link}, job(), None, variant)
        r.run(2000)
        _BASE[key] = r.t - (r.job_t0 or 0)
    return _BASE[key]


def one(args):
    seed, variant = args
    rng = random.Random(seed * 1000 + FUZZ_VARIANTS.index(variant))
    sc = scenario(rng)
    base = baseline(sc["link"], variant)
    r = FuzzRun(sc, job(), base, variant).run(base * 3 + 90)
    ev = rf.evaluate(job(), r.dev)
    safe_stop = r.gave_up and "stopped safely" in r.outcome_note
    bad = []
    if ev["stray"] >= 1.0:
        bad.append(f"stray burn {ev['stray']:.1f} mm")
    if not r.finished and not safe_stop:
        bad.append("stuck: never finished" + (f" ({r.outcome_note})" if r.outcome_note else ""))
    if r.finished and ev["coverage"] < 99.9:
        bad.append(f"finished but only {ev['coverage']:.1f} % of the plate")
    # a hung controller keeps its laser output where it was: no host software can change that (reported apart)
    fz = (getattr(r, "_froze_t", None), getattr(r, "_thaw", None))
    still_frozen = sum(d for t0, d in r.dev.still_beam if fz[0] is not None and fz[0] - 0.05 <= t0 <= fz[1] + 0.05)
    still_other = round(r.dev.still_total() - still_frozen, 3)
    if still_other > 0.02:
        bad.append(f"beam on while standing still for {still_other:.2f} s")
    if r.dev.beam:
        bad.append("beam still on at the end")
    if r.finished and r.dev.modal["spindle"] != 5:
        bad.append(f"controller left with M{r.dev.modal['spindle']}")
    return {"seed": seed, "variant": variant, "link": sc["link"], "homing": sc["homing"], "faults": sc["kinds"],
            "finished": r.finished, "safe_stop": safe_stop, "coverage": round(ev["coverage"], 2),
            "stray": round(ev["stray"], 1), "reburn": round(ev["reburn"], 1), "still_beam_s": still_other,
            "still_while_frozen_s": round(still_frozen, 3),
            "bad": bad, "events": r.events[-8:] if bad else []}


# ------------------------------------------------------------------ what the beam does when the PC goes silent
class _M3Job:
    """The same job as a G-code file from another program would send it: constant power (M3)."""

    def __init__(self, j):
        self.j = j
        self.burns, self.lines, self.paths = j.burns, j.lines, j.paths

    def program(self):
        p = self.j.program()
        p.lines = [ln.replace("M4", "M3") for ln in p.lines]
        return p


def silent_pc_table():
    rows = []
    base = baseline("usb", "classic")
    for label, m3, lm in (("Edge Burn's own job (M4), laser mode on ($32=1)", False, True),
                          ("G-code file with M3 (constant power), laser mode on", True, True),
                          ("M4 job, laser mode off ($32=0)", False, False),
                          ("M3 file, laser mode off ($32=0)", True, False)):
        out = {}
        for ev_name, sc in (("PC dies / cable pulled", {"link": "usb", "crash": (0.5, 1e9), "homing": True}),
                            ("link stalls 9 s", {"link": "wifi", "stall": (0.5, 9.0)}),
                            ("stream hiccup 1 s", {"link": "wifi", "stall": (0.5, 1.0)})):
            r = FuzzRun(sc, _M3Job(job()) if m3 else job(), base, "classic")
            r.dev.settings[32] = 1 if lm else 0
            r.run(base * 0.5 + 46)                       # the fault at 50 %, then 45 s of watching
            out[ev_name] = {"still_s": r.dev.still_total(), "on_at_end": bool(r.dev.beam)}
        rows.append((label, out))
    return rows


# Runs that once failed (seed, variant): replayed in every run, however few seeds are asked for.
PINNED = [(49, "no_bf"), (78, "factory_status"), (95, "no_bf")]

# The ledger: every blind spot these tools have turned up. Add a row when a new one is fixed.
FOUND = [
    ("fuzzer, variants `no_bf` and `factory_status`", "every job hung at its first lines on a controller that doesn't "
     "report its buffer state (`Bf:`), as with GRBL's factory `$10=1`", "1.8.0"),
    ("fuzzer, `lost_ok` / dropped line", "a line lost on the way went missing silently: plate reported finished at "
     "99.0 %. Now: count checkpoints, resume cuts the last second again", "1.8.0"),
    ("fuzzer, `dup_ok` without `Bf:`", "a duplicated reply left the job waiting forever", "1.8.0"),
    ("fuzzer, seed 49 `no_bf`", "after the controller rejected a corrupted line, resume started behind it, because the "
     "lines after it had run: one move never cut (99.2 %)", "1.8.0"),
    ("fuzzer, seeds 78 `factory_status` and 95 `no_bf`", "a rejected (corrupted) line right after the controller stood "
     "idle: the move behind it started at once from the wrong place and burned 1–2 mm astray before the stop arrived. "
     "Now the first moves after an idle go one at a time, and a rejected line is sent again exactly", "1.8.0"),
    ("ground-truth beam model", "with laser mode off (`$32=0`) or an `M3` file, the beam stays on indefinitely when the "
     "PC dies. Now: `$32` is read before every job and the job refused; `M3` files ask", "1.8.0"),
    ("ground-truth beam model", "a console `M3 S…` (focus beam) stayed on with the head standing still until the "
     "operator remembered it. Now switched off after 5 s", "1.8.0"),
    ("virtual beta tester `walkaway`, first session", "the RUN button passed its click value as a line number; the "
     "stream view then failed to draw, every drawing error ran the stop sequence, and the app crashed", "1.8.0"),
    ("virtual beta testers", "Esc within half a second of sliding the goggles on raised an error (the confirmation "
     "timer fired on the closed prompt)", "1.8.0"),
    ("static check written after the RUN-button bug", "three more buttons passed their click value into a parameter "
     "(Open, Fit, settings export / import); harmless, fixed", "1.8.0"),
    ("porting the tests to Windows", "the watchdog wrote its log in the system's code page. Its message just before "
     "the laser-off sequence contains a dash that the Japanese and Korean code pages lack: on such a PC the "
     "watchdog would have stopped with an error instead of switching the laser off. All text files are now UTF-8, "
     "logging can't raise, and a static check keeps it so", "1.8.0"),
    ("porting the tests to Windows", "Export G-code failed when an object's name had a character outside the system's "
     "code page; replacing a file that another program had open failed (saves, preview cards, watchdog files)",
     "1.8.0"),
]

LIMITS = [
    "**The simulator was written by the same author as the program.** A wrong idea about how GRBL behaves is wrong in "
    "both, and no test here can see it. Only a real controller can.",
    "**A line corrupted on the way that is still valid G-code** (a digit flipped) can't be detected by any GRBL "
    "sender: GRBL has no checksums. SIMULATION.md shows what it does to a plate.",
    "**The model is simple where the real board isn't:** no acceleration ramps except at a feed hold, no thermal "
    "behaviour of the laser, none of the quirks of a particular firmware build (MKS DLC32, FluidNC, grblHAL), "
    "no real WiFi radio.",
    "**USB on Windows:** the Windows runs use the WiFi path only; a COM port can't be simulated there without "
    "installing a driver. The USB path is tested on Linux through a pseudo serial port.",
    "**The virtual testers** send Qt mouse and key events to an off-screen window. Real window focus, display "
    "scaling, sleep and wake, a virus scanner and a person's timing are not covered.",
]


def main():
    if "--only" in sys.argv:                                 # debugging: --only SEED:VARIANT prints the run's events
        s, v = sys.argv[sys.argv.index("--only") + 1].split(":")
        rng = random.Random(int(s) * 1000 + FUZZ_VARIANTS.index(v))
        sc = scenario(rng)
        base = baseline(sc["link"], v)
        r = FuzzRun(sc, job(), base, v).run(base * 3 + 90)
        print({k: x for k, x in sc.items() if k != "fault"}, "baseline", round(base, 1))
        print("\n".join(r.events[-40:]))
        print(one((int(s), v)))
        return 0
    seeds = int(sys.argv[sys.argv.index("--seeds") + 1]) if "--seeds" in sys.argv else (8 if "--quick" in sys.argv else 40)
    t0 = time.time()
    todo = [(s, v) for s in range(seeds) for v in FUZZ_VARIANTS]
    todo += [p for p in PINNED if p not in todo]             # runs that once failed stay in every run
    res = []
    for i, a in enumerate(todo):
        r = one(a)
        res.append(r)
        if r["bad"]:
            print(f"FAIL seed {r['seed']:>3} {r['variant']:<15} {r['link']:<4} {','.join(r['faults']):<40} "
                  f"{'; '.join(r['bad'])}", flush=True)
        elif (i + 1) % 40 == 0:
            print(f"… {i + 1}/{len(todo)} runs, {sum(1 for x in res if x['bad'])} failing", flush=True)
    table = silent_pc_table()
    bad = [r for r in res if r["bad"]]
    json.dump({"runs": res, "silent_pc": table}, open(os.path.join(HERE, "blindspot_results.json"), "w"), indent=1)
    L = ["# Blind-spot fuzz", "",
         f"{time.strftime('%Y-%m-%d %H:%M')} · {sys.platform} · Python {sys.version.split()[0]} · {len(res)} random runs · "
         f"{len(res) - len(bad)} passed, {len(bad)} failed · {time.time() - t0:.0f} s", "",
         "Generated by `python sim/blindspot_fuzz.py`. Each run: a random link, firmware variant, one or two random "
         "faults at a random moment; judged from the simulator's ground truth (real burn positions, real beam state).", "",
         "## By firmware variant", "", "| Variant | Runs | Plate complete | Safe stop | Failed |", "|---|---|---|---|---|"]
    for v in FUZZ_VARIANTS:
        rs = [r for r in res if r["variant"] == v]
        L.append(f"| {v} ({', '.join(f'{k}={x}' for k, x in VARIANTS[v].items()) or 'classic GRBL 1.1 model'}) | {len(rs)} | "
                 f"{sum(1 for r in rs if r['finished'] and not r['bad'])} | {sum(1 for r in rs if r['safe_stop'] and not r['bad'])} | "
                 f"{sum(1 for r in rs if r['bad'])} |")
    L += ["", "## By fault", "", "| Fault | Runs | Failed |", "|---|---|---|"]
    for k in KINDS:
        rs = [r for r in res if any(f.startswith(k + "@") for f in r["faults"])]
        if rs:
            L.append(f"| {k} | {len(rs)} | {sum(1 for r in rs if r['bad'])} |")
    if bad:
        L += ["", "## Failures", "", "| Seed | Variant | Link | Faults | What went wrong |", "|---|---|---|---|---|"]
        for r in bad[:60]:
            L.append(f"| {r['seed']} | {r['variant']} | {r['link']} | {', '.join(r['faults'])} | {'; '.join(r['bad'])} |")
    L += ["", "## What the beam does when the PC goes silent", "",
          "Seconds the beam stayed on **with the head standing still** (ground truth), and whether it was still on "
          "45 s later. Nothing on the PC can help once it is dead or unplugged, so this is decided by the job's laser "
          "command and the controller's laser mode.", "",
          "| Job | PC dies / cable pulled | Link stalls 9 s | Stream hiccup 1 s |", "|---|---|---|---|"]
    for label, out in table:
        def cell(o):
            return ("**%.1f s, still on**" % o["still_s"]) if o["on_at_end"] else (f"{o['still_s']:.1f} s" if o["still_s"] else "0 s")
        L.append(f"| {label} | " + " | ".join(cell(out[k]) for k in ("PC dies / cable pulled", "link stalls 9 s", "stream hiccup 1 s")) + " |")
    L += ["", "## Blind spots found so far (all fixed)", "",
          "| Found by | What was wrong | Since |", "|---|---|---|"] + [f"| {a} | {b} | {c} |" for a, b, c in FOUND]
    L += ["", "## What this can't find", ""] + [f"- {x}" for x in LIMITS]
    tmp = os.path.join(ROOT, "BLINDSPOTS.md.tmp")
    open(tmp, "w", encoding="utf-8").write("\n".join(L) + "\n")
    os.replace(tmp, os.path.join(ROOT, "BLINDSPOTS.md"))
    print(f"\n{len(res) - len(bad)}/{len(res)} runs passed ({time.time() - t0:.0f} s)")
    for label, out in table:
        print(f"  {label:<55} " + "  ".join(f"{k}: {o['still_s']}s{'+' if o['on_at_end'] else ''}" for k, o in out.items()))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
