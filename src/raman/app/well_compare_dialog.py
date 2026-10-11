"""well_compare_dialog.py — look at several wells side by side.

The Qt half; the pooling and the comparability verdict live in the Qt-free
:mod:`raman.session.well_compare`. Only one well is ever resident in memory, so this reads the small
per-well **view records** written when a well is left — it never materialises a well, and opening six
of them costs megabytes rather than tens of gigabytes.

The design decision that matters here is that **the verdict leads**. Putting two images next to each
other implies they are comparable whether or not they are, so the banner across the top says plainly
whether these wells share an exposure — and, when they do but their illumination correction was fitted
per crop, that the between-well difference has not actually been removed. The pictures come second.

The fluorescence pictures carry three further decisions, all of which change what a reader concludes:

* **One display range across every panel.** Per-panel auto-scaling maps each well's own 2nd–98th
  percentile onto the darkest-to-brightest end of the ramp, which makes two identical wells look
  identical *and* makes a dim well look exactly like a bright one — the single comparison this view
  exists to support is the one that stretch destroys. So the range is pooled over every fluorescence
  panel shown and applied to all of them, and it is printed underneath in numbers, because a picture
  with no stated range is not a measurement. The bright field keeps its own per-panel stretch: it is
  there to show focus and cell layout, nothing is compared between one well's bright field and
  another's, and a shared stretch would only make some wells unreadably dark. What the shared range
  LICENSES follows the verdict: "a brighter panel is a brighter well" holds only when the wells share
  an exposure AND their illumination correction was fitted over that whole capture, so the printed
  caption qualifies itself — naming which of the two failed — whenever either does not
  (:data:`_RANGE_CLAIM_UNVERIFIED`, :data:`_RANGE_CLAIM_UNCORRECTED`). A shared range makes the panels
  commensurable as pixels, not as wells. Banner, caption and ratio line all read one expression,
  :meth:`WellCompareView._verdict_ok`.
* **A named channel, never a silent one.** See :data:`_DISPLAY_CHANNEL`.
* **A colour map by default, grayscale on request, and only ever a display transform.** See
  :data:`_FL_COLORMAPS`. The name the window reports is the map it was actually painted in, even
  when the requested one could not be built: see :func:`_resolve_cmap`.

A panel with no showable fluorescence says why, in the panel. A caption over an empty box reads as a
broken app, and the operator cannot tell "this well was never stained" from "this record is damaged".

**Why the columns are a QGridLayout.** The wells' thumbnails are not the same size (real records
measured 694x723, 707x710 and 711x706 pixels), and a column of independently-sized widgets therefore
started each well's bright field, caption, fluorescence and numbers at a different height — the
operator's complaint was that nothing lined up across the row. Two things fix it together, and both
are structural rather than cosmetic:

* Every element of a well sits in a **shared grid row** (:data:`_ROW_TITLE` … :data:`_ROW_SCOPE`), so
  Qt gives that row ONE height across every column. Bright fields sit on one baseline, their captions
  on the next, and the counts on the ones below, by construction rather than by luck. A well that is
  missing a picture leaves its cell to a placeholder of the same size, so a gap cannot shift the rows
  beneath it.
* Every picture is drawn into a fixed :data:`_THUMB_MAX` square box and CENTRED in it
  (:meth:`WellCompareView._image_label`). The scaling is uniform and aspect-preserving
  (``KeepAspectRatio``), so the longest edge of each thumbnail fills the box and the shorter edge is
  padded with blank space. **Nothing is stretched and nothing is cropped**: every pixel of every
  thumbnail is on screen, and a 694x723 well is drawn at the same scale-to-fit as a 711x706 one. The
  padding lives in the LABEL, not in the pixmap, so a reader (and a test) can still measure a panel's
  true aspect ratio off ``QLabel.pixmap()``.

The per-well numbers are the GATE's numbers, not a second opinion. See
:meth:`WellCompareView._number_rows`.

Built with the compare RESULT injected, so it renders headless with no files on disk.
"""
from __future__ import annotations

import numpy as np
from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("well_compare")

#: Banner palettes (bg, fg, border) — green when the wells share an exposure, amber when they do not.
#: Amber is a WARNING, not an error: comparing separately-imaged wells is legitimate exploration, it
#: just cannot carry a quantitative claim.
_OK = ("#E4F2EC", "#1F5E43", "#BFE0CB")
_WARN = ("#FBF3DD", "#6B5A1E", "#E3CE93")
_THUMB_MAX = 320
#: Column width when the comparison is numbers only, so the counts do not sprawl across the tab.
_TEXT_COL_W = 170

#: Ends of the display range, as percentiles of the POOLED fluorescence. Percentiles rather than
#: min/max so one hot pixel (or one dead one) cannot flatten every panel at once — and pooled, so the
#: ends are the same numbers for every well.
_FL_PCT = (2.0, 98.0)

#: Which plane of a multi-channel fluorescence stack a panel shows when the record does not say which
#: plane is which colour: the FIRST channel of the channels-first ``(N, H, W)`` stack — not a mean over
#: the planes, not "whichever axis lands first".
#:
#: A panel draws ONE plane, the plane of the colour its numbers are, and the numbers printed under it
#: (medians, counts, the ratio) are the record's flat ``fl`` column. A record written with per-colour
#: channels names each plane (``fl_image_cids``) and the flat column's colour (``fl_flat_cid``), and those
#: two decide the plane (:func:`raman.session.well_compare.flat_colour_picture`): its planes are the
#: LOADED colours, Blue first, while the flat column is the first colour with READOUTS, so plane 0 was a
#: different stain whenever a loaded colour had none. A record written before colours were tracked names
#: neither, and its one image is plane 0, which is where this constant still applies. Averaging the
#: planes would put a picture of one thing above a number describing another, and averaging two stains
#: is not a measurement of either.
_DISPLAY_CHANNEL = 0

#: One grid row per element of a well, shared by every column — this is what makes the columns line
#: up. Adding an element means adding a row here and shifting the ones below it, deliberately: a row
#: index invented at the call site is how one column ends up half a row out of step with its
#: neighbours. The count rows are a BLOCK (:data:`_ROW_COUNTS_FIRST` upward) because how many of them
#: a well has depends on whether a threshold is set; :data:`_ROW_SCOPE` is pinned above the largest
#: block so the illumination line is on one baseline whatever the wells above it show.
_ROW_TITLE = 0
_ROW_BF = 1
_ROW_BF_CAPTION = 2
_ROW_FL = 3
_ROW_FL_CAPTION = 4
_ROW_COUNTS_FIRST = 5
_MAX_COUNT_ROWS = 4
_ROW_SCOPE = _ROW_COUNTS_FIRST + _MAX_COUNT_ROWS

