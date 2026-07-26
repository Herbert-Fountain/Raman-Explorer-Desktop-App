"""End-to-end verification of multi-well experiments, driving the REAL app.

Run:  PYTHONPATH=src python scripts/verify_multiwell.py

Needs a working GPU/GL context — it deliberately does NOT set QT_QPA_PLATFORM. Running it under
`QT_QPA_PLATFORM=offscreen` or `QT_OPENGL=software` fails inside napari's GL setup before any of this
code runs, which is a property of the environment and not of the app.

Uses the same mechanism as gui_capture: pop QT_QPA_PLATFORM so Qt gets the native platform and a real
GPU, stub napari.run so the app constructs without entering the blocking loop, and take over at
_CAPTURE_READY. The main window is flagged WA_DontShowOnScreen by that hook, so nothing appears on
screen.

What it proves, against the real widgets and the real load path:
  1. the app boots with the new File-menu wiring and controller,
  2. File > New Experiment lays out a folder and lands on the plate,
  3. "Set Up Well..." attaches real tiffs to A1/A3/A5 and the plate paints them `imaged`,
  4. the index on disk records those sources,
  5. opening an images-only well runs the REAL brightfield/fluorescence loaders and the fresh-well
     reset — including the cross-well contamination check with actual arrays, and
  6. a mismatched fluorescence image is refused at attach time.
"""
import os
import sys
import tempfile
import traceback

import numpy as np
import tifffile

OUT = os.environ.get("VERIFY_OUT") or tempfile.mkdtemp(prefix="multiwell_verify_out_")
RESULTS = []


def check(name, fn):
    try:
        detail = fn()
        RESULTS.append((True, name, detail or ""))
    except Exception as exc:
        RESULTS.append((False, name, f"{type(exc).__name__}: {exc}"))
        traceback.print_exc()


def make_images(folder):
    """Two wells' worth of real tiffs, plus one deliberately mis-sized fluorescence image."""
    os.makedirs(folder, exist_ok=True)
    paths = {}
    rng = np.random.default_rng(0)
    for well in ("A1", "A3", "A5"):
        bf = (rng.random((240, 320)) * 500 + 200).astype(np.uint16)
        fl = (rng.random((240, 320)) * 300).astype(np.uint16)
        bf_p = os.path.join(folder, f"{well}_BF.tif")
        fl_p = os.path.join(folder, f"{well}_FL.tif")
        tifffile.imwrite(bf_p, bf)
        tifffile.imwrite(fl_p, fl)
        paths[well] = (bf_p, fl_p)
    bad = os.path.join(folder, "wrong_size_FL.tif")
    tifffile.imwrite(bad, np.zeros((100, 100), dtype=np.uint16))
    paths["bad_fl"] = bad
    return paths


