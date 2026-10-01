"""BuildRecipe — the complete, explicit input set of the Explore/Results built ``art``, and its
canonical staleness signature. Qt-free and pure (no widgets, no ``_state`` reach-in): the app
assembles it at the single ingest call-site (``recipe_from_explore_state``); ``build_art_from_merged``
consumes ONLY this object; ``signature()`` derives the ``built_from`` fingerprint from it.

Because the built art is a pure function of this object, completeness is guaranteed BY CONSTRUCTION:
to make the build use a new input you must add it to ``BuildRecipe``, which automatically adds it to
the fingerprint (a new input cannot be silently forgotten). See
docs/superpowers/specs/2026-07-20-canonical-staleness-signature-design.md.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Mapping

from raman.analysis.analysis_ingest import SPIKE_POLICY_ID
from raman.session.pointlist_results import band_results_content_hash


def _round_view_token(rv) -> str:
    """Canonical round-view scope key. None=all rounds; str=one round; iterable=explicit subset
    (order-independent). Mirrors ExploreWindow._round_view_token."""
    if rv is None:
        return "all"
    if isinstance(rv, str):
        return "one:" + rv
    return "set:" + ",".join(sorted(str(x) for x in rv))


def _fl_digest(fl_by_id) -> list:
    """Canonical id->(cid->value) digest. Keyed by the STABLE channel cid (never a display name),
    so a channel rename does not move the signature. NaN → the literal 'nan' (NaN != NaN would
    otherwise break determinism). Sorted for order-independence."""
    out = []
    for cid in sorted((fl_by_id or {}), key=lambda k: str(k)):
        chans = fl_by_id[cid] or {}
        vals = []
        for ch in sorted(chans, key=lambda k: str(k)):
            v = chans[ch]
            vals.append((str(ch), "nan" if (v is None or v != v) else repr(float(v))))
        out.append((str(cid), vals))
    return out


def _geometry_digest(cells) -> list:
    """Canonical (id, area_px, x, y) digest for cells-mode. NaN-safe, sorted by id."""
    def _f(v):
        return "nan" if (v is None or v != v) else repr(float(v))
    return sorted(([int(i), _f(a), _f(x), _f(y)] for (i, a, x, y) in (cells or ())),
                  key=lambda r: r[0])


def _sessions_digest(sessions):
    """Forward field: acquisition-session identity (None today). Cheap, order-preserving repr of
    each session's identifying attrs; a plain repr fallback for unknown shapes."""
    if not sessions:
        return None
    out = []
    for s in sessions:
        if isinstance(s, dict):
            out.append(sorted((str(k), str(v)) for k, v in s.items()))
        else:
            out.append(repr((getattr(s, "session_id", None), getattr(s, "acq_date", None))))
    return out


