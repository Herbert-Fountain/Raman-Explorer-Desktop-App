"""run_delivery.py — at this delivery, what passed, what failed, and what should Herb look at? (design section 9.2, Evaluation runner)

    .venv\\Scripts\\python.exe -B -m raman.app.zoom_eval.run_delivery 1 --out %TEMP%\\raman_zoom_eval\\task23\\delivery1

Each self-test runs first, then every harness that applies, each in a process of its own, and ``report.md`` is written as it goes so that a stop leaves
what was done. A self-test here is a seeded stall, seeded defects, a 1 px shift, a seeded 5 px misalignment, or the matrix of seeded defects, whose rows say
that a harness can turn red. A line whose self-test failed never says PASS. A harness exiting 0 is not taken at its word where its exit does not hold what it
found (the census's, the bench's, the export's): those lines are judged from what it wrote.

The exit is 0 only when nothing failed and nothing was NOT RUN. A stage skipped by hand reads NOT RUN and exits 2, so a partial run cannot pass for a whole
one. What a later delivery brings, the scale audit's Measured and From File for one, is said in words as not built yet, and counts neither as a pass nor
against the run. Anything left in Herb's real recovery folder goes on a line for him, and it is his to delete. Never here.

**Every number this leaves comes from a hidden window and stops at the raster,** and the page says so at the top, with what only a person at a real screen
can check. A clean page is where looking starts: read its pictures. No Qt at import.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from raman.app import gui_env
from raman.app.zoom_eval import checks, mutate, report

PASS = report.PASS
FAIL = report.FAIL
NOT_RUN = report.NOT_RUN
_TREE = Path(__file__).resolve().parents[4]
_PROBES = "docs/zoom_figure/probes/harness"
_LONG_S = 2400
#: What ``faulthandler`` writes when a process dies. ``code 0x...`` is an exception Windows reports and something handled, which nothing died of.
_A_CRASH = re.compile(r"Windows fatal exception: (?!code)")
_CHECKS = "raman.app.zoom_eval.checks"
#: The bench's targets on the real panel, for GUI work and not feel (design section 10, Step 1).
_MEDIAN_MS, _P95_MS = 20, 50
_SVG_RMS_WITHIN = 15           # Levels over a whole figure shrunk, against the PNG. On P5 B1 Chrome's own shrink reads 7.5, and the same picture 1 CSS px over reads 27.
_HIDDEN_WORDS = ("**Every Number On This Page Comes From A Hidden Window And Stops At The Raster.** A hidden window presents nothing: no frame reached a "
                 "screen and no hand was on the mouse. So a time here is the GUI thread's work, a picture is what went in the buffer, and neither says how the tab "
                 "looks or feels. A clean page is where looking starts, and each line names its pictures to read.")
#: What only a person at a real screen can check (design section 9.4, and what the flow and the close say they could not try).
REAL_SCREEN_ONLY = ("How A Drag Feels On A Real Display: Every Time Here Stops At The Raster",
                    "Whether The Tab Looks Like The Tool You Love, Beyond The Numbers",
                    "Whether You Can Find Things, And Whether The Words Read Right: The Audit Proves A Control Can Be Reached, Not That Its Name Makes Sense",
                    "Orientation On P4 And P9, Square Against The 24 Oct Crop, And Hoechst Defaults On P4 A1 And P9 A2 (Saved Wells: Delivery 3)",
                    "Whether Screen Hiding Stain Matters On A Given Figure, And Whether A Hand-Aligned Stain Really Sits On The Nuclei",
                    "The True Keyence Pixel Size: Nothing Here Measures Or Assumes One",
                    "A Real File Dragged From Explorer, The USB Drive Pulled During A Read, A Real File Picker",
                    "Real Keyboard Focus, And Qt's Own Key Routing To Ctrl+S And The Arrows: A Hidden Window Is Never Active",
                    "A Real Windows Session Ending, And The Window On The Screen Itself",
                    "The Same Tab Under C:\\Python314, Which This Run Does Not Boot While Your App Is Open: See The Python Parity Line")


@dataclass(frozen=True)
class Stage:
    """One line of the report. ``check`` is a function of ``checks`` with ``args``, or ``command`` a command after ``python -B``, with ``{out}`` for its folder,
    judged by ``judge(out, code, log)``. ``needs`` names the self-test stages it is only trusted after, and ``seeded`` the harnesses whose rows in the
    matrix must have turned red."""
    name: str
    folder: str
    check: str = ""
    args: tuple = ()
    command: tuple = ()
    judge: object = None
    needs: tuple = ()
    seeded: tuple = ()
    timeout_s: int = _LONG_S


def _from_code(_out, code, log, *, pictures=()) -> dict:
    """What a harness whose exit holds its verdict said: 0 passes, 2 could not run, and the rest failed, with the end of its log."""
    if code in (0, 2):
        return checks.said(PASS if code == 0 else NOT_RUN, "" if code == 0 else _tail(log), pictures=pictures)
    return checks.said(FAIL, f"It Exited With {code}: {_tail(log)}", pictures=pictures)


def _tail(log, lines=6) -> str:
    try:
        with open(log, encoding="utf-8", errors="replace") as fh:
            return " / ".join(line.strip() for line in fh.readlines()[-lines:])
    except OSError:
        return "It Left No Log"


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _said_in_log(log, name):
    """The JSON of the line ``name: {...}`` that the export probe prints, or ``None``."""
    try:
        with open(log, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith(f"{name}: "):
                    return json.loads(line[len(name) + 2:])
    except (OSError, ValueError):
        pass
    return None


def _not_run_or_crash(out, code, log):
    """A verdict if the harness could not say anything else, otherwise ``None``."""
    if code == 2:
        return checks.said(NOT_RUN, _tail(log))
    if code != 0:
        return checks.said(FAIL, f"It Exited With {code}: {_tail(log)}")
    return None


def judge_native(out, code, log) -> dict:
    """``s20_census_native``'s own exit holds only its tripwire and its dialogs: what the census and each audit found is in ``native.json``."""
    from raman.app.zoom_eval.census import NO_CHANGE_ALLOWED
    early = _not_run_or_crash(out, code, log)
    if early:
        return early
    held = _read_json(os.path.join(out, "native.json"))
    if held is None:
        return checks.said(FAIL, "It Left No native.json")
    walk = held.get("walk") or {}
    problems = [f"{name}: {found}" for name, found in walk.get("problems", [])]
    problems += [f"{name} Did Nothing" for name in walk.get("nothing", []) if name not in NO_CHANGE_ALLOWED]
    problems += [f"{name}'s {items} Did Nothing" for name, items in walk.get("dead_items", []) if name not in NO_CHANGE_ALLOWED]
    problems += [f"{name} Dropped An Arrow" for name in (held.get("arrow_walk") or {}).get("dropped", [])]
    for key, audit in held.items():
        if key.startswith(("audit_", "nine_1", "nine_2")) and isinstance(audit, dict):
            problems += [f"{key}, {name}: {found}" for name, found in audit.get("problems", [])]
            problems += [f"{key}, {name} Is Below The Fold" for name, row in audit.get("pinned", {}).items() if row["below_fold"] or not row["reachable"]]
    problems += [f"A Dialog Tried To Open: {seen}" for seen in held.get("dialogs", [])]
    if held.get("tripwire"):
        problems.append(f"The Operator's Files Were Touched: {held['tripwire']}")
    if not walk:
        problems.append("The Census Did Not Walk")
    numbers = {"census_rows": walk.get("rows"), "allowed_to_change_nothing": sorted(set(walk.get("nothing", []))), "arrow_buttons": (held.get("arrow_walk") or {}).get("buttons"),
               "walk_s": held.get("walk_s"), "nine_wells": held.get("nine_wells"), "add_files_s": held.get("add_files_s")}
    pictures = [os.path.join(out, name) for name in ("census/sidebar_full.png", "b1.png", "overlay_1366x768.png", "overlay_1707x1067.png", "overlay_1920x1080.png",
                                                     "overlay_all_folds.png", "nine_1366x768.png")]
    return checks.said(FAIL if problems else PASS, problems[:20], numbers, pictures)


