"""The runner on small commands of its own: what its page says and how it exits. Its one job that can go wrong silently is reading clean over something
that is not. The real run takes the better part of an hour, under ``python -m raman.app.zoom_eval.run_delivery 1``."""
import json
import os

import pytest

from raman.app.zoom_eval import checks, mutate, report, run_delivery
from raman.app.zoom_eval.run_delivery import Stage

_EXITS = {"passes": "pass", "fails": "raise SystemExit(1)", "no file": "raise SystemExit(2)", "hangs": "import time; time.sleep(30)"}


def _stage(name, how="passes", **kw):
    return Stage(name, name.lower().replace(" ", "_"), command=("-c", _EXITS[how]), judge=run_delivery._from_code, **kw)


def _page(rep):
    with open(rep.write(), encoding="utf-8") as fh:
        return fh.read()


@pytest.fixture
def run(tmp_path):
    """No real run touches the real recovery folder's reader here: an empty home, or one a test fills."""
    def deliver(selftests, stages, **kw):
        kw.setdefault("home", str(tmp_path / "home"))
        kw.setdefault("not_built", ())
        return run_delivery.deliver("A Run", selftests, stages, str(tmp_path / "out"), **kw)
    return deliver


def test_a_clean_run_exits_0_and_its_page_says_what_it_cannot_say(run):
    rep = run([_stage("Self", "passes")], [_stage("Harness", "passes", needs=("Self",))])
    page = _page(rep)
    assert rep.exit_code() == 0 and "Overall: PASS" in page
    assert page.index("Stops At The Raster") < page.index("## Lines") and "Real Screen" in page.split("## Lines")[0]
    assert "How A Drag Feels" in page and "| Harness |" in page.split("## Time Each Took")[1]


def test_a_failed_harness_fails_the_run(run):
    rep = run([], [_stage("Harness", "fails")])
    assert rep.exit_code() == 1 and "**FAIL** Harness" in _page(rep)


def test_a_missing_file_is_not_run_and_exits_2(run):
    rep = run([], [_stage("One", "passes"), _stage("Harness", "no file")])
    assert rep.exit_code() == 2 and "**NOT RUN** Harness: not run" in _page(rep)


def test_a_stage_that_does_not_end_fails(run):
    rep = run([], [_stage("Harness", "hangs", timeout_s=0.3)])
    assert rep.exit_code() == 1 and "Did Not End" in _page(rep)


def test_a_failed_self_test_never_reads_pass_on_what_hangs_on_it(run):
    rep = run([_stage("Self", "fails")], [_stage("Harness", "passes", needs=("Self",))])
    page = _page(rep)
    assert rep.exit_code() == 1 and "**FAIL (self-test)** Harness" in page and "**PASS** Harness" not in page


def _matrix(tmp_path, results):
    """A stand-in for the matrix's own stage: what its rows came to."""
    rows = [{"name": f"Row {i}", "harness": "truth_check", "args": [], "clean": "PASS", "result": result, "why": "", "reached": True}
            for i, result in enumerate(results)]

    def judge(_out, _code, _log):
        return run_delivery.checks.said(mutate.exit_code(rows) and report.FAIL or report.PASS, [], {}, rows=rows)
    return Stage("Matrix", "matrix", command=("-c", "pass"), judge=judge)


@pytest.mark.parametrize("results, line", [([mutate.KILLED, mutate.KILLED], "**PASS** Truth"), ([mutate.KILLED, mutate.SURVIVED], "**FAIL (self-test)** Truth")])
def test_a_harness_is_trusted_only_if_its_rows_in_the_matrix_turned_it_red(run, tmp_path, results, line):
    rep = run([_matrix(tmp_path, results)], [_stage("Truth", "passes", seeded=("truth_check",))])
    page = _page(rep)
    assert line in page and "| Row 0 |" in page.split("## Seeded Defects")[1]


def test_what_is_not_built_yet_says_so_is_no_pass_and_is_no_failure(run):
    def judge(_out, _code, _log):
        return checks.said(report.PASS, not_built=[{"source": "measured", "reason": "Saved Wells Arrive With Delivery 3"}])
    rep = run([], [Stage("Scale", "scale", command=("-c", "pass"), judge=judge)], not_built=(("Channels", "The Channels Layout Arrives With Delivery 2"),))
    page = _page(rep)
    assert rep.exit_code() == 0 and "not built yet and not counted as passed" in page
    assert "**NOT RUN, NOT BUILT YET** Scale: measured: not run" in page and "No File Is Missing" in page and "Saved Wells Arrive With Delivery 3" in page
    assert "**NOT RUN, NOT BUILT YET** Channels: not run" in page


