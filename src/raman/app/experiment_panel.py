"""experiment_panel.py — the Experiment tab: the experiment's well plate + a FUNCTIONAL parameter editor.

A two-pane instrument (plate-architecture design §4–§7): the LEFT pane is the plate, drawn on the
experiment's own grid (4 x 6 unless Layout … Change set another, up to 8 x 12 — 2026-10-21) (click to
select, double-click to open), a "Color wells by" selector that paints the plate by any recorded variable,
a status/variable legend, the acquired-count progress, and the Open-in-Targeting action. The RIGHT pane is
a scrollable, typed **parameter editor** — every field in the design's field catalog (§4.2), grouped into
sections, entered through the right input type (categorical combo / number+unit / text), with a **cascade
scope** selector (plate default vs. this well) and a per-field **source badge** (plate / well / unset) so
the CSS-like most-specific-wins resolution is visible. Editing writes straight into the in-memory
``Experiment`` container (``set_field``) and fires an optional ``on_dirty`` callback so the app can persist.

This is app-layer but deliberately **Qt-only** — no napari, no ``session_io``, no window objects — so it is
constructible **headless with FAKE injected deps**: a ``get_experiment`` callable (read the container fresh
on every refresh), an ``on_open_well`` callback (the plate "Open" action), a status/among-values colour
palette, and an optional ``on_dirty`` callback. It follows the class-wrap convention: keyword-only deps on
``self``, ``self.root = None`` set first, the tree assembled in ``_build`` which ends by setting ``self.root``.

Load-bearing class names: the a11y GUI-tree golden keys on the widget class ``__name__`` — keep
``_ExperimentPanel`` and ``_PlateWidget`` exactly. The plate colours each well by its **status** by default
(empty / configured / acquired) through a purpose-built status palette; "Color wells by" swaps that for a
categorical variable's own hue map. ``color_for`` reflects whatever colouring is active.
"""
from __future__ import annotations

import os

from qtpy.QtCore import QPoint, QPointF, QRectF, Qt
from qtpy.QtGui import QColor, QDoubleValidator, QIntValidator, QPainter, QPainterPath, QPen
from qtpy.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from raman.app.figure_board_panel import build_figure_board_panel
from raman.app.gate_panel import build_gate_panel
from raman.app.trends_panel import build_trends_panel
from raman.core.app_logging import get_logger as _get_logger
from raman.session.experiment import LayoutRefused, change_layout, plate_well_ids, well_status
from raman.session.plate_layout import DEFAULT_LAYOUT, MAX_COLS, MAX_ROWS, PlateLayout
from raman.session.timeline import (
    EVENT_KIND_LABELS,
    EVENT_KINDS,
    SCOPE_PLATE,
    SCOPE_WELLS,
    TIME_HELP,
    WHEN_HELP,
    DateFormatError,
    Timeline,
    event_kind_label,
    format_time,
    format_when,
    operator_when_text,
)

_logger = _get_logger("experiment")

# Purpose-built STATUS palette (do NOT reuse the injected cluster palette for status meaning): the three
# statuses well_status() derives get their own legend'd colours. empty -> a low-saturation light grey
# that reads as a hollow/unfilled well; configured -> amber; acquired -> green.
_STATUS_COLORS = {
    "empty": (216, 216, 212, 255),        # light, low-saturation grey — the "hollow" look
    "configured": (240, 173, 45, 255),    # amber
    # 'imaged' — has bright field (and usually fluorescence) but no spectra yet. This is where a well
    # sits for the whole interval between setup and measurement, so it needs to be readable at a
    # glance. Blue: well separated from the amber/green pair under common colour-vision deficiencies,
    # which those two are not from each other.
    "imaged": (62, 129, 194, 255),
    "acquired": (46, 170, 100, 255),      # green
}
_STATUS_FALLBACK = (150, 150, 150, 255)
#: Legend labels, spelled out. "Raman Acquired" rather than "Acquired": on a plate that also carries
#: fluorescence and brightfield, "acquired" alone does not say acquired WHAT.
_STATUS_LEGEND = (("empty", "Empty"), ("configured", "Configured"),
                  ("imaged", "Imaged"), ("acquired", "Raman Acquired"))
#: A well whose color-by value is missing renders neutral grey — so "missing" never reads as "low".
_MISSING_COLOR = (214, 214, 218, 255)
#: Save-state text colours. Green states a completed write; amber states that entries are NOT on disk.
#: Distinct in wording AND colour — a failure that merely reads differently is too easy to skim past.
_SAVED_FG = "#237A54"
_UNSAVED_FG = "#6B5A1E"
_UNSAVED_BG = "#FBF3DD"

# ---- the Compare Wells tab's reads -----------------------------------------------------------
#: ``qt_worker`` group for the comparison read, so a superseded read is cancelled and its result
#: suppressed rather than painted over the newer one. The ``run_task`` call-site passes THIS constant:
#: ``test_well_swap``'s scanner used to read ``group=`` as a static literal, which is why the call-site
#: once spelled the string out, but it now resolves module-level string constants
#: (``test_a_constant_named_group_is_scanned_out_of_a_real_file``), so the duplicate literal is no
#: longer load-bearing. ``test_the_comparison_worker_names_the_group_the_swap_scan_reads`` pins the two.
_COMPARE_GROUP = "well-comparison"

# ---- the plate's armed tool ---------------------------------------------------------------------
#: What the breadcrumb says while a tool is armed, keyed by the tool the plate is in. A table rather
#: than a chain of ``if``s because the line has to be restated from TWO places — the paint buttons'
#: own handler and the well picker's, which un-checks those buttons without emitting their signal —
#: and a second copy of the wording is how the two drifted in the first place. A tool with no entry
#: here (``'select'``) hands the line back to the selection instead of keeping the last tool's.
_TOOL_BREADCRUMB = {
    "paint": "Drag across wells to copy the first well's parameters onto empty ones.",
    "erase": "Drag across wells to clear their parameters. Images and measurements are kept.",
    "compare": "Click wells on the plate to choose them for the comparison. Click a chosen well "
               "again to take it out.",
}

# ---- the Time Course tab -----------------------------------------------------------------------
#: What the event scope selector offers, and what each choice hands the model. "Selected Wells" reads
#: the plate's OWN selection rather than a second well picker: choosing which wells an event touched
#: is the same gesture as choosing which wells to edit, and the plate is already on screen beside it.
_TIMELINE_SCOPES = (("All Wells", SCOPE_PLATE), ("Selected Wells", SCOPE_WELLS))
#: How many wells the per-well line spells out before it starts counting instead.
_TIMELINE_WELL_LINES = 4


def _read_comparison_records(pairs, task=None):
    """Read each selected well's view record ONCE: ``([(well_id, record)], [unreadable path])``.

    Runs on a worker thread (``qt_worker.run_task``), so it touches no Qt and no panel state — only
    the ``(well_id, path)`` pairs snapshotted when the refresh was requested. A record that cannot be
    read is reported rather than raised: one damaged well must not take the other wells' comparison
    down with it.

    Returns ``None`` when the task was superseded mid-read — the operator has already selected
    something else, and the remaining records are work nobody is waiting for.
    """
    from raman.session.well_view import read_view_record
    records, unreadable = [], []
    for well_id, path in pairs:
        if task is not None and task.cancelled:
            return None
        try:
            records.append((well_id, read_view_record(path)))
        except Exception:
            _logger.debug("could not read the view record for %s", well_id, exc_info=True)
            unreadable.append(str(path))
    return records, unreadable

# ---- the typed field catalog (plate-architecture design §4.2) --------------------------------------
# (key, label, kind, options-or-unit). kinds: 'categorical' (an editable combo of suggestions),
# 'text', 'int', 'float' (options = a unit string). Keys are the metadata dict keys stored on the
# container; labels follow the project style (spelled out, first letter capitalised).
FIELD_SECTIONS = (
    ("Identity", (
        ("cell_type", "Cell Type", "categorical", ("Huh7", "pHDF")),
        ("passage", "Passage Number", "int", None),
    )),
    ("Culture", (
        ("media", "Culture Media", "categorical", ("DMEM", "RPMI-1640", "MEM", "DMEM/F-12")),
        ("media_volume", "Media Volume", "float", "mL"),
        ("seeding_density", "Live Cells Seeded Per Well", "int", None),
        ("confluency", "Confluency At Acquisition", "float", "%"),
    )),
    ("Treatment", (
        ("treatment_role", "Treatment Role", "categorical",
         ("Treatment", "Positive control", "Negative control", "Technical control")),
        ("treatment_agent", "Treatment Agent", "categorical", ("Doxorubicin", "Staurosporine", "DMSO")),
        ("concentration", "Concentration", "float", None),
        ("concentration_unit", "Concentration Unit", "categorical", ("nM", "µM", "µg/mL", "%")),
        ("treatment_volume", "Treatment Volume", "float", "mL"),
        ("treatment_duration", "Treatment Duration", "float", "h"),
    )),
    ("Fixation and Stain", (
        ("fixation", "Fixation", "categorical", ("Unfixed", "2% PFA", "4% PFA")),
        # Stain is the platform's PRIMARY label variable, so it must group (categorical), not free text —
        # 'Fixable Blue' vs 'fixable blue' must collapse and it must be selectable in Color-wells-by.
        # "SA-B-Gal" is spelled ASCII, not "SA-β-Gal", deliberately: wells already carry that exact
        # string, and a Greek beta here would silently split one stain into two groups.
        ("stain", "Stain", "categorical",
         ("SA-B-Gal", "Fixable Blue", "Live/Dead", "DAPI", "None")),
    )),
    ("Wash", (
        ("wash_buffer", "Wash Buffer", "categorical", ("Water", "PBS", "Ammonium formate")),
        ("wash_count", "Number Of Washes", "int", None),
        ("wash_volume", "Wash Volume", "float", "mL"),
    )),
)
#: Flat (key -> (label, kind, opts)) for quick lookup, and the categorical keys (color-by candidates).
_FIELD_BY_KEY = {k: (label, kind, opts) for _sec, rows in FIELD_SECTIONS for (k, label, kind, opts) in rows}
_CATEGORICAL_KEYS = [k for k, (_l, kind, _o) in _FIELD_BY_KEY.items() if kind == "categorical"]
_NUMERIC_KEYS = [k for k, (_l, kind, _o) in _FIELD_BY_KEY.items() if kind in ("int", "float")]
#: Colour-by variable answering "does this well carry per-cell fluorescence yet?" — the question that
#: decides whether a well can join a cross-well gate. Deliberately NOT a fifth rung on the status
#: ladder: that ladder is acquisition PROGRESS, and the two are independent (an acquired well may have
#: no readouts; a well with readouts may never have been measured on the Raman).
_FL_MEASURED_KEY = "__fl_measured"
_FL_MEASURED_COLORS = {
    "measured":  (44, 160, 44, 255),      # green — ready to gate
    "none":      (214, 39, 40, 255),      # red — has cells, no readings
    "no cells":  (200, 200, 206, 255),    # grey — nothing segmented, so nothing to measure
    "no record": (225, 225, 230, 255),    # lighter grey — never saved
}
_FL_MEASURED_LEGEND = (("measured", "Fluorescence measured"),
                       ("none", "Cells, no readings"),
                       ("no cells", "No cells"),
                       ("no record", "Not saved"))

# Cells/cm² is no longer "seeded ÷ the 24-well growth area of 1.9 cm²" (design §4.2): since 2026-10-22 it
# is the cells kept in the well's MEASURED circle ÷ that circle's area (raman.session.well_area).

#: Editor widths, as a (minimum, maximum) band. The longest real value is a media or buffer name
#: ("Ammonium formate", "Complete DMEM"); numbers get less, because a wide box for "6" reads as an
#: invitation to type a sentence.
#:
#: The MINIMUM is load-bearing, not cosmetic. An editable QComboBox left to its own size hint is
#: narrower than its current text, and a QLineEdit that overflows scrolls to the END — so "pHDF"
#: rendered as "-lDF" and "Complete DMEM" as ":te DMEM". Truncation that eats the START of a value is
#: worse than a field that is merely too wide: it misreads as a different value entirely.
_FIELD_MIN_W, _FIELD_W = 170, 190
_NUM_FIELD_MIN_W, _NUM_FIELD_W = 110, 130
#: The unit selector that shares a line with its quantity.
_UNIT_FIELD_W = 78

def _brush_icon(size=18):
    """A simple black-and-white paint brush, drawn rather than shipped.

    No asset file: the repository tracks source, not binaries, and a two-colour glyph at one size is
    a few lines of QPainter. Black on transparent so it reads on the light panel and in a pressed
    button alike.
    """
    from qtpy.QtGui import QIcon, QPainter, QPen, QPixmap, QPolygonF
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    q = QPainter(pm)
    q.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    q.setPen(QPen(Qt.GlobalColor.black, 1.4))
    q.setBrush(Qt.GlobalColor.black)
    q.drawLine(int(size * 0.62), int(size * 0.18), int(size * 0.86), int(size * 0.42))  # handle
    q.drawPolygon(QPolygonF([QPointF(size * 0.20, size * 0.80), QPointF(size * 0.34, size * 0.46),
                             QPointF(size * 0.60, size * 0.72), QPointF(size * 0.30, size * 0.86)]))
    q.end()
    return QIcon(pm)


def _eraser_icon(size=18):
    """A simple black-and-white eraser — an outlined block, deliberately hollow so it never reads as
    the solid brush at a glance."""
    from qtpy.QtGui import QIcon, QPainter, QPen, QPixmap, QPolygonF
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    q = QPainter(pm)
    q.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    q.setPen(QPen(Qt.GlobalColor.black, 1.4))
    q.setBrush(Qt.GlobalColor.white)
    q.drawPolygon(QPolygonF([QPointF(size * 0.16, size * 0.70), QPointF(size * 0.52, size * 0.22),
                             QPointF(size * 0.84, size * 0.46), QPointF(size * 0.48, size * 0.86)]))
    q.drawLine(int(size * 0.36), int(size * 0.80), int(size * 0.70), int(size * 0.36))
    q.end()
    return QIcon(pm)


#: Units spelled out for the colour legend. A legend reading "1.5 / 24 / 500" says nothing about what
#: is being compared, and the abbreviations that fit beside an input box ("h", "mL") are not what a
#: key beneath a plate should say. The INPUT rows keep the short forms — there the label names the
#: quantity, so the unit only has to disambiguate.
#: Only units whose ABBREVIATION is genuinely opaque get spelled out. Concentration units do not:
#: "nM" is how the operator writes it, reads it and publishes it, and expanding it to "nanomolar"
#: made the legend longer without making it clearer. Deliberately NOT a general expansion table —
#: mapping a unit to a word is where a 1000x mislabel would come from (micromolar is µM, not mM).
_UNIT_WORDS = {"mL": "milliliters", "%": "percent", "h": "hours"}

#: Fields whose UNIT is a separate field but belongs on the same line — a concentration and its unit
#: are one quantity, not two properties of the well.
_INLINE_UNIT = {"concentration": "concentration_unit"}
#: Ceiling for one column of the sectioned form. Without it the sections stretch to whatever the
#: window is, which on a wide monitor left the labels marooned from their inputs.
_FORM_MAX_W = 560
#: Gap between flowed columns.
_COL_GAP = 14
#: Floor for one column's width — narrower than this and a labelled field stops being readable. Also
#: the guard against a not-yet-laid-out section reporting sizeHint().width() == -1, which unclamped
#: would give every section its own cramped column.
_COL_MIN_W = 300


