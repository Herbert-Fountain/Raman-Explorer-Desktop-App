"""Task 23, Step 3: does the same code give the same answers on the interpreter Herb will use?

Herb's real app runs on ``C:\\Python314``, and the repo's ``.venv`` holds other builds of OpenCV and imagecodecs. So this runs, under both, the aligner on six
real wells and ``panel_rgb`` on a fixed set of their real panels, and compares them in ``parity.json`` with the two version lists and the largest pixel
difference. The two are compared to the byte, and every difference goes in as what it is, with where it came from: a window's raw values or what was composed from them.
The venv runs twice as a control, so a difference between two builds is not mistaken for one between two runs. Under ``C:\\Python314`` alone it also runs the Qt-free
test modules, each in a process of its own, and says what they did.

Exit code is 1 for what changes a number a figure or its legend states, or a test or a process that broke its rule: an aligner's answer, a pass's histogram, a contrast, a hidden
share, a failed test, Qt in a process. A panel a level off in isolated pixels stays listed in ``findings`` and in the report's words, and exits 0, as the plan has it: pass, with
differences listed. More than one level is a failure.

**What runs under C:\\Python314 here never imports napari, qtpy or PySide6,** and each of those processes says so at its end from its own ``sys.modules``. Each
has ``-B`` and ``PYTEST_DISABLE_PLUGIN_AUTOLOAD=1``, for napari's and pytest-qt's plugins would otherwise load, pytest has ``--noconftest`` and ``-p no:cacheprovider``,
and the settings, recent list, recovery folder and temp folder are all pointed under ``--out``, since no conftest does it here.

**The plan's one flow under C:\\Python314 is NOT RUN, on a decision taken:** ``NAPARI_CONFIG`` does not cover napari's icon cache, so a flow would rewrite
``%LOCALAPPDATA%\\napari\\Cache\\Python314_*\\_themes`` under Herb's running app. That check falls to Herb at checkpoint 2, when the app runs on that interpreter anyway.

Files on E: and the rest are opened read-only, and nothing is written beside them. A well whose file is missing is NOT RUN, which exits 2. Run from the worktree
root under the venv, output outside the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s23_parity.py --out %TEMP%\\raman_zoom_eval\\task23\\parity
"""
import argparse
import gc
import glob
import hashlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import time

_TREE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
HERB = r"C:\Python314\python.exe"
_WELLS = ("P5_B1", "P5_B2", "P4_A1", "Well_A1_40x", "P4_F1", "P4_D1")
_MUST_BE_ABSENT = ("napari", "qtpy", "PySide6", "pytestqt")
_PACKAGES = ("numpy", "opencv-python-headless", "opencv-python", "tifffile", "imagecodecs", "zarr", "numcodecs", "scipy", "scikit-image", "Pillow", "pytest", "psutil")
#: The Qt-free test modules: every ``test_zoom_*`` in session and imaging. None is left out. Each builds no widget and needs no event loop.
TEST_MODULES = tuple(f"src/raman/session/test_zoom_{name}.py" for name in ("caption", "contrast", "geometry", "model", "ops", "project", "render")) + tuple(
    f"src/raman/imaging/test_zoom_{name}.py" for name in ("align", "sources", "windows"))
FLOW_NOT_RUN = ("No Flow Runs Under C:\\Python314 While Herb's App Is Open, Because NAPARI_CONFIG Does Not Cover napari's Icon Cache And A Flow Would Rewrite "
                "%LOCALAPPDATA%\\napari\\Cache\\Python314_*\\_themes Under A Running App. The Check Falls To Herb At Checkpoint 2, When The App Runs On That Interpreter Anyway.")
_CHILD_TIMEOUT_S = 1800
_MOST_LEVELS_LISTED_ONLY = 1   # A rounding tie falling the other way. Past this a panel has really changed, and it fails.
_PIXELS_NAMED = 5


# --- what each child says ------------------------------------------------------------------------------------------------------------

def _here_absent() -> dict:
    """Of what must never come in under Herb's interpreter, whatever this process holds now."""
    held = [name for name in sys.modules for m in _MUST_BE_ABSENT if name == m or name.startswith(m + ".")]
    return {"checked": list(_MUST_BE_ABSENT), "present": sorted(held)}


