"""capture_split_dialog.py — draw one region per well on a shared multi-well capture.

The Qt half of the capture workflow (multi-well design §9); the coordinate and assignment rules live
in the Qt-free :mod:`raman.session.capture_split`. The operator sees the whole capture, adds one box
per well with "Add Region", drags each over its well, and names it — boxes are created by the button,
never by dragging on the image, which only pans the view. Regions are freely sized (design D6) with a
notice when they differ, never a refusal.

Two things are deliberate:

* **The preview is downsampled, the stored regions are not.** A capture is a large mosaic, so it is
  strided down for display; every region is converted back to full parent pixels on the way out.
  The illumination model is indexed in parent pixels and every crop is taken there, so a region
  recorded in display pixels would cut the wrong part of the image.
* **Nothing is written until OK.** Assignment is all-or-nothing in ``capture_split.assign_regions``,
  so a half-finished split cannot leave some wells cut from the capture and others not.

Built with FAKE injected deps for headless tests: the preview array is passed in, never read here.
"""
from __future__ import annotations

import numpy as np
from qtpy.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from raman.core.app_logging import get_logger as _get_logger
from raman.session.capture_split import (
    _rectangles_overlap,      # the rectangle rule assign_regions applies when no shapes are recorded
    display_to_parent,
    region_size_notice,
)

_logger = _get_logger("capture_split")

#: One colour per region box, echoed on that region's row so a box can be matched to its well.
#: Okabe-Ito, which stays distinguishable under the common colour-vision deficiencies.
_REGION_COLORS = [
    (230, 159, 0), (0, 114, 178), (0, 158, 115), (204, 121, 167),
    (86, 180, 233), (213, 94, 0), (240, 228, 66), (100, 100, 100),
]

#: Longest edge of the preview. Large enough to place a well accurately, small enough that a big
#: mosaic still pans smoothly.
PREVIEW_MAX_EDGE = 1400


def load_capture_preview(path, max_edge: int = PREVIEW_MAX_EDGE):
    """``(preview_array, scale, parent_shape)`` for a capture image — strided down for display.

    ``scale`` is the factor that converts a display coordinate back to a parent pixel, which is what
    :func:`~raman.session.capture_split.display_to_parent` needs. Returns 1.0 for an image already
    small enough, so the conversion is a no-op rather than a special case.

    ``parent_shape`` is the FULL-RESOLUTION ``(rows, cols)``. It cannot be recovered from the preview:
    striding rounds up, so a 6111-px width at step 5 previews as 1223, and 1223*5 = 6115 — four pixels
    that do not exist. The dialog needs the true extent to clamp a region drawn at the far edge, since
    :func:`display_to_parent` deliberately ceils outward and would otherwise hand back a window that
    ``well_source.apply_roi`` refuses much later, at "Save Slide Wells", after a whole-slide segmentation.
    """
    shape = _capture_shape(path)
    if shape is None:                      # not a tiff we can measure cheaply: read it and measure
        from skimage.io import imread
        img = np.asarray(imread(str(path)))
        shape = (int(img.shape[0]), int(img.shape[1]))
        step = _preview_step(shape, max_edge)
        sub = img[::step, ::step]          # stride BEFORE collapsing channels (see below)
    else:
        step = _preview_step(shape, max_edge)
        sub = _read_strided(path, step)
    if sub.ndim == 3:                      # collapse an RGB export the way the BF loader does
        sub = sub.mean(axis=-1)            # on the STRIDED array: kilobytes, not gigabytes
    return (np.ascontiguousarray(sub).astype(np.float32, copy=False),
            float(step), (int(shape[0]), int(shape[1])))


def _preview_step(shape, max_edge: int) -> int:
    longest = max(int(shape[0]), int(shape[1]))
    return 1 if longest <= max_edge else int(np.ceil(longest / float(max_edge)))


def _capture_shape(path):
    """``(rows, cols)`` read from tiff metadata without decoding a pixel, or ``None``."""
    try:
        import tifffile
        with tifffile.TiffFile(str(path)) as tf:
            shape = tf.series[0].shape
        return (int(shape[0]), int(shape[1]))
    except Exception:
        _logger.debug("capture shape not readable from tiff metadata: %s", path, exc_info=True)
        return None


