"""analysis_ingest.py — map a merged banded-acquisition result into the analysis
engine's per-cell ``art`` arrays.

Pure logic (numpy + scipy.ndimage): no Qt, no I/O — unit-testable. The napari app
calls :func:`build_art_from_merged` from its Explore-side ``_build_from_band_results``
glue; everything Qt/UI stays in the app.

The banded multi-point acquisition is merged (``pointlist_results.merge_band_results``)
into per-cell mean spectra PLUS the per-point spectra. This helper turns that into
the same shape the Explore/Results analysis already consumes (``art``: ids, wn,
preprocessed spectra, centroids, area), preprocessing per-cell means and per-point
spectra through the SAME pipeline, and retaining the per-point spectra under a new
key so nothing downstream that assumes one row per cell has to change.

Cell-id join: the export named points ``c{mosaic_id}``, so the merged ``cell_ids``
ARE the segmentation label ids — valid only for the SAME segmentation run. Any id
absent from the current label mask is dropped and counted in ``n_unmatched``.
"""
from __future__ import annotations

import numpy as np

# aliased: `round_of_cell` is a PARAMETER name in this module, so a bare import would shadow
from raman.core.acquisition_session import fl_gate_applies as _fl_gate_applies

# Store-float32 / compute-float64. The preprocessed spectra are the analysis
# engine's largest in-RAM arrays (per-cell means + every per-point sub-spectrum),
# held eagerly for the app's lifetime; float32 halves that footprint. Precision is
# not lost where it matters: the preprocessing MATH runs in float64
# (preprocess.RamanPreprocessor returns float64), and every compute consumer
# re-promotes to float64 at its boundary — group_stats/correlation
# (np.asarray(..., dtype=float)), results_snapshot's PCA/KMeans, and the interactive
# embeddings via the Results serving lambda. Verified on real Huh7 data: narrowing
# the stored matrix to float32 leaves the permutation test's significance decisions
# (fwer_sig/fdr_sig) and KMeans partition BIT-IDENTICAL, with delta/effect_size/PCA
# differing only at float32 epsilon (~1e-6 relative) — see RESEARCH_NOTEBOOK.md
# (2026-07-13) and tools/prove_float32_storage.py. Change this one constant to revert.
_STORE_DTYPE = np.float32


