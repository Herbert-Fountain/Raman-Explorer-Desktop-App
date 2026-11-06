"""zoom_sections.py — the Zoom Figure's sidebar, one small class per section, each with ``sync(view)``.

A section holds no document. A control calls a method of ``actions``, the panel, which calls one operation and commits what
comes back, and every section is then told the new :class:`PanelView`. So what a section shows can only be what the state
and ``zoom_model.figure_status`` say.

**A section never rebuilds a widget a hand may be on.** Pressing a button first takes focus from a field, which commits it,
which syncs: rebuilding there deletes the button under the press, which is what swallowed clicks in the tool (contract
section 22). So a line is kept by its well's or channel's id, its words are set in place, and a button goes only when what it
would do has gone. A field with focus keeps what is being typed.

Look and words follow the mock Herb approved (``design_research\\sheet_3_mock_screens.png``) and the app's tokens: the
``#exp_root`` QSS, Segoe UI, no ellipsis, Title Case, and a tooltip and an ``objectName`` on every control.
"""
from __future__ import annotations

import math
import os
import re
import time
from dataclasses import dataclass

from qtpy.QtCore import QEvent, QPointF, QSignalBlocker, Qt, QTimer
from qtpy.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from qtpy.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton,
                            QSizePolicy, QStyle, QStyleOptionButton, QToolButton, QVBoxLayout, QWidget)

from raman.app import zoom_export
from raman.app.figure_board_panel import _WrappedLabel
from raman.core.app_logging import get_logger as _get_logger
from raman.session import zoom_contrast as zc
from raman.session import zoom_model as zm
from raman.session import zoom_ops as zo
from raman.session import zoom_render as zr

_logger = _get_logger("raman.app.zoom_sections")

SIDEBAR_W = 360
_MARGIN = 12
_INNER_W = SIDEBAR_W - 2 * _MARGIN - 18      # 18 for the scroll bar a long sidebar gets, or a line would run under it
_LAST_LINE_W = _INNER_W - 100    # The Last Export line, beside its Show In Folder.
_FOLD_TITLE_W = 116       # Export Options, in bold Segoe UI, with its arrow (placement.audit, on the windows platform).
_INDENT = 16
_CHANNEL_NAME_W = 70      # Bright Field on one line. A longer name wraps: see _breakable.
_SWATCH = 14
_SHOW_WELL_W = 120        # The footer's Show, beside Use Stain On Top. A label too long for it stays in the tooltip.
_LABEL_SHARE = 2          # A well's label against its channels' names, when both want more than its line has.
_ROW_WORD_W = 84          # Beside a row's label on the figure: the name of its view, which wraps.
_GRAY_SWATCH = "#808080"
_FLASH_MS = 7000     # The tool's status note (contract section 4).

# The app's light tokens (experiment_panel), so the tab reads as one of its panels.
_ACCENT = "#2C6E8F"
_INK = "#1F2933"
_MUTED = "#6E6E74"
_HAIRLINE = "#E5E5E9"
_AMBER_TEXT, _AMBER_FILL, _AMBER_EDGE = "#9A7420", "#FBF1DC", "#EBD9A6"

# Before anything else, since napari's light theme gives every plain QWidget and QFrame a background of its own, seen as bands
# across the sidebar in the real window (a class selector, so none of what is built on them): the mock has one color there.
ROOT_QSS = f"""
#zoom_figure_root {{ font-family: 'Segoe UI', 'Segoe UI Symbol', sans-serif; background: #F4F4F2; }}
.QWidget, QFrame#zoom_well_block {{ background: transparent; }}
QLabel {{ color: #333333; font-size: 12px; background: transparent; }}
QLabel[muted="true"] {{ color: {_MUTED}; }}
QLabel[amber="true"] {{ color: {_AMBER_TEXT}; font-weight: 600; }}
QLabel#zoom_title, QLabel#zoom_check_title {{ color: {_INK}; font-size: 15px; font-weight: 600; }}
QLabel#zoom_wells_title, QLabel#zoom_well_label {{ color: {_INK}; font-weight: 600; }}
QFrame#zoom_header {{ background: #F4F4F2; border-bottom: 1px solid {_HAIRLINE}; }}
QFrame#zoom_footer {{ background: #F4F4F2; border-top: 1px solid #C9C9CF; }}
QFrame#zoom_reading_strip {{ background: #FFFFFF; border-bottom: 1px solid {_HAIRLINE}; }}
QFrame[trouble="true"], QFrame#zoom_well_block[trouble="true"] {{ background: {_AMBER_FILL}; border-top: 1px solid {_AMBER_EDGE};
                                                                  border-bottom: 1px solid {_AMBER_EDGE}; }}
QLineEdit, QComboBox {{ font-size: 12px; padding: 2px 5px; background: #FFFFFF; border: 1px solid #C9C9CF;
                        border-radius: 4px; color: #333333; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {_ACCENT}; }}
QPushButton {{ font-size: 12px; padding: 2px 8px; background: #FFFFFF; border: 1px solid #C9C9CF; border-radius: 3px;
               color: #333333; }}
QPushButton:hover {{ background: #EEF3F6; }}
QPushButton:disabled {{ background: #F4F4F6; color: #A6A6AC; }}
QPushButton[primary="true"] {{ background: {_ACCENT}; border-color: {_ACCENT}; color: white; font-weight: 600; }}
QPushButton[tab="true"] {{ background: transparent; border: 1px solid transparent; padding: 1px 4px; }}
QPushButton[tab="true"]:hover {{ border-color: #C9C9CF; }}
QPushButton[tab="true"][on="true"] {{ font-weight: 600; color: {_INK}; border-color: #C9C9CF; background: #FFFFFF; }}
QCheckBox {{ font-size: 12px; color: #333333; background: transparent; spacing: 4px; }}
QCheckBox::indicator {{ width: 12px; height: 12px; background: #FFFFFF; border: 1px solid #8A8A90; border-radius: 2px; }}
QCheckBox::indicator:checked {{ background: {_ACCENT}; border-color: {_ACCENT}; }}
QCheckBox::indicator:disabled {{ background: #F4F4F6; border-color: #C9C9CF; }}
QCheckBox::indicator:checked:disabled {{ background: #A6A6AC; border-color: #A6A6AC; }}
QComboBox QAbstractItemView {{ background: #FFFFFF; color: #333333; selection-background-color: {_ACCENT};
                               selection-color: white; }}
QToolButton {{ border: none; background: transparent; font-size: 12px; color: {_INK}; }}
QToolButton#zoom_fold {{ font-weight: 600; }}
QLabel#zoom_layout_state {{ background: {_ACCENT}; color: white; font-weight: 600; padding: 2px 8px; border-radius: 3px; }}
QProgressBar {{ background: #E5E5E9; border: none; border-radius: 2px; }}
QProgressBar::chunk {{ background: {_ACCENT}; border-radius: 2px; }}
QScrollArea {{ border: none; background: #F4F4F2; }}
QWidget#zoom_sidebar, QWidget#zoom_sidebar_content {{ background: #F4F4F2; }}
"""

#: Each fold's title, in the order of spec 7.2. ``zoom_model.figure_status`` says the state of each under this name.
FOLD_TITLES = ("Boxes", "Contrast", "Scale Bar", "Style", "Export Options")


