"""File helpers.

replace(): os.replace with a short retry. On Windows a file can't be replaced while another program has it open
without sharing "delete" access — the preview process reading the same file, a virus scanner, the search indexer.
Those opens last milliseconds, so trying again a few times makes the write succeed instead of failing a save.
"""
from __future__ import annotations

import os
import time


def replace(tmp, dst, tries: int = 12, wait: float = 0.03):
    for i in range(tries):
        try:
            os.replace(tmp, dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(wait)
