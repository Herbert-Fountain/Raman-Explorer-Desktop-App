"""targeting_sensor_placement.py — TargetingWindow.SensorPlacementMixin.

The "Optimal Sensor Placement" section of Targeting Setup: lay a DENSE, mask-clipped
grid (36-50+ points) over each of N operator-selected cells within one focal band, so
that one dense acquisition per cell yields the whole accuracy-vs-N reconstruction curve
later, in simulation. This mixin is the Qt glue; the pure logic lives in
``sensor_placement`` (grid generation, the export-name sidecar, budget) and
``grid_sampling`` (the lattice). It reuses the app's existing click-mode family, the
sample-point-preview overlay idiom, the shared pure export planner, and the shared pure
export guards — it is a thin handler, NOT a parallel exporter.

Coordinate frame: cells/outlines/grid points are full-resolution ``overview*fac`` pixels;
overlays divide by the overview factor for display, and the export divides by ``fac`` then
applies the landmark-fit pixel->stage transform, exactly like every other overlay/export.
"""
from __future__ import annotations

from raman.targeting.targeting_common import _logger, _DOT_TARGET_SCREEN_PX, _reveal_folder
from raman.targeting import sensor_placement as _sp

from typing import TYPE_CHECKING as _TC   # declared mixin surface (targeting_surface)
if _TC:
    from raman.targeting.targeting_surface import _TargetingSurface as _Base
else:
    _Base = object

_SENSOR_AMBER = (240, 170, 20)      # selected-for-experiment cell highlight (distinct from purple/steel/grey)


