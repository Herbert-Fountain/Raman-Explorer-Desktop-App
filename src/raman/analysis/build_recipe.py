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
    ``spectra``, ``point_spectra``, ``groups``, ``labels``, ``preprocessor``, ``um_per_px``,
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
    excluded_ids: tuple = ()
    fl_by_id: Mapping = field(default_factory=dict)
    # --- pre-computed cheap tokens (signature only; expensive hashes done once at assembly) ---
    band_content_hash: str = ""
    labels_fingerprint: str = ""
    preprocess_config: tuple = ()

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
