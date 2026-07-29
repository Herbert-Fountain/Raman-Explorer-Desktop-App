"""experiment_panel.py — the Experiment tab: a 24-well plate + a FUNCTIONAL parameter editor.

A two-pane instrument (plate-architecture design §4–§7): the LEFT pane is the 24-well plate (click to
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

from qtpy.QtCore import QPoint, QPointF, QRectF, Qt, QTimer
from qtpy.QtGui import QColor, QDoubleValidator, QIntValidator, QPainter, QPainterPath, QPen
from qtpy.QtWidgets import (
    QComboBox,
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
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from raman.app.gate_panel import build_gate_panel
from raman.core.app_logging import get_logger as _get_logger
from raman.session.experiment import PLATE_ROWS, plate_well_ids, well_status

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
#: How long a burst of plate clicks is allowed to settle before the comparison re-reads (ms).
#: Ctrl-clicking four wells is ONE act of selecting, not four, and each refresh reads every selected
#: well's record off disk (measured: ~19 ms per 2.25 MB record). Short enough that a single click
#: still feels immediate, long enough that a burst collapses into one read of the final selection.
_COMPARE_DEBOUNCE_MS = 150
#: ``qt_worker`` group for the comparison read, so a superseded read is cancelled and its result
#: suppressed rather than painted over the newer one. The ``run_task`` call-site passes THIS constant:
#: ``test_well_swap``'s scanner used to read ``group=`` as a static literal, which is why the call-site
#: once spelled the string out, but it now resolves module-level string constants
#: (``test_a_constant_named_group_is_scanned_out_of_a_real_file``), so the duplicate literal is no
#: longer load-bearing. ``test_the_comparison_worker_names_the_group_the_swap_scan_reads`` pins the two.
_COMPARE_GROUP = "well-comparison"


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

#: 24-well growth area (cm²) — the denominator for the derived cells/cm² (design §4.2). A plate property.
_WELL_GROWTH_AREA_CM2 = 1.9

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
#exp_title {{ font-size: 16px; font-weight: 600; color: {_INK}; }}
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
    """A custom-painted 24-well microplate (6 cols x 4 rows, A1..D6), drawn to *read as a real plate*.

    A plain ``QWidget`` with a ``paintEvent``: a rounded off-white body with a chamfered A1 corner, muted
    row/column labels, and a 6x4 grid of recessed wells whose base is filled by the ACTIVE colouring. The
    colouring is a callable ``color_of(well_id) -> rgba`` — by default the well STATUS (empty/configured/
    acquired), swappable via ``set_color_of`` so the panel can paint by any recorded variable. ``color_for``
    reads whatever is active. Selection gets a high-contrast dark ring; hover gets a subtle blue ring.
    Hit-testing maps a click to the well circle that contains it; single-click selects, double-click opens.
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

    _ASPECT = 3.0 / 2.0

    def __init__(self, *, well_ids, status_of, cluster_palette, on_select, on_open=None,
                 on_paint=None, parent=None):
        super().__init__(parent)
        self.well_ids = list(well_ids)
        self._status_of = status_of
        self._palette = list(cluster_palette or [])
        self._on_select = on_select
        self._on_open = on_open
        #: ``on_paint(well_id, is_first)`` while a paint/erase stroke crosses a well. ``is_first``
        #: marks the well the stroke STARTED on — for the brush that is the source whose values are
        #: being copied, not a destination.
        self._on_paint = on_paint
        self._tool = "select"
        self._stroke = None              # the set of wells this drag has already visited
        self._selected = None            # the PRIMARY (last-clicked) well — drives the editor context
        self._selected_wells = []        # the full selection SET (multi-select); primary is included
        self._hovered = None
        # The active colouring: by default the well status. Swapped by set_color_of() for color-by-field.
        self._color_of = lambda wid: _status_color(self._status_of(wid))

        self.setMouseTracking(True)
        # Bigger than the first cut (was 360-540): the plate is the primary object on the left pane.
        self.setMinimumSize(380, 253)
        self.setMaximumSize(860, 573)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._rc = {}
        for wid in self.well_ids:
            r = PLATE_ROWS.index(wid[0])
            c = int(wid[1:]) - 1
            self._rc[wid] = (r, c)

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
    def _plate_rect(self) -> QRectF:
        w = float(self.width())
        h = float(self.height())
        m = 6.0
        avail_w = max(1.0, w - 2 * m)
        avail_h = max(1.0, h - 2 * m)
        if avail_w / avail_h > self._ASPECT:
            body_h = avail_h
            body_w = body_h * self._ASPECT
        else:
            body_w = avail_w
            body_h = body_w / self._ASPECT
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
        cell_w = (grid_right - grid_left) / 6.0
        cell_h = (grid_bottom - grid_top) / 4.0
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
        self.update()
        if self._on_select is not None:
            self._on_select(well_id)

    def _apply_click_selection(self, wid, ctrl, shift):
        """Mouse-driven selection with modifiers: plain = single (reset); Ctrl = toggle in the set; Shift =
        extend the set over the row-major range from the primary to ``wid``. Fires ``on_select`` with the
        new primary so the editor follows the last-touched well."""
        if shift and self._selected is not None and self._selected in self.well_ids:
            i0 = self.well_ids.index(self._selected)
            i1 = self.well_ids.index(wid)
            lo, hi = (i0, i1) if i0 <= i1 else (i1, i0)
            for w in self.well_ids[lo:hi + 1]:
                if w not in self._selected_wells:
                    self._selected_wells.append(w)
            self._selected = wid
        elif ctrl:
            if wid in self._selected_wells:
                self._selected_wells.remove(wid)
                self._selected = self._selected_wells[-1] if self._selected_wells else None
            else:
                self._selected_wells.append(wid)
                self._selected = wid
        else:
            self._selected_wells = [wid]
            self._selected = wid
        self.update()
        if self._on_select is not None:
            self._on_select(self._selected)

    def refresh(self):
        self.update()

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
        for c in range(6):
            cx = gl + (c + 0.5) * cw
            p.drawText(QRectF(cx - cw / 2.0, body.top(), cw, gt - body.top()),
                       int(Qt.AlignHCenter | Qt.AlignVCenter), str(c + 1))
        for r in range(4):
            cy = gt + (r + 0.5) * ch
            p.drawText(QRectF(body.left(), cy - ch / 2.0, gl - body.left(), ch),
                       int(Qt.AlignHCenter | Qt.AlignVCenter), PLATE_ROWS[r])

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
        """``'select'`` (default), ``'paint'`` or ``'erase'``. Changes what a press-and-drag DOES."""
        self._tool = tool if tool in ("select", "paint", "erase") else "select"
        self.setCursor(Qt.CursorShape.ArrowCursor if self._tool == "select"
                       else Qt.CursorShape.PointingHandCursor)
        self.update()

    def mousePressEvent(self, ev):
        wid = self._well_at(self._event_pos(ev))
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
        wid = self._well_at(self._event_pos(ev))
        if wid is not None:
            self.select(wid)
            if self._on_open is not None:
                self._on_open(wid)
        else:
            super().mouseDoubleClickEvent(ev)

    def mouseMoveEvent(self, ev):
        wid = self._well_at(self._event_pos(ev))
        if (self._tool != "select" and self._stroke is not None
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
        self._stroke = None                      # the stroke ends; the next press starts a new one
        super().mouseReleaseEvent(ev)

    def leaveEvent(self, ev):
        if self._hovered is not None:
            self._hovered = None
            self.update()
        super().leaveEvent(ev)


class _ExperimentPanel:
    """The Experiment tab controller (class-wrap convention). Left pane = the plate + colouring + legend +
    progress + Open action; right pane = the typed parameter editor writing into the ``Experiment``
    container. Everything reads the container fresh through ``self._get_experiment()``."""

    def __init__(self, *, get_experiment, on_open_well, cluster_palette, on_dirty=None,
                 pick_images=None, probe_shape=None, pick_capture=None, split_capture=None,
                 on_select_well=None):
        self._get_experiment = get_experiment
        self._on_open_well = on_open_well
        self._cluster_palette = list(cluster_palette or [])
        self._on_dirty = on_dirty
        # Injected so the panel stays Qt-only and headless-constructible: the file picker and the
        # header probe are the only two things "Set up well…" needs from outside Qt.
        self._pick_images = pick_images if pick_images is not None else self._default_pick_images
        self._probe_shape = probe_shape if probe_shape is not None else _default_probe_shape
        self._pick_capture = pick_capture if pick_capture is not None else self._default_pick_capture
        self._split_capture = (split_capture if split_capture is not None
                               else self._default_split_capture)
        # The plate widget is rebuilt on every mode switch, so the selection cannot live only inside
        # it — whoever owns the tabs needs to hear about it to follow the operator to that well.
        self._on_select_well = on_select_well
        self.root = None
        self._selected = None
        self._edit_scope = "well"          # 'well' (per-well override) or 'plate' (default for all 24)
        self._color_by = "Status"          # 'Status' or a categorical field key
        self._tool = "select"              # 'select' | 'paint' | 'erase' — what a drag on the plate does
        self._paint_source = None          # the parameters the brush picked up at the stroke's start
        self._paint_skipped = []           # wells a stroke declined to touch, reported afterwards
        self._field_inputs = {}            # key -> (widget, kind)
        self._source_badges = {}           # key -> QLabel badge
        self._legend = None
        self._legend_entries = []
        # Bumped on every comparison refresh; a read that comes back carrying an older token is a
        # superseded selection and is dropped rather than painted. Set BEFORE _build, which builds
        # the Compare Wells tab and can refresh it during construction.
        self._compare_generation = 0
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

    def _build_right_tabs(self):
        """Parameters and the cross-well gate, side by side under the same plate.

        The gate lives HERE rather than in Results because Results is well-scoped — it analyses the
        open well's spectra — while a gate is a statement about the whole experiment. This is the
        experiment-scoped surface, and the plate beside it is already the well selector, so
        "these wells, this threshold" needs no second way to choose wells.
        """
        tabs = QTabWidget()
        tabs.addTab(self._build_right_pane(), "Parameters")
        self._gate_panel = build_gate_panel(load_records=self._gate_records)
        tabs.addTab(self._gate_panel, "Gate and Counts")
        # Comparing wells is somewhere the operator RETURNS to while working, not a one-shot answer
        # to dismiss, so it sits beside the other two rather than in a modal window. It is the ONLY
        # route to a comparison: the "Compare Wells" button that opened a modal is gone, because a
        # second way into one place is one more thing to explain — and the button's eligibility rule
        # was character-for-character the tab's (two or more selected wells that each have a view
        # record), so nothing the operator could do has been narrowed by removing it.
        self._compare_host = QWidget()
        QVBoxLayout(self._compare_host).setContentsMargins(0, 0, 0, 0)
        tabs.addTab(self._compare_host, "Compare Wells")
        # Coalesces a burst of plate clicks into one refresh (see _COMPARE_DEBOUNCE_MS). Parented to
        # the host so it dies with the tab it serves rather than outliving it as a bare QObject.
        self._compare_debounce = QTimer(self._compare_host)
        self._compare_debounce.setSingleShot(True)
        self._compare_debounce.timeout.connect(self._on_compare_debounce_elapsed)
        # Both the gate and the comparison re-read on being SHOWN: each touches every selected well's
        # record, and doing that on every metadata keystroke would be work nobody asked for.
        tabs.currentChanged.connect(self._on_right_tab_changed)
        self._right_tabs = tabs
        return tabs

    def _on_right_tab_changed(self, index):
        widget = self._right_tabs.widget(index)
        if widget is self._gate_panel:
            self._gate_panel.reload()
        elif widget is self._compare_host:
            self._refresh_comparison()

    def _comparison_is_showing(self):
        """Is the Compare Wells tab the one on screen?

        Asked of the tab widget rather than of ``isVisible()`` deliberately: a headless (offscreen)
        panel is never "visible" in Qt's sense, so an ``isVisible()`` guard would make the
        refresh-on-selection path untestable — and untested — while behaving differently in the two
        environments. "Which tab is current" is the same answer in both.
        """
        tabs = getattr(self, "_right_tabs", None)
        host = getattr(self, "_compare_host", None)
        return tabs is not None and host is not None and tabs.currentWidget() is host

    def _refresh_comparison_if_showing(self):
        """Follow the plate selection, but only while the comparison is the tab being looked at, and
        only once a burst of clicks has settled.

        Selecting wells with Parameters or Gate on screen must not pay for reading every selected
        well's record; switching TO the tab rebuilds it anyway (``_on_right_tab_changed``).

        The debounce is the other half: Ctrl-clicking a run of wells is one act of selecting, and
        refreshing per click read (and threw away) every previously selected well's record each time.
        """
        if not self._comparison_is_showing():
            return
        self._compare_debounce.start(_COMPARE_DEBOUNCE_MS)   # restarting is what coalesces the burst

    def _on_compare_debounce_elapsed(self):
        """The selection has settled. Re-check the tab: it may have been switched away from while the
        debounce was running, and a refresh then would read every record for a tab nobody is on."""
        if self._comparison_is_showing():
            self._refresh_comparison()

    def _clear_comparison(self):
        """Empty the Compare Wells tab and hand back its layout — ``None`` if the host is gone.

        The ``None`` matters because the reading is off-thread now: a result can arrive after the
        panel was torn down (a mode switch rebuilds the tab), and writing into a deleted widget takes
        the app down. Asking here, once, keeps that check off every caller.
        """
        host = getattr(self, "_compare_host", None)
        try:
            lay = host.layout() if host is not None else None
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

    def _refresh_comparison(self):
        """Rebuild the Compare Wells tab for the plate's current selection.

        Reading the records is the whole cost (~19 ms each, and the tab shows up to 24 of them), so
        it happens on a worker thread through ``qt_worker.run_task`` — the app's one background
        primitive — and the widgets are built from the result back on the main thread. What lands
        while the read is in flight is a line saying so, not an empty tab.
        """
        from raman.core.qt_worker import cancel_group, run_task
        self._compare_debounce.stop()             # an immediate refresh answers any pending one
        pairs = self._selected_view_paths()
        self._compare_generation += 1
        token = self._compare_generation
        lay = self._clear_comparison()
        if lay is None:
            return
        if len(pairs) < 2:
            # Cancel as well as guard by token: an in-flight read must not paint a comparison over
            # the note that says there is nothing to compare.
            cancel_group(_COMPARE_GROUP)
            lay.addWidget(self._compare_note(
                "Select two or more wells on the plate — Ctrl-click or Shift-click — to compare "
                "them here. A well has to have been opened at least once."))
            lay.addStretch(1)
            return
        lay.addWidget(self._compare_note(
            f"Reading the records for {', '.join(w for w, _p in pairs)}…"))
        lay.addStretch(1)
        run_task(lambda task: _read_comparison_records(pairs, task),
                 on_done=lambda payload: self._paint_comparison(token, payload),
                 on_error=lambda exc: self._paint_comparison(token, None, error=exc),
                 group="well-comparison", name="well-comparison")

    def _paint_comparison(self, token, payload, error=None):
        """Draw a finished read into the tab — on the main thread, and only if it is still wanted.

        Both the numbers and the pictures for a well come off the SAME record, so a column cannot be
        captioned with one well's median and drawn with another well's pixels. They are keyed by the
        record's own ``well_id`` for the same reason: that is the id ``well_summary`` puts on the
        column the view looks the images up by.
        """
        from raman.app.well_compare_dialog import WellCompareView
        from raman.session.well_compare import compare_records
        if token != self._compare_generation:
            return                                # a newer selection has already been asked for
        lay = self._clear_comparison()
        if lay is None:
            return                                # the panel went away while the read was in flight
        if error is not None or payload is None:
            _logger.debug("the comparison read did not complete: %r", error)
            lay.addWidget(self._compare_note(
                "The selected wells' records could not be read. Re-open the experiment to rebuild "
                "them."))
            lay.addStretch(1)
            return
        records, unreadable = payload
        result = compare_records([rec for _w, rec in records], unreadable=unreadable)
        images = {(str(rec.get("well_id", "")) or well_id):
                  {"bf": rec.get("bf"), "fl": rec.get("fl_image")}
                  for well_id, rec in records}
        # Kept from the button path this replaced: the comparability verdict is a claim about the
        # data, so which wells were put side by side and what the app said about them belongs in the
        # log the operator can hand to someone else.
        # A well whose record could not be read is not in the comparison, so it is not in the list of
        # wells compared — but it WAS selected, so its absence is stated rather than left to inference.
        dropped = f" ({len(unreadable)} unreadable)" if unreadable else ""
        _logger.info("comparing %s%s — comparable=%s", ", ".join(w for w, _r in records), dropped,
                     (result.get("comparability") or {}).get("comparable"))
        lay.addWidget(WellCompareView(result, images=images))

    def _gate_records(self, selected_only=False):
        """Per-cell tables for the wells a gate should cover, images excluded.

        Wells with no record are skipped silently — they have never been saved, so there is nothing
        to count and nothing to warn about. A well whose record exists but holds no readings is kept,
        because the gate reports it as measured-nothing rather than pretending it is not there.
        """
        from raman.session.well_view import read_view_obs
        exp = self._get_experiment()
        wanted = list(self._plate.selected_ids()) if selected_only and hasattr(
            self._plate, "selected_ids") else list(plate_well_ids())
        out = []
        for wid in wanted:
            handle = exp.wells.get(wid)
            path = getattr(handle, "view_path", None) if handle is not None else None
            if not path or not os.path.exists(str(path)):
                continue
            try:
                out.append(read_view_obs(str(path)))
            except Exception:
                _logger.debug("could not read the view record for %s", wid, exc_info=True)
        return out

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

        self._plate = _PlateWidget(
            well_ids=plate_well_ids(),
            status_of=self._status_of,
            cluster_palette=self._cluster_palette,
            on_select=self._on_well_selected,
            on_open=self._maybe_open,
            on_paint=self._on_paint_well,
        )
        self._plate.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._plate.setMinimumHeight(310)
        # The tools sit BESIDE the plate they act on, stacked, so the column reads as a small
        # toolbar attached to the thing it edits rather than another row of controls above it.
        with_tools = QWidget()
        wt = QHBoxLayout(with_tools)
        wt.setContentsMargins(0, 0, 0, 0)
        wt.setSpacing(6)
        wt.addWidget(self._plate, 1)
        wt.addWidget(self._build_tool_bar(), 0, Qt.AlignmentFlag.AlignTop)
        v.addWidget(with_tools)

        self._legend = self._build_legend_container()
        v.addWidget(self._legend)

        # Kept as the channel for things the operator must ACT on ("select exactly one well…"), but no
        # longer echoes the current selection: the plate already shows which well is selected, and the
        # metadata is on screen beside it, so the line only restated what was visible.
        self._breadcrumb = QLabel("")
        self._breadcrumb.setWordWrap(True)
        self._breadcrumb.setStyleSheet(f"color:{_INK}; font-size:12px;")
        self._breadcrumb.setVisible(False)
        v.addWidget(self._breadcrumb)

        # "Add Multi-Well Capture" is EXPERIMENT-scoped — one image covering several wells — so it
        # sits under the plate as a whole rather than under any well on it. (It used to share this
        # spot with per-well buttons, and the note here still explained THEIR placement.) Pinning it
        # to the bottom edge instead put a ~375 px void through the middle of one group of related
        # controls, and left the primary action floating at the far corner of the window.
        self._capture_btn = QPushButton("Add Multi-Well Capture")
        self._capture_btn.setToolTip(
            "Load one image covering several wells — shot in a single exposure, so those wells' "
            "fluorescence is comparable — then draw a region for each well in it.")
        self._capture_btn.clicked.connect(self._on_add_capture)
        v.addWidget(self._capture_btn)
        # "Add Well Images", "Open in Targeting" and "Compare Wells" are gone: clicking a well and
        # going to the Targeting Setup tab does the first two, the Compare Wells TAB beside the
        # parameter editor does the third, and a second route to the same place is one more thing to
        # explain. The setup button's guards live on in _on_setup_well for the menu path.
        v.addStretch(1)                              # all vertical slack in ONE place, below the group
        return pane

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
        if well_id == self._selected:
            self._refresh_editor()
        if self._on_dirty is not None:
            self._on_dirty()

    def _announce_paint(self):
        """Say which wells a stroke declined to touch, so a brush that appears to do nothing is
        explained rather than mysterious."""
        if not self._paint_skipped:
            return
        names = ", ".join(self._paint_skipped[:8])
        more = "" if len(self._paint_skipped) <= 8 else f" and {len(self._paint_skipped) - 8} more"
        self._breadcrumb.setText(f"Left alone: {names}{more} — already set up, or holding measurements.")
        self._breadcrumb.setVisible(True)

    def _on_tool_changed(self):
        """Brush and eraser are mutually exclusive; neither pressed means ordinary selection."""
        if self._brush_btn.isChecked():
            self._tool = "paint"
        elif self._eraser_btn.isChecked():
            self._tool = "erase"
        else:
            self._tool = "select"
        self._plate.set_tool(self._tool)
        if self._tool == "select":
            self._breadcrumb.setVisible(False)
        else:
            self._breadcrumb.setText(
                "Drag across wells to copy the first well's parameters onto empty ones."
                if self._tool == "paint" else
                "Drag across wells to clear their parameters. Images and measurements are kept.")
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
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        self._brush_btn = QPushButton()
        self._brush_btn.setIcon(_brush_icon())
        self._brush_btn.setCheckable(True)
        self._brush_btn.setFixedWidth(34)
        self._brush_btn.setToolTip(
            "Copy one well's parameters onto others. Press a well to pick its parameters up, then "
            "drag across the wells to receive them. Wells that already have parameters are left "
            "alone — use the eraser to clear those first.")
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
        present = {exp.well_status_of(w) for w in plate_well_ids()}
        self._set_legend([(text, _status_color(state)) for state, text in _STATUS_LEGEND
                          if state in present])

    def _set_legend(self, entries):
        """Repopulate the legend with ``[(label, rgba), ...]`` swatches, recording them for tests."""
        while self._legend_layout.count():
            item = self._legend_layout.takeAt(0)
            wdg = item.widget()
            if wdg is not None:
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
        self._scope_banner = QLabel("Editing PLATE DEFAULTS — every entry here applies to all 24 wells. "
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
        form.addRow("", QLabel(f"seeded live cells ÷ {_WELL_GROWTH_AREA_CM2} cm² (24-well growth area)"))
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
                text, pal, tip = "set", _BADGE_PLATE, "Set as a plate default (all 24 wells)"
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
        """Cells/cm² from the seeding density in the ACTIVE scope (all wells / the selected well)."""
        exp = self._get_experiment()
        if self._edit_scope == "plate":
            value = exp.plate_meta.get("seeding_density")
        elif self._selected is not None:
            value, _s = self._resolve(self._selected, "seeding_density")
        else:
            value = None
        try:
            n = float(value)
            self._derived_density.setText(f"{n / _WELL_GROWTH_AREA_CM2:,.0f}")
        except (TypeError, ValueError):
            self._derived_density.setText("—")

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
            exp.set_field(plate_well_ids()[0], key, value, scope="plate")   # well arg ignored for plate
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
                                    "note": "Could not save — see the log for details."})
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
            self._save_lbl.setText("No experiment open — entries are held in the session only. "
                                   "File ▸ Save Experiment As to store them on disk.")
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
            self._editor_heading.setText("Plate defaults — all 24 wells")
            self._scope_banner.setText("Editing PLATE DEFAULTS — every entry here applies to all 24 wells. "
                                       "Switch to “This well” to override a single well.")
        else:
            n = len(self._plate.selected_wells)
            self._editor_heading.setText(f"Parameters — {n} wells" if n > 1
                                         else (f"Parameters — {self._selected}" if self._selected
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
        from raman.imaging.fl_channels import fl_fits_bf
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
        if not fl_fits_bf(bf_shape[:2], fl_shape):
            return (f"the fluorescence image {tuple(fl_shape)} does not match the bright field "
                    f"{tuple(bf_shape[:2])} — they must cover the same field of view")
        return None

    def _on_setup_well(self):
        wells = self._plate.selected_wells
        if len(wells) != 1:
            self._breadcrumb.setText("Select exactly one well, then “Add Well Images”.")
            return
        well_id = wells[0]
        if self._status_of(well_id) == "acquired":
            self._breadcrumb.setText(f"Well {well_id} already holds measurements — its images cannot "
                                     f"be re-pointed.")
            return
        if not getattr(self._get_experiment(), "folder", None):
            # Without an experiment folder there is nowhere to persist an image source: the legacy
            # single-session carrier (experiment_meta) does not serialise it, so the attachment would
            # silently vanish on save. Refuse and say what to do instead.
            self._breadcrumb.setText("Create an experiment first (File ▸ Save Experiment As) so this "
                                     "well's images have somewhere to live.")
            return
        picked = self._pick_images(well_id) or {}
        bf = picked.get("bf")
        if not bf:
            return                                   # dismissed, or no bright field chosen
        fl = picked.get("fl") or None
        err = self._image_pair_error(bf, fl)
        if err:
            self._breadcrumb.setText(f"Well {well_id} not set up — {err}.")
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
    def _selected_view_paths(self):
        """``[(well_id, view_path)]`` for selected wells that have a comparison record.

        A well only gains one when it has been opened and left, so this quietly skips wells with
        nothing to show rather than presenting empty columns."""
        exp = self._get_experiment()
        out = []
        for well_id in (self._plate.selected_wells or []):
            handle = exp.wells.get(well_id)
            path = getattr(handle, "view_path", None) if handle is not None else None
            if path and os.path.isfile(str(path)):
                out.append((well_id, str(path)))
        return out

    # There is no _on_compare_wells / _show_comparison hook any more. The comparison is built in
    # place by _refresh_comparison, so the only thing a caller could have injected — "where does the
    # comparison get drawn" — no longer has two possible answers.

    # --- shared multi-well captures (multi-well design §9) --------------------
    def _default_pick_capture(self):
        """Pick the images for one capture covering several wells."""
        from raman.app import dialogs
        bf = dialogs.get_open_file(self.root, "Select the multi-well bright field image",
                                   filt="Images (*.tif *.tiff *.png *.bmp)")
        if not bf:
            return None
        fl = dialogs.get_open_file(self.root,
                                   "Select the matching fluorescence image (optional)",
                                   filt="Images (*.tif *.tiff)")
        return {"bf": bf, "fl": fl or None}

    def _default_split_capture(self, bf_path, wells):
        """Show the capture and collect ``{well_id: parent_roi}``; ``None`` if dismissed."""
        from raman.app.capture_split_dialog import _CaptureSplitDialog, load_capture_preview
        from qtpy.QtWidgets import QDialog
        image, scale = load_capture_preview(bf_path)
        dlg = _CaptureSplitDialog(image=image, scale=scale, wells=wells, parent=self.root)
        dlg.resize(1000, 760)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        return dlg.assignments()

    def _on_add_capture(self):
        """Register one image covering several wells, then cut each well out of it.

        The capture is what licenses comparing those wells' fluorescence — one exposure, one gain —
        so the wells record which capture they came from rather than being handed independent crops.
        """
        from raman.session import capture_split as _cs
        exp = self._get_experiment()
        if not getattr(exp, "folder", None):
            self._breadcrumb.setText("Create an experiment first (File ▸ Save Experiment As) so this "
                                     "capture has somewhere to live.")
            return
        picked = self._pick_capture() or {}
        bf = picked.get("bf")
        if not bf:
            return
        fl = picked.get("fl") or None
        if fl:
            err = self._image_pair_error(bf, fl)
            if err:
                self._breadcrumb.setText(f"Capture not added — {err}.")
                return
        # Only wells that hold no measurements can be cut from a capture.
        wells = [w for w in plate_well_ids() if self._status_of(w) != "acquired"]
        assignments = self._split_capture(bf, wells)
        if not assignments:
            return                                   # dismissed, or nothing assigned
        cap_id = _cs.register_capture(exp, bf=bf, fl=fl)
        try:
            _cs.assign_regions(exp, cap_id, assignments)
        except ValueError as exc:
            exp.captures.pop(cap_id, None)           # all-or-nothing: leave no orphan capture
            self._breadcrumb.setText(f"Capture not added — {exc}")
            _logger.info("capture assignment refused: %s", exc)
            return
        _logger.info("capture %s split into %d wells: %s", cap_id, len(assignments),
                     ", ".join(sorted(assignments)))
        note = _cs.region_size_notice(assignments)
        shared = ", ".join(sorted(assignments))
        self._breadcrumb.setText(
            f"{len(assignments)} wells ({shared}) cut from one capture — their fluorescence is "
            f"comparable." + (f" {note}" if note else ""))
        self._plate.refresh()
        self._refresh_progress()
        self._update_open_button(self._selected)
        self._update_setup_button()
        if self._color_by != "Status":
            self._apply_color_by()
        self._fire_dirty()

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
        states = {wid: self._fl_measured_of(wid) for wid in plate_well_ids()}
        self._plate.set_color_of(lambda wid: _FL_MEASURED_COLORS.get(
            states.get(wid, "no record"), _MISSING_COLOR))
        shown = [s for s in _FL_MEASURED_LEGEND if any(v == s[0] for v in states.values())]
        self._set_legend([(text, _FL_MEASURED_COLORS[state]) for state, text in shown])
        n = sum(1 for v in states.values() if v == "measured")
        self._breadcrumb.setText(
            f"{n} well(s) carry per-cell fluorescence and can be gated together."
            if n else
            "No well carries per-cell fluorescence yet — compute readouts in Targeting Setup.")

    def _apply_categorical_color_by(self, key):
        """One hue per distinct level; missing renders neutral grey (so 'missing' never reads as a level)."""
        exp = self._get_experiment()
        values = []
        for wid in plate_well_ids():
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
        for wid in plate_well_ids():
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
        for wid in plate_well_ids():              # plate_well_ids is row-major: the reading order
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
        if any(wid not in vals for wid in plate_well_ids()):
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
        for wid in plate_well_ids():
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
        for wid in plate_well_ids():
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
                f"Parameters — {n} wells" if n > 1
                else (f"Parameters — {well_id}" if well_id else "Parameters"))
            self._refresh_editor()
        self._update_breadcrumb(well_id)
        self._update_open_button(well_id)
        self._update_setup_button()
        # The comparison is ABOUT the selection, so it follows it — but only while it is the tab on
        # screen. Before this it refreshed on tab-shown alone, so Ctrl-clicking a third well with the
        # comparison open left a two-well comparison sitting there, silently describing a selection
        # that no longer existed.
        self._refresh_comparison_if_showing()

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
            self._breadcrumb.setText(f"{len(wells)} wells selected ({shown}) — an edit applies to all.")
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
        Outside an experiment there is nowhere to put anything, so a well must already hold something.
        """
        exp = self._get_experiment()
        h = exp.wells.get(well_id)
        holds_something = h is not None and (h.bundle_path or h.source)
        if not (getattr(exp, "folder", None) or holds_something):
            _logger.debug("open ignored for well %s — it holds nothing and there is no experiment",
                          well_id)
            return
        try:
            self._on_open_well(well_id)
        except Exception as exc:
            # Materializing a well touches the filesystem: an image whose file has moved, an
            # unreadable bundle. Unhandled, that traceback escapes the Qt button handler and the
            # operator sees a dead click and nothing else. Report it where they are looking.
            _logger.exception("could not open well %s", well_id)
            self._breadcrumb.setText(f"Could not open {well_id} — {exc}")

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
                            on_select_well=None) -> QWidget:
    """Thin factory (panel class-wrap): build the controller and return its assembled ``.root`` widget, so
    the ``main()`` mode wiring stays a one-liner. ``on_dirty`` (optional) fires whenever metadata is edited,
    so the app can mark the session dirty / persist the entered parameters."""
    return _ExperimentPanel(
        get_experiment=get_experiment,
        on_open_well=on_open_well,
        cluster_palette=cluster_palette,
        on_dirty=on_dirty,
        on_select_well=on_select_well,
    ).root
