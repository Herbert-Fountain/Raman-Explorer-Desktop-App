"""Unit tests for crash_logging.py (extracted from napari_explorer's preamble).

Exercise the writer helpers with an INJECTED file handle and monkeypatched sys.excepthook, so
the tests never open the real logs/crash.log, never enable faulthandler, and never leave a
modified excepthook behind. install_crash_logging() itself (real files + faulthandler + global
excepthook) is a launch-time side-effecting op, verified by actually running the app.
"""
import io
import sys

from raman.core import crash_logging


def test_crash_log_write_records_prefix_and_traceback(monkeypatch):
    buf = io.StringIO()
    monkeypatch.setattr(crash_logging, "_CRASH_FH", buf)
    try:
        raise ValueError("boom")
    except ValueError as e:
        crash_logging.crash_log_write("unhandled exception", ValueError, e, e.__traceback__)
    out = buf.getvalue()
    assert "unhandled exception" in out
    assert "ValueError: boom" in out


def test_crash_log_write_is_noop_without_a_handle(monkeypatch):
    monkeypatch.setattr(crash_logging, "_CRASH_FH", None)
    # must not raise when crash logging was never installed
    crash_logging.crash_log_write("x", ValueError, ValueError("y"), None)


def test_write_session_end_marks_clean_exit(monkeypatch):
    buf = io.StringIO()
    monkeypatch.setattr(crash_logging, "_CRASH_FH", buf)
    crash_logging.write_session_end()
    assert "session end (clean)" in buf.getvalue()


def test_write_session_end_noop_without_handle(monkeypatch):
    monkeypatch.setattr(crash_logging, "_CRASH_FH", None)
    crash_logging.write_session_end()   # no raise


def test_wrap_excepthook_wraps_once_and_chains(monkeypatch):
    called = {}
    def base(exc_type, exc, tb):
        called["base"] = True
    monkeypatch.setattr(sys, "excepthook", base)     # monkeypatch auto-restores after the test

    crash_logging.wrap_excepthook()
    wrapped = sys.excepthook
    assert wrapped is not base and getattr(wrapped, "_crash_wrapped", False)

    # idempotent: a second call must not double-wrap
    crash_logging.wrap_excepthook()
    assert sys.excepthook is wrapped

    # the wrapper still chains to the previous hook (with a handle set so write is a no-op path)
    buf = io.StringIO()
    monkeypatch.setattr(crash_logging, "_CRASH_FH", buf)
    wrapped(ValueError, ValueError("z"), None)
    assert called.get("base") is True
    assert "unhandled exception" in buf.getvalue()


# --- breadcrumbs: what the app was ATTEMPTING when it died -----------------------------------------
#
# A hard native crash (a CUDA abort, a driver reset, an OOM kill) leaves no Python traceback — the
# 2026-07-27 segmentation crash produced a "session start" line with no end and nothing else, so there
# was no record of what it was trying to do. A flushed one-line note survives that, because the crash
# handle is line-buffered and flushed on every write.

def test_a_note_lands_in_the_crash_log_and_is_flushed(tmp_path, monkeypatch):
    from raman.core import crash_logging as cl
    path = tmp_path / "crash.log"
    fh = open(path, "a", buffering=1, encoding="utf-8")
    monkeypatch.setattr(cl, "_CRASH_FH", fh)
    cl.crash_log_note("segmentation: block=2048px free=8.1GB cellprob=-2.0")
    # Read WITHOUT closing: the point is that it is already on disk, not merely buffered.
    assert "block=2048px" in path.read_text(encoding="utf-8")
    fh.close()


def test_a_note_without_crash_logging_installed_is_a_silent_no_op(monkeypatch):
    """Unit tests and the headless harness never install it; a breadcrumb must never be the thing
    that breaks a run."""
    from raman.core import crash_logging as cl
    monkeypatch.setattr(cl, "_CRASH_FH", None)
    cl.crash_log_note("nothing should happen")


def test_a_failing_write_is_swallowed(monkeypatch):
    from raman.core import crash_logging as cl

    class _Broken:
        def write(self, _s):
            raise OSError("disk full")

        def flush(self):
            pass

    monkeypatch.setattr(cl, "_CRASH_FH", _Broken())
    cl.crash_log_note("still must not raise")


# --- native crash capture (fd 2) ---------------------------------------------------------------
#
# MEASURED 2026-07-27 by deliberately crashing the logger four ways. faulthandler captures an access
# violation in full (Windows fatal exception + C stack + Python traceback) AND os.abort() ("Fatal
# Python error: Aborted"). What it cannot see is a process ended from outside Python's C runtime — a
# foreign DLL's abort(), TerminateProcess, a driver reset — which leaves a session-start line and
# nothing else. That is the segmentation crash's signature.
#
# A CUDA fault fits, and CUDA prints its diagnosis to file descriptor 2 FIRST. Reassigning sys.stderr
# cannot see that (the C library never consults it); only moving the descriptor can. Confirmed
# against a real device-side assert. These tests run in a SUBPROCESS because the redirect is
# process-global.