@dataclass(frozen=True)
class ExportView:
    """What the footer says of an export, from ``zoom_figure_export.FigureExports``.

    - ``running``, ``words``, ``fraction``: one is under way, and how far it has got.
    - ``last_time``, ``last_name``: the last that landed, or blank. ``changed``: the figure has moved on since.
    - ``done_words``: what the Export Check said of that file, as its done message (spec 7.2).
    """
    running: bool = False
    words: str = ""
    fraction: float = 0.0
    last_time: str = ""
    last_name: str = ""
    changed: bool = False
    done_words: str = ""


@dataclass(frozen=True)
class PanelView:
    """All a section is told, each time anything changes.

    - ``S``, ``status``: the document and ``figure_status`` of it.
    - ``engine``: ``zoom_engine.EngineStatus``.
    - ``selected_well``: the well whose line shows its edits, or ``None``.
    - ``selected_box``: the box in hand, 0 being panel 1's crop. ``selected_kind``: the table's key of the last single-channel
      panel or contrast tab pressed, or ``None``.
    - ``unsaved``, ``has_project``, ``can_undo``, ``can_redo``: for the header.
    - ``said``: what the last control had to say, once.
    - ``recover``: the recovery copy on offer, or ``None``.
    - ``export``: :class:`ExportView`. ``preview_exact``: Preview Size is at Export Pixels.
    - ``faint``: ``zoom_preview.Faint`` for each mark that has nearly gone on its picture, as last measured.
    """
    S: dict
    status: zm.Status
    engine: object
    selected_well: str | None
    selected_box: int
    selected_kind: str | None
    unsaved: bool
    has_project: bool
    can_undo: bool
    can_redo: bool
    said: tuple
    recover: str | None
    export: ExportView
    preview_exact: bool
    faint: tuple = ()


def _flag(widget, name, on):
    """A style property, applied now: Qt reads one only when a widget is polished."""
    if widget.property(name) != bool(on):
        widget.setProperty(name, bool(on))
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def _button(text, name, tip, slot, parent, *, primary=False) -> QPushButton:
    button = QPushButton(text, parent)
    button.setObjectName(name)
    button.setToolTip(tip)
    button.setAutoDefault(False)
    button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    _flag(button, "primary", primary)
    button.clicked.connect(lambda _checked=False: slot())
    return button


def _row(parent=None, margins=(0, 0, 0, 0), spacing=6) -> QHBoxLayout:
    row = QHBoxLayout(parent)
    row.setContentsMargins(*margins)
    row.setSpacing(spacing)
    return row


def _column(parent=None, margins=(0, 0, 0, 0), spacing=4) -> QVBoxLayout:
    column = QVBoxLayout(parent)
    column.setContentsMargins(*margins)
    column.setSpacing(spacing)
    return column


def _place(layout, index, widget):
    """``widget`` at ``index``, touching the layout only if it is not there already."""
    if layout.indexOf(widget) != index:
        layout.insertWidget(index, widget)


def _in_rows(column, widgets, room, spacing=2):
    """``widgets``, those not hidden counting, in as many rows of ``column`` as their widths take, each left where it is if it
    is right already: a section's tabs and offers, which a fourth channel or a long choice would otherwise push past the sidebar,
    whose scroll area has no horizontal bar. A widget is measured at its widest, so a tab going bold cannot change its row."""
    rows, left = [[]], room
    for widget in widgets:
        # One just made reads as hidden too, until its layout shows it, so only one a hand or a sync has hidden counts as hidden.
        hidden = widget.isHidden() and widget.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide)
        need = 0 if hidden else _widest(widget) + spacing
        if rows[-1] and need and left < need:
            rows.append([])
            left = room
        rows[-1].append(widget)
        left -= need
    while column.count() < len(rows):
        row = _row(spacing=spacing)
        row.addStretch(1)
        column.addLayout(row)
    for at, in_row in enumerate(rows):
        for i, widget in enumerate(in_row):
            _place(column.itemAt(at).layout(), i, widget)
    while column.count() > len(rows):
        column.takeAt(column.count() - 1).layout().deleteLater()


def _widest(button) -> int:
    """A button's width, or a tab's when it is the one showing, whose words are bold (``ROOT_QSS``), so wider."""
    bold = QFont(button.font())
    bold.setWeight(QFont.Weight.DemiBold)
    words = button.text()
    return button.sizeHint().width() + max(0, QFontMetrics(bold).horizontalAdvance(words) - button.fontMetrics().horizontalAdvance(words))


def _breakable(text, label, width) -> str:
    """``text`` as a wrapping label can hold it in ``width``: word wrap breaks only between words, and cuts a longer one, so a
    piece too long for the line is let break anywhere. Otherwise it comes back as it was. A name is the operator's, so this is
    how Bright Field, Hoechst 33342, gamma-H2AX and anything else get to be read whole."""
    metrics = label.fontMetrics()
    pieces = re.split(r"(?<=[-_ ])", text)
    if all(metrics.horizontalAdvance(piece) <= width for piece in pieces):
        return text
    return "\u200b".join("\u200b".join(piece) if metrics.horizontalAdvance(piece) > width else piece for piece in pieces)


def _text_field(name, tip, on_done, parent) -> QLineEdit:
    """A field of words, whose Ctrl+Z is its own (contract section 22), and which a drop passes through to the tab."""
    field = QLineEdit(parent)
    field.setObjectName(name)
    field.setToolTip(tip)
    field.setAcceptDrops(False)
    field.editingFinished.connect(lambda: on_done(field.text()))
    return field


def _set_field(field, text):
    """An ordinary refresh does not overwrite a field in use (contract section 22)."""
    if not field.hasFocus() and field.text() != text:
        with QSignalBlocker(field):
            field.setText(text)


def _combo(name, tip, parent, items=()) -> QComboBox:
    """``items`` are ``(words, what is stored)``. Connect ``currentIndexChanged``: every write that is not a hand's goes
    through :func:`_set_combo` or a blocker, so it is only ever a choice being made."""
    combo = QComboBox(parent)
    combo.setObjectName(name)
    combo.setToolTip(tip)
    combo.wheelEvent = lambda e: e.ignore()    # the app's rule: scrolling a sidebar must not change what the pointer crosses
    for words, data in items:
        combo.addItem(words, data)
    return combo


def _sized_by_nothing(combo, shortest):
    """A list of what the operator named: one well's long label must not set its width, or the sidebar's. It holds ``shortest``
    characters at least, takes what its row gives it, and its list opens as wide as its words: see :func:`_fit_list`."""
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(shortest)


def _fit_list(combo):
    """A list narrower than its words cuts them with an ellipsis, so it opens wider than its box where it has to."""
    metrics = combo.fontMetrics()
    combo.view().setMinimumWidth(max((metrics.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())), default=0) + 24)


def _set_combo(combo, data):
    """The item holding ``data``, or none, set with nobody told."""
    with QSignalBlocker(combo):
        combo.setCurrentIndex(combo.findData(data))


