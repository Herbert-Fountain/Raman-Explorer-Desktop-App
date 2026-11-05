"""The suite's fast exit on CI (``conftest.pytest_unconfigure``, 2026-10-29).

Every GitHub job sat 8-15 minutes after printing its summary while the interpreter shut down (PySide6's exit hook
deleting tens of thousands of leaked Qt widgets, then finalization of 5 M objects). On CI the process now ends at once
(``conftest._end_process_now``: ``TerminateProcess`` on Windows, ``os._exit`` elsewhere) as soon as pytest has
reported. These tests pin the three things that make that safe: the session's exit status is the process's exit status
(a failing suite still fails), it happens only on CI, and it only happens after pytest has finished reporting. The two
real runs go through the real exit of whichever OS runs them.
"""
import os
import subprocess
import sys

import pytest

import conftest

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Exited(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.status = status


class _Session:
    def __init__(self, exitstatus):
        self.exitstatus = exitstatus


@pytest.fixture
def fake_exit(monkeypatch):
    def _exit(status):
        raise _Exited(status)
    monkeypatch.setattr(conftest, "_end_process_now", _exit)
    monkeypatch.setattr(conftest, "_FINISHED_SESSION", [])


@pytest.mark.parametrize("status", [0, 1, 5])
def test_on_ci_the_process_exits_with_the_sessions_own_status(fake_exit, monkeypatch, status):
    monkeypatch.setattr(conftest, "_IN_CI", True)
    conftest.pytest_sessionfinish(_Session(status), status)
    with pytest.raises(_Exited) as caught:
        conftest.pytest_unconfigure(config=None)
    assert caught.value.status == status


def test_the_status_is_read_when_exiting_so_a_later_change_to_it_counts(fake_exit, monkeypatch):
    monkeypatch.setattr(conftest, "_IN_CI", True)
    session = _Session(0)
    conftest.pytest_sessionfinish(session, 0)
    session.exitstatus = 1
    with pytest.raises(_Exited) as caught:
        conftest.pytest_unconfigure(config=None)
    assert caught.value.status == 1


def test_off_ci_the_normal_exit_is_kept(fake_exit, monkeypatch):
    monkeypatch.setattr(conftest, "_IN_CI", False)
    conftest.pytest_sessionfinish(_Session(0), 0)
    conftest.pytest_unconfigure(config=None)          # returns: no _Exited


def test_without_a_finished_session_the_normal_exit_is_kept(fake_exit, monkeypatch):
    """A usage error or an interrupted start never reaches sessionfinish; pytest's own exit handles it."""
    monkeypatch.setattr(conftest, "_IN_CI", True)
    conftest.pytest_unconfigure(config=None)


def test_the_exit_runs_after_every_other_unconfigure_hook():
    assert conftest.pytest_unconfigure.pytest_impl.get("trylast") is True


def _run_pytest_selecting_nothing(ci):
    env = dict(os.environ)
    env.pop("CI", None)
    if ci:
        env["CI"] = "true"
    code = ("import atexit, sys, pytest\n"
            "atexit.register(lambda: print('ATEXIT RAN', flush=True))\n"
            "sys.exit(pytest.main(['-q', '-p', 'no:cacheprovider', 'src/test_ui_titlecase.py', "
            "'-k', 'no_test_has_this_name']))\n")
    return subprocess.run([sys.executable, "-c", code], cwd=_REPO, env=env, capture_output=True, text=True,
                          timeout=120)


def test_a_real_run_on_ci_reports_then_exits_with_its_status_and_skips_the_shutdown():
    """Selecting no test makes pytest exit 5, a non-zero status that must come through. The atexit hook in the parent
    stands for PySide's (the 3-minute one): on CI it must not run."""
    run = _run_pytest_selecting_nothing(ci=True)
    assert run.returncode == 5, run.stdout + run.stderr
    assert "deselected" in run.stdout, run.stdout
    assert "ATEXIT RAN" not in run.stdout


def test_a_real_run_off_ci_still_shuts_down_normally():
    run = _run_pytest_selecting_nothing(ci=False)
    assert run.returncode == 5, run.stdout + run.stderr
    assert "ATEXIT RAN" in run.stdout