import subprocess
import textwrap


def _run_child(body, tmp_path):
    """Run `body` in a subprocess with crash logging installed against a temp log dir.

    ``src`` comes from the module under test, not the working directory, so these pass wherever
    pytest is invoked from.
    """
    import pathlib
    src = str(pathlib.Path(crash_logging.__file__).resolve().parents[2])   # raman/core/<mod> -> src
    script = textwrap.dedent(f"""
        import sys, os
        sys.path.insert(0, {src!r})
        from raman.core import crash_logging
        crash_logging._LOG_DIR_OVERRIDE = {str(tmp_path)!r}
        crash_logging.install_crash_logging()
    """) + textwrap.dedent(body)
    return subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)


def test_native_stderr_writes_reach_the_crash_log(tmp_path):
    """THE guard. A write straight to fd 2 — what CUDA and the C runtime do — must be recorded.
    Nothing else in the logger sees these bytes."""
    proc = _run_child(r"""
        os.write(2, b"CUDA error: an illegal memory access was encountered\n")
        import time; time.sleep(0.5)
    """, tmp_path)
    log = (tmp_path / "crash.log").read_text(encoding="utf-8", errors="replace")
    assert "illegal memory access" in log, f"native stderr was not captured. rc={proc.returncode} log={log!r}"


def test_native_writes_are_captured_synchronously_not_via_a_drain_thread(tmp_path):
    """The message we need is emitted microseconds before the process dies, so it must reach the
    file on the WRITING thread. A pipe with a drain thread would lose exactly the last write — the
    only one that matters — because abort() does not wait for a daemon thread to be scheduled.

    Proved by writing and terminating with no opportunity to flush anything.
    """
    proc = _run_child(r"""
        os.write(2, b"LAST-GASP-BEFORE-DEATH\n")
        os._exit(3)          # hardest possible exit: no atexit, no flush, no thread scheduling
    """, tmp_path)
    assert proc.returncode == 3
    log = (tmp_path / "crash.log").read_text(encoding="utf-8", errors="replace")
    assert "LAST-GASP-BEFORE-DEATH" in log, (
        "the final native write was lost — capture is not synchronous")


def test_a_large_burst_of_stderr_does_not_deadlock(tmp_path):
    """A hung application would be worse than the crash this is meant to diagnose. Writing straight
    to the file cannot block the way a full pipe buffer would; this pins that property so a future
    change to a pipe-and-thread design fails here rather than in the field."""
    proc = _run_child(r"""
        for i in range(4000):
            os.write(2, b"x" * 200 + b"\n")     # ~800 KB, far past any pipe buffer
        os.write(2, b"BURST-SURVIVED\n")
        import time; time.sleep(0.5)
    """, tmp_path)
    assert proc.returncode == 0, f"child did not exit cleanly: rc={proc.returncode}"
    log = (tmp_path / "crash.log").read_text(encoding="utf-8", errors="replace")
    assert "BURST-SURVIVED" in log


def test_python_logging_still_reaches_the_console(tmp_path):
    """sys.stderr is a wrapper over fd 2; after the redirect it must still work, and must not be
    duplicated onto the console."""
    proc = _run_child(r"""
        sys.stderr.write("py-stderr-line\n"); sys.stderr.flush()
        import time; time.sleep(0.5)
    """, tmp_path)
    assert proc.stderr.count("py-stderr-line") == 1, f"expected exactly one copy: {proc.stderr!r}"


def test_napari_notifier_writes_the_crash_log_while_the_event_loop_runs(monkeypatch):
    """napari.run() enters ``with notification_manager:``, which sets sys.excepthook to the manager's
    receive_error for the whole session. After wrap_napari_notifications, an exception reaching THAT hook
    (what a raising Qt slot does) is in the crash log and still shown by napari."""
    import io
    from napari.utils.notifications import NotificationManager
    buf = io.StringIO()
    monkeypatch.setattr(crash_logging, "_CRASH_FH", buf)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)          # restored after the test
    nm = NotificationManager()
    shown = []
    nm.notification_ready.connect(lambda e: shown.append(e))
    crash_logging.wrap_napari_notifications(nm)
    crash_logging.wrap_napari_notifications(nm)                      # idempotent: wrapped once
    nm.install_hooks()                                               # exactly what napari.run() does
    try:
        try:
            raise TypeError("'QBrush' object is not callable")
        except TypeError as e:
            sys.excepthook(type(e), e, e.__traceback__)
    finally:
        nm.restore_hooks()
    assert "QBrush" in buf.getvalue() and buf.getvalue().count("unhandled exception (shown in napari)") == 1
    assert shown, "napari no longer shows the error"
