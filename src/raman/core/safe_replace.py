"""safe_replace.py — ``os.replace`` that waits out a moment's refusal.

On Windows ``os.replace`` fails with WinError 5 or 32 while anything holds the file it would replace: a reader part way
through a batch, an antivirus scan, the indexer. A reader that re-opens for each batch still let only 11 of 72 bare
replaces through, and sharing delete access does not help (design section 8.4, measured), so the wait has to be on the
save's side. It is still one atomic replace, so the old file stays whole until the new one lands.
"""
from __future__ import annotations

import os
import time


def replace_retrying(src, dst, *, budget_s=5.0, wait=0.05):
    """``os.replace``, tried again every ``wait`` seconds for ``budget_s`` while it is refused. Raises the last refusal,
    with both files as they were. Any other error is raised at once."""
    give_up = time.monotonic() + budget_s
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if time.monotonic() >= give_up:
                raise
            time.sleep(wait)
