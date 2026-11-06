"""replace_retrying: refusals simulated, so the budget is exact. The real collision, a reader on a thread against real
saves, is ``test_a_save_landing_during_reads_succeeds`` in ``raman/imaging/test_zoom_align.py``."""
import os

import pytest

from raman.core.safe_replace import replace_retrying


@pytest.fixture
def files(tmp_path):
    src, dst = tmp_path / "new", tmp_path / "old"
    src.write_text("new")
    dst.write_text("old")
    return src, dst


def _refusing(monkeypatch, *, times=None):
    """``os.replace`` refused, for ``times`` calls or for good. Returns the list of calls so far."""
    real, calls = os.replace, []

    def refuse(a, b):
        calls.append(a)
        if times is None or len(calls) <= times:
            raise PermissionError(5, "Access is denied", str(a))
        return real(a, b)

    monkeypatch.setattr(os, "replace", refuse)
    return calls


def test_a_refusal_that_passes_is_waited_out(files, monkeypatch):
    src, dst = files
    calls = _refusing(monkeypatch, times=2)
    replace_retrying(src, dst, wait=0.001)
    assert len(calls) == 3 and dst.read_text() == "new" and not src.exists()


def test_a_refusal_that_lasts_is_raised_with_both_files_as_they_were(files, monkeypatch):
    src, dst = files
    calls = _refusing(monkeypatch)
    with pytest.raises(PermissionError):
        replace_retrying(src, dst, budget_s=0.02, wait=0.001)
    assert len(calls) > 1 and src.read_text() == "new" and dst.read_text() == "old"


def test_any_other_error_is_raised_at_once(tmp_path, monkeypatch):
    calls = []

    def missing(a, b):
        calls.append(a)
        raise FileNotFoundError(2, "gone", str(a))

    monkeypatch.setattr(os, "replace", missing)
    with pytest.raises(FileNotFoundError):
        replace_retrying(tmp_path / "gone", tmp_path / "old", budget_s=0.02, wait=0.001)
    assert len(calls) == 1
