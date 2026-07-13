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