def test_what_is_in_the_real_recovery_folder_is_a_line_for_herb_and_not_a_pass(run, tmp_path):
    folder = tmp_path / "home" / ".raman_cell_explorer" / "zoom_recovery"
    folder.mkdir(parents=True)
    copy = {"state": {"wells": [{"label": "B1", "channels": [{"file": {"path": r"C:\Temp\a.tif"}}]}]}}
    (folder / "zoom_recovery_20261104_043152365_7540.zoomfigure.json").write_text(json.dumps(copy), encoding="ascii")
    rep = run([], [_stage("Harness", "passes")])
    page = _page(rep)
    assert rep.exit_code() == 0 and "zoom_recovery_20261104_043152365_7540" in page.split("## For Herb")[1]
    assert "Yours To Delete" in page.split("## Lines")[0] and "PASS" not in next(line for line in page.splitlines() if "Yours To Delete" in line)
    assert (folder / "zoom_recovery_20261104_043152365_7540.zoomfigure.json").exists()


def _says(name, words):
    return Stage(name, name.lower(), command=("-c", f"print({words!r})"), judge=run_delivery._from_code)


def test_a_process_that_crashed_along_the_way_fails_the_run_though_its_line_passed(run):
    rep = run([], [_says("Harness", "Windows fatal exception: access violation")])
    page = _page(rep)
    assert rep.exit_code() == 1 and "**PASS** Harness" in page and "**FAIL** No Process Crashed On The Way" in page
    assert "A Process Crashed" in page.split("## For Herb")[1]


def test_what_windows_reports_and_nothing_died_of_is_no_crash(run):
    rep = run([], [_says("Harness", "Windows fatal exception: code 0xe06d7363")])
    assert rep.exit_code() == 0 and "**PASS** No Process Crashed On The Way" in _page(rep)


def test_a_stage_skipped_by_hand_reads_not_run_and_a_part_cannot_pass_for_the_whole(run):
    rep = run([], [_stage("One", "passes"), _stage("Two", "fails")], skip=("Two",))
    assert rep.exit_code() == 2 and "**NOT RUN** Two" in _page(rep)


def test_the_page_is_written_as_it_goes_so_a_stop_leaves_what_was_done(run, tmp_path, monkeypatch):
    real = run_delivery._run_stage

    def stops_at_the_second(stage, root):
        if stage.name == "Two":
            raise KeyboardInterrupt
        return real(stage, root)
    monkeypatch.setattr(run_delivery, "_run_stage", stops_at_the_second)
    with pytest.raises(KeyboardInterrupt):
        run([], [_stage("One", "passes"), _stage("Two", "passes")])
    assert "**PASS** One" in (tmp_path / "out" / "report.md").read_text(encoding="utf-8")


def _native(tmp_path, **more):
    held = {"walk": {"rows": 5, "nothing": [], "problems": [], "dead_items": []}, "arrow_walk": {"buttons": 3, "dropped": []}, "dialogs": [], "tripwire": [],
            "audit_1707x1067": {"problems": [], "pinned": {"btn_export_tiff": {"below_fold": False, "reachable": True}}}, **more}
    (tmp_path / "native.json").write_text(json.dumps(held), encoding="ascii")
    return run_delivery.judge_native(str(tmp_path), 0, str(tmp_path / "no.log"))


@pytest.mark.parametrize("more, says", [
    ({"walk": {"rows": 5, "nothing": [], "problems": [["btn_x", ["Slot Raised: boom"]]], "dead_items": []}}, "Slot Raised"),
    ({"walk": {"rows": 5, "nothing": ["btn_dead"], "problems": [], "dead_items": []}}, "btn_dead Did Nothing"),
    ({"walk": {"rows": 5, "nothing": [], "problems": [], "dead_items": [["cmb_x", ["Two"]]]}}, "cmb_x"),
    ({"arrow_walk": {"buttons": 3, "dropped": ["btn_y"]}}, "btn_y"),
    ({"audit_1366x768": {"problems": [["btn_z", ["clipped"]]], "pinned": {}}}, "btn_z"),
    ({"nine_1366x768": {"problems": [], "pinned": {"btn_export_tiff": {"below_fold": True, "reachable": True}}}}, "Below The Fold"),
    ({"dialogs": ["a picker"]}, "Dialog"), ({"tripwire": ["settings.yaml"]}, "Touched"), ({"walk": {}}, "Did Not Walk"),
])
def test_the_census_probe_exits_0_whatever_it_found_so_its_line_reads_what_it_wrote(tmp_path, more, says):
    found = _native(tmp_path, **more)
    assert found["status"] == report.FAIL and any(says in line for line in found["why"]), found