def judge_bench(out, code, log) -> dict:
    """The panel's bench writes a report of its own and exits 0 whatever it read."""
    early = _not_run_or_crash(out, code, log)
    if early:
        return early
    held = _read_json(os.path.join(out, "bench_runs.json"))
    if held is None:
        return checks.said(FAIL, "It Left No bench_runs.json")
    problems = [] if held["calibration"]["ok"] else [f"Its Calibration Said No: {held['calibration']}"]
    numbers = {}
    for scenario in ("box drag", "contrast drag", "drag during cold read"):
        chosen = [run for run in held["runs"] if run["scenario"].startswith(scenario)]
        medians, p95s = [run["input_to_painted"]["median"] for run in chosen], [run["input_to_painted"]["p95"] for run in chosen]
        numbers[f"{scenario}, median and p95 ms"] = (medians, p95s)
        if not chosen or None in medians or None in p95s or max(medians) >= _MEDIAN_MS or max(p95s) >= _P95_MS:
            problems.append(f"{scenario}: Medians {medians} And P95s {p95s} Against {_MEDIAN_MS} And {_P95_MS} ms")
        problems += [f"{run['scenario']}: {run['errors']}" for run in chosen if run["errors"]]
        problems += [f"{run['scenario']} Moved The Real Cursor" for run in chosen if run["cursor_moved"]]
    if held.get("touched"):
        problems.append(f"The Operator's Files Were Touched: {held['touched']}")
    pictures = [os.path.join(out, name) for name in ("settled.png", "after.png")] + sorted(glob.glob(os.path.join(out, "film_*", "film.png")))
    return checks.said(FAIL if problems else PASS, problems, numbers, pictures)


