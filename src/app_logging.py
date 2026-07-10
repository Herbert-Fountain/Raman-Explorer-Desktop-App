"""app_logging.py — one real `logging` logger for the app.

Today diagnostics scatter across `print(..., flush=True)`, the Targeting panel's closure-local
HTML `_log`, and crash.log — none reachable from the pure sibling modules. As the monolith is
decomposed, extracted logic needs a log sink that does NOT depend on the GUI closure. This gives
one: `get_logger(name)` returns the shared `raman` logger (or a child), configured once with a
stdout handler (stdout is already captured to logs/app_log.txt by the app, so nothing new is
written to disk). A GUI sink (e.g. the in-app status box) can be attached later via `add_sink`.

Scope (roadmap milestone E10): make the logger EXIST + be usable. It does NOT mass-rewrite the
existing prints / bare excepts — those are downgraded to `logger.exception(...)` incrementally as
each region is extracted.
"""
from __future__ import annotations

import logging
import os
import sys

_ROOT_NAME = "raman"
_configured = False

# Default INFO, overridable with `RAMAN_LOG_LEVEL=DEBUG` (also WARNING, ERROR, ...).
#
# This exists because grading a diagnostic as `debug` SUPPRESSES it: the stdout handler below is the
# only sink, and at INFO a `logger.debug(...)` emits nothing at all. The cosmetic diagnostics that used
# to be bare `print`s therefore stop appearing in `logs/app_log.txt` once converted — which is the
# point of levels, but it silently removes information that was previously always present. This
# override is how an operator gets it back when a session misbehaves and the repaint / overlay / cache
# chatter is exactly what they need. An unset or unparseable value falls back to INFO rather than
# crashing the application at import time.
_LEVEL_ENV = "RAMAN_LOG_LEVEL"


def _configured_level() -> int:
    name = (os.environ.get(_LEVEL_ENV) or "").strip().upper()
    if not name:
        return logging.INFO
    resolved = logging.getLevelName(name)          # str -> int for known names; str for unknown
    return resolved if isinstance(resolved, int) else logging.INFO


def _ensure_configured() -> logging.Logger:
    global _configured
    root = logging.getLogger(_ROOT_NAME)
    if not _configured:
        root.setLevel(_configured_level())
        h = logging.StreamHandler(sys.stdout)   # stdout -> already captured to app_log.txt
        h.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s [%(name)s] %(message)s", datefmt="%H:%M:%S"))
        root.addHandler(h)
        root.propagate = False                  # our own handler; don't double-log via root
        _configured = True
    return root


def get_logger(name: str | None = None) -> logging.Logger:
    """The shared app logger, or a namespaced child (`raman.<name>`). Idempotent — the stdout
    handler is configured exactly once no matter how many times this is called."""
    root = _ensure_configured()
    return root if not name else root.getChild(name)


def add_sink(handler: logging.Handler) -> None:
    """Attach an extra handler (e.g. a GUI status-box sink) to the app logger. Used later to
    route logging into the in-app `_log` display without coupling pure modules to Qt."""
    _ensure_configured().addHandler(handler)
