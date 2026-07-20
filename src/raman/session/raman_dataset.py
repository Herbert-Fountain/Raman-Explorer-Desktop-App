"""raman_dataset.py — typed model of the analysis `art` dict (roadmap E17).

AnnData-inspired accessor shape: ``X`` = preprocessed spectra, ``wn`` = the var axis, ``ids`` =
obs_names, ``xs``/``ys``/``area`` = per-cell obs, ``point_spectra`` = a point-level layer, ``fl`` =
name-keyed FL readouts, with ``area_label``/``built_from`` as metadata. The strangler seam is
``from_art``/``as_art`` — a LOSSLESS round-trip so the ~15 existing ``art`` consumers migrate one at a
time. Pure numpy; no Qt.

The verified ``art`` contract (design doc `2026-07-08-raman-dataset-design.md`): exactly 23 keys —
9 skeleton keys present-with-``None`` (``ids, wn, spectra, xs, ys, area, built_from, point_spectra,
gate_group``) + 3 post-build keys read with ``.get`` defaults (``area_label``→``"Cell Area"``,
``fl``→``{}``, ``fl_cid``→``{}``) + ``round_id`` (the cross-session re-acquisition obs column, ``None``
for legacy single-round wells) + the plate/experiment spine keys ``batch_id`` (per-cell batch obs column,
derived from ``acq_date``) and the dataset-level identity scalars ``experiment_id``/``well_id`` (the
composite ``(experiment, well, cell)`` key) + first-class RAW spectra ``spectra_raw`` (per-cell means,
pre-preprocessing) and ``point_spectra_raw`` (per-point) with ``wn_raw`` (the native/uncropped axis
they live on — NOT the cropped ``wn``) + open metadata ``sample_meta`` (N per-cell columns) and the
reserved per-point slots ``point_xy``/``point_region``/``point_fl`` (empty at v1).
``as_art`` always emits all 23. Canonical set: module ``ALL_KEYS``.

Phase 1 is behaviour-preserving: ``fl`` stays name-keyed (NOT re-keyed by cid — that fix, and the
content-hash ``built_from`` and enforced row-alignment, are deferred behaviour-CHANGES) and
``validate`` is available but NOT enforced by ``from_art``.
"""
from __future__ import annotations

from collections.abc import MutableMapping
from dataclasses import dataclass, field

import numpy as np


class DataModelError(ValueError):
    """Raised when the analysis dataset violates an alignment/integrity invariant. Enforced at the
    analysis_ingest choke-point + on session load so a misaligned dataset REFUSES to build (surfaced
    as 'refuse + explain') instead of silently producing possibly-wrong significant wavenumbers."""


