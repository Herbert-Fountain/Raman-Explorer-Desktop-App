"""gui_capture.py — a headless "contact sheet" of the whole app, from a real session, in ONE run.

Boots the REAL, fully-wired app (via napari_explorer.main() with napari.run() patched out and the
capture-ready seam registered), loads a real session bundle, then drives every window mode through the
actual ModeRouter and screenshots each panel + the napari GL canvas — writing all PNGs, widget trees,
and a report.md into an output dir. Designed so one invocation captures everything the reviewer needs,
with no window ever appearing on screen (WA_DontShowOnScreen).

    .venv\\Scripts\\python.exe -B -m raman.app.gui_capture --session data/targeting/sessions/Save_Session_21_Date_7_7_26.zip --out out/gui

Everything here is test-support; it never runs in the app's normal path.
"""
import argparse
import os
import sys
import time
import traceback


# Central-widget modes to capture — the four user-facing full-window modes. (The old dock modes
# Setup/Analysis and the bare napari canvas they exposed were removed; no live mode shows the canvas.)
CENTRAL_MODES = ["Experiment", "Targeting Setup", "Explore", "Results", "Machine Learning", "Help", "Zoom Figure"]


def _grab_and_tree(gp, widget, base_path, rec):
    """Screenshot ``widget`` to ``<base>.png`` and dump its widget tree to ``<base>.tree.txt``; fill rec."""
    png = base_path + ".png"
    _p, size = gp.save_grab(widget, png)
    rec["png"], rec["size"] = png, size
    tp = base_path + ".tree.txt"
    with open(tp, "w", encoding="utf-8") as f:
        f.write(gp.tree(widget))
    rec["tree"] = tp


# ---- interaction scenarios: named sequences that DRIVE the app and capture the reaction ----------
# Each takes (objs, out_dir, settle_ms, cap) and captures one or more named frames via cap(). Run with
# `--scenario <name>` (or run_capture(..., scenario=<name>)); goldens for these live in gui_golden/.
def _scenario_band_a_1700(objs, out_dir, settle_ms, cap):
    """Explore -> set Band A center 1440 -> 1700; the two-band scatter x-axis relabels to
    '1700 +/- 50 cm-1'. Pins that reactive spinbox->axis behaviour."""
    from raman.app import gui_probe as gp
    from qtpy.QtWidgets import QAbstractSpinBox
    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window

    def _do(rec):
        router.switch("Explore")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        spin = gp.find(central, QAbstractSpinBox, value=1440)
        if spin is None:
            raise RuntimeError("Band A spinbox (value 1440) not found on Explore")
        gp.set_value(spin, 1700)
        gp.settle(1500)
        _grab_and_tree(gp, central, os.path.join(out_dir, "explore_band_a_1700"), rec)

    cap("explore_band_a_1700", "scenario", _do)


def _band_plan_fingerprint(bp):
    """Deterministic, JSON-serializable summary of a computed focal-band plan — the scientific
    output of _compute_band_plan + _gated_cells_for_banding. All lists/dicts sorted so it is
    stable run-to-run (the band math is pure — no RNG); the transform is fingerprinted by applying
    it to fixed points rather than depending on its repr."""
    if bp is None:
        return {"band_plan": None}

    def rnd(x):
        try:
            return round(float(x), 4)
        except Exception:
            return None
    import hashlib

    def _h(obj):
        return hashlib.sha256(repr(obj).encode("utf-8")).hexdigest()
    # Canonical (sorted) forms of the per-cell dicts. These grow O(n_cells), so we HASH them rather
    # than embed them — the golden then stays small + scalable to 10-100x cells (the earlier version
    # inlined all ~5k cell ids → ~600 KB). Human-readable scalars + per-band COUNTS + a small sample
    # are kept so a drift diff is still legible before you reach for the hashes.
    band_cells = {str(k): sorted(int(c) for c in v) for k, v in sorted((bp.get("band_cells") or {}).items())}
    cell_band = {str(k): int(v) for k, v in sorted((bp.get("cell_band") or {}).items())}
    cell_group = {str(k): str(v) for k, v in sorted((bp.get("cell_group") or {}).items())}
    band_blanks = {str(k): sorted(int(p) for p in v) for k, v in sorted((bp.get("band_blanks") or {}).items())}
    cell_ids = sorted(int(c) for c in (bp.get("cell_ids") or []))
    plan = bp.get("plan")
    try:
        import numpy as _np
        from raman.imaging.registration import apply_similarity as _ap
        _pts = _np.array([[0.0, 0.0], [1000.0, 0.0], [0.0, 1000.0], [1234.5, 678.9]])
        tsig = [[rnd(a), rnd(b)] for a, b in _ap(bp["transform"], _pts).tolist()]
    except Exception as _e:
        tsig = f"ERR:{_e}"
    return {
        "n_bands": int(bp.get("n_bands", -1)),
        "n_raw_bins": int(bp.get("n_raw_bins", -1)),
        "tolerance_um": rnd(bp.get("tolerance_um")),
        "z0_um": rnd(bp.get("z0_um")),
        "n_cells": len(bp.get("cells") or []),
        "blank_stg_n": len(bp.get("blank_stg") or []),
        "blank_ids_snap": [int(x) for x in (bp.get("blank_ids_snap") or [])],
        "plan_n_bands": (int(plan.n_bands) if plan is not None else None),
        "plan_extrapolated": (sorted(int(i) for i in plan.extrapolated_indices)
                              if plan is not None else None),
        "transform_sig": tsig,
        # small, human-readable: per-band cell/blank COUNTS + n cell-group tags + a 5-entry sample
        "band_cell_counts": {k: len(v) for k, v in band_cells.items()},
        "band_blank_counts": {k: len(v) for k, v in band_blanks.items()},
        "n_cell_group": len(cell_group),
        "cell_band_sample": dict(list(cell_band.items())[:5]),
        # hashes pin the FULL per-cell assignment content (O(1) size, scales to any n_cells)
        "band_cells_sha256": _h(band_cells),
        "cell_band_sha256": _h(cell_band),
        "cell_ids_sha256": _h(cell_ids),
        "cell_group_sha256": _h(cell_group),
        "band_blanks_sha256": _h(band_blanks),
    }


def _scenario_compute_bands(objs, out_dir, settle_ms, cap):
    """Targeting Setup -> click 'Compute bands' (auto-confirming the recompute dialog) -> pin the
    resulting focal-band-plan fingerprint (n_bands, per-band cell ids, cell->band, transform, blank
    binning) to `band_compute_fingerprint.json`, plus a PNG/tree of the computed panel. Guards the
    acquisition paths `_compute_band_plan` + `_gated_cells_for_banding` end-to-end — the static tour
    only loads a session (which restores a stored plan; it never recomputes)."""
    import json
    from raman.app import gui_probe as gp
    from qtpy.QtWidgets import QPushButton, QMessageBox
    from raman.app import dialogs as _dialogs
    _dialogs.confirm = lambda *a, **k: True   # auto-confirm recompute (themed boxes route through dialogs.*)
    router = objs["mode_router"]
    shared = objs["targeting_shared"]
    qtw = objs["viewer"].window._qt_window

    def _do(rec):
        router.switch("Targeting Setup")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        btn = gp.find(central, QPushButton, text="Compute bands")
        if btn is None:
            raise RuntimeError("'Compute bands' button not found on Targeting Setup")
        gp.click(btn)
        gp.settle(settle_ms)
        bp = (shared.get("state") or {}).get("band_plan")
        with open(os.path.join(out_dir, "band_compute_fingerprint.json"), "w", encoding="utf-8") as f:
            json.dump(_band_plan_fingerprint(bp), f, indent=2, sort_keys=True)
        _grab_and_tree(gp, central, os.path.join(out_dir, "targeting_bands_computed"), rec)

    cap("targeting_bands_computed", "scenario", _do)


def _export_fingerprint(summary, csv_path, point_list_path):
    """Deterministic summary of a gated WITec point-list export: the human-readable summary string
    plus hashes of the written point list (headerless CSV, ALL rows). Both a SORTED-rows hash (catches
    any coordinate change) and an ORDER-sensitive hash (catches a reordering — a WITec list's row order
    IS the stage-visit sequence + blank interleave, which matters for background-subtraction timing).
    The full coordinates are pinned via the hashes, keeping the golden small."""
    import hashlib
    import csv as _csv
    fp = {"summary": summary, "point_list_path": os.path.basename(point_list_path or "")}
    if not csv_path or not os.path.exists(csv_path):
        fp["csv"] = None
        return fp
    rows = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        for r in _csv.reader(f):
            rows.append(tuple(r))

    def _norm(r):
        out = []
        for v in r:
            try:
                out.append(f"{float(v):.4f}")
            except Exception:
                out.append(str(v))
        return tuple(out)
    normed = [_norm(r) for r in rows]
    fp["csv"] = {
        "n_points": len(rows),
        "n_cols": (len(rows[0]) if rows else 0),
        "sorted_sha256": hashlib.sha256(repr(sorted(normed)).encode("utf-8")).hexdigest(),
        "order_sha256": hashlib.sha256(repr(normed).encode("utf-8")).hexdigest(),
        "first5": [list(r) for r in rows[:5]],
        "last5": [list(r) for r in rows[-5:]],
    }
    return fp


