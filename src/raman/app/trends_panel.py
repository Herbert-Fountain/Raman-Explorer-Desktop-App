"""trends_panel.py — percent positive against the condition. One bar per condition, its wells on it.

Phase 2 of the cross-well results design. The Gate and Counts tab answers "how many cells in this
well are above the threshold". This tab answers the question a figure is made of: **how does that
percentage move with the condition?**

**No arithmetic happens here.** :mod:`raman.session.well_gate` counts, :mod:`raman.session.trends`
groups, and this module draws. A second copy of percent positive on a plotting surface is how a
figure and the table it came from start disagreeing, with nothing on screen saying which is wrong.

Six refusals, each because the alternative puts a claim on a figure that the data does not support:

* **No threshold, no plot.** Percent positive has no meaning without a cut. With no gate set the
  panel says so and draws nothing at all. Empty axes with a y scale from 0 to 100 read as "every
  well is zero", which is a measurement, and nothing has been measured.
* **No error bar it cannot justify.** ``trends`` returns a standard deviation from two wells, with
  its n beside it, because refusing to compute it would hide that the two wells disagree. Drawing it
  is a different act: an error bar reads as an estimate of a population, and a half distance between
  two points is not one. The bar is drawn only when the model says the spread is defensible
  (:data:`raman.session.trends.MIN_WELLS_FOR_SPREAD` wells), and the caption says so when it is
  withheld.
* **No bar without a measurement.** A group whose wells were never measured has no percentage. It
  keeps its place on the axis and gets no bar, rather than a zero.
* **The wells are the data.** Each well is a point on its bar, labelled with its own id, carrying
  its own counts in its hover text. n is small here and the individual wells are the interesting
  part; a bare mean of three wells hides which three.
* **The caveat is inside the plot.** The plot's title is two lines: the gate that made the numbers,
  and the comparability tier. Both are part of the plot's own drawing, so a screenshot carried into
  a slide keeps them. A caveat that sits beside a figure is a caveat that gets cropped.

  It is in the TITLE and not floating over the data, which is where it was first put and where it
  was measured to be wrong: the tier sentences are three clauses long, and rendered inside the view
  box the caption came out 168 px tall over a 406 px plot, a band lying across every bar above about
  60%. The title area grows downward instead and can never cover a bar. Only the tier name and the
  FIRST sentence of the verdict go up there, because one line always fits; the whole verdict, its
  flat-field caveat included, is in the caption under the plot and in every export.
* **The axis names the quantity that was drawn.** The bar is
  :data:`raman.session.trends.DEFAULT_SUMMARY_KEY`, the mean of the wells' own percentages with each
  well counting once. That is NOT percent positive of the group's measured cells, and the two are not
  close: a 10,000 cell well at 10.00% beside a 200 cell well at 90.00% gives a bar of 50.00 and a
  pooled 11.57. The y axis read "Percent Positive of Measured Cells" for a while, which names the
  pooled figure, so the plot was labelled with a number it was not drawing. It now names the mean, and
  the caption points at the pooled figure in the exported table whenever a group holds more than one
  measured well, which is exactly when the two can differ.

* **The baseline is zero.** A bar chart of percentages whose axis starts anywhere else exaggerates
  every difference on it. Only the top of the y axis follows the data.

**The x axis is a field, not a hand typed list.** The chooser is built from the Experiment window's
own typed field catalog (``experiment_panel.FIELD_SECTIONS``), so a field added to the parameter
editor becomes an axis with no second list to keep in step, and from the experiment's time course
(``trends.timeline_axes``), which offers only the axes that experiment can actually be plotted
against.

**A number and its unit are two fields on this plate.** Concentration is stored apart from
concentration unit, so a numeric Concentration axis will happily put 500 nM and 500 µM in one bar.
The panel reads the unit field across the plotted wells: one unit goes into the axis label, more
than one is called out in the caption. :data:`_UNIT_FIELD` is pinned against the parameter editor's
own pairing by a test.

**Bars are evenly spaced even on a numeric axis.** They are ordered by value, but the gaps between
them are equal, so the spacing is not a dose scale. The caption says this on every numeric axis, and
the exported table carries the real value in its own column.

The per-well half of the exported table is the Gate and Counts table itself, headers and formatting
imported from :mod:`raman.app.gate_panel` rather than restated, so the two files cannot print one
well two ways.
"""
from __future__ import annotations

from html import escape as _escape

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from raman.app.gate_panel import _COLUMNS as _GATE_COLUMNS
from raman.app.gate_panel import _CSV_VALUE as _GATE_CSV_VALUE
from raman.app.well_compare_dialog import _QUANTITY_LABEL as _QUANTITY_NAME
from raman.core.app_logging import get_logger as _get_logger
from raman.core.qt_worker import run_task
from raman.session.trends import (
    DEFAULT_SUMMARY_KEY,
    MIN_WELLS_FOR_SPREAD,
    field_axis,
    timeline_axes,
    trend_from_records,
)
from raman.session.well_compare import comparable_by_construction

_logger = _get_logger("trends_panel")

_INK = "#1F2933"
_MUTED = "#6E6E74"
#: Green when the wells are comparable by construction, amber when the comparison is exploratory.
#: The same two palettes the Gate and Counts banner uses, so one verdict has one colour in the window.
_TIER_A = ("#E7F3EA", "#1E5B33")
_TIER_B = ("#FBF3DD", "#6B5A1E")
#: What the tier is CALLED. The design document's two names, written as sentences rather than joined
#: by a dash. The sentence after it is ``well_compare``'s own and is not restated here.
_TIER_A_NAME = "Tier A, comparable by construction."
_TIER_B_NAME = "Tier B, exploratory."

