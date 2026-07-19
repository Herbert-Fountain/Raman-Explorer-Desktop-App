"""analysis_panel.py — the Analysis/Results tab panel as a controller class (roadmap E13, stage A).

`AnalysisPanel` is the extracted shell of napari_explorer.main()'s `_make_analysis_panel`: it
assembles the [Ask, Clustering, Heatmap, Group Stats] tab widget shared by the Analysis tab and the
Results tab. The four per-tab builders stay as closures in `main()` and are **injected as callables**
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
                 results_tab_state, build_field_reconstruction=None, build_band_assignments=None):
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
        # Shared BY REFERENCE with main() — persists the last-open tab across rebuilds. A copy would
        # silently break "reopen where you left off".
        self._results_tab_state = results_tab_state

    def build(self, ctx=None, parent=None):
        """Build the [Ask, Clustering, Heatmap, Group Stats] ``QTabWidget`` (or a no-Raman
        placeholder ``QWidget``). ``ctx`` None → Analysis tab (area-scan artifacts + napari-canvas
        sync); populated → Results tab over the Explore targeted-scan data. Identical contract to the
        original ``_make_analysis_panel``."""
        # No-Raman guard: a populated ctx without spectra/wavenumbers (cells-mode Explore, or a
        # session with no band results) would crash the tab builders on the missing wavenumber axis;
        # show a placeholder so Results always renders something useful.
        if ctx is not None:
            try:
                _sp0, _ = ctx.get_data()
            except Exception:
                _sp0 = None
            if _sp0 is None or getattr(ctx, "wavenumbers", None) is None:
                _ph = QWidget(parent); _phl = QVBoxLayout(_ph)
                _lbl0 = QLabel("No Raman spectra loaded yet.\n\nLoad band results in "
                               "Targeting Setup (or collect a band), then reopen "
                               "Results — the clustering, heatmap, and Group Stats "
                               "tabs analyze the acquired Raman spectra.")
                _lbl0.setWordWrap(True)
                _lbl0.setStyleSheet("color:#666; padding:28px; font-size:13px;")
                _phl.addWidget(_lbl0); _phl.addStretch(1)
                return _ph
        tabs = QTabWidget(parent)
        _ask_tab = self._build_ask(ctx)
        tabs.addTab(_ask_tab, "Ask")
        tabs.addTab(self._build_clustering(ctx), "Clustering")
        tabs.addTab(self._build_heatmap(ctx),    "Heatmap")
        tabs.addTab(self._build_group_stats(ctx), "Group Stats")
        # Band Assignments sits immediately right of Group Stats (pre-registered decision).
        if self._build_band_assignments is not None:
            tabs.addTab(self._build_band_assignments(ctx), "Band Assignments")
        if self._build_field_reconstruction is not None:
            tabs.addTab(self._build_field_reconstruction(ctx), "Field Reconstruction")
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

    def rehydrate(self, state_slice):
        """E16 seam: restore persisted sub-tab / analysis state from a typed slice. Stub for now —
        the last-open-tab state still lives in the shared ``results_tab_state`` dict; E16 migrates
        ownership here and seeds it from the persisted AnalysisState slice."""
        return None
