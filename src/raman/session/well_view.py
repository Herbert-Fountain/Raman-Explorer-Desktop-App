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
Plane ``i`` is the colour ``fl_image_cids[i]`` (named ``fl_image_names[i]``): one plane per loaded
colour in slot order, Blue then Green then Red, each decimated on its own.

One axis order, always, because the alternative is a consumer guessing: a 3-plane thumbnail is
indistinguishable from a 3-pixel-tall one by shape alone. Not reduced to 2-D because this platform
predicts MANY stains from one Raman spectrum — dropping channels would lose data from a scientific
record, and projecting them into one plane would change the intensities, which this module must not
do (see :func:`_downsample`).

Pure at import: numpy + hashlib + the app logger. No Qt, no session_io. (``raman.imaging.fl_slots`` is
imported lazily, for the colour slots and channel records — the one place those rules live.)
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


def fl_state_from_planes(planes, *, names=None, readout_flatfield=None) -> dict:
    """A fluorescence state dict holding exactly ``planes``, shaped like the live one.

    ``planes`` is ``{cid: 2-D plane}`` in the bright field's frame. ``names`` is ``{cid: stain name}``
    and may name a colour with no plane (its readouts ride on the cells while its file is not loaded).
    ``readout_flatfield`` is the per-colour provenance ``{cid: {"applied", "scope", ...}}``.

    The slide split and the bundle repair assemble a well's fluorescence from pieces rather than from a
    live window; handing :func:`write_view_record` this ONE shape keeps a single reader of it, where two
    shapes would be two rules for which plane is which colour. A cid that is not a colour slot is
    refused rather than stored under a colour it does not have.
    """
    from raman.imaging import fl_slots as _fls
    planes = {str(cid): p for cid, p in (planes or {}).items()}
    names = {str(cid): n for cid, n in (names or {}).items()}
    unknown = sorted((set(planes) | set(names)) - set(_fls.SLOT_BY_CID))
    if unknown:
        raise ValueError(f"no fluorescence colour has the channel id {unknown} "
                         f"(Blue is '0', Green '1', Red '2')")
    fl = {"channels": {}, "gates": {}, "gate_channel": None,
          "readout_flatfield": {str(cid): dict(prov or {})
                                for cid, prov in (readout_flatfield or {}).items()}}
    for slot in _fls.SLOTS:
        if slot.cid not in planes and slot.cid not in names:
            continue
        rec = _fls.ensure_channel(fl, slot.cid)
        rec["plane"] = planes.get(slot.cid)
        if names.get(slot.cid):
            rec["name"] = str(names.get(slot.cid))
    return fl


def _channel_name(fl, cid, colours_recorded=True) -> str:
    """The display name a record stores for ``cid``: the typed stain name, else the colour's label. A
    readout key that is not a colour slot (a legacy scalar column is keyed ``""``) is stored as itself.

    When the ids are NOT colours (``colours_recorded`` False, a schema 3 bundle's one channel kept under
    ``"0"``) there is no colour label to fall back on: the typed stain name, or ``""``. Falling back to
    the slot label wrote "Blue" for a stain that may have been displayed in green."""
    from raman.imaging import fl_slots as _fls
    cid = str(cid)
    if cid not in _fls.SLOT_BY_CID:
        return cid
    if not colours_recorded:
        return str((_fls.channel(fl, cid) or {}).get("name") or "").strip()
    return str(_fls.display_name(fl, cid))


def colours_recorded(record) -> bool:
    """Does this record say which COLOUR each of its channel ids is?

    ``False`` for two kinds of record, whose ids are keys and not colour slots: one written before
    colours were tracked (it has no ``fl_flat_cid``), and one that says so itself
    (``fl_colours_recorded`` False, which :func:`write_view_record` writes for a repaired schema 3
    bundle). A consumer matching stains across wells, or ranging pictures by colour, must not read such
    an id as Blue, Green or Red.
    """
    if "fl_flat_cid" not in record:
        return False
    flag = record.get("fl_colours_recorded")
    return True if flag is None else bool(np.asarray(flag))


def _fl_plane_thumbnail(plane, bf_hw):
    """ONE colour's plane decimated to thumbnail size, or ``None`` when it is not a 2-D plane in the
    bright field's frame.

    Each colour is decimated ON ITS OWN, before any stacking: a colour is one bright-field-size plane
    (~1.5 GB for a Keyence whole slide), and stacking three first would allocate an N x H x W copy at
    full resolution only to throw most of it away. A mis-framed colour is refused here individually,
    rather than taking the other colours' thumbnails down with it. The record's whole claim is that its
    thumbnails are one field of view at one scale, so a mis-framed plane is left out, not coerced.
    """
    arr = np.asarray(plane)
    if arr.ndim != 2 or tuple(int(n) for n in arr.shape) != tuple(int(n) for n in bf_hw):
        return None
    return _downsample(arr)


