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
                            QGroupBox, QTableWidget, QTableWidgetItem, QHeaderView)

from raman.core.app_logging import get_logger as _get_logger
from raman.core import qt_worker as _qw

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


def build_field_reconstruction_widget(ctx=None, *, _explore_source, _targeting_bridge, cfg,
                                      _label_css=None):
    """Build the Field Reconstruction tab. ``ctx`` is the Results analysis context (unused for data
    here — the per-point spectra come from the Explore art and the grid positions from the loaded
    session), kept in the signature to mirror the sibling builders."""
    w = QWidget()
    lay = QVBoxLayout(w)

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
    run_btn = QPushButton("Compute reconstruction")
    crow.addWidget(QLabel("Point ordering:"))
    crow.addWidget(strat_combo)
    crow.addWidget(run_btn)
    crow.addStretch(1)
    lay.addWidget(controls)

    status = QLabel("Press “Compute reconstruction” to run the accuracy-vs-N analysis "
                    "on the loaded dense-grid acquisition.")
    status.setWordWrap(True)
    status.setStyleSheet("color:#333; padding:2px;")
    lay.addWidget(status)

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

    caveat_box = QGroupBox("What this measures — and what not to over-read")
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
    lay.addStretch(1)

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

        def _compute():
            from raman.analysis import field_reconstruction as _fr
            return _fr.reconstruct_from_session(
                point_spectra, wn, sample_points, labels, nucleus, mosaic, _cfg, strategy=strategy)

        def _error(_e):
            status.setText(f"Reconstruction failed: {_e}")

        def _display(bundle):
            res, rows, sentence = bundle
            n_used = res.n_cells_used
            n_skip = res.n_cells_skipped
            if n_used == 0:
                status.setText(
                    f"No cell had enough located grid points for the reconstruction "
                    f"(need ≥ {res.config.n_max + res.config.min_heldout} points/cell; "
                    f"{n_skip} cell(s) skipped). This analysis requires a dense-grid "
                    f"sensor-placement acquisition (36–50+ points/cell).")
                _render([], "", res)
                return
            status.setText(
                f"{res.strategies[0]} ordering · {n_used} cell(s) used"
                + (f", {n_skip} skipped (too few grid points)" if n_skip else "")
                + f" · {res.n_points_used} located points"
                + (f", {res.n_points_dropped_no_xy} dropped without a position"
                   if res.n_points_dropped_no_xy else "")
                + f" · targets: {', '.join(res.target_names)}.")
            _render(rows, sentence, res)

        _qw.run_task(_compute, on_done=_display, on_error=_error,
                     group="field-recon", name="field-recon",
                     busy=(run_btn, status, "Kriging + nested-greedy over each cell…"))

    run_btn.clicked.connect(_run)
    return w
