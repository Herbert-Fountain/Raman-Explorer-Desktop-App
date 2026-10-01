"""field_reconstruction_panel.py — the Results "Field Reconstruction" tab (Optimal Sensor
Placement, Phase 2).

A thin Qt shell over the pure ``field_reconstruction`` module. It wires the loaded
``MergedResult.sample_points`` (each spectrum's TRUE grid location, persisted in Phase 1) into
``provenance_from_cells(sample_points=...)`` and feeds the per-point spectra + provenance into the
kriging / nested-greedy / accuracy-vs-N analysis, then renders the §9 deliverable table + the
plateau sentence + the scientific-integrity caveats.

Following the app's convention, the heavy compute (GP fits over every cell) runs on a worker thread
via ``qt_worker.run_task``; every input is snapshotted on the main thread before scheduling, and the
compute half touches no Qt and no live state. main() keeps a thin delegator so the AnalysisPanel
injection mirrors the other four tabs (Ask / Clustering / Heatmap / Group Stats)."""

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton,
                            QCheckBox, QGroupBox, QTableWidget, QTableWidgetItem, QHeaderView,
                            QDoubleSpinBox, QFormLayout, QProgressBar, QScrollArea, QFrame)

import numpy as np
import pyqtgraph as pg

from raman.core.app_logging import get_logger as _get_logger
from raman.core import qt_worker as _qw
from raman.core.rgba_overlay import RGBA_LEVELS
from raman.analysis import sensor_power as _pw

_logger = _get_logger("field_recon_panel")

_INTRO = ("<b>Optimal Sensor Placement — how many Raman points per cell do we need?</b><br>"
          "Every selected cell was densely sampled once on a hex grid. Each sparse budget N is "
          "simulated by hiding measured points: a nested-greedy sequence orders the points, kriging "
          "is fit on the first N, and the reconstructed chemical field is scored on the held-out "
          "points. The headline is the plateau — beyond N points each added point barely improves "
          "R². This sets the standard sampling budget for every future cell.")

_CAVEATS = (
    "<ul style='margin-left:-20px;'>"
    "<li><b>Conditional on the grid pitch.</b> A single fixed hex spacing produces no point-pairs "
    "below the pitch, so structure finer than the spacing is unidentifiable — 'N points suffice' is "
    "conditional on that scale.</li>"
    "<li><b>Interior, not periphery.</b> The edge-margin erosion means every R²/RMSE is over the "
    "<i>eroded interior</i>; the cell periphery (the hardest reconstruction case) is neither sampled "
    "nor scored.</li>"
    "<li><b>Clustered sample.</b> Cells in one focal band lie on a constant-Z stripe, so the "
    "across-cell CI carries within-band variance only — it is silent about between-band / "
    "between-region heterogeneity.</li>"
    "<li><b>Independence floor.</b> A spacing below ~2× the laser-spot diameter re-measures the same "
    "optical volume (pseudo-replication that inflates apparent autocorrelation).</li>"
    "<li>R² near 0 or negative at N = 1–2 is <i>correct</i> (a one-point reconstruction is worse than "
    "predicting the cell mean), not a fault.</li>"
    "</ul>")

_COLS = ["N", "Mean R²", "Across-cell SD", "95% CI (bootstrap)",
         "Normalized RMSE", "Mean kriging SD", "Cells (n)"]


def _fmt(v, nd=3):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "—"
    return "—" if f != f else f"{f:.{nd}f}"


def _add_map_plot(glw, col, title):
    """A clean, image-oriented PlotItem in the maps GraphicsLayout: aspect-locked, Y-inverted so
    image row 0 is at the top, axes and mouse off (a figure panel, not an interactive plot)."""
    p = glw.addPlot(row=0, col=col)
    p.setTitle(title)
    p.setAspectLocked(True)
    p.getViewBox().invertY(True)
    p.hideAxis("left")
    p.hideAxis("bottom")
    p.getViewBox().setMouseEnabled(x=False, y=False)
    p.setMenuEnabled(False)
    return p


def _resolve_cmap(name):
    """Resolve a colormap name to a pyqtgraph ColorMap, preferring the matplotlib source so names the
    built-in source lacks (e.g. 'gray') still resolve instead of raising and silently falling to magma."""
    for src in ("matplotlib", None):
        try:
            return pg.colormap.get(name, source=src) if src else pg.colormap.get(name)
        except Exception:
            continue
    try:
        return pg.colormap.get("magma")
    except Exception:
        return pg.colormap.get("viridis")


def _rgba_from_field(raster, lo, hi, cmap):
    """RGBA (H, W, 4) uint8 of a scalar field: colormap-mapped over ``(lo, hi)``, and fully TRANSPARENT
    where the field is NaN (outside the cell) so masked pixels draw nothing rather than reading as the
    lowest intensity on the colorbar."""
    r = np.asarray(raster, dtype=float)
    finite = np.isfinite(r)
    span = (hi - lo) if (hi > lo) else 1.0
    norm = np.clip((np.where(finite, r, lo) - lo) / span, 0.0, 1.0)
    rgba = np.asarray(cmap.map(norm, mode="byte"))
    if rgba.ndim == 3 and rgba.shape[-1] == 3:       # an RGB colormap → append an alpha plane
        rgba = np.dstack([rgba, np.full(rgba.shape[:2], 255, dtype=rgba.dtype)])
    if rgba.ndim == 3 and rgba.shape[-1] == 4:
        rgba[..., 3] = np.where(finite, 255, 0).astype(rgba.dtype)
    return rgba