@dataclass(frozen=True)
class BuildRecipe:
    """Every input the built ``art`` depends on. ``mode`` selects which fields apply.

    Band-mode build inputs (consumed by ``build_art_from_merged``): ``cell_ids``, ``wavenumbers``,
    ``spectra``, ``point_spectra``, ``sample_points``, ``groups``, ``labels``, ``preprocessor``, ``um_per_px``,
    ``background_on``, ``excluded_ids``, ``fl_by_id``, ``round_of_cell``, ``committed``,
    ``fl_round``, ``sessions``, ``experiment_id``, ``well_id``. ``round_view`` is a post-filter
    input consumed downstream (``apply_round_view``). The three pre-computed cheap tokens
    (``band_content_hash``, ``labels_fingerprint``, ``preprocess_config``) feed ``signature()`` only.

    Cells-mode: ``cells`` ((id, area_px, x, y), …), ``fl_by_id``, ``um_per_px``, ``excluded_ids``.
    """
    mode: str
    # --- band-mode build inputs ---
    cell_ids: Any = None
    wavenumbers: Any = None
    spectra: Any = None
    point_spectra: Any = None
    #: ``{cell_id: {sub_idx: (x, y)}}`` — the PLANNED pixel of each acquired point, in the same
    #: full-resolution brightfield mosaic frame as ``labels`` (``MergedResult.sample_points``). It
    #: needs no term of its own in ``signature()``: ``band_content_hash`` already hashes it (see
    #: ``pointlist_results.band_results_content_hash``), so a re-merge that changes only the
    #: positions already moves the fingerprint.
    sample_points: Any = None
    groups: Any = None
    labels: Any = None
    preprocessor: Any = None
    background_on: bool = False
    round_of_cell: Mapping = field(default_factory=dict)
    committed: bool = False
    fl_round: Any = None
    sessions: Any = None
    experiment_id: Any = None
    well_id: Any = None
    round_view: Any = None
    # --- cells-mode build inputs ---
    cells: tuple = ()
    # --- shared build inputs ---
    um_per_px: Any = None
    #: WHERE ``um_per_px`` came from — an ``image_scale.SCALE_SOURCE_*`` tag, or None when nothing
    #: recorded an origin. Deliberately OUTSIDE the build signature below: it names the provenance of a
    #: number the signature already carries, so two arts built at the same scale from the same cells are
    #: the same art and must keep the same signature.
    um_per_px_source: Any = None
    excluded_ids: tuple = ()
    fl_by_id: Mapping = field(default_factory=dict)
    # --- pre-computed cheap tokens (signature only; expensive hashes done once at assembly) ---
    band_content_hash: str = ""
    labels_fingerprint: str = ""
    preprocess_config: tuple = ()
    # Cosmic-ray policy the build applies (analysis_ingest.SPIKE_POLICY_ID). A code-version fact,
    # not a config value, so it needs its own term: without it an art cached BEFORE point-level
    # exclusion existed keeps its old fingerprint, compares equal, and the two policies mix
    # silently in one analysis. The policy's THRESHOLD needs no field — it is already a
    # preprocessor param, hence already in ``preprocess_config``.
    spike_policy: str = SPIKE_POLICY_ID
    # The SPECTRAL REPRESENTATION this build produces (``raman.core.substrate``): "" for the
    # shipped one, otherwise the substrate-correction policy token (policy id + which MEASURED
    # substrate oriented and gated the fit). Derived from the preprocessor at every assembly site
    # (``_substrate_policy_of``) rather than passed in, so a corrected preprocessor cannot be
    # paired with a recipe that claims the legacy representation. It does not ride in
    # ``preprocess_config`` because that would move every pre-existing signature — see
    # ``signature`` and ``RamanPreprocessor.get_params``.
    substrate_policy: str = ""

    def signature(self) -> str:
        """Canonical staleness fingerprint: ``f"{mode}:{sha256(canonical_json(payload))}"``.
        Structured + sorted-key JSON (no ``|``-delimiter ambiguity); the mode tag lives in BOTH the
        prefix and the payload so band/cells can never collide. Cheap: recombines the pre-stored
        tokens + scalars — never re-hashes the spectra/labels matrix."""
        if self.mode == "band":
            payload = {
                "mode": "band",
                "band_content": self.band_content_hash,
                "labels": self.labels_fingerprint,
                "excluded": sorted(int(x) for x in (self.excluded_ids or ())),
                "preprocess": [[str(k), repr(v)] for k, v in (self.preprocess_config or ())],
                "spike_policy": str(self.spike_policy),
                "background_on": bool(self.background_on),
                "round_view": _round_view_token(self.round_view),
                "round_of_cell": sorted((int(k), str(v))
                                        for k, v in (self.round_of_cell or {}).items()),
                "committed": bool(self.committed),
                "fl": _fl_digest(self.fl_by_id),
                "um_per_px": None if self.um_per_px is None else round(float(self.um_per_px), 6),
                "fl_round": None if self.fl_round is None else str(self.fl_round),
                "sessions": _sessions_digest(self.sessions),
                "experiment_id": None if self.experiment_id is None else str(self.experiment_id),
                "well_id": None if self.well_id is None else str(self.well_id),
            }
            # CONDITIONAL on purpose, and this is the one term in the payload that is. Absence of
            # the key means the shipped (uncorrected) representation, so every artifact built
            # before this feature existed keeps its exact fingerprint and stays reproducible;
            # presence makes a corrected art unmistakable for a legacy one. An unconditional
            # ``"substrate_policy": ""`` would have marked every cached art in every saved session
            # stale on the day the feature landed, for a change that did not touch them.
            if self.substrate_policy:
                payload["substrate_policy"] = str(self.substrate_policy)
        elif self.mode == "cells":
            payload = {
                "mode": "cells",
                "geometry": _geometry_digest(self.cells),
                "fl": _fl_digest(self.fl_by_id),
                "um_per_px": None if self.um_per_px is None else round(float(self.um_per_px), 6),
                "excluded": sorted(int(x) for x in (self.excluded_ids or ())),
            }
        else:
            raise ValueError(f"BuildRecipe.signature: unknown mode {self.mode!r}")
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return f"{self.mode}:{hashlib.sha256(blob.encode()).hexdigest()}"