class _SectionFlow(QWidget):
    """Lay the parameter sections out in as many columns as the width allows.

    MEASURED on the operator's own 2000x1250 window: the form panel was 1532 px wide, its sections
    were 457 px wide, and the content was 1108 px TALL and scrolling. Roughly 70% of the panel was
    empty while the operator scrolled past the bottom of a window that had room to spare — the
    layout was a narrow tall column inside a wide short space.

    Columns are chosen from the ACTUAL width rather than a breakpoint guess, so the same code fits a
    laptop (one column, exactly as before) and a wide desktop (three). Sections keep their reading
    order; each is placed in whichever column is currently shortest, so the columns end up level
    instead of one running far past the others.
    """

    def __init__(self, sections, parent=None):
        super().__init__(parent)
        self._sections = list(sections)
        self._cols = 0
        self._hbox = QHBoxLayout(self)
        self._hbox.setContentsMargins(0, 0, 0, 0)
        self._hbox.setSpacing(_COL_GAP)
        # Without this the LAYOUT imposes its own minimum on the widget — measured at 1454 px once
        # two columns exist — and `minimumSizeHint` below is only a hint, so it loses. The widget
        # then cannot be squeezed narrow enough to trigger the reflow back to one column, and a
        # narrowed window gets a horizontal scrollbar instead. The reflow must work both ways.
        self._hbox.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        for s in self._sections:
            s.setMaximumWidth(_FORM_MAX_W)
        self._relayout(1)

    def _fits(self, width):
        """How many columns of a section fit in ``width``.

        The column width is clamped into ``[_COL_MIN_W, _FORM_MAX_W]``. A widget that has not been
        laid out yet reports ``sizeHint().width() == -1``; unclamped, that divisor gives every
        section its own column, each far too narrow to read a labelled field in. The section count
        caps the absurd case on its own, so the floor is what keeps the columns WIDE ENOUGH.
        """
        widest = max((s.sizeHint().width() for s in self._sections), default=_FORM_MAX_W)
        one = min(_FORM_MAX_W, max(_COL_MIN_W, widest))
        return max(1, min(len(self._sections), (int(width) + _COL_GAP) // (one + _COL_GAP)))

    def _relayout(self, ncols):
        """Repack into ``ncols`` independent columns.

        Independent columns, NOT a grid. A grid gives every cell in a row the height of the tallest
        section in that row, so a short section beside a tall one grows a void underneath it — the
        same awkward spacing this layout exists to remove, reintroduced one level up. Each column
        here stacks its own sections tightly and ends in its own stretch.
        """
        if ncols == self._cols:
            return
        self._cols = ncols
        while self._hbox.count():                    # tear down, keeping the sections alive
            item = self._hbox.takeAt(0)
            sub = item.layout()
            if sub is None:
                continue
            while sub.count():
                inner = sub.takeAt(0)
                w = inner.widget()
                if w is not None:
                    w.setParent(self)
            sub.deleteLater()
        columns = []
        for _ in range(ncols):
            cv = QVBoxLayout()
            cv.setContentsMargins(0, 0, 0, 0)
            cv.setSpacing(10)
            self._hbox.addLayout(cv)
            columns.append([cv, 0])
        for s in self._sections:
            col = min(columns, key=lambda c: c[1])   # shortest column so far, so they end up level
            col[0].addWidget(s)
            col[1] += s.sizeHint().height() + 10
        for cv, _h in columns:
            cv.addStretch(1)
        # Trailing slack, so the form stays left-aligned rather than smeared across the width.
        self._hbox.addStretch(1)

    def minimumSizeHint(self):                       # noqa: N802 (Qt naming)
        """One column's width, whatever the current column count.

        Without this the widget cannot be squeezed back down: a two-column layout reports a minimum
        of two columns, so narrowing the window would leave a HORIZONTAL SCROLLBAR rather than
        reflowing to one — the reflow would be one-way, which is worse than not having it. Reporting
        a single column's minimum lets the squeeze happen, and the squeeze is what triggers the
        reflow.
        """
        from qtpy.QtCore import QSize
        widest = max((s.minimumSizeHint().width() for s in self._sections), default=_COL_MIN_W)
        w = min(_FORM_MAX_W, max(_COL_MIN_W, widest))
        return QSize(w, super().minimumSizeHint().height())

    def resizeEvent(self, event):                    # noqa: N802 (Qt naming)
        super().resizeEvent(event)
        self._relayout(self._fits(self.width()))

# ---- light-theme tokens (the app hardcodes light everywhere) ---------------------------------------
_ACCENT = "#2C6E8F"
_INK = "#1F2933"
_MUTED = "#6E6E74"
_HAIRLINE = "#E5E5E9"
# Source-badge palettes (bg, fg, border), deliberately DISTINCT hues so well vs plate never blur: a
# well override is teal, an inherited plate default is amber, a plate-scope "set" is amber too.
_BADGE_WELL = ("#E4F2EC", "#237A54", "#BFE0CB")     # teal-green — this well's own override
_BADGE_PLATE = ("#FBF1DC", "#9A7420", "#EBD9A6")    # amber — inherited from the plate default
_PRIMARY_BTN_QSS = (
    "QPushButton { background-color: #2f7d4f; color: white; font-weight: bold;"
    " border: none; border-radius: 4px; padding: 6px 14px; }"
    "QPushButton:hover { background-color: #35915b; }"
)
# Sentinel returned by _read_widget when a numeric field holds a non-empty but unparseable value — the
# edit is IGNORED (the prior stored value is kept) rather than silently cleared. Guards the locale
# decimal-comma / Unicode-minus data-loss class (cf. the _lm_num stage-coordinate hazard).
_KEEP = object()
_ROOT_QSS = f"""
#exp_root {{ font-family: 'Segoe UI', 'Segoe UI Symbol', sans-serif; }}
QGroupBox {{ background: #FFFFFF; border: 1px solid {_HAIRLINE}; border-radius: 6px;
             margin-top: 12px; padding: 8px 12px 10px 12px; font-size: 13px; font-weight: 600;
             color: {_INK}; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 10px; padding: 0 4px; }}
QLabel {{ color: #333333; font-size: 12px; }}
/* The plate name is an INPUT, not a heading. It carried 16px bold, which made it 32 px tall beside
   24 px inputs and read as a title the operator could not edit. It now matches every other field. */
QLineEdit, QComboBox {{ font-size: 12px; padding: 3px 6px; background: #FFFFFF;
                        border: 1px solid #C9C9CF; border-radius: 4px; color: #333333; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {_ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled {{ background: #F4F4F6; color: #A6A6AC; }}
"""


def _status_color(status):
    """RGBA tuple for a well STATUS from the purpose-built status palette (empty/configured/acquired)."""
    return _STATUS_COLORS.get(status, _STATUS_FALLBACK)


def _default_probe_shape(path):
    """Read an image's shape from its header (no decode). Module-level so the panel's default dep is
    a plain function, injectable in tests without touching the filesystem."""
    from raman.imaging.image_probe import image_shape
    return image_shape(path)


def _pretty(key: str) -> str:
    """A raw metadata key -> a spelled-out, capitalized label ('cell_type' -> 'Cell type'). Uses the
    field catalog's label when the key is known so the inspector + editor agree."""
    known = _FIELD_BY_KEY.get(key)
    if known is not None:
        return known[0]
    # Title Case, not capitalize(): the latter lowercases every word after the first, so an unknown
    # key rendered "Treatment agent" beside the catalog's "Treatment Agent" in the same dropdown.
    return str(key).replace("_", " ").strip().title() or str(key)


class _PlateWidget(QWidget):
    """A custom-painted microplate on the experiment's own grid (``layout``: 4 x 6, A1..D6, unless the
    experiment says otherwise — 2026-10-22), drawn to *read as a real plate*.

    A plain ``QWidget`` with a ``paintEvent``: a rounded off-white body with a chamfered A1 corner, muted
    row/column labels, and a grid of recessed wells whose base is filled by the ACTIVE colouring. The
    colouring is a callable ``color_of(well_id) -> rgba`` — by default the well STATUS (empty/configured/
    acquired), swappable via ``set_color_of`` so the panel can paint by any recorded variable. ``color_for``
    reads whatever is active. Selection gets a high-contrast dark ring; hover gets a subtle blue ring.
    Hit-testing maps a click to the well circle that contains it; single-click selects, double-click opens.

    FOUR tool modes, not three. ``select`` / ``paint`` / ``erase`` are the originals; ``compare`` is the
    mode the Compare Wells tab arms with its "Choose Wells" button, where a click TOGGLES a well in a
    comparison set that is kept separate from the ordinary selection. Separate because they answer
    different questions: the ordinary selection is what a parameter edit applies to, and a comparison
    is a set of wells to look at. Making one serve both is what forced the operator onto Ctrl-click.
    """

    _BODY_FILL = QColor(236, 236, 234)
    _BODY_BORDER = QColor(178, 178, 174)
    _BODY_BEVEL = QColor(255, 255, 255, 160)
    _LABEL_COLOR = QColor(120, 120, 120)
    _WELL_RIM = QColor(150, 150, 147)
    _WELL_INNER_SHADOW = QColor(0, 0, 0, 55)
    _WELL_ID_COLOR = QColor(45, 45, 50)
    _SELECT_RING = QColor(22, 22, 27)
    _HOVER_RING = QColor(90, 160, 224)
    #: The comparison set's ring. A violet that is nowhere else on this plate — the status palette is
    #: grey/amber/blue/green and the selection ring is near-black — so "chosen to compare" cannot be
    #: read as "selected" or as a status. Drawn OUTSIDE the selection ring so a well can be both.
    _COMPARE_RING = QColor(124, 58, 168)
    _COMPARE_RING_INNER = QColor(255, 255, 255, 210)

    #: The body's width ÷ height comes from the grid, columns ÷ rows (3:2 for the 24-well plate, exactly
    #: as it always was), held between these so a 6 x 3 plate is not a tall strip nor a 1 x 12 a ribbon.
    _ASPECT_RANGE = (1.0, 2.0)
    #: Blank border between the widget's edge and the plate body, in px. Named because the panel
    #: aligns the tool bar's first button to it — the plate DIAGRAM's top edge, not the widget's.
    _MARGIN = 6.0
    #: Below this well radius (px) the well's name is not drawn inside it: at the 5.5 pt floor "A10"
    #: stops being readable, and the row and column labels still name every well.
    _MIN_LABEL_RADIUS = 11.0

    def __init__(self, *, well_ids, status_of, cluster_palette, on_select, on_open=None,
                 on_paint=None, on_paint_end=None, on_compare_pick=None, layout=None, parent=None):
        super().__init__(parent)
        self._grid = layout or DEFAULT_LAYOUT
        lo, hi = self._ASPECT_RANGE
        self._aspect = min(max(self._grid.cols / self._grid.rows, lo), hi)
        self.well_ids = [w for w in well_ids if self._grid.contains(w)]
        self._status_of = status_of
        self._palette = list(cluster_palette or [])
        self._on_select = on_select
        self._on_open = on_open
        #: ``on_paint(well_id, is_first)`` while a paint/erase stroke crosses a well. ``is_first``
        #: marks the well the stroke STARTED on — for the brush that is the source whose values are
        #: being copied, not a destination.
        self._on_paint = on_paint
        #: ``on_paint_end()`` once, when a paint or erase stroke is released. Separate from
        #: ``on_paint`` because the two are for different kinds of work: ``on_paint`` writes one
        #: well and has to run per well, while anything that has to look at the WHOLE plate again
        #: would be run once per well crossed if it hung off that. Measured: redrawing the Figure
        #: Board is 52 ms over 24 panels, so a six well drag would have spent a third of a second
        #: redrawing pictures nobody had finished changing.
        self._on_paint_end = on_paint_end
        #: ``on_compare_pick(chosen_ids)`` after a click in ``compare`` mode changed the set.
        self._on_compare_pick = on_compare_pick
        self._tool = "select"
        self._stroke = None              # the set of wells this drag has already visited
        self._selected = None            # the PRIMARY (last-clicked) well — drives the editor context
        self._selected_wells = []        # the full selection SET (multi-select); primary is included
        #: Where a Shift range starts. Held separately from ``_selected``, which every Shift-click
        #: moves — that is why the old Shift-click could only ever GROW the selection.
        self._anchor = None
        self._compare_wells = []         # the comparison set — independent of the selection above
        self._hovered = None
        # The active colouring: by default the well status. Swapped by set_color_of() for color-by-field.
        self._color_of = lambda wid: _status_color(self._status_of(wid))

        self.setMouseTracking(True)
        # Bigger than the first cut (was 360-540): the plate is the primary object on the left pane.
        # (380 x 253 to 860 x 573 for the 24-well plate's 3:2.)
        self.setMinimumSize(380, int(380 / self._aspect))
        self.setMaximumSize(860, int(860 / self._aspect))
        # heightForWidth, so the widget is EXACTLY the plate it draws. It used to carry a 310 px
        # minimum height while the drawn body needed 264 at the pane's real width, which left 29 px
        # of blank widget above and below the diagram — the gap that pushed the legend away from the
        # plate and the tool bar above its top edge. Measured before/after: 29 px -> 6 px.
        pol = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        pol.setHeightForWidth(True)
        self.setSizePolicy(pol)

        self._rc = {wid: self._grid.position(wid) for wid in self.well_ids}

    # --- colouring ----------------------------------------------------------
    def set_color_of(self, fn):
        """Install the active colouring callable ``well_id -> rgba``. Pass None to restore the default
        status colouring. Triggers a repaint."""
        self._color_of = fn if fn is not None else (lambda wid: _status_color(self._status_of(wid)))
        self.update()

    def color_for(self, well_id):
        """The RGBA a well is painted with under the ACTIVE colouring (status by default; a variable's
        hue when color-by is set). A small read-only surface for tests/diagnostics."""
        return self._color_of(well_id)

    # --- geometry -----------------------------------------------------------
    def hasHeightForWidth(self):                     # noqa: N802 (Qt naming)
        return True

    def heightForWidth(self, width):                 # noqa: N802 (Qt naming)
        """The height at which the drawn plate exactly fills the widget.

        ``_plate_rect`` keeps the grid's body (3:2 for 4 x 6) inside a ``_MARGIN`` border and CENTRES it,
        so any surplus
        height becomes blank widget above and below the diagram. Reporting the exact height means
        there is no surplus: the diagram's top edge sits ``_MARGIN`` below the widget's, and its
        bottom edge ``_MARGIN`` above — which is what lets the legend sit against the plate and the
        tool bar line up with it.
        """
        w = max(self.minimumWidth(), min(int(width), self.maximumWidth()))
        return int(round((w - 2 * self._MARGIN) / self._aspect + 2 * self._MARGIN))

    def sizeHint(self):                              # noqa: N802 (Qt naming)
        from qtpy.QtCore import QSize
        w = max(self.minimumWidth(), min(self.width() or self.minimumWidth(), self.maximumWidth()))
        return QSize(w, self.heightForWidth(w))

    def _plate_rect(self) -> QRectF:
        w = float(self.width())
        h = float(self.height())
        m = self._MARGIN
        avail_w = max(1.0, w - 2 * m)
        avail_h = max(1.0, h - 2 * m)
        if avail_w / avail_h > self._aspect:
            body_h = avail_h
            body_w = body_h * self._aspect
        else:
            body_w = avail_w
            body_h = body_w / self._aspect
        x = (w - body_w) / 2.0
        y = (h - body_h) / 2.0
        return QRectF(x, y, body_w, body_h)

    def _layout(self):
        body = self._plate_rect()
        notch = min(body.width(), body.height()) * 0.09
        pad = body.width() * 0.028
        gutter_left = body.width() * 0.055
        gutter_top = body.height() * 0.09
        grid_left = body.left() + pad + gutter_left
        grid_top = body.top() + pad + gutter_top
        grid_right = body.right() - pad
        grid_bottom = body.bottom() - pad
        cell_w = (grid_right - grid_left) / float(self._grid.cols)
        cell_h = (grid_bottom - grid_top) / float(self._grid.rows)
        radius = min(cell_w, cell_h) * 0.5 * 0.80
        return body, notch, grid_left, grid_top, cell_w, cell_h, radius

    def _center_xy(self, well_id, grid_left, grid_top, cell_w, cell_h):
        r, c = self._rc[well_id]
        return grid_left + (c + 0.5) * cell_w, grid_top + (r + 0.5) * cell_h

    def _well_center(self, well_id) -> QPoint:
        _b, _n, gl, gt, cw, ch, _r = self._layout()
        cx, cy = self._center_xy(well_id, gl, gt, cw, ch)
        return QPoint(round(cx), round(cy))

    def _well_at(self, pos):
        _b, _n, gl, gt, cw, ch, radius = self._layout()
        px = float(pos.x())
        py = float(pos.y())
        hit_r2 = (radius * 1.05) ** 2
        for wid in self.well_ids:
            cx, cy = self._center_xy(wid, gl, gt, cw, ch)
            if (px - cx) ** 2 + (py - cy) ** 2 <= hit_r2:
                return wid
        return None

    # --- selection ----------------------------------------------------------
    @property
    def selected(self):
        """The PRIMARY (last-clicked) well id — the editor's context. See ``selected_wells`` for the set."""
        return self._selected

    @property
    def selected_wells(self):
        """The full multi-selection as a list (primary included) — a bulk edit applies to all of these."""
        return list(self._selected_wells)

    def select(self, well_id):
        """Programmatic SINGLE selection (resets any multi-selection) — the initial/active-well path."""
        if well_id not in self._rc:
            return
        self._selected = well_id
        self._selected_wells = [well_id]
        self._anchor = well_id
        self.update()
        if self._on_select is not None:
            self._on_select(well_id)

    def _apply_click_selection(self, wid, ctrl, shift):
        """Mouse-driven selection with modifiers: plain = single (reset); Ctrl = toggle in the set; Shift =
        the row-major range from the ANCHOR to ``wid``. Fires ``on_select`` with the new primary so the
        editor follows the last-touched well.

        The anchor is the last plain or Ctrl click, and a Shift-click does NOT move it. It used to
        range from the PRIMARY and union the result into whatever was already selected, which made
        the gesture one-way: shift A1→A3 then shift A3→B1 left A1 through B1 selected instead of the
        range the operator had just asked for, and there was no way to shrink a range except to start
        over with a plain click. Measured on the real widget before the fix.
        """
        if shift and (self._anchor or self._selected) in self.well_ids:
            i0 = self.well_ids.index(self._anchor or self._selected)
            i1 = self.well_ids.index(wid)
            lo, hi = (i0, i1) if i0 <= i1 else (i1, i0)
            self._selected_wells = list(self.well_ids[lo:hi + 1])
            self._selected = wid
        elif ctrl:
            if wid in self._selected_wells:
                self._selected_wells.remove(wid)
                self._selected = self._selected_wells[-1] if self._selected_wells else None
            else:
                self._selected_wells.append(wid)
                self._selected = wid
            self._anchor = wid
        else:
            self._selected_wells = [wid]
            self._selected = wid
            self._anchor = wid
        self.update()
        if self._on_select is not None:
            self._on_select(self._selected)

    # --- the comparison set (the "Choose Wells" tool) ------------------------
    @property
    def compare_wells(self):
        """The wells chosen for a comparison, in the order they were picked. Independent of the
        ordinary selection: choosing wells to look at is not the same act as selecting wells to edit."""
        return list(self._compare_wells)

    def toggle_compare_well(self, well_id):
        """Add ``well_id`` to the comparison set, or take it out if it is already in. Returns whether
        it ended up chosen; fires ``on_compare_pick`` with the new set."""
        if well_id not in self._rc:
            return False
        chosen = well_id not in self._compare_wells
        if chosen:
            self._compare_wells.append(well_id)
        else:
            self._compare_wells.remove(well_id)
        self.update()
        if self._on_compare_pick is not None:
            self._on_compare_pick(self.compare_wells)
        return chosen

    # There is deliberately no clear_compare_wells(). Nothing needs one: leaving the tab keeps the
    # set (so re-arming the picker carries on), a mode switch builds a new plate, and a well is taken
    # out by clicking it again. An untested method nothing calls is a liability, not an affordance.

    def refresh(self):
        self.update()

    def axis_labels(self):
        """``(column labels, row labels)`` as drawn: ``(["1", … "3"], ["A", … "F"])`` on a 6 x 3 plate."""
        return [str(c) for c in range(1, self._grid.cols + 1)], list(self._grid.row_letters)

    def well_labels_shown(self):
        """Are the wells big enough at this size to carry their names (A1 …) inside them?"""
        return self._layout()[-1] >= self._MIN_LABEL_RADIUS

    # --- painting -----------------------------------------------------------
    @staticmethod
    def _body_path(rect: QRectF, notch: float) -> QPainterPath:
        left, top, right, bottom = rect.left(), rect.top(), rect.right(), rect.bottom()
        cr = min(rect.width(), rect.height()) * 0.045
        path = QPainterPath()
        path.moveTo(left + notch, top)
        path.lineTo(right - cr, top)
        path.quadTo(right, top, right, top + cr)
        path.lineTo(right, bottom - cr)
        path.quadTo(right, bottom, right - cr, bottom)
        path.lineTo(left + cr, bottom)
        path.quadTo(left, bottom, left, bottom - cr)
        path.lineTo(left, top + notch)
        path.lineTo(left + notch, top)
        path.closeSubpath()
        return path

    def paintEvent(self, _ev):
        body, notch, gl, gt, cw, ch, radius = self._layout()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)

        p.setPen(QPen(self._BODY_BORDER, 1.5))
        p.setBrush(self._BODY_FILL)
        p.drawPath(self._body_path(body, notch))

        inner = body.adjusted(3.0, 3.0, -3.0, -3.0)
        p.setPen(QPen(self._BODY_BEVEL, 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(self._body_path(inner, notch * 0.82))

        p.setPen(self._LABEL_COLOR)
        font = p.font()
        font.setPointSizeF(max(6.0, radius * 0.52))
        p.setFont(font)
        col_labels, row_labels = self.axis_labels()
        for c, text in enumerate(col_labels):
            cx = gl + (c + 0.5) * cw
            p.drawText(QRectF(cx - cw / 2.0, body.top(), cw, gt - body.top()),
                       int(Qt.AlignHCenter | Qt.AlignVCenter), text)
        for r, text in enumerate(row_labels):
            cy = gt + (r + 0.5) * ch
            p.drawText(QRectF(body.left(), cy - ch / 2.0, gl - body.left(), ch),
                       int(Qt.AlignHCenter | Qt.AlignVCenter), text)

        for wid in self.well_ids:
            cx, cy = self._center_xy(wid, gl, gt, cw, ch)
            self._paint_well(p, wid, cx, cy, radius)

        p.end()

    def _paint_well(self, p: QPainter, wid, cx: float, cy: float, radius: float):
        center = QPointF(cx, cy)
        fill = QColor(*self.color_for(wid))

        p.setPen(Qt.NoPen)
        p.setBrush(self._WELL_RIM)
        p.drawEllipse(center, radius + 1.6, radius + 1.6)

        p.setBrush(fill)
        p.setPen(QPen(self._WELL_RIM.darker(118), 1.0))
        p.drawEllipse(center, radius, radius)

        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(self._WELL_INNER_SHADOW, max(1.5, radius * 0.12)))
        p.drawEllipse(center, radius - 1.5, radius - 1.5)

        if wid == self._selected:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(self._SELECT_RING, 3.0))          # primary — thickest ring
            p.drawEllipse(center, radius + 3.5, radius + 3.5)
        elif wid in self._selected_wells:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(self._SELECT_RING, 2.0))          # co-selected (bulk) — thinner dark ring
            p.drawEllipse(center, radius + 3.0, radius + 3.0)
        elif wid == self._hovered:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(self._HOVER_RING, 2.0))
            p.drawEllipse(center, radius + 2.5, radius + 2.5)

        if wid in self._compare_wells:
            # OUTSIDE the selection ring and in a colour used nowhere else, so a well that is both
            # selected and chosen shows both marks rather than one hiding the other. The white
            # underlay keeps the violet legible against a dark status fill.
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(self._COMPARE_RING_INNER, 1.5))
            p.drawEllipse(center, radius + 5.0, radius + 5.0)
            p.setPen(QPen(self._COMPARE_RING, 3.0))
            p.drawEllipse(center, radius + 6.5, radius + 6.5)

        if radius < self._MIN_LABEL_RADIUS:
            return                                     # too small to read; the axis labels name it
        p.setPen(self._WELL_ID_COLOR)
        lab = p.font()
        lab.setPointSizeF(max(5.5, radius * 0.55))
        lab.setBold(False)
        p.setFont(lab)
        p.drawText(QRectF(cx - radius, cy - radius, 2 * radius, 2 * radius), int(Qt.AlignCenter), wid)

    # --- events -------------------------------------------------------------
    @staticmethod
    def _event_pos(ev):
        if hasattr(ev, "position"):
            pt = ev.position()
            return pt.toPoint() if hasattr(pt, "toPoint") else pt
        return ev.pos()

    def set_tool(self, tool):
        """``'select'`` (default), ``'paint'``, ``'erase'`` or ``'compare'``. Changes what a press DOES."""
        self._tool = tool if tool in ("select", "paint", "erase", "compare") else "select"
        self.setCursor(Qt.CursorShape.ArrowCursor if self._tool == "select"
                       else Qt.CursorShape.PointingHandCursor)
        self.update()

    def mousePressEvent(self, ev):
        wid = self._well_at(self._event_pos(ev))
        if wid is not None and self._tool == "compare":
            self.toggle_compare_well(wid)             # a click chooses; a second click un-chooses
            return
        if wid is not None and self._tool != "select":
            # A stroke, not a selection. Each well is visited ONCE per stroke however many move
            # events cross it, so dragging back and forth cannot apply the same edit repeatedly.
            self._stroke = {wid}
            if self._on_paint is not None:
                self._on_paint(wid, True)
            self.update()
            return
        if wid is not None:
            mods = ev.modifiers()
            self._apply_click_selection(wid, bool(mods & Qt.ControlModifier),
                                        bool(mods & Qt.ShiftModifier))
        else:
            super().mousePressEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        """A second click inside the double-click interval — which Qt delivers INSTEAD of a press.

        That is why this cannot just open the well. Clicking a well twice in quick succession is the
        natural way to undo a pick, and every one of those second clicks arrives here rather than at
        ``mousePressEvent``. Sent to ``select`` unconditionally, it collapsed a multi-well selection
        to that one well and opened it in Targeting — a mode switch the operator never asked for, on
        the gesture they used to CORRECT a mistake. Measured on the real widget: a Ctrl double-click
        on a co-selected well left one well selected and fired ``on_open``.

        So each mode answers for its own second click: ``compare`` toggles again, a modifier-held
        click repeats the selection it would have made, and a tool stroke ignores it. Only a plain
        double-click with no tool armed opens the well.
        """
        wid = self._well_at(self._event_pos(ev))
        if wid is None:
            super().mouseDoubleClickEvent(ev)
            return
        if self._tool == "compare":
            self.toggle_compare_well(wid)
            return
        if self._tool != "select":
            return                                    # mid-stroke; a paint tool has no "open"
        mods = ev.modifiers()
        if mods & (Qt.ControlModifier | Qt.ShiftModifier):
            self._apply_click_selection(wid, bool(mods & Qt.ControlModifier),
                                        bool(mods & Qt.ShiftModifier))
            return
        self.select(wid)
        if self._on_open is not None:
            self._on_open(wid)

    def mouseMoveEvent(self, ev):
        wid = self._well_at(self._event_pos(ev))
        if (self._tool not in ("select", "compare") and self._stroke is not None
                and ev.buttons() & Qt.MouseButton.LeftButton):
            if wid is not None and wid not in self._stroke:
                self._stroke.add(wid)
                if self._on_paint is not None:
                    self._on_paint(wid, False)
                self.update()
        if wid != self._hovered:
            self._hovered = wid
            self.update()
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        ended = self._stroke is not None
        self._stroke = None                      # the stroke ends; the next press starts a new one
        if ended and self._on_paint_end is not None:
            self._on_paint_end()
        super().mouseReleaseEvent(ev)

    def leaveEvent(self, ev):
        if self._hovered is not None:
            self._hovered = None
            self.update()
        super().leaveEvent(ev)


