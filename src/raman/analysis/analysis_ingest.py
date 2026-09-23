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

# Identifier of the cosmic-ray POLICY this module implements, folded into BuildRecipe.signature()
# so a cached art built under a different policy is stale rather than silently mixed. BUMP IT
# whenever the exclusion rule changes shape (a threshold change already moves the signature via
# the preprocessor's params). See RESEARCH_NOTEBOOK.md 2026-07-21.
SPIKE_POLICY_ID = "wh-point-exclusion-v1"


def spike_excluded_means(point_spectra, cell_ids, background, kept_indices, threshold):
    """THE point-level cosmic-ray exclusion — one implementation, used by BOTH co-primary arms.

    The preprocessed arm REPAIRS a Whitaker-Hayes-flagged spectrum; the truly-RAW arm cannot
    (despiking it would make it not raw), so the affected POINT is excluded and the cell's mean
    re-formed from the survivors. Exclusion is at the POINT, never the cell: the whole-cell rule
    is measurably BIASED because its rate scales with points-per-cell, which correlates with FL
    and area — it would select on the outcome variable. There is deliberately NO minimum-
    surviving-points floor, for the same reason (see the notebook entry).

    ``point_spectra`` is the MergedResult ``(kind, cell_id) -> {sub: spectrum}`` map;
    ``kept_indices`` selects the CROPPED analysis window the criterion is defined on (the
    Rayleigh edge would otherwise dominate the modified-z statistic), and ``background`` is the
    measured blank subtracted before detection so the detector sees exactly what the
    preprocessed arm's despiker sees.

    Returns ``(means, excluded, surviving)``:

    ``means``      ``{cell_id: mean of the surviving points}`` for cells with at least one
                   exclusion AND at least one survivor. RAW (the caller subtracts the background
                   afterwards, exactly as it does for an untouched cell) and averaged in the SAME
                   insertion order ``merge_band_results`` uses, so the only difference from the
                   merged mean is WHICH points are in it — a cell with nothing excluded would
                   reproduce its merged mean bit-for-bit, and is therefore left untouched.
    ``excluded``   ``{cell_id: (sub, ...)}`` every flagged sub-point, lost cells included.
    ``surviving``  ``{cell_id: n}`` surviving points, for every cell that HAS per-point spectra
                   (a cell with none — a legacy/rehydrated result — is absent, and no exclusion
                   is possible for it).
    """
    from raman.imaging import background as _bg
    from raman.imaging.preprocess import spike_flags

    wanted = set(int(c) for c in cell_ids)
    means, excluded, surviving = {}, {}, {}
    for key, subs in (point_spectra or {}).items():
        kind, cid = key
        if kind != "cell" or int(cid) not in wanted or not subs:
            continue
        order = list(subs.keys())                      # merge_band_results' own order
        stack = np.asarray([np.asarray(subs[s], dtype=float) for s in order], dtype=float)
        det = _bg.subtract_background(stack, background)[:, kept_indices]
        hit = spike_flags(det, threshold=threshold).any(axis=1)
        surviving[int(cid)] = int((~hit).sum())
        if not hit.any():
            continue                                   # strict no-op: keep the merged mean
        excluded[int(cid)] = tuple(int(order[j]) for j in np.flatnonzero(hit))
        if not hit.all():
            means[int(cid)] = np.mean(np.stack(stack[~hit]), axis=0)
    return means, excluded, surviving


def _spike_crop_indices(preprocessor, X, wavenumbers):
    """Crop indices of the analysis window the exclusion detector runs on, or ``None`` when the
    policy does not apply. ``None`` for a preprocessor with despiking OFF (one rule, two policies:
    no repair means no exclusion either, or the two arms would cover different cells) and for a
    duck-typed stub without the fit/crop surface — the exclusion then degrades to a strict no-op,
    the same way ``build_recipe._preprocess_config_of`` degrades."""
    if not getattr(preprocessor, "despike_enabled", False):
        return None
    # `fit_axis` where it exists, `fit` otherwise (a duck-typed stub). The distinction is not
    # cosmetic once the substrate stage exists: a full `fit` would run the entire pipeline over
    # this matrix — which is the PRE-background-subtraction, PRE-spike-re-averaging one — and fit
    # a substrate direction from it that `fit_transform` immediately replaces.
    fit = getattr(preprocessor, "fit_axis", None) or getattr(preprocessor, "fit", None)
    if not callable(fit):
        return None
    fit(X, wavenumbers)                     # crop indices depend only on the wavenumber axis
    kept = getattr(preprocessor, "kept_indices_", None)
    return None if kept is None else np.asarray(kept, dtype=int)


