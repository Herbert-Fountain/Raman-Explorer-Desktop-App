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
                            QCheckBox, QGroupBox, QTableWidget, QTableWidgetItem, QHeaderView)

import numpy as np

from raman.core.app_logging import get_logger as _get_logger
from raman.core import qt_worker as _qw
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

    run_btn.clicked.connect(_run)
    csv_btn.clicked.connect(_export_csv)
    return w


def fr_mod():
    """Lazy import of the heavy analysis module (kept out of the panel's import path)."""
    from raman.analysis import field_reconstruction as _fr
    return _fr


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
