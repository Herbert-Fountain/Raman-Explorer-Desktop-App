"""well_view.py — the small per-well record that makes cross-well comparison possible.

Only ONE well is ever resident in memory: a session runs ~1.6 GB, so 24 live wells would be tens of
GB. A side-by-side view therefore cannot be "materialize both wells". It reads these records instead —
a downsampled image pair plus the per-cell table, megabytes rather than gigabytes — so the comparison
view is a pure consumer that adds a window and no storage.

This is also why the records are written from the start rather than when the viewer is built: a well
saved before they existed would have none, and regenerating one means re-opening that well.

Two fields carry more weight than their size suggests:

* ``capture_id`` — the shared multi-well acquisition this well was cropped from, if any. Two wells
  sharing it were imaged in ONE exposure at ONE gain, which is the recorded basis for comparing their
  fluorescence at all. Empty means no such guarantee, and a consumer must say so rather than assume.
* ``signature`` — a content token over the inputs the record summarises. Excluding a cell or
  re-segmenting changes the table without changing any path, so a path- or mtime-keyed record would go
  on showing the old one; an excluded cell is dropped from every downstream statistic, so that would
  misreport the well. A mismatch means recompute, never display.

Pure: numpy + hashlib only. No Qt, no session_io.
"""
from __future__ import annotations

import hashlib

import numpy as np

#: Longest edge of a stored thumbnail. A view record must never embed a full ~800 Mpx mosaic — the
#: whole point is that N of them can be opened at once.
VIEW_MAX_EDGE = 768

#: Per-cell columns lifted from the open ``mosaic_cells`` dict schema. ``fl`` and ``fl_raw`` are kept
#: APART: the corrected/uncorrected pair is a data-integrity contract upstream (``compute_readouts_dual``
#: preserves the raw readout alongside the corrected one), and flattening them here would quietly
#: discard values a cross-well comparison may need to re-derive.
_NUMERIC_COLUMNS = ("x", "y", "area_px", "fl", "fl_raw")
#: Of those, the ones a cell stores PER CHANNEL as a dict rather than as a scalar.
_FL_COLUMNS = ("fl", "fl_raw")


def _downsample(img):
    """Stride-subsample to at most :data:`VIEW_MAX_EDGE` on the long edge, preserving aspect. Striding
    (not interpolation) keeps this dependency-free and exact; a thumbnail is for looking at, and any
    quantitative question is answered from the per-cell table, never from these pixels."""
    arr = np.asarray(img)
    longest = max(arr.shape[0], arr.shape[1])
    if longest <= VIEW_MAX_EDGE:
        step = 1
    else:
        step = int(np.ceil(longest / float(VIEW_MAX_EDGE)))
    return np.ascontiguousarray(arr[::step, ::step]).astype(np.float32, copy=False)


def _flatfield_scope(state) -> str:
    """Over which frame was the illumination correction fitted — ``'capture'``, ``'image'``, or ``''``
    when none was applied.

    Recorded because a shared exposure is necessary but NOT sufficient for comparing two wells: if each
    well's correction was fitted on its own crop, the between-well illumination difference was never
    removed. The comparison must be able to say so rather than infer comparability from the shared
    capture alone.
    """
    prov = ((state.get("fl") or {}).get("readout_flatfield") or {})
    scopes = {str((p or {}).get("scope") or "") for p in prov.values() if (p or {}).get("applied")}
    if not scopes:
        return ""
    return scopes.pop() if len(scopes) == 1 else "mixed"


def _cells_of(state):
    return list(state.get("mosaic_cells") or [])


def view_signature(state) -> str:
    """A content token over what a view record summarises: the segmentation, the cell identities and
    positions, their readouts, and which are excluded.

    Deliberately NOT path- or mtime-based. Excluding a cell rewrites the obs table while every file
    path stays identical, and that cell's Raman is dropped from every downstream statistic — so a
    record keyed on paths would keep showing a well that no longer exists as described.
    """
    h = hashlib.sha256()
    labels = state.get("labels")
    if labels is not None:
        arr = np.ascontiguousarray(np.asarray(labels))
        h.update(str(arr.shape).encode())
        h.update(arr.tobytes())
    for c in _cells_of(state):
        h.update(repr((c.get("id"),
                       c.get("x"), c.get("y"), c.get("area_px"),
                       c.get("fl"), c.get("fl_raw"),
                       bool(c.get("excluded")))).encode())
    bf = state.get("bf_img")
    if bf is not None:
        h.update(str(np.asarray(bf).shape).encode())
    return h.hexdigest()[:32]


def _fl_channels(cells, key) -> list:
    """Channel keys present on ``key`` across ``cells``, in a stable order."""
    seen = []
    for c in cells:
        v = c.get(key)
        if isinstance(v, dict):
            for ch in v:
                if ch not in seen:
                    seen.append(ch)
    return sorted(seen, key=lambda s: (len(str(s)), str(s)))