def _scenario_export_gated(objs, out_dir, settle_ms, cap):
    """Targeting Setup -> point the Output CSV at a temp file -> trigger the gated WITec point-list
    export (`targeting_shared['export_targets']` == `_export_with_confirm`) -> pin its summary + a
    hash of the written point list. Guards the acquisition EXPORT path end-to-end; the static tour
    loads a session but never exports."""
    import json
    from raman.app import gui_probe as gp
    from qtpy.QtWidgets import QLineEdit, QMessageBox
    from raman.app import dialogs as _dialogs
    # The export now goes through _export_with_confirm; auto-confirm the
    # hull-drop dialog (this real session has cells outside the fiducial hull).
    _dialogs.confirm = lambda *a, **k: True
    router = objs["mode_router"]
    shared = objs["targeting_shared"]
    qtw = objs["viewer"].window._qt_window
    out_csv = os.path.join(out_dir, "exported_point_list.csv")

    def _do(rec):
        router.switch("Targeting Setup")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        edit = None
        for w in central.findChildren(QLineEdit):
            try:
                if w.placeholderText().strip() == "output/point_list.csv":
                    edit = w
                    break
            except Exception:
                pass
        if edit is None:
            raise RuntimeError("Output CSV line-edit not found on Targeting Setup")
        edit.setText(out_csv)
        gp.settle(200)
        fn = shared.get("export_targets")
        if fn is None:
            raise RuntimeError("targeting_shared['export_targets'] not registered")
        summary = fn()
        gp.settle(300)
        with open(os.path.join(out_dir, "export_gated_fingerprint.json"), "w", encoding="utf-8") as f:
            json.dump(_export_fingerprint(summary, out_csv,
                                          (shared.get("state") or {}).get("point_list_path")),
                      f, indent=2, sort_keys=True)
        _grab_and_tree(gp, central, os.path.join(out_dir, "targeting_export_gated"), rec)

    cap("targeting_export_gated", "scenario", _do)


def _save_session_fingerprint(data):
    """Fingerprint the `data` dict that `_save_session` assembles and hands to
    `session_io.write_session_zip` — the manifest (every acquisition parameter read off a widget)
    plus the exact artifact selection.

    We fingerprint `data`, not the written zip: the zip is a deterministic function of `data` and
    `session_io`, while the zip file itself embeds mtimes and a `created` timestamp, so it can never
    be byte-compared across runs. `data` IS what the save path produces.

    Three classes of value are deliberately excluded, each for a measured reason:

      * `created` — wall-clock timestamp.
      * the extracted-image temp NAMES (`bf_path`, each `fl_members[i].path`, `bright_field.filename`,
        …) — a session load extracts into a fresh randomly-named scratch dir every time, so the name is
        per-run. Their PRESENCE is pinned; their random name is not. (Each fluorescence color's
        manifest `filename` is its ORIGINAL name since schema v4, so it is pinned.)
      * `results_snapshot` / `results_csv` — these carry PCA coordinates, and PCA here is **not
        bit-reproducible**: running the identical code twice moves PC1/PC2 by up to 6.2e-15 absolute
        (threaded/randomized SVD). Measured, not assumed — see the 2026-07-10 notebook entry. They are
        a recomputable cache, not acquired data. `cluster_kmeans3`, `band_a`, `band_b`, `area` and
        `ids` ARE bit-identical across runs, so those stay pinned via `results_snapshot_stable`.
    """
    import hashlib
    import json as _json
    import numpy as _np

    # Anything bigger than this is HASHED rather than enumerated. A session carries a 4 MB
    # mosaic-cells CSV and a per-point spectra dict with thousands of arrays; inlining them made a
    # 7.8 MB golden. A rolling hash over the canonical sub-fingerprints is just as order- and
    # content-sensitive, and keeps the golden human-readable.
    _BIG_STR = 200
    _BIG_CONTAINER = 24

    def _h(b):
        return hashlib.sha256(b).hexdigest()[:32]

    def _hjson(o):
        return _h(_json.dumps(o, sort_keys=True, separators=(",", ":"), default=str).encode())

    def _fp(v, depth=0):
        if depth > 6:
            return "<deep>"
        if v is None or isinstance(v, (bool, int)):
            return v
        if isinstance(v, float):
            return round(v, 12)
        if isinstance(v, str):
            if os.path.isabs(v) or "\\" in v:
                return "<path>" + os.path.basename(v)
            return {"len": len(v), "sha256": _h(v.encode())} if len(v) > _BIG_STR else v
        if isinstance(v, _np.ndarray):
            a = _np.ascontiguousarray(v)
            if a.dtype == object:
                # An object-dtype array stores PyObject POINTERS, and their raw bytes are the
                # objects' addresses — which vary per process (e.g. the interned "" is at a
                # different address each run), so hashing memoryview bytes is NOT reproducible.
                # Hash the CONTENT instead. (Surfaced 2026-07-11 by the save-session `group`
                # column — 2044 identical empty strings whose pointer-hash still drifted.)
                return {"dtype": str(a.dtype), "shape": list(a.shape),
                        "sha256": _h(_json.dumps(a.tolist(), default=str,
                                                 separators=(",", ":")).encode())}
            if a.dtype.kind == "f":
                # FLOAT arrays: hashing raw bytes is NOT reproducible across MACHINES — cross-machine
                # BLAS gives ~1e-15 relative last-bit differences (e.g. cell `area` ∝ um_per_px², and
                # um_per_px comes from a least-squares landmark fit), which flip the byte hash between
                # Windows and a Linux cloud runner. Round to 6 dp — far below any real signal but many
                # orders above the drift — then hash the ROUNDED values (like the scalar path's
                # round(v, 12)). Cross-OS stable AND still catches real numeric regressions (> 1e-6).
                return {"dtype": str(a.dtype), "shape": list(a.shape),
                        "sha256": _h(_json.dumps(_np.round(a, 6).tolist(), default=str,
                                                 separators=(",", ":")).encode())}
            return {"dtype": str(a.dtype), "shape": list(a.shape), "sha256": _h(memoryview(a).cast("B"))}
        if isinstance(v, (bytes, bytearray)):
            return {"len": len(v), "sha256": _h(bytes(v))}
        if isinstance(v, dict):
            items = {str(k): _fp(v[k], depth + 1) for k in sorted(v, key=str)}
            return items if len(items) <= _BIG_CONTAINER else {"n": len(items), "sha256": _hjson(items)}
        if isinstance(v, (list, tuple)):
            items = [_fp(x, depth + 1) for x in v]
            return items if len(items) <= _BIG_CONTAINER else {"n": len(items), "sha256": _hjson(items)}
        if hasattr(v, "__dataclass_fields__"):          # MergedResult (the acquired Raman)
            import dataclasses
            return {"__dataclass__": type(v).__name__,
                    **{f.name: _fp(getattr(v, f.name), depth + 1)
                       for f in sorted(dataclasses.fields(v), key=lambda f: f.name)}}
        return {"type": type(v).__name__}

    VOLATILE_PATHS = {"bf_path", "point_list_path", "scan_path",
                      "exclusions_log_path", "results_emb_path", "zip_path"}
    NONDETERMINISTIC = {"results_snapshot", "results_csv", "exclusions_log_bytes"}   # the log has timestamps

    manifest = {k: v for k, v in (data.get("manifest") or {}).items() if k != "created"}
    for _sec in ("bright_field",):                      # drop the per-run extracted temp name
        if isinstance(manifest.get(_sec), dict):
            manifest[_sec] = {k: v for k, v in manifest[_sec].items() if k != "filename"}

    artifacts = {}
    for k, v in data.items():
        if k == "manifest" or k in NONDETERMINISTIC:
            continue
        if k == "fl_members":
            # One member per fluorescence color. After a session load each `path` is a randomly named
            # scratch extract, so only its PRESENCE is pinned; the color and member name are stable.
            artifacts[k] = [{"cid": m.get("cid"), "stored_as": m.get("stored_as"),
                             "path": ("<present>" if m.get("path") else "<absent>")}
                            for m in (v or [])]
            continue
        artifacts[k] = ("<present>" if v else "<absent>") if k in VOLATILE_PATHS else _fp(v)

    snap = data.get("results_snapshot") or {}
    # Routed through the SAME `rename_embedding_keys` seam as results.csv and the bundled
    # results.npz so the three cannot drift on what a column is called. It is the identity map
    # today: for one day it appended the substrate verdict, and a `substrate_verdict` key was
    # pinned beside it; both were removed on 2026-07-22 at the operator's request, and this golden
    # was re-blessed for exactly that (the leaf hashes are unchanged — only the names).
    from raman.analysis.results_snapshot import rename_embedding_keys as _ren_emb
    _keys = [k for k in sorted(snap)
             if k in ("ids", "band_a", "band_b", "area", "cluster_kmeans3", "group", "area_label")]
    _ren = _ren_emb(snap, _keys)
    stable = {_ren[k]: _fp(snap[k]) for k in _keys}

    return {"data_keys": sorted(data),
            "manifest": _fp(manifest),
            "artifacts": artifacts,
            "results_snapshot_stable": stable}