class _TickBox(QCheckBox):
    """A check box in the app's tokens, as the mock has them. Windows 11's own, under a dark scheme, is a light box on this
    light sidebar, and an unticked one could not be seen (in the rig's pictures). The QSS draws the box and this its tick,
    since QSS can only take a tick from an image file and the app ships none."""

    def paintEvent(self, event):           # noqa: N802 (Qt naming)
        super().paintEvent(event)
        if not self.isChecked():
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        box = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QPen(QColor("white"), 1.6))
            x, y, w, h = box.x(), box.y(), box.width(), box.height()
            painter.drawPolyline([QPointF(x + 0.24 * w, y + 0.52 * h), QPointF(x + 0.43 * w, y + 0.72 * h),
                                  QPointF(x + 0.77 * w, y + 0.30 * h)])
        finally:
            painter.end()


def _tick(text, name, tip, slot, parent) -> QCheckBox:
    """A tick, which reports a hand's press only. What it shows comes back from the state through :func:`_set_tick`, so a
    tick an operation refused goes back at once."""
    tick = _TickBox(text, parent)
    tick.setObjectName(name)
    tick.setToolTip(tip)
    tick.clicked.connect(slot)
    return tick


def _set_tick(tick, on):
    with QSignalBlocker(tick):
        tick.setChecked(bool(on))


class NumberField(QLineEdit):
    """A number, in a plain line edit, so that any value can be typed and what became of it reported: a spin box refuses one
    out of range while it is typed (contract section 4). ``on_value`` hears a number, or ``None`` for a blank if ``blank_ok``,
    and only when the text differs from what the state last showed, so a field merely passed through changes nothing, and
    Auto does not end on one. Text that is no number says so, and the field goes back. Keys are routed by the panel's sync."""

    def __init__(self, actions, word, name, tip, on_value, parent, *, width=56, blank_ok=False, on_focus=None):
        super().__init__(parent)
        self.setObjectName(name)
        self.setToolTip(tip)
        self.setFixedWidth(width)
        self.setAcceptDrops(False)
        self._actions, self._word, self._on_value = actions, word, on_value
        self._blank_ok, self._on_focus = blank_ok, on_focus
        self._shown = ""
        self.editingFinished.connect(self._finished)

    def show_value(self, text):
        """What the state says, unless this field is in use. A field with focus keeps what is being typed (contract section
        22), and finishing, or an undo, is what ends that: see :meth:`forget_typing`."""
        if self.hasFocus() and self.text() != self._shown:
            return
        self._shown = text
        if self.text() != text:
            with QSignalBlocker(self):
                self.setText(text)

    def forget_typing(self):
        self._shown = self.text()

    def is_typing(self) -> bool:
        """Text here that nothing has taken yet, which Return or leaving the field would commit."""
        return self.text() != self._shown

    def finish_typing(self):
        """What Return or leaving the field does, for a press that moves no focus."""
        self._finished()

    def _finished(self):
        typed = self.text()
        if typed == self._shown:
            return
        self._shown = typed                # so the sync this is about to cause may write the value in effect, focus or not
        value = zo.parse_number(typed)
        if value is None and not (self._blank_ok and not typed.strip()):
            self._actions.say(f"{self._word} Must Be A Number, So It Stays As It Was.")
            self._actions.sync()
            return
        self._on_value(value)

    def focusInEvent(self, event):         # noqa: N802 (Qt naming)
        super().focusInEvent(event)
        if self._on_focus is not None:
            self._on_focus(True)

    def focusOutEvent(self, event):        # noqa: N802 (Qt naming)
        super().focusOutEvent(event)
        if self._on_focus is not None:
            self._on_focus(False)


def _muted(parent, name, width=None) -> QLabel:
    """A line of state: a plain label, or one that wraps at ``width``."""
    label = QLabel("", parent) if width is None else _WrappedLabel(width, parent)
    label.setObjectName(name)
    _flag(label, "muted", True)
    return label


def _say_on(label, words, *, amber=False):
    """Words on a line of state, which goes away with none."""
    if label.text() != words:
        label.setText(words)
    label.setVisible(bool(words))
    _flag(label, "amber", amber)
    _flag(label, "muted", not amber)


def _color_icon(color, side=10) -> QIcon:
    """A square of ``color``, for a tab that is marked with one."""
    pixmap = QPixmap(side, side)
    pixmap.fill(QColor(color))
    return QIcon(pixmap)


def _tab(text, name, tip, slot, parent) -> QPushButton:
    """A tab: a plain button, flagged ``on`` when it is the one showing."""
    button = _button(text, name, tip, slot, parent)
    _flag(button, "tab", True)
    return button


def _swatch_style(color) -> str:
    return f"QToolButton {{ background: {color}; border: 1px solid #8A8A90; border-radius: 2px; }}"


def _set_style(widget, style):
    """Only when it differs: a style sheet set again polishes the widget again, and a sync reaches dozens of swatches."""
    if widget.styleSheet() != style:
        widget.setStyleSheet(style)


def color_css(name) -> str:
    """A channel's color as a swatch shows it: the color it is drawn in, and gray for a channel with none."""
    if name is None:
        return _GRAY_SWATCH
    r, g, b = zr._COLORS[str(name).casefold()]
    return f"#{r:02x}{g:02x}{b:02x}"


# --- a fold ---------------------------------------------------------------------------------------------------------------

class Fold(QWidget):
    """A section's header and its body. The header says the section's state, so a folded section still gives the answer
    (spec 7.2). ``body_layout`` is where the section goes. A fold stays as a hand left it, across runs: ``remembered`` is what
    a hand last left, or ``None``, and ``on_pressed(title, is_open)`` hears each press. Until a hand has touched it, one that
    ``opens_with_figure`` is open while there is a figure, as in the approved mock."""

    def __init__(self, title, parent=None, *, opens_with_figure=False, remembered=None, on_pressed=None):
        super().__init__(parent)
        self.setObjectName(f"zoom_fold_{title.replace(' ', '_').lower()}")
        self._title = title
        self._opens_with_figure = opens_with_figure
        self._touched = remembered is not None
        self._on_pressed = on_pressed
        column = _column(self, spacing=0)
        header = _row(spacing=4)
        self.button = QToolButton(self)
        self.button.setObjectName("zoom_fold")
        self.button.setText(title)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setFixedWidth(_FOLD_TITLE_W)
        self.button.setToolTip(f"Open Or Fold {title}")
        self.button.clicked.connect(lambda _checked=False: self._pressed())
        header.addWidget(self.button)
        self.state = _WrappedLabel(_INNER_W - _FOLD_TITLE_W - 4, self)
        self.state.setObjectName(f"zoom_fold_state_{title.replace(' ', '_').lower()}")
        _flag(self.state, "muted", True)
        header.addWidget(self.state)
        header.addStretch(1)
        column.addLayout(header)
        self.body = QWidget(self)
        self.body.setObjectName(f"zoom_fold_body_{title.replace(' ', '_').lower()}")
        self.body_layout = _column(self.body, margins=(_INDENT, 2, 0, 4))
        column.addWidget(self.body)
        self.set_open(bool(remembered))

    def _pressed(self):
        self._touched = True
        self.set_open(not self.body.isVisibleTo(self))
        if self._on_pressed is not None:
            self._on_pressed(self._title, self.body.isVisibleTo(self))

    def set_open(self, is_open):
        self.body.setVisible(is_open)
        self.button.setArrowType(Qt.ArrowType.DownArrow if is_open else Qt.ArrowType.RightArrow)

    def sync(self, view):
        if self._opens_with_figure and not self._touched:
            self.set_open(bool(view.S["wells"]))
        words = view.status.section_headers.get(self._title, "")
        if self.state.text() != words:
            self.state.setText(words)
        amber = bool(words) and self._title in view.status.amber_sections
        _flag(self.state, "amber", amber)
        _flag(self.state, "muted", not amber)


