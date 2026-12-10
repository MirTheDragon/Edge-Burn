"""Laser usage counter, like LaserGRBL's: laser-on time per machine, jobs run, and how much of the
module's expected life is used. Laser-on time is counted from the program actually streamed (moves with
the laser enabled and S above 0), scaled by how far the job got if it was stopped or interrupted."""
from __future__ import annotations

import re
import time

_W = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")


def burn_seconds(lines: list[str]) -> float:
    """Time spent on laser-on moves in a comment-free absolute-mm program (Edge Burn's own or imported)."""
    x = y = 0.0
    feed = 1000.0
    s = 0.0
    on = False
    t = 0.0
    for ln in lines:
        u = ln.upper()
        words = _W.findall(u)
        for k, v in words:
            if k == "M" and v in ("3", "4", "03", "04"):
                on = True
            elif k == "M" and v in ("5", "05"):
                on = False
            elif k == "S":
                s = float(v)
            elif k == "F":
                feed = float(v)
        nx, ny = x, y
        for k, v in words:
            if k == "X":
                nx = float(v)
            elif k == "Y":
                ny = float(v)
        if (nx, ny) != (x, y):
            if u.startswith("G1") and on and s > 0:
                t += ((nx - x) ** 2 + (ny - y) ** 2) ** 0.5 / max(feed, 1.0) * 60.0
            x, y = nx, ny
    return t


def record(cfg: dict, machine: str, seconds: float, completed: bool):
    u = cfg.setdefault("laser_usage", {}).setdefault(machine, {})
    u.setdefault("since", time.strftime("%Y-%m-%d"))
    u["seconds"] = float(u.get("seconds", 0.0)) + max(0.0, seconds)
    key = "jobs_done" if completed else "jobs_stopped"
    u[key] = int(u.get(key, 0)) + 1
    return u


def summary(u: dict) -> dict:
    sec = float(u.get("seconds", 0.0))
    life = float(u.get("life_h", 0) or 0)
    return {"hours": sec / 3600.0, "hm": f"{int(sec // 3600)} h {int(sec // 60 % 60):02d} min",
            "jobs_done": int(u.get("jobs_done", 0)), "jobs_stopped": int(u.get("jobs_stopped", 0)),
            "since": u.get("since", "—"), "life_h": life,
            "used_pct": (sec / 3600.0 / life * 100.0) if life else None}
