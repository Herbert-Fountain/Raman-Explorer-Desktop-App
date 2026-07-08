"""app_state.py — typed application state (roadmap E11), migrated concern-by-concern.

Slice 1 = DisplayState. Each concern is a dataclass with to_dict/from_dict so it round-trips
through the session manifest; nested module-backed dicts (layer_display, scale_bar) delegate to
their existing sanitize() helpers. AppState is the aggregate; later slices add fl / analysis /
image / segmentation concerns and a dict-view shim so the legacy ``_state["..."]`` accesses keep
working during the migration.
"""
from __future__ import annotations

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
class AppState:
    """Aggregate typed application state. Slices so far: ``display`` (slice 1), ``fl`` (slice 2);
    later slices add analysis / image / segmentation and a dict-view shim over the legacy
    ``_state`` keys."""
    display: DisplayState = field(default_factory=DisplayState)
    fl: FLState = field(default_factory=FLState)
