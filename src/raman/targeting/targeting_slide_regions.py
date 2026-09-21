"""targeting_slide_regions.py — TargetingWindow.SlideRegionsMixin: draw N coverslip regions on one
stitched slide, commit them to the experiment, and warn on a coverslip with no landmark inside it.

The operator loads ONE stitched bright field (and fluorescence) that holds several coverslips, draws a
box around each, and says which well each is. Everything downstream happens in the parent slide frame
— one landmark fit spread across the coverslips, one segmentation, one point list — and the regions
are applied on the way out. See the multi-coverslip design (2026-07-30).

The coordinate and assignment rules are Qt-free in :mod:`raman.session.capture_split`; the experiment
commit is done by a controller callback (the window never holds the Experiment). This mixin is the
Qt shell: the boxes themselves, a row per box for choosing its well, and the landmark-coverage
warning placed beside the fit-accuracy readout.

**The boxes are drawn ON THE MAIN IMAGE**, not in a pop-up. An earlier version opened a modal dialog
showing a downsampled preview, which an operator reported three times as not being what they wanted —
they were looking for something to place on the picture in front of them. Drawing in place is also
simply better: the canvas already maps the bright field onto its FULL-RESOLUTION coordinate box
(``_bf_item.setRect(0, 0, W_full, H_full)``), so a box's position IS the parent-pixel region with no
conversion, no preview to build, and no 1.58 GB re-read of a whole-slide export. Normal zoom and pan
keep working, and the operator frames each coverslip against the real image at real resolution.
"""
from __future__ import annotations

from typing import TYPE_CHECKING as _TC

from raman.session.experiment import PLATE_COLS as _PLATE_COLS, PLATE_ROWS as _PLATE_ROWS
from raman.targeting.targeting_common import _logger

if _TC:
    from raman.targeting.targeting_surface import _TargetingSurface as _Base
else:
    _Base = object

#: How far outside the bright field a well circle's CENTRE may be dragged, as a multiple of its own
#: diameter. One diameter is enough for any clipped well and still bounds the drag.
WELL_DRAG_PAD_DIAMETERS = 1.0

#: The plate ids the returned-spectra router understands. ``pointlist_results._WELL_RE`` is
#: ``^([A-D][1-6])__``, so a well id outside A1..D6 files its spectra under the ``None`` bucket
#: instead of raising — a silent loss, refused here where the operator can still change the grid.
#: Taken from the plate itself, which is the same source ``well_detection.MAX_GRID_ROWS`` reads,
#: rather than re-typed as 4 and 6: a second copy of the limit would go on accepting a grid the
#: router cannot name for as long as nobody noticed the two had drifted.
_PLATE_COL_NUMBERS = list(_PLATE_COLS)
MAX_WELL_ROWS, MAX_WELL_COLS = len(_PLATE_ROWS), len(_PLATE_COL_NUMBERS)


def regions_from_rows(rows):
    """``(regions, duplicates)`` from ``[(well_id, box), ...]``. A well named TWICE is refused.

    Dict assignment used to collapse two rows naming one well into a single entry, silently: the
    operator's second box vanished from the split and its cells were attributed to the first box's
    crop. A duplicated well is therefore left OUT of the mapping entirely rather than resolved to
    either box — the operator has said two different things about which crop that well's data comes
    from, and guessing one would put measurements under a sample they were not taken from. A row with
    no well chosen is not a region yet (the operator places every box first, then names them).
    """
    seen, order = {}, []
    for well_id, box in rows:
        well_id = str(well_id or "")
        if not well_id:
            continue
        if well_id in seen:
            seen[well_id] = None                  # named twice: refused, not resolved
            continue
        seen[well_id] = tuple(float(v) for v in tuple(box)[:4])
        order.append(well_id)
    return ({w: seen[w] for w in order if seen[w] is not None},
            sorted(w for w in seen if seen[w] is None))


