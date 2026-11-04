"""Task 20, Step 4 on the native platform, hidden, at scale 1.5: the rig, ``placement.audit`` at 1366x768, 1707x1067 and 1920x1080, then
``census.walk`` and the arrow walk, on the real P5 B1 pair, and the same audit on nine small wells for the fold.

Pictures to read: ``census\\sidebar_full.png`` with every fold open, ``overlay_<size>.png`` and ``overlay_all_folds.png`` with their red and
green boxes, ``nine_<size>.png``, and ``b1.png`` against mock 2. ``census\\controls.md`` is the census's own table. Only fold checks and text fit
from here are final: the windows platform has the real style and fonts. A walk is no timing.

The aligner answers at once for the nine wells only, whose files are too small to measure. On the real pair everything is real. Files on E: are
opened read-only. Run from the worktree root with src on PYTHONPATH, under the venv, output outside the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s20_census_native.py --out %TEMP%\\raman_zoom_eval\\task20\\native
"""
import argparse
import json
import os
import sys
import time

DIC_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
STAIN_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif"
SIZES = ((1366, 768), (1707, 1067), (1920, 1080))
FOLD_PINNED = ("btn_export_tiff", "table_show", "cmb_blend")
_BIG_S = 600


def _shown(rows):
    """What the page has at this moment. A control the app hides until it is needed is no fault, and would fill the overlay's strip."""
    return [row for row in rows if not row["hidden"]]


def _summary(rows):
    by_name = {}
    for row in _shown(rows):
        by_name.setdefault(row["name"], row)
    return {"rows": len(rows), "shown": len(by_name), "problems": [(row["name"], row["problems"]) for row in _shown(rows) if row["problems"]],
            "pinned": {name: {"below_fold": by_name[name]["below_fold"], "reachable": by_name[name]["reachable"],
                              "rect": by_name[name]["rect"]} for name in FOLD_PINNED}}


def _resized(panel, size, QApplication):
    panel.window().resize(*size)
    for _ in range(20):
        QApplication.processEvents()


def _small_files(folder, np, tifffile):
    """Nine wells of a DIC and a Hoechst each, as Add Files wants them named."""
    os.makedirs(folder, exist_ok=True)
    paths = []
    for row in "ABC":
        for column in "123":
            gray = os.path.join(folder, f"P5_{row}{column}_DIC.tif")
            stain = os.path.join(folder, f"P5_{row}{column}_Hoechst.tif")
            tifffile.imwrite(gray, np.random.default_rng(1).integers(1000, 9000, (96, 128), dtype=np.uint16))
            data = np.zeros((96, 128, 3), np.uint16)
            data[..., 2] = np.random.default_rng(2).integers(1000, 60000, (96, 128))
            tifffile.imwrite(stain, data, photometric="rgb")
            paths += [gray, stain]
    return paths


