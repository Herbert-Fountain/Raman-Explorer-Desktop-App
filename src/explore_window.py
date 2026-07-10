"""explore_window.py — the Explore mode (full-window) as a controller class (roadmap E13, stage C).

`ExploreWindow` is the extracted `napari_explorer.main()._open_explore_window` (~2000 lines): the
Explore-mode central widget — a bright-field / cell view on the LEFT and the targeted-scan scatter +
gating controls on the RIGHT, feeding the WITec point-list export and the Results tab.

Unlike the smaller Stage-A/B extractions (which flattened their inner functions into methods), this
builder keeps its EIGHTY-SIX nested closures + the `_ExBuildSignals` QObject nested INSIDE ``open()``
verbatim — they keep closing over ``open()``'s locals exactly as they did in ``main()``. Only the eight
`main()`-captures (symtable-verified: ``cfg``, ``viewer``, ``_cluster_palette``, ``_explore_ops``,
``_precompute_embeddings``, ``_targeting_bridge``, ``_targeting_shared`` and the ``_explore_windows``
singleton) need to resolve, so ``open()`` opens with a capture-binding preamble that rebinds them from
``self`` to locals. All eight are read-only in this scope (symtable classes them as free, i.e. never
reassigned), so the preamble locals are never shadowed and the body below is byte-for-byte identical to
the original (function-local imports included) — the safest possible transform for a body this large.

The ``_explore_windows`` singleton registry is owned by the instance (nothing outside the builder ever
referenced it). ``_explore_ops`` is mutated in place (``_explore_ops["set_selection"] = ...``) — it is
the SAME dict backing ``main()``'s ``ExploreDataSource`` bridge, so that wiring is preserved.

``main()`` keeps a thin ``_open_explore_window`` delegator so all three call sites are unchanged.
"""
from __future__ import annotations

from app_logging import get_logger as _get_logger

_logger = _get_logger("explore")


