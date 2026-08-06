"""Tests for cellpose-3 sidecar discovery (no cellpose required)."""
from __future__ import annotations

import os
import sys

from raman.imaging import cellpose3_env as cp3


def test_default_env_dir_is_project_relative():
    d = cp3.default_env_dir()
    assert os.path.basename(d) == cp3.ENV_DIRNAME
    # Resolves to the project root (which contains the src/ tree this module lives in).
    assert os.path.isdir(os.path.join(os.path.dirname(d), "src"))


def test_env_override_is_used_when_the_file_exists(monkeypatch, tmp_path):
    fake = tmp_path / "python.exe"
    fake.write_text("#!/bin/true\n")
    monkeypatch.setenv("RAMAN_CELLPOSE3_PYTHON", str(fake))
    assert cp3.cellpose3_python() == str(fake)


def test_env_override_that_does_not_exist_resolves_to_none(monkeypatch):
    monkeypatch.setenv("RAMAN_CELLPOSE3_PYTHON", str(os.path.join(os.sep, "no", "such", "python")))
    assert cp3.cellpose3_python() is None


def test_default_location_is_found_when_present(monkeypatch, tmp_path):
    monkeypatch.delenv("RAMAN_CELLPOSE3_PYTHON", raising=False)
    py = cp3._venv_python(cp3.default_env_dir(tmp_path))
    os.makedirs(os.path.dirname(py))
    with open(py, "w") as fh:
        fh.write("x")
    assert cp3.cellpose3_python(tmp_path) == py


def test_no_sidecar_present_resolves_to_none(monkeypatch, tmp_path):
    monkeypatch.delenv("RAMAN_CELLPOSE3_PYTHON", raising=False)
    assert cp3.cellpose3_python(tmp_path) is None       # empty tmp dir → nothing there


def test_probe_reports_a_missing_interpreter_without_raising(tmp_path):
    r = cp3.probe(str(tmp_path / "does_not_exist.exe"))
    assert r["ok"] is False and r["error"]


def test_probe_rejects_this_interpreter_because_it_is_not_cellpose_3():
    """The app's own interpreter has cellpose 4 (or no cellpose); either way it is NOT a valid cyto3
    sidecar, and the probe's v3 guard (models.Cellpose must exist) must say so. This is what stops the
    sidecar being pointed at the app's env by mistake."""
    r = cp3.probe(sys.executable)
    assert r["ok"] is False
    assert r["error"]


def test_setup_hint_names_the_setup_command():
    assert "setup_cellpose3_env" in cp3.SETUP_HINT
    assert cp3.SETUP_COMMAND in cp3.SETUP_HINT
