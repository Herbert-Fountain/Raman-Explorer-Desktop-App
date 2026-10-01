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
MODALS = []                 # (kind, text) of every message box a check reached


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
    # A capture covering two wells, with a genuine left-to-right illumination gradient and EQUAL
    # true cell intensity in both. Any honest correction must report the two wells as equal.
    H, W = 300, 1200
    field = np.tile(1.0 + 2.0 * (np.arange(W) / (W - 1)), (H, 1))
    cap_bf = (field * 120).astype(np.uint16)
    cap_fl = (field * 100).astype(np.uint16)
    for cx in list(range(120, 380, 60)) + list(range(820, 1080, 60)):
        cap_fl[130:170, cx - 20:cx + 20] = (500 * field[150, cx]).astype(np.uint16)
        cap_bf[130:170, cx - 20:cx + 20] = (400 * field[150, cx]).astype(np.uint16)
    cap_bf_p = os.path.join(folder, "capture_BF.tif")
    cap_fl_p = os.path.join(folder, "capture_FL.tif")
    tifffile.imwrite(cap_bf_p, cap_bf)
    tifffile.imwrite(cap_fl_p, cap_fl)
    paths["capture"] = (cap_bf_p, cap_fl_p)

    bad = os.path.join(folder, "wrong_size_FL.tif")
    tifffile.imwrite(bad, np.zeros((100, 100), dtype=np.uint16))
    paths["bad_fl"] = bad
    return paths


