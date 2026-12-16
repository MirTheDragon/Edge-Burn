"""Drawing must never take the program down.

An error inside a paint handler is the worst kind of harmless bug: Qt repaints the widget on the next frame, so one
mistake becomes a stream of identical errors; the open painter makes Qt itself crash; and because every unhandled
error switches the laser off (main.py), a cosmetic drawing bug would stop a job again and again.

`guard` wraps a paint handler. An error is caught here, in Python, so the painter is closed when the handler's frame
is released; it is written to the crash log once per handler (later repeats are only counted) and reported once to
`on_error`. Nothing else is touched: the stream to the laser, the watchdogs and the rest of the window carry on.
The laser is not switched off for a drawing error — the code that controls it has not failed.
"""
from __future__ import annotations

import functools
import os
import time
import traceback

LOG = os.path.join(os.path.expanduser("~"), ".edge_burn", "crash.log")
seen: dict[str, int] = {}          # handler → how often it failed
on_error = None                    # callable(handler_name, last_line_of_error), set by the main window


def _report(name: str):
    n = seen.get(name, 0) + 1
    seen[name] = n
    if n > 1:
        return
    text = traceback.format_exc()
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("\n=== %Y-%m-%d %H:%M:%S ===\n") + f"drawing error in {name} (shown once; the job "
                    f"is not affected)\n" + text)
    except OSError:
        pass
    if on_error is not None:
        try:
            on_error(name, text.strip().splitlines()[-1])
        except Exception:
            pass


def guard(fn):
    name = fn.__qualname__

    @functools.wraps(fn)
    def wrapper(*a, **k):
        try:
            return fn(*a, **k)
        except Exception:
            _report(name)
            return None
    return wrapper
