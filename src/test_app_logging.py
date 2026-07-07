"""Tests for app_logging.py — the shared app logger (roadmap milestone E10)."""
import io
import logging

import app_logging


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