def _foreground_pixels(labels):
    """Flat (raster-order) indices and label values of every NON-ZERO pixel of the mask.

    The single full-frame pass the build makes. Everything the label mask is needed for — which
    ids are present, each cell's pixel count, each cell's centroid — is a function of the
    foreground alone, and the foreground of a real mosaic mask is a few million pixels out of
    ~190 million. Doing the pass once here is what lets the geometry below avoid the frame.

    2-D is enforced here rather than assumed: the geometry recovers (row, column) by dividing the
    flat index by the frame width, so a mask of any other rank would yield plausible-looking but
    WRONG centroids instead of failing. The scipy path it replaced happened to raise on unpacking;
    this keeps that a hard error rather than a silent coordinate corruption.
    """
    if np.ndim(labels) != 2:
        raise ValueError(f"labels must be a 2-D mask, got shape {np.shape(labels)}")
    flat = np.ravel(labels)
    idx = np.flatnonzero(flat)
    return idx, flat[idx]


def _label_geometry(fg_idx, fg_lab, width, ids):
    """Per-``ids`` centroid (``ys`` = row, ``xs`` = column) and pixel area, from the foreground.

    Replaces ``ndi.center_of_mass(np.ones(labels.shape), labels, ids)`` plus
    ``np.bincount(labels.ravel())``, which allocated a full-resolution float64 weight array
    (1.5 GB on Herb's 13294x14375 mosaic) and swept the whole frame four more times.

    The results are BIT-IDENTICAL, not merely close, and that is provable rather than incidental:
    with unit weights the centroid IS the mean row/column index over a label's pixels, so both
    implementations divide the same index sum by the same pixel count. Those sums and counts are
    integers bounded by (pixels in a cell) x (frame dimension) — order 1e7 here, against float64's
    2**53 exact-integer range — so they are represented exactly no matter what order the two
    implementations accumulate them in, and the single division that follows rounds identical
    operands identically. Held to ``np.array_equal`` by
    ``test_label_geometry_bit_identical_to_full_resolution_reference``.
    """
    counts = np.bincount(fg_lab)
    rows = fg_idx // width
    cols = fg_idx - rows * width
    n = counts.size
    row_sum = np.bincount(fg_lab, weights=rows, minlength=n)
    col_sum = np.bincount(fg_lab, weights=cols, minlength=n)

    xs = np.full(ids.size, np.nan)
    ys = np.full(ids.size, np.nan)
    area_px = np.zeros(ids.size, dtype=float)
    for k, c in enumerate(int(v) for v in ids):
        if c >= n or counts[c] == 0:               # id carries no pixel in this mask
            continue
        area_px[k] = float(counts[c])
        ys[k] = row_sum[c] / counts[c]
        xs[k] = col_sum[c] / counts[c]
    return xs, ys, area_px


