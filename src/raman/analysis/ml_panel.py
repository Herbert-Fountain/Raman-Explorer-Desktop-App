"""ml_panel.py — the Results "Machine Learning" tab. LAYOUT SKELETON (Qt shell only, for now).

WHAT THIS TAB IS FOR. Train single-cell Raman → stain predictors, validate them honestly, explain
them, and register them — so one Raman measurement on unstained cells eventually yields a virtual
multiplex readout. Live/dead is one worked example, not a hardcoded type. Design record:
``docs/superpowers/specs/2026-07-15-ml-tab-design.md`` (§15.1 fixes this visible layout), amended by
``2026-07-19-ml-plan-revision-and-chemical-priors.md``.

BUILD STATUS (2026-07-22): LAYOUT ONLY. The four internal sub-tabs, their controls, the honesty
banners and the result placeholders are built and laid out so the window can be reviewed — but no
training / evaluation compute is connected yet. That wiring is the next step and will go off the UI
thread via ``qt_worker.run_task`` (``group="ml-train"``), read data through the governed split
choke-point, and reuse ``_draw_diff_on`` for the importance map. Kept Qt-thin like its sibling
analysis panels: every eventual number comes from the pure layer, never computed here.

THREE THINGS THIS SKELETON DELIBERATELY MAKES UNMISSABLE (they are the point of the plan):

* **The within-batch honesty banner** — a single-batch result is never presented as generalization.
* **Target shortcuts badged by real data availability** — the picker is generic ("any per-cell
  column"); the named stains are convenience shortcuts, and each says whether a label exists yet, so
  the UI cannot quietly promise a stain that has no data.
* **Controls beside every score** — a morphology-only baseline and a label-permutation null sit next
  to the model metrics, so "beats chance" and "beats trivial" are always visible.
"""
from __future__ import annotations

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

import pyqtgraph as pg

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("ml")

#: The four internal sub-tabs, in order (they mirror the run lifecycle: assemble → read → track → ship).
SUBTABS = ("Configure", "Results", "Leaderboard and registry", "Virtual staining")

#: Feature modalities — each an ablation arm; spectrum-only is the default (ml-tab-design §3).
FEATURE_MODALITIES = ("Spectrum", "+ Spatial", "+ Morphology", "+ Chemical prior", "+ Brightfield")

#: The model zoo. Classical models are ready now; deep models are laid in but gated on data growth.
CLASSICAL_MODELS = ("Random forest", "XGBoost / HistGradientBoosting", "SVM", "LDA", "PLS",
                    "Logistic / ridge")
DEEP_MODELS = ("1-D CNN", "Token-fusion transformer")

#: (name, badge, gloss) — named-stain SHORTCUTS, each badged by whether a real label exists TODAY.
#: The true picker is generic ("any per-cell column", ml-tab-design §3); these are convenience only.
#: Grounded in code recon 2026-07-22: only Live/Dead (Fixable Blue) has data.
TARGET_SHORTCUTS = (
    ("Live/Dead", "data", "Fixable Blue — the one real label today"),
    ("SA-β-gal", "no data", "senescence — needs a stain experiment"),
    ("Click-iT EdU", "no data", "proliferation — needs a stain experiment"),
    ("γ-H2AX", "no data", "DNA damage — needs a stain experiment"),
    ("Treatment", "metadata", "recorded design variable"),
    ("Cell type", "structural", "Huh7 / pHDF — recorded + morphology"),
    ("Nucleus / cytoplasm", "needs DNA stain", "structural; brightfield segmentation blocked"),
)

#: Light-theme badge palettes (bg, fg, border) — this desktop app hardcodes light colours everywhere.
_BADGE_STYLES = {
    "data": ("#e3f4e1", "#2f6b2a", "#b7dfb0"),
    "no data": ("#efefef", "#767676", "#dddddd"),
    "metadata": ("#e4eefb", "#245a9e", "#bcd6f2"),
    "structural": ("#e4eefb", "#245a9e", "#bcd6f2"),
    "needs DNA stain": ("#fff3cd", "#7a5b00", "#ffe08a"),
    "gated": ("#fff3cd", "#7a5b00", "#ffe08a"),
}

