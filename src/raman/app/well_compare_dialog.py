"""well_compare_dialog.py — look at several wells side by side.

The Qt half; the pooling and the comparability verdict live in the Qt-free
:mod:`raman.session.well_compare`. Only one well is ever resident in memory, so this reads the small
per-well **view records** written when a well is left — it never materialises a well, and opening six
of them costs megabytes rather than tens of gigabytes.

The design decision that matters here is that **the verdict leads**. Putting two images next to each
other implies they are comparable whether or not they are, so the banner across the top says plainly
whether these wells share an exposure — and, when they do but their illumination correction was fitted
per crop, that the between-well difference has not actually been removed. The pictures come second.

The fluorescence pictures carry two further decisions, both of which change what a reader concludes:

* **One display range across every panel.** Per-panel auto-scaling maps each well's own 2nd–98th
  percentile onto black-to-white, which makes two identical wells look identical *and* makes a dim
  well look exactly like a bright one — the single comparison this view exists to support is the one
  that stretch destroys. So the range is pooled over every fluorescence panel shown and applied to all
  of them, and it is printed underneath in numbers, because a greyscale with no stated range is not a
  measurement. The bright field keeps its own per-panel stretch: it is there to show focus and cell
  layout, nothing is compared between one well's bright field and another's, and a shared stretch
  would only make some wells unreadably dark. What the shared range LICENSES follows the verdict:
  "a brighter panel is a brighter well" holds only when the wells share an exposure AND their
  illumination correction was fitted over that whole capture, so the printed caption qualifies itself
  — naming which of the two failed — whenever either does not (:data:`_RANGE_CLAIM_UNVERIFIED`,
  :data:`_RANGE_CLAIM_UNCORRECTED`). A shared range makes the panels commensurable as pixels, not as
  wells. Banner, caption and ratio line all read one expression, :meth:`WellCompareView._verdict_ok`.
* **A named channel, never a silent one.** See :data:`_DISPLAY_CHANNEL`.

A panel with no showable fluorescence says why, in the panel. A caption over an empty box reads as a
broken app, and the operator cannot tell "this well was never stained" from "this record is damaged".

Built with the compare RESULT injected, so it renders headless with no files on disk.
"""
from __future__ import annotations

import numpy as np
from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QFrame,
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

#: Ends of the display range, as percentiles of the POOLED fluorescence. Percentiles rather than
#: min/max so one hot pixel (or one dead one) cannot flatten every panel at once — and pooled, so the
#: ends are the same numbers for every well.
_FL_PCT = (2.0, 98.0)

#: Which plane of a multi-channel fluorescence stack a panel shows: the FIRST channel of the
#: channels-first ``(N, H, W)`` stack — not a mean over the planes, not "whichever axis lands first".
#:
#: The per-cell readouts are keyed by the plane index as a string (:func:`raman.imaging.fl_channels.cid`),
#: and the flat ``fl`` column of a view record — the source of the "Median fluorescence" number printed
#: directly under each picture — is that first channel. Averaging the planes would put a picture of one
#: thing above a number describing another, and averaging two stains is not a measurement of either.
#: When a genuine multi-stain comparison arrives, this becomes a control here and a column choice in the
#: record together, so the picture and the number keep naming the same channel.
_DISPLAY_CHANNEL = 0

_NO_FL_TEXT = "No fluorescence recorded for this well."

#: Why this does not offer "re-open the experiment": File ▸ Open Experiment is precisely what runs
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
_REPAIR_TEXT = ("Fluorescence thumbnail cannot be shown — the stored image cannot be read as this "
                "well's fluorescence. The automatic rebuild that runs on File ▸ Open Experiment could "
                "not repair it. Open the well from the plate and return to the plate to write its "
                "record again from the live images. The numbers below are read from the per-cell "
                "table, not from this picture.")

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
#: "a brighter panel is a brighter well" two widgets under a banner denying it — measured on the real
#: writer's output, that was the state an operator saw out of the box. The gate is now literally the
#: same call the banner colour makes, :meth:`WellCompareView._verdict_ok`, so the caption cannot
#: disagree with the banner above it.
#:
#: The two weak claims share the "not necessarily a brighter well" clause but name DIFFERENT reasons,
#: because they are different: an uncorrected capture-mate was photographed alongside its neighbour
#: and differs by illumination, while a separately-imaged well may differ by exposure or gain.
#: Printing "these wells were not imaged together" over wells that were would be a fresh false
#: statement, not a fix.
_RANGE_CLAIM_OK = ("Every fluorescence panel is drawn with this one range, so a brighter panel is a "
                   "brighter well.")
