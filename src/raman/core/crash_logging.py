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


def wrap_napari_notifications(manager=None):
    """Make napari's GUI notifier write the crash log too. Idempotent.

    ``napari.run()`` enters ``with notification_manager:``, whose ``install_hooks()`` sets
    ``sys.excepthook = notification_manager.receive_error`` for the WHOLE session — replacing the chain
    :func:`wrap_excepthook` installed just before it. So every uncaught exception in a Qt slot (a button,
    a menu action, a timer) went only to a napari notification and never to ``logs/crash.log``. Found
    2026-10-02: the Explore dot plot raised on every redraw after a Cell Count histogram (since 2026-07-12)
    and left no trace in the log. Wrapping the manager's own ``receive_error`` (an instance attribute
    shadows the bound method) means the hook napari installs is this wrapper, whenever it installs it;
    ``receive_thread_error`` routes through ``receive_error`` too."""
    if manager is None:
        try:
            from napari.utils.notifications import notification_manager as manager
        except Exception:
            return
    orig = manager.receive_error
    if getattr(orig, "_crash_wrapped", False):
        return

    def _receive(exctype, value, traceback=None, thread=None):
        crash_log_write("unhandled exception (shown in napari)", exctype, value, traceback)
        return orig(exctype, value, traceback, thread)
    _receive._crash_wrapped = True
    manager.receive_error = _receive


#: Tests and the GUI harness (``gui_env.isolate``) point the log at a temp directory. Never set in the application.
_LOG_DIR_OVERRIDE = None

#: The ORIGINAL stderr descriptor, kept alive after fd 2 is pointed at the crash log so Python-level
#: output still reaches the console. Also the flag that says the redirect happened.
_SAVED_STDERR_FD = None


def _capture_native_stderr(fh):
    """Point file descriptor 2 at the crash log so NATIVE writes are recorded.

    MEASURED 2026-07-27, by deliberately crashing this logger four ways. ``faulthandler`` covers more
    than it was given credit for: an access violation is captured completely (Windows fatal
    exception, C stack, Python traceback), and so is ``os.abort()`` ("Fatal Python error: Aborted").
    What it CANNOT see is a process ended from outside Python's C runtime — a foreign DLL calling its
    own ``abort()``, ``TerminateProcess``, a display-driver reset. Those leave the log holding a
    session-start line and nothing else.

    That last row is the segmentation crash: it logged no traceback, no fatal-error line, nothing.
    A CUDA fault fits it — an illegal memory access in a kernel is asynchronous, surfacing at some
    later synchronisation point on a thread Python may not own.

    Whichever of those it is, CUDA prints its diagnosis to descriptor 2 *first* — verified here by
    triggering a real device-side assert, which wrote ``IndexKernel.cu:111 ... "index out of bounds"
    failed`` into the log where previously nothing appeared. Rebinding ``sys.stderr`` cannot see
    that: the C library never consults it, so the descriptor itself has to move.

    Pointing fd 2 AT THE FILE rather than through a pipe with a drain thread is deliberate. The write
    we need happens microseconds before the process dies; a drain thread is not guaranteed to be
    scheduled again, so the pipe design would reliably lose the single most important line. Writing
    to the file is synchronous on the crashing thread, and it cannot deadlock the way a full pipe
    buffer can.

    The console is not lost: ``sys.stderr`` is rebound to the SAVED descriptor, so Python-level
    output (logging, tracebacks) still appears in a terminal and does not clutter the crash log.
    Returns True if the redirect took effect.
    """
    global _SAVED_STDERR_FD
    import os as _os
    import sys as _sys
    try:
        target = fh.fileno()
    except Exception:                        # a StringIO in tests: nothing to redirect
        return False
    try:
        saved = _os.dup(2)
    except Exception:
        return False                         # no usable stderr (pythonw.exe): leave everything alone
    try:
        _os.dup2(target, 2)
    except Exception:
        _os.close(saved)
        return False
    _SAVED_STDERR_FD = saved
    try:
        # Keep Python's own stderr on the console. line_buffering so a crash-adjacent print is out
        # before the process dies.
        _sys.stderr = _os.fdopen(saved, "w", buffering=1, encoding="utf-8",
                                 errors="replace", closefd=False)
    except Exception:
        pass                                 # the redirect still stands; only the console echo is lost
    return True


def install_crash_logging():
    """Install faulthandler + a logging excepthook. Safe to call once, early. Returns the
    crash.log Path (or None if crash logging was already installed)."""
    global _CRASH_FH
    if _CRASH_FH is not None:
        return None
    import faulthandler, threading as _thr, os as _os, tempfile as _tf
    import datetime as _dt
    try:
        log_dir = (Path(_LOG_DIR_OVERRIDE) if _LOG_DIR_OVERRIDE
                   else Path(__file__).resolve().parents[3] / "logs")  # src/raman/core/<mod> -> root
        log_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        log_dir = Path(_tf.gettempdir())
    crash_path = log_dir / "crash.log"
    _rotate_if_large(crash_path)
    _fh = open(crash_path, "a", buffering=1, encoding="utf-8")
    _CRASH_FH = _fh
    _fh.write(f"\n===== session start {_dt.datetime.now().isoformat()} "
              f"pid={_os.getpid()} =====\n")
    _fh.flush()
    # Native crashes — dump a C-level traceback. Measured to catch access violations AND os.abort();
    # blind to a kill from outside Python's C runtime, which is why the fd-2 capture below exists.
    faulthandler.enable(file=_fh, all_threads=True)
    # Anything a native library prints on its way down (CUDA errors, the C runtime's abort message).
    _capture_native_stderr(_fh)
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