#: The bar's blue is the gate histogram's, so the two surfaces that draw the same population look
#: related. The points are darker than their bar so they read on top of it.
_BAR_BRUSH = "#9EC5D8"
_BAR_PEN = "#5B87A0"
_POINT_BRUSH = "#1F4E63"
_POINT_EDGE = "#FFFFFF"
_ERROR_PEN = "#4A5B66"

#: Bar width in x units, where one unit is the gap between two conditions.
_BAR_WIDTH = 0.62
#: How much of the bar the wells' points are spread across. Under 0.5 so a point always sits over
#: its own bar and can never be read as belonging to the neighbouring condition.
_POINT_SPREAD = 0.42
#: How many wells a group may have before its points stop being labelled with their well ids. Past
#: this the labels overlap each other into an unreadable smear, and the hover text is the surface
#: that still names them. The caption says which groups went unlabelled.
_MAX_POINT_LABELS = 6

#: Z order. Explicit, because pyqtgraph paints equal Z items in insertion order and the wells must
#: never end up behind the bar that summarises them.
_Z_BARS = 0.0
_Z_ERRORS = 10.0
_Z_POINTS = 20.0
_Z_TEXT = 30.0

#: How much narrower than the plot the wrapped title is allowed to be, and the floor under it.
#: See :meth:`TrendsPanel._apply_title` for the measurement that made this necessary.
_TITLE_INSET = 60
_TITLE_MIN_W = 200
#: How far the plot's width must move before the title is wrapped again.
_TITLE_REWRAP = 8

#: The background read is grouped so a second one supersedes it rather than racing it.
_RECORDS_GROUP = "trends-records"

#: The y axis. It names :data:`raman.session.trends.DEFAULT_SUMMARY_KEY`, which is what the bar
#: height IS, and it must keep naming it if that default ever moves. See :meth:`TrendsPanel._build_plot`
#: for the two numbers this distinction is worth on a plausible plate.
_Y_AXIS_LABEL = "Mean Percent Positive Across Wells"
#: Said in the caption when at least one group has more than one measured well, which is exactly when
#: the mean of the wells and the pooled percentage can differ. On a plate of one well groups the two
#: agree and the sentence would be noise, and a caveat printed on every plate is a caveat nobody
#: reads.
_MEAN_OF_WELLS_NOTE = ("Each bar is the mean of its wells, each well counting once. Percent positive "
                       "of all the measured cells in a group is a different number, and it is in the "
                       "exported table.")

#: Fields whose UNIT lives in a SEPARATE field. Plotting the number without checking the unit would
#: silently pool 500 nM with 500 µM. Kept here rather than imported because the parameter editor's
#: copy exists for a layout decision (which fields share a line), not for this; a test pins the two
#: in step so they cannot drift apart.
_UNIT_FIELD = {"concentration": "concentration_unit"}


# ---- the axis list ---------------------------------------------------------------------------------

def metadata_axes() -> tuple:
    """One axis per field in the Experiment window's typed catalog, with the catalog's own labels.

    ``FIELD_SECTIONS`` is imported INSIDE this function rather than at module scope: the Experiment
    window imports this module to build the tab, so a top level import back into it would be a
    cycle. A categorical field's suggestion list is handed through as the group order, so
    "Treatment, Positive control, Negative control" plots in the order the editor offers it rather
    than alphabetically.
    """
    from raman.app.experiment_panel import FIELD_SECTIONS
    axes = []
    for _section, rows in FIELD_SECTIONS:
        for key, label, kind, opts in rows:
            # ``opts`` is a suggestion tuple for a categorical field and a UNIT STRING for a numeric
            # one. Passing a unit through as the group order would silently reorder nothing, which is
            # the kind of bug that never shows up as an error.
            order = tuple(opts) if (kind == "categorical" and opts) else ()
            axes.append(field_axis(key, label, kind, order=order))
    return tuple(axes)


def available_axes(experiment) -> tuple:
    """Every axis this experiment can be plotted against: its metadata fields, then its time course.

    The time course axes come from :func:`raman.session.trends.timeline_axes`, which offers only the
    ones that experiment can use. A plate with no days entered gets none, rather than three axes on
    which every well would be reported as having no value.
    """
    return metadata_axes() + timeline_axes(experiment)


# ---- formatting ------------------------------------------------------------------------------------

def _percent(value) -> str:
    """Two decimals and a sign, the way the Gate and Counts table prints the same number."""
    return f"{float(value):.2f}%"


def _count(value) -> str:
    return f"{int(value):,}"


def _x_text(value) -> str:
    """One well's x value for the exported table: a number without its trailing zero, or the text."""
    if isinstance(value, (int, float)):
        return f"{float(value):g}"
    return str(value)


def _offsets(count) -> list:
    """Where each of ``count`` wells sits across its bar, in x units.

    Deterministic and evenly spread, never random: a point that moves when the panel is repainted
    would make two screenshots of one dataset disagree, and a reader cannot tell a jitter from a
    value. One well sits on the centre line.
    """
    if count <= 1:
        return [0.0]
    half = _BAR_WIDTH * _POINT_SPREAD
    step = (2.0 * half) / (count - 1)
    return [(-half + i * step) for i in range(count)]


def _point_tip(x, y, data):
    """Hover text for one well's point. ``data`` is the sentence prepared when the point was made."""
    return str(data)


def _well_tip(well) -> str:
    """What hovering a point says: which well, what it read, and out of how many cells."""
    return (f"{well['well_id']}: {_percent(well['pct_positive'])} positive of "
            f"{_count(well['n_measured'])} measured cells.")


