"""The report a step's evaluation leaves. Its one job that can go wrong silently: saying PASS when it should not."""
import json
import os

import numpy as np
import pytest

from raman.app.zoom_eval import report


def _read(rep):
    with open(rep.write(), encoding="utf-8") as fh:
        return fh.read()


def test_the_real_recovery_folder_is_listed_for_herb_and_nothing_there_says_nothing(tmp_path):
    home = tmp_path / "home"
    rep = report.Report("step", str(tmp_path))
    assert rep.real_recovery_left(home=str(home)) == 0
    folder = home / ".raman_cell_explorer" / "zoom_recovery"
    folder.mkdir(parents=True)
    assert rep.real_recovery_left(home=str(home)) == 0 and "For Herb" not in _read(rep)
    copy = {"state": {"wells": [{"label": "B1", "channels": [{"file": {"path": r"C:\Temp\tmp1\P5_B1_DIC.tif"}}, {"file": {"path": r"C:\Temp\tmp1\P5_B1_H.tif"}}]}]}}
    (folder / "zoom_recovery_20261104_043152365_7540.zoomfigure.json").write_text(json.dumps(copy), encoding="ascii")
    (folder / "not_a_figure.json").write_text("[]", encoding="ascii")
    assert rep.real_recovery_left(home=str(home)) == 2
    page = _read(rep)
    assert "## For Herb" in page and "zoom_recovery_20261104_043152365_7540" in page and r"B1: C:\Temp\tmp1\P5_B1_DIC.tif" in page and "not_a_figure" in page


def test_the_real_recovery_check_looks_at_the_real_folder_whatever_the_environment_says(tmp_path, monkeypatch):
    monkeypatch.setenv("RAMAN_ZOOM_RECOVERY_DIR", str(tmp_path / "elsewhere"))
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "zoom_recovery_x.json").write_text("{}", encoding="ascii")
    assert report.real_recovery_files(home=str(tmp_path)) == []


def test_report_never_passes_a_failed_selftest(tmp_path):
    rep = report.Report("step", str(tmp_path))
    rep.add("bench", "PASS", selftest=False)
    assert "FAIL (self-test)" in open(rep.write()).read()


@pytest.mark.parametrize("status", ["PASS", "FAIL", "NOT RUN"])
def test_a_failed_selftest_leaves_no_pass_anywhere_on_the_page(tmp_path, status):
    rep = report.Report("step", str(tmp_path))
    rep.add("bench", status, selftest=False)
    text = _read(rep)
    assert "FAIL (self-test)" in text and "PASS" not in text


def test_add_says_what_the_line_became(tmp_path):
    rep = report.Report("step", str(tmp_path))
    assert rep.add("bench", "PASS", selftest=False) == "FAIL (self-test)"
    assert rep.add("audit", "PASS", selftest=True) == "PASS"


def test_a_numpy_false_is_a_failed_selftest(tmp_path):
    """A harness's own check is often a numpy bool, and ``np.False_ is False`` is not true."""
    rep = report.Report("step", str(tmp_path))
    assert rep.add("bench", "PASS", selftest=np.False_) == "FAIL (self-test)"
    assert rep.add("audit", "PASS", selftest=np.True_) == "PASS"


@pytest.mark.parametrize("selftest", [{"ok": False}, {"ok": True}, {}, "failed", "", [False], 2],
                         ids=["dict_failed", "dict_passed", "dict_empty", "text", "no_text", "list", "number"])
def test_a_selftest_that_is_not_a_bool_is_refused(tmp_path, selftest):
    """``bench.calibrate`` gives a dict with ``ok``, and any dict with something in it is true, so handing it over whole
    read PASS on a failed self-test. The caller passes ``result["ok"]``, and nothing is left on the page."""
    rep = report.Report("step", str(tmp_path))
    with pytest.raises(TypeError, match="selftest"):
        rep.add("bench", "PASS", selftest=selftest)
    assert "bench" not in _read(rep)


def test_an_array_selftest_is_refused_too(tmp_path):
    """Not a TypeError, since numpy raises first on the comparison, but no line and no PASS all the same."""
    rep = report.Report("step", str(tmp_path))
    with pytest.raises(ValueError, match="truth value"):
        rep.add("bench", "PASS", selftest=np.array([True, False]))
    assert "bench" not in _read(rep)


def test_a_passed_or_absent_selftest_changes_nothing_about_the_status(tmp_path):
    rep = report.Report("step", str(tmp_path))
    rep.add("one", "PASS", selftest=True)
    rep.add("two", "PASS")
    rep.add("three", "FAIL", selftest=True)
    text = _read(rep)
    assert "**PASS** one" in text and "**PASS** two" in text and "**FAIL** three" in text
    assert "self-test passed" in text and "no self-test" in text


def test_an_unknown_status_is_refused(tmp_path):
    """"pass" or "OK" would otherwise be a line the overall verdict cannot count."""
    rep = report.Report("step", str(tmp_path))
    for status in ("OK", "pass", ""):
        with pytest.raises(ValueError, match="status"):
            rep.add("bench", status)


def test_each_line_says_measured_or_not_run(tmp_path):
    rep = report.Report("step", str(tmp_path))
    rep.add("bench", "PASS")
    rep.add("audit", "FAIL")
    rep.add("sheets", "NOT RUN", numbers={"reason": "E: is not connected"})
    lines = _read(rep).splitlines()
    assert "measured" in next(line for line in lines if "bench" in line)
    assert "measured" in next(line for line in lines if "audit" in line)
    sheets = next(line for line in lines if "sheets" in line)
    assert "not run" in sheets and "measured" not in sheets
    assert any("E: is not connected" in line for line in lines)


