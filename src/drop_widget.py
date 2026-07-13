"""Drag-and-drop QWidget for image-file drops.

Extracted VERBATIM (Track B / B2.1) from napari_explorer.main(), where it was the main-local class
``_DropWidget``. It is the central content of the Targeting Setup dock; the drop handler is injected via
``__init__(on_drop=...)`` so the class captures no main() state. main() imports it as
``from drop_widget import _DropWidget``.

The leading underscore in the class name is LOAD-BEARING: this class is the central widget of the
Targeting Setup dock, so its ``__name__`` appears as the root of the window's accessibility-tree GUI golden
(``gui_golden/targeting_setup.tree.txt`` -> ``_DropWidget [WxH]``). Renaming it changes that golden, so the
name is kept byte-identical to the original main-local class.
"""
from qtpy.QtWidgets import QWidget


class _DropWidget(QWidget):
    """Plain QWidget that accepts image file drops. Used as the central
    content of the Targeting Setup *dock* (we no longer pop a separate
    QMainWindow, so the drop handling lives on the docked widget itself)."""
    def __init__(self, on_drop, *a, **kw):
        super().__init__(*a, **kw)
        self.setAcceptDrops(True)
        self._on_drop = on_drop

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for url in e.mimeData().urls():
            p = url.toLocalFile()
            if p.lower().endswith((".tif", ".tiff", ".png", ".bmp")):
                self._on_drop(p)
                break