def judge_export(out, code, log) -> dict:
    """``s19_export b1`` prints what each file is, and exits 0 unless it fell over. What the design promises of a file is held here."""
    early = _not_run_or_crash(out, code, log)
    if early:
        return early
    jobs = _read_json(os.path.join(out, "jobs.json"))
    if jobs is None:
        return checks.said(FAIL, "It Left No jobs.json")
    problems = []
    for name, job in jobs.items():
        facts, result = job["result"]["audit"], job["result"]
        if not facts.get("record_id"):
            problems.append(f"{name}: No Record")
        if result["napari_imported"]:
            problems.append(f"{name}: napari Came In")
        if "tiff" in name and (facts["compression"], facts["bits"], facts["samples"], facts["extra_samples"], facts["dpi"], facts["icc"], facts["description_ascii"]) != ("LZW", 8, 3, 0, 600, "sRGB", True):
            problems.append(f"{name}: {facts}")
    # MIXED is what a real first read comes to, since an export reads some tiles twice and the second comes from the cache. WARM is certain, and is no first read.
    first = jobs.get("tiff cold", {}).get("result", {}).get("read")
    if first == "WARM":
        problems.append("The First Read Was Warm, So Its Time Is No Cold Read's")
    same = _said_in_log(log, "tiff against png")
    if not same or not same["same"]:
        problems.append(f"The TIFF And The PNG Are Not The Same Pixels: {same}")
    numbers = {f"{name}, export s, peak MB and read": (round(job["result"]["export_s"], 1), round(job["peak_mb"]), job["result"]["read"]) for name, job in jobs.items()}
    return checks.said(FAIL if problems else PASS, problems, numbers, [os.path.join(out, "P5_B1_to_read.png"), os.path.join(out, "label_up_close.png")])