def _fl_image(fl, bf_hw, well_id):
    """``(fl_image, cids)`` for a record: every loaded colour's thumbnail, stacked channels-first in
    slot order (Blue, Green, Red), with the colour id of each plane. ``(None, [])`` when no colour is
    loaded or none is in the bright field's frame.

    MIXED DTYPES. Colours arrive in their own dtypes (the LaminB1 Red export is uint8 beside uint16 Blue
    and Green). Every thumbnail is float32 because :func:`_downsample` casts each plane on its own, and
    float32 holds every uint8 and uint16 value exactly: a Red 131 is stored as 131.0 beside a Blue
    40000.0, each in its own instrument units. Nothing is rescaled to a common range; the colours are
    different stains on different detectors, and a consumer ranges each plane separately.
    """
    from raman.imaging import fl_slots as _fls
    thumbs, cids = [], []
    for cid in _fls.loaded_cids(fl):
        plane = _fls.plane(fl, cid)
        thumb = _fl_plane_thumbnail(plane, bf_hw)
        if thumb is None:
            _logger.warning(
                "well %s: the %s fluorescence plane %s is not in the bright field's %s frame, so it is "
                "left out of the view record rather than stored mis-framed", well_id,
                _fls.SLOT_BY_CID[cid].label, tuple(np.asarray(plane).shape), tuple(bf_hw))
            continue
        thumbs.append(thumb)
        cids.append(cid)
    if not thumbs:
        return None, []
    return np.stack(thumbs, axis=0), cids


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


def _scope_of(prov, cid) -> str:
    """One colour's recorded correction scope, ``''`` when it has no applied correction."""
    p = (prov or {}).get(str(cid)) or {}
    return str(p.get("scope") or "") if p.get("applied") else ""


def _flatfield_scope(state, flat_cid: str = "") -> str:
    """Over which frame was the FLAT column's illumination correction fitted — ``'capture'``,
    ``'image'``, or ``''`` when none was applied to it.

    Recorded because a shared exposure is necessary but NOT sufficient for comparing two wells: if each
    well's correction was fitted on its own crop, the between-well illumination difference was never
    removed. The comparison must be able to say so rather than infer comparability from the shared
    capture alone.

    It describes the flat column's colour ONLY. It used to merge every colour's provenance, so a record
    whose flat column was uncorrected while another colour was capture-corrected reported ``'capture'``,
    and the comparison vouched for numbers nobody had corrected. A legacy record whose readouts are
    bare scalars has no colour to look up (``flat_cid == ""``) and keeps the merged rule it was written
    under.
    """
    prov = ((state.get("fl") or {}).get("readout_flatfield") or {})
    if flat_cid:
        return _scope_of(prov, flat_cid)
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


def _obs_arrays(cells, fl=None, colours_recorded=True) -> dict:
    fl = fl if fl is not None else {}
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
        # The flat column is the FIRST channel in cid order, which for the colour slots is Blue, then
        # Green, then Red: what every existing consumer reads. The record names WHICH colour that is,
        # so a comparison can tell when two wells' flat columns are different stains.
        out[key] = matrix[:, 0] if matrix.size else np.zeros(len(cells), dtype=np.float64)
        out[f"{key}_flat_cid"] = np.array(str(channels[0]) if channels else "")
    out["fl_channel_names"] = np.array([_channel_name(fl, c, colours_recorded)
                                        for c in out["fl_channels"]], dtype=str)
    out["excluded"] = np.array([1 if c.get("excluded") else 0 for c in cells], dtype=np.int8) \
        if cells else np.zeros(0, dtype=np.int8)
    # WHY each cell was left out, not merely THAT it was. A rule's removals and an operator's hand
    # removals are different populations and a count that merges them is a count of two things.
    out["excl_reason"] = np.array([str(c.get("excl_reason") or "") for c in cells], dtype=str) \
        if cells else np.zeros(0, dtype=str)
    return out


def _as_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def _measurement_source(state) -> str:
    """Which scale an area in this record may be converted with, named. ``""`` when there is none.

    Imported inside the function, like ``fl_slots`` and for the same reason: this module's import
    surface is numpy + hashlib + the logger (see the module docstring), and a reader of that line has to
    be able to trust it. ``well_gate`` imports the same pure rule at module level because it makes no
    such promise. Either way the rule itself is asked, never copied.
    """
    from raman.imaging.image_scale import measurement_scale
    return measurement_scale(state)[1] or ""


