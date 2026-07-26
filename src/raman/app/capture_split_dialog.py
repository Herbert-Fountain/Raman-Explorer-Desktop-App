"""capture_split_dialog.py — draw one region per well on a shared multi-well capture.

The Qt half of the capture workflow (multi-well design §9); the coordinate and assignment rules live
in the Qt-free :mod:`raman.session.capture_split`. The operator sees the whole capture, drags a
rectangle over each well, and names it. Regions are freely sized (design D6) with a notice when they
differ, never a refusal.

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
from raman.session.capture_split import display_to_parent, region_size_notice

_logger = _get_logger("capture_split")

#: Longest edge of the preview. Large enough to place a well accurately, small enough that a big
#: mosaic still pans smoothly.
PREVIEW_MAX_EDGE = 1400


def load_capture_preview(path, max_edge: int = PREVIEW_MAX_EDGE):
    """``(preview_array, scale)`` for a capture image — strided down for display.

    ``scale`` is the factor that converts a display coordinate back to a parent pixel, which is what
    :func:`~raman.session.capture_split.display_to_parent` needs. Returns 1.0 for an image already
    small enough, so the conversion is a no-op rather than a special case.
    """
    from skimage.io import imread
    img = np.asarray(imread(str(path)))
    if img.ndim == 3:                      # collapse an RGB export the way the BF loader does
        img = img.mean(axis=-1)
    longest = max(img.shape[0], img.shape[1])
    step = 1 if longest <= max_edge else int(np.ceil(longest / float(max_edge)))
    return np.ascontiguousarray(img[::step, ::step]).astype(np.float32, copy=False), float(step)


class _CaptureSplitDialog(QDialog):
    """Draw and name one region per well on a capture preview.

    ``assignments()`` returns ``{well_id: (x, y, w, h)}`` in PARENT pixels. ``validate()`` returns an
    operator-facing reason or ``None``; the dialog refuses to accept while it returns a reason, so an
    unusable split can never be committed.
    """

    def __init__(self, *, image, scale, wells, parent=None, title="Split capture into wells"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self._scale = float(scale)
        self._wells = list(wells)
        self._rows = []            # [(roi_item, well_combo, row_widget)]
        self._image = np.asarray(image)
        self._build()

    # --- construction --------------------------------------------------------
    def _build(self):
        outer = QVBoxLayout(self)
        hint = QLabel("Drag a rectangle over each well, then name it. Regions may be different "
                      "sizes — frame each well to fit what is actually in it.")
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
    def add_region(self, rect=None, well_id=None):
        """Add a draggable region. ``rect`` is in DISPLAY pixels; a default is placed inside the
        image so a fresh region is always visible and never lands off-canvas."""
        import pyqtgraph as pg
        h, w = self._image.shape[:2]
        if rect is None:
            n = len(self._rows)
            side = max(8.0, min(h, w) * 0.3)
            rect = (min(w - side, 10 + n * side * 0.5), min(h - side, 10.0), side, side)
        roi = pg.RectROI([rect[0], rect[1]], [rect[2], rect[3]], pen=(255, 170, 0))
        roi.addScaleHandle([1, 1], [0, 0])
        self._plot.addItem(roi)
        roi.sigRegionChanged.connect(self._refresh_notice)

        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(QLabel(f"Region {len(self._rows) + 1} →"))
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
        self._refresh_notice()
        return roi

    def _remove_region(self, roi, row_widget):
        self._rows = [r for r in self._rows if r[0] is not roi]
        try:
            self._plot.removeItem(roi)
        except Exception:
            _logger.debug("removing a capture region item", exc_info=True)
        row_widget.setParent(None)
        self._refresh_notice()

    def _display_rects(self):
        out = []
        for roi, combo, _row in self._rows:
            pos, size = roi.pos(), roi.size()
            out.append((combo.currentData() or "", (float(pos[0]), float(pos[1]),
                                                    float(size[0]), float(size[1]))))
        return out

    def assignments(self) -> dict:
        """``{well_id: (x, y, w, h)}`` in PARENT pixels — unnamed regions are skipped."""
        return {wid: display_to_parent(rect, self._scale)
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
