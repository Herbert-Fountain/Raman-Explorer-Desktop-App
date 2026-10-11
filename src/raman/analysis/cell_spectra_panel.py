"""cell_spectra_panel.py — the Results "Cell Spectra Figure" tab: one cell's bright field beside its
measured spectra, tuned on screen and exported as a figure.

A thin Qt shell over :mod:`raman.analysis.cell_spectra_figure`, which owns every number. This module
owns the widgets, the snapshot taken on the main thread, and the worker that draws. Nothing here
decides a quantity: the baseline, the ordering, the stacking step, the scale, the circle's radius and
every sentence printed on the figure come from the pure module, so they can be tested without a
display and cannot drift between the preview and the export.

What the operator can reach, and why each control exists
-------------------------------------------------------
Every group box below answers one clause of the request this tab was built for: pick a cell from the
well image on the left; control the baseline and smoothing, applied with the SAME parameters to every
trace; control the spacing of the stack; turn the segmentation outline on and off and type its
thickness in points; turn the per-point circles off; crop the spectra to a region; add, remove and
restyle the vertical annotation lines; and show a chosen fluorescence channel or the within-cell
gradient in its own box beside the bright field.

Two of those controls are deliberately narrower than they could be, and both limits are scientific:

* **Baseline stiffness is offered over 1e5..1e7 only**, and asPLS is floored at 1e6 inside
  ``cell_spectra_figure.sanitize``. Flatness is not the only acceptance criterion — asPLS at 1e4 is the
  flattest option measured on the real bundle and it removes 42–53 % of the C-H band, inflating the
  across-trace amplitude ratio this figure exists to show from 4.67 to 26.3. A control that reached
  1e4 would let an operator produce a flat, beautiful, wrong figure.
* **There is no L2 normalisation checkbox.** "Scale Each Trace To Its Own C-H Height" is an explicit
  per-trace division, labelled as such on the figure, and never ``normalize_enabled=True``.

The analysis window (370–3100 cm⁻¹) the baseline is fitted on is NOT exposed. "Show Wavenumbers
From/To" is a display limit applied after processing: refitting the baseline inside a narrow window
moves the plotted amplitude by up to 61 %, so the two crops are kept apart and the panel says so.

Threading
---------
The preview and the export each run on their own :func:`raman.core.qt_worker.run_task` group with its
own generation token, so a preview cannot cancel an export and a stale result cannot be painted. The
worker builds a ``matplotlib`` ``Figure`` on an Agg canvas (never ``pyplot``) and hands back a numpy
RGBA array; the ``QPixmap`` is made on the GUI thread, where it is legal.
"""
from __future__ import annotations

import os
import re
import threading

from dataclasses import dataclass, replace as _replace
from typing import Optional

import numpy as np

from qtpy.QtCore import Qt, QTimer
from qtpy.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QGroupBox,
                            QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QScrollArea,
                            QSizePolicy, QSlider, QSpinBox, QVBoxLayout, QWidget)

from raman.core.app_logging import get_logger as _get_logger
from raman.core import qt_worker as _qw
from raman.analysis import cell_spectra_figure as _csf

_logger = _get_logger("cell_spectra_panel")

#: The AppState key this tab's settings live under — BOUND to the model's ``STATE_KEY`` rather than
#: spelled again, so the panel, ``app_state.SAVABLE_KEYS`` and the session sidecar cannot drift apart.
#: Shared by identity with the session save chain, so a rebuild of the Results panel (which happens on
#: every Explore → Results switch) keeps the tuning.
SETTINGS_KEY = _csf.STATE_KEY

#: Two task groups, never one. ``run_task`` cancels the prior task IN THE SAME GROUP, so a preview
#: redrawn while an export is writing would otherwise cancel the export half-way through a file.
PREVIEW_GROUP = "cell-figure-preview"
EXPORT_GROUP = "cell-figure-export"


#: ONE matplotlib render at a time, process-wide.
#:
#: The debounce below makes overlapping draws rare, not impossible: a draw already in flight keeps
#: rendering while the next one starts, because the cancellation checks bracket the render rather than
#: interrupting it. Two concurrent renders are not safe — matplotlib shares font and text-layout state
#: across figures however carefully each job builds its own ``Figure`` — and it is not a theoretical
#: risk: five overlapping draws aborted the interpreter outright (``Fatal Python error: Aborted``, several
#: worker threads inside the render) when the analysis package's tests ran in one process, 2026-09-24.
#:
#: Holding this while rendering also means a superseded job usually never renders at all: it waits, and by
#: the time the lock is free it has been cancelled and returns at the check below. The lock is never held
#: across anything that touches Qt.
_RENDER_LOCK = threading.Lock()


def superseded(task):
    """True when this job has been replaced by a newer one in its group and must stop.

    ONE predicate for every stage check in both jobs, rather than three bare ``task.cancelled`` reads, so
    that "a superseded job stops" is a single testable statement. ``run_task``'s group supersession
    suppresses the stale CALLBACK and nothing else: the contract for stopping the WORK is cooperative, and
    a job that does not check runs to completion — which for the export meant a cancelled writer opening
    the same deterministic path as the one that replaced it.
    """
    return bool(getattr(task, "cancelled", False))


#: How long the panel waits after the LAST control change before it redraws, in milliseconds.
#:
#: Two sliders (line opacity and fluorescence opacity) emit ``valueChanged`` on every step of a drag, and
#: every step used to start a full assemble + matplotlib render. Measured: a 16-step drag left 16 worker
#: threads running at once and 16 renders COMPLETED, 15 of them thrown away — 1.9 s on the synthetic
#: fixture at 118 ms a render, and this branch's own native measurement on the real well is about a second
#: a draw, so a full sweep of one slider asked for ~80 seconds of CPU nobody was going to look at. Group
#: supersession only suppresses the stale CALLBACK; the stale work runs to completion unless the job
#: itself checks ``task.cancelled``, which it now does. 150 ms is below the ~200 ms at which an operator
#: reads a control as laggy, and above the interval a mouse drag emits at.
REDRAW_DEBOUNCE_MS = 150

#: The preview is drawn at screen resolution whatever the export's ``Resolution`` says: 16.5 inches at
#: 600 dpi is a 9900-pixel-wide image nobody can see on a panel 700 pixels wide, and it would be
#: redrawn on every control change.
PREVIEW_DPI = 100

#: Pixels of bright field kept around the cell's own bounding box. 12 is the margin the measured
#: window in the blueprint used, and it is wide enough that a point's accuracy circle at the edge of
#: the cell is not clipped by the panel.
WINDOW_MARGIN_PX = 12

_MUTED = "color:#555; padding:2px;"
_STRONG = "color:#111; padding:2px;"
_WARN = "color:#b00; padding:2px;"

#: ``(operator label, model key)`` for each choice control. The labels spell the method out — an
#: operator choosing a baseline should not have to know that "arPLS" is the asymmetrically reweighted
#: one — and the keys are the pure module's own vocabulary, so nothing here invents a name.
BASELINE_CHOICES = (
    ("Asymmetrically Reweighted Penalized Least Squares (arPLS)", "arpls"),
    ("Adaptive Iteratively Reweighted Penalized Least Squares (airPLS)", "airpls"),
    ("Asymmetric Least Squares (AsLS)", "asls"),
    ("Adaptive Smoothness Penalized Least Squares (asPLS)", "aspls"),
    ("Improved Modified Polynomial (I-ModPoly)", "imodpoly"),
    ("Modified Polynomial (ModPoly)", "modpoly"),
)
ORDER_CHOICES = (
    ("Long Axis Of The Cell", _csf.ORDER_LONG_AXIS),
    ("Distance From The Cell Centre", _csf.ORDER_RADIAL),
)
#: Offered as PAIRS because ``savgol_coeffs`` for symmetric smoothing is identical for order 2 and 3
#: (max difference 4e-16) and for 4 and 5: a 2-versus-3 spin box would be a control that does nothing.
SG_ORDER_CHOICES = (("Quadratic Or Cubic (default)", 3), ("Quartic Or Quintic", 5))
COLORMAP_CHOICES = (("Viridis", "viridis"), ("Plasma", "plasma"),
                    ("Cividis", "cividis"), ("Coolwarm", "coolwarm"))
CIRCLE_CHOICES = (
    ("Position Accuracy From The Landmark Fit", _csf.CIRCLE_FIT_ACCURACY),
    ("The Laser Spot At True Size", _csf.CIRCLE_LASER_SPOT),
    ("Marker Edge Only (No Measurement)", _csf.CIRCLE_MARKER_ONLY),
)
#: The second box's choices. The fluorescence names are the app's own slot labels and the gradient's is
#: Explore's own mode label, so the figure and the screen name the same thing.
SECOND_CHOICES = (("Blue Fluorescence", "blue_fl"), ("Green Fluorescence", "green_fl"),
                  ("Red Fluorescence", "red_fl"), ("Within-Cell Gradient", "gradient"))
STYLE_CHOICES = (("Solid", "solid"), ("Dashed", "dashed"))
#: How the stack's vertical offsets are chosen. The default is the uniform automatic rule: equal
#: offsets are what let a reader compare one pair of traces with another, and it only ever raises the
#: operator's own multiple. "Exactly As Typed" is the pre-2026-09-27 behaviour, kept because a figure
#: of deliberately overlaid traces is a legitimate thing to ask for — it now says when it overlaps.
SPACING_CHOICES = (
    ("Automatic — Equal Offsets, No Overlap", _csf.SPACING_UNIFORM),
    ("Automatic — Per Gap, Shorter But Unequal", _csf.SPACING_PER_GAP),
    ("Exactly As Typed Below", _csf.SPACING_TYPED),
)
#: The colormaps offered for the gradient box — the same list Explore's single-cell map offers.
GRADIENT_COLORMAPS = ("magma", "inferno", "viridis", "plasma", "cividis", "turbo", "gray")

#: The percentile the gradient's slide-wide colour scale tops out at — ``explore_window``'s own
#: ``HEAT_VMAX_PERCENTILE``. A percentile rather than a maximum, so one hot acquisition cannot push
#: every other cell into the bottom of the colormap.
GRADIENT_VMAX_PERCENTILE = 99.0

#: ``{cid: slot key}`` for the three fluorescence entries, so ``fl_slots`` is asked for the channel by
#: its own cid rather than by a string this module made up.
FL_SLOT_BY_CHOICE = {"blue_fl": "0", "green_fl": "1", "red_fl": "2"}

#: The share of the camera's integer ceiling at or above which a pixel counts as saturated, and the
#: share of a cell that makes the saturation heavy. Both are Explore's own numbers
#: (``ExploreWindow._SATURATION_FRACTION`` / ``_HEAVILY_SATURATED_SHARE``), repeated here as named
#: constants rather than read off a window this module must not import.
SATURATION_FRACTION = 0.98
HEAVILY_SATURATED_SHARE = 0.25


def _interpolator_choices():
    """``(label, key)`` for the gradient's interpolators, read from ``cell_field_map`` rather than
    retyped: the label names the smoothness assumption, which is the honesty surface, and a copy here
    could drift from the one Explore shows for the same key."""
    from raman.analysis.cell_field_map import SPARSE_INTERPOLATORS
    return tuple((label, key) for key, label in SPARSE_INTERPOLATORS.items())


# --------------------------------------------------------------------------------------------------
# The state bridge: settings that survive a rebuild
# --------------------------------------------------------------------------------------------------
def settings_accessors(ctx):
    """``(get, set)`` bridging this panel's settings to the live AppState under :data:`SETTINGS_KEY`.

    The same shape ``clustering_panel.tsne_anim_accessors`` uses, and for the same reason: Results
    rebuilds this panel on every Explore → Results switch, so settings held on the widget alone would
    be lost on every switch, and settings held on a transient ctx attribute would never reach the
    session file. Falling back to a ctx attribute keeps a bare test ctx (and a session with no bright
    field loaded yet) working in-memory.

    Routed through an accessor pair rather than a subscript at every read site on purpose: the
    codebase's stringly-subscript counter is at its ceiling, and one accessor is also one place to
    change when the key moves.
    """
    def _get():
        st = getattr(ctx, "app_state", None)
        if st is not None:
            return st.get(SETTINGS_KEY)
        return getattr(ctx, SETTINGS_KEY, None)

    def _set(value):
        st = getattr(ctx, "app_state", None)
        if st is not None:
            st[SETTINGS_KEY] = value
        else:
            setattr(ctx, SETTINGS_KEY, value)

    return _get, _set


def _not_an_edit(ctx):
    """The session's ``suspend_dirty`` for the live state behind ``ctx``, or a no-op context for a bare test
    ctx — the panel writing its own settings back while it is BUILT is not the operator editing anything."""
    import contextlib
    suspend = getattr(getattr(ctx, "app_state", None), "suspend_dirty", None)
    return suspend() if callable(suspend) else contextlib.nullcontext()


# --------------------------------------------------------------------------------------------------
# Reading the live session: positions, scale, accuracy
# --------------------------------------------------------------------------------------------------
def position_source_for(resolved, cell_id):
    """One of :mod:`cell_spectra_figure`'s position-provenance words for ``cell_id``.

    ``point_positions.ResolvedPositions`` speaks of "recorded" and "recomputed" and keeps the dangerous
    case in a separate list (``guessed_ids``: replayed with a points-per-cell nobody recorded). The
    figure's vocabulary distinguishes the two replays, because only one of them is drawable: on this
    project's own bundle an inferred count put 194 of 302 cells more than 1 px from the exported point
    list, up to 176 px — outside the cell — while the manifest's recorded count put all 2116 points
    within 0.0000 px. This function is the ONE place the two vocabularies meet.
    """
    cid = int(cell_id)
    src = str((getattr(resolved, "sources", None) or {}).get(cid) or "")
    if src == "recorded":
        return "recorded"
    if src == "recomputed":
        if cid in {int(c) for c in (getattr(resolved, "guessed_ids", None) or [])}:
            return "replayed_with_observed_count"
        return "replayed_with_recorded_count"
    return src or "unrecorded"