def judge_html(out, code, log) -> dict:
    """The tab's export of the HTML's own example, against the PNG the HTML wrote. Away from text a panel may differ by 1 level, from rounding, in very few pixels."""
    early = _not_run_or_crash(out, code, log)
    if early:
        return early
    away = _said_in_log(log, "every panel, away from text")
    rows = _read_json(os.path.join(out, "by_panel.json"))
    problems = []
    if away is None or rows is None:
        problems.append("It Left No Numbers")
    else:
        if away["max"] > 1 or away["over_1_pct"] > 0:
            problems.append(f"Away From Text A Panel Differs By More Than 1 Level: {away}")
        problems += [f"{row['well']} Panel {row['panel']} Reads Shifted By {row['shift']}" for row in rows if tuple(row["shift"]) != (0, 0)]
    pictures = [os.path.join(out, name) for name in ("side_by_side.png", "difference.png", "label_A2_native_over_example.png", "bar_A2_native_over_example.png")]
    return checks.said(FAIL if problems else PASS, problems, {"every_panel_away_from_text": away}, pictures)


def judge_chrome(out, code, log) -> dict:
    early = _not_run_or_crash(out, code, log)
    if early:
        return early
    shown = _said_in_log(log, "screenshot against the PNG shrunk to the same size")
    problems = ["It Left No Numbers"] if shown is None else ([] if shown["rms"] <= _SVG_RMS_WITHIN else [f"Chrome's Picture Of The SVG Is {shown['rms']:.1f} RMS From The PNG"])
    return checks.said(FAIL if problems else PASS, problems, {"rms": None if shown is None else round(shown["rms"], 2)},
                       [os.path.join(out, "svg_in_chrome.png"), os.path.join(out, "chrome_diff", "side_by_side.png")])


def judge_close(out, code, log) -> dict:
    early = _not_run_or_crash(out, code, log)
    if early and code != 1:
        return early
    held = _read_json(os.path.join(out, "close.json"))
    if held is None:
        return checks.said(FAIL, f"It Left No close.json: {_tail(log)}")
    problems = [f"{case}: {failed}" for case, failed in held["failed"].items()]
    if held["tripwire_changes"]:
        problems.append(f"The Operator's Files Were Touched: {held['tripwire_changes']}")
    times = {row["case"]: row["x_to_main_returned_s"] for row in held["rows"]}
    return checks.said(FAIL if problems or code else PASS, problems, {"runs": len(held["rows"]), "exit_codes": sorted(set(map(str, held["exit_codes"].values()))),
                                                                      "x_to_main_returned_s": times})


def judge_held(out, code, log) -> dict:
    early = _not_run_or_crash(out, code, log)
    if early and code != 1:
        return early
    held = _read_json(os.path.join(out, "held.json"))
    if held is None:
        return checks.said(FAIL, f"It Left No held.json: {_tail(log)}")
    result = held.get("result", {})
    problems = [f"The Operator's Files Were Touched: {held['tripwire']}"] if held.get("tripwire") else []
    working_set = {key: value for key, value in result.items() if isinstance(value, float) and not key.endswith("_s")}
    return checks.said(FAIL if problems or code else PASS, problems, {"peak_mb": round(held.get("peak_mb", 0)), "read_s": result.get("read_s"), "working_set_mb": working_set})


def judge_replay(out, code, log) -> dict:
    early = _not_run_or_crash(out, code, log)
    held = _read_json(os.path.join(out, "pointer_replay.json"))
    if held is None or (early and code != 1):
        return early or checks.said(FAIL, "It Left No pointer_replay.json")
    differed = held["differed"]
    return checks.said(FAIL if differed else PASS, [f"{len(differed)} Gestures Differ From The Real Tool"] if differed else [], {"gestures": held["gestures"], "differed": len(differed)})