_BANNER_WARN = "background:#fff3cd; border:1px solid #ffe08a; color:#7a5b00; padding:8px 10px;"
_BANNER_INFO = "background:#e4eefb; border:1px solid #bcd6f2; color:#245a9e; padding:8px 10px;"
#: A deliberately alarming red for the "this is not your data" preview strip (see _compute_run).
_BANNER_PREVIEW = "background:#fdecec; border:1px solid #f2b8b8; color:#a12525; padding:8px 10px;"


def _chip(text, kind):
    """A small coloured badge label (light theme), used for target availability + trust tags."""
    lb = QLabel(text)
    bg, fg, bd = _BADGE_STYLES.get(kind, _BADGE_STYLES["no data"])
    lb.setStyleSheet(f"background:{bg}; color:{fg}; border:1px solid {bd}; border-radius:8px; "
                     f"padding:1px 8px; font-size:11px;")
    return lb


def _banner(text, tone="warn"):
    """A full-width honesty/notice strip. ``warn`` = amber (the within-batch guard); ``info`` = blue."""
    lb = QLabel(text)
    lb.setWordWrap(True)
    lb.setStyleSheet(_BANNER_WARN if tone == "warn" else _BANNER_INFO)
    return lb


def _note(text):
    """A muted, word-wrapped explanatory label (the 'refusals explain themselves' idiom)."""
    lb = QLabel(text)
    lb.setWordWrap(True)
    lb.setStyleSheet("color:#767676;")
    return lb