def build_art_from_merged(cell_ids, wavenumbers, spectra, point_spectra, groups,
                          labels, um_per_px, preprocessor, background=None,
                          excluded_ids=None, round_of_cell=None, committed=False,
                          fl_round=None, sessions=None, experiment_id=None, well_id=None):
    """Build analysis ``art`` arrays from a merged banded result.

    ``background`` (optional, ``(n_wn,)`` on the raw axis) is subtracted from every raw
    per-cell mean AND per-point spectrum BEFORE preprocessing — a measured-background
    removal from the collected blanks. ``None`` (default) is exactly the prior behavior.

    ``excluded_ids`` (optional set/iterable of cell ids) are dropped from EVERY output
    array here — the single analysis choke-point. A cell the user has excluded (a
    segmented artifact, a bad region, etc.) therefore never reaches any downstream
    viewer or statistic, even if its Raman was already acquired. ``None`` (default) is
    exactly the prior behavior. Reason-agnostic: any excluded cell is dropped.

    Parameters
    ----------
    cell_ids : (N,) int — merged per-cell ids (== segmentation label ids).
    wavenumbers : (n_wn,) float — raw spectral axis.
    spectra : (N, n_wn) float — per-cell MEAN spectra (raw), row i ↔ cell_ids[i].
    point_spectra : {(kind, cell_id): {sub_idx: raw_spectrum}} — per-point spectra.
    groups : {cell_id: gate_label} — acquisition FL-gate label per cell (or None).
    labels : (H, W) int — segmentation label mask.
    um_per_px : float or None — pixel scale; None → area reported in px².
    preprocessor : object with ``fit_transform(X, wn)``, ``transform(X)`` and a
        ``wavenumbers_`` attribute (the app's ``preprocess.RamanPreprocessor``).
    round_of_cell : {cell_id: session_id} or None — per-cell acquisition-round map. Cells
        absent from the map (legacy / single-round wells) default to ``"session0"``.
    committed : bool — True for a committed re-acquisition well (a real acquisition-session list).
        Turns ``n_unmatched > 0`` from a soft status into a hard :class:`DataModelError` (an orphaned
        measured cell means the labels were re-segmented after acquisition). Default False = legacy.
    fl_round : session_id or None — the round whose FL image produced ``groups`` (spec stat-5). Gate
        labels are then applied ONLY to cells measured in that round; a stale label on a later-round
        cell is dropped and counted in ``n_gate_out_of_round``. ``None`` (default) is exactly the
        prior behavior — every label applies, which is correct for legacy single-round wells.
    sessions : list[AcquisitionSession] or None — the well's acquisition-session list, used ONLY to
        derive the per-cell ``batch_id`` from each round's ``acq_date`` (plate/experiment spine). ``None``
        (default) → every cell gets the single legacy batch, which is exactly the prior behavior.
    experiment_id, well_id : str or None — the dataset-level identity scalars forming the composite
        ``(experiment, well, cell)`` key. Passed through verbatim; ``None`` (default) for legacy wells.

    Returns
    -------
    dict with keys ``ids, wn, wn_raw, spectra, spectra_raw, xs, ys, area, area_label, point_spectra,
    point_spectra_raw, gate_group, round_id, batch_id, experiment_id, well_id, n_unmatched``.
    ``round_id`` and ``batch_id`` are ``(N,) object`` arrays aligned to ``ids`` (session_id strings,
    and ``acq_date``-derived batch labels). ``point_spectra`` is ``{cell_id: {sub_idx: proc}}``
    (cells only), preprocessed identically to the per-cell means. ``spectra_raw`` /
    ``point_spectra_raw`` are the first-class RAW (background-subtracted, pre-preprocessing) counterparts
    (A19), stored float32. ``wn_raw`` is the NATIVE/uncropped input ``wavenumbers`` axis those raw
    spectra live on (``wn`` is the cropped preprocessed axis — the two differ whenever the preprocessor
    crops).
    """
    from scipy import ndimage as _ndi

    cell_ids = np.asarray(cell_ids).reshape(-1)
    spectra = np.asarray(spectra, dtype=float)
    wavenumbers = np.asarray(wavenumbers, dtype=float)
    labels = np.asarray(labels)

    present = set(int(v) for v in np.unique(labels) if int(v) != 0)
    excluded = set(int(x) for x in (excluded_ids or ()))
    in_present = np.array([int(c) in present for c in cell_ids], dtype=bool)
    is_excluded = np.array([int(c) in excluded for c in cell_ids], dtype=bool)
    keep = in_present & ~is_excluded
    n_unmatched = int((~in_present).sum())         # id not in this segmentation
    n_excluded = int((in_present & is_excluded).sum())   # dropped BY exclusion

    # Frozen-labels invariant (Task 1.7): for a COMMITTED well (a real acquisition-session list), a
    # measured cell with no matching label means the masks/IDs were re-segmented after acquisition —
    # its acquired spectra are now orphaned and every round_id↔cell binding is unreliable. Refuse
    # rather than silently drop it. Legacy wells (committed=False, the default) keep the soft
    # `n_unmatched` status line — behaviour-preserving for every existing caller.
    if committed and n_unmatched > 0:
        from raman.session.raman_dataset import DataModelError
        raise DataModelError(
            f"committed well has {n_unmatched} measured cell(s) with no matching segmentation label "
            "— re-segmentation orphaned acquired spectra (analysis_ingest)")

    ids = cell_ids[keep].astype(int)
    # Per-cell round_id (crit-1), aligned to the kept, ordered `ids`. `round_of_cell` maps
    # {cell_id: session_id}; a cell with no explicit round (legacy / single-round wells) defaults
    # to "session0". session_id strings are the shared keyspace with round_backgrounds.
    _rmap = {int(k): str(v) for k, v in (round_of_cell or {}).items()}
    round_id = np.array([_rmap.get(int(i), "session0") for i in ids], dtype=object)
    # Per-cell batch_id (plate/experiment spine), DERIVED from each round's acq_date and reconciled with
    # round_id. Needs no new persistence — like round_id it is re-derived at this choke-point on every
    # fresh ingest AND session load. sessions=None (legacy / single-round wells) → all LEGACY_BATCH.
    from raman.analysis.batch_grouping import derive_batch_id
    batch_id = derive_batch_id(round_id, sessions)
    means_raw = spectra[keep]
    # Measured-background removal (from the collected blanks), on the RAW spectra
    # before preprocessing. No-op when background is None (default). Applied to the
    # per-point spectra below with the same vector, so the whole analysis is consistent.
    from raman.imaging import background as _bg
    means_raw = _bg.subtract_background(means_raw, background)
    # First-class RAW per-cell means (A19): the background-subtracted spectra captured BEFORE
    # preprocessing, so the model layer can vary preprocessing independently of the stored means.
    # Stored float32 like the preprocessed matrix (analysis_ingest._STORE_DTYPE).
    spectra_raw = np.asarray(means_raw, dtype=_STORE_DTYPE)

    if ids.size == 0:                      # nothing matched this segmentation
        wn0 = np.asarray(wavenumbers, dtype=float)
        return {"ids": ids, "wn": wn0, "spectra": np.zeros((0, wn0.size), dtype=_STORE_DTYPE),
                "xs": np.zeros(0), "ys": np.zeros(0), "area": np.zeros(0),
                "area_label": "Cell Area (µm²)" if um_per_px else "Cell Area (px²)",
                "point_spectra": {}, "gate_group": {}, "round_id": round_id,
                "batch_id": batch_id, "experiment_id": experiment_id, "well_id": well_id,
                "spectra_raw": spectra_raw, "point_spectra_raw": {},
                "wn_raw": np.asarray(wavenumbers, dtype=float),
                "n_unmatched": n_unmatched, "n_excluded": n_excluded}

    # Preprocess per-cell means (fit sets the wavenumber crop); reuse the SAME
    # fitted instance to transform per-point spectra so both share crop + params.
    # fit_transform computes in float64; only the STORED array is narrowed to float32.
    proc = np.asarray(preprocessor.fit_transform(means_raw, wavenumbers), dtype=_STORE_DTYPE)
    wn = np.asarray(preprocessor.wavenumbers_, dtype=float)

    # Centroids + area from the label mask, aligned to `ids`.
    xs = np.full(ids.size, np.nan)
    ys = np.full(ids.size, np.nan)
    if ids.size:
        coms = _ndi.center_of_mass(np.ones(labels.shape), labels, list(ids))
        for k, c in enumerate(coms):
            r, cc = c
            if r == r and cc == cc:                # both finite
                ys[k] = float(r)
                xs[k] = float(cc)
    counts = np.bincount(labels.ravel())
    area_px = np.array([float(counts[c]) if c < counts.size else 0.0
                        for c in ids], dtype=float)
    if um_per_px:
        area = area_px * float(um_per_px) ** 2
        area_label = "Cell Area (µm²)"
    else:
        area = area_px
        area_label = "Cell Area (px²)"

    # Retain per-point spectra (cells only, matched ids), preprocessed the same way. Also retain the
    # first-class RAW per-point block (A19) — the SAME background-subtracted rows, captured BEFORE
    # preprocessor.transform, under identical {cid: {sub: ...}} keys and stored float32.
    kept_ids = set(int(c) for c in ids)
    pspec: dict = {}
    point_spectra_raw: dict = {}
    for key, subs in (point_spectra or {}).items():
        kind, cid = key
        if kind != "cell" or int(cid) not in kept_ids:
            continue
        order = sorted(subs.keys())
        stack = np.asarray([np.asarray(subs[s], dtype=float) for s in order],
                           dtype=float)
        stack = _bg.subtract_background(stack, background)   # same raw background
        # capture the RAW per-point block here, before transform doubles/preprocesses it.
        point_spectra_raw[int(cid)] = {int(s): np.asarray(stack[j], dtype=_STORE_DTYPE)
                                       for j, s in enumerate(order)}
        # transform computes in float64 (stack stays float64); STORED per-point narrowed.
        proc_pts = np.asarray(preprocessor.transform(stack), dtype=_STORE_DTYPE)
        pspec[int(cid)] = {int(s): proc_pts[j] for j, s in enumerate(order)}

    gate_group = {int(k): v for k, v in (groups or {}).items() if int(k) in kept_ids}

    # stat-5: an FL gate is only valid for the round its FL image was taken in. A day-0 image labels
    # every SEGMENTED cell, including ones not measured until a later visit, so a stale label would
    # otherwise ride along with a day-21 spectrum — a mislabeling whose error grows with exactly the
    # variable under study (the cell may have changed over storage; the fluorophore itself bleaches).
    # Dropped labels are COUNTED, never silently discarded. fl_round=None → prior behavior exactly.
    n_gate_out_of_round = 0
    if fl_round is not None:
        _round_by_id = {int(i): r for i, r in zip(ids, round_id)}
        scoped = {}
        for _cid, _label in gate_group.items():
            if _fl_gate_applies(_round_by_id.get(int(_cid)), fl_round):
                scoped[_cid] = _label
            else:
                n_gate_out_of_round += 1
        gate_group = scoped

    result = {
        "ids": ids, "wn": wn, "spectra": proc, "xs": xs, "ys": ys,
        "area": area, "area_label": area_label,
        "point_spectra": pspec, "gate_group": gate_group, "round_id": round_id,
        "batch_id": batch_id, "experiment_id": experiment_id, "well_id": well_id,
        "spectra_raw": spectra_raw, "point_spectra_raw": point_spectra_raw,
        "wn_raw": np.asarray(wavenumbers, dtype=float),
        "n_unmatched": n_unmatched, "n_excluded": n_excluded,
        "n_gate_out_of_round": n_gate_out_of_round,
    }
    # Enforce the data-model alignment invariants at the single analysis choke-point: a misaligned
    # dataset (rows != #cells, fl length mismatch, point layer referencing a missing cell) REFUSES to
    # build (DataModelError → the caller shows 'refuse + explain') rather than silently feeding wrong
    # data into the stats. Cheap O(n) length/subset checks. (Per-point spatial PROVENANCE is computed
    # on-demand via point_provenance — NOT here — because doing it for every cell at every build is
    # far too slow; the choke-point only enforces integrity.)
    from raman.session.raman_dataset import RamanDataset
    RamanDataset.from_art(result).validate_or_raise("analysis_ingest")
    return result