def run(objs, workdir):
    from raman.app import experiment_panel as ep
    from raman.session import experiment_store as store

    images = make_images(os.path.join(workdir, "images"))
    ctl = objs["experiment_controller"]
    router = objs["mode_router"]
    exp_folder = os.path.join(workdir, "Dox verify.rexp")

    # --- 1. create the experiment -----------------------------------------------------------
    def _create():
        ctl.new_experiment(exp_folder, name="Dox verify")
        assert os.path.isfile(os.path.join(exp_folder, "experiment.json")), "no index written"
        exp = ctl.get_experiment()
        assert exp.folder == exp_folder, f"folder not adopted: {exp.folder!r}"
        return f"folder={os.path.basename(exp_folder)}"
    check("File > New Experiment creates the folder and adopts it", _create)

    # --- 2. attach real images through the REAL panel ----------------------------------------
    picked = {"value": None}
    widget = ctl.build_widget()                    # the PRODUCTION widget, real on_dirty wiring
    panel = widget._experiment_panel               # the controller anchors itself here
    panel._pick_images = lambda _w: picked["value"]   # patch ONLY the file dialog

    def _attach():
        for well in ("A1", "A3", "A5"):
            bf, fl = images[well]
            picked["value"] = {"bf": bf, "fl": fl}
            panel._plate.select(well)
            panel._setup_btn.click()
        exp = ctl.get_experiment()
        for well in ("A1", "A3", "A5"):
            src = exp.well(well).source
            assert src.get("kind") == "file", f"{well} source not recorded: {src}"
            assert exp.well_status_of(well) == "imaged", f"{well} is {exp.well_status_of(well)}"
        return "A1, A3, A5 all imaged"
    check("Set Up Well attaches real tiffs to three wells", _attach)

    def _painted():
        imaged = panel._plate.color_for("A3")
        empty = panel._plate.color_for("D6")
        assert imaged != empty, "an imaged well paints the same as an empty one"
        labels = [t for t, _ in panel.legend_entries()]
        assert "Imaged" in labels, f"legend is {labels}"
        assert "3 imaged" in panel._progress_lbl.text(), panel._progress_lbl.text()
        return f"progress='{panel._progress_lbl.text()}'"
    check("the plate paints and counts the imaged wells", _painted)

    def _index():
        import json
        raw = json.load(open(os.path.join(exp_folder, "experiment.json"), encoding="utf-8"))
        wells = raw["wells"]
        assert set(wells) >= {"A1", "A3", "A5"}, f"index wells = {list(wells)}"
        assert wells["A3"]["source"]["bf"].endswith("A3_BF.tif"), wells["A3"]["source"]
        return f"{len(wells)} wells on disk"
    check("the index on disk records the image sources", _index)

    # --- 3. a mismatched fluorescence image is refused ---------------------------------------
    def _mismatch():
        picked["value"] = {"bf": images["A5"][0], "fl": images["bad_fl"]}
        panel._plate.select("B2")
        panel._setup_btn.click()
        assert not (ctl.get_experiment().wells.get("B2") and
                    ctl.get_experiment().wells["B2"].source), "a mismatched pair was recorded"
        assert "match" in panel._breadcrumb.text().lower(), panel._breadcrumb.text()
        return "refused, nothing recorded"
    check("a fluorescence image of the wrong size is refused", _mismatch)

    # --- 4. OPEN an images-only well: the real loaders + the contamination reset --------------
    state = objs["targeting_window"]._state

    def _open_fresh():
        state["labels"] = "PREVIOUS-WELL-LABELS"          # contamination bait
        state["mosaic_cells"] = [{"id": 99}]
        state["nucleus_cell_status"] = {99: "has"}
        state["um_per_px"] = 0.31
        # Writing `labels` marks the session dirty (it is a SAVABLE_KEY), and the swap then raises a
        # modal "discard unsaved changes?" prompt that cannot be answered headlessly. That guard is
        # correct product behaviour; clear the flag so this check exercises the MATERIALIZE path.
        state["_dirty"] = False
        ctl.on_open_well("A3")
        assert state.get("bf_img") is not None, "no brightfield after opening A3"
        assert state["bf_img"].shape[:2] == (240, 320), state["bf_img"].shape
        assert str(state.get("bf_path", "")).endswith("A3_BF.tif"), state.get("bf_path")
        assert state.get("labels") is None, "the previous well's label mask survived"
        assert state.get("mosaic_cells") == [], "the previous well's cells survived"
        assert state.get("nucleus_cell_status") is None, "the previous well's nucleus map survived"
        assert state.get("um_per_px") is None, "the previous well's calibration survived"
        return f"bf {state['bf_img'].shape}, fl loaded={state.get('fl', {}).get('stack') is not None}"
    check("opening an images-only well loads it and leaves no trace of the previous one", _open_fresh)

    def _save_target():
        want = store.bundle_path_for(ctl.get_experiment(), "A3")
        got = state.get("session_path")
        assert got == want, f"save aimed at {got!r}, expected {want!r}"
        return "Save writes into wells/A3.zip"
    check("the ordinary Save is aimed at the well's slot in the folder", _save_target)

    # --- 5. leaving the well writes its comparison record ------------------------------------
    def _view_record():
        router.switch("Experiment")                        # back to the plate = leaving the well
        path = store.view_path_for(ctl.get_experiment(), "A3")
        assert os.path.isfile(path), f"no view record at {path}"
        from raman.session.well_view import read_view_record
        rec = read_view_record(path)
        assert str(rec["well_id"]) == "A3", rec["well_id"]
        assert rec["full_shape"].tolist() == [240, 320], rec["full_shape"].tolist()
        return f"{os.path.getsize(path)} bytes, full_shape={rec['full_shape'].tolist()}"
    check("returning to the plate writes the well's comparison record", _view_record)

    # --- 6. screenshot the Experiment tab -----------------------------------------------------
    def _shot():
        from raman.app import gui_probe
        qtw = objs["viewer"].window._qt_window
        router.switch("Experiment")
        from qtpy.QtWidgets import QApplication
        QApplication.processEvents()
        central = qtw.centralWidget()
        png = os.path.join(OUT, "experiment_tab.png")
        gui_probe.save_grab(central, png, size=(1500, 900))
        assert os.path.getsize(png) > 5000, "screenshot suspiciously small"
        return png
    check("the Experiment tab renders", _shot)


def main():
    os.environ.pop("QT_QPA_PLATFORM", None)     # native platform: real GPU, as gui_capture does
    workdir = tempfile.mkdtemp(prefix="multiwell_verify_")

    import napari
    napari.run = lambda *a, **k: None           # construct, do not enter the blocking loop

    from raman.app import napari_explorer

    def on_ready(objs):
        try:
            run(objs, workdir)
        except Exception as exc:
            RESULTS.append((False, "harness", f"{type(exc).__name__}: {exc}"))
            traceback.print_exc()

    napari_explorer._CAPTURE_READY = on_ready
    saved = sys.argv
    sys.argv = [sys.argv[0]]
    try:
        napari_explorer.main()
    except SystemExit:
        pass
    finally:
        sys.argv = saved

    print("\n" + "=" * 78)
    print("MULTI-WELL VERIFICATION (real app, real images, real load path)")
    print("=" * 78)
    for ok, name, detail in RESULTS:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
        if detail:
            print(f"         {detail}")
    failed = [r for r in RESULTS if not r[0]]
    print("-" * 78)
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed"
          + ("" if not failed else f" — {len(failed)} FAILED"))
    return 1 if (failed or not RESULTS) else 0


if __name__ == "__main__":
    sys.exit(main())
