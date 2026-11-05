"""The checks that take no window or real file, and what the rest do with a file that is not there. Each one's power to go red on a real defect is the matrix's
(``python -m raman.app.zoom_eval.mutate``), which takes minutes. Here, that a clean case reads clean, a seeded one does not, and nothing missing reads as a pass."""
from types import SimpleNamespace

import pytest

from raman.app import gui_flows
from raman.app.zoom_eval import checks
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_project as zp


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


def test_the_close_judges_its_copies_as_the_next_launch_would(tmp_path, monkeypatch):
    """The check boots the app in this process, so its recovery copies carry this pid and a time after this run began, and ``recovery_offer`` takes
    them for this run's own. The judge has to read them as the next launch does, or Close Without Saving reads as never offered on a clean run,
    and a defect that writes no copy reads the same as a clean one. The probe's own parent judges after each child's exit, and is not in this."""
    monkeypatch.setenv(zp.RECOVERY_ENV, str(tmp_path / "recovery"))
    monkeypatch.setattr(zp, "_RUN_STARTED_NS", zp._RUN_STARTED_NS)
    here = tmp_path / "here.tif"
    here.write_bytes(b"")
    offered = []

    def child(_case, _out):
        zp.write_recovery(zm.new_figure())
        return 0

    def judge(_case, _out, _facts, _code, _exit_s):
        offered.append(zp.recovery_offer())
        return {"checks": {"offered next launch": offered[-1] is not None}}

    probe = SimpleNamespace(DIC_PATH=str(here), STAIN_PATH=str(here), _child=child, _read_facts=lambda _out: [], _of=lambda _facts, _kind: [],
                            _first=lambda _facts, _kind: None, _judge=judge)
    monkeypatch.setattr(checks, "_close_probe", lambda: probe)
    found = checks.close_check(str(tmp_path), "answered_dont_save")
    assert found["status"] == checks.PASS and offered[0] and offered[0].startswith(str(tmp_path / "recovery")), found
    assert zp.recovery_offer() is None          # and this run's copies are its own again once the judge is done
