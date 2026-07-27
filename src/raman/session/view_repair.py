"""view_repair.py — rebuild a per-well view record from its saved bundle, without opening the well.

Every view record written before 2026-07-27 stores NaN for fluorescence. A cell's readout is a
per-channel dict (``fl = {"0": 6368.21}``, because the platform images more than one stain) and the
record writer flattened it with ``float()``, which raises on a dict and was swallowed into NaN. The
side-by-side comparison consequently reported no fluorescence for wells that had plenty.

Records regenerate when a well is saved, so the repair *could* be "open and save all 24 wells". That
is an hour of clicking through ~50 MB bundles to fix a writer bug. Everything a record needs is
already in the bundle, so this reads it directly.

Deliberately NOT via ``session_io.read_session``: that wants reader callbacks, scratch-directory
management and the whole session-restore path, to produce far more state than a record summarises.
Reading the four members that matter keeps the repair cheap enough to run over a plate.
"""
from __future__ import annotations

import csv
import io
import json
import os
import zipfile

import numpy as np

from raman.core.app_logging import get_logger as _get_logger
from raman.session.well_view import write_view_record

_logger = _get_logger("view_repair")

#: Members read out of a well bundle. The outline is NOT among them: a record stores centroids,
#: areas, readouts and exclusion, and re-parsing thousands of polygons would dominate the repair.
_CELLS_MEMBER = "mosaic_cells.csv"
_MANIFEST_MEMBER = "manifest.json"
_BF_MEMBER = "bright_field.tif"
_FL_MEMBER = "fluorescence.tif"


def _json_or_none(text):
    if not text:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _float_or_nan(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return float("nan")


def bundle_cells(bundle_path: str) -> list:
    """The per-cell table from a well bundle, in the ``mosaic_cells`` dict shape.

    ``fl`` and ``fl_raw`` come back as the per-channel dicts they are stored as, not flattened —
    flattening them is the bug this module exists to repair.
    """
    try:
        with zipfile.ZipFile(bundle_path) as zf:
            if _CELLS_MEMBER not in zf.namelist():
                return []
            text = zf.read(_CELLS_MEMBER).decode("utf-8")
    except (OSError, zipfile.BadZipFile):
        _logger.debug("could not read cells from %s", bundle_path, exc_info=True)
        return []
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        out.append({
            "id": int(_float_or_nan(row.get("id"))) if row.get("id") else None,
            "x": _float_or_nan(row.get("x_px")),
            "y": _float_or_nan(row.get("y_px")),
            "area_px": _float_or_nan(row.get("area_px")),
            "fl": _json_or_none(row.get("fl")),
            "fl_raw": _json_or_none(row.get("fl_raw")),
            "excluded": str(row.get("excluded", "")).strip().lower() == "true",
        })
    return out


def _bundle_image(zf, member):
    if member not in zf.namelist():
        return None
    import tifffile
    try:
        return tifffile.imread(io.BytesIO(zf.read(member)))
    except Exception:
        _logger.debug("could not read %s", member, exc_info=True)
        return None


def record_needs_repair(view_path: str) -> bool:
    """True when a record holds cells but not one finite fluorescence value.

    A well with NO cells is not broken — it was never segmented, and there is nothing to measure.
    Rebuilding it would be work with no change. An unreadable or missing record is left alone too:
    this is a repair, not a creator, and inventing a record for a well nobody has saved would be a
    different operation with different failure modes.

    Reads ONLY the ``fl`` array out of the archive. A record is ~4.5 MB, most of it the two
    thumbnails, and this runs over every well of a plate every time one is opened — decompressing
    110 MB of images to look at one column would make the check cost more than the repair.
    """
    try:
        with np.load(view_path, allow_pickle=False) as z:
            if "fl" not in z.files:
                return False
            fl = np.asarray(z["fl"], dtype=float)
    except Exception:
        return False
    if fl.size == 0:
        return False
    return not bool(np.isfinite(fl).any())


def rebuild_view_record(bundle_path: str, view_path: str, *, well_id: str,
                        capture_id: str = "", origin=(0, 0)):
    """Rewrite ``view_path`` from ``bundle_path``. Returns the path, or ``None`` if it could not be.

    ``None`` rather than an empty record when the bundle has no bright field, matching
    ``write_view_record``: an empty record reads as a real but blank well, which is worse than an
    absent one.
    """
    try:
        with zipfile.ZipFile(bundle_path) as zf:
            bf = _bundle_image(zf, _BF_MEMBER)
            if bf is None:
                _logger.info("no bright field in %s — nothing to rebuild", bundle_path)
                return None
            fl_stack = _bundle_image(zf, _FL_MEMBER)
            manifest = _json_or_none(zf.read(_MANIFEST_MEMBER).decode("utf-8")) \
                if _MANIFEST_MEMBER in zf.namelist() else {}
    except (OSError, zipfile.BadZipFile):
        _logger.info("could not open bundle %s", bundle_path, exc_info=True)
        return None

    # Shaped like the live AppState so write_view_record derives the flat-field scope the same way it
    # does on a save — the alternative is a second implementation of that rule, which would drift.
    state = {
        "bf_img": bf,
        "mosaic_cells": bundle_cells(bundle_path),
        "fl": {"stack": fl_stack,
               "readout_flatfield": ((manifest or {}).get("fluorescence") or {})
               .get("readout_flatfield") or {}},
    }
    return write_view_record(state, view_path, well_id=well_id,
                             capture_id=capture_id, origin=origin)


def repair_experiment_views(folder: str, *, capture_ids=None) -> dict:
    """Rebuild every stale record in an experiment folder. Returns ``{repaired, unrepairable}``.

    Only records that actually need it are touched: rewriting a healthy one costs minutes across a
    plate and rewrites a file that had nothing wrong with it. A well whose bundle is missing is
    REPORTED rather than raised on — a record can outlive its bundle (moved, or a partial copy), and
    the other wells are still worth fixing.
    """
    views = os.path.join(folder, "views")
    wells = os.path.join(folder, "wells")
    repaired, unrepairable = [], []
    if not os.path.isdir(views):
        return {"repaired": repaired, "unrepairable": unrepairable}
    for name in sorted(os.listdir(views)):
        if not name.lower().endswith(".npz"):
            continue
        well_id = os.path.splitext(name)[0]
        view_path = os.path.join(views, name)
        if not record_needs_repair(view_path):
            continue
        bundle = os.path.join(wells, f"{well_id}.zip")
        if not os.path.exists(bundle):
            unrepairable.append(well_id)
            continue
        got = rebuild_view_record(bundle, view_path, well_id=well_id,
                                  capture_id=(capture_ids or {}).get(well_id, ""))
        (repaired if got else unrepairable).append(well_id)
    if repaired:
        _logger.info("rebuilt %d stale view record(s): %s", len(repaired), ", ".join(repaired))
    return {"repaired": repaired, "unrepairable": unrepairable}
