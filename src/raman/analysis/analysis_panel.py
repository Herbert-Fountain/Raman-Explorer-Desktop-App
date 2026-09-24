"""analysis_panel.py — the Analysis/Results tab panel as a controller class (roadmap E13, stage A).

`AnalysisPanel` is the extracted shell of napari_explorer.main()'s `_make_analysis_panel`: it
assembles the [Ask, Clustering, Heatmap, Group Stats, Band Assignments, Field Reconstruction,
Shape Clusters, Cell Spectra Figure] tab widget shared by the Analysis tab and the Results tab — the first four are
mandatory, the rest are added only when their builder is injected. The per-tab builders live in
`napari_explorer._make_analysis_panel_controller` and are **injected as callables**
— their deep `main()`-capture surface (bridges, cfg, embed registries, draw helpers) never touches
this class, which keeps the extraction safe: the whole dependency surface is the five injected
objects, and the Qt classes are imported here at module level (they live inside `main()` in the
monolith). `main()` keeps a thin `_make_analysis_panel` delegator so both call sites are unchanged.

`rehydrate(state_slice)` is the E16 seam (stub for now — E16 migrates the persisted sub-tab state
into it).
"""
from __future__ import annotations

from qtpy.QtWidgets import QWidget, QVBoxLayout, QLabel, QTabWidget