def build_field_reconstruction_widget(ctx=None, *, _explore_source, _targeting_bridge, cfg,
                                      _label_css=None):
    """Build the Field Reconstruction tab. ``ctx`` is the Results analysis context (unused for data
    here — the per-point spectra come from the Explore art and the grid positions from the loaded
    session), kept in the signature to mirror the sibling builders."""
    # The tab is tall — the deliverable table, the caveats, and the single-cell map picker + output
    # stack up — so wrap the content in a scroll area; otherwise the lower controls (cell picker,
    # shifts, Show Map, the maps) are unreachable in a short window. `w` stays the returned widget.
    w = QScrollArea()
    w.setWidgetResizable(True)                # the content follows the viewport width, grows in Y
    w.setFrameShape(QFrame.Shape.NoFrame)
    _content = QWidget()
    w.setWidget(_content)
    lay = QVBoxLayout(_content)

    intro = QLabel(_INTRO)
    intro.setWordWrap(True)
    intro.setStyleSheet("color:#222; padding:2px 2px 6px 2px;")
    lay.addWidget(intro)

    controls = QWidget()
    crow = QHBoxLayout(controls)
    crow.setContentsMargins(0, 0, 0, 0)
    strat_combo = QComboBox()
    for _name, _key in (("Greedy (mutual information)", "greedy"),
                        ("Maximin (space-filling)", "maximin"),
                        ("Random", "random")):
        strat_combo.addItem(_name, _key)
    strat_combo.wheelEvent = lambda e: e.ignore()
    compare_chk = QCheckBox("Compare greedy vs random")
    compare_chk.setChecked(True)
    compare_chk.setToolTip("Also run a random ordering on the SAME cells and score the placement "
                           "advantage, paired per cell (adds compute time).")
    run_btn = QPushButton("Compute Reconstruction")
    crow.addWidget(QLabel("Point ordering:"))
    crow.addWidget(strat_combo)
    crow.addWidget(compare_chk)
    crow.addWidget(run_btn)
    crow.addStretch(1)
    lay.addWidget(controls)

    status = QLabel("Press “Compute reconstruction” to run the accuracy-vs-N analysis "
                    "on the loaded dense-grid acquisition.")
    status.setWordWrap(True)
    status.setStyleSheet("color:#333; padding:2px;")
    lay.addWidget(status)

    busy_bar = QProgressBar()
    busy_bar.setObjectName("field_recon_busy")
    busy_bar.setRange(0, 0)                 # indeterminate "working…" marquee: the compute is opaque
    busy_bar.setTextVisible(False)          # (a subprocess) so there is no percentage to report
    busy_bar.setMaximumHeight(6)
    busy_bar.setVisible(False)
    lay.addWidget(busy_bar)

    plateau_lbl = QLabel("")
    plateau_lbl.setWordWrap(True)
    plateau_lbl.setStyleSheet("color:#111; font-weight:bold; padding:4px 2px;")
    plateau_lbl.setVisible(False)
    lay.addWidget(plateau_lbl)

    table = QTableWidget(0, len(_COLS))
    table.setHorizontalHeaderLabels(_COLS)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QTableWidget.NoEditTriggers)
    table.setSelectionMode(QTableWidget.NoSelection)
    try:
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    except Exception:
        _logger.debug("table header stretch mode unavailable", exc_info=True)
    table.setMinimumHeight(200)
    lay.addWidget(table)

    extra_lbl = QLabel("")
    extra_lbl.setWordWrap(True)
    extra_lbl.setStyleSheet("color:#444; padding:2px;")
    lay.addWidget(extra_lbl)

    # Precision (is this many cells enough?) + the greedy-vs-random placement advantage, both computed
    # from the MEASURED cells at the plateau/knee — the empirical counterpart of the pre-run readout.
    precision_lbl = QLabel("")
    precision_lbl.setWordWrap(True)
    precision_lbl.setStyleSheet("color:#111; padding:2px;")
    precision_lbl.setVisible(False)
    lay.addWidget(precision_lbl)
    strategy_lbl = QLabel("")
    strategy_lbl.setWordWrap(True)
    strategy_lbl.setStyleSheet("color:#333; padding:2px;")
    strategy_lbl.setVisible(False)
    lay.addWidget(strategy_lbl)

    save_row = QWidget()
    srow = QHBoxLayout(save_row)
    srow.setContentsMargins(0, 0, 0, 0)
    # No "Save Result → Session" button: the result is stored in the session state the moment it is
    # computed (below), which marks the session dirty so the MAIN Save icon writes it to disk like every
    # other edit. A separate button that copied it into memory and said "saved to session" read as done
    # while the title still said "Unsaved changes".
    csv_btn = QPushButton("Export Table CSV")
    csv_btn.setEnabled(False)
    srow.addWidget(csv_btn)
    srow.addStretch(1)
    lay.addWidget(save_row)

    caveat_box = QGroupBox("What This Measures")
    caveat_box.setCheckable(True)
    caveat_box.setChecked(False)
    _cbl = QVBoxLayout(caveat_box)
    _cav = QLabel(_CAVEATS)
    _cav.setWordWrap(True)
    _cav.setStyleSheet("color:#333; font-size:12px;")
    _cbl.addWidget(_cav)
    _cav.setVisible(False)
    caveat_box.toggled.connect(_cav.setVisible)
    lay.addWidget(caveat_box)

    # --- Single-cell chemical map: a per-cell heatmap of ANY Raman shift the operator types --------
    map_group = QGroupBox("Single-Cell Chemical Map")
    _mg = QVBoxLayout(map_group)
    map_intro = QLabel(
        "Pick a cell that was used in the reconstruction and one or more Raman shifts. Each panel "
        "krige-interpolates the measured intensity at that shift across the cell's sampled grid "
        "points; pixels outside the cell are left transparent, and values near the edge are "
        "extrapolated beyond the sampled interior. This visualizes the acquired points — a single "
        "wavenumber's intensity on the preprocessed spectra, not a biomolecule-specific quantity — "
        "and the axes are image pixels (these wells have no landmark calibration, so there is no "
        "physical scale bar).")
    map_intro.setWordWrap(True)
    map_intro.setStyleSheet("color:#444; padding:2px;")
    _mg.addWidget(map_intro)

    pick_hint = QLabel("Click a cell used in the reconstruction (green markers) to map it.")
    pick_hint.setWordWrap(True)
    pick_hint.setStyleSheet("color:#333; padding:2px;")
    _mg.addWidget(pick_hint)

    pick_plot = pg.PlotWidget()
    pick_plot.setObjectName("cell_map_pick_plot")
    pick_plot.setMinimumHeight(200)
    pick_plot.setBackground("w")
    pick_plot.setMenuEnabled(False)
    pick_plot.setAspectLocked(True)
    pick_plot.getViewBox().invertY(True)                 # image orientation: row 0 at the top
    pick_bf = pg.ImageItem(axisOrder="row-major")
    pick_plot.addItem(pick_bf)
    pick_dots = pg.ScatterPlotItem(size=14, symbol="o", pen=pg.mkPen("k", width=1),
                                   brush=pg.mkBrush(60, 200, 90, 190))   # the mappable cells
    pick_plot.addItem(pick_dots)
    pick_sel = pg.ScatterPlotItem(size=24, symbol="o", pen=pg.mkPen(255, 140, 0, width=3),
                                  brush=pg.mkBrush(0, 0, 0, 0))          # the current selection ring
    pick_plot.addItem(pick_sel)
    _mg.addWidget(pick_plot)

    band_hint = QLabel("Drag the band window on the spectrum to choose the Raman shift to map — the "
                       "plot is the selected cell's mean spectrum, so you can see whether the band "
                       "sits on real signal or noise.")
    band_hint.setWordWrap(True)
    band_hint.setStyleSheet("color:#333; padding:2px;")
    _mg.addWidget(band_hint)

    spec_plot = pg.PlotWidget()
    spec_plot.setObjectName("cell_map_spec_plot")
    spec_plot.setMinimumHeight(150)
    spec_plot.setBackground("w")
    spec_plot.setMenuEnabled(False)
    spec_plot.setLabel("bottom", "Raman shift (cm⁻¹)")
    spec_plot.setLabel("left", "Intensity (a.u.)")
    spec_curve = spec_plot.plot([], [], pen=pg.mkPen((40, 40, 40), width=1))
    band_region = pg.LinearRegionItem(values=(2892.0, 2908.0),
                                      brush=pg.mkBrush(60, 120, 220, 60),
                                      hoverBrush=pg.mkBrush(60, 120, 220, 100))
    band_region.setZValue(10)
    spec_plot.addItem(band_region)
    _mg.addWidget(spec_plot)

    _mform = QFormLayout()
    cell_combo = QComboBox()
    cell_combo.setObjectName("cell_map_cell_combo")
    cell_combo.wheelEvent = lambda e: e.ignore()
    center_spin = QDoubleSpinBox()
    center_spin.setObjectName("cell_map_center_spin")
    center_spin.setRange(0.0, 100000.0)          # widened to the measured axis when a spectrum loads
    center_spin.setDecimals(1)
    center_spin.setSingleStep(10.0)
    center_spin.setValue(2900.0)
    center_spin.setSuffix(" cm⁻¹")
    center_spin.wheelEvent = lambda e: e.ignore()
    center_spin.setToolTip("The band centre. Drag the band window on the spectrum above, or set it here.")
    hw_spin = QDoubleSpinBox()
    hw_spin.setObjectName("cell_map_hw_spin")
    hw_spin.setRange(0.0, 200.0)
    hw_spin.setValue(8.0)
    hw_spin.setSingleStep(1.0)
    hw_spin.setSuffix(" cm⁻¹")
    hw_spin.wheelEvent = lambda e: e.ignore()
    hw_spin.setToolTip("Half-window averaged around the centre (± cm⁻¹). A few bins tame noise; 0 "
                       "uses the single nearest bin.")
    cmap_combo = QComboBox()
    cmap_combo.setObjectName("cell_map_cmap_combo")
    for _cn in ("magma", "inferno", "viridis", "plasma", "cividis", "turbo", "gray"):
        cmap_combo.addItem(_cn)
    cmap_combo.wheelEvent = lambda e: e.ignore()
    _mform.addRow("Cell:", cell_combo)
    _mform.addRow("Band center (cm⁻¹):", center_spin)
    _mform.addRow("Band half-window:", hw_spin)
    _mform.addRow("Colormap:", cmap_combo)
    _mg.addLayout(_mform)

    map_btn = QPushButton("Show Map")
    _mbtn_row = QHBoxLayout()
    _mbtn_row.setContentsMargins(0, 0, 0, 0)
    _mbtn_row.addWidget(map_btn)
    _mbtn_row.addStretch(1)
    _mg.addLayout(_mbtn_row)

    map_status = QLabel("Compute the reconstruction first, then pick a cell to map.")
    map_status.setObjectName("cell_map_status")
    map_status.setWordWrap(True)
    map_status.setStyleSheet("color:#333; padding:2px;")
    _mg.addWidget(map_status)

    map_glw = pg.GraphicsLayoutWidget()
    map_glw.setObjectName("cell_map_glw")
    map_glw.setMinimumHeight(300)
    _mg.addWidget(map_glw, 1)

    map_group.setEnabled(False)
    lay.addWidget(map_group, 1)

    # Snapshot of what the click picker needs (filled on each compute): the label image, the mappable
    # cells' centroids, and the used-cell id set. All in the full-res mosaic pixel frame.
    _pick = {"labels": None, "centroids": {}, "used": set()}

    def _render(rows, sentence, res):
        table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            lo, hi = r.get("ci", (float("nan"), float("nan")))
            ci_txt = (f"{_fmt(lo, 2)} – {_fmt(hi, 2)}"
                      if lo == lo and hi == hi else "—")
            cells = [str(int(r["N"])), _fmt(r["mean_r2"]), _fmt(r["sd"]), ci_txt,
                     _fmt(r["nrmse"]), _fmt(r["mean_sd"]), str(int(r["n_cells"]))]
            for j, txt in enumerate(cells):
                it = QTableWidgetItem(txt)
                it.setTextAlignment(Qt.AlignCenter)
                table.setItem(i, j, it)
        if sentence:
            plateau_lbl.setText(sentence)
            plateau_lbl.setVisible(True)
        else:
            plateau_lbl.setVisible(False)
        # Secondary reporting: worst PCA component + the interpretable band, at the top N present.
        if rows:
            top = rows[-1]
            extra_lbl.setText(
                f"At N={int(top['N'])}: worst PCA component R² = {_fmt(top.get('worst_component_r2'))}, "
                f"CH-stretch band R² = {_fmt(top.get('band_r2'))}. Headline = mean R² across the 3 "
                f"pooled-PCA components; the cell is the unit of replication "
                f"(2000-resample bootstrap CI).")
        else:
            extra_lbl.setText("")

    _last = {"payload": None, "csv": None}

    def _reference_N(res, rows, primary):
        """The budget N at which to report PRECISION: the plateau knee (the operating budget) when
        finite and scored, else the largest table row present. Keyed off the PRIMARY strategy the
        operator actually ran — not a hardcoded 'greedy'."""
        agg = res.aggregate.get(primary, {})
        knee = agg.get("plateau", {}).get("mean_knee", float("nan"))
        if knee == knee:
            k = int(round(knee))
            if k in agg.get("per_n", {}):
                return k
        present = [r["N"] for r in rows]
        return present[-1] if present else None

    def _summarize_and_save(res, rows, sentence, primary, comp):
        """Empirical precision (at the operating-budget knee) + the placement advantage (at the N where
        it is LARGEST, not the plateau where it vanishes), then stash the JSON payload + CSV. Everything
        is keyed off the operator's SELECTED primary strategy and its comparison partner."""
        pcfg = _pw.power_config(cfg)
        conf, target = float(pcfg["conf"]), float(pcfg["target_ci_halfwidth"])
        min_stop = int(pcfg["min_cells_for_stop"])
        boot, seed = int(res.config.bootstrap_n), int(res.config.seed)
        ref_N = _reference_N(res, rows, primary)
        primary_r2 = fr_mod().per_cell_headline_at_N(res, primary, ref_N) if ref_N else np.zeros(0)
        prec = _pw.empirical_precision(primary_r2, conf, boot, seed)
        strat = None
        gain_N = None
        if prec["n"] >= 2:
            hw = prec["halfwidth"]
            met, kind = _pw.precision_verdict(hw, prec["n"], target, min_stop)
            if kind == "met":
                proj = "Precision target met — you could stop here."
            elif kind == "too_few":
                # A tight CI at tiny n is luck, not precision — the SD estimate itself is unreliable.
                proj = (f"Only {prec['n']} cells — too few to judge precision reliably; keep acquiring "
                        f"(aim for ≥{min_stop}).")
            else:
                need = _pw.cells_needed_projection(prec["n"], hw, target)
                proj = f"For ±{target:g} you would need ~{need} cells (have {prec['n']})."
            precision_lbl.setText(f"Precision at N={ref_N}: 95% CI ±{_fmt(hw)} on mean R² "
                                  f"(n={prec['n']} cells). {proj}")
            precision_lbl.setStyleSheet("color:%s; padding:2px;" % ("#1a7f37" if met else "#b26a00"))
            precision_lbl.setVisible(True)
        else:
            precision_lbl.setVisible(False)
        if comp is not None:
            gain_N = fr_mod().peak_gain_N(res, primary, comp) or ref_N
            a = fr_mod().per_cell_headline_at_N(res, primary, gain_N)
            b = fr_mod().per_cell_headline_at_N(res, comp, gain_N)
            strat = _pw.empirical_paired_gain(a, b, conf, boot, seed)
            strat["N"] = gain_N
            lo, hi = strat["ci"]
            sig = "significant" if strat["significant"] else "not significant"
            strategy_lbl.setText(
                f"Placement advantage ({primary} − {comp}), largest at N={gain_N}: "
                f"Δ={strat['mean_gain']:+.3f} [95% CI {lo:+.3f}, {hi:+.3f}], {sig} "
                f"(paired across {strat['n']} cells; the advantage is greatest in the sparse-budget "
                f"regime and shrinks toward the plateau).")
            strategy_lbl.setVisible(True)
        else:
            strategy_lbl.setVisible(False)
        _last["payload"] = _build_payload(res, rows, sentence, ref_N, prec, strat, primary)
        _last["csv"] = fr_mod().deliverable_csv(res, primary)
        # Everything the tab needs to REDRAW itself on reopen without recomputing: the cells for the
        # single-cell map picker, the CSV, and the rendered summary lines (so the restore reproduces
        # exactly what a live compute showed, not a re-derivation from the raw stats).
        _last["payload"]["used_cell_ids"] = [int(c) for c in res.used_cell_ids]
        _last["payload"]["csv"] = _last["csv"]
        _last["payload"]["extra_text"] = extra_lbl.text()
        _last["payload"]["precision_text"] = precision_lbl.text() if precision_lbl.isVisible() else ""
        _last["payload"]["strategy_text"] = strategy_lbl.text() if strategy_lbl.isVisible() else ""
        # Store the result in the session state ON COMPUTE. `field_reconstruction_result` is a savable
        # key, so this assignment marks the session dirty (title -> "Unsaved changes") and the main Save
        # icon writes it to disk — the normal save flow, no separate button.
        stt = getattr(_targeting_bridge, "state", None)
        if stt is not None:
            stt["field_reconstruction_result"] = _last["payload"]
            status.setText(status.text()
                           + "  ✓ stored — press the Save icon to write it to the session file.")
        csv_btn.setEnabled(True)

    def _run(*_a):
        # Snapshot every input on the MAIN thread — the compute runs on a worker and must touch no Qt
        # and no live state (qt_worker.run_task convention).
        try:
            art = _explore_source.get_art() or {}
        except Exception:
            _logger.warning("field-recon: could not read Explore art", exc_info=True)
            art = {}
        point_spectra = art.get("point_spectra") or {}
        wn = art.get("wn")
        st = getattr(_targeting_bridge, "state", None) or {}
        br = st.get("band_results")
        sample_points = getattr(br, "sample_points", None) if br is not None else None
        labels = st.get("labels")
        nucleus = st.get("nucleus_mask")
        mosaic = st.get("mosaic_cells") or []
        strategy = strat_combo.currentData() or "greedy"
        compare = "random" if (compare_chk.isChecked() and strategy != "random") else None

        if not point_spectra or wn is None:
            status.setText("No per-point Raman spectra loaded. Load a session + band results in "
                           "Targeting Setup, then reopen Results.")
            return
        if not sample_points:
            status.setText("The loaded session has no persisted per-point grid positions. This tab "
                           "needs a dense-grid Optimal Sensor Placement acquisition (Phase-1 "
                           "sensor-placement export).")
            return

        _cfg = cfg
        # A new run invalidates the previous result's CSV until this one finishes; the stored session
        # result is overwritten when the new compute reaches _summarize_and_save.
        csv_btn.setEnabled(False)

        def _compute():
            # Run in a SEPARATE PROCESS (its own GIL) so the CPU-bound GP fits can't starve the GUI —
            # the run_task thread blocks in subprocess.run, which releases the GIL, so zooming Target
            # Setup while this runs stays responsive. Falls back to in-process if a child can't run.
            from raman.analysis.field_reconstruction_worker import compute_reconstruction
            return compute_reconstruction(dict(
                point_spectra=point_spectra, wavenumbers=wn, sample_points=sample_points,
                labels=labels, nucleus_mask=nucleus, mosaic_cells=mosaic, cfg_dict=_cfg,
                strategy=strategy, compare=compare))

        def _error(_e):
            busy_bar.setVisible(False)
            status.setText(f"Reconstruction failed: {_e}")

        def _display(bundle):
            busy_bar.setVisible(False)
            res, rows, sentence = bundle
            _populate_cells(res.used_cell_ids)   # cells with enough located points = mappable cells
            n_used = res.n_cells_used
            n_skip = res.n_cells_skipped
            if n_used == 0:
                status.setText(
                    f"No cell had enough located grid points for the reconstruction "
                    f"(need ≥ {res.config.n_max + res.config.min_heldout} points/cell; "
                    f"{n_skip} cell(s) skipped). This analysis requires a dense-grid "
                    f"sensor-placement acquisition (36–50+ points/cell).")
                _render([], "", res)
                precision_lbl.setVisible(False)
                strategy_lbl.setVisible(False)
                return
            status.setText(
                f"{res.strategies[0]} ordering · {n_used} cell(s) used"
                + (f", {n_skip} skipped (too few grid points)" if n_skip else "")
                + f" · {res.n_points_used} located points"
                + (f", {res.n_points_dropped_no_xy} dropped without a position"
                   if res.n_points_dropped_no_xy else "")
                + f" · targets: {', '.join(res.target_names)}.")
            _render(rows, sentence, res)
            try:
                primary = res.strategies[0]
                comp = res.strategies[1] if len(res.strategies) > 1 else None
                _summarize_and_save(res, rows, sentence, primary, comp)
            except Exception:
                _logger.warning("field-recon: precision/strategy summary failed", exc_info=True)

        busy_bar.setVisible(True)            # show the marquee for the duration of the compute
        _qw.run_task(_compute, on_done=_display, on_error=_error,
                     group="field-recon", name="field-recon",
                     busy=(run_btn, status, "Kriging + nested-greedy over each cell…"))

    def _export_csv(*_a):
        if not _last.get("csv"):
            return
        from qtpy.QtWidgets import QFileDialog
        path, _f = QFileDialog.getSaveFileName(w, "Export deliverable table",
                                               "field_reconstruction.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(_last["csv"])
            status.setText(status.text() + f"  ✓ CSV → {path}")
        except OSError as _e:
            status.setText(f"CSV export failed: {_e}")

    def _populate_cells(used_cell_ids):
        """Fill the dropdown AND the clickable canvas with the cells that had enough located grid points
        (the mappable cells) and enable the section. Signals are blocked so populating never auto-fires a
        render — the operator selects by clicking a cell (or the dropdown)."""
        used = [int(c) for c in (used_cell_ids or [])]
        cell_combo.blockSignals(True)
        cell_combo.clear()
        for cid in used:
            cell_combo.addItem(f"Cell {cid}", cid)
        cell_combo.blockSignals(False)
        st = getattr(_targeting_bridge, "state", None) or {}
        used_set = set(used)
        centroids = {}
        for c in (st.get("mosaic_cells") or []):
            cid, cx, cy = c.get("id"), c.get("x"), c.get("y")
            if cid in used_set and cx is not None and cy is not None:
                centroids[int(cid)] = (float(cx), float(cy))
        _pick["labels"] = st.get("labels")
        _pick["centroids"] = centroids
        _pick["used"] = used_set
        _draw_picker(st.get("bf_img"), st.get("bf_base_levels"), centroids)
        _load_spectrum(None)                       # pooled mean behind the band window until a cell is picked
        has = len(used) > 0
        map_group.setEnabled(has)
        map_glw.clear()
        map_status.setText("Click a cell (or use the dropdown), then drag the band window to map it."
                           if has else "No cell had enough located grid points to map.")

    def _draw_picker(bf_img, bf_levels, centroids):
        """Draw a brightfield overview (a downsampled image mapped onto the full-res coordinate box) with
        a green marker on each mappable cell, so the operator can click a cell to select it."""
        pick_sel.clear()
        if bf_img is not None:
            try:
                bf = np.asarray(bf_img)
                H, W = int(bf.shape[0]), int(bf.shape[1])
                ds = max(1, int(np.ceil(max(H, W) / 1600.0)))
                ov = np.ascontiguousarray(bf[::ds, ::ds]) if ds > 1 else bf
                if bf_levels:
                    pick_bf.setImage(ov, levels=(float(bf_levels[0]), float(bf_levels[1])),
                                     autoLevels=False)
                else:
                    pick_bf.setImage(ov)
                pick_bf.setRect(0.0, 0.0, float(W), float(H))
                pick_bf.setVisible(True)
            except Exception:
                pick_bf.setVisible(False)
                _logger.debug("cell-map picker brightfield overview failed", exc_info=True)
        else:
            pick_bf.setVisible(False)
        if centroids:
            xs = [pos[0] for pos in centroids.values()]
            ys = [pos[1] for pos in centroids.values()]
            pick_dots.setData(xs, ys, data=list(centroids.keys()))
            padx = max(20.0, (max(xs) - min(xs)) * 0.25 + 20.0)
            pady = max(20.0, (max(ys) - min(ys)) * 0.25 + 20.0)
            pick_plot.getViewBox().setRange(xRange=(min(xs) - padx, max(xs) + padx),
                                            yRange=(min(ys) - pady, max(ys) + pady), padding=0.0)
        else:
            pick_dots.setData([], [])

    def _select_cell(cid):
        """Make ``cid`` the selected cell (drives the dropdown, which renders via _on_cell_changed)."""
        if cid is None:
            return
        i = cell_combo.findData(int(cid))
        if i < 0:
            return
        if i == cell_combo.currentIndex():
            _on_cell_changed()          # same index emits no signal — render explicitly
        else:
            cell_combo.setCurrentIndex(i)

    def _on_cell_changed(*_a):
        cid = cell_combo.currentData()
        pos = _pick["centroids"].get(int(cid)) if cid is not None else None
        if pos is not None:
            pick_sel.setData([pos[0]], [pos[1]])
        else:
            pick_sel.clear()
        _load_spectrum(cid)                        # show this cell's mean spectrum behind the band window
        _render_maps()

    def _on_dot_clicked(_scatter, points, *_a):    # pyqtgraph passes (scatter, points, event)
        if points:
            try:
                _select_cell(int(points[0].data()))
            except (TypeError, ValueError):
                _logger.debug("cell-map dot click carried no cell id", exc_info=True)

    def _on_scene_click(ev):
        try:
            if ev.button() != Qt.LeftButton:
                return
            pt = pick_plot.getViewBox().mapSceneToView(ev.scenePos())
            try:
                if len(pick_dots.pointsAt(pt)):
                    return              # a marker was clicked — let sigClicked handle it (no double pick)
            except Exception:
                pass
            from raman.analysis.cell_field_map import pick_used_cell
            cid = pick_used_cell(_pick["labels"], _pick["centroids"], _pick["used"],
                                 float(pt.x()), float(pt.y()))
            if cid is not None:
                _select_cell(cid)
        except Exception:
            _logger.debug("cell-map scene click failed", exc_info=True)

    def _draw_maps(bundle, cid, bf_img, bf_levels, cname):
        """Render the brightfield reference (if available) + one heatmap panel per shift, each with a
        static colorbar. Outside-cell pixels are drawn TRANSPARENT (RGBA alpha 0), so masked pixels
        read as empty rather than as the lowest intensity on the scale."""
        map_glw.clear()
        if bundle is None:
            map_status.setText(f"Cell {cid}: no located grid points to interpolate.")
            return
        fields = bundle.get("fields") or []
        oob = bundle.get("out_of_coverage") or []
        wlo, whi = bundle.get("wn_range") or (None, None)
        oob_txt = ""
        if oob:
            _rng = f" [{wlo:g}–{whi:g} cm⁻¹]" if wlo is not None else ""
            oob_txt = ("  " + ", ".join(f"{c:g}" for c in oob)
                       + f" cm⁻¹ outside the measured range{_rng} — skipped.")
        if not fields:
            map_status.setText(f"Cell {cid}: nothing to map."
                               + (oob_txt or "  Enter at least one Raman shift."))
            return
        cmap = _resolve_cmap(cname)
        y0, y1, x0, x1 = bundle["bbox"]
        col = 0
        if bf_img is not None:
            try:
                crop = np.ascontiguousarray(np.asarray(bf_img)[y0:y1, x0:x1])
                p = _add_map_plot(map_glw, col, "Brightfield")
                bf_item = pg.ImageItem(axisOrder="row-major")
                if bf_levels:
                    bf_item.setImage(crop, levels=(float(bf_levels[0]), float(bf_levels[1])))
                else:
                    # No measured levels exist for this crop, so pyqtgraph's own min/max stretch IS
                    # the display rule here — the same documented fallback as the overview above.
                    bf_item.setImage(crop)
                bf_item.setRect(float(x0), float(y0), float(x1 - x0), float(y1 - y0))
                p.addItem(bf_item)
                col += 1
            except Exception:
                _logger.debug("cell-map brightfield reference crop failed", exc_info=True)
        for f in fields:
            lo, hi = f["levels"]
            ex = f["extent"]
            rgba = _rgba_from_field(f["raster"], lo, hi, cmap)
            p = _add_map_plot(map_glw, col, f"{f['center']:g} cm⁻¹")
            # Constructed EMPTY and then drawn with the shared byte-range levels. pg.ImageItem's
            # CONSTRUCTOR auto-levels to the array's own min/max just as a bare setImage does —
            # measured on pyqtgraph 0.14.0, ImageItem(rgba_with_alpha_190).levels comes back
            # [0, 190] — so a dim field whose brightest byte is well under 255 was painted brighter
            # and more opaque than the colorbar beside it states.
            img = pg.ImageItem(axisOrder="row-major")
            img.setImage(rgba, levels=RGBA_LEVELS)
            img.setRect(float(ex[0]), float(ex[1]), float(ex[2]), float(ex[3]))
            p.addItem(img)
            try:
                cbar = pg.ColorBarItem(colorMap=cmap, label="Intensity (a.u.)", interactive=False)
                cbar.setLevels((lo, hi))          # standalone bar — the image is pre-mapped RGBA
                map_glw.addItem(cbar, row=0, col=col + 1)
            except Exception:
                _logger.debug("cell-map colorbar unavailable", exc_info=True)
            col += 2
        map_status.setText(
            f"Cell {cid}: {len(fields)} field(s) kriged from {bundle.get('n_points')} located grid "
            f"points (image pixels; outside-cell transparent)." + oob_txt)

    def _load_spectrum(cid):
        """Show the selected cell's mean spectrum (the pooled mean if no cell is picked yet) behind the
        band window, and clamp the band centre + region to the measured wavenumber axis."""
        try:
            art = _explore_source.get_art() or {}
        except Exception:
            _logger.debug("cell-map spectrum: could not read Explore art", exc_info=True)
            return
        ps_all = art.get("point_spectra") or {}
        wn = art.get("wn")
        if wn is None or not ps_all:
            return
        wn = np.asarray(wn, dtype=float)
        src = (ps_all.get(int(cid)) or ps_all.get(str(cid))) if cid is not None else None
        rows = ([np.asarray(v, dtype=float) for v in src.values()] if src
                else [np.asarray(v, dtype=float) for cell in ps_all.values() for v in cell.values()])
        if not rows:
            return
        spec_curve.setData(wn, np.vstack(rows).mean(axis=0))
        lo, hi = float(wn.min()), float(wn.max())
        band_region.setBounds((lo, hi))            # the region can't be dragged off the measured axis
        center_spin.setRange(lo, hi)

    def _sync_spins_from_region():
        lo, hi = band_region.getRegion()
        for _s in (center_spin, hw_spin):
            _s.blockSignals(True)
        center_spin.setValue((float(lo) + float(hi)) / 2.0)
        hw_spin.setValue(abs(float(hi) - float(lo)) / 2.0)
        for _s in (center_spin, hw_spin):
            _s.blockSignals(False)

    def _sync_region_from_spins():
        c = float(center_spin.value())
        hw = float(hw_spin.value())
        band_region.blockSignals(True)
        band_region.setRegion((c - hw, c + hw))
        band_region.blockSignals(False)

    def _on_region_changed(*_a):
        _sync_spins_from_region()
        if cell_combo.currentData() is not None:
            _render_maps()

    def _on_spins_changed(*_a):
        _sync_region_from_spins()
        if cell_combo.currentData() is not None:
            _render_maps()

    def _render_maps(*_a):
        cid = cell_combo.currentData()
        if cid is None:
            map_status.setText("Pick a cell first.")
            return
        center = float(center_spin.value())
        try:
            art = _explore_source.get_art() or {}
        except Exception:
            _logger.warning("cell-map: could not read Explore art", exc_info=True)
            art = {}
        ps_all = art.get("point_spectra") or {}
        wn = art.get("wn")
        ps_cell = ps_all.get(int(cid)) or ps_all.get(str(cid))
        st = getattr(_targeting_bridge, "state", None) or {}
        br = st.get("band_results")
        sp_all = getattr(br, "sample_points", None) if br is not None else None
        sp_cell = (sp_all or {}).get(int(cid)) if sp_all else None
        labels = st.get("labels")
        bf_img = st.get("bf_img")
        bf_levels = st.get("bf_base_levels")
        if not ps_cell or wn is None or not sp_cell or labels is None:
            map_status.setText("This cell has no per-point spectra + grid positions loaded to map.")
            return
        hw = float(hw_spin.value())
        cname = cmap_combo.currentText()
        _cfg_local = cfg

        def _compute():
            from raman.analysis import cell_field_map as _cfm
            from raman.analysis.field_reconstruction import FieldReconConfig as _FRC
            conf = _FRC.from_config(_cfg_local)
            return _cfm.render_cell_field(ps_cell, sp_cell, wn, labels, int(cid), [center], hw, conf)

        def _err(_e):
            map_status.setText(f"Map failed: {_e}")

        def _done(bundle):
            _draw_maps(bundle, int(cid), bf_img, bf_levels, cname)

        _qw.run_task(_compute, on_done=_done, on_error=_err, group="cell-field-map",
                     name="cell-field-map",
                     busy=(map_btn, map_status, "Kriging the single-cell field…"))

    def _restore_from_saved():
        """Redraw a previously-computed reconstruction from the saved session payload on build, so
        reopening the tab shows the results (table, plateau, precision, and the single-cell map picker)
        WITHOUT recomputing. Payloads saved before the extra fields existed still restore the table +
        plateau (and the CSV is rebuilt); only the cell picker needs a recompute for those."""
        stt = getattr(_targeting_bridge, "state", None) or {}
        payload = stt.get("field_reconstruction_result")
        rows = (payload or {}).get("table")
        if not rows:
            return
        table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            ci = r.get("ci") or (float("nan"), float("nan"))
            lo, hi = (ci[0], ci[1]) if isinstance(ci, (list, tuple)) and len(ci) == 2 \
                else (float("nan"), float("nan"))
            ci_txt = (f"{_fmt(lo, 2)} – {_fmt(hi, 2)}" if lo == lo and hi == hi else "—")
            cells = [str(int(r["N"])), _fmt(r.get("mean_r2")), _fmt(r.get("sd")), ci_txt,
                     _fmt(r.get("nrmse")), _fmt(r.get("mean_sd")), str(int(r.get("n_cells") or 0))]
            for j, txt in enumerate(cells):
                it = QTableWidgetItem(txt)
                it.setTextAlignment(Qt.AlignCenter)
                table.setItem(i, j, it)
        if payload.get("plateau_sentence"):
            plateau_lbl.setText(payload["plateau_sentence"])
            plateau_lbl.setVisible(True)
        if payload.get("extra_text"):
            extra_lbl.setText(payload["extra_text"])
        if payload.get("precision_text"):
            precision_lbl.setText(payload["precision_text"])
            precision_lbl.setVisible(True)
        if payload.get("strategy_text"):
            strategy_lbl.setText(payload["strategy_text"])
            strategy_lbl.setVisible(True)
        _last["payload"] = payload
        _last["csv"] = payload.get("csv") or _csv_from_payload(payload)
        csv_btn.setEnabled(bool(_last["csv"]))
        ids = payload.get("used_cell_ids")
        if ids:
            _populate_cells([int(c) for c in ids])   # the single-cell map picker, restored
        saved_at = (payload.get("params") or {}).get("saved_at") or ""
        status.setText("Restored the saved reconstruction"
                       + (f" ({saved_at})" if saved_at else "")
                       + ". Press “Compute Reconstruction” to recompute if the inputs changed.")

    map_btn.clicked.connect(_render_maps)
    cell_combo.currentIndexChanged.connect(_on_cell_changed)
    band_region.sigRegionChangeFinished.connect(_on_region_changed)   # drag the band → re-render
    center_spin.editingFinished.connect(_on_spins_changed)
    hw_spin.editingFinished.connect(_on_spins_changed)
    pick_dots.sigClicked.connect(_on_dot_clicked)
    pick_plot.scene().sigMouseClicked.connect(_on_scene_click)
    run_btn.clicked.connect(_run)
    csv_btn.clicked.connect(_export_csv)
    _restore_from_saved()                # redraw a saved result on reopen (no recompute needed)
    return w


def fr_mod():
    """Lazy import of the heavy analysis module (kept out of the panel's import path)."""
    from raman.analysis import field_reconstruction as _fr
    return _fr


def _csv_from_payload(payload):
    """Rebuild the deliverable CSV from a saved payload's table — so Export still works on a restored
    result from a session saved before the CSV text itself was persisted."""
    import csv as _csv
    import io as _io
    rows = (payload or {}).get("table") or []
    buf = _io.StringIO()
    w = _csv.writer(buf)
    w.writerow([f"# {(payload or {}).get('plateau_sentence', '')}"])
    w.writerow(["N", "Mean R2", "Across-cell SD", "95% CI low", "95% CI high",
                "Normalized RMSE", "Mean kriging SD", "Cells (n)",
                "Worst PCA component R2", "CH-stretch band R2"])
    for r in rows:
        ci = r.get("ci") or (None, None)
        lo, hi = (ci[0], ci[1]) if isinstance(ci, (list, tuple)) and len(ci) == 2 else (None, None)
        w.writerow([r.get("N"), r.get("mean_r2"), r.get("sd"), lo, hi, r.get("nrmse"),
                    r.get("mean_sd"), r.get("n_cells"), r.get("worst_component_r2"), r.get("band_r2")])
    return buf.getvalue()


def _jsonable(v):
    """Coerce numpy scalars / tuples to JSON-native for the session payload."""
    if isinstance(v, (tuple, list)):
        return [_jsonable(x) for x in v]
    if hasattr(v, "item"):
        return v.item()
    if isinstance(v, float) and v != v:
        return None
    return v


def _build_payload(res, rows, sentence, ref_N, prec, strat, primary="greedy"):
    """A JSON-native, provenance-stamped record of the reconstruction result for the session save.
    Keyed off the actual PRIMARY strategy so a maximin/random run persists its own table + plateau."""
    import datetime as _dt
    import os as _os
    commit = "unknown"
    try:
        import subprocess as _sp
        commit = _sp.check_output(["git", "rev-parse", "--short", "HEAD"],
                                  cwd=_os.path.dirname(_os.path.abspath(__file__)),
                                  stderr=_sp.DEVNULL).decode().strip() or "unknown"
    except Exception:
        _logger.debug("git commit provenance stamp left as unknown", exc_info=True)
    cfg = res.config
    return {
        "table": [{k: _jsonable(v) for k, v in r.items()} for r in rows],
        "plateau_sentence": sentence,
        "plateau": {k: _jsonable(v) for k, v in res.aggregate.get(primary, {}).get("plateau", {}).items()},
        "reference_N": _jsonable(ref_N),
        "precision": {k: _jsonable(v) for k, v in (prec or {}).items()},
        "strategy_comparison": ({k: _jsonable(v) for k, v in strat.items()} if strat else None),
        "params": {
            "primary_strategy": str(primary),
            "target_names": list(res.target_names),
            "strategies": list(res.strategies),
            "n_cells_used": int(res.n_cells_used),
            "n_cells_skipped": int(res.n_cells_skipped),
            "n_points_used": int(res.n_points_used),
            "pca_components": int(cfg.pca_components), "matern_nu": float(cfg.matern_nu),
            "n_sweep": [int(cfg.n_min), int(cfg.n_max)], "min_heldout": int(cfg.min_heldout),
            "plateau_frac": float(cfg.plateau_frac), "bootstrap_n": int(cfg.bootstrap_n),
            "seed": int(cfg.seed), "kernel": "ConstantKernel*Matern(nu=1.5)+WhiteKernel",
            "kernel_provenance": "leave-one-cell-out",
            "git_commit": commit,
            "saved_at": _dt.datetime.now().isoformat(timespec="seconds"),
        },
    }
