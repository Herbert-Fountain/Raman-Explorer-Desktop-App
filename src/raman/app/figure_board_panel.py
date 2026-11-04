"""figure_board_panel.py — the Figure Board: arrange the wells, then export the figure and its table.

The operator's requirement, in their words: *"compare the pictures of each well side by side and
arrange them how I need to make figures"*. The design is
``docs/superpowers/specs/2026-07-27-cross-well-results-design.md``, Phase 3.

**This file draws. It does not decide.** Every number on the board comes out of the Qt free model,
:mod:`raman.session.figure_board`: the grid and the reorder (``layout_board``, ``move_panel``), the one
pooled display range (``pooled_display_range``), which cells the gate selected and where they are
(``gate_overlay``), how long a scale bar is or why there is none (``scale_bar_for_record``), the
reduction to the export's pixel size (``plan_export``, ``stream_export``) and the per cell table
written beside the figure (``write_per_cell_csv``). There is no layout arithmetic here, no percentile,
and no threshold comparison. If a sentence on this panel states a number, that number was computed
somewhere that has its own tests.

**One way to draw a well.** The shading is Compare Wells' shading: the same normalisation, the same
colour maps, the same default (Inferno, whose lightness rises monotonically so a brighter pixel always
reads as more signal), and the same bright field treatment. :func:`_lut`, :func:`_resolve_cmap`,
:func:`_percentile_range` and :func:`_record_fl_plane` (which plane of a record is drawn) are imported
from :mod:`raman.app.well_compare_dialog` rather than reimplemented. The one thing that could not be
imported is the pixel path itself: that module hands back a ``QPixmap``, and a QPixmap may only be
touched on the GUI thread, while a full resolution export has to paint on a worker thread for minutes.
So :func:`_qimage` is a ``QImage`` twin of it, and
``test_the_board_shades_a_well_exactly_as_compare_wells_does`` pins the two together pixel for pixel
rather than leaving the claim to this comment.

**The export paints on the worker thread, and only on QImage.** Qt supports painting outside the GUI
thread on a QImage and not on a QPixmap, so nothing on the export path may touch one. Twenty four
wells at full resolution are minutes of decoding, and :func:`raman.session.figure_board.stream_export`
holds exactly one full frame at a time; this panel supplies the sink, which reduces each panel onto
the figure and reports progress. The whole run goes through ``qt_worker.run_task``: superseded by
group, guarded by a generation token, and written back onto a panel that checks it is still alive.

**What the board shows and what it refuses.** A panel with no fluorescence shows its bright field and
says so. A scale bar with no recorded pixel size is refused, with the model's reason printed in the
panel, because a bar drawn from an assumed default is a fabricated measurement printed on a figure
that goes into a paper. A panel whose brightness deviates from the shared range is allowed and is
LABELLED, both in the panel and in one line above the board, because a brightness difference the
reader can see must be a brightness difference the reader is told about. The deviation goes into the
exported file's pixels as well, and the export summary names the panels that carried one, because
neither the caption nor the warning above the board is painted into the image.

**A display control does not decide what is recorded.** Show Gate Overlay decides whether rings are
painted on the picture. It does not decide whether the per cell table is written: that follows the
threshold in Gate and Counts and nothing else. The two were one flag once, and since the tick box
ships unchecked the default export wrote no table at all and told the operator no threshold was set
while one was applied next door.
"""
from __future__ import annotations

import os

import numpy as np
from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

# The shading, the colour maps and the "why is there no picture" sentences are Compare Wells', not a
# second opinion. See the module docstring: these are private names, and importing them is the point.
from raman.app.well_compare_dialog import (
    _FL_COLORMAPS,
    _lut,
    _percentile_range,
    _record_fl_plane,
    _resolve_cmap,
)
from raman.core.app_logging import get_logger as _get_logger
from raman.session import figure_board as fb

_logger = _get_logger("figure_board_panel")

_INK = "#1F2933"
_MUTED = "#6E6E74"
_WARN_FG = "#6B5A1E"
_WARN_BG = "#FBF3DD"

#: ``qt_worker`` groups. Reading the records and exporting are separate jobs with separate lifetimes:
#: an export must not be cancelled because the operator ticked another well onto the board.
_READ_GROUP = "figure-board-read"
_EXPORT_GROUP = "figure-board-export"

#: The box one panel is drawn into on screen. Smaller than Compare Wells' 320, because that view shows
#: a handful of wells in a row and this one shows a whole plate in a grid.
_PANEL_BOX = 260

#: Ceiling on the exported figure, in pixels. A 24 panel board at 600 dpi and 4 inches a panel is
#: 12000 by 12000, which is 432 MB of RGB before anything is encoded. Refusing with the arithmetic
#: printed is better than a memory error out of Qt with nothing on screen to explain it.
_MAX_FIGURE_PX = 60_000_000

#: Gate overlay colours, chosen to read over Inferno, whose own ramp runs black to red to yellow.
#: Cyan is the one hue that ramp never reaches, so a positive cell cannot be confused with a bright
#: patch of the image.
_POSITIVE_INK = "#00E5FF"
_NEGATIVE_INK = "#C8C8D0"
_NO_READING_INK = "#FFFFFF"
#: A cell whose area was never recorded gets this radius in panel pixels. The model reports NaN for it
#: rather than inventing a size, and a fixed small dot is the honest way to draw "here, size unknown".
_UNKNOWN_RADIUS = 2.0

#: Widths the wrapping explanation labels are laid out at. See :class:`_WrappedLabel` for why a width
#: alone is not enough.
_TEXT_W = 360
_SIDE_TEXT_W = 210
_HINT_W = 900

_LABEL_PLATE = "#000000"
_BAR_INK = "#FFFFFF"

#: "Every field" rather than a shortlist, matching what Color Wells By offers on the plate beside this.
_LABEL_WELL_ONLY = "Well Name Only"
#: What a panel says when the field it is labelled by has no value for that well. A word rather than
#: a blank: a panel showing only its well name reads as "the operator chose no field", and those are
#: different facts about the experiment.
_UNSET_VALUE = "Not Set"

_NO_WELLS = ("No well is on the board yet. Tick the wells you want in the list on the left. A well "
             "has to have been opened at least once for there to be anything to draw.")
_NO_RECORDS = ("None of the ticked wells has a saved record. Open a well from the plate and return "
               "to the plate to record it, then come back here.")
_NO_THRESHOLD = ("No gate threshold is set, so there is nothing to draw over the cells. Set one in "
                 "the Gate and Counts tab.")
_OVERLAY_LEGEND = ("Gate overlay: a cyan ring is a positive cell, a grey ring is a negative one, and "
                   "a white ring is a cell with no reading. The ring covers the same area the cell "
                   "covers. A cell whose size was never recorded is drawn as a small dot.")
_NO_FL_PANEL = "Bright field shown. This well has no fluorescence to draw."
#: Said after the model's own refusal, and it is a statement of MECHANISM rather than a hope. The
#: board reads the well's saved view record and the export reads the well bundle. Those looked like
#: they could disagree, and this sentence used to promise the export might still draw a bar the
#: preview could not. It was WRONG, and the operator caught it: their plate has no WITec stage
#: calibration, yet every bundle manifest stores pixel_size_um = 0.363, because that widget is hidden
#: and ships at 0.363 and only a landmark fit ever overwrites it. Both readers now require evidence
#: the fit RAN (see view_repair._calibration_ran), so a well with no calibration gets no bar on
#: either surface. Kept as a sentence because the operator still deserves to know why not.
_BAR_FROM_BUNDLE = ("The export applies the same rule to the well bundle, so the figure carries no "
                    "bar either.")
_EXPORT_NO_LOADER = ("Full resolution export is not available here. This board was built without a "
                     "reader for the well bundles.")
_EXPORT_NO_GATE_CSV = ("No threshold is set, so no per cell table was written. A gate call needs a "
                       "threshold, and writing the table without one would put a column of calls in "
                       "a file that nobody set the cut for.")
_EXPORT_RUNNING = "Exporting. The window stays usable while this runs."


# --- a label that keeps room for what it says ---------------------------------------------------------

