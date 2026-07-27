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
