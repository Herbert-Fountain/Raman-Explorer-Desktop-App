"""The app's own Open window: an experiment is ONE item, picked with one gesture (Herb, 2026-10-19).

Herb: "I want to be able to select one folder and the data is loaded. I do not want to have to go into one
folder and select a sub folder to load the data." The native Windows open-file dialog cannot open a FOLDER,
so until now an experiment was picked through the ``experiment.json`` inside it. This window lists every
experiment folder as one item (its own icon, Type "Experiment", no way into it) beside the older single-file
experiments, the ``.zip`` sessions (Type "Experiment (single file)"), and ordinary folders to browse through.
Herb, 2026-10-20: experiments and sessions are both called experiments, so nothing in this window says
"session".

Gestures. Double-click, Enter or Open on either kind of experiment returns it; the same gestures on an
ordinary folder go into it and the window stays open. Backspace and Alt+Up go to the parent folder, Esc
cancels, typing jumps to a name. A path typed or pasted into the box opens the experiment it is in (or the
single-file experiment it names), or goes into it if it is an ordinary folder.

Why not Qt's own non-native file dialog (measured on PySide6 6.11, 2026-10-19): with default options its
Delete key removes the selected file permanently after Qt's own C++ confirm box; its message boxes cannot
be driven by the test harness; and its Directory mode jams when a folder and a file are listed together
(the 2026-10-10 notebook entry). Why Enter is handled here and not by the button box: a QDialogButtonBox
makes its Open button the dialog's default when shown, so Enter on an ordinary folder would both go into it
AND close the window.

``dialogs.get_experiment_or_session`` is the one seam callers use and tests replace. The class is built once
and cached (:func:`dialog_class`), because ``gui_flows.ModalDriver`` patches ``exec`` on the class it is handed;
:meth:`OpenPickerDialog.picked` reads LIVE widget state, because a driven dialog is never shown or accepted.
"""
from __future__ import annotations

import os

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("raman.app")

#: The window title (Title Case, the house rule for dialog titles).
TITLE = "Open Experiment"
#: The one line under the list.
HINT = "Experiments (.rexp) open as one item. Older single-file experiments (.zip) are listed too."
#: The Type column for an older single-file experiment (a ``.zip`` session bundle).
SINGLE_FILE_TYPE = "Experiment (single file)"
#: The first shortcut down the left: the folder where experiments are saved (on disk it keeps its name).
PLACE_LABEL = "Experiments"
#: The path box's placeholder.
PATH_PLACEHOLDER = "Or type or paste the path of an experiment"
#: Set True to make :func:`ask` return "" without showing anything (tests that must not see the window).
ASK_DISABLED = False

_CLASS = None
_ICON = None


