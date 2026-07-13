"""canvas_click.py — priority-ordered dispatch for Targeting Setup canvas clicks (roadmap E15).

The Targeting bright-field canvas has several mutually-exclusive click MODES — cell-edit, nucleus-edit,
region-exclude / include polygons, exclude-cell, place-blank, focal-band, and the default landmark
placement. A left-click is routed to whichever mode is active, in a fixed PRIORITY order (the edit modes
win over the polygons, which win over the simple per-click modes, which win over landmark placement).

Previously that routing was an implicit ``if _state.get(...): ... elif ...`` chain buried in the click
handler. ``CanvasClickDispatcher`` makes the routing a pure, testable unit: modes are registered in
priority order as ``(name, is_active, handler)``; ``dispatch(event)`` calls the first active mode's
handler (or the default). The per-mode handlers stay as closures over the coupled targeting state — only
the *which-mode-wins* logic moves here.
"""
from __future__ import annotations


class CanvasClickDispatcher:
    """Routes a click to the highest-priority active mode's handler. Registration order = priority."""

    def __init__(self):
        self._modes = []          # (name, is_active: () -> bool, handler: (event) -> None)
        self._default = None

    def register(self, name, is_active, handler):
        """Register a click mode; earlier registrations have higher priority. Returns self (chainable)."""
        self._modes.append((name, is_active, handler))
        return self

    def set_default(self, handler):
        """Handler used when no registered mode is active (Targeting: landmark placement)."""
        self._default = handler
        return self

    def active_mode(self):
        """Name of the highest-priority active mode, or ``None`` (→ the default handler)."""
        for name, is_active, _ in self._modes:
            if is_active():
                return name
        return None

    def dispatch(self, event):
        """Call the first active mode's handler (priority order); else the default. Returns the mode
        name that handled the click, or ``None`` if the default handled it (or nothing was registered)."""
        for name, is_active, handler in self._modes:
            if is_active():
                handler(event)
                return name
        if self._default is not None:
            self._default(event)
        return None
