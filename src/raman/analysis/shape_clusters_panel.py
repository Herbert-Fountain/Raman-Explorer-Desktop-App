"""shape_clusters_panel.py — the Results "Shape Clusters" tab. Qt shell only.

Every number shown here is computed by the pure layer (`imaging/shape_descriptors.py` +
`analysis/shape_clustering.py`); this module owns presentation, threading and selection wiring and
nothing else. Design record: ``docs/superpowers/specs/2026-07-19-shape-clustering-design.md``.

WHAT THIS TAB IS FOR. It answers "how many distinct shape classes are in this well", *including the
answer "none — this is a continuum"*, which is the expected answer for a monoculture and is presented
as a result rather than a failure.

THREE PRESENTATION RULES THAT ARE NOT COSMETIC:

* **The legend of drawn prototypes comes FIRST, above the scatter.** A screenshot of the top of the
  panel should be a complete result: the glyph row answers "what shapes are in my well", the scatter
  is only the evidence. Shape is also the redundant channel for colour — nothing here is encoded by
  colour alone.
* **Refusals explain themselves.** A greyed control with no reason is indistinguishable from a bug,
  so every disabled state carries the sentence that justifies it, and every rejected k on the sweep
  plot carries its disqualification reason.
* **Nothing is promoted to a grouping variable from this tab.** That wiring is a later phase; the
  button here reports what the gates decided and why. The structure gate is the one refusal with no
  override, because a continuum reported as classes is the failure mode the whole feature is built
  to avoid.

THIS TAB NEEDS NO RAMAN DATA. It reads segmentation outlines only, which is why
`AnalysisPanel.build()` had to be restructured to construct the tab widget even when the ctx carries
no spectra — a segmented well with no band results yet is this tab's primary use case.

BUILD STATUS (2026-07-20): VIEW ONLY, paused after phase 2 by decision. The "Use as Group Variable"
button is intentionally a placeholder — promoting a shape class to a grouping variable, and the
confound panel that must accompany it, are phase 4 and are NOT built. Resume note:
`docs/superpowers/specs/2026-07-19-shape-clustering-STATUS.md`.
"""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from qtpy.QtCore import Qt, QSize
from qtpy.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget, QHeaderView, QSizePolicy,
)

from raman.core.app_logging import get_logger as _get_logger
from raman.analysis.embedding_scatter import scatter_widget as _scatter_widget

_logger = _get_logger("shape")

#: Palette ORDER, not a new palette. The shared 8-entry cluster palette is matplotlib tab10, whose
#: entries 2 and 3 are green and red — so any k >= 4 would place red next to green. Reordering the
#: indices keeps the palette (and so the visual continuity with the Clustering tab) while separating
#: that pair on BOTH axes that matter: red does not appear at all until k = 7, and when it does it is
#: two positions from green rather than adjacent to it.
#:
#: (An earlier order, [0, 1, 4, 5, 2, 3, 6, 7], only delayed the collision — it put green and red at
#: positions 4 and 5, still neighbours. Deferring a problem is not the same as fixing it.)
SHAPE_PALETTE_ORDER = [0, 1, 4, 5, 2, 6, 3, 7]

#: Okabe-Ito, the standard colour-blind-safe qualitative set. Opt-in via the panel checkbox.
OKABE_ITO = [
    (230, 159, 0, 200), (86, 180, 233, 200), (0, 158, 115, 200), (240, 228, 66, 200),
    (0, 114, 178, 200), (213, 94, 0, 200), (204, 121, 167, 200), (120, 120, 120, 200),
]

#: Computed results keyed by the outline signature, so switching Explore<->Results (which rebuilds
#: the whole Results panel) does not re-run a multi-second compute. Cleared on session load.
_RESULT_CACHE = {}


def clear_result_cache():
    """Drop every cached shape-clustering result.

    Called from the session-restore path the instant the cell list is replaced, alongside the
    sample-point cache invalidation that sits one line above it and for the same reason. The cache is
    keyed by the outline signature, so a stale entry could never be *served* wrongly — but holding
    results for a session that is no longer open is a straight leak."""
    _RESULT_CACHE.clear()


