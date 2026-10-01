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

**The recorded gate is written only by the operator, and it is read back.** A gate is "this
threshold, on this readout, over these wells", and all three parts are restored onto the panel when
an experiment is opened. Only a signal from one of this panel's own three controls may rewrite the
record; being shown, being rebuilt and being handed a stored gate all write nothing (see
:meth:`GatePanel.recompute`). Before 2026-07-29 the well list was written and never read, and every
visit to the tab overwrote it with whatever the plate happened to be selecting at the time, so the
operand of a recorded percent-positive changed by being looked at. A gate that counted no well at all
is not recorded either: the file spells "every well" as an absent well list, so recording a narrowing
that matched nothing would later read as the whole plate.

Naming decisions in the table are deliberate and worth stating, because each began as an operator
complaint about a word rather than about a number (2026-07-28):

* The column that counts the cells the operator removed by hand in Targeting Setup is **"Omitted"**,
  not "Excluded". In a gating table "excluded" reads as "excluded by the gate" — i.e. negative — which
  is a completely different population from "removed before any gating happened". The ambiguity was
  the defect; the count itself never changed.
* The percentages are **"% Positive of Measured"** and **"% Negative of Measured"**, never a bare
  "%". Every percentage should carry its denominator in its own name (the operator's reference
  software, NovoExpress, does this with "% Parent"). ``well_gate`` divides by ``n_measured`` — cells
  that are not omitted *and* carry a finite reading — so that is what the headers say.

**The conventions borrowed from NovoExpress, and the one that was not.** Its statistics table names
every denominator ("% Parent"), separates thousands, right-aligns its numeric columns, and orders its
rows as a funnel with each child indented under the parent it is a percentage of. The first three are
adopted here verbatim. The indentation is not, and deliberately: a well is not a gate tree, and rows
here are sibling wells, none of which is a parent of any other. The funnel in this table runs
left-to-right INSIDE one row instead — ``Cells`` narrows to ``Measured`` by way of ``Omitted`` and
``No Reading``, and ``Measured`` splits into ``Positive`` and ``Negative`` — and the column order is
that funnel, with each percentage placed immediately right of the count it restates. Indenting well
rows would assert a containment between wells that does not exist.

For the same reason there is no pooled "All" row at the top of the table, though NovoExpress has one.
Pooling counts across wells that were imaged separately is precisely what the comparability banner
warns against, and a total row sitting in the same column layout as the wells reads as a well. The
pooled figures are in the footer summary, in prose, next to nothing that could be mistaken for a
plate position.

Every header in :data:`_COLUMNS` is Title Case, matching the house rule that already governs buttons
and panel titles ("% Parent", not "% parent"). ``test_gate_panel`` pins them all against the same
checker :mod:`test_ui_titlecase` uses on ``QPushButton``/``QGroupBox`` labels, because that guard
reads *constructor literals* and so cannot see a table header — the two headers that were lower-case
here ("% of measured", "No reading") passed it untouched.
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
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from raman.core.app_logging import get_logger as _get_logger
from raman.session.well_compare import comparable_by_construction
from raman.session.well_gate import AREA_UNIT, QUANTITIES, gate_wells

_logger = _get_logger("gate_panel")

_INK = "#1F2933"
_MUTED = "#6E6E74"
#: The confirmation that a gate is on record. Green rather than the muted grey the rest of the
#: panel uses, because it answers a question the operator went looking for a save button to ask.
_SAVED_FG = "#1E7A46"
#: Green when the wells are comparable by construction, amber when the comparison is exploratory.
_TIER_A = ("#E7F3EA", "#1E5B33", "#9CC7AC")
_TIER_B = ("#FBF3DD", "#6B5A1E", "#C99A2E")

#: Left to right, the funnel: the whole well, what leaves it, what is left to measure, and how that
#: splits. Each percentage sits immediately right of the count it restates, as "% Parent" does in the
#: operator's reference software.
_COLUMNS = ("Well", "Cells", "Omitted", "Debris Removed", "Measured", "No Reading",
            "Positive", "% Positive of Measured", "Negative", "% Negative of Measured", "Median",
            "Median Area (µm²)", "Mean Area (µm²)", "Area SD (µm²)", "Area Range (µm²)",
            # The µm/px each row's areas were converted at, and where it came from. Beside the areas
            # rather than only in a tooltip: since a landmark fit persists per well (2026-09-23), two
            # wells of one slide can legitimately stand at different scales, and the table then held
            # 2,101.3 and 1,081.1 µm² for IDENTICAL 576 px² objects in one column with nothing on screen
            # or in the exported file saying why (review finding, 2026-09-23). A tooltip is not a record.
            "Pixel Size (µm/px)", "Pixel Size From")

#: Every column except the well name holds a number, and numbers line up on the right so a column of
#: them can be compared by eye down the plate. Applied to the header cells too, not only the body.
_NUMERIC = tuple(c for c in _COLUMNS if c != "Well")