def _fl_matrix(cells, key, channels):
    """``(n_cells, n_channels)`` of per-channel readouts; NaN where a cell has no reading.

    A cell's fluorescence is a dict keyed by CHANNEL — ``{"0": 6368.21}`` — because the platform
    images more than one stain. Flattening it with ``float()`` raises, and the previous code turned
    that into NaN silently: every view record ever written stored NaN for every cell, so the
    side-by-side comparison reported no fluorescence for wells that had plenty. The operator spotted
    it by seeing values in Explore that the comparison denied.

    A missing channel stays NaN rather than 0.0 — a reading that was never taken is unknown, and a
    gate would count a zero as a real negative.
    """
    if not cells or not channels:
        return np.zeros((len(cells), len(channels)), dtype=np.float64)
    out = np.full((len(cells), len(channels)), np.nan, dtype=np.float64)
    index = {ch: i for i, ch in enumerate(channels)}
    for r, c in enumerate(cells):
        v = c.get(key)
        if isinstance(v, dict):
            for ch, val in v.items():
                if ch in index:
                    out[r, index[ch]] = _as_float(val)
        else:                                    # legacy sessions stored a bare float
            out[r, 0] = _as_float(v)
    return out


def _obs_arrays(cells) -> dict:
    out = {"cell_id": np.array([c.get("id") for c in cells], dtype=np.int64) if cells
           else np.zeros(0, dtype=np.int64)}
    for key in _NUMERIC_COLUMNS:
        if key in _FL_COLUMNS:
            continue                             # per-channel; handled below
        out[key] = np.array([_as_float(c.get(key)) for c in cells], dtype=np.float64) if cells \
            else np.zeros(0, dtype=np.float64)
    for key in _FL_COLUMNS:
        channels = _fl_channels(cells, key) or ([""] if cells else [])
        matrix = _fl_matrix(cells, key, channels)
        out[f"{key}_channels"] = np.array([str(c) for c in channels])
        out[f"{key}_all"] = matrix
        # The flat column is the FIRST channel: what every existing consumer reads, and the right
        # answer for the single-stain workflow that is all there is today.
        out[key] = matrix[:, 0] if matrix.size else np.zeros(len(cells), dtype=np.float64)
    out["excluded"] = np.array([1 if c.get("excluded") else 0 for c in cells], dtype=np.int8) \
        if cells else np.zeros(0, dtype=np.int8)
    return out


def _as_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def write_view_record(state, path: str, *, well_id: str, capture_id: str | None = None,
                      origin=(0, 0)) -> str | None:
    """Write this well's comparison record to ``path``; return the path, or ``None`` if there is
    nothing to record.

    A well with no bright field writes NOTHING rather than an empty record — an empty one would read
    as a real but blank well. A well with no cells still writes: segmentation may not have run yet,
    and the images are worth comparing on their own.
    """
    bf = state.get("bf_img")
    if bf is None:
        return None
    cells = _cells_of(state)
    payload = {
        "well_id": np.array(str(well_id)),
        "capture_id": np.array(str(capture_id or "")),
        "origin": np.asarray(origin, dtype=np.int64),
        "full_shape": np.asarray(np.asarray(bf).shape[:2], dtype=np.int64),
        "um_per_px": np.array(_as_float(state.get("um_per_px"))),
        "signature": np.array(view_signature(state)),
        "flatfield_scope": np.array(_flatfield_scope(state)),
        "bf": _downsample(bf),
    }
    fl_stack = (state.get("fl") or {}).get("stack")
    if fl_stack is not None:
        payload["fl_image"] = _downsample(fl_stack)
    payload.update(_obs_arrays(cells))
    np.savez_compressed(path, **payload)
    return path


def read_view_record(path: str) -> dict:
    """Read a record back as a plain dict of arrays (0-d arrays for the scalars, as ``np.savez``
    stores them — callers use ``str(...)`` / ``float(...)``)."""
    with np.load(path, allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


def record_fl_stats(path: str):
    """``{"n_cells", "n_fl"}`` for a record, or ``None`` if it cannot be read.

    Reads only the two columns it needs. A record is ~4.5 MB, nearly all of it thumbnails, and this
    is called for every well of a plate to paint the map — decompressing the images to count a column
    would make the answer cost more than it is worth.
    """
    try:
        with np.load(path, allow_pickle=False) as z:
            if "fl" not in z.files:
                return None
            fl = np.asarray(z["fl"], dtype=float)
            excluded = (np.asarray(z["excluded"], dtype=bool) if "excluded" in z.files
                        else np.zeros(fl.size, dtype=bool))
    except Exception:
        return None
    if excluded.size != fl.size:
        excluded = np.zeros(fl.size, dtype=bool)
    keep = fl[~excluded]
    return {"n_cells": int(keep.size), "n_fl": int(np.isfinite(keep).sum())}


#: What a cross-well gate reads: the per-cell columns and the provenance, and NOT the thumbnails.
_OBS_KEYS = ("well_id", "capture_id", "flatfield_scope", "um_per_px", "signature",
             "cell_id", "x", "y", "area_px", "fl", "fl_raw", "excluded",
             "fl_channels", "fl_all", "fl_raw_channels", "fl_raw_all")


def read_view_obs(path: str) -> dict:
    """Read a record's per-cell table and provenance WITHOUT its images.

    A gate over a full plate touches 24 records. Most of a record's ~4.5 MB is the two thumbnails,
    which a count never looks at — reading them would turn a table query into ~110 MB of image
    decompression. ``np.load`` on an npz is lazy per key, so naming the columns is the whole trick.
    """
    out = {}
    with np.load(path, allow_pickle=False) as z:
        for key in _OBS_KEYS:
            if key in z.files:
                out[key] = z[key]
    return out
