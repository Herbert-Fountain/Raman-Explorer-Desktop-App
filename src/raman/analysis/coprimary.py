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

from dataclasses import dataclass

import numpy as np


@dataclass
class RawCoprimary:
    """The co-primary RAW arm for a set of cells.

    ``full_X`` / ``full_wn`` — id-joined + background-subtracted spectra, UNcropped
    (Group-Stats' sensitivity analysis crops its own variants, so it needs these).
    ``X`` / ``wn`` — cropped to the preprocessed wavenumber window, or ``None`` when
    that window is empty/degenerate (the canonical no-uncropped-fallback behavior).
    """
    full_X: np.ndarray
    full_wn: np.ndarray
    X: "np.ndarray | None"
    wn: "np.ndarray | None"


def raw_coprimary_matrix(br, cell_ids, wn_window, background=None):
    """Build the co-primary RAW arm for ``cell_ids`` from band results ``br``.

    Returns a :class:`RawCoprimary`, or ``None`` if ``br`` is ``None`` or any id
    is missing from ``br.cell_ids`` (do NOT silently mispair). ``wn_window`` is
    the preprocessed wavenumber axis whose [min, max] the raw arm is cropped to
    (searchsorted, max-inclusive), so raw and preprocessed cover identical
    wavenumbers. ``background`` (a ``(n_wn,)`` vector or None) is subtracted from
    the full raw BEFORE the crop, matching the preprocessed path.
    """
    if br is None:
        return None
    id2row = {int(c): i for i, c in enumerate(np.asarray(br.cell_ids))}
    rows = [id2row.get(int(c)) for c in cell_ids]
    if any(r is None for r in rows):
        return None                                  # id-join miss -> never mispair
    full_X = np.asarray(br.spectra, dtype=float)[rows]
    full_wn = np.asarray(br.wavenumbers, dtype=float)
    if background is not None:
        from raman.imaging import background as _bgx
        full_X = _bgx.subtract_background(full_X, background)
    wn_a = np.asarray(wn_window, dtype=float)
    X = wn = None
    if full_wn.size and wn_a.size:
        lo = int(np.searchsorted(full_wn, wn_a.min()))
        hi = int(np.searchsorted(full_wn, wn_a.max(), side="right"))
        X, wn = full_X[:, lo:hi], full_wn[lo:hi]
    return RawCoprimary(full_X, full_wn, X, wn)