def _scenario_save_session(objs, out_dir, settle_ms, cap):
    """Drive the REAL Save Session entry point (`targeting_session_ops['save']`) and pin the `data`
    dict it assembles. Guards the session-save path: every acquisition parameter read off a widget
    into the manifest, and the exact set of artifacts bundled.

    The write itself is intercepted rather than performed — a real save writes a 1.65 GB zip, and the
    thing under guard is what `_save_session` PRODUCES, not `session_io`'s (separately tested) writer.
    The file dialog is answered non-interactively.
    """
    import json
    from raman.app import gui_probe as gp
    from raman.targeting import targeting_window as tw
    from qtpy.QtWidgets import QFileDialog

    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window
    captured = {}

    def _run_save(seq):
        """Drive the real Save entry point once; return the `data` dict it assembled."""
        orig_write = tw.TargetingWindow._write_session_zip
        orig_dlg = QFileDialog.getSaveFileName

        def _intercept(self, data):
            captured["win"] = self          # the live TargetingWindow, for the binding probe
            captured[seq] = data

        tw.TargetingWindow._write_session_zip = _intercept
        QFileDialog.getSaveFileName = staticmethod(
            lambda *a, **k: (os.path.join(out_dir, f"probe_session_{seq}.zip"), ""))
        try:
            save = (objs["targeting_session_ops"] or {}).get("save")
            if save is None:
                raise RuntimeError("targeting_session_ops['save'] not registered")
            save()
            gp.settle(max(settle_ms, 3000))     # the save dispatches to a worker thread
        finally:
            tw.TargetingWindow._write_session_zip = orig_write
            QFileDialog.getSaveFileName = orig_dlg
        if captured.get(seq) is None:
            raise RuntimeError(f"Save Session ({seq}) never reached _write_session_zip")
        return captured[seq]

    def _do(rec):
        router.switch("Targeting Setup")
        gp.settle(settle_ms)

        # --- phase 1: the real session's values -> pin the manifest + every artifact ---
        data = _run_save("real")
        with open(os.path.join(out_dir, "save_session_fingerprint.json"), "w", encoding="utf-8") as f:
            json.dump(_save_session_fingerprint(data), f, indent=2, sort_keys=True)

        # --- phase 2: the WIDGET-BINDING probe ---------------------------------------------
        # Phase 1 pins VALUES, and values cannot detect a cross-binding between two widgets that
        # happen to hold the same number. In the real session `acq_accumulations` and
        # `points_per_cell` are BOTH 5, so `self._accum_spin = pts_per_cell_spin` would sail
        # through phase 1 and silently write a wrong accumulation count into every saved session.
        #
        # So: give every acquisition widget a DISTINCT value, save again, and pin what the manifest
        # reports. Now an alias (two attributes, one widget) loses one value to last-write-wins, and
        # a read-site swap (a manifest field reading the wrong attribute) reports its neighbour's
        # number. Either way the golden moves. Phase 1 covers the remaining case — an attribute bound
        # to an unrelated widget — because `_restore_params` writes the *local* widget, so the
        # restored value would never reach the manifest.
        # `_save_session` refuses to start while a save is in flight. Phase 1's `_on_done` clears the
        # flag, but the write was intercepted, so clear it defensively before driving the button again.
        state = (objs["targeting_shared"] or {}).get("state")
        if state is not None:
            state["_saving"] = False
        win = captured["win"]
        probes = [("_pxsz_spin", 0.137), ("_blank_spin", 13), ("_pts_per_cell_spin", 7),
                  ("_focal_tile_spin", 17), ("_laser_power_spin", 3.5),
                  ("_integration_spin", 2.25), ("_accum_spin", 9)]
        for attr, val in probes:
            getattr(win, attr).setValue(val)
        gp.settle(300)

        data2 = _run_save("probe")
        m2 = data2["manifest"]
        binding = {
            "probe_values": {a: v for a, v in probes},
            "manifest_reports": {
                "pixel_size_um": m2["pixel_size_um"],
                "blanks": m2["blanks"],
                "points_per_cell": m2["points_per_cell"],
                "focal_tile_um": m2["focal_tile_um"],
                "laser_power_mw": m2["laser_power_mw"],
                "acq_integration_s": m2["acq_integration_s"],
                "acq_accumulations": m2["acq_accumulations"],
            },
            "all_distinct": len(set(v for _, v in probes)) == len(probes),
        }
        with open(os.path.join(out_dir, "save_session_binding.json"), "w", encoding="utf-8") as f:
            json.dump(binding, f, indent=2, sort_keys=True)

        central = qtw.centralWidget()
        if central is None:
            raise RuntimeError("no central widget after switch")
        _grab_and_tree(gp, central, os.path.join(out_dir, "targeting_save_session"), rec)

    cap("targeting_save_session", "scenario", _do)


def _readouts_fingerprint(cells):
    """Deterministic summary of the per-cell fluorescence readouts written by `_on_compute_readouts`.

    These are SCIENTIFIC output, not decoration: the FL intensity per cell is what the gate thresholds
    on, so it decides which cells end up in the WITec point list. Keyed by the stable channel id
    (plane index), never the mutable channel name. The full (cell_id, channel, value) table is hashed
    rather than embedded so the golden stays small and scales with cell count; scalars and a 5-row
    sample are kept so a drift diff is legible before you reach for the hash.
    """
    import hashlib
    import json as _json
    rows = []
    for c in cells:
        cid = c.get("id")
        for k, v in sorted((c.get("fl") or {}).items()):
            rows.append((int(cid), str(k), None if v != v else float(v)))   # v != v  ->  NaN
    rows.sort()
    blob = _json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
    vals = [r[2] for r in rows if r[2] is not None]
    return {
        "n_cells": len(cells),
        "n_readouts": len(rows),
        "n_nan": sum(1 for r in rows if r[2] is None),
        "channels": sorted({r[1] for r in rows}),
        "readouts_sha256": hashlib.sha256(blob).hexdigest(),
        "min": (round(min(vals), 9) if vals else None),
        "max": (round(max(vals), 9) if vals else None),
        "mean": (round(sum(vals) / len(vals), 9) if vals else None),
        "sample": [list(r) for r in rows[:5]],
    }


def _scenario_compute_readouts(objs, out_dir, settle_ms, cap):
    """Targeting Setup -> click 'Compute per-cell readouts' -> pin every per-cell FL intensity.

    Guards `_on_compute_readouts` (converted to a method in B2.20) together with
    `fl_channels.compute_cell_readouts` / `estimate_flatfield` / `correct_readouts`. These numbers feed
    the FL gate, hence the acquisition point list — a silent change here changes which cells are measured.
    The session's stored readouts are cleared first, so what is pinned is what THIS click computed, not
    what the bundle happened to carry.
    """
    import json
    from raman.app import gui_probe as gp
    from qtpy.QtWidgets import QPushButton
    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window
    state = objs["targeting_shared"]["state"]

    def _do(rec):
        router.switch("Targeting Setup")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        btn = gp.find(central, QPushButton, text="Compute per-cell readouts")
        if btn is None:
            raise RuntimeError("'Compute per-cell readouts' button not found on Targeting Setup")
        cells = state.get("mosaic_cells") or []
        for c in cells:
            c.pop("fl", None)                    # pin the computation, not the restored values
        gp.click(btn)
        gp.settle(max(settle_ms, 6000))          # deliberately runs on the main thread; can be slow
        with open(os.path.join(out_dir, "compute_readouts_fingerprint.json"), "w", encoding="utf-8") as f:
            json.dump(_readouts_fingerprint(cells), f, indent=2, sort_keys=True)
        _grab_and_tree(gp, central, os.path.join(out_dir, "targeting_compute_readouts"), rec)

    cap("targeting_compute_readouts", "scenario", _do)


def _exclusion_fingerprint(state, log_path, target, before_ids):
    """Deterministic summary of ONE manual cell exclusion: the audit-trail rows plus the resulting
    excluded-cell set.

    The exclusions audit trail is data integrity, not bookkeeping: an excluded cell must drop out of ALL
    downstream analysis (`analysis_ingest` is the choke-point), and the log records which cell, where, how
    big, by what action and reason, and crucially whether it had already been MEASURED on the microscope.

    `timestamp` and `user` are dropped — they are wall-clock and machine identity, inherently per-run.
    Everything else is pinned, including a hash over every row so a change to any historical entry fails.
    """
    import csv as _csv
    import hashlib
    import json as _json
    VOLATILE = ("timestamp", "user")

    log = {"exists": os.path.exists(log_path)}
    if log["exists"]:
        with open(log_path, newline="", encoding="utf-8") as f:
            rows = list(_csv.reader(f))
        if rows:
            header = rows[0]
            keep = [i for i, h in enumerate(header) if h not in VOLATILE]
            stripped = [[r[i] if i < len(r) else "" for i in keep] for r in rows]
            blob = _json.dumps(stripped, sort_keys=True, separators=(",", ":")).encode()
            log.update(n_rows=len(rows) - 1,
                       header_kept=[header[i] for i in keep],
                       rows_sha256=hashlib.sha256(blob).hexdigest(),
                       last_row=stripped[-1] if len(stripped) > 1 else None)
        else:
            log["n_rows"] = 0

    cells = state.get("mosaic_cells") or []
    after_ids = sorted(int(c["id"]) for c in cells if c.get("excluded"))
    return {
        "clicked_cell_id": int(target["id"]),
        "clicked_at": [round(float(target["x"]), 3), round(float(target["y"]), 3)],
        "clicked_excluded": bool(target.get("excluded")),
        "clicked_excl_reason": target.get("excl_reason"),
        "excluded_before": len(before_ids),
        "excluded_after": len(after_ids),
        "newly_excluded": sorted(set(after_ids) - set(before_ids)),
        "audit_log": log,
    }


