"""The label a file row shows its file name in: it never forces the fixed-width side panel wider.

Targeting Setup's left column is a fixed-width scroll area with no horizontal scroll bar (``_SIDE_PANEL_W``).
A plain word-wrapping QLabel cannot break a file name that has no spaces (Keyence exports are named like
``HDF7_2D_26_Fluorescence_Green.tif``), so its minimum width is the whole name. Beside a "Show" checkbox and
a Remove button that made the column wider than the panel, cutting off Remove and the right edge of every
control below it, with no way to scroll to them.

A name that does not fit is drawn shortened in the middle (the start and the extension stay readable) and
the full name is the label's tooltip. ``text()`` is always the full name, so nothing that reads it changes.
Text with spaces (a status sentence such as "File not found — add it again") is an ordinary word-wrapping
label.
"""
from __future__ import annotations

from qtpy.QtCore import QSize, Qt
from qtpy.QtGui import QPainter
from qtpy.QtWidgets import QLabel


class FileNameLabel(QLabel):
    """A QLabel for one file name: shortened in the middle when it does not fit, never wider than its row."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self.setText(text)            # the C++ constructor would bypass setText, and with it the tooltip

    def setText(self, text):  # noqa: N802 (Qt API name)
        super().setText(text)
        self.setToolTip(text if self._is_name() else "")

    def _is_name(self) -> bool:
        """A single unbreakable word — the case word wrap cannot fit."""
        text = self.text()
        return bool(text) and not any(ch.isspace() for ch in text)

    def minimumSizeHint(self):  # noqa: N802 (Qt API name)
        hint = super().minimumSizeHint()
        return QSize(0, hint.height()) if self._is_name() else hint

    def paintEvent(self, event):  # noqa: N802 (Qt API name)
        if not self._is_name():
            super().paintEvent(event)
            return
        rect = self.contentsRect()
        shown = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, rect.width())
        painter = QPainter(self)
        try:
            # Through the style, so the row's stylesheet colour (black, orange, gray) still applies.
            self.style().drawItemText(painter, rect, int(self.alignment()), self.palette(), self.isEnabled(),
                                      shown, self.foregroundRole())
        finally:
            painter.end()