def _preprocess_config_of(preprocessor) -> tuple:
    """Best-effort canonical, hashable snapshot of the preprocessor's parameters (drives crop +
    baseline + despike + denoise/normalize). Real ``RamanPreprocessor`` exposes sklearn-style
    ``get_params``; a duck-typed stub without it degrades to an empty config (its build output is
    still correct — only the signature loses preprocess sensitivity, which stubs don't exercise)."""
    gp = getattr(preprocessor, "get_params", None)
    if not callable(gp):
        return ()
    try:
        return tuple(sorted((str(k), v) for k, v in gp().items()))
    except Exception:
        return ()


def _substrate_policy_of(preprocessor) -> str:
    """The spectral representation the preprocessor produces — ``""`` for the shipped one.

    Same best-effort degradation contract as ``_preprocess_config_of``: a duck-typed stub without
    the policy surface reads as the legacy representation rather than raising, which is correct —
    a stub that cannot carry a substrate correction cannot have applied one.
    """
    fn = getattr(preprocessor, "substrate_policy_token", None)
    if not callable(fn):
        return ""
    try:
        return str(fn() or "")
    except Exception:
        return ""


def _labels_fingerprint(labels) -> str:
    import numpy as np
    if labels is None:
        return ""
    return hashlib.sha256(np.ascontiguousarray(labels).tobytes()).hexdigest()


def from_parts(cell_ids, wavenumbers, spectra, point_spectra, groups, labels, um_per_px,
               preprocessor, *, background_on=False, excluded_ids=(), round_of_cell=None,
               committed=False, fl_round=None, sessions=None, experiment_id=None, well_id=None,
               fl_by_id=None, round_view=None, sample_points=None, um_per_px_source=None):
    """Assemble a band-mode BuildRecipe from the historical loose-arg build inputs. The one adapter
    used by tests and by the app's ingest glue, so the signature is computed the same way everywhere.
    ``background_on`` replaces the old precomputed ``background`` vector (the build derives the blank
    from ``point_spectra`` when on)."""
    import types
    res = types.SimpleNamespace(spectra=spectra, wavenumbers=wavenumbers, cell_ids=cell_ids,
                                groups=groups, point_spectra=point_spectra,
                                sample_points=sample_points)
    return BuildRecipe(
        mode="band", cell_ids=cell_ids, wavenumbers=wavenumbers, spectra=spectra,
        point_spectra=point_spectra, sample_points=dict(sample_points or {}),
        groups=groups, labels=labels, preprocessor=preprocessor,
        background_on=bool(background_on),
        round_of_cell=dict(round_of_cell or {}), committed=bool(committed),
        fl_round=fl_round, sessions=sessions, experiment_id=experiment_id, well_id=well_id,
        round_view=round_view, um_per_px=um_per_px, um_per_px_source=um_per_px_source,
        excluded_ids=tuple(sorted(int(x) for x in (excluded_ids or ()))),
        fl_by_id=dict(fl_by_id or {}),
        band_content_hash=band_results_content_hash(res),
        labels_fingerprint=_labels_fingerprint(labels),
        preprocess_config=_preprocess_config_of(preprocessor),
        substrate_policy=_substrate_policy_of(preprocessor),
    )


def _band_content_hash_cached(st) -> str:
    """Reuse the band-content hash unless the generation counter moved (its contract: it bumps iff
    band content changed). Both setter and comparer call this → identical value cheaply. The counter
    is the memo-validity key ONLY; the stored/returned value is the content hash (persistent-key safe)."""
    res = st.get("band_results")
    if res is None:
        return ""
    tok = st.get("band_results_token")
    cache = st.get("_recipe_band_hash")
    if cache is not None and cache[0] == tok and tok is not None:
        return cache[1]
    h = band_results_content_hash(res)
    st["_recipe_band_hash"] = (tok, h)
    return h


def _labels_fingerprint_cached(st) -> str:
    """Hash the mask once per labels-object change, memoized by IDENTITY. The cache holds a STRONG
    reference to the hashed array and validates with ``is`` — deliberately NOT ``id(labels)``. A pure
    outline reshape (cell draw/redraw/delete → ``_resync_after_cell_edit``) replaces ``st['labels']``
    with a fresh mask but triggers NO explicit rebuild; the rebuild is deferred to the Explore-entry
    comparer, so this memo MUST detect the change. With an int-``id`` key, CPython's obmalloc can hand
    a later mask the freed wrapper address of the memoized array (``id`` reuse), a false cache hit that
    returns the OLD fingerprint and skips the rebuild → stale cell geometry (and a poison persistent
    key). Holding a strong ref pins the address so no new array can alias it, and ``is`` is then
    authoritative. At most one mask is retained (the last hashed), replaced on change — bounded, no
    leak; a cold cache (reload) recomputes the content-derived value. Since ``labels_fingerprint`` is
    the ONLY geometry-sensitive term in the band signature, its correctness is load-bearing."""
    labels = st.get("labels")
    cache = st.get("_recipe_labels_fp")
    if cache is not None and cache[0] is labels:
        return cache[1]
    fp = _labels_fingerprint(labels)
    st["_recipe_labels_fp"] = (labels, fp)
    return fp