#: One tooltip per column, because every count in this row has a different population behind it and
#: the header alone cannot say which. Keyed by header text; a static test pins the two in step.
_COLUMN_HELP = {
    "Well": "The well this row counts, named as it is on the plate.",
    "Cells": "Every cell segmented in this well that the readout named in Measured on was stored for, "
             "omitted ones included. This is the starting population. Cells = Omitted + Measured + No "
             "Reading. A well whose record holds only one of the two readouts reports 0 cells on the "
             "other one, with the no value marker in its area columns for the same reason; switch "
             "Measured on to see which readout it holds.",
    "Omitted": "Every cell left out before any gating happened, and therefore left out of every "
               "other count in this row. Some you left out by hand in Targeting Setup. The rest a "
               "rule left out: debris, a cell inside an exclude region, a cell outside an include "
               "region, a cell outside every well, or a cell with no nucleus. Only the debris rule's "
               "share is counted again under Debris Removed. This is NOT the number of cells that "
               "failed the gate. Those are counted under Negative.",
    "Debris Removed": "How many of this well's Omitted cells the debris rule removed, rather than "
                      "you. A SUBSET of Omitted, not a sibling of it: Omitted already includes "
                      "these. The no value marker means the well's record was written before removal "
                      "reasons were stored, so no debris count is known. It does not mean none were "
                      "removed.",
    "Measured": "Cells that were not omitted and that carry a fluorescence reading. This is the "
                "denominator of both percentages.",
    "No Reading": "Cells that were not omitted but have no fluorescence value at all. There was no "
                  "outline to average over, or the cell sits outside the fluorescence frame. They "
                  "are counted here rather than treated as negative.",
    "Positive": "Measured cells strictly above the threshold. A cell exactly on it is not above it.",
    "% Positive of Measured": "Positive divided by Measured, as a percentage. Not divided by Cells, "
                              "and not by Cells minus Omitted. A well with nothing measured shows a "
                              "dash rather than 0%.",
    "Negative": "Measured cells at or below the threshold. Positive + Negative = Measured, so cells "
                "you omitted and cells with no reading are in neither.",
    "% Negative of Measured": "Negative divided by Measured, as a percentage. It adds up to 100% "
                              "with % Positive of Measured, over the measured cells alone.",
    "Median": "The median of this well's measured values, on the quantity the threshold is set on.",
    "Median Area (µm²)": "The median cell area of the cells this row counted, in square microns. "
                         "Over the cells that were not omitted, including any with no fluorescence "
                         "reading. A cell with no reading still has a size.",
    "Mean Area (µm²)": "The mean cell area of the same cells. Given beside the median because cell "
                       "areas are right-skewed and the two answer different questions.",
    "Area SD (µm²)": "The standard deviation of those areas, over n-1: these cells are a sample of "
                     "the well's population, not the population.",
    "Pixel Size (µm/px)": "The microns per pixel this row's areas were converted at, for THIS well. "
                          "Two wells of one slide can legitimately differ. One may be calibrated with "
                          "landmarks and another taken from the objective you picked, and areas in µm² "
                          "converted at different scales are not comparable. So the number travels "
                          "with the row and into the exported file. The no value marker means this "
                          "well has no pixel size from any source and its areas are not reported.",
    "Pixel Size From": "Where that pixel size came from: the landmark fit, the image file's own "
                       "metadata, the imaging objective you picked, or the well diameter you entered. "
                       "The objective is a table value for the lens rather than a measurement of this "
                       "image, which on these exports has been the least reliable link in the chain.",
    "Area Range (µm²)": "The smallest and largest of those areas. The no value marker in any area "
                        "column means this well has no area to report. Either it has no pixel size "
                        "from any source, so its areas cannot be put in microns, or none of its cells "
                        "was left in to measure. The footer says which wells have no pixel size, and "
                        "each area cell of a well that has one names the µm per pixel it used. Areas "
                        "are never shown in pixels here, because one column holding two units cannot "
                        "be averaged or plotted.",
}

#: Shown where a number would mislead. A well with nothing measured has no percentage and no median,
#: and a blank cell reads as "zero that failed to print" while this cannot be plotted or averaged by
#: mistake. It is a marker, not prose punctuation.
_NO_VALUE = "—"


def _count(value) -> str:
    """A count, with thousands separators. A 24-well plate reaches five figures pooled."""
    return f"{int(value):,}"


def _scale(value) -> str:
    """A µm/px, to three decimals, or the no-value marker. Three because the plate mixes scales that
    differ in the second (1.910 against 1.370) and a reader has to be able to tell them apart."""
    return _NO_VALUE if not value else f"{float(value):.3f}"


def _percent(value) -> str:
    """Two decimals, as the operator's reference software prints them, or the no-value marker."""
    return _NO_VALUE if value is None else f"{float(value):.2f}%"


def _median(value) -> str:
    """ONE decimal, matching what Compare Wells prints for the SAME well's median.

    The two surfaces used to round this differently (whole numbers here, one decimal there), so one
    well's median read as 1,844 on this tab and 1,843.8 on the other. Same population, same
    arithmetic, two printed numbers: a reader checking one against the other has no way to know that
    is a formatting difference and not a disagreement. One gate, one spelling.
    """
    return _NO_VALUE if value is None else f"{float(value):,.1f}"


def _area(value) -> str:
    """An area, printed by :func:`_median`, because "matching how the median is printed" is the rule and
    a second copy of the format string is how two columns of this table come to round differently."""
    return _median(value)


def _threshold_text(value) -> str:
    """The threshold, spelled the way the spin box takes it and the way Compare Wells prints it:
    thousands separated, ONE decimal.

    The footer is a claim about the cut its own counts were made on, and it used to round that cut to
    whole numbers. Measured: a threshold of 0.5 printed "Above 0" over a well whose 0.3 cell had just
    been counted NEGATIVE, so the sentence and the number beside it described different gates. Half
    units are the operator's own granularity (the spin box takes one decimal), and the other surface
    that prints this same gate already used one decimal, which left one window spelling one gate two
    ways.
    """
    return f"{float(value):,.1f}"


#: Cell text, keyed by the header it goes under. Keying the formatter by HEADER rather than by
#: position is what makes a whole row shifted by one column impossible: a column added to _COLUMNS
#: with no entry here raises at build time instead of quietly printing Positive's count under
#: Negative's header, which no eyeball review of a screenshot would catch.
_CELL_TEXT = {
    "Well": lambda w: str(w["well_id"]),
    "Cells": lambda w: _count(w["n_cells"]),
    "Omitted": lambda w: _count(w["n_excluded"]),
    "Debris Removed": lambda w: _NO_VALUE if w["n_debris"] is None else _count(w["n_debris"]),
    "Measured": lambda w: _count(w["n_measured"]),
    "No Reading": lambda w: _count(w["n_unmeasured"]),
    "Positive": lambda w: _count(w["n_positive"]),
    "% Positive of Measured": lambda w: _percent(w["pct_positive"]),
    "Negative": lambda w: _count(w["n_negative"]),
    "% Negative of Measured": lambda w: _percent(w["pct_negative"]),
    "Median": lambda w: _median(w["median"]),
    "Median Area (µm²)": lambda w: _area(w["area_median"]),
    "Mean Area (µm²)": lambda w: _area(w["area_mean"]),
    "Area SD (µm²)": lambda w: _area(w["area_sd"]),
    # "to", not an en dash: a dash in a CELL cannot be told apart from _NO_VALUE at a glance, which is
    # the whole reason this module's house guard forbids one in any authored string.
    "Area Range (µm²)": lambda w: (_NO_VALUE if w["area_min"] is None
                                   else f"{_area(w['area_min'])} to {_area(w['area_max'])}"),
    "Pixel Size (µm/px)": lambda w: _scale(w["area_um_per_px"]),
    # str(), like "Well" above: a source read back out of a saved view record arrives as a numpy text
    # scalar, and handing one of those to QTableWidgetItem picks its INT overload and raises
    # OverflowError ("Value well_geometry exceeds limits of type int") -- caught by the slide_wells
    # GUI flow, which reads real view records where a unit test's plain str hid it.
    "Pixel Size From": lambda w: (str(w["area_scale_source"] or _NO_VALUE) if w["area_um_per_px"]
                                  else _NO_VALUE),
}