def _versions() -> dict:
    found = {}
    for package in _PACKAGES:
        try:
            found[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            found[package] = None
    import cv2
    import numpy
    return {"python": sys.version.split()[0], "prefix": sys.prefix, "bytecode_off": sys.dont_write_bytecode, "cv2": cv2.__version__, "numpy": numpy.__version__,
            "cv2_threads": cv2.getNumThreads(), "cv2_optimized": cv2.useOptimized(), "packages": found, "qt_free": _here_absent()}


class _Count:
    """What pytest did, named, since a code alone hides which test it was."""

    def __init__(self):
        self.passed, self.skipped, self.failed = 0, [], []

    def pytest_runtest_logreport(self, report):
        if report.when == "call" and report.passed:
            self.passed += 1
        elif report.failed:
            self.failed.append(f"{report.nodeid} ({report.when}): {str(report.longrepr)[-1200:]}")
        elif report.skipped:
            self.skipped.append(report.nodeid)


def _tests(module, out) -> dict:
    import pytest
    count = _Count()
    base = os.path.join(out, "basetemp")
    os.makedirs(out, exist_ok=True)
    started = time.perf_counter()
    code = pytest.main([module, "-q", "--noconftest", "-p", "no:cacheprovider", f"--basetemp={base}", "-o", "faulthandler_timeout=300", "--no-header"], plugins=[count])
    return {"module": module, "code": int(code), "passed": count.passed, "skipped": count.skipped, "failed": count.failed,
            "seconds": round(time.perf_counter() - started, 1), "prefix": sys.prefix, "qt_free": _here_absent()}


def _sha(*arrays) -> str:
    digest = hashlib.sha256()
    for array in arrays:
        digest.update(array.tobytes())
    return digest.hexdigest()


def _scan_says(scan) -> dict:
    """What a pass found, to the byte: one digest per plane of its overview and pyramid, each in the file's data type."""
    import numpy as np
    return {"kind": scan.kind, "plane": scan.plane, "shape": list(scan.shape), "dtype": scan.dtype, "plane_shares": list(scan.plane_shares), "value_range": list(scan.value_range),
            "f": scan.f, "hists_sha256": _sha(*(np.asarray(h) for h in scan.hists)), "overview_sha256": {str(plane): _sha(a) for plane, a in sorted(scan.overview.items())},
            "pyramid_sha256": {f"{plane} {level}": _sha(a) for plane, levels in sorted(scan.pyramid.items()) for level, a in sorted(levels.items())}}


def _one_well(entry, out) -> dict:
    """What the aligner said and what its panels are, with the interpreter's own pass of each file, since a decode or a histogram could part as well."""
    import numpy as np

    from raman.imaging import zoom_align, zoom_sources
    from raman.session import zoom_contrast as zc
    from raman.session import zoom_model as zm
    from raman.session import zoom_render as zr
    started = time.perf_counter()
    scans = {path: zoom_sources.scan(path) for path in entry["files"]}
    placed = [zm.PlacedFile.from_scan(scans[path], sha256=zoom_sources.identity(path, with_hash=True).sha256) for path in entry["files"]]
    dic, stain = placed
    ident = [zoom_sources.FileIdentity(f.path, f.size, f.mtime_ns, f.sha256) for f in placed]
    first = zoom_align.measure(ident[0], ident[1], stain.plane)
    measures = {"as_it_lands": first}
    S = zm.place_group(zm.new_figure(), zm.PlacedGroup(tuple(placed), {(stain.sha256, dic.sha256): first}))
    channel = next(c for c in S["wells"][0]["channels"] if c["role"] == zc.ROLE_STAIN)
    if entry.get("same_field"):
        measures["treated_as_same_field"] = zoom_align.measure(ident[0], ident[1], stain.plane, confirmed=True)
        S = zm.apply_alignment(zm.treat_as_same_field(S, channel["id"]), stain.sha256, dic.sha256, measures["treated_as_same_field"], channel_id=channel["id"])
    if entry.get("try"):
        S = zm.try_best_match(S, channel["id"])
    S = zm.set_table(S, show={kind: True for kind in S["table"]["order"]})
    kept = {}

    def from_the_file(identity, plane, x, y, w, h, *, out_w, out_h, interp="bilinear"):
        key = (identity.path, plane, x, y, w, h, out_w, out_h, interp)
        if key not in kept:
            kept[key] = zoom_sources.read_window(identity, plane, x, y, w, h, out_w=out_w, out_h=out_h, interp=interp)
        return kept[key]

    def from_the_pyramid(identity, plane, x, y, w, h, *, out_w, out_h, interp="bilinear"):
        return zoom_sources.pyramid_window(scans[identity.path], plane, x, y, w, h, out_w, out_h)

    panels, drawn = [p for p in zm.panels(S) if not p["blank"]], {}
    for route, reader, chosen in (("file", from_the_file, panels), ("pyramid", from_the_pyramid, [p for p in panels if p["view"] == zm.MERGED])):
        for p in chosen:
            rgb = zr.panel_rgb(S, p, reader)
            name = f"{entry['well']}_{route}_r{p['row']}_c{p['column']}"
            np.save(os.path.join(out, f"{name}.npy"), rgb)
            drawn[name] = {"view": str(p["view"]), "level": p["level"], "box": p["box"], "size": [p["img"]["w"], p["img"]["h"]], "sha256": _sha(rgb)}
    merged = [p for p in panels if p["view"] == zm.MERGED]
    hidden = {f"{well} {kind}": float(share) for (well, kind), share in zr.hidden_shares(S, merged, from_the_file).items()}
    contrast = {c["name"]: zm.resolved_contrast(S, c) for c in S["wells"][0]["channels"]}
    files = {os.path.basename(path): _scan_says(scan) for path, scan in scans.items()}
    reads = {f"{os.path.basename(key[0])} plane {key[1]} window {key[2:6]} to {key[6]} x {key[7]}": _sha(*held) for key, held in kept.items()}
    return {"well": entry["well"], "status": "MEASURED", "files": files, "reads": reads, "contrast": contrast, "hidden": hidden, "panels": drawn,
            "seconds": round(time.perf_counter() - started, 1),
            "aligner": {name: {"ok": m.ok, "offset": m.offset, "inliers": m.inliers, "tiles": m.tiles, "precision_px": m.precision_px, "at_limit": m.at_limit, "reason": m.reason}
                        for name, m in measures.items()}}


def _numbers(out) -> dict:
    from raman.app.zoom_eval import sheets
    os.makedirs(out, exist_ok=True)
    wells = []
    for name in _WELLS:
        entry = next(e for e in sheets.SECTION_6 if e["well"] == name)
        missing = [path for path in entry["files"] if not os.path.isfile(path)]
        wells.append({"well": name, "status": "NOT RUN", "missing": missing} if missing else _one_well(entry, out))
        gc.collect()
        print(json.dumps({key: wells[-1].get(key) for key in ("well", "status", "aligner", "seconds")}, default=str), flush=True)
    return {"wells": wells, "prefix": sys.prefix, "qt_free": _here_absent()}


def _child(args) -> int:
    said = {"versions": _versions, "numbers": lambda: _numbers(args.out), "tests": lambda: _tests(args.module, args.out)}[args.child]()
    with open(args.answer, "w", encoding="utf-8") as fh:
        json.dump(said, fh, indent=1, default=str)
    return 0


# --- the parent, under the venv -----------------------------------------------------------------------------------------------------

def _env_for(out, name) -> dict:
    """What a conftest would have seen to, and what keeps every process off the operator's own files: nothing here imports napari, and this holds if something tried."""
    folder = os.path.join(out, "env", name)
    os.makedirs(folder, exist_ok=True)
    env = {**os.environ, "PYTHONPATH": os.path.join(_TREE, "src"), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONFAULTHANDLER": "1",
           "NAPARI_CONFIG": os.path.join(folder, "settings.yaml"), "RAMAN_RECENT_FILE": os.path.join(folder, "recent.json"),
           "RAMAN_ZOOM_RECOVERY_DIR": os.path.join(folder, "zoom_recovery"), "RAMAN_SYNC_COMPUTE": "1", "TEMP": folder, "TMP": folder, "QT_QPA_PLATFORM": "offscreen"}
    env.pop("QT_API", None)
    return env


def _run_child(python, kind, out, answer, *more, name) -> dict:
    command = [python, "-B", os.path.abspath(__file__), "--child", kind, "--out", out, "--answer", answer, *more]
    started = time.perf_counter()
    done = subprocess.run(command, cwd=_TREE, env=_env_for(os.path.dirname(answer), name), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=_CHILD_TIMEOUT_S)
    with open(answer + ".log", "w", encoding="utf-8") as fh:
        fh.write(done.stdout + "\n--- stderr\n" + done.stderr)
    if not os.path.isfile(answer):
        return {"crashed": f"Exit {done.returncode}: {done.stderr[-1500:]}", "seconds": round(time.perf_counter() - started, 1)}
    with open(answer, encoding="utf-8") as fh:
        return {**json.load(fh), "whole_s": round(time.perf_counter() - started, 1)}


def _differ_in(a, b) -> dict:
    return {key: [a.get(key), b.get(key)] for key in sorted(set(a) | set(b)) if a.get(key) != b.get(key)}


def _compare_panels(well, venv, herb, folder_a, folder_b) -> list:
    import numpy as np
    rows = []
    for name in venv["panels"]:
        same = venv["panels"][name]["sha256"] == herb["panels"].get(name, {}).get("sha256")
        row = {"panel": name, **{key: venv["panels"][name][key] for key in ("view", "level", "size")}, "identical": same, "largest": 0, "pixels_differing": 0, "share": 0.0}
        a_path, b_path = os.path.join(folder_a, f"{name}.npy"), os.path.join(folder_b, f"{name}.npy")
        if not same:
            a, b = np.load(a_path), np.load(b_path)
            diff = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
            ys, xs = np.nonzero(diff)
            row.update(largest=int(diff.max()), pixels_differing=int(xs.size), share=round(float((diff > 0).mean()), 8),
                       pixels=[{"x": int(x), "y": int(y), "venv": a[y, x].tolist(), "python314": b[y, x].tolist()} for y, x in list(zip(ys, xs))[:_PIXELS_NAMED]])
        else:
            os.remove(a_path)          # Identical to the byte: nothing to look at, and a well's panels are 50 MB.
            os.remove(b_path)
        rows.append(row)
    return rows


def _cache_stamps() -> dict:
    """Napari's icon cache for Herb's interpreter, which is what this keeps off. Read only. His running app may write there itself."""
    base = os.environ.get("LOCALAPPDATA", "")
    stamps = {}
    for folder in glob.glob(os.path.join(base, "napari", "Cache", "Python314_*")):
        for root, _names, files in os.walk(folder):
            for name in files:
                path = os.path.join(root, name)
                stamps[path] = os.stat(path).st_mtime_ns
    return stamps


def _parent(args) -> int:
    from raman.app import gui_env
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    if os.path.normcase(os.path.realpath(sys.executable)).startswith(os.path.normcase(os.path.dirname(HERB))):
        print("REFUSED: the parent runs under the repo's venv", flush=True)
        return 1
    if not os.path.isfile(HERB):
        print(f"NOT RUN: {HERB} is not here", flush=True)
        return 2
    before, cache_before = gui_env.snapshot(gui_env.profile_paths()), _cache_stamps()
    times, started = {}, time.perf_counter()
    pythons = {"venv": sys.executable, "python314": HERB}
    versions = {name: _run_child(python, "versions", out, os.path.join(out, f"versions_{name}.json"), name=name) for name, python in pythons.items()}
    tests = []
    if not args.no_tests:
        t0 = time.perf_counter()
        for module in TEST_MODULES:
            stem = os.path.splitext(os.path.basename(module))[0]
            folder = os.path.join(out, "tests", stem)
            os.makedirs(folder, exist_ok=True)
            tests.append(_run_child(HERB, "tests", folder, os.path.join(folder, "answer.json"), "--module", module, name="python314"))
            print(json.dumps({key: tests[-1].get(key) for key in ("module", "code", "passed", "seconds", "crashed")}), flush=True)
        times["tests_under_python314_s"] = round(time.perf_counter() - t0, 1)
    numbers = {}
    for name, python in pythons.items():
        t0 = time.perf_counter()
        numbers[name] = _run_child(python, "numbers", os.path.join(out, f"panels_{name}"), os.path.join(out, f"numbers_{name}.json"), name=name)
        times[f"numbers_{name}_s"] = round(time.perf_counter() - t0, 1)
        print(name, "numbers in", times[f"numbers_{name}_s"], "s", numbers[name].get("crashed", ""), flush=True)
    t0 = time.perf_counter()
    again = _run_child(sys.executable, "numbers", os.path.join(out, "panels_control"), os.path.join(out, "numbers_control.json"), name="venv")
    shutil.rmtree(os.path.join(out, "panels_control"), ignore_errors=True)
    times["numbers_venv_again_s"] = round(time.perf_counter() - t0, 1)

    findings, must_be_same, wells, not_run = [], [], [], []
    for side, said in numbers.items():
        if "crashed" in said:
            must_be_same.append(f"The Numbers Under {side} Fell Over: {said['crashed']}")
    if not any("crashed" in said for said in numbers.values()):
        for a, b, c in zip(numbers["venv"]["wells"], numbers["python314"]["wells"], again.get("wells", numbers["venv"]["wells"])):
            if a["status"] != "MEASURED" or b["status"] != "MEASURED":
                not_run.append(a["well"])
                wells.append({"well": a["well"], "status": "NOT RUN", "missing": a.get("missing") or b.get("missing")})
                continue
            panels = _compare_panels(a["well"], a, b, os.path.join(out, "panels_venv"), os.path.join(out, "panels_python314"))
            same = {part: a[part] == b[part] for part in ("aligner", "files", "reads", "contrast", "hidden")}
            control = {part: a[part] == c.get(part) for part in ("aligner", "files", "reads", "contrast", "hidden", "panels")}
            wells.append({"well": a["well"], "status": "COMPARED", "same": same, "control_venv_twice_same": control, "aligner": a["aligner"],
                          "aligner_python314": None if same["aligner"] else b["aligner"], "panels": panels, "panels_differing": sum(not row["identical"] for row in panels),
                          "largest_pixel_difference": max((row["largest"] for row in panels), default=0), "seconds": [a["seconds"], b["seconds"]],
                          **{f"{part}_differs": _differ_in(a[part], b[part]) for part, is_same in same.items() if not is_same}})
            changed = [part for part, is_same in same.items() if not is_same]
            findings += [f"{a['well']}: {part.title()} Differs Between The Two" for part in changed]
            must_be_same += [f"{a['well']}: {part.title()} Differs Between The Two" for part in changed if part != "reads"]
            findings += [f"{a['well']}: The Same Interpreter Twice Differs In {part.title()}" for part, is_same in control.items() if not is_same]
            differing = [row for row in panels if not row["identical"]]
            for row in differing:
                findings.append(f"{row['panel']}: {row['pixels_differing']} Of {row['size'][0] * row['size'][1]} Pixels Differ, By {row['largest']} Level At Most: {row['pixels']}")
            must_be_same += [f"{row['panel']}: {row['largest']} Levels" for row in differing if row["largest"] > _MOST_LEVELS_LISTED_ONLY]
    failed_tests = [t for t in tests if t.get("code") != 0]
    must_be_same += [f"Under C:\\Python314, {t.get('module', 'a module')}: {t.get('crashed') or t.get('failed') or t.get('code')}" for t in failed_tests]
    qt_seen = {said.get("prefix", name): said["qt_free"]["present"] for name, said in [*numbers.items(), *versions.items(), *((t.get("module"), t) for t in tests)]
               if said.get("qt_free", {}).get("present")}
    if qt_seen:
        must_be_same.append(f"Qt Or napari Came In Under A Process That Must Not Hold Them: {qt_seen}")
    touched = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    cache_after = _cache_stamps()
    cache_moved = sorted(path for path, stamp in cache_after.items() if cache_before.get(path) != stamp)
    if touched or cache_moved:
        findings.append(f"The Operator's Own Files Moved During This Run. His Running App May Have Done It: {touched} {cache_moved[:5]}")
    compared = [well for well in wells if well["status"] == "COMPARED"]
    version_lists = {name: said.get("packages", said) for name, said in versions.items()}
    parity = {"head": gui_env._git_head(_TREE), "versions": versions, "versions_differing": _differ_in(version_lists["venv"], version_lists["python314"]),
              "tests": tests, "tests_summary": {"modules": len(tests), "passed": sum(t.get("passed", 0) for t in tests), "failed": sum(len(t.get("failed", [])) for t in tests),
                                                "skipped": sum(len(t.get("skipped", [])) for t in tests), "codes": sorted({t.get("code") for t in tests}, key=str)},
              "test_modules_left_out": {}, "flow": {"status": "NOT RUN", "why": FLOW_NOT_RUN}, "qt_free_under_python314": not qt_seen,
              "wells": wells, "not_run": not_run, "aligner_same": all(well["same"]["aligner"] for well in compared) if compared else None,
              "panels_compared": sum(len(well["panels"]) for well in compared), "panels_differing": sum(well["panels_differing"] for well in compared),
              "largest_pixel_difference": max((well["largest_pixel_difference"] for well in compared), default=None), "findings": findings + must_be_same,
              "must_be_same_and_was_not": must_be_same, "control_venv_twice_all_same": all(all(well["control_venv_twice_same"].values()) for well in compared) if compared else None,
              "operators_files_touched": touched, "napari_icon_cache_moved": cache_moved, "seconds": {**times, "whole_s": round(time.perf_counter() - started, 1)}}
    with open(os.path.join(out, "parity.json"), "w", encoding="utf-8") as fh:
        json.dump(parity, fh, indent=1, default=str)
    print(json.dumps({key: parity[key] for key in ("versions_differing", "tests_summary", "aligner_same", "panels_compared", "panels_differing", "largest_pixel_difference",
                                                   "findings", "not_run", "seconds")}, indent=1, default=str), flush=True)
    return 1 if must_be_same else 2 if not_run else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True)
    parser.add_argument("--child", choices=("versions", "numbers", "tests"))
    parser.add_argument("--answer")
    parser.add_argument("--module")
    parser.add_argument("--no-tests", action="store_true", help="only the numbers")
    args = parser.parse_args()
    return _child(args) if args.child else _parent(args)


if __name__ == "__main__":
    sys.exit(main())