# --- pinned at the top ----------------------------------------------------------------------------------------------------

class HeaderBar(QFrame):
    """Undo, Redo, New, Open, Save with its state and Add Files: what never scrolls (spec 7.2)."""

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_header")
        column = _column(self, margins=(_MARGIN, 8, _MARGIN, 8), spacing=6)
        title = _row()
        words = QLabel("Zoom Figure", self)
        words.setObjectName("zoom_title")
        title.addWidget(words)
        title.addStretch(1)
        self.undo = _button("Undo", "btn_undo", "Undo The Last Change To This Figure, Ctrl+Z", actions.undo, self)
        self.redo = _button("Redo", "btn_redo", "Redo What Was Undone, Ctrl+Y", actions.redo, self)
        title.addWidget(self.undo)
        title.addWidget(self.redo)
        column.addLayout(title)
        project = _row()
        for text, name, tip, slot in (
                ("New", "btn_new", "Start An Empty Figure. Undo Brings This One Back", actions.new_figure),
                ("Open", "btn_open", "Open A Project, Or An Exported TIFF, PNG Or SVG, As A Figure", actions.open_figure),
                ("Save", "btn_save", "Save This Figure As A Project", actions.save_project),
                ("Save As", "btn_save_as", "Save This Figure As A Project Under A New Name", actions.save_project_as)):
            project.addWidget(_button(text, name, tip, slot, self))
        project.addStretch(1)
        self.state = QLabel("", self)
        self.state.setObjectName("zoom_project_state")
        _flag(self.state, "muted", True)
        project.addWidget(self.state)
        column.addLayout(project)
        add = _row()
        add.addWidget(_button("Add Files", "btn_add_files", "Add Channel Files Or Finished Overlays To This Figure. "
                              "Files Of One Field Chosen Together Make One Well", actions.add_files, self))
        add.addStretch(1)
        column.addLayout(add)

    def sync(self, view):
        self.state.setText("Saved" if view.has_project and not view.unsaved else "Project Not Saved")
        self.undo.setEnabled(view.can_undo)
        self.redo.setEnabled(view.can_redo)


# --- notes, and the Recover Figure line ------------------------------------------------------------------------------------

def _when(path) -> str:
    """When a recovery copy was made, as a person reads it. Its file name says nothing to anyone."""
    try:
        return time.strftime("Last Changed %b %d At %H:%M", time.localtime(os.path.getmtime(path)))
    except OSError:
        return "Last Changed At A Time No Longer Known"



class _FaintLine(QWidget):
    """Spec 7.6: a mark that has nearly gone on its picture, and the one press that brings it back."""

    _TIPS = {"label": "Draw Every Well Label In {}. Outline, Under Style, Reads On Any Picture",
             "scale": "Draw Every Scale Bar And Its Text In {}. Outline, Under Scale Bar, Reads On Any Picture",
             "box": "Draw These Boxes, And The Frames Of The Panels They Open Into, In {}"}

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_faint_line")
        self._faint = None
        row = _row(self)
        self._words = _WrappedLabel(_INNER_W - 84, self)
        self._words.setObjectName("zoom_faint_words")
        _flag(self._words, "amber", True)
        row.addWidget(self._words)
        row.addStretch(1)
        self._use = _button("Use Black", "btn_use_mark_color", "Draw This In Black Or White", lambda: actions.apply(
            zo.set_mark_color, self._faint.part, self._faint.levels, self._faint.use), self)
        row.addWidget(self._use)

    def set_faint(self, faint):
        self._faint = faint
        self._words.setText(faint.text)
        self._use.setText(faint.word)
        self._use.setToolTip(self._TIPS[faint.part].format(faint.word.removeprefix("Use ")))


class NotesSection(QWidget):
    """One amber line per cause, at the top of what scrolls (spec 7.2), and the Recover Figure line until it is answered
    (spec 7.11). What a control said goes first, and stays until the next edit."""

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_notes")
        self._actions = actions
        self._column = _column(self, margins=(0, 0, 0, 4))
        self._lines = []
        self._faint_lines = []
        self._recover_told = None
        self.recover = QFrame(self)
        self.recover.setObjectName("zoom_recover_line")
        _flag(self.recover, "trouble", True)
        recover = _column(self.recover, margins=(6, 4, 6, 4))
        self.recover_words = _WrappedLabel(_INNER_W - 12, self.recover)
        self.recover_words.setObjectName("zoom_recover_words")
        recover.addWidget(self.recover_words)
        buttons = _row()
        buttons.addWidget(_button("Recover Figure", "btn_recover_figure", "Open This Copy As An Unsaved Figure",
                                  actions.recover_figure, self.recover))
        buttons.addWidget(_button("Dismiss", "btn_dismiss_recovery", "Do Not Offer These Copies Again. They Stay On Disk "
                                  "For Up To 14 Days", actions.dismiss_recovery, self.recover))
        buttons.addStretch(1)
        recover.addLayout(buttons)
        self._column.addWidget(self.recover)

    def sync(self, view):
        """A line the Export Check already says is not said twice, and the hidden stain's goes as one line however many wells
        it is on: it will be common, and has to stay calm."""
        status = view.status
        notes = [note for note in status.notes if note not in status.check_lines and note not in status.hidden_lines]
        notes += status.hidden_summary
        lines = list(dict.fromkeys([*view.said, *notes]))
        while len(self._lines) < len(lines):
            label = _WrappedLabel(_INNER_W, self)
            label.setObjectName("zoom_note")
            _flag(label, "amber", True)
            self._column.addWidget(label)
            self._lines.append(label)
        for i, label in enumerate(self._lines):
            words = lines[i] if i < len(lines) else ""
            if label.text() != words:
                label.setText(words)
            label.setVisible(bool(words))
        self._sync_faint(view.faint)
        self.recover.setVisible(view.recover is not None)
        if view.recover is not None and view.recover != self._recover_told:
            self._recover_told = view.recover
            self.recover_words.setText(f"A Figure From An Earlier Run Can Be Recovered, {_when(view.recover)}")

    def _sync_faint(self, faint):
        while len(self._faint_lines) < len(faint):
            self._faint_lines.append(_FaintLine(self._actions, self))
            self._column.addWidget(self._faint_lines[-1])
        for i, line in enumerate(self._faint_lines):
            if i < len(faint):
                line.set_faint(faint[i])
            line.setVisible(i < len(faint))


# --- the wells ------------------------------------------------------------------------------------------------------------

def _action_tip(label) -> str:
    if label.startswith("Try "):
        return "Use The Aligner's Best Match. It Will Be Stated In The Legend"
    return {"Check By Eye": "Line The Stain Up On The Nuclei By Eye",
            "Use No Offset": "Draw The Stain Where The File Puts It. It Is Stated First In The Legend",
            "Treat As Same Field": "Take This File As The Same Field Despite Its Size, And Measure It",
            "Look Again": "See Whether The Drive Or File Is Back",
            "Relink": "Choose Where This File Is Now"}.get(label, label)