class AnalysisPanel:
    """Builds the analysis tab widget from injected per-tab builders. One instance is reused across
    rebuilds (Results rebuilds on every Explore→Results switch); ``build`` is called per-rebuild."""

    def __init__(self, *, build_ask, build_clustering, build_heatmap, build_group_stats,
                 results_tab_state, build_field_reconstruction=None, build_band_assignments=None,
                 build_shape_clusters=None, build_cell_spectra_figure=None):
        self._build_ask = build_ask
        self._build_clustering = build_clustering
        self._build_heatmap = build_heatmap
        self._build_group_stats = build_group_stats
        # Optional (default None keeps existing call sites/tests valid): the "Band Assignments" viewer
        # (ML-spec §6.5 Route-A, display only) — added immediately right of Group Stats when injected.
        self._build_band_assignments = build_band_assignments
        # Optional (default None keeps existing call sites/tests valid): the Phase-2 Optimal Sensor
        # Placement "Field Reconstruction" tab. Added only when injected, so an isolated AnalysisPanel
        # without it simply omits the tab.
        self._build_field_reconstruction = build_field_reconstruction
        # Optional: the "Shape Clusters" tab. Appended LAST and never inserted before an existing
        # tab — `_results_tab_state["top"]` is a raw INDEX with no index→label mapping anywhere, so
        # inserting mid-order would silently change which tab "reopen where you left off" restores.
        # It is also the one tab that needs no Raman data, which is why `build()` constructs the tab
        # widget even when the ctx carries no spectra.
        self._build_shape_clusters = build_shape_clusters
        # Optional: the "Cell Spectra Figure" tab. Appended after Shape Clusters for the same reason
        # Shape Clusters is appended after Field Reconstruction, and left out of the `_no_raman` gate
        # for the same reason too: it draws ONE cell's per-point spectra, which the panel's own guard
        # (which asks for the cell-mean block and the wavenumber axis) does not describe, so the tab
        # decides for itself and shows its own "no per-point spectra" placeholder.
        self._build_cell_spectra_figure = build_cell_spectra_figure
        # Shared BY REFERENCE with main() — persists the last-open tab across rebuilds. A copy would
        # silently break "reopen where you left off".
        self._results_tab_state = results_tab_state

    def build(self, ctx=None, parent=None):
        """Build the analysis ``QTabWidget``. ALWAYS returns a ``QTabWidget`` — when the ctx has no
        spectra the spectral tabs each hold a placeholder instead (see the guard below), rather than
        the whole panel collapsing to one bare label as it did before Phase 0c.

        ``ctx`` None → Analysis tab; populated → Results tab over the Explore targeted-scan data."""
        # No-Raman guard: a populated ctx without spectra/wavenumbers (cells-mode Explore, or a
        # session with no band results) would crash the SPECTRAL tab builders on the missing
        # wavenumber axis.
        #
        # This used to `return` a bare placeholder widget BEFORE the QTabWidget existed. That was
        # wrong for any tab that does not need spectra at all: Shape Clusters reads only the
        # segmentation outlines, and "a segmented well with no band results yet" is precisely its
        # primary use case — the very state the old short-circuit blocked. So the tab widget is now
        # ALWAYS constructed and each spectral tab contributes its own placeholder instead. A tab
        # that needs no spectra is added unconditionally and simply works.
        _no_raman = False
        if ctx is not None:
            try:
                _sp0, _ = ctx.get_data()
            except Exception:
                _sp0 = None
            _no_raman = (_sp0 is None or getattr(ctx, "wavenumbers", None) is None)
        tabs = QTabWidget(parent)
        _ask_tab = self._no_raman_placeholder(parent) if _no_raman else self._build_ask(ctx)
        tabs.addTab(_ask_tab, "Ask")
        tabs.addTab(self._no_raman_placeholder(parent) if _no_raman
                    else self._build_clustering(ctx), "Clustering")
        tabs.addTab(self._no_raman_placeholder(parent) if _no_raman
                    else self._build_heatmap(ctx),    "Heatmap")
        tabs.addTab(self._no_raman_placeholder(parent) if _no_raman
                    else self._build_group_stats(ctx), "Group Stats")
        # Band Assignments sits immediately right of Group Stats (pre-registered decision).
        if self._build_band_assignments is not None:
            tabs.addTab(self._no_raman_placeholder(parent) if _no_raman
                        else self._build_band_assignments(ctx), "Band Assignments")
        if self._build_field_reconstruction is not None:
            tabs.addTab(self._no_raman_placeholder(parent) if _no_raman
                        else self._build_field_reconstruction(ctx), "Field Reconstruction")
        # LAST, and NOT gated on _no_raman: shape classes come from the segmentation outlines, so a
        # segmented well with no band results yet is exactly when this tab is wanted.
        if self._build_shape_clusters is not None:
            tabs.addTab(self._build_shape_clusters(ctx), "Shape Clusters")
        # LAST, and also NOT gated on _no_raman: this tab reads ONE cell's PER-POINT spectra, not the
        # per-cell block `_no_raman` asks about, and it carries its own placeholder for the case where
        # there are none.
        if self._build_cell_spectra_figure is not None:
            tabs.addTab(self._build_cell_spectra_figure(ctx), "Cell Spectra Figure")
        # Refresh the Ask tab's pickers when switched to, AND remember the last-open tab so returning
        # to Results (which rebuilds the panel) reopens it.
        def _on_analysis_tab_changed(_i):
            self._results_tab_state["top"] = int(_i)
            if _i == tabs.indexOf(_ask_tab):
                _rf = getattr(_ask_tab, "_ask_refresh", None)
                if callable(_rf):
                    _rf()
        tabs.currentChanged.connect(_on_analysis_tab_changed)
        _want_top = self._results_tab_state.get("top", 0)
        if 0 <= _want_top < tabs.count():
            tabs.setCurrentIndex(_want_top)
        # Wider so a square scatter (~520 px) fits with room for scree + controls.
        tabs.setMinimumWidth(720)
        return tabs

    @staticmethod
    def _no_raman_placeholder(parent=None):
        """The 'no Raman spectra' placeholder, as a per-tab widget.

        Was a single early `return` from ``build()``; it is now built once per SPECTRAL tab so the
        ``QTabWidget`` itself always exists and a spectra-free tab (Shape Clusters) can still be
        reached on a session that has segmentation but no band results. Text is unchanged from the
        original short-circuit so the message users know is the message they still see."""
        _ph = QWidget(parent); _phl = QVBoxLayout(_ph)
        _lbl0 = QLabel("No Raman spectra loaded yet.\n\nLoad band results in "
                       "Targeting Setup (or collect a band), then reopen "
                       "Results — the clustering, heatmap, and Group Stats "
                       "tabs analyze the acquired Raman spectra.")
        _lbl0.setWordWrap(True)
        _lbl0.setStyleSheet("color:#666; padding:28px; font-size:13px;")
        _phl.addWidget(_lbl0); _phl.addStretch(1)
        return _ph

    def rehydrate(self, state_slice):
        """E16 seam: restore persisted sub-tab / analysis state from a typed slice. Stub for now —
        the last-open-tab state still lives in the shared ``results_tab_state`` dict; E16 migrates
        ownership here and seeds it from the persisted AnalysisState slice."""
        return None
