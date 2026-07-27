"""gate_panel.py — one fluorescence threshold, applied across wells, with the counts it implies.

The operator's requirement: *"set the FL intensity threshold across all the wells at the same time so
I can be consistent about my comparisons ... then I will be able to see the number/percent of cells
per well that fall into each category"*.

The arithmetic lives in :mod:`raman.session.well_gate`, which is pure and tested on its own. This is
the surface: pick the wells, move the threshold, read the table.

Three things it refuses to do, each because the alternative misleads:

* **It never hides the comparability verdict.** Wells imaged separately have unverified exposure and
  gain, so a difference between them is not cleanly a difference in the specimen. The banner is part
  of the panel, not a dialog that can be dismissed and forgotten, and it is written into the export.
* **It never shows a percentage without its denominator.** Cells with no reading are counted and
  displayed; a well with none at all shows "—", not 0%.
* **It never picks the threshold for you.** The pooled histogram is drawn so the number is chosen
  against the distribution rather than typed blind, but nothing suggests a value: the right cut
  depends on the stain, the exposure and the batch.
"""
from __future__ import annotations

import os

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from raman.core.app_logging import get_logger as _get_logger
from raman.session.well_gate import QUANTITIES, gate_wells

_logger = _get_logger("gate_panel")

_INK = "#1F2933"
_MUTED = "#6E6E74"
#: Green when the wells are comparable by construction, amber when the comparison is exploratory.
_TIER_A = ("#E7F3EA", "#1E5B33", "#9CC7AC")
_TIER_B = ("#FBF3DD", "#6B5A1E", "#C99A2E")

_COLUMNS = ("Well", "Cells", "Excluded", "Measured", "No reading", "Positive", "% positive",
            "Median")


