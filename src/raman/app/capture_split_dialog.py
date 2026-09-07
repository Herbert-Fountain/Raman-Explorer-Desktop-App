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
    _rectangles_overlap,      # the ONE overlap rule; assign_regions refuses on the same predicate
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
    from skimage.io import imread
    img = np.asarray(imread(str(path)))
    if img.ndim == 3:                      # collapse an RGB export the way the BF loader does
        img = img.mean(axis=-1)
    parent_shape = (int(img.shape[0]), int(img.shape[1]))
    longest = max(img.shape[0], img.shape[1])
    step = 1 if longest <= max_edge else int(np.ceil(longest / float(max_edge)))
    return (np.ascontiguousarray(img[::step, ::step]).astype(np.float32, copy=False),
            float(step), parent_shape)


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
        # The old wording said "drag a rectangle over each well", but dragging on the image only pans
        # the view — a box can ONLY be created with the button below, which the text never named. That
        # left a first-time operator on an empty canvas with nothing working.
        hint = QLabel("Click <b>“Add Region”</b> below once per coverslip, then drag each coloured "
                      "box over its coverslip and choose that coverslip's well — each box's colour "
                      "matches its row. Drag a box by its middle to move it, or by a corner handle "
                      "to resize. Boxes may be different sizes — frame each coverslip to fit what is "
                      "actually in it. Boxes must not overlap.")
        hint.setWordWrap(True)
        outer.addWidget(hint)

        import pyqtgraph as pg
        self._plot = pg.PlotWidget()
        self._plot.setAspectLocked(True)
        self._plot.invertY(True)                         # image row-major: y grows downward
        item = pg.ImageItem(self._image, axisOrder="row-major")
        self._plot.addItem(item)
        self._plot.autoRange()
        outer.addWidget(self._plot, 1)

        self._rows_box = QWidget()
        self._rows_layout = QVBoxLayout(self._rows_box)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._rows_box)

        add = QPushButton("Add Region")
        add.clicked.connect(lambda: self.add_region())
        outer.addWidget(add)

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
    def _default_rect(self):
        """A fresh box placed so it does NOT overlap the boxes already on the image.

        The previous default stepped by half a side, so three clicks of "Add Region" produced three
        boxes overlapping by 50% each — and overlap was not detected until after the dialog closed,
        which threw away every box the operator had drawn. Step by a full side plus a gap instead,
        wrapping onto a new row at the image edge, so the naive "click once per coverslip, assign,
        press OK" path is valid before anything is dragged.
        """
        h, w = (float(v) for v in self._image.shape[:2])
        side = min(max(8.0, min(h, w) * 0.3), w, h)
        gap = side * 0.1
        step = side + gap
        per_row = max(1, int((w - gap) // step)) if step > 0 else 1
        n = len(self._rows)
        x = min(gap + (n % per_row) * step, max(0.0, w - side))
        y = min(gap + (n // per_row) * step, max(0.0, h - side))
        return (x, y, side, side)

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
