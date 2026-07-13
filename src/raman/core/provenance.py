"""provenance.py — reproducibility stamps for saved analysis results (roadmap §3.3 fix).

A saved Group-Stats / Ask result records WHICH wavenumbers are significant; to reproduce those bands a
reader needs the preprocessing config that produced the spectra — baseline method/lambda, crop, SG
window, normalization — not just grouping / correction / n_perm / git_commit. Before this, the four save
stamps omitted the preprocessing config, so a saved result was **not reproducible from its own stamp**
(and these feed paper methods). These helpers build that provenance from the app ``cfg`` so all four
stamps record it identically.

Methods scope — the analysis is co-primary RAW + PREPROCESSED, with a preprocessing *sensitivity
analysis* across variants in Group-Stats, so full provenance means recording all three arms:

* ``preprocessing_params(cfg)`` — the base-``cfg`` preprocessing that produced the PREPROCESSED (primary)
  arm; recorded on every stamp.
* ``RAW_ARM_NOTE`` — the co-primary RAW arm uses no preprocessing; recorded on each ``raw`` block.
* ``variant_preprocessing(...)`` — the per-variant params behind Group-Stats' sensitivity agreement, so
  that secondary analysis is reproducible too.
"""
from __future__ import annotations

import numpy as np

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("provenance")

RAW_ARM_NOTE = "none (raw intensities - no baseline, denoise, or normalization)"


def jsonsafe_list(arr):
    """A JSON-spec-safe Python list from a numeric array (or ``None``). Non-finite entries — e.g. an
    undefined per-wavenumber Cohen's d where the pooled SD is 0 — become ``None`` rather than ``NaN``,
    which is not valid JSON and would otherwise be persisted into the session as a non-standard token.
    ``None`` in → ``None`` out. Used when stamping the effect size into a saved result."""
    if arr is None:
        return None
    return [float(v) if np.isfinite(v) else None for v in np.asarray(arr, dtype=float)]


def preprocessing_params(cfg):
    """The preprocessing config (from ``cfg['preprocess']``) that produced the PREPROCESSED arm of a
    saved result — the params needed to reproduce which wavenumbers are significant. Built via the same
    ``preprocessor_from_config(cfg)`` used at ingest, so it matches the analyzed spectra."""
    from raman.imaging.preprocess import preprocessor_from_config
    return preprocessor_from_config(cfg).get_params()


def variant_preprocessing(variant_factories):
    """Per-variant preprocessing params for a Group-Stats sensitivity analysis. ``variant_factories`` is
    the builder's zero-arg ``_variant_factories`` (returns ``[(name, factory), ...]``); each factory
    builds a ``RamanPreprocessor`` whose ``get_params()`` we record. Returns
    ``[{"name": str, "preprocessing": dict|None}, ...]`` — ``None`` for a variant that fails to build,
    so a stamp is best-effort and never raised on."""
    out = []
    try:
        variants = variant_factories()
    except Exception:
        # Kept broad: variant_factories is an arbitrary caller-supplied callable. Behaviour unchanged
        # (best-effort: the stamp records NO variants); previously this failure was silent — now it is
        # WARNed because it means the sensitivity-analysis provenance is entirely missing from the stamp.
        _logger.warning("could not build the preprocessing-variant list for the provenance stamp; "
                        "recording no variants", exc_info=True)
        return out
    for name, factory in variants:
        try:
            out.append({"name": name, "preprocessing": factory().get_params()})
        except Exception:
            # Kept broad: `factory().get_params()` is arbitrary. Behaviour unchanged (this variant is recorded
            # as None, i.e. not reproducible from the stamp) — now WARNed so the incompleteness is visible.
            _logger.warning("preprocessing variant %r failed to build; its provenance is recorded as None",
                            name, exc_info=True)
            out.append({"name": name, "preprocessing": None})
    return out
