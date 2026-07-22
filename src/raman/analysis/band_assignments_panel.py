"""band_assignments_panel.py — the Results "Band Assignments" viewer tab (ML-spec §6.5 Route A,
display only).

A thin Qt shell over the Qt-free ``chem_priors.band_assignments`` module. It plots the loaded
session's mean ± std Raman spectrum (preprocessed L2, or the truly-raw co-primary arm) and overlays
cited literature band assignments as shaded ``[lo, hi]`` regions (opacity ∝ source confidence,
colour = biomolecule class, Okabe-Ito colour-blind-safe) with a linked, sortable, filterable table
below. It predicts nothing and decomposes nothing — everything ML-facing is deferred to §6.5.

Design notes:
  * The *structure* (spectrum + region/line/label items) is rebuilt only when the arm, a filter, or a
    row's visibility changes; row↔plot *selection emphasis* moves a single highlight item, so hovering
    a band (which selects its table row) never triggers a full redraw (no UI stutter).
  * Overlap is honoured: a region may carry several biomolecules and several rows may cover one span —
    never collapsed. Out-of-window assignments are listed greyed-out, never dropped (decision 5).
  * ``main()`` keeps a thin delegator; the AnalysisPanel injection mirrors the other tabs. Class-wrap
    (_BandAssignmentsPanel) + ``build_band_assignments_widget`` factory returning ``.root``.
"""

from qtpy.QtCore import Qt
from qtpy.QtWidgets import QTableWidgetItem
import numpy as np
import pyqtgraph as pg

from raman.core.app_logging import get_logger as _get_logger
from raman.analysis.chem_priors import band_assignments as _ba

_logger = _get_logger("band_assignments")

_INTRO = ("<b>Band Assignments — what chemistry the Raman bands report.</b><br>"
          "The session mean spectrum (± std across non-excluded cells) with cited literature "
          "vibrational-mode / biomolecule assignments overlaid. Assignments are <i>soft and "
          "non-specific</i>: a band can report several biomolecules (overlap is shown, never collapsed), "
          "and the shaded width is the cross-study assignment <i>range</i> of the peak centre, not the "
          "intrinsic line width. Band positions transfer to 532&nbsp;nm; relative intensities do not.")

_COLS = ["Show", "Center (cm⁻¹)", "Range (cm⁻¹)", "Vibrational mode", "Biomolecule(s)",
         "Source", "Confidence"]
# Column indices (single source of truth so sort/formatting stay aligned with _COLS).
_C_SHOW, _C_CENTER, _C_RANGE, _C_MODE, _C_BIO, _C_SOURCE, _C_CONF = range(len(_COLS))

_LABEL_LANES = 4          # vertical lanes for staggered band labels (clutter management)
_LABEL_MAX = 14           # above this many visible in-window bands, the all-labels overlay is a smear,
                          # so it is suppressed (filter down, or rely on the per-band selected label)
_DEFAULT_OPACITY_PCT = 30  # band-shading strength; light enough that the spectrum reads through the
                           # whole curated table overlaid at once
_TIER_ALPHA_SCALE = {"core": 1.0, "extended": 0.5}   # extended assignments tint at half strength

# Z-order: regions/centre lines sit BEHIND the spectrum, the curve on top, highlight/labels above it.
_Z_REGION, _Z_CENTERLINE, _Z_CURVE, _Z_HIGHLIGHT = -100, -90, 10, 20


def _class_pen(rgb, width=1, style=Qt.SolidLine):
    return pg.mkPen(color=(rgb[0], rgb[1], rgb[2]), width=width, style=style)


def _title(text):
    """Display-only Title Case for a class/tier key ('nucleic acid' -> 'Nucleic Acid'). The stored keys
    stay lowercase — they are matched against the asset's biomolecule text and pinned by tests."""
    return " ".join(w[:1].upper() + w[1:] for w in str(text).split(" "))


def _band_alpha(tier, opacity_pct):
    """Region alpha for a confidence tier at the user's opacity setting."""
    scale = _TIER_ALPHA_SCALE.get(tier, 0.35)
    return max(8, min(255, int(round(255 * (opacity_pct / 100.0) * scale))))