class ExploreWindow:
    """Builds the Explore-mode central widget. Singleton per instance: the first ``open()`` builds and
    registers the widget; later calls return the same one (matching the original closure)."""

    def __init__(self, *, cfg, viewer, cluster_palette, explore_ops,
                 precompute_embeddings, targeting_bridge, targeting_shared):
        self._cfg = cfg
        self._viewer = viewer
        self._cluster_palette = cluster_palette
        self._explore_ops = explore_ops
        self._precompute_embeddings = precompute_embeddings
        self._targeting_bridge = targeting_bridge
        self._targeting_shared = targeting_shared
        # Singleton registry — was a main() local; nothing outside the builder referenced it.
        self._explore_windows = []

    def open(self):
        """Explore mode (standalone full-window panel): browse the targeted
        Raman data collected for the loaded session. Mirrors Setup's analysis
        features — Selected-Cell Spectra + Two-Band Scatter — but sourced from
        the Targeting Setup session + scan. Click a measured cell (or a scatter
        point) to see its preprocessed spectrum. (Gating/grouping: future.)"""
        # --- capture-binding preamble: rebind the 8 symtable-verified main()-captures as locals so
        # the verbatim body below (and its 86 nested closures) resolve them exactly as the original
        # _open_explore_window did. All 8 are read-only here, so these locals are never shadowed. ---
        cfg = self._cfg
        viewer = self._viewer
        _cluster_palette = self._cluster_palette
        _explore_ops = self._explore_ops
        _precompute_embeddings = self._precompute_embeddings
        _targeting_bridge = self._targeting_bridge
        _targeting_shared = self._targeting_shared
        _explore_windows = self._explore_windows
        if _explore_windows:
            return _explore_windows[0]

        from qtpy.QtCore import Qt, QRectF
        from qtpy.QtWidgets import (
            QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
            QSplitter, QSizePolicy, QDoubleSpinBox, QGroupBox, QScrollArea,
            QComboBox, QLineEdit, QCheckBox,
        )
        import pyqtgraph as _pg
        import numpy as _np

        def _get_cmap(name):
            import matplotlib
            try:
                return matplotlib.colormaps[name]          # mpl ≥ 3.5
            except Exception:
                import matplotlib.cm as _cm
                return _cm.get_cmap(name)

        def _get_pg_cmap(name):
            try:
                return _pg.colormap.get(name, source='matplotlib')
            except Exception:
                try:
                    return _pg.colormap.getFromMatplotlib(name)
                except Exception:
                    return _pg.colormap.get('viridis')

        def _row(*widgets):
            w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0)
            for x in widgets:
                h.addWidget(x)
            return w

        central = QWidget()
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Horizontal)
        outer.addWidget(splitter)

        # ---- LEFT: BF + measured-cell FILLS (clickable) --------------------
        bf_plot = _pg.PlotWidget()
        bf_plot.setBackground('w')
        bf_plot.setAspectLocked(True)
        bf_plot.invertY(True)
        bf_plot.hideAxis('left'); bf_plot.hideAxis('bottom')
        bf_plot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        from qtpy.QtCore import QTimer as _QT_ex

        def _apply_explore_orient():
            """Mirror the Explore BF view to match Targeting Setup's Mirror H /
            Flip V / Rotate (stored in the shared _state) so the BF looks the same
            across windows. Baseline invertY=True (image origin top-left).

            Always re-applies (resetTransform + rotate) so the rotation is re-anchored
            on the CURRENT viewport — a genuine resize (e.g. the heatmap colorbar
            appearing) must re-anchor, or the rotation is left about the old centre and
            the image looks rotated. The shake from many settle-resize fires is handled
            NOT by skipping (which broke resize re-anchoring) but by DEBOUNCING the
            resize trigger below into a single apply."""
            _st = _targeting_bridge.state or {}
            _s = (bool(_st.get("view_flip_h")), bool(_st.get("view_flip_v")),
                  int(_st.get("view_rot") or 0) % 360)
            try:
                _vb = bf_plot.getViewBox()
                _vb.invertX(_s[0]); _vb.invertY(not _s[1])
                bf_plot.resetTransform()
                if _s[2]:
                    bf_plot.rotate(_s[2])
            except Exception:
                _logger.debug("applying brightfield view orientation failed", exc_info=True)
        try:
            from qtpy.QtWidgets import QGraphicsView as _QGV_ex
            bf_plot.setTransformationAnchor(
                _QGV_ex.ViewportAnchor.AnchorViewCenter)
        except Exception:
            _logger.debug("setting brightfield view transformation anchor failed", exc_info=True)
        # Debounce: re-apply the orientation ONCE ~30 ms after the last resize event,
        # so a settle burst coalesces into a single apply (no shake) while a real
        # resize (heatmap colorbar toggled on/off, window resize) still re-anchors the
        # rotation. Replaces the earlier skip-if-unchanged guard, which left the
        # rotation stale after a resize (the "rotates when the heatmap is on" bug).
        _ex_orient_timer = _QT_ex(); _ex_orient_timer.setSingleShot(True)
        _ex_orient_timer.setInterval(30)
        _ex_orient_timer.timeout.connect(_apply_explore_orient)
        bf_plot.getViewBox().sigResized.connect(lambda *a: _ex_orient_timer.start())
        _targeting_shared["reapply_explore_orient"] = _apply_explore_orient

        _ex_bf = _pg.ImageItem(axisOrder='row-major', autoDownsample=True)
        bf_plot.addItem(_ex_bf)
        # Measured cells are shown as FILLED footprints (RGBA built from the
        # label mask), like the Targeting Setup coverage view — not dots. Fills
        # scale naturally with zoom (they're an image). autoDownsample MUST stay
        # False: these overlays are drawn at OVERVIEW resolution and mapped onto
        # the full-res box via setRect (see _redraw_bf_fills), so pyqtgraph never
        # re-downsamples a gigapixel RGBA on every zoom frame (which is what made
        # the overlay sluggish once per-cell readouts populated the fills).
        _ex_cov = _pg.ImageItem(axisOrder='row-major', autoDownsample=False)
        _ex_cov.setZValue(5)
        bf_plot.addItem(_ex_cov)
        # Cyan MEMBRANE OUTLINE of the currently selected / gated cell(s) —
        # an RGBA overlay tracing each selected label's boundary (not a ring).
        # Also overview-resolution + setRect; autoDownsample stays False.
        _ex_sel_cov = _pg.ImageItem(axisOrder='row-major', autoDownsample=False)
        _ex_sel_cov.setZValue(8)
        bf_plot.addItem(_ex_sel_cov)
        # Blank/background target spots (orange squares), shown after an export so
        # the user can see where the cell-free background points landed.
        _ex_blanks = _pg.ScatterPlotItem(
            pen=_pg.mkPen('black', width=1), brush=_pg.mkBrush(255, 140, 0),
            size=11, symbol='s', pxMode=True)
        _ex_blanks.setZValue(9)
        bf_plot.addItem(_ex_blanks)

        # ---- COLORBAR (pyqtgraph ColorBarItem), shown only in heatmap mode --
        cbar_widget = _pg.GraphicsLayoutWidget()
        cbar_widget.setBackground('w')
        cbar_widget.setMinimumWidth(150); cbar_widget.setMaximumWidth(180)
        cbar_widget.setMaximumHeight(460)      # don't fill the whole window
        _cbar_label = "Mean Intensity in Band A (a.u.)"
        try:
            _cbar = _pg.ColorBarItem(
                values=(0.0, 1.0), colorMap=_get_pg_cmap("magma"),
                label=_cbar_label, interactive=False, width=22)
        except TypeError:
            # Older pyqtgraph uses `cmap=` instead of `colorMap=`.
            _cbar = _pg.ColorBarItem(
                values=(0.0, 1.0), cmap=_get_pg_cmap("magma"),
                label=_cbar_label, interactive=False, width=22)
        cbar_widget.addItem(_cbar)
        # Wrap with vertical spacers so the (capped-height) colorbar sits
        # centered rather than stretching the full window height.
        cbar_container = QWidget()
        _cbar_lay = QVBoxLayout(cbar_container)
        _cbar_lay.setContentsMargins(0, 0, 0, 0)
        _cbar_lay.addStretch(1)
        _cbar_lay.addWidget(cbar_widget)
        _cbar_lay.addStretch(1)
        cbar_container.setVisible(False)

        # ---- RIGHT: controls + spectra + scatter ---------------------------
        # The two plots stretch to share the available height (and shrink on a
        # short window) so the whole column fits without a scroll bar.
        right = QWidget()
        right.setMinimumWidth(480); right.setMaximumWidth(900)
        right_l = QVBoxLayout(right)

        hdr = QLabel("Explore — targeted Raman")
        hdr.setStyleSheet("font-weight: bold;")
        right_l.addWidget(hdr)
        btn_build = QPushButton("Refresh from current scan")
        right_l.addWidget(btn_build)
        lbl_status = QLabel("Load a session + Raman scan in Targeting Setup, "
                            "then click Build.")
        lbl_status.setWordWrap(True); lbl_status.setStyleSheet("color: gray;")

        # Heatmap toggle + colormap dropdown (color cells by Band A intensity).
        btn_heatmap = QPushButton("Heatmap: Band A")
        btn_heatmap.setCheckable(True)
        btn_heatmap.setToolTip("Color the cells on the BF by their Band A "
                               "intensity (a heat map), with a colorbar.")
        cmap_combo = QComboBox()
        for _cn in ("magma", "inferno", "viridis", "plasma",
                    "cividis", "turbo", "gray"):
            cmap_combo.addItem(_cn)

        def _on_heatmap_toggle(_=None):
            _heat["on"] = btn_heatmap.isChecked()
            cbar_container.setVisible(_heat["on"])
            _redraw_bf_fills()

        def _on_cmap_changed(_=None):
            _heat["name"] = cmap_combo.currentText()
            if _heat["on"]:
                _redraw_bf_fills()

        btn_heatmap.toggled.connect(_on_heatmap_toggle)
        cmap_combo.currentTextChanged.connect(_on_cmap_changed)

        _hdr_row = QWidget()
        _hdr_row_l = QHBoxLayout(_hdr_row)
        _hdr_row_l.setContentsMargins(0, 0, 0, 0)
        _hdr_row_l.addWidget(lbl_status, 1)
        _hdr_row_l.addWidget(btn_heatmap)
        _hdr_row_l.addWidget(cmap_combo)
        right_l.addWidget(_hdr_row)

        # Toggle for the spectral viewer. Default ON — it auto-opens whenever there
        # is Raman data (see _set_mode_raman); unticking collapses just the spectrum
        # plot without leaving Raman mode. Defaults open each session (state not
        # persisted).
        chk_show_spec = QCheckBox("Show spectral viewer")
        chk_show_spec.setChecked(True)
        chk_show_spec.setToolTip("Show the selected-cell Raman spectrum plot. "
                                 "Auto-opens whenever Raman data is loaded.")
        # Background-subtraction toggle + session counters, on the same row, to the
        # right of "Show spectral viewer".
        chk_subtract_bg = QCheckBox("Subtract background (blanks)")
        chk_subtract_bg.setToolTip(
            "Subtract the mean of the collected blank spectra from every cell "
            "(measured-background removal) across the whole analysis.")
        chk_subtract_bg.blockSignals(True)
        chk_subtract_bg.setChecked(
            bool((_targeting_bridge.state or {}).get("subtract_background")))
        chk_subtract_bg.blockSignals(False)
        lbl_counts = QLabel(""); lbl_counts.setStyleSheet("color:#555;")

        def _update_counts():
            """Live 'Cells imaged: N · Cell spectra: M' from the band results (blanks
            excluded from the spectra count, per the design)."""
            st = _targeting_bridge.state or {}
            _br = st.get("band_results")
            if _br is None:
                lbl_counts.setText(""); return
            _nc = int(_np.asarray(getattr(_br, "cell_ids", [])).size)
            _ps = getattr(_br, "point_spectra", None) or {}
            _ns = sum(len(_subs) for (_k, _cid), _subs in _ps.items() if _k == "cell")
            lbl_counts.setText(f"Cells imaged: {_nc} · Cell spectra: {_ns}")

        def _on_subtract_bg(_checked):
            st = _targeting_bridge.state or {}
            if _checked:
                import background as _bgm
                _br = st.get("band_results")
                _mb = (_bgm.mean_blank_spectrum(getattr(_br, "point_spectra", None))
                       if _br is not None else None)
                if _mb is None:                    # nothing to subtract → revert + tell
                    chk_subtract_bg.blockSignals(True)
                    chk_subtract_bg.setChecked(False)
                    chk_subtract_bg.blockSignals(False)
                    lbl_status.setText("No blanks collected yet — acquire blank points "
                                       "to enable background subtraction.")
                    lbl_status.setStyleSheet("color:#b00;")
                    return
            st["subtract_background"] = bool(_checked)
            _build_from_band_results()             # rebuild so all analysis reflects it
        chk_subtract_bg.toggled.connect(_on_subtract_bg)

        from qtpy.QtWidgets import QHBoxLayout as _QHB_sv, QWidget as _QW_sv
        _sv_row = _QW_sv(); _sv_l = _QHB_sv(_sv_row)
        _sv_l.setContentsMargins(0, 0, 0, 0)
        _sv_l.addWidget(chk_show_spec); _sv_l.addWidget(chk_subtract_bg)
        _sv_l.addStretch(1); _sv_l.addWidget(lbl_counts)
        right_l.addWidget(_sv_row)
        _update_counts()
        spec_lbl = QLabel("Selected-Cell Spectra")
        right_l.addWidget(spec_lbl)
        spec_plot = _pg.PlotWidget()
        spec_plot.setBackground('w')
        spec_plot.showGrid(x=True, y=True, alpha=0.3)
        spec_plot.setLabel('bottom', "Raman Shift (rel. cm⁻¹)")
        spec_plot.setLabel('left', "Intensity (L2-Norm a.u.)")
        spec_plot.setMinimumHeight(130)        # can shrink; stretches to fit
        # Lock the spectrum view: no mouse pan/zoom (the band windows below are
        # still draggable — they're separate items with their own handling).
        spec_plot.getViewBox().setMouseEnabled(x=False, y=False)
        spec_plot.getViewBox().setMenuEnabled(False)
        _spec_curve = spec_plot.plot([], [], pen=_pg.mkPen((30, 30, 30), width=2))
        _spec_curve.setZValue(10)         # per-cell mean stays on top of the overlay
        _pt_curves = []                   # per-point overlay pool (banded data only)

        def _clear_pt_overlay():
            """Remove the per-point overlay curves from spec_plot. Called wherever
            the spectrum is blanked so the faint traces never linger after a rebuild
            / gate / axis change (they otherwise self-heal only on the next click)."""
            for _cv in _pt_curves:
                spec_plot.removeItem(_cv)
            _pt_curves.clear()
        _regA = _pg.LinearRegionItem(brush=(255, 165, 0, 45), movable=True)
        _regB = _pg.LinearRegionItem(brush=(90, 150, 255, 45), movable=True)
        _regA.setZValue(-5); _regB.setZValue(-5)
        spec_plot.addItem(_regA); spec_plot.addItem(_regB)
        right_l.addWidget(spec_plot, 2)        # stretch: shares height

        def _on_toggle_spec_viewer(_checked):
            # Only meaningful in Raman mode (in cells mode the label/plot and this
            # checkbox are hidden anyway). Collapse/expand just the spectrum viewer.
            spec_lbl.setVisible(bool(_checked))
            spec_plot.setVisible(bool(_checked))
        chk_show_spec.toggled.connect(_on_toggle_spec_viewer)

        sA_c = QDoubleSpinBox(); sA_c.setRange(0, 5000); sA_c.setDecimals(0); sA_c.setValue(1440)
        sA_w = QDoubleSpinBox(); sA_w.setRange(1, 1000); sA_w.setDecimals(0); sA_w.setValue(50)
        sB_c = QDoubleSpinBox(); sB_c.setRange(0, 5000); sB_c.setDecimals(0); sB_c.setValue(2900)
        sB_w = QDoubleSpinBox(); sB_w.setRange(1, 1000); sB_w.setDecimals(0); sB_w.setValue(50)
        bands_box = QGroupBox("Bands (cm⁻¹)")
        bands_l = QVBoxLayout(bands_box)
        bands_l.addWidget(_row(QLabel("Band A:  center"), sA_c, QLabel("±"), sA_w))
        bands_l.addWidget(_row(QLabel("Band B:  center"), sB_c, QLabel("±"), sB_w))
        right_l.addWidget(bands_box)

        scat_lbl = QLabel("Two-Band Scatter")
        right_l.addWidget(scat_lbl)
        scat_plot = _pg.PlotWidget()
        scat_plot.setBackground('w')
        scat_plot.showGrid(x=True, y=True, alpha=0.3)
        # Disable pyqtgraph's default right-click menu (View All / Export / …) —
        # it was overlapping our axis-metric menu and garbling its text. Pan/zoom
        # still works; our axis menu is shown from the scene-click handler.
        scat_plot.getPlotItem().setMenuEnabled(False)
        scat_plot.setMinimumHeight(170)        # can shrink; stretches to fit
        scat_plot.setLabel('bottom', "Mean Intensity in Band A")
        scat_plot.setLabel('left', "Mean Intensity in Band B")
        _scat = _pg.ScatterPlotItem(
            size=8, pxMode=True, pen=_pg.mkPen((60, 60, 60), width=0.5),
            brush=_pg.mkBrush(90, 90, 90, 170), antialias=False)
        # antialias=False on the ~2000-point cloud: the small dots look the same but
        # the per-frame paint is cheaper, so pan/zoom stays smooth at 2k cells (line
        # plots keep the global antialias=True). See _point_brushes for the bigger win.
        scat_plot.addItem(_scat)
        _hist = _pg.BarGraphItem(x=[], height=[], width=0)   # vertical: count on Y
        scat_plot.addItem(_hist)
        # Horizontal bars for x = Cell Count (count on X, metric kept on Y). A
        # SEPARATE item because BarGraphItem is finicky switching orientation via
        # setOpts; we just toggle which one is visible (mirrors the napari-canvas
        # scatter's bars_v / bars_h pair).
        _hist_h = _pg.BarGraphItem(x0=[], x1=[], y=[], height=0)
        scat_plot.addItem(_hist_h)
        _hist.setVisible(False); _hist_h.setVisible(False)
        # Remembers how to fit the view for the current plot: which axis holds the
        # cell count and how tall the tallest bar is, so a Cell Count histogram
        # scales the count axis to the data instead of over-scaling (2.4k cells
        # shouldn't sit at the bottom of a 20k-tall axis). count_axis None → normal
        # scatter (generic autoRange). Populated by _recompute_scatter.
        _hist_fit = {"count_axis": None, "count_hi": 1.0, "m_lo": 0.0, "m_hi": 1.0}
        # Top layer: the selected / gated point(s), drawn above all others so a
        # selected cell's dot is never hidden behind the cloud.
        _scat_top = _pg.ScatterPlotItem(
            size=11, pxMode=True, pen=_pg.mkPen('black', width=0.5),
            brush=_pg.mkBrush(255, 0, 0, 255))
        _scat_top.setZValue(20)
        scat_plot.addItem(_scat_top)
        # Sliding FL threshold gate (cell mode): a draggable horizontal line that
        # splits cells into negative (≤ line) / positive (> line) by the Y value.
        _thr_line = _pg.InfiniteLine(
            angle=0, movable=True, pen=_pg.mkPen('orange', width=2),
            hoverPen=_pg.mkPen('red', width=3))
        _thr_line.setZValue(30)
        _thr_line.setVisible(False)
        scat_plot.addItem(_thr_line)
        right_l.addWidget(scat_plot, 3)        # stretch: scatter gets more height
        chk_log_fl = QCheckBox("Log fluorescence axis")
        chk_log_fl.setToolTip(
            "Show the fluorescence axis on a LOG scale (like flow cytometry), so a "
            "dim live population with a bright dead tail reads more clearly. "
            "Display + gate-line only — the underlying values are unchanged.")
        right_l.addWidget(chk_log_fl)

        def _fl_log_x():
            return chk_log_fl.isChecked() and _axis_state["x"] == "fluor"

        def _fl_log_y():
            return chk_log_fl.isChecked() and _axis_state["y"] == "fluor"

        # Gating + grouping (NovoCyte-style polygon gate on the scatter).
        btn_gate = QPushButton("Polygon Gate")
        btn_clear_gate = QPushButton("Clear Gate")
        from qtpy.QtWidgets import QLineEdit as _QLineEdit_g
        grp_name_edit = _QLineEdit_g(); grp_name_edit.setPlaceholderText("group name e.g. live")
        btn_name_group = QPushButton("Name this group")
        btn_reset_grp = QPushButton("Reset Groups")
        btn_clear_sel = QPushButton("Clear Selection")
        row_gate = _row(btn_gate, btn_clear_gate)
        row_grp = _row(grp_name_edit, btn_name_group)
        row_grp2 = _row(btn_reset_grp, btn_clear_sel)
        right_l.addWidget(row_gate)
        right_l.addWidget(row_grp)
        right_l.addWidget(row_grp2)

        # ---- FL gate (cell mode): slide the threshold to split neg / pos -----
        fl_box = QGroupBox("Fluorescence gate")
        fl_box_l = QVBoxLayout(fl_box)
        fl_combo = QComboBox()
        fl_box_l.addWidget(_row(QLabel("Channel:"), fl_combo))
        from qtpy.QtGui import QIntValidator as _QIntVal

        def _mk_limit(tip):
            # A QLineEdit (not a spinbox) so it can be genuinely EMPTY by default —
            # empty = no cap, shown as a faint "all" placeholder. (A QSpinBox can't
            # render blank; the stage-coordinate boxes use QLineEdit for the same
            # reason.)
            le = QLineEdit(); le.setMaximumWidth(56)
            le.setValidator(_QIntVal(0, 1000000, le))
            le.setPlaceholderText("all"); le.setToolTip(tip)
            return le

        def _limit_val(w):
            t = w.text().strip()
            try:
                return int(t) if t else 0            # empty → 0 → no cap
            except ValueError:
                return 0

        def _set_limit(w, n):
            try:
                n = int(n or 0)
            except (TypeError, ValueError):
                n = 0
            w.blockSignals(True)
            w.setText(str(n) if n > 0 else "")       # 0 → blank
            w.blockSignals(False)

        def _gate_row(lbl, name_w, excl_w, tgt_w, limit_w):
            w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(QLabel(lbl)); h.addWidget(name_w)
            h.addWidget(excl_w); h.addWidget(tgt_w)
            h.addWidget(QLabel("max")); h.addWidget(limit_w)
            h.addStretch(1)                          # trailing slack: widgets stay
            return w                                 # left-packed, never clip right
        neg_name_w = QLineEdit("negative"); neg_name_w.setMaximumWidth(84)
        neg_excl_w = QCheckBox("exclude"); neg_tgt_w = QCheckBox("target")
        neg_limit_w = _mk_limit("Max cells to export from this gate (blank = all). "
                                "Ranked by fluorescence — this gate keeps its "
                                "LOWEST-FL cells (the most confident negatives).")
        pos_name_w = QLineEdit("positive"); pos_name_w.setMaximumWidth(84)
        pos_excl_w = QCheckBox("exclude"); pos_tgt_w = QCheckBox("target")
        pos_tgt_w.setChecked(True)
        pos_limit_w = _mk_limit("Max cells to export from this gate (blank = all). "
                                "Ranked by fluorescence — this gate keeps its "
                                "HIGHEST-FL cells (the strongest positives).")
        fl_box_l.addWidget(_gate_row("≤ line:", neg_name_w, neg_excl_w,
                                     neg_tgt_w, neg_limit_w))
        fl_box_l.addWidget(_gate_row("> line:", pos_name_w, pos_excl_w,
                                     pos_tgt_w, pos_limit_w))
        chk_combine = QCheckBox("Combine gates into one file (labeled)")
        chk_combine.setToolTip(
            "Write BOTH targeted gates into a SINGLE WITec point list — each point "
            "name-prefixed by its group (e.g. ch0_positive_cell42) so you can "
            "capture and label both populations in one run. Off = one file per "
            "group.")
        chk_combine.setChecked(True)   # default: one combined, labeled file
        fl_box_l.addWidget(chk_combine)
        fl_count_lbl = QLabel("—")
        fl_box_l.addWidget(fl_count_lbl)
        lbl_export = QLabel("")
        lbl_export.setWordWrap(True)
        lbl_export.setStyleSheet("color: #555;")
        fl_box_l.addWidget(lbl_export)
        btn_export = QPushButton("Export WITec targets…")
        btn_export.setToolTip(
            "Write a WITec point list for the group(s) marked 'target', using the "
            "corner + stage calibration from Targeting Setup. Set a per-gate 'max' "
            "to export only the top-N by fluorescence; tick 'Combine' to put both "
            "gates in one labeled file.")
        fl_box_l.addWidget(btn_export)
        fl_box.setVisible(False)
        right_l.addWidget(fl_box)

        splitter.addWidget(bf_plot)
        splitter.addWidget(cbar_container)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([1300, 120, 820])

        # Click a filled cell on the BF to select it — hit-test the label mask
        # under the cursor (there are no dots to click anymore).
        def _on_bf_click(ev):
            if art["ids"] is None:
                return
            labels = (_targeting_bridge.state or {}).get("labels")
            if labels is None:
                return
            p = bf_plot.getViewBox().mapSceneToView(ev.scenePos())
            x = int(round(p.x())); y = int(round(p.y()))
            H, W = labels.shape[0], labels.shape[1]
            if 0 <= y < H and 0 <= x < W:
                cid = int(labels[y, x])
                if cid > 0 and cid in {int(c) for c in art["ids"]}:
                    _select_cell(cid)
            ev.accept()
        bf_plot.scene().sigMouseClicked.connect(_on_bf_click)

        # ---- data + interactions -------------------------------------------
        # The live analysis state (roadmap E17 Phase 4): a RamanDataset that behaves like the legacy
        # `art` dict for every art[...] / .get / truthiness access, but routes the 12 keys onto typed
        # fields. Created ONCE and published by identity (get_art + the Results ctx capture this same
        # object), so it is never reassigned. Its fresh state reads exactly like the old 9-key
        # skeleton for consumers (skeleton keys None; area_label/fl/fl_cid default via .get).
        import raman_dataset as _rds
        art = _rds.RamanDataset()

        def _parse_scan(path):
            # REMOVE-LATER(2026-07-05, pilot area-scan pipeline superseded by banded
            # multi-point results → analysis_ingest): parses a whole-region WITec
            # area scan. unwire: readers are _build() (scan branch) and
            # _apply_scan_from_path/scan_path load; band results now take precedence
            # in _maybe_autobuild. Safe to remove once no session reanalyses the
            # pilot scan — delete _parse_scan, _build()'s scan branch, the scan_path
            # load action, and the scan_path session save/restore.
            """Return (ids, wavenumbers_cm⁻¹, spectra[N,n_wn]) from a WITec
            spectra export. Detects the X-axis unit (nm vs rel. 1/cm) and
            converts nm → Raman shift using the 532 nm laser."""
            import pandas as _pd, re as _re
            with open(path) as f:
                _ = f.readline()                       # names row
                units = f.readline().rstrip("\n").split(",")
            x_unit = (units[0].strip().lower() if units else "")
            df = _pd.read_csv(path, skiprows=[1])      # drop the units row
            x = df.iloc[:, 0].to_numpy(dtype=float)
            ids, rows = [], []
            for c in df.columns[1:]:
                m = _re.search(r"cell[_]?0*(\d+)", str(c))
                if not m:
                    continue
                ids.append(int(m.group(1)))
                rows.append(df[c].to_numpy(dtype=float))
            spectra = _np.asarray(rows, dtype=float)
            ids = _np.asarray(ids, dtype=int)
            if "nm" in x_unit:
                laser = 532.0
                try:
                    laser = float((cfg.get("maps") or [{}])[0].get("laser_nm", 532))
                except Exception:
                    _logger.debug("parsing laser wavelength from config; kept 532 nm default", exc_info=True)
                wn = 1e7 * (1.0 / laser - 1.0 / x)
            else:
                wn = x
            if wn.size > 1 and wn[0] > wn[-1]:         # ensure ascending axis
                order = _np.argsort(wn)
                wn = wn[order]; spectra = spectra[:, order]
            return ids, wn, spectra

        def _band_means():
            if art["spectra"] is None or art["spectra"].size == 0:
                return None, None
            wn, sp = art["wn"], art["spectra"]
            mA = (wn >= sA_c.value() - sA_w.value()) & (wn <= sA_c.value() + sA_w.value())
            mB = (wn >= sB_c.value() - sB_w.value()) & (wn <= sB_c.value() + sB_w.value())
            a = sp[:, mA].mean(axis=1) if mA.any() else _np.zeros(sp.shape[0])
            b = sp[:, mB].mean(axis=1) if mB.any() else _np.zeros(sp.shape[0])
            return a, b

        # Two-way sync between the spin boxes and the DRAGGABLE spectral band
        # windows; the re-entrancy guard prevents feedback loops.
        _sync = {"on": False}
        _sel = {"cid": None}
        _groups = {}                 # cid -> user-typed group name (e.g. "live")
        _gated = set()               # cids currently inside the polygon gate
        _gate = {"mode": "idle", "roi": None, "verts": [], "line": None, "dots": None}

        def _group_color(name):
            """Stable RGB for a group NAME, shared by the scatter points and the
            BF fills so the two views always agree. Colors are assigned by the
            name's rank among the currently-defined group names (sorted), cycling
            through the cluster palette so an unlimited number of named groups
            each get a distinct color."""
            names = sorted(set(_groups.values()))
            try:
                idx = names.index(name)
            except ValueError:
                idx = len(names)
            r, g, b, _a = _cluster_palette[idx % len(_cluster_palette)]
            return (int(r), int(g), int(b))
        _axis_state = {"x": "band_a", "y": "band_b"}
        # Which Explore view we're in ("raman" / "cells" / None). A Raman *refresh*
        # (more spectra loaded) must keep the user's chosen scatter axis instead of
        # snapping back to the two-band default — only a fresh entry INTO Raman mode
        # (from cells / first load) applies that default. See _set_mode_raman.
        _view_mode = {"mode": None}
        _heat = {"on": False, "name": "magma", "vmin": 0.0, "vmax": 1.0}

        # Reuse ONE QBrush object per distinct color across refreshes. Building a fresh
        # mkBrush for each of ~2000 cells cost ~6.7 ms of pure Python PER refresh (measured)
        # — dwarfing the ~3.5 ms repaint — so every threshold-line drag / gate / selection
        # rebuilt 2000 brushes each pixel and felt laggy. Cached lookup is ~0.08 ms, and
        # pyqtgraph's symbol atlas dedupes on the few shared brushes. Colors are stable
        # (base grey/green, per-group colors, red = selected), so the cache stays tiny.
        _brush_cache = {}
        def _brush(rgba):
            b = _brush_cache.get(rgba)
            if b is None:
                b = _pg.mkBrush(*rgba); _brush_cache[rgba] = b
            return b

        def _point_brushes(scatter):
            base = (90, 90, 90, 170) if scatter else (0, 180, 0, 170)
            sel = _gated if _gated else (
                {int(_sel["cid"])} if _sel["cid"] is not None else set())
            out = []
            for cid in art["ids"]:
                ci = int(cid)
                if ci in sel:
                    out.append(_brush((255, 0, 0, 255)))          # selected → red
                else:
                    g = _groups.get(ci)
                    if g:
                        r, gg, bb = _group_color(g)
                        out.append(_brush((int(r), int(gg), int(bb), 220)))
                    else:
                        out.append(_brush(base))
            return out

        def _update_colorbar():
            """Update the ColorBarItem's colormap + value range."""
            cm = _get_pg_cmap(_heat["name"])
            try:
                _cbar.setColorMap(cm)
            except Exception:
                try:
                    _cbar.setCmap(cm)        # older pyqtgraph
                except Exception:
                    _logger.debug("colorbar colormap update failed on older pyqtgraph fallback", exc_info=True)
            try:
                _cbar.setLevels((float(_heat["vmin"]), float(_heat["vmax"])))
            except Exception as _exc:
                _logger.debug(f"[Explore] colorbar level update failed: {_exc}")

        def _redraw_bf_fills():
            """Fill each measured cell's footprint on the BF. Default: green;
            each named group gets a distinct color from the cluster palette
            (shared with the scatter via _group_color). Heatmap mode: color by
            Band A intensity through the selected colormap, with a colorbar."""
            labels = (_targeting_bridge.state or {}).get("labels")
            if labels is None or art["ids"] is None or art["ids"].size == 0:
                return
            maxL = int(labels.max())
            # Draw the fills at OVERVIEW resolution and map onto the full-res box
            # (same ds the BF overview uses), so zooming never re-downsamples a
            # gigapixel RGBA. Striding the label mask BEFORE the LUT lookup keeps
            # every allocation overview-sized instead of full-resolution.
            from qtpy.QtCore import QRectF as _QRectF
            H, W = int(labels.shape[0]), int(labels.shape[1])
            ds = max(1, int(_np.ceil(max(H, W) / 5000.0)))
            lab = labels[::ds, ::ds] if ds > 1 else labels

            if _heat["on"]:
                a, _ = _band_means()
                lut = _np.zeros((maxL + 1, 4), dtype=_np.uint8)
                if a is not None and a.size:
                    finite = a[_np.isfinite(a)]
                    # Ground the scale at 0 — negative means (baseline/L2 noise)
                    # aren't meaningful, so they map to the bottom color.
                    vmin = 0.0
                    vmax = float(finite.max()) if finite.size else 1.0
                    if vmax <= vmin:
                        vmax = vmin + 1.0
                    _heat["vmin"], _heat["vmax"] = vmin, vmax
                    cmap = _get_cmap(_heat["name"])
                    for cid, v in zip(art["ids"], a):
                        ci = int(cid)
                        if 0 < ci <= maxL and _np.isfinite(v):
                            t = (v - vmin) / (vmax - vmin)
                            r, g, b, _al = cmap(float(_np.clip(t, 0.0, 1.0)))
                            lut[ci] = (int(r * 255), int(g * 255), int(b * 255), 190)
                _ex_cov.setImage(lut[lab])
                _ex_cov.setRect(_QRectF(0.0, 0.0, float(W), float(H)))
                _update_colorbar()
                return

            # Per-cell RGBA LUT: background transparent, measured cells green,
            # and each named group its own palette color (shared with the scatter
            # via _group_color) so an unlimited number of groups render distinctly.
            lut = _np.zeros((maxL + 1, 4), dtype=_np.uint8)
            for cid in art["ids"]:
                ci = int(cid)
                if 0 < ci <= maxL:
                    lut[ci] = (0, 110, 0, 150)          # measured — darker green
            for cid, g in _groups.items():
                ci = int(cid)
                if 0 < ci <= maxL:
                    r, gg, bb = _group_color(g)
                    lut[ci] = (r, gg, bb, 160)          # named group color
            # Cell mode (no Raman): color the FL-gate split — positives (gated) red,
            # the rest stay green — so the BF overlay tracks the threshold line.
            if art.get("spectra") is None:
                for ci in _gated:
                    ci = int(ci)
                    if 0 < ci <= maxL:
                        lut[ci] = (180, 30, 30, 160)    # positive → red
            lut[0] = (0, 0, 0, 0)                        # background transparent
            _ex_cov.setImage(lut[lab])
            _ex_cov.setRect(_QRectF(0.0, 0.0, float(W), float(H)))

        def _set_selection_outline(ids):
            """Trace the membrane (label boundary) of the given cells over the
            BF; clears the overlay when nothing is selected. Built at OVERVIEW
            resolution and mapped onto the full-res box (like the fills) so a
            selection never forces a full-res re-downsample on every zoom."""
            labels = (_targeting_bridge.state or {}).get("labels")
            if labels is None or not ids:
                _ex_sel_cov.clear(); return
            from scipy import ndimage as _ndi
            from qtpy.QtCore import QRectF as _QRectF
            H, W = int(labels.shape[0]), int(labels.shape[1])
            ds = max(1, int(_np.ceil(max(H, W) / 5000.0)))
            lab = labels[::ds, ::ds] if ds > 1 else labels
            sel = _np.isin(lab, [int(i) for i in ids])
            if not sel.any():
                _ex_sel_cov.clear(); return
            # Dilate/erode on the SMALL (overview) mask. One overview pixel spans
            # `ds` full-res px, so a couple of iterations already give a bold
            # outward halo; the outward bias keeps a thin membrane visible after
            # striding, without hiding the cell interior.
            border = (_ndi.binary_dilation(sel, iterations=2)
                      & ~_ndi.binary_erosion(sel, iterations=1))
            rgba = _np.zeros(sel.shape + (4,), dtype=_np.uint8)
            rgba[border] = (255, 0, 0, 255)        # red selection outline
            _ex_sel_cov.setImage(rgba)
            _ex_sel_cov.setRect(_QRectF(0.0, 0.0, float(W), float(H)))

        def _apply_spins_to_regions():
            _sync["on"] = True
            _regA.setRegion((sA_c.value() - sA_w.value(), sA_c.value() + sA_w.value()))
            _regB.setRegion((sB_c.value() - sB_w.value(), sB_c.value() + sB_w.value()))
            _sync["on"] = False

        # ---- selectable scatter axes ---------------------------------------
        _AXIS_MENU = [
            ("band_a", "Raman Band A"),
            ("band_b", "Raman Band B"),
            ("cell_area", "Cell Area"),
            ("cell_count", "Cell Count"),
            ("fluor", "Fluorescence Intensity"),
        ]

        def _axis_values(key):
            """(axis_label, per-cell value array) for an axis metric. None
            values mean 'not a scatter quantity' (Cell Count → histogram;
            Fluorescence → not implemented yet)."""
            a, b = _band_means()
            if key == "band_a":
                return (f"Mean Intensity in Band A: {int(sA_c.value())} "
                        f"± {int(sA_w.value())} cm⁻¹", a)
            if key == "band_b":
                return (f"Mean Intensity in Band B: {int(sB_c.value())} "
                        f"± {int(sB_w.value())} cm⁻¹", b)
            if key == "cell_area":
                return (art.get("area_label", "Cell Area"), art.get("area"))
            if key == "fluor":
                fl = art.get("fl") or {}
                ch = _current_fl_channel()
                if ch and ch in fl:
                    return (f"Fluorescence: {ch}", fl[ch])
                return ("Fluorescence Intensity", None)
            if key == "cell_count":
                return ("Cell Count", None)
            return (key, None)

        def _fit_view_to_axes():
            """Refit the scatter view for the current axes (one-shot). A Cell Count
            histogram scales its COUNT axis tightly to the tallest bar (a little
            headroom) so e.g. 2.4k cells don't sit at the bottom of a 20k-tall
            axis; its metric axis is fit to the histogram's data span. A normal
            scatter (no count axis) uses pyqtgraph's generic autoRange. Explicit
            ranges are used for the histogram because generic autoRange can be
            polluted by a leftover threshold line sitting at a large FL value."""
            # In log-FL mode the metric axis is logarithmic, so the explicit
            # linear ranges below don't apply — let pyqtgraph fit both axes.
            if chk_log_fl.isChecked() and (
                    _axis_state["x"] == "fluor" or _axis_state["y"] == "fluor"):
                try:
                    scat_plot.getViewBox().autoRange()
                except Exception:
                    _logger.debug("auto-ranging the scatter view in log-fl mode failed", exc_info=True)
                return
            try:
                ca = _hist_fit.get("count_axis")
                if ca == "y":
                    scat_plot.setXRange(_hist_fit["m_lo"], _hist_fit["m_hi"], padding=0.03)
                    scat_plot.setYRange(0.0, _hist_fit["count_hi"], padding=0.0)
                elif ca == "x":
                    scat_plot.setXRange(0.0, _hist_fit["count_hi"], padding=0.0)
                    scat_plot.setYRange(_hist_fit["m_lo"], _hist_fit["m_hi"], padding=0.03)
                else:
                    scat_plot.getViewBox().autoRange()
            except Exception:
                _logger.debug("fitting scatter/histogram axis ranges failed", exc_info=True)

        def _set_axis(which, key):
            _axis_state[which] = key
            # Axis units changed → an existing gate / selection no longer maps.
            _clear_gate(); _gated.clear(); _sel["cid"] = None
            _set_selection_outline(set()); _spec_curve.setData([], []); _clear_pt_overlay()
            _recompute_scatter()
            # Update the threshold gate FIRST so a leftover line (from the previous
            # axes, e.g. still sitting at a large FL value) can't pollute the view
            # fit below. The line only applies when Y is fluorescence.
            if _axis_state["y"] == "fluor" and art.get("fl"):
                _position_threshold()
            else:
                _thr_line.setVisible(False)
            # Then refit: the metric / orientation changed, so the previous view
            # range no longer fits (a scatter's large area range vs a histogram's
            # small count range). One-shot so it won't fight later threshold drags.
            _fit_view_to_axes()

        def _show_axis_menu(which):
            from qtpy.QtWidgets import QMenu
            from qtpy.QtGui import QCursor
            menu = QMenu()
            # Force an OPAQUE background; the default themed menu is slightly
            # translucent, so the rotated axis label behind it bled through the
            # top items and garbled their text.
            menu.setStyleSheet(
                "QMenu { background-color: #3c3c3c; color: #f0f0f0;"
                " border: 1px solid #6a6a6a; }"
                "QMenu::item { padding: 4px 22px; }"
                "QMenu::item:selected { background-color: #5a5a5a; }")
            for key, label in _AXIS_MENU:
                act = menu.addAction(label)
                act.triggered.connect(
                    lambda _checked=False, k=key, w=which: _set_axis(w, k))
            menu.exec_(QCursor.pos())

        def _recompute_scatter():
            xk, yk = _axis_state["x"], _axis_state["y"]
            xl, xv = _axis_values(xk)
            yl, yv = _axis_values(yk)
            x_count = (xk == "cell_count")
            y_count = (yk == "cell_count")
            # Log-scale the fluorescence axis when requested (flow-cytometry view).
            # Also disable the SI prefix on a logged axis — a log axis + autoSIPrefix
            # renders nonsense like "x1e+27".
            _lx, _ly = _fl_log_x(), _fl_log_y()
            scat_plot.setLogMode(x=_lx, y=_ly)
            scat_plot.getAxis('bottom').enableAutoSIPrefix(not _lx)
            scat_plot.getAxis('left').enableAutoSIPrefix(not _ly)

            if x_count and y_count:                     # degenerate
                _scat.setData([], []); _scat_top.setData([], [])
                _hist.setVisible(False); _hist_h.setVisible(False)
                _hist_fit["count_axis"] = None
                scat_plot.setLabel('bottom', "Cell Count")
                scat_plot.setLabel('left', "Cell Count")
                return

            if x_count or y_count:                      # histogram of the metric
                metric_label, vals = (yl, yv) if x_count else (xl, xv)
                _scat.setData([], []); _scat_top.setData([], [])
                v = vals[_np.isfinite(vals)] if vals is not None else _np.array([])
                metric_is_x = y_count                   # vertical hist → metric on X
                mlog = _fl_log_x() if metric_is_x else _fl_log_y()
                counts = centers = None
                m_lo, m_hi, cnt_hi, span = 0.0, 1.0, 1.0, 1.0
                if v.size:
                    if mlog:            # bin in LOG10 space: the bar item doesn't
                                        # self-log, so we work in log10 units and let
                                        # setLogMode just relabel the axis as 10^x.
                        vp = v[v > 0]
                        if vp.size:
                            lo = float(_np.log10(vp.min()))
                            hi = max(float(_np.log10(vp.max())), lo + 1e-3)
                            edges = _np.linspace(lo, hi, 21)
                            counts, edges = _np.histogram(_np.log10(vp), bins=edges)
                    else:
                        counts, edges = _np.histogram(v, bins=20)
                    if counts is not None and counts.size:
                        centers = (edges[:-1] + edges[1:]) / 2.0
                        span = float(edges[1] - edges[0]) * 0.9
                        m_lo, m_hi = float(edges[0]), float(edges[-1])
                        cmax = float(counts.max())
                        cnt_hi = cmax * 1.08 if cmax > 0 else 1.0   # headroom
                _brush = _pg.mkBrush(90, 90, 90, 200)
                if metric_is_x:
                    # VERTICAL bars: metric on X, count on Y (height).
                    if counts is not None:
                        _hist.setOpts(x=centers, height=counts.astype(float),
                                      width=span, brush=_brush)
                    else:
                        _hist.setOpts(x=[], height=[], width=0)
                    _hist.setVisible(True); _hist_h.setVisible(False)
                    _hist_fit.update(count_axis="y", count_hi=cnt_hi,
                                     m_lo=m_lo, m_hi=m_hi)
                    scat_plot.setLabel('bottom', metric_label)
                    scat_plot.setLabel('left', "Cell Count")
                else:
                    # HORIZONTAL bars: metric on Y, count on X. Metric stays on Y so
                    # the horizontal gate line still splits it.
                    if counts is not None:
                        _hist_h.setOpts(x0=_np.zeros_like(counts, dtype=float),
                                        x1=counts.astype(float), y=centers,
                                        height=span, brush=_brush)
                    else:
                        _hist_h.setOpts(x0=[], x1=[], y=[], height=0)
                    _hist.setVisible(False); _hist_h.setVisible(True)
                    _hist_fit.update(count_axis="x", count_hi=cnt_hi,
                                     m_lo=m_lo, m_hi=m_hi)
                    scat_plot.setLabel('bottom', "Cell Count")
                    scat_plot.setLabel('left', metric_label)
                return

            # normal scatter
            _hist.setVisible(False); _hist_h.setVisible(False)
            _hist_fit["count_axis"] = None
            scat_plot.setLabel('bottom', xl)
            scat_plot.setLabel('left', yl)
            if xv is None or yv is None:
                _scat.setData([], []); _scat_top.setData([], [])
                return
            # A ScatterPlotItem does NOT self-log, so on a log axis we log10 the
            # data ourselves (setLogMode only relabels the axis as 10^x).
            # Non-positive values → NaN (skipped for BOTH drawing and range) while
            # keeping length/alignment with ids + brushes.
            def _axlog(a):
                arr = _np.asarray(a, dtype=float)
                out = _np.full(arr.shape, _np.nan)
                p = arr > 0
                out[p] = _np.log10(arr[p])
                return out
            xs_ = _axlog(xv) if _lx else xv
            ys_ = _axlog(yv) if _ly else yv
            _scat.setData(xs_, ys_, data=list(art["ids"]), brush=_point_brushes(True))
            # Draw the selected / gated point(s) again on the TOP layer so they
            # are never hidden behind other dots.
            sel = _gated if _gated else (
                {int(_sel["cid"])} if _sel["cid"] is not None else set())
            if sel:
                m = _np.array([int(c) in sel for c in art["ids"]])
                _scat_top.setData(_np.asarray(xs_)[m], _np.asarray(ys_)[m])
            else:
                _scat_top.setData([], [])

        def _on_spin_changed(_=None):
            if _sync["on"]:
                return
            _apply_spins_to_regions()
            _recompute_scatter()
            if _heat["on"]:
                _redraw_bf_fills()       # Band A changed → recolor the heatmap

        # Coalesce band-region drags. A scatter setData on EVERY drag pixel — plus the
        # gigapixel BF-fill redraw when the heatmap is on — combined with a GC pass
        # segfaulted pyqtgraph's ScatterPlotItem (access violation → app abort; see
        # logs/crash.log 2026-07-05). So the drag only updates the spins live +
        # debounces a light scatter recompute; the heavy recompute + BF fills run once
        # on release (sigRegionChangeFinished). Mirrors the scatter-gate throttle.
        from qtpy.QtCore import QTimer as _QT_band
        _band_timer = _QT_band(); _band_timer.setSingleShot(True)
        _band_timer.setInterval(40)
        _band_timer.timeout.connect(_recompute_scatter)

        def _region_to_spins(region, c_spin, w_spin):
            if _sync["on"]:
                return
            lo, hi = region.getRegion()
            _sync["on"] = True
            c_spin.setValue(round(0.5 * (lo + hi)))
            w_spin.setValue(round(max(1.0, 0.5 * abs(hi - lo))))
            _sync["on"] = False
            _band_timer.start()          # debounced light recompute (no BF fills)

        def _region_finished(*_a):
            _band_timer.stop()
            _recompute_scatter()
            if _heat["on"]:
                _redraw_bf_fills()       # heavy gigapixel redraw only on release

        _regA.sigRegionChanged.connect(lambda: _region_to_spins(_regA, sA_c, sA_w))
        _regB.sigRegionChanged.connect(lambda: _region_to_spins(_regB, sB_c, sB_w))
        _regA.sigRegionChangeFinished.connect(_region_finished)
        _regB.sigRegionChangeFinished.connect(_region_finished)

        def _select_cell(cid):
            if art["ids"] is None:
                return
            idx = _np.where(art["ids"] == cid)[0]
            if idx.size == 0:
                return
            i = int(idx[0])
            _gated.clear()                 # single-click selection overrides a gate
            _sel["cid"] = int(cid)
            _clear_pt_overlay()            # clear any previous per-point overlay
            if art.get("spectra") is not None:
                _spec_curve.setData(art["wn"], art["spectra"][i])
                # Overlay this cell's individual point spectra (banded data only):
                # faint coloured curves behind the bold per-cell mean, so within-cell
                # heterogeneity is visible at a glance.
                _ps = (art.get("point_spectra") or {}).get(int(cid))
                if _ps and art.get("wn") is not None:
                    _pal = [(31, 119, 180), (255, 127, 14), (44, 160, 44),
                            (214, 39, 40), (148, 103, 189), (140, 86, 75),
                            (227, 119, 194), (127, 127, 127), (188, 189, 34),
                            (23, 190, 207)]
                    for _k, _sub in enumerate(sorted(_ps)):
                        _cv = spec_plot.plot(
                            art["wn"], _ps[_sub],
                            pen=_pg.mkPen(_pal[_k % len(_pal)] + (110,), width=1))
                        _pt_curves.append(_cv)
            else:
                _spec_curve.setData([], []); _clear_pt_overlay()    # cell mode: no Raman spectrum
            _set_selection_outline({int(cid)})
            _recompute_scatter()           # recolors the selected dot cyan

        def _on_pt_clicked(_item, pts):
            if _gate["mode"] == "drawing":
                return
            if len(pts):
                d = pts[0].data()
                if d is not None:
                    _select_cell(int(d))
        _scat.sigClicked.connect(_on_pt_clicked)   # BF clicks handled by _on_bf_click

        # ---- Polygon gating + groups ---------------------------------------
        def _highlight_gated():
            _set_selection_outline(_gated if _gated else set())
            _recompute_scatter()           # gated dots → cyan via brushes

        def _apply_gate():
            roi = _gate["roi"]
            if roi is None or art["ids"] is None or art["ids"].size == 0:
                return
            # Gate against whatever the axes currently show; no gating over a
            # histogram (Cell Count) or an unavailable metric.
            if _axis_state["x"] == "cell_count" or _axis_state["y"] == "cell_count":
                return
            _, xv = _axis_values(_axis_state["x"])
            _, yv = _axis_values(_axis_state["y"])
            if xv is None or yv is None:
                return
            handles = roi.getHandles()
            if len(handles) < 3:
                return
            rp = roi.pos()
            verts = _np.array([(h.pos().x() + rp.x(), h.pos().y() + rp.y())
                               for h in handles])
            import gating as _gating
            _gated.clear()
            _gated.update(_gating.select_in_polygon(verts, xv, yv, art["ids"]))
            _sel["cid"] = None
            _spec_curve.setData([], []); _clear_pt_overlay()
            _highlight_gated()
            lbl_status.setText(f"Gate: {len(_gated)} cells selected.")
            lbl_status.setStyleSheet("color: black;")

        def _finish_gate():
            verts = list(_gate["verts"])
            for k in ("line", "dots"):
                if _gate[k] is not None:
                    scat_plot.removeItem(_gate[k]); _gate[k] = None
            _gate["mode"] = "idle"
            if len(verts) < 3:
                lbl_status.setText("Gate needs at least 3 points."); return
            roi = _pg.PolyLineROI([list(v) for v in verts], closed=True,
                                  pen=_pg.mkPen('orange', width=2))
            scat_plot.addItem(roi)
            _gate["roi"] = roi
            roi.sigRegionChanged.connect(_apply_gate)
            _apply_gate()

        def _on_scene_click(ev):
            # Right-click an axis title → metric picker for that axis.
            if ev.button() == Qt.MouseButton.RightButton and not ev.double():
                sp = ev.scenePos()
                if scat_plot.getAxis("bottom").label.sceneBoundingRect().contains(sp):
                    _show_axis_menu("x"); ev.accept(); return
                if scat_plot.getAxis("left").label.sceneBoundingRect().contains(sp):
                    _show_axis_menu("y"); ev.accept(); return
            if _gate["mode"] != "drawing":
                return
            p = scat_plot.getViewBox().mapSceneToView(ev.scenePos())
            if ev.double():
                _finish_gate(); ev.accept(); return
            _gate["verts"].append((float(p.x()), float(p.y())))
            vx = [v[0] for v in _gate["verts"]]; vy = [v[1] for v in _gate["verts"]]
            _gate["dots"].setData(vx, vy)
            _gate["line"].setData(vx, vy)
            ev.accept()
        scat_plot.scene().sigMouseClicked.connect(_on_scene_click)

        def _clear_gate():
            for k in ("roi", "line", "dots"):
                if _gate[k] is not None:
                    scat_plot.removeItem(_gate[k]); _gate[k] = None
            _gate["mode"] = "idle"; _gate["verts"] = []

        def _start_gate():
            if art["ids"] is None:
                lbl_status.setText("Build the scan first."); return
            _clear_gate()
            _gate["mode"] = "drawing"; _gate["verts"] = []
            _gate["line"] = _pg.PlotCurveItem(pen=_pg.mkPen('orange', width=2))
            _gate["dots"] = _pg.ScatterPlotItem(size=8, brush=_pg.mkBrush('orange'))
            scat_plot.addItem(_gate["line"]); scat_plot.addItem(_gate["dots"])
            lbl_status.setText("Gate: click to add points, double-click to close.")
            lbl_status.setStyleSheet("color: #aa4400;")

        def _clear_selection():
            _gated.clear(); _sel["cid"] = None
            _set_selection_outline(set())
            _spec_curve.setData([], []); _clear_pt_overlay()
            _recompute_scatter()           # reset dot colors

        def _set_group(name):
            name = (name or "").strip()
            if not name:
                lbl_status.setText("Type a group name first."); return
            if not _gated:
                lbl_status.setText("Gate some cells, then name the group."); return
            for cid in _gated:
                _groups[int(cid)] = name
            _redraw_bf_fills(); _recompute_scatter()
            _msg = f"Assigned {len(_gated)} cells to group '{name}'."
            _fls = _group_fl_summary()          # exploratory Live/Dead per group
            if _fls:
                _msg += "  " + _fls
            lbl_status.setText(_msg)
            lbl_status.setStyleSheet("color: black;")

        def _reset_groups():
            _groups.clear(); _redraw_bf_fills(); _recompute_scatter()

        # ---- FL threshold gating (cell mode: BF + FL, no Raman) ------------
        def _as_float(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return float("nan")

        def _fl_cid_to_name_expl():
            """``{cid: current display name}`` for FL channels, read from the bridged targeting
            state (widgets if present, else the persisted channel_names). Used on the MAIN thread
            to translate the id-keyed per-cell readouts into a name-keyed art['fl'] for display."""
            import fl_channels as _flc_e
            _fl = (_targeting_bridge.state or {}).get("fl") or {}
            out = {}
            _chs = _fl.get("channels") or []
            if _chs:
                for _ch in _chs:
                    _nm = (_ch["name_w"].text().strip()
                           if _ch.get("name_w") else "") or f"ch{_ch['index']}"
                    out[_flc_e.cid(_ch["index"])] = _nm
            else:
                for _i, _nm in enumerate(_fl.get("channel_names") or []):
                    out[_flc_e.cid(_i)] = (str(_nm).strip() or f"ch{_i}")
            return out

        def _sync_fl_combo(names):
            fl_combo.blockSignals(True)
            fl_combo.clear()
            _fc = art.get("fl_cid") or {}
            for n in names:
                fl_combo.addItem(n, _fc.get(n))     # itemData = stable channel id (cid)
            fl_combo.blockSignals(False)

        def _current_fl_channel():
            """The current FL channel's DISPLAY NAME (art['fl'] is name-keyed)."""
            return fl_combo.currentText().strip() if fl_combo.count() else None

        def _current_fl_cid():
            """The current FL channel's STABLE id (cid) from the combo itemData — the key for
            _state['fl']['gates']. id-exact (survives renames; unambiguous for duplicate names)."""
            if not fl_combo.count():
                return None
            _d = fl_combo.currentData()
            return str(_d) if _d is not None else None

        def _saved_stain_threshold(ch):
            """The Live/Dead stain threshold the user set on the FL gate for the current channel
            (persisted in _state['fl']['gates'] keyed by cid), or None if none set. Used only for
            the exploratory '% stained' readout in _group_fl_summary."""
            try:
                _cid = _current_fl_cid()
                _g = (((_targeting_bridge.state or {}).get("fl") or {})
                      .get("gates") or {}).get(_cid) or {}
                _t = _g.get("thresholds")
                return float(_t[0]) if _t else None
            except Exception:
                return None

        def _group_fl_summary():
            """One-line Live/Dead comparison of the Raman-defined groups — median FL
            and % above the stain threshold per group — or '' when there's no FL join
            or no groups yet. Exploratory only; the rigorous comparison is Group Stats."""
            import group_fl as _gfl
            _fl = art.get("fl") or {}
            _ch = _current_fl_channel()
            _ids = art.get("ids")
            if not _fl or not _ch or _ch not in _fl or _ids is None or not _groups:
                return ""
            try:
                _summ = _gfl.group_fl_summary(_ids, _fl[_ch], _groups,
                                              _saved_stain_threshold(_ch))
                return _gfl.format_group_fl_summary(_ch, _summ)
            except Exception:
                return ""

        def _write_fl_gate_config(t=None):
            """Persist the slider into the SAME gate config the Run pipeline
            reads: _state['fl']['gates'][channel] = {thresholds:[t], groups:[…]}."""
            if _axis_state["y"] != "fluor":
                return
            _cid = _current_fl_cid()
            if not _cid:
                return
            if t is None:
                t = float(_thr_line.value())
            st = _targeting_bridge.state or {}
            fl_state = st.get("fl")
            if not isinstance(fl_state, dict):
                fl_state = {}
                st["fl"] = fl_state
            # Single-stain workflow: keep exactly ONE active FL gate, so merely
            # browsing the channel dropdown can't leave stale per-channel gates
            # that the Run pipeline would all apply. (Revisit for multi-channel.)
            # Keyed by the STABLE channel id (cid) so a rename never orphans it.
            fl_state["gates"] = {_cid: {"thresholds": [float(t)], "groups": [
                {"name": neg_name_w.text().strip() or "negative",
                 "exclude": neg_excl_w.isChecked(),
                 "target": neg_tgt_w.isChecked(),
                 "limit": _limit_val(neg_limit_w)},    # 0 = export all
                {"name": pos_name_w.text().strip() or "positive",
                 "exclude": pos_excl_w.isChecked(),
                 "target": pos_tgt_w.isChecked(),
                 "limit": _limit_val(pos_limit_w)},
            ]}}

        def _apply_threshold(finalize=False):
            """Split cells by the draggable line: > line = positive (gated red).
            During a drag only the dots recolor (cheap); the BF membrane outline
            (an expensive full-image trace) catches up when the drag finishes."""
            if not _thr_line.isVisible() or art.get("ids") is None:
                return
            _, yv = _axis_values(_axis_state["y"])
            if yv is None:
                return
            t = float(_thr_line.value())
            if _fl_log_y():                              # line is in log10 units
                t = 10.0 ** t
            import gating as _gating
            positive_ids, negative_ids, npos, nneg = _gating.threshold_split(yv, art["ids"], t)
            _gated.clear()
            _gated.update(positive_ids)
            _sel["cid"] = None
            _recompute_scatter()                     # recolor dots (cheap)
            fl_count_lbl.setText(
                f"{nneg} {neg_name_w.text().strip() or 'negative'}  /  "
                f"{npos} {pos_name_w.text().strip() or 'positive'}   "
                f"(line = {t:.1f})")
            if finalize:                             # expensive BF recolor
                # Persist the gate config + refresh the export summary only on RELEASE.
                # During a drag these ran on EVERY pixel (dict rebuild + widget scans)
                # for no visible benefit — only the final threshold matters.
                _write_fl_gate_config(t)
                _refresh_export_summary()
                _set_selection_outline(set())        # clear any single-cell outline
                # Persist the split as named groups so the BF fills / group tools
                # reflect the neg/pos names the user typed. Only finite-FL cells are
                # labelled; non-finite FL cells are left ungrouped.
                _neg = (neg_name_w.text().strip() or "negative")
                _pos = (pos_name_w.text().strip() or "positive")
                _groups.clear()
                for c in negative_ids:               # finite FL, at/below the line
                    _groups[int(c)] = _neg
                for c in positive_ids:               # above the line
                    _groups[int(c)] = _pos
                _redraw_bf_fills()                   # positives → red fill on BF
                # The '% stained' in the group summary is computed against this
                # threshold, so refresh it when the threshold is moved (else it goes
                # stale). Only when Raman groups exist; _write_fl_gate_config above
                # already saved the new threshold that _group_fl_summary reads.
                if _groups:
                    _fls = _group_fl_summary()
                    if _fls:
                        lbl_status.setText("Stain threshold → " + _fls)
                        lbl_status.setStyleSheet("color: black;")

        def _load_gate_into_ui():
            """Restore the threshold line value + the group name/exclude/target
            widgets for the current channel from the saved gate config, so a user's
            gate is remembered across rebuilds / tab switches / session reloads.
            Returns the saved threshold, or None if there is no saved gate."""
            _cid = _current_fl_cid()
            if not _cid:
                return None
            st = _targeting_bridge.state or {}
            g = ((st.get("fl") or {}).get("gates") or {}).get(_cid)
            if not g or not g.get("thresholds"):
                return None
            groups = g.get("groups") or []
            if len(groups) >= 2:
                for _w, _txt in ((neg_name_w, groups[0].get("name", "negative")),
                                 (pos_name_w, groups[1].get("name", "positive"))):
                    _w.blockSignals(True); _w.setText(_txt); _w.blockSignals(False)
                for _w, _v in ((neg_excl_w, groups[0].get("exclude")),
                               (neg_tgt_w, groups[0].get("target")),
                               (pos_excl_w, groups[1].get("exclude")),
                               (pos_tgt_w, groups[1].get("target"))):
                    _w.blockSignals(True); _w.setChecked(bool(_v))
                    _w.blockSignals(False)
                for _w, _lim in ((neg_limit_w, groups[0].get("limit")),
                                 (pos_limit_w, groups[1].get("limit"))):
                    _set_limit(_w, _lim)
            try:
                return float(g["thresholds"][0])
            except (TypeError, ValueError, IndexError):
                return None

        def _position_threshold():
            """Place the line at the user's saved gate threshold if one exists for
            this channel, else at the median FL value; then apply once (full). This
            is what makes a set gate persist across rebuilds and tab switches."""
            if _axis_state["y"] != "fluor":
                _thr_line.setVisible(False); return
            _, yv = _axis_values("fluor")
            if yv is None:
                _thr_line.setVisible(False); return
            saved = _load_gate_into_ui()
            if saved is not None:
                _tval = float(saved)
            else:
                finite = _np.asarray(yv, dtype=float)
                finite = finite[_np.isfinite(finite)]
                _tval = float(_np.median(finite)) if finite.size else None
            if _tval is not None:
                # The line lives in the axis's coordinates — log10 when the FL
                # axis is logged, linear otherwise.
                _thr_line.setValue(_np.log10(_tval)
                                   if (_fl_log_y() and _tval > 0) else _tval)
            _thr_line.setVisible(True)
            _apply_threshold(finalize=True)

        def _set_mode_raman():
            # Default to the two-band scatter only when ENTERING Raman mode; on a
            # refresh that is already in Raman mode (e.g. more spectra just loaded),
            # keep whatever axis the user chose — including Y = Fluorescence for
            # live/dead — so new data never resets their view.
            if _view_mode.get("mode") != "raman":
                _axis_state["x"] = "band_a"; _axis_state["y"] = "band_b"
            _view_mode["mode"] = "raman"
            art["fl"] = {}; art["fl_cid"] = {}; _sync_fl_combo([])  # stale FL must not leak into Raman
            hdr.setText("Explore — targeted Raman")
            scat_lbl.setText("Two-Band Scatter")
            # Raman data present → the spectral viewer is available. Show its toggle;
            # the plot itself follows the toggle (default ON → open by default).
            chk_show_spec.setVisible(True)
            _sv = chk_show_spec.isChecked()
            spec_lbl.setVisible(_sv); spec_plot.setVisible(_sv)
            for w in (bands_box, btn_heatmap, cmap_combo,
                      row_gate, row_grp, row_grp2):
                w.setVisible(True)
            fl_box.setVisible(False)
            _thr_line.setVisible(False)

        def _set_mode_cells():
            _view_mode["mode"] = "cells"
            hdr.setText("Explore — cells (BF + FL, no Raman yet)")
            scat_lbl.setText("Cell dot plot  (area × fluorescence)")
            chk_show_spec.setVisible(False)     # no Raman → no viewer / no toggle
            for w in (spec_lbl, spec_plot, bands_box, btn_heatmap, cmap_combo,
                      row_gate, row_grp, row_grp2):
                w.setVisible(False)
            fl_box.setVisible(True)

        def _build_cells():
            """Build the Explore dot plot from segmentation + FL only (no scan):
            per-cell area + fluorescence, gated by the sliding threshold line."""
            st = _targeting_bridge.state or {}
            bf = st.get("bf_img"); labels = st.get("labels")
            cells = [c for c in (st.get("mosaic_cells") or [])
                     if not c.get("excluded")]
            # The dot plot needs only per-cell data (id / area / FL from
            # mosaic_cells). The label MASK is OPTIONAL here — it is used only to
            # shade cells on the BF image; _redraw_bf_fills / _set_selection_outline
            # already no-op without it. A session saved without labels.npz must
            # still be gateable.
            if bf is None or not cells:
                lbl_status.setText("Load a brightfield + segment cells in "
                                   "Targeting Setup first.")
                lbl_status.setStyleSheet("color: #b00;")
                return
            # Reconstruct a label mask from the cell outlines if the session has
            # none, so the BF gate overlay works (and a re-save includes it). Done
            # once; a real segmentation mask always takes precedence.
            if labels is None:
                try:
                    import fl_channels as _flc_e
                    labels = _flc_e.outlines_to_labels(cells, bf.shape[:2])
                    st["labels"] = labels
                    _logger.info("[Explore] reconstructed cell mask from outlines for "
                          "the BF overlay.")
                except Exception as _re:
                    _logger.debug(f"[Explore] mask reconstruction skipped: {_re}")
            from qtpy.QtCore import QRectF as _QRectF
            H, W = int(bf.shape[0]), int(bf.shape[1])
            _ds = max(1, int(_np.ceil(max(H, W) / 5000.0)))
            _ov = _np.ascontiguousarray(bf[::_ds, ::_ds]) if _ds > 1 else bf
            _lv = (_targeting_bridge.state or {}).get("bf_base_levels")
            if _lv:
                lo, hi = float(_lv[0]), float(_lv[1])
            else:
                lo = float(_np.percentile(_ov, 2)); hi = float(_np.percentile(_ov, 98))
                if hi <= lo:
                    hi = lo + 1.0
            _ex_bf.setOpts(autoDownsample=False)
            _ex_bf.setImage(_ov, levels=(lo, hi), autoLevels=False)
            if _ds > 1:
                _ex_bf.setRect(_QRectF(0.0, 0.0, float(W), float(H)))
            bf_plot.getViewBox().setRange(xRange=(0, W), yRange=(0, H), padding=0.02)
            _apply_explore_orient()      # match Targeting Setup's flip/rotate

            ids = _np.array([int(c["id"]) for c in cells], dtype=int)
            xs = _np.array([_as_float(c.get("x")) for c in cells])
            ys = _np.array([_as_float(c.get("y")) for c in cells])
            area_px = _np.array([_as_float(c.get("area_px")) for c in cells])
            umpp = st.get("um_per_px")
            if umpp:
                art["area"] = area_px * float(umpp) ** 2
                art["area_label"] = "Cell Area (µm²)"
            else:
                art["area"] = area_px
                art["area_label"] = "Cell Area (px²)"
            # c["fl"] is keyed by the stable channel id (cid); translate to a NAME-keyed
            # art["fl"] for display and keep art["fl_cid"] = {name: cid} for id-exact gating.
            _c2n = _fl_cid_to_name_expl()
            _cids = sorted({k for c in cells for k in (c.get("fl") or {})})
            import fl_channels as _flc_u
            _uniq = _flc_u.unique_channel_names(_cids, _c2n)   # unique display keys: no channel dropped
            art["fl"], art["fl_cid"] = {}, {}
            for _cid in _cids:
                _nm = _uniq[_cid]
                art["fl"][_nm] = _np.array([_as_float((c.get("fl") or {}).get(_cid))
                                            for c in cells])
                art["fl_cid"][_nm] = _cid
            art["ids"] = ids; art["xs"] = xs; art["ys"] = ys
            art["spectra"] = None; art["wn"] = None
            # Content-hash token (each cell's id + FL readouts) so a cell swap / re-exclude /
            # readout recompute all re-trigger a rebuild; _maybe_autobuild derives the SAME token
            # from the SAME non-excluded mosaic_cells list.
            art["built_from"] = _flc_u.cells_content_token(cells)
            art["point_spectra"] = None; art["gate_group"] = None   # no per-point here
            # INTEGRITY CHOKE-POINT (roadmap P0). The ids and every FL column above are built by
            # iterating the SAME `cells` list, so row i describes the same cell in both — by
            # construction. `validate_or_raise` enforces what it CAN cheaply enforce: that every FL
            # column has one value per cell (length == n_obs) and that fl / fl_cid share a key set. It
            # does NOT detect a same-length REORDERING of a column — that has the right length and keys
            # (see test_validate_does_NOT_catch_a_reordered_fl_channel); catching it would need
            # id-keyed FL storage, i.e. the AnnData/obs migration. So this raises on a truncated,
            # extra, or mis-keyed FL column — an edit that filters one list and not the other — not on
            # a permutation, which cannot arise while both are built from one `cells` list.
            # As in the Raman+FL join, a failure is surfaced as a red "refuse + explain" status rather
            # than escaping to _build_cells' callers as an uncaught traceback.
            try:
                art.validate_or_raise("explore_window: BF+FL cell build")
            except _rds.DataModelError as _dme:
                lbl_status.setText(f"Data integrity error — analysis not built: {_dme}")
                lbl_status.setStyleSheet("color: #b00;")
                return
            _sync_fl_combo(list(art["fl"].keys()))
            _axis_state["x"] = "cell_area"
            _axis_state["y"] = "fluor"
            _sel["cid"] = None
            _groups.clear(); _gated.clear(); _clear_gate()
            _set_mode_cells()
            _set_selection_outline(set())
            _exb = (st.get("blank_px") or [])   # show last/restored blank spots
            _ex_blanks.setData([x for x, y in _exb], [y for x, y in _exb])
            _spec_curve.setData([], []); _clear_pt_overlay()
            _redraw_bf_fills()
            _recompute_scatter()
            if not _cids:                            # no FL channels/readouts on any cell (see above)
                _thr_line.setVisible(False)
                lbl_status.setText("No FL readouts yet — in Targeting Setup load "
                                   "an FL tiff and click 'Compute per-cell "
                                   "readouts', then return here.")
                lbl_status.setStyleSheet("color: #b00;")
            else:
                _position_threshold()
                _note = ("" if labels is not None else "  (cell shading on the "
                         "image needs the segmentation mask; re-save the session "
                         "after segmenting to include it)")
                lbl_status.setText(f"{ids.size} cells — drag the orange line to "
                                   "split negative / positive, then Run pipeline "
                                   f"in Targeting Setup to export.{_note}")
                lbl_status.setStyleSheet("color: black;")

        btn_gate.clicked.connect(_start_gate)
        btn_clear_gate.clicked.connect(lambda: (_clear_gate(), _clear_selection()))
        btn_name_group.clicked.connect(lambda: _set_group(grp_name_edit.text()))
        btn_reset_grp.clicked.connect(_reset_groups)
        btn_clear_sel.clicked.connect(_clear_selection)

        # FL threshold gate wiring (cell mode). Live recolor on drag; the heavy
        # BF outline + a final config write happen when the drag finishes.
        # Throttle the live recolor to ~60 fps while dragging the threshold line: coalesce
        # the rapid sigPositionChanged bursts so the scatter recolor can't pile up behind
        # the cursor on a big cell set (the line itself follows the cursor natively). The
        # full split (BF recolor, gate config, groups) is applied once on release.
        from qtpy.QtCore import QTimer as _QT_thr
        _thr_throttle = _QT_thr(); _thr_throttle.setSingleShot(True)
        _thr_throttle.setInterval(16)
        _thr_throttle.timeout.connect(lambda: _apply_threshold(False))
        _thr_line.sigPositionChanged.connect(
            lambda: None if _thr_throttle.isActive() else _thr_throttle.start())
        _thr_line.sigPositionChangeFinished.connect(
            lambda: (_thr_throttle.stop(), _apply_threshold(True)))
        fl_combo.currentTextChanged.connect(
            lambda _=None: (_recompute_scatter(), _position_threshold()))

        def _on_log_fl_toggled(_=None):
            # Redraw (sets log mode + re-bins), reposition the gate line into the
            # new (log/linear) coordinates, then refit the view.
            _recompute_scatter()
            if _axis_state["y"] == "fluor" and art.get("fl"):
                _position_threshold()
            _fit_view_to_axes()
        chk_log_fl.toggled.connect(_on_log_fl_toggled)
        def _refresh_export_summary():
            import fl_channels as _flce
            st = _targeting_bridge.state or {}
            cells = [c for c in (st.get("mosaic_cells") or [])
                     if not c.get("excluded")]
            gates = (st.get("fl") or {}).get("gates") or {}
            if not cells or not gates:
                lbl_export.setText("")
                return
            _, targets = _flce.resolve_gates(cells, gates)
            if targets:
                capped = _flce.cap_gate_targets(cells, gates, targets)
                parts = []
                for lbl, ids in targets.items():
                    name = lbl.split(":")[-1]
                    n_all = len(ids); n_cap = len(capped.get(lbl, ids))
                    if n_cap < n_all:
                        # "highest N" (above-line gate) vs "lowest N" (below-line
                        # gate) — spell out the direction the cap actually ranks by.
                        direction = _flce.gate_rank_direction(gates, lbl)
                        parts.append(f"{name} ({direction} {n_cap} of {n_all})")
                    else:
                        parts.append(f"{name} ({n_all})")
                where = ("one combined file" if chk_combine.isChecked()
                         else "one WITec list per group")
                lbl_export.setText("Will export: " + ", ".join(parts)
                                   + f" — {where}.")
            else:
                lbl_export.setText("No group marked 'target' — would export all "
                                   f"{len(cells)} gated-in cell(s) to one list.")

        def _reveal_path(p):
            """Open the OS file browser at `p`'s folder, selecting the file if it
            exists — so the freshly-exported point list is easy to find. Returns
            the folder that was opened (or None)."""
            import os as _osr, sys as _sysr, subprocess as _spr
            try:
                p = _osr.path.abspath(p)
                folder = p if _osr.path.isdir(p) else _osr.path.dirname(p)
                if _sysr.platform.startswith("win"):
                    if _osr.path.isfile(p):
                        # explorer needs the odd `/select,"<path>"` form with the
                        # path attached to the comma (no space) — the single-string
                        # form is the reliable one. explorer returns a non-zero
                        # exit code even on success, so we don't check it.
                        _spr.Popen(f'explorer /select,"{_osr.path.normpath(p)}"')
                    else:
                        _osr.startfile(folder)
                elif _sysr.platform == "darwin":
                    _spr.Popen(["open", "-R", p] if _osr.path.exists(p)
                               else ["open", folder])
                else:
                    _spr.Popen(["xdg-open", folder])
                return folder
            except Exception as _e:
                _logger.debug(f"[reveal] could not open output folder: {_e}")
                return None

        def _on_export_targets():
            try:
                msg = _targeting_bridge.export_targets()
            except Exception as exc:                  # incl. file-write failures
                msg = f"ERROR: export failed — {exc}"
            if msg is None:            # callback not published — Targeting Setup never opened
                lbl_status.setText("Export unavailable — open Targeting Setup once.")
                lbl_status.setStyleSheet("color: #b00;"); return
            # On success, open the output folder (file selected) so it's easy to
            # find, and show the full folder path in the status.
            if not msg.startswith("ERROR"):
                _p = (_targeting_bridge.state or {}).get("point_list_path")
                if _p:
                    _folder = _reveal_path(_p)
                    if _folder:
                        msg = msg + f"\nSaved in {_folder} (opened)."
            lbl_status.setText(msg)
            lbl_status.setStyleSheet("color: #b00;" if msg.startswith("ERROR")
                                     else "color: black;")
            # Show the placed blank spots on the Explore BF as orange squares.
            _bpx = (_targeting_bridge.state or {}).get("blank_px") or []
            _ex_blanks.setData([x for x, y in _bpx], [y for x, y in _bpx])

        for _w in (neg_excl_w, neg_tgt_w, pos_excl_w, pos_tgt_w):
            _w.toggled.connect(
                lambda _=None: (_write_fl_gate_config(), _refresh_export_summary()))
        for _w in (neg_limit_w, pos_limit_w):
            _w.editingFinished.connect(
                lambda: (_write_fl_gate_config(), _refresh_export_summary()))

        def _on_combine_toggled(checked):
            # Export-time preference (not part of the gate math); stash on the
            # shared state so the Targeting-side exporter can read it.
            import collections.abc as _cabc
            st = _targeting_bridge.state
            # _state is now an AppState (a MutableMapping, not a dict) — the check must accept both
            # (a plain dict too, for the pre-publish defensive-placeholder case). E11 dict-view shim.
            if isinstance(st, _cabc.MutableMapping):
                st.setdefault("fl", {})["combine_export"] = bool(checked)
            _refresh_export_summary()
        chk_combine.toggled.connect(_on_combine_toggled)
        for _w in (neg_name_w, pos_name_w):
            _w.editingFinished.connect(lambda: _apply_threshold(True))
        btn_export.clicked.connect(_on_export_targets)

        def _build():
            # REMOVE-LATER(2026-07-05, legacy): the scan_path branch below is the
            # pilot area-scan path, superseded by _build_from_band_results. Kept so
            # sessions with a scan still open; band results win in _maybe_autobuild.
            from preprocess import preprocessor_from_config
            import os as _os
            from scipy import ndimage as _ndi
            st = _targeting_bridge.state or {}
            # Band results are the ACTIVE Raman source once loaded — "Refresh from
            # current scan" must refresh FROM them (staying in Raman mode) rather than
            # dropping to the cells dot plot, which made the Raman viewer disappear.
            # Mirrors _maybe_autobuild's preference (band results win over scan).
            if st.get("band_results") is not None:
                _build_from_band_results()
                return
            if not st.get("scan_path"):
                _build_cells()            # no Raman scan → cell/FL dot plot
                return
            _set_mode_raman()
            bf = st.get("bf_img"); labels = st.get("labels"); scan = st.get("scan_path")
            if bf is None or labels is None or not scan:
                lbl_status.setText("Need a session + scan loaded in Targeting "
                                   "Setup first.")
                lbl_status.setStyleSheet("color: #b00;")
                return
            if not _os.path.exists(scan):
                lbl_status.setText("Scan file no longer exists.")
                lbl_status.setStyleSheet("color: #b00;")
                return
            from qtpy.QtCore import QRectF as _QRectF
            H, W = int(bf.shape[0]), int(bf.shape[1])
            _ds = max(1, int(_np.ceil(max(H, W) / 5000.0)))
            _ov = _np.ascontiguousarray(bf[::_ds, ::_ds]) if _ds > 1 else bf
            _lv = (_targeting_bridge.state or {}).get("bf_base_levels")
            if _lv:
                lo, hi = float(_lv[0]), float(_lv[1])
            else:
                lo = float(_np.percentile(_ov, 2)); hi = float(_np.percentile(_ov, 98))
                if hi <= lo:
                    hi = lo + 1.0
            _ex_bf.setOpts(autoDownsample=False)
            _ex_bf.setImage(_ov, levels=(lo, hi), autoLevels=False)
            if _ds > 1:
                _ex_bf.setRect(_QRectF(0.0, 0.0, float(W), float(H)))
            bf_plot.getViewBox().setRange(xRange=(0, W), yRange=(0, H), padding=0.02)

            try:
                ids, wn_full, raw = _parse_scan(scan)
            except Exception as exc:
                lbl_status.setText(f"Scan parse error: {exc}")
                lbl_status.setStyleSheet("color: #b00;"); return
            try:
                pp = preprocessor_from_config(cfg)
                proc = pp.fit_transform(raw, wn_full)
                wn = pp.wavenumbers_
            except Exception as exc:
                lbl_status.setText(f"Preprocess error: {exc}")
                lbl_status.setStyleSheet("color: #b00;"); return

            maxL = int(labels.max())
            coms = _ndi.center_of_mass(_np.ones(labels.shape), labels, list(ids))
            xs = _np.full(ids.size, _np.nan); ys = _np.full(ids.size, _np.nan)
            for k, (cid, c) in enumerate(zip(ids, coms)):
                if not (0 < int(cid) <= maxL):
                    continue
                r, cc = c
                if r == r and cc == cc:               # both not NaN
                    ys[k] = r; xs[k] = cc

            valid = _np.isfinite(xs)
            art["ids"] = ids[valid]
            art["spectra"] = proc[valid]
            art["wn"] = wn
            art["xs"] = xs[valid]
            art["ys"] = ys[valid]
            # Per-cell area from the label mask, aligned to art["ids"]. Convert
            # pixel counts → µm² using the landmark calibration's µm/px scale
            # when available (falls back to px² otherwise).
            _pix_counts = _np.bincount(labels.ravel())
            _area_px = _np.array(
                [float(_pix_counts[int(c)]) if int(c) < _pix_counts.size else 0.0
                 for c in art["ids"]], dtype=float)
            _umpp = (_targeting_bridge.state or {}).get("um_per_px")
            if _umpp:
                art["area"] = _area_px * float(_umpp) ** 2
                art["area_label"] = "Cell Area (µm²)"
            else:
                art["area"] = _area_px
                art["area_label"] = "Cell Area (px²)"

            _sel["cid"] = None
            art["built_from"] = scan
            art["point_spectra"] = None; art["gate_group"] = None   # area-scan: no per-point
            _groups.clear(); _gated.clear(); _clear_gate()
            _redraw_bf_fills()
            _set_selection_outline(set())
            _spec_curve.setData([], []); _clear_pt_overlay()
            _apply_spins_to_regions()
            _recompute_scatter()
            lbl_status.setText(f"{art['ids'].size} measured cells — click a cell "
                               "or a scatter point to see its spectrum.")
            lbl_status.setStyleSheet("color: black;")

        # --- Async band-results build -----------------------------------------
        # The per-cell preprocessing (analysis_ingest.build_art_from_merged) is the
        # heavy part and runs on EVERY band load (_set_band_results -> autobuild) as
        # well as on Explore entry — it froze the window for seconds. Run it on a
        # worker thread behind a small busy dialog so the window stays responsive;
        # ALL Qt work happens back on the main thread in _apply. Self-contained
        # because the Explore scope has no access to the Targeting _show_loading.
        from qtpy.QtCore import (QObject as _ExQObject, Signal as _ExSignal,
                                 Qt as _QtEx, QRectF as _QRectF)

        class _ExBuildSignals(_ExQObject):
            done = _ExSignal(object)          # carries the payload dict, or Exception

        # "gen" is a monotonic build generation (roadmap E18): each build claims the next
        # generation; only the newest is current. A build whose _apply fires after a newer
        # build claimed the generation is superseded and applies nothing (see _apply's guard).
        # This lets a sync caller supersede an in-flight async build and rebuild inline instead
        # of pumping a nested event loop until it delivers.
        _build_busy = {"on": False, "pending": False, "dlg": None, "sig": None, "gen": 0}

        def _ex_show_busy(msg):
            """Small app-modal busy dialog parented to the MAIN window (stable
            position regardless of which panel is active). Best-effort."""
            try:
                from qtpy.QtWidgets import QProgressDialog, QApplication as _QApp
                dlg = _build_busy.get("dlg")
                if dlg is None:
                    try:
                        _parent = viewer.window._qt_window
                    except Exception:
                        _parent = None
                    dlg = QProgressDialog(msg, None, 0, 0, _parent)  # 0,0 = busy
                    dlg.setWindowTitle("Working")
                    dlg.setCancelButton(None)
                    dlg.setMinimumDuration(0)
                    dlg.setAutoClose(False); dlg.setAutoReset(False)
                    try:
                        dlg.setWindowModality(_QtEx.WindowModality.ApplicationModal)
                    except Exception:
                        _logger.debug("setting the busy progress dialog modality", exc_info=True)
                    import napari_explorer as _ne_cap
                    _ne_cap.hide_in_capture(dlg)     # invisible under the headless capture harness
                    _build_busy["dlg"] = dlg
                dlg.setLabelText(msg); dlg.show(); dlg.raise_()
                _QApp.processEvents()         # paint it before the worker starts
            except Exception:
                _logger.debug("showing the busy/working progress dialog", exc_info=True)

        def _ex_hide_busy():
            try:
                dlg = _build_busy.get("dlg")
                if dlg is not None:
                    _build_busy["dlg"] = None
                    dlg.reset(); dlg.close(); dlg.deleteLater()
            except Exception:
                _logger.debug("hiding/closing the busy progress dialog", exc_info=True)

        def _build_from_band_results(sync=False):
            """Build `art` from the loaded banded multi-point results — the ACTIVE
            analysis source once band results are loaded. Mirrors _build but sources
            per-cell means + per-point spectra from _state["band_results"] via the
            pure analysis_ingest helper, and retains per-point in art["point_spectra"].
            The heavy preprocessing runs on a worker thread (see the async note above);
            the Qt display update happens on the main thread in _apply.

            `sync=True` runs the compute + apply inline (still behind the busy dialog)
            so callers that read `art` on the very next line — Results snapshot /
            Results-mode entry — get a fully-populated `art`. The band-load and
            Explore-entry paths use the default async build for responsiveness."""
            from preprocess import preprocessor_from_config
            import analysis_ingest as _ai
            import threading as _threading_bb
            st = _targeting_bridge.state or {}
            res = st.get("band_results")
            bf = st.get("bf_img"); labels = st.get("labels")
            if res is None or bf is None or labels is None:
                lbl_status.setText("Load a session + band results in Targeting "
                                   "Setup first.")
                lbl_status.setStyleSheet("color: #b00;")
                return
            if _build_busy["on"]:
                if not sync:
                    # Async: remember that the data changed and rebuild once when the
                    # in-flight build finishes (coalesces rapid successive loads).
                    _build_busy["pending"] = True
                    return
                # A caller needs `art` NOW but an async build is mid-flight. Rather than
                # pump a nested event loop until it delivers (re-entrant, and up to a 20 s
                # freeze if the worker never emits), SUPERSEDE it: the generation bump below
                # makes the in-flight build's queued _apply a no-op when it fires, and we
                # rebuild inline. The stale worker keeps running its Qt-free _compute on its
                # own captured snapshot and does no harm — only _apply touches `art`, and
                # only on the main thread, so the two never race. Its coalesce is now moot.
                _build_busy["pending"] = False
            # Claim this build: mark busy and take the next generation. Case A (nothing in
            # flight) and the sync-supersede fall-through both land here.
            _build_busy["on"] = True
            _build_busy["gen"] += 1
            _my_gen = _build_busy["gen"]
            # Background subtraction changes the spectra but NOT band_results_token, so
            # fold it into the build signature — else the Results-reuse / autobuild
            # caches would serve stale (un-subtracted) data.
            _bg_on = bool(st.get("subtract_background"))
            _token = f"{st.get('band_results_token')}|bg={int(_bg_on)}"
            _umpp = st.get("um_per_px")
            _mcells = st.get("mosaic_cells") or []
            _base_levels = st.get("bf_base_levels")   # snapshot: read on the worker
            _ex_show_busy("Processing Raman spectra…")
            sig = _ExBuildSignals()
            _build_busy["sig"] = sig          # keep a ref so it isn't GC'd mid-run

            def _apply(payload):
                if _my_gen != _build_busy["gen"]:
                    # Superseded: a newer (sync) build claimed the generation while this one
                    # was in flight and has already updated `art` + hidden the dialog inline.
                    # Applying this stale payload would clobber it and reset the user's
                    # selection/gate, so do nothing (the newer build owns the busy state).
                    return
                _build_busy["on"] = False
                _ex_hide_busy()
                if isinstance(payload, Exception):
                    lbl_status.setText(f"Band-results ingest error: {payload}")
                    lbl_status.setStyleSheet("color: #b00;")
                    if _build_busy.get("pending"):
                        _build_busy["pending"] = False
                        _build_from_band_results()
                    return
                out = payload["out"]
                # _set_mode_raman preserves the user's chosen axis on a refresh and
                # clears art["fl"] (repopulated below from the FL join).
                _set_mode_raman()
                _ex_bf.setOpts(autoDownsample=False)
                _ex_bf.setImage(payload["ov"], levels=(payload["lo"], payload["hi"]),
                                autoLevels=False)
                if payload["ds"] > 1:
                    _ex_bf.setRect(_QRectF(0.0, 0.0, float(payload["W"]),
                                           float(payload["H"])))
                bf_plot.getViewBox().setRange(
                    xRange=(0, payload["W"]), yRange=(0, payload["H"]), padding=0.02)
                art["ids"] = out["ids"]; art["spectra"] = out["spectra"]
                art["wn"] = out["wn"]; art["xs"] = out["xs"]; art["ys"] = out["ys"]
                art["area"] = out["area"]; art["area_label"] = out["area_label"]
                art["point_spectra"] = out["point_spectra"]   # per-point retained
                art["gate_group"] = out["gate_group"]
                art["built_from"] = _token
                # Stash the mean-blank vector (or None) so the co-primary RAW path in
                # Group Stats / Ask subtracts the same background when the toggle is on.
                st["background_spectrum"] = payload.get("background")
                # payload["fl"] is keyed by cid (computed off-thread); translate to a NAME-keyed
                # art["fl"] here on the MAIN thread (widget reads) + keep the fl_cid map.
                _c2n = _fl_cid_to_name_expl()
                import fl_channels as _flc_u
                _uniq = _flc_u.unique_channel_names(list(payload["ch_fl"] or []), _c2n)
                art["fl"], art["fl_cid"] = {}, {}
                for _cid in (payload["ch_fl"] or []):
                    _nm = _uniq[_cid]
                    art["fl"][_nm] = payload["fl"][_cid]
                    art["fl_cid"][_nm] = _cid
                # INTEGRITY CHOKE-POINT (roadmap P0). The worker joined FL onto the Raman cells BY CELL
                # ID, in the same id order as the spectra rows. This is the one place a Raman row and an
                # FL value are married, and everything downstream — the FL gate, the group statistics,
                # the exported point list — trusts that marriage. `validate_or_raise` catches a
                # truncated, extra, or mis-keyed FL column (length / key-set mismatch), NOT a same-length
                # reordering (which needs id-keyed storage; see test_validate_does_NOT_catch_a_reordered_fl_channel).
                # A failure is surfaced as "refuse + explain" (a red status), the same treatment the
                # worker-side ingest failure gets in the `payload is Exception` branch above — NOT left to
                # escape this QueuedConnection slot as an uncaught traceback, and NOT drawing a scatter
                # from data we just declared inconsistent.
                try:
                    art.validate_or_raise("explore_window: Raman + FL join")
                except _rds.DataModelError as _dme:
                    lbl_status.setText(f"Data integrity error — analysis not built: {_dme}")
                    lbl_status.setStyleSheet("color: #b00;")
                    if _build_busy.get("pending"):
                        _build_busy["pending"] = False
                        _build_from_band_results()
                    return
                _sync_fl_combo(list(art["fl"].keys()))
                _sel["cid"] = None
                _groups.clear(); _gated.clear(); _clear_gate()
                _redraw_bf_fills()
                _set_selection_outline(set())
                _spec_curve.setData([], []); _clear_pt_overlay()
                _apply_spins_to_regions()
                _recompute_scatter()
                _nu = int(out.get("n_unmatched", 0))
                lbl_status.setText(
                    f"{art['ids'].size} cells from band results — click a cell or a "
                    "scatter point to see its spectrum."
                    + (f"  ({_nu} id(s) not in this segmentation — skipped)"
                       if _nu else ""))
                lbl_status.setStyleSheet("color: black;")
                _update_counts()
                # Spectra are ready → auto-compute UMAP/t-SNE in the background so
                # the Clustering tab opens without a wait (no-op if already cached
                # / in flight for this data).
                try:
                    _precompute_embeddings(art.get("spectra"), art.get("ids"))
                except Exception:
                    _logger.debug("background precompute of umap/t-sne embeddings", exc_info=True)
                # If more band data arrived mid-build, rebuild once more now.
                if _build_busy.get("pending"):
                    _build_busy["pending"] = False
                    _build_from_band_results()

            try:
                sig.done.connect(_apply, _QtEx.QueuedConnection)
            except Exception:
                sig.done.connect(_apply)

            def _compute():
                # Qt-FREE heavy half. Only pure numpy/preprocessing here — never
                # touch a widget or pyqtgraph item (runs on a worker thread when
                # async). Returns the payload dict, or the Exception on failure.
                try:
                    import background as _bgm
                    _pre = preprocessor_from_config(cfg)
                    # Mean blank (raw) subtracted before preprocessing when the toggle
                    # is on; None (no blanks / off) is unchanged behavior.
                    _bg = (_bgm.mean_blank_spectrum(res.point_spectra)
                           if _bg_on else None)
                    # Drop user-excluded cells (artifacts, bad regions, etc.) at the
                    # single analysis choke-point, so their Raman never reaches ANY
                    # viewer/statistic — even if it was already acquired.
                    _excl_ids = {int(_c["id"]) for _c in _mcells
                                 if _c.get("excluded") and _c.get("id") is not None}
                    out = _ai.build_art_from_merged(
                        res.cell_ids, res.wavenumbers, res.spectra,
                        res.point_spectra, res.groups, labels, _umpp, _pre,
                        background=_bg, excluded_ids=_excl_ids)
                    H, W = int(bf.shape[0]), int(bf.shape[1])
                    ds = max(1, int(_np.ceil(max(H, W) / 5000.0)))
                    ov = _np.ascontiguousarray(bf[::ds, ::ds]) if ds > 1 else bf
                    _lv = _base_levels
                    if _lv:
                        lo, hi = float(_lv[0]), float(_lv[1])
                    else:
                        lo = float(_np.percentile(ov, 2))
                        hi = float(_np.percentile(ov, 98))
                        if hi <= lo:
                            hi = lo + 1.0
                    # Join per-cell FL readouts (from Targeting Setup) onto the Raman
                    # cells BY CELL ID, aligned to out["ids"], so the Fluorescence
                    # scatter axis works in Raman mode. NaN where a cell has no FL.
                    _fl_by_id = {int(_c["id"]): (_c.get("fl") or {})
                                 for _c in _mcells
                                 if _c.get("id") is not None and _c.get("fl")}
                    _ch_fl = sorted({_k for _fl in _fl_by_id.values() for _k in _fl})
                    if _ch_fl:
                        fl = {_ch: _np.array(
                            [_as_float(_fl_by_id.get(int(_id), {}).get(_ch))
                             for _id in out["ids"]]) for _ch in _ch_fl}
                    else:
                        fl = {}
                    return {"out": out, "ov": ov, "lo": lo, "hi": hi, "ds": ds,
                            "H": H, "W": W, "fl": fl, "ch_fl": _ch_fl,
                            "background": _bg}
                except Exception as e:
                    return e

            if sync:
                # Inline: block (behind the busy dialog) so `art` is ready on return.
                _apply(_compute())
                return

            def _work():
                sig.done.emit(_compute())

            _threading_bb.Thread(target=_work, daemon=True,
                                 name="band-build").start()

        def _maybe_autobuild(sync=False):
            """Called when entering Explore: build from the currently loaded
            session/scan if there's data and it hasn't already been built from
            that same scan. Leaves the panel empty (with a hint) if no data.

            `sync=True` forces the band-results build to complete before returning
            (used by callers that read `art` immediately, e.g. Results snapshot /
            Results-mode entry); the default is the responsive async build."""
            st = _targeting_bridge.state or {}
            # Keep the toggle in sync with restored/loaded state — the Explore window
            # (and its checkbox) is a singleton built once, so a later session load only
            # updates _state; re-sync here (the restore block can't reach this widget).
            try:
                _want_bg = bool(st.get("subtract_background"))
                if chk_subtract_bg.isChecked() != _want_bg:
                    chk_subtract_bg.blockSignals(True)
                    chk_subtract_bg.setChecked(_want_bg)
                    chk_subtract_bg.blockSignals(False)
            except Exception:
                _logger.debug("syncing the background-subtraction checkbox to loaded state", exc_info=True)
            if st.get("band_results") is not None:     # active source; wins over scan
                # Composite signature includes the background-subtraction flag so a
                # toggle (which changes the spectra, not the token) triggers a rebuild.
                _expect = (f"{st.get('band_results_token')}"
                           f"|bg={int(bool(st.get('subtract_background')))}")
                if _expect != art.get("built_from"):
                    _build_from_band_results(sync=sync)
                _update_counts()
                return
            scan = st.get("scan_path")
            if scan:
                if scan != art.get("built_from"):
                    _build()
            else:
                cells = [c for c in (st.get("mosaic_cells") or [])
                         if not c.get("excluded")]
                import fl_channels as _flc_t
                token = _flc_t.cells_content_token(cells)
                if cells and art.get("built_from") != token:
                    _build_cells()

        _explore_ops["autobuild"] = _maybe_autobuild
        # Expose the live `art` dict (ids / preprocessed spectra / wn / area …)
        # so the Results tab can run the shared clustering/heatmap builders on
        # the SAME targeted-scan data the Explore tab is showing.
        _explore_ops["get_art"] = lambda: art
        # Expose the current Group A/B assignments (cid -> "A"/"B") so Results
        # can color its embedding dots + BF fills by group, mirroring how the
        # Analysis tab reflects the global group sets.
        _explore_ops["get_groups"] = lambda: dict(_groups)
        # Expose the per-cell Band A/B means (current band windows) so a saved
        # session can record them in the Results snapshot.
        _explore_ops["band_means"] = _band_means
        # Per-point (banded multi-point) spectra {cell_id: {sub_idx: spectrum}} or
        # None — for the future Cell-Map / Group-Stats / ML consumers.
        _explore_ops["get_point_spectra"] = lambda: art.get("point_spectra")
        # Acquisition FL-gate label per cell {cell_id: label} (or None) — the group
        # variable for the Group Stats tab (live/dead).
        _explore_ops["get_gate_group"] = lambda: art.get("gate_group")

        def _set_external_selection(ids):
            """Select the given cell ids from another tab (Results). Mirrors a
            gate selection so the cells show red on the BF outline + the scatter
            top layer; passing an empty set clears the selection."""
            _gated.clear()
            _gated.update(int(c) for c in ids)
            _sel["cid"] = None
            _highlight_gated()
        _explore_ops["set_selection"] = _set_external_selection

        btn_build.clicked.connect(_build)
        for _s in (sA_c, sA_w, sB_c, sB_w):
            _s.valueChanged.connect(_on_spin_changed)

        _explore_windows.append(central)
        return central