#: The fluorescence colour maps on offer, as ``(menu label, matplotlib name)``. ``None`` is grayscale.
#: **The FIRST entry is the default**, and that is the only place the default is written down: the
#: menu order, the initial selection and the map the first panels are painted in are one fact.
#:
#: The default is INFERNO, not grayscale. The operator asked to "see the FL channel colored or have
#: that option", and shipping the option switched off answers only the second half: out of the box
#: they still saw grey, which is the thing they were asking to change. Grayscale stays one click away
#: because every earlier reading of this tab was made against it, and a reader comparing this week's
#: screen with last month's needs to be able to get back to it.
#:
#: Inferno is the colour option, and the choice is not a taste call:
#:
#: * Its lightness rises **monotonically** from near-black to near-white, so a brighter pixel always
#:   reads as more signal. That is the whole claim this tab makes about its fluorescence panels, and a
#:   map that breaks it would break the claim silently rather than visibly.
#: * It starts at black, which is the honest bottom end for an emission image: no signal should not
#:   look like a colour.
#: * It stays legible under the common colour-vision deficiencies, because the information is carried
#:   by lightness first and hue only second.
#:
#: A rainbow map (jet, turbo) is REFUSED for the same reason, and refused by a test rather than by
#: this comment: its lightness is non-monotonic, so it invents bright bands in the middle of a smooth
#: gradient that a reader sees as structure in the specimen.
#:
#: Colour is a DISPLAY TRANSFORM and nothing else. It is applied after the shared ``(lo, hi)``
#: normalisation, to a copy, on the way to a QPixmap. It never touches a stored array and it never
#: enters a number: switching maps cannot move a count, a percentage, a median or the printed range.
_FL_COLORMAPS = (("Inferno", "inferno"), ("Grayscale", None))

#: How the threshold's quantity is named on screen, spelled EXACTLY as the "Measured on" menu in Gate
#: and Counts spells it, Title Case included. The two tabs print one gate, and two spellings of one
#: readout read as two readouts. Which of the two a threshold was set on is part of the method, so
#: neither tab may quietly rename it. If that menu's wording changes, this changes with it.
_QUANTITY_LABEL = {"fl": "Corrected Fluorescence", "fl_raw": "Raw Fluorescence"}

_NO_FL_TEXT = "No fluorescence recorded for this well."
_NO_BF_TEXT = "No bright field recorded for this well."

#: Why this does not offer "re-open the experiment": File ▸ Open Experiment or Session is precisely what runs
#: :func:`raman.session.view_repair.repair_experiment_views`, so an operator reading this sentence has
#: already done the thing the old wording told them to do — following it provably changes nothing.
#: Either the rebuild ran and could not fix this record (the bundle cannot redraw a thumbnail the
#: record already has, so the repair leaves the record exactly as it found it), or the damage is a
#: kind ``record_needs_repair`` does not detect (an all-NaN image passes its shape check). Both make
#: the same sentence true — which is why the first clause names no specific diagnosis. It is returned
#: for FIVE conditions and only two of them are a shape mismatch; the others (a non-numeric array, an
#: unresolvable channel axis, an all-NaN plane) leave the shape perfectly correct, so a sentence
#: asserting "not the shape of this well's bright field" was a false statement about the record in
#: three cases out of five. What DOES rewrite the record is leaving the well while it is resident
#: (``napari_explorer._write_active_view``), which is why the instruction is to open the well and come
#: back. The closing sentence matters because the repair fixes the per-cell table independently of the
#: picture: a missing thumbnail is not a reason to distrust the numbers printed under it.
_REPAIR_TEXT = ("The stored image cannot be read as this well's fluorescence. The automatic rebuild "
                "that runs on File ▸ Open Experiment or Session could not repair it. Open the well from the "
                "plate and return to the plate to write its record again from the live images. The "
                "numbers below come from the per-cell table, not from this picture.")

#: What one shared display range licenses a reader to conclude — and it depends on the VERDICT.
#: A shared range makes the panels commensurable as PIXELS; whether those pixels are commensurable as
#: WELLS is exactly what ``fl_comparability`` answers. Under the old per-panel stretch the pictures
#: made no between-well claim at all, so stating one unconditionally was a new overclaim introduced by
#: the shared range itself — printed, in the negative case, directly under a banner saying the
#: opposite.
#:
#: There are THREE cases, not two, because ``fl_comparability`` returns three states and the middle
#: one is the DEFAULT configuration: flat-field correction ships off, so two wells cut from one
#: capture come back ``comparable=True`` **with** the caveat that the between-well illumination
#: difference was never removed. Gating the confident claim on ``comparable`` alone printed
#: "A brighter panel is a brighter well" two widgets under a banner denying it — measured on the real
#: writer's output, that was the state an operator saw out of the box. The gate is now literally the
#: same call the banner colour makes, :meth:`WellCompareView._verdict_ok`, so the caption cannot
#: disagree with the banner above it.
#:
#: The two weak claims share the "not necessarily a brighter well" clause but name DIFFERENT reasons,
#: because they are different: an uncorrected capture-mate was photographed alongside its neighbour
#: and differs by illumination, while a separately-imaged well may differ by exposure or gain.
#: Printing "these wells were not imaged together" over wells that were would be a fresh false
#: statement, not a fix.
_RANGE_CLAIM_OK = "A brighter panel is a brighter well."
_RANGE_CLAIM_UNVERIFIED = (
    "A brighter panel holds brighter pixels, not necessarily a brighter well. These wells were not "
    "imaged together, so a longer exposure or a higher gain looks the same.")
_RANGE_CLAIM_UNCORRECTED = (
    "A brighter panel holds brighter pixels, not necessarily a brighter well. The between-well "
    "illumination difference named above has not been removed, so a well at the bright side of the "
    "capture reads higher than an identical well at the dim side.")
#: ONE well. There is no between-well claim to make, weak or strong, and both weak captions above name
#: a reason two wells might differ: printed over a single well, "These wells were not imaged together"
#: is a statement about a comparison that is not on the page. A single well became reachable when the
#: tab started allowing one (it used to need two), and ``fl_comparability`` reports it as
#: ``comparable=False`` with no caveat, which is the same shape as the unverified case and fell
#: straight through to it. Same standard as :data:`_RANGE_CLAIM_UNVERIFIED`: a caption that does not
#: apply is a fresh false claim, not a fallback.
_RANGE_CLAIM_SINGLE = "One well is shown, so the range makes no comparison between wells."
#: The wells' flat columns are different COLOURS (``fl_comparability``'s ``channel_caveat``): each
#: well's numbers describe a different stain, so no between-well brightness claim of any strength
#: applies, whatever the capture or the correction. Checked before the other captions, because it is
#: the more fundamental failure: a perfect exposure match does not make two stains one measurement.
_RANGE_CLAIM_CHANNELS = (
    "A brighter panel holds brighter pixels, not necessarily a brighter well. The banner names the "
    "stain each well reports, and they are not the same stain.")
