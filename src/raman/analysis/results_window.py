"""results_window.py — the Results mode (full-window) as a controller class (roadmap E13, stage B).

`ResultsWindow` is the extracted `napari_explorer.main()._open_results_window`: it builds the Results
central widget — a bright-field cell image on the LEFT and the shared [Ask, Clustering, Heatmap, Group
Stats] analysis panel on the RIGHT, fed by the Explore tab's targeted-scan data. Clicking an embedding
dot (or a cell) outlines it on the BF; an active cluster overlay colours the cells — the Results-side
analog of how the Analysis tab syncs selection onto the napari canvas.

Dependency surface (all injected in ``__init__``) is the seven free variables the original closure
captured from ``main()``:

* ``explore_source`` / ``targeting_bridge`` — the E12 data bridges (art, groups, BF image, selection).
* ``targeting_shared`` — the raw shared dict; ``_reveal_results`` is published into it under
  ``"reapply_results_orient"`` and read back by ``main()``'s ``_switch_to_results`` after the widget
  is shown (that hand-off is why the raw dict is still passed).
* ``results_windows`` (list) / ``results_state`` (dict) — shared BY REFERENCE with the sibling
  ``_populate_results_panel`` / ``_switch_to_results`` that stay in ``main()``; mutated in place.
* ``apply_selection_to_scatter`` / ``results_embcache_path`` — deeply-captured ``main()`` closures,
  injected as callables (per the E13 recipe) rather than hoisted.

The sibling builders that touch the napari canvas (``_populate_results_panel``, ``_switch_to_results``)
deliberately stay in ``main()``; this class only owns the central-widget build. ``main()`` keeps a thin
``_open_results_window`` delegator so all call sites are unchanged.

Every closure-local the nested handlers captured (``bf_plot``, ``labels``, ``art``, ``_sel`` …) is now
an instance attribute, so the handlers (``_redraw_bf`` / ``_refresh`` / ``_on_bf_click``) can reference
it — a missed one would surface as an ``AttributeError`` at runtime.

``rehydrate(token)`` is the E16 seam (stub for now).
"""
from __future__ import annotations

import types

import numpy as np
import pyqtgraph as pg
from qtpy.QtCore import Qt, QTimer, QRectF
from qtpy.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QSplitter, QSizePolicy, QGraphicsView,
)

from raman.core.rgba_overlay import RGBA_LEVELS