def _scenario_exclude_cell(objs, out_dir, settle_ms, cap):
    """Turn on exclude mode and fire a REAL `sigMouseClicked` at a deterministically chosen cell's
    centroid, so the actual `_on_plot_mouse_clicked` → `CanvasClickDispatcher` → `_click_exclude` →
    `_toggle_cell_exclusion` → `_append_exclusion_log` chain runs.

    Guards the exclusions audit trail (B2.25). The cell is chosen as the lowest id not already excluded,
    so the target is stable across runs and machines.
    """
    import json
    from raman.app import gui_probe as gp
    import pyqtgraph as _pg
    from raman.targeting import targeting_window as _tw
    from qtpy.QtCore import Qt, QPointF

    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window
    state = objs["targeting_shared"]["state"]

    class _FakeClick:
        """Just enough of pyqtgraph's MouseClickEvent for the real handlers."""
        def __init__(self, scene_pos):
            self._sp = scene_pos
        def button(self):
            return Qt.LeftButton
        def double(self):
            return False
        def scenePos(self):
            return self._sp
        def accept(self):
            pass

    def _do(rec):
        router.switch("Targeting Setup")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        cells = state.get("mosaic_cells") or []
        if not cells:
            raise RuntimeError("session has no mosaic_cells — nothing to exclude")
        target = sorted((c for c in cells if not c.get("excluded")), key=lambda c: int(c["id"]))[0]
        before_ids = sorted(int(c["id"]) for c in cells if c.get("excluded"))

        plots = central.findChildren(_pg.PlotWidget)
        if not plots:
            raise RuntimeError("no PlotWidget on Targeting Setup")
        plot = plots[0]
        vb = plot.getPlotItem().getViewBox()
        state["exclude_mode"] = True
        plot.scene().sigMouseClicked.emit(
            _FakeClick(vb.mapViewToScene(QPointF(float(target["x"]), float(target["y"])))))
        gp.settle(max(settle_ms, 2000))

        fp = _exclusion_fingerprint(state, state.get("exclusions_log_path") or "", target, before_ids)
        with open(os.path.join(out_dir, "exclude_cell_fingerprint.json"), "w", encoding="utf-8") as f:
            json.dump(fp, f, indent=2, sort_keys=True)
        _grab_and_tree(gp, central, os.path.join(out_dir, "targeting_exclude_cell"), rec)

    cap("targeting_exclude_cell", "scenario", _do)


def _merged_result_fingerprint(res):
    """Content fingerprint of a `pointlist_results.MergedResult` — the acquired Raman.

    Hashes the per-cell mean spectra, the wavenumber axis, the cell ids, the gate-group labels and the
    per-point sub-spectra. Arrays are hashed rather than embedded so the golden stays small and scales
    with cell count; a change to a single spectrum value changes the bytes, hence the hash.
    """
    import hashlib
    import numpy as _np

    def _h(b):
        return hashlib.sha256(b).hexdigest()[:32]

    def _arr(a):
        a = _np.ascontiguousarray(a)
        return {"dtype": str(a.dtype), "shape": list(a.shape), "sha256": _h(memoryview(a).cast("B"))}

    if res is None:
        return None
    roll = hashlib.sha256()
    ps = res.point_spectra or {}
    for (kind, cid), subs in sorted(ps.items()):
        for s in sorted(subs):
            roll.update(f"{kind}:{cid}:{s}:".encode())
            roll.update(_np.ascontiguousarray(subs[s]).tobytes())
    return {"spectra": _arr(res.spectra), "wavenumbers": _arr(res.wavenumbers),
            "cell_ids": _arr(res.cell_ids), "groups_n": len(res.groups or {}),
            "groups_sha256": _h(repr(sorted((int(k), str(v))
                                            for k, v in (res.groups or {}).items())).encode()),
            "point_spectra_n": len(ps), "point_spectra_sha256": roll.hexdigest()[:32]}


def _scenario_set_band_results(objs, out_dir, settle_ms, cap):
    """Click the REAL "Load Band Result" button — the ONE per-band importer — and pin what becomes the
    ACTIVE merged Raman analysis source (guards `_set_band_results`, converted in B2.26).

    RE-HOMED 2026-07-22. This scenario used to click the bulk "Load Band Results" (plural) button; that
    button, its multi-select dialog and `_load_band_results` were deleted when import became strictly
    one file per focal band. What it pinned — *which object ends up as the active merged analysis, with
    which generation counter and rebuild token* — is unchanged, so the same fingerprint is now produced
    through the surviving singular loader (`_on_load_band_result` -> `_load_band_result`).

    Two things are real here and one is injected:

    * the FILE is the committed real WITec per-band export (`data/targeting/fixtures/band_09_result.csv`,
      band 09 of this very session's acquisition), so `read_pointlist_result` + `classify_point_names`
      run for real on real instrument bytes — strictly MORE than the old plural scenario, which fed a
      placeholder file the parser never read;
    * `_set_band_results` runs for real: it stores the result, bumps the monotonic generation counter and
      mints the token Explore keys its rebuild on;
    * the MERGE is injected at the `pointlist_results.merge_band_results` boundary and returns the
      session's OWN REAL `MergedResult` (read from its own `band_results.npz`). Nothing is fabricated —
      those are the real acquired spectra — and pinning the same object as before is what keeps this a
      genuine re-home rather than a differently-shaped new test. (The real accumulate-onto-seed merge is
      covered by `test_band_fixture.py` on this same fixture and structurally by `test_band_load_wiring.py`.)
    """
    import json
    from raman.app import gui_probe as gp
    from raman.session import pointlist_results as _plr
    from qtpy.QtWidgets import QPushButton, QFileDialog

    _repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    band_file = os.path.join(_repo, "data", "targeting", "fixtures", "band_09_result.csv")

    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window
    state = objs["targeting_shared"]["state"]

    def _do(rec):
        router.switch("Targeting Setup")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        real = state.get("band_results")
        if real is None:
            raise RuntimeError("session carried no band_results — nothing real to re-ingest")
        if not os.path.exists(band_file):
            raise RuntimeError(f"band-result fixture missing: {band_file}")
        gen_before = int(state.get("band_results_gen", 0))

        orig_merge, orig_dlg = _plr.merge_band_results, QFileDialog.getOpenFileName
        _plr.merge_band_results = lambda paths, **kw: real
        QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (band_file, ""))
        try:
            btn = gp.find(central, QPushButton, text="Load Band Result", exact=True)
            if btn is None:
                raise RuntimeError("'Load Band Result' button not found on Targeting Setup")
            gp.click(btn)
            gp.settle(max(settle_ms, 3000))
        finally:
            _plr.merge_band_results = orig_merge
            QFileDialog.getOpenFileName = orig_dlg

        fp = {"gen_before": gen_before,
              "gen_after": int(state.get("band_results_gen", 0)),
              "token": state.get("band_results_token") or "",
              "active_is_the_injected_result": state.get("band_results") is real,
              "merged": _merged_result_fingerprint(state.get("band_results"))}
        with open(os.path.join(out_dir, "set_band_results_fingerprint.json"), "w", encoding="utf-8") as f:
            json.dump(fp, f, indent=2, sort_keys=True)
        _grab_and_tree(gp, central, os.path.join(out_dir, "targeting_set_band_results"), rec)

    cap("targeting_set_band_results", "scenario", _do)