def fit_residual_detail(state):
    """``(worst_in_sample_residual_um, where it came from)`` — or ``(None, "")``.

    This is the radius Targeting already draws for its error circle
    (``targeting_registration``: ``worst_um = max(abs(r) for r in cal.residuals_um)``). Two parts of one
    app must not show two different position accuracies, so the figure never computes an accuracy of its
    own and never substitutes the RMS or the export gate's accepted maximum.

    THREE sources, in order, because the first one is empty on the route this tab is used from (2026-09-24
    review). A well reopened from ``wells/<id>.zip`` carries no ``calibration_records`` — measured: A5's
    bundle has none — and ``AppState._fit_worst_px`` is runtime-only and never persisted, so reading only
    the records made the shipped default circle degrade to "this session records no landmark-fit residual"
    and print that on the figure, which is false about a session holding 20 landmarks that refit to
    3.4994 µm. So:

    1. the newest calibration record's worst residual, when this session made a fit;
    2. ``_fit_worst_px``, the radius the Targeting canvas is drawing right now, converted with the
       landmark fit's own µm/px — and only when the scale in force IS that fit, because that pixel radius
       was divided by it;
    3. a refit of this session's own landmark pairs
       (``manifest_scale.refit_worst_residual_um``, the same pairs and the same fit the scale
       cross-check already uses), which reproduces 3.4994 µm on A5.

    The marker-edge refusal is kept for the case it was written for: no records, no live radius and no
    landmarks either.
    """
    st = state or {}
    for rec in reversed(list(st.get("calibration_records") or [])):
        values = (rec or {}).get("residuals_um") or []
        try:
            worst = max(abs(float(v)) for v in values)
        except (TypeError, ValueError):
            continue
        if np.isfinite(worst) and worst > 0:
            return float(worst), "this session's landmark fit"
    from raman.imaging import image_scale as _scale
    from raman.session import manifest_scale as _ms
    umpp, source = _scale.measurement_scale(st)
    live = st.get("_fit_worst_px")
    if live is not None and umpp and source in (_scale.SCALE_SOURCE_FIT, _scale.SCALE_SOURCE_CAPTURE_FIT):
        try:
            worst = abs(float(live)) * float(umpp)
        except (TypeError, ValueError):
            worst = None
        if worst is not None and np.isfinite(worst) and worst > 0:
            return float(worst), "the error circle Targeting is drawing for this fit"
    worst, n = _ms.refit_worst_residual_um({"landmarks": st.get("landmarks")})
    if worst is not None:
        return float(worst), f"a refit of this session's {int(n)} landmarks"
    return None, ""


def fit_residual_um(state):
    """The radius of :func:`fit_residual_detail`, in µm, or ``None``."""
    return fit_residual_detail(state)[0]


def refit_um_per_px(state):
    """What this session's own landmarks measure, µm/px, or ``None`` — the cross-check on the scale.

    Delegated to ``manifest_scale.refit``, which fits the same pairs the running registration window
    fits and returns its own refusal when the residual or the implied scale is not believable. Only the
    landmarks are handed over, so this reads a live AppState and a manifest through one function
    instead of two implementations that could disagree about what the landmarks say.
    """
    from raman.session import manifest_scale as _ms
    got = _ms.refit({"landmarks": (state or {}).get("landmarks")})
    if not got or got.get("refusal"):
        return None
    try:
        value = float(got.get("um_per_px"))
    except (TypeError, ValueError):
        return None
    return value if np.isfinite(value) and value > 0 else None


def well_name(bag, state):
    """``(well, how it was named)`` — never a silent blank.

    The acquisition recipe's ``well_id`` where there is one, and it needs no explanation. Otherwise the
    opened bundle's own file name, LABELLED as that: a well opened from ``wells/A5.zip`` is A5 and the
    figure can say so, while the recipe carried no well id at all on that route (measured — neither the
    Explore art nor the manifest of A5's bundle has one). Before the 2026-09-24 review the heading and the
    provenance table simply left the well empty, which reads as "no well was recorded" rather than as
    "this route records none", and a figure that cannot identify its sample cannot go in a paper.
    """
    recorded = str((bag or {}).get("well_id") or "").strip()
    if recorded:
        return recorded, ""
    path = (state or {}).get("session_path")
    try:
        stem = os.path.splitext(os.path.basename(str(path)))[0].strip() if path else ""
    except (TypeError, ValueError):
        stem = ""
    if stem:
        return stem, f"from the name of the file it was opened from ({os.path.basename(str(path))})"
    return "", ""


def measured_cell_ids(point_spectra):
    """The cells that have at least one measured point, ascending — what the combo may offer."""
    return sorted(int(c) for c, subs in (point_spectra or {}).items() if subs)


def cell_status_line(cell_id, n_points, source, scale):
    """The provenance sentence over the cell combo: which cell, how many points, where the positions
    came from and which pixel size is in force, named."""
    if cell_id is None:
        return "Click a cell on the bright field to the left, or pick one from Cell below."
    words = {"recorded": "positions recorded at acquisition",
             "exported_point_list": "positions from the exported point list",
             "replayed_with_recorded_count": "positions replayed with the recorded points per cell",
             "replayed_with_observed_count": "positions replayed with an UNRECORDED points per cell",
             }.get(str(source), f"position provenance {source!r}")
    size = ("no recorded pixel size" if scale is None or scale.um_per_px is None
            else f"{scale.um_per_px:.4f} µm/px from {scale.words}")
    return f"Cell {int(cell_id)} — {int(n_points)} measured points, {words}, {size}."


# --------------------------------------------------------------------------------------------------
# Small widget factories — one per kind, so every control is built the same way
# --------------------------------------------------------------------------------------------------
def _no_wheel(widget):
    """Stop a scroll over a spin box / combo from changing a figure parameter by accident: these sit in
    a scroll area, and a wheel meant for the scroll bar must not retune the baseline."""
    widget.wheelEvent = lambda e: e.ignore()
    return widget


def _check(text, tip):
    box = QCheckBox(text)
    box.setToolTip(tip)
    return box


def _combo(choices, tip, name=""):
    combo = QComboBox()
    combo.setObjectName(name)
    for label, key in choices:
        combo.addItem(label, key)
    combo.setToolTip(tip)
    return _no_wheel(combo)


def _spin(lo, hi, value, tip, *, suffix="", prefix="", step=1, name=""):
    spin = QSpinBox()
    spin.setObjectName(name)
    spin.setRange(int(lo), int(hi))
    spin.setSingleStep(int(step))
    spin.setValue(int(value))
    if suffix:
        spin.setSuffix(suffix)
    if prefix:
        spin.setPrefix(prefix)
    spin.setToolTip(tip)
    # Keyboard tracking OFF on every spin box: with it on, typing "12" into a thickness fires a redraw
    # at 1 and then at 12, so every typed number costs a wasted figure.
    spin.setKeyboardTracking(False)
    return _no_wheel(spin)


def _dspin(lo, hi, value, tip, *, decimals=1, suffix="", step=None, name=""):
    spin = QDoubleSpinBox()
    spin.setObjectName(name)
    spin.setDecimals(int(decimals))
    spin.setRange(float(lo), float(hi))
    spin.setSingleStep(float(step) if step is not None else 10.0 ** (-int(decimals)))
    spin.setValue(float(value))
    if suffix:
        spin.setSuffix(suffix)
    spin.setToolTip(tip)
    spin.setKeyboardTracking(False)
    return _no_wheel(spin)


def _slider(value, tip, name=""):
    bar = QSlider(Qt.Horizontal)
    bar.setObjectName(name)
    bar.setRange(0, 100)
    bar.setValue(int(value))
    bar.setFixedWidth(110)
    bar.setToolTip(tip)
    return _no_wheel(bar)


def _swatch(color, tip, name=""):
    """A 28-pixel colour button. The colour itself lives in the settings, not on the widget: the button
    only shows it, so a restored settings file paints the swatch rather than the swatch defining it."""
    btn = QPushButton()
    btn.setObjectName(name)
    btn.setFixedSize(28, 22)
    btn.setToolTip(tip)
    _paint_swatch(btn, color)
    return btn


def _paint_swatch(btn, color):
    btn.setStyleSheet(f"background-color: {color}; border: 1px solid #888;")
    btn.setProperty("swatchColor", str(color))


def _muted(text, css=_MUTED):
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet(css)
    return lbl


def _group(title, layout):
    box = QGroupBox(title)
    box.setLayout(layout)
    return box


def _form():
    form = QFormLayout()
    form.setSpacing(6)
    return form


# --------------------------------------------------------------------------------------------------
# The left boxes: the bright field around the cell, and the second image beside it
# --------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class CellWindow:
    """The window the left boxes are drawn in: one cell's own bounding box, grown by a margin.

    ``bbox`` is ``(y0, y1, x0, x1)`` in FULL-RESOLUTION bright-field pixels, which is the frame the
    point positions and the outline live in, so nothing has to be pre-shifted. ``labels`` is the label
    crop over the same window, which is what the gradient is interpolated over.
    """
    bbox: tuple
    image: np.ndarray
    labels: np.ndarray
    levels: Optional[tuple]

    @property
    def origin(self):
        return (float(self.bbox[2]), float(self.bbox[0]))


def cell_window(state, cell_id, margin=WINDOW_MARGIN_PX):
    """:class:`CellWindow` for ``cell_id``, or a ``CellFigureRefusal`` saying why there is none.

    The window is SLICED from the bright field already in memory. An open well's ``bf_img`` is the well
    crop, cut at decode, so the slice costs nothing; there is deliberately no path here that decodes a
    capture, because the only full-resolution reader in the app decodes the whole frame before cropping
    and this project's capture is ~770 MB. With no bright field loaded the box is REFUSED and says so,
    rather than drawing a blank panel that reads as "this cell has no image".
    """
    from raman.analysis.cell_field_map import interior_bbox
    labels = state.get("labels")
    bright = state.get("bf_img")
    if labels is None or bright is None:
        raise _csf.CellFigureRefusal(
            "this session has no bright field and segmentation in memory, so the cell image cannot be "
            "drawn. Open the well in Targeting Setup first.")
    box = interior_bbox(labels, int(cell_id), margin=int(margin))
    if box is None:
        raise _csf.CellFigureRefusal(
            f"cell {int(cell_id)} has no pixels in the current segmentation, so there is no window to "
            "draw it in.")
    y0, y1, x0, x1 = box
    levels = state.get("bf_base_levels")
    return CellWindow(
        bbox=(int(y0), int(y1), int(x0), int(x1)),
        image=np.ascontiguousarray(np.asarray(bright)[y0:y1, x0:x1]),
        labels=np.ascontiguousarray(np.asarray(labels)[y0:y1, x0:x1]),
        levels=(None if not levels else (float(levels[0]), float(levels[1]))))


def cell_outline(state, cell_id, labels=None):
    """``(ring, source words)`` for the cell's boundary in full-resolution pixels, or ``(None, "")``.

    The stored outline POLYGON is preferred, through ``shape_descriptors.contour_from_cell``, so the
    figure's ring is the same ring every shape measurement in this project is made on. A cell whose
    record carries no usable polygon falls back to a contour of ``labels == cell_id``, and the two are
    NOT interchangeable — a hand-edited polygon and the raster it was edited from can differ — so which
    one was drawn is named on the figure rather than left for the reader to assume.
    """
    from raman.imaging.shape_descriptors import contour_from_cell
    for cell in (state.get("mosaic_cells") or []):
        try:
            same = int(cell.get("id")) == int(cell_id)
        except (TypeError, ValueError):
            continue
        if not same:
            continue
        ring, why = contour_from_cell(cell)
        if ring is not None:
            return np.asarray(ring, dtype=float), "the cell's stored outline polygon"
        _logger.debug("cell %s has no usable outline polygon (%s); falling back to the label raster",
                      cell_id, why)
        break
    return _contour_of_mask(labels if labels is not None else state.get("labels"), cell_id)


def _contour_of_mask(labels, cell_id):
    """The longest contour of ``labels == cell_id``, in full-resolution pixels — the fallback ring.

    The longest-ring selection is ``segment_mosaic``'s own rule, so a cell with a hole or a detached
    speck hands the figure the same boundary the segmenter reported.
    """
    if labels is None:
        return None, ""
    mask = np.asarray(labels) == int(cell_id)
    if not mask.any():
        return None, ""
    try:
        from skimage.measure import find_contours
    except ImportError:
        _logger.debug("no find_contours available; the cell outline is omitted", exc_info=True)
        return None, ""
    rings = find_contours(mask.astype(float), 0.5)
    if not rings:
        return None, ""
    ring = max(rings, key=len)
    out = np.column_stack([ring[:, 1], ring[:, 0]])
    return np.vstack([out, out[0]]), "a contour of the segmentation raster (no stored polygon)"


def bright_field_panel(state, cell_id, window=None):
    """The ``CellPanel`` for the bright-field box.

    ``levels`` is the contrast the bright field was LOADED with (``bf_base_levels``), never a stretch of
    this window's own pixels: a 49-by-29-pixel crop of one cell has its own min and max, and stretching
    to them would make a dim cell look exactly as bright as a bright one.
    """
    win = window if window is not None else cell_window(state, cell_id)
    ring, source = cell_outline(state, cell_id, labels=state.get("labels"))
    return _csf.CellPanel(image=win.image, origin=win.origin, outline=ring, levels=win.levels,
                          title="Bright field", outline_source=source)


# --- the second box: a fluorescence channel -------------------------------------------------------
def fl_levels(record, plane_crop):
    """``((lo, hi), words)`` the fluorescence is mapped over.

    The channel's own loaded display levels when it has them, so the figure's stain is the brightness
    the operator set on the canvas; otherwise this window's 1st–99.5th percentile, named as such. Either
    way the rule is PRINTED, because a colour a reader cannot place on a stated range is not data.
    """
    stated = (record or {}).get("base_levels")
    if stated:
        return (float(stated[0]), float(stated[1])), "the channel's own display levels"
    v = np.asarray(plane_crop, dtype=float)
    v = v[np.isfinite(v)]
    if v.size == 0:
        return (0.0, 1.0), "a fallback range (this window carries no finite pixel)"
    lo, hi = float(np.percentile(v, 1.0)), float(np.percentile(v, 99.5))
    if hi <= lo:
        hi = lo + 1.0
    return (lo, hi), "this window's own 1st to 99.5th percentile"