def recipe_from_explore_state(st, cfg):
    """THE single place app state becomes a recipe. Auto-selects mode from ``st['band_results']``.
    Qt-free (st/cfg are plain dicts); safe to call on the main thread from both the ingest setter and
    the autobuild comparer. Memoizes the two expensive hashes on ``st`` (see the *_cached helpers)."""
    st = st or {}
    # The MEASUREMENT scale, not st["um_per_px"]. This value decides whether every cell area in the
    # analysis is reported in µm² or px² (analysis_ingest), so it must be the best scale the image
    # actually has — a landmark fit when one stands, else the file's own embedded metadata or the
    # operator's objective pick. Reading the raw um_per_px here reported px² for images carrying a
    # real, downsample-proof micron scale of their own; and because px² areas are not comparable
    # across images at different scales (0.349 vs 0.698 µm/px on this project's own data is a 4x area
    # difference), pooling them across a plate was silently wrong. See raman.imaging.image_scale.
    #
    # The SOURCE travels with the number, so a reported µm² can say what scale it was converted at. A
    # number whose origin cannot be named is not evidence (image_scale, and the 2026-07-29 withdrawal),
    # and until 2026-09-23 the fit's scale was not even persisted: every area in Herb's well A5 was
    # silently reported at the objective's table value, 4.04x too small.
    from raman.imaging.image_scale import measurement_scale as _measurement_scale
    _umpp_measured, _umpp_source = _measurement_scale(st)
    res = st.get("band_results")
    mcells = st.get("mosaic_cells") or []
    if res is not None:
        excluded = tuple(sorted(int(c["id"]) for c in mcells
                                if c.get("excluded") and c.get("id") is not None))
        fl_by_id = {int(c["id"]): dict(c.get("fl") or {}) for c in mcells
                    if c.get("id") is not None and c.get("fl")}
        roc = dict(getattr(res, "cell_round", None) or {})
        acq = st.get("acquisition_sessions") or []
        if not roc and acq:
            from raman.core.acquisition_session import (
                round_of_cell as _roc_fn, sessions_from_jsonable as _sfj)
            sess = _sfj(acq) if (acq and isinstance(acq[0], dict)) else acq
            roc = _roc_fn(sess)
        from raman.imaging.preprocess import preprocessor_from_config
        pre = preprocessor_from_config(cfg or {})
        return BuildRecipe(
            mode="band",
            cell_ids=res.cell_ids, wavenumbers=res.wavenumbers, spectra=res.spectra,
            point_spectra=res.point_spectra, groups=res.groups,
            sample_points=dict(getattr(res, "sample_points", None) or {}),
            labels=st.get("labels"), preprocessor=pre, um_per_px=_umpp_measured,
            um_per_px_source=_umpp_source,
            background_on=bool(st.get("subtract_background")),
            excluded_ids=excluded, fl_by_id=fl_by_id, round_of_cell=roc, committed=bool(acq),
            fl_round=None, sessions=None, experiment_id=None, well_id=None,
            round_view=st.get("round_view"),
            band_content_hash=_band_content_hash_cached(st),
            labels_fingerprint=_labels_fingerprint_cached(st),
            preprocess_config=_preprocess_config_of(pre),
            substrate_policy=_substrate_policy_of(pre),
        )
    # cells mode: BF+FL dot plot, exclusion applied BEFORE the digest (as _build_cells does).
    cells = [c for c in mcells if not c.get("excluded")]
    geom = tuple((int(c["id"]), c.get("area_px"), c.get("x"), c.get("y"))
                 for c in cells if c.get("id") is not None)
    fl_by_id = {int(c["id"]): dict(c.get("fl") or {}) for c in cells
                if c.get("id") is not None and c.get("fl")}
    return BuildRecipe(mode="cells", cells=geom, fl_by_id=fl_by_id, um_per_px=_umpp_measured,
                       um_per_px_source=_umpp_source)