class ResultsWindow:
    """Builds the Results central widget from the injected bridges/state. One instance is reused;
    ``open`` rebuilds the widget (Results rebuilds fresh on every Explore→Results switch)."""

    def __init__(self, *, explore_source, targeting_bridge, targeting_shared,
                 results_windows, results_state, apply_selection_to_scatter,
                 results_embcache_path):
        self._explore_source = explore_source
        self._targeting_bridge = targeting_bridge
        self._targeting_shared = targeting_shared
        # Shared BY REFERENCE with main()'s _populate_results_panel / _switch_to_results — mutated in
        # place (never rebound) so those siblings see every build.
        self._results_windows = results_windows
        self._results_state = results_state
        self._apply_selection_to_scatter = apply_selection_to_scatter
        self._results_embcache_path = results_embcache_path
        # Per-build state (populated by open()). Held as attributes so the nested handlers — now
        # methods — can reference them.
        self._art = None
        self._labels = None
        self._bf_plot = None
        self._bf_img = None
        self._cov = None
        self._sel_cov = None
        self._res_orient = {"revealed": False, "hold": True}
        self._res_orient_timer = None   # must persist: a GC'd QTimer stops firing
        self._sel = set()
        self._sel_colors = {}
        self._grp_a = set()
        self._grp_b = set()
        self._scatters = []
        # Consumers of "the operator clicked THIS cell on the bright field". A LIST, and never a
        # reassignment of `ctx.print_diag`: that hook is a single slot already claimed by the
        # clustering panel's shared spectrum viewer, `_show_selected_spectrum` swallows exceptions, so
        # a second consumer overwriting it would silently take the spectrum viewer away with nothing
        # said. Reset per build like `_scatters`, because a listener from a previous build points at
        # widgets that no longer exist.
        self._cell_listeners = []
        self._ctx = None

    def open(self, rebuild=False):
        """Results mode (full-window): the SAME clustering + heatmap panel as the Analysis tab, but
        fed by the Explore tab's targeted-scan data. Layout mirrors Analysis — a cell image on the
        LEFT, the analysis tabs on the RIGHT. Selection feeds back to this BF. Returns the central
        widget (reuses the last build unless ``rebuild``)."""
        if self._results_windows and not rebuild:
            return self._results_windows[0]

        # Fresh per-build selection / orient state (re-entering Results re-seeds).
        self._res_orient = {"revealed": False, "hold": True}
        self._sel = set()
        self._sel_colors = {}
        self._grp_a = set()
        self._grp_b = set()
        self._scatters = []
        self._cell_listeners = []

        art = self._explore_source.get_art()
        self._art = art

        # ---- LEFT: BF + measured-cell fills (cluster / selection aware) -----
        bf_plot = pg.PlotWidget()
        self._bf_plot = bf_plot
        bf_plot.setBackground('w')
        bf_plot.setAspectLocked(True)
        bf_plot.invertY(True)
        bf_plot.hideAxis('left'); bf_plot.hideAxis('bottom')
        bf_plot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        # Hold paints until the first post-resize orient reveals the BF (see _apply_results_orient) —
        # prevents the visible orientation "catch-up".
        bf_plot.setUpdatesEnabled(False)

        # rotate() is anchored on the viewport CENTER, which isn't sized until the Results widget is
        # actually shown. Because Results rebuilds the BF fresh each time (unlike Explore, which reuses
        # an already-sized panel), applying the rotate during the pre-show build is wrong, and the
        # deferred post-resize re-apply visibly "catches up". Fix: the BF's paints are suppressed at
        # build (setUpdatesEnabled(False) above) and revealed only after the first POST-resize orient —
        # so the wrong-orientation frame is never shown. `revealed` forces exactly ONE post-resize
        # re-apply; `hold` keeps paints suppressed until the heavy analysis panel is built (so BF and
        # tabs appear together). Both live in self._res_orient (reset per build above).
        try:
            bf_plot.setTransformationAnchor(
                QGraphicsView.ViewportAnchor.AnchorViewCenter)
        except Exception:
            pass
        # Debounce: coalesce the settle-resize burst into ONE re-apply ~30 ms after the last resize (no
        # shake) while still re-anchoring the rotation on a real resize (Results tab switch, mode
        # re-show, window resize).
        self._res_orient_timer = QTimer(); self._res_orient_timer.setSingleShot(True)
        self._res_orient_timer.setInterval(30)
        self._res_orient_timer.timeout.connect(lambda: self._apply_results_orient(reveal=True))
        bf_plot.getViewBox().sigResized.connect(lambda *a: self._res_orient_timer.start())
        self._targeting_shared["reapply_results_orient"] = self._reveal_results
        # Paint-hold hook: the switch handler freezes the BF before showing a REUSED Results panel so
        # the un-oriented frame never flashes; _reveal_results re-enables it once oriented.
        self._targeting_shared["hold_results_paint"] = self._hold_results_paint
        # Backstop: never leave the BF permanently held/hidden if the panel build is slow or fails —
        # force the reveal after a short grace period.
        QTimer.singleShot(700, self._reveal_results)

        self._bf_img = pg.ImageItem(axisOrder='row-major', autoDownsample=True)
        bf_plot.addItem(self._bf_img)
        # Overview-resolution overlays (see _redraw_bf): autoDownsample MUST stay False so zooming a
        # gigapixel mosaic never re-downsamples a full-res RGBA every frame.
        self._cov = pg.ImageItem(axisOrder='row-major', autoDownsample=False); self._cov.setZValue(5)
        bf_plot.addItem(self._cov)
        self._sel_cov = pg.ImageItem(axisOrder='row-major', autoDownsample=False); self._sel_cov.setZValue(8)
        bf_plot.addItem(self._sel_cov)

        st = self._targeting_bridge.state or {}
        bf = st.get("bf_img"); labels = st.get("labels")
        self._labels = labels
        if bf is not None:
            # Display a small overview mapped onto the full-res coordinate box (like Targeting Setup)
            # instead of building a full-res QImage of an ~800 Mpx mosaic every time Results is opened.
            # Reuse the contrast levels computed at BF load; fall back to a fast strided percentile.
            H, W = int(bf.shape[0]), int(bf.shape[1])
            _ds = max(1, int(np.ceil(max(H, W) / 5000.0)))
            _ov = np.ascontiguousarray(bf[::_ds, ::_ds]) if _ds > 1 else bf
            _lv = st.get("bf_base_levels")
            if _lv:
                lo, hi = float(_lv[0]), float(_lv[1])
            else:                                # the same default Targeting Setup stores (2026-10-02)
                from raman.core.rgba_overlay import bf_display_window
                lo, hi = bf_display_window(_ov)
            self._bf_img.setOpts(autoDownsample=False)
            self._bf_img.setImage(_ov, levels=(lo, hi), autoLevels=False)
            if _ds > 1:
                self._bf_img.setRect(QRectF(0.0, 0.0, float(W), float(H)))
            bf_plot.getViewBox().setRange(xRange=(0, W), yRange=(0, H), padding=0.02)
            self._apply_results_orient()      # match Targeting Setup's flip/rotate

        # ---- Results-owned selection state (drives the BF above) -----------
        # Seed Group A/B from the Explore tab's gating so the Results plots + BF reflect the same
        # groups. Snapshot at build time; re-entering Results re-seeds.
        _ex_groups = self._explore_source.get_groups()
        for _cid, _g in _ex_groups.items():
            (self._grp_a if _g == "A" else self._grp_b).add(int(_cid))

        self._ctx = types.SimpleNamespace(
            # Serve the stored spectra widened to float64. art["spectra"] is float32
            # (store-float32; analysis_ingest._STORE_DTYPE), and the interactive PCA in
            # clustering_panel is the ONE consumer that does not re-promote at its own
            # boundary — PCA needs the double-precision compute. group_stats / correlation /
            # results_snapshot already promote themselves. The widened copy is transient
            # (freed after each embedding), so persistent RAM stays float32.
            get_data=(lambda: (np.asarray(art["spectra"], dtype=np.float64), art["ids"])
                      if (art and art.get("ids") is not None
                          and art.get("spectra") is not None
                          and len(art["ids"]) > 0)
                      else (None, None)),
            wavenumbers=(art.get("wn") if art else None),
            # The RAW (background-subtracted, PRE-normalisation) arm on its native axis, row-aligned
            # with get_data()/ids. `substrate_confound` needs it and cannot substitute the
            # preprocessed matrix: the glass/cell band ratio it measures is partly a function of the
            # very L2 closure under test, so measuring it after normalisation would be circular.
            # Returns (None, None) for a legacy/rehydrated art that carries no raw layer — the
            # diagnostic then reports "not evaluated", never "passed".
            get_raw=(lambda: ((art.get("spectra_raw"), art.get("wn_raw"))
                              if art else (None, None))),
            selected=self._sel,
            selected_colors=self._sel_colors,
            group_a=self._grp_a,
            group_b=self._grp_b,
            gate_group=(art.get("gate_group") if art else None),   # acq FL gate label
            refresh=self._refresh,
            scatters=self._scatters,
            # Shared by identity: a panel built after this ctx appends its own handler here, and the
            # bright-field click then reaches every consumer instead of only the one that happened to
            # claim `print_diag` last.
            cell_listeners=self._cell_listeners,
            # Cache UMAP/t-SNE coords to a session-scoped file so reopening the dataset doesn't
            # recompute them; this file is bundled into / restored from the session zip.
            cache_path=self._results_embcache_path,
            print_diag=None,
            area=art.get("area") if art else None,
            fl=art.get("fl") if art else None,
            fl_cid=art.get("fl_cid") if art else None,
            ids=art.get("ids") if art else None,
            # The live targeting AppState (shared by identity), so the perplexity-animation
            # panel's get/set_settings persist into _state["tsne_animation"] — the SAME key the
            # session save/restore chain reads (targeting_session <-> tsne_animation.json).
            # Without this bridge, panel settings would land on a transient ctx attribute and
            # never reach the session. Resolved live per build; None until a BF is loaded.
            app_state=(self._targeting_shared.get("state")
                       if self._targeting_shared else None),
        )

        # Click a filled cell on the BF → toggle it in the selection.
        bf_plot.scene().sigMouseClicked.connect(self._on_bf_click)

        self._redraw_bf()

        # ---- RIGHT: empty holder for the shared Clustering + Heatmap panel --
        # We DON'T build the heavy panel here. It's built by _populate_results_panel AFTER this central
        # widget is shown, so its widgets are created as children of an already-visible parent and can
        # never flash as a stray top-level window during construction.
        panel_holder = QWidget()
        _ph = QVBoxLayout(panel_holder)
        _ph.setContentsMargins(0, 0, 0, 0)
        panel_holder.setMinimumWidth(720)

        central = QWidget()
        # Which acquisition round(s) these results cover. Every Results tab (Ask / Clustering /
        # Heatmap / Group Stats) reads the ONE ctx built from the ONE art above, so this banner
        # describes all of them at once. Shown because a statistic computed on the wrong subset is a
        # SILENT error -- the numbers look perfectly normal, they just answer a different question.
        from qtpy.QtWidgets import QVBoxLayout as _QVBr, QLabel as _QLr
        from raman.analysis.round_filter import view_banner as _vb
        # Banner off the UNFILTERED art: `art` above is already round-view-filtered, so its round_id
        # column holds ONLY the included rounds — reading the inventory from it would label every
        # strict subset "all rounds combined" and hide the excluded rounds. get_raw_art() has them all.
        # getattr-guarded so an explore source without the accessor (a test double) degrades to `art`.
        _get_raw = getattr(self._explore_source, "get_raw_art", None)
        _raw = _get_raw() if _get_raw is not None else None
        _round_txt = _vb(_raw if _raw is not None else art,
                         (self._targeting_bridge.state or {}).get("round_view"),
                         (self._targeting_bridge.state or {}).get("acquisition_sessions"))
        outer = QHBoxLayout(central); outer.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(bf_plot)
        splitter.addWidget(panel_holder)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([1300, 820])
        if _round_txt:
            _wrap = QWidget(); _wl = _QVBr(_wrap)
            _wl.setContentsMargins(0, 0, 0, 0); _wl.setSpacing(2)
            _rl = _QLr(_round_txt)
            _rl.setStyleSheet("color: #2a6099; font-weight: bold;")
            _wl.addWidget(_rl); _wl.addWidget(splitter)
            outer.addWidget(_wrap)
        else:
            outer.addWidget(splitter)

        self._results_state["holder"] = panel_holder
        self._results_state["ctx"] = self._ctx
        self._results_state["built"] = False
        self._results_windows[:] = [central]   # keep alive; replace any prior build
        # Safety net: guarantee the BF is revealed (updates re-enabled) after this event-loop turn —
        # i.e. after _switch_to_results shows the widget — even if sigResized never fires. Idempotent
        # with the sigResized / reapply reveals.
        QTimer.singleShot(0, lambda: self._apply_results_orient(reveal=True))
        return central

    def _apply_results_orient(self, reveal=False):
        """Match Targeting Setup's Mirror H / Flip V / Rotate (shared state) so the Results BF looks
        the same across windows. Baseline invertY=True.

        ALWAYS re-applies the transform (resetTransform + rotate) so a genuine resize re-anchors the
        rotation on the CURRENT viewport centre. The paint REVEAL waits for `hold` to clear (panel
        built) so BF + tabs appear together with no wrong-orientation flash."""
        _st = self._targeting_bridge.state or {}
        _s = (bool(_st.get("view_flip_h")), bool(_st.get("view_flip_v")),
              int(_st.get("view_rot") or 0) % 360)
        try:
            _vb = self._bf_plot.getViewBox()
            _vb.invertX(_s[0]); _vb.invertY(not _s[1])
            self._bf_plot.resetTransform()
            if _s[2]:
                self._bf_plot.rotate(_s[2])
        except Exception:
            pass
        if reveal and not self._res_orient["revealed"] and not self._res_orient["hold"]:
            self._res_orient["revealed"] = True
            try:
                self._bf_plot.setUpdatesEnabled(True)
            except Exception:
                pass

    def _reveal_results(self):
        """Release the hold and reveal/reapply the BF orientation — called once the analysis panel is
        built (so BF + tabs show together)."""
        self._res_orient["hold"] = False
        self._apply_results_orient(reveal=True)

    def _hold_results_paint(self):
        """Freeze the BF plot's paints BEFORE a REUSE switch shows the (already-built) Results panel,
        so the un-oriented frame never flashes. Resets `revealed` so the next orient (via
        reapply_results_orient / the resize debounce) re-reveals; a backstop guarantees the BF can
        never stay held if that orient is somehow missed."""
        try:
            self._res_orient["revealed"] = False
            self._res_orient["hold"] = False
            self._bf_plot.setUpdatesEnabled(False)
            QTimer.singleShot(700, self._reveal_results)
        except Exception:
            pass

    def _redraw_bf(self):
        labels = self._labels
        art = self._art
        if labels is None or art is None or art.get("ids") is None:
            return
        maxL = int(labels.max())
        # Render the fills/outline at OVERVIEW resolution mapped onto the full-res box (same ds as
        # _bf_img), so zooming never re-downsamples a gigapixel RGBA. Stride the label mask BEFORE the
        # LUT lookup so every allocation stays overview-sized.
        Hh, Ww = int(labels.shape[0]), int(labels.shape[1])
        ds = max(1, int(np.ceil(max(Hh, Ww) / 5000.0)))
        lab = labels[::ds, ::ds] if ds > 1 else labels
        lut = np.zeros((maxL + 1, 4), dtype=np.uint8)
        for cid in art["ids"]:
            ci = int(cid)
            if 0 < ci <= maxL:
                lut[ci] = (0, 110, 0, 150)            # measured — green
        for ci in self._grp_a:
            if 0 < int(ci) <= maxL:
                lut[int(ci)] = (180, 30, 30, 160)     # group A — red
        for ci in self._grp_b:
            if 0 < int(ci) <= maxL:
                lut[int(ci)] = (30, 70, 190, 160)     # group B — blue
        for ci in self._sel:
            ci = int(ci)
            if 0 < ci <= maxL:
                c = self._sel_colors.get(ci)
                if c is not None:                     # cluster color (rgba 0-1)
                    lut[ci] = (int(c[0] * 255), int(c[1] * 255),
                               int(c[2] * 255), 200)
                else:
                    lut[ci] = (0, 200, 255, 200)      # plain selection — cyan
        # levels PINNED: this array is already in display bytes, and left to itself pyqtgraph
        # auto-levels the item to the array's own min/max on every redraw. The brightest byte here is
        # whichever alpha happens to be in the picture -- 150 with the plain green measured fills, 190
        # as soon as a group is named, 200 with a selection -- so the same green was drawn at three
        # different brightnesses and opacities depending on what else was on screen, and a group colour
        # at 1.34x the colour asked for. Measured on the real fixture: ``_cov.levels == [0, 190]``.
        self._cov.setImage(lut[lab], levels=RGBA_LEVELS)
        self._cov.setRect(QRectF(0.0, 0.0, float(Ww), float(Hh)))
        # Red membrane outline of selected cell(s), also built on the strided mask so it stays cheap;
        # the outward dilation bias keeps a thin membrane visible after downsampling.
        if self._sel:
            from scipy import ndimage as _ndi
            m = np.isin(lab, [int(i) for i in self._sel])
            if m.any():
                border = (_ndi.binary_dilation(m, iterations=2)
                          & ~_ndi.binary_erosion(m, iterations=1))
                rgba = np.zeros(m.shape + (4,), dtype=np.uint8)
                rgba[border] = (255, 0, 0, 255)
                self._sel_cov.setImage(rgba, levels=RGBA_LEVELS)
                self._sel_cov.setRect(QRectF(0.0, 0.0, float(Ww), float(Hh)))
            else:
                self._sel_cov.clear()
        else:
            self._sel_cov.clear()

    def _refresh(self):
        # Re-style every embedding scatter for the current selection, then repaint the BF — the
        # Results analog of the Analysis refresh cascade.
        for e in list(self._scatters):
            try:
                self._apply_selection_to_scatter(e, self._ctx)
            except Exception:
                pass
        self._redraw_bf()
        # Mirror the selection into the Explore tab so switching back shows the SAME cells highlighted
        # on its bright field + scatter plot.
        try:
            self._explore_source.set_selection(set(self._sel))
        except Exception:
            pass

    def _on_bf_click(self, ev):
        labels = self._labels
        art = self._art
        if labels is None or art is None or art.get("ids") is None:
            return
        p = self._bf_plot.getViewBox().mapSceneToView(ev.scenePos())
        # Pixel (r, c) is drawn over [c, c+1) x [r, r+1), so the pixel under the cursor is the FLOOR --
        # round() picks the NEIGHBOUR for the far half of every pixel. Explore already floors here
        # (explore_window._on_bf_click); a full-resolution single-cell consumer of this click makes the
        # one-pixel difference matter, because a click near a cell's edge would resolve to the cell next
        # to the one the operator aimed at.
        import math
        x = int(math.floor(p.x())); y = int(math.floor(p.y()))
        Hh, Ww = labels.shape[0], labels.shape[1]
        # Cell id whose spectrum to show (None → clear): a newly-selected cell, else clear on a
        # deselect or an empty-space click. Fed to the clustering panel's shared spectrum viewer.
        show_cid = None
        if 0 <= y < Hh and 0 <= x < Ww:
            cid = int(labels[y, x])
            if cid > 0 and cid in {int(c) for c in art["ids"]}:
                if cid in self._sel:
                    self._sel.discard(cid)
                else:
                    self._sel.add(cid)
                    show_cid = cid            # newly selected → show its spectrum
                self._refresh()
        self._show_selected_spectrum(show_cid)
        ev.accept()

    def _show_selected_spectrum(self, cid):
        """Forward a cell id (or None to clear) to EVERY consumer of a bright-field click.

        Two routes, both live at once. ``ctx.print_diag`` is the clustering panel's shared "Selected
        cell spectrum" viewer, registered after that panel builds, so clicking a cell here shows the
        same spectrum an embedding dot-click would. ``ctx.cell_listeners`` is the list any other panel
        appends to — the Cell Spectra Figure tab picks its cell this way.

        The list exists because ``print_diag`` is ONE slot: a second consumer that reassigned it would
        take the spectrum viewer away, and the ``except Exception: pass`` below would keep that silent.
        Each consumer is isolated for the same reason — one panel raising must not stop the next from
        being told which cell the operator clicked.
        """
        diag = getattr(self._ctx, "print_diag", None) if self._ctx is not None else None
        if diag is not None:
            try:
                diag(cid)
            except Exception:
                pass
        for listen in list(self._cell_listeners):
            try:
                listen(cid)
            except Exception:
                pass

    def rehydrate(self, token):
        """E16 seam: restore persisted Results state from a typed slice. Stub for now — the Results
        view is rebuilt from the live bridges on every open, so there is no persisted slice yet."""
        return False