def _verdict_text(trend) -> str:
    """The whole comparability verdict as one string: its reason, then its flat-field caveat."""
    verdict = trend.get("comparability") or {}
    parts = [str(verdict.get("reason") or "").strip(), str(verdict.get("caveat") or "").strip()]
    return " ".join(p for p in parts if p)


def _tier_line(trend) -> str:
    """The one line the plot is captioned with: the tier's name, then the verdict's FIRST sentence.

    The first sentence, not the whole verdict, and it is TAKEN rather than paraphrased. The
    verdicts run to three clauses and a title made of all of them would push the plot off the
    bottom of the panel; a short line written here instead would be a second wording of
    ``well_compare``'s, free to drift away from the one the caption and the export print. Splitting
    the real sentence off cannot drift.

    When the wells' numbers are not known to be one stain (``channel_caveat``) the tier is Tier B
    whatever the capture (:func:`raman.session.well_compare.comparable_by_construction`), and the line
    is the stain sentence's own head instead of the reason's. This title is the part a cropped
    screenshot keeps; "cut from one capture" under a Tier B name would leave the reader to guess why.
    """
    verdict = trend.get("comparability") or {}
    reason = str(verdict.get("reason") or "").strip()
    if not reason:
        return ""
    name = _TIER_A_NAME if comparable_by_construction(verdict) else _TIER_B_NAME
    stains = str(verdict.get("channel_caveat") or "").strip()
    if stains:
        # The stain sentences name every well after a colon; the head before it is the claim.
        head = stains.split(": ")[0].split(". ")[0].rstrip(".")
    else:
        head = reason.split(". ")[0].rstrip(".")
    return f"{name} {head}."


# ---- the exported table ------------------------------------------------------------------------------

#: The trend half of the exported row: the axis, the group, and the group's two summaries. The WELL
#: half is the Gate and Counts table's own columns, imported rather than restated so a well cannot be
#: printed one way in one file and another way in the other.
_TREND_COLUMNS = ("X Field", "X Value", "Group", "Wells in Group", "Wells Measured in Group",
                  "Group % Positive Mean of Wells", "Group % Positive Pooled",
                  "Standard Deviation Across Wells", "Spread Drawn")
#: A well the x field says nothing about is exported too, with this column saying why. Dropping it
#: from the file would make the exported plate smaller than the real one with nothing recording it.
_REASON_COLUMN = "Reason Not Plotted"
_CSV_COLUMNS = _TREND_COLUMNS + _GATE_COLUMNS + (_REASON_COLUMN,)


def _group_value(row, key, fmt):
    group = row["group"]
    if group is None or group.get(key) is None:
        return ""
    return fmt(group[key])


#: Cell values for the trend half, keyed by HEADER rather than by position, for the same reason the
#: gate table does it: a column added with no entry here raises at build time instead of quietly
#: printing one group's mean under another group's header.
_TREND_VALUE = {
    "X Field": lambda r: r["axis"].label,
    "X Value": lambda r: ("" if r["well"].get("x") is None else _x_text(r["well"]["x"])),
    "Group": lambda r: ("" if r["group"] is None else r["group"]["label"]),
    "Wells in Group": lambda r: ("" if r["group"] is None else int(r["group"]["n_wells"])),
    "Wells Measured in Group": lambda r: ("" if r["group"] is None
                                          else int(r["group"]["n_wells_measured"])),
    "Group % Positive Mean of Wells": lambda r: _group_value(r, DEFAULT_SUMMARY_KEY,
                                                             lambda v: f"{float(v):.2f}"),
    "Group % Positive Pooled": lambda r: _group_value(r, "pct_positive_pooled",
                                                      lambda v: f"{float(v):.2f}"),
    "Standard Deviation Across Wells": lambda r: _group_value(r, "pct_positive_sd_of_wells",
                                                              lambda v: f"{float(v):.2f}"),
    # Whether the panel DREW the spread, not merely whether it exists. A reader of the file has no
    # way to see what the figure showed, and the difference between the two is the whole point of
    # MIN_WELLS_FOR_SPREAD.
    "Spread Drawn": lambda r: ("" if r["group"] is None else
                               ("Yes" if _spread_drawn(r["group"]) else "No")),
}


def _spread_drawn(group) -> bool:
    """Whether this group's spread is drawn: it exists, and the model says it is defensible."""
    return bool(group.get("spread_is_defensible")) and group.get("pct_positive_sd_of_wells") is not None


def trend_rows(trend) -> list:
    """One row per well: ``{"axis", "group", "well", "reason"}``. Grouped wells first, then the rest.

    Pure, so the exported table can be checked without building a widget, and so a future surface
    can print the same rows without a second traversal of the trend.
    """
    axis = trend["axis"]
    rows = [{"axis": axis, "group": group, "well": well, "reason": ""}
            for group in trend["groups"] for well in group["wells"]]
    rows += [{"axis": axis, "group": None, "well": well, "reason": str(well.get("reason") or "")}
             for well in trend["wells_without_x"]]
    return rows


# ---- the panel ---------------------------------------------------------------------------------------