def run(objs, workdir):
    from raman.app import experiment_panel as ep
    from raman.session import experiment_store as store

    # No modal may ever be reached headlessly — an unanswerable dialog hangs the run instead of
    # failing it, which is far harder to diagnose. gui_capture patches confirm for the same reason.
    from raman.app import dialogs as _dlg
    _dlg.confirm = lambda *a, **k: True

    # ...and no message box: dialogs.info/warn/error block on an OK nobody can press, so a check that
    # reaches one hung the whole run. Record the text instead; the check then fails on its own assertion.
    def _record_modal(kind):
        def _show(_owner, text, *_a, **_k):
            MODALS.append((kind, str(text)))
            print(f"[modal {kind}] {text}", flush=True)
        return _show
    _dlg.info, _dlg.warn, _dlg.error = (_record_modal("info"), _record_modal("warn"),
                                        _record_modal("error"))

    st0 = objs["targeting_window"]._state
    boot = {"dirty": bool(st0.get("_dirty")), "title": str(objs["viewer"].title)}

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

    # --- 1b. the File menu HANDLER, not just the controller -----------------------------------
    # The original verification called ctl.new_experiment directly and so never touched the menu
    # handler — which is exactly where the shipped crash lived (dialogs.text_input returns a TUPLE,
    # which sailed past a falsiness check and landed in Experiment.name, where QLabel raised).
    def _menu_handler():
        from raman.app import napari_explorer as ne
        from raman.app import dialogs
        from raman.app import experiment_panel as ep

        target = os.path.join(workdir, "Via menu.rexp")
        real_save = dialogs.get_save_file
        dialogs.get_save_file = lambda *a, **k: target
        try:
            new_fn, _open_fn = ne._wire_experiment_file_actions(None, None, None, ctl)
            new_fn()
        finally:
            dialogs.get_save_file = real_save

        exp = ctl.get_experiment()
        assert exp.folder == target, f"the menu handler did not adopt the folder: {exp.folder!r}"
        assert isinstance(exp.name, str), f"name is a {type(exp.name).__name__}, not a string"
        assert exp.name == "Via menu", repr(exp.name)
        # ...and the panel that name goes into must actually build.
        panel = ctl.build_widget()._experiment_panel
        assert panel._title_lbl.text() == "Via menu", panel._title_lbl.text()
        return f"name={exp.name!r} (a {type(exp.name).__name__}), title renders"
    check("File > Save As via the MENU HANDLER yields a usable experiment", _menu_handler)

    def _default_location():
        loc = ctl.default_location()
        assert loc and os.path.isdir(loc), f"sessions dir not resolved: {loc!r}"
        assert "sessions" in loc.replace(chr(92), "/"), loc
        return loc
    check("new experiments default to the session-bundle folder", _default_location)

    def _launch_title():
        """A freshly launched app must not claim unsaved changes: construction seeds defaults under
        savable keys, which fires the dirty hook."""
        # The menu handler above already adopted an experiment, so re-check the launch invariant from
        # the state the app booted with, recorded before anything was created.
        assert boot["dirty"] is False, f"the app booted dirty ({boot['dirty']!r})"
        assert boot["title"] == "Raman Cell Explorer", boot["title"]
        return f"launch title = {boot['title']!r}"
    check("a freshly launched app claims no unsaved changes", _launch_title)

    def _title_names_experiment():
        st = objs["targeting_window"]._state
        assert st.get("experiment_name") == "Via menu", st.get("experiment_name")
        title = str(objs["viewer"].title)
        assert "Via menu" in title, title
        assert "Untitled session" not in title, title
        assert "Unsaved" not in title, f"an experiment with no open well claims unsaved work: {title}"
        return title
    check("the window title names the open experiment", _title_names_experiment)

    # Re-adopt the experiment this run is actually about.
    ctl.open_experiment(exp_folder)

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
        from raman.imaging import fl_slots
        loaded = fl_slots.loaded_cids(state.get("fl") or {})
        assert loaded == ["0"], f"A3's one legacy fluorescence file did not load into the Blue row: {loaded}"
        assert fl_slots.channel(state.get("fl"), "0").get("collapse") == "max", \
            "A3's legacy fluorescence file was not read by the max-merge"
        return f"bf {state['bf_img'].shape}, fluorescence colours loaded={loaded}"
    check("opening an images-only well loads it and leaves no trace of the previous one", _open_fresh)

    def _title_names_well():
        title = str(objs["viewer"].title)
        assert "well A3" in title, title
        assert "A3.zip" not in title, f"the bundle filename leaked into the title: {title}"
        return title
    check("the window title names the open well alongside the experiment", _title_names_well)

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

    # --- 6. a shared multi-well capture, split into two wells --------------------------------
    from raman.session import capture_split as cs

    def _split_capture():
        cap_bf, cap_fl = images["capture"]
        cap_id = cs.register_capture(ctl.get_experiment(), bf=cap_bf, fl=cap_fl)
        cs.assign_regions(ctl.get_experiment(), cap_id,
                          {"C1": (60, 60, 380, 200), "C3": (760, 60, 380, 200)})
        exp = ctl.get_experiment()
        assert exp.well("C1").source["capture"] == exp.well("C3").source["capture"] == cap_id
        assert exp.well_status_of("C1") == "imaged"
        return f"C1 + C3 cut from {cap_id}"
    check("a multi-well capture is split into two wells sharing its id", _split_capture)

    def _open_crop():
        state["_dirty"] = False
        ctl.on_open_well("C1")
        assert state.get("bf_img") is not None, "no brightfield after opening the crop"
        assert state["bf_img"].shape[:2] == (200, 380), state["bf_img"].shape
        # No `crop_origin`: opening a crop states where its pixels came from nowhere in session state.
        # The key is read by targeting_export's frame interlock as the claim "these landmark pixels were
        # measured in the PARENT's frame", which is true only of capture_split.write_slide_wells. Here
        # the well reset cleared the landmarks and the operator clicks them on this crop, so the
        # interlock has to stay on. The well's place in the capture is provenance and is kept in the
        # comparison record (well_view.write_view_record's `origin`) and in ResolvedSource.origin.
        assert state.get("crop_origin") is None, state.get("crop_origin")
        # The capture-scoped illumination model lives only in its colour's channel record. The capture
        # names one legacy fluorescence file, so it is the Blue row's, read by the legacy max-merge.
        from raman.imaging import fl_slots
        fl = state.get("fl") or {}
        assert fl_slots.loaded_cids(fl) == ["0"], fl_slots.loaded_cids(fl)
        assert (fl_slots.channel(fl, "0") or {}).get("collapse") == "max", \
            "the capture's legacy fluorescence file was not read by the max-merge"
        fld = (fl_slots.channel(fl, "0") or {}).get("capture_field")
        assert fld and fld["origin"] == (60, 60), fld
        assert tuple(fld["shape"]) == (300, 1200), fld["shape"]
        assert fld["model"].get("ok"), "the capture-wide illumination model did not fit"
        assert state.get("fl_capture_field") is None, "a well-independent capture model came back"
        return f"crop {state['bf_img'].shape}, Blue capture field over {tuple(fld['shape'])}"
    check("opening a crop reads its region and carries the capture-scoped field", _open_crop)

    def _flatfield_scope():
        """The measurement that justifies the whole design, on the REAL pipeline: correcting the two
        wells with the capture-wide model must pull them together; per-crop must not."""
        from raman.imaging import fl_channels as flc
        cap_fl = tifffile.imread(images["capture"][1]).astype(np.float64)
        parent_model = flc.estimate_flatfield(cap_fl, method="local")
        regions = {"C1": (60, 60, 380, 200), "C3": (760, 60, 380, 200)}
        centres = {"C1": range(120, 380, 60), "C3": range(820, 1080, 60)}
        per_crop, capture_fit = {}, {}
        for well, (x0, y0, w, h) in regions.items():
            cells = [{"id": i, "x": float(cx), "y": 150.0} for i, cx in enumerate(centres[well])]
            raw = {c["id"]: float(cap_fl[150, int(c["x"])]) for c in cells}
            local = [{"id": c["id"], "x": c["x"] - x0, "y": c["y"] - y0} for c in cells]
            crop = cap_fl[y0:y0 + h, x0:x0 + w]
            cm = flc.estimate_flatfield(crop, method="local")
            per_crop[well] = np.mean(list(flc.correct_readouts(dict(raw), local, cm,
                                                               crop.shape[:2]).values()))
            capture_fit[well] = np.mean(list(flc.correct_readouts(
                dict(raw), local, parent_model, cap_fl.shape[:2], origin=(x0, y0)).values()))
        raw_ratio = float(np.mean([cap_fl[150, c] for c in centres["C3"]])
                          / np.mean([cap_fl[150, c] for c in centres["C1"]]))
        pc = per_crop["C3"] / per_crop["C1"]
        cf = capture_fit["C3"] / capture_fit["C1"]
        assert abs(pc - raw_ratio) < 0.05, f"per-crop moved the ratio ({pc:.3f} vs {raw_ratio:.3f})"
        assert cf < pc - 0.2, f"capture-fitted did not pull the wells together ({cf:.3f} vs {pc:.3f})"
        return f"truth 1.000 | raw {raw_ratio:.3f} | per-crop {pc:.3f} | capture-fitted {cf:.3f}"
    check("capture-scoped correction pulls two equal wells together; per-crop does not",
          _flatfield_scope)

    # --- 7. compare wells, with the comparability verdict -------------------------------------
    def _compare():
        from raman.session.well_compare import compare_wells
        router.switch("Experiment")                       # leaving C1 writes its record
        state["_dirty"] = False
        ctl.on_open_well("C3")
        router.switch("Experiment")                       # ...and C3's
        exp = ctl.get_experiment()
        paths = [store.view_path_for(exp, w) for w in ("C1", "C3")]
        for p in paths:
            assert os.path.isfile(p), f"no view record at {p}"
        out = compare_wells(paths)
        verdict = out["comparability"]
        assert verdict["comparable"] is True, verdict["reason"]
        assert [w["well_id"] for w in out["wells"]] == ["C1", "C3"]
        return f"comparable={verdict['comparable']}, ratio={out['ratio']}"
    check("two wells from one capture compare as comparable", _compare)

    def _not_comparable():
        from raman.session.well_compare import compare_wells
        exp = ctl.get_experiment()
        out = compare_wells([store.view_path_for(exp, "A3"), store.view_path_for(exp, "C1")])
        verdict = out["comparability"]
        assert verdict["comparable"] is False, "separately imaged wells must NOT read as comparable"
        return verdict["reason"][:70] + "..."
    check("a separately-imaged well is reported as NOT comparable", _not_comparable)

    # --- 9. save clarity: is it an experiment or a session? -----------------------------------
    def _panel_states_where_it_saves():
        exp = ctl.get_experiment()
        panel2 = ctl.build_widget()._experiment_panel
        text = panel2.save_status_text()
        assert text, "the panel says nothing about where entries are saved"
        assert os.path.basename(str(exp.folder)) in text, text
        return text
    check("the panel states where parameters are saved, before any edit", _panel_states_where_it_saves)

    def _edit_reports_saved():
        panel2 = ctl.build_widget()._experiment_panel
        panel2._plate.select("D1")
        wdg, _kind = panel2._field_inputs["cell_type"]
        wdg.setCurrentText("pHDF")
        panel2._on_field_edit("cell_type")
        text = panel2.save_status_text()
        assert "saved" in text.lower(), text
        # ...and it really is on disk, not merely claimed.
        import json
        raw = json.load(open(os.path.join(str(ctl.get_experiment().folder), "experiment.json"),
                             encoding="utf-8"))
        assert raw["wells"]["D1"]["metadata"]["cell_type"] == "pHDF", raw["wells"].get("D1")
        return f"{text!r} and confirmed on disk"
    check("an edit reports saved AND is on disk", _edit_reports_saved)

    def _save_experiment_confirms():
        status = ctl.save_experiment()
        assert status and status.get("saved") is True, status
        return status["note"]
    check("File > Save Experiment confirms rather than erroring about a brightfield",
          _save_experiment_confirms)

    def _herbs_scenario():
        """Herb's report: load BF/FL in Targeting Setup while an experiment is open, then Save — and be
        prompted to invent a SESSION filename. Inside an experiment the save must go to a WELL."""
        from raman.app import dialogs
        exp = ctl.get_experiment()
        state["session_path"] = None                    # as a fresh direct BF load leaves it
        state["bf_orig_name"] = "A5_BF.tif"             # the operator's own filename
        asked = {}
        real_item, real_confirm = dialogs.choose_item, dialogs.confirm

        def _item(owner, title, label, items, current=0):
            asked["label"] = label
            asked["default"] = items[current]
            return items[current], True                 # accept the suggested well

        dialogs.choose_item = _item
        dialogs.confirm = lambda *a, **k: True
        try:
            aimed = ctl.claim_session_for_well()
        finally:
            dialogs.choose_item, dialogs.confirm = real_item, real_confirm

        assert aimed is True, "the save was not aimed into the experiment"
        assert "which well" in asked["label"].lower(), asked["label"]
        assert asked["default"].startswith("A5"), \
            f"the well was not pre-selected from the filename: {asked['default']!r}"
        want = store.bundle_path_for(exp, "A5")
        assert state.get("session_path") == want, f"{state.get('session_path')!r} != {want!r}"
        return f"asked {asked['label']!r}, suggested {asked['default']!r} -> wells/A5.zip"
    check("a save inside an experiment goes to a WELL, not a new session file", _herbs_scenario)

    def _already_aimed_asks_nothing():
        """Once aimed, a re-save must be silent — no repeat prompt on every Ctrl+S."""
        from raman.app import dialogs
        real = dialogs.choose_item
        dialogs.choose_item = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("asked again for an already-aimed save"))
        try:
            assert ctl.claim_session_for_well() is True
        finally:
            dialogs.choose_item = real
        return "no repeat prompt"
    check("an already-aimed save does not ask again", _already_aimed_asks_nothing)

    def _no_experiment_falls_back():
        """With no experiment open the plain single-session workflow must be untouched."""
        import types as _types
        from raman.app import napari_explorer as ne
        assert ne._aim_save_at_experiment({"fn": None}) is False
        assert ne._aim_save_at_experiment({"fn": lambda: False}) is False
        boom = {"fn": lambda: (_ for _ in ()).throw(RuntimeError("x"))}
        assert ne._aim_save_at_experiment(boom) is False, "a failure must not block Save-As"
        return "falls back to the ordinary Save As"
    check("with no experiment open the session workflow is unchanged", _no_experiment_falls_back)

    # --- 10. the tabs follow the selected well ------------------------------------------------
    def _tabs_follow_selection():
        """Herb's report: enter A1's details, select A3, click Targeting Setup — and see A1's images.
        Selecting a well then switching tabs must land on THAT well."""
        exp = ctl.get_experiment()
        panel3 = ctl.build_widget()._experiment_panel

        state["_dirty"] = False
        ctl.on_open_well("A1")                       # A1 is active and showing
        assert exp.active_well_id == "A1", exp.active_well_id
        a1_bf = str(state.get("bf_path") or "")
        assert a1_bf.endswith("A1_BF.tif"), a1_bf

        panel3._plate.select("A3")                   # ...operator picks A3 on the plate
        state["_dirty"] = False                      # (the modal dirty prompt cannot be answered here)
        router.switch("Targeting Setup")             # ...and clicks another tab

        assert exp.active_well_id == "A3", \
            f"the tab did not follow the selection: still on {exp.active_well_id}"
        now = str(state.get("bf_path") or "")
        assert now.endswith("A3_BF.tif"), f"showing {now!r}, expected A3's brightfield"
        return f"selected A3 -> Targeting Setup shows {os.path.basename(now)}"
    check("selecting a well then switching tabs lands on THAT well", _tabs_follow_selection)

    def _empty_well_opens_clean():
        """The other half of the report: how do you give a well its images? Select it and go — an empty
        well opens as a clean workspace belonging to it, with nothing of the previous well left."""
        exp = ctl.get_experiment()
        panel3 = ctl.build_widget()._experiment_panel
        assert exp.well_status_of("D3") in ("empty", "configured"), exp.well_status_of("D3")
        panel3._plate.select("D3")
        state["_dirty"] = False
        router.switch("Targeting Setup")
        assert exp.active_well_id == "D3", exp.active_well_id
        assert state.get("bf_img") is None, "the previous well's image survived into an empty well"
        assert state.get("mosaic_cells") == [], "the previous well's cells survived"
        assert state.get("labels") is None
        # ...and a save now goes to D3, not to a loose session file.
        assert str(state.get("session_path") or "").endswith("D3.zip"), state.get("session_path")
        return "clean workspace, save aimed at wells/D3.zip"
    check("an empty well opens as a clean workspace aimed at itself", _empty_well_opens_clean)

    def _staying_on_the_same_well_is_free():
        """No swap when the selection already IS the active well — otherwise every tab click would
        re-materialize the well."""
        exp = ctl.get_experiment()
        before = exp.active_well_id
        state["_dirty"] = False
        router.switch("Explore")
        router.switch("Targeting Setup")
        assert exp.active_well_id == before
        return f"stayed on {before}"
    check("switching tabs without changing the selection re-opens nothing",
          _staying_on_the_same_well_is_free)

    def _no_stale_overlays_on_the_new_well():
        """Herb's report: switch from a segmented A1 to A3, add A3's brightfield, and A1's cell dots
        and blank markers are still drawn on top. Asserts the CANVAS, not the state — the state was
        already correct when this shipped, which is exactly why nothing caught it."""
        tw = objs["targeting_window"]
        exp = ctl.get_experiment()

        state["_dirty"] = False
        # A well that really has images: crop well C1's are recorded directly by the capture split, so this
        # check does not depend on Set Up Well. Opened with no images, every image assertion below would
        # pass without looking at anything.
        ctl.on_open_well("C1")
        assert getattr(tw._bf_item, "image", None) is not None, "premise: C1's bright field is not drawn"
        # Every colour's overview AND zoom-detail item, from construction; a missing colour here would let
        # the image check below pass without looking at it.
        fl_images = [it for d in (tw._fl_items, tw._fl_details) for it in d.values()]
        assert set(tw._fl_items) == set(tw._fl_details) == {"0", "1", "2"}, \
            (sorted(tw._fl_items), sorted(tw._fl_details))
        assert getattr(tw._fl_items["0"], "image", None) is not None, \
            "premise: C1's Blue fluorescence is not drawn"
        state["mosaic_cells"] = [{"id": i, "x": 20.0 + i * 3, "y": 30.0} for i in range(12)]
        state["blank_px"] = [[10.0 + i * 5, 60.0] for i in range(6)]
        tw._show_mosaic_cells()
        tw._refresh_blank_overlay()

        def drawn(item_name):
            item = getattr(tw, item_name, None)
            try:
                xs = item.getData()[0]
            except Exception:
                return 0
            return 0 if xs is None else len(xs)

        assert drawn("_mosaic_cells_item") == 12, "the setup did not actually draw anything"
        before = (drawn("_mosaic_cells_item"), drawn("_ts_blanks"))

        state["_dirty"] = False
        ctl.on_open_well("D5")                            # an untouched, empty well
        after = (drawn("_mosaic_cells_item"), drawn("_ts_blanks"))
        assert after == (0, 0), (
            f"the previous well's overlays are still drawn on the new well: cells/blanks {after}")

        # ...and the IMAGES themselves, which is what the operator actually sees first. A pyqtgraph
        # ImageItem keeps its pixels; the state being empty behind it changes nothing on screen.
        def shown(name):
            return getattr(getattr(tw, name, None), "image", None) is not None

        assert not shown("_bf_item"), "the previous well's brightfield is still displayed"
        assert not any(getattr(it, "image", None) is not None for it in fl_images), \
            "the previous well's fluorescence is still displayed"
        assert not shown("_bf_detail"), "the previous well's zoom-detail pixels are still displayed"
        assert tw._lbl_bf_filename.text() == "(no file loaded)", tw._lbl_bf_filename.text()
        rows = tw._fl_row_widgets
        assert set(rows) == {"0", "1", "2"}, sorted(rows)
        assert all(r["file"].text() == "(no file loaded)" for r in rows.values()), \
            {cid: r["file"].text() for cid, r in rows.items()}
        return f"cells+blanks {before} -> {after}; images and filenames cleared"
    check("opening another well leaves no overlays drawn from the previous one",
          _no_stale_overlays_on_the_new_well)

    # --- 11. screenshot the Experiment tab ----------------------------------------------------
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
    for kind, text in MODALS:
        print(f"  [modal {kind}] {text}")
    failed = [r for r in RESULTS if not r[0]]
    print("-" * 78)
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed"
          + ("" if not failed else f" — {len(failed)} FAILED"))
    return 1 if (failed or not RESULTS) else 0


if __name__ == "__main__":
    sys.exit(main())