class _MlPanel:
    """The Machine Learning Results tab as a controller class. Layout only for now (see module
    docstring): builds the sub-tabs, controls, honesty banners and result placeholders, but connects
    no compute. Mirrors the sibling analysis panels so the eventual wiring drops onto the same seams
    (``qt_worker.run_task``, the injected draw helpers, ``RamanDataset.from_art``)."""

    def __init__(self, ctx=None, *, _explore_source=None, _targeting_bridge=None, cfg=None,
                 _label_css=None):
        self.ctx = ctx
        self._explore_source = _explore_source
        self._targeting_bridge = _targeting_bridge
        self.cfg = cfg
        self._label_css = _label_css or {}
        self._runs = []          # in-memory leaderboard/registry runs; mirrors session state["ml_runs"]
        self.root = None
        self._build()

    # ---- construction --------------------------------------------------------------------------

    def _build(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        intro = QLabel(
            "Train single-cell Raman → stain predictors, validate them honestly, explain them, and "
            "register them. Layout preview — the compute is being wired next.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color:#222; padding:2px 2px 6px 2px;")
        lay.addWidget(intro)

        tabs = QTabWidget()
        tabs.setObjectName("ml_subtabs")
        tabs.addTab(self._scroll(self._build_configure(), "ml_configure"), "Configure")
        tabs.addTab(self._scroll(self._build_results(), "ml_results"), "Results")
        tabs.addTab(self._scroll(self._build_registry(), "ml_registry"), "Leaderboard and registry")
        tabs.addTab(self._scroll(self._build_virtual_staining(), "ml_virtual"), "Virtual staining")
        self._subtabs = tabs
        lay.addWidget(tabs, 1)

        self.root = w
        # Strong anchor: the factory returns only ``.root``, so without this the controller (and every
        # weakly-held Qt slot) would be collected the moment the factory returns.
        w._ml_panel = self
        # Populate the leaderboard/registry from the runs persisted in the loaded session (if any). The
        # mode is rebuilt on each switch, so this is where a session's saved runs re-appear.
        self._load_runs_from_state()

    @staticmethod
    def _scroll(inner, name):
        """Wrap a tall sub-tab page in a frameless resizable scroll area so it never clips."""
        sa = QScrollArea()
        sa.setObjectName(name)
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setWidget(inner)
        return sa

    # ---- 1) Configure --------------------------------------------------------------------------

    def _build_configure(self):
        page = QWidget()
        v = QVBoxLayout(page)

        data_box = QGroupBox("Data and split")
        dform = QFormLayout(data_box)
        dform.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self._cells_label = QLabel("Active well — load Raman data to populate")
        dform.addRow("Cells:", self._cells_label)
        mod_row = QWidget()
        mrl = QHBoxLayout(mod_row)
        mrl.setContentsMargins(0, 0, 0, 0)
        self._modality_checks = {}
        for i, m in enumerate(FEATURE_MODALITIES):
            cb = QCheckBox(m)
            if i == 0:
                cb.setChecked(True)               # spectrum-only is the default arm
            self._modality_checks[m] = cb
            mrl.addWidget(cb)
        mrl.addStretch(1)
        dform.addRow("Feature modalities:", mod_row)
        dform.addRow("Fluorescence-leak guard:",
                     QLabel("On — a stain's own signal is never a model input"))
        self._split_combo = QComboBox()
        self._split_combo.addItem("Within-batch grouped cross-validation")
        self._split_combo.addItem("Leave-one-batch-out (needs ≥ 2 batches)")
        self._split_combo.wheelEvent = lambda e: e.ignore()
        dform.addRow("Split method:", self._split_combo)
        v.addWidget(data_box)
        v.addWidget(_banner(
            "Within-batch / optimistic — this dataset is one batch, so generalization to a new sample "
            "is not established. Leave-one-batch-out unlocks once ≥ 2 preparations exist."))

        tgt_box = QGroupBox("Target (any per-cell column)")
        tv = QVBoxLayout(tgt_box)
        self._target_combo = QComboBox()
        self._target_combo.addItem("Choose a per-cell column…")
        self._target_combo.wheelEvent = lambda e: e.ignore()
        tv.addWidget(self._target_combo)
        tv.addWidget(_note("Shortcuts — the picker is generic; these are convenience, badged by "
                           "whether a real label exists today:"))
        self._target_rows = {}
        for name, badge, gloss in TARGET_SHORTCUTS:
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            nm = QLabel(name)
            nm.setMinimumWidth(160)
            rl.addWidget(nm)
            rl.addWidget(_chip(badge, badge))
            rl.addWidget(_note(gloss))
            rl.addStretch(1)
            self._target_rows[name] = row
            tv.addWidget(row)
        v.addWidget(tgt_box)

        model_box = QGroupBox("Model")
        mform = QFormLayout(model_box)
        mform.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self._model_combo = QComboBox()
        for m in CLASSICAL_MODELS:
            self._model_combo.addItem(m)
        self._model_combo.insertSeparator(self._model_combo.count())
        for m in DEEP_MODELS:
            self._model_combo.addItem(f"{m}  (gated ≥ 2–3 batches)")
        self._model_combo.wheelEvent = lambda e: e.ignore()
        mform.addRow("Architecture:", self._model_combo)
        mform.addRow("", _note("Classical models are ready now; deep models are laid in but gated on "
                               "data growth."))
        v.addWidget(model_box)

        hp_box = QGroupBox("Hyperparameters")
        hform = QFormLayout(hp_box)
        hform.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self._autohpo_chk = QCheckBox("Optimize automatically (nested inside the split)")
        self._autohpo_chk.setChecked(True)
        hform.addRow("Auto-tune:", self._autohpo_chk)
        self._optimizer_combo = QComboBox()
        self._optimizer_combo.addItems(["Model default", "Grid (small)", "Optuna (deep phase)"])
        self._optimizer_combo.wheelEvent = lambda e: e.ignore()
        hform.addRow("Optimizer:", self._optimizer_combo)
        hform.addRow("", _note("At ~2,000 cells, tuning mostly buys variance — hyperparameter "
                               "stability is reported, not hidden. Manual override is always available."))
        v.addWidget(hp_box)

        run_row = QWidget()
        rr = QHBoxLayout(run_row)
        rr.setContentsMargins(0, 0, 0, 0)
        self._train_btn = QPushButton("Train and evaluate")
        self._train_btn.setToolTip("Runs the wired training path with a synthetic preview — real "
                                   "spectra are not connected yet.")
        self._train_btn.clicked.connect(self._on_train)
        self._status = QLabel("")
        self._status.setStyleSheet("color:#767676;")
        rr.addWidget(self._train_btn)
        rr.addWidget(self._status)
        rr.addStretch(1)
        v.addWidget(run_row)
        v.addWidget(_note("Preview run — the Configure → train → Results path is wired end to end; the "
                          "compute is a synthetic placeholder until real data and leave-one-batch-out "
                          "are connected."))
        v.addStretch(1)
        return page

    # ---- 2) Results ----------------------------------------------------------------------------

    def _build_results(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(_banner(
            "Within-batch / optimistic — generalization to a new sample is not established. Metrics "
            "use leave-one-block-out with block-level confidence intervals."))

        # Hidden until a preview run completes; a loud reminder that the numbers on screen are synthetic.
        self._preview_banner = QLabel(
            "Preview run — synthetic placeholder, NOT your data. The training path is wired; connecting "
            "real spectra and leave-one-batch-out is the next step.")
        self._preview_banner.setWordWrap(True)
        self._preview_banner.setStyleSheet(_BANNER_PREVIEW)
        self._preview_banner.setVisible(False)
        v.addWidget(self._preview_banner)

        self._metric_values = {}
        metrics = QWidget()
        mg = QHBoxLayout(metrics)
        mg.setContentsMargins(0, 0, 0, 0)
        mg.addWidget(self._metric_card("rho", "Regression · Spearman ρ", "survives out-of-block"))
        mg.addWidget(self._metric_card("auc", "Classification · ROC-AUC",
                                       "flagged when its CI includes chance"))
        mg.addWidget(self._metric_card("morph", "Control · morphology only",
                                       "shape + scale — the honest null"))
        mg.addWidget(self._metric_card("perm", "Control · label permutation", "null floor"))
        v.addWidget(metrics)
        v.addWidget(_banner(
            "Defensible spectral claim: the morphology-residualised, out-of-block ρ — the increment "
            "Raman adds after shape and scale are removed. Never a Raman AUC without the shape "
            "baseline beside it.", tone="info"))

        imp_box = QGroupBox("Spectral importance map")
        iv = QVBoxLayout(imp_box)
        self._importance_plot = pg.PlotWidget()
        self._importance_plot.setLabel("bottom", "Raman Shift (cm⁻¹)", **self._label_css)
        self._importance_plot.setLabel("left", "Importance", **self._label_css)
        self._importance_plot.setMinimumHeight(200)
        iv.addWidget(self._importance_plot)
        iv.addWidget(_note("Importance over the mean spectrum → biomolecular breakdown (protein / "
                           "lipid / nucleic-acid) via the chemical prior, with a SHAP / attention "
                           "toggle. Only the CH-stretch is robustly detected; 1900–2200 cm⁻¹ is the "
                           "noise reference."))
        v.addWidget(imp_box)

        trust_box = QGroupBox("Per-cell trust")
        tv = QVBoxLayout(trust_box)
        self._calibration_plot = pg.PlotWidget()
        self._calibration_plot.setLabel("bottom", "Predicted", **self._label_css)
        self._calibration_plot.setLabel("left", "Observed", **self._label_css)
        self._calibration_plot.setMinimumHeight(150)
        tv.addWidget(self._calibration_plot)
        tv.addWidget(_note("Calibration (reliability) curve · conformal prediction interval · "
                           "out-of-distribution abstain. At 6.6% prevalence, read as triage "
                           "(≈ 2× enrichment), not a per-cell verdict."))
        v.addWidget(trust_box)

        cls_box = QGroupBox("Classification detail")
        clv = QHBoxLayout(cls_box)
        self._roc_plot = pg.PlotWidget()
        self._roc_plot.setLabel("bottom", "False positive rate", **self._label_css)
        self._roc_plot.setLabel("left", "True positive rate", **self._label_css)
        self._roc_plot.setMinimumHeight(170)
        clv.addWidget(self._roc_plot, 2)
        self._confusion = QTableWidget(2, 2)
        self._confusion.setHorizontalHeaderLabels(["Pred −", "Pred +"])
        self._confusion.setVerticalHeaderLabels(["True −", "True +"])
        self._confusion.setMaximumWidth(240)
        clv.addWidget(self._confusion, 1)
        v.addWidget(cls_box)

        curve_box = QGroupBox("Learning / data-sufficiency curve")
        cv = QVBoxLayout(curve_box)
        self._curve_plot = pg.PlotWidget()
        self._curve_plot.setLabel("bottom", "Training cells", **self._label_css)
        self._curve_plot.setLabel("left", "Held-out ρ", **self._label_css)
        self._curve_plot.setMinimumHeight(160)
        cv.addWidget(self._curve_plot)
        cv.addWidget(_note("Interpolate within the observed range only — no fitted asymptote until "
                           "≥ 3 batches."))
        v.addWidget(curve_box)

        loss_box = QGroupBox("Training loss (deep models)")
        lv2 = QVBoxLayout(loss_box)
        self._loss_plot = pg.PlotWidget()
        self._loss_plot.setLabel("bottom", "Epoch", **self._label_css)
        self._loss_plot.setLabel("left", "Loss", **self._label_css)
        self._loss_plot.setMinimumHeight(150)
        lv2.addWidget(self._loss_plot)
        lv2.addWidget(_note("Shown for deep models only; classical models have no loss curve."))
        v.addWidget(loss_box)
        v.addStretch(1)
        return page

    def _metric_card(self, key, caption, sub):
        """A small stat tile: muted caption, a big value, a one-line honest qualifier under it. The
        value label is registered in ``self._metric_values[key]`` so a completed run can write into it
        (a preview writes the token ``preview``, never a fabricated number)."""
        f = QFrame()
        f.setStyleSheet("QFrame { background:#f6f6f4; border-radius:8px; }")
        fl = QVBoxLayout(f)
        fl.setContentsMargins(10, 8, 10, 8)
        cap = QLabel(caption)
        cap.setStyleSheet("color:#555; font-size:12px;")
        cap.setWordWrap(True)
        val = QLabel("—")
        val.setStyleSheet("font-size:22px; color:#222;")
        sub_lb = QLabel(sub)
        sub_lb.setStyleSheet("color:#767676; font-size:11px;")
        sub_lb.setWordWrap(True)
        fl.addWidget(cap)
        fl.addWidget(val)
        fl.addWidget(sub_lb)
        self._metric_values[key] = val
        return f

    # ---- 3) Leaderboard and registry -------------------------------------------------------------

    def _build_registry(self):
        page = QWidget()
        v = QVBoxLayout(page)

        lb_box = QGroupBox("Leaderboard")
        lv = QVBoxLayout(lb_box)
        self._leaderboard = QTableWidget(0, 5)
        self._leaderboard.setHorizontalHeaderLabels(["Model", "Target", "ρ", "ROC-AUC", "Status"])
        self._leaderboard.setMinimumHeight(140)
        lv.addWidget(self._leaderboard)
        lv.addWidget(_note("Every run for a target, ranked. Populated once a run completes."))
        v.addWidget(lb_box)

        reg_box = QGroupBox("Registry")
        rv = QVBoxLayout(reg_box)
        rv.addWidget(_note("The best model per stain, versioned and provenance-stamped."))
        btns = QWidget()
        bl = QHBoxLayout(btns)
        bl.setContentsMargins(0, 0, 0, 0)
        self._registry_btns = {}
        _handlers = {"Save model": self._on_save_model, "Load model": self._on_load_model,
                     "Export package": self._on_export_package}
        _tips = {"Save model": "Register the last run — it is saved with the session.",
                 "Load model": "Load a previously exported model package (JSON) into the leaderboard.",
                 "Export package": "Write the last run to a portable model package (JSON) on disk."}
        for txt in ("Save model", "Load model", "Export package"):
            b = QPushButton(txt)
            b.setEnabled(txt == "Load model")     # Load works anytime; Save/Export need a completed run
            b.setToolTip(_tips[txt])
            b.clicked.connect(_handlers[txt])
            self._registry_btns[txt] = b
            bl.addWidget(b)
        bl.addStretch(1)
        rv.addWidget(btns)
        self._registry_lbl = QLabel("No models registered yet.")
        self._registry_lbl.setWordWrap(True)
        self._registry_lbl.setStyleSheet("color:#767676;")
        rv.addWidget(self._registry_lbl)
        rv.addWidget(_note("Registered runs persist in the session (round-trip through Save/Load "
                           "Session). A portable package (skops / XGBoost-JSON / safetensors / ONNX + "
                           "manifest + card) is what Export writes — a JSON stub today."))
        v.addWidget(reg_box)
        v.addStretch(1)
        return page

    # ---- 4) Virtual staining -------------------------------------------------------------------

    def _build_virtual_staining(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(_banner("Gated on data growth — no virtual stain ships until it passes "
                            "held-out-batch validation.", tone="info"))
        intro = QLabel(
            "The product output: fan one unstained spectrum across every registered stain model → a "
            "predicted multiplex vector. Each score is tagged “predicted”, with a trust "
            "badge and a per-cell interval.")
        intro.setWordWrap(True)
        v.addWidget(intro)
        chips = QWidget()
        cl = QHBoxLayout(chips)
        cl.setContentsMargins(0, 6, 0, 0)
        cl.addWidget(_chip("Live/Dead · within-batch", "data"))
        for nm in ("SA-β-gal", "EdU", "γ-H2AX"):
            cl.addWidget(_chip(f"{nm} · not registered", "no data"))
        cl.addStretch(1)
        v.addWidget(chips)
        v.addStretch(1)
        return page

    # ---- compute plumbing (synthetic preview; the real training slots into _compute_run) -------

    def _on_train(self):
        """Snapshot the config on the UI thread and dispatch the run OFF the UI thread via
        ``qt_worker.run_task`` — exactly the seam the real training will use (``group="ml-train"``
        supersedes a stale re-run; ``busy=`` disables the button + shows status). Today the worker calls
        a synthetic stub (``_compute_run``); connecting real spectra is a localized swap of that body."""
        from raman.core import qt_worker as _qw
        cfg = {
            "target": self._target_combo.currentText(),
            "model": self._model_combo.currentText(),
            "modalities": [m for m, cb in self._modality_checks.items() if cb.isChecked()],
            "split": self._split_combo.currentText(),
            "auto_hpo": self._autohpo_chk.isChecked(),
        }
        _qw.run_task(lambda: self._compute_run(cfg),
                     on_done=self._on_train_done, on_error=self._on_train_error,
                     group="ml-train", name="ml-train",
                     busy=(self._train_btn, self._status, "Training…"))

    @staticmethod
    def _compute_run(cfg, task=None):
        """PLUMBING STUB — reads no real spectra and trains nothing. Returns a deterministic,
        clearly-``preview`` result so the dispatch → render → leaderboard → save path is exercised end to
        end. Pure (no Qt), seeded (never varies machine-to-machine). Swapping this body for the real
        ``RamanDataset`` assembly + leave-one-batch-out training is the only change; the signature
        (config in, result dict out) is the seam the UI is built around."""
        import numpy as np
        if task is not None:
            for i in range(4):
                if getattr(task, "cancelled", False):
                    return None
                task.report((i + 1) / 4.0)
        rng = np.random.default_rng(0)          # fixed seed → deterministic
        wn = np.linspace(400.0, 3100.0, 668)
        imp = np.abs(rng.standard_normal(wn.size))
        imp = imp / imp.max()
        # Synthetic curves for the result plots — all clearly-preview, drawn dashed/grey under the
        # red banner, never presented as real numbers. Each is the shape the real training will fill.
        lc_n = np.array([200, 500, 1000, 1500, 2000], dtype=float)      # learning curve (observed range)
        lc_rho = np.array([0.15, 0.24, 0.31, 0.36, 0.40])
        cal_x = np.linspace(0.05, 0.95, 10)                             # calibration (reliability)
        cal_y = np.clip(cal_x + rng.normal(0.0, 0.05, cal_x.size), 0.0, 1.0)
        roc_fpr = np.linspace(0.0, 1.0, 25)                            # ROC
        roc_tpr = np.clip(roc_fpr ** 0.5 + 0.05, 0.0, 1.0)
        loss_ep = np.arange(1, 21, dtype=float)                        # loss (deep-only)
        loss_tr = 1.0 / np.sqrt(loss_ep) + 0.10
        loss_va = 1.0 / np.sqrt(loss_ep) + 0.18
        conf = [[1800, 60], [80, 55]]                                  # 2x2 confusion counts
        return {"preview": True, "target": cfg.get("target"), "model": cfg.get("model"),
                "wn": wn, "importance": imp, "lc_n": lc_n, "lc_rho": lc_rho,
                "cal_x": cal_x, "cal_y": cal_y, "roc_fpr": roc_fpr, "roc_tpr": roc_tpr,
                "loss_ep": loss_ep, "loss_tr": loss_tr, "loss_va": loss_va, "confusion": conf}

    def _on_train_done(self, result):
        """Render a completed run on the UI thread and record it in the leaderboard/registry. On a
        preview result NOTHING is presented as a real number: the metric cards show a ``preview`` token
        and every plot is drawn dashed/grey under the loud red banner. The run is appended to
        ``ml_runs`` (persisted with the session), and Save/Export are enabled."""
        if result is None:
            return
        preview = bool(result.get("preview"))
        self._preview_banner.setVisible(preview)
        token = "preview" if preview else "—"
        for lab in self._metric_values.values():
            lab.setText(token)
        _grey = pg.mkPen((150, 150, 150), width=1, style=Qt.PenStyle.DashLine)
        _amber = pg.mkPen((200, 90, 0), width=1, style=Qt.PenStyle.DashLine)
        _ref = pg.mkPen((205, 205, 205), width=1)
        self._importance_plot.clear()
        self._importance_plot.plot(result["wn"], result["importance"], pen=_grey)
        self._curve_plot.clear()
        self._curve_plot.plot(result["lc_n"], result["lc_rho"], pen=_grey,
                              symbol="o", symbolSize=6, symbolBrush=(150, 150, 150))
        self._calibration_plot.clear()
        self._calibration_plot.plot([0, 1], [0, 1], pen=_ref)
        self._calibration_plot.plot(result["cal_x"], result["cal_y"], pen=None,
                                    symbol="o", symbolSize=6, symbolBrush=(150, 150, 150))
        self._roc_plot.clear()
        self._roc_plot.plot([0, 1], [0, 1], pen=_ref)
        self._roc_plot.plot(result["roc_fpr"], result["roc_tpr"], pen=_amber)
        self._loss_plot.clear()
        self._loss_plot.plot(result["loss_ep"], result["loss_tr"], pen=_grey)
        self._loss_plot.plot(result["loss_ep"], result["loss_va"], pen=_amber)
        _conf = result.get("confusion") or [[0, 0], [0, 0]]
        for _r in range(2):
            for _c in range(2):
                self._confusion.setItem(_r, _c, QTableWidgetItem(str(_conf[_r][_c])))
        self._runs.append({"model": result.get("model") or "—", "target": result.get("target") or "—",
                           "rho": token, "auc": token, "status": "preview" if preview else "done",
                           "preview": preview, "registered": False})
        self._persist_runs()
        self._refresh_leaderboard()
        self._registry_btns["Save model"].setEnabled(True)
        self._registry_btns["Export package"].setEnabled(True)
        self._status.setText("Preview run complete — synthetic, not your data." if preview
                             else "Run complete.")

    def _on_train_error(self, exc):
        self._status.setText(f"Run failed: {exc}")
        _logger.warning("ml preview run failed: %s", exc)

    # ---- leaderboard / registry persistence (round-trips through the session) -------------------

    def _session_state(self):
        """The live session AppState via the targeting bridge, or None before Targeting Setup is built.
        ``ml_runs`` is a SAVABLE (unrouted) key, so a whole-value write fires the session dirty hook."""
        return getattr(self._targeting_bridge, "state", None)

    def _load_runs_from_state(self):
        self._runs = list((self._session_state() or {}).get("ml_runs") or [])
        self._refresh_leaderboard()
        self._refresh_registry()

    def _persist_runs(self):
        st = self._session_state()
        if st is not None:
            st["ml_runs"] = list(self._runs)   # whole-value write → marks the session dirty + saves it

    def _refresh_leaderboard(self):
        self._leaderboard.setRowCount(0)
        for run in self._runs:
            r = self._leaderboard.rowCount()
            self._leaderboard.insertRow(r)
            cells = [run.get("model", "—"), run.get("target", "—"), run.get("rho", "—"),
                     run.get("auc", "—"), run.get("status", "—")]
            for c, text in enumerate(cells):
                self._leaderboard.setItem(r, c, QTableWidgetItem(str(text)))

    def _refresh_registry(self):
        reg = [r for r in self._runs if r.get("registered")]
        self._registry_lbl.setText(
            "No models registered yet." if not reg else
            "Registered: " + ", ".join(f"{r.get('model', '?')} → {r.get('target', '?')}" for r in reg))

    def _on_save_model(self):
        if not self._runs:
            self._status.setText("Nothing to register — run a model first.")
            return
        self._runs[-1]["registered"] = True
        self._runs[-1]["status"] = "registered"
        self._persist_runs()
        self._refresh_leaderboard()
        self._refresh_registry()
        self._status.setText("Model registered — it is saved with the session.")

    def _on_export_package(self):
        from qtpy.QtWidgets import QFileDialog
        import json
        if not self._runs:
            self._status.setText("Nothing to export — run a model first.")
            return
        path, _ = QFileDialog.getSaveFileName(self.root, "Export model package",
                                              "ml_model_package.json", "Model package (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"format": "ml-preview-package", "run": self._runs[-1]}, f, indent=2)
            self._status.setText(f"Exported package → {path}")
        except Exception as e:                                   # never let a bad path crash the tab
            self._status.setText(f"Could not export: {e}")

    def _on_load_model(self):
        from qtpy.QtWidgets import QFileDialog
        import json
        path, _ = QFileDialog.getOpenFileName(self.root, "Load model package", "",
                                              "Model package (*.json)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                pkg = json.load(f)
        except Exception as e:
            self._status.setText(f"Could not load package: {e}")
            return
        run = dict(pkg.get("run") or {})
        run["status"] = "loaded"
        self._runs.append(run)
        self._persist_runs()
        self._refresh_leaderboard()
        self._status.setText(f"Loaded model from {path}")


def build_ml_widget(ctx=None, *, _explore_source=None, _targeting_bridge=None, cfg=None,
                    _label_css=None):
    """Thin factory for the Machine Learning tab — mirrors the sibling ``build_*_widget`` builders,
    returning the panel's root ``QWidget`` so ``main()``'s delegator and the ``AnalysisPanel``
    injection stay uniform. The controller anchors itself to ``root`` (``root._ml_panel``) so its
    signal slots outlive the factory return."""
    return _MlPanel(ctx, _explore_source=_explore_source, _targeting_bridge=_targeting_bridge,
                    cfg=cfg, _label_css=_label_css).root