def test_what_the_census_is_allowed_to_leave_unchanged_is_no_failure(tmp_path):
    found = _native(tmp_path, walk={"rows": 5, "nothing": ["btn_hold_to_hide"], "problems": [], "dead_items": [["cmb_export_row", ["B1"]]]})
    assert found["status"] == report.PASS, found


def test_the_bench_exits_0_whatever_it_read(tmp_path):
    good = {"input_to_painted": {"median": 11, "p95": 12}, "errors": [], "cursor_moved": False}
    runs = [{"scenario": f"{name} 1", **good} for name in ("box drag", "contrast drag", "drag during cold read")]
    held = {"calibration": {"ok": True}, "runs": runs, "touched": []}
    (tmp_path / "bench_runs.json").write_text(json.dumps(held), encoding="ascii")
    assert run_delivery.judge_bench(str(tmp_path), 0, "")["status"] == report.PASS
    runs[0]["input_to_painted"]["median"] = 25
    (tmp_path / "bench_runs.json").write_text(json.dumps(held), encoding="ascii")
    assert run_delivery.judge_bench(str(tmp_path), 0, "")["status"] == report.FAIL


@pytest.mark.parametrize("read, status", [("COLD", report.PASS), ("MIXED", report.PASS), ("WARM", report.FAIL)])
def test_an_export_audit_reads_a_first_read_that_was_warm_as_no_cold_read(tmp_path, read, status):
    facts = {"record_id": "a", "compression": "LZW", "bits": 8, "samples": 3, "extra_samples": 0, "dpi": 600, "icc": "sRGB", "description_ascii": True}
    job = {"peak_mb": 700, "result": {"audit": facts, "napari_imported": False, "export_s": 1.0, "read": read}}
    (tmp_path / "jobs.json").write_text(json.dumps({"tiff cold": job}), encoding="ascii")
    log = tmp_path / "run.log"
    log.write_text('tiff against png: {"same": true}\n', encoding="utf-8")
    assert run_delivery.judge_export(str(tmp_path), 0, str(log))["status"] == status


def test_a_harness_that_left_nothing_fails_and_never_reads_clean(tmp_path):
    for judge in (run_delivery.judge_native, run_delivery.judge_bench, run_delivery.judge_export, run_delivery.judge_html, run_delivery.judge_close,
                  run_delivery.judge_held, run_delivery.judge_replay, run_delivery.judge_matrix, run_delivery.judge_parity, run_delivery.judge_chrome):
        assert judge(str(tmp_path), 0, str(tmp_path / "no.log"))["status"] == report.FAIL, judge


@pytest.mark.parametrize("stage", run_delivery.SELFTESTS + run_delivery.STAGES, ids=lambda stage: stage.name)
def test_each_stage_names_what_is_there(stage):
    if stage.check:
        assert callable(getattr(checks, stage.check))
    else:
        path = stage.command[0]
        assert (run_delivery._TREE / path).is_file() if path.endswith(".py") else stage.command[0] == "-m"
        assert stage.judge is not None
    selftests = {s.name for s in run_delivery.SELFTESTS}
    assert set(stage.needs) <= selftests
    assert not set(stage.seeded) - {defect.harness.rpartition(":")[2] for defect in mutate.TABLE}


def test_a_delivery_not_built_is_refused():
    with pytest.raises(SystemExit):
        run_delivery.main(["2", "--out", os.devnull])


def test_the_table_of_what_runs_covers_what_the_design_lists_for_this_delivery():
    words = " ".join(stage.name for stage in run_delivery.SELFTESTS + run_delivery.STAGES)
    for harness in ("Rig", "Placement", "Census", "Truth", "Port Differential", "Pointer Replay", "Export", "Side-By-Side", "Bench", "Sharpness", "Sheets", "Scale", "Flow",
                    "Close", "Parity", "Seeded Defects"):
        assert harness in words, harness