def _scenario_zoom_lod(objs, out_dir, settle_ms, cap):
    """Zoom the Targeting Setup bright-field view in far enough to trip the level-of-detail crop, and
    pin what lands on the canvas.

    Guards `_lod_update` / `_lod_update_single` (converted to methods in B2.18). Every other scenario
    renders at the default full view, where the LOD path only ever takes its *zoomed-out* branch and
    clears the detail layer — so the crop itself, which is the whole substance of the function, was
    unguarded.

    The image items are found by walking the ViewBox, NOT via `self._bf_detail` / `self._bf_item`.
    That is deliberate: an AST proof cannot show that `self._bf_detail` is the item the builder
    created, so a guard that reached for the attribute would be circular. Walking the scene tests the
    binding as well as the arithmetic.
    """
    import hashlib
    import json
    from raman.app import gui_probe as gp
    import numpy as _np
    import pyqtgraph as _pg
    from qtpy.QtWidgets import QWidget

    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window

    def _do(rec):
        router.switch("Targeting Setup")
        gp.settle(settle_ms)
        central = qtw.centralWidget()

        plots = central.findChildren(_pg.PlotWidget)
        if not plots:
            raise RuntimeError("no PlotWidget on Targeting Setup")
        vb = plots[0].getPlotItem().getViewBox()

        (vx0, vx1), (vy0, vy1) = vb.viewRange()
        # Zoom to a 1/40th-wide window near the middle: deep enough that the LOD threshold trips on a
        # gigapixel mosaic, and a fixed fraction so the crop is deterministic across machines.
        cx, cy = (vx0 + vx1) / 2.0, (vy0 + vy1) / 2.0
        w, h = (vx1 - vx0) / 40.0, (vy1 - vy0) / 40.0
        vb.setRange(xRange=(cx - w / 2, cx + w / 2), yRange=(cy - h / 2, cy + h / 2), padding=0)
        gp.settle(max(settle_ms, 2500))     # the LOD re-crop runs behind a QTimer

        items = []
        for it in vb.allChildItems():
            if not isinstance(it, _pg.ImageItem):
                continue
            img = it.image
            entry = {"z": float(it.zValue()), "visible": bool(it.isVisible())}
            if img is None:
                entry["image"] = None
            else:
                a = _np.ascontiguousarray(img)
                entry["image"] = {"dtype": str(a.dtype), "shape": list(a.shape),
                                  "sha256": hashlib.sha256(memoryview(a).cast("B")).hexdigest()[:32]}
            r = it.boundingRect()
            entry["rect"] = [round(r.x(), 4), round(r.y(), 4), round(r.width(), 4), round(r.height(), 4)]
            items.append(entry)
        items.sort(key=lambda e: (e["z"], str(e["rect"])))

        detail = [e for e in items if e["image"] is not None]
        fp = {"n_image_items": len(items),
              "n_with_image": len(detail),
              "view_range": [[round(v, 4) for v in r] for r in vb.viewRange()],
              "items": items}
        with open(os.path.join(out_dir, "zoom_lod_fingerprint.json"), "w", encoding="utf-8") as f:
            json.dump(fp, f, indent=2, sort_keys=True)

        _grab_and_tree(gp, central, os.path.join(out_dir, "targeting_zoom_lod"), rec)

    cap("targeting_zoom_lod", "scenario", _do)


def _csv_hash(path):
    """(n_points, order-insensitive sha, order-SENSITIVE sha) for a written point-list CSV.
    Order matters for a WITec list (it is the stage-visit sequence + blank interleave), so both are
    pinned — the sorted hash catches coordinate changes, the ordered hash also catches reorderings."""
    import hashlib
    import csv as _csv
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in _csv.reader(f):
            rows.append(tuple(r))

    def _norm(r):
        out = []
        for v in r:
            try:
                out.append(f"{float(v):.4f}")
            except Exception:
                out.append(str(v))
        return tuple(out)
    normed = [_norm(r) for r in rows]
    return {
        "n_points": len(rows),
        "sorted_sha256": hashlib.sha256(repr(sorted(normed)).encode("utf-8")).hexdigest(),
        "order_sha256": hashlib.sha256(repr(normed).encode("utf-8")).hexdigest(),
    }


def _scenario_export_bands(objs, out_dir, settle_ms, cap):
    """Targeting Setup -> Compute bands -> export EVERY focal band's per-band WITec CSV
    (`_export_one_band`) and pin each written file's summary + hashes. Guards the per-band export writer
    `_export_one_band`, now reached only via the single scope-aware `_export_with_confirm` (band-selected
    scope). Calls the writer directly on the TargetingWindow instance to avoid the button's `_reveal_folder`
    side effect and the modal confirm in a headless run."""
    import os as _os
    import glob as _glob
    import json
    from raman.app import gui_probe as gp
    from qtpy.QtWidgets import QPushButton, QLineEdit, QMessageBox
    from raman.app import dialogs as _dialogs
    _dialogs.confirm = lambda *a, **k: True
    router = objs["mode_router"]
    shared = objs["targeting_shared"]
    qtw = objs["viewer"].window._qt_window
    out_base = _os.path.join(out_dir, "bandexp.csv")

    def _do(rec):
        router.switch("Targeting Setup")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        # point the Output CSV at a temp base so the per-band files land in out_dir
        for w in central.findChildren(QLineEdit):
            try:
                if w.placeholderText().strip() == "output/point_list.csv":
                    w.setText(out_base)
                    break
            except Exception:
                pass
        btn = gp.find(central, QPushButton, text="Compute bands")
        if btn is None:
            raise RuntimeError("'Compute bands' button not found")
        gp.click(btn)
        gp.settle(settle_ms)
        st = shared.get("state") or {}
        bp = st.get("band_plan")
        if bp is None:
            raise RuntimeError("no band_plan after Compute bands")
        win = getattr(shared.get("export_targets"), "__self__", None)
        if win is None:
            raise RuntimeError("could not reach the TargetingWindow instance via export_targets")
        summaries = {}
        for _b in bp["plan"].bands:
            summaries[int(_b.index)] = win._export_one_band(int(_b.index))
        gp.settle(300)
        files = {}
        for p in sorted(_glob.glob(_os.path.splitext(out_base)[0] + "_band_*.csv")):
            files[_os.path.basename(p)] = _csv_hash(p)
        with open(_os.path.join(out_dir, "export_bands_fingerprint.json"), "w", encoding="utf-8") as f:
            json.dump({"n_bands": len(bp["plan"].bands),
                       "summaries": {str(k): v for k, v in sorted(summaries.items())},
                       "files": files}, f, indent=2, sort_keys=True)
        _grab_and_tree(gp, central, os.path.join(out_dir, "targeting_export_bands"), rec)

    cap("targeting_export_bands", "scenario", _do)


def _scenario_coverage(objs, out_dir, settle_ms, cap):
    """Drive the REAL `_apply_scan_from_path` with the committed band-09 WITec fixture and pin the
    resulting coverage tally.

    Guards the coverage/cell-fill path — `_apply_scan_from_path` → `_show_coverage_image` /
    `_render_cell_fills` / `_refresh_cov_counts` — which NO other golden exercises: the session bundle
    carries no scan (`manifest["scan"]` is null), so the "Measured …" QLabel was only ever its constructor
    default `(no scan loaded)` and this whole chain never ran under the golden (CODEBASE_HEALTH P3).

    RE-POINTED 2026-07-22 at the surviving caller. This scenario used to click a "Load Raman Scan File"
    button; that button and its `_load_scan_file` dialog handler were deleted when import became strictly
    one file per focal band. `_apply_scan_from_path` itself SURVIVES — `_restore_scan` calls it on session
    reopen for every archived bundle carrying a `scan.csv` — so the function is invoked directly on the
    TargetingWindow instance (reached, as in `_scenario_export_bands`, through the bridge callback's
    `__self__`) with the SAME argument the button passed. Everything downstream of the dialog is byte-for-
    byte the chain the old scenario drove, so `coverage_fingerprint.json` is unchanged by the re-home; only
    the two lines that opened a file dialog are gone.

    Nothing is fabricated: the fixture is real Save_Session_21 data (band 09, `data/targeting/fixtures/`).
    The session's `point_list_path` is pointed at the fixture point list. The measured-cell ids come from
    parsing the export header; the tally on the label is what `_refresh_cov_counts` computed against the
    session's own segmentation labels.
    """
    import json
    from raman.app import gui_probe as gp
    from raman.session import pointlist_results as _plr
    from qtpy.QtWidgets import QLabel

    _repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # src/raman/app/<mod> -> repo root
    _fix = os.path.join(_repo, "data", "targeting", "fixtures")
    scan_path = os.path.join(_fix, "band_09_result.csv")
    plist_path = os.path.join(_fix, "point_list_band_09.csv")

    router = objs["mode_router"]
    shared = objs["targeting_shared"]
    qtw = objs["viewer"].window._qt_window
    state = objs["targeting_shared"]["state"]

    def _do(rec):
        router.switch("Targeting Setup")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        if state.get("labels") is None:
            raise RuntimeError("session carried no segmentation labels — coverage needs the cell outlines")
        if not (os.path.exists(scan_path) and os.path.exists(plist_path)):
            raise RuntimeError(f"coverage fixtures missing under {_fix}")
        state["point_list_path"] = plist_path      # pair the real fixture point list with the session

        win = getattr(shared.get("export_targets"), "__self__", None)
        if win is None:
            raise RuntimeError("could not reach the TargetingWindow instance via export_targets")
        applied = win._apply_scan_from_path(scan_path)
        if applied is not True:
            raise RuntimeError("_apply_scan_from_path refused the fixture scan — coverage never ran")
        gp.settle(max(settle_ms, 2000))             # _apply_scan_from_path is synchronous

        measured = sorted(int(v) for v in (state.get("measured_ids") or []))
        target = sorted(int(v) for v in _plr.point_list_cell_ids(plist_path))
        lbl = gp.find(central, QLabel, text="Measured:")
        fp = {
            "scan_file": os.path.basename(scan_path),
            "scan_path_basename": os.path.basename(str(state.get("scan_path") or "")),
            "measured_ids": measured,
            "n_measured": len(measured),
            "target_ids": target,
            "n_target": len(target),
            "n_measured_in_target": len(set(measured) & set(target)),
            "cov_args_present": state.get("_cov_args") is not None,
            "coverage_label": (lbl.text() if lbl is not None else None),
        }
        with open(os.path.join(out_dir, "coverage_fingerprint.json"), "w", encoding="utf-8") as f:
            json.dump(fp, f, indent=2, sort_keys=True)
        _grab_and_tree(gp, central, os.path.join(out_dir, "targeting_coverage"), rec)

    cap("targeting_coverage", "scenario", _do)


