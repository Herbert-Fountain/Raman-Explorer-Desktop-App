"""Tests for app_logging.py — the shared app logger (roadmap milestone E10)."""
import io
import logging

from raman.core import app_logging


def test_get_logger_returns_the_named_root():
    lg = app_logging.get_logger()
    assert isinstance(lg, logging.Logger)
    assert lg.name == "raman"
    assert lg.level == logging.INFO


def test_child_logger_is_namespaced():
    assert app_logging.get_logger("session_io").name == "raman.session_io"


def test_handler_is_configured_once():
    root = app_logging.get_logger()
    n = len(root.handlers)
    app_logging.get_logger("a"); app_logging.get_logger()      # repeated calls
    assert len(root.handlers) == n and n >= 1                  # no duplicate handlers


def test_logger_emits_records():
    lg = app_logging.get_logger("emit_test")
    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    lg.addHandler(h)
    try:
        lg.info("hello-42")
    finally:
        lg.removeHandler(h)
    out = buf.getvalue()
    assert "hello-42" in out


def test_add_sink_receives_messages():
    buf = io.StringIO()
    sink = logging.StreamHandler(buf)
    app_logging.add_sink(sink)
    try:
        app_logging.get_logger("sink_test").warning("through-the-sink")
    finally:
        app_logging.get_logger().removeHandler(sink)
    assert "through-the-sink" in buf.getvalue()


# --- level override (2026-07-10) ------------------------------------------------------------------
#
# Grading a diagnostic `debug` SUPPRESSES it: the stdout handler is the only sink and the root level
# is INFO. When the 57 bare `print`s on the GUI app path became logger calls, 37 of them were graded
# cosmetic -> `debug`, so messages that previously ALWAYS reached logs/app_log.txt now reach it only
# on request. That is the point of levels, but it silently removes information, so there has to be a
# way back. These tests pin it.

def test_default_level_is_info():
    import logging
    from raman.core import app_logging
    assert app_logging._configured_level() == logging.INFO


def test_env_var_lowers_the_level_so_cosmetic_diagnostics_come_back(monkeypatch):
    import logging
    from raman.core import app_logging
    monkeypatch.setenv("RAMAN_LOG_LEVEL", "DEBUG")
    assert app_logging._configured_level() == logging.DEBUG


def test_env_var_can_also_raise_the_level(monkeypatch):
    import logging
    from raman.core import app_logging
    monkeypatch.setenv("RAMAN_LOG_LEVEL", "warning")        # case-insensitive
    assert app_logging._configured_level() == logging.WARNING


def test_an_unparseable_level_falls_back_to_info_instead_of_crashing(monkeypatch):
    """`logging.getLevelName` returns the STRING 'Level nonsense' for an unknown name, and passing a
    string to `setLevel` raises. A typo in an env var must never stop the microscope app from starting."""
    import logging
    from raman.core import app_logging
    monkeypatch.setenv("RAMAN_LOG_LEVEL", "nonsense")
    assert app_logging._configured_level() == logging.INFO


def test_empty_env_var_is_treated_as_unset(monkeypatch):
    import logging
    from raman.core import app_logging
    monkeypatch.setenv("RAMAN_LOG_LEVEL", "   ")
    assert app_logging._configured_level() == logging.INFO
