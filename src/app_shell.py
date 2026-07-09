"""app_shell.py — the AppShell mode layer: menubar styling + mode dispatch (roadmap E14).

Three small, pure/near-pure pieces lifted out of ``napari_explorer.main()``, built on the already-tested
``CentralWidgetSwapper`` (the swap core):

* ``ModeStyler`` — marks the active window mode in the menubar by prefixing a ``● `` bullet to that
  mode's ``QAction`` label and resetting the others (Qt bold-font on ``QMenuBar`` is unreliable, so the
  active marker is text). Pure: touches only the injected ``QAction`` handles.
* ``toggle_hidden_menus`` — the File ▸ Show/Hide Hidden Menus escape hatch: flips the visibility of the
  legacy napari built-in menus + old Setup/Analysis actions and relabels the toggle. Pure.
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


def toggle_hidden_menus(hidden_actions, unhide_act):
    """Flip the visibility of every action in ``hidden_actions`` (based on the first one's current
    visibility) and relabel ``unhide_act``. Returns the new visibility (True = now shown). Pure QAction
    manipulation — the caller keeps any logging/side effects."""
    make_visible = not hidden_actions[0].isVisible()
    for act in hidden_actions:
        act.setVisible(make_visible)
    unhide_act.setText("Hide Extra Menus" if make_visible else "Show Hidden Menus")
    return make_visible


class ModeRouter:
    """Central dispatch for the app's window modes. Owns the shared swap/style primitives and a
    name→enter registry; ``switch`` calls the registered enter and records the current mode."""

    def __init__(self, *, swapper, styler):
        self.swapper = swapper          # the CentralWidgetSwapper (shared swap core)
        self.styler = styler            # the ModeStyler (each enter also styles itself today)
        self._modes = {}
        self._current = None

    def register(self, name, enter):
        """Register ``name`` → ``enter`` (a zero-arg callable running that mode's verbatim
        orchestration). Re-registering a name replaces it."""
        self._modes[name] = enter

    def switch(self, name):
        """Enter mode ``name``: call its registered enter, then record it as current. Raises
        ``KeyError`` for an unregistered name (a loud programming error, not a silent no-op)."""
        enter = self._modes[name]
        enter()
        self._current = name

    def has(self, name):
        return name in self._modes

    @property
    def current(self):
        """The last successfully-entered mode name (``None`` before the first switch)."""
        return self._current

    @property
    def modes(self):
        return tuple(self._modes)