def _scenario_export_remaining(objs, out_dir, settle_ms, cap):
    """Drive the REAL "Export remaining targets…" button and pin the point_list.csv it writes.

    `_export_remaining` writes the resume-collection point list — the targeted cells that do NOT yet have a
    Raman spectrum — which is a WITec ACQUISITION TARGET FILE. No golden touched this writer (the existing
    export scenarios cover gated targets and per-band exports, not "remaining"). It also filters with the
    canonical `remaining_point_list_rows`, whose predecessor (a stale `cell_{id}` regex) silently dropped
    nothing and re-exported already-measured points.

    Partial-acquisition state, nothing fabricated: the band-09 fixture point list has 10 cells / 37 points;
    we mark 3 cells measured, so the 7 not-yet-measured cells' 26 points must be written — and every written
    row is the fixture's own real `c{id}_p{k}, stage_x, stage_y`. The button is normally gated by
    `_refresh_cov_counts` (enabled only when n_remaining > 0); we set the state directly and enable it, so
    what runs for real is `_export_remaining` and the row filter.
    """
    import json, hashlib
    from raman.app import gui_probe as gp
    from raman.session import pointlist_results as _plr
    from qtpy.QtWidgets import QPushButton, QFileDialog

    _repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # src/raman/app/<mod> -> repo root
    plist_path = os.path.join(_repo, "data", "targeting", "fixtures", "point_list_band_09.csv")
    measured = {739, 740, 746}

    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window
    state = objs["targeting_shared"]["state"]

    def _do(rec):
        router.switch("Targeting Setup")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        if not os.path.exists(plist_path):
            raise RuntimeError(f"fixture point list missing: {plist_path}")
        state["point_list_path"] = plist_path
        state["measured_ids"] = set(measured)          # 3 of 10 cells done -> 7 cells (26 points) remain
        out_csv = os.path.join(out_dir, "remaining_point_list.csv")

        orig = QFileDialog.getSaveFileName
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (out_csv, ""))
        try:
            btn = gp.find(central, QPushButton, text="Export remaining targets")
            if btn is None:
                raise RuntimeError("'Export remaining targets…' button not found on Targeting Setup")
            btn.setEnabled(True)                       # normally gated by _refresh_cov_counts (n_remaining>0)
            gp.click(btn)
            gp.settle(max(settle_ms, 1500))
        finally:
            QFileDialog.getSaveFileName = orig

        written = os.path.exists(out_csv)
        raw = b""
        rows = []
        if written:
            with open(out_csv, "rb") as f:
                raw = f.read()
            with open(out_csv, encoding="latin-1") as f:
                rows = [r.rstrip("\n") for r in f if r.strip()]
        rem_ids = set()
        for r in rows:
            try:
                p = _plr.parse_point_name(r.split(",")[0])
                if p.kind == "cell":
                    rem_ids.add(int(p.cell_id))
            except Exception:
                pass
        fp = {
            "written": written,
            "n_rows": len(rows),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "first_row": rows[0] if rows else None,
            "measured_ids": sorted(measured),
            "remaining_cell_ids": sorted(rem_ids),
            "measured_leaked_into_output": sorted(rem_ids & measured),
        }
        with open(os.path.join(out_dir, "export_remaining_fingerprint.json"), "w", encoding="utf-8") as f:
            json.dump(fp, f, indent=2, sort_keys=True)
        _grab_and_tree(gp, central, os.path.join(out_dir, "targeting_export_remaining"), rec)

    cap("targeting_export_remaining", "scenario", _do)


