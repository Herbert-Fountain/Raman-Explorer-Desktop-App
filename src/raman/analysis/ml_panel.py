"""ml_panel.py — the "Machine Learning" window. LAYOUT + a design system (Qt shell; compute is a stub).

WHAT THIS TAB IS FOR. Train single-cell Raman → stain predictors, validate them honestly, explain them,
and register them — so one Raman measurement on unstained cells eventually yields a virtual multiplex
readout. Live/dead is one worked example, not a hardcoded type. Design record:
``docs/superpowers/specs/2026-07-15-ml-tab-design.md`` (§15.1 fixes the visible layout), amended by
``2026-07-19-ml-plan-revision-and-chemical-priors.md``.

BUILD STATUS (2026-07-23): LAYOUT + VISUAL SYSTEM. The four internal sub-tabs, their controls, the honesty
banners and the result placeholders are built and laid out — and, following a UI/UX-expert review pass
(2026-07-23), restyled into one calm, hardcoded-light scientific instrument: a single teal accent, a
light pyqtgraph theme so the plots belong to the page, a four-step type scale, white "card" group boxes,
graded left-accent honesty bars, a primary run action in a persistent footer, aligned availability badges,
and deliberate empty states. No training / evaluation compute is connected yet — that wiring goes off the
UI thread via ``qt_worker.run_task`` (``group="ml-train"``); the stub ``_compute_run`` is the exact
config-in / result-dict-out seam the real training slots into. Kept Qt-thin: every eventual number comes
from the pure layer, never computed here.

THREE THINGS THIS SKELETON DELIBERATELY MAKES UNMISSABLE (they are the point of the plan; the redesign
re-weights them, it never removes them):

* **The within-batch honesty banner** — a single-batch result is never presented as generalization.
* **Target shortcuts badged by real data availability** — the picker is generic ("any per-cell
  column"); the named stains are convenience shortcuts, each saying whether a label exists yet, so the UI
  cannot quietly promise a stain that has no data.
* **Controls beside every score** — a morphology-only baseline and a label-permutation null sit in the
  same row as the model metrics, so "beats chance" and "beats trivial" are always visible.
"""
from __future__ import annotations

from qtpy.QtCore import Qt
from qtpy.QtGui import QColor, QFont
from qtpy.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem, QTabWidget,
    QVBoxLayout, QWidget,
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

# ---- design tokens (one accent, a 4-step type scale, an 8px spacing grid; hardcoded light) ----------
_ACCENT = "#2C6E8F"          # the single brand accent — buttons, selected tab, primary plot pen
_ACCENT_HOVER = "#35809E"
_WARM = "#C6792F"            # the consistent "control / second series" colour (ROC chance, loss val)
_INK = "#1F2933"             # darkest text (values, card labels)
_INK_TITLE = "#2A2A2E"       # section titles
_BODY = "#333333"            # field labels / body
_MUTED = "#6E6E74"           # helper captions
_HAIRLINE = "#E5E5E9"        # card borders / rules
_PLOT_BG = "#FFFFFF"
_PLOT_FG = "#3A3A3A"
_PLOT_AXIS = "#B8B8B8"

#: Availability-badge palettes (bg, fg, border) — one consistent recipe (soft tint + matching border +
#: darker text at the same lightness relationship), so the badges read as one authoritative family.
_BADGE_STYLES = {
    "data": ("#E7F3EC", "#2E7D4F", "#BFE0CB"),
    "no data": ("#F0F0F2", "#8A8A90", "#DEDEE2"),
    "metadata": ("#E8EEF6", "#35618E", "#C6D8ED"),
    "structural": ("#E8EEF6", "#35618E", "#C6D8ED"),
    "needs DNA stain": ("#FBF1DC", "#9A7420", "#EBD9A6"),
    "gated": ("#FBF1DC", "#9A7420", "#EBD9A6"),
    "optimistic": ("#FBF1DC", "#9A7420", "#EBD9A6"),   # registered-but-within-batch (green would over-claim)
}

# Honesty bars, ranked by ROLE via a shared left-accent-bar pattern (not just hue): amber = permanent
# methodological caveat; red = build/data status (loudest); blue = interpretive guidance (quietest).
_BANNER_WARN = ("border-left:3px solid #C99A2E; background:#FBF3DD; color:#6B5A1E; "
                "padding:8px 12px; border-radius:4px;")
_BANNER_INFO = ("border-left:3px solid #3B6FA0; background:#F2F6FB; color:#245A9E; "
                "padding:8px 12px; border-radius:4px;")
_BANNER_PREVIEW = ("border-left:4px solid #C0392B; background:#FDECEA; color:#A12525; "
                   "padding:8px 12px; border-radius:4px;")