#: The same rows for the CSV, under the same headers, but WITHOUT the display formatting: "1,965" in
#: a comma-separated file is a number that arrives in a spreadsheet as text, and a trailing "%" turns
#: a column that should be averaged into a column of strings. The percentages keep the two decimals
#: the table shows so the file and the window cannot disagree; a missing value is an empty field, for
#: the same reason the table shows a marker rather than a zero.
_CSV_VALUE = {
    "Well": lambda w: str(w["well_id"]),
    "Cells": lambda w: int(w["n_cells"]),
    "Omitted": lambda w: int(w["n_excluded"]),
    "Debris Removed": lambda w: "" if w["n_debris"] is None else int(w["n_debris"]),
    "Measured": lambda w: int(w["n_measured"]),
    "No Reading": lambda w: int(w["n_unmeasured"]),
    "Positive": lambda w: int(w["n_positive"]),
    "% Positive of Measured": lambda w: ("" if w["pct_positive"] is None
                                         else f"{float(w['pct_positive']):.2f}"),
    "Negative": lambda w: int(w["n_negative"]),
    "% Negative of Measured": lambda w: ("" if w["pct_negative"] is None
                                         else f"{float(w['pct_negative']):.2f}"),
    "Median": lambda w: "" if w["median"] is None else round(float(w["median"]), 3),
    "Median Area (µm²)": lambda w: "" if w["area_median"] is None else round(w["area_median"], 1),
    "Mean Area (µm²)": lambda w: "" if w["area_mean"] is None else round(w["area_mean"], 1),
    "Area SD (µm²)": lambda w: "" if w["area_sd"] is None else round(w["area_sd"], 1),
    "Area Range (µm²)": lambda w: ("" if w["area_min"] is None
                                   else f"{w['area_min']:.1f}-{w['area_max']:.1f}"),
    # Three decimals in the file as on screen: the difference this column exists to show is a factor,
    # and 1.910 against 1.370 rounds to the same number at one.
    "Pixel Size (µm/px)": lambda w: ("" if not w["area_um_per_px"]
                                     else f"{float(w['area_um_per_px']):.3f}"),
    "Pixel Size From": lambda w: (str(w["area_scale_source"] or "") if w["area_um_per_px"] else ""),
}

#: Z order inside the histogram. The threshold line is the control the operator drags, so it is drawn
#: ON TOP of the bars; added in insertion order alone it sat behind them and vanished into a tall bin.
_Z_BARS = 0.0
_Z_LINE = 20.0

#: What the histogram's own selector may be drawn over. These are AXIS choices, not readout keys: the
#: fluorescence one resolves to whichever readout the gate is currently set on, so it must not be
#: spelled "fl" and be mistaken for that readout by a reader or by a static guard.
_HIST_FL = "gated_readout"
_HIST_AREA = "area"