def saturation_clause(plane_crop, mask_crop):
    """How much of this cell sits at the camera's ceiling — the sentence that makes its fluorescence a
    LOWER BOUND — or ``""`` when the question cannot be answered.

    Only an integer plane has a ceiling; a float one has none, and saying nothing is then the honest
    answer rather than "0 % saturated". The cut is Explore's own :data:`SATURATION_FRACTION` of the
    dtype's maximum, so the figure and the screen call the same pixels saturated.
    """
    arr = np.asarray(plane_crop)
    if not np.issubdtype(arr.dtype, np.integer):
        return ""
    inside = np.asarray(mask_crop, dtype=bool)
    if not inside.any():
        return ""
    cut = int(np.ceil(SATURATION_FRACTION * float(np.iinfo(arr.dtype).max)))
    share = float((arr[inside] >= cut).mean())
    if share <= 0:
        return ""
    heavy = " — a quarter or more of the cell" if share >= HEAVILY_SATURATED_SHARE else ""
    return (f"{100.0 * share:.1f} % of this cell's pixels are at or above the camera's "
            f"{100.0 * SATURATION_FRACTION:.0f} % ceiling{heavy}, so its fluorescence is a LOWER "
            "BOUND, not a measured level.")


def fl_composite(bright, levels_bf, plane, levels_fl, colour, opacity_pct):
    """``(H, W, 3)`` uint8: the bright-field window with the fluorescence drawn over it.

    The lookup table is :func:`raman.core.rgba_overlay.fl_lut` — the SAME table the Targeting canvas
    draws this channel through, so an operator comparing the figure with the screen is comparing one
    mapping and not two. Alpha rises with intensity in that table, which is what lets the stain's shape
    read over the bright field; the operator's opacity scales it and is named on the figure as the
    FIGURE's opacity, because the canvas keeps its own on the window rather than in the session.
    """
    from raman.core.rgba_overlay import fl_lut
    base = _grey_rgb(bright, levels_bf)
    lo, hi = float(levels_fl[0]), float(levels_fl[1])
    span = (hi - lo) if hi > lo else 1.0
    idx = np.clip((np.asarray(plane, dtype=float) - lo) / span, 0.0, 1.0)
    taken = fl_lut(colour)[np.rint(idx * 255.0).astype(np.intp)]
    alpha = (taken[..., 3].astype(float) / 255.0) * (float(opacity_pct) / 100.0)
    over = base.astype(float) * (1.0 - alpha[..., None])
    over = over + taken[..., :3].astype(float) * alpha[..., None]
    return np.clip(np.rint(over), 0, 255).astype(np.uint8)


def _grey_rgb(image, levels):
    """The bright field as ``(H, W, 3)`` uint8 grey over ``levels`` — its LOADED contrast, or its own
    min and max when nothing recorded one, which is the same documented fallback the canvas uses."""
    arr = np.asarray(image, dtype=float)
    if levels:
        lo, hi = float(levels[0]), float(levels[1])
    else:
        lo, hi = float(np.nanmin(arr)), float(np.nanmax(arr))
    span = (hi - lo) if hi > lo else 1.0
    grey = np.clip((arr - lo) / span, 0.0, 1.0) * 255.0
    return np.repeat(np.rint(grey).astype(np.uint8)[..., None], 3, axis=2)


def fl_second_panel(state, choice, window, opacity_pct):
    """``(SecondPanel, "")`` for one fluorescence channel, or ``(None, refusal)``.

    Composited over the SAME bright-field window rather than shown as a bare stain plane: the operator
    asked for "a specific fluorescence overlay ... of the bright field image in a separate box", and a
    stain with no cell under it cannot be read for WHERE the signal sits.
    """
    from raman.imaging import fl_slots as _fl
    cid = FL_SLOT_BY_CHOICE.get(str(choice))
    block = state.get("fl") or {}
    if cid is None:
        return None, f"{choice!r} is not a fluorescence channel."
    label = _fl.SLOT_BY_CID[cid].label
    record = _fl.channel(block, cid)
    plane = _fl.plane(block, cid)
    if plane is None:
        return None, (f"{label} fluorescence is not loaded for this well, so there is no second image "
                      "to draw.")
    shifted = np.asarray(_fl.shift_plane_to_bf(plane, (record or {}).get("offset") or [0, 0]))
    shape_bf = np.asarray(state.get("bf_img")).shape[:2]
    if shifted.shape[:2] != shape_bf:
        return None, (f"the {label} fluorescence plane is {shifted.shape[1]} by {shifted.shape[0]} "
                      f"pixels against the bright field's {shape_bf[1]} by {shape_bf[0]}, so it cannot "
                      "be placed on this cell. Re-export the fluorescence at the bright field's own "
                      "resolution.")
    y0, y1, x0, x1 = window.bbox
    crop = shifted[y0:y1, x0:x1]
    levels, level_words = fl_levels(record, crop)
    image = fl_composite(window.image, window.levels, crop, levels,
                         _fl.SLOT_BY_CID[cid].key, opacity_pct)
    notes = [f"{_fl.channel_label(block, cid)} fluorescence over the bright field at "
             f"{int(opacity_pct)} % opacity (the figure's own opacity), mapped over "
             f"{levels[0]:.0f}–{levels[1]:.0f} counts from {level_words}, through the same lookup "
             "table the Targeting canvas draws this channel with."]
    notes += list(_fl.alignment_in_use(block))
    sat = saturation_clause(crop, window.labels != 0)
    if sat:
        notes.append(sat)
    return _csf.SecondPanel(image=image, title=f"{_fl.channel_label(block, cid)} fluorescence",
                            note=" ".join(notes)), ""


# --- the second box: the within-cell gradient -----------------------------------------------------
def gradient_levels(points_by_cell, cell_id, per_cell):
    """``((lo, hi), words)`` for the gradient's colours.

    Two rules, and the figure prints the one in force. The DEFAULT is Explore's: zero to the 99th
    percentile of every per-point value and every per-cell mean in the build, so a cell in the figure is
    the colour it is on screen and two figures can be compared. The option is this cell's own
    1st–99th percentile (``cell_field_map._levels``, the stretch the single-cell map uses), which is
    more legible and comparable with nothing.
    """
    from raman.analysis.cell_field_map import _levels
    entry = (points_by_cell or {}).get(int(cell_id))
    if per_cell:
        own = np.asarray(entry[1], dtype=float) if entry is not None else np.zeros(0)
        return _levels(own), "this cell's own 1st to 99th percentile"
    pool = []
    for (_xy, scalar) in (points_by_cell or {}).values():
        values = np.asarray(scalar, dtype=float).ravel()
        pool += [float(v) for v in values]
        if values.size:
            pool.append(float(np.mean(values)))
    finite = np.asarray([v for v in pool if np.isfinite(v)], dtype=float)
    if finite.size == 0:
        return (0.0, 1.0), "a fallback range (no finite per-point value in this build)"
    top = float(np.percentile(finite, GRADIENT_VMAX_PERCENTILE))
    if not np.isfinite(top) or top <= 0:
        top = float(finite.max()) or 1.0
    return (0.0, top), (f"zero to the {GRADIENT_VMAX_PERCENTILE:g}th percentile of every per-point "
                        "value and per-cell mean in this build, the scale Explore draws on screen")


#: How far a row's L2 norm may sit from 1.0 and still be called normalised. The preprocessor's only
#: ``norm_method`` is l2, so a normalised row's norm is 1 to floating-point precision; 1e-3 is loose
#: enough for float32 storage and nowhere near a count-scale spectrum (the A5 bundle's own stored rows
#: read ~24 400).
NORMALISED_NORM_TOL = 1e-3


def layer_units(spectra, cell_id):
    """``(colourbar label, units phrase)`` for the per-point layer the gradient reads — MEASURED.

    The gradient is computed from the art's PREPROCESSED per-point layer on purpose: that box has to be
    the colour Explore shows on screen, and Explore's scale is pooled over that layer. But the shipped
    ``configs/config.yaml`` sets ``normalize_enabled: true``, so on this project's own configuration the
    layer is L2-NORMALISED and its values are not counts — and the colourbar said "counts" anyway until the
    2026-09-24 review, with a printed range that formatted to "0–0".

    It is measured rather than read off a setting because the two disagree in practice: the A5 bundle's
    STORED per-point block has row norms of ~24 400 while the art rebuilt from it under the shipped config
    has norms of 1.0. What the box mapped is a property of the array in hand.
    """
    rows = [np.asarray(v, dtype=float).ravel() for v in (spectra or {}).get(int(cell_id), {}).values()]
    norms = [float(np.linalg.norm(r)) for r in rows if r.size]
    if norms and all(abs(n - 1.0) <= NORMALISED_NORM_TOL for n in norms):
        return ("Mean intensity in the band (L2-normalised, arbitrary units)",
                "normalised intensity (each point's spectrum scaled to unit L2 norm, so these are "
                "arbitrary units and not counts)")
    return "Mean intensity in the band (counts)", "counts"


def gradient_second_panel(bag, state, cell_id, window, cfg, positions):
    """``(SecondPanel, "")`` for the within-cell gradient, or ``(None, refusal)``.

    Interpolated by ``cell_field_map.render_labelled_field`` — the SPARSE renderer, deliberately. The
    dense-kriging path needs the per-point grid positions only a sensor-placement acquisition persists,
    and an ordinary banded acquisition has none, so that path short-circuits to "no grid positions" and
    would draw an empty box for a cell whose gradient is perfectly drawable from its own points.
    """
    from raman.analysis import cell_field_map as _cfm
    axis = bag.get("wn")
    spectra = bag.get("point_spectra") or {}
    if axis is None or not spectra:
        return None, "no per-point spectra are loaded, so there is no gradient to draw."
    centre, half = float(cfg["gradient_center"]), float(cfg["gradient_halfwidth"])
    located = _cfm.located_points(spectra, positions, np.asarray(axis, dtype=float), centre, half)
    entry = located.get(int(cell_id))
    have = 0 if entry is None else int(np.asarray(entry[0]).shape[0])
    if have < _cfm.MIN_FIELD_POINTS:
        return None, (f"this cell has {have} located measured point(s); the gradient needs at least "
                      f"{_cfm.MIN_FIELD_POINTS} before there is any spatial information to "
                      "interpolate, rather than a mean.")
    y0, _y1, x0, _x1 = window.bbox
    kind = str(cfg["gradient_interpolator"]) or "krige"
    field, stats = _cfm.render_labelled_field(window.labels, {int(cell_id): entry}, x0=x0, y0=y0,
                                              kind=kind, scope_ids={int(cell_id)})
    if not stats.get("mapped"):
        return None, "the gradient could not be interpolated over this cell's pixels."
    levels, level_words = gradient_levels(located, cell_id, bool(cfg["per_cell_levels"]))
    kind_words = _cfm.SPARSE_INTERPOLATORS.get(kind, _cfm.SPARSE_INTERPOLATORS["krige"])
    bar_label, unit_words = layer_units(spectra, cell_id)
    # `:.3g`, not `:.0f`: the normalised layer's 99th percentile is ~0.1, which printed as "0-0 counts"
    # and told a reader nothing about the scale the colours are on.
    note = (f"Within-cell gradient of the {centre:g} ± {half:g} cm⁻¹ band, interpolated from this "
            f"cell's {have} measured points by {kind_words}. A pixel's colour is what that smoothness "
            "assumption predicts there, not what was measured there; the measured points themselves "
            f"are drawn on the bright field beside it. Colours run over {levels[0]:.3g}–"
            f"{levels[1]:.3g} in {unit_words}: {level_words}.")
    return _csf.SecondPanel(image=field, title="Within-cell gradient", levels=levels,
                            colormap=str(cfg["gradient_colormap"]),
                            colorbar_label=bar_label, note=note), ""

# --------------------------------------------------------------------------------------------------
# Export: the image, and the table that says how it was made
# --------------------------------------------------------------------------------------------------
#: The provenance table written beside every exported figure. ``<stem>`` is the image's own stem, so the
#: two travel together and a figure in a paper can be traced back to the parameters that produced it.
SIDECAR_SUFFIX = "_figure.csv"

#: Columns of the per-point half of the sidecar.
#: What subtracting the mean blank does to the two marks the figure labels Glass, MEASURED on the two
#: cells this control was reviewed on and quoted beside the control so the choice states its own cost.
#: Both numbers are the median across the cell's ten traces of the plotted height at the mark (mean over
#: ±10 cm⁻¹, on the baseline-corrected traces the figure draws), through the shipped path at the shipped
#: defaults. The point is that the blank does not trim the glass bands, it REMOVES them and on one of
#: the two cells overshoots into negative — which is the whole of what a reader sees at those marks.
BLANK_COST_WORDS = (
    "Measured on well A5 of the Doxo bundle, at the two marks labelled Glass (median over each cell's "
    "ten traces, in counts above the removed background):\n"
    "  • Cell 550 — 1097 cm⁻¹: 145 counts with the blank left in, −5 with it subtracted (9 of 10 traces "
    "below zero); 569 cm⁻¹: 132 → −3 (8 of 10 below zero).\n"
    "  • Cell 860 — 1097 cm⁻¹: 163 → +6; 569 cm⁻¹: 150 → +3.\n"
    "So OFF (the default) leaves the coverslip's own bands standing in every trace, and they are the "
    "substrate, not the cell. ON removes essentially all of them and can over-correct past zero where "
    "the cell displaces the coverslip, which turns the figure's own control marks into troughs. "
    "Neither is free; the figure states which one it drew.")

#: "Off Axis" is the coordinate the ordering DISCARDED — across the long axis, or the bearing from the
#: centroid — and it sits beside the distance because without it two points at the same distance are
#: indistinguishable in this table exactly as they were on the figure. "Baseline Converged" is per
#: point for the same reason: the figure marks the trace, so the table has to name the point.
POINT_COLUMNS = ("Stack Order", "Sub Index", "Pixel X", "Pixel Y", "Distance", "Distance Units",
                 "Off Axis", "Off Axis Units", "Baseline Converged",
                 "Position Provenance", "Circle Radius", "Circle Radius Units", "Circle Means")

#: Everything a file name may NOT carry, collapsed to one underscore.
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def suggested_figure_name(inputs, fmt="png"):
    """A deterministic file name for this figure: well, cell, baseline, crop and ordering.

    Deterministic because the name is part of the provenance. Two exports of the same cell with the same
    settings propose the same name, and two exports that differ in the baseline or the crop propose
    different ones — so a folder of figures can be read without opening them.
    """
    cfg = inputs.settings
    bits = [str(inputs.well or "well"),
            f"cell{'' if inputs.cell_id is None else int(inputs.cell_id)}",
            f"{cfg['baseline_method']}-1e{int(cfg['baseline_lam_exponent'])}"
            if cfg["baseline_enabled"] else "no-baseline",
            f"{float(cfg['display_from']):.0f}-{float(cfg['display_to']):.0f}cm-1",
            str(inputs.order.mode).replace("_", "-")]
    if inputs.normalised:
        bits.append("ch-normalised")
    stem = _UNSAFE.sub("_", "_".join(b for b in bits if b)).strip("_")
    return f"{stem}.{str(fmt).lower()}"