def _experiment_icon():
    """An experiment's icon: drawn, not shipped (the house rule — no asset files). A folder with a well."""
    global _ICON
    if _ICON is None:
        from qtpy.QtCore import QRectF, Qt
        from qtpy.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
        pm = QPixmap(32, 32)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2f6db5"))
        p.drawRoundedRect(QRectF(3, 6, 12, 6), 2, 2)
        p.drawRoundedRect(QRectF(3, 9, 26, 19), 3, 3)
        p.setPen(QPen(QColor("white"), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(11, 13, 10, 10))
        p.end()
        _ICON = QIcon(pm)
    return _ICON


def places(sessions_dir: str) -> list[tuple[str, str]]:
    """The shortcuts down the left: the experiments folder (``sessions_dir``), then Desktop / Downloads /
    Documents where they really are (here they live in OneDrive, so they come from QStandardPaths, never
    ``~/Desktop``), then the local volumes that are ready. Network volumes are left out: listing one that is
    offline would freeze the window."""
    from qtpy.QtCore import QStandardPaths, QStorageInfo
    from raman.app.open_target import is_network
    out = []
    if sessions_dir:
        out.append((PLACE_LABEL, str(sessions_dir)))
    for label, where in (("Desktop", QStandardPaths.StandardLocation.DesktopLocation),
                         ("Downloads", QStandardPaths.StandardLocation.DownloadLocation),
                         ("Documents", QStandardPaths.StandardLocation.DocumentsLocation)):
        path = QStandardPaths.writableLocation(where)
        if path and os.path.isdir(path):
            out.append((label, os.path.normpath(path)))
    for vol in QStorageInfo.mountedVolumes():
        try:
            if not (vol.isValid() and vol.isReady()):
                continue
            root = os.path.normpath(vol.rootPath())
            if is_network(root):
                continue
            name = vol.displayName() or root
            out.append((root if name == root else f"{name} ({root})", root))
        except Exception:
            _logger.debug("a volume could not be listed in the Open window", exc_info=True)
    return out


def dialog_class():
    """The picker class, built once (``ModalDriver`` patches ``exec`` on the class object it is handed)."""
    global _CLASS
    if _CLASS is None:
        _CLASS = _build_dialog_class()
    return _CLASS


def ask(owner, *, start_dir: str = "", sessions_dir: str = "") -> str:
    """Show the Open window and return what was picked — an experiment folder or a single-file experiment
    (a ``.zip`` session) — or ""."""
    from qtpy.QtWidgets import QApplication, QDialog
    from raman.app import dialogs
    if ASK_DISABLED or QApplication.instance() is None:
        return ""
    dlg = dialog_class()(dialogs.main_parent(owner), start_dir=start_dir or sessions_dir,
                         places=places(sessions_dir))
    dialogs.style_dialog(dlg, owner)
    try:
        if dlg.exec_() != QDialog.DialogCode.Accepted:
            return ""
        return dlg.picked()
    finally:
        dlg.deleteLater()


def _build_dialog_class():
    from qtpy.QtCore import QDir, QEvent, QModelIndex, Qt
    from qtpy.QtWidgets import (QDialog, QDialogButtonBox, QFileSystemModel, QHBoxLayout, QLabel, QLineEdit,
                                QListWidget, QListWidgetItem, QToolButton, QTreeView, QVBoxLayout)
    from raman.app import open_target as _ot
    from raman.app.open_target import SESSION_SUFFIX, enclosing_experiment, is_experiment_dir
    from raman.session.experiment_store import PARTIAL_SUFFIX

    _TYPE_COLUMN = 2                    # QFileSystemModel: Name, Size, Type, Date Modified

    class _Model(QFileSystemModel):
        """Read-only file model in which an experiment folder is a leaf with its own icon and Type."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self.network = False        # True while the listed folder is on a network root
            self._kinds = {}            # folder path -> is it an experiment (cached; one stat each)
            self.setReadOnly(True)
            self.setFilter(QDir.Filter.AllDirs | QDir.Filter.Files | QDir.Filter.NoDotAndDotDot)
            self.setNameFilters([f"*{SESSION_SUFFIX}"])
            self.setNameFilterDisables(False)

        def is_experiment(self, index) -> bool:
            if not index.isValid() or not self.isDir(index):
                return False
            path = self.filePath(index)
            if path not in self._kinds:
                # On a network root nothing is classified while listing (each check is a stat that can
                # stall on an offline share); such a folder opens through the path box or Open instead.
                self._kinds[path] = False if self.network else is_experiment_dir(path)
            return self._kinds[path]

        def is_session(self, index) -> bool:
            return (index.isValid() and not self.isDir(index)
                    and self.fileName(index).lower().endswith(SESSION_SUFFIX))

        def hasChildren(self, parent=QModelIndex()):
            if parent.isValid() and self.is_experiment(parent):
                return False
            return super().hasChildren(parent)

        def canFetchMore(self, parent):
            if parent.isValid() and self.is_experiment(parent):
                return False
            return super().canFetchMore(parent)

        def data(self, index, role=Qt.ItemDataRole.DisplayRole):
            if index.isValid():
                first = index.sibling(index.row(), 0)
                if index.column() == 0 and role == Qt.ItemDataRole.DecorationRole and self.is_experiment(first):
                    return _experiment_icon()
                if index.column() == _TYPE_COLUMN and role == Qt.ItemDataRole.DisplayRole:
                    if self.is_experiment(first):
                        return "Experiment"
                    if self.is_session(first):
                        return SINGLE_FILE_TYPE
            return super().data(index, role)

    class OpenPickerDialog(QDialog):
        """File ▸ Open Experiment. See the module docstring."""

        def __init__(self, parent=None, *, start_dir: str = "", places=()):
            super().__init__(parent)
            self.setObjectName("open_picker")
            self.setWindowTitle(TITLE)
            self.setModal(True)
            self._cwd = ""
            self._pending_select = ""
            self._model = _Model(self)

            self._places = QListWidget()
            self._places.setObjectName("places")
            self._places.setMaximumWidth(220)
            for label, path in places:
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, path)
                item.setToolTip(path)
                self._places.addItem(item)
            self._places.itemClicked.connect(self._go_to_place)

            self._up = QToolButton()
            self._up.setObjectName("up")
            self._up.setText("Up")
            self._up.setToolTip("The folder above (Backspace)")
            self._up.clicked.connect(self._go_up)
            self._where = QLabel()
            self._where.setObjectName("where")
            self._where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

            self._view = QTreeView()
            self._view.setObjectName("view")
            self._view.setModel(self._model)
            self._view.setRootIsDecorated(False)
            self._view.setItemsExpandable(False)
            self._view.setSortingEnabled(True)
            self._view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
            self._view.setSelectionMode(QTreeView.SelectionMode.SingleSelection)
            self._view.header().moveSection(_TYPE_COLUMN, 1)        # Name, Type, Size, Date
            self._view.setColumnWidth(0, 340)
            self._view.doubleClicked.connect(self._activate)
            self._view.selectionModel().currentChanged.connect(self._on_current)

            self._path = QLineEdit()
            self._path.setObjectName("path")
            self._path.setPlaceholderText(PATH_PLACEHOLDER)
            self._hint = QLabel(HINT)
            self._hint.setObjectName("hint")
            self._hint.setWordWrap(True)

            self._buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open
                                             | QDialogButtonBox.StandardButton.Cancel)
            self._buttons.setObjectName("buttons")
            self._buttons.accepted.connect(self._open_clicked)
            self._buttons.rejected.connect(self.reject)

            top = QHBoxLayout()
            top.addWidget(self._up)
            top.addWidget(self._where, 1)
            right = QVBoxLayout()
            right.addLayout(top)
            right.addWidget(self._view, 1)
            right.addWidget(self._path)
            body = QHBoxLayout()
            body.addWidget(self._places)
            body.addLayout(right, 1)
            outer = QVBoxLayout(self)
            outer.addLayout(body, 1)
            outer.addWidget(self._hint)
            outer.addWidget(self._buttons)
            self.resize(900, 520)

            self._model.directoryLoaded.connect(self._on_loaded)
            self._model.rowsInserted.connect(self._hide_partial_rows)
            for w in (self._view, self._path, self._places):
                w.installEventFilter(self)
            self.set_directory(start_dir or os.path.expanduser("~"))

        # ---- the public surface (also what the harness drives) ----------------------------------

        def current_directory(self) -> str:
            return self._cwd

        def set_directory(self, path) -> None:
            """List ``path`` (an ordinary folder)."""
            path = os.path.abspath(str(path))
            if not os.path.isdir(path):
                return
            self._cwd = path
            self._model.network = _ot.is_network(path)
            # The previous folder's selection must not survive into this one: in a folder that lists
            # nothing, Enter opened the experiment selected before, which was no longer on screen.
            self._view.selectionModel().clearSelection()
            self._view.setCurrentIndex(QModelIndex())
            self._view.setRootIndex(self._model.setRootPath(path))
            self._where.setText(path)
            self._path.clear()
            self._hide_partial_rows(self._view.rootIndex(), 0, self._model.rowCount(self._view.rootIndex()))

        def select_path(self, path) -> bool:
            """Go to ``path``'s folder and select it (the box shows it at once; the row once it is listed).
            True when ``path`` exists."""
            target = os.path.abspath(str(path))
            self.set_directory(os.path.dirname(target))
            self._pending_select = target
            self._path.setText(target)
            self._select_pending()
            return os.path.exists(target)

        def picked(self) -> str:
            """What Open would return now — the experiment the box's path is in, or the single-file
            experiment it names — else "". Read from the live box, never from anything set on accept."""
            typed = self._typed_path()
            if not typed:
                return ""
            if _ot.is_network(typed):
                # Not touched here: one stat of an offline share took 21 s on the GUI thread. The open
                # route classifies it off that thread and says what it is.
                return typed
            is_zip = os.path.isfile(typed) and typed.lower().endswith(SESSION_SUFFIX)
            outer = enclosing_experiment(typed)
            if outer and not (is_zip and not _ot.is_experiments_own_bundle(outer, typed)):
                return outer
            if is_zip:
                return typed
            return ""

        # ---- gestures ---------------------------------------------------------------------------

        def showEvent(self, event):
            super().showEvent(event)
            # Shown, QDialogButtonBox has made Open the default, so Enter anywhere would press it. Enter is
            # handled by the list and the box themselves (eventFilter), so the default is cleared here —
            # setting it earlier is undone by the button box when it is shown.
            for b in self._buttons.buttons():
                b.setDefault(False)
                b.setAutoDefault(False)
            self._view.setFocus()

        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.KeyPress:
                key = event.key()
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    if obj is self._view:
                        self._activate(self._view.currentIndex())
                    elif obj is self._path:
                        self._activate_typed()
                    elif obj is self._places:
                        self._go_to_place(self._places.currentItem())
                    return True
                if obj is self._view and (key == Qt.Key.Key_Backspace or (
                        key == Qt.Key.Key_Up and event.modifiers() & Qt.KeyboardModifier.AltModifier)):
                    self._go_up()
                    return True
            return super().eventFilter(obj, event)

        def _activate(self, index) -> None:
            if not index.isValid() or index.parent() != self._view.rootIndex():
                return
            index = index.sibling(index.row(), 0)
            path = os.path.normpath(self._model.filePath(index))
            if self._model.is_experiment(index) or self._model.is_session(index):
                self._path.setText(path)
                self.accept()
            elif self._model.isDir(index):
                self.set_directory(path)

        def _activate_typed(self) -> None:
            typed = self._typed_path()
            if not typed:
                return
            if _ot.is_network(typed) or self.picked():
                self.accept()
            elif os.path.isdir(typed):
                self.set_directory(typed)
            else:
                self._hint.setText(f"{os.path.basename(typed) or typed} is not an experiment. {HINT}")

        def _open_clicked(self) -> None:
            if self.picked():
                self.accept()
            elif os.path.isdir(self._typed_path() or ""):
                self.set_directory(self._typed_path())

        def _go_up(self) -> None:
            parent = os.path.dirname(self._cwd)
            if parent and parent != self._cwd:
                came_from = self._cwd
                self.set_directory(parent)
                self._pending_select = came_from
                self._select_pending()

        def _go_to_place(self, item) -> None:
            if item is not None:
                self.set_directory(item.data(Qt.ItemDataRole.UserRole))

        # ---- listing ----------------------------------------------------------------------------

        def _typed_path(self) -> str:
            text = self._path.text().strip().strip('"')
            if not text:
                return ""
            if not os.path.isabs(text):
                text = os.path.join(self._cwd, text)
            return os.path.normpath(text)

        def _on_current(self, current, _previous) -> None:
            if current.isValid():
                self._path.setText(os.path.normpath(self._model.filePath(current.sibling(current.row(), 0))))

        def _on_loaded(self, path) -> None:
            if os.path.normcase(os.path.normpath(path)) != os.path.normcase(self._cwd):
                return
            root = self._view.rootIndex()
            self._hide_partial_rows(root, 0, self._model.rowCount(root))
            if self._pending_select:
                self._select_pending()
            elif not self._view.currentIndex().isValid() or self._view.currentIndex().parent() != root:
                for r in range(self._model.rowCount(root)):
                    if not self._view.isRowHidden(r, root):
                        self._view.setCurrentIndex(self._model.index(r, 0, root))
                        break

        def _select_pending(self) -> None:
            if not self._pending_select:
                return
            idx = self._model.index(self._pending_select)
            if idx.isValid() and idx.parent() == self._view.rootIndex():
                self._view.setCurrentIndex(idx)
                self._pending_select = ""

        def _hide_partial_rows(self, parent, first, last) -> None:
            """A ``.part`` folder is a Save As that never finished; it is not offered."""
            if parent != self._view.rootIndex():
                return
            for r in range(first, last + 1):
                name = self._model.fileName(self._model.index(r, 0, parent)).lower()
                if name.endswith(PARTIAL_SUFFIX) or name.endswith(PARTIAL_SUFFIX + ".index"):
                    self._view.setRowHidden(r, parent, True)

    return OpenPickerDialog
