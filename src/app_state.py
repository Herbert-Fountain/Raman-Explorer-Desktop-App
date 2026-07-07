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


@dataclass
class AppState:
    """Aggregate typed application state. Slice 1 holds only ``display``; later slices add the
    other concerns and a dict-view shim over the legacy ``_state`` keys."""
    display: DisplayState = field(default_factory=DisplayState)
