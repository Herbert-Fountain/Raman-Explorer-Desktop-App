"""well_compare_dialog.py — look at several wells side by side.

The Qt half; the pooling and the comparability verdict live in the Qt-free
:mod:`raman.session.well_compare`. Only one well is ever resident in memory, so this reads the small
per-well **view records** written when a well is left — it never materialises a well, and opening six
of them costs megabytes rather than tens of gigabytes.

The design decision that matters here is that **the verdict leads**. Putting two images next to each
other implies they are comparable whether or not they are, so the banner across the top says plainly
whether these wells share an exposure — and, when they do but their illumination correction was fitted
per crop, that the between-well difference has not actually been removed. The pictures come second.

Built with the compare RESULT injected, so it renders headless with no files on disk.
"""
from __future__ import annotations

import numpy as np
from qtpy.QtCore import Qt
from qtpy.QtWidgets import (
    QDialog,
    QDialogButtonBox,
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


def _pixmap(arr, max_edge=_THUMB_MAX):
    """A grayscale ndarray → QPixmap, contrast-stretched on its own 2–98 percentiles.

    Each well is stretched independently because these are thumbnails for orientation, not
    measurements — the numbers under them come from the per-cell table, never from these pixels. A
    shared stretch would make the pictures look quantitative, which they are not.
    """
    from qtpy.QtGui import QImage, QPixmap
    a = np.asarray(arr, dtype=np.float32)
    if a.size == 0:
        return QPixmap()
    lo, hi = float(np.percentile(a, 2)), float(np.percentile(a, 98))
    if hi <= lo:
        hi = lo + 1.0
    norm = np.clip((a - lo) / (hi - lo), 0.0, 1.0)
    buf = np.ascontiguousarray((norm * 255).astype(np.uint8))
    h, w = buf.shape[:2]
    img = QImage(buf.data, w, h, w, QImage.Format.Format_Grayscale8).copy()
    return QPixmap.fromImage(img).scaled(max_edge, max_edge, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation)


class WellCompareView(QWidget):
    """Side-by-side wells with the comparability verdict on top.

    A plain widget rather than a dialog, so the comparison can sit in a TAB beside Parameters and
    Gate and counts — which is where it belongs: comparing wells is a thing the operator returns to
    while working, not a one-shot answer to dismiss. The dialog below is kept as a thin shell for
    any caller that still wants it in a window.

    ``result_dict`` is :func:`raman.session.well_compare.compare_wells` output. ``images`` maps a
    well id to ``{"bf": array, "fl": array|None}``; omit it and only the numbers are shown.
    """

    def __init__(self, result_dict, *, images=None, parent=None):
        super().__init__(parent)
        self._result = result_dict or {}
        self._images = images or {}
        self._build()

    def _build(self):
        outer = QVBoxLayout(self)
        self._banner = QLabel()
        self._banner.setWordWrap(True)
        outer.addWidget(self._banner)
        self._apply_banner()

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
    def _apply_banner(self):
        verdict = self._result.get("comparability") or {}
        text = verdict.get("reason", "")
        caveat = verdict.get("caveat")
        if caveat:
            text = f"{text}  {caveat}"
        ok = bool(verdict.get("comparable")) and not caveat
        bg, fg, bd = _OK if ok else _WARN
        self._banner.setText(text)
        self._banner.setStyleSheet(
            f"background:{bg}; color:{fg}; border:1px solid {bd}; border-radius:4px;"
            f" padding:8px 10px; font-size:12px;")

    def banner_text(self):
        """The verdict as shown — a read-only surface for tests and diagnostics."""
        return self._banner.text()

    def _ratio_text(self):
        ratio = self._result.get("ratio")
        wells = self._result.get("wells") or []
        if ratio is None or len(wells) != 2:
            return ""
        verdict = self._result.get("comparability") or {}
        line = (f"{wells[1]['well_id']} / {wells[0]['well_id']} median fluorescence = "
                f"{ratio:.2f}×")
        if not verdict.get("comparable"):
            line += "  — descriptive only; these wells were not imaged together."
        return line

    def ratio_text(self):
        return self._ratio_lbl.text()

    # --- one well -------------------------------------------------------------
    def _well_column(self, well):
        col = QWidget()
        v = QVBoxLayout(col)
        v.setSpacing(4)
        title = QLabel(well["well_id"])
        title.setStyleSheet("font-size:15px; font-weight:600;")
        v.addWidget(title)

        imgs = self._images.get(well["well_id"]) or {}
        for key, caption in (("bf", "Bright field"), ("fl", "Fluorescence")):
            arr = imgs.get(key)
            if arr is None:
                continue
            lbl = QLabel()
            lbl.setPixmap(_pixmap(arr))
            lbl.setToolTip(f"{caption} — {well['well_id']}")
            v.addWidget(lbl)
            cap = QLabel(caption)
            cap.setStyleSheet("color:#6E6E74; font-size:11px;")
            v.addWidget(cap)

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


class _WellCompareDialog(QDialog):
    """A window around :class:`WellCompareView`, for callers that want the comparison in a dialog."""

    def __init__(self, result_dict, *, images=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Compare Wells")
        outer = QVBoxLayout(self)
        self.view = WellCompareView(result_dict, images=images, parent=self)
        outer.addWidget(self.view, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        outer.addWidget(buttons)