class _ActionRow(QWidget):
    """A channel's actions, in the order ``figure_status`` lists them. A button stays while its action does."""

    def __init__(self, actions, channel_id, parent=None):
        super().__init__(parent)
        self._actions, self._channel_id = actions, channel_id
        self._rows = _column(self, margins=(_INDENT, 0, 0, 0), spacing=2)
        self._buttons = {}

    def set_actions(self, labels):
        for label in [label for label in self._buttons if label not in labels]:
            self._buttons.pop(label).deleteLater()
        for label in labels:
            if label not in self._buttons:
                self._buttons[label] = _button(label, f"btn_{label.split(' ')[0].lower()}_action", _action_tip(label),
                                               lambda chosen=label: self._actions.channel_action(self._channel_id, chosen), self)
        _in_rows(self._rows, [self._buttons[label] for label in labels], _INNER_W - 2 * _INDENT, spacing=6)
        self.setVisible(bool(labels))


class _HoldButton(QPushButton):
    """Hold To Hide (spec 7.4): the stain out of Merged for as long as a hand is on this, which is a look, so no state and no unsaved
    mark. It lets go however the hand does: Qt says released when the pointer leaves the button, but not for a release that lands off
    it with no move first, nor when the tab goes, nor when another window takes the mouse, and a stain left hidden would look gone."""

    def __init__(self, actions, channel_id, parent=None):
        super().__init__("Hold To Hide", parent)
        self.setObjectName("btn_hold_to_hide")
        self.setToolTip("Hide This Stain In Merged While This Is Held Down. Nothing Changes In The Figure")
        self.setAutoDefault(False)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._actions, self._channel_id, self._held = actions, channel_id, False
        self.pressed.connect(lambda: self._hold(True))
        self.released.connect(lambda: self._hold(False))

    def _hold(self, held):
        if held != self._held:
            self._held = held
            self._actions.hold_out(self._channel_id, held)

    def _let_go(self):
        self.setDown(False)
        self._hold(False)

    def mouseReleaseEvent(self, event):    # noqa: N802 (Qt naming)
        super().mouseReleaseEvent(event)
        self._let_go()

    def hideEvent(self, event):            # noqa: N802 (Qt naming)
        self._let_go()
        super().hideEvent(event)

    def changeEvent(self, event):          # noqa: N802 (Qt naming)
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self._let_go()