class _LayoutDialog(QDialog):
    """Layout … Change's question: rows (letters, 1 to 8) and columns (numbers, 1 to 12), starting on the
    plate's current grid, with a line saying what the grid would be. ``chosen()`` is the grid set."""

    def __init__(self, parent=None, *, current=DEFAULT_LAYOUT):
        super().__init__(parent)
        self.setWindowTitle("Plate Layout")
        v = QVBoxLayout(self)
        v.addWidget(QLabel("How many rows (letters) and columns (numbers) does this plate have?\n"
                           "Wells keep their names, so a well that holds anything must stay inside."))
        form = QFormLayout()
        self._rows = QSpinBox()
        self._rows.setRange(1, MAX_ROWS)
        self._rows.setValue(current.rows)
        self._cols = QSpinBox()
        self._cols.setRange(1, MAX_COLS)
        self._cols.setValue(current.cols)
        form.addRow("Rows:", self._rows)
        form.addRow("Columns:", self._cols)
        v.addLayout(form)
        self._preview = QLabel()
        v.addWidget(self._preview)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)
        self._rows.valueChanged.connect(self._show_preview)
        self._cols.valueChanged.connect(self._show_preview)
        self._show_preview()

    def chosen(self):
        return PlateLayout(int(self._rows.value()), int(self._cols.value()))

    def _show_preview(self, *_):
        grid = self.chosen()
        self._preview.setText(f"{grid.describe()}: A1 to {grid.last_well()}")


def _ask_for_a_layout(owner, current):
    """Put the rows/columns question; the grid chosen, or None on Cancel."""
    from raman.app import dialogs
    dlg = _LayoutDialog(dialogs.main_parent(owner), current=current)
    dialogs.style_dialog(dlg, owner)
    return dlg.chosen() if dlg.exec_() == QDialog.DialogCode.Accepted else None