_RANGE_CLAIM_UNVERIFIED = (
    "Every fluorescence panel is drawn with this one range, so a brighter panel holds brighter "
    "recorded pixels — but not necessarily a brighter well: these wells were not imaged together, so "
    "a longer exposure or a higher gain looks exactly the same.")
_RANGE_CLAIM_UNCORRECTED = (
    "Every fluorescence panel is drawn with this one range, so a brighter panel holds brighter "
    "recorded pixels — but not necessarily a brighter well: the between-well illumination difference "
    "named above has not been removed, so a well at the bright side of the capture reads higher than "
    "an identical well at the dim side.")


def _percentile_range(values, pct=_FL_PCT):
    """``(lo, hi)`` over the finite entries of ``values``, or ``None`` if there are none.

    ``hi`` is nudged above ``lo`` for a flat image (a blank or saturated field), which otherwise
    divides by zero on the way to a greyscale.
    """
    a = np.asarray(values).ravel()          # dtype left alone: widening a pooled plate of thumbnails
    finite = a[np.isfinite(a)]              # to float64 would double ~50 MB for two display numbers
    if finite.size == 0:
        return None
    lo, hi = float(np.percentile(finite, pct[0])), float(np.percentile(finite, pct[1]))
    if hi <= lo:
        hi = lo + 1.0
    return lo, hi


def _fl_plane(arr, bf=None):
    """``(plane, problem)`` — the 2-D fluorescence image a panel should draw, and why there is none.

    Exactly one of the two is set. ``bf`` is this well's bright-field thumbnail when there is one; it
    resolves the channel axis the same way :func:`raman.imaging.fl_channels.as_channel_stack` does (the
    axis whose length is not a bright-field spatial dim), and it is what an aspect check can be made
    against. Without it the array is read as channels-first, which is the layout everything upstream
    of the record writes.
    """
    if arr is None:
        return None, _NO_FL_TEXT
    a = np.asarray(arr)
    if a.dtype.kind not in "fiub" or a.size == 0 or a.ndim not in (2, 3):
        return None, _REPAIR_TEXT
    if a.ndim == 3:
        try:
            a = _channel_of(a, bf)
        except (ValueError, IndexError, TypeError):
            return None, _REPAIR_TEXT
    if a.ndim != 2 or min(a.shape) < 2:
        return None, _REPAIR_TEXT
    if not np.isfinite(a).any():
        return None, _REPAIR_TEXT
    if bf is not None and not _frame_agrees(a.shape, np.asarray(bf).shape[:2]):
        return None, _REPAIR_TEXT
    return a, ""


def _channel_of(stack, bf):
    """:data:`_DISPLAY_CHANNEL` out of a 3-D fluorescence array.

    With a bright field to measure against, the channel axis is resolved by
    :func:`raman.imaging.fl_channels.as_channel_stack` — the axis whose length is not a bright-field
    spatial dim — so this reader and the record writer decide layout by the ONE rule, rather than by
    two copies of it that can drift. Without one, the record's contract is taken at its word: an
    ``fl_image`` is channels-first ``(C, h, w)``, always, precisely so a consumer never has to guess.
    """
    if bf is None:
        return np.asarray(stack)[_DISPLAY_CHANNEL]
    from raman.imaging.fl_channels import as_channel_stack
    return np.asarray(as_channel_stack(stack, np.asarray(bf).shape[:2]))[_DISPLAY_CHANNEL]