class _SortableItem(QTableWidgetItem):
    """Table cell that KEEPS its display text but sorts on a numeric key.

    ``QTableWidgetItem`` aliases ``DisplayRole`` and ``EditRole``, so stashing the key in ``EditRole``
    silently overwrites the shown text (it turned the Range cell "470–490" into a bare "470"). Sorting
    is therefore done by overriding ``__lt__`` instead."""

    def __init__(self, text, sort_key):
        super().__init__(text)
        self._sort_key = float(sort_key)

    def __lt__(self, other):
        key = getattr(other, "_sort_key", None)
        return self._sort_key < key if key is not None else super().__lt__(other)


class _BandAssignmentsPanel:
    def __init__(self, ctx=None, *, _targeting_bridge=None, cfg=None, _label_css=None):
        self.ctx = ctx
        self._targeting_bridge = _targeting_bridge
        self.cfg = cfg
        self._label_css = _label_css or {}
        self.root = None
        # Loaded once; the asset is a fixed literature prior (not fit on data).
        self._assignments = []
        self._asset = None
        self._load_error = None
        # Live geometry for row↔plot linking — one dict {center, lo, hi, index} per currently-drawn
        # (visible + in-window) band; `index` is the row's index into self._assignments.
        self._band_spans = []
        self._region_items = []        # (region, rgb, tier) — re-tinted in place by the opacity slider
        self._selected_center = None
        self._suppress_select = False  # guard against hover<->table selection recursion
        self._build()

    # ---- construction --------------------------------------------------------------------------

    def _build(self):
        from qtpy.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
                                    QCheckBox, QTableWidget, QHeaderView, QGroupBox)
        try:
            self._asset = _ba.load_band_assignment_asset()
            self._assignments = self._asset.assignments
        except Exception as e:                                   # never let a bad asset crash the tab
            self._load_error = str(e)
            _logger.warning("could not load band-assignment asset", exc_info=True)

        w = QWidget()
        lay = QVBoxLayout(w)

        intro = QLabel(_INTRO)
        intro.setWordWrap(True)
        intro.setStyleSheet("color:#222; padding:2px 2px 6px 2px;")
        lay.addWidget(intro)

        # ---- controls: spectrum arm + label toggle -----------------------------------------
        controls = QWidget()
        crow = QHBoxLayout(controls)
        crow.setContentsMargins(0, 0, 0, 0)
        self._arm_combo = QComboBox()
        self._arm_combo.addItem("Preprocessed (L2)", "preprocessed")
        self._arm_combo.addItem("Raw (co-primary)", "raw")
        self._arm_combo.wheelEvent = lambda e: e.ignore()
        self._labels_chk = QCheckBox("All band labels")
        self._labels_chk.setChecked(False)   # off by default — a whole-table label overlay is a smear
        self._labels_chk.setToolTip("Label every visible in-window band. Best after filtering to a "
                                    "class or two; the selected/hovered band is always labelled.")
        # Escape hatch after toggling individual rows' "Show" boxes across the table. Lives on this row
        # (not the filter row) so the class checkboxes keep their full labels.
        from qtpy.QtWidgets import QPushButton
        self._show_all_btn = QPushButton("Show All Bands")
        self._show_all_btn.setToolTip("Re-tick every row's “Show” box (the per-row overlay toggle). "
                                      "The Class/Confidence filters below are separate — they hide "
                                      "rows from the table entirely.")
        self._show_all_btn.clicked.connect(self._on_show_all)
        # Band-shading opacity. The bands sit BEHIND the spectrum; this controls how strongly they
        # tint it, so the curve stays readable through a dense whole-table overlay.
        from qtpy.QtWidgets import QSlider
        self._opacity_slider = QSlider(Qt.Horizontal)
        self._opacity_slider.setRange(5, 100)
        self._opacity_slider.setValue(_DEFAULT_OPACITY_PCT)
        self._opacity_slider.setFixedWidth(110)
        self._opacity_slider.setToolTip("How strongly the band regions tint the plot. They are always "
                                        "drawn behind the spectrum; 'core' bands render at full "
                                        "strength and 'extended' at half.")
        self._opacity_slider.valueChanged.connect(self._on_opacity_changed)
        crow.addWidget(QLabel("Spectrum:"))
        crow.addWidget(self._arm_combo)
        crow.addWidget(self._labels_chk)
        crow.addWidget(self._show_all_btn)
        crow.addSpacing(12)
        crow.addWidget(QLabel("Band opacity:"))
        crow.addWidget(self._opacity_slider)
        crow.addStretch(1)
        lay.addWidget(controls)

        # ---- filters: biomolecule class + confidence tier ----------------------------------
        filt = QGroupBox("Filters")
        frow = QHBoxLayout(filt)
        frow.setContentsMargins(8, 2, 8, 4)
        frow.addWidget(QLabel("Class:"))
        self._class_checks = {}
        for cls in _ba.CLASS_ORDER:
            cb = QCheckBox(_title(cls))          # "nucleic acid" -> "Nucleic Acid" (display only)
            cb.setChecked(True)
            r, g, b = _ba.CLASS_COLORS[cls]
            # colour-coded swatch so the class↔colour mapping is legible without reading the plot
            cb.setStyleSheet(f"QCheckBox {{ color:#222; }} "
                             f"QCheckBox::indicator {{ border:2px solid rgb({r},{g},{b}); }}")
            cb.stateChanged.connect(self._on_filter_changed)
            self._class_checks[cls] = cb
            frow.addWidget(cb)
        frow.addSpacing(12)
        frow.addWidget(QLabel("Confidence:"))
        self._conf_checks = {}
        for tier in _ba.CONFIDENCE_TIERS:
            cb = QCheckBox(_title(tier))         # "core" -> "Core" (display only; the key stays lower)
            cb.setChecked(True)
            cb.stateChanged.connect(self._on_filter_changed)
            self._conf_checks[tier] = cb
            frow.addWidget(cb)
        frow.addStretch(1)
        lay.addWidget(filt)

        # ---- the spectrum plot -------------------------------------------------------------
        self._plot = pg.PlotWidget()
        self._plot.setLabel("bottom", "Raman Shift (cm⁻¹)", **self._label_css)
        self._plot.setLabel("left", "Mean ± std intensity", **self._label_css)
        self._plot.setMinimumHeight(280)
        # Persistent selection-highlight region (repositioned on select; cheap, no redraw).
        self._highlight = pg.LinearRegionItem(values=(0, 0), movable=False,
                                              brush=(255, 214, 0, 60), pen=_class_pen((120, 90, 0), 1))
        self._highlight.setZValue(_Z_HIGHLIGHT)
        self._highlight.setVisible(False)
        self._plot.addItem(self._highlight)
        self._plot.scene().sigMouseMoved.connect(self._on_mouse_moved)
        lay.addWidget(self._plot, 3)      # the spectrum is the artifact — give it the vertical space

        # Selected/hovered band details — a text readout below the plot (always legible, no clipping,
        # and text not just colour, so it reads for colour-blind users) paired with the on-plot
        # highlight region that marks WHERE the band is.
        self._sel_info = QLabel("Hover or select a band to see its assignment here.")
        self._sel_info.setWordWrap(True)
        self._sel_info.setStyleSheet("padding:3px 4px; background:#f4f4f4; border:1px solid #ddd; "
                                     "color:#555;")
        lay.addWidget(self._sel_info)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setStyleSheet("color:#333; padding:2px;")
        lay.addWidget(self._status)

        # ---- the linked table --------------------------------------------------------------
        self._table = QTableWidget(0, len(_COLS))
        self._table.setHorizontalHeaderLabels(_COLS)
        _show_hdr = self._table.horizontalHeaderItem(_C_SHOW)
        if _show_hdr is not None:        # say what the column does, and how it differs from the filters
            _show_hdr.setToolTip("Draw this band's shaded region on the plot. Independent of the "
                                 "Class/Confidence filters, which hide rows from the table entirely. "
                                 "Use “Show All Bands” to re-tick them all.")
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.setSelectionMode(QTableWidget.SingleSelection)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSortingEnabled(True)
        try:
            hh = self._table.horizontalHeader()
            hh.setSectionResizeMode(QHeaderView.ResizeToContents)
            hh.setSectionResizeMode(_C_MODE, QHeaderView.Stretch)
            hh.setSectionResizeMode(_C_BIO, QHeaderView.Stretch)
        except Exception:
            _logger.debug("table header resize mode unavailable", exc_info=True)
        self._table.setMinimumHeight(180)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        self._table.cellClicked.connect(self._on_cell_clicked)
        lay.addWidget(self._table, 1)

        # ---- provenance footer (with the full caveats on hover) ----------------------------
        self._sources_lbl = QLabel(self._sources_html())
        self._sources_lbl.setWordWrap(True)
        self._sources_lbl.setOpenExternalLinks(False)
        self._sources_lbl.setStyleSheet("color:#555; font-size:11px; padding:2px;")
        if self._asset and self._asset.provenance_caveats:
            self._sources_lbl.setToolTip("\n\n".join("• " + c for c in self._asset.provenance_caveats))
        lay.addWidget(self._sources_lbl)

        # Collapsible caveats box — same idiom as Field Reconstruction's "What This Measures", so the
        # scientific caveats are discoverable in the UI rather than hover-only.
        if self._asset and self._asset.provenance_caveats:
            cav_box = QGroupBox("What This Shows — Caveats")
            cav_box.setCheckable(True)
            cav_box.setChecked(False)
            _cbl = QVBoxLayout(cav_box)
            _cav = QLabel("<ul style='margin-left:-20px;'>"
                          + "".join(f"<li>{c}</li>" for c in self._asset.provenance_caveats)
                          + "</ul>")
            _cav.setWordWrap(True)
            _cav.setStyleSheet("color:#333; font-size:12px;")
            _cav.setVisible(False)
            _cbl.addWidget(_cav)
            cav_box.toggled.connect(_cav.setVisible)
            lay.addWidget(cav_box)

        self._arm_combo.currentIndexChanged.connect(self._on_structure_changed)
        self._labels_chk.stateChanged.connect(self._on_structure_changed)

        self.root = w
        # LIFETIME ANCHOR (load-bearing, do not remove). The factory returns `.root` and keeps no
        # reference to this controller, so without this the panel object is garbage-collected the
        # moment the factory returns. Qt/PySide6 holds bound-method slots by WEAK reference, so every
        # connection above would then die silently: the tab still renders (Qt owns the widget tree),
        # but the arm combo, filters, checkboxes, button and hover readout all become no-ops. Parking
        # the controller on the widget ties its lifetime to the widget Qt is keeping alive.
        w._band_assignments_panel = self
        self._populate_table()
        self._render_structure()

    # ---- data ----------------------------------------------------------------------------------

    def _spectrum(self):
        """(wn, mean, std, arm_label) for the selected arm, snapshotted on the main thread, or
        (None, None, None, reason) when no spectra are loaded / the raw arm is unavailable. The
        compute is a trivial column mean, so it runs synchronously."""
        arm = self._arm_combo.currentData()
        ctx = self.ctx
        try:
            spec, ids = ctx.get_data() if ctx is not None else (None, None)
        except Exception:
            spec, ids = None, None
        wn = None if ctx is None else getattr(ctx, "wavenumbers", None)
        if spec is None or wn is None:
            return None, None, None, "No Raman spectra loaded — load band results in Targeting Setup, then reopen Results."
        wn = np.asarray(wn, dtype=float)
        if arm == "raw":
            st = getattr(self._targeting_bridge, "state", None) or {}
            br = st.get("band_results")
            bg = st.get("background_spectrum")
            if br is None:
                return None, None, None, "Raw co-primary needs loaded band results (none in this session)."
            try:
                from raman.analysis import coprimary as _cop
                rc = _cop.raw_coprimary_matrix(br, np.asarray(ids), wn, bg)
            except Exception:
                rc = None
            if rc is None or rc.X is None or rc.wn is None or not rc.wn.size:
                return None, None, None, "Raw co-primary arm unavailable (id mismatch or empty window); showing nothing for Raw."
            X = np.asarray(rc.X, dtype=float)
            return rc.wn, X.mean(0), X.std(0), "Raw (co-primary, background-subtracted)"
        X = np.asarray(spec, dtype=float)
        if X.ndim != 2 or X.shape[0] == 0:
            return None, None, None, "Loaded spectra are empty."
        return wn, X.mean(0), X.std(0), "Preprocessed (baseline-removed, L2-normalized)"

    def _filtered_in(self, row):
        """A row passes the filters if ANY of its biomolecule classes is checked (overlap-aware) AND
        its confidence tier is checked."""
        cls_ok = any(self._class_checks.get(c) is not None and self._class_checks[c].isChecked()
                     for c in row.classes)
        conf_cb = self._conf_checks.get(row.source_confidence)
        conf_ok = conf_cb is not None and conf_cb.isChecked()
        return cls_ok and conf_ok

    # ---- table ---------------------------------------------------------------------------------

    def _populate_table(self):
        from qtpy.QtWidgets import QCheckBox
        self._table.setSortingEnabled(False)      # populate with sorting off, then re-enable
        rows = self._assignments
        self._table.setRowCount(len(rows))
        self._row_show_checks = []
        for i, r in enumerate(rows):
            # visibility checkbox (col 0)
            cb = QCheckBox()
            cb.setChecked(True)
            cb.stateChanged.connect(self._on_structure_changed)
            self._row_show_checks.append(cb)
            self._table.setCellWidget(i, _C_SHOW, cb)
            rng = _ba.range_to_region(r)
            cells = {
                _C_CENTER: f"{r.center_cm1:g}",
                _C_RANGE: f"{rng[0]:g}–{rng[1]:g}",
                _C_MODE: r.mode,
                _C_BIO: r.biomolecule,
                _C_SOURCE: r.source,
                _C_CONF: f"{_title(r.source_confidence)} (n={r.n_sources})",
            }
            for col, txt in cells.items():
                # Numeric columns sort on a key while keeping their formatted text (see _SortableItem);
                # Range sorts by its low bound.
                if col == _C_CENTER:
                    it = _SortableItem(txt, r.center_cm1)
                elif col == _C_RANGE:
                    it = _SortableItem(txt, rng[0])
                else:
                    it = QTableWidgetItem(txt)
                # stash the assignment index so selection maps back to the band regardless of sort
                it.setData(Qt.ItemDataRole.UserRole, i)
                # colour the center-cell text by biomolecule class (legend-free class cue)
                if col == _C_CENTER:
                    cr, cg, cb2 = r.color
                    it.setForeground(pg.mkColor(cr, cg, cb2))
                self._table.setItem(i, col, it)
        self._table.setSortingEnabled(True)

    def _apply_window_styling(self, out_of_window_indices):
        """Style every row for the CURRENT window: grey + tag "outside measured range" the rows whose
        centre is outside it (decision 5, nothing silently dropped), and RESTORE the normal foreground
        + strip the tag for rows that are inside. Symmetric — called every render — so switching to an
        arm with no spectrum (all outside) and back (all inside) recovers the table exactly, rather than
        leaving it permanently greyed/mis-tagged."""
        from qtpy.QtGui import QColor, QBrush
        grey = QColor(150, 150, 150)
        out = set(out_of_window_indices)
        # Sorting MUST be off while we rewrite the Mode text: with sorting live, setText writes the
        # active sort key, so QTableWidget re-sorts mid-loop and moves rows out from under this
        # index-based cursor — silently skipping some (37/40 tagged when sorted by Mode). Same guard
        # _populate_table uses. Re-enabling re-applies the user's sort once, at the end.
        was_sorting = self._table.isSortingEnabled()
        self._table.setSortingEnabled(False)
        for vis_row in range(self._table.rowCount()):
            it = self._table.item(vis_row, _C_CENTER)
            if it is None:
                continue
            idx = it.data(Qt.ItemDataRole.UserRole)
            r = self._assignments[idx]
            greyed = idx in out
            # center cell: grey when out-of-window, else back to its biomolecule-class colour cue
            cr, cg, cb = r.color
            it.setForeground(grey if greyed else QColor(cr, cg, cb))
            for col in range(2, len(_COLS)):    # Range..Confidence — grey out, or default (empty brush)
                cell = self._table.item(vis_row, col)
                if cell is not None:
                    cell.setForeground(grey if greyed else QBrush())
            mode_cell = self._table.item(vis_row, _C_MODE)
            if mode_cell is not None:            # always set from the base text (idempotent both ways)
                mode_cell.setText(r.mode + "  · outside measured range" if greyed else r.mode)
        self._table.setSortingEnabled(was_sorting)

    # ---- rendering -----------------------------------------------------------------------------

    def _on_structure_changed(self, *_a):
        self._render_structure()

    def _on_filter_changed(self, *_a):
        self._render_structure()

    def _on_show_all(self, *_a):
        """Re-tick every per-row "Show" box, then re-render once (not once per box)."""
        changed = False
        for cb in self._row_show_checks:
            if not cb.isChecked():
                cb.blockSignals(True)
                cb.setChecked(True)
                cb.blockSignals(False)
                changed = True
        if changed:
            self._render_structure()

    def _render_structure(self):
        """Rebuild the plot: spectrum + shaded regions/lines/labels for the visible, in-window,
        filtered rows. Also refreshes the table's filtered/greyed state. Called on arm/filter/
        visibility change (NOT on hover/selection)."""
        self._plot.clear()
        self._plot.addItem(self._highlight)
        self._highlight.setVisible(False)
        self._band_spans = []
        self._region_items = []      # (region, rgb, tier) for in-place opacity updates

        wn, mean, std, arm_label = self._spectrum()
        assignments = self._assignments

        # window partition (independent of filters — honesty about coverage)
        inside, outside = _ba.assignments_in_window(assignments, wn)
        inside_ids = {id(r) for r in inside}
        out_idx = [i for i, r in enumerate(assignments) if id(r) not in inside_ids]

        # Table: style FIRST (it rewrites the Mode text, which can legitimately re-order a Mode-sorted
        # table), THEN hide — setRowHidden is keyed to the VISUAL row, so it must be applied only once
        # the final ordering has settled, or the hidden flags land on the wrong rows.
        show_labels = self._labels_chk.isChecked()
        self._apply_window_styling(out_idx)
        for i, r in enumerate(assignments):
            vis_row = self._table_row_for_index(i)
            if vis_row is not None:
                self._table.setRowHidden(vis_row, not self._filtered_in(r))

        if wn is None or mean is None:
            n_shown = sum(1 for r in assignments if self._filtered_in(r))
            self._status.setText((arm_label or "") +
                                 f"  ·  {n_shown}/{len(assignments)} assignments shown in the table "
                                 f"(all marked outside the measured range until a spectrum is loaded).")
            return

        # draw spectrum: mean line + ±std fill, ON TOP of the band shading (see the _Z_* constants)
        up = self._plot.plot(wn, mean + std, pen=None)
        dn = self._plot.plot(wn, mean - std, pen=None)
        _fill = pg.FillBetweenItem(up, dn, brush=(120, 120, 120, 60))
        _fill.setZValue(_Z_CURVE - 1)
        self._plot.addItem(_fill)
        _curve = self._plot.plot(wn, mean, pen=pg.mkPen((30, 30, 30), width=2))
        _curve.setZValue(_Z_CURVE)

        y_top = float(np.nanmax(mean + std)) if mean.size else 1.0
        y_bot = float(np.nanmin(mean - std)) if mean.size else 0.0
        y_span = (y_top - y_bot) or 1.0

        # The visible, in-window, filtered bands as (index, row) pairs — computed up front (reusing the
        # in-window id-set above, so it is index-correct even if two rows were ever field-equal) so the
        # label overlay can be suppressed when it would be a smear (a first-view clutter trade-off).
        visible = [(i, r) for i, r in enumerate(assignments)
                   if id(r) in inside_ids and self._filtered_in(r) and self._row_visible(i)]
        # Honour the checkbox: it is OFF by default, so ticking it is a deliberate opt-in to the
        # clutter. Suppressing labels behind a cap made the control look broken (it appeared to do
        # nothing with every band shown). Lane-staggering below still spreads them out.
        draw_labels = show_labels

        lane = 0
        for i, r in visible:
            lo, hi = _ba.range_to_region(r)
            rgb = r.color
            alpha = _band_alpha(r.source_confidence, self._opacity_slider.value())
            region = pg.LinearRegionItem(values=(lo, hi), movable=False,
                                         brush=(rgb[0], rgb[1], rgb[2], alpha),
                                         pen=_class_pen(rgb, 1))
            region.setZValue(_Z_REGION)          # behind the spectrum
            self._plot.addItem(region)
            self._region_items.append((region, rgb, r.source_confidence))
            cline = pg.InfiniteLine(pos=r.center_cm1, angle=90,
                                    pen=_class_pen(rgb, 1, Qt.DashLine))
            cline.setZValue(_Z_CENTERLINE)
            self._plot.addItem(cline)
            if draw_labels:
                y = y_top - (lane % _LABEL_LANES) * (y_span * 0.11) - y_span * 0.02
                lane += 1
                short = r.biomolecule.split(" (")[0].split(";")[0]
                lbl = pg.TextItem(text=short, color=(rgb[0], rgb[1], rgb[2]), anchor=(0.5, 1.0))
                lbl.setPos(r.center_cm1, y)
                try:
                    f = lbl.textItem.font(); f.setPointSize(8); lbl.textItem.setFont(f)
                except Exception:
                    _logger.debug("band label font tweak unavailable", exc_info=True)
                self._plot.addItem(lbl)
            self._band_spans.append({"center": float(r.center_cm1), "lo": float(lo), "hi": float(hi),
                                     "index": i})

        n_out = len(out_idx)
        msg = (f"{arm_label}  ·  {len(visible)} band(s) overlaid in the {wn.min():.0f}–{wn.max():.0f} "
               f"cm⁻¹ measured window · {n_out} assignment(s) outside it (greyed in the table, not "
               f"dropped).")
        if draw_labels and len(visible) > _LABEL_MAX:
            msg += f"  {len(visible)} labels shown — filter to a class or two if they crowd."
        self._status.setText(msg)      # (the readout above already prompts to hover/select a band)

        # X axis spans EXACTLY the measured wavenumbers: no dead margin left of the first sample or
        # right of the last. (Autorange padded the view, and the hidden highlight region parked at
        # x=0 dragged the range down to zero, which is what opened the empty gap before ~370 cm⁻¹.)
        self._plot.setXRange(float(wn.min()), float(wn.max()), padding=0)
        if self._selected_center is not None:
            self._emphasize(self._selected_center)

    def _on_opacity_changed(self, *_a):
        """Re-tint the existing band regions in place — no full redraw, so dragging the slider is
        smooth even with every region on the plot."""
        pct = self._opacity_slider.value()
        for region, rgb, tier in self._region_items:
            try:
                region.setBrush(pg.mkBrush(rgb[0], rgb[1], rgb[2], _band_alpha(tier, pct)))
                region.update()
            except Exception:
                _logger.debug("could not restyle band region", exc_info=True)

    # ---- row↔plot linking ----------------------------------------------------------------------

    def _table_row_for_index(self, index):
        """Visible table row currently showing assignment ``index`` (sorting-independent)."""
        for vis_row in range(self._table.rowCount()):
            it = self._table.item(vis_row, _C_CENTER)
            if it is not None and it.data(Qt.ItemDataRole.UserRole) == index:
                return vis_row
        return None

    def _row_visible(self, index):
        cb = self._row_show_checks[index] if index < len(self._row_show_checks) else None
        return cb is None or cb.isChecked()

    def _selected_index(self):
        items = self._table.selectedItems()
        if not items:
            return None
        it = self._table.item(items[0].row(), _C_CENTER)
        return None if it is None else it.data(Qt.ItemDataRole.UserRole)

    def _on_selection_changed(self):
        if self._suppress_select:
            return
        idx = self._selected_index()
        if idx is None:
            return
        self._selected_center = float(self._assignments[idx].center_cm1)
        self._emphasize(self._selected_center)

    def _on_cell_clicked(self, _row, _col):
        # explicit table click also RE-CENTERS the plot on the band (hover only selects/emphasizes)
        idx = self._selected_index()
        if idx is None:
            return
        r = self._assignments[idx]
        lo, hi = _ba.range_to_region(r)
        pad = max(60.0, (hi - lo) * 3.0)
        self._plot.setXRange(lo - pad, hi + pad, padding=0)
        self._selected_center = float(r.center_cm1)
        self._emphasize(self._selected_center)

    def _emphasize(self, center):
        """Move the single highlight region onto the band with this centre and write its details to the
        readout below the plot (cheap; no full redraw). Only bands currently drawn (visible +
        in-window) can be emphasized."""
        span = next((s for s in self._band_spans if abs(s["center"] - center) < 1e-6), None)
        if span is None:
            self._highlight.setVisible(False)
            return
        self._highlight.setRegion((span["lo"], span["hi"]))
        self._highlight.setVisible(True)
        r = self._assignments[span["index"]]
        cr, cg, cb = r.color
        lo, hi = _ba.range_to_region(r)
        self._sel_info.setText(
            f"<b style='color:rgb({cr},{cg},{cb});'>{r.center_cm1:g} cm⁻¹</b> "
            f"({lo:g}–{hi:g}) · <b>{r.biomolecule}</b> · {r.mode} · "
            f"{r.source} ({r.source_confidence}, n={r.n_sources})")

    def _on_mouse_moved(self, pos):
        """Hovering a band selects its table row (decision 4). Cheap: only changes selection when the
        cursor enters a different band's span."""
        if not self._band_spans:
            return
        try:
            vb = self._plot.getPlotItem().vb
            if not self._plot.sceneBoundingRect().contains(pos):
                return
            x = float(vb.mapSceneToView(pos).x())
        except Exception:
            return
        hit = next((s for s in self._band_spans if s["lo"] <= x <= s["hi"]), None)
        if hit is None:
            return
        if self._selected_center is not None and abs(hit["center"] - self._selected_center) < 1e-6:
            return
        vis_row = self._table_row_for_index(hit["index"])
        if vis_row is None:
            return
        self._suppress_select = True
        try:
            self._table.selectRow(vis_row)
            # scroll it into view — a selection you cannot see makes the band->row link invisible for
            # most rows (only ~9 fit on screen)
            _it = self._table.item(vis_row, _C_CENTER)
            if _it is not None:
                self._table.scrollToItem(_it)
        finally:
            self._suppress_select = False
        self._selected_center = hit["center"]
        self._emphasize(hit["center"])

    # ---- provenance footer ---------------------------------------------------------------------

    def _sources_html(self):
        if self._load_error:
            return f"<span style='color:#a00;'>Band-assignment asset failed to load: {self._load_error}</span>"
        if not self._asset:
            return ""
        parts = []
        for name, meta in (self._asset.sources or {}).items():
            doi = (meta or {}).get("doi", "")
            parts.append(f"{name} (doi:{doi})" if doi else name)
        n = len(self._assignments)
        fp = (self._asset.fingerprint or "")[:8]
        # "source" is each row's PRIMARY citation; the registry lists every consulted source — review
        # compilations AND primary papers since the 2026-07-21 pass — so a source can appear here yet
        # be no row's primary, and a registered source need not be a COUNTED one (tier-3 is kept for
        # audit and excluded from n). The gloss below is a summary of the asset's own `n_sources`
        # caveat, which is on this line's tooltip in full; keep the two in step (a unit test pins it).
        return ("Sources consulted: " + " · ".join(parts) +
                f".<br>{n} cited assignments (schema v{self._asset.schema_version}, "
                f"fingerprint {fp}). Each row's <i>Source</i> is its primary citation; <i>n</i> counts "
                "independent, measurement-grade source lineages — review compilations and primary "
                "papers alike — reporting the band inside that row's range; tier-3 sources (polarized, "
                "resonance/SERS, computational) stay listed for audit but never count, and shared "
                "authorship is not independence. Positions transfer to 532 nm; intensities do not. "
                "Assignments are soft/non-specific — overlaps are shown (region colour = primary "
                "class; the table lists every contributor), not resolved. Hover for full caveats.")


def build_band_assignments_widget(ctx=None, *, _targeting_bridge=None, cfg=None, _label_css=None):
    """Thin factory for the Band Assignments tab — mirrors the sibling ``build_*_widget`` builders,
    returning the panel's root ``QWidget`` so ``main()``'s delegator + the AnalysisPanel injection are
    unchanged."""
    return _BandAssignmentsPanel(ctx, _targeting_bridge=_targeting_bridge, cfg=cfg,
                                 _label_css=_label_css).root