class _ExperimentPanel:
    """The Experiment tab controller (class-wrap convention). Left pane = the plate + colouring + legend +
    progress + Open action; right pane = the typed parameter editor writing into the ``Experiment``
    container. Everything reads the container fresh through ``self._get_experiment()``."""

    def __init__(self, *, get_experiment, on_open_well, cluster_palette, on_dirty=None,
                 pick_images=None, probe_shape=None, on_select_well=None, on_open_slide=None,
                 choose_layout=None):
        self._get_experiment = get_experiment
        # Layout … Change asks for the new grid through this, ``(owner, current) -> PlateLayout | None``.
        # Injected for the same reason as the picker below; the default is the rows/columns dialog.
        self._choose_layout = choose_layout if choose_layout is not None else _ask_for_a_layout
        self._on_open_well = on_open_well
        # Open Slide: a slide's whole session kept in the experiment (slides/<capture id>.zip). None
        # (a test double, the legacy bootstrap) builds no slides list.
        self._on_open_slide = on_open_slide
        self._cluster_palette = list(cluster_palette or [])
        self._on_dirty = on_dirty
        # Injected so the panel stays Qt-only and headless-constructible: the file picker and the
        # header probe are the only two things "Set up well…" needs from outside Qt.
        self._pick_images = pick_images if pick_images is not None else self._default_pick_images
        self._probe_shape = probe_shape if probe_shape is not None else _default_probe_shape
        # The plate widget is rebuilt on every mode switch, so the selection cannot live only inside
        # it — whoever owns the tabs needs to hear about it to follow the operator to that well.
        self._on_select_well = on_select_well
        self.root = None
        self._selected = None
        self._edit_scope = "well"          # 'well' (per-well override) or 'plate' (default for all wells)
        self._color_by = "Status"          # 'Status' or a categorical field key
        self._tool = "select"              # 'select' | 'paint' | 'erase' | 'compare' — what a click does
        self._paint_source = None          # the parameters the brush picked up at the stroke's start
        self._paint_skipped = []           # wells a stroke declined to touch, reported afterwards
        # Did the stroke now in progress write anything? Read once when the mouse comes up; see
        # _on_paint_stroke_end. Set BEFORE _build, which builds the plate that reports the stroke.
        self._stroke_wrote_anything = False
        self._field_inputs = {}            # key -> (widget, kind)
        self._source_badges = {}           # key -> QLabel badge
        self._legend = None
        self._legend_entries = []
        # Bumped on every comparison refresh; a read that comes back carrying an older token is a
        # superseded selection and is dropped rather than painted. Set BEFORE _build, which builds
        # the Compare Wells tab and can refresh it during construction.
        self._compare_generation = 0
        # (threshold, quantity) the comparison NOW ON SCREEN was counted at, or None when nothing is
        # drawn. Set BEFORE _build for the same reason as the generation above.
        self._drawn_gate = None
        # {well_id: view-record path} and {well_id: bundle path}, snapshotted on the MAIN thread by
        # _board_wells and read by the Figure Board's worker. Set BEFORE _build, which builds that tab
        # and asks it for its wells during construction.
        self._board_paths = {}
        self._board_bundles = {}
        self._build()

    # --- container reads / cascade resolution -------------------------------
    def _status_of(self, well_id):
        # Accounts for group membership: a well in a named group reads as 'configured' even with no own
        # metadata (plate defaults do NOT count — they are a background default, not per-well setup).
        return self._get_experiment().well_status_of(well_id)

    def _resolve(self, well_id, key):
        return self._get_experiment().resolve_field(well_id, key)

    def _cascade_fields(self, well_id):
        """Ordered ``[(label, value, source)]`` for the selected well: identity rows (no source tag) then
        the cascade-resolved metadata. Backs ``inspector_snapshot`` (a read-only diagnostics surface)."""
        exp = self._get_experiment()
        h = exp.wells.get(well_id)
        rows = [("Well", well_id, ""), ("Status", self._status_of(well_id), "")]
        plate_defaults = dict(getattr(exp, "plate_meta", {}) or {})
        well_meta = dict(h.metadata) if (h is not None and h.metadata) else {}
        for key in sorted(set(well_meta) | set(plate_defaults)):
            if key in well_meta:
                rows.append((_pretty(key), well_meta[key], "well"))
            else:
                rows.append((_pretty(key), plate_defaults[key], "plate default"))
        if h is not None and h.bundle_path:
            rows.append(("Bundle", h.bundle_path, ""))
        return rows

    # --- build --------------------------------------------------------------
    def _build(self):
        w = QWidget()
        w.setObjectName("exp_root")
        w.setStyleSheet(_ROOT_QSS)
        outer = QHBoxLayout(w)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(14)
        outer.addWidget(self._build_left_pane(), 0)
        outer.addWidget(self._build_right_tabs(), 1)   # the editor grows to fill the width

        self._match_title_height()
        self._refresh_progress()
        self._refresh_save_hint()
        self._apply_color_by()

        exp = self._get_experiment()
        initial = exp.active_well_id or next(iter(exp.wells), None)
        if initial is not None:
            self._plate.select(initial)                # fires _on_well_selected → populates the editor
        else:
            self._on_well_selected(None)

        self.root = w
        # Anchor the controller to the root so its bound-method slots outlive the factory return.
        w._experiment_panel = self

    def _match_title_height(self):
        """Give the plate name the same height as the other inputs above the plate.

        Matching the font was not enough. Measured on the operator's own window: at the same 12 px
        font a QLineEdit's size hint came back 32 px against the combo's 24, so the name field still
        stood a third taller than everything around it and went on reading as a heading.

        Read off the combo rather than hard-coded, so it follows the theme and the display scaling
        instead of pinning a number that is only right on one machine — and read AFTER the tree is
        assembled and polished, because an unpolished combo reports its unstyled hint (22 px here,
        against the 24 it settles at), which would leave the name field two pixels SHORT instead.
        """
        for w in (self._color_combo, self._title_lbl):
            w.ensurePolished()
        self._title_lbl.setFixedHeight(self._color_combo.sizeHint().height())

    def _build_right_tabs(self):
        """Parameters and the cross-well gate, side by side under the same plate.

        The gate lives HERE rather than in Results because Results is well-scoped — it analyses the
        open well's spectra — while a gate is a statement about the whole experiment. This is the
        experiment-scoped surface, and the plate beside it is already the well selector, so
        "these wells, this threshold" needs no second way to choose wells.
        """
        tabs = QTabWidget()
        tabs.addTab(self._build_right_pane(), "Parameters")
        # The gate is handed the experiment's stored one and hands back whatever the operator applies.
        # Both directions are needed together: without the restore, opening a saved experiment and
        # visiting this tab would recount at the panel's default and overwrite the stored threshold
        # with it; without the write, the file would keep asserting a gate nobody set.
        self._gate_panel = build_gate_panel(load_records=self._gate_records,
                                            settings=self._stored_gate(),
                                            on_change=self._on_gate_applied)
        tabs.addTab(self._gate_panel, "Gate and Counts")
        # Comparing wells is somewhere the operator RETURNS to while working, not a one-shot answer
        # to dismiss, so it sits beside the other two rather than in a modal window. It is the ONLY
        # route to a comparison: the "Compare Wells" button that opened a modal is gone, because a
        # second way into one place is one more thing to explain — and the button's eligibility rule
        # was character-for-character the tab's (two or more selected wells that each have a view
        # record), so nothing the operator could do has been narrowed by removing it.
        tabs.addTab(self._build_compare_tab(), "Compare Wells")
        # The time course gets its own tab rather than a section of the parameters form, because it
        # is not a per-well parameter: "Day 5, A1/A3/A5 harvested" is one statement about several
        # wells at once, and the form's whole grammar is one field on one well. It also has to sit
        # beside the plate, since the plate is how a set of wells is chosen.
        tabs.addTab(self._build_timeline_tab(), "Time Course")
        # Trends reads the gate rather than keeping one: the threshold is set next door and this tab
        # only groups what that one counted. It is LAST because it is the output of the other three,
        # and because appending leaves every existing tab on the index it already had.
        self._trends_panel = build_trends_panel(load_records=self._gate_records,
                                                get_experiment=self._get_experiment,
                                                get_gate=self._gate_settings_for_trends)
        tabs.addTab(self._trends_panel, "Trends")
        # The Figure Board is the picture half of the same answer Trends plots, so it sits beside it
        # and reads the same gate through the same method. It keeps no threshold of its own for the
        # reason every other tab here does not: a figure whose dots disagreed with the Gate and
        # Counts table would be worse than a figure with no dots. Its export needs the well BUNDLES
        # rather than the small view records, so it is handed a reader over this experiment's folder.
        self._figure_board = build_figure_board_panel(
            load_records=self._board_records, available_wells=self._board_wells,
            resolve_field=self._resolve, gate=self._gate_settings_for_trends,
            export_loader=self._board_export_loader())
        tabs.addTab(self._figure_board, "Figure Board")
        # The gate re-reads on being SHOWN: it touches every selected well's record, and doing that
        # on every metadata keystroke would be work nobody asked for. A comparison is BUILT by its own
        # button and by nothing else; one already on screen is re-counted on being shown if the gate
        # it was counted at has moved since (see _recount_if_the_gate_moved).
        tabs.currentChanged.connect(self._on_right_tab_changed)
        self._right_tabs = tabs
        return tabs

    def _on_right_tab_changed(self, index):
        widget = self._right_tabs.widget(index)
        if widget is self._compare_host:
            self._refresh_compare_controls()
            self._recount_if_the_gate_moved()
            return
        # Leaving the tab DISARMS the picker. Its button is in that tab, so once another tab is in
        # front there is nothing on screen saying the plate is in a mode where clicking a well does
        # not select it — and an armed mode nobody can see is exactly how "the plate stopped working"
        # happens. The chosen set is kept, so pressing Choose Wells again carries on where it left off.
        if self._select_wells_btn.isChecked():
            self._select_wells_btn.setChecked(False)
            self._on_select_wells_toggled(False)
        if widget is self._gate_panel:
            self._gate_panel.reload()
        elif widget is self._trends_panel:
            # Re-read on being shown, for the same reason the gate does: the threshold, the plate's
            # parameters and the time course all move while this tab is not the one in front.
            self._trends_panel.reload()
        elif widget is self._figure_board:
            # Which wells HAVE a record changes while this tab is not in front, because a well is
            # recorded by being opened and left. The board keeps the arrangement it already has over
            # whatever survives, so this adds wells and removes gone ones without moving the figure
            # the operator was building.
            self._figure_board.refresh_wells()
        elif widget is self._timeline_host:
            # Re-read on being shown. The days themselves only change from inside this tab, but the
            # per-well line under them answers a question about the PLATE selection, which moves
            # while the operator is somewhere else entirely.
            self._refresh_timeline()

    # --- the Compare Wells tab ------------------------------------------------
    def _build_compare_tab(self):
        """The tab's permanent furniture: the caution, the two buttons, the running list, the result.

        Only the RESULT area is rebuilt. The controls have to survive every rebuild — a button that
        vanishes while its own comparison is being drawn is not a button — so they are built once and
        the comparison is drawn into ``_compare_body`` underneath them.
        """
        self._compare_host = QWidget()
        v = QVBoxLayout(self._compare_host)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        v.addWidget(self._build_compare_hint())

        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        # "Choose", never "Select". The plate already has a SELECTION — the wells an edit applies to,
        # ringed near-black, which the Gate and Counts tab also calls "selected wells" — and this tool
        # builds a different set, ringed violet, deliberately independent of it
        # (test_choosing_wells_does_not_disturb_the_editing_selection). Both buttons said "Selected"
        # while the label under them said "Chosen", so one panel used one word for two sets and the
        # button promised the set it did not compare.
        self._select_wells_btn = QPushButton("Choose Wells")
        self._select_wells_btn.setCheckable(True)
        self._select_wells_btn.setToolTip(
            "Turn this on, then click wells on the plate to choose them. Click a chosen well again "
            "to take it out. Chosen wells are ringed in violet. This is a separate set from the "
            "wells selected for editing.")
        self._select_wells_btn.clicked.connect(self._on_select_wells_toggled)
        rl.addWidget(self._select_wells_btn)
        self._compare_btn = QPushButton("Compare Chosen Wells")
        self._compare_btn.setStyleSheet(_PRIMARY_BTN_QSS)
        self._compare_btn.setToolTip("Read the chosen wells' records and draw them side by side.")
        self._compare_btn.clicked.connect(self._on_compare_pressed)
        rl.addWidget(self._compare_btn)
        rl.addStretch(1)
        v.addWidget(row)

        self._compare_chosen_lbl = QLabel()
        self._compare_chosen_lbl.setWordWrap(True)
        self._compare_chosen_lbl.setStyleSheet(f"color:{_INK}; font-size:12px;")
        v.addWidget(self._compare_chosen_lbl)

        self._compare_body = QWidget()
        body = QVBoxLayout(self._compare_body)
        body.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self._compare_body, 1)
        self._refresh_compare_controls()
        self._show_compare_prompt()
        return self._compare_host

    def _build_compare_hint(self):
        """The general caution, embedded and dismissible — NOT a popup, and NOT the verdict.

        Its relationship to the verdict banner inside a drawn comparison
        (:func:`raman.session.well_compare.fl_comparability`) is a division of what each can know:

        * the BANNER is computed from the records. It can say the wells came from one capture, or
          that their illumination correction was fitted per crop, because those facts are written
          down. It only exists once a comparison has been built.
        * this HINT is a general caution about facts the app has no record of at all. Nothing stores
          the camera gain, the exposure time or the laser power, so no computation can rule out that
          they changed between two separately-imaged wells. It is shown BEFORE any records are read,
          which is when the operator is deciding what to compare.

        They are complementary, not duplicates: the hint never contradicts the banner (it says values
        MAY not be comparable; the banner says whether the records show they are), and neither is
        derivable from the other.

        DISMISSAL LASTS AS LONG AS THIS PANEL DOES, and no longer. It is not written to disk, not put
        in QSettings, and not remembered per experiment: the Experiment tab is rebuilt on every mode
        switch, so the caution comes back the next time the operator arrives at it. A warning about
        whether numbers mean anything should not be silenceable forever with one click — but nagging
        it back on every well picked is how a warning gets ignored, so within one visit it stays shut.
        """
        self._hint_dismissed = False
        box = QFrame()
        box.setStyleSheet(f"background:{_UNSAVED_BG}; border:1px solid #E3CE93; border-radius:4px;")
        h = QHBoxLayout(box)
        h.setContentsMargins(10, 8, 6, 8)
        h.setSpacing(8)
        text = QLabel("Fluorescence values may not be comparable if camera settings such as gain, "
                      "exposure time or laser power changed between imaging.")
        text.setWordWrap(True)
        text.setStyleSheet(f"color:{_UNSAVED_FG}; font-size:12px; border:none; background:transparent;")
        h.addWidget(text, 1)
        close = QPushButton("✕")
        close.setFixedSize(20, 20)
        close.setToolTip("Hide this note for now. It comes back the next time this tab is rebuilt.")
        close.setStyleSheet(f"QPushButton {{ border:none; background:transparent; "
                            f"color:{_UNSAVED_FG}; font-weight:bold; }}")
        close.clicked.connect(self._on_dismiss_compare_hint)
        h.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        self._compare_hint = box
        self._compare_hint_close = close
        box.setVisible(False)
        return box

    def _on_dismiss_compare_hint(self):
        self._hint_dismissed = True
        self._compare_hint.setVisible(False)

    def _on_select_wells_toggled(self, checked):
        """Arm or disarm the plate's fourth tool. Mutually exclusive with the brush and the eraser —
        one press must not do two different things to a well.

        ``setChecked(False)`` on the paint buttons emits no ``clicked`` signal, so their handler does
        NOT run here and everything it would have done has to be done on this path too. The
        breadcrumb is the part that was missed: see :meth:`_update_tool_breadcrumb`.
        """
        if checked:
            self._brush_btn.setChecked(False)
            self._eraser_btn.setChecked(False)
        self._tool = "compare" if checked else "select"
        self._plate.set_tool(self._tool)
        self._update_tool_breadcrumb()
        self._refresh_compare_controls()

    def _on_compare_pick(self, chosen):
        """A well was chosen or un-chosen on the plate.

        Any comparison already drawn is discarded here. It described the previous set, and a picture
        that no longer matches the list above it is worse than no picture — that is the same defect
        the old selection-following was added to fix, and dropping it is how the "nothing renders
        until the button is pressed" rule stays true after the first press as well as before it.
        """
        self._refresh_compare_controls()
        self._show_compare_prompt()

    def _refresh_compare_controls(self):
        """Enable/disable the compare button, restate the running list, show or hide the caution.

        ONE well is a valid comparison: the operator may want to look at a single well's pictures and
        numbers, and there is no reason to make them pick a second one to do it.
        """
        chosen = self._plate.compare_wells if getattr(self, "_plate", None) is not None else []
        self._compare_btn.setEnabled(bool(chosen))
        if chosen:
            self._compare_chosen_lbl.setText(
                f"Chosen: {', '.join(chosen)} ({len(chosen)} " + ("well)" if len(chosen) == 1
                                                                  else "wells)"))
        elif self._select_wells_btn.isChecked():
            self._compare_chosen_lbl.setText("No wells chosen yet. Click wells on the plate.")
        else:
            self._compare_chosen_lbl.setText(
                "No wells chosen yet. Press Choose Wells, then click wells on the plate.")
        self._compare_hint.setVisible(len(chosen) > 1 and not self._hint_dismissed)

    def _show_compare_prompt(self):
        """Put the "press the button" line in the result area, replacing whatever was drawn there.

        Bumping the generation is what makes the replacement stick. The records are read off the UI
        thread, so a press can still be in flight when the operator picks another well: without this
        the read would come back carrying a token that still matched, and would paint a comparison of
        the PREVIOUS set straight over this prompt. Cancelling the group as well means the read stops
        as soon as it notices rather than running to completion for a result nobody will see.
        """
        from raman.core.qt_worker import cancel_group
        self._compare_generation += 1
        cancel_group(_COMPARE_GROUP)
        lay = self._clear_comparison()
        if lay is None:
            return
        chosen = self._plate.compare_wells if getattr(self, "_plate", None) is not None else []
        lay.addWidget(self._compare_note(
            "Press Compare Chosen Wells to read these wells and draw them side by side."
            if chosen else
            "Press Choose Wells, then click each well on the plate. A well has to have been opened "
            "at least once for there to be anything to show."))
        lay.addStretch(1)

    def _on_compare_pressed(self):
        """The one thing that builds a comparison."""
        if not self._plate.compare_wells:
            return                                # the button is disabled; a shortcut must refuse too
        self._refresh_comparison()

    def _clear_comparison(self):
        """Empty the RESULT area of the Compare Wells tab and hand back its layout — ``None`` if the
        tab is gone.

        The result area only, not the whole tab: the two buttons and the running list are permanent
        furniture and must outlive every rebuild.

        The ``None`` matters because the reading is off-thread: a result can arrive after the panel
        was torn down (a mode switch rebuilds the tab), and writing into a deleted widget takes the
        app down. Asking here, once, keeps that check off every caller.

        Emptying the area also forgets the gate the emptied comparison was counted at. Every path
        that puts a comparison on screen goes through here first and re-records it afterwards
        (:meth:`_paint_comparison`), so "which gate is on screen" cannot outlive the picture.
        """
        self._drawn_gate = None
        body = getattr(self, "_compare_body", None)
        try:
            lay = body.layout() if body is not None else None
        except RuntimeError:                      # the widget's C++ half was deleted under us
            return None
        if lay is None:
            return None
        while lay.count():                        # the previous comparison goes with its wells
            item = lay.takeAt(0)
            old = item.widget()
            if old is not None:
                # Reparent BEFORE deleteLater: taking a widget out of a layout leaves it parented and
                # painted at its last geometry, and the delete only lands when the event loop next
                # spins. Without this the previous comparison can still be on screen underneath the
                # new one — and is still a child of the host, so "what is in the tab" cannot be
                # answered by looking.
                old.setParent(None)
                old.deleteLater()
        return lay

    def _compare_note(self, text):
        note = QLabel(text)
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{_MUTED}; padding:12px;")
        return note

    def _recount_if_the_gate_moved(self):
        """Re-read a comparison already on screen when the gate it was counted at is no longer the
        gate. Called when this tab comes forward, which is the only way back to it.

        The columns print "Positive: 4 (50.00% of Measured)" and the line under them says in so many
        words that the threshold is the one set in Gate and Counts. Both are true when the comparison
        is drawn and both go stale the instant the threshold moves next door. Measured before this
        existed: gate at 500 and compare (A1 reads 4 positive, 50.00%), move the threshold to 1.0 in
        the other tab (its table reads 8, 100.00%), come back and press nothing — the columns still
        read 4 under a sentence claiming the current threshold, and one window printed two different
        positive counts for one well with nothing on screen saying which was current.

        Only a comparison ALREADY DRAWN is rebuilt. With nothing on screen there is no claim to
        contradict, and "nothing renders until the button is pressed" still owns the first build.
        """
        if self._drawn_gate is None or self._drawn_gate == self._current_gate():
            return
        self._refresh_comparison()

    def _current_gate(self):
        """``(threshold, quantity)`` the Gate and Counts tab is applying right now, with a ``None``
        threshold when it has not applied one yet.

        The one place this panel reads the gate. Both the counting (:meth:`_comparison_counts`) and
        the staleness check above go through it, so what a drawn comparison remembers and what it was
        counted with are read the same way and cannot drift by a rounding or a default.
        """
        panel = getattr(self, "_gate_panel", None)
        settings = panel.gate_settings() if panel is not None else None
        if settings is None:
            return (None, "fl")
        return (float(settings["threshold"]), str(settings["quantity"]))

    def _refresh_comparison(self):
        """Build the comparison for the wells CHOSEN with Choose Wells. Reached by pressing Compare
        Chosen Wells, and by returning to the tab after the gate moved.

        Reading the records is the whole cost (~19 ms each, and the tab shows up to 24 of them), so
        it happens on a worker thread through ``qt_worker.run_task`` — the app's one background
        primitive — and the widgets are built from the result back on the main thread. What lands
        while the read is in flight is a line saying so, not an empty tab.

        ONE well is allowed through. It is not much of a comparison, and the verdict banner says so
        itself, but "show me this well's pictures and numbers" is a thing the operator asks for and
        there is no reason to make them pick a second well first.
        """
        from raman.core.qt_worker import cancel_group, run_task
        pairs, missing = self._chosen_view_paths()
        self._compare_generation += 1
        token = self._compare_generation
        lay = self._clear_comparison()
        if lay is None:
            return
        if not pairs:
            # Cancel as well as guard by token: an in-flight read must not paint a comparison over
            # the note that says there is nothing to compare.
            cancel_group(_COMPARE_GROUP)
            lay.addWidget(self._compare_note(self._nothing_recorded_text(missing)))
            lay.addStretch(1)
            return
        lay.addWidget(self._compare_note(
            f"Reading the records for {', '.join(w for w, _p in pairs)}…"))
        lay.addStretch(1)
        run_task(lambda task: _read_comparison_records(pairs, task),
                 on_done=lambda payload: self._paint_comparison(token, payload, missing=missing),
                 on_error=lambda exc: self._paint_comparison(token, None, error=exc),
                 group="well-comparison", name="well-comparison")

    @staticmethod
    def _nothing_recorded_text(missing):
        """Why a comparison of chosen wells has nothing to draw. Names the wells.

        A chosen well with no record used to be dropped in silence, so picking three wells of which
        none had ever been opened produced a line telling the operator to pick some wells, which is
        what they had just done. Saying WHICH wells are the problem is the difference between an
        instruction and a contradiction.
        """
        if not missing:
            return "Press Choose Wells, then click each well on the plate."
        return (f"{', '.join(missing)} " + ("has" if len(missing) == 1 else "have")
                + " never been opened, so there is nothing recorded to compare. Open a well from the "
                  "plate and return to the plate to record it.")

    def _paint_comparison(self, token, payload, error=None, missing=()):
        """Draw a finished read into the tab — on the main thread, and only if it is still wanted.

        Both the numbers and the pictures for a well come off the SAME record, so a column cannot be
        captioned with one well's median and drawn with another well's pixels. They are keyed by the
        record's own ``well_id`` for the same reason: that is the id ``well_summary`` puts on the
        column the view looks the images up by.

        ``missing`` is the chosen wells that had no record to read at all. They are named above the
        comparison rather than dropped in silence: the operator chose them, so their absence from the
        picture is theirs to know about.
        """
        from raman.app.well_compare_dialog import WellCompareView
        from raman.session.well_compare import compare_records
        from raman.session.well_view import PICTURE_KEYS
        if token != self._compare_generation:
            return                                # a newer selection has already been asked for
        lay = self._clear_comparison()
        if lay is None:
            return                                # the panel went away while the read was in flight
        if error is not None or payload is None:
            _logger.debug("the comparison read did not complete: %r", error)
            lay.addWidget(self._compare_note(
                "The chosen wells' records could not be read. Re-open the experiment to rebuild "
                "them."))
            lay.addStretch(1)
            return
        records, unreadable = payload
        if missing:
            skipped = QLabel(f"Not shown: {', '.join(missing)}. "
                             + ("That well has" if len(missing) == 1 else "Those wells have")
                             + " never been opened, so nothing is recorded for "
                             + ("it" if len(missing) == 1 else "them") + ".")
            skipped.setWordWrap(True)
            skipped.setStyleSheet(f"color:{_UNSAVED_FG}; background:{_UNSAVED_BG}; "
                                  f"padding:4px 8px; border-radius:3px; font-size:11px;")
            lay.addWidget(skipped)
        result = compare_records([rec for _w, rec in records], unreadable=unreadable)
        # The record's colour keys travel with its picture: without them the view can only draw plane
        # 0, the first LOADED colour, under numbers that are the first colour with READOUTS.
        images = {(str(rec.get("well_id", "")) or well_id):
                  {"bf": rec.get("bf"), "fl": rec.get("fl_image"),
                   **{key: rec[key] for key in PICTURE_KEYS if key in rec}}
                  for well_id, rec in records}
        counts = self._comparison_counts(records)
        # Remember WHICH gate these columns were counted at. The operator's way back to this tab is
        # through the one next door where the threshold lives, so this is what lets the tab notice
        # that the numbers on it have been overtaken. Recorded even when the counting failed: the
        # page then prints no percentages, and re-reading it under a moved gate costs one read.
        self._drawn_gate = self._current_gate()
        # Kept from the button path this replaced: the comparability verdict is a claim about the
        # data, so which wells were put side by side and what the app said about them belongs in the
        # log the operator can hand to someone else.
        # A well whose record could not be read is not in the comparison, so it is not in the list of
        # wells compared — but it WAS selected, so its absence is stated rather than left to inference.
        dropped = f" ({len(unreadable)} unreadable)" if unreadable else ""
        _logger.info("comparing %s%s, comparable=%s", ", ".join(w for w, _r in records), dropped,
                     (result.get("comparability") or {}).get("comparable"))
        lay.addWidget(WellCompareView(result, images=images, counts=counts))

    def _comparison_counts(self, records):
        """The per-well positive/negative counts the Compare Wells columns print.

        Computed with :func:`raman.session.well_gate.gate_wells` — the SAME pure function the Gate and
        Counts table is painted from — at the SAME threshold and quantity that tab is currently
        applying (:meth:`GatePanel.gate_settings`). Two surfaces, one arithmetic, one threshold: a
        second implementation here would eventually print a percentage this experiment's own gate
        table contradicts, and the operator has no way to tell which of the two is wrong.

        Rows are keyed by the record's own ``well_id`` exactly as ``images`` is, and matched to the
        record they came from by position rather than by name — ``gate_wells`` returns one row per
        record in order, so a well whose id is blank in the record still gets ITS OWN row instead of
        colliding with another blank-id well under the empty-string key.

        With no threshold applied yet the positive/negative fields are DROPPED rather than passed
        along, so the view cannot print a count that was never asked for. The gate's own bookkeeping
        (how many cells there are, how many carry a reading) does not depend on a threshold and is
        kept, which is what lets the tab show the totals and say plainly that no threshold is set.
        """
        from raman.session.well_gate import gate_wells
        threshold, quantity = self._current_gate()
        try:
            gated = gate_wells([rec for _w, rec in records],
                               threshold=(0.0 if threshold is None else threshold),
                               quantity=quantity)
        except Exception:
            _logger.exception("could not count the compared wells against the gate")
            return None
        rows = {}
        for (well_id, rec), row in zip(records, gated["wells"]):
            if threshold is None:
                row = {k: v for k, v in row.items()
                       if k not in ("n_positive", "n_negative", "pct_positive", "pct_negative")}
            rows[str(rec.get("well_id", "")) or well_id] = row
        return {"threshold": threshold, "quantity": quantity, "wells": rows}

    def _gate_settings_for_trends(self):
        """The gate the Trends tab plots at: whatever Gate and Counts is applying, or ``None``.

        Read through :meth:`_current_gate`, the one place this panel learns the threshold, so the
        bars, the Compare Wells columns and the gate table are all painted from one number. A
        ``None`` threshold is handed on as ``None`` rather than as a zero: Trends refuses to plot
        without a gate, and a zero would be a threshold nobody set.
        """
        threshold, quantity = self._current_gate()
        if threshold is None:
            return None
        return {"threshold": threshold, "quantity": quantity}

    # --- the Figure Board tab's reads -----------------------------------------
    #
    # The board reads WHOLE view records, thumbnails included, because it draws pictures; the gate
    # and Trends read the per-cell columns alone. Two readers, two costs, and the expensive one is
    # only paid by the tab that needs the pixels.

    def _board_wells(self):
        """Every well that has a saved record, in plate order, and where each record is.

        The path snapshot is taken HERE, on the main thread, and REPLACED as a whole rather than
        edited in place. The board reads its records on a worker thread, and this is what lets that
        thread take a consistent copy without walking the experiment container from off the main
        thread. A worker either sees the previous snapshot or the new one, never a half written one.
        """
        exp = self._get_experiment()
        found, bundles = {}, {}
        for wid in plate_well_ids(exp):
            handle = exp.wells.get(wid)
            path = getattr(handle, "view_path", None) if handle is not None else None
            if path and os.path.exists(str(path)):
                found[wid] = str(path)
                bundles[wid] = getattr(handle, "bundle_path", None)
        self._board_paths = found
        self._board_bundles = bundles
        return list(found)

    def _board_records(self, well_ids):
        """``[(well_id, view record)]`` with the thumbnails, for the wells the board is drawing.

        Runs on a WORKER thread: it touches no Qt, no panel state beyond the path snapshot above,
        and no widget. A record that cannot be read is left out rather than raised, and the board
        names the wells it did not get.

        Each record is handed over with its colours' alignment offsets (``fl_offsets``), which it does
        not hold, so the board can draw its thumbnail under the rings as the export will.
        """
        from raman.session.figure_board import bundle_fl_offsets
        from raman.session.well_view import read_view_record
        paths, bundles = self._board_paths, self._board_bundles
        out = []
        for wid in well_ids:
            path = paths.get(str(wid))
            if not path:
                continue
            try:
                record = read_view_record(path)
                record["fl_offsets"] = bundle_fl_offsets(bundles.get(str(wid)))
                out.append((str(wid), record))
            except Exception:
                _logger.debug("could not read the view record for %s", wid, exc_info=True)
        return out

    def _board_export_loader(self):
        """A full resolution reader over this experiment's folder, or ``None`` if it has none.

        ``None`` is a real state and the board says so rather than offering an export it cannot
        perform: an experiment built in memory by a test, or one that has never been saved, has no
        bundles to re-read and the board can only ever show its thumbnails.

        Resolved ONCE, when the panel is built, and deliberately not re-read per export. This whole
        panel is rebuilt on every entry into Experiment mode, and adopting an experiment (Open, or a
        Save As that copies the folder) routes through that same entry, so the loader cannot outlive
        the experiment it was made for. Re-reading the folder per panel would be worse, not better:
        an export streams one well at a time over minutes, so a folder that changed halfway would
        put two experiments' wells into one figure instead of failing.
        """
        folder = getattr(self._get_experiment(), "folder", None)
        if not folder:
            return None
        from raman.session.figure_board import bundle_panel_loader
        return bundle_panel_loader(str(folder))

    def _stored_gate(self):
        """The gate this experiment was opened on, or ``None`` if it was never gated.

        ``None`` leaves the panel on its own shipped defaults, which is what a stand-in container in
        a test wants and what a build with no gate in its experiment would get.

        ``gate_is_set`` is asked FIRST, and the distinction is load-bearing. ``gate_settings`` always
        returns a complete dict, filling in the shipped defaults for an experiment nobody has gated,
        so it cannot tell "never set" from "set, to the default". The panel needs that apart: a
        RESTORED gate is a number the operator chose and it must reach the Compare Wells tab before
        the Gate tab has ever been shown, whereas a shipped default must not, or the comparison would
        print positive and negative counts against a threshold nobody set.
        """
        exp = self._get_experiment()
        read = getattr(exp, "gate_settings", None)
        if read is None:
            return None
        was_set = getattr(exp, "gate_is_set", None)
        try:
            if callable(was_set) and not was_set():
                return None
            return read()
        except Exception:
            _logger.debug("this experiment container will not report a gate", exc_info=True)
            return None

    def _on_gate_applied(self, settings):
        """Record on the experiment the gate the Gate and Counts tab just applied.

        This is the whole reason the on-disk gate can be trusted. Nothing else in the app calls
        ``set_gate_settings``: before this existed the index still carried a "gate" key on every
        write, so every experiment.json claimed the shipped default whatever the operator had set,
        and a reader could not tell a gate of 1000 from a gate nobody ever applied.

        Marks the experiment dirty only when the gate actually MOVED (``set_gate_settings`` reports
        that), so merely opening the tab does not invent an unsaved change — except the first time,
        which genuinely does change the record from "no gate applied" to "this one".
        """
        exp = self._get_experiment()
        write = getattr(exp, "set_gate_settings", None)
        if write is None:
            return
        try:
            changed = write(threshold=settings["threshold"], quantity=settings["quantity"],
                            selected_only=settings["selected_only"],
                            wells=settings.get("wells"))
        except Exception:
            _logger.exception("could not record the gate on the experiment")
            return
        if changed and self._on_dirty is not None:
            self._on_dirty()

    def _gate_records(self, selected_only=False):
        """Per-cell tables for the wells a gate should cover, images excluded.

        Wells with no record are skipped silently — they have never been saved, so there is nothing
        to count and nothing to warn about. A well whose record exists but holds no readings is kept,
        because the gate reports it as measured-nothing rather than pretending it is not there.

        ``selected_only`` reads the plate's own selection, the near-black rings, which is exactly
        what the checkbox that sets it says it does. It used to ask the plate for ``selected_ids()``,
        a method no plate has ever had — the guard around it was therefore always false and the
        narrowed gate silently counted all 24 wells while the tick box claimed otherwise. Measured
        before the fix: A1 selected, ``selected_only=True``, 24 wells asked for.

        THE CAPTURE'S MEASURED PIXEL SIZE IS RESOLVED HERE, when the record is read, because this is the
        table's one record supply (the gate tab and the trends tab share it). A record's ``um_per_px`` is
        written only when a well is SAVED: all 15 records in Herb's real folder carry ``NaN``, nothing in
        the app rewrites them, and the table therefore reported every well of one capture at the
        objective's 0.754884 — A5 included, whose own bundle reports 1.5182 and 4.04x the median area
        (review finding, 2026-09-23). ``capture_scale.record_with_capture_fit`` fills it in only where the
        record states none of its own, joins on the BUNDLE's shared capture, and names the well that
        measured it, so the Pixel Size From column never says "the landmark fit" for a well that has none.
        """
        from raman.session.capture_scale import record_with_capture_fit
        from raman.session.well_view import read_view_obs
        exp = self._get_experiment()
        plate = getattr(self, "_plate", None)
        wanted = (list(plate.selected_wells) if selected_only and plate is not None
                  else list(plate_well_ids(exp)))
        out = []
        for wid in wanted:
            handle = exp.wells.get(wid)
            path = getattr(handle, "view_path", None) if handle is not None else None
            if not path or not os.path.exists(str(path)):
                continue
            try:
                out.append(record_with_capture_fit(read_view_obs(str(path)), exp, well_id=wid))
            except Exception:
                _logger.debug("could not read the view record for %s", wid, exc_info=True)
        return out

    # --- the Time Course tab --------------------------------------------------
    #
    # An experiment runs for days, and things happen to it on the way. The MODEL
    # (raman.session.timeline) holds the numbered days, their real dates, and the events with their
    # scopes; everything here is entry and display over it. The line at the foot of the tab is the
    # model being asked the question that actually matters — what day is this well on, and did it
    # come off the plate early — so the tab is never the only thing that knows the answer.

    def _timeline(self):
        """The experiment's timeline, always a real one.

        A container built before this feature existed carries no ``timeline`` attribute at all, and
        the tab has to open on it rather than fall over. The empty timeline is attached back onto the
        container when it will take one, so a day added here is added to the experiment and not to a
        temporary object that is discarded on the next refresh.
        """
        exp = self._get_experiment()
        tl = getattr(exp, "timeline", None)
        if tl is None:
            tl = Timeline()
            try:
                exp.timeline = tl
            except Exception:                    # a stand-in container that will not take one
                _logger.debug("this experiment container will not hold a timeline", exc_info=True)
        return tl

    def _build_timeline_tab(self):
        """The tab's permanent furniture: the rule for dates, the two entry forms, the message line,
        the scrolling list of days, and the per-well answer underneath."""
        self._timeline_host = QWidget()
        v = QVBoxLayout(self._timeline_host)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)

        # The harvest sentence is here as well as on the combo because the two are read at different
        # moments: this is read once on arriving at the tab, the tooltip at the moment of choosing.
        # Recorded on the wrong row the mistake is silent — see _build_add_event_box.
        intro = QLabel("Day 0 is the start of the experiment. Every day carries its own date, so the "
                       "gap between two days does not have to be one day. " + WHEN_HELP
                       + " Events with a time are listed by the clock, and events with no time are "
                         "listed first, in the order they were entered."
                         " Harvest is the one event that ends a well's time course. A well harvested "
                         "on Day 5 stays a Day 5 sample while the plate runs on.")
        intro.setWordWrap(True)
        intro.setStyleSheet(f"color:{_MUTED}; font-size:12px;")
        v.addWidget(intro)

        forms = QWidget()
        fl = QHBoxLayout(forms)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(10)
        # Add Day and Change Date STACKED rather than in a third column: they are the same subject
        # and the pane is only so wide, so a third box beside the other two would push the event
        # form off the edge.
        day_col = QWidget()
        dc = QVBoxLayout(day_col)
        dc.setContentsMargins(0, 0, 0, 0)
        dc.setSpacing(6)
        dc.addWidget(self._build_add_day_box())
        dc.addWidget(self._build_change_date_box())
        dc.addStretch(1)
        fl.addWidget(day_col)
        fl.addWidget(self._build_add_event_box())
        fl.addStretch(1)
        v.addWidget(forms)

        self._timeline_msg = QLabel()
        self._timeline_msg.setWordWrap(True)
        self._timeline_msg.setVisible(False)
        v.addWidget(self._timeline_msg)

        # Dates that run backwards against their numbers. Shown, never enforced: an operator entering
        # Day 7 before Day 6 passes through that state on the way to a correct timeline.
        self._timeline_warn = QLabel()
        self._timeline_warn.setWordWrap(True)
        self._timeline_warn.setStyleSheet(f"color:{_UNSAVED_FG}; background:{_UNSAVED_BG}; "
                                          f"font-size:12px; padding:4px 8px; border-radius:3px;")
        self._timeline_warn.setVisible(False)
        v.addWidget(self._timeline_warn)

        self._timeline_body = QWidget()
        body = QVBoxLayout(self._timeline_body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(6)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(self._timeline_body)
        v.addWidget(area, 1)

        self._timeline_well_lbl = QLabel()
        self._timeline_well_lbl.setWordWrap(True)
        self._timeline_well_lbl.setStyleSheet(f"color:{_INK}; font-size:12px; font-weight:600;")
        v.addWidget(self._timeline_well_lbl)

        self._refresh_timeline()
        return self._timeline_host

    def _build_add_day_box(self):
        """Day number and date, stacked in a form. The date's rule is on the field itself as well as
        in the note above, because that is where it is needed at the moment of typing.

        One box takes the date AND the optional time, because the operator writes them together.
        """
        box = QGroupBox("Add Day")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        self._day_num_edit = QLineEdit()
        self._day_num_edit.setValidator(QIntValidator(0, 9999, self._day_num_edit))
        self._day_num_edit.setFixedWidth(_NUM_FIELD_W)
        self._day_num_edit.setToolTip("Leave this empty to add the next day in sequence.")
        form.addRow("Day Number:", self._day_num_edit)
        self._day_date_edit = QLineEdit()
        self._day_date_edit.setFixedWidth(_FIELD_W)
        self._day_date_edit.setPlaceholderText("7-4-26 1:27 PM")
        self._day_date_edit.setToolTip(WHEN_HELP)
        self._day_date_edit.returnPressed.connect(self._on_add_day)
        form.addRow("Date:", self._day_date_edit)
        self._add_day_btn = QPushButton("Add Day")
        self._add_day_btn.setStyleSheet(_PRIMARY_BTN_QSS)
        self._add_day_btn.clicked.connect(self._on_add_day)
        form.addRow("", self._add_day_btn)
        return box

    def _build_change_date_box(self):
        """Move a day that is already on the timeline to another date, and to another time or none.

        This box exists because a refusal pointed at nothing. Adding a day that is already there is
        refused with "Day 5 is already on this timeline. Change its date instead." — advice the tab
        could not take: the model has carried ``set_day_date`` all along and no control called it, so
        the only way to correct a mistyped date was to remove the day, which takes every event
        recorded on it as well.
        """
        box = QGroupBox("Change Date")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        self._change_day_combo = QComboBox()
        self._change_day_combo.wheelEvent = lambda e: e.ignore()
        self._change_day_combo.setMinimumWidth(_FIELD_MIN_W)
        self._change_day_combo.currentIndexChanged.connect(self._on_change_day_picked)
        form.addRow("Day:", self._change_day_combo)
        self._change_date_edit = QLineEdit()
        self._change_date_edit.setFixedWidth(_FIELD_W)
        self._change_date_edit.setPlaceholderText("7-4-26 1:27 PM")
        self._change_date_edit.setToolTip(
            "The day's new date, and its time if it has one. Leave the time out to clear it. "
            + WHEN_HELP)
        self._change_date_edit.returnPressed.connect(self._on_change_date)
        form.addRow("Date:", self._change_date_edit)
        self._change_date_btn = QPushButton("Change Date")
        self._change_date_btn.setToolTip(
            "Move the chosen day to this date. The events recorded on it stay where they are.")
        self._change_date_btn.clicked.connect(self._on_change_date)
        form.addRow("", self._change_date_btn)
        return box

    def _build_add_event_box(self):
        box = QGroupBox("Add Event")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        self._event_day_combo = QComboBox()
        self._event_day_combo.wheelEvent = lambda e: e.ignore()
        self._event_day_combo.setMinimumWidth(_FIELD_MIN_W)
        form.addRow("Day:", self._event_day_combo)
        self._event_kind_combo = QComboBox()
        self._event_kind_combo.wheelEvent = lambda e: e.ignore()
        for kind in EVENT_KINDS:
            self._event_kind_combo.addItem(EVENT_KIND_LABELS[kind], kind)
        self._event_kind_combo.setMinimumWidth(_FIELD_MIN_W)
        # The one entry in this list that is not just a label. Harvest ENDS a well's time course
        # (raman.session.timeline), and the rule lived only in that module's source. Measured on the
        # operator's own workflow — "Day 5, A1/A3/A5 fixed for SA-beta-gal" on a plate running to
        # Day 9 — recording it as Fixation puts A1 on Day 9, eleven days from Day 0, and hands it a
        # Day 9 media change it never saw; recording the same act as Harvest puts it on Day 5, seven
        # days from Day 0. Four day-numbers apart, from two adjacent rows of a dropdown that both
        # describe what was done, with no error, no warning and no log line. The rule belongs where
        # the choice is made.
        self._event_kind_combo.setToolTip(
            "What happened on this day. Harvest is the only one that ends a well's time course. A "
            "harvested well stays on its harvest day while the plate runs on, and plate-wide events "
            "after that day no longer apply to it. Fixation, Imaging and Note record what you did "
            "and leave the well running with the plate, so choose Harvest for the day a well came "
            "off the plate.")
        form.addRow("What Happened:", self._event_kind_combo)
        self._event_scope_combo = QComboBox()
        self._event_scope_combo.wheelEvent = lambda e: e.ignore()
        for label, scope in _TIMELINE_SCOPES:
            self._event_scope_combo.addItem(label, scope)
        self._event_scope_combo.setToolTip(
            "All Wells covers the whole plate. Selected Wells covers exactly the wells selected on "
            "the plate beside this tab.")
        self._event_scope_combo.setMinimumWidth(_FIELD_MIN_W)
        form.addRow("Applies To:", self._event_scope_combo)
        # Optional, and left empty on purpose most of the time. A day's events are usually recorded
        # as "this happened on Day 5"; a time is worth having when two of them happened in one day
        # and the order matters, which is the only thing it changes.
        self._event_time_edit = QLineEdit()
        self._event_time_edit.setFixedWidth(_FIELD_W)
        self._event_time_edit.setPlaceholderText("1:27 PM")
        self._event_time_edit.setToolTip(
            TIME_HELP + " Events with a time are listed by the clock, and events with no time are "
                        "listed first, in the order they were entered.")
        self._event_time_edit.returnPressed.connect(self._on_add_event)
        form.addRow("Time:", self._event_time_edit)
        self._event_note_edit = QLineEdit()
        self._event_note_edit.setFixedWidth(_FIELD_W)
        self._event_note_edit.setPlaceholderText("Optional")
        self._event_note_edit.returnPressed.connect(self._on_add_event)
        form.addRow("Note:", self._event_note_edit)
        self._add_event_btn = QPushButton("Add Event")
        self._add_event_btn.setStyleSheet(_PRIMARY_BTN_QSS)
        self._add_event_btn.clicked.connect(self._on_add_event)
        form.addRow("", self._add_event_btn)
        return box

    # --- Time Course: refresh -------------------------------------------------
    def _refresh_timeline(self):
        """Redraw everything the tab shows from the model. Cheap (a handful of days), and the one
        path every change goes through, so the picture cannot drift from what is stored."""
        if getattr(self, "_timeline_body", None) is None:
            return
        tl = self._timeline()
        self._day_num_edit.setPlaceholderText(str(self._next_day_number(tl)))
        self._refresh_day_combos(tl)
        self._rebuild_timeline_list(tl)
        problems = tl.date_order_problems()
        self._timeline_warn.setText(" ".join(problems))
        self._timeline_warn.setVisible(bool(problems))
        self._refresh_timeline_well()

    @staticmethod
    def _next_day_number(tl):
        last = tl.last_day_number()
        return 0 if last is None else last + 1

    def _refresh_day_combos(self, tl):
        """Restate the days BOTH day selectors offer, keeping each one's choice if it survived.

        Falls to the LAST day rather than the first when there is no choice to keep: a day is usually
        added and then written on, so the day just created is the one wanted next.

        Signals stay blocked across the rebuild so the Change Date field is filled once, from the
        choice that survived, rather than once per intermediate index Qt walks through while the list
        is being cleared and refilled.
        """
        for combo in (self._event_day_combo, self._change_day_combo):
            keep = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            for day in tl.ordered_days():
                combo.addItem(f"Day {day.number} · {format_when(day.date, day.time)}", day.number)
            index = combo.findData(keep) if keep is not None else -1
            combo.setCurrentIndex(index if index >= 0 else combo.count() - 1)
            combo.blockSignals(False)
        self._on_change_day_picked()

    def _on_change_day_picked(self):
        """Put the chosen day's own date into the Change Date field.

        Prefilled rather than blank, and written month-first with a four digit year, so that what is
        shown is both the current answer and something the parser accepts: a field prefilled with
        "July 4, 2026" could not be submitted unchanged. An operator correcting the time alone edits
        the end of the line instead of retyping the date and risking a new typo in it.

        A prefill NEVER overwrites typing in progress. The whole tab redraws on every entry and every
        return to it, so a half-typed date would otherwise be wiped by adding an event next door or by
        stepping over to the plate and back. The last text this method wrote is remembered; anything
        else in the box is the operator's and is left alone until they choose a different day.
        """
        edit = getattr(self, "_change_date_edit", None)
        if edit is None:
            return
        number = self._change_day_combo.currentData()
        day = self._timeline().day(number) if number is not None else None
        text = operator_when_text(day.date, day.time) if day is not None else ""
        was_day, was_text = getattr(self, "_change_prefill", (None, ""))
        if was_day == number and edit.text() != was_text:
            return                               # typed over since we filled it: it is theirs
        edit.setText(text)
        self._change_prefill = (number, text)

    def _rebuild_timeline_list(self, tl):
        lay = self._timeline_body.layout()
        while lay.count():
            item = lay.takeAt(0)
            old = item.widget()
            if old is not None:
                # Reparent BEFORE deleteLater, or the previous list stays painted at its last
                # geometry underneath the new one until the event loop next spins.
                old.setParent(None)
                old.deleteLater()
        days = tl.ordered_days()
        if not days:
            lay.addWidget(self._timeline_muted(
                "No days yet. Add Day 0 with the date the experiment started."))
            lay.addStretch(1)
            return
        for day in days:
            lay.addWidget(self._build_day_card(day))
        lay.addStretch(1)

    @staticmethod
    def _timeline_muted(text):
        note = QLabel(str(text))
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{_MUTED}; font-size:12px; border:none; background:transparent;")
        return note

    def _build_day_card(self, day):
        card = QFrame()
        # Scoped to the frame by object name. An unprefixed rule set on a parent applies to its
        # children too, so a bare "border: 1px solid" here would put a box round every label and
        # button inside the card as well.
        card.setObjectName("tl_day_card")
        card.setStyleSheet(f"#tl_day_card {{ background:#FFFFFF; border:1px solid {_HAIRLINE}; "
                           f"border-radius:6px; }}")
        v = QVBoxLayout(card)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(4)
        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        title = QLabel(f"Day {day.number} · {format_when(day.date, day.time)}")
        title.setStyleSheet(f"color:{_INK}; font-size:13px; font-weight:600; border:none; "
                            f"background:transparent;")
        hl.addWidget(title)
        hl.addStretch(1)
        drop = QPushButton("Remove Day")
        drop.setToolTip("Remove this day and everything recorded on it.")
        drop.clicked.connect(lambda _c=False, n=day.number: self._on_remove_day(n))
        hl.addWidget(drop)
        v.addWidget(head)
        if not day.events:
            v.addWidget(self._timeline_muted("Nothing recorded on this day yet."))
        for index, event in enumerate(day.events):
            v.addWidget(self._build_event_row(day.number, index, event))
        return card

    def _build_event_row(self, number, index, event):
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(8)
        text = QLabel(self._event_sentence(event))
        text.setWordWrap(True)
        text.setStyleSheet("border:none; background:transparent;")
        rl.addWidget(text, 1)
        drop = QPushButton("Remove")
        drop.setToolTip("Remove this event.")
        drop.clicked.connect(lambda _c=False, n=number, i=index: self._on_remove_event(n, i))
        rl.addWidget(drop, 0)
        return row

    @staticmethod
    def _event_sentence(event):
        """One line for one event: what happened, which wells it touched, and the operator's note.

        The wells are NAMED rather than counted. "3 wells" would leave the operator checking which
        three against a plate they cannot see from the list, and the whole point of a scoped event is
        which wells it was.

        An event with no time says nothing about the clock. Printing "12:00 AM" for it would put a
        number on screen that nobody entered, and the operator has no way to tell that from a
        midnight they did.
        """
        who = "All wells" if event.scope == SCOPE_PLATE else ", ".join(event.wells)
        clock = format_time(event.time)
        what = event_kind_label(event.kind)
        line = f"{what} at {clock}. {who}." if clock else f"{what}. {who}."
        return f"{line} {event.note}" if event.note else line

    def _refresh_timeline_well(self):
        """The model, asked about the wells selected on the plate. This is the tab's reason to exist:
        a timeline that can be drawn but not queried is decoration."""
        label = getattr(self, "_timeline_well_lbl", None)
        if label is None:
            return
        wells = self._plate.selected_wells if getattr(self, "_plate", None) is not None else []
        if not wells:
            label.setText("Select a well on the plate to see where it is in the time course.")
            return
        tl = self._timeline()
        lines = [tl.describe_well(w) for w in wells[:_TIMELINE_WELL_LINES]]
        if len(wells) > _TIMELINE_WELL_LINES:
            lines.append(f"{len(wells) - _TIMELINE_WELL_LINES} more wells are selected.")
        label.setText("  ".join(lines))

    # --- Time Course: entry ---------------------------------------------------
    def _say_timeline(self, text, *, ok):
        """Report what an entry did, where the operator is looking. A refusal reads differently AND
        is coloured differently, because colour alone is not a message and words alone are skimmed."""
        self._timeline_msg.setText(str(text))
        self._timeline_msg.setStyleSheet(
            f"color:{_SAVED_FG}; font-size:12px;" if ok else
            f"color:{_UNSAVED_FG}; background:{_UNSAVED_BG}; font-size:12px; font-weight:600; "
            f"padding:4px 8px; border-radius:3px;")
        self._timeline_msg.setVisible(True)

    def _on_add_day(self):
        """Add a numbered day at a typed date, with the clock time if one was typed after it. An
        unreadable date or time is REFUSED and said out loud, never guessed at — see
        raman.session.timeline.parse_operator_when for why."""
        tl = self._timeline()
        typed = self._day_num_edit.text().strip()
        number = typed if typed else self._next_day_number(tl)
        try:
            day = tl.add_day(number, self._day_date_edit.text())
        except (DateFormatError, ValueError) as exc:
            self._say_timeline(str(exc), ok=False)
            return
        self._day_num_edit.clear()
        self._day_date_edit.clear()
        self._refresh_timeline()
        self._say_timeline(f"Added Day {day.number}, {format_when(day.date, day.time)}.", ok=True)
        self._fire_dirty()

    def _on_change_date(self):
        """Move an existing day to another date. The events recorded on it stay where they are.

        The alternative before this existed was Remove Day and Add Day, which takes every event on
        the day with it — a mistyped date cost the whole day's record.
        """
        tl = self._timeline()
        number = self._change_day_combo.currentData()
        if number is None:
            self._say_timeline("Add a day first, then you can change its date.", ok=False)
            return
        try:
            day = tl.set_day_date(number, self._change_date_edit.text())
        except (DateFormatError, ValueError) as exc:
            self._say_timeline(str(exc), ok=False)
            return
        self._refresh_timeline()
        self._say_timeline(f"Day {day.number} is now {format_when(day.date, day.time)}.", ok=True)
        self._fire_dirty()

    def _on_add_event(self):
        """Record an event on a day, scoped to the whole plate or to the wells selected on it."""
        tl = self._timeline()
        number = self._event_day_combo.currentData()
        if number is None:
            self._say_timeline("Add a day first, then record what happened on it.", ok=False)
            return
        scope = self._event_scope_combo.currentData()
        wells = self._plate.selected_wells if scope == SCOPE_WELLS else ()
        if scope == SCOPE_WELLS and not wells:
            self._say_timeline("Select the wells on the plate first, then add the event.", ok=False)
            return
        try:
            event = tl.add_event(number, self._event_kind_combo.currentData(),
                                 scope=scope, wells=wells, note=self._event_note_edit.text(),
                                 time=self._event_time_edit.text())
        except ValueError as exc:                 # DateFormatError for an unreadable time
            self._say_timeline(str(exc), ok=False)
            return
        self._event_note_edit.clear()
        self._event_time_edit.clear()
        self._refresh_timeline()
        self._say_timeline(f"Day {number}. {self._event_sentence(event)}", ok=True)
        self._fire_dirty()

    def _on_remove_day(self, number):
        if not self._timeline().remove_day(number):
            return
        self._refresh_timeline()
        self._say_timeline(f"Removed Day {number} and everything recorded on it.", ok=True)
        self._fire_dirty()

    def _on_remove_event(self, number, index):
        if not self._timeline().remove_event(number, index):
            return
        self._refresh_timeline()
        self._say_timeline(f"Removed one event from Day {number}.", ok=True)
        self._fire_dirty()

    # --- Time Course: read-only surfaces --------------------------------------
    def timeline_lines(self):
        """Every line the day list is currently DRAWING, read off the widgets.

        Read off the widgets on purpose. A surface that recomputed the sentences from the model would
        agree with the model by construction, and could not catch a list that was never rebuilt.
        """
        body = getattr(self, "_timeline_body", None)
        if body is None:
            return []
        return [w.text() for w in body.findChildren(QLabel) if w.text()]

    def timeline_message(self):
        """What the tab last said about an entry. Empty when it has said nothing.

        Read straight off the label rather than gated on ``isVisible``: a panel that has never been
        put on screen reports every widget invisible, so gating it there would make this surface
        return nothing at all under the offscreen platform and quietly pass every check on it.
        """
        label = getattr(self, "_timeline_msg", None)
        return label.text() if label is not None else ""

    def timeline_warning(self):
        """The dates-out-of-order note, or empty when there is nothing wrong. ``isVisibleTo`` rather
        than ``isVisible``, for the reason above."""
        label = getattr(self, "_timeline_warn", None)
        if label is None or not label.isVisibleTo(self._timeline_host):
            return ""
        return label.text()

    def timeline_well_line(self):
        """The per-well answer currently under the day list."""
        label = getattr(self, "_timeline_well_lbl", None)
        return label.text() if label is not None else ""

    def _build_left_pane(self):
        pane = QWidget()
        pane.setMinimumWidth(430)
        pane.setMaximumWidth(560)
        v = QVBoxLayout(pane)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)

        exp = self._get_experiment()
        # The plate's name is EDITABLE in place. It was a read-only label, so renaming meant creating
        # a new experiment; str() defensively, because the name arrives from a dialog and a bad one
        # must degrade to a bad label rather than take the tab down.
        name_row = QWidget()
        nr = QHBoxLayout(name_row)
        nr.setContentsMargins(0, 0, 0, 0)
        nr.setSpacing(6)
        nr.addWidget(QLabel("Plate Name:"))
        title = QLineEdit(str(exp.name) if exp.name else "")
        title.setObjectName("exp_title")
        title.setPlaceholderText("Name this plate")
        title.setToolTip("The name of this plate. Renaming here renames the experiment.")
        title.editingFinished.connect(self._on_rename_experiment)
        nr.addWidget(title, 1)
        v.addWidget(name_row)
        self._title_lbl = title

        # The plate's well grid (2026-10-21), changeable at any time; a change never renames a well.
        layout_row = QWidget()
        lr = QHBoxLayout(layout_row)
        lr.setContentsMargins(0, 0, 0, 0)
        lr.setSpacing(6)
        self._layout_lbl = QLabel(self._layout_text(exp))
        lr.addWidget(self._layout_lbl, 1)
        self._layout_btn = QPushButton("Change…")
        self._layout_btn.setToolTip("Set how many rows (letters) and columns (numbers) this plate has. "
                                    "Wells keep their names.")
        self._layout_btn.clicked.connect(self._on_change_layout)
        lr.addWidget(self._layout_btn, 0)
        v.addWidget(layout_row)

        # The save hint and the acquired-progress line both lived here and are gone on request: the
        # index is written on every edit, so "saving to …" said the same thing forever, and the
        # progress count duplicated what the plate itself shows in colour.
        self._save_lbl = QLabel()                    # retained: still the channel for a save FAILURE
        self._save_lbl.setWordWrap(True)
        self._save_lbl.setVisible(False)
        v.addWidget(self._save_lbl)

        # Color-by selector — paint the plate by status or any recorded categorical variable.
        cby = QWidget()
        cbl = QHBoxLayout(cby)
        cbl.setContentsMargins(0, 0, 0, 0)
        cbl.addWidget(QLabel("Color Wells By:"))
        self._color_combo = QComboBox()
        self._color_combo.addItem("Status", "Status")
        for k in _CATEGORICAL_KEYS:
            self._color_combo.addItem(_pretty(k), k)
        for k in _NUMERIC_KEYS:
            self._color_combo.addItem(f"{_pretty(k)} (Gradient)", k)   # quantitative → sequential ramp
        self._color_combo.addItem("Fluorescence Measured", _FL_MEASURED_KEY)
        self._color_combo.wheelEvent = lambda e: e.ignore()
        self._color_combo.currentIndexChanged.connect(self._on_color_by_changed)
        cbl.addWidget(self._color_combo, 1)
        v.addWidget(cby)


        self._plate = self._make_plate(exp)
        # NO minimum height here any more. It was 310 px while the drawn plate needed 264 at this
        # pane's real width, and _plate_rect centres what it draws — so 46 px became blank widget,
        # split above and below the diagram. The widget now reports heightForWidth and is exactly the
        # plate, which is what puts the legend against the plate's bottom edge and the tool bar
        # against its top one.
        # The tools sit BESIDE the plate they act on, stacked, so the column reads as a small
        # toolbar attached to the thing it edits rather than another row of controls above it.
        with_tools = QWidget()
        wt = QHBoxLayout(with_tools)
        wt.setContentsMargins(0, 0, 0, 0)
        wt.setSpacing(6)
        wt.addWidget(self._plate, 1)
        wt.addWidget(self._build_tool_bar(), 0, Qt.AlignmentFlag.AlignTop)
        self._plate_row = wt                         # where Layout … Change swaps in the new plate

        # The plate and its legend are ONE block, tight, with the slack pushed below them. The legend
        # is read against the plate, so it belongs to the plate; before this it sat 37 px under the
        # diagram and 30 px over the "Add Multi-Well Capture" button, which made it look like a
        # caption for the button.
        self._legend = self._build_legend_container()
        plate_block = QWidget()
        pb = QVBoxLayout(plate_block)
        pb.setContentsMargins(0, 0, 0, 0)
        pb.setSpacing(2)
        pb.addWidget(with_tools)
        pb.addWidget(self._legend)
        v.addWidget(plate_block)

        # Kept as the channel for things the operator must ACT on ("select exactly one well…"), but no
        # longer echoes the current selection: the plate already shows which well is selected, and the
        # metadata is on screen beside it, so the line only restated what was visible.
        self._breadcrumb = QLabel("")
        self._breadcrumb.setWordWrap(True)
        self._breadcrumb.setStyleSheet(f"color:{_INK}; font-size:12px;")
        self._breadcrumb.setVisible(False)
        v.addWidget(self._breadcrumb)

        slides = self._build_slides_list()           # BEFORE the stretch (the Qt placement trap)
        if slides is not None:
            v.addWidget(slides)

        # "Add Well Images", "Open in Targeting" and "Compare Wells" are gone: clicking a well and
        # going to the Targeting Setup tab does the first two, the Compare Wells TAB beside the
        # parameter editor does the third, and a second route to the same place is one more thing to
        # explain. The setup button's guards live on in _on_setup_well for the menu path.
        v.addStretch(1)                              # all vertical slack in ONE place, below the group
        return pane

    def _make_plate(self, exp):
        """The plate widget on ``exp``'s grid, wired to this panel."""
        return _PlateWidget(
            well_ids=plate_well_ids(exp),
            layout=exp.layout,
            status_of=self._status_of,
            cluster_palette=self._cluster_palette,
            on_select=self._on_well_selected,
            on_open=self._maybe_open,
            on_paint=self._on_paint_well,
            on_paint_end=self._on_paint_stroke_end,
            on_compare_pick=self._on_compare_pick,
        )

    @staticmethod
    def _layout_text(exp):
        return f"Layout: {exp.layout.describe()}"

    def _well_ids(self):
        """The open experiment's wells, row-major — the plate's reading order."""
        return plate_well_ids(self._get_experiment())

    def _on_change_layout(self):
        """Layout … Change: ask for a grid, refuse by name if it would leave out a well that holds
        anything (raman.session.experiment.change_layout), else redraw the plate on it and save."""
        exp = self._get_experiment()
        chosen = self._choose_layout(self.root, exp.layout)
        if chosen is None or chosen == exp.layout:
            return
        try:
            change_layout(exp, chosen)
        except LayoutRefused as exc:
            from raman.app import dialogs
            dialogs.warn(self.root, str(exc))
            return
        self._layout_lbl.setText(self._layout_text(exp))
        self._replace_plate(exp)
        self._fire_dirty()                           # a failed index write is shown, as for any edit

    def _replace_plate(self, exp):
        """Swap in a plate drawn on ``exp``'s grid, carrying across what the old one held wherever the new
        grid has it: the tool, the colouring, the selection (its primary well last) and the wells chosen to
        compare. When the selected well is gone the owner is told, so it does not go on opening it."""
        old = self._plate
        on_grid = set(plate_well_ids(exp))
        selected = [w for w in old.selected_wells if w in on_grid]
        primary = old.selected if old.selected in selected else (selected[-1] if selected else None)
        compare = [w for w in old.compare_wells if w in on_grid]
        new = self._make_plate(exp)
        self._plate_row.replaceWidget(old, new)
        old.setParent(None)
        old.deleteLater()
        self._plate = new
        new.set_tool(self._tool)
        self._apply_color_by()
        for w in compare:
            new.toggle_compare_well(w)
        self._on_compare_pick(new.compare_wells)    # the Compare tab restates the set, drawn or not
        if primary is None:
            self._on_well_selected(None)
            if self._on_select_well is not None:
                try:
                    self._on_select_well(None)
                except Exception:                    # a listener must never break the change
                    _logger.debug("on_select_well listener raised", exc_info=True)
            return
        order = [w for w in selected if w != primary] + [primary]
        new.select(order[0])
        for w in order[1:]:
            new._apply_click_selection(w, ctrl=True, shift=False)

    def _build_slides_list(self):
        """The experiment's slides — each slide's whole session the floppy kept — each with Open Slide.
        None when there are none (the page is then exactly as it was), or nothing to open them with."""
        exp = self._get_experiment()
        slides = dict(getattr(exp, "slides", None) or {})
        if self._on_open_slide is None or not slides:
            return None
        box = QGroupBox("Slides")
        box.setObjectName("exp_slides")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(4)
        for cap, entry in sorted(slides.items(), key=lambda kv: str((kv[1] or {}).get("saved") or ""),
                                 reverse=True):
            entry = entry or {}
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            wells = entry.get("wells") or []
            text = str(entry.get("bf_name") or cap)
            if entry.get("saved"):
                text += f" — saved {str(entry['saved']).replace('T', ' ')}"
            if wells:
                text += f", {len(wells)} well{'s' if len(wells) != 1 else ''}"
            lbl = QLabel(text)
            lbl.setWordWrap(True)
            lbl.setToolTip(f"{cap}: this slide's whole session — its well circles, its whole-slide "
                           f"segmentation, gates, points and any Raman loaded on it.")
            h.addWidget(lbl, 1)
            btn = QPushButton("Open Slide")
            btn.setObjectName(f"btn_open_slide_{cap}")
            btn.setToolTip("Open this slide's whole session in Targeting Setup, with no well open.")
            btn.clicked.connect(lambda _=False, c=cap: self._open_slide(c))
            h.addWidget(btn, 0)
            lay.addWidget(row)
        return box

    def _open_slide(self, capture_id):
        try:
            self._on_open_slide(capture_id)
        except Exception as exc:                     # never a dead click: say it where they look
            _logger.exception("could not open slide %s", capture_id)
            self._breadcrumb.setText(f"Could not open the slide — {exc}")
            self._breadcrumb.setVisible(True)

    def _on_paint_well(self, well_id, is_first):
        """One well touched by a paint or erase stroke.

        **Brush.** The well the stroke STARTS on is the source: its parameters are picked up, not
        overwritten. Every well the stroke then crosses inherits them — unless it already has
        parameters of its own, which the brush leaves alone. That asymmetry is the operator's: a
        brush that overwrote would make a mis-drag destructive, and the eraser is how you clear a
        well deliberately.

        **Eraser.** Clears a well's parameters outright, including wells that already have them —
        that is the whole point of it. It does NOT touch images or measurements: "reset to an empty
        well" means the metadata, and deleting a bundle from a drag would be unrecoverable.

        A well holding acquired Raman is skipped by BOTH tools. Its parameters describe measured
        spectra, and silently rewriting them from a neighbouring well — or blanking them — would
        leave real data with the wrong description or none at all. Reported rather than done.
        """
        exp = self._get_experiment()
        if is_first:
            self._paint_skipped = []
            self._paint_source = None
        if self._status_of(well_id) == "acquired":
            self._paint_skipped.append(well_id)
            self._announce_paint()
            return
        if self._tool == "paint":
            if is_first:
                self._paint_source = dict(getattr(exp.wells.get(well_id), "metadata", None) or {})
                self._announce_paint()
                return
            if not self._paint_source:
                return                                   # nothing picked up; a no-op, not an error
            if (getattr(exp.wells.get(well_id), "metadata", None) or {}):
                self._paint_skipped.append(well_id)      # already configured — the brush skips it
                self._announce_paint()
                return
            for key, value in self._paint_source.items():
                exp.set_field(well_id, key, value)
        else:                                            # erase
            handle = exp.wells.get(well_id)
            if not (getattr(handle, "metadata", None) or {}):
                return                                   # nothing to clear
            for key in list(handle.metadata):
                exp.set_field(well_id, key, None)
        self._refresh_after_paint(well_id)

    def _refresh_after_paint(self, well_id):
        """Repaint the plate and persist, after a well was painted or erased."""
        self._refresh_progress()
        self._apply_color_by()
        self._plate.refresh()
        # The one place a stroke is known to have WRITTEN something. Several paths through
        # _on_paint_well deliberately write nothing (the source well of a brush stroke, a well that
        # already has parameters, an acquired well, an erase over an empty well), and a stroke that
        # wrote nothing must not make the tab in front redraw itself. See _on_paint_stroke_end.
        self._stroke_wrote_anything = True
        if well_id == self._selected:
            self._refresh_editor()
        if self._on_dirty is not None:
            self._on_dirty()

    def _on_paint_stroke_end(self):
        """A paint or erase stroke was released. Bring the tab in front back into step with the plate.

        The plate is in the LEFT pane, so it is on screen whatever tab is on the right, and the brush
        is armed from beside it. Painting "Doxorubicin" across three wells while the Trends tab is in
        front therefore moves those wells between conditions underneath a bar chart that is still
        drawn from where they used to be, with nothing on screen saying so. That is the same failure
        the Compare Wells tab had against the gate, in the other direction: a surface stating
        something about the plate that the plate has stopped agreeing with.

        Once per STROKE, not once per well, and only when the stroke actually wrote something. Both
        are measured rather than assumed: regrouping the trend is 0.3 ms and could safely run per
        well, but redrawing the Figure Board is 52 ms over a 24 panel plate, so hanging it off the
        per-well callback would spend a third of a second redrawing pictures in the middle of a six
        well drag. Neither refresh touches the disk, so this cannot turn a drag into a read.
        """
        if not self._stroke_wrote_anything:
            return
        self._stroke_wrote_anything = False
        widget = self._right_tabs.currentWidget()
        if widget is self._trends_panel:
            # Regroup what is already in hand. The records did not change — a painted parameter is
            # not a measurement — so re-reading them off disk would be work for an answer that is
            # already known.
            self._trends_panel.recompute()
        elif widget is self._figure_board:
            # The board's panel labels are resolved through the same cascade the brush just wrote
            # into, so a board labelled by a field goes stale the moment a well is painted.
            self._figure_board.reload()

    def _announce_paint(self):
        """Say which wells a stroke declined to touch, so a brush that appears to do nothing is
        explained rather than mysterious."""
        if not self._paint_skipped:
            return
        names = ", ".join(self._paint_skipped[:8])
        more = "" if len(self._paint_skipped) <= 8 else f" and {len(self._paint_skipped) - 8} more"
        self._breadcrumb.setText(f"Left alone: {names}{more}. They are already set up, or they hold measurements.")
        self._breadcrumb.setVisible(True)

    def _on_tool_changed(self):
        """Brush, eraser and Choose Wells are mutually exclusive; none pressed means ordinary
        selection. Arming a paint tool un-arms the comparison picker, because one press on a well
        must never mean two different things."""
        if self._brush_btn.isChecked():
            self._tool = "paint"
        elif self._eraser_btn.isChecked():
            self._tool = "erase"
        else:
            self._tool = "select"
        if self._tool != "select":
            self._select_wells_btn.setChecked(False)
            self._refresh_compare_controls()
        self._plate.set_tool(self._tool)
        self._update_tool_breadcrumb()

    def _update_tool_breadcrumb(self):
        """Say what the plate is doing now that the armed tool has changed. EVERY path that arms or
        un-arms a tool ends here.

        It has to be every path, because the paint buttons are un-armed two different ways. Clicking
        one routes through :meth:`_on_tool_changed`; the well picker un-checks them with
        ``setChecked(False)``, which emits no ``clicked`` signal and so runs none of that. Measured
        before this method existed: arming the picker while the brush was on left "Drag across wells
        to copy the first well's parameters onto empty ones." on screen, and un-arming the picker
        left the same line up indefinitely — an instruction to drag at a moment when dragging does
        nothing, which is the inverse of the failure the picker's own disarm-on-leave prevents.

        With no tool armed the line goes back to the SELECTION, which owns it (see
        :meth:`_update_breadcrumb`) — not blanked, because a multi-well selection has something to
        say and blanking it here would hide it until the next click.
        """
        text = _TOOL_BREADCRUMB.get(self._tool)
        if text is None:
            self._update_breadcrumb(self._selected)
            return
        self._breadcrumb.setText(text)
        self._breadcrumb.setVisible(True)

    def _on_rename_experiment(self):
        """Commit an edited plate name onto the experiment.

        A blank name is REFUSED rather than stored: an unnamed plate is indistinguishable from a bug
        in every list that shows it, and the folder on disk keeps the old name regardless. The field
        is put back to what the experiment still says, so the interface never claims a rename that
        did not happen.
        """
        exp = self._get_experiment()
        typed = self._title_lbl.text().strip()
        current = str(getattr(exp, "name", "") or "")
        if not typed:
            self._title_lbl.setText(current)
            return
        if typed == current:
            return
        exp.name = typed
        if self._on_dirty is not None:
            self._on_dirty()

    def _build_tool_bar(self):
        """Brush and eraser, beside the plate they act on.

        Checkable and mutually exclusive: a tool that is armed changes what a drag DOES, so it has to
        be visible at a glance that one is. Neither pressed is ordinary selection.
        """
        bar = QWidget()
        h = QVBoxLayout(bar)                         # a column beside the plate, brush above eraser
        # The top margin is the plate's own border, so the brush's TOP EDGE lines up with the top
        # edge of the plate DIAGRAM rather than with the top of the widget that draws it. Measured
        # before this: the button sat 29 px above the diagram.
        h.setContentsMargins(0, int(_PlateWidget._MARGIN), 0, 0)
        h.setSpacing(4)
        self._brush_btn = QPushButton()
        self._brush_btn.setIcon(_brush_icon())
        self._brush_btn.setCheckable(True)
        self._brush_btn.setFixedWidth(34)
        self._brush_btn.setToolTip(
            "Copy one well's parameters onto others. Press a well to pick its parameters up, then "
            "drag across the wells to receive them. Wells that already have parameters are left "
            "alone. Use the eraser to clear those first.")
        self._eraser_btn = QPushButton()
        self._eraser_btn.setIcon(_eraser_icon())
        self._eraser_btn.setCheckable(True)
        self._eraser_btn.setFixedWidth(34)
        self._eraser_btn.setToolTip(
            "Clear parameters. Drag across wells to reset them, including wells that already have "
            "parameters. Images and measurements are kept.")
        for btn, other in ((self._brush_btn, "_eraser_btn"), (self._eraser_btn, "_brush_btn")):
            btn.clicked.connect(
                lambda checked, o=other: (getattr(self, o).setChecked(False) if checked else None,
                                          self._on_tool_changed()))
        h.addWidget(self._brush_btn)
        h.addWidget(self._eraser_btn)
        h.addStretch(1)
        return bar

    def _build_legend_container(self):
        box = QWidget()
        self._legend_layout = QHBoxLayout(box)
        self._legend_layout.setContentsMargins(0, 0, 0, 0)
        self._legend_layout.setSpacing(4)
        return box

    def _refresh_legend(self):
        """Show only the states some well is actually in.

        A legend entry for a state nothing on the plate has is not a key, it is clutter — and on a
        plate with three imaged wells and nothing measured, "Configured" and "Raman Acquired" were
        explaining colours that were nowhere to be seen. Only meaningful while the plate is coloured
        BY STATUS; the other colour-by modes build their own legend from their own values.
        """
        if getattr(self, "_color_by", "Status") != "Status":
            return
        exp = self._get_experiment()
        present = {exp.well_status_of(w) for w in plate_well_ids(exp)}
        self._set_legend([(text, _status_color(state)) for state, text in _STATUS_LEGEND
                          if state in present])

    def _set_legend(self, entries):
        """Repopulate the legend with ``[(label, rgba), ...]`` swatches, recording them for tests.

        The old swatches are REPARENTED before they are deleted. Taking a widget out of a layout
        leaves it a child of the container, still ``isVisibleTo`` it and still painted at its last
        geometry, and ``deleteLater`` only lands when the event loop next spins. Measured: the plate
        strip drew an orphaned blue swatch at the far LEFT of the legend, outside the centred pair,
        in every full screenshot, because the legend is rebuilt whenever the colour-by choice changes
        and each rebuild left the previous run's labels behind at their old x. Same bug class, same
        remedy, as _clear_comparison and _rebuild_timeline_list.
        """
        while self._legend_layout.count():
            item = self._legend_layout.takeAt(0)
            wdg = item.widget()
            if wdg is not None:
                wdg.setParent(None)
                wdg.deleteLater()
        self._legend_entries = []
        self._legend_layout.addStretch(1)            # ...and one after, so the row sits CENTRED
        for text, rgba in entries:
            if rgba is None:
                # A heading, not a key: the treatment agent a concentration legend is about. No
                # swatch, because it names the axis rather than one of its levels.
                head = QLabel(text)
                head.setStyleSheet(f"color:{_INK}; font-weight:600;")
                self._legend_layout.addWidget(head)
                self._legend_layout.addSpacing(8)
                self._legend_entries.append((text, None))
                continue
            r, g, b, _a = rgba
            swatch = QLabel()
            swatch.setFixedSize(12, 12)
            swatch.setStyleSheet(
                f"background-color: rgb({r},{g},{b}); border: 1px solid #7a7a7a; border-radius: 2px;")
            self._legend_layout.addWidget(swatch)
            self._legend_layout.addWidget(QLabel(text))
            self._legend_layout.addSpacing(8)
            self._legend_entries.append((text, (r, g, b, _a)))
        self._legend_layout.addStretch(1)

    # --- the right-pane parameter editor ------------------------------------
    def _build_right_pane(self):
        outer = QWidget()
        ov = QVBoxLayout(outer)
        ov.setContentsMargins(0, 0, 0, 0)
        ov.setSpacing(6)

        # Scope bar: where does an edit land? (the CSS-like cascade control.)
        scope_bar = QWidget()
        sb = QHBoxLayout(scope_bar)
        sb.setContentsMargins(0, 0, 0, 0)
        self._editor_heading = QLabel("Parameters")
        self._editor_heading.setStyleSheet(f"color:{_INK}; font-size:13px; font-weight:600;")
        sb.addWidget(self._editor_heading)
        sb.addStretch(1)
        sb.addWidget(QLabel("Editing scope:"))
        self._scope_combo = QComboBox()
        self._scope_combo.wheelEvent = lambda e: e.ignore()
        self._rebuild_scope_combo()                  # This Well / All Wells
        self._scope_combo.currentIndexChanged.connect(self._on_scope_changed)
        sb.addWidget(self._scope_combo)
        ov.addWidget(scope_bar)

        # Shown ONLY in plate scope — an unmistakable amber banner so a plate-wide edit is never a surprise.
        self._scope_banner = QLabel("Editing PLATE DEFAULTS. Every entry here applies to every well. "
                                    "Switch to “This Well” to override a single well.")
        self._scope_banner.setWordWrap(True)
        self._scope_banner.setStyleSheet("background:#FBF3DD; border-left:3px solid #C99A2E; "
                                         "color:#6B5A1E; padding:6px 10px; border-radius:4px;")
        self._scope_banner.setVisible(False)
        ov.addWidget(self._scope_banner)

        # The scrollable sectioned form, laid out in as many columns as the window allows.
        body = QWidget()
        bv = QVBoxLayout(body)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(10)
        sections = [self._build_section(section, rows) for section, rows in FIELD_SECTIONS]
        sections.append(self._build_derived_box())
        self._section_flow = _SectionFlow(sections)
        bv.addWidget(self._section_flow, 0, Qt.AlignmentFlag.AlignTop)
        bv.addStretch(1)

        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setWidget(body)
        ov.addWidget(sa, 1)
        return outer

    def _build_section(self, title, rows):
        box = QGroupBox(title)
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        # Rows size to their CONTENT. Growing them stretched each row widget to the group box's full
        # width, and the strip of row background left behind a short editor read as a second, greyed
        # field rather than as empty space — the "darker space to the right of the drop down boxes".
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        consumed = set()
        for key, label, kind, opts in rows:
            if key in consumed:
                continue                             # already drawn as another field's unit
            partner = _INLINE_UNIT.get(key)
            if partner and partner in _FIELD_BY_KEY:
                consumed.add(partner)
            form.addRow(f"{label}:", self._build_field_row(key, kind, opts, unit_key=partner))
        return box

    def _build_field_row(self, key, kind, opts, unit_key=None):
        """One editable field: [input] [unit?] [source badge]. The input writes into the container at the
        current scope; the badge shows plate/group provenance.

        ``unit_key`` puts a SECOND field — the unit that qualifies this one — on the same line. A
        concentration and its unit are one quantity; splitting them across two rows made the number
        readable as a bare figure, and left "Concentration Unit" sitting on its own row as though it
        were an independent property of the well.
        """
        row = QWidget()
        # Transparent, explicitly. The row sits inside a white group box but is a plain QWidget, so
        # it painted the panel's own grey wherever the editor did not cover it — which is the block
        # that appeared beside every input and behind every unit.
        row.setStyleSheet("background: transparent;")
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        if kind == "categorical":
            wdg = QComboBox()
            wdg.setEditable(True)
            wdg.addItem("")
            for o in (opts or ()):
                wdg.addItem(o)
            wdg.wheelEvent = lambda e: e.ignore()
            # Commit on a menu pick or when editing FINISHES — not on every keystroke (which would write
            # partial values, spam the dirty hook, and flash junk categories into a color-by legend).
            wdg.activated.connect(lambda _i, k=key: self._on_field_edit(k))
            wdg.lineEdit().editingFinished.connect(lambda k=key: self._on_field_edit(k))
        else:
            wdg = QLineEdit()
            if kind == "int":
                wdg.setValidator(QIntValidator(0, 1_000_000_000, wdg))
                wdg.setPlaceholderText("integer")
            elif kind == "float":
                wdg.setValidator(QDoubleValidator(0.0, 1e12, 4, wdg))
                wdg.setPlaceholderText("number")
            wdg.editingFinished.connect(lambda k=key: self._on_field_edit(k))
        # Cap the editor instead of letting it grow. Every value here is short — a passage number, a
        # volume, a stain name — so a field spanning the whole pane made "6" look like a paragraph and
        # pushed the source badge far from the value it describes.
        # ONE width for every editor in the form, numeric or not. Different widths per type made the
        # right-hand edges ragged down a column, and the leftover row space behind a short editor
        # showed as a darker strip that read as a disabled second field rather than as nothing.
        wdg.setFixedWidth(_FIELD_W)
        rl.addWidget(wdg, 0)
        if kind == "float" and isinstance(opts, str):
            unit = QLabel(opts)
            unit.setStyleSheet(f"color:{_MUTED}; background: transparent;")
            rl.addWidget(unit)
        if unit_key:
            rl.addWidget(self._build_unit_editor(unit_key))
        # A fixed gap, not a stretch: a stretch pushed the badge to the pane's right edge and left a
        # band of empty row between the value and its provenance mark.
        rl.addSpacing(8)
        badge = QLabel("—")
        badge.setFixedWidth(40)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rl.addWidget(badge)
        self._field_inputs[key] = (wdg, kind)
        self._source_badges[key] = badge
        return row

    def _build_unit_editor(self, key):
        """The compact unit selector that rides alongside its quantity.

        Registered in ``_field_inputs`` under its own key, so refresh, editing and the cascade treat
        it exactly like any other field — it has simply lost its own row. Deliberately given NO source
        badge: two badges on one line would say less than one, and a unit that disagrees in
        provenance with the number it qualifies is not a case worth a permanent column.
        """
        _label, _kind, opts = _FIELD_BY_KEY[key]
        wdg = QComboBox()
        wdg.setEditable(True)
        wdg.addItem("")
        for o in (opts or ()):
            wdg.addItem(o)
        wdg.setMaximumWidth(_UNIT_FIELD_W)
        wdg.wheelEvent = lambda e: e.ignore()
        wdg.activated.connect(lambda _i, k=key: self._on_field_edit(k))
        wdg.lineEdit().editingFinished.connect(lambda k=key: self._on_field_edit(k))
        self._field_inputs[key] = (wdg, "categorical")
        return wdg

    def _build_derived_box(self):
        box = QGroupBox("Derived")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self._derived_density = QLabel("—")
        self._derived_density.setStyleSheet(f"color:{_MUTED};")
        form.addRow("Cells / cm²:", self._derived_density)
        # What the number was divided from, or why there is none (raman.session.well_area).
        self._derived_basis = QLabel("cells kept in the well circle ÷ the circle's measured area")
        self._derived_basis.setWordWrap(True)
        self._derived_basis.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        form.addRow("", self._derived_basis)
        return box

    # --- field read/write ---------------------------------------------------
    @staticmethod
    def _read_widget(wdg, kind):
        """Read a field widget → the value to store. Empty clears the field. A non-empty but unparseable
        numeric returns the ``_KEEP`` sentinel (the edit is IGNORED, prior value kept) — NEVER a silent
        clear. A decimal comma is accepted ('1,5' → 1.5) so a European-locale entry does not vanish."""
        if kind == "categorical":
            return wdg.currentText().strip()
        text = wdg.text().strip()
        if text == "":
            return ""
        if kind in ("int", "float"):
            norm = text.replace(",", ".")            # accept a decimal comma; never lose the value
            try:
                return int(norm) if kind == "int" else float(norm)
            except ValueError:
                return _KEEP                          # keep the prior value rather than clearing
        return text

    @staticmethod
    def _set_widget_value(wdg, kind, value):
        """Programmatically show ``value`` WITHOUT firing the edit signal (block during refresh)."""
        wdg.blockSignals(True)
        try:
            if kind == "categorical":
                wdg.setCurrentText("" if value is None else str(value))
                editor = wdg.lineEdit()
            else:
                wdg.setText("" if value is None else str(value))
                editor = wdg
            # Show the START of a value too long for the field. A QLineEdit leaves the cursor at the
            # end after setText, so it scrolls, and the visible text becomes a misleading tail —
            # "Complete DMEM" reading as "te DMEM". A value must never be shown as a different value.
            if editor is not None:
                editor.setCursorPosition(0)
        finally:
            wdg.blockSignals(False)

    def _set_source_badge(self, key, mode, info):
        """Show where a field's value comes from. ``mode`` is the EDIT scope: in 'well' (display) mode
        ``info`` is the resolved provenance ('well'/'plate'/''); in 'plate' mode it is a bool (is the
        field set directly there).

        A well's OWN value shows nothing — on a per-well sheet that is every row. What is marked is a
        value inherited from the plate, where an edit overrides something shared by all 24. The named
        well-group tier that used to sit between them was removed 2026-07-27.
        """
        badge = self._source_badges.get(key)
        if badge is None:
            return
        text = ""
        if mode == "plate":
            if info:
                text, pal, tip = "set", _BADGE_PLATE, "Set as a plate default (all wells)"
        elif info == "well":
            text, pal, tip = "well", _BADGE_WELL, "This well's own override"
        elif info == "plate":
            text, pal, tip = "plate", _BADGE_PLATE, "Inherited from the plate default"
        if not text:                                 # unset → nothing to say
            badge.setText("")
            badge.setStyleSheet("")
            badge.setToolTip("")
            badge.setVisible(False)
            return
        if text == "well":
            # The unremarkable case, and on a per-well sheet it is EVERY row. HIDDEN, not merely
            # emptied: an empty label still occupies its slot and paints the panel background, which
            # is the grey block that appeared to the right of every input. What stays visible is the
            # case that matters — a value inherited from the plate or a group, where an edit
            # overrides something shared. The provenance is still in the tooltip.
            badge.setText("")
            badge.setToolTip(tip)
            badge.setStyleSheet("")
            badge.setVisible(False)
            return
        badge.setText(text)
        badge.setToolTip(tip)
        badge.setVisible(True)
        if False:
            # The unremarkable case, and on a per-well sheet it is EVERY row: fifteen identical
            # coloured pills that all say the same thing, competing with the values they annotate.
            # Same information, quietly — so that a plate or group inheritance, which warns that
            # editing here overrides something SHARED, is the thing that stands out.
            badge.setStyleSheet(f"color:{_MUTED}; font-size:10px; padding:1px 0;")
            return
        bg, fg, bd = pal
        badge.setStyleSheet(f"background:{bg}; color:{fg}; border:1px solid {bd}; border-radius:8px; "
                            f"font-size:10px; font-weight:600; padding:1px 0;")


    def _scope_field(self, exp, key):
        """(value_to_show, badge_mode, badge_info) for a field under the current edit scope. All-wells
        scope shows the DIRECTLY-stored plate value (never a shadowing per-well override); well scope
        shows the cascade-resolved value + its provenance."""
        if self._edit_scope == "plate":
            v = exp.plate_meta.get(key)
            return v, "plate", (v not in (None, ""))
        if self._selected is None:
            return None, "well", ""
        v, src = exp.resolve_field(self._selected, key)
        return v, "well", src

    def _refresh_editor(self):
        """Load every input + badge from the ACTIVE scope (well: the selected well's resolved cascade;
        all wells: the plate's directly-stored values, so an edit never shows a shadowing override)."""
        exp = self._get_experiment()
        for key, (wdg, kind) in self._field_inputs.items():
            value, mode, info = self._scope_field(exp, key)
            self._set_widget_value(wdg, kind, value)
            self._set_source_badge(key, mode, info)
        self._refresh_derived()

    def _reconcile_field(self, key):
        """Set one field's widget + badge to the ACTUALLY-stored effective value for the current scope, so
        input == badge == effective always agree (called after every edit, incl. a rejected _KEEP)."""
        exp = self._get_experiment()
        wdg, kind = self._field_inputs[key]
        value, mode, info = self._scope_field(exp, key)
        self._set_widget_value(wdg, kind, value)
        self._set_source_badge(key, mode, info)

    def _refresh_derived(self):
        """Cells/cm² of the SELECTED well: its kept cells ÷ its measured circle's area (Herb, 2026-10-22).

        Per well only. Each well has its own circle, so "All Wells" has no one area to divide by, and Herb
        saw no use for a plate figure; the box asks for a well instead."""
        from raman.session.well_area import density_words, kept_cells
        if self._edit_scope == "plate" or self._selected is None:
            value, basis = "—", "Select a well to see its cells per cm²."
        else:
            h = self._get_experiment().wells.get(self._selected)
            fact = getattr(h, "well_area", None)
            n = kept_cells(getattr(h, "view_path", None)) if fact and fact.get("cm2") else None
            value, basis = density_words(n, fact)
        self._derived_density.setText(value)
        self._derived_basis.setText(basis)

    def _on_field_edit(self, key):
        scope = self._edit_scope
        if scope == "well" and not self._plate.selected_wells:
            return                                   # a per-well override needs a selected well
        wdg, kind = self._field_inputs[key]
        value = self._read_widget(wdg, kind)
        if value is _KEEP:                           # non-empty unparseable → keep prior, never clear
            self._reconcile_field(key)
            return
        exp = self._get_experiment()
        if scope == "plate":
            exp.set_field(plate_well_ids(exp)[0], key, value, scope="plate")   # well arg ignored for plate
        else:
            for w in self._plate.selected_wells:     # BULK: the edit applies to EVERY selected well
                exp.set_field(w, key, value, scope="well")
        self._reconcile_field(key)                   # input == badge == effective for the active scope
        self._refresh_derived()
        self._plate.refresh()
        self._refresh_progress()
        self._update_breadcrumb(self._selected)
        if self._color_by != "Status":
            self._apply_color_by()
        self._fire_dirty()

    def _fire_dirty(self):
        """Persist the edit and SHOW what happened. The hook reports ``{"saved": bool, "note": str}``;
        anything else (a legacy hook, or a raise) falls back to describing where the panel saves."""
        if self._on_dirty is None:
            return
        try:
            status = self._on_dirty()
        except Exception:                        # never let a persistence hook crash the editor
            _logger.debug("on_dirty hook raised", exc_info=True)
            self._show_save_status({"saved": False,
                                    "note": "Could not save. See the log for details."})
            return
        self._show_save_status(status if isinstance(status, dict) else None)

    def _show_save_status(self, status):
        """Paint the save state. A failure must never look like a success, so the two get different
        colours as well as different words — colour alone is not a message, and words alone are easy
        to skim past."""
        if not status:
            self._refresh_save_hint()
            return
        note = str(status.get("note") or "")
        saved = status.get("saved")
        if saved is True:
            css = f"color:{_SAVED_FG}; font-size:11px;"
        elif saved is False:
            css = (f"color:{_UNSAVED_FG}; background:{_UNSAVED_BG}; font-size:11px; "
                   f"font-weight:600; padding:3px 6px; border-radius:3px;")
        else:
            css = f"color:{_MUTED}; font-size:11px;"
        self._save_lbl.setText(note)
        self._save_lbl.setStyleSheet(css)

    def _refresh_save_hint(self):
        """Say something only when there is something to say.

        The resting "Saving to <folder> — every entry is written as you make it" is gone on request:
        it was true from the moment an experiment opened and never changed, so it was permanent
        furniture rather than information. The NO-experiment case still shows, because there the
        entries really are going nowhere durable and the operator has an action to take.
        """
        folder = getattr(self._get_experiment(), "folder", None)
        if folder:
            self._save_lbl.setText("")
            self._save_lbl.setVisible(False)
        else:
            self._save_lbl.setText("No experiment open. Entries are held in the session only. "
                                   "File ▸ Save As stores them on disk.")
            self._save_lbl.setStyleSheet(f"color:{_UNSAVED_FG}; background:{_UNSAVED_BG}; "
                                         f"font-size:11px; padding:3px 6px; border-radius:3px;")
            self._save_lbl.setVisible(True)

    def save_status_text(self):
        """The save state as shown — a read-only surface for tests and diagnostics."""
        return self._save_lbl.text()

    # --- scope / colour-by handlers -----------------------------------------
    def _on_scope_changed(self, _idx):
        self._edit_scope = self._scope_combo.currentData() or "well"
        plate = (self._edit_scope == "plate")
        # Make the active scope UNMISTAKABLE: change the heading and show a mode banner, so a scientist
        # can never be unsure whether an edit lands on this well or on every well.
        if plate:
            n_wells = len(self._well_ids())
            self._editor_heading.setText(f"Plate defaults, all {n_wells} wells")
            self._scope_banner.setText(f"Editing PLATE DEFAULTS. Every entry here applies to all {n_wells} wells. "
                                       "Switch to “This well” to override a single well.")
        else:
            n = len(self._plate.selected_wells)
            self._editor_heading.setText(f"Parameters, {n} wells" if n > 1
                                         else (f"Parameters, {self._selected}" if self._selected
                                               else "Parameters"))
        self._scope_banner.setVisible(plate)
        self._refresh_editor()

    def _rebuild_scope_combo(self):
        """Repopulate the edit-scope selector: This Well / All Wells. Preserves the current selection
        when still present; blocks signals so it never fires a spurious scope change while rebuilding.

        Two entries is the whole cascade now — named well-groups were removed 2026-07-27.
        """
        combo = self._scope_combo
        prev = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("This Well", "well")
        combo.addItem("All Wells", "plate")
        idx = combo.findData(prev) if prev else -1
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)


    def _default_pick_images(self, well_id):
        """The real two-file picker: bright field (required) then fluorescence (optional). Returns
        ``{'bf': path, 'fl': path|None}`` or ``None`` if the operator dismissed it."""
        from raman.app import dialogs
        bf = dialogs.get_open_file(self.root, f"Select the bright field image for well {well_id}",
                                   filt="Images (*.tif *.tiff *.png *.bmp)")
        if not bf:
            return None
        fl = dialogs.get_open_file(self.root,
                                   f"Select the fluorescence image for well {well_id} (optional)",
                                   filt="Images (*.tif *.tiff)")
        return {"bf": bf, "fl": fl or None}

    def _image_pair_error(self, bf, fl):
        """``None`` if the pair is usable, else an operator-facing reason.

        The fluorescence image must cover the same field of view as the bright field — every per-cell
        readout is sampled at the cell's bright-field coordinates, so a mismatched pair would read
        intensities from the wrong pixels. Checking here means the mistake is caught where it was
        made, not much later as an overlay that looks subtly wrong."""
        from raman.imaging.fl_channels import canvas_fits_bf, fl_fits_bf, same_field_scale
        try:
            bf_shape = self._probe_shape(bf)
        except Exception as exc:
            return f"could not read the bright field image ({exc})"
        if not fl:
            return None
        try:
            fl_shape = self._probe_shape(fl)
        except Exception as exc:
            return f"could not read the fluorescence image ({exc})"
        # Accept an exact match, a same-pixel-size file on a slightly different canvas (two exports of one
        # stitched scan differ by their stitch margins; the loader crops/pads it, and opening the well
        # measures its alignment — well_swap._build_fresh), OR a
        # same-field copy at a different resolution (a Keyence "Full Scale" FL is 1/3 the BF; the loader
        # resamples it). A different-shaped / rotated FL fails all three and is refused here.
        if (not fl_fits_bf(bf_shape[:2], fl_shape) and not canvas_fits_bf(bf_shape[:2], fl_shape)
                and same_field_scale(bf_shape[:2], fl_shape) is None):
            from raman.imaging.fl_channels import canvas_needs_confirmation, size_difference_text
            if canvas_needs_confirmation(bf_shape[:2], fl_shape):
                # The same well with a different stitch margin, possibly (Herb, D1, 2026-10-21): Targeting
                # Setup's colour row asks before placing it, and remembers the answer.
                return (f"the fluorescence image is {size_difference_text(bf_shape[:2], fl_shape)}. Add the bright "
                        f"field here, then add this fluorescence from its colour row in Targeting Setup, which "
                        f"asks whether to place it pixel-for-pixel")
            return (f"the fluorescence image is {size_difference_text(bf_shape[:2], fl_shape)}, so it does "
                    f"not match this bright field")
        return None

    def _on_setup_well(self):
        wells = self._plate.selected_wells
        if len(wells) != 1:
            self._breadcrumb.setText("Select exactly one well, then “Add Well Images”.")
            return
        well_id = wells[0]
        if self._status_of(well_id) == "acquired":
            self._breadcrumb.setText(f"Well {well_id} already holds measurements. Its images cannot "
                                     f"be re-pointed.")
            return
        if not getattr(self._get_experiment(), "folder", None):
            # Without an experiment folder there is nowhere to persist an image source: the legacy
            # single-session carrier (experiment_meta) does not serialise it, so the attachment would
            # silently vanish on save. Refuse and say what to do instead.
            self._breadcrumb.setText("Create an experiment first (File ▸ Save As) so this "
                                     "well's images have somewhere to live.")
            return
        picked = self._pick_images(well_id) or {}
        bf = picked.get("bf")
        if not bf:
            return                                   # dismissed, or no bright field chosen
        fl = picked.get("fl") or None
        err = self._image_pair_error(bf, fl)
        if err:
            self._breadcrumb.setText(f"Well {well_id} not set up. {err}.")
            _logger.info("rejected images for %s: %s", well_id, err)
            return
        source = {"kind": "file", "bf": str(bf)}
        if fl:
            source["fl"] = str(fl)
        self._get_experiment().ensure_well(well_id).source = source
        _logger.info("well %s images attached: bf=%s fl=%s", well_id, bf, fl)
        self._plate.refresh()
        self._refresh_progress()
        self._update_breadcrumb(well_id)
        self._update_open_button(well_id)
        self._update_setup_button()
        if self._color_by != "Status":
            self._apply_color_by()
        self._fire_dirty()

    # --- comparing wells side by side (multi-well design §10) -----------------
    def _chosen_view_paths(self):
        """``([(well_id, view_path)], [well_id with no record])`` for the CHOSEN wells.

        A well only gains a comparison record when it has been opened and left. Wells without one
        cannot be drawn, but they are returned separately rather than dropped: the operator picked
        them deliberately, so the tab names them instead of quietly showing fewer wells than were
        asked for.
        """
        exp = self._get_experiment()
        out, missing = [], []
        for well_id in (self._plate.compare_wells or []):
            handle = exp.wells.get(well_id)
            path = getattr(handle, "view_path", None) if handle is not None else None
            if path and os.path.isfile(str(path)):
                out.append((well_id, str(path)))
            else:
                missing.append(well_id)
        return out, missing

    # There is no _on_compare_wells / _show_comparison hook any more. The comparison is built in
    # place by _refresh_comparison, so the only thing a caller could have injected — "where does the
    # comparison get drawn" — no longer has two possible answers.

    # The old "Add Multi-Well Capture" route was retired 2026-07-30: multi-sample images are now
    # carved into wells from Targeting Setup ("Slide Regions"), which matches how the samples
    # actually arrive and keeps one place to explain. The Qt-free commit rule it shared
    # (register_capture + assign_regions, all-or-nothing) lives on in capture_split.commit_capture,
    # which the Targeting-side controller callback now calls.

    def _on_color_by_changed(self, _idx):
        self._color_by = self._color_combo.currentData() or "Status"
        self._apply_color_by()

    def _apply_color_by(self):
        """Install the plate colouring + legend for the current color-by selection: status, a categorical
        variable's hue map, or a quantitative variable's sequential ramp."""
        if self._color_by == "Status":
            self._plate.set_color_of(lambda wid: _status_color(self._status_of(wid)))
            self._refresh_legend()
            return
        if self._color_by == _FL_MEASURED_KEY:
            self._apply_fl_measured_color_by()
            return
        key = self._color_by
        kind = _FIELD_BY_KEY.get(key, (None, "categorical", None))[1]
        if kind in ("int", "float"):
            self._apply_numeric_color_by(key)
        else:
            self._apply_categorical_color_by(key)

    def _fl_measured_of(self, well_id):
        """``'measured'`` / ``'none'`` / ``'no cells'`` / ``'no record'`` for one well.

        Derived from the comparison record rather than from the live session, because only ONE well is
        ever resident: asking the other 23 would mean materialising them.
        """
        from raman.session.well_view import record_fl_stats
        handle = self._get_experiment().wells.get(well_id)
        path = getattr(handle, "view_path", None) if handle is not None else None
        if not path or not os.path.exists(str(path)):
            return "no record"
        stats = record_fl_stats(str(path))
        if stats is None:
            return "no record"
        if not stats["n_cells"]:
            return "no cells"
        return "measured" if stats["n_fl"] else "none"

    def _apply_fl_measured_color_by(self):
        """Paint which wells actually carry per-cell fluorescence.

        Orthogonal to the empty→configured→imaged→acquired ladder, which is about acquisition
        PROGRESS: a well can be fully acquired and still have no readouts computed, and a well can
        hold readouts long before it is measured on the Raman. Gating across wells needs the second
        question, so it gets its own variable rather than a fifth rung on the first.
        """
        states = {wid: self._fl_measured_of(wid) for wid in self._well_ids()}
        self._plate.set_color_of(lambda wid: _FL_MEASURED_COLORS.get(
            states.get(wid, "no record"), _MISSING_COLOR))
        shown = [s for s in _FL_MEASURED_LEGEND if any(v == s[0] for v in states.values())]
        self._set_legend([(text, _FL_MEASURED_COLORS[state]) for state, text in shown])
        n = sum(1 for v in states.values() if v == "measured")
        self._breadcrumb.setText(
            f"{n} well(s) carry per-cell fluorescence and can be gated together."
            if n else
            "No well carries per-cell fluorescence yet. Compute readouts in Targeting Setup.")

    def _apply_categorical_color_by(self, key):
        """One hue per distinct level; missing renders neutral grey (so 'missing' never reads as a level)."""
        exp = self._get_experiment()
        values = []
        for wid in plate_well_ids(exp):
            v, _s = exp.resolve_field(wid, key)
            if v not in (None, "") and v not in values:
                values.append(v)
        palette = self._cluster_palette or [(31, 119, 180), (255, 127, 14), (44, 160, 44),
                                            (214, 39, 40), (148, 103, 189), (140, 86, 75)]
        cmap = {}
        for i, v in enumerate(values):
            rgb = palette[i % len(palette)]
            cmap[v] = (rgb[0], rgb[1], rgb[2], 255)

        def _color(wid, _k=key, _cmap=cmap):
            v, _s = self._get_experiment().resolve_field(wid, _k)
            return _cmap.get(v, _MISSING_COLOR)

        self._plate.set_color_of(_color)
        self._set_legend([(str(v), cmap[v]) for v in values] + [("(unset)", _MISSING_COLOR)])

    @staticmethod
    def _ramp(t):
        """A single-hue light→dark teal ramp for quantitative color-by (t clamped to [0, 1]); low = light,
        high = dark, so a dose/passage gradient reads directly off the plate."""
        t = 0.0 if t < 0 else (1.0 if t > 1 else t)
        c0, c1 = (226, 240, 234), (26, 92, 122)          # light teal → deep teal
        return tuple(int(round(c0[i] + (c1[i] - c0[i]) * t)) for i in range(3)) + (255,)

    def _apply_numeric_color_by(self, key):
        """Paint wells on a sequential ramp between the min and max recorded value; unset wells stay grey."""
        exp = self._get_experiment()
        vals = {}
        for wid in plate_well_ids(exp):
            v, _s = exp.resolve_field(wid, key)
            try:
                vals[wid] = float(v)
            except (TypeError, ValueError):
                pass
        if not vals:
            self._plate.set_color_of(lambda wid: _MISSING_COLOR)
            self._set_legend([(f"{_pretty(key)} — none set", _MISSING_COLOR)])
            return
        lo, hi = min(vals.values()), max(vals.values())
        span = (hi - lo) or 1.0

        def _color(wid, _vals=vals, _lo=lo, _span=span):
            if wid not in _vals:
                return _MISSING_COLOR
            return self._ramp((_vals[wid] - _lo) / _span)

        self._plate.set_color_of(_color)
        self._set_legend(self._numeric_legend(key, vals, lo, span))

    def _numeric_legend(self, key, vals, lo, span):
        """One entry per DISTINCT value, in the order the plate reads.

        A two-entry min/max key left every level in between unlabelled — a plate carrying 0, 250 and
        500 nM showed only 0 and 500, so the middle dose had a colour and no name. Every distinct
        value gets its own swatch instead; there are only ever as many as the operator typed.

        Ordered by where the values first appear on the PLATE, not by magnitude. The legend is read
        against the plate beside it, and ascending order put 0 first while the plate showed 500 in
        its top-left corner — the eye had to invert one to match the other.

        The drug is named when the plate agrees on one, because "500 nM" alone does not say of what.
        """
        first_seen = {}
        for wid in self._well_ids():              # row-major: the reading order
            v = vals.get(wid)
            if v is not None and v not in first_seen:
                first_seen[v] = len(first_seen)
        unit = self._legend_unit(key)
        suffix = f" {unit}" if unit else ""
        entries = [(f"{value:g}{suffix}", self._ramp((value - lo) / span))
                   for value in sorted(first_seen, key=first_seen.get)]
        agent = self._legend_agent(key)
        if agent:
            entries.insert(0, (agent, None))      # a heading, not a swatch
        if any(wid not in vals for wid in self._well_ids()):
            entries.append(("Unset", _MISSING_COLOR))
        return entries

    def _legend_agent(self, key):
        """The treatment agent to head a concentration legend, when the plate agrees on exactly one.

        "500 nM" does not say of what, and on this plate the answer is on every well already. Only
        stated when it is unambiguous: a plate carrying two agents has no single heading, and
        choosing one would caption half the wells wrongly.
        """
        if key != "concentration":
            return ""
        exp = self._get_experiment()
        agents = set()
        for wid in plate_well_ids(exp):
            value, _s = exp.resolve_field(wid, key)
            try:
                float(value)
            except (TypeError, ValueError):
                continue
            agent, _s2 = exp.resolve_field(wid, "treatment_agent")
            if agent:
                agents.add(str(agent))
        return agents.pop() if len(agents) == 1 else ""

    def _legend_unit(self, key):
        """The spelled-out unit for a numeric field's legend, or "" when there is not one to state.

        Most fields carry their unit in the catalog. ``concentration`` does not — its unit is a
        SEPARATE per-well field, so it is only quoted when every well that has a value agrees on it.
        A plate mixing nanomolar and micromolar has no single legend unit, and inventing one would
        mislabel half the wells.
        """
        _label, _kind, opts = _FIELD_BY_KEY.get(key, (None, None, None))
        if isinstance(opts, str) and opts:
            return _UNIT_WORDS.get(opts, opts)
        partner = _INLINE_UNIT.get(key)
        if not partner:
            return ""
        exp = self._get_experiment()
        units = set()
        for wid in plate_well_ids(exp):
            value, _s = exp.resolve_field(wid, key)
            try:
                float(value)
            except (TypeError, ValueError):
                continue                          # no value here, so its unit says nothing
            unit, _s2 = exp.resolve_field(wid, partner)
            if unit:
                units.add(str(unit))
        if len(units) != 1:
            return ""
        # Fall back to the unit AS TYPED, not to nothing: the expansion table only covers the few
        # abbreviations worth spelling out, and a unit missing from it is still the right label.
        unit = units.pop()
        return _UNIT_WORDS.get(unit, unit)

    # --- selection wiring ---------------------------------------------------
    def _on_well_selected(self, well_id):
        self._selected = well_id
        if self._on_select_well is not None and well_id:
            try:
                self._on_select_well(well_id)
            except Exception:                    # a listener must never break selection
                _logger.debug("on_select_well listener raised", exc_info=True)
        if self._edit_scope == "well":               # plate-scope inputs are plate-wide → don't reload
            n = len(self._plate.selected_wells)
            self._editor_heading.setText(
                f"Parameters, {n} wells" if n > 1
                else (f"Parameters, {well_id}" if well_id else "Parameters"))
            self._refresh_editor()
        self._update_breadcrumb(well_id)
        self._update_open_button(well_id)
        self._update_setup_button()
        # The Time Course tab's per-well answer IS about the selection, so it follows it even while
        # another tab is in front. Otherwise it would be stale the moment that tab came forward, and
        # a wrong day number on screen is worse than no day number.
        self._refresh_timeline_well()
        # The comparison does NOT follow the selection. It has its own set, chosen with its own
        # button, and it is rebuilt only when Compare Chosen Wells is pressed. Selecting a well to
        # EDIT is a different act from choosing wells to LOOK AT, and making one gesture mean both is
        # what forced the operator onto Ctrl-click in the first place.

    def _update_breadcrumb(self, well_id):
        """Say something only when the operator cannot already see it.

        The single-selection echo ("Selected: A1 · imaged — pHDF · Doxorubicin · Treatment") is gone
        on request: the plate rings the selected well and its parameters are on screen beside it, so
        the line restated what was already visible. A MULTI-selection is different — an edit is about
        to apply to wells that are not the one being looked at, and that is worth saying.
        """
        if self._tool != "select":
            return                                   # a stroke owns the line while a tool is armed
        wells = self._plate.selected_wells if getattr(self, "_plate", None) is not None else []
        if len(wells) > 1:
            shown = ", ".join(wells[:8]) + ("…" if len(wells) > 8 else "")
            self._breadcrumb.setText(f"{len(wells)} wells selected ({shown}). An edit applies to all.")
            self._breadcrumb.setVisible(True)
            return
        self._breadcrumb.setText("")
        self._breadcrumb.setVisible(False)

    def _update_open_button(self, well_id):
        """No-op: the Open-in-Targeting button is gone.

        Selecting a well and switching to the Targeting Setup tab does the same thing — the tab
        follows the selection — so the button was a second route to one place. Kept as a method
        because the selection path calls it and a future affordance may want it back.
        """

    def _update_setup_button(self):
        """No-op: the Add-Well-Images button is gone; the Targeting Setup tab loads them.

        The guard it used to apply — never re-point an ACQUIRED well at raw images, which would
        orphan its segmentation and measurements behind a source that knows nothing about them —
        still lives in :meth:`_on_setup_well`, which is where the work actually happens.
        """

    def _refresh_progress(self):
        """Re-derive what the plate shows. The counted line it used to paint ("Acquired 0 of 24 · 3
        imaged, not yet measured") is gone on request — the plate already says the same thing in
        colour, and the legend below it names the states. Kept as the one place that reacts to a
        status change, because the legend now hides states no well is in."""
        self._refresh_legend()

    # --- open ---------------------------------------------------------------
    def _on_open_clicked(self):
        if self._selected is not None:
            self._maybe_open(self._selected)

    def _maybe_open(self, well_id):
        """Open a well in Targeting. The double-click route, and now the only one on the plate.

        ANY well of an open experiment opens, empty ones included — that is how a well gets its
        images. This used to be two rules: the Open button allowed an empty well while double-click
        refused it, and removing the button would have quietly dropped the looser rule with it.

        Outside an experiment there is nowhere to put anything, and this used to return with a debug
        line — a dead double-click (Herb, 2026-10-02). The click now goes to the controller, which
        OFFERS to create an experiment (``raman.app.work_in_an_experiment``); what it says when nothing
        opened is shown here, on the page the operator is looking at.
        """
        try:
            said = self._on_open_well(well_id)
        except Exception as exc:
            # Materializing a well touches the filesystem: an image whose file has moved, an
            # unreadable bundle. Unhandled, that traceback escapes the Qt button handler and the
            # operator sees a dead click and nothing else. Report it where they are looking.
            _logger.exception("could not open well %s", well_id)
            self._breadcrumb.setText(f"Could not open {well_id} — {exc}")
            return
        if isinstance(said, str) and said:
            self._breadcrumb.setText(said)
            self._breadcrumb.setVisible(True)

    # --- inspection surface (tests / diagnostics) ---------------------------
    def legend_entries(self):
        """``[(label, rgba), ...]`` for the current legend swatches — a read-only surface for tests."""
        return list(self._legend_entries)

    def inspector_snapshot(self):
        """``{label: "value · source"}`` for the selected well's effective fields, computed from the
        container (not the editable widgets) — a read-only diagnostics surface. Identity/Bundle rows have
        no source tag; a Bundle shows just its filename."""
        out = {}
        if not self._selected:
            out["Selected:"] = "No well selected."
            return out
        for label, value, source in self._cascade_fields(self._selected):
            if label == "Bundle":
                out["Bundle:"] = os.path.basename(str(value))
            else:
                out[f"{label}:"] = f"{value} · {source}" if source else f"{value}"
        return out


def build_experiment_widget(*, get_experiment, on_open_well, cluster_palette, on_dirty=None,
                            on_select_well=None, on_open_slide=None) -> QWidget:
    """Thin factory (panel class-wrap): build the controller and return its assembled ``.root`` widget, so
    the ``main()`` mode wiring stays a one-liner. ``on_dirty`` (optional) fires whenever metadata is edited,
    so the app can mark the session dirty / persist the entered parameters."""
    return _ExperimentPanel(
        get_experiment=get_experiment,
        on_open_well=on_open_well,
        cluster_palette=cluster_palette,
        on_dirty=on_dirty,
        on_select_well=on_select_well,
        on_open_slide=on_open_slide,
    ).root