def circle_bounds(extent, diameter):
    """``(x, y, w, h)`` for a circle ROI's ``maxBounds`` over an ``extent = (W, H)`` bright field.

    ``maxBounds`` bounds the ROI's bounding BOX, and ``pyqtgraph.ROI.translate`` CLAMPS a drag to it
    (``setPos`` is not clamped, which is why a programmatic move looks fine while the operator's drag
    stops dead). With the rectangles' ``QRectF(0, 0, W, H)`` a frame-clipped well can never be dragged
    onto its own wall, and five of the eighteen wells on the real slide are clipped by the frame. The
    frame is padded by one diameter on every side, so a centre may sit a full diameter outside it.
    """
    w, h = float(extent[0]), float(extent[1])
    pad = WELL_DRAG_PAD_DIAMETERS * float(diameter)
    return (-pad, -pad, w + 2.0 * pad, h + 2.0 * pad)


def grid_refusal(n_rows, n_cols):
    """A refusal message when a detected grid cannot be NAMED on a 24-well plate, else ``None``."""
    if int(n_rows) <= MAX_WELL_ROWS and int(n_cols) <= MAX_WELL_COLS:
        return None
    first = f"{_PLATE_ROWS[0]}{_PLATE_COL_NUMBERS[0]}"
    last = f"{_PLATE_ROWS[-1]}{_PLATE_COL_NUMBERS[-1]}"
    return (f"Found a {int(n_rows)} x {int(n_cols)} grid of wells. This app names wells {first} to "
            f"{last} ({MAX_WELL_ROWS} rows by {MAX_WELL_COLS} columns), and a well outside that range "
            f"would have its returned spectra filed under no well at all instead of failing. Detect a "
            f"smaller area of the slide, or split it into two experiments.")


def fit_verdict(fit):
    """``(verdict, why)`` for one well's fit record: ``"fit good"`` or ``"check this fit"``.

    "check this fit" is not a hedge, it is what ``radius_fixed`` MEANS: that well's wall could not be
    followed all the way round, so it was re-fitted with the radius pinned to the slide's consensus
    (design §5.1 step 3 — the step that recovered wells 2, 8 and 14 on the real slide). Recovered is
    not measured, so the operator is told which circles carry a borrowed radius. A record with no
    numbers in it is not called good either: silence about a fit is not evidence of one.
    """
    fit = fit or {}
    rms, inlier = fit.get("rms_px"), fit.get("inlier_frac")
    if bool(fit.get("radius_fixed")) or rms is None or inlier is None:
        return ("check this fit",
                "the radius was pinned to the slide's consensus because the wall could not be "
                "followed all the way round")
    return ("fit good",
            f"wall RMS {float(rms):.1f} px, {100.0 * float(inlier):.0f}% of the rays on the wall")


def diameter_text(radius_px, um_per_px=None):
    """A well's MEASURED diameter — in mm through the current scale, in pixels when there is none.

    Never in mm through a placeholder: ``measurement_scale`` returns ``None`` when no source supplied
    a scale, and a 6,560 px well printed as "2.38 mm" at the shipped pixel-size default would be a
    fabricated physical size.
    """
    d = 2.0 * float(radius_px)
    try:
        upp = float(um_per_px or 0.0)
    except (TypeError, ValueError):
        upp = 0.0
    return f"{d * upp / 1000.0:.2f} mm" if upp > 0 else f"{d:,.0f} px"


#: The per-region checkbox's wording once regions exist, keyed by "does the slide have circular
#: wells?" -> (label, tooltip). A slide of circular wells says "well" (spec §3.2), because its per-well
#: pass also drops every detection outside the circle; a coverslip slide keeps "coverslip".
#: _sync_seg_by_region_enabled owns both and re-states them on every change to the regions.
_SEG_BY_REGION_WORDING = {
    False: ("Segment each coverslip separately",
            "Segment each drawn coverslip region on its own — Cellpose only ever sees one coverslip's "
            "area, and tiles within it, never the whole slide at once. Draw the coverslip regions "
            "first. The per-coverslip cell counts are reported so you can compare it against the "
            "whole-slide result."),
    True: ("Segment each well separately",
           "Segment each well on its own — Cellpose only ever sees one well's box, and tiles within "
           "it, never the whole slide at once. A detection whose centre falls outside the well's "
           "circle is dropped, because the box's corners are not in the well; how many were dropped "
           "is reported per well, with the per-well cell counts. Ticked by default on a slide of "
           "circular wells — untick it to segment the whole slide in one pass."),
}