class GatePanel(QWidget):
    """Threshold + per-well counts for every well that carries fluorescence.

    ``load_records`` is injected rather than imported so the panel stays testable without an
    experiment on disk: it returns ``[obs dict, ...]`` in the shape ``well_gate`` consumes.
    """

    def __init__(self, *, load_records, parent=None):
        super().__init__(parent)
        self._load_records = load_records
        self._records = []
        self._result = None
        self._build()

    # ---- construction ----------------------------------------------------------------------------
    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(8)

        head = QLabel("Gate and counts")
        head.setStyleSheet(f"color:{_INK}; font-size:14px; font-weight:600;")
        v.addWidget(head)
        hint = QLabel("One threshold applied to every well at once, so the comparison between them is "
                      "consistent. Cells excluded in Target Setup are left out, and cells with no "
                      "fluorescence reading are counted separately rather than treated as negative.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        v.addWidget(hint)

        self._banner = QLabel("")
        self._banner.setWordWrap(True)
        self._banner.setVisible(False)
        v.addWidget(self._banner)

        v.addWidget(self._build_controls())
        v.addWidget(self._build_histogram(), 1)
        v.addWidget(self._build_table(), 2)

        foot = QHBoxLayout()
        self._summary = QLabel("")
        self._summary.setWordWrap(True)
        self._summary.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        foot.addWidget(self._summary, 1)
        self._export_btn = QPushButton("Export Counts…")
        self._export_btn.setToolTip("Write the per-well table to CSV, with the threshold and the "
                                    "comparability verdict recorded in it.")
        self._export_btn.clicked.connect(self._on_export)
        foot.addWidget(self._export_btn)
        v.addLayout(foot)

    def _build_controls(self):
        box = QGroupBox("Threshold")
        h = QHBoxLayout(box)
        h.setSpacing(8)
        h.addWidget(QLabel("Positive above:"))
        self._threshold = QDoubleSpinBox()
        self._threshold.setRange(-1e9, 1e9)
        self._threshold.setDecimals(1)
        self._threshold.setSingleStep(100.0)
        self._threshold.setValue(1000.0)
        self._threshold.setMaximumWidth(140)
        self._threshold.wheelEvent = lambda e: e.ignore()
        self._threshold.valueChanged.connect(lambda *_a: self.recompute())
        h.addWidget(self._threshold)

        h.addSpacing(12)
        h.addWidget(QLabel("Measured on:"))
        self._quantity = QComboBox()
        self._quantity.addItem("Corrected fluorescence", "fl")
        self._quantity.addItem("Raw fluorescence", "fl_raw")
        self._quantity.setToolTip(
            "Corrected is the value the app gates and displays; raw is the untouched outline mean. "
            "They are different numbers, so which one a threshold was set on is part of the method.")
        self._quantity.wheelEvent = lambda e: e.ignore()
        self._quantity.currentIndexChanged.connect(lambda *_a: self.recompute())
        h.addWidget(self._quantity)

        h.addSpacing(12)
        self._selected_only = QCheckBox("Selected wells only")
        self._selected_only.setToolTip("Off: every well that carries fluorescence. On: only the "
                                       "wells selected on the plate.")
        self._selected_only.stateChanged.connect(lambda *_a: self.reload())
        h.addWidget(self._selected_only)
        h.addStretch(1)
        return box

    def _build_histogram(self):
        box = QGroupBox("Pooled Distribution")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(6, 6, 6, 6)
        note = QLabel("Every included cell of the wells below, pooled — so the threshold is chosen "
                      "against the distribution it is cutting. Drag the line to set it.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        lay.addWidget(note)
        try:
            import pyqtgraph as pg
            self._plot = pg.PlotWidget()
            self._plot.setBackground("w")
            self._plot.setLabel("bottom", "Fluorescence")
            self._plot.setLabel("left", "Cells")
            self._plot.setMinimumHeight(150)
            self._line = pg.InfiniteLine(angle=90, movable=True,
                                         pen=pg.mkPen("#C0392B", width=2))
            # Dragging the line IS setting the threshold — the histogram is the natural place to
            # choose it, and a control that only displays the number would be a wasted affordance.
            self._line.sigPositionChangeFinished.connect(
                lambda ln: self._threshold.setValue(float(ln.value())))
            self._plot.addItem(self._line)
            lay.addWidget(self._plot)
        except Exception:                              # pyqtgraph absent: the table still works
            _logger.debug("no pyqtgraph; histogram omitted", exc_info=True)
            self._plot = self._line = None
            lay.addWidget(QLabel("(histogram unavailable)"))
        return box

    def _build_table(self):
        box = QGroupBox("Per Well")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(6, 6, 6, 6)
        self._table = QTableWidget(0, len(_COLUMNS))
        self._table.setHorizontalHeaderLabels(list(_COLUMNS))
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setFrameShape(QFrame.Shape.NoFrame)
        lay.addWidget(self._table)
        return box

    # ---- data ------------------------------------------------------------------------------------
    def reload(self):
        """Re-read the records (well selection or experiment changed), then recompute."""
        try:
            self._records = list(self._load_records(
                selected_only=self._selected_only.isChecked()))
        except Exception:
            _logger.exception("could not load the well records for the gate")
            self._records = []
        self.recompute()

    def recompute(self):
        """Apply the current threshold and repaint. Cheap: a comparison over arrays already in hand."""
        quantity = self._quantity.currentData() or "fl"
        if quantity not in QUANTITIES:
            quantity = "fl"
        self._result = gate_wells(self._records, threshold=float(self._threshold.value()),
                                  quantity=quantity)
        self._paint_banner(self._result["comparability"])
        self._paint_histogram(self._result)
        self._paint_table(self._result)
        self._paint_summary(self._result)

    # ---- painting --------------------------------------------------------------------------------
    def _paint_banner(self, verdict):
        if not self._records:
            self._banner.setVisible(False)
            return
        bg, fg, edge = _TIER_A if verdict.get("comparable") else _TIER_B
        text = verdict.get("reason") or ""
        if verdict.get("caveat"):
            text = f"{text}  {verdict['caveat']}"
        self._banner.setText(text)
        self._banner.setStyleSheet(f"background:{bg}; color:{fg}; border-left:3px solid {edge}; "
                                   f"padding:6px 10px; border-radius:4px; font-size:11px;")
        self._banner.setVisible(True)

    def _paint_histogram(self, result):
        if self._plot is None:
            return
        import numpy as np
        import pyqtgraph as pg
        self._plot.clear()
        self._plot.addItem(self._line)
        vals = np.asarray(result["pooled"], dtype=float)
        if vals.size:
            # Bin over the ROBUST range, not the full one. Fluorescence is heavily right-skewed — a
            # handful of bright particles stretch the axis to 30000 while the cells that a threshold
            # actually separates sit under 3000, leaving the decision squeezed into the left fifth of
            # the plot. The tail is not discarded: everything above the cut goes into the last bin,
            # and the view still zooms out to it.
            hi = float(np.percentile(vals, 99.0))
            lo = float(vals.min())
            if not np.isfinite(hi) or hi <= lo:
                hi = lo + 1.0
            counts, edges = np.histogram(np.clip(vals, lo, hi), range=(lo, hi),
                                         bins=min(80, max(10, int(np.sqrt(vals.size)))))
            self._plot.addItem(pg.BarGraphItem(x0=edges[:-1], x1=edges[1:], height=counts,
                                               brush="#9EC5D8", pen=None))
            # Keep the threshold in view even when it is out past the bulk.
            self._plot.setXRange(lo, max(hi, float(result["threshold"]) * 1.05), padding=0.02)
        self._line.setValue(float(result["threshold"]))

    def _paint_table(self, result):
        rows = result["wells"]
        self._table.setRowCount(len(rows))
        for r, w in enumerate(rows):
            pct = "—" if w["pct_positive"] is None else f"{w['pct_positive']:.1f}%"
            median = "—" if w["median"] is None else f"{w['median']:.0f}"
            values = (w["well_id"], w["n_cells"], w["n_excluded"], w["n_measured"],
                      w["n_unmeasured"], w["n_positive"], pct, median)
            for c, val in enumerate(values):
                item = QTableWidgetItem(str(val))
                if c:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                          | Qt.AlignmentFlag.AlignVCenter)
                # A well with nothing measured is dimmed rather than dropped: it is part of the plate
                # and its absence from the comparison is itself worth seeing.
                if w["n_measured"] == 0:
                    item.setForeground(Qt.GlobalColor.gray)
                self._table.setItem(r, c, item)
        self._table.resizeColumnsToContents()

    def _paint_summary(self, result):
        if not result["wells"]:
            self._summary.setText("No well in this experiment carries per-cell fluorescence yet. "
                                  "Compute readouts in Target Setup, then save the well.")
            self._export_btn.setEnabled(False)
            return
        self._export_btn.setEnabled(True)
        measured = sum(w["n_measured"] for w in result["wells"])
        positive = sum(w["n_positive"] for w in result["wells"])
        note = (f"{len(result['wells'])} well(s) · {measured} cells with a reading · "
                f"{positive} above {result['threshold']:.0f}")
        missing = result["wells_without_readings"]
        if missing:
            note += (f" · no reading at all in {', '.join(missing)}, so those wells are shown but "
                     f"not counted")
        self._summary.setText(note)

    # ---- export ----------------------------------------------------------------------------------
    def _on_export(self):
        if not self._result or not self._result["wells"]:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export counts", "gate_counts.csv",
                                              "CSV (*.csv)")
        if not path:
            return
        try:
            self.write_csv(path, self._result)
        except OSError:
            _logger.exception("could not write %s", path)
            return
        _logger.info("wrote %s", path)

    @staticmethod
    def write_csv(path, result):
        """Write the per-well table, with the threshold and the verdict recorded IN the file.

        The caveat travels with the numbers because a CSV outlives the window it came from, and a
        column of percentages with no record of what they were gated on — or of whether the wells
        were comparable — is a figure waiting to be misread.
        """
        import csv
        verdict = result.get("comparability") or {}
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow([f"# threshold: above {result['threshold']}"])
            w.writerow([f"# quantity: {result['quantity']}"])
            w.writerow([f"# comparable: {bool(verdict.get('comparable'))}"])
            w.writerow([f"# {verdict.get('reason', '')}"])
            if verdict.get("caveat"):
                w.writerow([f"# {verdict['caveat']}"])
            w.writerow(list(_COLUMNS))
            for row in result["wells"]:
                w.writerow([row["well_id"], row["n_cells"], row["n_excluded"], row["n_measured"],
                            row["n_unmeasured"], row["n_positive"],
                            "" if row["pct_positive"] is None else round(row["pct_positive"], 3),
                            "" if row["median"] is None else round(row["median"], 3)])
        return path


def build_gate_panel(*, load_records, parent=None) -> GatePanel:
    """Factory kept beside the class so the app imports one name."""
    panel = GatePanel(load_records=load_records, parent=parent)
    return panel