def judge_capture(out, code, log) -> dict:
    return _from_code(out, code, log, pictures=sorted(glob.glob(os.path.join(out, "zoom_figure_*.png"))))


def judge_morning(out, code, log) -> dict:
    return _from_code(out, code, log, pictures=[os.path.join(out, name) for name in ("before_drag.png", "after_drag.png")])


def judge_rig(out, code, log) -> dict:
    return _from_code(out, code, log, pictures=[os.path.join(out, "selftest.png")])


def judge_bench_selftest(out, code, log) -> dict:
    held = _read_json(os.path.join(out, "selftest.json")) or {}
    return checks.said(PASS if code == 0 and held.get("ok") else FAIL, "" if code == 0 else _tail(log), {"routes": held.get("routes"), "calibration": held.get("calibration")},
                       [os.path.join(out, "film.png")])


def judge_placement_selftest(out, code, log) -> dict:
    held = _read_json(os.path.join(out, "placement.json")) or {}
    return checks.said(PASS if code == 0 and held.get("ok") else FAIL, "" if code == 0 else _tail(log), {"caught": held.get("caught"), "clean_flags": held.get("clean_flags")},
                       [os.path.join(out, "form_hidden.png")])


def judge_matrix(out, code, log) -> dict:
    rows = _read_json(os.path.join(out, "mutations.json"))
    if rows is None:
        return checks.said(FAIL, f"It Left No mutations.json: {_tail(log)}")
    not_killed = [f"{row['name']}: {row['result']}: {row['why'][:200]}" for row in rows if row["result"] != mutate.KILLED]
    status = {0: PASS, 2: NOT_RUN}.get(mutate.exit_code(rows), FAIL)
    died = [row["name"] for row in rows if row.get("died_first")]
    return checks.said(status, not_killed, {"rows": len(rows), "killed": sum(row["result"] == mutate.KILLED for row in rows), "a_process_died_first_on": died}, rows=rows)


def judge_parity(out, code, log) -> dict:
    early = _not_run_or_crash(out, code, log)
    held = _read_json(os.path.join(out, "parity.json"))
    if held is None:
        return early or checks.said(FAIL, "It Left No parity.json")
    numbers = {"largest_pixel_difference": held.get("largest_pixel_difference"), "panels_differing": held.get("panels_differing"), "panels_compared": held.get("panels_compared"),
               "aligner_same": held.get("aligner_same"), "control_venv_twice_all_same": held.get("control_venv_twice_all_same"), "tests": held.get("tests_summary"),
               "versions_differing": held.get("versions_differing"), "flow": held.get("flow", {}).get("status"), "findings": held.get("findings", [])}
    herb = [f"{held['flow']['why']}"] if held.get("flow") else []
    if held.get("panels_differing"):
        herb.append(f"Your Interpreter Against This Build's: {held['panels_differing']} Of {held['panels_compared']} Real Panels Differ, By {held['largest_pixel_difference']} Level At Most, In parity.json "
                    "With Each Pixel Named. No Offset, Contrast, Histogram Or Hidden Share Differs.")
    return checks.said(FAIL if code == 1 else NOT_RUN if code == 2 else PASS, held.get("must_be_same_and_was_not", []), numbers, herb=herb)


def _probe(script, *args) -> tuple:
    return (f"{_PROBES}/{script}", *args, "--out", "{out}")


def _module(name, *args) -> tuple:
    return ("-m", name, *args, "--out", "{out}")