#: The confident claim, narrowed to what a picture can show when the panels are more than one colour:
#: each colour has its own range, so brightness reads across panels of one colour only.
_RANGE_CLAIM_PER_COLOUR_OK = "Between panels of one colour, a brighter panel is a brighter well."
#: A well's colour was never recorded (``channel_match`` is ``"unrecorded"``): its record predates
#: colours, so whether it is the stain its neighbours report is unknown. Neither the confident caption
#: (which vouches for one stain) nor :data:`_RANGE_CLAIM_CHANNELS` (which asserts two) is true of it.
_RANGE_CLAIM_UNRECORDED_COLOUR = (
    "A brighter panel holds brighter pixels, not necessarily a brighter well. At least one well was "
    "recorded before colours were tracked, so whether these wells report the same stain cannot be told.")

#: Said once, under the columns, rather than repeated in all twenty-four of them.
_NO_THRESHOLD_TEXT = ("No gate threshold is set, so no cell here is counted positive or negative. "
                      "Set one in the Gate and Counts tab.")
_NO_THRESHOLD_CELL = "No threshold set."
_NO_READING_CELL = "No cell in this well has a reading."
#: What each count row means, keyed by the row's own label. These rows are the Gate and Counts
#: table's columns seen down a column instead of across a row, so the wording matches that table's
#: tooltips — but it is written out here rather than imported from it. The two tabs must agree on the
#: NUMBERS, and they do, because both come from one call to ``gate_wells``; sharing a prose dict as
#: well would couple this view to a private table's column NAMES, which are a layout decision and
#: move when a column is renamed or split. ``test_the_two_tabs_print_the_same_counts_for_a_well`` is
#: what actually holds the two together, and it checks the thing that matters.
_ROW_HELP = {
    "Cells": "Every cell segmented in this well, omitted ones included. This is the starting "
             "population, and it is the same number the Gate and Counts table calls Cells.",
    "Measured": "Cells that were not omitted and that carry a fluorescence reading. This is the "
                "denominator of both percentages below.",
    "Positive": "Measured cells strictly above the threshold. A cell exactly on it is not above it. "
                "The percentage is of Measured, not of Cells.",
    "Negative": "Measured cells at or below the threshold. The percentage is of Measured, so the "
                "two percentages add to 100 over the cells that carry a reading.",
    "No reading": "Not one cell in this well carries a fluorescence value, so there is nothing to "
                  "count either side of the threshold. The cells are still there.",
    "No threshold": "Counting positive cells needs a threshold and none has been applied yet. The "
                    "Gate and Counts tab is where it is set.",
    "Fallback": "Cells that carry a fluorescence reading in this well's record. The gate's counts "
                "were not supplied to this view, so only this one is shown.",
}

#: 256-entry ``(R, G, B)`` lookup tables, built once per map name. Keyed by NAME rather than by the
#: colormap object: an ``id()``-keyed cache on a replaceable object is a stale-hit waiting to happen.
_LUT_CACHE: dict[str, np.ndarray] = {}


def _lut(name):
    """A ``(256, 3)`` uint8 lookup table for one matplotlib colormap, or ``None`` for grayscale.

    ``None`` in, ``None`` out, so "grayscale" needs no special case at the call site. A map that
    cannot be built falls back to grayscale WITH a warning rather than to an arbitrary colour: the
    fallback changes no number, and a picture that quietly renders in the wrong map is worse than one
    that renders in the plain one and says so.
    """
    if name is None:
        return None
    cached = _LUT_CACHE.get(name)
    if cached is not None:
        return cached
    try:
        import matplotlib
        rgba = np.asarray(matplotlib.colormaps[name](np.linspace(0.0, 1.0, 256)))
    except Exception:
        _logger.warning("colour map %r is unavailable; drawing fluorescence in grayscale", name,
                        exc_info=True)
        return None
    lut = np.ascontiguousarray((rgba[:, :3] * 255.0).round().astype(np.uint8))
    _LUT_CACHE[name] = lut
    return lut


def _resolve_cmap(name):
    """The map that will ACTUALLY be painted for a requested one: ``name``, or ``None`` for grayscale.

    :func:`_lut` already falls back to grayscale when a table cannot be built, and it says so in the
    log. What it could not do is correct the name the window REPORTS: ``fluorescence_colormap()`` and
    the menu both went on naming a map the panels were not drawn in, so the one surface whose job is
    to stop pictures implying more than they show was misdescribing its own pictures. Everything that
    stores the chosen map goes through here, so the name and the pixels cannot part.

    A resolved name is safe to hand to :func:`_lut` again: a table that built once is cached, so the
    second call cannot come back empty and leave a panel drawn in a map nobody reported.
    """
    return None if name is not None and _lut(name) is None else name


def _percentile_range(values, pct=_FL_PCT):
    """``(lo, hi)`` over the finite entries of ``values``, or ``None`` if there are none.

    ``hi`` is nudged above ``lo`` for a flat image (a blank or saturated field), which otherwise
    divides by zero on the way to a display ramp.
    """
    a = np.asarray(values).ravel()          # dtype left alone: widening a pooled plate of thumbnails
    finite = a[np.isfinite(a)]              # to float64 would double ~50 MB for two display numbers
    if finite.size == 0:
        return None
    lo, hi = float(np.percentile(finite, pct[0])), float(np.percentile(finite, pct[1]))
    if hi <= lo:
        hi = lo + 1.0
    return lo, hi


def _fl_plane(arr, bf=None, channel=_DISPLAY_CHANNEL):
    """``(plane, problem)`` — the 2-D fluorescence image a panel should draw, and why there is none.

    Exactly one of the two is set. ``bf`` is this well's bright-field thumbnail when there is one; it
    resolves the channel axis the same way :func:`raman.imaging.fl_channels.as_channel_stack` does (the
    axis whose length is not a bright-field spatial dim), and it is what an aspect check can be made
    against. Without it the array is read as channels-first, which is the layout everything upstream
    of the record writes. ``channel`` is the plane to draw; see :func:`_record_fl_plane` for which.
    """
    if arr is None:
        return None, _NO_FL_TEXT
    a = np.asarray(arr)
    if a.dtype.kind not in "fiub" or a.size == 0 or a.ndim not in (2, 3):
        return None, _REPAIR_TEXT
    if a.ndim == 3:
        try:
            a = _channel_of(a, bf, channel)
        except (ValueError, IndexError, TypeError):
            return None, _REPAIR_TEXT
    if a.ndim != 2 or min(a.shape) < 2:
        return None, _REPAIR_TEXT
    if not np.isfinite(a).any():
        return None, _REPAIR_TEXT
    if bf is not None and not _frame_agrees(a.shape, np.asarray(bf).shape[:2]):
        return None, _REPAIR_TEXT
    return a, ""