class TrendsPanel(QWidget):
    """Percent positive per well, grouped by a field, drawn as a bar with its wells on it.

    Three injections, all optional so the panel stands alone in a test, all wired in the app:

    * ``load_records(selected_only=False) -> [obs dict, ...]`` in the shape ``well_gate`` consumes.
      Reading them is the expensive part of this tab, so it happens off the UI thread.
    * ``get_experiment() -> experiment`` for the field cascade and the time course. Without one
      there are no metadata axes to offer.
    * ``get_gate() -> {"threshold", "quantity"} | None`` is asked of the Gate and Counts panel and
      never kept here. That tab is the one place in this window a threshold is set, and a second
      copy of it would eventually plot a percentage the gate table contradicts. ``None`` means no
      threshold has been applied, which is a real state and the one this panel refuses to plot.
    """

    def __init__(self, *, load_records, get_experiment=None, get_gate=None, parent=None):
        super().__init__(parent)
        self._load_records = load_records
        self._get_experiment = get_experiment
        self._get_gate = get_gate
        self._records = []
        self._trend = None
        self._notes = []
        #: The one line the plot's title is captioned with. See :func:`_tier_line`.
        self._tier_line = ""
        #: The plot width the title was last wrapped at. See :meth:`_apply_title`.
        self._title_width = 0
        #: True when the last read RAISED. Held apart from an empty record list, because the two
        #: call for opposite actions: an empty plate is fixed in Targeting Setup, and a read that
        #: threw is not the operator's to fix at all. Telling them to go and compute readouts for
        #: wells that already have them would send them to repair something that is not broken.
        self._read_failed = False
        #: Bumped on every read. A result carrying an older token is a read nobody is waiting for.
        self._generation = 0
        self._bars = None
        self._points = None
        self._errors = None
        self._texts = []
        self._build()
        self.refresh_axes()

    # ---- construction ------------------------------------------------------------------------------
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(8)

        head = QLabel("Trends")
        head.setStyleSheet(f"color:{_INK}; font-size:14px; font-weight:600;")
        outer.addWidget(head)

        hint = QLabel("Percent positive per well, grouped by what the plate already records about "
                      "the wells. Every well that carries fluorescence is plotted, at the threshold "
                      "set in Gate and Counts. Each point is one well and the bar is their mean, so "
                      "a condition never hides how many wells are behind it.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        outer.addWidget(hint)

        outer.addWidget(self._build_controls())

        self._message = QLabel("")
        self._message.setWordWrap(True)
        self._message.setVisible(False)
        self._message.setStyleSheet(f"color:{_INK}; font-size:12px; padding:8px 2px;")
        outer.addWidget(self._message)

        # The plot takes essentially all the spare height, and the trailing spacer takes it when the
        # plot is hidden. Without the spacer the refusal states have nothing expanding in them, and
        # Qt spreads the leftover between the labels, so the panel that says "no threshold is set"
        # comes out with its controls floating in the middle of an empty window.
        outer.addWidget(self._build_plot(), 100)

        self._caption = QLabel("")
        self._caption.setWordWrap(True)
        self._caption.setVisible(False)
        self._caption.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        outer.addWidget(self._caption)
        outer.addStretch(1)

    def _build_controls(self):
        box = QGroupBox("X Axis")
        row = QHBoxLayout(box)
        row.setSpacing(8)
        row.addWidget(QLabel("Show Against:"))
        self._axis_combo = QComboBox()
        self._axis_combo.setMinimumWidth(200)
        self._axis_combo.setToolTip("Which of the plate's own recorded parameters to group the "
                                    "wells by. The time course is offered once days are entered.")
        # The axis a figure was made against must not change because the cursor passed over the
        # chooser. The application installs a wheel guard that already does this; the same line is
        # on the gate panel's two controls, and it is kept here so the panel behaves the same way
        # when it is built on its own, without the application around it.
        self._axis_combo.wheelEvent = lambda e: e.ignore()
        self._axis_combo.currentIndexChanged.connect(lambda *_a: self.recompute())
        row.addWidget(self._axis_combo)
        row.addStretch(1)
        self._export_btn = QPushButton("Export Trend")
        self._export_btn.setToolTip("Write the plotted table to CSV, one row per well, with the "
                                    "threshold, the readout and the comparability verdict in it.")
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self._on_export)
        row.addWidget(self._export_btn)
        return box

    def _build_plot(self):
        box = QGroupBox("Percent Positive by Condition")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(6, 6, 6, 6)
        try:
            import pyqtgraph as pg
            self._plot = pg.PlotWidget()
            self._plot.setBackground("w")
            # The axis names the quantity the BAR IS, which is the mean of the wells' own
            # percentages with each well counting once. It used to read "Percent Positive of
            # Measured Cells", which names the POOLED figure, and the two are not close: a 10,000
            # cell well at 10% beside a 200 cell well at 90% gives a bar of 50.00 and a pooled
            # 11.57. Nothing else drawn with the plot could have told the two apart, and the axis
            # label is inside the plot, so it survives a screenshot cropped into a slide.
            self._plot.setLabel("left", _Y_AXIS_LABEL)
            self._plot.setMinimumHeight(260)
            # The title's wrapping follows the plot WIDGET's width, watched here rather than through
            # the view box's own resize signal. The view box is the wrong place to watch from and
            # the reason is circular: while the title is too wide the view box does not shrink at
            # all, so it never emits, so the title is never re-wrapped, so the view box stays wide.
            # Measured going 1100 px to 420 px: a 655 px plot still holding a 1002 px view box.
            self._plot.installEventFilter(self)
            lay.addWidget(self._plot)
        except Exception:
            _logger.debug("no pyqtgraph; the trend plot is omitted", exc_info=True)
            self._plot = None
            lay.addWidget(QLabel("The plot needs pyqtgraph, which this build does not have. The "
                                 "exported table still carries every number."))
        self._plot_box = box
        return box

    # ---- the axis chooser --------------------------------------------------------------------------
    def refresh_axes(self):
        """Rebuild the axis list from the experiment, keeping the current choice if it survives.

        Called on every reload rather than once at build time, because the time course axes appear
        the moment the operator enters a day, and a chooser that only listed what existed when the
        window opened would not offer them until the window was rebuilt. Signals are blocked so
        rebuilding the list is not read as the operator choosing a different axis.
        """
        combo = self._axis_combo
        current = combo.currentData()
        wanted = current.key if current is not None else None
        axes = available_axes(self._experiment())
        combo.blockSignals(True)
        try:
            combo.clear()
            for axis in axes:
                combo.addItem(axis.label, axis)
                if axis.description:
                    combo.setItemData(combo.count() - 1, axis.description,
                                      Qt.ItemDataRole.ToolTipRole)
            if wanted is not None:
                for i in range(combo.count()):
                    if combo.itemData(i).key == wanted:
                        combo.setCurrentIndex(i)
                        break
        finally:
            combo.blockSignals(False)

    def current_axis(self):
        """The axis the chooser is on, or ``None`` when there is nothing to offer."""
        return self._axis_combo.currentData()

    def _experiment(self):
        if self._get_experiment is None:
            return None
        try:
            return self._get_experiment()
        except Exception:
            _logger.debug("this build has no experiment to read an axis from", exc_info=True)
            return None

    def _gate(self):
        """The threshold and readout the Gate and Counts tab is applying, or ``None``.

        Asked of that panel every time rather than cached, so moving the threshold next door and
        returning here cannot leave a plot standing under a gate that no longer exists.
        """
        if self._get_gate is None:
            return None
        try:
            settings = self._get_gate()
        except Exception:
            _logger.debug("could not read the gate for the trend", exc_info=True)
            return None
        if not settings or settings.get("threshold") is None:
            return None
        return {"threshold": float(settings["threshold"]),
                "quantity": str(settings.get("quantity") or "fl")}

    # ---- data --------------------------------------------------------------------------------------
    def reload(self):
        """Re-read every well's per cell table, then regroup and repaint.

        The read is the whole cost of this tab (one npz per well, up to 24 of them), so it goes
        through ``qt_worker.run_task`` like every other background job in the app. Two guards on the
        way back: a token, so a read the operator has already superseded cannot paint over a newer
        one, and a liveness check, because a mode switch can delete this widget while a read is in
        flight and writing into a deleted widget takes the application down.
        """
        self.refresh_axes()
        self._generation += 1
        token = self._generation
        load = self._load_records

        def _read():
            return list(load(selected_only=False))

        run_task(_read,
                 on_done=lambda records: self._records_arrived(token, records),
                 on_error=lambda exc: self._records_arrived(token, None, error=exc),
                 group=_RECORDS_GROUP, name=_RECORDS_GROUP)

    def _records_arrived(self, token, records, error=None):
        if token != self._generation:
            return                                  # a newer read has already been asked for
        if not self._is_alive():
            return                                  # the panel went away while the read was running
        self._read_failed = error is not None or records is None
        if self._read_failed:
            _logger.warning("could not read the well records for the trend: %r", error)
            records = []
        self._records = list(records)
        self.recompute()

    def _is_alive(self) -> bool:
        """False once Qt has deleted this widget's C++ half underneath the Python object."""
        try:
            self.objectName()
        except RuntimeError:
            return False
        return True

    def recompute(self):
        """Regroup the records already in hand and repaint. Cheap: no disk, no gate arithmetic.

        The three refusals are checked from the DEEPEST missing thing outward, so the sentence the
        operator gets names the cause rather than the next step after it. Telling someone to set a
        threshold on a plate that carries no fluorescence at all would be advice that changes
        nothing when they follow it.
        """
        axis = self.current_axis()
        if axis is None:
            self._draw_nothing(self._no_axis_text())
            return
        if self._read_failed:
            self._draw_nothing(self._read_failed_text())
            return
        if not self._records:
            self._draw_nothing(self._no_records_text())
            return
        gate = self._gate()
        if gate is None:
            # The refusal this panel exists for. See the module docstring: an empty pair of axes is
            # not "no answer", it is the answer zero.
            self._draw_nothing(self._no_gate_text())
            return
        try:
            self._trend = trend_from_records(self._records, self._experiment(), axis,
                                             threshold=gate["threshold"],
                                             quantity=gate["quantity"])
        except Exception:
            _logger.exception("could not group the wells for the trend")
            self._draw_nothing(self._could_not_group_text())
            return
        self._paint(self._trend)

    def trend(self):
        """The grouped result currently on screen, or ``None`` when nothing is plotted."""
        return self._trend

    # ---- painting ----------------------------------------------------------------------------------
    def _draw_nothing(self, text):
        """Empty the plot completely and say why. Nothing partial is left behind.

        The plot is HIDDEN as well as cleared. A cleared plot still draws its axes, and a y axis
        running from 0 to 100 over an empty area is read as a plate where every well is zero.
        """
        self._trend = None
        self._notes = []
        self._clear_plot()
        self._plot_box.setVisible(False)
        self._message.setText(text)
        self._message.setVisible(True)
        self._caption.setText("")
        self._caption.setVisible(False)
        self._export_btn.setEnabled(False)

    def _clear_plot(self):
        self._bars = None
        self._points = None
        self._errors = None
        self._texts = []
        # Emptied by hand, or the tier of the plot just removed would caption the next one.
        self._tier_line = ""
        if self._plot is None:
            return
        self._plot.clear()
        self._plot.setTitle(None)
        self._plot.getAxis("bottom").setTicks(None)

    def _paint(self, trend):
        groups = trend["groups"]
        if not groups:
            self._draw_nothing(self._nothing_grouped_text(trend))
            return
        if all(g[DEFAULT_SUMMARY_KEY] is None for g in groups):
            self._draw_nothing(self._nothing_measured_text(trend))
            return
        self._clear_plot()
        self._message.setVisible(False)
        self._plot_box.setVisible(True)
        self._export_btn.setEnabled(True)
        self._tier_line = _tier_line(trend)
        if self._plot is not None:
            self._draw_bars(groups)
            self._draw_error_bars(groups)
            self._draw_points(groups)
            self._label_axes(trend, groups)
        self._notes = self._caption_notes(trend, groups)
        self._caption.setText(" ".join(self._notes))
        self._caption.setVisible(bool(self._notes))

    def _draw_bars(self, groups):
        """One bar per group that has a measurement. A group with none gets no bar, never a zero."""
        import pyqtgraph as pg
        drawn = [(i, g) for i, g in enumerate(groups) if g[DEFAULT_SUMMARY_KEY] is not None]
        if not drawn:
            return
        self._bars = pg.BarGraphItem(x=[i for i, _g in drawn],
                                     height=[float(g[DEFAULT_SUMMARY_KEY]) for _i, g in drawn],
                                     width=_BAR_WIDTH, brush=_BAR_BRUSH, pen=_BAR_PEN)
        self._bars.setZValue(_Z_BARS)
        self._plot.addItem(self._bars)

    def _draw_error_bars(self, groups):
        """One error bar per group whose spread the model says is defensible, and no others."""
        import numpy as np
        import pyqtgraph as pg
        xs, ys, heights = [], [], []
        for i, group in enumerate(groups):
            if not _spread_drawn(group) or group[DEFAULT_SUMMARY_KEY] is None:
                continue
            xs.append(float(i))
            ys.append(float(group[DEFAULT_SUMMARY_KEY]))
            # Height is the FULL extent of the bar, so one standard deviation each way.
            heights.append(2.0 * float(group["pct_positive_sd_of_wells"]))
        if not xs:
            return
        self._errors = pg.ErrorBarItem(x=np.asarray(xs, dtype=float),
                                       y=np.asarray(ys, dtype=float),
                                       height=np.asarray(heights, dtype=float),
                                       beam=0.12, pen=pg.mkPen(_ERROR_PEN, width=1.4))
        self._errors.setZValue(_Z_ERRORS)
        self._plot.addItem(self._errors)

    def _draw_points(self, groups):
        """Every measured well as a point on its bar, labelled and hoverable."""
        import pyqtgraph as pg
        xs, ys, tips = [], [], []
        for i, group in enumerate(groups):
            plotted = [w for w in group["wells"] if w["pct_positive"] is not None]
            offsets = _offsets(len(plotted))
            for offset, well in zip(offsets, plotted):
                xs.append(i + offset)
                ys.append(float(well["pct_positive"]))
                tips.append(_well_tip(well))
                if len(plotted) <= _MAX_POINT_LABELS:
                    self._add_point_label(str(well["well_id"]), i + offset,
                                          float(well["pct_positive"]))
        if not xs:
            return
        self._points = pg.ScatterPlotItem(x=xs, y=ys, size=9, symbol="o",
                                          brush=pg.mkBrush(_POINT_BRUSH),
                                          pen=pg.mkPen(_POINT_EDGE, width=1),
                                          data=tips, hoverable=True, tip=_point_tip)
        self._points.setZValue(_Z_POINTS)
        self._plot.addItem(self._points)

    def _add_point_label(self, well_id, x, y):
        import pyqtgraph as pg
        text = pg.TextItem(anchor=(0.5, 1.3))
        text.setHtml(f"<span style='color:{_MUTED}; font-size:8pt'>{_escape(well_id)}</span>")
        text.setPos(x, y)
        text.setZValue(_Z_TEXT)
        self._plot.addItem(text)
        self._texts.append(text)

    def tier_text(self) -> str:
        """The tier line the plot is captioned with, or empty. The read-back a test can assert on."""
        return self._tier_line

    def _label_axes(self, trend, groups):
        self._plot.getAxis("bottom").setTicks([[(i, g["label"]) for i, g in enumerate(groups)]])
        self._plot.setLabel("bottom", self._x_label(trend))
        # Two lines of title: the gate that made the numbers, and the tier they were made under.
        # Both are part of the plot's own drawing, so a screenshot of the plot alone keeps them, and
        # both sit ABOVE the data rather than over it. See the module docstring for the measurement
        # that moved the tier out of the view box.
        self._apply_title(self._title_html(trend))
        self._plot.setXRange(-0.7, len(groups) - 0.3, padding=0.02)
        # The baseline is pinned at zero. Only the top follows the data, and it never exceeds 100:
        # this is a percentage of a fixed whole.
        highest = 0.0
        for group in groups:
            mean = group[DEFAULT_SUMMARY_KEY]
            if mean is not None:
                spread = group["pct_positive_sd_of_wells"] if _spread_drawn(group) else 0.0
                highest = max(highest, float(mean) + float(spread or 0.0))
            for well in group["wells"]:
                if well["pct_positive"] is not None:
                    highest = max(highest, float(well["pct_positive"]))
        self._plot.setYRange(0.0, min(100.0, max(10.0, highest * 1.15)), padding=0.0)

    def _apply_title(self, html):
        """Set the plot's title and WRAP it to the plot's own width.

        pyqtgraph's title is a ``LabelItem``, and ``LabelItem.updateMin`` pins its minimum width to
        the width of its text. A title with a tier line on it is wider than a narrow window, and the
        plot's layout then cannot shrink to fit. MEASURED here before this existed: a 942 px plot
        whose view box came out 1097 px, so the right hand bar was drawn off the edge of its own
        widget with nothing on screen to say a condition was missing. That is the same class of
        defect as a truncated input, and worse, because the thing that vanishes is data.

        Giving the text item an explicit width makes Qt wrap it, and the title area grows downward
        instead, which is space the plot can spare.
        """
        self._plot.setTitle(html, color=_INK, size="10pt")
        self._title_width = 0
        try:
            label = self._plot.plotItem.titleLabel
            width = self._wrap_width()
            label.item.setTextWidth(width)
            # ``resizeEvent`` is what re-reads the newly wrapped text's rectangle and hands the
            # plot's layout a title that fits. ``setTitle`` above already ran it once, but at the
            # width the title had BEFORE this call, which is the stale one.
            label.resizeEvent(None)
            self._title_width = width
        except Exception:
            _logger.debug("could not wrap the plot title to the plot", exc_info=True)

    def _wrap_width(self) -> float:
        """How wide the title may be: the plot's width, less the axis and a margin."""
        return float(max(_TITLE_MIN_W, self._plot.width() - _TITLE_INSET))

    def eventFilter(self, watched, event):
        """Re-wrap the title when the plot widget changes width. See :meth:`_build_plot`."""
        from qtpy.QtCore import QEvent
        if watched is self._plot and event.type() == QEvent.Type.Resize:
            self._refit_title()
        return super().eventFilter(watched, event)

    def _refit_title(self):
        """Re-wrap the title after the plot changed width. Driven by the plot widget's own resize.

        Guarded by the width it was last wrapped at, both to skip the height-only resizes and to
        stop the re-wrap from chasing its own layout change round in a circle.
        """
        if self._trend is None or self._plot is None:
            return
        if abs(self._wrap_width() - self._title_width) < _TITLE_REWRAP:
            return
        self._apply_title(self._title_html(self._trend))

    def _gate_line(self, trend) -> str:
        quantity = _QUANTITY_NAME.get(trend["quantity"], str(trend["quantity"]))
        return f"Positive above {float(trend['threshold']):,.1f} on {quantity}"

    def _title_html(self, trend) -> str:
        gate = f"<div>{_escape(self._gate_line(trend))}</div>"
        if not self._tier_line:
            return gate
        comparable = comparable_by_construction(trend.get("comparability"))
        _bg, fg = _TIER_A if comparable else _TIER_B
        return (gate + f"<div style='color:{fg}; font-size:8pt; font-weight:normal'>"
                       f"{_escape(self._tier_line)}</div>")

    def _x_label(self, trend) -> str:
        unit, _seen = self._units_recorded(trend)
        label = trend["axis"].label
        return f"{label} ({unit})" if unit else label

    def _units_recorded(self, trend):
        """``(the one unit these wells record, every unit seen)`` for an axis whose unit is a field.

        ``(None, ())`` when the axis has no separate unit field or there is no experiment to ask.
        ``(None, (...))`` when the plotted wells do not agree, which is the case the caption calls
        out: a bar built from 500 nM and 500 µM is one bar over two conditions.
        """
        key = _UNIT_FIELD.get(trend["axis"].key)
        experiment = self._experiment()
        if key is None or experiment is None:
            return None, ()
        seen = set()
        for group in trend["groups"]:
            for well in group["wells"]:
                try:
                    value, _source = experiment.resolve_field(str(well["well_id"]), key)
                except Exception:
                    _logger.debug("could not read %s for %s", key, well["well_id"], exc_info=True)
                    continue
                text = str(value).strip() if value is not None else ""
                if text:
                    seen.add(text)

        units = tuple(sorted(seen))
        return (units[0] if len(units) == 1 else None), units

    # ---- the caption -------------------------------------------------------------------------------
    def _caption_notes(self, trend, groups) -> list:
        """Everything a reader needs that the plot itself cannot show. One short sentence each.

        The comparability verdict leads, in FULL. The plot's title carries its first sentence so a
        carried figure keeps the tier; the rest of it, including the flat-field caveat, is only ever
        here and in the export, so this is the surface that must not abbreviate it.
        """
        notes = []
        verdict = _verdict_text(trend)
        if verdict:
            notes.append(verdict)
        if any(int(g["n_wells_measured"]) > 1 for g in groups):
            notes.append(_MEAN_OF_WELLS_NOTE)
        if trend["axis"].is_numeric and len(groups) > 1:
            notes.append("Bars are ordered by value and spaced evenly, so the spacing between them "
                         "is not the scale.")
        _unit, units = self._units_recorded(trend)
        if len(units) > 1:
            notes.append(f"These wells record more than one unit for this field: "
                         f"{', '.join(units)}. The bars mix them.")
        if any(g["pct_positive_sd_of_wells"] is not None and not _spread_drawn(g) for g in groups):
            notes.append(f"A group of fewer than {MIN_WELLS_FOR_SPREAD} wells gets no error bar. "
                         f"Its wells are drawn as points instead.")
        crowded = [g["label"] for g in groups
                   if len([w for w in g["wells"] if w["pct_positive"] is not None])
                   > _MAX_POINT_LABELS]
        if crowded:
            notes.append(f"Points are not labelled in {', '.join(crowded)}, which would overlap. "
                         f"Hover a point to name its well.")
        empty = [g["label"] for g in groups if g[DEFAULT_SUMMARY_KEY] is None]
        if empty:
            notes.append(f"Nothing was measured in {', '.join(empty)}, so no bar is drawn there.")
        thin = [f"{g['label']} ({_count(g['n_wells_unmeasured'])} of {_count(g['n_wells'])})"
                for g in groups if g["n_wells_unmeasured"] and g[DEFAULT_SUMMARY_KEY] is not None]
        if thin:
            notes.append(f"Wells with no reading are not behind these bars: {', '.join(thin)}.")
        if trend["labels_that_differ_only_by_case"]:
            spellings = "; ".join(", ".join(pair)
                                  for pair in trend["labels_that_differ_only_by_case"])
            notes.append(f"These spellings differ only in case and were not merged: {spellings}. "
                         f"Fix the entry in Parameters to put them in one bar.")
        notes += self._left_off_notes(trend)
        return notes

    @staticmethod
    def _left_off_notes(trend) -> list:
        """The wells the chosen field says nothing about, named and grouped by the reason.

        Named rather than counted: "3 wells were left off" tells the operator there is a problem and
        not where it is, and these are wells they can go and fill in.
        """
        by_reason = {}
        for well in trend["wells_without_x"]:
            by_reason.setdefault(str(well.get("reason") or ""), []).append(str(well["well_id"]))
        return [f"Left off the axis: {', '.join(wells)}. {reason}"
                for reason, wells in sorted(by_reason.items())]

    # ---- what to say when nothing is drawn ---------------------------------------------------------
    @staticmethod
    def _no_axis_text() -> str:
        """Said when the chooser is empty, which takes an empty field catalog. Kept because the
        alternative is a bar chart built against ``None``."""
        return "There is no field to plot against, so nothing can be grouped."

    @staticmethod
    def _no_gate_text() -> str:
        return ("No threshold is set, so there is no percent positive to plot. Set one in Gate and "
                "Counts, then come back. A plot drawn with no threshold would show every well at "
                "zero, which is a measurement nobody made.")

    @staticmethod
    def _no_records_text() -> str:
        return ("No well in this experiment carries per-cell fluorescence yet. Compute readouts in "
                "Targeting Setup, then save the well.")

    @staticmethod
    def _read_failed_text() -> str:
        """Said instead of the empty-plate sentence when the read itself threw. See ``_read_failed``."""
        return ("The wells' records could not be read, so nothing can be plotted. Re-open the "
                "experiment to rebuild them.")

    @staticmethod
    def _could_not_group_text() -> str:
        return ("These wells could not be grouped on the chosen field. Choose another field, or "
                "check the values recorded for it in Parameters.")

    @staticmethod
    def _nothing_grouped_text(trend) -> str:
        label = trend["axis"].label
        return (f"No well records a value for {label}, so there is nothing to group. Fill it in for "
                f"the wells in Parameters, or choose another field.")

    @staticmethod
    def _nothing_measured_text(trend) -> str:
        label = trend["axis"].label
        return (f"These wells are grouped by {label}, but not one of them has a cell with a "
                f"fluorescence reading. There is no percentage to plot. Compute readouts in "
                f"Targeting Setup, then save the wells.")

    # ---- export ------------------------------------------------------------------------------------
    def _on_export(self):
        if not self._trend or not self._trend["groups"]:
            return
        path, _filter = QFileDialog.getSaveFileName(self, "Export Trend", "trend.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            self.write_csv(path, self._trend, notes=self._notes)
        except OSError:
            _logger.exception("could not write %s", path)
            return
        _logger.info("wrote %s", path)

    @staticmethod
    def write_csv(path, trend, notes=()):
        """Write one row per well, with the gate and the verdict recorded IN the file.

        A plot without its gate recorded is not reproducible, so the threshold, the readout and the
        x field are the first lines of the file, and the comparability verdict is right behind them.
        The caption the panel was showing is written out too, because everything in it is a caveat
        on a number in the table below it.

        Every well is here, including the ones the x field says nothing about: they carry no group
        and their reason is in the last column. A file that quietly held fewer wells than the plate
        would make the denominator of a hand-checked figure wrong.
        """
        import csv
        verdict = trend.get("comparability") or {}
        quantity = _QUANTITY_NAME.get(trend.get("quantity"), str(trend.get("quantity")))
        with open(path, "w", newline="", encoding="utf-8") as fh:
            out = csv.writer(fh)
            out.writerow([f"# threshold: above {trend['threshold']}"])
            out.writerow([f"# quantity: {trend['quantity']} ({quantity})"])
            out.writerow([f"# x axis: {trend['axis'].label}"])
            # The same expression the title's tier reads: a file saying "comparable: True" beside a
            # stain caveat would be read before the caveat is.
            out.writerow([f"# comparable: {comparable_by_construction(verdict)}"])
            said = _verdict_text(trend)
            if said:
                out.writerow([f"# {said}"])
            # The caption LEADS with that same verdict, so writing the notes straight through would
            # print it twice. Skipped by value rather than by position: the caption's order is the
            # panel's business and an index into it would break the moment a note moved.
            for note in notes:
                if note != said:
                    out.writerow([f"# {note}"])
            out.writerow(["# Group % Positive Mean of Wells averages the wells' own percentages, "
                          "each well counting once. It is the height of the bar."])
            out.writerow(["# Group % Positive Pooled adds the cells up first, so a large well "
                          "dominates. The two differ whenever the wells differ in size."])
            out.writerow([f"# Standard Deviation Across Wells is reported from two wells but is "
                          f"only drawn from {MIN_WELLS_FOR_SPREAD}. Spread Drawn says which."])
            out.writerow(["# Omitted = cells excluded by the operator in Targeting Setup, left out "
                          "of every other count in the row; NOT cells that failed the gate"])
            out.writerow(["# A row with no group is a well left off the axis. The last column says "
                          "why, and its counts are still here."])
            out.writerow(list(_CSV_COLUMNS))
            for row in trend_rows(trend):
                out.writerow([_TREND_VALUE[name](row) for name in _TREND_COLUMNS]
                             + [_GATE_CSV_VALUE[name](row["well"]) for name in _GATE_COLUMNS]
                             + [row["reason"]])
        return path


def build_trends_panel(*, load_records, get_experiment=None, get_gate=None,
                       parent=None) -> TrendsPanel:
    """Factory kept beside the class so the app imports one name, as the gate panel does."""
    return TrendsPanel(load_records=load_records, get_experiment=get_experiment,
                       get_gate=get_gate, parent=parent)