#: One stylesheet scoped to the ML panel root (set on the root widget → applies to it + descendants only,
#: so it can't collide with napari or the sibling analysis panels). Segoe UI for reliable ρ/β/γ/cm⁻¹/→.
_ROOT_QSS = f"""
#ml_root {{ font-family: 'Segoe UI', 'Segoe UI Symbol', sans-serif; }}
#ml_title {{ font-size: 16px; font-weight: 600; color: {_INK_TITLE}; }}
#ml_subtitle {{ font-size: 10px; color: {_MUTED}; }}
#ml_status_pill {{ font-size: 10px; color: #5A5A62; background: #ECECEF; border: 1px solid #CFCFD6;
                   border-radius: 9px; padding: 2px 9px; }}
#ml_header {{ border-bottom: 1px solid {_HAIRLINE}; }}
QGroupBox {{ background: #FFFFFF; border: 1px solid {_HAIRLINE}; border-radius: 6px;
             margin-top: 12px; padding: 10px 14px 12px 14px;
             font-size: 13px; font-weight: 600; color: {_INK_TITLE}; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 10px;
                    padding: 0 4px; }}
QLabel {{ color: {_BODY}; font-size: 10.5px; }}
QComboBox, QLineEdit {{ background: #FFFFFF; border: 1px solid #C9C9CF; border-radius: 4px;
                        padding: 3px 6px; color: {_BODY}; }}
QComboBox:focus, QLineEdit:focus {{ border-color: {_ACCENT}; }}
QComboBox:disabled, QLineEdit:disabled {{ background: #F4F4F6; color: #A6A6AC; }}
QCheckBox {{ color: {_BODY}; }}
QTabWidget#ml_subtabs::pane {{ border: none; border-top: 1px solid {_HAIRLINE}; }}
QTabBar::tab {{ padding: 8px 18px; color: #85858C;
                background: transparent; border: none; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {_INK_TITLE}; border-bottom: 2px solid {_ACCENT}; }}
QTabBar::tab:hover {{ color: {_INK_TITLE}; }}
QPushButton#primary {{ background: {_ACCENT}; color: white; border: none; border-radius: 6px;
                       padding: 7px 18px; font-size: 11px; font-weight: 600; min-height: 20px; }}
QPushButton#primary:hover {{ background: {_ACCENT_HOVER}; }}
QPushButton#primary:disabled {{ background: #C9D4DA; color: #F2F4F5; }}
QPushButton#secondary {{ background: #FFFFFF; color: {_BODY}; border: 1px solid #C9C9CF;
                         border-radius: 6px; padding: 6px 14px; font-size: 10.5px; }}
QPushButton#secondary:hover {{ border-color: {_ACCENT}; color: {_ACCENT}; }}
QPushButton#secondary:disabled {{ color: #B4B4BA; border-color: #E2E2E6; }}
#ml_footer {{ border-top: 1px solid #DADADA; background: #FBFBFC; }}
QTableWidget {{ border: 1px solid {_HAIRLINE}; border-radius: 4px; gridline-color: #ECECEF;
                font-size: 10.5px; }}
QHeaderView::section {{ background: #F6F6F8; color: {_MUTED}; border: none;
                        border-bottom: 1px solid {_HAIRLINE}; padding: 4px 6px; font-weight: 600; }}
"""


def _chip(text, kind):
    """A small availability/trust badge — one consistent pill recipe (fixed height, full radius, tinted
    fill + matching border + darker text), so every badge reads as a member of one family."""
    lb = QLabel(text)
    bg, fg, bd = _BADGE_STYLES.get(kind, _BADGE_STYLES["no data"])
    lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lb.setFixedHeight(20)
    lb.setStyleSheet(f"background:{bg}; color:{fg}; border:1px solid {bd}; border-radius:10px; "
                     f"padding:0 8px; font-size:9px; font-weight:600;")
    return lb


def _banner(text, tone="warn"):
    """A full-width honesty/notice strip. ``warn`` = amber permanent caveat; ``info`` = blue guidance.
    Both use a left-accent bar so they read as ranked annotation, not content."""
    lb = QLabel(text)
    lb.setWordWrap(True)
    lb.setStyleSheet(_BANNER_WARN if tone == "warn" else _BANNER_INFO)
    return lb


def _note(text):
    """A muted, word-wrapped explanatory label (the 'refusals explain themselves' idiom)."""
    lb = QLabel(text)
    lb.setWordWrap(True)
    lb.setStyleSheet(f"color:{_MUTED}; font-size:9.5px;")
    return lb