class GatePanel(QWidget):
    """Threshold + per-well counts for every well that carries fluorescence.

    ``load_records`` is injected rather than imported so the panel stays testable without an
    experiment on disk: it returns ``[obs dict, ...]`` in the shape ``well_gate`` consumes.

    ``settings`` is the gate the experiment was opened on, put onto the widgets at build time and
    computed with nothing. ``on_change`` is how the gate the operator actually applied gets back OUT
    of the panel and into the experiment that is written to disk. Both are optional so the panel
    still stands alone in a test, but in the app both are wired: a threshold the operator set and
    the file did not record is a percent-positive column nobody can reproduce, and — worse — a file
    that records a gate the operator never applied is a fabricated method.
    """

    def __init__(self, *, load_records, settings=None, on_change=None, parent=None):
        super().__init__(parent)
        self._load_records = load_records
        self._on_change = on_change
        self._records = []
        self._result = None
        #: The well ids the gate ON RECORD names, restored from the stored gate and rewritten only
        #: when the operator applies a new one. Empty means the record does not narrow to a set.
        self._recorded_wells = []
        #: The stored gate this tab was RESTORED with, before it has computed anything. See
        #: :meth:`gate_settings` for why an unset default and a restored gate must not be the same
        #: state: only one of them is a number the operator chose.
        self._restored = None
        self._build()
        self.apply_settings(settings)

    # ---- construction ----------------------------------------------------------------------------
    def _build(self):
        """Everything above the footer scrolls; the footer does not.

        Operator complaint (2026-07-28): the per-well table showed about one row at a time and
        scrolled inside itself, so reading a 24-well plate meant dragging a scrollbar a row at a
        time inside a panel that was itself mostly empty. The table now sizes to its content
        (:meth:`_size_table_to_contents`) and the body scrolls around it instead.

        The summary and Export stay OUTSIDE the scroll area on purpose: a full plate makes the body
        taller than the window, and an export button you must scroll past twenty rows to reach is a
        worse surface than the one being fixed.
        """
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)          # body follows the viewport width; grows in Y
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setWidget(self._build_body())
        outer.addWidget(self._scroll, 1)
        outer.addLayout(self._build_footer())

    def _build_body(self):
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(8)

        head = QLabel("Gate and Counts")
        head.setStyleSheet(f"color:{_INK}; font-size:14px; font-weight:600;")
        v.addWidget(head)
        hint = QLabel("One threshold applied to every well at once, so the comparison between them "
                      "is consistent. Cells omitted in Targeting Setup are left out. Cells with no "
                      "fluorescence reading are counted on their own and are never treated as "
                      "negative, so every percentage below is a percentage of the measured cells.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        v.addWidget(hint)

        self._banner = QLabel("")
        self._banner.setWordWrap(True)
        self._banner.setVisible(False)
        v.addWidget(self._banner)

        v.addWidget(self._build_controls())
        v.addWidget(self._build_histogram(), 1)
        v.addWidget(self._build_table())
        return body

    def _build_footer(self):
        foot = QHBoxLayout()
        foot.setContentsMargins(10, 4, 10, 8)
        self._summary = QLabel("")
        self._summary.setWordWrap(True)
        self._summary.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        foot.addWidget(self._summary, 1)
        self._export_btn = QPushButton("Export Counts")
        self._export_btn.setToolTip("Write the per-well table to CSV, with the threshold and the "
                                    "comparability verdict recorded in it.")
        self._export_btn.clicked.connect(self._on_export)
        foot.addWidget(self._export_btn)
        return foot

    def _build_controls(self):
        """The three controls in a row, and under them the well set the record names.

        The recorded-gate line gets its OWN row rather than a fourth slot in the row of controls,
        because it is the only thing here whose width depends on the data: a gate narrowed to a full
        plate names 24 wells, which measured 437 px wider than the table the body is already sized
        by, and that width becomes a horizontal scrollbar across every part of the panel. On its own
        row it wraps and grows downward instead, and the body already scrolls in Y.
        """
        box = QGroupBox("Threshold")
        outer = QVBoxLayout(box)
        outer.setSpacing(6)
        h = QHBoxLayout()
        h.setSpacing(8)
        h.addWidget(QLabel("Positive above:"))
        self._threshold = QDoubleSpinBox()
        self._threshold.setRange(-1e9, 1e9)
        self._threshold.setDecimals(1)
        self._threshold.setSingleStep(100.0)
        self._threshold.setValue(1000.0)
        self._threshold.setMaximumWidth(140)
        self._threshold.wheelEvent = lambda e: e.ignore()
        # announce=True on all three: a value that moved because the OPERATOR moved this control is
        # the only thing that may rewrite the recorded gate. See :meth:`recompute`.
        self._threshold.valueChanged.connect(lambda *_a: self.recompute(announce=True))
        h.addWidget(self._threshold)

        h.addSpacing(12)
        h.addWidget(QLabel("Measured on:"))
        self._quantity = QComboBox()
        # Title Case, matching the same two readouts named on the Compare Wells surface. The two
        # windows print the same gate, and two spellings of one readout read as two readouts.
        self._quantity.addItem("Corrected Fluorescence", "fl")
        self._quantity.addItem("Raw Fluorescence", "fl_raw")
        self._quantity.setToolTip(
            "Corrected is the value the app gates and displays; raw is the untouched outline mean. "
            "They are different numbers, so which one a threshold was set on is part of the method.")
        self._quantity.wheelEvent = lambda e: e.ignore()
        self._quantity.currentIndexChanged.connect(lambda *_a: self.recompute(announce=True))
        h.addWidget(self._quantity)

        h.addSpacing(12)
        self._selected_only = QCheckBox("Selected wells only")
        self._selected_only.setToolTip("Off: every well that carries fluorescence. On: only the "
                                       "wells selected on the plate.")
        self._selected_only.stateChanged.connect(lambda *_a: self.reload(announce=True))
        h.addWidget(self._selected_only)
        h.addStretch(1)
        outer.addLayout(h)

        # The well set the RECORD names, which is otherwise invisible: the panel has no well picker
        # (the plate beside it is the selector), so without this the third part of a stored gate
        # could be read back only by opening the file.
        self._recorded_lbl = QLabel("")
        self._recorded_lbl.setVisible(False)       # a panel built with no stored gate has none to name
        # Word wrap is what keeps a full plate's worth of ids off the panel's width: wrapped, the
        # label asks for 429 px however many wells it names, against the 1431 px the row of controls
        # already needs. Unwrapped the same 24 ids measure 1441 px on one line.
        self._recorded_lbl.setWordWrap(True)
        self._recorded_lbl.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        self._recorded_lbl.setToolTip("The wells the gate on record was narrowed to. It changes only "
                                      "when you apply a gate, never when you open this tab.")
        outer.addWidget(self._recorded_lbl)

        # OPERATOR REPORT 2026-07-29: they changed the threshold from 1000 to 5000, saw no unsaved
        # marker anywhere, and went looking for a save button to be safe. The change HAD been written
        # the moment they made it, so the title bar was right to say "Saved", but nothing in the
        # window said the gate itself had been recorded. Silence after an edit reads as an edit that
        # did not land. This says it did, and names the value, so what is on record can be read off
        # the screen instead of inferred.
        self._saved_lbl = QLabel("")
        self._saved_lbl.setVisible(False)
        self._saved_lbl.setWordWrap(True)
        self._saved_lbl.setStyleSheet(f"color:{_SAVED_FG}; font-size:11px;")
        self._saved_lbl.setToolTip("The gate is written into the experiment as soon as you set it. "
                                   "There is nothing further to save.")
        outer.addWidget(self._saved_lbl)
        return box

    def _say_recorded(self, settings):
        """Confirm on screen that this gate is what the experiment now holds.

        The readout is named by asking the combo that offers it, not from a second mapping here. One
        gate spelled two ways across two places is exactly the drift that had this window printing
        "Corrected fluorescence" beside another surface's "Corrected Fluorescence".
        """
        key = str(settings.get("quantity"))
        index = self._quantity.findData(key)
        quantity = self._quantity.itemText(index) if index >= 0 else key
        self._saved_lbl.setText(
            f"Saved with the experiment. Positive above {_threshold_text(settings['threshold'])}, "
            f"measured on {quantity}.")
        self._saved_lbl.setVisible(True)

    def _build_histogram(self):
        box = QGroupBox("Pooled Distribution")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(6, 6, 6, 6)
        note = QLabel("Every included cell of the wells below, pooled. The threshold is chosen "
                      "against the distribution it cuts. Drag the line to set it.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        lay.addWidget(note)
        row = QHBoxLayout()
        row.addWidget(QLabel("Quantity:"))
        self._hist_quantity = QComboBox()
        # The data values are AXIS choices, deliberately not the readout keys "fl"/"fl_raw". This
        # selector does not name a readout: "Readout" picks which fluorescence column the gate is set
        # on, and this picks what the picture is drawn over, resolving to that readout whichever one it
        # is. Keying it on "fl" made the two indistinguishable, in the source as well as in the head:
        # a static guard that reads the readout menu out of this file matched this combo too and
        # reported the two tabs as spelling one readout two ways.
        self._hist_quantity.addItem("Fluorescence", _HIST_FL)
        self._hist_quantity.addItem("Cell Area", _HIST_AREA)
        self._hist_quantity.setToolTip(
            "What this picture is drawn over. The THRESHOLD is always a fluorescence threshold. "
            "Showing cell area here changes the picture and nothing else, and the threshold line is "
            "hidden while it does, because a line over an area axis would read as an area gate.")
        self._hist_quantity.wheelEvent = lambda e: e.ignore()
        # NOT one of the three controls that may rewrite the recorded gate: this changes what is
        # DRAWN. See GatePanel.recompute for why that line is drawn at the call site.
        self._hist_quantity.currentIndexChanged.connect(lambda *_a: self.recompute())
        row.addWidget(self._hist_quantity)
        row.addStretch(1)
        lay.addLayout(row)
        try:
            import pyqtgraph as pg
            self._plot = pg.PlotWidget()
            self._plot.setBackground("w")
            self._plot.setLabel("bottom", "Fluorescence")
            self._plot.setLabel("left", "Cells")
            self._plot.setMinimumHeight(150)
            self._line = pg.InfiniteLine(angle=90, movable=True,
                                         pen=pg.mkPen("#C0392B", width=2))
            self._line.setZValue(_Z_LINE)     # see _Z_LINE: on top of the bars, never behind them
            # Dragging the line IS setting the threshold — the histogram is the natural place to
            # choose it, and a control that only displays the number would be a wasted affordance.
            self._line.sigPositionChangeFinished.connect(
                lambda ln: self._threshold.setValue(float(ln.value())))
            self._plot.addItem(self._line)
            lay.addWidget(self._plot)
        except Exception:                              # pyqtgraph absent: the table still works
            _logger.debug("no pyqtgraph; histogram omitted", exc_info=True)
            self._plot = self._line = None
            lay.addWidget(QLabel("Histogram unavailable. The table below still counts."))
        return box

    def _build_table(self):
        box = QGroupBox("Per Well")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(6, 6, 6, 6)
        self._table = QTableWidget(0, len(_COLUMNS))
        self._table.setHorizontalHeaderLabels(list(_COLUMNS))
        for col, name in enumerate(_COLUMNS):
            item = self._table.horizontalHeaderItem(col)
            if item is not None:
                item.setToolTip(_COLUMN_HELP[name])
                # The header sits over a right-aligned column, so it is right-aligned too. A header
                # centred over right-aligned digits reads as a column boundary in the wrong place.
                if name in _NUMERIC:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                          | Qt.AlignmentFlag.AlignVCenter)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setFrameShape(QFrame.Shape.NoFrame)
        # The table never scrolls in Y — it grows, and the panel around it scrolls instead.
        self._table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self._table)
        self._size_table_to_contents()
        return box

    def _size_table_to_contents(self):
        """Pin the table's height to header + every row, so no row is hidden behind a scrollbar.

        Measured from ``sizeHint()``, not ``height()``: a widget whose parent chain has never been
        shown has no laid-out header geometry, so ``height()`` would report a placeholder and the
        table would size to a constant — which is exactly the shape of bug that makes a "the table
        grew" test unable to fail.

        The horizontal scrollbar's height is reserved unconditionally for the same reason: whether it
        is *needed* depends on a laid-out viewport width. A few reserved pixels cost nothing; a bar
        drawn over the last row costs that row.
        """
        header = self._table.horizontalHeader().sizeHint().height()
        rows = sum(self._table.rowHeight(r) for r in range(self._table.rowCount()))
        frame = 2 * self._table.frameWidth()
        hbar = self._table.horizontalScrollBar().sizeHint().height()
        self._table.setFixedHeight(header + rows + frame + hbar)

    # ---- the stored gate, in and out ---------------------------------------------------------------
    def apply_settings(self, settings):
        """Put a STORED gate onto the widgets. Computes nothing and announces nothing.

        Signals are blocked throughout, for two reasons that both matter. A stored threshold that
        differs from the spin box's shipped default would otherwise fire ``valueChanged`` and run
        :meth:`recompute` here in the constructor, which would make :meth:`gate_settings` report a
        threshold before the tab has ever been shown — the state that exists precisely so the Compare
        Wells tab does not print counts nobody asked for. And a recompute would announce the value
        straight back to the experiment, marking it dirty for opening a file.

        An unknown quantity is left alone rather than guessed at: ``normalize_gate`` has already
        replaced anything unusable, so a value that still does not match an entry here means the two
        lists have drifted, and silently pointing the gate at the other readout would change what the
        stored number means.

        The **well list is restored too**, and that is the whole reason this method exists rather
        than three ``setValue`` calls. A narrowed gate is "this threshold, on this readout, over
        these wells"; the panel has no well picker of its own, so before this the third part was
        written to the file and never read back, and the only surface that could have shown it
        showed the plate's current selection instead. It is put on a label rather than back onto the
        plate on purpose: re-selecting wells on the operator's behalf would silently move the thing
        every other tab in this window is scoped by.
        """
        if not settings:
            return
        widgets = (self._threshold, self._quantity, self._selected_only)
        for w in widgets:
            w.blockSignals(True)
        try:
            threshold = settings.get("threshold")
            if threshold is not None:
                self._threshold.setValue(float(threshold))
            index = self._quantity.findData(str(settings.get("quantity") or ""))
            if index >= 0:
                self._quantity.setCurrentIndex(index)
            self._selected_only.setChecked(bool(settings.get("selected_only")))
            self._set_recorded_wells(settings.get("wells"))
            # Remember it as RESTORED, not merely as widget state, so gate_settings can tell a
            # stored gate apart from the spin box's shipped default before anything is computed.
            if threshold is not None:
                self._restored = {"threshold": float(threshold),
                                  "quantity": str(self._quantity.currentData() or "fl")}
                self._say_recorded(self._restored)     # opened on a gate already on record
        finally:
            for w in widgets:
                w.blockSignals(False)

    def recorded_wells(self):
        """The wells the gate ON RECORD names, as a list. Empty means it names no set.

        Not "the wells on screen": the table is painted from whatever the plate selects right now,
        which is free to differ from the set a saved figure was gated on. This is the recorded one.
        """
        return list(self._recorded_wells)

    def _set_recorded_wells(self, wells):
        """Hold the recorded well set and put it where the operator can read it."""
        self._recorded_wells = [str(w) for w in (wells or [])]
        if not self._recorded_wells:
            self._recorded_lbl.setText("")
            self._recorded_lbl.setVisible(False)
            return
        self._recorded_lbl.setText(
            f"The gate on record covers {_count(len(self._recorded_wells))} "
            f"well{'' if len(self._recorded_wells) == 1 else 's'}: "
            f"{', '.join(self._recorded_wells)}.")
        self._recorded_lbl.setVisible(True)

    def _announce(self):
        """Report the gate the operator just APPLIED, so the experiment can record it.

        Reached only from :meth:`recompute` with ``announce=True``, which only the three controls in
        this panel set. A rebuild never gets here. See :meth:`recompute` for why that line is drawn
        where it is.

        Read off ``self._result`` — what the table on screen was painted from — and not off the
        widgets, for the same reason :meth:`gate_settings` is: those are the numbers the counts in
        the operator's notebook came from.

        The well list rides along only when the count was narrowed to the plate's selection. A gate
        is "threshold, quantity, and which wells", and with the tick box on the third one is not
        derivable from anything else in the file; with it off the gate covered every well that
        carries fluorescence, which the file already says. It is the ids the gate ACTUALLY counted,
        taken from the result, not the plate's selection read a second time.

        **A gate that counted no well at all is not recorded.** With "Selected wells only" ticked and
        nothing matched, the honest operand is the empty set, and the file cannot hold one: an absent
        well list means "every well" by design, so writing this state would record a narrowing whose
        operand later reads as the whole plate. There is also no percentage to reproduce, because
        nothing was counted. So the record is left exactly as it was and the footer says why.

        A listener that raises is logged and swallowed. Recording the gate must never be able to stop
        the panel painting the counts the operator is looking at.
        """
        if self._on_change is None or not self._result:
            return
        counted = [str(w["well_id"]) for w in self._result["wells"]]
        if not counted:
            _logger.info("the gate counted no well, so it is not recorded; the gate already on "
                         "record is unchanged")
            return
        selected_only = bool(self._selected_only.isChecked())
        wells = counted if selected_only else []
        settings = {"threshold": float(self._result["threshold"]),
                    "quantity": str(self._result["quantity"]),
                    "selected_only": selected_only,
                    "wells": wells}
        try:
            self._on_change(settings)
        except Exception:
            _logger.exception("could not record the gate on the experiment")
            return
        self._set_recorded_wells(wells)
        self._say_recorded(settings)

    # ---- data ------------------------------------------------------------------------------------
    def reload(self, *, announce=False):
        """Re-read the records (well selection or experiment changed), then recompute.

        ``announce`` defaults to False because the app's own call is a REBUILD: the tab re-reads on
        being shown, and the plate's selection moves while the operator is on another tab entirely.
        Only the "Selected wells only" box passes True, because ticking it is the operator changing
        the gate. Keyword-only so a stray positional argument cannot flip it.
        """
        try:
            self._records = list(self._load_records(
                selected_only=self._selected_only.isChecked()))
        except Exception:
            _logger.exception("could not load the well records for the gate")
            self._records = []
        self.recompute(announce=announce)

    def recompute(self, *, announce=False):
        """Apply the current threshold and repaint. Cheap: a comparison over arrays already in hand.

        ``announce`` is what separates **the operator changing the gate** from **the panel rebuilding
        itself**, and the separation is drawn at the source of the call rather than by comparing
        values. Only three call sites pass True, and all three are a signal from one of this panel's
        own controls: the threshold spin box (which the histogram line drives too), the readout combo,
        and the "Selected wells only" box. Every other route in — the tab being shown, an experiment
        being opened, :meth:`apply_settings` putting a stored gate back on the widgets — is a rebuild
        and writes nothing.

        Drawing the line by value instead ("announce when the numbers moved") would not work, and the
        well list is why: the wells a narrowed gate covers are read off the PLATE, which moves on its
        own while this tab is not even visible. A rebuild would then find a different well set,
        conclude the gate had changed, and overwrite the recorded set with whatever the plate happens
        to show. That is the defect this argument exists to close: a recorded gate is a scientific
        claim, and a claim that rewrites itself when it is looked at is not a record.
        """
        quantity = self._quantity.currentData() or "fl"
        if quantity not in QUANTITIES:
            quantity = "fl"
        self._result = gate_wells(self._records, threshold=float(self._threshold.value()),
                                  quantity=quantity)
        self._paint_banner(self._result["comparability"])
        self._paint_histogram(self._result)
        self._paint_table(self._result)
        self._paint_summary(self._result)
        # AFTER the painting, so a listener that raises cannot cost the operator the counts on screen.
        if announce:
            self._announce()

    def gate_settings(self):
        """The threshold and quantity this tab is CURRENTLY counting with, or ``None`` if it is not.

        The one place any other surface may learn the threshold from. The Compare Wells tab prints
        per-well positive and negative counts, and a count there that disagreed with the table here
        would be worse than showing no count at all, so it asks this instead of reading a spin box or
        keeping a threshold of its own.

        Read off ``self._result`` rather than off the widgets deliberately. ``_result`` is what the
        table on screen was painted from, so what this returns and what the operator is reading cannot
        drift apart even for one event loop turn: every path that moves the threshold (typing, the
        arrows, dragging the histogram line, changing the quantity, reloading the records) goes
        through :meth:`recompute`, which replaces ``_result`` before it repaints.

        ``None`` means "no threshold has been applied yet", which is a real state and not a
        placeholder: the panel is built with a spin box already sitting at a default, and
        :meth:`reload` does not run until the tab is first shown. Reporting that default as though the
        operator had chosen it would put counts on the Compare Wells tab that nobody set.
        """
        if not self._result:
            # Not computed yet. If a STORED gate was restored, report THAT: it is the threshold the
            # operator chose and saved, and it is exactly what this tab will show once it computes.
            # Measured 2026-07-29: opening an experiment that HAS a recorded gate and going straight
            # to Compare Wells printed "No gate threshold is set" over wells the operator had already
            # gated, because `_result` only exists once the Gate tab has been SHOWN. Reporting None
            # here conflated "nobody has set one" with "one is set and this tab has not been looked
            # at", and only the first of those is true of a shipped default.
            return dict(self._restored) if self._restored else None
        return {"threshold": float(self._result["threshold"]),
                "quantity": str(self._result["quantity"])}

    # ---- painting --------------------------------------------------------------------------------
    def _paint_banner(self, verdict):
        if not self._records:
            self._banner.setVisible(False)
            return
        # The label every comparison surface reads: a shared exposure of two stains is not Tier A.
        bg, fg, edge = _TIER_A if comparable_by_construction(verdict) else _TIER_B
        text = verdict.get("reason") or ""
        if verdict.get("caveat"):
            text = f"{text}  {verdict['caveat']}"
        self._banner.setText(text)
        self._banner.setStyleSheet(f"background:{bg}; color:{fg}; border-left:3px solid {edge}; "
                                   f"padding:6px 10px; border-radius:4px; font-size:11px;")
        self._banner.setVisible(True)

    def _paint_histogram(self, result):
        """Draw the pooled distribution of whatever the Quantity selector names.

        The threshold line is only shown over a fluorescence axis. Over cell area it is HIDDEN rather
        than left where it is: it is the control the operator drags, and a draggable line sitting over
        an area distribution says that dragging it sets a size gate. It does not — there is no such
        gate, and moving it while areas were shown would silently re-cut the fluorescence counts.
        """
        if self._plot is None:
            return
        import numpy as np
        import pyqtgraph as pg
        from raman.session.well_gate import pooled_values
        choice = self._hist_quantity.currentData() or _HIST_FL
        is_fl = choice != _HIST_AREA
        # "Fluorescence" means the readout the THRESHOLD is on, not a fixed column: with the Readout
        # menu on Raw, a picture binned from the corrected column would put the threshold line on a
        # distribution it does not cut.
        quantity = result["quantity"] if is_fl else _HIST_AREA
        got = pooled_values(self._records, quantity=quantity)
        self._plot.clear()
        self._plot.addItem(self._line)
        self._line.setVisible(is_fl)
        self._plot.setLabel("bottom", "Fluorescence" if is_fl else f"Cell area ({got['unit']})")
        vals = np.asarray(got["values"], dtype=float)
        if vals.size:
            # Bin over the ROBUST range, not the full one. Both quantities are heavily right-skewed —
            # a handful of bright particles stretch the axis to 30000 while the cells that a threshold
            # actually separates sit under 3000, leaving the decision squeezed into the left fifth of
            # the plot. The tail is not discarded: everything above the cut goes into the last bin,
            # and the view still zooms out to it.
            hi = float(np.percentile(vals, 99.0))
            lo = float(vals.min())
            if not np.isfinite(hi) or hi <= lo:
                hi = lo + 1.0
            counts, edges = np.histogram(np.clip(vals, lo, hi), range=(lo, hi),
                                         bins=min(80, max(10, int(np.sqrt(vals.size)))))
            bars = pg.BarGraphItem(x0=edges[:-1], x1=edges[1:], height=counts,
                                   brush="#9EC5D8", pen=None)
            # Z, not insertion order. The line is added FIRST (it must be — it survives the clear()
            # above with its drag connection intact), and pyqtgraph paints equal-Z items in insertion
            # order, which drew the bars over the threshold line and hid it inside any tall bin
            # (operator complaint, 2026-07-28). The line's own Z is set once where it is built; this
            # pins the bars' floor rather than trusting pyqtgraph's default of 0.
            bars.setZValue(_Z_BARS)
            self._plot.addItem(bars)
            # Keep the threshold in view even when it is out past the bulk — but only when the
            # threshold is on this axis at all. Widening an AREA axis to reach a fluorescence
            # threshold would squeeze every cell into the left edge of a plot the gate is not on.
            upper = max(hi, float(result["threshold"]) * 1.05) if is_fl else hi
            self._plot.setXRange(lo, upper, padding=0.02)
        self._line.setValue(float(result["threshold"]))
        # ``got["wells_without_scale"]`` is deliberately not stored on the panel: the footer already
        # names the wells with no pixel size, off the table's own result (:meth:`_paint_summary`), and an
        # attribute nothing reads would only go stale. The pooled list is a SUPERSET of that one (it also
        # holds a record whose exclusions and areas differ in length), so surfacing it would be a new
        # sentence to write and not a copy of one already on screen.

    def _paint_table(self, result):
        rows = result["wells"]
        self._table.setRowCount(len(rows))
        for r, w in enumerate(rows):
            for c, name in enumerate(_COLUMNS):
                item = QTableWidgetItem(_CELL_TEXT[name](w))
                if name in _NUMERIC:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                          | Qt.AlignmentFlag.AlignVCenter)
                # A well with nothing measured is dimmed rather than dropped: it is part of the plate
                # and its absence from the comparison is itself worth seeing.
                if w["n_measured"] == 0:
                    item.setForeground(Qt.GlobalColor.gray)
                tip = _COLUMN_HELP[name]
                # The scale travels WITH the number, in the cell rather than only in the header: an
                # area in microns whose µm/px cannot be named is not evidence, and the scale differs
                # per well (a landmark fit in one, the objective pick in another).
                if name.endswith("(µm²)") and w["area_um_per_px"]:
                    src = w["area_scale_source"] or "an unrecorded source"
                    tip = (f"{tip}\n\nThis well: {float(w['area_um_per_px']):.3f} µm per pixel "
                           f"({src}).")
                item.setToolTip(tip)
                self._table.setItem(r, c, item)
        self._table.resizeColumnsToContents()
        self._size_table_to_contents()          # the table grows; the panel around it scrolls

    def _paint_summary(self, result):
        """The pooled figures, in prose, in the same shape as a table row.

        Pooled and not a table row on purpose (see the module docstring): a total that sits in the
        plate's own column layout reads as a well. Both categories are given with their share of the
        measured cells, so the footer cannot be read as "positive out of everything".

        An empty table has two causes and they call for opposite actions, so they get opposite
        sentences. With the tick box off, no well in the experiment carries a readout and the fix is
        in Targeting Setup. With it on, the experiment may be full of readouts and the operator has
        simply narrowed the gate onto nothing; telling them to go and compute readouts would send
        them to fix a well that is already fine. The panel cannot tell "no well is selected" from
        "the selected wells have no readout" (both reach it as an empty record list), so it claims
        neither.
        """
        wells = result["wells"]
        if not wells:
            self._summary.setText(self._nothing_counted_text())
            self._export_btn.setEnabled(False)
            return
        self._export_btn.setEnabled(True)
        measured = sum(w["n_measured"] for w in wells)
        positive = sum(w["n_positive"] for w in wells)
        negative = sum(w["n_negative"] for w in wells)
        share = (lambda n: _percent(100.0 * n / measured) if measured else _NO_VALUE)
        note = (f"{_count(len(wells))} well{'' if len(wells) == 1 else 's'}. "
                f"{_count(measured)} cells with a reading. "
                f"Above {_threshold_text(result['threshold'])}: {_count(positive)} positive "
                f"({share(positive)}). "
                f"At or below: {_count(negative)} negative ({share(negative)}).")
        missing = result["wells_without_readings"]
        if missing:
            note += (f" No reading at all in {', '.join(missing)}. Those wells are shown but not "
                     f"counted.")
        # The pooled numbers are the ones a reader takes away, and they average µm² converted at
        # different scales when the plate holds more than one. Said here, beside the totals, because
        # that is where the mixing happens; per row it is now a column (_COLUMNS).
        scales = sorted({round(float(w["area_um_per_px"]), 6) for w in wells if w["area_um_per_px"]})
        if len(scales) > 1:
            note += (f" These wells stand at {len(scales)} different pixel sizes ("
                     + ", ".join(f"{s:.3f}" for s in scales) +
                     " µm per pixel), so the areas in µm² above were converted at different scales and "
                     "the pooled size figures mix them. Each row names its own, and so does the "
                     "exported file.")
        no_scale = result["wells_without_scale"]
        if no_scale:
            # Names the wells AND what to do about it: a size column full of dashes with no reason
            # given leaves the operator unable to tell a missing objective pick from a broken record.
            note += (f" No pixel size recorded in {', '.join(no_scale)}, so their cell sizes are not "
                     f"reported. On a slide of round PDMS wells, enter the well diameter in "
                     f"millimetres under Slide Wells and the wells themselves give the scale; "
                     f"otherwise pick the imaging objective, load an image that carries its own "
                     f"scale, or fit landmarks.")
        self._summary.setText(note)

    def _nothing_counted_text(self):
        """Why the table is empty, in the operator's own terms. See :meth:`_paint_summary`."""
        if self._selected_only.isChecked():
            return ("Selected wells only is ticked and it matched no well that carries per-cell "
                    "fluorescence. Select wells on the plate, or turn Selected wells only off to "
                    "count every well. Nothing was counted, so the gate on record is unchanged.")
        return ("No well in this experiment carries per-cell fluorescence yet. "
                "Compute readouts in Targeting Setup, then save the well.")

    # ---- export ----------------------------------------------------------------------------------
    def _on_export(self):
        if not self._result or not self._result["wells"]:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Counts", "gate_counts.csv",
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

        The ambiguous columns carry their definition in the file for the same reason: outside the
        window there is no tooltip to hover, and "Omitted" read as "failed the gate" would turn a
        pre-gating bookkeeping count into a result.

        Columns and header text are the table's own, taken from the same :data:`_COLUMNS` in the same
        order, so a column added to the window cannot go missing from the file.
        """
        import csv
        verdict = result.get("comparability") or {}
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow([f"# threshold: above {result['threshold']}"])
            w.writerow([f"# quantity: {result['quantity']}"])
            w.writerow([f"# comparable: {comparable_by_construction(verdict)}"])
            w.writerow([f"# {verdict.get('reason', '')}"])
            if verdict.get("caveat"):
                w.writerow([f"# {verdict['caveat']}"])
            w.writerow(["# Omitted = every cell left out before any gating, and left out of every "
                        "other count in the row. Some left out by hand in Targeting Setup. The rest "
                        "left out by a rule: debris, inside an exclude region, outside an include "
                        "region, outside every well, or no nucleus. NOT cells that failed the gate"])
            w.writerow(["# No Reading = cells with no fluorescence value at all; they are in "
                        "neither Positive nor Negative"])
            w.writerow(["# Positive + Negative = Measured (not Cells)"])
            w.writerow(["# % Positive of Measured = Positive / Measured x 100 (not of Cells)"])
            w.writerow(["# % Negative of Measured = Negative / Measured x 100; the two add to 100"])
            w.writerow([f"# area unit: {AREA_UNIT}; a well with no recorded pixel size exports an "
                        f"empty area field rather than pixels"])
            # Every well's scale, in the file, because µm² from different scales cannot be pooled and a
            # CSV outlives the window that made it. Two wells of one slide can legitimately differ.
            w.writerow(["# scales: " + "; ".join(
                f"{row['well_id']} "
                + (f"{float(row['area_um_per_px']):.3f} {str(row['area_scale_source'] or 'unrecorded')}"
                   if row["area_um_per_px"] else "no pixel size")
                for row in result["wells"])])
            w.writerow(["# Debris Removed counts exclusions the debris rule made; they are ALREADY "
                        "inside Omitted, and an empty field means the well's record stores no reason"])
            w.writerow(list(_COLUMNS))
            for row in result["wells"]:
                w.writerow([_CSV_VALUE[name](row) for name in _COLUMNS])
        return path


def build_gate_panel(*, load_records, settings=None, on_change=None, parent=None) -> GatePanel:
    """Factory kept beside the class so the app imports one name."""
    panel = GatePanel(load_records=load_records, settings=settings, on_change=on_change,
                      parent=parent)
    return panel