class SensorPlacementMixin(_Base):
    # ======================================================================= #
    # Section build
    # ======================================================================= #
    def _build_sensor_placement_section(self, cov_layout):
        """Build the 'Optimal Sensor Placement' group and insert it into the coverage
        column AFTER Focal Z-Banding (before that section's trailing stretch)."""
        from qtpy.QtWidgets import (
            QGroupBox, QVBoxLayout, QHBoxLayout, QWidget, QLabel, QCheckBox,
            QPushButton, QDoubleSpinBox, QFormLayout)

        sp_cfg = dict((self._cfg.get("targeting", {}) or {}).get("sensor_placement", {}) or {})

        # runtime (not-persisted-directly) selection + last-generated grids
        self._sensor_selected_ids = []          # list[int] — the N picked cells (D1)
        self._sensor_grids = {}                 # {cid: [(x, y), ...]} last generated (px)
        self._sensor_grid_cache = {}            # (cid, spacing_px, margin_px, lattice, jitter) -> [(x,y)]

        grp = QGroupBox("Optimal Sensor Placement")
        grp.setCheckable(True)
        grp.setChecked(False)                   # collapsed by default (contents hide when unchecked)
        grp.setToolTip("A SEPARATE field-reconstruction experiment: a dense grid over N "
                       "cells in one focal band, exported at one Z. Not the normal export.")
        v = QVBoxLayout(grp)

        _help = QLabel("Dense per-cell grid for accuracy-vs-N field reconstruction. Pick N "
                       "cells in one focal band, choose a spacing, then export at the band's Z.")
        _help.setWordWrap(True)
        _help.setStyleSheet("font-size: 11px; color: #555;")
        v.addWidget(_help)

        # ---- band scope (reuses the Focal Z-Banding band list) --------------
        self._lbl_sensor_band = QLabel("")
        self._lbl_sensor_band.setWordWrap(True)
        self._lbl_sensor_band.setStyleSheet("font-size: 11px; color: #333;")
        v.addWidget(self._lbl_sensor_band)

        # ---- cell selection (a new mutually-exclusive click mode) -----------
        self._chk_sensor_select_mode = QCheckBox("Select cells (click on the image)")
        self._chk_sensor_select_mode.setToolTip(
            "When on, click cells to add/remove them from the experiment "
            "(amber = selected). Turns off the other click modes.")
        v.addWidget(self._chk_sensor_select_mode)
        _sel_row = QWidget(); _sel_h = QHBoxLayout(_sel_row)
        _sel_h.setContentsMargins(0, 0, 0, 0)
        self._lbl_sensor_sel = QLabel("0 cells selected")
        self._lbl_sensor_sel.setStyleSheet("font-size: 11px; color: #333;")
        _sel_h.addWidget(self._lbl_sensor_sel)
        _btn_clear = QPushButton("Clear Selection")
        _sel_h.addWidget(_btn_clear)
        v.addWidget(_sel_row)

        # ---- density + Z controls (form layout, spelled-out labels) ---------
        form = QFormLayout()
        self._sensor_spacing_spin = QDoubleSpinBox()
        self._sensor_spacing_spin.setRange(0.2, 50.0)
        self._sensor_spacing_spin.setSingleStep(0.5)
        self._sensor_spacing_spin.setValue(float(sp_cfg.get("grid_spacing_um", 3.0)))
        self._sensor_spacing_spin.setSuffix(" µm")
        self._sensor_spacing_spin.setKeyboardTracking(False)
        self._sensor_spacing_spin.setToolTip(
            "Lattice pitch (nearest-neighbour distance). Keep it above ~2× the laser "
            "spot so adjacent points are independent.")
        form.addRow("Grid spacing:", self._sensor_spacing_spin)

        self._sensor_margin_spin = QDoubleSpinBox()
        self._sensor_margin_spin.setRange(0.0, 20.0)
        self._sensor_margin_spin.setSingleStep(0.5)
        self._sensor_margin_spin.setValue(float(sp_cfg.get("grid_edge_margin_um", 1.5)))
        self._sensor_margin_spin.setSuffix(" µm")
        self._sensor_margin_spin.setKeyboardTracking(False)
        self._sensor_margin_spin.setToolTip(
            "Keep grid points this far inside the cell boundary (single-cell purity). "
            "NOTE: this erodes the periphery, which is scored/reconstructed less well.")
        form.addRow("Edge margin:", self._sensor_margin_spin)

        self._sensor_setz_spin = QDoubleSpinBox()
        self._sensor_setz_spin.setRange(-10000.0, 10000.0)
        self._sensor_setz_spin.setDecimals(2)
        self._sensor_setz_spin.setSingleStep(0.1)
        self._sensor_setz_spin.setValue(0.0)
        self._sensor_setz_spin.setSuffix(" µm")
        self._sensor_setz_spin.setKeyboardTracking(False)
        self._sensor_setz_spin.setToolTip(
            "The ONE focus Z for the whole experiment (all points share it — a focal band "
            "is one Z tolerance). Auto-filled from the selected band; editable.")
        form.addRow("Band set-Z:", self._sensor_setz_spin)
        v.addLayout(form)

        _btn_use_band_z = QPushButton("Use Selected Band's Z")
        _btn_use_band_z.setToolTip("Fill the set-Z above from the currently selected focal band.")
        v.addWidget(_btn_use_band_z)

        self._chk_sensor_region = QCheckBox("Colour grid by nuclear / cytoplasm")
        v.addWidget(self._chk_sensor_region)
        self._chk_sensor_show = QCheckBox("Show grid points")
        self._chk_sensor_show.setChecked(True)
        v.addWidget(self._chk_sensor_show)

        # ---- readouts -------------------------------------------------------
        self._lbl_sensor_counts = QLabel("")
        self._lbl_sensor_counts.setWordWrap(True)
        self._lbl_sensor_counts.setStyleSheet("font-size: 11px; color: #333;")
        v.addWidget(self._lbl_sensor_counts)
        self._lbl_sensor_budget = QLabel("")
        self._lbl_sensor_budget.setWordWrap(True)
        self._lbl_sensor_budget.setStyleSheet("font-size: 11px; color: #333;")
        v.addWidget(self._lbl_sensor_budget)
        # Pre-run PRECISION + strategy POWER: whether this many cells will yield a usefully tight result
        # BEFORE any acquisition time is spent (raman/analysis/sensor_power.py). Green when the expected
        # CI half-width clears the target.
        self._lbl_sensor_power = QLabel("")
        self._lbl_sensor_power.setWordWrap(True)
        self._lbl_sensor_power.setStyleSheet("font-size: 11px; color: #333;")
        v.addWidget(self._lbl_sensor_power)
        self._lbl_sensor_warn = QLabel("")
        self._lbl_sensor_warn.setWordWrap(True)
        self._lbl_sensor_warn.setStyleSheet("font-size: 11px; color: #b26a00;")
        v.addWidget(self._lbl_sensor_warn)

        # ---- export ---------------------------------------------------------
        self._btn_sensor_export = QPushButton("Export Sensor-Placement Grid")
        self._btn_sensor_export.setStyleSheet("font-weight: bold; padding: 6px;")
        self._btn_sensor_export.setToolTip(
            "Write ONE WITec point-list CSV of the dense grid at the band's set-Z, plus a "
            "manifest with the per-point planned positions. Separate from the normal export.")
        v.addWidget(self._btn_sensor_export)

        # ---- import (the return trip) --------------------------------------
        self._btn_sensor_import = QPushButton("Import Sensor-Placement Results")
        self._btn_sensor_import.setStyleSheet("padding: 6px;")
        self._btn_sensor_import.setToolTip(
            "Load the acquired Raman for the exported grid. Threads each point's TRUE grid position "
            "into the merge, so the Results → Field Reconstruction tab can run the accuracy-vs-N "
            "analysis on the real measured layout.")
        v.addWidget(self._btn_sensor_import)

        # ---- wiring ---------------------------------------------------------
        self._chk_sensor_select_mode.toggled.connect(self._toggle_sensor_select_mode)
        _btn_clear.clicked.connect(self._clear_sensor_selection)
        self._sensor_spacing_spin.valueChanged.connect(lambda *_a: self._debounce_sensor_preview())
        self._sensor_margin_spin.valueChanged.connect(lambda *_a: self._debounce_sensor_preview())
        self._chk_sensor_region.toggled.connect(lambda *_a: self._refresh_grid_preview())
        self._chk_sensor_show.toggled.connect(lambda *_a: self._refresh_grid_preview())
        _btn_use_band_z.clicked.connect(self._sensor_use_band_z)
        self._btn_sensor_export.clicked.connect(self._on_sensor_export)
        self._btn_sensor_import.clicked.connect(self._on_import_sensor_results)
        # Auto-fill the set-Z from a band click (the band list is shared with Focal Z-Banding).
        try:
            self._band_list.itemClicked.connect(lambda *_a: self._sensor_use_band_z(quiet=True))
        except Exception:
            _logger.debug("sensor-placement: band-list Z autofill not wired", exc_info=True)

        cov_layout.insertWidget(cov_layout.count() - 1, grp)
        self._grp_sensor = grp
        self._refresh_sensor_scope_label()
        self._refresh_sensor_labels()

    # ======================================================================= #
    # Cell-selection click mode
    # ======================================================================= #
    def _toggle_sensor_select_mode(self, on):
        self._state["sensor_select_mode"] = bool(on)
        if on:
            for _name in ("_chk_exclude_mode", "_chk_region_mode", "_chk_include_mode",
                          "_chk_blank_mode", "_chk_cell_edit", "_chk_nuc_edit", "_chk_band_click"):
                _m = getattr(self, _name, None)
                try:
                    if _m is not None:
                        _m.setChecked(False)
                except Exception:
                    _logger.debug("sensor-placement: unchecking sibling click mode failed", exc_info=True)
            self._log("Select-cells ON — click cells to add/remove them from the sensor-"
                      "placement experiment (amber = selected).")

    def _wire_sensor_mutual_exclusion(self):
        """Turning ON any sibling click mode turns the sensor-select mode OFF (the reverse
        of _toggle_sensor_select_mode). Connected LATE in open(), after every section's
        checkboxes exist, so it needs no edits to the sibling toggle handlers. Getattr-
        guarded; no signal loop (unchecking only fires toggled(False), which is a no-op)."""
        chk = getattr(self, "_chk_sensor_select_mode", None)
        if chk is None:
            return

        def _off(on):
            if on:
                try:
                    chk.setChecked(False)
                except Exception:
                    _logger.debug("sensor-placement: sibling-driven uncheck failed", exc_info=True)
        for _name in ("_chk_exclude_mode", "_chk_region_mode", "_chk_include_mode",
                      "_chk_blank_mode", "_chk_cell_edit", "_chk_nuc_edit", "_chk_band_click"):
            _sib = getattr(self, _name, None)
            if _sib is not None:
                try:
                    _sib.toggled.connect(_off)
                except Exception:
                    _logger.debug("sensor-placement: could not wire mutual exclusion for %s", _name)

    def _click_sensor_select(self, event):
        if event.double():
            return
        _vp = self._plot.plotItem.vb.mapSceneToView(event.scenePos())
        cell = self._pick_cell(float(_vp.x()), float(_vp.y()))
        if not cell:
            return
        cid = int(cell.get("id"))
        sel = list(self._sensor_selected_ids or [])
        if cid in sel:
            sel.remove(cid)
        else:
            sel.append(cid)
        self._sensor_selected_ids = sel
        self._commit_sensor_block()              # persist selection + mark dirty
        self._refresh_grid_preview()

    def _clear_sensor_selection(self):
        self._sensor_selected_ids = []
        self._sensor_grids = {}
        self._commit_sensor_block()
        self._refresh_grid_preview()
        self._log("Cleared the sensor-placement cell selection.")

    def _selected_sensor_cells(self):
        ids = set(int(i) for i in (self._sensor_selected_ids or []))
        return [c for c in (self._state.get("mosaic_cells") or []) if int(c.get("id", -1)) in ids]

    # ======================================================================= #
    # Grid generation + preview
    # ======================================================================= #
    def _sensor_scale_um_per_px(self):
        """The µm-per-px scale for the grid, from the LANDMARK FIT when available (the
        same scale the export transform uses — NOT ``state['um_per_px']``, which is None
        on a reopened committed well), else the scale in force, else None.

        It fell back to the hidden pixel-size widget until 2026-11-03, and never asked
        ``measurement_scale``. So with no scale at all the preview and the time budget were
        stated at the widget's 0.363 placeholder, and a fit standing without paired landmarks
        (a reopened committed well, or one measured in a sibling of the capture) lost to that
        placeholder: measured in the real window, 47 spectra where the same fit paired gives
        1,015. No preview is better than one nobody measured, and the export has always
        refused without three complete landmarks."""
        import numpy as _np
        from raman.imaging.image_scale import named_scale
        try:
            if self._corner_count() >= 3:
                pairs = self._read_stage_pairs()
                if pairs is not None:
                    from raman.imaging.landmark_fit import fit_pixel_to_stage as _fps
                    cal = _fps(_np.array(self._corner_pts(), dtype=float),
                               _np.array(pairs, dtype=float),
                               min_landmarks=int((self._cfg.get("targeting", {}) or {})
                                                 .get("landmark_min_count", 3)),
                               source_size=self._state["bf_img"].shape, auto_flip=True)
                    return abs(cal.transform.a)
        except Exception:
            _logger.debug("sensor-placement: landmark-fit scale unavailable; using the scale in force",
                          exc_info=True)
        return named_scale(self._state)

    def _refresh_sensor_after_scale_change(self):
        """The scale in force just changed, so the grid and the counts it gives did too.

        Called from ``_restate_scale_in_force``, so the grid refused on an image with no scale arrives by
        itself once there is one. Only a saved experiment redraws: a session open clears that block but not
        the runtime selection, and redrawing over it would paint the last well's cell ids on this one's."""
        if self._state.get("sensor_placement"):
            self._refresh_grid_preview()
        else:
            self._refresh_sensor_labels()

    def _sensor_config(self):
        """Read the grid config from the panel + resolve px via the landmark-fit scale.
        Returns ``(config_dict, scale_um_per_px_or_None)``."""
        scale = self._sensor_scale_um_per_px()
        spacing_um = float(self._sensor_spacing_spin.value())
        margin_um = float(self._sensor_margin_spin.value())
        cfg = {"spacing_um": spacing_um, "margin_um": margin_um,
               "lattice": str((self._cfg.get("targeting", {}) or {})
                              .get("sensor_placement", {}).get("lattice", "hex")),
               "jitter_frac": float((self._cfg.get("targeting", {}) or {})
                                    .get("sensor_placement", {}).get("grid_jitter_frac", 0.0)),
               "jitter_seed": 0}
        if scale:
            cfg["spacing_px"] = _sp.resolve_px(spacing_um, scale)
            cfg["margin_px"] = margin_um / scale
        else:
            cfg["spacing_px"] = None
            cfg["margin_px"] = None
        return cfg, scale

    def _regenerate_sensor_grids(self):
        """Regenerate grids for the selected cells (memoized per cell + geometry)."""
        cfg, scale = self._sensor_config()
        if not cfg.get("spacing_px"):
            self._sensor_grids = {}
            return cfg, scale
        key0 = (round(float(cfg["spacing_px"]), 4), round(float(cfg["margin_px"]), 4),
                cfg["lattice"], float(cfg["jitter_frac"]))
        grids = {}
        for c in self._selected_sensor_cells():
            cid = int(c.get("id"))
            ck = (cid,) + key0
            pts = self._sensor_grid_cache.get(ck)
            if pts is None:
                from raman.imaging import grid_sampling as _gs
                pts = _gs.grid_points_for_cell(
                    c.get("outline"), (c.get("x"), c.get("y")),
                    spacing_px=cfg["spacing_px"], edge_margin_px=cfg["margin_px"],
                    hexagonal=(cfg["lattice"] != "square"),
                    jitter_frac=cfg["jitter_frac"], jitter_seed=cfg["jitter_seed"])
                self._sensor_grid_cache[ck] = pts
            grids[cid] = pts
        self._sensor_grids = grids
        return cfg, scale

    def _debounce_sensor_preview(self):
        """Coalesce rapid spinner ticks into a single recompute (~150 ms)."""
        try:
            self._lbl_sensor_counts.setText("Updating preview…")
            self._qtimer.singleShot(150, self._refresh_grid_preview)
        except Exception:
            self._refresh_grid_preview()

    def _ensure_sensor_overlay(self):
        """Lazily create the two overlay scatter items (created here, not in the section
        builder, so it doesn't depend on the plot existing at build time)."""
        import pyqtgraph as _pg
        if getattr(self, "_sensor_grid_item", None) is None:
            self._sensor_grid_item = _pg.ScatterPlotItem(size=5, pen=None)
            self._sensor_grid_item.setZValue(8)
            self._plot.addItem(self._sensor_grid_item)
        if getattr(self, "_sensor_sel_item", None) is None:
            self._sensor_sel_item = _pg.ScatterPlotItem(
                size=float(_DOT_TARGET_SCREEN_PX) + 6.0, symbol="o",
                pen=_pg.mkPen(*_SENSOR_AMBER, width=2), brush=None)
            self._sensor_sel_item.setZValue(9)
            self._plot.addItem(self._sensor_sel_item)

    def _refresh_grid_preview(self):
        """Regenerate + redraw the grid overlay, the selected-cell rings, and the
        count/budget/warning labels. Safe before the plot exists (getattr-guarded)."""
        if getattr(self, "_plot", None) is None:
            return
        cfg, scale = self._regenerate_sensor_grids()
        try:
            self._ensure_sensor_overlay()
        except Exception:
            _logger.debug("sensor-placement: overlay items unavailable", exc_info=True)
            return
        import pyqtgraph as _pg
        from raman.core import layer_display as _lds
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1

        # selected-cell rings (amber) at centroids
        sel = self._selected_sensor_cells()
        self._sensor_sel_item.setData([float(c.get("x", 0)) / fac for c in sel],
                                      [float(c.get("y", 0)) / fac for c in sel])

        # grid dots, region-coloured to match _refresh_nucleus_points when requested
        show = bool(self._chk_sensor_show.isChecked())
        xs, ys, brs = [], [], []
        if show and self._sensor_grids:
            rp = (self._state.get("layer_display") or _lds.default_settings())["raman_points"]
            _bn = _pg.mkBrush(*rp["color_nuclear"], 220)
            _bc = _pg.mkBrush(*rp["color_cytoplasm"], 220)
            _bg = _pg.mkBrush(90, 200, 255, 210)     # default (region colouring off)
            regions = self._sensor_regions() if self._chk_sensor_region.isChecked() else None
            for cid, pts in self._sensor_grids.items():
                for k, (x, y) in enumerate(pts):
                    xs.append(float(x) / fac); ys.append(float(y) / fac)
                    if regions is not None:
                        brs.append(_bc if regions.get((int(cid), k)) == "cytoplasm" else _bn)
                    else:
                        brs.append(_bg)
        if xs:
            self._sensor_grid_item.setData(xs, ys, brush=brs)
        else:
            self._sensor_grid_item.setData([], [])
        self._sensor_grid_item.setVisible(show)

        self._refresh_sensor_scope_label()
        self._refresh_sensor_labels(cfg, scale)

    def _sensor_regions(self):
        """``{(cell_id, sub_idx): 'nuclear'|'cytoplasm'}`` for the current grids against
        the CURRENT nucleus mask (derived live — never a frozen tag)."""
        nm = self._state.get("nucleus_mask")
        if nm is None or not self._sensor_grids:
            return {}
        try:
            from raman.imaging import nucleus_points as _np_lbl
            positions = {}
            for cid, pts in self._sensor_grids.items():
                for k, (x, y) in enumerate(pts):
                    positions[(int(cid), int(k))] = (float(x), float(y))
            # Each cell's grid against its OWN nucleus (nucleus_link), judged against every cell.
            return _np_lbl.label_points(positions, nm, cells=self._state.get("mosaic_cells") or [])
        except Exception:
            _logger.debug("sensor-placement: region labelling skipped", exc_info=True)
            return {}

    # ======================================================================= #
    # Labels / readouts
    # ======================================================================= #
    def _refresh_sensor_scope_label(self):
        n = len(self._sensor_selected_ids or [])
        band = self._sensor_selected_band_index()
        z = float(self._sensor_setz_spin.value()) if getattr(self, "_sensor_setz_spin", None) else 0.0
        if band is None:
            self._lbl_sensor_band.setText(
                "No focal band selected — compute focal bands and click a band to set the Z.")
        else:
            self._lbl_sensor_band.setText(f"{n} cell(s) selected · band #{band:02d} · set-Z {z:+.2f} µm")
        if getattr(self, "_lbl_sensor_sel", None):
            self._lbl_sensor_sel.setText(f"{n} cell(s) selected")

    def _refresh_sensor_labels(self, cfg=None, scale=None):
        if getattr(self, "_lbl_sensor_counts", None) is None:
            return
        st = _sp.count_stats(self._sensor_grids)
        if cfg is None:
            cfg, scale = self._sensor_config()
        self._lbl_sensor_counts.setStyleSheet("font-size: 11px; color: %s;" % ("#333" if scale else "#aa4400"))
        if not scale or not st["total"]:
            if scale:
                said = "No grid points yet — select cells and set a spacing."
            else:
                from raman.imaging.image_scale import GIVE_A_SCALE_WORDS, no_named_scale_reason
                said = (f"No grid and no time budget: {no_named_scale_reason(self._state)}, so a spacing in µm "
                        f"cannot be turned into points on the image. {GIVE_A_SCALE_WORDS}")
            self._lbl_sensor_counts.setText(said)
            self._lbl_sensor_budget.setText("")
            if getattr(self, "_lbl_sensor_power", None):
                self._lbl_sensor_power.setText("")
            self._lbl_sensor_warn.setText("")
            return
        self._lbl_sensor_counts.setText(
            f"~{st['mean']:.0f} points/cell (min {st['min']}, max {st['max']} over "
            f"{st['n_cells']} cell(s)); {st['total']} spectra total.")

        integ = float(getattr(self, "_integration_spin", _Z()).value()) if getattr(self, "_integration_spin", None) else 5.0
        accum = int(getattr(self, "_accum_spin", _Z(1)).value()) if getattr(self, "_accum_spin", None) else 1
        from raman.core.acquisition_time import format_duration as _fd
        secs = _sp.grid_budget_s(st["total"], integ, accum)
        budget_min = float((self._cfg.get("targeting", {}) or {}).get("sensor_placement", {})
                           .get("default_time_budget_min", 120))
        mean_ppc = st["mean"] or 1
        n_fit = _sp.cells_within_budget(budget_min * 60.0, mean_ppc, integ, accum)
        self._lbl_sensor_budget.setText(
            f"At {integ:g} s/spot → {_fd(secs)} integration (lower bound; excludes stage "
            f"travel + refocus). Within {budget_min:g} min: ~{n_fit} cells at this density.")

        if getattr(self, "_lbl_sensor_power", None) is not None:
            txt, ok = self._sensor_power_text()
            self._lbl_sensor_power.setText(txt)
            self._lbl_sensor_power.setStyleSheet(
                "font-size: 11px; color: %s;" % ("#1a7f37" if ok else "#b26a00"))

        self._lbl_sensor_warn.setText(self._sensor_warning_text(cfg, st))

    def _sensor_power_text(self):
        """Pre-run precision + strategy-power line. Returns (text, is_ok) where is_ok means the expected
        CI half-width already clears the target at the current usable-cell count. n = the number of
        SELECTED cells whose grid will actually be scorable (>= the reconstruction's held-out
        requirement); a smaller grid is skipped by the analysis, so it must not inflate n here."""
        from raman.analysis import sensor_power as _pw
        from raman.analysis.field_reconstruction import FieldReconConfig as _FRC
        pcfg = _pw.power_config(self._cfg)
        frc = _FRC.from_config(self._cfg)
        need = int(frc.n_max) + int(frc.min_heldout)
        n = sum(1 for pts in (self._sensor_grids or {}).values() if len(pts) >= need)
        sd = float(pcfg["assumed_across_cell_sd"])
        target = float(pcfg["target_ci_halfwidth"])
        conf = float(pcfg["conf"])
        if n < 2:
            n_need = _pw.min_cells_for_halfwidth(sd, target, conf)
            return (f"Precision: need ≥2 scorable cells (≥{need} points each) to estimate a CI; "
                    f"~{n_need} cells give ±{target:g} on mean R² at assumed SD {sd:g}.", False)
        hw = _pw.ci_halfwidth(sd, n, conf)
        n_need = _pw.min_cells_for_halfwidth(sd, target, conf)
        power = _pw.paired_power(pcfg["assumed_strategy_gain"], pcfg["assumed_strategy_gain_sd"],
                                 n, pcfg["strategy_alpha"])
        n_pow = _pw.paired_min_cells_for_power(pcfg["assumed_strategy_gain"],
                                               pcfg["assumed_strategy_gain_sd"],
                                               pcfg["target_power"], pcfg["strategy_alpha"])
        ok = (hw == hw) and hw <= target       # hw==hw rejects NaN without importing numpy
        verdict = "usable" if ok else f"loose — for ±{target:g} aim for ≥{n_need} cells"
        return (f"Expected precision at n={n} scorable cell(s), assumed across-cell SD {sd:g}: "
                f"95% CI ±{hw:.3f} on mean R² ({verdict}). "
                f"Placement power (greedy vs random, assumed gain {pcfg['assumed_strategy_gain']:g}): "
                f"{power:.0%} at n={n} (≥{pcfg['target_power']:.0%} needs {n_pow} cells).", bool(ok))

    def _sensor_warning_text(self, cfg, st):
        warns = []
        spot = None
        try:
            spot = self._laser_spot_diam_um()
        except Exception:
            spot = None
        ratio = _sp.spot_ratio(cfg.get("spacing_um", 0.0), spot)
        if ratio is not None and ratio < 2.0:
            warns.append(f"⚠ Spacing is only {ratio:.1f}× the laser spot (Ø {spot:.2f} µm) — "
                         f"points below ~2× re-measure the same optical volume.")
        # adequacy: the ≥30-held-out-at-N≤15-20 requirement is PER CELL (§4), so key on the SPARSEST
        # cell — not the densest, which would silence the warning exactly when heterogeneity is worst.
        if st["min"] and st["min"] < 46:
            warns.append(f"⚠ Sparsest cell has only {st['min']} points — below the ~46 the plan wants "
                         f"per cell (test N≤15-20 with ≥30 held out). Lower the spacing or accept a lower N.")
        if st["min"] == 0 and st["n_cells"]:
            warns.append("⚠ Some selected cell(s) yield 0 grid points at this spacing/margin.")
        return "  ".join(warns)

    # ======================================================================= #
    # Focal-band Z sourcing (D4: one constant Z for the whole experiment)
    # ======================================================================= #
    def _sensor_selected_band_index(self):
        try:
            row = int(self._band_list.currentRow())
            return row if row >= 0 else None
        except Exception:
            return None

    def _sensor_use_band_z(self, *_a, quiet=False):
        """Fill the set-Z spinner from the currently selected focal band (§6 option a)."""
        # In review mode the band list is a read-only snapshot whose row indices do not map to the live
        # (possibly z0-renumbered) band_plan, so reading `plan.bands[row]` here would grab the wrong band's
        # Z. This handler is also wired to the list's itemClicked, so a stray click on a read-only row must
        # not silently move the sensor set-Z. Do nothing in review mode.
        if self._band_review_active():
            return
        z = None
        try:
            bp = self._state.get("band_plan")
            plan = bp.get("plan") if isinstance(bp, dict) else bp   # band_plan is {'plan': BandPlan, ...}
            row = self._sensor_selected_band_index()
            if plan is not None and row is not None and 0 <= row < len(plan.bands):
                z = float(plan.bands[row].set_z_um)
        except Exception:
            _logger.debug("sensor-placement: could not read the selected band's set-Z", exc_info=True)
        if z is not None:
            self._sensor_setz_spin.setValue(z)
            self._commit_sensor_block()
            if not quiet:
                self._log(f"Sensor-placement set-Z set to the selected band's Z ({z:+.2f} µm).")
        elif not quiet:
            self._log("Select a focal band first (compute bands, then click a band row).", color="orange")
        self._refresh_sensor_scope_label()

    # ======================================================================= #
    # Persistence (whole-value block write -> dirty; §5)
    # ======================================================================= #
    def _hydrate_sensor_from_block(self, block):
        """Rehydrate the runtime mirrors (_sensor_selected_ids / _sensor_grids) AND the panel
        widgets (set-Z / spacing / margin spinners, region toggle) from a restored persisted block.
        Without this, a reopened experiment's runtime fields stay empty, the preview shows nothing,
        and the NEXT _commit_sensor_block would rebuild an EMPTY block and silently overwrite the
        saved experiment. Signals are blocked so restoring a spinner does not fire the debounced
        preview / a premature commit. Getattr/try-guarded end to end."""
        if not isinstance(block, dict):
            return
        try:
            self._sensor_selected_ids = [int(i) for i in (block.get("selected_cell_ids") or [])]
            self._sensor_grids = _sp.grids_from_block(block)
            cfg = block.get("config") or {}
            for attr, val in (("_sensor_setz_spin", block.get("set_z_um")),
                              ("_sensor_spacing_spin", cfg.get("spacing_um")),
                              ("_sensor_margin_spin", cfg.get("margin_um"))):
                w = getattr(self, attr, None)
                if w is not None and val is not None:
                    w.blockSignals(True)
                    try:
                        w.setValue(float(val))
                    finally:
                        w.blockSignals(False)
            chk = getattr(self, "_chk_sensor_region", None)
            if chk is not None:
                chk.blockSignals(True)
                try:
                    chk.setChecked(bool(block.get("region_on")))
                finally:
                    chk.blockSignals(False)
        except Exception:
            _logger.debug("sensor-placement: hydrate-from-block skipped", exc_info=True)

    def _commit_sensor_block(self, exported=None):
        """Write the whole self-describing block back to state (whole-value write fires
        the dirty hook; a nested in-place mutation would not — H3).

        The frozen export snapshot (block['exported']) is preserved across ordinary preview/selection
        commits: pass ``exported`` only from the export handler; otherwise carry forward whatever the
        current state block holds, so a later preview at a different spacing can never overwrite the
        geometry the merge joins acquired spectra to."""
        if exported is None:
            _prior = self._state.get("sensor_placement")
            exported = _prior.get("exported") if isinstance(_prior, dict) else None
        cfg, _scale = self._sensor_config()
        try:
            from raman.core import sample_pts_cache as _spc
            seg_sig = _spc.seg_signature(self._state.get("mosaic_cells") or [])
        except Exception:
            seg_sig = None
        labels_sha = None
        try:
            from raman.session.session_io import labels_sha256 as _lsha
            import numpy as _np
            _lab = self._state.get("labels")
            if _lab is not None:
                labels_sha = _lsha(_np.ascontiguousarray(_lab))
        except Exception:
            labels_sha = None
        block = _sp.make_block(
            config=cfg, selected_ids=self._sensor_selected_ids,
            band_index=self._sensor_selected_band_index(),
            set_z_um=float(self._sensor_setz_spin.value()),
            grids=self._sensor_grids, seg_signature=seg_sig, labels_sha256=labels_sha,
            region_on=bool(getattr(self, "_chk_sensor_region", None)
                           and self._chk_sensor_region.isChecked()),
            exported=exported)
        self._state["sensor_placement"] = block           # whole-value -> dirty
        self._mark_dirty()

    # ======================================================================= #
    # Export (thin handler over the shared pure planner + shared pure guards)
    # ======================================================================= #
    def _on_sensor_export(self):
        msg = self._export_sensor_grid()
        self._log(msg, color=("red" if str(msg).startswith("ERROR")
                              else "gray" if str(msg).startswith("Cancelled") else "black"))
        if not (str(msg).startswith("ERROR") or str(msg).startswith("Cancelled")):
            _copies = self._state.get("witec_handoff") or []
            if _copies:                                # the grid WITec is given, shown selected (2026-10-20)
                from raman.targeting import targeting_common as _tc
                from raman.targeting.witec_folder import status_line as _wsl
                self._log(_wsl(_copies), color="gray")
                _tc.reveal_in_file_manager(_copies[0])
                return
            _reveal_folder(self._state.get("point_list_path"))

    def _on_import_sensor_results(self):
        """Import the acquired Raman for the exported sensor-placement grid — the return trip of the
        experiment, placed next to its export.

        It reuses ``_load_band_result`` (the ONE import entry point) ON PURPOSE: that loader threads the
        sensor-placement sidecar — each grid point's TRUE planned position — into the merge, which is
        exactly what the Field Reconstruction analysis reads. Blocked when no grid is loaded, because
        without the sidecar the import would silently fall back to a recomputed layout and the
        accuracy-vs-N result would be measured against the wrong positions. Afterwards it points the
        operator at where that analysis lives."""
        from raman.app import dialogs
        if not self._state.get("sensor_placement"):
            self._log("No sensor-placement grid is loaded in this session, so the import cannot attach "
                      "each point's planned position — export (or reopen) the grid first. Loading "
                      "without it would score the reconstruction against a recomputed layout.",
                      color="orange")
            return
        _f = dialogs.get_open_file(self, "Import sensor-placement results",
                                   filt="WITec export (*.csv *.txt)")
        if not _f:
            return
        _msg = str(self._load_band_result(_f))
        self._log("[sensor] " + _msg, color=("red" if _msg.startswith("ERROR") else "black"))
        if not _msg.startswith("ERROR"):
            self._log("Sensor-placement results imported. Open Results → Field Reconstruction to run "
                      "the accuracy-vs-N analysis — it reads each point's grid position from this import.")

    def _export_sensor_grid(self):
        """Export the dense grid as ONE WITec CSV at the band's constant set-Z (D4),
        plus a manifest carrying the per-point planned XY sidecar (§7). Reuses the pure
        planner ``plan_gated_targets`` and the pure guards — a thin handler, not a fork."""
        import os as _os
        import numpy as _np
        self._state.update(witec_handoff=[])            # this export's copy, never the previous one's
        cells = self._selected_sensor_cells()
        if not cells:
            return "ERROR: select ≥1 cell for the sensor-placement experiment first."
        if self._corner_count() < 3:
            return "ERROR: place ≥3 complete landmarks (pixel + stage) in Targeting Setup, then export."
        stage_pairs = self._read_stage_pairs()
        if stage_pairs is None:
            return "ERROR: fill in the stage coordinates for every placed landmark, then export."
        # The frame the landmark PIXELS are in — asked through the SAME owner the gated export uses
        # (``_landmark_frame_block``, on the acquisition mixin), so the two writers cannot drift apart
        # in what they read. This handler writes its own coordinate file from its own fit, so it has to
        # ask as well: none of the gates above or below can see a constant pixel offset (it is absorbed
        # by the fit's translation, leaving the RMS and the hull clip green while every written
        # coordinate is shifted). A session that declares a crop origin is exempt here for the same
        # reason it is there.
        _frame = self._landmark_frame_block()
        if _frame is not None:
            return f"ERROR: {_frame}"
        out_base = self._point_list_out_path()
        if not out_base:
            return "ERROR: set an Output CSV path in Targeting Setup."

        tcfg = self._cfg.get("targeting", {}) or {}
        try:
            from raman.imaging.landmark_fit import fit_pixel_to_stage as _fps
            cal = _fps(_np.array(self._corner_pts(), dtype=float),
                       _np.array(stage_pairs, dtype=float),
                       min_landmarks=int(tcfg.get("landmark_min_count", 3)),
                       source_size=self._state["bf_img"].shape, auto_flip=True)
        except Exception as exc:
            return f"ERROR: calibration failed — {exc}"
        max_rms = float(tcfg.get("landmark_max_rms_residual_um", 5.0))
        if float(cal.rms_residual_um) > max_rms:
            return (f"ERROR: fit RMS {cal.rms_residual_um:.2f} µm exceeds {max_rms:.1f} µm — "
                    f"recheck the landmark/coordinate with the largest residual before exporting.")

        # regenerate grids at the fitted scale so the exported geometry == the persisted plan
        scale = abs(cal.transform.a)
        spacing_px = _sp.resolve_px(float(self._sensor_spacing_spin.value()), scale)
        margin_px = float(self._sensor_margin_spin.value()) / scale
        lattice = str((tcfg.get("sensor_placement", {}) or {}).get("lattice", "hex"))
        jitter = float((tcfg.get("sensor_placement", {}) or {}).get("grid_jitter_frac", 0.0))
        grids = _sp.generate_grids(cells, spacing_px=spacing_px, edge_margin_px=margin_px,
                                   lattice=lattice, jitter_frac=jitter, jitter_seed=0)
        if not any(grids.values()):
            return "ERROR: no grid points fall inside the selected cells at this spacing/margin."

        from raman.core import landmarks as _lmk
        from raman.targeting.targeting_export import (
            plan_gated_targets as _pgt, export_needs_confirm as _enc)
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        hull = self._accuracy_region(cal)          # the accuracy region, not the hull (2026-10-02)
        plan = _pgt(cells, hull, {}, cal.transform, npts=0, tile_um=0.0, fac=fac,
                    sampler=_sp.grids_sampler(grids))
        if not plan.summary.n_cells_exported:
            if (plan.summary.n_matched
                    and plan.summary.n_dropped_outside_hull == plan.summary.n_matched):
                return (f"ERROR: every selected cell is beyond the {self._accuracy_limit_um():g} µm targeting "
                        f"accuracy limit — add landmarks nearer them, or raise the limit.")
            return "ERROR: all selected cells were dropped — nothing to export."
        if _enc(plan.summary):
            from raman.app import dialogs
            # dialogs.confirm takes (owner, text): the title it was also handed raised a TypeError
            # whenever a cell was dropped, so this confirm could never be answered.
            if not dialogs.confirm(
                    self._central,
                    f"{plan.summary.n_dropped_outside_hull} selected cell(s) are beyond the "
                    f"{self._accuracy_limit_um():g} µm targeting accuracy limit and will be DROPPED. Export the rest?",
                    destructive=True):
                return "Cancelled — no coordinates written."

        set_z = float(self._sensor_setz_spin.value())
        base, ext = _os.path.splitext(out_base)
        grid_csv = f"{base}_sensor_grid_z{set_z:+.2f}{ext}"
        from raman.targeting.pointlist_export import write_point_list_csv as _wplc
        _wplc(plan.files[0].targets, grid_csv)
        self._state["point_list_path"] = grid_csv

        # sidecar (name -> planned pixel xy + region snapshot + set_z) + persist the plan.
        # Set _sensor_grids to the FITTED-scale export grid FIRST, so the region snapshot is taken
        # against the exported grid, not a stale fallback-scale preview grid.
        self._sensor_grids = grids
        regions = self._sensor_regions()
        sidecar = _sp.sidecar_points(plan, grids, set_z_um=set_z, regions=regions)
        # Freeze the EXPORTED geometry into the block so a later preview at a different spacing cannot
        # re-map the acquired point names onto different positions (the merge joins to this snapshot).
        exported = _sp.exported_snapshot(grids, csv=grid_csv, set_z_um=set_z)
        self._commit_sensor_block(exported=exported)
        self._write_sensor_manifest(plan, base, grid_csv, sidecar, set_z, spacing_px, margin_px, lattice)
        self._hand_to_witec([grid_csv], kind="sensor")    # the grid only, into For WITec (2026-10-20)
        # The grid is now the round's point list, by name too (a reopen makes point_list_path a temp copy), so
        # Export Remaining names and supersedes as a grid (final review M3); and it is recorded among the files
        # handed to WITec, so its result is never read as an all-cells or band file's (export_record).
        from raman.targeting import export_record as _er
        self._state.update(
            last_point_list={"file": _os.path.basename(grid_csv), "band": None},
            **{_er.KEY: _er.appended(self._state.get(_er.KEY), [_er.entry(
                _os.path.basename(grid_csv), _er.SENSOR,
                {int(t.source_label) for t in plan.files[0].targets if t.kind == "cell"}, set_z=set_z)])})

        s = plan.summary
        return (f"Exported sensor-placement grid: {s.n_cells_exported} cell(s), "
                f"{s.n_cell_points} point(s) at set-Z {set_z:+.2f} µm → {_os.path.basename(grid_csv)}")

    def _write_sensor_manifest(self, plan, base, grid_csv, sidecar, set_z, spacing_px, margin_px, lattice):
        """Write ``{base}_sensor_grid.manifest.json`` with the additive sensor_placement
        block (no shared-schema bump). Best-effort — never blocks the CSV."""
        import os as _os, json as _json
        from raman.imaging import grid_sampling as _gs
        from raman.targeting.targeting_export import build_export_manifest as _bem
        try:
            block = {
                "block_schema_version": _sp.GRID_BLOCK_SCHEMA,
                "grid_algo_version": _gs.GRID_ALGO_VERSION,
                "set_z_um": float(set_z),
                "spacing_um": float(self._sensor_spacing_spin.value()),
                "spacing_px": float(spacing_px),
                "margin_um": float(self._sensor_margin_spin.value()),
                "margin_px": float(margin_px),
                "lattice": lattice,
                "grid_frame": "bf_overview_fac_px",
                "grid_units": "pixel",
                "selected_cell_ids": [int(i) for i in (self._sensor_selected_ids or [])],
                "points": sidecar,          # name -> {x, y, region, set_z_um}: the Phase-2 XY sidecar
            }
            manifest = _bem(
                plan, scope="sensor-placement grid", gates_meta=[],
                fiducial_labels=self._fiducial_labels(),
                output_files=[_os.path.basename(grid_csv)],
                timestamp=self._now_stamp(), git_commit=self._git_commit_stamp(),
                sensor_placement=block)
            # The limit the grid was clipped at, now that it is a setting (review of 2026-10-21).
            manifest["targeting_accuracy"] = self._accuracy_manifest()
            with open(f"{base}_sensor_grid.manifest.json", "w", encoding="utf-8") as _mf:
                _json.dump(manifest, _mf, indent=2)
        except Exception:
            _logger.warning("failed to write the sensor-placement manifest (CSV was still written)",
                            exc_info=True)


class _Z:
    """Tiny fallback stand-in for a spin box (value()) when a widget is absent in a
    reduced/headless build — keeps the budget readout from crashing."""
    def __init__(self, v=5.0):
        self._v = v

    def value(self):
        return self._v
