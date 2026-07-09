"""raman_dataset.py — typed model of the analysis `art` dict (roadmap E17).

AnnData-inspired accessor shape: ``X`` = preprocessed spectra, ``wn`` = the var axis, ``ids`` =
obs_names, ``xs``/``ys``/``area`` = per-cell obs, ``point_spectra`` = a point-level layer, ``fl`` =
name-keyed FL readouts, with ``area_label``/``built_from`` as metadata. The strangler seam is
``from_art``/``as_art`` — a LOSSLESS round-trip so the ~15 existing ``art`` consumers migrate one at a
time. Pure numpy; no Qt.

The verified ``art`` contract (design doc `2026-07-08-raman-dataset-design.md`): exactly 12 keys —
9 skeleton keys present-with-``None`` (``ids, wn, spectra, xs, ys, area, built_from, point_spectra,
gate_group``) + 3 post-build keys read with ``.get`` defaults (``area_label``→``"Cell Area"``,
``fl``→``{}``, ``fl_cid``→``{}``). ``as_art`` always emits all 12.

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
    _extra: dict = field(default_factory=dict)   # un-routed keys (defensive; normally empty)

    # art-key -> the dataclass attribute that owns it ("spectra" is stored as X). The verified 12-key
    # art contract; every other key falls through to `_extra`.
    _KEY_TO_ATTR = {
        "ids": "ids", "wn": "wn", "spectra": "X", "xs": "xs", "ys": "ys", "area": "area",
        "area_label": "area_label", "built_from": "built_from",
        "point_spectra": "point_spectra", "gate_group": "gate_group",
        "fl": "fl", "fl_cid": "fl_cid",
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
        )

    def as_art(self) -> dict:
        """Reconstruct the art dict — always all 12 keys (the 9 skeleton keys present-with-``None``-
        or-value + the 3 post-build keys with their defaults), a real dict so ``bool()`` / ``or {}``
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
        for name, v in (("xs", self.xs), ("ys", self.ys), ("area", self.area)):
            if v is not None and len(v) != n:
                problems.append(f"{name} length {len(v)} != n_obs {n}")
        if self.X is not None and getattr(self.X, "shape", (0,))[0] != n:
            problems.append(f"X rows {getattr(self.X, 'shape', ('?',))[0]} != n_obs {n}")
        for name, v in self.fl.items():
            if v is not None and len(v) != n:
                problems.append(f"fl[{name!r}] length {len(v)} != n_obs {n}")
        if set(self.fl) != set(self.fl_cid):
            problems.append(f"fl keys {set(self.fl)} != fl_cid keys {set(self.fl_cid)}")
        # Point-level layers must reference only cells that exist in `ids` (obs).
        obs = set(int(c) for c in self.ids) if self.ids is not None else set()
        for name, d in (("point_spectra", self.point_spectra), ("gate_group", self.gate_group)):
            if d:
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