class _WrappedLabel(QLabel):
    """A wrapping explanation label that keeps enough HEIGHT for whatever it is told to say.

    This is not decoration. MEASURED on this panel, at a width of 360 px and text that needs 95 px of
    height: a plain word wrapped QLabel was given 38 px by its layout and painted the remaining three
    lines straight over the group box below it. Pinning the width does not fix it and neither does
    asking the size policy for ``heightForWidth`` (both measured: the layout still allocated 38 px
    while ``sizeHint`` said 95). What works is pinning the MINIMUM height to ``heightForWidth`` at the
    width the label will really be drawn at, and doing it again every time the text changes.

    So the re-pin lives in :meth:`setText` rather than at the call sites. These labels are rewritten
    constantly, with sentences of very different lengths that come out of the model, and a call site
    that forgot to re-pin would leave a sentence painted over its neighbour with nothing to notice it.
    """

    def __init__(self, width, parent=None):
        super().__init__(parent)
        self._wrap_width = int(width)
        self.setWordWrap(True)
        self.setFixedWidth(self._wrap_width)

    def setText(self, text):                          # noqa: N802 (Qt naming)
        super().setText(text)
        # RELEASE the previous pin before measuring. A widget's heightForWidth cannot come back
        # below its own minimum height, so measuring while the last pin is still on returns that pin
        # (measured: a 197 px paragraph replaced by one word still reported 197) and the label would
        # keep a paragraph of blank space under a one line sentence for the rest of the session.
        self.setMinimumHeight(0)
        # An EMPTY label answers -1, which Qt refuses as a size and warns about.
        self.setMinimumHeight(max(0, self.heightForWidth(self._wrap_width)))


# --- shading: Compare Wells' pixels, on a QImage so a worker thread may paint them ------------------

def _shaded_bytes(arr, levels, lut):
    """``arr`` mapped onto 0 to 255 through ``levels``, exactly as Compare Wells maps it.

    Line for line the same as :func:`raman.app.well_compare_dialog._pixmap`'s normalisation, including
    the NaN handling: an unrecorded pixel survives ``clip`` as NaN and would cast to an arbitrary byte,
    so it is sent to black rather than to whatever the cast produced.
    """
    a = np.asarray(arr, dtype=np.float32)
    lo, hi = float(levels[0]), float(levels[1])
    if hi <= lo:
        hi = lo + 1.0
    norm = np.clip((a - lo) / (hi - lo), 0.0, 1.0)
    norm = np.nan_to_num(norm, nan=0.0, posinf=1.0, neginf=0.0)
    return np.ascontiguousarray((norm * 255).astype(np.uint8))


def _qimage(arr, levels=None, lut=None):
    """A 2-D array as a QImage, shaded through ``levels`` and ``lut``.

    A QImage and not a QPixmap, and that is the whole reason this function exists rather than a call
    to Compare Wells' ``_pixmap``. Qt allows painting on a QImage from a worker thread and does not
    allow it on a QPixmap, and a full resolution export runs for minutes off the GUI thread.

    Anything that is not 2-D is REFUSED rather than drawn, for the reason that module gives: QImage is
    told the buffer is ``h * w`` grayscale bytes and does not complain when handed an ``(h, w, 3)``,
    it just renders the first third of the interleaved RGB as the picture.
    """
    from qtpy.QtGui import QImage
    a = np.asarray(arr)
    if a.size == 0:
        return QImage()
    if levels is None:
        levels = _percentile_range(a) or (0.0, 1.0)
    buf = _shaded_bytes(a, levels, lut)
    if buf.ndim != 2:
        _logger.warning("refusing to draw a %d-D panel %s as an image", buf.ndim, buf.shape)
        return QImage()
    h, w = buf.shape
    if lut is None:
        return QImage(buf.data, w, h, w, QImage.Format.Format_Grayscale8).copy()
    rgb = np.ascontiguousarray(np.asarray(lut)[buf])
    return QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()


def _rises(pair):
    """Is ``(low, high)`` a range a picture can be mapped between? Two finite numbers, in order."""
    try:
        low, high = float(pair[0]), float(pair[1])
    except (TypeError, ValueError, IndexError):
        return False
    return bool(np.isfinite(low) and np.isfinite(high) and high > low)


def _fit(image, box_h, box_w):
    """``image`` scaled to sit inside ``box_h`` by ``box_w`` with its aspect ratio kept."""
    if image.isNull():
        return image
    return image.scaled(int(box_w), int(box_h), Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)


# --- decoration: the label, the gate and the bar, painted into the picture --------------------------

def _decorate(image, *, label="", overlay=None, bar=None):
    """Paint the panel label, the gate overlay and the scale bar onto ``image``, and RETURN it.

    Returns the image because it may not be the one that was passed in. See the depth check below;
    callers must use the return value rather than assuming the argument was decorated in place.

    Everything drawn here is part of the FIGURE, so it is painted into the picture rather than laid
    out beside it: what the operator arranges on screen is what comes out of the export. The operator
    information that is not part of the figure (why a bar was refused, that a panel deviates from the
    shared brightness) is a caption under the panel on screen and never enters the image.

    ``overlay`` must already be in THIS image's pixels. The model computes it in the record's own
    space and :func:`raman.session.figure_board.rescale_overlay` moves it; doing that conversion here
    would be a second copy of the scaling rule.
    """
    from qtpy.QtGui import QColor, QFont, QImage, QPainter, QPen
    if image.isNull():
        return image
    if image.depth() < 24:
        # A GRAYSCALE PANEL CANNOT HOLD A COLOURED MARK. QPainter maps the pen through the image's
        # own format, so a cyan ring drawn on a Format_Grayscale8 panel comes out grey and a positive
        # cell becomes indistinguishable from a negative one. That is the whole content of the
        # overlay, lost silently, and it happens on two real paths: the operator choosing Grayscale,
        # and any panel that falls back to a bright field or to its own stretch. Found by a mutation
        # test that expected cyan on a grayscale export and found none of it.
        image = image.convertToFormat(QImage.Format.Format_RGB32)
    painter = QPainter()
    if not painter.begin(image):
        _logger.warning("could not open a painter on a %dx%d panel", image.width(), image.height())
        return image
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if overlay is not None:
            _paint_overlay(painter, overlay)
        font = QFont()
        font.setPixelSize(max(10, int(round(image.height() * 0.055))))
        font.setBold(True)
        painter.setFont(font)
        if bar is not None and bar.drawable:
            _paint_bar(painter, image, bar)
        if label:
            _paint_label(painter, image, label, QColor(_LABEL_PLATE), QPen(QColor(_BAR_INK)))
    finally:
        # An un-ended QPainter takes Qt down at teardown with no traceback. It has happened here.
        painter.end()
    return image


def _paint_overlay(painter, overlay):
    """One ring per cell: positives last, so the cells the gate selected are never hidden."""
    from qtpy.QtCore import QPointF
    from qtpy.QtGui import QColor, QPen
    x = np.asarray(overlay.x, dtype=float)
    y = np.asarray(overlay.y, dtype=float)
    radius = np.asarray(overlay.radius, dtype=float)
    positive = np.asarray(overlay.positive, dtype=bool)
    measured = np.asarray(overlay.measured, dtype=bool)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for ink, keep in ((_NO_READING_INK, ~measured), (_NEGATIVE_INK, measured & ~positive),
                      (_POSITIVE_INK, positive)):
        pen = QPen(QColor(ink))
        pen.setWidthF(1.2)
        painter.setPen(pen)
        for i in np.flatnonzero(keep):
            r = float(radius[i])
            if not np.isfinite(r) or r <= 0:
                r = _UNKNOWN_RADIUS          # size unknown, so a dot rather than an invented disc
            painter.drawEllipse(QPointF(float(x[i]), float(y[i])), r, r)


def _paint_bar(painter, image, bar):
    """The scale bar, bottom right, with its length written above it."""
    from qtpy.QtCore import QRectF
    from qtpy.QtGui import QColor
    length = float(bar.length_px)
    margin = max(6.0, image.height() * 0.04)
    height = max(3.0, image.height() * 0.012)
    right = image.width() - margin
    bottom = image.height() - margin
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(_BAR_INK))
    painter.drawRect(QRectF(right - length, bottom - height, length, height))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QColor(_BAR_INK))
    gap = max(3.0, image.height() * 0.012)
    text = QRectF(right - max(length, image.width() * 0.4) - 4.0,
                  bottom - height - painter.fontMetrics().height() - gap,
                  max(length, image.width() * 0.4), painter.fontMetrics().height())
    painter.drawText(text, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                     bar.label)