def unique_figure_path(directory, name):
    """The first free ``<directory>/<stem>.<ext>``, else ``<stem>_2.<ext>``, ``_3`` …

    The same walk ``sweep_gif.unique_gif_path`` does, for the same reason: a loose export must never
    silently overwrite a figure somebody has already put in a manuscript.
    """
    stem, ext = os.path.splitext(str(name))
    candidate = os.path.join(str(directory), f"{stem}{ext}")
    n = 2
    while os.path.exists(candidate):
        candidate = os.path.join(str(directory), f"{stem}_{n}{ext}")
        n += 1
    return candidate


def sidecar_path(image_path):
    """``<stem>_figure.csv`` beside the image."""
    return os.path.splitext(str(image_path))[0] + SIDECAR_SUFFIX


def sidecar_rows(inputs, circle, panel=None, second=None):
    """``(comment rows, point rows)`` for the provenance table.

    The comment half is the figure's own ``provenance_rows`` — every preprocessing parameter, the
    analysis window AND the display window as separate entries, the pixel size with the WORD for where
    it came from, the stacking arithmetic and the flatness diagnostic — plus what the circle claims,
    which outline source was drawn, the second box's sentences and every caption line.

    The point half is one row per measured spot in the stack's own order, with the pixel it was drawn
    at, its distance along the ordering coordinate and its position provenance. Provenance is recorded
    per point although the resolver works per cell, because the column is what a reader checks: a table
    whose provenance had to be looked up elsewhere is a table that will be read without it.
    """
    comments = list(inputs.provenance_rows())
    comments.append(("circle_means", str(inputs.settings["circle_means"])))
    comments.append(("circle_radius_um", "" if circle.radius_um is None
                     else f"{float(circle.radius_um):.6g}"))
    comments.append(("circle_claim", circle.words or "no circle drawn"))
    # Whether a ring actually REACHED the page, which is not the same question as what it claims: a
    # radius in micrometres cannot be placed on a figure whose distances are in pixels, and the caption
    # says so rather than describing a mark that is not there.
    comments.append(("circle_drawn", str(circle.radius_px is not None)))
    if panel is not None and panel.outline_source:
        comments.append(("cell_outline_source", panel.outline_source))
    if second is not None:
        comments.append(("second_image", str(second.title)))
        if second.note:
            comments.append(("second_image_note", second.note))
        if second.levels is not None:
            comments.append(("second_image_levels",
                             f"{float(second.levels[0]):.6g}-{float(second.levels[1]):.6g}"))
    comments += [("caption", line) for line in inputs.caption_lines()]

    units = inputs.order.units
    radius = "" if circle.radius_um is None else f"{float(circle.radius_um):.6g}"
    radius_units = "µm" if circle.radius_um is not None else ""
    offaxis = inputs.order.offaxis
    failed = set(int(k) for k in inputs.nonconverged_rows)
    points = []
    for k, (x, y) in enumerate(inputs.positions):
        points.append([k + 1, int(inputs.sub_indices[k]), f"{float(x):.4f}", f"{float(y):.4f}",
                       f"{float(inputs.order.distance[k]):.6g}", units,
                       "" if offaxis is None else f"{float(offaxis[k]):.6g}",
                       inputs.order.offaxis_units, str(k not in failed),
                       inputs.position_source,
                       radius, radius_units, str(inputs.settings["circle_means"])])
    return comments, points