@dataclass
class RamanDataset(MutableMapping):
    ids: object = None            # (N,) obs_names (np.ndarray | None)
    wn: object = None             # (n_wn,) var axis (np.ndarray | None)
    X: object = None              # (N, n_wn) preprocessed spectra == art["spectra"] (np.ndarray | None)
    xs: object = None             # (N,) per-cell obs
    ys: object = None
    area: object = None
    point_spectra: object = None  # {cid: {sub: ndarray}} | None
    gate_group: object = None     # {cid: label} | None
    fl: dict = field(default_factory=dict)       # {name: (N,) ndarray} — name-keyed (Phase 1)
    fl_cid: dict = field(default_factory=dict)   # {name: cid}
    area_label: str = "Cell Area"
    built_from: object = None     # str | None (verbatim — feeds staleness equality checks)
    round_id: object = None       # (N,) object — per-cell acquisition-round id | None (legacy)
    batch_id: object = None       # (N,) object — per-cell batch id (derived from acq_date) | None
    experiment_id: object = None  # str | None — stable experiment UUID (dataset-level identity)
    well_id: object = None        # str | None — well id, e.g. "A1" (dataset-level identity)
    X_raw: object = None              # (N, n_wn_native) RAW per-cell mean, on the wn_raw (native/uncropped) axis — NOT wn; background-subtracted, pre-preprocess | None
    point_spectra_raw: object = None  # {cid: {sub: raw ndarray}} | None
    wn_raw: object = None             # (n_wn_native,) the native/uncropped wavenumber axis for spectra_raw/point_spectra_raw
    sample_meta: dict = field(default_factory=dict)   # {field_name: (N,) object array} — N metadata cols
    point_xy: object = None            # {cid: {sub: (x, y)}} — measured positions (reserved; empty at v1)
    point_region: object = None        # {cid: {sub: region}} — nucleus/cytoplasm etc. (reserved)
    point_fl: object = None            # {cid: {sub: fl_value}} — per-point FL (reserved)
    _extra: dict = field(default_factory=dict)   # un-routed keys (defensive; normally empty)

    # art-key -> the dataclass attribute that owns it ("spectra" is stored as X). The verified 23-key
    # art contract (12 + round_id + the plate/experiment spine batch_id/experiment_id/well_id + raw
    # spectra_raw/point_spectra_raw/wn_raw + sample_meta + reserved point_xy/point_region/point_fl);
    # every other key falls through to `_extra`.
    _KEY_TO_ATTR = {
        "ids": "ids", "wn": "wn", "spectra": "X", "xs": "xs", "ys": "ys", "area": "area",
        "area_label": "area_label", "built_from": "built_from",
        "point_spectra": "point_spectra", "gate_group": "gate_group",
        "fl": "fl", "fl_cid": "fl_cid", "round_id": "round_id",
        "batch_id": "batch_id", "experiment_id": "experiment_id", "well_id": "well_id",
        "spectra_raw": "X_raw", "point_spectra_raw": "point_spectra_raw", "wn_raw": "wn_raw",
        "sample_meta": "sample_meta",
        "point_xy": "point_xy", "point_region": "point_region", "point_fl": "point_fl",
    }

    # --- MutableMapping surface: makes an instance the live `art` (E17 Phase 4). Only the 4 ops the
    # art-map found are used on the whole dict (__getitem__/__setitem__/.get/truthiness); the mixin
    # supplies the rest in terms of these, so routing is never bypassed. ---
    def __getitem__(self, key):
        attr = self._KEY_TO_ATTR.get(key)
        if attr is not None:
            return getattr(self, attr)         # routed keys always present (never KeyError)
        return self._extra[key]

    def __setitem__(self, key, value):
        attr = self._KEY_TO_ATTR.get(key)
        if attr is not None:
            setattr(self, attr, value)
        else:
            self._extra[key] = value

    def __delitem__(self, key):
        if key in self._KEY_TO_ATTR:
            raise KeyError(f"routed key {key!r} cannot be deleted")   # no del-site exists (verified)
        del self._extra[key]

    def __contains__(self, key):
        return key in self._KEY_TO_ATTR or key in self._extra

    def __iter__(self):
        yield from self._KEY_TO_ATTR
        for k in self._extra:
            if k not in self._KEY_TO_ATTR:
                yield k

    def __len__(self):
        return len(self._KEY_TO_ATTR) + sum(1 for k in self._extra if k not in self._KEY_TO_ATTR)

    def __bool__(self):
        # `art` is never the empty / "missing" case the `_explore_ops.get("get_art")() or {}` /
        # `if art:` guards protect against (the fresh 9-key skeleton dict was always truthy too).
        return True

    # --- strangler seam over the art dict ---
    @classmethod
    def from_art(cls, art) -> "RamanDataset":
        art = art or {}
        return cls(
            ids=art.get("ids"), wn=art.get("wn"), X=art.get("spectra"),
            xs=art.get("xs"), ys=art.get("ys"), area=art.get("area"),
            point_spectra=art.get("point_spectra"), gate_group=art.get("gate_group"),
            fl=dict(art.get("fl") or {}), fl_cid=dict(art.get("fl_cid") or {}),
            area_label=art.get("area_label", "Cell Area"),
            built_from=art.get("built_from"),
            round_id=art.get("round_id"),      # .get: legacy art lacks it → None (surfaced by as_art)
            batch_id=art.get("batch_id"),
            experiment_id=art.get("experiment_id"),
            well_id=art.get("well_id"),
            X_raw=art.get("spectra_raw"),
            point_spectra_raw=art.get("point_spectra_raw"),
            wn_raw=art.get("wn_raw"),
            sample_meta=dict(art.get("sample_meta") or {}),
            point_xy=art.get("point_xy"), point_region=art.get("point_region"),
            point_fl=art.get("point_fl"),
        )

    def as_art(self) -> dict:
        """Reconstruct the art dict — always all 23 keys (the 9 skeleton keys present-with-``None``-
        or-value + the 3 post-build keys with their defaults + ``round_id`` + the plate/experiment spine
        + raw spectra (+ ``wn_raw``) + ``sample_meta`` + reserved point slots), a real dict so ``bool()`` / ``or {}``
        behave. Consumer-lossless: every reader uses ``art["skeleton_key"]`` or
        ``art.get("post_build_key", default)`` and no consumer compares/iterates the whole dict."""
        d = {key: getattr(self, attr) for key, attr in self._KEY_TO_ATTR.items()}
        d.update(self._extra)     # normally empty; defensive round-trip of any un-routed key
        return d

    # --- typed accessors ---
    @property
    def n_obs(self) -> int:
        return 0 if self.ids is None else int(len(self.ids))

    @property
    def n_var(self) -> int:
        return 0 if self.wn is None else int(len(self.wn))

    def validate(self):
        """Non-enforcing integrity check (roadmap E17 hazards: row-alignment + fl/fl_cid key-equality).
        Returns ``(ok, problems)``. NOT called by :meth:`from_art` — Phase 1 stays permissive /
        behaviour-preserving so wrapping current (possibly latently-misaligned) art never raises."""
        problems = []
        n = self.n_obs
        # round_id (cross-session obs column) is length-checked WHEN PRESENT; None (legacy) is skipped.
        for name, v in (("xs", self.xs), ("ys", self.ys), ("area", self.area),
                        ("round_id", self.round_id), ("batch_id", self.batch_id)):
            if v is not None and len(v) != n:
                problems.append(f"{name} length {len(v)} != n_obs {n}")
        if self.X is not None and getattr(self.X, "shape", (0,))[0] != n:
            problems.append(f"X rows {getattr(self.X, 'shape', ('?',))[0]} != n_obs {n}")
        # first-class RAW per-cell means (A19) are row-aligned to obs exactly like X.
        if self.X_raw is not None and getattr(self.X_raw, "shape", (0,))[0] != n:
            problems.append(f"spectra_raw rows {getattr(self.X_raw, 'shape', ('?',))[0]} != n_obs {n}")
        # var-axis alignment: X's wavenumber columns must match the wn axis length. This is the exact
        # alignment the choke-point advertises (a truncated/extra wn column silently mislabels every
        # significant wavenumber); the row check above never caught it.
        if self.X is not None and self.wn is not None:
            xshape = getattr(self.X, "shape", ())
            ncol = xshape[1] if len(xshape) > 1 else 0
            if ncol != self.n_var:
                problems.append(f"X has {ncol} wavenumber column(s) != len(wn) {self.n_var}")
        # obs_names (ids) are used as dict keys for the point/gate/fl_cid joins; a duplicate silently
        # collapses two cells, a non-integer/non-finite id corrupts the key. Require unique+integer+finite.
        if self.ids is not None and n:
            ids_arr = np.asarray(self.ids)
            if ids_arr.dtype.kind == "f" and not np.all(np.isfinite(ids_arr)):
                problems.append("ids contains non-finite value(s)")
            else:
                try:
                    ids_int = ids_arr.astype("int64")
                    if not np.array_equal(ids_int, ids_arr) and ids_arr.dtype.kind in "fiu":
                        problems.append("ids are not integer-valued")
                    if len(np.unique(ids_int)) != len(ids_int):
                        dups = len(ids_int) - len(np.unique(ids_int))
                        problems.append(f"ids are not unique ({dups} duplicate(s))")
                except (ValueError, TypeError):
                    problems.append("ids are not integer-coercible")
        for name, v in self.fl.items():
            if v is not None and len(v) != n:
                problems.append(f"fl[{name!r}] length {len(v)} != n_obs {n}")
        # open metadata columns: each sample_meta column is a per-cell obs array, so every column must
        # be obs-aligned exactly like xs/round_id/fl — a misaligned column silently mislabels cells.
        for col, v in (self.sample_meta or {}).items():
            if v is not None and len(v) != n:
                problems.append(f"sample_meta[{col!r}] length {len(v)} != n_obs {n}")
        if set(self.fl) != set(self.fl_cid):
            problems.append(f"fl keys {set(self.fl)} != fl_cid keys {set(self.fl_cid)}")
        # Point-level layers must reference only cells that exist in `ids` (obs). Guard the int() coercion:
        # non-finite / non-integer ids are already flagged above, and int(NaN) would raise here.
        try:
            obs = set(int(c) for c in self.ids) if self.ids is not None else set()
        except (ValueError, TypeError):
            obs = None
        for name, d in (("point_spectra", self.point_spectra), ("gate_group", self.gate_group),
                        ("point_spectra_raw", self.point_spectra_raw), ("point_xy", self.point_xy),
                        ("point_region", self.point_region), ("point_fl", self.point_fl)):
            if d and obs is not None:
                stray = set(int(k) for k in d) - obs
                if stray:
                    problems.append(f"{name} references {len(stray)} cell id(s) not in ids")
        return (not problems), problems

    def validate_or_raise(self, context=""):
        """Enforcing variant of :meth:`validate` — raise :class:`DataModelError` naming the exact
        mismatch if any invariant fails. Normal cardinality (N points/cell, M FL channels) is modeled,
        not flagged; a failure here means genuine corruption, so the caller refuses to build."""
        ok, problems = self.validate()
        if not ok:
            where = f" ({context})" if context else ""
            raise DataModelError(
                f"data-model integrity check failed{where}: " + "; ".join(problems))
        return self


# The canonical art-key contract, derived from the routing table so the count can never drift out of
# sync with the dataclass. 23 keys = the original 12 + `round_id` (cross-session re-acquisition) +
# the plate/experiment spine keys `batch_id`/`experiment_id`/`well_id` (composite-key identity) +
# first-class RAW spectra `spectra_raw`/`point_spectra_raw` with `wn_raw` (their native axis) (A19) +
# open `sample_meta` columns + reserved per-point `point_xy`/`point_region`/`point_fl` slots.
ALL_KEYS = frozenset(RamanDataset._KEY_TO_ATTR)