def _read_strided(path, step: int):
    """Every ``step``-th pixel of a capture, WITHOUT materialising the full image where possible.

    A whole-slide export is enormous — a real Axioscan bright field here is 9569x27100x3 uint16, a
    1.58 GB file. The previous implementation read it whole (1.56 GB) and then called ``.mean(axis=-1)``
    on it, which allocates a float64 copy of the full frame (a further 2.07 GB) before anything is
    strided down. Attempted from the running app, which already holds that same bright field and its
    fluorescence, that ~3.6 GB spike is what made "Draw Slide Regions" appear to do nothing at all.

    A tiled tiff can be sliced through tifffile's zarr view, which fetches only the tiles a stride
    touches and streams them: measured at 1.0 s and 66 MB peak on that same file. Everything falls
    back to the plain read, which is still cheaper than it was because the channel collapse now
    happens after striding.
    """
    try:
        import tifffile
        import zarr
        with tifffile.TiffFile(str(path)) as tf:
            z = zarr.open(tf.aszarr(level=0), mode="r")
            return np.asarray(z[::step, ::step])
    except Exception:
        _logger.debug("strided tiff read unavailable, falling back to a full read: %s",
                      path, exc_info=True)
    from skimage.io import imread
    return np.asarray(imread(str(path)))[::step, ::step]


def _make_region_viewbox(on_drawn):
    """A pyqtgraph ViewBox whose left-drag draws a NEW region box instead of panning.

    Defined in a factory so pyqtgraph is imported lazily, like every other Qt-heavy import here.
    ``on_drawn(x, y, w, h)`` is called once, on release, with the dragged rectangle in image pixels;
    a drag too small to be deliberate is ignored so a stray click does not litter the image. While
    ``draw_enabled`` is False the box behaves normally and left-drag pans.
    """
    import pyqtgraph as pg
    from qtpy.QtCore import Qt

    class _RegionViewBox(pg.ViewBox):
        MIN_DRAG_PX = 4.0                     # below this it was a click, not a drag

        def __init__(self, **kw):
            super().__init__(**kw)
            self.draw_enabled = True
            self._on_drawn = on_drawn
            self._band = None

        def _rect_from(self, ev):
            p0 = self.mapToView(ev.buttonDownPos())
            p1 = self.mapToView(ev.pos())
            x0, x1 = sorted((float(p0.x()), float(p1.x())))
            y0, y1 = sorted((float(p0.y()), float(p1.y())))
            return x0, y0, x1 - x0, y1 - y0

        def mouseDragEvent(self, ev, axis=None):
            if not self.draw_enabled or ev.button() != Qt.MouseButton.LeftButton:
                super().mouseDragEvent(ev, axis)
                return
            ev.accept()
            x, y, w, h = self._rect_from(ev)
            if ev.isFinish():
                self._clear_band()
                if w >= self.MIN_DRAG_PX and h >= self.MIN_DRAG_PX:
                    self._on_drawn(x, y, w, h)
                return
            if self._band is None:            # live rubber band while the drag is in progress
                self._band = pg.RectROI([x, y], [w, h], movable=False, resizable=False,
                                        pen=pg.mkPen((120, 120, 120), style=Qt.PenStyle.DashLine))
                self._band.setZValue(10)
                self.addItem(self._band)
            else:
                self._band.setPos([x, y]); self._band.setSize([w, h])

        def _clear_band(self):
            if self._band is not None:
                try:
                    self.removeItem(self._band)
                except Exception:
                    _logger.debug("clearing the region rubber band", exc_info=True)
                self._band = None

    return _RegionViewBox()