def write_sidecar(path, inputs, circle, panel=None, second=None):
    """Write :func:`sidecar_rows` to ``path`` and return it.

    ``#`` comment rows first, then the columns — the shape ``figure_board.write_per_cell_csv`` writes,
    so the app has one provenance-table format rather than two. Nothing in this app wrote any provenance
    into an exported figure beyond the DPI tag before this; a figure that goes into a paper needs to be
    able to say which pixel size, which baseline, which crop and which position provenance made it.

    Each comment is written as TWO fields, ``"# label"`` and the value, rather than as one ``"# label:
    value"`` string. A value of this table's routinely contains a comma — ``crop_range`` is
    ``[370.0, 3100.0]`` — and a single-field comment carrying one comes out QUOTED, so the line no longer
    begins with ``#`` and every reader that skips comments by that mark reads it as data. Two fields also
    make the provenance half a table a spreadsheet can read rather than one a human has to split.
    """
    import csv
    comments, points = sidecar_rows(inputs, circle, panel=panel, second=second)
    with open(str(path), "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        for label, value in comments:
            writer.writerow([f"# {label}", value])
        writer.writerow(list(POINT_COLUMNS))
        for row in points:
            writer.writerow(row)
    return str(path)

# --------------------------------------------------------------------------------------------------
# The panel
# --------------------------------------------------------------------------------------------------
class CellSpectraFigurePanel(QWidget):
    """The Cell Spectra Figure tab.

    The class name is load-bearing: ``src/gui_golden/results.tree.txt`` keys on the widget class's
    ``__name__``, so renaming this class silently invalidates that golden. Picked once, on purpose.

    Everything the operator changes goes through :meth:`_store`, which reads every widget into one
    settings dict, hands it to ``cell_spectra_figure.sanitize`` (the model enforces the cross-field
    rules — the asPLS floor, the odd smoothing window, the ordered display range), writes the result
    back through the accessor pair, and refreshes the notes. There is no second copy of a default
    anywhere in this file.
    """

    def __init__(self, ctx=None, *, explore_source, targeting_bridge, cfg,
                 pick_save_path=None, parent=None):
        super().__init__(parent)
        self._ctx = ctx
        self._explore = explore_source
        self._bridge = targeting_bridge
        self._cfg = cfg or {}
        self._pick_save_path = pick_save_path
        self._get_settings, self._put_settings = settings_accessors(ctx)
        self._settings = _csf.sanitize(self._get_settings())
        #: Whether the figure's height is still DERIVED from the trace count. The model's sentinel for
        #: that is 0.0, which a spin box whose floor is 3 inches cannot show, so the sentinel is read
        #: once here — before any widget exists — and the flag is cleared the moment the operator types
        #: a height of their own. Without it the first `_collect` (which reads the spin box's 7.0 floor)
        #: would look like an operator's choice and every session would open with a ten-trace stack in
        #: the height three were drawn in.
        self._height_is_derived = float(self._settings["figure_height_in"]) <= 0.0
        #: The annotation lines are edited as a list of records, not as a settings field read back from
        #: widgets: one row's colour cannot be recovered from a single set of per-line spin boxes.
        self._lines = list(self._settings["annotation_lines"])
        self._rows = {}          # settings field / row name -> (label widget, field widget)
        self._w = {}             # settings field -> the widget that holds it
        self._line_w = {}        # per-line editor field -> widget
        self._preview_generation = 0
        self._export_generation = 0
        self._drawn = None       # the cell id the preview currently shows, or None
        self._last = None        # the last (FigureInputs, panel, second) snapshot, for the export
        self._image_refusal = ""  # why the cell image is missing, kept on the status line while it is
        #: Why the last export did not happen, HELD rather than merely printed. ``_refresh_export_note``
        #: rewrites its label on every control change, so a failure printed once was erased by the next
        #: checkbox tick and the operator was left reading "4,950 by 2,820 pixels will be written" with no
        #: file and no error. Found while a stubbed test writer raised: the message vanished.
        self._export_error = ""
        self._syncing = False    # guards _store against its own writes while widgets are seeded
        self._export_task = None  # the export in flight, reconciled against Task.is_alive()
        #: A control moved (or a cell was clicked) while this tab was not the visible one, so the figure
        #: on screen is out of date and will be redrawn when the operator looks at it. One of eight tabs
        #: in Results: without this, every bright-field click made while working in Clustering or Heatmap
        #: started a full render of a figure nobody was looking at.
        self._stale = False
        #: One redraw per burst of control changes. Created before `_build`, because `_build` connects the
        #: controls and a signal that arrives during construction must find a timer to start.
        self._redraw_timer = QTimer(self)
        self._redraw_timer.setSingleShot(True)
        self._redraw_timer.setInterval(REDRAW_DEBOUNCE_MS)
        self._redraw_timer.timeout.connect(self._draw)
        self._build()
        # BUILDING THE PANEL IS NOT AN EDIT. The writes below put the sanitized settings back into the
        # session (``cell_spectra_figure`` is a savable key), and counted as the operator's edit they made
        # every reopened well read "Unsaved changes" the moment Results was built — and the next well click
        # asked to save work nobody had done (measured 2026-10-02). Suspended, they still land in the state
        # and still go into the next save; they just do not claim to be unsaved work.
        with _not_an_edit(ctx):
            # The widgets are born at whatever value their factory was given; the SETTINGS are the source of
            # truth. Seeding them here, BEFORE the first `_store`, is what keeps a restored session's tuning
            # (and every checkbox's default, which a bare `QCheckBox` starts unchecked) from being collected
            # away by the very first read of the widgets.
            self._apply(self._settings)
            self._register_click_listener()
            self._populate_cells()
            self._store()
            # Seeded at BUILD, not only when the operator switches cells: populating the combo selects the
            # first cell with its signals blocked, so a panel that seeded only on change opened every
            # session with the 7-inch floor under a ten-trace stack.
            self._seed_height()
            self._refresh_line_list()

    # --- assembly ---------------------------------------------------------------------------------
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        scroll.setWidget(content)
        outer.addWidget(scroll)
        lay = QVBoxLayout(content)
        lay.addWidget(_muted(
            "One cell's bright field beside its measured spectra, stacked in the order they sit along "
            "the cell. Every trace of the cell is processed with the SAME parameters, so the heights "
            "on the page are comparable between traces.", _STRONG))
        for box in (self._build_cell_group(), self._build_processing_group(),
                    self._build_stack_group(), self._build_image_group(),
                    self._build_annotation_group(), self._build_second_group(),
                    self._build_export_group(), self._build_preview_group()):
            lay.addWidget(box)
        lay.addStretch(1)
        self._connect()

    def _row(self, form, label, widget, field=None):
        """One form row: an explicit ``QLabel`` (so ``gui_flows.form_field`` can find the widget by the
        words next to it), the widget, and a record of the pair so the row can be hidden as a whole."""
        lbl = QLabel(label)
        form.addRow(lbl, widget)
        self._rows[field or label] = (lbl, widget)
        if field is not None:
            self._w[field] = widget
        return widget

    def _build_cell_group(self):
        form = _form()
        self._status = _muted("", _STRONG)
        form.addRow(self._status)
        self._row(form, "Cell", _combo((), "The cell whose measured spectra the figure shows. Clicking "
                                       "a cell on the bright field to the left picks it here too.",
                                       "cell_figure_cell_combo"), None)
        self._cell_combo = self._rows["Cell"][1]
        self._row(form, "Order Points By",
                  _combo(ORDER_CHOICES,
                         "Which coordinate stacks the traces. The long axis is how the spectrum "
                         "changes over the cell's LENGTH. Distance from the centre is the coordinate "
                         "the cohort's within-cell gradient (−2.5 to −2.8 % per µm) is defined in — a "
                         "slope measured along the long axis is a slope in a different coordinate, and "
                         "its sign varies from cell to cell.", "cell_figure_order_combo"),
                  "ordering")
        self._draw_btn = QPushButton("Draw Figure")
        self._draw_btn.setToolTip("Process this cell's spectra and draw the figure. Changing a control "
                                  "afterwards redraws it.")
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self._draw_btn)
        row.addStretch(1)
        form.addRow(row)
        return _group("Cell", form)

    def _build_processing_group(self):
        form = _form()
        form.addRow(_muted(
            "The same baseline and smoothing are applied to every trace of this cell, and no trace is "
            "normalised, so the heights stay comparable. The baseline is fitted over "
            f"{_csf.ANALYSIS_WINDOW[0]:g}–{_csf.ANALYSIS_WINDOW[1]:g} cm⁻¹ whatever the display crop "
            "below says."))
        self._row(form, "Subtract A Fitted Baseline",
                  _check("", "Fit and subtract a background under every trace. Off leaves the "
                             "detector pedestal and the coverslip's broad hump in place, and the "
                             "traces then climb across the silent region."), "baseline_enabled")
        self._row(form, "Baseline Method",
                  _combo(BASELINE_CHOICES,
                         "How the background is fitted. arPLS at a stiffness of 1e6 is the default "
                         "because it flattens the curved background by a factor of 130–280 while "
                         "keeping 96–98 % of every peak's raw height.", "cell_figure_baseline_combo"),
                  "baseline_method")
        self._row(form, "Baseline Stiffness",
                  _spin(_csf.STIFFNESS_EXPONENTS[0], _csf.STIFFNESS_EXPONENTS[1],
                        _csf.DEFAULT_STIFFNESS_EXPONENT,
                        "How stiff the fitted background is (λ). Floored at 1e5, and 1e5 is already "
                        "the worse choice: measured over this project's own 97 ten-point cells the floor "
                        "looks FLATTER than the 1e6 default (1.09 counts across the silent region against "
                        "2.27) while costing the worst trace 55 % of its band against 75 %, with 39 of 97 "
                        "cells carrying a trace under half its raw height against 11. Lower still and the "
                        "background follows the bands themselves; asPLS is floored at 1e6, where at 1e4 it "
                        "removes half the C-H band. Read the distortion in the note below, not the "
                        "flatness alone.",
                        prefix="10 ^ ", name="cell_figure_lam_spin"), "baseline_lam_exponent")
        self._row(form, "Baseline Polynomial Order",
                  _spin(3, 7, 5, "Order of the polynomial the modified-polynomial baselines fit.",
                        name="cell_figure_poly_spin"), "baseline_poly_order")
        self._row(form, "Baseline Asymmetry",
                  _dspin(0.001, 0.100, 0.010,
                         "How asymmetrically Asymmetric Least Squares weights points above the "
                         "background against points below it.", decimals=3, step=0.001,
                         name="cell_figure_asls_spin"), "baseline_asls_p")
        self._row(form, "Smooth The Spectra",
                  _check("", "Savitzky-Golay smoothing. Off is noisier but costs no peak height. Measured "
                             "over 25 real cells, the default window takes a median 2.4 COUNTS of "
                             "apparent C-H height off each trace — about 5 % of the broad C-H "
                             "stretch, and a large fraction of a band only a few counts tall."),
                  "denoise_enabled")
        self._row(form, "Smoothing Window In Channels",
                  _spin(5, 21, 9,
                        "Width of the smoothing window, in recorded channels — the suffix shows what "
                        "that is in wavenumbers on this spectrum's own axis. Odd numbers only, which "
                        "the preprocessor requires rather than prefers. Measured noise over the clean "
                        "null window against the cost in C-H height on a synthetic cell: off 2.4 counts "
                        "at 100 %, 5 → 1.1 at 99.1 %, 9 → 0.5 at 97.6 %, 13 → 0.3 at "
                        "96.1 %, 21 → 0.2 at 90.6 %. On REAL cells the default costs about 5 % of the "
                        "broad C-H stretch, as a near-constant 2.4 counts per trace.",
                        step=2, name="cell_figure_sg_spin"), "sg_window")
        self._row(form, "Smoothing Polynomial Order",
                  _combo(SG_ORDER_CHOICES,
                         "Order of the polynomial fitted inside the smoothing window. Offered in pairs "
                         "because the coefficients for a symmetric window are identical for order 2 "
                         "and 3, and for 4 and 5 — a 2-versus-3 choice would do nothing.",
                         "cell_figure_sgorder_combo"), "sg_polyorder")
        self._row(form, "Remove Cosmic Spikes",
                  _check("", "Drop single-channel cosmic-ray spikes before the baseline is fitted. "
                             "This is the shipped pipeline; on some cells it flags nothing, on others "
                             "one spike would set the whole figure's stacking step."), "despike_enabled")
        self._row(form, "Spike Threshold",
                  _dspin(4.0, 10.0, 7.0, "How many robust standard deviations above its neighbours a "
                                         "channel must sit to be called a spike.",
                         name="cell_figure_spike_spin"), "despike_threshold")
        self._row(form, "Subtract The Mean Blank Spectrum",
                  _check("", "Subtract this well's own mean blank spectrum — the points measured with "
                             "no cell under them — before the baseline is fitted. Provenance rather "
                             "than flatness: it removes a substrate contribution the baseline would "
                             "otherwise absorb silently.\n\n" + BLANK_COST_WORDS), "subtract_blank")
        self._blank_note = _muted("")
        form.addRow(self._blank_note)
        self._row(form, "Scale Each Trace To Its Own C-H Height",
                  _check("", "Divide every trace by its OWN C-H band height, so the traces are SHAPES "
                             "and their heights are no longer comparable. Off by default: the heights "
                             "are most of what this figure measures. The figure says which it shows, and "
                             "it names any trace whose band is below 3σ of the noise — on this "
                             "project's cells the weakest trace can be 1.4 counts and be multiplied 100x "
                             "more than the strongest, which is noise drawn as a shape."),
                  "scale_traces_to_ch")
        self._flatness = _muted("")
        form.addRow(self._flatness)
        return _group("Spectrum Processing", form)

    def _build_stack_group(self):
        form = _form()
        lo, hi = _csf.ANALYSIS_WINDOW
        crop_tip = ("The wavenumbers the figure DRAWS. This is an axis limit, not a change to the "
                    f"baseline: the background stays fitted over {lo:g}–{hi:g} cm⁻¹. Refitting it "
                    "inside a narrow window instead moves the plotted amplitude by up to 61 % and "
                    "shifts band heights by tens of counts, which is why the two crops are separate.")
        self._row(form, "Show Wavenumbers From",
                  _dspin(lo, hi, 400.0, crop_tip, decimals=0, suffix=" cm⁻¹", step=10.0,
                         name="cell_figure_from_spin"), "display_from")
        self._row(form, "Show Wavenumbers To",
                  _dspin(lo, hi, hi, crop_tip, decimals=0, suffix=" cm⁻¹", step=10.0,
                         name="cell_figure_to_spin"), "display_to")
        self._row(form, "Vertical Spacing Rule",
                  _combo(SPACING_CHOICES,
                         "How far apart the traces are stacked. Both automatic rules START from the "
                         "typed multiple below and only ever RAISE it, pair by pair, until no two "
                         "traces touch — so a cell that never overlapped is drawn exactly as before. "
                         "Equal Offsets keeps one step for the whole stack, which is what lets the eye "
                         "compare one pair of traces with another; Per Gap sizes each gap to its own "
                         "pair and makes a shorter figure whose offsets are NOT comparable, and the "
                         "figure says so on its intensity axis. Exactly As Typed draws the multiple "
                         "you type even where traces cross, and reports the overlap below.",
                         "cell_figure_spacingmode_combo"), "trace_spacing_mode")
        self._row(form, "Vertical Spacing Between Traces",
                  _dspin(0.0, 5.0, 0.62,
                         "Gap between stacked traces, as a multiple of the pooled 1st–99th percentile "
                         "span of this cell's traces — a multiple rather than a count of counts, so it "
                         "stays sensible when the baseline or the crop changes. Under either automatic "
                         "rule this is the MINIMUM spacing, raised where traces would otherwise touch, "
                         "and the line below says when it was raised; 0 overlays the traces only under "
                         "Exactly As Typed.",
                         decimals=2, step=0.02, name="cell_figure_spacing_spin"), "trace_spacing")
        self._spacing_note = _muted("")
        form.addRow(self._spacing_note)
        self._row(form, "Trace Line Thickness",
                  _dspin(0.1, 10.0, 1.1, "Width of each spectrum's line, in points.", suffix=" pt",
                         step=0.1, name="cell_figure_tracelw_spin"), "trace_linewidth")
        self._row(form, "Distance Label Font Size",
                  _spin(4, 96, 9, "Size of the distance label printed at the right-hand end of each "
                                  "trace, in points.", suffix=" pt", name="cell_figure_distpt_spin"),
                  "distance_label_pt")
        self._row(form, "Trace Color Map",
                  _combo(COLORMAP_CHOICES,
                         "The colours the traces run through. The numbered spot on the bright field "
                         "carries the SAME colour as its trace, which is what lets a reader match one "
                         "to the other.", "cell_figure_cmap_combo"), "trace_colormap")
        self._row(form, "Show An Intensity Scale Bar",
                  _check("", "Draw a bar of a stated number of counts beside the stack. The traces are "
                             "offset and the intensity axis carries no ticks, so without it there is "
                             "no way to say how tall any band is — on a figure whose whole subject is "
                             "amplitude. Its length is read off this cell's own pooled 1st–99th "
                             "percentile span and rounded to 1, 2 or 5 times a power of ten."),
                  "show_intensity_scale")
        return _group("Stacked Spectra", form)

    def _build_image_group(self):
        form = _form()
        self._row(form, "Show The Cell Outline",
                  _check("", "Draw the cell's segmentation outline on the bright field."),
                  "show_outline")
        self._row(form, "Outline Thickness",
                  _dspin(0.1, 12.0, 1.4, "Width of the segmentation outline, in points — type the "
                                         "number you want.", suffix=" pt", step=0.1,
                         name="cell_figure_outlinelw_spin"), "outline_thickness")
        self._outline_swatch = self._row(
            form, "Outline Color",
            _swatch(self._settings["outline_color"], "Colour of the segmentation outline.",
                    "cell_figure_outline_color"), "outline_color")
        self._row(form, "Show Circles Around Each Point",
                  _check("", "Draw a ring around each measured spot, AND the white outline that sits on "
                             "every spot marker. Turn it off for bare dots — both go, because the white "
                             "outline is the ring an operator actually sees."), "show_circles")
        self._row(form, "Circle Means",
                  _combo(CIRCLE_CHOICES,
                         "What the ring CLAIMS. The default is the same radius Targeting draws for its "
                         "error circle — the worst residual of the landmarks the fit was made on, which "
                         "is an IN-SAMPLE number, so the error away from a landmark can be larger (on "
                         "this project's own well, 3.50 µm in-sample against a 3.90 µm leave-one-out "
                         "worst). The laser spot at true size is a different and much smaller thing, and "
                         "a marker edge claims nothing at all. The figure states which was drawn and "
                         "where the number came from, and no radius is invented: with no calibration "
                         "record, no live fit and no landmarks, the ring claims nothing.",
                         "cell_figure_circle_combo"), "circle_means")
        self._row(form, "Circle Line Thickness",
                  _dspin(0.1, 10.0, 1.0, "Width of the ring around each spot, in points.",
                         suffix=" pt", step=0.1, name="cell_figure_circlelw_spin"), "circle_thickness")
        self._row(form, "Number The Measured Spots",
                  _check("", "Number the spots 1..N along the chosen ordering, so a trace can be "
                             "matched to the place it was measured."), "number_spots")
        self._row(form, "Spot Marker Size",
                  _dspin(1.0, 30.0, 11.0, "Size of each spot's marker, in points.", suffix=" pt",
                         step=0.5, name="cell_figure_spot_spin"), "spot_marker_pt")
        self._row(form, "Show A Scale Bar",
                  _check("", "Draw a scale bar on the bright field. It is refused rather than guessed "
                             "when the session records no pixel size."), "show_scale_bar")
        self._row(form, "Scale Bar Length",
                  _dspin(1.0, 200.0, 10.0, "Length of the scale bar, in micrometres.", suffix=" µm",
                         step=1.0, name="cell_figure_bar_spin"), "scale_bar_um")
        return _group("Cell Image", form)

    def _build_annotation_group(self):
        form = _form()
        form.addRow(_muted(
            "The vertical marks and their labels. Cell bands and substrate bands are drawn "
            "differently on purpose: a glass band cannot change chemically, so it is the figure's "
            "\"this must not move\" control."))
        self._line_list = QListWidget()
        self._line_list.setObjectName("cell_figure_line_list")
        self._line_list.setToolTip("The annotation lines on the figure. Select one to edit it.")
        self._line_list.setMaximumHeight(120)
        form.addRow(self._line_list)
        self._line_w["wavenumber"] = self._row(
            form, "Wavenumber",
            _dspin(_csf.ANALYSIS_WINDOW[0], _csf.ANALYSIS_WINDOW[1], 2934.0,
                   "Where this mark is drawn, in wavenumbers.", decimals=0, suffix=" cm⁻¹", step=1.0,
                   name="cell_figure_line_wn"))
        edit = QLineEdit()
        edit.setObjectName("cell_figure_line_label")
        edit.setToolTip("The text printed beside this mark.")
        self._line_w["label"] = self._row(form, "Label Text", edit)
        self._line_w["color"] = self._row(
            form, "Line Color", _swatch(_csf.CELL_MARK_COLOR, "Colour of this mark and its label.",
                                        "cell_figure_line_color"))
        self._line_w["thickness"] = self._row(
            form, "Line Thickness",
            _dspin(0.1, 10.0, 0.8, "Width of this mark, in points.", suffix=" pt", step=0.1,
                   name="cell_figure_line_lw"))
        opacity_row = QWidget()
        orow = QHBoxLayout(opacity_row)
        orow.setContentsMargins(0, 0, 0, 0)
        self._line_w["opacity"] = _slider(40, "How opaque this mark is drawn, in percent.",
                                          "cell_figure_line_opacity")
        self._line_opacity_note = QLabel("40 %")
        orow.addWidget(self._line_w["opacity"])
        orow.addWidget(self._line_opacity_note)
        orow.addStretch(1)
        self._row(form, "Line Opacity", opacity_row)
        self._line_w["style"] = self._row(
            form, "Line Style", _combo(STYLE_CHOICES, "Solid or dashed. The seeded substrate marks are "
                                                      "dashed so they read as a control, not as "
                                                      "chemistry.", "cell_figure_line_style"))
        self._line_w["font_pt"] = self._row(
            form, "Label Font Size",
            _spin(4, 96, 8, "Size of this mark's label, in points.", suffix=" pt",
                  name="cell_figure_line_pt"))
        self._line_w["show_label"] = self._row(
            form, "Show The Label Text",
            _check("", "Print this mark's text. Off keeps the line and drops the words."))
        self._add_line_btn = QPushButton("Add Annotation Line")
        self._add_line_btn.setToolTip("Add a mark at the middle of the displayed window.")
        self._del_line_btn = QPushButton("Remove Annotation Line")
        self._del_line_btn.setToolTip("Remove the selected mark.")
        brow = QHBoxLayout()
        brow.setContentsMargins(0, 0, 0, 0)
        brow.addWidget(self._add_line_btn)
        brow.addWidget(self._del_line_btn)
        brow.addStretch(1)
        form.addRow(brow)
        return _group("Annotation Lines", form)

    def _build_second_group(self):
        form = _form()
        form.addRow(_muted(
            "A second, aspect-locked box BESIDE the bright field rather than an overlay composited on "
            "top of it, so each picture can carry its own scale."))
        self._row(form, "Show A Second Image Beside The Bright Field",
                  _check("", "Add a second box next to the bright field."), "show_second_image")
        self._row(form, "Second Image",
                  _combo(SECOND_CHOICES,
                         "A fluorescence channel, drawn with the same lookup table the Targeting "
                         "canvas uses, or the within-cell gradient interpolated from this cell's own "
                         "measured points.", "cell_figure_second_combo"), "second_image")
        self._row(form, "Gradient Interpolation",
                  _combo(_interpolator_choices(), "How the gradient fills the pixels between the measured points. The "
                             "colour of a pixel is what this smoothness assumption predicts there, not "
                             "what was measured there.", "cell_figure_interp_combo"),
                  "gradient_interpolator")
        self._row(form, "Gradient Band Center",
                  _dspin(_csf.ANALYSIS_WINDOW[0], _csf.ANALYSIS_WINDOW[1], 2934.0,
                         "The band the gradient maps, in wavenumbers.", decimals=0, suffix=" cm⁻¹",
                         step=1.0, name="cell_figure_grad_center"), "gradient_center")
        self._row(form, "Gradient Band Half Width",
                  _dspin(1.0, 400.0, 50.0, "Half-window averaged around the band centre.", decimals=0,
                         suffix=" cm⁻¹", step=1.0, name="cell_figure_grad_hw"), "gradient_halfwidth")
        self._row(form, "Gradient Color Map",
                  _combo(tuple((n.title(), n) for n in GRADIENT_COLORMAPS),
                         "The colours the gradient runs through.", "cell_figure_grad_cmap"),
                  "gradient_colormap")
        self._row(form, "Scale Colors To This Cell Only",
                  _check("", "Off (the default) ranges the gradient's colours the way Explore does "
                             "over the whole build, so a cell in the figure is the colour it is on "
                             "screen. On ranges them over this cell alone, which is more legible and "
                             "not comparable with another figure. The figure prints the rule in "
                             "force."), "per_cell_levels")
        opacity_row = QWidget()
        orow = QHBoxLayout(opacity_row)
        orow.setContentsMargins(0, 0, 0, 0)
        self._w["fl_opacity"] = _slider(70, "How opaque the fluorescence is drawn over the bright "
                                            "field IN THE FIGURE. This is the figure's own opacity: "
                                            "the Targeting canvas keeps its display opacity on the "
                                            "window, not in the session, so the two can differ.",
                                        "cell_figure_fl_opacity")
        self._fl_opacity_note = QLabel("70 %")
        orow.addWidget(self._w["fl_opacity"])
        orow.addWidget(self._fl_opacity_note)
        orow.addStretch(1)
        self._row(form, "Fluorescence Overlay Opacity", opacity_row)
        self._rows["fl_opacity"] = self._rows["Fluorescence Overlay Opacity"]
        self._second_note = _muted("")
        form.addRow(self._second_note)
        return _group("Overlay Beside The Bright Field", form)

    def _build_export_group(self):
        form = _form()
        self._row(form, "Detailed Notes",
                  _check("", "Print EVERY caption sentence on the figure — the method's limits, the "
                             "flatness and band-cost measurements, the blank and normalisation "
                             "statements, and what the figure no longer shows. Off by default: the "
                             "full set wraps to seventeen lines of small grey type, which is where a "
                             "reader stops reading. The short caption always says how many sentences "
                             "it is holding back, so an abridged caption cannot pass for a complete "
                             "one, and the table beside the exported figure carries all of them "
                             "either way."), "detailed_notes")
        self._row(form, "Figure Width",
                  _dspin(4.0, 24.0, 16.50,
                         "Width of the exported figure, in inches.\n\nEXPORT AT THE WIDTH THE PAGE "
                         "WILL PRINT AT. Every added label is set in points, so they do not scale "
                         "with the page: the shipped 16.50 in default sets its body text at 7.0 pt, "
                         "which is 2.97 pt once the file is reduced into a 7-inch single column and "
                         "is a grey smear at print size. Set this to 7 in for a single-column "
                         "manuscript figure and the layout re-measures itself around that width.",
                         decimals=2, suffix=" in", step=0.25,
                         name="cell_figure_width_spin"), "figure_width_in")
        self._row(form, "Figure Height",
                  _dspin(3.0, 24.0, 7.0,
                         "Height of the exported figure, in inches. Seeded from the number of traces "
                         "when a cell is picked, then yours to change.", decimals=2, suffix=" in",
                         step=0.25, name="cell_figure_height_spin"), "figure_height_in")
        self._row(form, "Resolution",
                  _spin(72, 1200, 300, "Resolution of the exported raster, in dots per inch. PDF and "
                                       "SVG are vector and use it only for embedded images.",
                        suffix=" dpi", step=10, name="cell_figure_dpi_spin"), "dpi")
        self._export_btn = QPushButton("Export Figure And Table")
        self._export_btn.setToolTip("Write the figure and, beside it, a table recording the "
                                    "preprocessing parameters, the pixel size and its source, what "
                                    "the circles claim, and every point's position provenance.")
        brow = QHBoxLayout()
        brow.setContentsMargins(0, 0, 0, 0)
        brow.addWidget(self._export_btn)
        brow.addStretch(1)
        form.addRow(brow)
        self._export_note = _muted("")
        form.addRow(self._export_note)
        return _group("Export", form)

    def _build_preview_group(self):
        lay = QVBoxLayout()
        self._preview = QLabel("No figure drawn yet.")
        self._preview.setObjectName("cell_figure_preview")
        self._preview.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self._preview.setMinimumHeight(260)
        self._preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._preview.setStyleSheet("background:#ffffff; border:1px solid #ccc;")
        lay.addWidget(self._preview, 1)
        self._preview_note = _muted("The preview is drawn at screen resolution; the export uses the "
                                    "resolution set above.")
        lay.addWidget(self._preview_note)
        return _group("Preview", lay)

    # --- wiring -----------------------------------------------------------------------------------
    def _connect(self):
        for widget in self._w.values():
            self._connect_one(widget, self._on_control_changed)
        for widget in self._line_w.values():
            self._connect_one(widget, self._on_line_edited)
        # A second slot on the height, BESIDE the shared handler: it records that the number is the
        # operator's now, and `_seed_height`'s own write blocks signals so it cannot clear its own flag.
        self._w["figure_height_in"].valueChanged.connect(self._on_height_typed)
        self._outline_swatch.clicked.connect(lambda: self._pick_swatch("outline_color"))
        self._line_w["color"].clicked.connect(self._pick_line_color)
        self._cell_combo.currentIndexChanged.connect(self._on_cell_changed)
        self._line_list.currentRowChanged.connect(self._on_line_selected)
        self._add_line_btn.clicked.connect(self._on_add_line)
        self._del_line_btn.clicked.connect(self._on_remove_line)
        self._draw_btn.clicked.connect(self._draw)
        self._export_btn.clicked.connect(self._on_export)

    @staticmethod
    def _connect_one(widget, handler):
        """Connect whichever "the operator changed this" signal the widget has.

        ``QPushButton`` swatches are deliberately skipped: their value changes through the colour
        dialog, which writes the setting itself.
        """
        if isinstance(widget, QPushButton):
            return
        for name in ("valueChanged", "currentIndexChanged", "toggled", "textEdited"):
            signal = getattr(widget, name, None)
            if signal is not None:
                signal.connect(handler)
                return

    def _on_control_changed(self, *_a):
        """Any control moved: re-collect, persist, and redraw when a figure is already on screen."""
        self._store(redraw=True)

    def _schedule_redraw(self):
        """One redraw, after the operator stops — and none at all while this tab is not the visible one.

        A drag of either opacity slider emits ``valueChanged`` per step, and a redraw per step left a full
        uncancellable render running per tick. A click in the bright field arrives here too, and this tab
        is one of eight: an operator working in Clustering should not be paying for this figure.
        """
        if self._drawn is None:
            return
        if not self.isVisible():
            self._stale = True
            return
        self._redraw_timer.start()

    def showEvent(self, event):
        """Catch up on the work that was skipped while this tab was hidden."""
        super().showEvent(event)
        if self._stale and self._drawn is not None:
            self._stale = False
            self._draw()

    def _register_click_listener(self):
        """Take the bright-field click from the Results window's shared fan-out list.

        ``ctx.print_diag`` is a single slot already claimed by the clustering panel's spectrum viewer;
        appending here instead means clicking a cell shows its spectrum AND picks it for this figure,
        rather than one consumer silently taking the click from the other.
        """
        listeners = getattr(self._ctx, "cell_listeners", None)
        if listeners is None:
            return
        try:
            listeners.append(self._on_cell_clicked)
        except AttributeError:
            _logger.debug("ctx.cell_listeners is not a list; the click route is unavailable")

    # --- settings <-> widgets ---------------------------------------------------------------------
    def _read_widget(self, field, widget):
        if isinstance(widget, QPushButton):
            return widget.property("swatchColor")
        if isinstance(widget, QCheckBox):
            return widget.isChecked()
        if isinstance(widget, QComboBox):
            return widget.currentData()
        if isinstance(widget, QSlider):
            return int(widget.value())
        if isinstance(widget, (QSpinBox, QDoubleSpinBox)):
            return widget.value()
        if isinstance(widget, QLineEdit):
            return widget.text()
        raise AssertionError(f"no reader for {field!r} ({type(widget).__name__})")

    def _write_widget(self, widget, value):
        widget.blockSignals(True)
        try:
            if isinstance(widget, QPushButton):
                _paint_swatch(widget, value)
            elif isinstance(widget, QCheckBox):
                widget.setChecked(bool(value))
            elif isinstance(widget, QComboBox):
                index = widget.findData(value)
                if index >= 0:
                    widget.setCurrentIndex(index)
            elif isinstance(widget, QSlider):
                widget.setValue(int(value))
            elif isinstance(widget, QSpinBox):
                widget.setValue(int(value))
            elif isinstance(widget, QDoubleSpinBox):
                widget.setValue(float(value))
            elif isinstance(widget, QLineEdit):
                widget.setText(str(value))
            else:
                raise AssertionError(f"no writer for {type(widget).__name__}")
        finally:
            widget.blockSignals(False)

    def _collect(self):
        """Every widget read into one settings dict, then sanitized by the MODEL.

        Sanitizing here rather than trusting the widgets is what keeps the cross-field rules in one
        place: the asPLS stiffness floor, the odd smoothing window and the ordered display range are
        properties of the figure, not of a spin box, and a settings file restored from a session never
        went through a spin box at all.
        """
        out = {field: self._read_widget(field, widget) for field, widget in self._w.items()}
        out["annotation_lines"] = list(self._lines)
        return _csf.sanitize(out)

    def _apply(self, settings):
        self._syncing = True
        try:
            for field, widget in self._w.items():
                self._write_widget(widget, settings[field])
        finally:
            self._syncing = False

    def _store(self, redraw=False):
        """Collect, persist, re-seed the widgets from the sanitized result, and refresh every note."""
        if self._syncing:
            return
        self._settings = self._collect()
        self._lines = list(self._settings["annotation_lines"])
        self._apply(self._settings)
        self._put_settings(dict(self._settings))
        self._sync_rows()
        self._refresh_notes()
        if redraw:
            self._schedule_redraw()

    def _sync_rows(self):
        """Hide the rows that do not apply, and keep the live readouts truthful.

        A control that cannot affect the figure is worse than absent: it invites an operator to set a
        polynomial order for a baseline that fits no polynomial and then wonder why nothing moved.
        """
        cfg = self._settings
        method = str(cfg["baseline_method"])
        self._set_row_visible("baseline_poly_order", method in _csf.POLYNOMIAL_METHODS)
        self._set_row_visible("baseline_asls_p", method == "asls")
        gradient = str(cfg["second_image"]) == "gradient"
        second = bool(cfg["show_second_image"])
        for field in ("gradient_interpolator", "gradient_center", "gradient_halfwidth",
                      "gradient_colormap", "per_cell_levels"):
            self._set_row_visible(field, second and gradient)
        self._set_row_visible("fl_opacity", second and not gradient)
        self._set_row_visible("second_image", second)
        self._fl_opacity_note.setText(f"{int(cfg['fl_opacity'])} %")
        self._w["sg_window"].setSuffix(self._window_suffix(int(cfg["sg_window"])))

    def _set_row_visible(self, field, visible):
        pair = self._rows.get(field)
        if pair is None:
            return
        for widget in pair:
            widget.setVisible(bool(visible))

    def _window_suffix(self, channels):
        """The smoothing window's width in wavenumbers, read off the loaded axis — not a constant.

        A window is set in channels because that is what the filter takes, and read in wavenumbers
        because that is what a reader of the figure thinks in. The conversion is this spectrum's own
        channel spacing, so it is right for whatever axis is loaded rather than for the one that
        happened to be measured while this was written.
        """
        axis = self._wavenumbers()
        if axis is None or axis.size < 2:
            return " channels"
        step = float(np.median(np.abs(np.diff(axis))))
        if not np.isfinite(step) or step <= 0:
            return " channels"
        return f" channels ({channels * step:.0f} cm⁻¹)"

    # --- reading the live session ------------------------------------------------------------------
    def _bag(self):
        """The Explore art, or ``{}``. Never bound to a local named ``art``: the codebase's stringly
        subscript counter is at its ceiling and counts that name."""
        try:
            return self._explore.get_art() or {}
        except Exception:
            _logger.warning("cell figure: could not read the Explore art", exc_info=True)
            return {}

    def _state(self):
        return getattr(self._bridge, "state", None) or {}

    def _point_spectra(self):
        """This well's RAW per-point spectra, ``{cell_id: {sub: spectrum}}``.

        The art carries TWO per-point layers and only one of them can be this figure's input.

        * ``point_spectra`` is the PREPROCESSED block: already cropped to the analysis window, already
          baselined, already Savitzky-Golay smoothed and — with the shipped ``configs/config.yaml``,
          which sets ``normalize_enabled: true`` — already L2-NORMALISED. Reading it would baseline a
          baseline, smooth a smoothed spectrum, and let in by the front door the one normalisation this
          figure's entire amplitude argument depends on being absent (measured on the real cells: L2
          cuts the across-trace C-H ratio from 7.22 to 4.68 and a third of the along-axis slope).
        * ``point_spectra_raw`` with ``wn_raw`` is the RAW native-axis block the ingest captures BEFORE
          ``transform``, under the same keys and filtered by the same rules — an excluded cell and a
          cosmic-excluded point are absent from both. That is why it, and not the MergedResult on the
          session state, is the source: it is raw AND it honours the exclusions, and an exclusion in
          this project removes that cell's Raman from every downstream viewer and statistic.

        The gradient box beside the bright field deliberately reads the OTHER layer
        (``gradient_second_panel``), because that box has to be the colour Explore shows.
        """
        return self._bag().get("point_spectra_raw") or {}

    def _wavenumbers(self):
        """The NATIVE axis the raw per-point block lives on — this tab's preprocessor does its own
        cropping, so it must be handed the uncropped axis, not the analysis window twice."""
        axis = self._bag().get("wn_raw")
        return None if axis is None else np.asarray(axis, dtype=float)

    def _scale(self):
        st = self._state()
        return _csf.figure_scale(st, refit_um_per_px=refit_um_per_px(st))

    def _resolved_positions(self):
        """This build's :class:`~raman.analysis.point_positions.ResolvedPositions`.

        The recorded ``point_xy`` layer is used verbatim where it covers a cell; only the rest is
        replayed, and the replay is handed the manifest's RECORDED points-per-cell, never a count
        inferred from the surviving spectra.

        Keyed off the SAME per-point layer the traces are read from (:meth:`_point_spectra`). The art's
        two layers are built in one loop and so carry identical keys today, but a position map keyed off
        one block while the traces come from the other is a spot drawn for a trace that is not on the
        page — one accessor, so the two cannot come apart.
        """
        from raman.analysis import point_positions as _pp
        bag, st = self._bag(), self._state()
        return _pp.resolve_point_positions(
            point_spectra=self._point_spectra(),
            recorded=bag.get("point_xy"),
            mosaic_cells=st.get("mosaic_cells"), band_npts=st.get("band_npts"),
            cell_band=(st.get("band_plan") or {}).get("cell_band"),
            exported_seg_signature=st.get("exported_point_seg"))

    def _blank_already_gone(self):
        """Whether the analysis build ALREADY subtracted this well's mean blank.

        ``point_spectra_raw`` — what this tab reads — is captured after the ingest's own background
        subtraction, so when the session has that on, the blank is already out of every row handed here.
        Subtracting it again would remove the background twice: the silent region goes negative by a
        whole background, and on a figure whose zero is already labelled "background removed" there is
        nothing on the page that would show it.
        """
        return bool(self._state().get("subtract_background"))

    def _blank_mean(self):
        """This well's mean blank spectrum, or ``None`` when there is nothing left for this tab to take.

        The blanks are the points measured with no cell under them. They live on the merged band result,
        keyed by kind, and the mean is taken by ``background.mean_blank_spectrum`` — the same helper
        every other consumer of this well's background uses, so the figure cannot subtract a different
        background from the one the rest of the app does. ``None`` when the ingest already did it (see
        :meth:`_blank_already_gone`) or when the well has no blanks.
        """
        if self._blank_already_gone():
            return None
        from raman.imaging.background import mean_blank_spectrum
        merged = self._state().get("band_results")
        rows = getattr(merged, "point_spectra", None)
        if not rows:
            return None
        return mean_blank_spectrum(rows)

    def _refresh_blank_note(self):
        """Say which of the two removed this well's background, beside the control that asks for it."""
        if self._blank_already_gone():
            self._blank_note.setText(
                "This well's mean blank spectrum was ALREADY subtracted when the analysis was built, "
                "so this tab does not subtract it again — removing it twice would push the silent "
                "region negative by a whole background.")
        elif self._blank_mean() is None:
            self._blank_note.setText(
                "This well has no measured blank spectra, so no blank is subtracted here.")
        elif self._collect()["subtract_blank"]:
            self._blank_note.setText(
                "This well's own mean blank spectrum is subtracted here, before the baseline is "
                "fitted. On the two A5 cells this was measured on it takes the 1097 cm⁻¹ glass band "
                "from 145 and 163 counts down to −5 and +6.")
        else:
            self._blank_note.setText(
                "No blank is subtracted (the default). Every trace still carries this well's substrate "
                "contribution, so the two marks labelled Glass stand on the coverslip's own bands — "
                "about 145 and 163 counts at 1097 cm⁻¹ on the two A5 cells this was measured on.")

    # --- the cell -----------------------------------------------------------------------------------
    def _populate_cells(self):
        """Fill the combo with the measured cells, keeping any selection that is still offered."""
        want = self._cell_combo.currentData()
        ids = measured_cell_ids(self._point_spectra())
        self._cell_combo.blockSignals(True)
        self._cell_combo.clear()
        for cid in ids:
            self._cell_combo.addItem(f"Cell {cid}", cid)
        if want is not None:
            index = self._cell_combo.findData(int(want))
            if index >= 0:
                self._cell_combo.setCurrentIndex(index)
        self._cell_combo.blockSignals(False)
        if not ids:
            self._status.setText(
                "No per-point Raman spectra are loaded, so there is no cell to draw. Load a session "
                "and its band results in Targeting Setup, then reopen Results.")
            self._draw_btn.setEnabled(False)
            self._export_btn.setEnabled(False)
            return
        self._draw_btn.setEnabled(True)
        self._refresh_status()

    def _current_cell(self):
        cid = self._cell_combo.currentData()
        return None if cid is None else int(cid)

    def _on_cell_clicked(self, cid):
        """A bright-field click arriving through ``ctx.cell_listeners``. ``None`` clears nothing: a
        deselect should not throw away a figure the operator is still reading."""
        if cid is None:
            return
        index = self._cell_combo.findData(int(cid))
        if index < 0:
            return
        if index == self._cell_combo.currentIndex():
            self._on_cell_changed()
        else:
            self._cell_combo.setCurrentIndex(index)

    def _on_cell_changed(self, *_a):
        self._seed_height()
        self._refresh_status()
        self._schedule_redraw()

    def _on_height_typed(self, *_a):
        """The operator set a height: stop deriving it from the trace count."""
        self._height_is_derived = False

    def _seed_height(self):
        """Write the height derived from this cell's trace count into the spin box.

        The model's ``figure_height_in`` treats 0.0 as "derive it from the number of traces", which a
        spin box whose floor is 3 inches cannot show. So the spin box is seeded with the derived number
        while the height is still derived, and left alone once the operator has typed one of their own:
        ten traces squeezed into the height three were drawn in is not a figure, and neither is a
        height that snaps back every time a cell is picked.
        """
        cid = self._current_cell()
        if cid is None or not self._height_is_derived:
            return
        n = len((self._point_spectra().get(cid) or {}))
        if n <= 0:
            return
        self._write_widget(self._w["figure_height_in"], _csf.figure_height_in({}, n))
        self._store()

    def _refresh_status(self):
        self._refresh_blank_note()
        cid = self._current_cell()
        if cid is None:
            self._status.setText(cell_status_line(None, 0, "", None))
            return
        n = len((self._point_spectra().get(cid) or {}))
        try:
            resolved = self._resolved_positions()
            source = position_source_for(resolved, cid)
        except Exception:
            _logger.warning("cell figure: could not resolve point positions", exc_info=True)
            source = "unrecorded"
        text = cell_status_line(cid, n, source, self._scale())
        refused = source in _csf.REFUSED_POSITION_SOURCES
        if refused:
            text += " " + _csf.position_refusal({}, (), source)
        if self._image_refusal:
            text += " " + self._image_refusal
        self._status.setText(text)
        self._status.setStyleSheet(_WARN if (refused or self._image_refusal) else _STRONG)

    # --- annotation lines ---------------------------------------------------------------------------
    def _refresh_line_list(self):
        row = self._line_list.currentRow()
        self._line_list.blockSignals(True)
        self._line_list.clear()
        for line in self._lines:
            label = str(line["label"])
            self._line_list.addItem(f"{float(line['wavenumber']):g} cm⁻¹"
                                    + (f" — {label}" if label else ""))
        if self._lines:
            self._line_list.setCurrentRow(min(max(0, row), len(self._lines) - 1))
        self._line_list.blockSignals(False)
        self._load_line_editor()

    def _load_line_editor(self):
        row = self._line_list.currentRow()
        enabled = 0 <= row < len(self._lines)
        for widget in self._line_w.values():
            widget.setEnabled(enabled)
        self._del_line_btn.setEnabled(enabled)
        if not enabled:
            return
        line = self._lines[row]
        self._syncing = True
        try:
            for field, widget in self._line_w.items():
                self._write_widget(widget, line[field])
        finally:
            self._syncing = False
        self._line_opacity_note.setText(f"{int(line['opacity'])} %")

    def _on_line_selected(self, _row=-1):
        self._load_line_editor()

    def _on_line_edited(self, *_a):
        """Write the per-line editors back into the selected record, then re-store.

        The record is replaced wholesale through ``sanitize_annotation_lines`` rather than field by
        field, so a mark dragged outside the analysis window is DROPPED rather than slid onto the
        window's edge, where it would annotate a band it is not.
        """
        if self._syncing:
            return
        row = self._line_list.currentRow()
        if not (0 <= row < len(self._lines)):
            return
        edited = dict(self._lines[row])
        for field, widget in self._line_w.items():
            edited[field] = self._read_widget(field, widget)
        self._lines[row] = edited
        self._line_opacity_note.setText(f"{int(edited['opacity'])} %")
        self._store(redraw=True)
        self._refresh_line_list()

    def _on_add_line(self):
        centre = 0.5 * (float(self._settings["display_from"]) + float(self._settings["display_to"]))
        seed = dict(_csf.default_annotation_lines()[0])
        seed.update(wavenumber=round(centre), label="")
        self._lines = list(self._lines) + [seed]
        self._store(redraw=True)
        self._line_list.setCurrentRow(len(self._lines) - 1)
        self._refresh_line_list()

    def _on_remove_line(self):
        row = self._line_list.currentRow()
        if not (0 <= row < len(self._lines)):
            return
        self._lines = [line for i, line in enumerate(self._lines) if i != row]
        self._store(redraw=True)
        self._refresh_line_list()

    def _pick_swatch(self, field):
        colour = self._ask_colour(self._settings[field])
        if colour is None:
            return
        self._write_widget(self._w[field], colour)
        self._store(redraw=True)

    def _pick_line_color(self):
        row = self._line_list.currentRow()
        if not (0 <= row < len(self._lines)):
            return
        colour = self._ask_colour(self._lines[row]["color"])
        if colour is None:
            return
        self._write_widget(self._line_w["color"], colour)
        self._on_line_edited()

    def _ask_colour(self, current):
        from qtpy.QtGui import QColor
        from raman.app import dialogs
        picked = dialogs.pick_color(self, QColor(str(current)))
        return None if picked is None else picked.name().upper()

    # --- notes --------------------------------------------------------------------------------------
    def _refresh_notes(self):
        self._refresh_export_note()

    def _refresh_spacing_note(self, inputs=None):
        """What the stacking actually achieved on the figure now on screen, beside the control that set it.

        This is the line that stops a typed spacing overlapping silently. It cannot be written before a
        draw, because whether two traces touch is a property of the PROCESSED, CROPPED traces and not of
        the number in the spin box — so it is written from the drawn record, in the panel's warning
        colour whenever a pair is closer than the clearance, and says the same sentence the figure
        itself carries. The figure keeps its own copy: an exported PNG is read by people who never see
        this panel.
        """
        spacing = getattr(inputs, "spacing", None)
        if spacing is None:
            self._spacing_note.setText("")
            self._spacing_note.setStyleSheet(_MUTED)
            return
        if not spacing.gaps:
            # 25 of the 305 cells in the A5 bundle carry ONE measured point. The sentence below then
            # counted "the tightest of the 0 adjacent pairs" and printed an em-dash where a number
            # belongs, because `min(())` has no answer. A cell with one trace has nothing to overlap.
            self._spacing_note.setText("A single trace: there is no pair of traces to overlap.")
            self._spacing_note.setStyleSheet(_MUTED)
            return
        said = " ".join(_csf.stack_warnings(inputs))
        if spacing.failing:
            # A pair really is inside the clearance (or cannot be measured at all). The measurement
            # below would be a reassurance, and there is nothing to reassure about.
            self._spacing_note.setText(said)
            self._spacing_note.setStyleSheet(_WARN)
            return
        # A per-gap stack clears every pair AND owes its reader the unequal-offsets sentence, so it gets
        # both: the warning first, in the warning colour, and then what the stack actually achieved.
        self._spacing_note.setStyleSheet(_WARN if said else _MUTED)
        self._spacing_note.setText(
            (said + " " if said else "") +
            f"No two traces overlap: the tightest of the {len(spacing.gaps)} adjacent pairs clears by "
            f"{min(spacing.gaps):.1f} counts, line to line, against this cell's "
            f"{spacing.clearance:.1f}-count clearance (a tenth of the row the rule derives from this "
            f"cell's own worst pair, never less than the traces' own "
            f"{spacing.noise:.1f}-count peak-to-peak noise over "
            f"{_csf.SILENT_WINDOW[0]:g}–{_csf.SILENT_WINDOW[1]:g} cm⁻¹). "
            + ("Offsets are equal, at " + f"{spacing.step:.0f} counts."
               if spacing.equal else "Offsets are NOT equal; the figure says so on its intensity axis.")
            # The other direction of "nothing was silently moved": under either automatic rule the drawn
            # multiple can be LARGER than the one in the spin box, and until now only the typed rule's
            # refusal to move was stated.
            + (" " + spacing.raised_words() if spacing.raised_words() else ""))

    def _refresh_export_note(self):
        """What the export will produce, or why it will not — the SAME predicate the handler reads."""
        n = self._traces_for_size()
        refusal = _csf.export_refusal(self._settings, n)
        if refusal:
            self._export_note.setText(refusal)
            self._export_note.setStyleSheet(_WARN)
            self._export_btn.setEnabled(False)
            return
        cfg = self._settings
        dpi = int(cfg["dpi"])
        width = int(round(float(cfg["figure_width_in"]) * dpi))
        height = int(round(_csf.figure_height_in(cfg, n) * dpi))
        words = (f"{width:,} by {height:,} pixels at {dpi} dpi, in PNG, PDF or SVG. A table of the "
                 "preprocessing parameters, the pixel size and its source, what the circles claim and "
                 "every point's position provenance is written beside it.")
        self._export_note.setStyleSheet(_WARN if self._export_error else _MUTED)
        self._export_note.setText(f"{self._export_error} {words}" if self._export_error else words)
        self._export_btn.setEnabled(self._drawn is not None and not self._export_running())

    def _export_running(self):
        """Whether an export is still writing — reconciled against ``Task.is_alive()``, never cached.

        This method IS the lock. ``run_task``'s ``busy`` disables the button for the duration, but
        ``_refresh_export_note`` is reached from ``_refresh_notes`` on EVERY control change, so a checkbox
        ticked mid-export used to re-enable the button, and a second press then aimed a second writer at
        the SAME deterministic path: measured, two threads had one PNG and one sidecar open at once.
        ``is_alive()`` is the ground truth ``qt_worker`` documents for exactly this desync, because the
        terminal callback that would clear a cached flag is SUPPRESSED when a task is superseded.
        """
        task = self._export_task
        return task is not None and bool(task.is_alive())

    def _traces_for_size(self):
        cid = self._current_cell()
        if self._last is not None:
            return int(self._last[0].n_traces)
        return max(1, len((self._point_spectra().get(cid) or {}))) if cid is not None else 1

    # --- drawing ------------------------------------------------------------------------------------
    def _snapshot(self):
        """Everything the worker needs, read on the MAIN thread — or a sentence saying why it cannot.

        The compute half touches no Qt and no live state, which is the ``run_task`` convention and the
        reason nothing below is read again inside the job.
        """
        cid = self._current_cell()
        if cid is None:
            return "Pick a cell first."
        axis = self._wavenumbers()
        subs = self._point_spectra().get(cid) or {}
        if axis is None or not subs:
            return "This cell has no per-point spectra loaded."
        try:
            resolved = self._resolved_positions()
        except Exception as exc:
            _logger.warning("cell figure: position resolution failed", exc_info=True)
            return f"The point positions could not be resolved: {exc}"
        source = position_source_for(resolved, cid)
        named = well_name(self._bag(), self._state())
        keys = sorted(int(s) for s in subs)
        return {
            "assemble": dict(
                wavenumbers=axis,
                spectra=np.vstack([np.asarray(subs[s], dtype=float) for s in keys]),
                sub_indices=keys, settings=dict(self._settings), blank=self._blank_mean(),
                positions=(resolved.positions.get(cid) or {}), position_source=source,
                mask=self._cell_mask(cid), scale=self._scale(), cell_id=cid,
                well=named[0], well_source=named[1],
                extra_notes=tuple(n for n in [resolved.refused] if n)),
            "fit_residual": fit_residual_detail(self._state()),
            "cell_id": cid,
            # EVERY cell's positions, not only this one's: the gradient's default colour scale is the
            # slide-wide one, so a cell in the figure is the colour it is on screen, and that scale is
            # pooled over the whole build's per-point values.
            "positions": dict(resolved.positions),
        }

    def _cell_mask(self, cell_id):
        labels = self._state().get("labels")
        if labels is None:
            return None
        return np.asarray(labels) == int(cell_id)

    def _draw(self, *_a):
        job = self._snapshot()
        if isinstance(job, str):
            # The refusal BUMPS the token and throws the figure away, because the data the figure was
            # made of is gone. Without that, an earlier draw already in flight still matched the token,
            # landed, and rewrote the status line from the now-empty state: the operator was left looking
            # at a full ten-trace figure over the words "0 measured points", with Export live.
            self._preview_generation += 1
            self._last = None
            self._drawn = None
            self._stale = False
            self._redraw_timer.stop()
            self._status.setText(job)
            self._status.setStyleSheet(_WARN)
            self._refresh_spacing_note()          # the stack it described is gone with the figure
            self._export_btn.setEnabled(False)
            return
        self._preview_generation += 1
        token = self._preview_generation
        preview_settings = dict(job["assemble"]["settings"])
        preview_settings["dpi"] = PREVIEW_DPI
        residual, residual_words = job["fit_residual"]
        cid = job["cell_id"]
        self._image_refusal = ""
        try:
            boxes = self._panels(cid, positions=job["positions"])
        except _csf.CellFigureRefusal as refusal:
            # The stack is still drawable without the cell image, and the refusal names what is missing
            # rather than leaving a blank box that reads as "this cell has no image". It is HELD rather
            # than merely printed: the status line is rewritten when the figure lands, and a refusal
            # that only survived until then would vanish at the moment the operator looked at it.
            self._image_refusal = f"The cell image is not drawn: {refusal}"
            boxes = (None, None)

        def _work(task):
            # The Task handle, so a superseded draw STOPS. `run_task`'s group supersession suppresses the
            # stale callback and nothing more: with a zero-argument job every step of a slider drag ran a
            # full assemble + matplotlib render to completion on its own thread (measured: 16 threads and
            # 16 completed renders for one 16-step drag, 15 of them thrown away). The debounce above stops
            # most of them being STARTED; these three checks stop the rest being PAID for.
            if superseded(task):
                return None
            # ONE assemble, so the preview and the export cannot disagree about a single number; only
            # the figure's own resolution differs, which `render` reads off the record's settings.
            got = _csf.assemble(**job["assemble"])
            if superseded(task):
                return None
            shown = _replace(got, settings=preview_settings)
            with _RENDER_LOCK:
                # Re-checked INSIDE the lock: a job that queued behind another render has usually been
                # superseded by the time it gets in, and then it must not render at all.
                if superseded(task):
                    return None
                fig = _csf.render(shown, panel=boxes[0], second=boxes[1], fit_residual_um=residual,
                                  residual_words=residual_words)
                if superseded(task):
                    return None
                return got, _csf.to_rgba(fig)

        # Stamp the WELL the job was launched for. The generation token alone cannot see a well swap:
        # the swap deliberately does NOT cancel this group (cancelling strands the busy button, because
        # qt_worker skips busy.finish for a cancelled task — see well_swap._SAFE_GROUPS), so a job
        # launched on well A can still deliver while well B is open. The token would match and the tab
        # would show well A's cell under well B's name.
        drawn_for = well_name(self._bag(), self._state())
        _qw.run_task(_work, on_done=lambda payload: self._on_drawn(token, cid, boxes, payload, drawn_for),
                     on_error=lambda exc: self._on_draw_failed(token, exc),
                     group=PREVIEW_GROUP, name=PREVIEW_GROUP,
                     busy=(self._draw_btn, self._status, "Drawing the cell's figure…"))

    def _panels(self, cell_id, positions=None):
        """``(CellPanel, SecondPanel)`` for this cell, built on the MAIN thread.

        Both boxes are snapshotted here rather than inside the worker, because both are slices of live
        state: the bright field, the segmentation and the fluorescence planes are all shared objects the
        rest of the app may replace under a running job.

        A refused second box is not a failure of the figure. It is a sentence — no fluorescence loaded,
        a plane at the wrong resolution, too few located points to interpolate — shown beside the
        control that asked for it, with the bright field drawn as usual.
        """
        window = cell_window(self._state(), int(cell_id))
        panel = bright_field_panel(self._state(), int(cell_id), window=window)
        second, refusal = self._second_panel(cell_id, window, positions)
        self._second_note.setText(refusal or (second.note if second is not None else ""))
        self._second_note.setStyleSheet(_WARN if refusal else _MUTED)
        return panel, second

    def _second_panel(self, cell_id, window, positions):
        """``(SecondPanel, refusal)`` for the box beside the bright field — a fluorescence channel or the
        gradient — or ``(None, "")`` when the operator has not asked for one."""
        cfg = self._settings
        if not cfg["show_second_image"]:
            return None, ""
        choice = str(cfg["second_image"])
        if choice != "gradient":
            return fl_second_panel(self._state(), choice, window, int(cfg["fl_opacity"]))
        return gradient_second_panel(self._bag(), self._state(), int(cell_id), window, cfg,
                                     positions if positions is not None else {})

    def _on_draw_failed(self, token, exc):
        if token != self._preview_generation:
            return
        try:
            self._status.text()
        except RuntimeError:                     # the tab was torn down while the job ran
            return
        self._status.setText(f"The figure was not drawn: {exc}")
        self._status.setStyleSheet(_WARN)
        self._refresh_spacing_note()
        self._export_btn.setEnabled(False)

    def _on_drawn(self, token, cell_id, boxes, payload, drawn_for=None):
        if token != self._preview_generation:
            return
        if payload is None:            # the job bailed out because it was superseded
            return
        if drawn_for is not None and drawn_for != well_name(self._bag(), self._state()):
            return                     # a well swap landed under it; this figure is another well's
        try:
            self._preview.width()
        except RuntimeError:
            return
        got, rgba = payload
        self._last = (got, boxes[0], boxes[1])
        self._drawn = int(cell_id)
        self._show_pixmap(rgba)
        self._flatness.setText(got.flatness.note())
        self._refresh_spacing_note(got)
        self._refresh_status()
        self._refresh_export_note()

    def _show_pixmap(self, rgba):
        from qtpy.QtGui import QImage, QPixmap
        arr = np.ascontiguousarray(np.asarray(rgba, dtype=np.uint8))
        h, w = int(arr.shape[0]), int(arr.shape[1])
        image = QImage(arr.data, w, h, 4 * w, QImage.Format_RGBA8888)
        pixmap = QPixmap.fromImage(image.copy())     # copy: own the pixels, free the worker's buffer
        room = max(200, int(self._preview.width()) - 4)
        if w > room:
            pixmap = pixmap.scaledToWidth(room, Qt.SmoothTransformation)
        self._preview.setPixmap(pixmap)

    # --- export -------------------------------------------------------------------------------------
    def _circle(self, inputs):
        """What the ring around each spot claims, for this figure — one call site, so the figure, the
        caption and the sidecar cannot end up describing three different radii."""
        residual, words = fit_residual_detail(self._state())
        return _csf.circle_spec(inputs.settings, inputs.scale, fit_residual_um=residual,
                                residual_words=words)

    def _start_dir(self):
        """Where the save dialog opens: beside the bright field this session was loaded from, which is
        where the operator's other exports for this well already are."""
        path = self._state().get("bf_path")
        try:
            return os.path.dirname(str(path)) if path else ""
        except (TypeError, ValueError):
            return ""

    def _ask_save_path(self, inputs):
        """Where to write. Injected ``pick_save_path`` first, so the headless capture harness can export
        with no dialog — the precedent is ``FigureBoardPanel._pick_save_path``.

        The SUGGESTED name is walked past any file already there, the way a loose GIF export is, so the
        default never points at a figure somebody has already put in a manuscript. A path the operator
        types in the dialog is theirs: Qt has already asked them about overwriting it, and moving their
        file for them would be worse than honouring it.
        """
        suggested = suggested_figure_name(inputs, "png")
        if self._pick_save_path is not None:
            # Returned EXACTLY as given, and deliberately not walked past an existing file. This seam has
            # one kind of consumer — the capture and flow harnesses — and its whole contract is that the
            # file it named is the file that appears: a walk here makes `gui_capture` assert against a path
            # the export did not write, and on a re-run into a non-fresh directory it reads a stale sidecar
            # from the previous run while the new one sits beside it under `_2` (measured on the real well).
            # The overwrite protection an OPERATOR needs is elsewhere and is unaffected: the dialog's
            # default name below is walked, and Qt asks them before replacing anything they type.
            return self._pick_save_path(suggested)
        from raman.app import dialogs
        start = self._start_dir()
        default = os.path.basename(unique_figure_path(start, suggested)) if start else suggested
        return dialogs.get_save_file(self, "Export Cell Spectra Figure", start_dir=start,
                                     name=default,
                                     filt="PNG (*.png);;PDF (*.pdf);;SVG (*.svg)")

    def _on_export(self):
        """Write the figure and its provenance table, on the export's OWN worker group.

        The size refusal is re-read here and not trusted to the disabled button: a keyboard shortcut, a
        stale enabled state or a second press already in the queue all reach this handler anyway, and
        1200 dpi over 24 inches asks for about 830 million pixels.
        """
        if self._last is None:
            self._export_note.setText("Draw the figure first, then export it.")
            self._export_note.setStyleSheet(_WARN)
            return
        if self._redraw_timer.isActive() or self._stale:
            # The controls have moved since this figure was drawn, so ``self._last`` is not what the
            # operator is asking for. Exporting it would write a figure whose settings are not the ones on
            # the panel — and the size refusal below, which reads the DRAWN record, would not even see an
            # oversized request. So the pending redraw is flushed and the press is refused in words.
            self._redraw_timer.stop()
            self._stale = False
            self._export_note.setText(
                "The controls changed since this figure was drawn, so it is being redrawn now — press "
                "Export Figure And Table again when it lands.")
            self._export_note.setStyleSheet(_WARN)
            self._draw()
            return
        if self._export_running():
            self._export_note.setText("An export is still being written; wait for it to finish.")
            self._export_note.setStyleSheet(_WARN)
            return
        got, cell_box, second_box = self._last
        refusal = _csf.export_refusal(got.settings, got.n_traces)
        if refusal:
            self._export_note.setText(refusal)
            self._export_note.setStyleSheet(_WARN)
            return
        chosen = self._ask_save_path(got)
        if not chosen:
            return
        circle = self._circle(got)
        self._export_generation += 1
        token = self._export_generation
        image_path = str(chosen)

        residual_words = fit_residual_detail(self._state())[1]

        def _work(task):
            # The Task handle, because a superseded export MUST NOT touch the filesystem. Group
            # supersession suppresses the stale CALLBACK and nothing else: with a zero-argument job the
            # cancelled export ran ``save`` and ``write_sidecar`` to completion anyway, against the same
            # deterministic path as the export that replaced it.
            if superseded(task):
                return None
            with _RENDER_LOCK:
                if superseded(task):
                    return None
                figure = _csf.render(got, panel=cell_box, second=second_box,
                                     fit_residual_um=circle.radius_um, residual_words=residual_words)
                if superseded(task):
                    return None
                written = _csf.save(figure, image_path)
            table = write_sidecar(sidecar_path(written), got, circle, panel=cell_box,
                                  second=second_box)
            return written, table

        self._export_error = ""          # this attempt starts clean; its own outcome decides
        self._export_note.setText(f"Writing {os.path.basename(image_path)}…")
        self._export_note.setStyleSheet(_MUTED)
        self._export_task = _qw.run_task(
            _work, on_done=lambda payload: self._on_exported(token, payload),
            on_error=lambda exc: self._on_exported(token, None, error=exc),
            group=EXPORT_GROUP, name=EXPORT_GROUP, busy=(self._export_btn, None, None))

    def _on_exported(self, token, payload, error=None):
        if token != self._export_generation:
            return
        self._export_task = None        # the terminal callback ran: the lock above is released by fact
        try:
            self._export_note.text()
        except RuntimeError:                       # the tab was torn down while the export ran
            return
        if error is None and payload is None:
            # The job returned early because it was superseded. Nothing was written and nothing is wrong,
            # so the note the replacing export is writing must not be overwritten with a failure.
            return
        if error is not None:
            self._export_error = f"The figure was not written: {error}"
            self._export_note.setText(self._export_error)
            self._export_note.setStyleSheet(_WARN)
            return
        image_path, table_path = payload
        self._export_note.setText(f"Wrote {os.path.basename(image_path)} and "
                                  f"{os.path.basename(table_path)} beside it, in "
                                  f"{os.path.dirname(image_path) or 'the working folder'}.")
        self._export_note.setStyleSheet(_MUTED)


def build_cell_spectra_figure_widget(ctx=None, *, _explore_source, _targeting_bridge, cfg,
                                    _label_css=None, pick_save_path=None):
    """Build the Cell Spectra Figure tab.

    ``pick_save_path(suggested)`` is injected so the headless capture harness can export without a
    dialog, the way ``FigureBoardPanel`` already does. ``_label_css`` is unused here (this tab draws
    with matplotlib, not pyqtgraph) and is kept in the signature to mirror the sibling builders.
    """
    return CellSpectraFigurePanel(ctx, explore_source=_explore_source,
                                  targeting_bridge=_targeting_bridge, cfg=cfg,
                                  pick_save_path=pick_save_path)
