"""The checks that take no window or real file, and what the rest do with a file that is not there. Each one's power to go red on a real defect is the matrix's
(``python -m raman.app.zoom_eval.mutate``), which takes minutes. Here, that a clean case reads clean, a seeded one does not, and nothing missing reads as a pass."""
from types import SimpleNamespace

import pytest

from raman.app import gui_flows
from raman.app.zoom_eval import checks
from raman.session import zoom_geometry as zg


def test_said_holds_one_reason_or_many_and_a_picture_by_any_path(tmp_path):
    assert checks.said(checks.FAIL, "one")["why"] == ["one"] and checks.said(checks.FAIL, ["a", "b"])["why"] == ["a", "b"] and checks.said(checks.PASS, "")["why"] == []
    assert checks.said(checks.PASS, pictures=[tmp_path / "a.png"])["pictures"] == [str(tmp_path / "a.png")]


@pytest.mark.parametrize("selftest", [checks.imgdiff_selftest, checks.register_selftest, checks.truth_selftest])
def test_a_harness_can_tell_what_it_exists_to_tell(selftest, tmp_path):
    found = selftest(str(tmp_path))
    assert found["status"] == checks.PASS, found


def test_the_port_differential_reads_clean_and_reads_builtin_round_as_the_real_tool_does_not(tmp_path, monkeypatch):
    assert checks.golden_check(str(tmp_path))["status"] == checks.PASS
    monkeypatch.setattr(zg, "js_round", round)
    found = checks.golden_check(str(tmp_path))
    assert found["status"] == checks.FAIL and any("js_round" in line for line in found["why"]) and found["numbers"]["differing"] > 0


def test_the_sharpness_check_on_a_missing_pair_is_not_run(tmp_path, monkeypatch):
    monkeypatch.setattr(gui_flows, "DEFAULT_B1_DIC", str(tmp_path / "gone.tif"))
    found = checks.sharpness_check(str(tmp_path))
    assert found["status"] == checks.NOT_RUN and "gone.tif" in found["why"][0]


def test_the_close_on_a_missing_pair_is_not_run(tmp_path, monkeypatch):
    gone = str(tmp_path / "gone.tif")
    monkeypatch.setattr(checks, "_close_probe", lambda: SimpleNamespace(DIC_PATH=gone, STAIN_PATH=gone))
    assert checks.close_check(str(tmp_path), "typed_then_floppy")["status"] == checks.NOT_RUN


def test_the_close_probe_is_where_the_check_looks():
    probe = checks._close_probe()
    assert {"check_moved_dont_save", "typed_then_floppy"} <= set(probe._CASES)