@pytest.mark.parametrize("statuses, verdict", [
    (["PASS", "PASS"], "Overall: PASS"),
    (["PASS", "NOT RUN"], "Overall: NOT RUN"),
    (["NOT RUN", "FAIL"], "Overall: FAIL"),
    ([], "Overall: NOTHING RUN"),
])
def test_the_verdict_is_the_worst_line(tmp_path, statuses, verdict):
    """A step where something could not run did not pass, and an empty report is not a clean one."""
    rep = report.Report("step", str(tmp_path))
    for i, status in enumerate(statuses):
        rep.add(f"line {i}", status)
    assert verdict in _read(rep)


def test_a_failed_selftest_fails_the_verdict(tmp_path):
    rep = report.Report("step", str(tmp_path))
    rep.add("good", "PASS", selftest=True)
    rep.add("bad", "PASS", selftest=False)
    assert "Overall: FAIL" in _read(rep)


def test_numbers_and_pictures_are_on_the_line(tmp_path):
    (tmp_path / "a b & c.png").write_bytes(b"png")
    rep = report.Report("step", str(tmp_path))
    rep.add("bench", "PASS", numbers={"p95_ms": 17.3, "paints": 200}, pictures=[str(tmp_path / "a b & c.png")])
    text = _read(rep)
    assert "p95_ms=17.3" in text and "paints=200" in text
    assert "<a b & c.png>" in text                # relative, and it survives a Markdown reader


def test_a_picture_that_is_not_there_says_so(tmp_path):
    rep = report.Report("step", str(tmp_path))
    rep.add("bench", "PASS", pictures=[str(tmp_path / "gone.png")])
    assert "gone.png" in _read(rep) and "missing" in _read(rep)


def test_a_picture_on_another_drive_keeps_its_full_path(tmp_path, monkeypatch):
    """os.path.relpath raises across Windows drives, as from a report on C: to a picture on E:."""
    def _across_drives(*_a, **_k):
        raise ValueError("path is on mount 'E:', start on mount 'C:'")
    monkeypatch.setattr(os.path, "relpath", _across_drives)
    rep = report.Report("step", str(tmp_path))
    rep.add("sheet", "PASS", pictures=["E:/11_2_26 Date/sheet.png"])
    assert "<E:/11_2_26 Date/sheet.png>" in _read(rep)


def test_herb_items_have_their_own_section(tmp_path):
    rep = report.Report("step", str(tmp_path))
    rep.add("bench", "PASS")
    rep.herb("Does dragging feel right on the real display?")
    text = _read(rep)
    assert text.index("## For Herb") > text.index("bench")
    assert "- Does dragging feel right on the real display?" in text


def test_no_herb_section_when_there_is_nothing_for_him(tmp_path):
    rep = report.Report("step", str(tmp_path))
    rep.add("bench", "PASS")
    assert "For Herb" not in _read(rep)


def test_a_stain_name_outside_ascii_and_a_new_folder(tmp_path):
    rep = report.Report("step \u03b1", str(tmp_path / "a b & c" / "run"))
    rep.add("Hoechst \u00b5 \u03b1", "PASS", numbers={"stain": "Live/Dead \u03b1"})
    text = _read(rep)
    assert "Hoechst \u00b5 \u03b1" in text and "Live/Dead \u03b1" in text


def test_write_returns_report_md_beside_the_pictures(tmp_path):
    assert report.Report("step", str(tmp_path)).write() == os.path.join(str(tmp_path), "report.md")


def test_what_is_not_built_yet_is_not_a_pass_and_not_a_failure(tmp_path):
    rep = report.Report("step", str(tmp_path))
    rep.add("sheets", report.PASS)
    rep.add("Measured", report.NOT_BUILT, numbers={"why": "Saved Wells Arrive With Delivery 3"})
    page = _read(rep)
    assert "Overall: PASS (0 failed, 0 not run, 1 passed, 1 not built yet and not counted as passed)" in page
    assert "**NOT RUN, NOT BUILT YET** Measured: not run" in page and "Saved Wells Arrive With Delivery 3" in page
    assert rep.exit_code() == 0


def test_nothing_but_what_is_not_built_is_no_pass(tmp_path):
    rep = report.Report("step", str(tmp_path))
    rep.add("Measured", report.NOT_BUILT)
    assert "Overall: NOTHING RUN" in _read(rep) and rep.exit_code() == 1


@pytest.mark.parametrize("statuses, code", [(["PASS"], 0), (["PASS", "NOT RUN"], 2), (["NOT RUN", "FAIL"], 1), ([], 1)])
def test_the_exit_code_is_the_verdict(tmp_path, statuses, code):
    rep = report.Report("step", str(tmp_path))
    for i, status in enumerate(statuses):
        rep.add(f"line {i}", status)
    assert rep.exit_code() == code


def test_a_failed_selftest_fails_the_exit_code(tmp_path):
    rep = report.Report("step", str(tmp_path))
    rep.add("bad", report.PASS, selftest=False)
    assert rep.exit_code() == 1


def test_what_goes_at_the_top_comes_before_the_lines_and_a_section_after_them(tmp_path):
    rep = report.Report("step", str(tmp_path))
    rep.add("bench", report.PASS)
    rep.above_the_lines("Every Number Here Stops At The Raster.")
    rep.section("Seeded Defects", ["| a | b |"])
    rep.herb("Look at it.")
    page = _read(rep)
    assert page.index("Stops At The Raster") < page.index("## Lines") < page.index("## Seeded Defects") < page.index("## For Herb")
    assert "| a | b |" in page