def _seg_signature(cells):
    """Identity of the current segmentation, reusing `sample_pts_cache.seg_signature` VERBATIM.

    Not a second geometry hash. That module's recipe (id, centroid at 1 dp, area, exclusion state and
    the full outline polygon at 2 dp, order-independent) is deliberately matched to the precision the
    session CSV persists; its docstring records that a coarser digest double-rounds the stored values
    and disagrees ~19 %/cell. Inventing a second hash here is how that bug comes back.

    It also keys on the OUTLINE, not the cell id, which is what this panel needs: the redraw path
    mutates a cell's outline in place under a stable id, so an id-keyed cache would serve stale
    features for a redrawn cell for the rest of the session."""
    from raman.core.sample_pts_cache import seg_signature
    return seg_signature(cells)


def _palette(colour_blind_safe, base):
    pal = OKABE_ITO if colour_blind_safe else list(base or [])
    if not pal:
        return OKABE_ITO
    if colour_blind_safe:
        return pal
    return [pal[i % len(pal)] for i in SHAPE_PALETTE_ORDER]


def _rgba01(c):
    return (c[0] / 255.0, c[1] / 255.0, c[2] / 255.0, 1.0)


class _ShapeClustersPanel:
    """Controller for the tab. ``.root`` is the widget the factory returns."""

    def __init__(self, ctx=None, *, _targeting_bridge=None, cfg=None, _label_css=None,
                 _cluster_palette=None, _color_for_cid=None,
                 _apply_selection_to_scatter=None, _tick_font=None):
        self.ctx = ctx
        self._bridge = _targeting_bridge
        self._cfg = cfg or {}
        self._label_css = _label_css or {"font-size": "11pt", "color": "k"}
        self._base_palette = _cluster_palette
        self._color_for_cid = _color_for_cid
        self._apply_selection_to_scatter = _apply_selection_to_scatter
        self._tick_font = _tick_font
        self._res = None                 # the last computed result dict
        self._sig = None                 # signature the result was computed against
        self._cards = []                 # glyph cards, index-parallel with class index order
        self._entry = None               # our entry in the SHARED ctx.scatters registry
        self._selected_class = None
        self.root = None
        self._build()

    # ---------------------------------------------------------------- data access
    def _state(self):
        st = getattr(self._bridge, "state", None) if self._bridge is not None else None
        if st is None:
            st = getattr(self.ctx, "app_state", None)
        return st or {}

    def _cells(self):
        return list((self._state().get("mosaic_cells") or []))

    def _image_shape(self):
        bf = self._state().get("bf_img")
        return tuple(bf.shape[:2]) if bf is not None else None

    def _knob(self, key, default):
        try:
            return (self._cfg.get("shape_clustering") or {}).get(key, default)
        except Exception:
            return default

    # ---------------------------------------------------------------- build
    def _build(self):
        self.root = QWidget()
        lay = QVBoxLayout(self.root)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        self._banner = QLabel("")
        self._banner.setWordWrap(True)
        self._banner.setStyleSheet(
            "background:#eef4fb; border:1px solid #c3d6ea; border-radius:3px; padding:6px;")
        self._banner.setVisible(False)
        lay.addWidget(self._banner)

        # amber stale bar — glyphs stay visible for comparison rather than the panel going blank
        self._stale = QLabel("")
        self._stale.setWordWrap(True)
        self._stale.setStyleSheet(
            "background:#fff4e0; border:1px solid #e0b870; border-radius:3px; padding:6px;")
        self._stale.setVisible(False)
        lay.addWidget(self._stale)

        self._placeholder = QLabel("")
        self._placeholder.setWordWrap(True)
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setStyleSheet("color:#666; padding:28px; font-size:13px;")
        lay.addWidget(self._placeholder)

        # ---- legend of drawn prototypes: the panel's identity element, ABOVE the scatter ----
        self._legend_box = QGroupBox("Shape Class Legend")
        _lb = QVBoxLayout(self._legend_box)
        self._legend_scroll = QScrollArea()
        self._legend_scroll.setWidgetResizable(True)
        self._legend_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._legend_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._legend_scroll.setFixedHeight(228)
        self._legend_host = QWidget()
        self._legend_row = QHBoxLayout(self._legend_host)
        self._legend_row.setContentsMargins(2, 2, 2, 2)
        self._legend_row.setSpacing(8)
        self._legend_row.addStretch(1)
        self._legend_scroll.setWidget(self._legend_host)
        _lb.addWidget(self._legend_scroll)
        self._legend_box.setVisible(False)
        lay.addWidget(self._legend_box)

        # ---- middle row: scatter | controls ----
        mid = QHBoxLayout()
        self._scatter_host = QWidget()
        self._scatter_lay = QVBoxLayout(self._scatter_host)
        self._scatter_lay.setContentsMargins(0, 0, 0, 0)
        mid.addWidget(self._scatter_host, 1)
        mid.addWidget(self._build_controls(), 0)
        lay.addLayout(mid)

        # ---- k sweep + profile table ----
        self._sweep_box = QGroupBox("Number of Classes")
        _sb = QVBoxLayout(self._sweep_box)
        self._sweep_plot = pg.PlotWidget()
        self._sweep_plot.setBackground("w")
        self._sweep_plot.setMaximumHeight(190)
        self._sweep_plot.setLabel("bottom", "Number of classes", **self._label_css)
        self._sweep_plot.setLabel("left", "Silhouette", **self._label_css)
        self._polish(self._sweep_plot)
        _sb.addWidget(self._sweep_plot)
        self._sweep_hint = QLabel("")
        self._sweep_hint.setWordWrap(True)
        self._sweep_hint.setStyleSheet("color:#555; padding:2px;")
        _sb.addWidget(self._sweep_hint)
        self._sweep_box.setVisible(False)
        lay.addWidget(self._sweep_box)

        self._profile = QTableWidget(0, 0)
        self._profile.setVisible(False)
        self._profile.setMaximumHeight(190)
        lay.addWidget(self._profile)

        lay.addStretch(1)

        # THE STALE CHECK NEEDS A TRIGGER. Its two other call sites both run immediately after a
        # compute, where the comparison is sig == sig by construction, so without this the amber bar
        # could never fire in production. And the panel instance genuinely does outlive a
        # segmentation edit: `_switch_to_results` REUSES the built Results widget whenever
        # `_results_token()` is unchanged, and that token hashes each cell's id and FL readouts —
        # never its outline. A redraw is exactly the case `_seg_signature` exists for.
        _orig_show = self.root.showEvent

        def _on_show(ev):
            _orig_show(ev)
            try:
                self._refresh_state()
            except Exception:
                _logger.debug("shape panel refresh on show failed", exc_info=True)

        self.root.showEvent = _on_show
        self._refresh_state()

    def _polish(self, plot):
        """The shared Analysis-tab plot polish, in the parts that matter here: no autoSIPrefix (its
        '(x0.001)' annotation widens the axis label off the white area) and the standard tick font."""
        try:
            for ax in ("left", "bottom"):
                a = plot.getAxis(ax)
                a.enableAutoSIPrefix(False)
                if self._tick_font is not None:
                    a.setStyle(tickFont=self._tick_font)
        except Exception:
            _logger.debug("plot polish skipped", exc_info=True)

    def _build_controls(self):
        box = QGroupBox("Controls")
        box.setMaximumWidth(430)
        v = QVBoxLayout(box)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._method = QComboBox()
        self._method.addItem("K-means", "kmeans")
        self._method.addItem("HDBSCAN", "hdbscan")
        self._method.wheelEvent = lambda e: e.ignore()
        form.addRow("Clustering method:", self._method)

        # Checkbox ABOVE the spin box, and it DISABLES the spin box rather than using a magic 0.
        self._auto_k = QCheckBox()
        self._auto_k.setChecked(True)
        self._auto_k.toggled.connect(lambda on: self._k_spin.setEnabled(not on))
        form.addRow("Choose automatically:", self._auto_k)

        self._k_spin = QSpinBox()
        self._k_spin.setRange(2, 8)
        self._k_spin.setValue(3)
        self._k_spin.setEnabled(False)
        self._k_spin.setKeyboardTracking(False)
        self._k_spin.wheelEvent = lambda e: e.ignore()
        form.addRow("Number of classes:", self._k_spin)

        self._include_size = QCheckBox()
        self._include_size.setChecked(bool(self._knob("include_size", False)))
        form.addRow("Include cell size as a feature:", self._include_size)
        _sz = QLabel("With size included, “do the classes differ in size?” is not a "
                     "testable question.")
        _sz.setWordWrap(True)
        _sz.setStyleSheet("color:#666; font-size:11px; padding:0 0 4px 4px;")
        form.addRow("", _sz)

        self._mode = QComboBox()
        self._mode.addItem("Rigorous (held-out half)", "rigorous")
        self._mode.addItem("All cells (exploratory)", "all")
        self._mode.wheelEvent = lambda e: e.ignore()
        form.addRow("Analysis mode:", self._mode)

        self._cb_safe = QCheckBox()
        form.addRow("Colour-blind safe palette:", self._cb_safe)

        self._excl_border = QCheckBox()
        self._excl_border.setChecked(bool(self._knob("exclude_border", True)))
        form.addRow("Exclude cells touching the image edge:", self._excl_border)
        v.addLayout(form)

        self._btn = QPushButton("Compute Shape Classes")
        self._btn.clicked.connect(self._on_compute)
        v.addWidget(self._btn)

        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setVisible(False)
        v.addWidget(self._progress)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setStyleSheet("color:#555;")
        v.addWidget(self._status)

        self._btn_cancel = QPushButton("Cancel")
        self._btn_cancel.setVisible(False)
        self._btn_cancel.clicked.connect(self._on_cancel)
        v.addWidget(self._btn_cancel)

        self._btn_clear = QPushButton("Clear Selection (0)")
        self._btn_clear.setEnabled(False)
        self._btn_clear.clicked.connect(self._clear_selection)
        v.addWidget(self._btn_clear)

        self._btn_promote = QPushButton("Use as Group Variable")
        self._btn_promote.setEnabled(False)
        self._btn_promote.clicked.connect(self._on_promote)
        v.addWidget(self._btn_promote)

        self._promote_why = QLabel("")
        self._promote_why.setWordWrap(True)
        self._promote_why.setStyleSheet("color:#a33; font-size:11px;")
        v.addWidget(self._promote_why)
        v.addStretch(1)
        return box

    # ---------------------------------------------------------------- states
    def _set_controls_enabled(self, on):
        for w in (self._method, self._auto_k, self._include_size, self._mode,
                  self._cb_safe, self._excl_border):
            w.setEnabled(on)
        self._k_spin.setEnabled(on and not self._auto_k.isChecked())

    def _refresh_state(self):
        """Decide which of the panel's states is showing. Each one carries its own sentence — a
        greyed control with no reason reads as a bug."""
        cells = self._cells()
        n = len(cells)
        has_state = bool(self._state())
        if not has_state or n == 0:
            self._placeholder.setText(
                "No segmentation available.\n\nSegment cells in Targeting Setup first — shape "
                "classes are found from the segmentation outlines and use no Raman data.")
            self._placeholder.setVisible(True)
            self._btn.setEnabled(False)
            self._btn.setToolTip("Available once cells have been segmented.")
            self._set_controls_enabled(False)
            self._legend_box.setVisible(False)
            return

        floor = int(self._knob("min_n_to_cluster", 50))
        if n < floor:
            self._placeholder.setText(
                f"Only {n} cells are segmented. Shape classes need at least {floor} cells to be "
                "meaningful.")
            self._placeholder.setVisible(True)
            self._btn.setEnabled(False)
            self._btn.setToolTip(f"Needs at least {floor} segmented cells.")
            self._set_controls_enabled(False)
            return

        self._btn.setEnabled(True)
        self._btn.setToolTip("")
        self._set_controls_enabled(True)
        if self._res is None:
            self._placeholder.setText(
                "No shape classes computed yet.\n\nShape classes are found from the segmentation "
                f"outlines — no Raman data is used. Press Compute shape classes to group the {n} "
                "segmented cells by outline shape.")
            self._placeholder.setVisible(True)
            self._legend_box.setVisible(False)
            self._sweep_box.setVisible(False)
            self._profile.setVisible(False)
        else:
            self._placeholder.setVisible(False)
        self._check_stale()

    def _check_stale(self):
        """Amber bar, glyphs kept visible for comparison. A silently greyed panel would leave the
        user unable to tell a stale result from a fresh one."""
        if self._res is None or self._sig is None:
            self._stale.setVisible(False)
            return
        stale = _seg_signature(self._cells()) != self._sig
        self._stale.setText(
            "Segmentation changed since these shape classes were computed. The classes shown are "
            "from the previous segmentation and cannot be used for statistics — recompute.")
        self._stale.setVisible(stale)
        if stale:
            self._btn_promote.setEnabled(False)

    # ---------------------------------------------------------------- compute
    def _on_compute(self):
        cells = self._cells()
        sig = _seg_signature(cells)
        params = (sig, bool(self._include_size.isChecked()),
                  None if self._auto_k.isChecked() else int(self._k_spin.value()),
                  str(self._mode.currentData()), bool(self._excl_border.isChecked()),
                  str(self._method.currentData()))
        cached = _RESULT_CACHE.get(params)
        if cached is not None:
            self._res, self._sig = cached, sig
            self._render()
            return

        if self._res is not None:
            from qtpy.QtWidgets import QMessageBox
            if QMessageBox.question(
                    self.root, "Recompute shape classes",
                    "Recomputing replaces the current shape classes.\n\nContinue?") != \
                    QMessageBox.StandardButton.Yes:
                return

        # Snapshot on the MAIN thread; the worker touches no Qt and no live AppState.
        import copy
        snapshot = copy.deepcopy(cells)
        image_shape = self._image_shape()
        kw = dict(
            include_size=params[1], k=params[2], analysis_mode=params[3],
            exclude_border=params[4], method=params[5], image_shape=image_shape,
            n_resample=int(self._knob("n_resample", 256)),
            smooth_sigma=float(self._knob("contour_smooth_sigma", 2.0)),
            order_max=int(self._knob("efd_order_max", 8)),
            order_min=int(self._knob("efd_order_min", 4)),
            n_null=int(self._knob("n_null", 100)),
            n_boot=int(self._knob("n_boot", 100)),
            # The panel gate and the analysis floor must be the SAME number. Reading the knob only
            # for the button meant a configured floor of 30 enabled Compute at 35 cells and then
            # refused with "needs at least 50", a floor the user believed they had changed.
            min_n=int(self._knob("min_n_to_cluster", 50)),
        )

        from raman.core import qt_worker as _qw
        self._progress.setVisible(True)
        self._progress.setValue(0)
        self._btn_cancel.setVisible(True)
        self._cancelled = {"v": False}

        def _compute(task=None):
            from raman.analysis import shape_clustering as _sc

            def _prog(frac, msg):
                if task is not None:
                    task.report(float(frac))
                self._last_msg = msg

            def _cancelled():
                if self._cancelled["v"]:
                    return True
                return bool(task is not None and getattr(task, "cancelled", False))

            return _sc.shape_clusters_from_cells(
                snapshot, progress=_prog, cancelled=_cancelled, **kw)

        def _done(res):
            self._progress.setVisible(False)
            self._btn_cancel.setVisible(False)
            if res is None:                       # cancelled
                self._status.setText("Cancelled.")
                return
            _RESULT_CACHE[params] = res
            self._res, self._sig = res, sig
            self._render()
            # qt_worker's busy convention re-enables the widget but does NOT restore the label, so
            # every sibling panel writes its own terminal message. Without this the status line
            # reads "Computing shape classes…" for the rest of the session — the cancel and error
            # paths already set it, so success was the only one leaving a lie on screen.
            self._status.setText(
                res.get("message") or
                (f"Done — {res['k']} shape classes from {res['n_clustered']} cells."
                 if res.get("k") else "Done."))

        def _err(exc):
            self._progress.setVisible(False)
            self._btn_cancel.setVisible(False)
            self._status.setText(f"Shape clustering failed: {exc}")
            _logger.warning("shape clustering failed", exc_info=True)

        _qw.run_task(_compute, on_done=_done, on_error=_err,
                     on_progress=lambda f: self._progress.setValue(int(100 * float(f))),
                     group="shape_clusters", name="shape_clusters",
                     busy=(self._btn, self._status, "Computing shape classes…"))

    def _on_cancel(self):
        self._cancelled["v"] = True
        self._status.setText("Cancelling…")

    # ---------------------------------------------------------------- render
    def _render(self):
        res = self._res
        if res is None:
            return
        self._placeholder.setVisible(False)
        self._btn.setText("Recompute Shape Classes")

        if res.get("k") is None:
            # A refusal, not an error: the message explains which refusal it is.
            self._banner.setText(res.get("message") or "No shape classes could be computed.")
            self._banner.setVisible(True)
            self._legend_box.setVisible(False)
            self._profile.setVisible(False)
            # AND the scatter, which the early return used to skip. Leaving it would paint the
            # previous run's cluster colours directly beneath the sentence "this looks like a
            # continuum" — the feature's own headline failure mode, rendered literally.
            self._clear_scatter()
            self._cards = []
            self._render_sweep(res)
            self._btn_promote.setEnabled(False)
            self._promote_why.setText(
                (res.get("promote_warnings") or [""])[0] if res.get("promote_warnings") else "")
            return

        st = res["structure"]
        n_drop = len(res.get("dropped") or {})
        self._banner.setText(
            f"{res['k']} shape classes from {res['n_clustered']} cells · "
            f"structure test {'passed' if st.get('passed') else 'FAILED'} · "
            f"mean ARI {res['stability'].get('mean_ari', 0):.2f} · "
            f"{n_drop} cells dropped"
            + ("  (click Details below)" if n_drop else ""))
        self._banner.setVisible(True)

        self._render_legend(res)
        self._render_scatter(res)
        self._render_sweep(res)
        self._render_profile(res)
        self._render_promotion(res)
        self._check_stale()

    def _class_colours(self, res):
        pal = _palette(self._cb_safe.isChecked(), self._base_palette)
        return {c: pal[i % len(pal)] for i, c in enumerate(sorted(res["profile"]))}

    def _render_legend(self, res):
        while self._legend_row.count():
            item = self._legend_row.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._cards = []
        colours = self._class_colours(res)
        prof = res["profile"]
        # left-to-right as round -> spindly, so the row itself reads as a gradient
        order = sorted(prof, key=lambda c: prof[c].get("elongation", 0.0))
        for c in order:
            self._legend_row.addWidget(self._make_card(res, c, colours[c]))
        self._legend_row.addStretch(1)
        self._legend_box.setVisible(True)

    def _make_card(self, res, cidx, colour):
        prof = res["profile"][cidx]
        card = QFrame()
        card.setFrameShape(QFrame.Shape.StyledPanel)
        card.setFixedWidth(180)
        card.setStyleSheet(
            f"QFrame {{ border-left: 4px solid rgb({colour[0]},{colour[1]},{colour[2]}); }}")
        v = QVBoxLayout(card)
        v.setContentsMargins(6, 4, 6, 4)
        v.setSpacing(2)

        glyph = pg.PlotWidget()
        glyph.setBackground("w")
        glyph.setAspectLocked(True)
        glyph.hideAxis("left"); glyph.hideAxis("bottom")
        glyph.setFixedSize(QSize(140, 110))
        glyph.setMouseEnabled(x=False, y=False)
        proto = (res.get("prototypes") or {}).get(cidx)
        if proto:
            for key, pen in (("p10", pg.mkPen((180, 180, 180), width=1)),
                             ("p90", pg.mkPen((180, 180, 180), width=1))):
                ring = (proto.get("spread_rings") or {}).get(key)
                if ring:
                    a = np.asarray(ring, dtype=float)
                    glyph.plot(a[:, 0], a[:, 1], pen=pen)
            if proto.get("efd_median_valid") and proto.get("efd_median_ring"):
                a = np.asarray(proto["efd_median_ring"], dtype=float)
                glyph.plot(a[:, 0], a[:, 1],
                           pen=pg.mkPen((90, 90, 90), width=1, style=Qt.PenStyle.DashLine))
            med = proto.get("medoid_ring")
            if med:
                a = np.asarray(med, dtype=float)
                a = a - a.mean(axis=0)
                glyph.plot(a[:, 0], a[:, 1], pen=pg.mkPen(colour[:3], width=2))
        v.addWidget(glyph, alignment=Qt.AlignmentFlag.AlignHCenter)

        name = QLabel(res["display_names"].get(cidx, f"Class {cidx}"))
        name.setWordWrap(True)
        name.setStyleSheet("font-weight:bold; font-size:12px;")
        v.addWidget(name)

        n = res["counts"].get(cidx, 0)
        tot = max(res["n_clustered"], 1)
        jac = res["stability"]["per_cluster"].get(cidx, 0.0)
        unstable = jac < float(self._knob("jaccard_stable", 0.75))
        for txt in (f"n = {n} cells ({100.0 * n / tot:.0f}%)",
                    f"Median area = {prof.get('median_area_px', float('nan')):,.0f} px²",
                    f"Elongation {prof.get('elongation', float('nan')):.1f} · "
                    f"Solidity {prof.get('solidity', float('nan')):.2f}",
                    f"Stability (Jaccard) {jac:.2f}" + ("  ⚠ unstable" if unstable else "")):
            lb = QLabel(txt)
            lb.setStyleSheet("font-size:11px; color:#333;")
            v.addWidget(lb)

        btn = QPushButton("Show Member Cells")
        btn.setStyleSheet("font-size:11px;")
        btn.clicked.connect(lambda _=False, c=cidx: self._show_members(c))
        v.addWidget(btn)

        card.mousePressEvent = lambda _e, c=cidx: self._select_class(c)
        self._cards.append((cidx, card))
        return card

    def _clear_scatter(self):
        """Retire our entry from the SHARED registry, then drop the widget. One place, so the
        refusal path and the error path cannot each forget a different half."""
        if self.ctx is not None and getattr(self, "_entry", None) is not None:
            try:
                self.ctx.scatters.remove(self._entry)
            except ValueError:
                pass
        self._entry = None
        while self._scatter_lay.count():
            item = self._scatter_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _render_scatter(self, res):
        # Drop OUR previous entry from the shared registry before deleting its widget. ctx.scatters
        # is owned by ResultsWindow and iterated by its _refresh on every selection change; an entry
        # left behind after a recompute points at a deleted C++ object, so every later refresh does
        # wasted work on a dead widget (swallowed by _refresh's except, hence silent) and the list
        # grows by one per recompute for the life of the Results panel.
        self._clear_scatter()
        coords = res.get("coords")
        if coords is None or self.ctx is None or self._apply_selection_to_scatter is None:
            return
        ids = res["ids"]
        colours = self._class_colours(res)
        labels = res["labels"]
        overrides = [colours.get(labels.get(int(i), -1), (127, 127, 127, 200)) for i in ids]
        try:
            plot = _scatter_widget(
                np.asarray(coords)[:, :2], list(ids), "PC1", "PC2", overrides, self.ctx,
                _analysis_plot_polish=self._polish,
                _apply_selection_to_scatter=self._apply_selection_to_scatter,
                _cluster_palette=_palette(self._cb_safe.isChecked(), self._base_palette),
                _color_for_cid=(self._color_for_cid or (lambda cid, c: (120, 120, 120, 200))),
                _label_css=self._label_css)
        except Exception:
            # scatter_widget appends the entry BEFORE its initial paint, so a raise in that paint
            # leaves an orphan in ctx.scatters that our retire-guard would never find. Adopt it so
            # the next render can retire it.
            _logger.warning("shape scatter build skipped", exc_info=True)
            if self.ctx is not None and self.ctx.scatters and self._entry is None:
                self._entry = self.ctx.scatters[-1]
            return
        # This tab does NOT use the shared modal "Select Cluster" toggle: a dot click is always the
        # one cell, and class selection is the (much larger) glyph card. Leaving
        # _select_cluster_btn as None keeps the shared handler in per-dot mode.
        if self.ctx.scatters:
            entry = self.ctx.scatters[-1]
            entry["_cluster_labels"] = np.asarray(
                [labels.get(int(i), -1) for i in ids])
            entry["_select_cluster_btn"] = None
            self._entry = entry          # so the next render can retire exactly this one
        self._scatter_lay.addWidget(plot)

    def _render_sweep(self, res):
        sweep = res.get("sweep") or []
        if not sweep:
            self._sweep_box.setVisible(False)
            return
        self._sweep_plot.clear()
        ok_x, ok_y, bad_x, bad_y = [], [], [], []
        for r in sweep:
            if r.get("silhouette") is None:
                continue
            (ok_x if r.get("reason") is None else bad_x).append(r["k"])
            (ok_y if r.get("reason") is None else bad_y).append(r["silhouette"])
        if bad_x:
            self._sweep_plot.plot(bad_x, bad_y, pen=None, symbol="o", symbolSize=9,
                                  symbolBrush=(200, 200, 200), symbolPen=(150, 150, 150))
        if ok_x:
            self._sweep_plot.plot(ok_x, ok_y, pen=None, symbol="o", symbolSize=11,
                                  symbolBrush=(31, 119, 180), symbolPen="k")
        reasons = [r["reason"] for r in sweep if r.get("reason")]
        self._sweep_hint.setText(
            "Grey points were rejected: " + "; ".join(reasons[:3]) if reasons
            else "All tested class counts produced usable classes.")
        self._sweep_box.setVisible(True)

    def _render_profile(self, res):
        prof = res["profile"]
        cols = ["Class", "n", "Elongation", "Solidity", "Circularity", "Curv. extrema",
                "Radial SD", "Median area"]
        order = sorted(prof, key=lambda c: prof[c].get("elongation", 0.0))
        self._profile.setColumnCount(len(cols))
        self._profile.setHorizontalHeaderLabels(cols)
        self._profile.setRowCount(len(order))
        for r, c in enumerate(order):
            p = prof[c]
            vals = [res["display_names"].get(c, str(c)), str(res["counts"].get(c, 0)),
                    f"{p.get('elongation', float('nan')):.2f}",
                    f"{p.get('solidity', float('nan')):.2f}",
                    f"{p.get('circularity', float('nan')):.2f}",
                    f"{p.get('curvature_extrema', float('nan')):.1f}",
                    f"{p.get('radial_sd', float('nan')):.3f}",
                    f"{p.get('median_area_px', float('nan')):,.0f}"]
            for col, v in enumerate(vals):
                self._profile.setItem(r, col, QTableWidgetItem(v))
        try:
            self._profile.horizontalHeader().setSectionResizeMode(
                QHeaderView.ResizeMode.ResizeToContents)
        except Exception:
            pass
        self._profile.setVisible(True)

    def _render_promotion(self, res):
        """Two tiers, because the gates are not equally hard. The structure gate is a wall; stability
        and the n floors are a speed bump with an explicit acknowledgement."""
        warnings = res.get("promote_warnings") or []
        if not res["structure"].get("passed"):
            self._btn_promote.setEnabled(False)
            self._promote_why.setText(
                "No reliable cluster structure was found — these cells look like a continuum. "
                "Statistics on classes that are not really there would not reproduce.")
            return
        self._btn_promote.setEnabled(True)
        self._promote_why.setText("\n".join(warnings) if warnings else "")

    # ---------------------------------------------------------------- selection
    def _select_class(self, cidx):
        res = self._res
        if res is None or self.ctx is None:
            return
        colours = self._class_colours(res)
        members = {int(i) for i, l in res["labels"].items() if l == cidx}
        sel = self.ctx.selected
        cols = self.ctx.selected_colors
        if self._selected_class == cidx:
            sel.difference_update(members)
            self._selected_class = None
        else:
            sel.update(members)
            for m in members:
                cols[m] = _rgba01(colours[cidx])
            self._selected_class = cidx
        self._after_selection_change()

    def _clear_selection(self):
        if self.ctx is None:
            return
        self.ctx.selected.clear()
        self._selected_class = None
        self._after_selection_change()

    def _after_selection_change(self):
        try:
            self.ctx.refresh()
        except Exception:
            _logger.debug("refresh after shape selection failed", exc_info=True)
        n = len(self.ctx.selected) if self.ctx is not None else 0
        self._btn_clear.setText(f"Clear Selection ({n})")
        self._btn_clear.setEnabled(n > 0)

    # ---------------------------------------------------------------- dialogs
    def _show_members(self, cidx):
        """The montage does more for trust than any statistic: it lets the user confirm with their
        own eyes that a class called 'Long Skinny' really is the fibroblasts."""
        res = self._res
        if res is None:
            return
        members = [int(i) for i, l in res["labels"].items() if l == cidx]
        by_id = {int(c["id"]): c for c in self._cells() if c.get("id") is not None}
        dlg = QDialog(self.root)
        dlg.setWindowTitle(res["display_names"].get(cidx, f"Class {cidx}") + " — member cells")
        g = QGridLayout(dlg)
        shown = members[:12]
        for i, cid in enumerate(shown):
            cell = by_id.get(cid)
            pw = pg.PlotWidget()
            pw.setBackground("w")
            pw.setAspectLocked(True)
            pw.hideAxis("left"); pw.hideAxis("bottom")
            pw.setFixedSize(QSize(130, 110))
            pw.setMouseEnabled(x=False, y=False)
            if cell is not None and cell.get("outline"):
                a = np.asarray(cell["outline"], dtype=float)
                a = a - a.mean(axis=0)
                pw.plot(a[:, 0], a[:, 1], pen=pg.mkPen((30, 30, 30), width=2))
            g.addWidget(pw, (i // 4) * 2, i % 4)
            lb = QLabel(f"Cell {cid} · {i + 1} / {len(members)}")
            lb.setStyleSheet("font-size:11px; color:#444;")
            g.addWidget(lb, (i // 4) * 2 + 1, i % 4)
        dlg.setModal(False)
        dlg.show()
        self._member_dialog = dlg          # keep alive; a GC'd QDialog vanishes immediately
        return dlg

    def _on_promote(self):
        """Phase 2 is view-only: the grouping-variable wiring lands with the Ask / Group Stats
        seams. Saying so is better than a dead button."""
        warnings = (self._res or {}).get("promote_warnings") or []
        from qtpy.QtWidgets import QMessageBox
        QMessageBox.information(
            self.root, "Use as group variable",
            ("Using shape classes as a grouping variable is not wired up yet — that lands with the "
             "Ask and Group Stats integration.\n\n"
             + ("Note for when it does:\n• " + "\n• ".join(warnings) if warnings else "")))


def build_shape_clusters_widget(ctx=None, **deps):
    """Factory mirroring the sibling tab builders; returns the panel's root widget."""
    return _ShapeClustersPanel(ctx, **deps).root