#: Each self-test, first of all. A harness's output is only trusted after its self-test passes.
SELFTESTS = (
    Stage("Rig", "selftest_rig", command=_module("raman.app.zoom_eval.rig", "--selftest"), judge=judge_rig),
    Stage("Interaction Bench, A Seeded Stall", "selftest_bench", command=_module("raman.app.zoom_eval.bench", "--selftest"), judge=judge_bench_selftest),
    Stage("Placement Audit, Seeded Defects", "selftest_placement", command=_module("raman.app.zoom_eval.placement", "--selftest"), judge=judge_placement_selftest),
    Stage("Image Compare, A 1 Px Shift", "selftest_imgdiff", check="imgdiff_selftest"),
    Stage("Registration, A Seeded 5 Px Misalignment", "selftest_register", check="register_selftest"),
    Stage("Picture Truth, Pictures Made By Hand", "selftest_truth", check="truth_selftest"),
    Stage("Zoom Sharpness, Soft Pixels Seeded", "selftest_sharpness", check="sharpness_selftest"),
    Stage("Seeded Defects: Each Harness Green When Clean And Red On Its Defect", "matrix", command=_module("raman.app.zoom_eval.mutate"), judge=judge_matrix, timeout_s=3600),
)

#: Every harness that applies to Delivery 1.
STAGES = (
    Stage("Picture Truth Check, 16 Orientations, Export And Preview", "truth", check="truth_check", needs=("Picture Truth, Pictures Made By Hand",), seeded=("truth_check",)),
    Stage("Port Differential Against The Real zoomCore", "goldens", check="golden_check", seeded=("golden_check",)),
    Stage("Pointer Replay Against The Real Tool", "replay", command=_module("raman.app.zoom_eval.replay"), judge=judge_replay),
    Stage("Export Against A numpy Reference, And What The File Says It Is", "export_reference", check="export_reference_check", needs=("Image Compare, A 1 Px Shift",), seeded=("export_reference_check",)),
    Stage("A Refused Well Does Not Export", "refusal", check="refusal_check", seeded=("refusal_check",)),
    Stage("Hidden Stain: A Well's Share Is Its Largest Panel's", "hidden_share", check="hidden_share_check", seeded=("hidden_share_check",)),
    Stage("Check By Eye: A Step Goes The Way It Looks", "check_by_eye", check="check_by_eye_check", seeded=("check_by_eye_check",)),
    Stage("Control Census And Placement Audit On Real P5 B1", "census", command=_probe("s20_census_native.py"), judge=judge_native,
          needs=("Placement Audit, Seeded Defects",), seeded=("census_check", "placement_check")),
    Stage("Scale Audit: The Leak Is The Flow's Step", "scale", check="scale_audit_check", seeded=("scale_audit_check",)),
    Stage("Real-File Sheets: Section 6 And The Awkward Files", "sheets", check="sheets_check", needs=("Registration, A Seeded 5 Px Misalignment",), seeded=("sheets_check",)),
    Stage("Export Audit On Real P5 B1, Cold Then Warm", "export_b1", command=_probe("s19_export.py", "b1"), judge=judge_export, needs=("Image Compare, A 1 Px Shift",)),
    Stage("The SVG In Headless Chrome Against The PNG", "export_b1", command=_probe("s19_export.py", "chrome"), judge=judge_chrome, needs=("Image Compare, A 1 Px Shift",)),
    Stage("HTML Side-By-Side: The Example Project Against Its PNG", "html", command=_probe("s19_export.py", "html"), judge=judge_html, needs=("Image Compare, A 1 Px Shift",)),
    Stage("Real-App Flow, Through main() With The Guards On", "flow", check="flow_check", needs=("Rig",), seeded=("flow_check",)),
    Stage("A Capture Of The Tab From The Real App", "capture", command=_module("raman.app.gui_capture", "--scenario", "zoom_figure"), judge=judge_capture),
    Stage("The Real Close, Every State, With Its Exit Code", "close", command=_probe("s22_real_close.py", "--clean-runs", "3"), judge=judge_close, seeded=("close_check",)),
    Stage("What A Figure Holds On Another Tab", "held", command=_probe("s22_held_on_another_tab.py"), judge=judge_held),
    Stage("The Morning Route, From What run_checkpoint.cmd Sets", "morning", command=_probe("s20_morning_route.py"), judge=judge_morning),
    Stage("Interaction Bench On The Real Panel, At Scale 1.5", "bench", command=_probe("s20_panel_bench.py", "--rows", "all", "--film"), judge=judge_bench, needs=("Interaction Bench, A Seeded Stall",)),
    Stage("Zoom Sharpness On Real P5 B1, At Scale 1", "sharpness_1", check="sharpness_check", args=("1",), needs=("Zoom Sharpness, Soft Pixels Seeded",)),
    Stage("Zoom Sharpness On Real P5 B1, At Scale 1.5", "sharpness_1_5", check="sharpness_check", args=("1.5",), needs=("Zoom Sharpness, Soft Pixels Seeded",)),
    Stage("Python Parity Against C:\\Python314", "parity", command=_probe("s23_parity.py"), judge=judge_parity),
)