def write_view_record(state, path: str, *, well_id: str, capture_id: str | None = None,
                      origin=(0, 0), signature: str | None = None,
                      colours_recorded: bool = True) -> str | None:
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
    * ``fl_image`` — 3-D ``(C, h, w)``, channels FIRST, ALWAYS, even for a single colour; its ``h, w``
      equal ``bf``'s exactly. One plane per loaded colour in slot order; plane ``i`` is colour
      ``fl_image_cids[i]``, named ``fl_image_names[i]``. The keys are ABSENT when no colour is loaded
      or none is in the bright field's frame; never present-but-2-D.

    COLOUR PROVENANCE: ``fl_flat_cid`` / ``fl_raw_flat_cid`` name the colour of the flat ``fl`` /
    ``fl_raw`` columns, ``fl_channel_names`` names each ``fl_channels`` column,
    ``fl_flatfield_scopes`` holds each column's correction scope, and ``flatfield_scope`` is the flat
    column's.

    ``colours_recorded`` (stored as ``fl_colours_recorded``) says whether those ids ARE colours. It is
    ``False`` for exactly one caller, the repair of a schema 3 bundle: that bundle's one channel is kept
    under ``"0"`` because its cells table is keyed ``"0"``, but the ``"0"`` was a plane index and the
    stain may have been displayed in green or red. The ids still bind each picture plane to its readout
    column; they are simply not a colour anyone may be told (:func:`colours_recorded`).
    """
    from raman.imaging.image_scale import measured_fit_scale as _fit_scale
    bf = state.get("bf_img")
    if bf is None:
        return None
    bf_hw = tuple(int(n) for n in np.asarray(bf).shape[:2])
    cells = _cells_of(state)
    fl = state.get("fl") or {}
    obs = _obs_arrays(cells, fl, colours_recorded)
    flat_cid = str(obs["fl_flat_cid"])
    prov = fl.get("readout_flatfield") or {}
    payload = {
        "well_id": np.array(str(well_id)),
        "capture_id": np.array(str(capture_id or "")),
        "origin": np.asarray(origin, dtype=np.int64),
        "full_shape": np.asarray(bf_hw, dtype=np.int64),
        # The LANDMARK FIT's scale, asked of `image_scale.fit_scale` — `state["um_per_px"]` while a
        # registration stands, else the persisted `fit_um_per_px`. Read through that one function and not
        # off `um_per_px` directly, because `um_per_px` is withdrawn whenever the registration is (a
        # committed well's reopen) while the operator's measurement of this image's pixel is not: reading
        # the raw field wrote NaN into the record of every well whose fit had been stood down, and the
        # plate comparison then reported Herb's well A5 at 653 µm² median while A5's own bundle reported
        # 2641 (measured 2026-09-23).
        # ...and since 2026-09-23 it is the fit that measures this image, which is the well's OWN when it
        # has one and otherwise the one measured in another well of the SAME capture (a crop does not
        # change µm/px). `um_per_px_source` below says WHICH, so a sibling's record can never be read as a
        # fit it does not have; `measured_fit_scale` is the one place that preference is written.
        "um_per_px": np.array(_as_float(_fit_scale(state)[0])),
        # The image's OWN scale, and which source the areas in this record may be converted with.
        # `um_per_px` is the landmark FIT and only that — four export interlocks read it as "is this
        # mount registered" — so a slide with no landmarks has no fit and its cell areas would have no
        # scale at all. `measurement_scale` is the one rule for the preference, asked here rather than
        # re-implemented, so the record and the app cannot disagree about which scale an area used.
        "image_um_per_px": np.array(_as_float(state.get("image_um_per_px"))),
        "um_per_px_source": np.array(str(_measurement_source(state))),
        "signature": np.array(str(signature) if signature else view_signature(state)),
        "flatfield_scope": np.array(_flatfield_scope(state, flat_cid)),
        "fl_flatfield_scopes": np.array([_scope_of(prov, c) for c in obs["fl_channels"]], dtype=str),
        "fl_colours_recorded": np.array(bool(colours_recorded)),
        "bf": _bf_thumbnail(bf),
    }
    fl_image, image_cids = _fl_image(fl, bf_hw, well_id)
    if fl_image is not None:
        payload["fl_image"] = fl_image
        payload["fl_image_cids"] = np.array(image_cids, dtype=str)
        payload["fl_image_names"] = np.array([_channel_name(fl, c, colours_recorded)
                                              for c in image_cids], dtype=str)
    payload.update(obs)
    np.savez_compressed(path, **payload)
    return path


#: The keys that say which colour each picture plane and the flat column are. A consumer handed a
#: record's pictures without these can only draw plane 0, which is a different stain from the numbers
#: beside it whenever a loaded colour has no readouts (see
#: :func:`raman.session.well_compare.flat_colour_picture`), so every caller that passes a picture on
#: passes these with it.
PICTURE_KEYS = ("fl_image_cids", "fl_image_names", "fl_flat_cid", "fl_channels", "fl_channel_names",
                "fl_colours_recorded")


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


#: What a cross-well gate reads: the per-cell columns and the provenance, and NOT the thumbnails. The
#: colour of the flat column travels with it, so a verdict built from these (Gate and Counts, Trends)
#: can say when two wells' flat columns are different stains.
_OBS_KEYS = ("well_id", "capture_id", "flatfield_scope", "um_per_px", "image_um_per_px",
             "um_per_px_source", "signature",
             "cell_id", "x", "y", "area_px", "fl", "fl_raw", "excluded", "excl_reason",
             "fl_channels", "fl_all", "fl_raw_channels", "fl_raw_all",
             "fl_flat_cid", "fl_raw_flat_cid", "fl_channel_names", "fl_flatfield_scopes",
             "fl_colours_recorded")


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