class _CaptureSplitDialog(QDialog):
    """Draw and name one region per well on a capture preview.

    ``assignments()`` returns ``{well_id: (x, y, w, h)}`` in PARENT pixels. ``validate()`` returns an
    operator-facing reason or ``None``; the dialog refuses to accept while it returns a reason, so an
    unusable split can never be committed.
    """

    def __init__(self, *, image, scale, wells, parent=None, title="Split capture into wells",
                 parent_shape=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self._scale = float(scale)
        self._wells = list(wells)
        self._rows = []            # [(roi_item, well_combo, row_widget)]
        self._image = np.asarray(image)
        # Full-res (rows, cols); when known, regions are clamped to it on the way out.
        self._parent_shape = (None if parent_shape is None
                              else (int(parent_shape[0]), int(parent_shape[1])))
        self._build()

    # --- construction --------------------------------------------------------
    def _build(self):
        outer = QVBoxLayout(self)
        hint = QLabel(
            "<b>Drag a box over the first coverslip</b>, then choose its well below. Drag again for "
            "the next coverslip — each new box copies the size of the one before it, so the "
            "coverslips are framed identically; drag a box by its middle to move it, or by a corner "
            "handle to resize. “Add Region” adds one without dragging. Boxes must not overlap.")
        hint.setWordWrap(True)
        outer.addWidget(hint)

        import pyqtgraph as pg
        self._viewbox = _make_region_viewbox(self._on_box_drawn)
        self._plot = pg.PlotWidget(viewBox=self._viewbox)
        self._plot.setAspectLocked(True)
        self._plot.invertY(True)                         # image row-major: y grows downward
        item = pg.ImageItem(axisOrder="row-major")
        # A strided preview of the capture with no measured levels anywhere in reach, so pyqtgraph's own
        # stretch IS the display rule. Said through setImage rather than through the constructor because
        # the constructor auto-levels silently and the guard cannot tell that apart from an oversight.
        item.setImage(self._image)
        self._plot.addItem(item)
        self._plot.autoRange()
        outer.addWidget(self._plot, 1)

        self._rows_box = QWidget()
        self._rows_layout = QVBoxLayout(self._rows_box)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._rows_box)

        _tools = QWidget()
        _tl = QHBoxLayout(_tools)
        _tl.setContentsMargins(0, 0, 0, 0)
        # Left-drag creates a box, which is what an operator reaches for first. That takes the button
        # away from panning, so make the trade explicit and reversible rather than silent.
        self._chk_drag = QCheckBox("Drag on the image to create a box")
        self._chk_drag.setChecked(True)
        self._chk_drag.setToolTip("On: dragging on the image draws a new region box. "
                                  "Off: dragging pans the image instead. The mouse wheel always zooms.")
        self._chk_drag.toggled.connect(self._on_drag_mode_toggled)
        _tl.addWidget(self._chk_drag, 1)
        add = QPushButton("Add Region")
        add.setToolTip("Add a box without dragging — same size as the last one you drew.")
        add.clicked.connect(lambda: self.add_region())
        _tl.addWidget(add)
        outer.addWidget(_tools)

        self._notice = QLabel("")
        self._notice.setWordWrap(True)
        self._notice.setStyleSheet("color:#6B5A1E; background:#FBF3DD; padding:5px 8px;"
                                   " border-radius:4px;")
        self._notice.setVisible(False)
        outer.addWidget(self._notice)

        self._buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                         | QDialogButtonBox.StandardButton.Cancel)
        self._buttons.accepted.connect(self._on_accept)
        self._buttons.rejected.connect(self.reject)
        outer.addWidget(self._buttons)
        self._refresh_notice()

    # --- regions -------------------------------------------------------------
    def _on_drag_mode_toggled(self, checked):
        self._viewbox.draw_enabled = bool(checked)

    def _on_box_drawn(self, x, y, w, h):
        """A box the operator dragged on the image, in display pixels.

        Clamped to the image here rather than only on the way out: a drag that starts off the edge of
        the picture produces a negative origin, and while ``_clamp_to_parent`` would trim the
        committed region, the box left on screen would still show the untrimmed rectangle — so what
        the operator saw would not be what was saved.
        """
        ih, iw = (float(v) for v in self._image.shape[:2])
        x0, y0 = max(0.0, float(x)), max(0.0, float(y))
        x1, y1 = min(iw, float(x) + float(w)), min(ih, float(y) + float(h))
        if x1 - x0 <= 0 or y1 - y0 <= 0:
            return                              # dragged entirely outside the image
        self.add_region(rect=(x0, y0, x1 - x0, y1 - y0))

    def _last_size(self):
        """``(w, h)`` of the most recently added box, or ``None``.

        Coverslips on one slide are the same piece of glass, so once the operator has framed the
        first, every other box should start out that size — this is the "add the same sized squares
        in the other regions" the operator asked for. Taken from the LIVE ROI, so resizing the first
        box before adding the second carries the resize over.
        """
        if not self._rows:
            return None
        size = self._rows[-1][0].size()
        return float(size[0]), float(size[1])

    def _placed_rects(self):
        return [(float(r[0].pos()[0]), float(r[0].pos()[1]),
                 float(r[0].size()[0]), float(r[0].size()[1])) for r in self._rows]

    def _free_spot(self, bw, bh, existing):
        """The topmost-leftmost position where a ``bw``x``bh`` box clears everything already drawn,
        or ``None`` if the image has no room for it at that size.

        Candidates are taken from the EDGES of the boxes already placed, not from a lattice anchored
        at the origin. A lattice steps by the box width from the corner, so if the operator dragged
        their first box a little inside the margin every later slot is offset by that same amount:
        the next candidate lands a couple of pixels inside the first box, is rejected, and the search
        skips a perfectly good gap beside it — which made a third coverslip box shrink to half size
        on a slide with room for three. Anchoring to "just past the right edge of what is there"
        packs them the way the coverslips actually sit.
        """
        h, w = (float(v) for v in self._image.shape[:2])
        gap = max(2.0, min(bw, bh) * 0.05)
        xs = sorted({gap, max(0.0, w - bw)} | {e[0] + e[2] + gap for e in existing})
        ys = sorted({gap, max(0.0, h - bh)} | {e[1] + e[3] + gap for e in existing})
        for y in ys:
            if y < 0.0 or y + bh > h + 1e-6:
                continue
            for x in xs:
                if x < 0.0 or x + bw > w + 1e-6:
                    continue
                if not any(_rectangles_overlap((x, y, bw, bh), e) for e in existing):
                    return (x, y)
        return None

    def _default_rect(self):
        """A fresh box the size of the last one, placed where it does NOT overlap what is drawn.

        Two earlier attempts at this were wrong, both in ways that produced an overlapping split.
        The original stepped by HALF a side, so three "Add Region" clicks gave three 50%-overlapping
        boxes. Replacing that with a fixed grid then failed on the real slide: a box copied from a
        coverslip is nearly as tall as the preview (431 of 479 px), so only two fit per row, and the
        third wrapped to a second row that could not fit, clamped back to the top and landed on top
        of the first. Search for a genuinely free position instead of computing one, and shrink the
        box only if the image truly has no room — the search naturally lays boxes out across the
        width, which is how coverslips sit on a slide.
        """
        h, w = (float(v) for v in self._image.shape[:2])
        last = self._last_size()
        if last is None:
            side = min(max(8.0, min(h, w) * 0.3), w, h)
            bw = bh = side
        else:
            bw, bh = min(float(last[0]), w), min(float(last[1]), h)
        bw, bh = max(8.0, bw), max(8.0, bh)
        existing = self._placed_rects()
        for shrink in (1.0, 0.75, 0.5, 0.35, 0.25):
            cw, ch = max(8.0, bw * shrink), max(8.0, bh * shrink)
            spot = self._free_spot(cw, ch, existing)
            if spot is not None:
                return (spot[0], spot[1], cw, ch)
        return (0.0, 0.0, bw, bh)          # genuinely no room; validate() will say so

    def add_region(self, rect=None, well_id=None):
        """Add a draggable region. ``rect`` is in DISPLAY pixels; a default is placed inside the
        image so a fresh region is always visible and never lands off-canvas."""
        import pyqtgraph as pg
        from qtpy.QtCore import QRectF
        h, w = self._image.shape[:2]
        if rect is None:
            rect = self._default_rect()
        color = _REGION_COLORS[len(self._rows) % len(_REGION_COLORS)]
        # maxBounds pins the box inside the image: a box dragged off the edge used to commit fine and
        # then raise out of apply_roi at "Save Slide Wells", AFTER the whole slide had been segmented.
        roi = pg.RectROI([rect[0], rect[1]], [rect[2], rect[3]], pen=color,
                         maxBounds=QRectF(0, 0, float(w), float(h)))
        self._plot.addItem(roi)
        roi.sigRegionChanged.connect(self._refresh_notice)

        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        # Each box gets its own colour, echoed here, so a row can be matched to a box on the image —
        # with every box the same colour the only cue was creation order.
        lbl = QLabel("")
        row._region_label = lbl                     # noqa: SLF001 - renumbered by _renumber_rows
        row._region_color = color
        rl.addWidget(lbl)
        combo = QComboBox()
        combo.addItem("(choose a well)", "")
        for wid in self._wells:
            combo.addItem(wid, wid)
        if well_id:
            idx = combo.findData(well_id)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        combo.wheelEvent = lambda e: e.ignore()
        rl.addWidget(combo, 1)
        remove = QPushButton("Remove")
        remove.clicked.connect(lambda _=False, r=roi, wdg=row: self._remove_region(r, wdg))
        rl.addWidget(remove)
        self._rows_layout.addWidget(row)
        self._rows.append((roi, combo, row))
        self._renumber_rows()
        self._refresh_notice()
        return roi

    def _renumber_rows(self):
        """Re-label every row from its CURRENT position. Labels used to be stamped once at creation,
        so removing a row left a gap and the next Add produced a duplicate number (Region 2, 3, 3)."""
        for i, (_roi, _combo, row) in enumerate(self._rows, start=1):
            lbl = getattr(row, "_region_label", None)
            if lbl is None:
                continue
            r, g, b = getattr(row, "_region_color", (255, 170, 0))
            lbl.setText(f'<span style="color:rgb({r},{g},{b}); font-size:15px;">&#9632;</span> '
                        f'Region {i} &#8594;')

    def _remove_region(self, roi, row_widget):
        self._rows = [r for r in self._rows if r[0] is not roi]
        try:
            self._plot.removeItem(roi)
        except Exception:
            _logger.debug("removing a capture region item", exc_info=True)
        row_widget.setParent(None)
        self._renumber_rows()
        self._refresh_notice()

    def _display_rects(self):
        out = []
        for roi, combo, _row in self._rows:
            pos, size = roi.pos(), roi.size()
            out.append((combo.currentData() or "", (float(pos[0]), float(pos[1]),
                                                    float(size[0]), float(size[1]))))
        return out

    def _clamp_to_parent(self, roi):
        """Trim a parent-frame region to the image. ``display_to_parent`` ceils the far edge outward
        so an edge cell is never lost, which can push the window a few pixels past the real extent —
        and ``well_source.apply_roi`` refuses an out-of-bounds window, far downstream. Clamping keeps
        the outward rounding everywhere it is safe and only gives it back at the image border."""
        if self._parent_shape is None:
            return roi
        rows, cols = self._parent_shape
        x, y, w, h = (int(v) for v in roi)
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(cols, x + w), min(rows, y + h)
        return (x0, y0, max(0, x1 - x0), max(0, y1 - y0))

    def assignments(self) -> dict:
        """``{well_id: (x, y, w, h)}`` in PARENT pixels — unnamed regions are skipped."""
        return {wid: self._clamp_to_parent(display_to_parent(rect, self._scale))
                for wid, rect in self._display_rects() if wid}

    # --- validation ----------------------------------------------------------
    def validate(self):
        """An operator-facing reason the split cannot be committed, or ``None``."""
        named = [wid for wid, _r in self._display_rects() if wid]
        if not self._rows:
            return "Add a region for each well in this capture."
        if len(named) != len(self._rows):
            return "Every region needs a well — choose one for each, or remove it."
        if len(set(named)) != len(named):
            dupes = sorted({w for w in named if named.count(w) > 1})
            return f"Each well can only appear once; {', '.join(dupes)} is used more than once."
        # Overlap used to be caught only by assign_regions, AFTER this dialog had closed — the commit
        # was refused, the dialog was gone, and every box the operator had drawn was lost, because the
        # next attempt opens an empty dialog. Refuse here instead, while the boxes still exist.
        placed = self.assignments()
        # A box clamped to nothing (dragged off the slide, or a preview/parent mismatch) survives the
        # overlap check — _rectangles_overlap reports a zero-area rect as overlapping, so it would be
        # blamed on the wrong thing — and is only refused by well_source.apply_roi far downstream, at
        # "Save Slide Wells", after the slide has been segmented.
        empty = sorted(w for w, (_x, _y, ww, hh) in placed.items() if ww <= 0 or hh <= 0)
        if empty:
            return (f"The box for {', '.join(empty)} covers none of the slide — drag it back over "
                    f"the coverslip.")
        items = sorted(placed.items())
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                (well_i, roi_i), (well_j, roi_j) = items[i], items[j]
                if _rectangles_overlap(roi_i, roi_j):
                    return (f"The boxes for {well_i} and {well_j} overlap — a cell in the shared area "
                            f"would be counted into both wells. Drag them apart.")
        return None

    def _refresh_notice(self):
        note = region_size_notice(dict(enumerate(r for _w, r in self._display_rects())))
        self._notice.setText(note or "")
        self._notice.setVisible(bool(note))

    def _on_accept(self):
        reason = self.validate()
        if reason:
            self._notice.setText(reason)
            self._notice.setVisible(True)
            return                                  # refuse to close on an unusable split
        self.accept()