class _MlPanel:
    """The Machine Learning window as a controller class. Layout + a scoped design system for now (see
    module docstring): builds the sub-tabs, controls, honesty banners and result placeholders, but connects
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
        w.setObjectName("ml_root")
        w.setStyleSheet(_ROOT_QSS)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(10)
        lay.addWidget(self._build_header())

        tabs = QTabWidget()
        tabs.setObjectName("ml_subtabs")
        # Set the tab font in CODE (not the stylesheet): a QSS font-size on QTabBar::tab is drawn but the
        # tab's size hint is computed from the widget font, so a larger QSS font overflows and clips the
        # label text on both edges. Setting it here makes the size hint match what is drawn.
        _tf = tabs.font()
        _tf.setPointSizeF(10.0)
        _tf.setWeight(QFont.Weight.DemiBold)
        tabs.tabBar().setFont(_tf)
        tabs.addTab(self._build_configure_tab(), "Configure")               # composite: scroll + footer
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
        # Populate the data-dependent surfaces (cell count, target picker, batch gating) from the live
        # Explore dataset. Guarded: before a session is loaded get_art() is None and these stay at their
        # placeholders. Because the mode is rebuilt on every switch, this runs with the current dataset
        # each time the window is opened — so no persistent art-rebuilt listener is needed (which would
        # leak across the rebuilt-each-switch panels).
        self._refresh_from_dataset()

    # ---- data-dependent surfaces (wired to the live Explore dataset) ---------------------------

    def _dataset(self):
        """The live Explore ``RamanDataset`` (same object), or None before a session is built. All reads
        below are attribute-guarded so a partial/legacy art never raises."""
        src = self._explore_source
        return src.get_art() if src is not None else None

    def _refresh_from_dataset(self):
        art = self._dataset()
        ids = getattr(art, "ids", None) if art is not None else None
        if ids is not None:
            try:
                n = int(len(ids))
            except TypeError:
                n = 0
            self._cells_label.setText(f"Active well — {n:,} cells")
        self._populate_targets(art)
        self._apply_batch_gating(art)

    def _populate_targets(self, art):
        """Fill the generic target picker with the REAL per-cell columns present in the dataset — FL
        readouts (the actual labels, e.g. Live/Dead), open ``sample_meta`` columns, and cell area — so the
        picker stops being a dead placeholder. The named-stain shortcuts below it stay as guidance."""
        if art is None:
            return
        cols = []
        for name in (getattr(art, "fl", None) or {}):
            cols.append(f"FL · {name}")
        for name in (getattr(art, "sample_meta", None) or {}):
            cols.append(str(name))
        if getattr(art, "area", None) is not None:
            cols.append(getattr(art, "area_label", None) or "Cell area")
        keep = self._target_combo.currentText()
        self._target_combo.blockSignals(True)
        self._target_combo.clear()
        self._target_combo.addItem("Choose a per-cell column…")
        for c in dict.fromkeys(cols):          # de-dupe, preserve order
            self._target_combo.addItem(c)
        idx = self._target_combo.findText(keep)
        self._target_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._target_combo.blockSignals(False)

    def _apply_batch_gating(self, art):
        """Drive the leave-one-batch-out availability from the REAL batch count (per-cell ``batch_id``),
        not static text: LOBO is a valid split only with ≥ 2 batches. Deep models stay gated on broader
        data growth (a batch count alone does not unlock them)."""
        n_batches = 1
        bid = getattr(art, "batch_id", None) if art is not None else None
        if bid is not None:
            try:
                n_batches = len({str(b) for b in bid})
            except TypeError:
                n_batches = 1
        lobo_ok = n_batches >= 2
        model = self._split_combo.model()
        item = model.item(1) if hasattr(model, "item") else None
        if item is not None:
            item.setEnabled(lobo_ok)
        self._split_combo.setItemText(
            1, "Leave-one-batch-out" if lobo_ok else "Leave-one-batch-out (needs ≥ 2 batches)")

    def _build_header(self):
        """A real header block: a window title, the mission sentence demoted to a subtitle, and the
        provisional build-status split out into a glanceable pill (not buried in the prose)."""
        bar = QFrame()
        bar.setObjectName("ml_header")
        h = QVBoxLayout(bar)
        h.setContentsMargins(2, 2, 2, 10)
        h.setSpacing(3)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Machine learning · virtual staining")
        title.setObjectName("ml_title")
        top.addWidget(title)
        top.addStretch(1)
        pill = QLabel("Layout preview — compute being wired")
        pill.setObjectName("ml_status_pill")
        top.addWidget(pill)
        h.addLayout(top)
        sub = QLabel("Train single-cell Raman → stain predictors, validate them honestly, explain them, "
                     "and register them.")
        sub.setObjectName("ml_subtitle")
        sub.setWordWrap(True)
        h.addWidget(sub)
        return bar

    @staticmethod
    def _scroll(inner, name):
        """Wrap a tall sub-tab page in a frameless resizable scroll area so it never clips."""
        sa = QScrollArea()
        sa.setObjectName(name)
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setWidget(inner)
        return sa

    @staticmethod
    def _style_plot(plot):
        """Give a pyqtgraph PlotWidget the app's light theme PER WIDGET (not the global pg config, which
        would recolour the sibling panels' plots too): white ground, muted axes + ticks, a faint grid, and
        no SI-prefix rescale (so ρ shows its natural 0.15–0.40 range, not '(×0.001) 150–400')."""
        plot.setBackground(_PLOT_BG)
        plot.setMinimumHeight(150)
        for ax_name in ("left", "bottom"):
            ax = plot.getAxis(ax_name)
            ax.setPen(pg.mkPen(_PLOT_AXIS, width=1))
            ax.setTextPen(pg.mkPen("#555555"))
            try:
                ax.enableAutoSIPrefix(False)
            except Exception:
                pass
        plot.showGrid(x=True, y=True, alpha=0.12)
        return plot

    # ---- 1) Configure --------------------------------------------------------------------------

    def _build_configure_tab(self):
        """The Configure sub-tab = a scrollable body + a PERSISTENT footer holding the primary run action,
        so 'Train and evaluate' is always visible without scrolling past four sections (Fitts-correct)."""
        tab = QWidget()
        v = QVBoxLayout(tab)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self._scroll(self._build_configure_body(), "ml_configure"), 1)
        v.addWidget(self._build_run_footer())
        return tab

    def _build_configure_body(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(12)

        data_box = QGroupBox("Data and split")
        dform = QFormLayout(data_box)
        dform.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        dform.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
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
        tv.setSpacing(8)
        self._target_combo = QComboBox()
        self._target_combo.addItem("Choose a per-cell column…")
        self._target_combo.wheelEvent = lambda e: e.ignore()
        tv.addWidget(self._target_combo)
        tv.addWidget(_note("Shortcuts — the picker is generic; these are convenience, badged by "
                           "whether a real label exists today:"))
        tv.addWidget(self._build_target_grid())
        v.addWidget(tgt_box)

        model_box = QGroupBox("Model")
        mform = QFormLayout(model_box)
        mform.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        mform.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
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
        hform.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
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
        v.addStretch(1)
        return page

    def _build_target_grid(self):
        """The seven target shortcuts as an aligned grid: name column, a fixed-width badge column (so
        every badge shares one left/right edge), and a wrapping description column that starts on a common
        x. A ragged per-row layout made the availability matrix — the 'what can I train today' decision —
        impossible to scan down a column; the grid fixes that."""
        box = QWidget()
        g = QGridLayout(box)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(6)
        g.setColumnMinimumWidth(1, 108)          # the widest badge ('needs DNA stain') sets the column
        g.setColumnStretch(2, 1)
        self._target_rows = {}
        for r, (name, badge, gloss) in enumerate(TARGET_SHORTCUTS):
            nm = QLabel(name)
            nm.setStyleSheet(f"color:{_INK}; font-size:10.5px; font-weight:500;")
            nm.setMinimumWidth(150)
            chip = _chip(badge, badge)
            chip_cell = QWidget()
            ch = QHBoxLayout(chip_cell)
            ch.setContentsMargins(0, 0, 0, 0)
            ch.addWidget(chip)
            ch.addStretch(1)
            gl = _note(gloss)
            g.addWidget(nm, r, 0, Qt.AlignmentFlag.AlignVCenter)
            g.addWidget(chip_cell, r, 1, Qt.AlignmentFlag.AlignVCenter)
            g.addWidget(gl, r, 2, Qt.AlignmentFlag.AlignVCenter)
            self._target_rows[name] = (nm, chip, gl)
        return box

    def _build_run_footer(self):
        """The persistent footer bar: the sole accent-primary action + the run status, kept together and
        always on screen (lifted out of the scroll region so it is never below the fold)."""
        bar = QFrame()
        bar.setObjectName("ml_footer")
        rr = QHBoxLayout(bar)
        rr.setContentsMargins(14, 10, 14, 10)
        self._train_btn = QPushButton("Train and evaluate")
        self._train_btn.setObjectName("primary")
        self._train_btn.setToolTip("Runs the wired training path with a synthetic preview — real "
                                   "spectra are not connected yet.")
        self._train_btn.clicked.connect(self._on_train)
        self._status = QLabel("")
        self._status.setStyleSheet(f"color:{_MUTED}; font-size:10px;")
        rr.addWidget(self._train_btn)
        rr.addStretch(1)
        rr.addWidget(self._status)
        return bar

    # ---- 2) Results ----------------------------------------------------------------------------

    def _build_results(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(12)
        v.addWidget(_banner(
            "Within-batch / optimistic — generalization to a new sample is not established. "
            "Leave-one-batch-out (LOBO) with batch-level confidence intervals unlocks once ≥ 2 "
            "preparations exist."))

        # Hidden until a preview run completes; a loud reminder that the numbers on screen are synthetic.
        self._preview_banner = QLabel(
            "Preview run — synthetic placeholder, NOT your data. The training path is wired; connecting "
            "real spectra and leave-one-batch-out is the next step.")
        self._preview_banner.setWordWrap(True)
        self._preview_banner.setStyleSheet(_BANNER_PREVIEW)
        self._preview_banner.setVisible(False)
        v.addWidget(self._preview_banner)

        # Metric cards: the two MODEL scores and the two mandated CONTROL scores staged as two groups with
        # a hairline between, so "model beats null" reads pre-attentively (not four identical KPIs).
        self._metric_values = {}
        cards = QWidget()
        cg = QHBoxLayout(cards)
        cg.setContentsMargins(0, 0, 0, 0)
        cg.setSpacing(10)
        cg.addWidget(self._metric_group("Model", [
            ("rho", "Regression · Spearman ρ", "survives out-of-batch"),
            ("auc", "Classification · ROC-AUC", "flagged when its CI includes chance")], control=False), 1)
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.VLine)
        rule.setStyleSheet(f"color:#D8DBDF; background:#D8DBDF;")
        rule.setFixedWidth(1)
        cg.addWidget(rule)
        cg.addWidget(self._metric_group("Control · null floor", [
            ("morph", "Morphology only", "shape + scale — the honest null"),
            ("perm", "Label permutation", "null floor")], control=True), 1)
        v.addWidget(cards)
        v.addWidget(_banner(
            "Defensible spectral claim: the morphology-residualised, out-of-batch ρ — the increment "
            "Raman adds after shape and scale are removed. Never a Raman AUC without the shape "
            "baseline beside it.", tone="info"))

        # Hero: the spectral importance map, full width — the interpretability centrepiece.
        self._importance_plot = pg.PlotWidget()
        self._importance_plot.setLabel("bottom", "Raman Shift (cm⁻¹)", **self._label_css)
        self._importance_plot.setLabel("left", "Importance", **self._label_css)
        self._style_plot(self._importance_plot)
        self._importance_plot.setMinimumHeight(210)
        v.addWidget(self._plot_card(
            "Spectral importance map", self._importance_plot,
            "Importance over the mean spectrum → biomolecular breakdown (protein / lipid / nucleic-acid) "
            "via the chemical prior, with a SHAP / attention toggle. Only the CH-stretch is robustly "
            "detected; 1900–2200 cm⁻¹ is the noise reference.", caveat=True))

        # The four smaller diagnostics in a 2-column grid (roughly halves the scroll; side-by-side compare).
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        self._calibration_plot = pg.PlotWidget()
        self._calibration_plot.setLabel("bottom", "Predicted", **self._label_css)
        self._calibration_plot.setLabel("left", "Observed", **self._label_css)
        self._style_plot(self._calibration_plot)
        grid.addWidget(self._plot_card(
            "Per-cell trust", self._calibration_plot,
            "Calibration (reliability) curve · conformal prediction interval · out-of-distribution "
            "abstain. At 6.6% prevalence, read as triage (≈ 2× enrichment), not a per-cell verdict.",
            caveat=True), 0, 0)

        cls_card = QGroupBox("Classification detail")
        clv = QHBoxLayout(cls_card)
        self._roc_plot = pg.PlotWidget()
        self._roc_plot.setLabel("bottom", "False positive rate", **self._label_css)
        self._roc_plot.setLabel("left", "True positive rate", **self._label_css)
        self._style_plot(self._roc_plot)
        self._roc_legend = self._roc_plot.addLegend(offset=(-8, 8),
                                                    labelTextColor="#555555", brush=(255, 255, 255, 210))
        clv.addWidget(self._roc_plot, 2)
        self._confusion = QTableWidget(2, 2)
        self._confusion.setHorizontalHeaderLabels(["Pred −", "Pred +"])
        self._confusion.setVerticalHeaderLabels(["True −", "True +"])
        self._confusion.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._confusion.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._confusion.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._confusion.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._confusion.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._confusion.setFixedWidth(232)
        self._confusion.setFixedHeight(132)       # a 2x2 matrix should be compact, not stretch plot-tall
        clv.addWidget(self._confusion, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(cls_card, 0, 1)

        self._curve_plot = pg.PlotWidget()
        self._curve_plot.setLabel("bottom", "Training cells", **self._label_css)
        self._curve_plot.setLabel("left", "Held-out ρ", **self._label_css)
        self._style_plot(self._curve_plot)
        grid.addWidget(self._plot_card(
            "Learning / data-sufficiency curve", self._curve_plot,
            "Interpolate within the observed range only — no fitted asymptote until ≥ 3 batches."), 1, 0)

        self._loss_plot = pg.PlotWidget()
        self._loss_plot.setLabel("bottom", "Epoch", **self._label_css)
        self._loss_plot.setLabel("left", "Loss", **self._label_css)
        self._style_plot(self._loss_plot)
        self._loss_legend = self._loss_plot.addLegend(offset=(-8, 8),
                                                      labelTextColor="#555555", brush=(255, 255, 255, 210))
        grid.addWidget(self._plot_card(
            "Training loss (deep models)", self._loss_plot,
            "Shown for deep models only; classical models have no loss curve."), 1, 1)

        v.addLayout(grid)
        v.addStretch(1)
        return page

    def _plot_card(self, title, plot, note_text, caveat=False):
        """A titled white card wrapping a plot + its interpretive caption. The caption is bound tight to
        the plot (small gap, a 2px left rule — amber for a load-bearing caveat, blue for framing) so the
        notes that constrain interpretation register as read-me, not fine print."""
        box = QGroupBox(title)
        bv = QVBoxLayout(box)
        bv.setSpacing(6)
        bv.addWidget(plot)
        note = QLabel(note_text)
        note.setWordWrap(True)
        rule = "#C99A2E" if caveat else "#3B6FA0"
        note.setStyleSheet(f"color:{_MUTED}; font-size:9.5px; border-left:2px solid {rule}; "
                           f"padding-left:8px;")
        bv.addWidget(note)
        return box

    def _metric_group(self, title, specs, control=False):
        """A titled container holding a pair of metric tiles laid out in a shared GRID (caption row /
        value row / qualifier row), so the two tiles' baselines align even when one qualifier wraps to two
        lines. Model vs Control get distinct containers (the control group is cooler-toned with a dashed
        border + a 'null floor' overline) so the model-beats-null comparison is spatial, not left to
        identical styling. The value label is registered in ``self._metric_values[key]``; a completed
        preview writes the ``preview`` token into it as a small pill — never a fabricated number."""
        box = QFrame()
        fill = "#F5F6F8" if control else "#FFFFFF"
        border = ("1px dashed #CDCFD6" if control else f"1px solid {_HAIRLINE}")
        box.setStyleSheet(f"QFrame {{ background:{fill}; border:{border}; border-radius:6px; }}")
        outer = QVBoxLayout(box)
        outer.setContentsMargins(10, 8, 10, 10)
        outer.setSpacing(6)
        over = QLabel(title.upper())
        over.setStyleSheet(f"color:{'#8A8A90' if control else _ACCENT}; font-size:9px; font-weight:700; "
                           f"letter-spacing:0.6px; border:none; background:transparent;")
        outer.addWidget(over)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(3)
        for c, (key, caption, sub) in enumerate(specs):
            cap = QLabel(caption)
            cap.setWordWrap(True)
            cap.setStyleSheet(f"color:{_INK}; font-size:12px; font-weight:600; border:none; "
                              f"background:transparent;")
            val = QLabel("—")
            val.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)  # hug content → a pill
            val.setStyleSheet(f"font-size:22px; color:#B9BDC4; border:none; background:transparent;")
            sub_lb = QLabel(sub)
            sub_lb.setWordWrap(True)
            sub_lb.setStyleSheet(f"color:{_MUTED}; font-size:9.5px; border:none; background:transparent;")
            grid.addWidget(cap, 0, c, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(val, 1, c, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(sub_lb, 2, c, Qt.AlignmentFlag.AlignTop)
            grid.setColumnStretch(c, 1)
            self._metric_values[key] = val
        outer.addLayout(grid)
        return box

    # ---- 3) Leaderboard and registry -------------------------------------------------------------

    def _build_registry(self):
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(14, 12, 14, 12)
        row.addStretch(1)
        col = QWidget()
        col.setMinimumWidth(640)                  # a comfortable reading width...
        col.setMaximumWidth(920)                  # ...capped so nothing strands in a wide void
        v = QVBoxLayout(col)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)

        lb_box = QGroupBox("Leaderboard")
        lv = QVBoxLayout(lb_box)
        self._leaderboard = QTableWidget(0, 5)
        self._leaderboard.setHorizontalHeaderLabels(["Model", "Target", "ρ", "ROC-AUC", "Status"])
        _lhh = self._leaderboard.horizontalHeader()
        _lhh.setStretchLastSection(True)
        _lhh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)          # Model
        _lhh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)          # Target
        _lhh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)  # ρ
        _lhh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)  # ROC-AUC
        self._leaderboard.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._leaderboard.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._leaderboard.verticalHeader().setVisible(False)   # the row-number gutter was noise + width
        lv.addWidget(self._leaderboard)
        lv.addWidget(_note("Every run for a target, ranked. Populated once a run completes in Configure."))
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
            b.setObjectName("secondary")
            b.setEnabled(txt == "Load model")     # Load works anytime; Save/Export need a completed run
            b.setToolTip(_tips[txt])
            b.clicked.connect(_handlers[txt])
            self._registry_btns[txt] = b
            bl.addWidget(b)
        bl.addStretch(1)
        rv.addWidget(btns)
        self._registry_lbl = QLabel("No models registered yet.")
        self._registry_lbl.setWordWrap(True)
        self._registry_lbl.setStyleSheet(f"color:{_MUTED};")
        rv.addWidget(self._registry_lbl)
        rv.addWidget(_note("Registered runs persist in the session (round-trip through Save/Load "
                           "Session). A portable package (skops / XGBoost-JSON / safetensors / ONNX + "
                           "manifest + card) is what Export writes — a JSON stub today."))
        v.addWidget(reg_box)
        v.addStretch(1)
        row.addWidget(col)
        row.addStretch(1)
        return page

    # ---- 4) Virtual staining -------------------------------------------------------------------

    def _build_virtual_staining(self):
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(14, 12, 14, 12)
        row.addStretch(1)
        col = QWidget()
        col.setMinimumWidth(640)
        col.setMaximumWidth(920)
        v = QVBoxLayout(col)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        v.addWidget(_banner("Gated on data growth — no virtual stain ships until it passes "
                            "held-out-batch validation.", tone="info"))
        intro = QLabel(
            "The product output: fan one unstained spectrum across every registered stain model → a "
            "predicted multiplex vector. Each score is tagged “predicted”, with a trust badge and a "
            "per-cell interval.")
        intro.setWordWrap(True)
        v.addWidget(intro)

        reg_box = QGroupBox("Registered stain models")
        rv = QVBoxLayout(reg_box)
        chips = QWidget()
        cl = QHBoxLayout(chips)
        cl.setContentsMargins(0, 4, 0, 0)
        # Live/Dead is registered but WITHIN-BATCH → amber (optimistic), not green: green would read as
        # "passed", which is exactly the caveat the honesty banners work to establish.
        cl.addWidget(_chip("Live/Dead · within-batch", "optimistic"))
        for nm in ("SA-β-gal", "Click-iT EdU", "γ-H2AX"):
            cl.addWidget(_chip(f"{nm} · not registered", "no data"))
        cl.addStretch(1)
        rv.addWidget(chips)
        v.addWidget(reg_box)

        # A ghosted placeholder for the eventual predicted-multiplex output — visibly disabled so it is
        # never mistaken for a real prediction. It EXPANDS to fill the tab so the lower half never reads
        # as an unfinished void.
        ph = QFrame()
        ph.setMinimumHeight(160)
        ph.setStyleSheet("QFrame { border:1px dashed #D5D5DB; border-radius:6px; background:#FCFCFD; }")
        pl = QVBoxLayout(ph)
        pl.addStretch(1)
        msg = QLabel("Predicted multiplex vector appears here once a model is registered\n"
                     "(one unstained spectrum → a predicted score per registered stain).")
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        msg.setStyleSheet(f"color:#7A7A82; font-size:11px; border:none; background:transparent;")
        pl.addWidget(msg)
        pl.addStretch(1)
        v.addWidget(ph, 1)                         # stretch → fills the remaining vertical space
        row.addWidget(col)
        row.addStretch(1)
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
        # Synthetic curves for the result plots — all clearly-preview, drawn dashed/muted under the
        # red banner, never presented as real numbers. Each is the shape the real training will fill.
        lc_n = np.array([200, 500, 1000, 1500, 2000], dtype=float)      # learning curve (observed range)
        # Arbitrary synthetic shape — deliberately NOT plateauing at the project's real headline rho
        # (~0.40), so a preview curve can never be mistaken for (or leak) the actual result.
        lc_rho = np.array([0.28, 0.44, 0.55, 0.63, 0.68])
        cal_x = np.linspace(0.05, 0.95, 10)                             # calibration (reliability)
        cal_y = np.clip(cal_x + rng.normal(0.0, 0.05, cal_x.size), 0.0, 1.0)
        roc_fpr = np.linspace(0.0, 1.0, 25)                            # ROC
        roc_tpr = np.clip(roc_fpr ** 0.5 + 0.05, 0.0, 1.0)
        loss_ep = np.arange(1, 21, dtype=float)                        # loss (deep-only)
        loss_tr = 1.0 / np.sqrt(loss_ep) + 0.10
        loss_va = 1.0 / np.sqrt(loss_ep) + 0.18
        conf = [[1800, 60], [80, 55]]                                  # 2x2 confusion counts
        return {"preview": True, "target": cfg.get("target"), "model": cfg.get("model"),
                "config": {"modalities": cfg.get("modalities"), "split": cfg.get("split"),
                           "auto_hpo": cfg.get("auto_hpo")},
                "wn": wn, "importance": imp, "lc_n": lc_n, "lc_rho": lc_rho,
                "cal_x": cal_x, "cal_y": cal_y, "roc_fpr": roc_fpr, "roc_tpr": roc_tpr,
                "loss_ep": loss_ep, "loss_tr": loss_tr, "loss_va": loss_va, "confusion": conf}

    def _on_train_done(self, result):
        """Render a completed run on the UI thread and record it in the leaderboard/registry. On a
        preview result NOTHING is presented as a real number: the metric cards show a ``preview`` token
        (as a small pill) and every plot is drawn muted/dashed under the loud red banner. The run is
        appended to ``ml_runs`` (persisted with the session), and Save/Export are enabled."""
        if result is None:
            return
        preview = bool(result.get("preview"))
        self._preview_banner.setVisible(preview)
        token = "preview" if preview else "—"
        for lab in self._metric_values.values():
            lab.setText(token)
            if preview:
                # An amber "provisional" pill (hugs content via the Maximum size policy set at build) —
                # visibly a status token, not a form field, and never a fabricated number.
                lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lab.setStyleSheet("font-size:11px; font-weight:600; color:#9A7420; background:#FBF1DC; "
                                  "border:none; border-radius:9px; padding:2px 12px;")
            else:
                lab.setStyleSheet(f"font-size:22px; color:{_INK}; border:none; background:transparent;")
        # Light-ground pens (tuned so preview data is visible on white; still dashed to read as provisional).
        _preview = pg.mkPen((91, 127, 146), width=1.6, style=Qt.PenStyle.DashLine)   # muted teal
        _warm = pg.mkPen((198, 121, 47), width=1.8, style=Qt.PenStyle.DashLine)      # control / second
        _ref = pg.mkPen((176, 176, 182), width=1, style=Qt.PenStyle.DashLine)        # reference / chance
        _sym = (91, 127, 146)
        self._importance_plot.clear()
        self._importance_plot.plot(result["wn"], result["importance"], pen=_preview)
        self._curve_plot.clear()
        self._curve_plot.plot(result["lc_n"], result["lc_rho"], pen=_preview,
                              symbol="o", symbolSize=6, symbolBrush=_sym, symbolPen=None)
        self._calibration_plot.clear()
        self._calibration_plot.plot([0, 1], [0, 1], pen=_ref)
        self._calibration_plot.plot(result["cal_x"], result["cal_y"], pen=None,
                                    symbol="o", symbolSize=6, symbolBrush=_sym, symbolPen=None)
        self._roc_legend.clear()
        self._roc_plot.clear()
        self._roc_plot.plot([0, 1], [0, 1], pen=_ref, name="Chance")
        self._roc_plot.plot(result["roc_fpr"], result["roc_tpr"], pen=_preview, name="Model")
        self._loss_legend.clear()
        self._loss_plot.clear()
        self._loss_plot.plot(result["loss_ep"], result["loss_tr"], pen=_preview, name="Train")
        self._loss_plot.plot(result["loss_ep"], result["loss_va"], pen=_warm, name="Validation")
        _conf = result.get("confusion") or [[0, 0], [0, 0]]
        for _r in range(2):
            for _c in range(2):
                # Honesty: a preview shows em-dashes, NOT the synthetic counts — a table of hard integers
                # reads as a real result (unlike a dashed curve), so it follows the metric-card discipline.
                it = QTableWidgetItem("—" if preview else str(_conf[_r][_c]))
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it.setBackground(QColor("#EAF4EC") if _r == _c else QColor("#FBF1DC"))  # diag TN/TP vs err
                self._confusion.setItem(_r, _c, it)
        self._runs.append({"model": result.get("model") or "—", "target": result.get("target") or "—",
                           "rho": token, "auc": token, "status": "preview" if preview else "done",
                           "preview": preview, "registered": False,
                           "config": result.get("config") or {}})   # keep the run's config with the record
        self._persist_runs()
        self._refresh_leaderboard()
        self._sync_registry_buttons()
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
        self._sync_registry_buttons()

    def _sync_registry_buttons(self):
        """Save/Export are actionable whenever ≥1 run exists — derive their enabled state from
        ``self._runs``, NOT only from a live train event. The panel is rebuilt on every mode switch and a
        saved session reloads ``ml_runs`` here, so without this a reopened session shows a populated
        leaderboard with Save/Export wrongly greyed out."""
        has = bool(self._runs)
        self._registry_btns["Save model"].setEnabled(has)
        self._registry_btns["Export package"].setEnabled(has)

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
                item = QTableWidgetItem(str(text))
                item.setToolTip(str(text))            # full value on hover (Model/Target may elide)
                if c in (2, 3):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._leaderboard.setItem(r, c, item)
        self._fit_leaderboard_height()

    def _fit_leaderboard_height(self):
        """Size the table to its rows so it neither reserves empty rows nor needs a vertical scrollbar
        for a handful of runs (keeps header + one row of air when empty)."""
        lb = self._leaderboard
        rh = lb.verticalHeader().defaultSectionSize() or 24
        header_h = lb.horizontalHeader().height() or 26
        visible = max(lb.rowCount(), 1)
        lb.setFixedHeight(min(int(header_h + visible * rh + 2 * lb.frameWidth() + 6), 320))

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
            # Validate the shape INSIDE the guard: a valid-JSON but wrong-shaped file (a top-level list,
            # or a non-mapping "run") must not crash the Qt slot — mirror _on_export_package's contract.
            if not isinstance(pkg, dict) or not isinstance(pkg.get("run"), dict):
                self._status.setText("Not a valid model package (missing a 'run' object).")
                return
            run = dict(pkg["run"])
        except Exception as e:                                   # never let a bad file crash the tab
            self._status.setText(f"Could not load package: {e}")
            return
        run["status"] = "loaded"
        self._runs.append(run)
        self._persist_runs()
        self._refresh_leaderboard()
        self._refresh_registry()                                # a loaded already-registered model shows up
        self._sync_registry_buttons()
        self._status.setText(f"Loaded model from {path}")


def build_ml_widget(ctx=None, *, _explore_source=None, _targeting_bridge=None, cfg=None,
                    _label_css=None):
    """Thin factory for the Machine Learning tab — mirrors the sibling ``build_*_widget`` builders,
    returning the panel's root ``QWidget`` so ``main()``'s delegator and the ``AnalysisPanel``
    injection stay uniform. The controller anchors itself to ``root`` (``root._ml_panel``) so its
    signal slots outlive the factory return."""
    return _MlPanel(ctx, _explore_source=_explore_source, _targeting_bridge=_targeting_bridge,
                    cfg=cfg, _label_css=_label_css).root
