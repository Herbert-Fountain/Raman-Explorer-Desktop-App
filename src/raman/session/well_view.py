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

THE IMAGE SHAPE CONTRACT
------------------------
``bf`` is a 2-D ``(h, w)`` thumbnail. ``fl_image`` is ALWAYS 3-D, ``(C, h, w)``, channels FIRST, even
when there is only one channel — and its trailing two axes equal ``bf``'s exactly. The key is absent
when the well has no fluorescence; it is never present-but-2-D and never present-but-mis-framed.

One axis order, always, because the alternative is a consumer guessing: a 3-plane thumbnail is
indistinguishable from a 3-pixel-tall one by shape alone. Not reduced to 2-D because this platform
predicts MANY stains from one Raman spectrum — dropping channels would lose data from a scientific
record, and projecting them into one plane would change the intensities, which this module must not
do (see :func:`_downsample`).

Pure at import: numpy + hashlib + the app logger. No Qt, no session_io. (``raman.imaging.fl_channels``
is imported lazily, only to resolve a fluorescence stack's channel axis — the one place that rule
already lives.)
"""
from __future__ import annotations

import hashlib

import numpy as np

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("well_view")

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


def _downsample(img, *, spatial=(0, 1)):
    """Stride-subsample ``img``'s SPATIAL axes to at most :data:`VIEW_MAX_EDGE` on the long edge,
    preserving aspect. Every other axis is passed through whole.

    ``spatial`` names which two axes are (height, width): ``(0, 1)`` for a plain image, ``(1, 2)`` for
    a channels-first ``(C, H, W)`` stack. It is an explicit argument rather than something inferred
    from ``ndim``, because inferring it is the bug this replaces. A fluorescence stack was handed to
    the 2-D form, so ``arr[::step, ::step]`` decimated the CHANNEL and HEIGHT axes and left WIDTH at
    full resolution: every ``fl_image`` written before 2026-07-28 is ``(C, H/step, W)``, a ~5:1
    stretched array the comparison view could not draw. The step was mis-derived too — from
    ``max(C, H)`` instead of ``max(H, W)``.

    Striding (decimation), NOT interpolation, and deliberately so: it keeps this dependency-free, and
    every surviving pixel is an ORIGINAL measured value rather than a blend of its neighbours. No
    rescaling, clipping or normalisation happens here — the float32 cast changes the storage type,
    not the numbers (the camera's uint16 range is exact in float32's 24-bit mantissa), so the stored
    thumbnail carries the instrument's own intensity units and a 65535 stays 65535. A thumbnail is
    for looking at, and any quantitative question is answered from
    the per-cell table; but a record is a scientific artifact, and pixels that silently mean
    something else would be worse than no pixels.
    """
    arr = np.asarray(img)
    y_axis, x_axis = int(spatial[0]), int(spatial[1])
    longest = max(arr.shape[y_axis], arr.shape[x_axis])
    if longest <= VIEW_MAX_EDGE:
        step = 1
    else:
        step = int(np.ceil(longest / float(VIEW_MAX_EDGE)))
    take = [slice(None)] * arr.ndim
    take[y_axis] = slice(None, None, step)
    take[x_axis] = slice(None, None, step)
    return np.ascontiguousarray(arr[tuple(take)]).astype(np.float32, copy=False)


def _fl_thumbnail(fl_stack, bf_hw):
    """The ``fl_image`` a record stores: the fluorescence decimated to thumbnail size, ALWAYS
    channels-first ``(C, h, w)``. ``None`` when the stack is not in the bright field's frame.

    The channel axis is resolved with :func:`raman.imaging.fl_channels.as_channel_stack`, the same
    rule the FL loader uses (the channel axis is the one whose length is not a bright-field spatial
    dimension), rather than a second copy of that rule here — the two would drift, and this module
    receives stacks from two places that do not agree on layout. A live save passes the app's
    collapsed channels-FIRST ``(1, H, W)``; :mod:`raman.session.view_repair` reads the operator's
    original tiff out of a bundle, which is channels-LAST ``(H, W, 3)``.

    A stack that still does not match the bright field after normalisation is REFUSED rather than
    stored. The record's whole claim is that its two thumbnails are the same field of view at the same
    scale; a mis-framed one would be drawn over the wrong cells, and dropping it degrades the record
    to "this well has no fluorescence recorded", which is at least true.
    """
    from raman.imaging.fl_channels import as_channel_stack
    try:
        stack = np.asarray(as_channel_stack(fl_stack, bf_hw))
    except (ValueError, IndexError, TypeError):
        return None
    if stack.ndim != 3 or tuple(int(n) for n in stack.shape[1:3]) != tuple(int(n) for n in bf_hw):
        return None
    return _downsample(stack, spatial=(1, 2))


def _bf_thumbnail(bf):
    """The ``bf`` a record stores: the bright field decimated to thumbnail size, ALWAYS 2-D ``(h, w)``.

    The 2-D half of the contract used to be DOCUMENTED and not enforced, while the ``fl_image`` half
    was — an asymmetry that let a 3-D bright field through. That is not a hypothetical: the old
    :mod:`raman.session.view_repair` reconstructed one from the operator's original tiff, which is
    channels-LAST. Nothing downstream noticed, because the failure is silent all the way to the
    screen: :func:`raman.app.well_compare_dialog._pixmap` reads ``h, w = buf.shape[:2]`` and hands Qt
    a grayscale image of ``h*w`` bytes from a buffer holding ``h*w*3``, so the first third of the
    interleaved RGB is drawn AS the bright field, with no error and no warning.

    A colour bright field is reduced to luminance rather than refused, because unlike a mis-framed
    fluorescence stack there is no ambiguity about what it depicts and the bright field carries no
    quantity anyone reads off the pixels — it is the backdrop the cells are looked at against. The
    fluorescence, which IS measured, is still refused rather than coerced.
    """
    a = np.asarray(bf)
    if a.ndim == 3 and a.shape[2] in (3, 4):          # channels-LAST colour: reduce to luminance
        a = a[..., :3].mean(axis=2)
    elif a.ndim == 3 and a.shape[0] in (3, 4):        # channels-FIRST colour
        a = a[:3].mean(axis=0)
    elif a.ndim != 2:
        a = np.squeeze(a)
    if a.ndim != 2:                                   # nothing sensible left; store the first plane
        a = np.asarray(a).reshape(a.shape[0], -1) if a.ndim else a
    return _downsample(np.ascontiguousarray(a))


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
                      origin=(0, 0), signature: str | None = None) -> str | None:
    """Write this well's comparison record to ``path``; return the path, or ``None`` if there is
    nothing to record.

    A well with no bright field writes NOTHING rather than an empty record — an empty one would read
    as a real but blank well. A well with no cells still writes: segmentation may not have run yet,
    and the images are worth comparing on their own.

    ``signature`` overrides the computed content token, and exists for exactly one caller:
    :func:`raman.session.view_repair.rebuild_view_record`, which rewrites a record's ENCODING without
    the well it describes having changed. That rebuild reconstructs its state from a saved bundle,
    which carries no ``labels`` image, so :func:`view_signature` would hash a different set of inputs
    and move the token although the segmentation, the cells and the readouts are all the same ones the
    record already described. A moved token means "recompute, never display" to every future consumer,
    so a repair must carry the old one forward rather than mint a new one. Left ``None`` — every other
    caller — the token is computed from ``state`` as usual.

    IMAGE SHAPES (the contract every consumer may rely on):

    * ``bf`` — 2-D ``(h, w)``.
    * ``fl_image`` — 3-D ``(C, h, w)``, channels FIRST, ALWAYS, even for a single channel; its
      ``h, w`` equal ``bf``'s exactly, because both are decimated from the same field of view at the
      same size. Channel ``i`` is ``rec["fl_image"][i]``. The key is ABSENT when the well has no
      fluorescence, or when the stack it was given is not in the bright field's frame; it is never
      present-but-2-D, so a consumer never has to guess which axis is which.
    """
    bf = state.get("bf_img")
    if bf is None:
        return None
    bf_hw = tuple(int(n) for n in np.asarray(bf).shape[:2])
    cells = _cells_of(state)
    payload = {
        "well_id": np.array(str(well_id)),
        "capture_id": np.array(str(capture_id or "")),
        "origin": np.asarray(origin, dtype=np.int64),
        "full_shape": np.asarray(bf_hw, dtype=np.int64),
        "um_per_px": np.array(_as_float(state.get("um_per_px"))),
        "signature": np.array(str(signature) if signature else view_signature(state)),
        "flatfield_scope": np.array(_flatfield_scope(state)),
        "bf": _bf_thumbnail(bf),
    }
    fl_stack = (state.get("fl") or {}).get("stack")
    if fl_stack is not None:
        thumbnail = _fl_thumbnail(fl_stack, bf_hw)
        if thumbnail is None:
            _logger.warning(
                "well %s: the fluorescence stack %s is not in the bright field's %s frame, so the "
                "view record is written WITHOUT a fluorescence thumbnail rather than with a "
                "mis-framed one", well_id, tuple(np.asarray(fl_stack).shape), bf_hw)
        else:
            payload["fl_image"] = thumbnail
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