def _channel_of(stack, bf, channel=_DISPLAY_CHANNEL):
    """Plane ``channel`` out of a 3-D fluorescence array.

    With a bright field to measure against, the channel axis is resolved by
    :func:`raman.imaging.fl_channels.as_channel_stack` — the axis whose length is not a bright-field
    spatial dim — so this reader and the record writer decide layout by the ONE rule, rather than by
    two copies of it that can drift. Without one, the record's contract is taken at its word: an
    ``fl_image`` is channels-first ``(C, h, w)``, always, precisely so a consumer never has to guess.
    """
    if bf is None:
        return np.asarray(stack)[int(channel)]
    from raman.imaging.fl_channels import as_channel_stack
    return np.asarray(as_channel_stack(stack, np.asarray(bf).shape[:2]))[int(channel)]


def _record_fl_plane(imgs):
    """``(plane, problem, colour, label)`` for one well's fluorescence panel.

    ``imgs`` is a well's entry in :class:`WellCompareView`'s ``images``: its ``bf`` and ``fl`` (or
    ``fl_image``), plus the record's colour keys when the caller passes them
    (:data:`raman.session.well_view.PICTURE_KEYS`). The plane is the one whose colour is the colour of
    the numbers printed under it (:func:`raman.session.well_compare.flat_colour_picture`); when that
    colour has no picture, ``plane`` is ``None`` and ``problem`` says so rather than another colour's
    plane being drawn. ``colour`` is the key the display range is pooled by, and ``label`` names it.
    The figure board reads its panels through this too, so the two surfaces cannot pick differently.
    """
    from raman.session.well_compare import flat_colour_picture
    arr = imgs.get("fl")
    if arr is None:
        arr = imgs.get("fl_image")       # the view record's own key, passed straight through
    if arr is None:
        return None, _NO_FL_TEXT, None, ""
    choice = flat_colour_picture(dict(imgs, fl_image=arr))
    if choice["index"] is None:
        return None, choice["note"], None, choice["label"]
    plane, problem = _fl_plane(arr, imgs.get("bf"), choice["index"])
    return plane, problem, choice["colour"], choice["label"]


def _frame_agrees(shape, bf_shape):
    """Is this fluorescence plane in the bright field's frame — the same ``(h, w)``, exactly?

    EXACT, deliberately, and this is the one rule rather than a second opinion. The record writer
    guarantees it (``well_view._fl_plane_thumbnail`` decimates each colour's plane with the bright
    field's own stride and leaves out a colour that does not land), and
    :func:`raman.session.view_repair._fl_image_is_malformed` — the check that decides whether a record
    gets rebuilt on File ▸ Open Experiment or Session — tests ``fl_shape[1:] != bf_shape[:2]``, exact equality.

    This used to allow ±15% of aspect drift, which is a THIRD contract for one property: it would
    render, without comment, a thumbnail the repair calls broken and will silently rewrite underneath
    it, and it would pass a plane off by tens of pixels in one axis as this well's picture. A display
    disagreeing with the repair about what is damaged is how "the picture is fine" and "the picture
    needs rebuilding" end up both true at once. Where the two rules must differ, change them together.
    """
    return tuple(int(n) for n in shape[:2]) == tuple(int(n) for n in bf_shape[:2])


def _pixmap(arr, max_edge=_THUMB_MAX, levels=None, lut=None):
    """A 2-D ndarray → QPixmap, scaled to fit ``max_edge`` with its ASPECT RATIO KEPT.

    ``levels`` is the ``(lo, hi)`` mapped onto the ends of the ramp. Pass it for anything being
    COMPARED across panels — the fluorescence — so the same intensity is the same shade everywhere.
    Omitting it stretches the image on its own 2nd–98th percentiles, which is right only for the
    bright field, where each well is looked at on its own and no number is read off the pixels.

    ``lut`` is a ``(256, 3)`` uint8 table from :func:`_lut`, or ``None`` for grayscale. It is applied
    to the ALREADY-NORMALISED bytes, so the colour map cannot change which pixels are light and which
    are dark; it only changes what light and dark look like. Nothing here writes to ``arr``.

    The result is never larger than ``max_edge`` in either axis and is never cropped: the longest edge
    lands on ``max_edge`` and the shorter one comes out proportionally shorter. Padding a panel out to
    a square is the LABEL's job (:meth:`WellCompareView._image_label`), so the pixmap keeps the true
    aspect ratio of the thumbnail it was drawn from.
    """
    from qtpy.QtGui import QImage, QPixmap
    a = np.asarray(arr, dtype=np.float32)
    if a.size == 0:
        return QPixmap()
    if levels is None:
        levels = _percentile_range(a) or (0.0, 1.0)
    lo, hi = float(levels[0]), float(levels[1])
    if hi <= lo:
        hi = lo + 1.0
    norm = np.clip((a - lo) / (hi - lo), 0.0, 1.0)
    # A NaN survives clip as NaN and casts to an arbitrary byte; unrecorded pixels read as black.
    norm = np.nan_to_num(norm, nan=0.0, posinf=1.0, neginf=0.0)
    buf = np.ascontiguousarray((norm * 255).astype(np.uint8))
    # REFUSE anything but 2-D rather than drawing it. QImage is told the buffer is h*w grayscale
    # bytes; hand it an (h, w, 3) and it does not complain — it renders the first third of the
    # interleaved RGB as the picture, so a wrong image reaches the screen with no error anywhere.
    # A blank pixmap surfaces as the panel's "cannot be shown" message, which is the honest outcome.
    # Checked BEFORE the colour map, so a bad buffer can never be laundered into a valid RGB one.
    if buf.ndim != 2:
        _logger.warning("refusing to draw a %d-D thumbnail %s as an image", buf.ndim, buf.shape)
        return QPixmap()
    h, w = buf.shape
    if lut is None:
        img = QImage(buf.data, w, h, w, QImage.Format.Format_Grayscale8).copy()
    else:
        rgb = np.ascontiguousarray(np.asarray(lut)[buf])       # (h, w, 3) uint8; a fresh array
        img = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(img).scaled(max_edge, max_edge, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation)