#: What a later delivery brings, which is no file missing and no pass either.
NOT_BUILT = (("Picture Truth In The Channels Layout", "The Channels Layout Arrives With Delivery 2"),
             ("Picture Truth On A Non-Square Crop Well", "Saved Wells Arrive With Delivery 3"),
             ("Frame Recorder With Your Hand", "It Is On At A Checkpoint, Through RAMAN_ZOOM_FRAMES, And Only A Real Display Gives It Data"))


def _run_command(stage, out) -> dict:
    os.makedirs(out, exist_ok=True)
    log = os.path.join(out, f"{re.sub('[^a-z0-9]+', '_', stage.name.lower())[:40]}.log")
    command = [sys.executable, "-B", *[word.replace("{out}", out) for word in stage.command]]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, (str(_TREE / "src"), os.environ.get("PYTHONPATH")))), "PYTHONFAULTHANDLER": "1"}
    env.pop("QT_QPA_PLATFORM", None)         # Set by the suite's conftest for a test. These run on the real platform, hidden.
    with open(log, "w", encoding="utf-8", errors="replace") as fh:
        try:
            code = subprocess.run(command, cwd=_TREE, env=env, stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT, timeout=stage.timeout_s).returncode
        except subprocess.TimeoutExpired:
            return checks.said(FAIL, f"It Did Not End In {stage.timeout_s} s")
    return stage.judge(out, code, log)


def _run_stage(stage, root) -> dict:
    out = os.path.join(root, stage.folder)
    started = time.perf_counter()
    if stage.check:
        said = mutate.run_child(f"{_CHECKS}:{stage.check}", stage.args, out, timeout_s=stage.timeout_s)
        if said["status"] not in (PASS, FAIL, NOT_RUN):
            said = checks.said(FAIL, f"It Fell Over: {mutate._why(said)}")
    else:
        said = _run_command(stage, out)
    return {**said, "seconds": round(time.perf_counter() - started, 1)}