def _frame_agrees(shape, bf_shape):
    """Is this fluorescence plane in the bright field's frame — the same ``(h, w)``, exactly?

    EXACT, deliberately, and this is the one rule rather than a second opinion. The record writer
    guarantees it (``well_view._fl_thumbnail`` decimates the stack with the bright field's own stride
    and drops the thumbnail entirely if it does not land), and
    :func:`raman.session.view_repair._fl_image_is_malformed` — the check that decides whether a record
    gets rebuilt on File ▸ Open Experiment — tests ``fl_shape[1:] != bf_shape[:2]``, exact equality.

    This used to allow ±15% of aspect drift, which is a THIRD contract for one property: it would
    render, without comment, a thumbnail the repair calls broken and will silently rewrite underneath
    it, and it would pass a plane off by tens of pixels in one axis as this well's picture. A display
    disagreeing with the repair about what is damaged is how "the picture is fine" and "the picture
    needs rebuilding" end up both true at once. Where the two rules must differ, change them together.
    """
    return tuple(int(n) for n in shape[:2]) == tuple(int(n) for n in bf_shape[:2])


def _pixmap(arr, max_edge=_THUMB_MAX, levels=None):
    """A grayscale ndarray → QPixmap.

    ``levels`` is the ``(lo, hi)`` mapped onto black-and-white. Pass it for anything being COMPARED
    across panels — the fluorescence — so the same intensity is the same grey everywhere. Omitting it
    stretches the image on its own 2nd–98th percentiles, which is right only for the bright field,
    where each well is looked at on its own and no number is read off the pixels.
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
    if buf.ndim != 2:
        _logger.warning("refusing to draw a %d-D thumbnail %s as grayscale", buf.ndim, buf.shape)
        return QPixmap()
    h, w = buf.shape
    img = QImage(buf.data, w, h, w, QImage.Format.Format_Grayscale8).copy()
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
    """

    def __init__(self, result_dict, *, images=None, parent=None):
        super().__init__(parent)
        self._result = result_dict or {}
        self._images = images or {}
        self._fl_planes = {}      # well id -> the 2-D plane drawn in its fluorescence panel
        self._fl_notes = {}       # well id -> why that panel has no picture
        self._fl_ranges = {}      # well id -> the (lo, hi) that panel was actually drawn with
        self._fl_range = None     # the one range pooled over every panel shown
        self._build()

    def _build(self):
        outer = QVBoxLayout(self)
        self._banner = QLabel()
        self._banner.setWordWrap(True)
        outer.addWidget(self._banner)
        self._apply_banner()

        # Both passes happen before a single panel is drawn: the range one panel uses depends on every
        # other panel's pixels, so nothing can be rendered until all of them have been read.
        self._resolve_fl_planes()
        self._fl_range = self._pooled_fl_range()

        row = QWidget()
        self._row_layout = QHBoxLayout(row)
        self._row_layout.setSpacing(14)
        for well in self._result.get("wells", []):
            self._row_layout.addWidget(self._well_column(well))
        self._row_layout.addStretch(1)

        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(row)
        outer.addWidget(area, 1)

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
            warn = QLabel(f"{len(missing)} well record(s) could not be read and are not shown.")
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
        caption asserted "a brighter panel is a brighter well". Everything that weakens its wording on
        the verdict must call this, so a fourth surface cannot re-open the same gap.
        """
        verdict = self._result.get("comparability") or {}
        return bool(verdict.get("comparable")) and not verdict.get("caveat")

    def _verdict_claim(self):
        """Which of the three range captions this verdict licenses — see :data:`_RANGE_CLAIM_OK`."""
        if self._verdict_ok():
            return _RANGE_CLAIM_OK
        comparable = bool((self._result.get("comparability") or {}).get("comparable"))
        return _RANGE_CLAIM_UNCORRECTED if comparable else _RANGE_CLAIM_UNVERIFIED

    def _apply_banner(self):
        verdict = self._result.get("comparability") or {}
        text = verdict.get("reason", "")
        caveat = verdict.get("caveat")
        if caveat:
            text = f"{text}  {caveat}"
        bg, fg, bd = _OK if self._verdict_ok() else _WARN
        self._banner.setText(text)
        self._banner.setStyleSheet(
            f"background:{bg}; color:{fg}; border:1px solid {bd}; border-radius:4px;"
            f" padding:8px 10px; font-size:12px;")

    def banner_text(self):
        """The verdict as shown — a read-only surface for tests and diagnostics."""
        return self._banner.text()

    def _ratio_text(self):
        """The headline number, qualified by the SAME verdict the banner and the caption use.

        The ratio is computed from the per-cell readouts, so an uncorrected capture-mate confounds it
        just as surely as an unverified exposure does: a per-crop illumination correction leaves the
        between-well ratio *identical* to no correction at all (measured). Gating the qualifier on
        ``comparable`` alone therefore printed a bare ratio under an amber banner — the same gap as
        :data:`_RANGE_CLAIM_OK`'s, one widget down — and the two reasons are named separately because
        they are different failures.
        """
        ratio = self._result.get("ratio")
        wells = self._result.get("wells") or []
        if ratio is None or len(wells) != 2:
            return ""
        line = (f"{wells[1]['well_id']} / {wells[0]['well_id']} median fluorescence = "
                f"{ratio:.2f}×")
        if self._verdict_ok():
            return line
        comparable = bool((self._result.get("comparability") or {}).get("comparable"))
        return line + ("  — descriptive only; the between-well illumination difference has not been "
                       "removed." if comparable else
                       "  — descriptive only; these wells were not imaged together.")

    def ratio_text(self):
        return self._ratio_lbl.text()

    # --- the shared fluorescence range ---------------------------------------
    def _resolve_fl_planes(self):
        """Decide, for every well, what its fluorescence panel will show — or what it will say."""
        for well in self._result.get("wells", []):
            wid = well.get("well_id")
            imgs = self._images.get(wid) or {}
            if not imgs:
                continue      # no pictures were passed for this well: it has no image panels at all
            arr = imgs.get("fl")
            if arr is None:
                arr = imgs.get("fl_image")       # the view record's own key, passed straight through
            plane, note = _fl_plane(arr, imgs.get("bf"))
            if plane is None:
                self._fl_notes[wid] = note
            else:
                self._fl_planes[wid] = plane

    def _pooled_fl_range(self):
        """One ``(lo, hi)`` over the pixels of EVERY fluorescence panel shown, or ``None``.

        Pooled rather than per-panel because the comparison is between panels: with each panel on its
        own percentiles, two wells differing tenfold render identically and two identical wells render
        differently, and the reader has no way to tell from the picture which happened.

        Pooled over PIXELS, so a well cropped larger contributes proportionally more of them. That is
        the right bias for a display range — the ends should sit where most of the light actually is —
        but it is a reason this range is a rendering decision and not a statistic; every number in
        this window still comes from the per-cell table.
        """
        planes = list(self._fl_planes.values())
        if not planes:
            return None
        pooled = np.concatenate([np.asarray(p, dtype=np.float32).ravel() for p in planes])
        return _percentile_range(pooled)

    def display_range(self):
        """The shared fluorescence display range as ``(lo, hi)``, or ``None`` if nothing is shown."""
        return self._fl_range

    def fl_range(self, well_id):
        """The range one well's fluorescence panel was rendered with — ``None`` if it has no picture.

        Every well that has one must return the SAME tuple; that is the property the shared range is
        for, and reading it per panel is how a test can tell a shared range from a coincidence.
        """
        return self._fl_ranges.get(well_id)

    def fl_note(self, well_id):
        """Why a well has no fluorescence picture, or ``""`` when it has one."""
        return self._fl_notes.get(well_id, "")

    def _range_text(self):
        """What the greyscale means, in numbers — and what it does NOT include.

        The thumbnails are the recorded pixels: the illumination correction is applied to the per-cell
        READOUTS (``compute_readouts_dual``), never to the image, so a corrected median can sit beside
        an uncorrected picture. Saying so here is the difference between a picture that illustrates the
        numbers and one a reader mistakes FOR them.

        The middle sentence FOLLOWS THE VERDICT — see :data:`_RANGE_CLAIM_OK` /
        :data:`_RANGE_CLAIM_UNVERIFIED` / :data:`_RANGE_CLAIM_UNCORRECTED`, and
        :meth:`_verdict_claim` for the gate. A caption that says "a brighter panel is a brighter well"
        under a banner that says otherwise contradicts the banner, in the one window whose stated
        purpose is to stop side-by-side pictures implying comparability they do not have.
        """
        if self._fl_range is None:
            return ""
        lo, hi = self._fl_range
        n = len(self._fl_planes)
        wells = "well" if n == 1 else "wells"
        claim = self._verdict_claim()
        return (f"Shared fluorescence display range: {lo:,.1f} (black) to {hi:,.1f} (white), channel "
                f"{_DISPLAY_CHANNEL} — the pooled {_FL_PCT[0]:g}–{_FL_PCT[1]:g} percentile band over "
                f"{n} {wells}. {claim} The pixels are as recorded; only the per-cell numbers "
                f"carry the illumination correction named under each well.")

    def range_text(self):
        return self._range_lbl.text()

    # --- one well -------------------------------------------------------------
    def _well_column(self, well):
        col = QWidget()
        v = QVBoxLayout(col)
        v.setSpacing(4)
        wid = well["well_id"]
        title = QLabel(wid)
        title.setStyleSheet("font-size:15px; font-weight:600;")
        v.addWidget(title)

        imgs = self._images.get(wid) or {}
        bf = imgs.get("bf")
        if bf is not None:
            # No levels: the bright field is read on its own, so it keeps its own stretch.
            self._add_picture(v, _pixmap(bf), "Bright field", wid)
        if imgs:
            self._add_fl_panel(v, wid)

        median = well.get("fl_median")
        v.addWidget(QLabel(f"Cells: {well.get('n_cells', 0)}"))
        v.addWidget(QLabel("Median fluorescence: "
                           + ("—" if median is None else f"{median:,.1f}")))
        scope = well.get("flatfield_scope") or "none"
        note = QLabel(f"Illumination correction: {scope}")
        note.setStyleSheet("color:#6E6E74; font-size:11px;")
        v.addWidget(note)
        v.addStretch(1)
        return col

    def _add_picture(self, v, pixmap, caption, well_id, tip=""):
        lbl = QLabel()
        lbl.setPixmap(pixmap)
        lbl.setToolTip(f"{caption} — {well_id}{tip}")
        v.addWidget(lbl)
        cap = QLabel(caption)
        cap.setStyleSheet("color:#6E6E74; font-size:11px;")
        v.addWidget(cap)
        return lbl

    def _add_fl_panel(self, v, well_id):
        """This well's fluorescence, drawn with the shared range — or the reason it is not drawn."""
        plane = self._fl_planes.get(well_id)
        if plane is None:
            box = QLabel(self._fl_notes.get(well_id) or _NO_FL_TEXT)
            box.setWordWrap(True)
            box.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.setFixedWidth(_THUMB_MAX)
            box.setStyleSheet("color:#6E6E74; font-size:11px; border:1px dashed #C9C9CF;"
                              " border-radius:4px; padding:14px 8px;")
            v.addWidget(box)
            cap = QLabel("Fluorescence")
            cap.setStyleSheet("color:#6E6E74; font-size:11px;")
            v.addWidget(cap)
            return
        # Not None whenever a plane exists: this plane is one of the ones it was pooled from.
        levels = self._fl_range
        self._fl_ranges[well_id] = levels
        self._add_picture(v, _pixmap(plane, levels=levels), "Fluorescence", well_id,
                          tip=f" — shared display range {levels[0]:,.1f} to {levels[1]:,.1f}")
