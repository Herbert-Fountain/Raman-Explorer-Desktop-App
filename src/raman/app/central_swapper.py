"""central_swapper.py — the napari central-widget swap machinery as a testable class (E14 foundation).

`CentralWidgetSwapper` is a verbatim lift of `napari_explorer.main()`'s `_stash` /
`_show_central_override` / `_restore_napari_central` closures + the `_central_swap` state dict + the
hidden `_swap_holder` (~lines 5002-5055 of the monolith). It owns ONLY the central-widget swap: putting a
full-window override (Targeting Setup / Explore / Results / Help / Zoom Figure) into the `QMainWindow`'s central area
and restoring napari's own canvas — without ever leaving a swapped-out widget as a parentless top-level
(the root cause of the ghosted/doubled-pixel repaint on Windows when the window is occluded and
re-exposed).

The *only* reason the original couldn't be unit-tested is that the closures re-fetched
``viewer.window._qt_window`` on every call. Here the ``QMainWindow`` is injected once, so the entire
state machine runs offscreen against a plain ``QMainWindow`` + dummy widgets (see
``test_central_swapper.py``). Behaviour is byte-identical to the closures. The load-bearing invariants
the characterization suite pins:

* **CAPTURE-ONCE, FROM THE RETURN VALUE** — napari is saved exactly once, on the first override, from
  ``takeCentralWidget()``'s return value (never re-read from ``centralWidget()`` after the take, which
  is already empty). Override→override swaps never overwrite it; ``restore()`` never clears it.
* **NEVER-PARENTLESS** — every widget removed from the central slot (canvas or override) is reparented
  under the hidden holder and hidden; ``_stash`` never calls ``setParent(None)``.
* **VISIBLE-AFTER-PLACE** — ``setVisible(True)`` always runs *after* ``setCentralWidget`` (the reparent
  inside ``setCentralWidget`` clears the visible flag), including on re-showing a stashed-hidden widget.
* **RESTORE IDEMPOTENCE / ALWAYS-STASH** — ``restore()`` is a pure no-op when inactive; when active it
  stashes the outgoing override unconditionally *before* the napari None-check, then re-adds the canvas
  only if one was captured.

This class deliberately does NOT own mode orchestration (dock show/hide, ``QTimer`` post-show hooks,
``_set_active_mode_style``, the Results reuse-token cache) — that is the ModeRouter layer E14 builds on
top of this tested core.
"""
from __future__ import annotations

from qtpy.QtWidgets import QWidget


class CentralWidgetSwapper:
    """Swaps the ``QMainWindow`` central widget between napari's canvas and full-window override panels.
    One shared instance backs every mode (the capture-once invariant depends on the shared state)."""

    def __init__(self, qmw):
        # `qmw` MUST be the app's single persistent QMainWindow (viewer.window._qt_window). Cached once
        # — early binding, safe only because napari keeps ONE _qt_window for the app lifetime; the call
        # site in main() asserts the identity.
        self._qmw = qmw
        # Persistent, permanently-hidden holder that OWNS every swapped-out central widget.
        # takeCentralWidget() transfers ownership to the caller but does NOT reparent, so the outgoing
        # widget is momentarily parentless — and per Qt "a widget without a parent widget is always an
        # independent window". On Windows that hidden top-level keeps its own backing store and can flush
        # ghost/doubled pixels over the real window on re-expose. Reparenting the outgoing widget into
        # this hidden child of the main window makes that impossible. Never shown.
        self._holder = QWidget(qmw)
        self._holder.hide()
        # Lazy capture: napari is snapshotted at the FIRST show_override, never eagerly here.
        self._central_swap = {"napari": None, "active": False}

    # ---- read-only state accessors (for the characterization tests + any future ModeRouter) --------
    @property
    def central_swap(self):
        """The live ``{"napari": ..., "active": ...}`` state dict."""
        return self._central_swap

    @property
    def napari(self):
        """The stashed napari canvas (``None`` until the first override)."""
        return self._central_swap["napari"]

    @property
    def active(self):
        """``True`` while a full-window override is central."""
        return self._central_swap["active"]

    @property
    def holder(self):
        """The permanently-hidden holder that owns stashed widgets (for parent-identity assertions)."""
        return self._holder

    def _stash(self, cur):
        """Park a swapped-out central widget under the hidden holder so it is NOT a stray parentless
        top-level (the ghosted/doubled-panel bug after the window is occluded and re-exposed)."""
        if cur is not None:
            cur.setParent(self._holder)      # off None → owned, hidden child
            cur.setVisible(False)

    def show_override(self, widget):
        """Put ``widget`` in the main window's central area. The first time, the napari canvas is stashed
        (not destroyed); subsequent calls swap one full-window override (e.g. Targeting Setup) for
        another (e.g. Explore) without losing the canvas reference."""
        qtw = self._qmw
        cur = qtw.takeCentralWidget()        # napari canvas OR a prior override
        if cur is widget:                    # already showing it — re-add, done
            qtw.setCentralWidget(widget)
            widget.setVisible(True)
            self._central_swap["active"] = True
            return
        if not self._central_swap["active"]:
            # `cur` is napari's own canvas — stash it (retained, not deleted).
            self._central_swap["napari"] = cur
        # else: `cur` is the previous override, kept alive by its *_windows list.
        self._stash(cur)                     # park under the hidden holder
        qtw.setCentralWidget(widget)
        widget.setVisible(True)
        self._central_swap["active"] = True

    def restore(self):
        """Put napari's canvas back as the central widget. No-op if no override is currently shown."""
        qtw = self._qmw
        if not self._central_swap["active"]:
            return
        cur = qtw.takeCentralWidget()        # the override (kept alive by its *_windows list)
        self._stash(cur)                     # park under the hidden holder, not None
        if self._central_swap["napari"] is not None:
            qtw.setCentralWidget(self._central_swap["napari"])
            self._central_swap["napari"].setVisible(True)
        self._central_swap["active"] = False