def _scenario_perplexity_live(objs, out_dir, settle_ms, cap):
    """LIVE t-SNE perplexity animation on the REAL session spectra.

    Drives Results -> Clustering -> t-SNE (built lazily), colours by Raman band (Continuous), runs
    the perplexity sweep on a worker thread, then captures the live pyqtgraph scatter + the side
    colorbar and a few distinct animation frames. This is the headless way to review the LIVE view
    (colored scatter, the colour scale bar to the RIGHT of the plot, frame-to-frame motion) that a
    static tour never reaches — the t-SNE sub-tab is lazily built and never generates an animation.

    Notes: the panel object is not reachable through `objs`, so it is found by a gc type-scan (only
    the t-SNE tab ever constructs a PerplexityAnimationPanel). The sweep is a real background thread
    (RAMAN_SYNC_COMPUTE is unset here), so we poll `_frames` while pumping the event loop, then FREEZE
    the auto-started QTimer playback so `_render_frame(k)` gives deterministic frames."""
    import gc
    import time as _time
    from raman.app import gui_probe as gp
    from qtpy.QtWidgets import QTabWidget
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel

    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window

    def _tab_with(root, *needles):
        """First QTabWidget under `root` whose tab labels contain every needle."""
        for tw in root.findChildren(QTabWidget):
            texts = [tw.tabText(i) for i in range(tw.count())]
            if all(any(nd in t for t in texts) for nd in needles):
                return tw
        return None

    def _select(tw, needle):
        idx = next((i for i in range(tw.count()) if needle in tw.tabText(i)), None)
        if idx is None:
            raise RuntimeError(f"no tab {needle!r} in {[tw.tabText(i) for i in range(tw.count())]}")
        tw.setCurrentIndex(idx)

    def _do(rec):
        # (1) Results mode — the panel is populated deferred (QTimer.singleShot), so settle first.
        router.switch("Results")
        gp.settle(max(settle_ms, 3000))
        central = qtw.centralWidget()
        if central is None:
            raise RuntimeError("no central widget in Results mode")

        # (2) outer tab -> Clustering, then the inner PCA/UMAP/t-SNE tab -> t-SNE (fires the lazy build)
        outer = _tab_with(central, "Clustering", "Group Stats")
        if outer is None:
            raise RuntimeError("outer Results tab widget not found")
        _select(outer, "Clustering"); gp.settle(settle_ms)
        inner = _tab_with(central, "t-SNE", "PCA")
        if inner is None:
            raise RuntimeError("inner Clustering tab widget not found")
        _select(inner, "t-SNE")

        # (3) the t-SNE build may be deferred behind a background embed; poll for the panel (only the
        # t-SNE tab builds one). Filter to a visible root so a stale earlier build isn't picked.
        panel = None
        deadline = _time.time() + 90
        while _time.time() < deadline:
            gp.settle(500)
            live = [o for o in gc.get_objects()
                    if isinstance(o, PerplexityAnimationPanel)
                    and getattr(o, "root", None) is not None and o.root.isVisible()]
            if live:
                panel = live[-1]
                break
        if panel is None:
            raise RuntimeError("t-SNE PerplexityAnimationPanel did not build (session may lack >=4 in-Raman cells)")

        # (4) colour by Raman band + Continuous (so the side colorbar fills); tiny, valid perplexity range
        spec, _ids = panel.ctx.get_data()
        n = 0 if spec is None else len(spec)
        if n < 4:
            raise RuntimeError(f"perplexity sweep needs >=4 cells, session has {n}")
        panel._cmb_mode.setCurrentIndex(max(0, panel._cmb_mode.findData("band")))
        panel._rb_cont.setChecked(True)
        panel._sp_start.setValue(5)
        panel._sp_step.setValue(5)
        panel._sp_stop.setValue(min(15, max(5, n - 2)))     # perplexity must stay < n_samples
        gp.settle(200)

        # (5) Generate on a worker thread; poll _frames while pumping the loop (on_done is queued)
        gp.click(panel._btn_gen)
        gen_deadline = _time.time() + 240
        while panel._frames is None and _time.time() < gen_deadline:
            gp.settle(500)
        if panel._frames is None:
            raise RuntimeError("perplexity sweep did not complete within timeout")

        # (6) freeze the auto-started playback so per-frame grabs are deterministic
        panel._playing = False
        if panel._timer is not None:
            panel._timer.stop()

        # (7) capture: the whole t-SNE page (scatter + side colorbar + controls together), then a
        # colorbar-only PNG, then a few distinct scatter frames driven by _render_frame(k).
        page = inner.currentWidget()
        panel._render_frame(0); panel._update_live_cbar(); gp.settle(300)
        _grab_and_tree(gp, page, os.path.join(out_dir, "tsne_perp_live"), rec)
        host = getattr(panel, "_cbar_host", None)
        if host is not None and host.isVisible():
            gp.save_grab(host, os.path.join(out_dir, "tsne_perp_colorbar.png"))
        views = panel.dots_item.getViewBox().scene().views()
        scatter_view = views[0] if views else page
        nf = int(panel._frames.shape[0])
        # sample the FORWARD half only — the loop is ping-pong (palindrome), so k and (nf-1-k)
        # render the identical layout; forward-half samples give 3 visually distinct frames.
        for k in sorted({0, nf // 4, nf // 2}):
            panel._render_frame(k); gp.settle(250)
            gp.save_grab(scatter_view, os.path.join(out_dir, f"tsne_perp_frame_{k}.png"))

    cap("tsne_perplexity_live", "scenario", _do)


def _scenario_sensor_placement(objs, out_dir, settle_ms, cap):
    """Targeting Setup -> select cells for the Optimal Sensor Placement experiment, generate the dense
    grid preview, and export it at one set-Z through the REAL handler (_export_sensor_grid). Pins the
    grid counts + that the CSV + the per-point-sidecar manifest were written — guards the sensor-
    placement acquisition + persistence path end-to-end (the static tour never runs it)."""
    import json, os as _os
    from raman.app import gui_probe as gp
    from raman.app import dialogs as _dialogs
    _dialogs.confirm = lambda *a, **k: True          # auto-confirm the hull-drop dialog
    router = objs["mode_router"]
    win = objs.get("targeting_window")
    state = objs["targeting_shared"]["state"]
    out_csv = _os.path.join(out_dir, "sp_output.csv")

    def _do(rec):
        router.switch("Targeting Setup")
        gp.settle(settle_ms)
        central = objs["viewer"].window._qt_window.centralWidget()
        if win is None:
            raise RuntimeError("targeting_window not exposed to the capture harness")
        cells = [c for c in (state.get("mosaic_cells") or []) if c.get("outline")]
        if len(cells) < 2:
            raise RuntimeError("session has too few outlined cells for the sensor-placement scenario")
        # Pick cells INSIDE the landmark hull (the export drops out-of-hull cells, just like the normal
        # export), so the scenario deterministically exercises a successful export.
        from raman.core import landmarks as _lmk
        _hull = _lmk.convex_hull_polygon(win._corner_pts())
        _fac = (state.get("stitch") or {}).get("overview_factor", 1) or 1
        _inside, _ = _lmk.cells_inside_hull(cells, _hull, _fac)
        picks = sorted(int(c["id"]) for c in (_inside or cells))[:3]   # deterministic: lowest inside-hull ids
        win._sensor_selected_ids = list(picks)
        win._sensor_spacing_spin.setValue(3.0)
        win._sensor_margin_spin.setValue(1.5)
        win._sensor_setz_spin.setValue(2.5)
        win._out_csv_edit.setText(out_csv)
        win._refresh_grid_preview()                            # real grid-gen + overlay
        gp.settle(300)
        msg = win._export_sensor_grid()                        # real guarded export
        gp.settle(200)
        grid_csv = state.get("point_list_path")
        base, _ext = _os.path.splitext(out_csv)
        manifest_p = f"{base}_sensor_grid.manifest.json"
        fp = {
            "n_selected": len(win._sensor_selected_ids),
            "n_grid_cells": sum(1 for v in win._sensor_grids.values() if v),
            "n_grid_points": int(sum(len(v) for v in win._sensor_grids.values())),
            "csv_written": bool(grid_csv and _os.path.exists(grid_csv)),
            "manifest_written": _os.path.exists(manifest_p),
            "block_persisted": bool(state.get("sensor_placement")),
            "export_ok": not str(msg).startswith("ERROR"),
        }
        with open(_os.path.join(out_dir, "sensor_placement_fingerprint.json"), "w", encoding="utf-8") as f:
            json.dump(fp, f, indent=2, sort_keys=True)
        _grab_and_tree(gp, central, _os.path.join(out_dir, "targeting_sensor_placement"), rec)

    cap("targeting_sensor_placement", "scenario", _do)


def _scenario_band_assignments(objs, out_dir, settle_ms, cap):
    """Results -> Band Assignments tab: the session mean spectrum with cited literature band overlays
    and the linked, filterable table. Selects a table row (row->plot highlight). Guards that the tab
    BUILDS on the real session (a construction change the fast suite cannot catch) and pins the
    overlay/table wiring + the tab's position right of Group Stats."""
    from raman.app import gui_probe as gp
    from qtpy.QtWidgets import QTabWidget, QTableWidget
    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window

    def _do(rec):
        router.switch("Results")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        tw = None
        for cand in central.findChildren(QTabWidget):
            if "Band Assignments" in [cand.tabText(i) for i in range(cand.count())]:
                tw = cand
                break
        if tw is None:
            raise RuntimeError("Band Assignments tab not found in Results")
        labels = [tw.tabText(i) for i in range(tw.count())]
        idx = labels.index("Band Assignments")
        if labels[idx - 1] != "Group Stats":
            raise RuntimeError(f"Band Assignments not right of Group Stats: {labels}")
        tw.setCurrentIndex(idx)
        gp.settle(settle_ms)
        # Sanity-check the tab actually populated its table on the real session (build verification).
        panel = tw.widget(idx)
        table = panel.findChild(QTableWidget)
        if table is None or table.rowCount() == 0:
            raise RuntimeError("Band Assignments table did not populate on the real session")
        gp.settle(300)
        _grab_and_tree(gp, central, os.path.join(out_dir, "results_band_assignments"), rec)

    cap("results_band_assignments", "scenario", _do)


def _scenario_cell_spectra_figure(objs, out_dir, settle_ms, cap):
    """Results -> Cell Spectra Figure: the LAST tab, populated from the real session's own measured
    cells, drawn, and exported through the injected save picker so no dialog is needed.

    What this catches that the fast suite cannot: that the tab is CONSTRUCTED by the running
    application (the napari_explorer delegator and the AnalysisPanel kwarg are boot-only wiring), that
    it finds real per-point spectra and real positions rather than a fixture's, and that the whole
    draw -> export path completes on the real bundle, including the matplotlib render on a worker
    thread and the provenance sidecar written beside the image.

    The export is driven the way ``FigureBoardPanel`` intends: ``pick_save_path`` is set on the BUILT
    panel, so the real handler runs (refusal re-read, worker group, generation token, sidecar) with
    only the modal file dialog replaced. Waiting is ``qt_wait.wait_for``, never ``QTest.qWait``, which
    starves the worker it is waiting for.
    """
    import os as _os
    from raman.app import gui_probe as gp
    from qtpy.QtWidgets import QTabWidget
    from raman.core.qt_wait import wait_for
    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window
    label = "Cell Spectra Figure"

    def _do(rec):
        router.switch("Results")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        tw = None
        for cand in central.findChildren(QTabWidget):
            if label in [cand.tabText(i) for i in range(cand.count())]:
                tw = cand
                break
        if tw is None:
            raise RuntimeError(f"{label} tab not found in Results")
        labels = [tw.tabText(i) for i in range(tw.count())]
        if labels[-1] != label:
            raise RuntimeError(f"{label} is not the LAST Results tab: {labels}")
        idx = labels.index(label)
        tw.setCurrentIndex(idx)
        gp.settle(settle_ms)
        panel = tw.widget(idx)
        if type(panel).__name__ != "CellSpectraFigurePanel":
            raise RuntimeError(f"the tab holds a {type(panel).__name__}, not the panel "
                               "(the tree golden keys on that class name)")
        # POPULATED on the real session: real measured cells, offered by id.
        if panel._cell_combo.count() == 0:
            raise RuntimeError("the cell combo is empty on the real session — no per-point spectra "
                               f"reached the tab (status: {panel._status.text()!r})")
        cid = panel._current_cell()
        # Draw the figure by pressing the button an operator presses.
        panel._draw_btn.click()
        if not wait_for(lambda: panel._drawn is not None, timeout_s=180.0):
            raise RuntimeError(f"the figure never drew for cell {cid} "
                               f"(status: {panel._status.text()!r})")
        if panel._preview.pixmap() is None or panel._preview.pixmap().isNull():
            raise RuntimeError("the figure drew but the preview carries no pixmap")
        gp.settle(300)
        _grab_and_tree(gp, central, _os.path.join(out_dir, "results_cell_spectra_figure"), rec)
        # Export, with only the modal dialog replaced.
        dest = _os.path.join(out_dir, "cell_spectra_figure_export.png")
        panel._pick_save_path = lambda _suggested: dest
        panel._export_btn.click()
        # Wait on the export's own COMPLETION, not on the image file appearing. The worker writes the
        # figure and then the provenance table, so "the png exists" is true in the gap between the two
        # and a scenario that waited on it reported a figure written without its table (measured: it
        # did, on the first native run). ``_on_exported`` runs on the GUI thread after BOTH.
        done = wait_for(lambda: panel._export_note.text().startswith("Wrote "), timeout_s=300.0)
        if not done:
            raise RuntimeError(f"the export did not finish (note: {panel._export_note.text()!r})")
        if not _os.path.exists(dest):
            raise RuntimeError(f"the export reported success but did not write {dest}")
        from raman.analysis.cell_spectra_panel import sidecar_path
        table = sidecar_path(dest)
        if not _os.path.exists(table):
            raise RuntimeError(f"the figure was written without its provenance table ({table})")
        rec["exported"] = {"figure": dest, "figure_bytes": _os.path.getsize(dest),
                           "table": table, "table_bytes": _os.path.getsize(table),
                           "cell": cid, "note": panel._export_note.text()}

    cap("cell_spectra_figure", "scenario", _do)


def _scenario_ml_tab(objs, out_dir, settle_ms, cap):
    """Switch to the Machine Learning MODE — its own top-level central-swap window, to the right of
    Results — and assert its central widget carries the four sub-tabs. Guards the boot-only mode wiring
    (ModeSpec + register in main()) the fast unit suite cannot see."""
    from raman.app import gui_probe as gp
    from qtpy.QtWidgets import QTabWidget
    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window

    def _do(rec):
        router.switch("Machine Learning")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        inner = central.findChild(QTabWidget) if central is not None else None
        sub = [inner.tabText(i) for i in range(inner.count())] if inner is not None else []
        expected = ["Configure", "Results", "Leaderboard and registry", "Virtual staining"]
        if sub != expected:
            raise RuntimeError(f"Machine Learning sub-tabs wrong: {sub}")
        gp.settle(300)
        _grab_and_tree(gp, central, os.path.join(out_dir, "machine_learning"), rec)

    cap("ml_tab", "scenario", _do)


def _scenario_zoom_figure(objs, out_dir, settle_ms, cap):
    """The Zoom Figure tab through the real router: empty, then with the real P5 B1 pair through Add Files if E: is connected, as
    ``gui_flows.flow_zoom_figure`` has it. A pair that is not there is an error in the report and a non-zero exit, and never a
    picture of an empty tab under the figure's name."""
    from raman.app import gui_flows
    from raman.app import gui_probe as gp
    from raman.core import qt_wait
    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window

    def _empty(rec):
        router.switch("Zoom Figure")
        gp.settle(800)
        _grab_and_tree(gp, qtw.centralWidget(), os.path.join(out_dir, "zoom_figure_empty"), rec)

    def _figure(rec):
        paths = [gui_flows.DEFAULT_B1_DIC, gui_flows.DEFAULT_B1_STAIN]
        missing = [path for path in paths if not os.path.isfile(path)]
        if missing:
            raise RuntimeError(f"NOT RUN: {missing} not there. Is E: connected?")
        panel = qtw.centralWidget()
        with gui_flows.UndrivenModalGuard(), gui_flows.RealDialogGuard(), gui_flows.FileDialogAnswer().open_many(paths):
            gui_flows.press(panel, "Add Files")
            if not qt_wait.wait_for(panel.when_idle, timeout_s=300):
                raise RuntimeError("the pair was still being read after 300 s")
        gp.settle(settle_ms)
        _grab_and_tree(gp, panel, os.path.join(out_dir, "zoom_figure_b1"), rec)

    cap("zoom_figure_empty", "scenario", _empty)
    cap("zoom_figure_b1", "scenario", _figure)


_SCENARIOS = {
    "band_a_1700": _scenario_band_a_1700,
    "band_assignments": _scenario_band_assignments,
    "cell_spectra_figure": _scenario_cell_spectra_figure,
    "ml_tab": _scenario_ml_tab,
    "sensor_placement": _scenario_sensor_placement,
    "perplexity_live": _scenario_perplexity_live,
    "compute_bands": _scenario_compute_bands,
    "export_gated": _scenario_export_gated,
    "export_bands": _scenario_export_bands,
    "save_session": _scenario_save_session,
    "zoom_lod": _scenario_zoom_lod,
    "zoom_figure": _scenario_zoom_figure,
    "compute_readouts": _scenario_compute_readouts,
    "exclude_cell": _scenario_exclude_cell,
    "set_band_results": _scenario_set_band_results,
    "coverage": _scenario_coverage,
    "export_remaining": _scenario_export_remaining,
}


def run_capture(session_path, out_dir, settle_ms=2500, scenario=None):
    from raman.app import gui_env
    gui_env.isolate()                                # before napari: off the operator's settings, and no Explorer
    os.environ.pop("QT_QPA_PLATFORM", None)          # native platform: real fonts + real GPU
    os.makedirs(out_dir, exist_ok=True)

    import napari
    napari.run = lambda *a, **k: None                # don't enter the blocking loop

    from raman.app import napari_explorer
    from raman.app import gui_probe

    results = []          # dicts: {name, kind, png, size, tree, error}
    meta = {"session": session_path, "out": out_dir}

    def _cap(name, kind, fn):
        rec = {"name": name, "kind": kind, "png": None, "size": None, "tree": None, "error": None}
        try:
            fn(rec)
        except Exception as exc:
            rec["error"] = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
        results.append(rec)

    def on_ready(objs):
        viewer = objs["viewer"]
        router = objs["mode_router"]
        qtw = viewer.window._qt_window
        try:
            qtw.show()                                # WA_DontShowOnScreen set in the seam → invisible
        except Exception:
            pass
        gui_probe.settle(300)

        # 1) Load the real session (non-interactive) so panels render populated. With none, each mode as it opens.
        load_path = objs["targeting_session_ops"].get("load_path")
        if session_path is None:
            pass
        elif load_path is None:
            meta["load_error"] = "targeting_session_ops['load_path'] missing"
        else:
            t0 = time.time()
            load_path(session_path)
            gui_probe.settle(settle_ms)               # let apply + deferred/threaded work settle
            meta["load_seconds"] = round(time.time() - t0, 1)

        # 2) An interaction SCENARIO (drive widgets, capture the reaction) OR the default static tour.
        if scenario is not None:
            runner = _SCENARIOS.get(scenario)
            if runner is None:
                meta["scenario_error"] = f"unknown scenario {scenario!r} (have {sorted(_SCENARIOS)})"
            else:
                runner(objs, out_dir, settle_ms, _cap)
            return

        # Default: each full-window mode, switched through the REAL router.
        for name in CENTRAL_MODES:
            def _do(rec, _name=name):
                router.switch(_name)
                gui_probe.settle(settle_ms if _name in ("Explore", "Results") else 800)
                central = qtw.centralWidget()
                if central is None:
                    raise RuntimeError("no central widget after switch")
                _grab_and_tree(gui_probe, central, os.path.join(out_dir, _slug(_name)), rec)
            _cap(name, "central", _do)

    napari_explorer._CAPTURE_READY = on_ready
    # main() runs its OWN argparse over sys.argv (--config/--map-id); hide our --session/--out from it so
    # it uses defaults. (Pass-through config could be added here later if needed.)
    _saved_argv = sys.argv
    sys.argv = [sys.argv[0]]
    try:
        napari_explorer.main()
    except SystemExit:
        pass
    finally:
        sys.argv = _saved_argv

    _write_report(out_dir, meta, results)
    return out_dir, meta, results


def _slug(name):
    return name.lower().replace(" ", "_")


def _write_report(out_dir, meta, results):
    lines = ["# GUI capture report", ""]
    lines.append(f"- session: `{meta.get('session')}`")
    if "load_seconds" in meta:
        lines.append(f"- session load: {meta['load_seconds']}s")
    if meta.get("load_error"):
        lines.append(f"- **load error:** {meta['load_error']}")
    lines.append("")
    lines.append("| mode | kind | image | size | status |")
    lines.append("|------|------|-------|------|--------|")
    for r in results:
        img = os.path.basename(r["png"]) if r.get("png") else "—"
        size = f"{r['size'][0]}x{r['size'][1]}" if r.get("size") else "—"
        status = "OK" if not r.get("error") else f"ERROR: {r['error']}"
        lines.append(f"| {r['name']} | {r['kind']} | {img} | {size} | {status} |")
    lines.append("")
    ok = sum(1 for r in results if not r.get("error") and r.get("png"))
    lines.append(f"Captured {ok}/{len(results)} targets → `{out_dir}`")
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def exit_code(meta, results) -> int:
    """0 only if every target was captured: a load or a scenario that failed, a target with an error or no picture, or nothing
    captured at all is non-zero, so a run can gate and an empty folder is not a clean one."""
    failed = meta.get("load_error") or meta.get("scenario_error") or not results
    return 1 if failed or any(r.get("error") or not r.get("png") for r in results) else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Headless GUI contact-sheet capture.")
    ap.add_argument("--session", default=None, help="path to a Save_Session_*.zip bundle; with none, each mode as it opens")
    ap.add_argument("--out", required=True, help="output directory for PNGs + report.md")
    ap.add_argument("--settle-ms", type=int, default=2500)
    ap.add_argument("--scenario", default=None,
                    help=f"drive an interaction scenario instead of the static tour: {sorted(_SCENARIOS)}")
    args = ap.parse_args(argv)
    out_dir, meta, results = run_capture(args.session, args.out, settle_ms=args.settle_ms,
                                         scenario=args.scenario)
    ok = sum(1 for r in results if not r.get("error") and r.get("png"))
    print(f"[gui_capture] {ok}/{len(results)} captured -> {out_dir}", flush=True)
    for r in results:
        print(f"  {'OK ' if not r.get('error') else 'ERR'} {r['name']}: "
              f"{os.path.basename(r['png']) if r.get('png') else r.get('error')}", flush=True)
    for key in ("load_error", "scenario_error"):
        if meta.get(key):
            print(f"  ERR {meta[key]}", flush=True)
    return exit_code(meta, results)


if __name__ == "__main__":
    sys.exit(main())