def _paint_label(painter, image, text, plate, pen):
    """The panel label, top left, on a translucent plate so it reads over a bright field too."""
    from qtpy.QtCore import QRectF
    metrics = painter.fontMetrics()
    pad = max(3.0, image.height() * 0.012)
    width = min(float(image.width()) - 2 * pad, float(metrics.horizontalAdvance(text)) + 2 * pad)
    box = QRectF(pad, pad, width, metrics.height() + pad)
    plate.setAlpha(150)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(plate)
    painter.drawRect(box)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(pen)
    painter.drawText(box.adjusted(pad, 0, -pad, 0),
                     int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)


# --- the export, on a worker thread, QImage only ----------------------------------------------------

def _figure_image(plan):
    """A blank figure at the plan's pixel size, white, at the plan's DPI.

    The DPI is written into the file rather than only used to size it. A journal asking for 300 dpi
    wants the file to SAY 300 dpi, and an image that is the right number of pixels with no resolution
    tag gets placed at whatever the layout program assumes.
    """
    from qtpy.QtGui import QColor, QImage
    height, width = int(plan.figure_px[0]), int(plan.figure_px[1])
    image = QImage(width, height, QImage.Format.Format_RGB888)
    image.fill(QColor("#FFFFFF"))
    dots_per_metre = int(round(float(plan.dpi) / 0.0254))
    image.setDotsPerMeterX(dots_per_metre)
    image.setDotsPerMeterY(dots_per_metre)
    return image


def _export_panel_image(plan, rendered, label, lut):
    """One reduced panel as a decorated QImage, fitted to the plan's panel size.

    The overlay and the bar arrive in the REDUCED panel's pixels, and the last fit into the cell
    shrinks the picture again, so both are moved by that final factor. Getting it wrong puts every
    mark a fraction of a cell out and draws a bar of the wrong length, and neither looks wrong.
    """
    plane = rendered.fluorescence
    levels = None
    if plane is not None and rendered.display is not None and rendered.display.usable:
        levels = (rendered.display.low, rendered.display.high)
    if plane is None:
        plane = rendered.bright_field           # no fluorescence: the bright field, on its own stretch
    if plane is None:
        return None
    image = _fit(_qimage(plane, levels=levels, lut=(lut if levels is not None else None)),
                 plan.panel_px[0], plan.panel_px[1])
    if image.isNull():
        return None
    native_h, native_w = rendered.rendered_px
    scale_y = image.height() / float(native_h or 1)
    scale_x = image.width() / float(native_w or 1)
    overlay = (fb.rescale_overlay(rendered.overlay, scale_y, scale_x)
               if rendered.overlay is not None else None)
    bar = rendered.bar
    if bar is not None and bar.drawable:
        bar = fb.ScaleBar(bar.um, bar.um_per_px, float(bar.length_px) * scale_x, bar.label, "")
    return _decorate(image, label=label, overlay=overlay, bar=bar)