def build_art_from_merged(recipe):
    """Build analysis ``art`` arrays from a :class:`~raman.analysis.build_recipe.BuildRecipe` — the
    complete, explicit input set. Reads ONLY the recipe: no module-global data, no ``_state``, no
    widgets (enforced by ``test_build_recipe_purity``). Anything that can change the built art is
    therefore a recipe field, hence in ``recipe.signature()`` — the completeness-by-construction that
    makes the staleness fingerprint safe. Use ``build_recipe.from_parts`` to build a recipe from the
    historical loose-arg inputs.

    Semantics of the inputs are unchanged from the pre-recipe signature and now live on the recipe:
    ``background_on`` derives the measured-blank vector HERE from ``recipe.point_spectra`` (via
    ``mean_blank_spectrum``) and subtracts it from every raw per-cell mean AND per-point spectrum
    before preprocessing (``False`` = no subtraction). ``excluded_ids`` are dropped from EVERY output
    array — the single analysis choke-point, so an excluded cell never reaches any viewer/statistic.
    ``round_of_cell``/``committed``/``fl_round``/``sessions``/``experiment_id``/``well_id`` carry the
    round-provenance, frozen-labels guard, FL-round scoping, and plate/experiment spine exactly as
    before. See ``BuildRecipe`` for the per-field contract.

    ``recipe.preprocessor`` may carry the optional SUBSTRATE-CORRECTED representation
    (``raman.core.substrate``). When it does, the direction is fitted ONCE from the cohort of
    per-cell means inside ``fit_transform`` and reused by every ``transform`` below, so the means
    and the per-point spectra are in one representation; the built art records which one in
    ``substrate_policy`` (``""`` = the shipped representation). The correction deliberately does
    NOT touch ``spectra_raw`` / ``point_spectra_raw``: the co-primary RAW arm is raw by definition,
    and its whole value is being the arm that no representation choice has acted on. A well too
    small (or an axis too narrow) to identify a substrate direction RAISES rather than falling
    back — an art stamped "corrected" that was not corrected is the worst outcome available.

    Returns
    -------
    dict with keys ``ids, wn, wn_raw, spectra, spectra_raw, xs, ys, area, area_label, point_spectra,
    point_spectra_raw, point_xy, gate_group, round_id, batch_id, experiment_id, well_id,
    n_unmatched``. ``point_xy`` is ``{cell_id: {sub_idx: (x, y)}}`` — each surviving point's PLANNED
    pixel in the ``labels`` frame, from ``recipe.sample_points``; ``{}`` when the acquisition recorded
    none (they are never inferred here).
    ``round_id`` and ``batch_id`` are ``(N,) object`` arrays aligned to ``ids`` (session_id strings,
    and ``acq_date``-derived batch labels). ``point_spectra`` is ``{cell_id: {sub_idx: proc}}``
    (cells only), preprocessed identically to the per-cell means. ``spectra_raw`` /
    ``point_spectra_raw`` are the first-class RAW (background-subtracted, pre-preprocessing) counterparts
    (A19), stored float32. ``substrate_policy`` is the spectral representation the art was built
    under. ``wn_raw`` is the NATIVE/uncropped input ``wavenumbers`` axis those raw
    spectra live on (``wn`` is the cropped preprocessed axis — the two differ whenever the preprocessor
    crops).
    """
    from raman.core import substrate as _sub
    from raman.imaging import background as _bg

    # The recipe's representation stamp and the preprocessor that will actually produce the
    # spectra must agree, BEFORE anything is computed. ``BuildRecipe`` is a plain dataclass, so a
    # hand-assembled one can pair a corrected preprocessor with a legacy stamp; the result would be
    # corrected spectra carrying a fingerprint that compares equal to uncorrected arts, and they
    # would then be pooled. Every in-repo assembly site derives the stamp from the preprocessor
    # (``build_recipe._substrate_policy_of``), so this can only fire on a hand-built recipe — which
    # is exactly the case worth refusing.
    _token = getattr(recipe.preprocessor, "substrate_policy_token", None)
    _sub.refuse_if_mixed(getattr(recipe, "substrate_policy", ""),
                         str(_token() or "") if callable(_token) else "",
                         what="the build recipe's spectral-representation stamp")

    cell_ids = recipe.cell_ids
    wavenumbers = recipe.wavenumbers
    spectra = recipe.spectra
    point_spectra = recipe.point_spectra
    groups = recipe.groups
    labels = recipe.labels
    um_per_px = recipe.um_per_px
    # WHERE that scale came from, carried into the art beside the areas it converts, so a reader of a
    # µm² number can say which of the four sources produced it (image_scale.SCALE_SOURCE_*) instead of
    # having to assume. None when nothing recorded an origin, which is itself the answer.
    um_per_px_source = getattr(recipe, "um_per_px_source", None)
    preprocessor = recipe.preprocessor
    background = _bg.mean_blank_spectrum(point_spectra) if recipe.background_on else None
    excluded_ids = recipe.excluded_ids
    round_of_cell = recipe.round_of_cell
    committed = recipe.committed
    fl_round = recipe.fl_round
    sessions = recipe.sessions
    experiment_id = recipe.experiment_id
    well_id = recipe.well_id

    cell_ids = np.asarray(cell_ids).reshape(-1)
    spectra = np.asarray(spectra, dtype=float)
    wavenumbers = np.asarray(wavenumbers, dtype=float)
    labels = np.asarray(labels)

    # One pass over the mask; presence AND the geometry below both read the foreground it yields
    # (np.unique over the full frame cost 0.7 s on a real mosaic mask, for a set of ~2,000 ids).
    fg_idx, fg_lab = _foreground_pixels(labels)
    present = set(int(v) for v in np.unique(fg_lab))    # 0 is excluded by construction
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

    # Point-level cosmic-ray exclusion, BEFORE the per-cell mean is formed — the placement is the
    # whole point: forming the mean first would bake the spike into both co-primary arms, and the
    # raw arm cannot despike it away. A cell is dropped only when EVERY one of its points is
    # flagged; otherwise its mean is re-formed from the survivors below. Runs off the same
    # detector the preprocessed arm repairs with (spike_excluded_means).
    spike_means, spike_excluded, spike_surviving = {}, {}, {}
    spike_window = (_spike_crop_indices(preprocessor, spectra[keep], wavenumbers)
                    if ids.size else None)
    if spike_window is not None:
        spike_means, spike_excluded, spike_surviving = spike_excluded_means(
            point_spectra, ids, background, spike_window,
            float(getattr(preprocessor, "despike_threshold", 0.0)))
        lost = np.array([spike_surviving.get(int(c), 1) == 0 for c in ids], dtype=bool)
        if lost.any():
            keep[np.flatnonzero(keep)[lost]] = False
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
    means_raw = spectra[keep]              # boolean-mask index: already a copy, never aliases input
    for k, c in enumerate(int(v) for v in ids):
        if c in spike_means:               # re-averaged from the surviving points only
            means_raw[k] = spike_means[c]
    # Measured-background removal (from the collected blanks), on the RAW spectra
    # before preprocessing. No-op when background is None. Applied to the per-point
    # spectra below with the same vector, so the whole analysis is consistent.
    means_raw = _bg.subtract_background(means_raw, background)
    # First-class RAW per-cell means (A19): the background-subtracted spectra captured BEFORE
    # preprocessing, so the model layer can vary preprocessing independently of the stored means.
    # Stored float32 like the preprocessed matrix (analysis_ingest._STORE_DTYPE).
    spectra_raw = np.asarray(means_raw, dtype=_STORE_DTYPE)

    # Auditable per-point exclusion record (these numbers go in the paper). Deliberately NOT the
    # operator's exclusions_log.csv: that log is an append-only record of USER decisions (who
    # excluded which cell, when, and whether it had been measured), while this is a deterministic
    # function of the data and the policy, recomputed on every build. Writing it there would append
    # rows on every rebuild, need a user/timestamp for a non-event, and carry no sub-point column.
    # Derived-and-exposed keeps it incapable of drifting from what the build actually used.
    spike_audit = {
        "n_spike_points_excluded": int(sum(len(v) for v in spike_excluded.values())),
        "n_spike_cells_lost": int(sum(1 for v in spike_surviving.values() if v == 0)),
        "n_spike_cells_reaveraged": int(len(spike_means)),
        # lost cells are kept in both maps ON PURPOSE — they are the rows a reader most needs.
        "spike_excluded_points": {int(k): v for k, v in spike_excluded.items()},
        "spike_surviving_points": {int(k): int(v) for k, v in spike_surviving.items()},
        "n_spike_reaveraged_still_flagged": 0,
        "spike_policy": SPIKE_POLICY_ID,
    }

    # WHICH SPECTRAL REPRESENTATION this art is — "" for the shipped one, otherwise the
    # substrate-correction policy token (raman.core.substrate). Stamped on the art itself, not
    # only in the build signature, because the signature answers "is this stale" while a reader
    # of the art needs to answer "what is this a measurement OF". A number carried without it is
    # not interpretable, and two arts built under different representations must never be pooled.
    substrate_policy = str(getattr(recipe, "substrate_policy", "") or "")
    # Filled in after the fit below. `None` under the shipped representation — deliberately not an
    # empty dict, so "no correction ran" cannot be misread as "a correction ran and found nothing".
    substrate_diagnostics = None

    if ids.size == 0:                      # nothing matched this segmentation
        wn0 = np.asarray(wavenumbers, dtype=float)
        return {"ids": ids, "wn": wn0, "spectra": np.zeros((0, wn0.size), dtype=_STORE_DTYPE),
                "xs": np.zeros(0), "ys": np.zeros(0), "area": np.zeros(0),
                "area_label": "Cell Area (µm²)" if um_per_px else "Cell Area (px²)",
                "area_um_per_px": (float(um_per_px) if um_per_px else None),
                "area_um_per_px_source": um_per_px_source,
                "point_spectra": {}, "gate_group": {}, "round_id": round_id,
                "batch_id": batch_id, "experiment_id": experiment_id, "well_id": well_id,
                "spectra_raw": spectra_raw, "point_spectra_raw": {},
                "wn_raw": np.asarray(wavenumbers, dtype=float),
                "n_unmatched": n_unmatched, "n_excluded": n_excluded,
                "substrate_policy": substrate_policy,
                "substrate_diagnostics": substrate_diagnostics, **spike_audit}

    # Preprocess per-cell means (fit sets the wavenumber crop); reuse the SAME
    # fitted instance to transform per-point spectra so both share crop + params.
    # fit_transform computes in float64; only the STORED array is narrowed to float32.
    proc = np.asarray(preprocessor.fit_transform(means_raw, wavenumbers), dtype=_STORE_DTYPE)
    wn = np.asarray(preprocessor.wavenumbers_, dtype=float)
    # How well the fitted substrate direction matched the MEASURED substrate in this well, plus
    # how rank-1 the substrate-window covariance actually was. The policy token says which
    # correction ran; this says whether it identified anything, and it is what a methods section
    # has to quote. Captured here, right after the one fit, so it cannot drift from the spectra.
    _diag = getattr(preprocessor, "substrate_diagnostics_", None)
    substrate_diagnostics = dict(_diag) if _diag else None

    # KNOWN RESIDUAL, reported rather than acted on: averaging shrinks the MAD, so a re-formed mean
    # can trip the detector even though none of its surviving points did. A second pass would be an
    # unregistered iterative rule whose cell loss scales with points-per-cell — the exact
    # outcome-correlated bias point-level exclusion exists to avoid — so these are COUNTED, kept,
    # and reported. (Measured on the real well: 1 such cell.)
    if spike_means and spike_window is not None:
        from raman.imaging.preprocess import spike_flags as _spike_flags
        _re = np.asarray([means_raw[k] for k, c in enumerate(int(v) for v in ids)
                          if c in spike_means], dtype=float)
        spike_audit["n_spike_reaveraged_still_flagged"] = int(_spike_flags(
            _re[:, spike_window],
            threshold=float(preprocessor.despike_threshold)).any(axis=1).sum())

    # Centroids + area from the label mask, aligned to `ids` — bit-identical to the
    # full-resolution scipy path this replaced (see _label_geometry).
    xs, ys, area_px = _label_geometry(fg_idx, fg_lab, labels.shape[1], ids)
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
    # The PLANNED pixel of each acquired point, carried through the choke-point under the same keys
    # and filtered by the same rules as the spectra: a cell the label mask does not match, an excluded
    # cell, and a cosmic-excluded POINT all lose their position here too. A position that outlived the
    # spectrum it belongs to would put a coloured spot (or an interpolated field) at a measurement the
    # analysis rejected. Empty when the acquisition recorded no positions -- never reconstructed here,
    # because this function is pure and a recomputed position is a different KIND of fact (see
    # raman.analysis.point_positions, which is where that inference lives and is labelled).
    point_xy: dict = {}
    recorded_xy = getattr(recipe, "sample_points", None) or {}
    for key, subs in (point_spectra or {}).items():
        kind, cid = key
        if kind != "cell" or int(cid) not in kept_ids:
            continue
        # A cosmic-excluded point leaves the analysis ENTIRELY — the same total-exclusion rule an
        # excluded CELL gets at this choke-point. Leaving it in these layers would hand a per-point
        # consumer the very spike the cell mean rejected.
        dropped = set(spike_excluded.get(int(cid), ()))
        order = [s for s in sorted(subs.keys()) if int(s) not in dropped]
        if not order:
            continue
        stack = np.asarray([np.asarray(subs[s], dtype=float) for s in order],
                           dtype=float)
        stack = _bg.subtract_background(stack, background)   # same raw background
        # capture the RAW per-point block here, before transform doubles/preprocesses it.
        point_spectra_raw[int(cid)] = {int(s): np.asarray(stack[j], dtype=_STORE_DTYPE)
                                       for j, s in enumerate(order)}
        # transform computes in float64 (stack stays float64); STORED per-point narrowed.
        proc_pts = np.asarray(preprocessor.transform(stack), dtype=_STORE_DTYPE)
        pspec[int(cid)] = {int(s): proc_pts[j] for j, s in enumerate(order)}
        _xy = recorded_xy.get(int(cid)) or {}
        _kept_xy = {int(s): (float(_xy[s][0]), float(_xy[s][1])) for s in order if s in _xy}
        if _kept_xy:
            point_xy[int(cid)] = _kept_xy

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
        # The scale every µm² above was converted at, and where it came from. Stated rather than
        # implied: an area in µm² is a physical claim, and the whole content of the 2026-07-29
        # withdrawal is that a number whose origin cannot be named is not evidence.
        "area_um_per_px": (float(um_per_px) if um_per_px else None),
        "area_um_per_px_source": um_per_px_source,
        "point_spectra": pspec, "point_xy": point_xy,
        "gate_group": gate_group, "round_id": round_id,
        "batch_id": batch_id, "experiment_id": experiment_id, "well_id": well_id,
        "spectra_raw": spectra_raw, "point_spectra_raw": point_spectra_raw,
        "wn_raw": np.asarray(wavenumbers, dtype=float),
        "n_unmatched": n_unmatched, "n_excluded": n_excluded,
        "n_gate_out_of_round": n_gate_out_of_round,
        "substrate_policy": substrate_policy,
        "substrate_diagnostics": substrate_diagnostics,
        **spike_audit,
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