def _nine_wells(out, result, build):
    """The spec's pin, on the platform whose fold counts: nine wells, Export and the table in view with no scrolling."""
    import numpy as np
    import tifffile
    from qtpy.QtWidgets import QApplication

    from raman.app import zoom_engine
    from raman.app.zoom_eval import placement, rig
    from raman.core import qt_wait
    from raman.imaging.zoom_align import AlignResult

    real = zoom_engine.zoom_align.measure
    zoom_engine.zoom_align.measure = lambda dic, stain, plane, *, confirmed=False, window=None: AlignResult(
        True, [29, 23], 27, 28, 0.5, False, "27 of 28", stain.sha256, dic.sha256)
    try:
        panel = build()
        rig.show_hidden(panel, SIZES[0])
        panel.add_files(_small_files(os.path.join(out, "nine_files"), np, tifffile))
        result["nine_settled"] = qt_wait.wait_for(panel.when_idle, timeout_s=_BIG_S)
        result["nine_wells"] = len(json.loads(panel.state_json())["wells"])
        for size in SIZES:
            _resized(panel, size, QApplication)
            rows = placement.audit(panel)
            placement.overlay(panel, _shown(rows), os.path.join(out, f"nine_{size[0]}x{size[1]}.png"))
            result[f"nine_{size[0]}x{size[1]}"] = _summary(rows)
        panel.dispose()
        panel.close()
    finally:
        zoom_engine.zoom_align.measure = real


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--dic", default=DIC_PATH)
    parser.add_argument("--stain", default=STAIN_PATH)
    parser.add_argument("--skip-walk", action="store_true", help="only the audits, and no census")
    args = parser.parse_args(argv)
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)

    from raman.app.zoom_eval import rig
    facts = rig.start_app(platform="windows", scale=1.5, run_dir=os.path.join(out, "run"))
    from qtpy.QtWidgets import QApplication

    from raman.app import gui_env, gui_flows
    from raman.app.zoom_eval import census, placement
    from raman.app.zoom_figure_panel import build_zoom_figure_panel
    from raman.core import qt_wait

    if not (os.path.isfile(args.dic) and os.path.isfile(args.stain)):
        print("NOT RUN: the real pair is not there. E: is not connected?", flush=True)
        return 2
    before = gui_env.snapshot(gui_env.profile_paths())

    def build():
        return build_zoom_figure_panel(get_experiment=lambda: None, experiment_folder=lambda: None, selected_well=lambda: None,
                                       owner=None, cfg={})

    panel = build()
    rig.show_hidden(panel, SIZES[1])
    result = {"facts": facts}
    t0 = time.perf_counter()
    with gui_flows.SlotErrorGuard() as slots, gui_flows.FileDialogAnswer().open_many([args.dic, args.stain]) as answers:
        gui_flows.press(panel, "Add Files")
        result["settled"] = qt_wait.wait_for(panel.when_idle, timeout_s=_BIG_S)
    result["add_files_s"] = round(time.perf_counter() - t0, 1)
    result["add_files_errors"] = list(slots.errors) + list(answers.unexpected)
    panel.canvas.repaint()
    rig.capture(panel, out, "b1")

    for size in SIZES:
        _resized(panel, size, QApplication)
        rows = placement.audit(panel)
        placement.overlay(panel, _shown(rows), os.path.join(out, f"overlay_{size[0]}x{size[1]}.png"))
        result[f"audit_{size[0]}x{size[1]}"] = _summary(rows)
        print(f"audit {size}: {json.dumps(result[f'audit_{size[0]}x{size[1]}'])[:600]}", flush=True)

    _resized(panel, SIZES[1], QApplication)
    census._open_everything(panel)
    rows = placement.audit(panel)
    placement.overlay(panel, _shown(rows), os.path.join(out, "overlay_all_folds.png"))
    result["audit_all_folds"] = _summary(rows)
    print(f"audit, every fold open: {json.dumps(result['audit_all_folds'])[:600]}", flush=True)

    if not args.skip_walk:
        t0 = time.perf_counter()
        rows = census.walk(panel, os.path.join(out, "census"))
        result["walk_s"] = round(time.perf_counter() - t0, 1)
        result["walk"] = {"rows": len(rows), "nothing": [row["name"] for row in rows if not row["changed"]],
                          "problems": [(row["name"], row["problems"]) for row in rows if row["problems"]],
                          "dead_items": [(row["name"], row["dead_items"]) for row in rows if row["dead_items"]]}
        print(f"census: {json.dumps(result['walk'], indent=1)}", flush=True)
        t0 = time.perf_counter()
        arrows = census.arrow_walk(panel)
        result["arrow_walk"] = {"buttons": len(arrows), "seconds": round(time.perf_counter() - t0, 1),
                                "dropped": [row["name"] for row in arrows if not (row["moved"] and row["kept_focus"])]}
        print(f"arrow walk: {result['arrow_walk']}", flush=True)
    panel.dispose()
    panel.close()

    _nine_wells(out, result, build)
    result["dialogs"] = rig.dialogs_seen()
    result["tripwire"] = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    with open(os.path.join(out, "native.json"), "w", encoding="ascii") as fh:
        json.dump(result, fh, indent=1, default=str)
    print(json.dumps({key: value for key, value in result.items() if key.startswith("nine") or key in ("dialogs", "tripwire")},
                     default=str)[:2500], flush=True)
    return 1 if result["tripwire"] or result["dialogs"] else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    from raman.app import gui_env
    gui_env.end_now(code)