class _ChannelBlock(QWidget):
    """One channel of an opened well: its name, swatch and state, what it offers, and for the selected well its edits."""

    def __init__(self, actions, channel_id, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_channel_block")
        self._actions, self._id = actions, channel_id
        column = _column(self, margins=(_INDENT, 0, 0, 2), spacing=2)
        line = _row()
        self._name = _WrappedLabel(_CHANNEL_NAME_W, self)
        self._name.setObjectName("zoom_channel_name")
        line.addWidget(self._name)
        self._swatch = QToolButton(self)
        self._swatch.setObjectName("zoom_channel_swatch")
        self._swatch.setFixedSize(_SWATCH, _SWATCH)
        self._swatch.clicked.connect(lambda _checked=False: self._palette.setVisible(not self._palette.isVisibleTo(self)))
        line.addWidget(self._swatch)
        self._state = _WrappedLabel(_INNER_W - _INDENT - _CHANNEL_NAME_W - _SWATCH - 76, self)
        self._state.setObjectName("zoom_channel_state")
        line.addWidget(self._state)
        line.addStretch(1)
        self._adjust = _button("Adjust", "btn_adjust", "Open Check By Eye For This Stain",
                               lambda: actions.channel_action(channel_id, "Check By Eye"), self)
        line.addWidget(self._adjust)
        column.addLayout(line)
        holding = _row()
        holding.addStretch(1)
        self._hold = _HoldButton(actions, channel_id, self)
        holding.addWidget(self._hold)
        column.addLayout(holding)
        column.addWidget(self._build_palette())
        self._offers = _ActionRow(actions, channel_id, self)
        column.addWidget(self._offers)
        column.addWidget(self._build_edits())

    def _build_palette(self):
        self._palette = QWidget(self)
        self._palette.setObjectName("zoom_channel_palette")
        row = _row(self._palette, margins=(_CHANNEL_NAME_W + 6, 0, 0, 0), spacing=3)
        for color in zo.STAIN_COLORS:
            swatch = QToolButton(self._palette)
            swatch.setObjectName(f"swatch_{color.lower()}")
            swatch.setToolTip(f"Draw This Stain In {color}")
            swatch.setFixedSize(_SWATCH, _SWATCH)
            swatch.setStyleSheet(_swatch_style(color_css(color)))
            swatch.clicked.connect(lambda _checked=False, chosen=color: self._choose_color(chosen))
            row.addWidget(swatch)
        row.addStretch(1)
        self._palette.setVisible(False)
        return self._palette

    def _choose_color(self, color):
        self._palette.setVisible(False)
        self._actions.set_stain_color(self._id, color)

    def _build_edits(self):
        self._edits = QWidget(self)
        self._edits.setObjectName("zoom_channel_edits")
        column = _column(self._edits, spacing=3)
        names = _row()
        self._field = _text_field("field_channel_name", "This Channel's Name. A Stain's Name Decides Who Shares Its "
                                  "Contrast", lambda text: self._actions.rename_channel(self._id, text), self._edits)
        names.addWidget(self._field, 1)
        self._role = _combo("cmb_channel_role", "Whether This Channel Is Bright Field Or DIC, Or A Stain", self._edits)
        self._role.addItem("Bright Field Or DIC", zc.ROLE_GRAY)
        self._role.addItem("Stain", zc.ROLE_STAIN)
        self._role.currentIndexChanged.connect(lambda i: self._actions.set_role(self._id, self._role.itemData(i)))
        names.addWidget(self._role)
        column.addLayout(names)
        moves = _row()
        self._move = _combo("cmb_move_to", "Move This Channel To Another Well Or A New One, And Measure It There",
                            self._edits)
        _sized_by_nothing(self._move, len("Move To"))
        self._move.currentIndexChanged.connect(self._moved)
        moves.addWidget(self._move, 1)
        self._align = _button("Align Again", "btn_align_again", "Measure This Stain Against Its Well's Bright Field Or DIC "
                              "Again", lambda: self._actions.align_again(self._id), self._edits)
        moves.addWidget(self._align)
        moves.addWidget(_button("Remove", "btn_remove_channel", "Remove This Channel From Its Well. A Reference Goes Last",
                                lambda: self._actions.remove_channel(self._id), self._edits))
        column.addLayout(moves)
        return self._edits

    def _moved(self, index):
        if index > 0:
            self._actions.move_channel(self._id, self._move.itemData(index))

    def sync(self, view, well, c, *, selected, offers_look_again):
        S, state = view.S, view.status.channel_states[c["id"]]
        is_stain = c["role"] == zc.ROLE_STAIN
        is_reference = c["id"] == well["reference"]
        self._name.ensurePolished()
        shown = _breakable(c["name"], self._name, _CHANNEL_NAME_W)
        if self._name.text() != shown:
            self._name.setText(shown)
        self._name.setToolTip(os.path.basename(c["file"]["path"]))
        _set_style(self._swatch, _swatch_style(color_css(c["color"])))
        self._swatch.setEnabled(is_stain)
        self._swatch.setToolTip("Choose This Stain's Color" if is_stain else "Only A Stain Has A Color To Choose")
        if not is_stain:
            self._palette.setVisible(False)
        words = state["file"] or state["text"]
        if self._state.text() != words:
            self._state.setText(words)
        self._state.setToolTip(state["reason"] or os.path.basename(c["file"]["path"]))
        _flag(self._state, "amber", state["refuses"] or state["amber"] or bool(state["file"]))
        self._adjust.setVisible(is_stain and not is_reference)
        self._hold.setVisible(is_stain and not is_reference)
        labels = [a for a in state["actions"] if a != "Look Again" or offers_look_again]
        self._offers.set_actions(labels)
        self._edits.setVisible(selected)
        if selected:
            self._sync_edits(S, well, c, is_reference)

    def _sync_edits(self, S, well, c, is_reference):
        _set_field(self._field, c["name"])
        is_overlay = c["role"] == zc.ROLE_OVERLAY
        self._role.setVisible(not is_overlay)
        self._move.setVisible(not is_overlay)
        with QSignalBlocker(self._role):
            self._role.setCurrentIndex(self._role.findData(c["role"]))
        with QSignalBlocker(self._move):
            self._move.clear()
            self._move.addItem("Move To", None)
            for other in S["wells"]:
                if other["id"] != well["id"] and not zm._is_overlay_well(other):
                    self._move.addItem(zm._well_name(S, other), other["id"])
            self._move.addItem("New Well", None)
            self._move.setCurrentIndex(0)
        _fit_list(self._move)
        self._align.setVisible(not is_reference and zm._reference(well)["role"] == zc.ROLE_GRAY)


def _names_that_fit(names, label, room) -> str:
    """As many of a well's channel names as its line has room for, and how many more. No name is cut, and its tooltip has them all."""
    metrics = label.fontMetrics()
    for count in range(len(names), 0, -1):
        words = ", ".join(names[:count]) + (f" And {len(names) - count} More" if count < len(names) else "")
        if metrics.horizontalAdvance(words) <= room:
            return words
    return ""


class _WellBlock(QFrame):
    """One line per well with its state, and its channels once opened (spec 7.3). A well in trouble is amber. A label is the
    operator's and can be any length, so its line gives it what it needs up to a share of what there is, with the whole of it in the
    tooltip and the Label field, and what is left goes to the channels' names. A file dropped anywhere on it joins this well."""

    def __init__(self, actions, well_id, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_well_block")
        self.setAcceptDrops(True)
        self._actions, self._id = actions, well_id
        self._channels = {}
        self._row_labels, self._row_order = {}, []
        self._column = _column(self, margins=(0, 1, 0, 1), spacing=2)
        line = _row(spacing=4)
        self._arrow = QToolButton(self)
        self._arrow.setObjectName("btn_well_fold")
        self._arrow.setToolTip("Open Or Fold This Well, And Select It. A File Dropped On This Line Joins This Well")
        self._arrow.clicked.connect(lambda _checked=False: actions.toggle_well(well_id))
        line.addWidget(self._arrow)
        self._label = QLabel("", self)
        self._label.setObjectName("zoom_well_label")
        self._label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        line.addWidget(self._label, _LABEL_SHARE)
        self._names = QLabel("", self)
        self._names.setObjectName("zoom_well_channels")
        _flag(self._names, "muted", True)
        self._names.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        line.addWidget(self._names, 1)
        self._state = QLabel("", self)
        self._state.setObjectName("zoom_well_state")
        self._state.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        line.addWidget(self._state)
        self._column.addLayout(line)
        self._offer = None
        self._column.addWidget(QWidget(self))        # where a Combine line goes: see _sync_offer
        self._edits = self._build_edits()
        self._column.addWidget(self._edits)

    def _sync_line(self, name, channels):
        for label in (self._label, self._names, self._state):
            label.ensurePolished()
        self._label.setText(name)
        wants = self._label.sizeHint().width() + 1     # Its margins too: napari's theme gives a label 1 px each side.
        self._label.setToolTip(name)
        self._label.setMaximumWidth(wants)
        room = _INNER_W - self._arrow.sizeHint().width() - 3 * 4 - self._state.sizeHint().width()
        room -= min(wants, room * _LABEL_SHARE // (_LABEL_SHARE + 1))
        self._names.setText(_names_that_fit(channels, self._names, room))
        self._names.setToolTip(", ".join(channels))

    def _sync_offer(self, offer):
        """Spec 7.3: one line at the stain-only well. Made when there is one, and gone when not, since a button that is only
        hidden still reads as a second Combine to anything counting them."""
        if offer is None:
            if self._offer is not None:
                self._offer.deleteLater()
                self._offer = None
            return
        if self._offer is None:
            self._offer = QWidget(self)
            self._offer.setObjectName("zoom_combine_offer")
            row = _row(self._offer, margins=(_INDENT, 0, 0, 0))
            self._offer_words = _WrappedLabel(_INNER_W - _INDENT - 76, self._offer)
            self._offer_words.setObjectName("zoom_combine_words")
            row.addWidget(self._offer_words)
            row.addStretch(1)
            row.addWidget(_button("Combine", "btn_combine", "Move This Stain Onto That Bright Field Or DIC, And Measure It",
                                  lambda: self._actions.combine(*self._combine), self._offer))
            self._column.insertWidget(1, self._offer)
        self._combine = (offer.stain_well, offer.dic_well)
        self._offer_words.setText(offer.text)

    def _build_edits(self):
        edits = QWidget(self)
        edits.setObjectName("zoom_well_edits")
        column = _column(edits, margins=(_INDENT, 0, 0, 2), spacing=3)
        row = _row()
        column.addLayout(row)
        words = QLabel("Label", edits)
        row.addWidget(words)
        self._label_field = _text_field("field_well_label", "What This Well Is Called On Its Line And On The Figure",
                                        lambda text: self._actions.rename_well(self._id, text), edits)
        row.addWidget(self._label_field, 1)
        self._move_up = _button("Move Up", "btn_move_well_up", "Move This Well Up A Row. Wells Order Is Figure Order, And Says "
                                "Which Well Comes First For Contrast", lambda: self._actions.move_well_up(self._id), edits)
        row.addWidget(self._move_up)
        row.addWidget(_button("Remove Well", "btn_remove_well", "Remove This Well And Its Channels From The Figure",
                              lambda: self._actions.remove_well(self._id), edits))
        self._row_grid = QGridLayout()
        self._row_grid.setContentsMargins(0, 0, 0, 0)
        self._row_grid.setHorizontalSpacing(6)
        self._row_grid.setVerticalSpacing(3)
        self._row_grid.setColumnStretch(1, 1)
        column.addLayout(self._row_grid)
        return edits

    def _sync_row_labels(self, S, well):
        """A field for each row of this well, what it says on the figure. A field stays by its view, since a hand may be on it, and
        goes back in the grid only when the rows really change."""
        views = zm.views_for(S, well)
        for gone in [view for view in self._row_labels if view not in views]:
            for widget in self._row_labels.pop(gone):
                widget.hide()
                widget.deleteLater()
        if views != self._row_order:
            for word, field in self._row_labels.values():
                self._row_grid.removeWidget(word)
                self._row_grid.removeWidget(field)
            for i, view in enumerate(views):
                if view not in self._row_labels:
                    self._row_labels[view] = self._new_row_label(view)
                self._row_grid.addWidget(self._row_labels[view][0], i, 0)
                self._row_grid.addWidget(self._row_labels[view][1], i, 1)
            self._row_order = list(views)
        for view in views:
            word, field = self._row_labels[view]
            word.ensurePolished()
            shown = _breakable(zm.view_name(S, view) if len(views) > 1 else "On Figure", word, _ROW_WORD_W)
            if word.text() != shown:
                word.setText(shown)
            _set_field(field, zm._row_label(S, well, view, len(views) > 1))

    def _new_row_label(self, view) -> tuple:
        word = _WrappedLabel(_ROW_WORD_W, self._edits)
        word.setObjectName("zoom_row_label_word")
        field = _text_field("field_row_label", "What This Row Says On The Figure. Blank Draws No Label, And Once Edited It Never "
                            "Changes By Itself", lambda text: self._actions.set_row_label(self._id, view, text), self._edits)
        return word, field

    def dragEnterEvent(self, event):       # noqa: N802 (Qt naming)
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):            # noqa: N802 (Qt naming)
        self._actions.take_drop(event, self._id)

    def sync(self, view, well, *, is_open, selected, offer, look_again_taken):
        state = view.status.well_states[well["id"]]
        channels = well["channels"]
        self._arrow.setArrowType(Qt.ArrowType.DownArrow if is_open else Qt.ArrowType.RightArrow)
        self._state.setText(state["text"])
        self._sync_line(zm._well_name(view.S, well), [c["name"] for c in channels])
        amber = state["trouble"] or any(view.status.channel_states[c["id"]]["amber"] for c in channels)
        _flag(self._state, "amber", amber)
        _flag(self, "trouble", state["trouble"])
        self._sync_offer(offer)
        self._edits.setVisible(is_open and selected)
        self._move_up.setVisible(well is not view.S["wells"][0])
        if is_open and selected:
            _set_field(self._label_field, well["label"])
            self._sync_row_labels(view.S, well)
        return self._sync_channels(view, well, is_open, selected, look_again_taken)

    def _sync_channels(self, view, well, is_open, selected, look_again_taken) -> bool:
        ids = [c["id"] for c in well["channels"]]
        for gone in [i for i in self._channels if i not in ids]:
            self._channels.pop(gone).deleteLater()
        for i, c in enumerate(well["channels"]):
            block = self._channels.get(c["id"])
            if block is None:
                block = self._channels[c["id"]] = _ChannelBlock(self._actions, c["id"], self)
            _place(self._column, i + 2 + (self._offer is not None), block)
            block.setVisible(is_open)
            offers = is_open and not look_again_taken
            block.sync(view, well, c, selected=selected, offers_look_again=offers)
            # Look Again asks about every file at once (spec 7.11), so it is one button however many files have gone.
            look_again_taken = look_again_taken or (is_open and "Look Again" in view.status.channel_states[c["id"]]["actions"])
        return look_again_taken


class WellsSection(QWidget):
    """The one-line list of wells, a well in trouble opening by itself (spec 7.2). A hand can fold one again, and a well
    that gets into trouble again opens again."""

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_wells")
        self._actions = actions
        self._column = _column(self, margins=(0, 0, 0, 4), spacing=1)
        title = QLabel("Wells", self)
        title.setObjectName("zoom_wells_title")
        self._column.addWidget(title)
        self._blocks = {}
        self._open = set()
        self._in_trouble = set()

    def toggle(self, well_id):
        self._open.symmetric_difference_update({well_id})

    def open_well(self, well_id):
        self._open.add(well_id)

    def block_of(self, well_id):
        return self._blocks.get(well_id)

    def sync(self, view):
        S, status = view.S, view.status
        ids = [well["id"] for well in S["wells"]]
        for gone in [i for i in self._blocks if i not in ids]:
            self._blocks.pop(gone).deleteLater()
        self._open &= set(ids)
        offers = {offer.stain_well: offer for offer in zm.combine_offer(S)}
        look_again_taken = False
        for i, well in enumerate(S["wells"]):
            well_id = well["id"]
            trouble = status.well_states[well_id]["trouble"]
            if trouble and well_id not in self._in_trouble:
                self._open.add(well_id)
            (self._in_trouble.add if trouble else self._in_trouble.discard)(well_id)
            block = self._blocks.get(well_id)
            if block is None:
                block = self._blocks[well_id] = _WellBlock(self._actions, well_id, self)
            _place(self._column, i + 1, block)
            look_again_taken = block.sync(view, well, is_open=well_id in self._open,
                                          selected=well_id == view.selected_well, offer=offers.get(well_id),
                                          look_again_taken=look_again_taken)
        self._in_trouble &= set(ids)


# --- pinned at the foot ---------------------------------------------------------------------------------------------------

class ExportFooter(QFrame):
    """What the export will carry and the buttons that make it: pinned, never scrolled (spec 7.2). The Export Check is
    ``figure_status``'s, at most three lines. A sentence from the engine, about a file not read or a stain held back, is
    here too, since an export-ready figure may be missing what it says. ``actions`` is the panel, and an export's own come
    through its ``exports``."""

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_footer")
        self._actions = actions
        self._not_ready = None
        column = _column(self, margins=(_MARGIN, 8, _MARGIN, 10), spacing=3)
        self._notes = []
        self._lines = []
        self._column = column
        for i in range(3):
            label = _WrappedLabel(_INNER_W, self)
            label.setObjectName(f"zoom_check_line_{i + 1}")
            self._lines.append(label)
            column.addWidget(label)
        help_row = _row()
        help_row.addStretch(1)
        self.stain_on_top = _button("Use Stain On Top", "btn_use_stain_on_top", "Draw Merged With Blend Stain On Top, Which "
                                    "Hides No Stain", actions.use_stain_on_top, self)
        help_row.addWidget(self.stain_on_top)
        self.show_well = _button("Show", "btn_show_not_ready", "Open The Well That Stops This Export", self._show, self,
                                 primary=True)
        help_row.addWidget(self.show_well)
        column.addLayout(help_row)
        column.addWidget(self._build_last())
        column.addWidget(self._build_progress())
        self.printed = _muted(self, "zoom_printed_size", _INNER_W)
        self.printed.setToolTip("The Figure's Size On Paper At This DPI, And Its Label And Bar Text At That Size")
        column.addWidget(self.printed)
        buttons = _row()
        self.tiff = _button("Export TIFF", "btn_export_tiff", "Export The Figure As An 8-Bit TIFF With Its Record",
                            lambda: actions.export_pressed("tiff"), self, primary=True)
        self.png = _button("PNG", "btn_export_png", "Export The Figure As A PNG With Its Record",
                           lambda: actions.export_pressed("png"), self)
        self.svg = _button("SVG", "btn_export_svg", "Export The Figure As An SVG With Its Record",
                           lambda: actions.export_pressed("svg"), self)
        self.caption = _button("Copy Caption", "btn_copy_caption", "Copy This Figure's Legend, With What It Has To Disclose "
                               "And Its Record Id", lambda: actions.exports.copy_caption(), self)
        for button in (self.tiff, self.png, self.svg):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(self.caption)
        column.addLayout(buttons)

    def _build_last(self):
        self.last = QWidget(self)
        self.last.setObjectName("zoom_last_export")
        row = _row(self.last)
        self.last_words = QLabel("", self.last)
        self.last_words.setObjectName("zoom_last_export_words")
        self.last_words.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.last_words, 1)
        row.addWidget(_button("Show In Folder", "btn_show_in_folder", "Open The Folder With This File Selected",
                              lambda: self._actions.exports.show_in_folder(), self.last))
        self.last.setVisible(False)
        return self.last

    def _build_progress(self):
        self.progress = QWidget(self)
        self.progress.setObjectName("zoom_export_progress")
        column = _column(self.progress, spacing=2)
        self.progress_words = _WrappedLabel(_INNER_W, self.progress)
        self.progress_words.setObjectName("zoom_export_words")
        column.addWidget(self.progress_words)
        row = _row()
        self.progress_bar = QProgressBar(self.progress)
        self.progress_bar.setObjectName("zoom_export_bar")
        self.progress_bar.setToolTip("How Far This Export Has Got")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setRange(0, 1000)
        row.addWidget(self.progress_bar, 1)
        row.addWidget(_button("Cancel Export", "btn_cancel_export", "Stop This Export. No File Arrives, And What Was There Stays",
                              lambda: self._actions.exports.cancel(), self.progress))
        column.addLayout(row)
        self.progress.setVisible(False)
        return self.progress

    def _show(self):
        if self._not_ready is not None:
            self._actions.show_well(self._not_ready)

    def _sync_engine_notes(self, notes):
        while len(self._notes) < len(notes):
            label = _WrappedLabel(_INNER_W, self)
            label.setObjectName("zoom_engine_note")
            _flag(label, "amber", True)
            self._column.insertWidget(len(self._notes), label)
            self._notes.append(label)
        for i, label in enumerate(self._notes):
            words = notes[i] if i < len(notes) else ""
            if label.text() != words:
                label.setText(words)
            label.setVisible(bool(words))

    def _last_line(self, export) -> str:
        """Spec 7.10: when, and the name, or that the figure has moved on. A name too long for the line stays in its tooltip,
        since no word here is ever cut with an ellipsis."""
        words = f"Last Export {export.last_time}"
        if export.changed:
            return f"{words}, Changed Since"
        named = f"{words}, {export.last_name}"
        return named if self.last_words.fontMetrics().horizontalAdvance(named) <= _LAST_LINE_W else words

    def _sync_export(self, view):
        export = view.export
        self.progress.setVisible(export.running)
        if export.running:
            self.progress_words.setText(export.words)
            self.progress_bar.setValue(int(export.fraction * 1000))
        for button in (self.tiff, self.png, self.svg):
            button.setEnabled(not export.running)
        self.last.setVisible(bool(export.last_time) and not export.running)
        if export.last_time:
            self.last_words.setText(self._last_line(export))
            self.last_words.setToolTip(f"{export.last_name}. {export.done_words}")
        words = zoom_export.printed_size(view.S)["words"] if view.S["wells"] and view.S["layout"] == zm.LAYOUT_ZOOM else ""
        if self.printed.text() != words:
            self.printed.setText(words)
        self.printed.setVisible(bool(words))
        self.caption.setVisible(bool(view.S["wells"]))

    def sync(self, view):
        status = view.status
        self._sync_engine_notes(view.engine.notes)
        for i, label in enumerate(self._lines):
            words = status.check_lines[i] if i < len(status.check_lines) else ""
            if label.text() != words:
                label.setText(words)
            label.setVisible(bool(words))
            _flag(label, "amber", words in status.amber)
        first = status.not_ready[0] if status.not_ready else None
        self._not_ready = first[0] if first else None
        self.show_well.setVisible(first is not None)
        if first is not None:
            words = f"Show {first[1]}"
            fits = self.show_well.fontMetrics().horizontalAdvance(words) <= _SHOW_WELL_W
            self.show_well.setText(words if fits else "Show This Well")
            self.show_well.setToolTip(f"Open The Well That Stops This Export: {first[1]}")
        self.stain_on_top.setVisible(bool(status.hidden_wells) and view.S["blend"] != "on_top")    # offered, never in force
        _flag(self.tiff, "primary", first is None)
        self._sync_export(view)


# --- above the canvas -----------------------------------------------------------------------------------------------------

def reading_words(reading) -> str:
    """``Reading B1_Hoechst.tif, 340 Of 761 MB, About 5 s Left, File 2 Of 4``, with only what is known yet (spec 7.2)."""
    parts = [f"{reading.doing} {os.path.basename(reading.path)}"]
    if reading.total:
        parts.append(f"{reading.done / 1e6:.0f} Of {reading.total / 1e6:.0f} MB")
    if reading.seconds_left is not None:
        parts.append(f"About {math.ceil(reading.seconds_left)} s Left")
    if reading.files > 1:
        parts.append(f"File {reading.file} Of {reading.files}")
    return ", ".join(parts)


class ReadingStrip(QFrame):
    """What is being read, with a real Cancel, above the canvas. Only there while something is."""

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_reading_strip")
        row = _row(self, margins=(12, 4, 12, 4))
        self.words = QLabel("", self)
        self.words.setObjectName("zoom_reading_words")
        self.words.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.words, 1)
        row.addWidget(_button("Cancel", "btn_cancel_reading", "Stop Reading These Files. Nothing Part Read Is Placed",
                              actions.cancel_reading, self))
        self.setVisible(False)

    def sync(self, view):
        reading = view.engine.reading
        self.setVisible(reading is not None)
        if reading is not None:
            words = reading_words(reading)
            self.words.setText(words)
            self.words.setToolTip(words)


class StatusLine(QLabel):
    """Under the canvas, in place of the app's status bar: what the pointer is over, what a control had to say for a moment,
    and the one word for a panel on screen with only overview pixels (spec 7.2), in that order. A label's words would be its
    width, and a long done message would push the window wider and redo the figure, so they get the room there is and the
    whole sentence stays in the tooltip."""

    def __init__(self, parent=None):
        super().__init__("", parent)
        self.setObjectName("zoom_status_line")
        self.setContentsMargins(12, 2, 12, 2)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._hover, self._flash, self._quality = "", "", ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self.flash(""))

    def _show(self):
        words = self._hover or self._flash or self._quality
        self.setText(words)
        self.setToolTip(words)

    def hover(self, words):
        self._hover = words
        self._show()

    def flash(self, words):
        """The tool's status note, for what needs no answer: Copied Box Sizes, Caption Copied."""
        self._flash = words
        if words:
            self._timer.start(_FLASH_MS)
        self._show()

    def quality(self, word):
        self._quality = word
        self._show()

    def flashed(self) -> str:
        return self._flash
