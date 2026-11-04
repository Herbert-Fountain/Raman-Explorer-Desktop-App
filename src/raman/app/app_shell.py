"""app_shell.py — the AppShell mode layer: menubar styling + mode dispatch (roadmap E14).

Three small, pure/near-pure pieces lifted out of ``napari_explorer.main()``, built on the already-tested
``CentralWidgetSwapper`` (the swap core):

* ``ModeStyler`` — marks the active window mode in the menubar by prefixing a ``● `` bullet to that
  mode's ``QAction`` label and resetting the others (Qt bold-font on ``QMenuBar`` is unreliable, so the
  active marker is text). Pure: touches only the injected ``QAction`` handles.
* ``ModeRouter`` — a name→enter dispatch registry that owns the shared ``CentralWidgetSwapper`` +
  ``ModeStyler`` and tracks the current mode. Each mode's ``enter`` is the *verbatim* per-mode
  orchestration closure from ``main()`` (dock visibility, panel build, post-show hooks). The router does
  NOT impose a generic step order — the modes have genuinely different sequences (Analysis's lazy
  dock + ``raise_``, Explore's ``autobuild`` after styling, Results' reuse-token cache), so forcing one
  template would silently reorder coupled operations. ``switch(name)`` just looks up and calls the enter,
  then records ``current`` — behaviour-identical to calling the closure directly, but centralized and
  with a queryable current mode (the seam E15's canvas-click dispatcher will key off).
"""
from __future__ import annotations

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("app_shell")


class ModeStyler:
    """Prefixes a bullet to the active mode's menubar action label (the active-mode marker)."""

    MARKER = "● "

    def __init__(self, actions):
        # actions: iterable of (mode_name, QAction, base_label) — base_label is the plain "&Name" text.
        self._actions = list(actions)

    def set_active(self, active):
        """Prefix ``MARKER`` to the action whose mode name == ``active``; reset all others to their base
        label. An unmatched ``active`` (or None) clears every bullet."""
        for name, act, base in self._actions:
            act.setText(self.MARKER + base if name == active else base)


from collections import namedtuple

#: A declarative window-mode spec. ``kind`` is metadata: ``"dock"`` (Setup/Analysis — restore the napari
#: canvas + toggle docks) vs ``"central"`` (Targeting/Explore/Results/Help/Zoom Figure — swap a full-window panel).
#: ``enter`` is the mode's VERBATIM orchestration closure. The modes are genuinely heterogeneous (Explore
#: runs autobuild after styling, Analysis lazily creates + raises its dock, Results has a reuse-token
#: cache), so the router calls each mode's own enter rather than imposing one rigid template — a template
#: would silently reorder those coupled operations. The spec makes the registry self-describing (E15's
#: canvas-click dispatch can key off ``kind``) without changing behaviour.
Mode = namedtuple("Mode", ["name", "kind", "enter"])


class ModeRouter:
    """Central dispatch for the app's window modes. Owns the shared swap/style primitives and a
    name→``Mode`` registry; ``switch`` calls the registered enter and records the current mode."""

    def __init__(self, *, swapper, styler):
        self.swapper = swapper          # the CentralWidgetSwapper (shared swap core)
        self.styler = styler            # the ModeStyler (each enter also styles itself today)
        self._modes = {}                # name -> Mode
        self._current = None
        self._pre_switch = []           # callables run before entering a mode; see add_pre_switch

    def register(self, name, enter, kind=None):
        """Register a mode: ``name`` → a ``Mode(name, kind, enter)``. ``kind`` is declarative metadata
        ('dock' | 'central' | None); ``enter`` is the verbatim per-mode orchestration. Re-registering a
        name replaces it."""
        self._modes[name] = Mode(name, kind, enter)

    def add_pre_switch(self, fn):
        """Register ``fn(name) -> bool``, run before a mode is entered. Returning ``False`` VETOES the
        switch.

        The router is the one place that sees every mode change, which is what a hook needs; it stays
        generic and knows nothing about what any hook is for. A hook that RAISES is logged and ignored
        rather than allowed to veto — a broken hook must not strand the operator on the current tab.
        """
        self._pre_switch.append(fn)
        return fn

    def switch(self, name):
        """Enter mode ``name``: run the pre-switch hooks, call its registered enter, then record it as
        current. A hook returning ``False`` aborts before entering. Raises ``KeyError`` for an
        unregistered name (a loud programming error, not a silent no-op)."""
        mode = self._modes[name]
        for fn in self._pre_switch:
            try:
                proceed = fn(name)
            except Exception:
                _logger.exception("a pre-switch hook failed for mode %r; continuing", name)
                continue
            if proceed is False:
                return
        mode.enter()
        self._current = name

    def kind(self, name):
        """The declarative kind ('dock' | 'central' | None) of mode ``name``."""
        return self._modes[name].kind

    def has(self, name):
        return name in self._modes

    @property
    def current(self):
        """The last successfully-entered mode name (``None`` before the first switch)."""
        return self._current

    @property
    def modes(self):
        return tuple(self._modes)

    @property
    def mode_specs(self):
        """All registered ``Mode`` specs (name, kind, enter)."""
        return tuple(self._modes.values())