def crashes_under(root) -> list:
    """A line for each log under ``root`` that a process wrote as it died: its path, and the thread it died on. A verdict can have landed by then, or been had
    from a second try, so what a line says of its harness does not cover this."""
    found = []
    for folder, _names, files in os.walk(root):
        for name in files:
            if name in ("crash.log", "stderr.txt") or name.endswith(".log"):
                path = os.path.join(folder, name)
                with open(path, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
                if _A_CRASH.search(text):
                    thread = next((line.strip() for line in text.splitlines() if line.startswith("Current thread")), "")
                    found.append(f"{path}: {thread}")
    return sorted(found)


def _trust(stage, selftests, rows):
    """True, False, or ``None`` for a stage nothing checks. A row of the matrix not run counts for nothing either way, since its file is missing for this line too."""
    verdicts = [selftests[name] == PASS for name in stage.needs if name in selftests]
    verdicts += [row["result"] == mutate.KILLED for row in rows if row["harness"] in stage.seeded and row["result"] != mutate.NOT_RUN]
    return all(verdicts) if verdicts else None


def _seeded_section(rows) -> list:
    lines = ["| Defect | Harness | On A Clean Case | With The Defect | Reached |", "|---|---|---|---|---|"]
    return lines + [f"| {row['name']} | {row['harness']} {' '.join(row['args'])} | {row['clean']} | {row['result']} | {row['reached']} |" for row in rows]


def deliver(step, selftests, stages, root, *, skip=(), not_built=NOT_BUILT, home=None) -> report.Report:
    """Runs them and writes ``report.md`` as each ends. Returns the :class:`report.Report`, whose ``exit_code`` is the run's."""
    os.makedirs(root, exist_ok=True)
    before = gui_env.snapshot(gui_env.profile_paths())
    rep = report.Report(step, root)
    rep.above_the_lines(_HIDDEN_WORDS)
    rep.above_the_lines("**Only A Person At A Real Screen Can Check:** " + "; ".join(REAL_SCREEN_ONLY) + ".")
    trusted, matrix, times = {}, [], []

    def one(stage, *, is_selftest=False):
        if stage.name in skip or stage.folder in skip:
            rep.add(stage.name, NOT_RUN, {"why": "Skipped By Hand In This Run"})
            return
        print(f"--- {stage.name}", flush=True)
        said = _run_stage(stage, root)
        times.append((stage.name, said["seconds"]))
        if is_selftest:
            trusted[stage.name] = said["status"]
            matrix.extend(said.get("rows", []))
        numbers = {"seconds": said["seconds"], **said.get("numbers", {})}
        why = said.get("why")
        if why:
            numbers["why"] = "; ".join(map(str, why)) if isinstance(why, (list, tuple)) else why
        shown = rep.add(stage.name, said["status"], numbers, said.get("pictures", ()), selftest=None if is_selftest else _trust(stage, trusted, matrix))
        for row in said.get("not_built", ()):
            rep.add(f"{stage.name}: {row['source']}", report.NOT_BUILT, {"why": f"{row['reason']}. No File Is Missing: This Source Does Not Exist Yet, So This Is Not A Pass"})
        for item in said.get("herb", ()):
            rep.herb(item)
        print(f"    {shown} in {said['seconds']} s", flush=True)
        rep.write()

    for stage in selftests:
        one(stage, is_selftest=True)
    for stage in stages:
        one(stage)
    for name, reason in not_built:
        rep.add(name, report.NOT_BUILT, {"why": reason})
    touched = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    rep.add("The Operator's Own Files Over The Whole Run", FAIL if touched else PASS, {"touched": touched or "nothing"})
    crashed = crashes_under(root)
    rep.add("No Process Crashed On The Way", FAIL if crashed else PASS, {"crashed": crashed or "none"})
    for line in crashed:
        rep.herb(f"A Process Crashed During This Run, Whatever Its Line Says: {line}")
    if matrix:
        rep.section("Seeded Defects", _seeded_section(matrix))
    rep.section("Time Each Took", ["| Stage | Seconds |", "|---|---|", *[f"| {name} | {seconds} |" for name, seconds in times]])
    found = rep.real_recovery_left(home=home)
    if found:
        rep.above_the_lines(f"**For Herb, And Not A Pass:** {found} File{'s Are' if found > 1 else ' Is'} In Your Real Recovery Folder, Yours To Delete. See For Herb Below.")
    for item in REAL_SCREEN_ONLY:
        rep.herb(f"To Check On A Real Screen: {item}")
    print(rep.write(), flush=True)
    return rep


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("delivery", type=int, choices=(1,), help="only Delivery 1 is built")
    parser.add_argument("--out", required=True, help="where the report and pictures go, outside the repo")
    parser.add_argument("--skip", action="append", default=[], help="a stage's folder or name, which then reads NOT RUN")
    args = parser.parse_args(argv)
    rep = deliver("Delivery 1, The Evaluation", SELFTESTS, STAGES, os.path.abspath(args.out), skip=tuple(args.skip))
    return rep.exit_code()


if __name__ == "__main__":
    sys.exit(main())
