"""app_state.py — typed application state (roadmap E11), migrated concern-by-concern.

Slice 1 = DisplayState. Each concern is a dataclass with to_dict/from_dict so it round-trips
through the session manifest; nested module-backed dicts (layer_display, scale_bar) delegate to
their existing sanitize() helpers. AppState is the aggregate; later slices add fl / analysis /
image / segmentation concerns and a dict-view shim so the legacy ``_state["..."]`` accesses keep
working during the migration.
"""
from __future__ import annotations

from collections.abc import MutableMapping
from dataclasses import dataclass, field

import layer_display as _ld
import scale_bar as _sb


@dataclass
class DisplayState:
    """Display-only state: never touches the data or the coordinate math. Backed by the existing
    layer_display / scale_bar validated models for the two nested dicts."""
    layer_display: dict = field(default_factory=_ld.default_settings)
    scale_bar: dict = field(default_factory=_sb.default_settings)
    view_flip_h: bool = False
    view_flip_v: bool = False
    view_rot: int = 0
    subtract_background: bool = False

    def to_dict(self) -> dict:
        return {
            "layer_display": _ld.sanitize(self.layer_display),
            "scale_bar": _sb.sanitize(self.scale_bar),
            "view_flip_h": bool(self.view_flip_h),
            "view_flip_v": bool(self.view_flip_v),
            "view_rot": int(self.view_rot) % 360,
            "subtract_background": bool(self.subtract_background),
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> "DisplayState":
        d = d or {}
        return cls(
            layer_display=_ld.sanitize(d.get("layer_display")),
            scale_bar=_sb.sanitize(d.get("scale_bar")),
            view_flip_h=bool(d.get("view_flip_h", False)),
            view_flip_v=bool(d.get("view_flip_v", False)),
            view_rot=int(d.get("view_rot") or 0) % 360,
            subtract_background=bool(d.get("subtract_background", False)),
        )


def sanitize_gates(gates: dict | None) -> dict:
    """Coerce the nested FL-gate structure to its canonical shape.

    ``{ch_name: {"thresholds": [float, ...],
                 "groups": [{"name": str, "exclude": bool, "target": bool}, ...]}}``

    Well-formed gates (as built in the Gate dialog) pass through unchanged; malformed channel
    entries are dropped and scalar types are coerced, so a hand-edited / schema-drifted session can
    never inject an invalid gate shape."""
    out: dict = {}
    for ch, g in (gates or {}).items():
        if not isinstance(g, dict):
            continue
        thresholds = [float(t) for t in (g.get("thresholds") or [])]
        groups = []
        for grp in (g.get("groups") or []):
            if not isinstance(grp, dict):
                continue
            try:
                _limit = int(grp.get("limit") or 0)      # per-group top-N cap (0 = no cap)
            except (TypeError, ValueError):
                _limit = 0
            groups.append({
                "name": str(grp.get("name", "")),
                "exclude": bool(grp.get("exclude", False)),
                "target": bool(grp.get("target", False)),
                "limit": _limit,
            })
        out[str(ch)] = {"thresholds": thresholds, "groups": groups}
    return out


@dataclass
class FLState:
    """Persisted fluorescence concern. Models the four fields of ``_state['fl']`` that round-trip
    through a session; the runtime-only members (``stack`` ndarray, ``channels`` Qt-widget refs,
    ``combine_export``) stay plain ``_state['fl']`` keys — see the E11 slice-2 sub-plan."""
    rot: int = 0
    channel_names: list = field(default_factory=list)
    orig_name: str | None = None
    gates: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "rot": int(self.rot) % 4,
            "channel_names": [str(n) for n in self.channel_names],
            "orig_name": (str(self.orig_name) if self.orig_name is not None else None),
            "gates": sanitize_gates(self.gates),
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> "FLState":
        d = d or {}
        _orig = d.get("orig_name")
        return cls(
            rot=int(d.get("rot") or 0) % 4,
            channel_names=[str(n) for n in (d.get("channel_names") or [])],
            orig_name=(str(_orig) if _orig is not None else None),
            gates=sanitize_gates(d.get("gates")),
        )

    @staticmethod
    def new_state_dict() -> dict:
        """The canonical default runtime ``_state['fl']`` dict (a fresh copy each call).

        Replaces the ``{"stack": None, "rot": 0, "channels": []}`` literal duplicated at
        napari_explorer.py:7540 / :11303 / :11386."""
        return {"stack": None, "rot": 0, "channels": []}


@dataclass
class AnalysisState:
    """Raman analysis payload. The derived band-image cache (``band_field``, ``band_fill_rgba``) is
    runtime-only and cleared via :meth:`invalidate` — replacing the scattered
    ``_state["band_*"] = None`` invalidations; the results (token / group-stats / ask / selected
    band) round-trip via ``to_dict``/``from_dict``. ``band_results`` (npz-rehydrated) and
    ``background_spectrum`` stay runtime fields, NOT serialized here."""
    # persisted results
    band_results_token: str | None = None
    group_stats_result: dict | None = None
    ask_results: list = field(default_factory=list)
    selected_band: int | None = None
    # runtime-only (never serialized)
    band_results: object = None         # the source dict, rehydrated from the merged npz
    band_field: object = None           # cached overlay field (np.ndarray | None)
    band_fill_rgba: object = None       # cached smoothed fill (np.ndarray | None)
    background_spectrum: object = None  # co-primary RAW background (np.ndarray | None)

    def invalidate(self, *, fill_only: bool = False) -> None:
        """Clear the derived band-image cache. One place instead of the 5 scattered
        ``_state["band_field"|"band_fill_rgba"] = None`` assignments.

        Preserves the verified asymmetry (napari_explorer.py :8395 drops both, vs
        :6094/:8601/:8656 drop the fill only): the smoothed fill (``band_fill_rgba``) re-tints
        whenever the collected/exported set changes, but the coarse index field (``band_field``)
        only needs rebuilding when the plan/transform changes — so a status-only change passes
        ``fill_only=True`` and keeps the (expensive) field."""
        if not fill_only:
            self.band_field = None
        self.band_fill_rgba = None

    def to_dict(self) -> dict:
        _sb = self.selected_band
        return {
            "band_results_token": self.band_results_token,
            "group_stats_result": self.group_stats_result,
            "ask_results": list(self.ask_results),
            "selected_band": (int(_sb) if _sb is not None else None),
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> "AnalysisState":
        d = d or {}
        _sb = d.get("selected_band")
        return cls(
            band_results_token=d.get("band_results_token"),
            group_stats_result=d.get("group_stats_result"),
            ask_results=list(d.get("ask_results") or []),
            selected_band=(int(_sb) if _sb is not None else None),
        )


@dataclass
class AppState(MutableMapping):
    """Aggregate typed application state, exposed as a **mutable mapping** — the roadmap-E11
    dict-view shim.

    A routing table (:attr:`_ROUTED`) maps a small allow-list of top-level string keys onto a typed
    sub-object field of the same name; every other key — nested containers (``fl``/``mosaic_cells``/
    ``stitch``/…), image arrays, glue/runtime flags, and un-migrated scalars — falls through to a
    permissive ``_extra`` dict. This lets the ~750 legacy ``_state[...]`` accesses keep working
    unchanged while a typed sub-object becomes the runtime **source of truth** for its concern,
    migrated one concern at a time.

    This slice routes ONLY the AnalysisState concern (the first consumer, :meth:`AnalysisState.
    invalidate`). No typed field ever holds glue — glue lives only in ``_extra``. Because it
    subclasses :class:`collections.abc.MutableMapping`, ``get``/``setdefault``/``pop``/``update``/
    ``keys``/``items``/``values`` are provided in terms of the five methods below and therefore
    always honor the routing (no ``dict`` C-level bypass).
    """
    display: DisplayState = field(default_factory=DisplayState)
    fl: FLState = field(default_factory=FLState)
    analysis: AnalysisState = field(default_factory=AnalysisState)
    _extra: dict = field(default_factory=dict)

    # Top-level string key -> the sub-object attribute (same name) that owns it. Extend per concern
    # (DisplayState scalars, image/segmentation, … are follow-ons); today only AnalysisState routes.
    _ROUTED = {k: "analysis" for k in (
        "band_field", "band_fill_rgba", "selected_band", "band_results_token",
        "group_stats_result", "ask_results", "band_results", "background_spectrum")}

    @classmethod
    def from_runtime(cls, initial: dict | None = None) -> "AppState":
        """Build the runtime state from the legacy seed dict (napari_explorer.py :5387). Each key
        routes through ``__setitem__`` — none of the current seed keys are routed, so they land in
        ``_extra``; the AppState instance is then published by identity to the bridge (:5413)."""
        s = cls()
        for k, v in (initial or {}).items():
            s[k] = v
        return s

    # --- MutableMapping surface (routes the analysis keys; everything else -> _extra) ---
    def __getitem__(self, key):
        sub = self._ROUTED.get(key)
        if sub is not None:
            return getattr(getattr(self, sub), key)   # routed keys are always present (never KeyError)
        return self._extra[key]

    def __setitem__(self, key, value):
        sub = self._ROUTED.get(key)
        if sub is not None:
            setattr(getattr(self, sub), key, value)
        else:
            self._extra[key] = value

    def __delitem__(self, key):
        if key in self._ROUTED:
            raise KeyError(f"routed key {key!r} cannot be deleted")   # no del-site exists (verified)
        del self._extra[key]

    def __contains__(self, key):
        return key in self._ROUTED or key in self._extra

    def __iter__(self):
        yield from self._ROUTED
        for k in self._extra:
            if k not in self._ROUTED:
                yield k

    def __len__(self):
        return len(self._ROUTED) + sum(1 for k in self._extra if k not in self._ROUTED)

    def __bool__(self):
        # An AppState is never the empty / "missing" case that the ~20 `_targeting_shared.get(
        # "state") or {}` sites guard against (that idiom is really a None-check). Always truthy, so
        # a populated live state is never silently swapped for a throwaway {} (hazard H1).
        return True
