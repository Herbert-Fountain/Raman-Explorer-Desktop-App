"""Crash + unhandled-exception capture for the desktop app.

Extracted verbatim from napari_explorer.py's preamble (behaviour unchanged) so the monolith's
top is smaller and this cluster is independently testable. Everything writes to
``<repo>/logs/crash.log`` (append) so a trace survives a double-click launch with no console.

- ``install_crash_logging()`` — wire faulthandler (native crashes: segfault/abort/fatal) + a
  logging excepthook (unhandled Python exceptions, main + worker threads). Call once, early.
- ``wrap_excepthook()`` — re-chain crash-log capture on top of the CURRENT ``sys.excepthook``.
  napari replaces the hook with its GUI notifier while building the Viewer, so this is called
  again just before ``napari.run()`` to keep both the file log and napari's popup working.
- ``write_session_end()`` — mark a clean exit, so a real crash (a "session start" with no
  matching "session end") is unambiguous in the log.
"""
from __future__ import annotations

from pathlib import Path

_CRASH_FH = None   # module-global: keep the log handle alive for the process


def _rotate_if_large(path, max_bytes=5_000_000, backups=3):
    """Size-cap crash.log so it can't grow unbounded across launches. faulthandler needs a REAL appended
    file (fileno), so a logging.RotatingFileHandler can't be used directly; instead, on install, if the
    log exceeds max_bytes, roll ``crash.log -> crash.log.1 -> ... -> crash.log.{backups}`` (dropping the
    oldest) and start fresh. Best-effort — a rotation failure must never block startup."""
    try:
        if not path.exists() or path.stat().st_size < max_bytes:
            return
        oldest = path.with_name(path.name + f".{backups}")
        if oldest.exists():
            oldest.unlink()
        for i in range(backups - 1, 0, -1):
            src = path.with_name(path.name + f".{i}")
            if src.exists():
                src.rename(path.with_name(path.name + f".{i + 1}"))
        path.rename(path.with_name(path.name + ".1"))
    except Exception:
        pass


def crash_log_write(prefix, exc_type, exc, tb):
    fh = _CRASH_FH
    if fh is None:
        return
    import datetime as _dt, traceback as _tb
    try:
        fh.write(f"\n----- {prefix} {_dt.datetime.now().isoformat()} -----\n")
        _tb.print_exception(exc_type, exc, tb, file=fh)
        fh.flush()
    except Exception:
        pass


def wrap_excepthook():
    """Chain crash-log capture on top of the CURRENT sys.excepthook. Idempotent (a hook we
    already wrapped is left alone), so it is safe to call at install time AND again just
    before napari.run()."""
    import sys as _sys
    _prev = _sys.excepthook
    if getattr(_prev, "_crash_wrapped", False):
        return

    def _hook(exc_type, exc, tb):
        crash_log_write("unhandled exception", exc_type, exc, tb)
        try:
            _prev(exc_type, exc, tb)
        except Exception:
            pass
    _hook._crash_wrapped = True
    _sys.excepthook = _hook


def install_crash_logging():
    """Install faulthandler + a logging excepthook. Safe to call once, early. Returns the
    crash.log Path (or None if crash logging was already installed)."""
    global _CRASH_FH
    if _CRASH_FH is not None:
        return None
    import faulthandler, threading as _thr, os as _os, tempfile as _tf
    import datetime as _dt
    try:
        log_dir = Path(__file__).resolve().parents[3] / "logs"   # src/raman/core/<mod> -> repo root
        log_dir.mkdir(exist_ok=True)
    except Exception:
        log_dir = Path(_tf.gettempdir())
    crash_path = log_dir / "crash.log"
    _rotate_if_large(crash_path)
    _fh = open(crash_path, "a", buffering=1, encoding="utf-8")
    _CRASH_FH = _fh
    _fh.write(f"\n===== session start {_dt.datetime.now().isoformat()} "
              f"pid={_os.getpid()} =====\n")
    _fh.flush()
    # Native crashes (segfault / abort / fatal) — dump a C-level traceback.
    faulthandler.enable(file=_fh, all_threads=True)
    # Unhandled Python exceptions (main thread + worker threads).
    wrap_excepthook()
    try:
        _thr.excepthook = lambda a: crash_log_write(
            "thread exception", a.exc_type, a.exc_value, a.exc_traceback)
    except Exception:
        pass
    return crash_path


def crash_log_note(text):
    """Record one line of "what the app is about to attempt" in crash.log.

    A hard native crash — a CUDA abort, a driver reset, an OOM kill — produces no Python traceback and
    no clean session end, so the log shows a start line and nothing else. That is what happened to a
    segmentation crash on 2026-07-27, leaving no record of the block size, free VRAM or thresholds it
    was attempting. A note written before the risky work survives, because the handle is line-buffered
    and flushed here.

    Silent no-op when crash logging was never installed (unit tests, the headless harness), and a
    failed write is swallowed: a breadcrumb must never be the thing that breaks a run.
    """
    fh = _CRASH_FH
    if fh is None:
        return
    import datetime as _dt
    try:
        fh.write(f"[{_dt.datetime.now().isoformat(timespec='seconds')}] {text}" + chr(10))
        fh.flush()
    except Exception:
        pass


def write_session_end():
    """Mark a clean exit in crash.log. No-op if crash logging was never installed."""
    fh = _CRASH_FH
    if fh is None:
        return
    import datetime as _dt
    try:
        fh.write("===== session end (clean) "
                 f"{_dt.datetime.now().isoformat()} =====\n")
        fh.flush()
    except Exception:
        pass