class WellCompareView(QWidget):
    """Side-by-side wells with the comparability verdict on top.

    A plain widget rather than a dialog, so the comparison can sit in a TAB beside Parameters and
    Gate and Counts — which is where it belongs: comparing wells is a thing the operator returns to
    while working, not a one-shot answer to dismiss.

    There is deliberately NO dialog wrapper any more. One existed as "a thin shell for callers that
    want it in a window", had no callers once the tab landed, and was a live re-entry point for the
    modal that the tab replaced: the operator's complaint was a window popping over the plate, and
    keeping a ready-made one around invites the next caller to use it. It is deleted rather than
    deprecated — a class nothing constructs is not tested by anything either, so it would rot.

    ``result_dict`` is :func:`raman.session.well_compare.compare_wells` output. ``images`` maps a
    well id to ``{"bf": array, "fl": array|None}`` (``"fl_image"``, the view record's own key, is
    accepted too); omit it and only the numbers are shown.

    ``counts`` is the cross-well gate, in the shape
    ``{"threshold": float|None, "quantity": str, "wells": {well_id: gate_wells row}}``. The rows are
    :func:`raman.session.well_gate.gate_wells` output verbatim, so this view runs no gating arithmetic
    of its own and cannot drift from the Gate and Counts tab. ``threshold=None`` means no threshold has
    been applied yet, and the counts that depend on one are then neither shown nor supplied.
    """

    def __init__(self, result_dict, *, images=None, counts=None, parent=None):
        super().__init__(parent)
        self._result = result_dict or {}
        self._images = images or {}
        counts = counts or {}
        self._count_rows = dict(counts.get("wells") or {})
        #: ``None`` until Gate and Counts has applied one. Not 0.0: zero is a real threshold.
        self._threshold = counts.get("threshold")
        self._quantity = str(counts.get("quantity") or "fl")
        self._fl_planes = {}      # well id -> the 2-D plane drawn in its fluorescence panel
        self._fl_notes = {}       # well id -> why that panel has no picture
        self._fl_colours = {}     # well id -> the colour key that plane is ranged with
        self._fl_labels_text = {}  # well id -> the colour (and stain) that panel draws, for its caption
        self._fl_ranges = {}      # well id -> the (lo, hi) that panel was actually drawn with
        self._fl_range_by_colour = {}  # colour key -> the range pooled over that colour's panels only
        self._fl_range = None     # the one range, when every panel shown is one colour; else None
        self._fl_labels = {}      # well id -> the QLabel its fluorescence is drawn into
        self._show_images = False  # do ANY of these wells have pictures? then every column gets rows
        self._cmap_name = _FL_COLORMAPS[0][1]
        self._cmap_combo = None
        self._grid = None
        self._build()

    def _build(self):
        outer = QVBoxLayout(self)
        self._banner = QLabel()
        self._banner.setWordWrap(True)
        outer.addWidget(self._banner)
        self._apply_banner()

        wells = list(self._result.get("wells", []))
        # One picture anywhere means every column gets picture rows, placeholder or not. Per-well
        # ("draw rows only for the wells that have images") is what made the row ragged: a well with
        # no bright field pulled its own captions and counts up by a whole panel.
        self._show_images = any(self._images.get(w.get("well_id")) for w in wells)

        # Both passes happen before a single panel is drawn: the range one panel uses depends on every
        # other panel's pixels, so nothing can be rendered until all of them have been read.
        self._resolve_fl_planes()
        self._fl_range_by_colour = self._pooled_fl_ranges()
        self._fl_range = (next(iter(self._fl_range_by_colour.values()))
                          if len(self._fl_range_by_colour) == 1 else None)

        # Settled BEFORE a panel is painted and before the menu exists, so the name this window
        # reports, the item the menu shows and the map the pictures are drawn in are one decision
        # taken once. A default that cannot be built lands on grayscale here, under its own name.
        self._cmap_name = _resolve_cmap(self._cmap_name)
        outer.addLayout(self._build_colormap_row())

        row = QWidget()
        self._grid = QGridLayout(row)
        self._grid.setHorizontalSpacing(14)
        self._grid.setVerticalSpacing(4)
        width = _THUMB_MAX if self._show_images else _TEXT_COL_W
        for col, well in enumerate(wells):
            self._fill_column(col, well)
            self._grid.setColumnMinimumWidth(col, width)
            self._grid.setColumnStretch(col, 0)
        self._grid.setColumnStretch(len(wells), 1)     # the slack goes to the right of the last well
        self._grid.setRowStretch(_ROW_SCOPE + 1, 1)

        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(row)
        outer.addWidget(area, 1)

        self._gate_lbl = QLabel(self._gate_text())
        self._gate_lbl.setWordWrap(True)
        self._gate_lbl.setStyleSheet("color:#3C3C42; font-size:11px;")
        outer.addWidget(self._gate_lbl)

        self._range_lbl = QLabel(self._range_text())
        self._range_lbl.setWordWrap(True)
        self._range_lbl.setStyleSheet("color:#3C3C42; font-size:11px;")
        outer.addWidget(self._range_lbl)

        self._ratio_lbl = QLabel(self._ratio_text())
        self._ratio_lbl.setWordWrap(True)
        self._ratio_lbl.setStyleSheet("font-size:13px; font-weight:600;")
        outer.addWidget(self._ratio_lbl)

        missing = self._result.get("unreadable") or []
        if missing:
            noun, pronoun = ("record", "It is") if len(missing) == 1 else ("records", "They are")
            warn = QLabel(f"{len(missing)} well {noun} could not be read. {pronoun} not shown.")
            warn.setStyleSheet("color:#9A3B2E;")
            warn.setWordWrap(True)
            outer.addWidget(warn)

    # --- the verdict, first ---------------------------------------------------
    def _verdict_ok(self):
        """Is a between-well QUANTITATIVE claim licensed? The single expression this window reads.

        A function rather than three copies of ``comparable and not caveat``, because the defect it
        replaces was exactly that drift: the banner used both terms while the caption under the
        pictures used ``comparable`` alone, so in the DEFAULT configuration — flat-field correction
        ships off, which yields ``comparable=True`` **with** a caveat — the banner went amber and said
        the between-well illumination difference had not been removed while two widgets below the
        caption asserted "A brighter panel is a brighter well". Everything that weakens its wording on
        the verdict must call this, so a fourth surface cannot re-open the same gap.
        """
        from raman.session.well_compare import comparable_by_construction
        verdict = self._result.get("comparability") or {}
        return comparable_by_construction(verdict) and not verdict.get("caveat")

    def _verdict_claim(self):
        """Which range caption this verdict licenses — see :data:`_RANGE_CLAIM_OK`.

        The single-well case is answered FIRST and from the well count, not from the verdict: one
        well comes back ``comparable=False`` with no caveat, which is indistinguishable from two
        separately-imaged wells, and the caption for those names a difference between wells that are
        not both on the page.
        """
        if len(self._result.get("wells") or []) < 2:
            return _RANGE_CLAIM_SINGLE
        if (self._result.get("comparability") or {}).get("channel_caveat"):
            return (_RANGE_CLAIM_UNRECORDED_COLOUR if self._colour_unrecorded()
                    else _RANGE_CLAIM_CHANNELS)
        if self._verdict_ok():
            return _RANGE_CLAIM_OK
        comparable = bool((self._result.get("comparability") or {}).get("comparable"))
        return _RANGE_CLAIM_UNCORRECTED if comparable else _RANGE_CLAIM_UNVERIFIED

    def _colour_unrecorded(self):
        """Is the channel caveat about a colour that was never RECORDED, rather than two that differ?

        Read off ``channel_match``. A verdict built without that key (an older caller) keeps the
        different-stains wording it was written for."""
        from raman.session.well_compare import CHANNELS_UNRECORDED
        return (self._result.get("comparability") or {}).get("channel_match") == CHANNELS_UNRECORDED

    def _apply_banner(self):
        verdict = self._result.get("comparability") or {}
        text = verdict.get("reason", "")
        # The channel caveat normally arrives already folded into ``caveat``; appended only when it is
        # not, so a verdict built elsewhere cannot drop it and a joined one does not print it twice.
        for extra in (verdict.get("caveat"), verdict.get("channel_caveat")):
            if extra and extra not in text:
                text = f"{text}  {extra}"
        bg, fg, bd = _OK if self._verdict_ok() else _WARN
        self._banner.setText(text)
        self._banner.setStyleSheet(
            f"background:{bg}; color:{fg}; border:1px solid {bd}; border-radius:4px;"
            f" padding:8px 10px; font-size:12px;")

    def banner_text(self):
        """The verdict as shown — a read-only surface for tests and diagnostics."""
        return self._banner.text()

    def _ratio_text(self):
        """The headline number WITH BOTH OF ITS OPERANDS, qualified by the verdict the banner uses.

        The two medians are printed because the ratio is a division and a reader has to be able to do
        it. This line used to sit above a per-well "Median fluorescence" row; that row was replaced by
        the gate's counts, and the ratio was left stating a relation between two numbers that were
        nowhere on the page. A number nobody can check is decoration.

        Reprinting the operands is the fix rather than restating the ratio over what IS on screen,
        and the reason is that the counts are a different measurement: percent positive is a fraction
        either side of a threshold that may not even be set, while this is the centre of the whole
        distribution, and swapping one for the other under the same sentence would silently change
        the claim. The A1-vs-A3 finding this view was built for is a median-fluorescence ratio, so the
        number stays and its inputs come back.

        Both operands are read from the SAME ``well_summary`` dicts the ratio was divided from, so the
        printed division cannot drift from the printed answer (the shown figures are rounded to one
        decimal, so a reader's check is a check, not a proof). No ratio is printed at all unless both
        are there: a ratio whose inputs cannot be shown is the defect, not a lesser version of it.

        The quantity is NAMED. The gate line above may say a threshold was measured on Raw
        Fluorescence, while this median is always the record's corrected column, and an unlabelled
        "median fluorescence" directly under that line invites the reader to join the two.

        The qualifier is gated exactly as the range caption is: the ratio is computed from the
        per-cell readouts, so an uncorrected capture-mate confounds it just as surely as an unverified
        exposure does. A per-crop illumination correction leaves the between-well ratio *identical* to
        no correction at all (measured), so gating on ``comparable`` alone printed a bare ratio under
        an amber banner. The two reasons are named separately because they are different failures.
        """
        ratio = self._result.get("ratio")
        wells = self._result.get("wells") or []
        if ratio is None or len(wells) != 2:
            return ""
        first, second = wells[0], wells[1]
        low, high = first.get("fl_median"), second.get("fl_median")
        if low is None or high is None:
            return ""
        # Named with the gate menu's own spelling, verbatim, so the two tabs cannot drift apart on
        # what this readout is called. Lower-casing it here would be a third spelling.
        line = (f"Median {_QUANTITY_LABEL['fl']}: {first['well_id']} {float(low):,.1f} and "
                f"{second['well_id']} {float(high):,.1f}. "
                f"{second['well_id']} / {first['well_id']} = {ratio:.2f}×")
        if self._verdict_ok():
            return line
        verdict = self._result.get("comparability") or {}
        if verdict.get("channel_caveat"):
            if self._colour_unrecorded():
                return line + ("  Descriptive only. Whether these medians are the same stain cannot "
                               "be told from the records.")
            return line + "  Descriptive only. These medians are not the same stain."
        comparable = bool(verdict.get("comparable"))
        return line + ("  Descriptive only. The between-well illumination difference has not been "
                       "removed." if comparable else
                       "  Descriptive only. These wells were not imaged together.")

    def ratio_text(self):
        return self._ratio_lbl.text()

    # --- the shared fluorescence range ---------------------------------------
    def _resolve_fl_planes(self):
        """Decide, for every well, what its fluorescence panel will show — or what it will say."""
        from raman.session.well_compare import UNRECORDED_COLOUR
        for well in self._result.get("wells", []):
            wid = well.get("well_id")
            imgs = self._images.get(wid) or {}
            if not imgs:
                # No pictures for this well. It still gets picture ROWS when its neighbours have
                # them, so it needs the sentence that goes in the empty box.
                if self._show_images:
                    self._fl_notes[wid] = _NO_FL_TEXT
                continue
            plane, note, colour, label = _record_fl_plane(imgs)
            if plane is not None and label and colour != UNRECORDED_COLOUR:
                self._fl_labels_text[wid] = label
            if plane is None:
                self._fl_notes[wid] = note
            else:
                self._fl_planes[wid] = plane
                self._fl_colours[wid] = colour

    def _pooled_fl_ranges(self):
        """``{colour: (lo, hi)}``, each pooled over the pixels of every panel shown IN THAT COLOUR.

        Pooled rather than per-panel because the comparison is between panels: with each panel on its
        own percentiles, two wells differing tenfold render identically and two identical wells render
        differently, and the reader has no way to tell from the picture which happened.

        Per colour and never across colours: two colours are two stains on two detectors, in their own
        units, and one range stretched over both darkens one stain's panels by the other's brightness,
        which reads as a difference between wells. A colour whose picture was never recorded is its own
        key (:data:`raman.session.well_compare.UNRECORDED_COLOUR`).

        Pooled over PIXELS, so a well cropped larger contributes proportionally more of them. That is
        the right bias for a display range — the ends should sit where most of the light actually is —
        but it is a reason this range is a rendering decision and not a statistic; every number in
        this window still comes from the per-cell table.
        """
        groups = {}
        for wid, plane in self._fl_planes.items():
            groups.setdefault(self._fl_colours.get(wid), []).append(plane)
        out = {}
        for colour, planes in groups.items():
            pooled = np.concatenate([np.asarray(p, dtype=np.float32).ravel() for p in planes])
            rng = _percentile_range(pooled)
            if rng is not None:
                out[colour] = rng
        return out

    def _levels_for(self, well_id):
        """The ``(lo, hi)`` one well's panel is drawn at: its own colour's pooled range."""
        return self._fl_range_by_colour.get(self._fl_colours.get(well_id))

    def display_range(self):
        """The shared fluorescence display range as ``(lo, hi)``, or ``None`` if nothing is shown or the
        panels shown are more than one colour (each colour then has its own; see :meth:`fl_range`)."""
        return self._fl_range

    def fl_range(self, well_id):
        """The range one well's fluorescence panel was rendered with — ``None`` if it has no picture.

        Every well of one colour that has one must return the SAME tuple; that is the property the
        shared range is for, and reading it per panel is how a test can tell a shared range from a
        coincidence. Wells of different colours return different ones, by design.
        """
        return self._fl_ranges.get(well_id)

    def fl_note(self, well_id):
        """Why a well has no fluorescence picture, or ``""`` when it has one."""
        return self._fl_notes.get(well_id, "")

    def _range_text(self):
        """What the shared ramp means, in numbers — and what it does NOT include.

        The thumbnails are the recorded pixels: the illumination correction is applied to the per-cell
        READOUTS (``compute_readouts_dual``), never to the image, so a corrected count can sit beside
        an uncorrected picture. Saying so here is the difference between a picture that illustrates the
        numbers and one a reader mistakes FOR them.

        The claim sentence FOLLOWS THE VERDICT — see :data:`_RANGE_CLAIM_OK` /
        :data:`_RANGE_CLAIM_UNVERIFIED` / :data:`_RANGE_CLAIM_UNCORRECTED`, and
        :meth:`_verdict_claim` for the gate. A caption that says "A brighter panel is a brighter well"
        under a banner that says otherwise contradicts the banner, in the one window whose stated
        purpose is to stop side-by-side pictures implying comparability they do not have.

        It names no display colour ("black" to "white") because the map is the operator's choice; the
        ends of the range are the same numbers whichever one is picked. It does name the STAIN colour
        each range was pooled over, and when the panels are more than one it gives each its own range
        and says a panel is only comparable by eye with panels of its own colour.
        """
        from raman.session.well_compare import colour_name
        if not self._fl_range_by_colour:
            return ""
        tail = (" The pixels are as recorded. Only the per-cell numbers carry the illumination "
                "correction named under each well.")
        if self._fl_range is not None:
            lo, hi = self._fl_range
            n = len(self._fl_planes)
            wells = "well" if n == 1 else "wells"
            colour = colour_name(next(iter(self._fl_range_by_colour)))
            return (f"Shared fluorescence range: {lo:,.1f} to {hi:,.1f} on {colour}. "
                    f"Pooled {_FL_PCT[0]:g} to {_FL_PCT[1]:g} percentile over {n} {wells}. "
                    f"{self._verdict_claim()}{tail}")
        parts = []
        for colour, (lo, hi) in self._fl_range_by_colour.items():
            wells = ", ".join(w for w, c in self._fl_colours.items() if c == colour)
            parts.append(f"{colour_name(colour)} {lo:,.1f} to {hi:,.1f} ({wells})")
        claim = _RANGE_CLAIM_PER_COLOUR_OK if self._verdict_ok() else self._verdict_claim()
        return (f"Fluorescence ranges, one per colour because two stains are not one scale: "
                f"{'; '.join(parts)}. Pooled {_FL_PCT[0]:g} to {_FL_PCT[1]:g} percentile within each "
                f"colour, so compare panels by eye only within one colour. {claim}{tail}")

    def range_text(self):
        return self._range_lbl.text()

    # --- the gate's numbers ---------------------------------------------------
    def _gate_text(self):
        """The threshold these columns were counted at, said once for the whole row.

        Named here rather than in every column because it is one number for the whole comparison, and
        because a percentage whose denominator is not stated is the defect this line exists to close.

        "Measured on" is the Gate and Counts control's own label, and the readout is spelled the way
        that control spells it (:data:`_QUANTITY_LABEL`). One gate, two surfaces: an operator who set
        the threshold over there should recognise this sentence as the same choice, not read it as a
        second setting they have not seen before.
        """
        if not self._count_rows:
            return ""
        if self._threshold is None:
            return _NO_THRESHOLD_TEXT
        quantity = _QUANTITY_LABEL.get(self._quantity, self._quantity)
        return (f"Gate: above {self._threshold:,.1f}, measured on {quantity}. This is the threshold "
                f"set in Gate and Counts. Percentages are of Measured, the cells that are not "
                f"omitted and carry a reading.")

    def gate_text(self):
        return self._gate_lbl.text()

    def _number_rows(self, well_id, well):
        """``[(text, tooltip)]`` for one column's counts, straight off the cross-well gate.

        Every count here is a field of :func:`raman.session.well_gate.gate_wells`' own per-well row.
        This view does no gating arithmetic: it does not decide what "positive" means, what the
        denominator is, or which cells are omitted. A second implementation of any of those would
        eventually disagree with the Gate and Counts tab, and a number here that contradicts that tab
        is worse than no number at all.

        ``n_cells`` is every segmented cell, omitted ones included, which is what that tab's "Cells"
        column counts. ``n_measured`` is the denominator: not omitted AND carrying a finite reading.
        Both percentages divide by it and both say so in their own text, because a bare "40%" invites
        the reader to supply whichever denominator they had in mind.

        With no gate supplied at all (the numbers-only construction used by tests and diagnostics)
        only the reading count is shown, and it is labelled "Measured" because that is exactly what
        the gate calls the same population.
        """
        row = self._count_rows.get(well_id)
        if row is None:
            return [(f"Measured: {int(well.get('fl_n') or 0):,}", _ROW_HELP["Fallback"])]
        rows = [(f"Cells: {int(row['n_cells']):,}", _ROW_HELP["Cells"]),
                (f"Measured: {int(row['n_measured']):,}", _ROW_HELP["Measured"])]
        if self._threshold is None:
            rows.append((_NO_THRESHOLD_CELL, _ROW_HELP["No threshold"]))
            return rows
        if not int(row["n_measured"]):
            rows.append((_NO_READING_CELL, _ROW_HELP["No reading"]))
            return rows
        rows.append((f"Positive: {int(row['n_positive']):,} "
                     f"({float(row['pct_positive']):.2f}% of Measured)", _ROW_HELP["Positive"]))
        rows.append((f"Negative: {int(row['n_negative']):,} "
                     f"({float(row['pct_negative']):.2f}% of Measured)", _ROW_HELP["Negative"]))
        return rows

    # --- the colour map -------------------------------------------------------
    def _build_colormap_row(self):
        """The map selector, offered only when there is a fluorescence panel to apply it to."""
        bar = QHBoxLayout()
        if not self._fl_planes:
            return bar
        label = QLabel("Fluorescence Color:")
        label.setStyleSheet("font-size:11px;")
        bar.addWidget(label)
        self._cmap_combo = QComboBox()
        for text, name in _FL_COLORMAPS:
            self._cmap_combo.addItem(text, name)
        # A claim about PIXELS, which is all a palette can support. The old wording said a brighter
        # panel always means more signal, which is a claim about WELLS: it is true only when the
        # wells share an exposure AND their illumination correction was fitted over the whole
        # capture, and every other quantitative sentence in this file is gated on exactly that
        # (:meth:`_verdict_ok`). A tooltip cannot be read against the banner the way the caption
        # under the columns can, so it makes the weaker statement that needs no gate at all, and the
        # gated between-well version stays where the reader can see the verdict beside it.
        self._cmap_combo.setToolTip(
            "How the shared fluorescence range is drawn. Both maps get lighter as the value gets "
            "higher, so a brighter pixel holds a higher recorded value. Color is a display choice. "
            "It changes no number on this page.")
        self._cmap_combo.wheelEvent = lambda e: e.ignore()
        # Selected BEFORE the signal is connected, so showing the menu the resolved map cannot
        # trigger a redraw of panels that have not been built yet.
        index = self._cmap_combo.findData(self._cmap_name)
        if index >= 0:
            self._cmap_combo.setCurrentIndex(index)
        self._cmap_combo.currentIndexChanged.connect(lambda *_a: self._on_colormap_changed())
        bar.addWidget(self._cmap_combo)
        bar.addStretch(1)
        return bar

    def _on_colormap_changed(self):
        """Redraw every fluorescence panel in the newly chosen map, and nothing else.

        The shared ``(lo, hi)`` is reused verbatim, so the normalisation is byte-identical and only
        the palette changes; the planes themselves are handed to :func:`_pixmap` untouched. Nothing
        recomputes, so no number on the page can move.

        A map that cannot be built moves the MENU to grayscale rather than leaving it naming a map
        the panels are not painted in. That re-enters here with a name that resolves to itself, which
        is the branch that does the drawing.
        """
        requested = self._cmap_combo.currentData()
        drawn = _resolve_cmap(requested)
        index = self._cmap_combo.findData(drawn)
        if drawn != requested and index >= 0:
            self._cmap_combo.setCurrentIndex(index)
            return
        self._cmap_name = drawn
        lut = _lut(drawn)
        for well_id, label in self._fl_labels.items():
            plane = self._fl_planes.get(well_id)
            if plane is None:
                continue
            label.setPixmap(_pixmap(plane, levels=self._levels_for(well_id), lut=lut))

    def fluorescence_colormap(self):
        """The matplotlib map name the fluorescence panels are DRAWN IN; ``None`` is grayscale.

        What was drawn, not what was asked for: a request whose table could not be built comes back
        as ``None``, because grayscale is what is on the screen. See :func:`_resolve_cmap`.
        """
        return self._cmap_name

    def set_fluorescence_colormap(self, label):
        """Pick a map by its menu label ("Inferno", "Grayscale"). ``False`` if there is no such map.

        ``True`` says the label was found and chosen, not that it could be drawn. Ask
        :meth:`fluorescence_colormap` what the panels came out in.
        """
        if self._cmap_combo is None:
            return False
        index = self._cmap_combo.findText(label)
        if index < 0:
            return False
        self._cmap_combo.setCurrentIndex(index)
        return True

    # --- one well -------------------------------------------------------------
    def _fill_column(self, col, well):
        """Lay one well down the shared grid rows. Every ``addWidget`` here names a row CONSTANT."""
        top_left = Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        well_id = well["well_id"]
        title = QLabel(well_id)
        title.setStyleSheet("font-size:15px; font-weight:600;")
        self._grid.addWidget(title, _ROW_TITLE, col, top_left)

        if self._show_images:
            bf = (self._images.get(well_id) or {}).get("bf")
            if bf is None:
                self._grid.addWidget(self._placeholder(_NO_BF_TEXT), _ROW_BF, col, top_left)
            else:
                # No levels: the bright field is read on its own, so it keeps its own stretch.
                self._grid.addWidget(self._image_label(_pixmap(bf), "Bright field", well_id),
                                     _ROW_BF, col, top_left)
            self._grid.addWidget(self._caption("Bright field"), _ROW_BF_CAPTION, col, top_left)
            self._grid.addWidget(self._fl_widget(well_id), _ROW_FL, col, top_left)
            # Names the colour drawn when the record names it, so a reader can see which stain the
            # picture is without cross-referencing the banner.
            colour = self._fl_labels_text.get(well_id)
            self._grid.addWidget(self._caption(f"Fluorescence: {colour}" if colour else "Fluorescence"),
                                 _ROW_FL_CAPTION, col, top_left)

        for offset, (text, tip) in enumerate(self._number_rows(well_id, well)):
            line = self._text_line(text)
            line.setToolTip(tip)
            self._grid.addWidget(line, _ROW_COUNTS_FIRST + offset, col, top_left)

        scope = well.get("flatfield_scope") or "none"
        note = self._text_line(f"Illumination correction: {scope}")
        note.setStyleSheet("color:#6E6E74; font-size:11px;")
        self._grid.addWidget(note, _ROW_SCOPE, col, top_left)

    def _column_width(self):
        """One width for every column, so a long count line cannot widen its own well."""
        return _THUMB_MAX if self._show_images else _TEXT_COL_W

    def _text_line(self, text):
        """A wrapping line pinned to the column width.

        FIXED width, not merely capped. A count line is short, but the illumination-correction note
        carries a scope name from the record, and a label free to size itself would widen its own
        column past :meth:`_column_width` — which is the one thing the grid's equal columns cannot
        absorb, because a wider column moves every picture in it sideways relative to its neighbours.
        Wrapping inside a fixed width costs a second line at worst, and the grid gives that line to
        every column at once, so the row below stays level.
        """
        line = QLabel(text)
        line.setWordWrap(True)
        line.setFixedWidth(self._column_width())
        return line

    def _image_label(self, pixmap, caption, well_id, tip=""):
        """One picture in a FIXED square box, centred, with blank space for whatever it does not fill.

        The box is the same size in every column, which is what puts the captions and counts below it
        on one baseline. The pixmap inside it keeps its own aspect ratio, so a panel is never
        stretched and never cropped, and ``QLabel.pixmap()`` still reports the thumbnail's true shape.
        """
        label = QLabel()
        label.setFixedSize(_THUMB_MAX, _THUMB_MAX)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setPixmap(pixmap)
        label.setToolTip(f"{caption}: {well_id}{tip}")
        return label

    def _placeholder(self, text):
        """A box the same size as a picture, holding the reason there is no picture in it.

        Same size, deliberately: a shorter box would pull this column's captions and counts up out of
        line with its neighbours', which is the ragged row this layout exists to fix.
        """
        box = QLabel(text)
        box.setWordWrap(True)
        box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.setFixedSize(_THUMB_MAX, _THUMB_MAX)
        box.setStyleSheet("color:#6E6E74; font-size:11px; border:1px dashed #C9C9CF;"
                          " border-radius:4px; padding:14px 8px;")
        return box

    def _caption(self, text):
        cap = QLabel(text)
        cap.setStyleSheet("color:#6E6E74; font-size:11px;")
        return cap

    def _fl_widget(self, well_id):
        """This well's fluorescence, drawn with the shared range — or the reason it is not drawn."""
        plane = self._fl_planes.get(well_id)
        if plane is None:
            return self._placeholder(self._fl_notes.get(well_id) or _NO_FL_TEXT)
        # Not None whenever a plane exists: this plane is one of the ones its colour's range was
        # pooled from.
        levels = self._levels_for(well_id)
        self._fl_ranges[well_id] = levels
        label = self._image_label(
            _pixmap(plane, levels=levels, lut=_lut(self._cmap_name)), "Fluorescence", well_id,
            tip=f". Shared display range {levels[0]:,.1f} to {levels[1]:,.1f}")
        self._fl_labels[well_id] = label
        return label