class SlideRegionsMixin(_Base):
    def _build_slide_regions_section(self, cov_layout):
        """Build the Slide Regions panel — a draw button, a summary of the drawn regions, and the
        landmark-coverage warning — and add it to the coverage column, just below the fit-accuracy
        readout so the two calibration cues sit together."""
        from qtpy.QtWidgets import (
            QGroupBox, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget,
        )
        grp = QGroupBox("Slide Regions")
        grp.setToolTip(
            "For one stitched image that holds several coverslips: put a box on the image over each "
            "coverslip and say which well it is. The whole slide is then segmented and exported "
            "once, and the results are split back to the wells.")
        v = QVBoxLayout(grp)
        intro = QLabel(
            "One stitched slide holding several coverslips → segment once and split the results back "
            "to per-well coverslips. Fluorescence stays comparable across coverslips (the "
            "illumination is corrected once on the whole slide, never per crop).<br>"
            "① Say how many coverslips and press “Place Boxes” — a coloured box appears "
            "<b>on the image</b> for each. Drag one by its middle to move it, by a corner to "
            "resize, then pick that coverslip's well from its row below.<br>"
            "② “Save Slide Wells” makes each coverslip a well (needs an open experiment). "
            "You can do this <b>before segmenting</b>.<br>"
            "③ Later: tick “Segment each coverslip separately” under Segment Cells, run it, and "
            "press “Save Slide Wells” again to split the cells across the coverslips.<br>"
            "<i>The red corner dots are the calibration landmarks, a different tool.</i>")
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #333; font-size: 11px; padding: 2px;")
        v.addWidget(intro)
        # How MANY coverslips, asked up front. One button that adds a single box left the operator
        # with one box and no cue that pressing again would give another — they reported exactly
        # that ("what about multiple boxes, this is just one"). Saying "3" once puts three boxes on
        # the slide, spread across it so each already sits roughly on a coverslip.
        _count_row = QWidget()
        _cl = QHBoxLayout(_count_row)
        _cl.setContentsMargins(0, 0, 0, 0)
        _cl.addWidget(QLabel("Coverslips on this slide:"))
        spin = QSpinBox()
        spin.setRange(1, 24)
        spin.setValue(3)
        spin.setToolTip("How many coverslips are on this slide. “Place Boxes” puts one box on each.")
        spin.wheelEvent = lambda e: e.ignore()          # no accidental scroll-change
        self._slide_regions_count = spin
        _cl.addWidget(spin)
        _cl.addStretch(1)
        v.addWidget(_count_row)

        btn = QPushButton("Place Boxes")
        btn.setToolTip("Put one box on the image per coverslip, spread across the slide. Drag each "
                       "onto its coverslip, resize by a corner, then choose its well below.")
        btn.clicked.connect(self._on_place_region_boxes)
        self._slide_regions_btn = btn
        v.addWidget(btn)
        add_btn = QPushButton("Add One More Box")
        add_btn.setToolTip("Add a single extra box, the same size as the last one.")
        add_btn.clicked.connect(self._on_add_region_box)
        self._slide_regions_add_btn = add_btn
        v.addWidget(add_btn)
        rows = QWidget()
        self._slide_regions_rows_l = QVBoxLayout(rows)
        self._slide_regions_rows_l.setContentsMargins(0, 0, 0, 0)
        self._slide_regions_rows_l.setSpacing(2)
        self._slide_region_rows = []        # [(roi, well_combo, row_widget)]
        v.addWidget(rows)
        save_btn = QPushButton("Save Slide Wells")
        save_btn.setToolTip("Split this slide's segmentation across the coverslips and save each as a "
                            "well, so the Experiment window can compare them. Draw the regions and "
                            "segment the slide first.")
        save_btn.setEnabled(False)          # nothing to save until regions are drawn (refresh re-enables)
        save_btn.clicked.connect(self._on_save_slide_wells)
        self._slide_regions_save_btn = save_btn
        v.addWidget(save_btn)
        summary = QLabel("")
        summary.setWordWrap(True)
        summary.setStyleSheet("color: #444; font-size: 11px;")
        summary.setVisible(False)
        self._slide_regions_summary_lbl = summary
        v.addWidget(summary)
        coverage = QLabel("")
        coverage.setWordWrap(True)
        coverage.setStyleSheet("color: #b00; font-size: 11px;")
        coverage.setVisible(False)
        self._slide_regions_coverage_lbl = coverage
        v.addWidget(coverage)
        # Anchor to the fit-accuracy group rather than appending. The coverage column already ends in
        # a stretch (added by the focal-Z builder, which runs first), so a bare addWidget() lands
        # BEHIND that stretch and strands this panel at the very bottom of the scroll — under Optimal
        # Sensor Placement — where an operator looking for the multi-coverslip workflow never sees it.
        # The Append-Acquisition group above had the identical bug; both are anchored now.
        # NEVER pass a None anchor to indexOf: a spacer's widget() is nullptr, so on PyQt5 `None`
        # MATCHES the trailing stretch and returns its index — which would re-create the very bug
        # this guards against. PySide6 returns -1 for the same call. Test explicitly for None first.
        _grp3 = getattr(self, "_grp_fit_accuracy", None)
        _anchor = cov_layout.indexOf(_grp3) if _grp3 is not None else -1
        if _anchor >= 0:
            cov_layout.insertWidget(_anchor + 1, grp)
        else:                       # no anchor: land before the trailing stretch, never after it
            _stretch = next((i for i in range(cov_layout.count())
                             if cov_layout.itemAt(i).spacerItem() is not None), cov_layout.count())
            cov_layout.insertWidget(_stretch, grp)
        self._grp_slide_regions = grp          # so the left column can scroll the operator to it
        self._refresh_slide_regions_summary()

    # --- the boxes, drawn on the main image ------------------------------------------------------

    def _bf_extent(self):
        """``(width, height)`` of the loaded bright field in PARENT pixels, or ``None``.

        Read off the canvas item rather than from state: ``_apply_bf_loaded`` maps the (possibly
        downsampled) overview onto the full-resolution box with ``setRect``, so the item's rect in
        parent coordinates IS the full-res extent whatever the display scale.
        """
        item = getattr(self, "_bf_item", None)
        if item is None:
            return None
        try:
            r = item.mapRectToParent(item.boundingRect())
            w, h = float(r.width()), float(r.height())
        except Exception:
            _logger.debug("bright-field extent unavailable", exc_info=True)
            return None
        return (w, h) if w > 0 and h > 0 else None

    def _free_region_spot(self, bw, bh):
        """Top-left-most position where a ``bw``x``bh`` box clears the boxes already on the image.

        Candidates come from the EDGES of what is already placed, not a lattice anchored at the
        origin: a lattice offset by wherever the first box happens to sit skips the gap beside it.
        """
        from raman.session.capture_split import _rectangles_overlap
        extent = self._bf_extent()
        if extent is None:
            return (0.0, 0.0)
        w, h = extent
        placed = self._region_rects()
        gap = max(2.0, min(bw, bh) * 0.05)
        xs = sorted({gap, max(0.0, w - bw)} | {r[0] + r[2] + gap for r in placed})
        ys = sorted({gap, max(0.0, h - bh)} | {r[1] + r[3] + gap for r in placed})
        for y in ys:
            if y < 0.0 or y + bh > h + 1e-6:
                continue
            for x in xs:
                if x < 0.0 or x + bw > w + 1e-6:
                    continue
                if not any(_rectangles_overlap((x, y, bw, bh), r) for r in placed):
                    return (x, y)
        return (gap, gap)

    def _region_rects(self):
        return [(float(roi.pos()[0]), float(roi.pos()[1]),
                 float(roi.size()[0]), float(roi.size()[1]))
                for roi, _c, _r in getattr(self, "_slide_region_rows", [])]

    def _on_add_region_box(self):
        """Put one more coverslip box on the image, sized like the last one."""
        from raman.app import dialogs
        if not (self._state or {}).get("bf_path"):
            dialogs.warn(self, "Load the slide's bright field first, then add a box over each "
                               "coverslip.")
            return
        self._add_region_box()
        self._sync_slide_regions_from_boxes()

    def _on_place_region_boxes(self):
        """Put one box per coverslip on the image, spread across the slide.

        Coverslips sit in a row along a slide, so ``n`` boxes are laid out in ``n`` equal bands
        across the width — each already close to a coverslip, so the operator nudges rather than
        hunts. Existing boxes are kept: pressing this after adding some tops up to ``n`` rather
        than throwing away positions already chosen.
        """
        from raman.app import dialogs
        if not (self._state or {}).get("bf_path"):
            dialogs.warn(self, "Load the slide's bright field first, then place a box on each "
                               "coverslip.")
            return
        spin = getattr(self, "_slide_regions_count", None)
        want = int(spin.value()) if spin is not None else 1
        have = len(getattr(self, "_slide_region_rows", []))
        if have >= want:
            self._log(f"{have} box(es) already on the slide; use “Add One More Box”, or Remove to "
                      f"take one off.")
            return
        extent = self._bf_extent()
        for i in range(have, want):
            rect = self._band_rect(i, want, extent) if extent is not None else None
            self._add_region_box(rect=rect)
        self._sync_slide_regions_from_boxes()
        self._log(f"Placed {want - have} box(es) — drag each onto its coverslip, then choose its "
                  f"well.")

    @staticmethod
    def _band_rect(i, n, extent):
        """The ``i``-th of ``n`` boxes, centred in its own vertical band of the slide."""
        w, h = extent
        band = w / float(max(1, n))
        bw = band * 0.80                       # a margin either side so neighbours never touch
        bh = h * 0.80
        x = i * band + (band - bw) / 2.0
        y = (h - bh) / 2.0
        return (x, y, bw, bh)

    def _add_region_box(self, rect=None, well_id=None):
        """Add one box to the canvas plus its row. ``rect`` is ``(x, y, w, h)`` in PARENT pixels."""
        import pyqtgraph as pg
        from qtpy.QtCore import QRectF
        from qtpy.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QWidget
        from raman.app.capture_split_dialog import _REGION_COLORS

        rows = getattr(self, "_slide_region_rows", None)
        if rows is None:
            rows = self._slide_region_rows = []
        extent = self._bf_extent()
        if rect is None:
            if rows:                                   # copy the last box: coverslips match
                last = rows[-1][0].size()
                bw, bh = float(last[0]), float(last[1])
            elif extent is not None:
                bw = bh = min(extent) * 0.6
            else:
                bw = bh = 100.0
            if extent is not None:
                bw, bh = min(bw, extent[0]), min(bh, extent[1])
            x, y = self._free_region_spot(bw, bh)
            rect = (x, y, bw, bh)

        color = _REGION_COLORS[len(rows) % len(_REGION_COLORS)]
        bounds = QRectF(0.0, 0.0, *extent) if extent is not None else None
        roi = pg.RectROI([rect[0], rect[1]], [rect[2], rect[3]],
                         pen=pg.mkPen(color, width=3), maxBounds=bounds)
        roi.setZValue(12)                              # above the image, below the landmark dots
        self._plot.addItem(roi)
        roi.sigRegionChangeFinished.connect(self._sync_slide_regions_from_boxes)

        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel("")
        row._region_label = lbl                        # noqa: SLF001 - renumbered below
        row._region_color = color
        rl.addWidget(lbl)
        combo = QComboBox()
        combo.addItem("Choose a well", "")
        for wid in self._slide_region_wells():
            combo.addItem(wid, wid)
        if well_id:
            idx = combo.findData(well_id)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        combo.wheelEvent = lambda e: e.ignore()         # no accidental scroll-reassignment
        combo.currentIndexChanged.connect(self._sync_slide_regions_from_boxes)
        rl.addWidget(combo, 1)
        rm = QPushButton("Remove")
        rm.clicked.connect(lambda _=False, r=roi, w=row: self._remove_region_box(r, w))
        rl.addWidget(rm)
        self._slide_regions_rows_l.addWidget(row)
        rows.append((roi, combo, row))
        self._renumber_region_rows()
        return roi

    def _slide_region_wells(self):
        """Every plate well that is not already acquired. Needs no experiment: without one nothing is
        acquired yet, and ``assign_regions`` refuses an acquired well again at commit time."""
        from raman.session.capture_split import plate_well_ids
        exp_of = (self._targeting_shared or {}).get("get_experiment")
        exp = None
        try:
            exp = exp_of() if callable(exp_of) else None
        except Exception:
            _logger.debug("experiment unavailable while listing wells", exc_info=True)
        ids = list(plate_well_ids())
        if exp is None:
            return ids
        try:
            return [w for w in ids if exp.well_status_of(w) != "acquired"]
        except Exception:
            _logger.debug("well status unavailable; offering every well", exc_info=True)
            return ids

    def _renumber_region_rows(self):
        """Label rows from their CURRENT position, with a swatch matching the box on the image."""
        for i, (_roi, _combo, row) in enumerate(getattr(self, "_slide_region_rows", []), start=1):
            lbl = getattr(row, "_region_label", None)
            if lbl is None:
                continue
            r, g, b = getattr(row, "_region_color", (230, 159, 0))
            lbl.setText(f'<span style="color:rgb({r},{g},{b}); font-size:15px;">&#9632;</span> '
                        f'Coverslip {i}')

    def _remove_region_box(self, roi, row_widget):
        rows = getattr(self, "_slide_region_rows", [])
        self._slide_region_rows = [t for t in rows if t[0] is not roi]
        try:
            self._plot.removeItem(roi)
        except Exception:
            _logger.debug("removing a coverslip box", exc_info=True)
        row_widget.setParent(None)
        self._renumber_region_rows()
        self._sync_slide_regions_from_boxes()

    def _clear_region_boxes(self):
        """Take every box off the image (a new bright field, or a session load)."""
        for roi, _c, row in list(getattr(self, "_slide_region_rows", [])):
            try:
                self._plot.removeItem(roi)
            except Exception:
                _logger.debug("clearing a coverslip box", exc_info=True)
            row.setParent(None)
        self._slide_region_rows = []
        self._renumber_region_rows()

    def _sync_slide_regions_from_boxes(self, *_a):
        """The boxes are the truth; mirror them into ``_state`` and refresh everything gated on it.

        A box with no well chosen is simply not in the mapping yet — it is still on screen, so the
        operator can place all the boxes first and name them afterwards.
        """
        regions = {}
        for roi, combo, _row in getattr(self, "_slide_region_rows", []):
            wid = combo.currentData() or ""
            if not wid:
                continue
            p, s = roi.pos(), roi.size()
            regions[wid] = (float(p[0]), float(p[1]), float(s[0]), float(s[1]))
        if regions != ((self._state or {}).get("slide_regions") or {}):
            self._state["slide_regions"] = regions
            self._mark_dirty()
        self._refresh_slide_regions_summary()

    def _restore_region_boxes(self):
        """Rebuild the boxes on the image from ``_state`` — a session load, or a well swap."""
        self._clear_region_boxes()
        if getattr(self, "_slide_regions_rows_l", None) is None:
            return                                     # panel not built yet
        for wid, roi in sorted(((self._state or {}).get("slide_regions") or {}).items()):
            try:
                self._add_region_box(rect=tuple(float(v) for v in tuple(roi)[:4]), well_id=wid)
            except Exception:
                _logger.debug("could not restore the coverslip box for %s", wid, exc_info=True)

    def _on_save_slide_wells(self):
        """Distribute this slide's segmentation across the coverslips and save each as a well, via the
        controller callback (which holds the experiment). Reports the per-well counts."""
        from raman.app import dialogs
        save = (self._targeting_shared or {}).get("save_slide_wells")
        if save is None:
            dialogs.warn(self, "Saving slide wells is unavailable here — no experiment is open.")
            return
        # Guarded for the same reason the draw slot is: an unhandled exception in a Qt slot makes the
        # button do NOTHING VISIBLE, which is the single failure mode this workflow keeps producing.
        try:
            report = save()
        except Exception as exc:
            _logger.exception("could not save the slide wells")
            dialogs.warn(self, f"The coverslips could not be saved as wells: {exc}")
            return
        if report:
            by_well = report.get("by_well", {}) or {}
            counts = ", ".join(f"{w}: {n}" for w, n in sorted(by_well.items()))
            gap = report.get("unassigned", 0)
            if not sum(by_well.values()):
                # Saved as SETUP, before segmentation. Say what happened and what is still to come,
                # rather than reporting "0 cells" as though something had gone wrong.
                self._log(f"Saved {len(by_well)} coverslip(s) as wells: {', '.join(sorted(by_well))}. "
                          f"No cells yet — segment the slide, then press Save Slide Wells again to "
                          f"distribute them.")
            else:
                self._log(f"Saved slide wells — {counts}"
                          + (f"; {gap} cell(s) between coverslips were not assigned." if gap else "."))

    def _sync_seg_by_region_enabled(self):
        """Keep the per-region checkbox enabled only while regions exist, and worded for the slide.

        Step ② of this panel's own instructions is that checkbox, which lives in the Segment Cells
        group in the LEFT column. It used to be permanently enabled: ticking it with no regions drawn
        made Segment Cells abort with nothing but a line in the status box, and after regions WERE
        drawn nothing indicated the box had become the right thing to tick.

        On a slide of circular wells it reads "Segment each well separately" and is ticked by default
        (spec §3.2) — once per image and never over a recorded segmentation, by the same rule as the
        diameter default (_apply_well_slide_seg_defaults). A coverslip slide keeps the coverslip
        wording and the whole-slide default. Label and tooltip are re-stated on every call, so a slide
        whose circles go away does not keep describing wells it no longer has.
        """
        chk = getattr(self, "_chk_seg_by_region", None)
        if chk is None:                      # built later than this panel, or a stubbed test panel
            return
        state = self._state or {}
        regions = state.get("slide_regions") or {}
        label, tip = _SEG_BY_REGION_WORDING[bool(state.get("slide_region_wells"))]
        chk.setText(label)
        chk.setEnabled(bool(regions))
        if not regions:
            chk.setChecked(False)            # never leave a ticked box that would refuse to run
            chk.setToolTip("Place a box over each coverslip first — “Place Boxes”, in the "
                           "Slide Regions panel under Fit Accuracy — and choose each one's well.")
            return
        chk.setToolTip(tip)
        # A well slide's measured defaults (this box ticked, and 90 px). Here because this is the one
        # method that runs on every change to the regions, and it is idempotent + one-shot per image.
        self._apply_well_slide_seg_defaults()

    def _refresh_slide_regions_summary(self):
        """Refresh the region summary and the landmark-coverage warning from ``_state``.

        Safe to call before the panel is built and with no regions (both labels then hide), so the
        landmark fit can trigger it whenever the operator places a fiducial. The coverage warning is
        advisory (design decision: warn, do not block): one affine fit spans the whole slide, but a
        coverslip with no fiducial near it is extrapolated onto rather than measured.
        """
        summary = getattr(self, "_slide_regions_summary_lbl", None)
        coverage = getattr(self, "_slide_regions_coverage_lbl", None)
        if summary is None or coverage is None:
            return
        regions = (self._state or {}).get("slide_regions") or {}
        save_btn = getattr(self, "_slide_regions_save_btn", None)
        if save_btn is not None:
            save_btn.setEnabled(bool(regions))     # Save Slide Wells only once regions are drawn
            save_btn.setToolTip(
                "Draw the coverslip regions first, then segment the slide."
                if not regions else
                "Split this slide's segmentation across the coverslips and save each as a well, so "
                "the Experiment window can compare them.")
        self._sync_seg_by_region_enabled()
        if not regions:
            summary.setVisible(False)
            coverage.setVisible(False)
            return
        from raman.session.capture_split import landmark_coverage, region_size_notice
        sizes = ", ".join(f"{wid}: {int(r[2])}×{int(r[3])} px"
                          for wid, r in sorted(regions.items()))
        note = region_size_notice(regions)
        summary.setText(f"{len(regions)} coverslip(s) drawn — {sizes}."
                        + (f"  {note}" if note else ""))
        summary.setVisible(True)
        uncovered = landmark_coverage(regions, (self._state or {}).get("landmarks") or [])
        if uncovered:
            coverage.setText(
                "No landmark inside: " + ", ".join(uncovered)
                + ". Place at least one landmark on each coverslip so its scale is measured, not "
                  "extrapolated across the slide.")
            coverage.setVisible(True)
        else:
            coverage.setVisible(False)
        _logger.debug("slide regions summary refreshed: %d region(s), uncovered=%s",
                      len(regions), uncovered)
