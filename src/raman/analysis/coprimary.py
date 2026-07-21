"""coprimary.py — the ONE pure co-primary RAW-arm join (external review D2).

The truly-RAW arm of the co-primary permutation / correlation test was built by
a block copy-pasted across THREE Qt worker closures — Group-Stats ``_run``, Ask
``_ask_run_compare`` and ``_ask_run_correlate`` — and, despite comments claiming
they were "identical", they had DRIFTED: compare / group-stats fell back to the
UNcropped raw on an empty wavenumber window (silently reporting a *different*
window than the preprocessed arm), while correlate degraded to ``None``. This is
the science path that decides which spectra become the headline RAW co-primary
result and the saved provenance, so it is now one pure, unit-tested function.

Pure numpy: no Qt, no app ``_state``. The id→row join returns ``None`` if any id
is missing (never mispair to a wrong row). The empty-axis case is CANONICAL:
``X``/``wn`` are ``None`` (no silent uncropped fallback), while the full
(uncropped) arm is always retained because Group-Stats' sensitivity analysis
runs on it. A wrong-length ``background`` propagates ``subtract_background``'s
``ValueError`` — the Qt caller decides whether to degrade the raw arm to None.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from raman.imaging.preprocess import DESPIKE_THRESHOLD_DEFAULT


@dataclass
class RawCoprimary:
    """The co-primary RAW arm for a set of cells.

    ``full_X`` / ``full_wn`` — id-joined + background-subtracted spectra, UNcropped
    (Group-Stats' sensitivity analysis crops its own variants, so it needs these).
    ``X`` / ``wn`` — cropped to the preprocessed wavenumber window, or ``None`` when
    that window is empty/degenerate (the canonical no-uncropped-fallback behavior).
    ``excluded_points`` — ``{cell_id: (sub, ...)}`` cosmic-affected sub-points left OUT of the
    per-cell means, i.e. the exact exclusion list the preprocessed arm was built with.
    """
    full_X: np.ndarray
    full_wn: np.ndarray
    X: "np.ndarray | None"
    wn: "np.ndarray | None"
    excluded_points: dict = field(default_factory=dict)


def raw_coprimary_matrix(br, cell_ids, wn_window, background=None, *,
                         spike_exclusion=True,
                         spike_threshold=DESPIKE_THRESHOLD_DEFAULT):
    """Build the co-primary RAW arm for ``cell_ids`` from band results ``br``.

    Returns a :class:`RawCoprimary`, or ``None`` if ``br`` is ``None`` or any id
    is missing from ``br.cell_ids`` (do NOT silently mispair). ``wn_window`` is
    the preprocessed wavenumber axis whose [min, max] the raw arm is cropped to
    (searchsorted, max-inclusive), so raw and preprocessed cover identical
    wavenumbers. ``background`` (a ``(n_wn,)`` vector or None) is subtracted from
    the full raw BEFORE the crop, matching the preprocessed path.

    POINT-LEVEL COSMIC-RAY EXCLUSION (2026-07-21). A cell whose merged mean carries a cosmic
    spike cannot be despiked in this arm — that would make it not raw — so the affected POINT
    is dropped and the mean re-formed from the survivors. This must be the SAME exclusion the
    ingest choke-point applied to the preprocessed arm, or the two arms would sit on different
    data at the same n and an arm-vs-arm disagreement could not be told apart from a different
    sample; re-joining ``br.spectra`` alone would do exactly that. Both arms therefore call ONE
    implementation, ``analysis_ingest.spike_excluded_means``, over the SAME window (``wn_window``
    resolves to the same crop the preprocessor uses) and the same background. Only the rows of
    cells that actually lost a point are replaced, so clean data is untouched bit-for-bit.

    A ``br`` with no per-point spectra (a legacy/rehydrated result), an empty window, or
    ``spike_exclusion=False`` degrades to the merged means — the pre-2026-07-21 behaviour.
    ``spike_threshold`` defaults to the shared module constant because this arm has no
    preprocessor to read the configured value from; a config that moves it must pass it here
    (guarded by ``test_shipped_config_despike_params_match_the_raw_arm_defaults``).
    """
    if br is None:
        return None
    id2row = {int(c): i for i, c in enumerate(np.asarray(br.cell_ids))}
    rows = [id2row.get(int(c)) for c in cell_ids]
    if any(r is None for r in rows):
        return None                                  # id-join miss -> never mispair
    full_X = np.asarray(br.spectra, dtype=float)[rows]   # fancy index: a copy, safe to rewrite
    full_wn = np.asarray(br.wavenumbers, dtype=float)
    wn_a = np.asarray(wn_window, dtype=float)
    lo = hi = None
    if full_wn.size and wn_a.size:
        lo = int(np.searchsorted(full_wn, wn_a.min()))
        hi = int(np.searchsorted(full_wn, wn_a.max(), side="right"))
    excluded: dict = {}
    if spike_exclusion and lo is not None:
        from raman.analysis.analysis_ingest import spike_excluded_means
        means, excluded, _surviving = spike_excluded_means(
            getattr(br, "point_spectra", None), cell_ids, background,
            np.arange(lo, hi), spike_threshold)
        for k, c in enumerate(int(v) for v in cell_ids):
            if c in means:                           # re-formed from the surviving points
                full_X[k] = means[c]
    if background is not None:
        from raman.imaging import background as _bgx
        full_X = _bgx.subtract_background(full_X, background)
    X = wn = None
    if lo is not None:
        X, wn = full_X[:, lo:hi], full_wn[lo:hi]
    return RawCoprimary(full_X, full_wn, X, wn, excluded_points=excluded)