def _export_work(plan, load_panel, labels, cmap_name, paths, records, task=None):
    """Render the whole figure and write it, with the per cell table beside it.

    Runs on a worker thread. It touches QImage and QPainter, which Qt supports off the GUI thread, and
    it must never touch a QPixmap or a widget. Everything it needs was snapshotted by the caller.
    """
    from qtpy.QtGui import QPainter
    lut = _lut(cmap_name)
    figure = _figure_image(plan)
    total = max(1, len(plan.layout.panels))
    painted = {"n": 0}
    no_bar = []
    deviating = []
    noted = []
    painter = QPainter()
    if not painter.begin(figure):
        raise RuntimeError("could not open a painter on the figure")
    try:
        def _sink(rendered):
            image = _export_panel_image(plan, rendered, labels.get(rendered.panel.well_id, ""), lut)
            if image is not None:
                top = rendered.panel.row * plan.panel_px[0]
                left = rendered.panel.col * plan.panel_px[1]
                painter.drawImage(int(left + (plan.panel_px[1] - image.width()) // 2),
                                  int(top + (plan.panel_px[0] - image.height()) // 2), image)
            # Which panels ended up WITHOUT the bar that was asked for. The board reads the view
            # record and the export reads the well bundle, but both now demand the same evidence that
            # a landmark fit actually measured the scale, so they cannot disagree about whether a bar
            # is earned. A manifest's pixel_size_um alone does NOT earn one: it is a hidden widget's
            # shipped default on any well that was never registered against the stage.
            if plan.scale_bar_um > 0 and (rendered.bar is None or not rendered.bar.drawable):
                no_bar.append(rendered.panel.well_id)
            # Which panels were NOT on the shared brightness, taken off the panel that was actually
            # rendered rather than off the board's own state. On screen the deviation is a caption
            # under the panel and a warning above the board, and neither is painted into the image,
            # so without this the file carries no record at all that a panel was contrasted its own
            # way. Reported at the moment the operator writes the file, which is the moment they can
            # still decide not to.
            shown = rendered.display
            if shown is not None and not shown.shared and shown.usable:
                deviating.append((rendered.panel.well_id, float(shown.low), float(shown.high)))
            # Why a panel came out without what it should show (its numbers' colour has no file, a
            # channel it does not carry, a gate that could not be drawn). None of it is painted into
            # the image, so the summary is the one place the operator is told.
            if rendered.note:
                noted.append((rendered.panel.well_id, rendered.note))
            painted["n"] += 1
            if task is not None:
                task.report((painted["n"], total))
        report = fb.stream_export(plan, load_panel, _sink)
    finally:
        painter.end()
    saved = bool(figure.save(paths["image"]))
    wrote_csv = False
    if paths.get("csv") and plan.threshold is not None:
        fb.write_per_cell_csv(paths["csv"], records, threshold=plan.threshold,
                              quantity=plan.quantity)
        wrote_csv = True
    return {"report": report, "image": paths["image"], "csv": paths.get("csv"),
            "saved": saved, "wrote_csv": wrote_csv, "no_bar": no_bar,
            "asked_for_bar": plan.scale_bar_um > 0, "deviating": deviating, "noted": noted}


# --- the panel ---------------------------------------------------------------------------------------

class FigureBoardPanel(QWidget):
    """Arrange wells into a grid, look at them under one brightness, and export the figure.

    Every dependency is injected, so the board is constructible headless with no experiment on disk:

    * ``load_records(well_ids)`` returns ``[(well_id, view record), ...]``. Called on a WORKER thread,
      so it must touch no Qt: the app passes a reader over ``well_view.read_view_record``.
    * ``available_wells()`` returns the well ids that have a record, in plate order.
    * ``resolve_field(well_id, key)`` returns ``(value, source)``, which is
      :meth:`raman.session.experiment.Experiment.resolve_field`. Omit it and the panels are labelled
      by well name alone.
    * ``gate()`` returns the Gate and Counts tab's ``{'threshold', 'quantity'}`` or ``None``. This
      panel never keeps a threshold of its own: a figure whose dots disagreed with that tab's table
      would be worse than a figure with no dots.
    * ``export_loader(panel)`` returns a :class:`raman.session.figure_board.FullPanel` at full
      resolution; the app passes ``figure_board.bundle_panel_loader(folder)``. Omit it and export is
      offered but refused, with the reason.
    * ``pick_save_path(suggested)`` returns where to write, so a test can export without a dialog.
    """

    def __init__(self, *, load_records, available_wells, resolve_field=None, gate=None,
                 export_loader=None, pick_save_path=None, parent=None):
        super().__init__(parent)
        self._load_records = load_records
        self._available_wells = available_wells
        self._resolve_field = resolve_field
        self._gate = gate
        self._export_loader = export_loader
        self._pick_save_path = pick_save_path
        #: Every offered well in the operator's order, and the subset ticked onto the board. Order is
        #: kept for the unticked ones too, so un-ticking and re-ticking a well does not move it.
        self._order = []
        self._chosen = set()
        self._records = {}          # well id -> the view record, images included
        self._planes = {}           # well id -> the 2-D fluorescence plane a panel draws
        self._panel_notes = {}      # well id -> the sentences printed under that panel
        self._colours = {}          # well id -> the colour key its plane is ranged with
        self._colour_notes = {}     # well id -> why its numbers' colour has no picture, when that is why
        self._overrides = {}        # well id -> (low, high) the operator set for that panel alone
        self._shared = None         # the one DisplayRange when every panel drawn is one colour, else None
        self._shared_by_colour = {}  # colour key -> the DisplayRange pooled over that colour's panels
        self._ranges = {}           # well id -> the DisplayRange that panel was drawn with
        self._layout_note = ""      # why the grid on screen is not the grid that was asked for
        self._override_note = ""    # why a brightness the operator typed was not applied
        self._unreadable = []       # ticked wells whose record could not be read
        self._generation = 0        # bumped per read; an older result is dropped rather than painted
        self._export_generation = 0
        self._syncing = False       # guards the well list against its own itemChanged during a resync
        self._levels_seeded = False  # have the override spin boxes been given the shared range yet?
        self._panel_labels = {}     # well id -> the QLabel its picture is drawn into
        self._cmap_name = _resolve_cmap(_FL_COLORMAPS[0][1])
        self._build()
        self.refresh_wells()

    # ---- construction ------------------------------------------------------------------------------
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self._build_body())
        outer.addWidget(scroll, 1)
        outer.addLayout(self._build_footer())

    def _build_body(self):
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(8)

        head = QLabel("Figure Board")
        head.setStyleSheet(f"color:{_INK}; font-size:14px; font-weight:600;")
        v.addWidget(head)
        hint = _WrappedLabel(_HINT_W)
        hint.setText("Tick the wells you want, drag them into the order you want, and choose the "
                     "grid. Every panel is drawn on one shared brightness so a brighter panel is a "
                     "brighter well. Export re-reads the wells at full resolution, so the figure is "
                     "not the screen picture enlarged.")
        hint.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        v.addWidget(hint)

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self._build_wells_box(), 0)
        controls = QVBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(self._build_grid_box())
        controls.addWidget(self._build_appearance_box())
        controls.addWidget(self._build_brightness_box())
        controls.addWidget(self._build_export_box())
        controls.addStretch(1)
        row.addLayout(controls, 0)
        row.addStretch(1)
        v.addLayout(row)

        self._notice = _WrappedLabel(_HINT_W)
        self._notice.setVisible(False)
        self._notice.setStyleSheet(f"color:{_WARN_FG}; background:{_WARN_BG}; padding:6px 10px; "
                                   f"border-radius:4px; font-size:11px;")
        v.addWidget(self._notice)

        self._board_host = QWidget()
        self._board = QGridLayout(self._board_host)
        self._board.setHorizontalSpacing(10)
        self._board.setVerticalSpacing(10)
        v.addWidget(self._board_host, 1)
        v.addStretch(1)
        return body

    def _build_wells_box(self):
        box = QGroupBox("Wells On The Board")
        lay = QVBoxLayout(box)
        lay.setSpacing(6)
        note = _WrappedLabel(_SIDE_TEXT_W)
        note.setText("Tick to put a well on the board. Drag a well up or down to move its panel.")
        note.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        lay.addWidget(note)
        self._well_list = QListWidget()
        self._well_list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self._well_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._well_list.setMinimumWidth(200)
        self._well_list.setMinimumHeight(240)
        self._well_list.setToolTip("The order here is the order of the panels, left to right and top "
                                   "to bottom.")
        self._well_list.itemChanged.connect(self._on_well_toggled)
        self._well_list.model().rowsMoved.connect(self._on_rows_moved)
        lay.addWidget(self._well_list, 1)
        buttons = QHBoxLayout()
        every = QPushButton("Tick Every Well")
        every.clicked.connect(lambda *_a: self._set_every_well(True))
        buttons.addWidget(every)
        none_of = QPushButton("Untick Every Well")
        none_of.clicked.connect(lambda *_a: self._set_every_well(False))
        buttons.addWidget(none_of)
        lay.addLayout(buttons)
        return box

    def _build_grid_box(self):
        box = QGroupBox("Grid")
        lay = QHBoxLayout(box)
        lay.setSpacing(6)
        lay.addWidget(QLabel("Rows:"))
        self._rows = self._grid_spin()
        lay.addWidget(self._rows)
        lay.addWidget(QLabel("Columns:"))
        self._cols = self._grid_spin()
        lay.addWidget(self._cols)
        lay.addStretch(1)
        return box

    def _grid_spin(self):
        """A grid side, where zero means "work it out". Zero reads as Automatic, never as an empty
        grid: a spin box that could be set to a real zero would let the operator ask for a figure
        with no rows in it."""
        spin = QSpinBox()
        spin.setRange(0, 24)
        spin.setValue(0)
        spin.setSpecialValueText("Automatic")
        spin.setMaximumWidth(110)
        spin.setToolTip("Leave both on Automatic for a near square grid. Set one and the other "
                        "follows from how many wells are ticked.")
        spin.wheelEvent = lambda e: e.ignore()
        spin.valueChanged.connect(lambda *_a: self._redraw())
        return spin

    def _build_appearance_box(self):
        box = QGroupBox("Panels")
        lay = QVBoxLayout(box)
        lay.setSpacing(6)

        first = QHBoxLayout()
        first.addWidget(QLabel("Label Panels By:"))
        self._label_by = QComboBox()
        self._label_by.addItem(_LABEL_WELL_ONLY, "")
        for key, label in _label_fields():
            self._label_by.addItem(label, key)
        self._label_by.setToolTip("What each panel says, beside its well name. The value is resolved "
                                  "the same way the parameter editor resolves it, so a plate default "
                                  "shows where a well has no value of its own.")
        self._label_by.wheelEvent = lambda e: e.ignore()
        self._label_by.currentIndexChanged.connect(lambda *_a: self._redraw())
        first.addWidget(self._label_by)
        first.addStretch(1)
        lay.addLayout(first)

        second = QHBoxLayout()
        second.addWidget(QLabel("Fluorescence Color:"))
        self._cmap = QComboBox()
        for text, name in _FL_COLORMAPS:
            self._cmap.addItem(text, name)
        index = self._cmap.findData(self._cmap_name)
        if index >= 0:
            self._cmap.setCurrentIndex(index)
        self._cmap.setToolTip("Both maps get lighter as the value gets higher, so a brighter pixel "
                              "holds a higher recorded value. Color is a display choice. It changes "
                              "no number on this page.")
        self._cmap.wheelEvent = lambda e: e.ignore()
        self._cmap.currentIndexChanged.connect(self._on_colormap_changed)
        second.addWidget(self._cmap)
        second.addStretch(1)
        lay.addLayout(second)

        third = QHBoxLayout()
        self._show_bar = QCheckBox("Show Scale Bar")
        self._show_bar.setChecked(True)
        self._show_bar.setToolTip("A bar is drawn only where the well records how many micrometres a "
                                  "pixel is. Where it does not, the panel says so instead of showing "
                                  "a bar of a guessed length.")
        self._show_bar.stateChanged.connect(lambda *_a: self._redraw())
        third.addWidget(self._show_bar)
        self._bar_um = QDoubleSpinBox()
        self._bar_um.setRange(0.1, 10000.0)
        self._bar_um.setDecimals(1)
        self._bar_um.setValue(50.0)
        self._bar_um.setSuffix(" µm")
        self._bar_um.setMaximumWidth(110)
        self._bar_um.wheelEvent = lambda e: e.ignore()
        self._bar_um.valueChanged.connect(lambda *_a: self._redraw())
        third.addWidget(self._bar_um)
        third.addStretch(1)
        lay.addLayout(third)

        self._show_gate = QCheckBox("Show Gate Overlay")
        self._show_gate.setToolTip("Ring every cell by what the threshold called it, so the picture "
                                   "and the counts can be checked against each other.")
        self._show_gate.stateChanged.connect(lambda *_a: self._redraw())
        lay.addWidget(self._show_gate)
        self._gate_note = _WrappedLabel(_TEXT_W)
        self._gate_note.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        lay.addWidget(self._gate_note)
        return box

    def _build_brightness_box(self):
        box = QGroupBox("Brightness")
        lay = QVBoxLayout(box)
        lay.setSpacing(6)
        self._shared_lbl = _WrappedLabel(_TEXT_W)
        self._shared_lbl.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        lay.addWidget(self._shared_lbl)

        row = QHBoxLayout()
        row.addWidget(QLabel("Panel:"))
        self._override_well = QComboBox()
        self._override_well.setMinimumWidth(90)
        self._override_well.wheelEvent = lambda e: e.ignore()
        row.addWidget(self._override_well)
        row.addWidget(QLabel("Low:"))
        self._override_low = self._level_spin()
        row.addWidget(self._override_low)
        row.addWidget(QLabel("High:"))
        self._override_high = self._level_spin()
        row.addWidget(self._override_high)
        row.addStretch(1)
        lay.addLayout(row)

        buttons = QHBoxLayout()
        apply_one = QPushButton("Use This Range For This Panel")
        apply_one.setToolTip("Draw this one panel on its own brightness. The panel is labelled as "
                             "deviating, on screen and in the exported figure.")
        apply_one.clicked.connect(self._on_apply_override)
        buttons.addWidget(apply_one)
        clear = QPushButton("Share One Brightness Again")
        clear.setToolTip("Put every panel back on the one pooled range.")
        clear.clicked.connect(self._on_clear_overrides)
        buttons.addWidget(clear)
        buttons.addStretch(1)
        lay.addLayout(buttons)

        self._deviation_lbl = _WrappedLabel(_TEXT_W)
        self._deviation_lbl.setStyleSheet(f"color:{_WARN_FG}; font-size:11px;")
        self._deviation_lbl.setVisible(False)
        lay.addWidget(self._deviation_lbl)
        return box

    @staticmethod
    def _level_spin():
        spin = QDoubleSpinBox()
        spin.setRange(-1e9, 1e9)
        spin.setDecimals(1)
        spin.setMaximumWidth(110)
        spin.wheelEvent = lambda e: e.ignore()
        return spin

    def _build_export_box(self):
        box = QGroupBox("Export")
        lay = QVBoxLayout(box)
        lay.setSpacing(6)
        row = QHBoxLayout()
        row.addWidget(QLabel("Resolution:"))
        self._dpi = QSpinBox()
        self._dpi.setRange(72, 1200)
        self._dpi.setValue(300)
        self._dpi.setSuffix(" dpi")
        self._dpi.setMaximumWidth(110)
        self._dpi.wheelEvent = lambda e: e.ignore()
        self._dpi.valueChanged.connect(lambda *_a: self._refresh_export_note())
        row.addWidget(self._dpi)
        row.addWidget(QLabel("Panel Width:"))
        self._panel_w = self._inch_spin()
        row.addWidget(self._panel_w)
        row.addWidget(QLabel("Panel Height:"))
        self._panel_h = self._inch_spin()
        row.addWidget(self._panel_h)
        row.addStretch(1)
        lay.addLayout(row)

        buttons = QHBoxLayout()
        self._export_btn = QPushButton("Export Figure And Table")
        self._export_btn.setToolTip("Write the figure at the chosen resolution, and the per cell "
                                    "table beside it. Every well is re-read at full resolution, one "
                                    "at a time, so this takes minutes on a full plate.")
        self._export_btn.clicked.connect(self._on_export)
        buttons.addWidget(self._export_btn)
        buttons.addStretch(1)
        lay.addLayout(buttons)

        self._export_note = _WrappedLabel(_TEXT_W)
        self._export_note.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        lay.addWidget(self._export_note)
        return box

    def _inch_spin(self):
        spin = QDoubleSpinBox()
        spin.setRange(0.2, 20.0)
        spin.setDecimals(2)
        spin.setValue(2.5)
        spin.setSuffix(" in")
        spin.setMaximumWidth(110)
        spin.wheelEvent = lambda e: e.ignore()
        spin.valueChanged.connect(lambda *_a: self._refresh_export_note())
        return spin

    def _build_footer(self):
        foot = QHBoxLayout()
        foot.setContentsMargins(10, 4, 10, 8)
        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setStyleSheet(f"color:{_MUTED}; font-size:11px;")
        foot.addWidget(self._status, 1)
        return foot

    # ---- the well list -----------------------------------------------------------------------------
    def refresh_wells(self):
        """Re-read which wells are on offer and keep the operator's order over the ones that survive.

        A well that has gone (a different experiment was opened) drops out; a new one is appended
        rather than sorted in, so nothing already arranged moves under the operator.
        """
        try:
            offered = [str(w) for w in self._available_wells()]
        except Exception:
            _logger.exception("could not list the wells for the figure board")
            offered = []
        seen = set(offered)
        order = [w for w in self._order if w in seen]
        order += [w for w in offered if w not in set(order)]
        self._order = order
        self._chosen = {w for w in self._chosen if w in seen}
        self._overrides = {w: v for w, v in self._overrides.items() if w in seen}
        self._sync_list()
        self.reload()

    def _sync_list(self):
        """Rewrite the list from :attr:`_order`. The model owns the order; the list displays it."""
        self._syncing = True
        try:
            self._well_list.clear()
            for well_id in self._order:
                item = QListWidgetItem(well_id)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if well_id in self._chosen
                                   else Qt.CheckState.Unchecked)
                self._well_list.addItem(item)
        finally:
            self._syncing = False

    def _on_well_toggled(self, item):
        if self._syncing:
            return
        well_id = item.text()
        if item.checkState() == Qt.CheckState.Checked:
            self._chosen.add(well_id)
        else:
            self._chosen.discard(well_id)
        self.reload()

    def _on_rows_moved(self, _parent, start, _end, _dest_parent, row):
        """A panel was dragged. The new order comes from the MODEL, not from the list.

        Qt reports the destination as the row the item would be inserted BEFORE, counted while the
        item is still in place, so dragging downward names a row one past where the item lands.
        :func:`raman.session.figure_board.move_panel` takes a destination INDEX in the final list, so
        the two differ by one in exactly that direction. Converting here and then resyncing the list
        from the model keeps one source of truth: if the two ever disagreed, the picture would follow
        the model and the list the operator dragged would follow Qt.
        """
        if self._syncing:
            return
        target = int(row) - 1 if int(row) > int(start) else int(row)
        self.move_panel_to(int(start), target)

    def move_panel_to(self, from_index, to_index):
        """Move the panel at ``from_index`` to ``to_index`` and redraw. The drag handler's own body,
        exposed so a reorder can be exercised without synthesising a drop."""
        try:
            self._order = fb.move_panel(self._order, from_index, to_index)
        except IndexError:
            _logger.debug("a panel was dragged to a position that does not exist", exc_info=True)
            return
        self._sync_list()
        self._redraw()

    def _set_every_well(self, on):
        self._chosen = set(self._order) if on else set()
        self._sync_list()
        self.reload()

    def board_wells(self):
        """The wells that are on the board, in panel order. The one place that answer is derived."""
        return [w for w in self._order if w in self._chosen]

    # ---- reading the records -----------------------------------------------------------------------
    def reload(self):
        """Read the ticked wells' records off the UI thread, then redraw.

        A record is about 4.5 MB and a plate is 24 of them, so this is the one expensive thing the
        board does before an export. It goes through ``qt_worker.run_task`` like every other
        background job here, superseded by group so a fast run of ticks does not queue up reads
        nobody is waiting for, and guarded by a token so a slow one cannot paint over a newer board.
        """
        from raman.core.qt_worker import cancel_group, run_task
        wanted = [w for w in self.board_wells() if w not in self._records]
        self._generation += 1
        token = self._generation
        if not wanted:
            cancel_group(_READ_GROUP)
            self._redraw()
            return
        self._status.setText(f"Reading {', '.join(wanted)}.")
        loader = self._load_records
        run_task(lambda: loader(list(wanted)),
                 on_done=lambda payload: self._on_records(token, payload, list(wanted)),
                 on_error=lambda exc: self._on_records(token, None, list(wanted), error=exc),
                 group=_READ_GROUP, name=_READ_GROUP)

    def _on_records(self, token, payload, wanted, error=None):
        """Take a finished read, on the main thread, if the board still wants it."""
        if token != self._generation:
            return
        try:
            self._status.text()
        except RuntimeError:                       # the panel's C++ half went away under the read
            return
        if error is not None or payload is None:
            _logger.debug("the figure board read did not complete: %r", error)
            self._unreadable = list(wanted)
        else:
            got = {str(well_id): record for well_id, record in payload}
            self._records.update(got)
            # A well whose RECORD was just replaced must lose its cached plane with it. The plane
            # cache is keyed by well and skipped when it already holds one, so without this a well
            # re-read after a repair would go on being drawn from the pixels of the record it no
            # longer has, with a caption from that record too. Found by mutation: the superseded
            # read guard could not be shown to matter, because the stale plane was masking it.
            for well_id in got:
                self._planes.pop(well_id, None)
                self._panel_notes.pop(well_id, None)
                self._colours.pop(well_id, None)
                self._colour_notes.pop(well_id, None)
            self._unreadable = [w for w in wanted if w not in got]
        self._status.setText("")
        self._redraw()

    # ---- drawing -----------------------------------------------------------------------------------
    def _redraw(self):
        """Rebuild the board from the records in hand. Cheap: no file is read here."""
        wells = [w for w in self.board_wells() if w in self._records]
        self._resolve_planes(wells)
        # One range per COLOUR, never one over two stains (fb.colour_display_ranges); on a board of one
        # colour that is exactly the one shared range it always was.
        self._shared_by_colour = fb.colour_display_ranges(
            [(self._colours.get(w), self._planes.get(w)) for w in wells])
        self._shared = (next(iter(self._shared_by_colour.values()))
                        if len(self._shared_by_colour) == 1 else None)
        try:
            self._ranges = self._colour_panel_ranges(wells)
        except ValueError as exc:
            # The model REFUSES an override it cannot honour rather than ignoring it, which is what
            # makes this reachable at all: an override for a well that has just left the board, or a
            # range that does not rise. Both are dropped here, and both conditions are removed before
            # the retry, so the second call cannot raise the way a "drop the stale ones" retry could.
            _logger.info("dropping a panel brightness the model refused: %s", exc)
            self._overrides = {w: pair for w, pair in self._overrides.items()
                               if w in set(wells) and _rises(pair)}
            self._ranges = self._colour_panel_ranges(wells)
        layout = self._layout_for(wells)
        self._refresh_override_wells(wells)
        self._paint_board(layout)
        self._refresh_notices(wells)
        self._refresh_export_note()

    def _colour_panel_ranges(self, wells):
        """``{well_id: DisplayRange}``: each drawn panel on its own colour's shared range, a deviation
        where the operator set one.

        A panel with no plane draws its bright field on its own stretch, so which range it is filed
        under changes no pixel; it goes with the first colour so every well on the board has one. So
        does an override naming a well that is no longer on the board, so the model refuses it exactly
        as it did when there was one range, and :meth:`_redraw` drops it.
        """
        keys = list(self._shared_by_colour)
        on_board = set(wells)

        def _key(well_id):
            return self._colours.get(well_id) if self._planes.get(well_id) is not None else keys[0]

        ranges = {}
        for key in keys:
            members = [w for w in wells if _key(w) == key]
            mine = {w: pair for w, pair in self._overrides.items()
                    if w in members or (key == keys[0] and w not in on_board)}
            ranges.update(fb.panel_display_ranges(members, self._shared_by_colour[key], mine))
        return ranges

    def _resolve_planes(self, wells):
        """Decide what each panel draws, or what it says instead. Compare Wells' rule, not a second
        one: the same reader, so a thumbnail this app calls damaged is called damaged here too, and
        the same plane, the colour of the numbers and rings drawn over it."""
        for well_id in wells:
            if well_id in self._planes:
                continue
            record = self._records.get(well_id) or {}
            # A record's own "fl" is its per cell readout column; the picture is "fl_image".
            plane, note, colour, label = _record_fl_plane(dict(record, fl=record.get("fl_image")))
            self._planes[well_id] = plane
            self._panel_notes[well_id] = note
            self._colours[well_id] = colour
            if plane is None and colour is None and label:
                # A picture exists but not of the colour the numbers are: said under the panel in
                # place of "no fluorescence", which would read as an unstained well.
                self._colour_notes[well_id] = note

    def _layout_for(self, wells):
        """The grid, from the model, with the operator's rows and columns where they set them.

        A grid too small to hold the wells is REFUSED by the model, and refusing is right: silently
        dropping the last panels would produce a figure missing wells the operator ticked. The board
        then falls back to the automatic grid and SAYS which grid it drew and why.
        """
        self._layout_note = ""
        rows = self._rows.value() or None
        cols = self._cols.value() or None
        try:
            return fb.layout_board(wells, rows=rows, cols=cols)
        except ValueError as exc:
            self._layout_note = str(exc)
            return fb.layout_board(wells)

    def _paint_board(self, layout):
        self._clear_board()
        self._panel_labels = {}
        lut = _lut(self._cmap_name)
        for panel in layout.panels:
            self._board.addWidget(self._panel_widget(panel.well_id, lut), panel.row, panel.col,
                                  Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._board.setRowStretch(layout.rows, 1)
        self._board.setColumnStretch(layout.cols, 1)

    def panel_image(self, well_id):
        """The picture ON ONE PANEL, as a QImage, or ``None`` when that panel shows a sentence.

        Read back off the widget rather than out of a cache. A cleared board can still be drawn, and
        a picture that was computed is not the same fact as a picture that is on screen: this returns
        the second one, which is the one a reader is looking at.
        """
        label = self._panel_labels.get(well_id)
        if label is None:
            return None
        try:
            pixmap = label.pixmap()
        except RuntimeError:
            return None
        if pixmap is None or pixmap.isNull():
            return None
        return pixmap.toImage()

    def _clear_board(self):
        """Empty the grid. ``setParent(None)`` BEFORE ``deleteLater``, always.

        Taking a widget out of a layout leaves it parented and still painting at its old geometry, and
        the delete only lands when the event loop next spins, so the previous board can be on screen
        underneath the new one. That has cost this project three separate bugs.
        """
        while self._board.count():
            item = self._board.takeAt(0)
            old = item.widget()
            if old is not None:
                old.setParent(None)
                old.deleteLater()

    def _panel_widget(self, well_id, lut):
        """One well: the picture with its label, gate and bar drawn in, and its notes underneath."""
        holder = QWidget()
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        picture = QLabel()
        picture.setFixedSize(_PANEL_BOX, _PANEL_BOX)
        picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        picture.setStyleSheet("border:1px solid #C9C9CF; border-radius:3px;")
        image, notes = self._panel_image(well_id, lut)
        if image is not None and not image.isNull():
            from qtpy.QtGui import QPixmap
            picture.setPixmap(QPixmap.fromImage(image))
        else:
            picture.setText(self._panel_notes.get(well_id) or "")
            picture.setWordWrap(True)
            picture.setStyleSheet(f"color:{_MUTED}; font-size:11px; border:1px dashed #C9C9CF; "
                                  f"border-radius:3px; padding:12px 8px;")
        picture.setToolTip(f"{well_id}. {self.panel_label(well_id)}")
        self._panel_labels[well_id] = picture
        lay.addWidget(picture)
        caption = _WrappedLabel(_PANEL_BOX)
        caption.setText(" ".join(notes))
        caption.setStyleSheet(f"color:{_MUTED}; font-size:10px;")
        lay.addWidget(caption)
        holder.setToolTip(picture.toolTip())
        return holder

    def _panel_image(self, well_id, lut):
        """``(QImage or None, [note, ...])`` for one well at board size."""
        notes = []
        record = self._records.get(well_id) or {}
        plane = self._planes.get(well_id)
        display = self._ranges.get(well_id)
        levels = None
        if plane is not None:
            # Moved here, at the drawing, rather than in _resolve_planes: the shared brightness is
            # pooled over the thumbnails as the record holds them, which is what the export reuses.
            plane = fb.thumbnail_in_bf_frame(plane, record, self._colours.get(well_id))
        if plane is None:
            plane = record.get("bf")
            if plane is not None:
                notes.append(self._colour_notes.get(well_id) or _NO_FL_PANEL)
        elif display is not None and display.usable:
            levels = (display.low, display.high)
        if plane is None:
            return None, notes
        if display is not None and display.note:
            notes.append(display.note)
        image = _fit(_qimage(plane, levels=levels, lut=(lut if levels is not None else None)),
                     _PANEL_BOX, _PANEL_BOX)
        if image.isNull():
            return None, notes
        source_h, source_w = (int(n) for n in np.asarray(plane).shape[:2])
        scale_y = image.height() / float(source_h or 1)
        scale_x = image.width() / float(source_w or 1)
        overlay, overlay_note = self._panel_overlay(record, scale_y, scale_x)
        if overlay_note:
            notes.append(overlay_note)
        bar, bar_note = self._panel_bar(record, scale_x)
        if bar_note:
            notes.append(bar_note)
        # The RETURN value, never the argument: a grayscale panel is converted on the way in.
        image = _decorate(image, label=self.panel_label(well_id), overlay=overlay, bar=bar)
        return image, notes

    def _panel_overlay(self, record, scale_y, scale_x):
        """The gate overlay for one panel, in that panel's drawn pixels, or the reason there is none.

        The model builds it in the record's THUMBNAIL space and this moves it onto the drawn picture.
        Both scales are carried separately because the thumbnail's two axis ratios are not identical.
        """
        if not self._show_gate.isChecked():
            return None, ""
        threshold, quantity = self._gate_values()
        if threshold is None:
            return None, ""
        try:
            overlay = fb.gate_overlay(record, threshold=threshold, quantity=quantity,
                                      space="thumbnail")
        except ValueError as exc:
            return None, str(exc)
        return fb.rescale_overlay(overlay, scale_y, scale_x), ""

    def _panel_bar(self, record, scale_x):
        """The scale bar for one panel, or the model's reason for refusing it.

        The refusal is printed rather than swallowed. A figure with no bar and no explanation reads as
        an oversight; a figure with a bar drawn from an assumed pixel size is a fabricated measurement.
        """
        if not self._show_bar.isChecked():
            return None, ""
        bar = fb.scale_bar_for_record(record, float(self._bar_um.value()), space="thumbnail")
        if not bar.drawable:
            return None, f"{bar.refused} {_BAR_FROM_BUNDLE}"
        return fb.ScaleBar(bar.um, bar.um_per_px, float(bar.length_px) * scale_x, bar.label, ""), ""

    def panel_label(self, well_id):
        """What is written on one panel: the well name, and the chosen field's value beside it.

        The value is resolved through the experiment's own cascade, so a plate default shows on a well
        that has no value of its own, exactly as the parameter editor shows it. A field nobody has
        filled in says so rather than leaving the panel labelled with a bare well name that looks like
        the operator chose no field at all.
        """
        key = self._label_by.currentData() if getattr(self, "_label_by", None) is not None else ""
        if not key or self._resolve_field is None:
            return str(well_id)
        try:
            value, _source = self._resolve_field(well_id, key)
        except Exception:
            _logger.debug("could not resolve %s for %s", key, well_id, exc_info=True)
            return str(well_id)
        text = _UNSET_VALUE if value in (None, "") else str(value)
        return f"{well_id}  {text}"

    def _gate_values(self):
        """``(threshold, quantity)`` from the Gate and Counts tab, with a ``None`` threshold when none
        has been applied. This panel keeps no threshold of its own, ever."""
        if self._gate is None:
            return None, "fl"
        try:
            settings = self._gate()
        except Exception:
            _logger.debug("could not read the gate for the figure board", exc_info=True)
            return None, "fl"
        if not settings or settings.get("threshold") is None:
            return None, str((settings or {}).get("quantity") or "fl")
        return float(settings["threshold"]), str(settings.get("quantity") or "fl")

    # ---- the lines above and below the board ---------------------------------------------------------
    def _refresh_notices(self, wells):
        self._shared_lbl.setText(self._shared_text())
        deviating = [w for w in wells if self._ranges.get(w) is not None and not self._ranges[w].shared]
        self._deviation_lbl.setVisible(bool(deviating))
        if len(deviating) == 1:
            self._deviation_lbl.setText(f"1 panel is on its own brightness: {deviating[0]}. It "
                                        f"cannot be compared with the rest by eye.")
        elif deviating:
            self._deviation_lbl.setText(f"{len(deviating)} panels are on their own brightness: "
                                        f"{', '.join(deviating)}. They cannot be compared with the "
                                        f"rest by eye.")
        threshold, _quantity = self._gate_values()
        self._show_gate.setEnabled(threshold is not None)
        self._gate_note.setText(_OVERLAY_LEGEND if threshold is not None else _NO_THRESHOLD)
        lines = []
        if not self.board_wells():
            lines.append(_NO_WELLS)
        elif not wells:
            lines.append(_NO_RECORDS)
        if self._unreadable:
            lines.append(f"Could not read {', '.join(self._unreadable)}. Those wells are not drawn.")
        if self._layout_note:
            lines.append(f"{self._layout_note}. The board is drawn on the automatic grid instead.")
        if self._override_note:
            lines.append(self._override_note)
        self._notice.setText(" ".join(lines))
        self._notice.setVisible(bool(lines))

    def _shared_text(self):
        """The one range, in numbers, or the model's reason there is none. A board of more than one
        colour gets one range per colour, each named, and says why they are apart."""
        from raman.session.well_compare import colour_name
        if not self._shared_by_colour:
            return ""
        if self._shared is not None:
            rng = self._shared
            if rng.note:
                return rng.note
            wells = "well" if rng.n_panels == 1 else "wells"
            return (f"Shared range {rng.low:,.1f} to {rng.high:,.1f}. Pooled "
                    f"{rng.percentiles[0]:g} to {rng.percentiles[1]:g} percentile over {rng.n_panels} "
                    f"{wells}. A brighter panel holds brighter pixels.")
        parts = []
        for colour, rng in self._shared_by_colour.items():
            span = rng.note or f"{rng.low:,.1f} to {rng.high:,.1f} over {rng.n_panels}"
            parts.append(f"{colour_name(colour)} {span}")
        return (f"One range per colour, because two stains are not one brightness scale: "
                f"{'; '.join(parts)}. A brighter panel holds brighter pixels only beside panels of its "
                f"own colour.")

    def _refresh_override_wells(self, wells):
        """Keep the per panel brightness picker naming the panels that are actually on the board."""
        current = self._override_well.currentText()
        self._override_well.blockSignals(True)
        try:
            self._override_well.clear()
            for well_id in wells:
                self._override_well.addItem(well_id)
            index = self._override_well.findText(current)
            if index >= 0:
                self._override_well.setCurrentIndex(index)
        finally:
            self._override_well.blockSignals(False)
        # Seed the two spin boxes with the shared range ONCE, so deviating starts from where the
        # board already is rather than from zero. Once, and tracked by a flag rather than by "are
        # they still both zero": zero to zero is a range the operator could have typed, and reseeding
        # over it would undo their entry every time the board redrew.
        seed = next((r for r in self._shared_by_colour.values() if r.usable), None)
        if not self._levels_seeded and seed is not None:
            self._override_low.setValue(float(seed.low))
            self._override_high.setValue(float(seed.high))
            self._levels_seeded = True

    def _on_apply_override(self):
        """Give one panel its own brightness, or say why that is not a brightness.

        Checked here rather than left to the model's refusal, because a refusal that surfaced as a
        dropped override would look like a button that does nothing.
        """
        well_id = self._override_well.currentText()
        if not well_id:
            return
        low, high = float(self._override_low.value()), float(self._override_high.value())
        if not _rises((low, high)):
            self._override_note = (f"A panel's brightness has to rise from a low to a high. "
                                   f"{low:,.1f} to {high:,.1f} does not, so {well_id} is still on "
                                   f"the shared range.")
            self._refresh_notices([w for w in self.board_wells() if w in self._records])
            return
        self._override_note = ""
        self._overrides[well_id] = (low, high)
        self._redraw()

    def _on_clear_overrides(self):
        self._override_note = ""
        self._overrides = {}
        self._redraw()

    def _on_colormap_changed(self):
        """Redraw in the newly chosen map. A map that cannot be built moves the MENU to grayscale
        rather than leaving it naming a map the panels are not painted in."""
        requested = self._cmap.currentData()
        drawn = _resolve_cmap(requested)
        index = self._cmap.findData(drawn)
        if drawn != requested and index >= 0:
            self._cmap.setCurrentIndex(index)
            return
        self._cmap_name = drawn
        self._redraw()

    def fluorescence_colormap(self):
        """The map the panels are DRAWN IN. ``None`` is grayscale."""
        return self._cmap_name

    def display_range(self):
        """The one shared :class:`raman.session.figure_board.DisplayRange`, or ``None`` when there is
        none, including when the panels are more than one colour (see :meth:`panel_range`)."""
        return self._shared

    def panel_range(self, well_id):
        """The range one panel was drawn with, so a test can tell a shared range from a coincidence."""
        return self._ranges.get(well_id)

    def panel_notes(self, well_id):
        """Why one panel has no fluorescence picture, or ``""`` when it has one. Compare Wells' own
        sentence, since it is Compare Wells' reader that decided."""
        return self._panel_notes.get(well_id, "")

    # ---- export ---------------------------------------------------------------------------------------
    def export_plan(self):
        """The :class:`raman.session.figure_board.ExportPlan` the current controls describe, or
        ``None`` when there is nothing to export.

        Two things here are deliberately NOT tied to the tick boxes beside them.

        The brightness is the whole per panel map the board is drawn from, not just the one shared
        range, so the file comes out at the contrast the operator approved rather than at a contrast
        the deviating panels never had.

        The THRESHOLD goes on the plan whenever the Gate and Counts tab has one, and Show Gate
        Overlay only decides whether it is PAINTED. It used to null the threshold, which meant the
        per cell table, the artifact that outlives the figure, was missing from every export in the
        state the board ships in, and the summary told the operator no threshold was set when one
        was.
        """
        wells = [w for w in self.board_wells() if w in self._records]
        if not wells:
            return None
        threshold, quantity = self._gate_values()
        return fb.plan_export(self._layout_for(wells), dpi=int(self._dpi.value()),
                              panel_width_in=float(self._panel_w.value()),
                              panel_height_in=float(self._panel_h.value()),
                              display=self._shared,
                              panel_display={w: self._ranges[w] for w in wells
                                             if w in self._ranges},
                              threshold=threshold,
                              show_overlay=self._show_gate.isChecked(),
                              quantity=quantity,
                              scale_bar_um=(float(self._bar_um.value())
                                            if self._show_bar.isChecked() else 0.0))

    def _export_refusal(self, plan):
        """Why this export cannot run, or ``""`` when it can.

        ONE predicate, read by the note and by the button's handler alike. Disabling the button is
        not a refusal: a shortcut, a stale enabled state or a second press already in the queue all
        reach the handler anyway, and the size ceiling is the one where that matters. Measured while
        writing this: 1200 dpi over a 20 inch panel asks for a 48000 by 48000 image, which is about
        7 GB, and a handler that trusted the disabled button allocated it.
        """
        if plan is None:
            return ""
        if self._export_loader is None:
            return _EXPORT_NO_LOADER
        height, width = plan.figure_px
        if height * width > _MAX_FIGURE_PX:
            return (f"{width:,} by {height:,} pixels is more than this can hold in one image. Lower "
                    f"the resolution or the panel size. The ceiling is {_MAX_FIGURE_PX:,} pixels.")
        return ""

    def _refresh_export_note(self):
        """Say what the export will produce BEFORE it runs, and refuse a figure too big to hold."""
        plan = self.export_plan()
        refused = self._export_refusal(plan)
        if plan is None or refused:
            self._export_note.setText(refused)
            self._export_btn.setEnabled(False)
            return
        height, width = plan.figure_px
        self._export_btn.setEnabled(True)
        text = (f"{len(plan.layout.panels)} panels, {width:,} by {height:,} pixels at "
                f"{plan.dpi} dpi. Every well is re-read at full resolution.")
        # Said BEFORE the run, because the table is half of what this button produces and it does not
        # follow any control in this box. It follows the threshold in Gate and Counts.
        text += (" The per cell table is written beside it." if plan.threshold is not None
                 else f" {_EXPORT_NO_GATE_CSV}")
        refused = next((r.note for r in self._shared_by_colour.values() if r.note), "")
        if refused:
            # There is no shared range to carry into the export, so every panel will be stretched on
            # its own pixels. That is the failure this whole board is against, so it is stated here
            # rather than left for the reader to notice in the figure.
            text += f" {refused} Each panel in the figure will be stretched on its own pixels instead."
        self._export_note.setText(text)

    def _on_export(self):
        """Ask where to write, then run the whole export on a worker thread."""
        from raman.core.qt_worker import run_task
        plan = self.export_plan()
        if plan is None:
            return
        refused = self._export_refusal(plan)
        if refused:
            self._export_note.setText(refused)
            return
        path = self._ask_save_path()
        if not path:
            return
        wells = [p.well_id for p in plan.layout.panels]
        records = [self._records[w] for w in wells if w in self._records]
        labels = {w: self.panel_label(w) for w in wells}
        paths = {"image": str(path), "csv": os.path.splitext(str(path))[0] + "_cells.csv"}
        self._export_generation += 1
        token = self._export_generation
        loader, cmap = self._export_loader, self._cmap_name
        self._export_note.setText(_EXPORT_RUNNING)
        run_task(lambda task: _export_work(plan, loader, labels, cmap, paths, records, task=task),
                 on_done=lambda payload: self._on_exported(token, payload),
                 on_error=lambda exc: self._on_exported(token, None, error=exc),
                 on_progress=lambda step: self._on_export_progress(token, step),
                 group=_EXPORT_GROUP, name=_EXPORT_GROUP,
                 busy=(self._export_btn, None, None))

    def _ask_save_path(self):
        if self._pick_save_path is not None:
            return self._pick_save_path("figure_board.png")
        path, _filter = QFileDialog.getSaveFileName(self, "Export Figure", "figure_board.png",
                                                    "PNG (*.png)")
        return path

    def _on_export_progress(self, token, step):
        if token != self._export_generation:
            return
        try:
            done, total = step
        except (TypeError, ValueError):
            return
        try:
            self._export_note.setText(f"Exported {int(done)} of {int(total)} panels.")
        except RuntimeError:
            _logger.debug("the figure board went away while an export was running")

    def _on_exported(self, token, payload, error=None):
        if token != self._export_generation:
            return
        try:
            self._export_note.text()
        except RuntimeError:                       # the panel was torn down while the export ran
            return
        if error is not None or payload is None:
            _logger.error("the figure board export failed", exc_info=error)
            self._export_note.setText("The figure could not be written. Nothing was saved.")
            return
        # The summary REPLACES the plan line rather than being appended to it, and nothing refreshes
        # that plan line afterwards: what the operator needs on screen after an export is what came
        # out of it, not a restatement of what was about to happen.
        self._export_note.setText(self._export_summary(payload))
        _logger.info("wrote %s", payload.get("image"))

    @staticmethod
    def _export_summary(payload):
        report = payload.get("report")
        rendered = len(getattr(report, "rendered", []) or [])
        lines = [f"Wrote {rendered} panel{'' if rendered == 1 else 's'} to "
                 f"{os.path.basename(str(payload.get('image')))}."]
        if not payload.get("saved"):
            lines = ["The figure was drawn but could not be written to that path."]
        if payload.get("wrote_csv"):
            lines.append(f"The per cell table is beside it, in "
                         f"{os.path.basename(str(payload.get('csv')))}.")
        else:
            lines.append(_EXPORT_NO_GATE_CSV)
        failed = list(getattr(report, "failed", []) or [])
        if failed:
            lines.append("Could not read " + ", ".join(str(w) for w, _why in failed)
                         + ". Those panels are blank.")
        enlarged = list(getattr(report, "enlarged", []) or [])
        if enlarged:
            lines.append("Smaller than the panel size asked for: " + ", ".join(enlarged)
                         + ". They are enlarged to fill the panel, so the figure holds fewer measured "
                           "pixels there than its resolution says.")
        if payload.get("asked_for_bar"):
            missing = list(payload.get("no_bar") or [])
            drawn = [w for w in (getattr(report, "rendered", []) or []) if w not in set(missing)]
            if missing:
                lines.append("No scale bar on " + ", ".join(missing)
                             + ". Those wells record no pixel size to measure one from.")
            if drawn:
                lines.append(f"{len(drawn)} panel{'' if len(drawn) == 1 else 's'} carry a scale bar, "
                             f"measured from a landmark fit recorded with the well.")
        deviating = list(payload.get("deviating") or [])
        if deviating:
            listing = ", ".join(f"{w} {low:,.1f} to {high:,.1f}" for w, low, high in deviating)
            one = len(deviating) == 1
            lines.append(f"Drawn on {'its' if one else 'their'} own brightness: {listing}. "
                         f"{'That panel' if one else 'Those panels'} cannot be compared with the "
                         f"rest of the figure by eye, and the figure does not say so on its face.")
        for well_id, note in payload.get("noted") or []:
            lines.append(f"{well_id}: {note}")
        return " ".join(lines)


def _label_fields():
    """``[(key, label)]`` for every per well field a panel label can be drawn from.

    Imported at CALL time, not at module import. The Experiment window hosts this tab, so it imports
    this module; a module level import of it here would close a cycle, and ``FIELD_SECTIONS`` is
    defined below that window's own imports, so the cycle would break on a name that does not exist
    yet rather than on anything that says "circular import".
    """
    try:
        from raman.app.experiment_panel import FIELD_SECTIONS
    except Exception:                              # a build without the parameter editor still draws
        _logger.debug("no field catalog for the figure board's labels", exc_info=True)
        return []
    return [(key, label) for _section, rows in FIELD_SECTIONS for (key, label, _kind, _opts) in rows]


def build_figure_board_panel(*, load_records, available_wells, resolve_field=None, gate=None,
                             export_loader=None, pick_save_path=None,
                             parent=None) -> FigureBoardPanel:
    """Factory kept beside the class so the app imports one name, matching ``build_gate_panel``."""
    return FigureBoardPanel(load_records=load_records, available_wells=available_wells,
                            resolve_field=resolve_field, gate=gate, export_loader=export_loader,
                            pick_save_path=pick_save_path, parent=parent)
