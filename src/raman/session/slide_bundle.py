"""slide_bundle.py — write ONE coverslip's full, reopenable session bundle from a multi-coverslip slide.

The comparison record (``well_view.write_view_record``) is enough for the cross-well view, but for a
coverslip to be a standalone, reopenable well — showing its own cells and receiving its own Raman
results — it needs the same session ``.zip`` a normal single-well save writes. This builds that bundle
for a well cut from a slide, reusing the low-level writer ``session_io.write_session_zip``.

Two things make it a CROP well's bundle rather than a file well's, and both match what
``view_repair`` expects when it later cuts the well back out:

* **It embeds the whole capture's bright field and fluorescence FILES**, not the crop — a crop well
  re-embeds the capture it was cut from, and the manifest records the CROP's shape so the loader knows
  what window to take. The crop's origin and the shared capture id live in the experiment index (the
  well's ``source``), set by :func:`raman.session.capture_split.assign_regions`, not in the manifest.
* **It records the slide's landmarks and fitted pixel size**, so ``view_repair._calibration_ran``
  accepts the well's scale honestly — this is the first path that gives a slide-cut well a real
  calibration, and the guard exists because a bare ``pixel_size_um`` cannot be trusted without the
  landmarks that produced it.
"""
from __future__ import annotations

import csv as _csv
import io as _io
import json as _json

import numpy as np

_SCHEMA_VERSION = 4          # moves together with session_io._KNOWN_SCHEMA_VERSION + targeting_common


def _cells_csv(cells) -> str:
    """The per-cell table as the CSV member a session bundle stores — the exact columns and encoding
    the live save writes, so ``view_repair.bundle_cells`` reads a slide-cut well's cells the same way
    it reads any other well's."""
    buf = _io.StringIO()
    w = _csv.writer(buf)
    w.writerow(["id", "x_px", "y_px", "area_px", "outline", "excluded", "excl_reason",
                "fl", "fl_raw", "provenance"])
    for c in cells:
        outline = c.get("outline")
        ol = _json.dumps([[round(float(px), 2), round(float(py), 2)] for px, py in outline]) \
            if outline else ""
        fl = _json.dumps(c.get("fl")) if c.get("fl") else ""
        fl_raw = _json.dumps(c.get("fl_raw")) if c.get("fl_raw") else ""
        w.writerow([c.get("id"), f"{float(c['x']):.1f}", f"{float(c['y']):.1f}",
                    int(c.get("area_px") or 0), ol,
                    "true" if c.get("excluded") else "false", c.get("excl_reason", ""),
                    fl, fl_raw, c.get("provenance", "auto")])
    return buf.getvalue()


def build_well_bundle_manifest(*, bf_filename, fl_filename, crop_hw, landmarks, um_per_px,
                               seg_params=None, readout_flatfield=None, fl_shape=None) -> dict:
    """The manifest for a slide-cut well's bundle. ``crop_hw`` is the well's own ``(h, w)`` — recorded
    as ``bright_field.shape`` so the loader cuts the right window out of the embedded capture; the
    landmarks and ``pixel_size_um`` are the slide's, so the calibration is the honest one."""
    h, w = int(crop_hw[0]), int(crop_hw[1])
    return {
        "schema_version": _SCHEMA_VERSION,
        "app": "raman_cell_explorer.targeting_setup",
        "created": "",                                # stamped by the caller if it wants a timestamp
        "bright_field": {"filename": bf_filename, "stored_as": "bright_field.tif",
                         "sha256": None, "shape": [h, w]},
        "landmarks": [{"label": lm.get("label"),
                       "pixel": (list(lm["pixel"]) if lm.get("pixel") else None),
                       "stage": (list(lm["stage"]) if lm.get("stage") else None),
                       "z": lm.get("z")} for lm in (landmarks or [])],
        "pixel_size_um": (float(um_per_px) if um_per_px is not None else None),
        "blanks": 0, "points_per_cell": 1, "laser_power_mw": 0.0,
        "acq_objective": "", "acq_integration_s": 0.0, "acq_accumulations": 1,
        "focal_tile_um": 0, "output_csv": "", "avg_cell_diam_px": None,
        "seg_params": seg_params, "roi_source": "polygon", "scan": None,
        "fluorescence": ({"filename": fl_filename, "stored_as": "fluorescence.tif", "sha256": None,
                          "rot": 0, "channel_names": [],
                          "shape": (list(fl_shape) if fl_shape is not None else None),
                          "readout_flatfield": readout_flatfield or None}
                         if fl_filename else None),
        "display": {"bf_visible": True, "fl_visible": True, "fl_color": "blue", "fl_opacity": 70,
                    "bc": {"bf": [0, 0], "fl": [0, 0]}, "flatfield": False,
                    "flatfield_method": "local", "view_flip_h": False, "view_flip_v": False,
                    "view_rot": 0, "subtract_background": False},
        "revision": 0, "sensor_placement": None,
    }


def write_well_bundle(zip_path, *, bf_path, fl_path, crop_hw, labels, cells, landmarks,
                      um_per_px, seg_params=None, readout_flatfield=None, fl_shape=None) -> str:
    """Write one coverslip's full session bundle to ``zip_path`` and return the path.

    ``bf_path`` / ``fl_path`` are the CAPTURE's files (the whole slide) — the bundle embeds them, as a
    crop well's bundle does. ``labels`` is the segmentation mask cropped to this well (region-local,
    carrying the well's cell ids). ``cells`` are the well's cells translated into its own frame.
    """
    import os as _os
    from raman.session.session_io import write_session_zip
    bf_fn = _os.path.basename(str(bf_path))
    fl_fn = _os.path.basename(str(fl_path)) if fl_path else None
    manifest = build_well_bundle_manifest(
        bf_filename=bf_fn, fl_filename=fl_fn, crop_hw=crop_hw, landmarks=landmarks,
        um_per_px=um_per_px, seg_params=seg_params, readout_flatfield=readout_flatfield,
        fl_shape=fl_shape)
    data = {
        "zip_path": str(zip_path), "manifest": manifest,
        "bf_path": str(bf_path), "bf_stored": "bright_field.tif",
        "fl_path": (str(fl_path) if fl_path else None),
        "fl_stored": ("fluorescence.tif" if fl_path else None),
        "labels": (np.ascontiguousarray(labels) if labels is not None else None),
        "mosaic_cells_csv": _cells_csv(cells),
    }
    write_session_zip(data)
    return str(zip_path)
