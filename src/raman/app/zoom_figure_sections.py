"""zoom_figure_sections.py — the Zoom Figure's sidebar below the wells: the table, then the folds, each with ``sync(view)``.

The rules are ``zoom_sections``'s, whose small parts are used here: a section holds no document, a control calls one operation
through ``actions``, the panel, and what a section shows can only be what comes back. A number field accepts anything and
reports what became of it, so a limit is ``zoom_ops``'s and its sentence is the panel's to say.

Only what Delivery 1 can do is offered. **Channels** is Delivery 2, and ``zoom_model.panels`` raises under it, so Left To Right
has no second choice yet, and saved wells are Delivery 3. Contrast is in ``zoom_contrast_section``, for its size.
"""
from __future__ import annotations

import html

from qtpy.QtCore import Qt
from qtpy.QtGui import QColor
from qtpy.QtWidgets import QGridLayout, QLabel, QSizePolicy, QToolButton, QWidget

from raman.app import dialogs, zoom_export
from raman.app.figure_board_panel import _WrappedLabel
from raman.app.zoom_sections import (_INDENT, _INNER_W, _SWATCH, NumberField, _button, _color_icon, _column, _combo, _flag,
                                     _muted, _row, _say_on, _set_combo, _set_tick, _swatch_style, _tab, _tick)
from raman.core.app_logging import get_logger as _get_logger
from raman.session import zoom_caption as zcap
from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_ops as zo

_logger = _get_logger("raman.app.zoom_figure_sections")

_BODY_W = _INNER_W - _INDENT            # A fold's body is indented by this.
_MAX_PANELS = 6                         # The tool's. ``zoom_ops.set_panels`` keeps to it, and a tab or tick stands for each.
_ROW_NAME_W = 70
_LARGE_MPX = 100                        # The tool's "Large figure" hint (contract section 4).
_FRAME_PALETTE = ("#000000", "#ffffff", "#ff0000", "#ffff00", "#00ff00", "#00ffff", "#ff00ff", "#0000ff")
_ASPECTS = (("Square 1:1", 1.0), ("4:3", 4 / 3), ("3:2", 1.5), ("16:9", 16 / 9), ("3:4", 0.75), ("2:3", 2 / 3))
_CUSTOM = "custom"
_PANEL1_MODES = (("Whole Image", "whole"), ("Centered Square", "square"), ("Custom Crop", _CUSTOM))
_INTERPS = (("Bilinear", "bilinear"), ("Nearest Neighbor", "nearest"))
_ROW_ALIGNS = (("Zoom Panels In Columns", "right"), ("Panel 1 At Left Edge", "left"))
_CORNERS = (("Top Left", "tl"), ("Top Right", "tr"), ("Bottom Left", "bl"), ("Bottom Right", "br"))
_BAR_MODES = (("Auto, About 1/4 Of Panel", "auto"), ("Enter Length", "manual"))
_BAR_COLORS = (("White", "#ffffff"), ("Black", "#000000"))
_PREVIEW_SIZES = (("Fit Window", False), ("Export Pixels", True))
_PERCENT_WORDS = "Percent Of Panel Height, So It Stays In Proportion At Any Export Size"


def _word(text, parent, tip="") -> QLabel:
    label = QLabel(text, parent)
    if tip:
        label.setToolTip(tip)
    return label


def _grid(parent=None) -> QGridLayout:
    grid = QGridLayout(parent)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(6)
    grid.setVerticalSpacing(3)
    return grid


def _pick_color(widget, current) -> str | None:
    """Any color, through the app's own dialog. A swatch's palette needs no dialog, and this is for what it does not have."""
    chosen = dialogs.pick_color(widget.window(), QColor(current))
    return None if chosen is None else chosen.name()


# --- the table ------------------------------------------------------------------------------------------------------------

class LayoutSection(QWidget):
    """Left To Right. Channels arrives with Delivery 2, and until then there is nothing to choose, so this is a statement and
    not a control that would crash or do nothing."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_layout")
        row = _row(self, margins=(0, 2, 0, 2))
        row.addWidget(_word("Left To Right", self))
        state = QLabel("Zoom Levels", self)
        state.setObjectName("zoom_layout_state")
        state.setToolTip("Each Column Is One Zoom Level, And Each Row One View Of One Well")
        row.addWidget(state)
        row.addStretch(1)

    def sync(self, _view):
        """Nothing here changes in Delivery 1."""


class _TableRow:
    """One kind's line of the table. Not a widget of its own, so that its cells line up in the section's one grid."""

    def __init__(self, section, kind):
        slug = zc.fold_name(kind)
        self.name = QLabel("", section)
        self.name.setObjectName("zoom_table_name")
        self.show = _tick("", f"tick_show_{slug}", "Show This View As A Row Of Each Well",
                          lambda on, k=kind: section.ticked_show(k, on), section)
        self.merged = _tick("", f"tick_in_merged_{slug}", "Draw This Channel In The Merged View",
                            lambda on, k=kind: section.ticked_merged(k, on), section)
        self.up = QToolButton(section)
        self.up.setObjectName("btn_view_up")
        self.up.setArrowType(Qt.ArrowType.UpArrow)
        self.up.setToolTip("Move This View Up. The Table's Order Is The Figure's")
        self.up.clicked.connect(lambda _checked=False, k=kind: section.moved_up(k))

    def cells(self):
        return (self.name, self.show, self.merged, self.up)

    def delete(self):
        for cell in self.cells():
            cell.deleteLater()


class TableSection(QWidget):
    """Spec 7.6 and 7.7: one row per kind, with what shows and what goes in Merged, and the figure's Blend, always in view."""

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_table")
        self._actions = actions
        self._rows = {}
        self._order = []
        column = _column(self, margins=(0, 0, 0, 4), spacing=3)
        self._grid = _grid()
        self._grid.setColumnMinimumWidth(0, _ROW_NAME_W)
        self._grid.setColumnStretch(0, 1)
        self._show_head = _muted(self, "table_show")
        self._show_head.setText("Show")
        self._show_head.setToolTip("Tick A View To Show It As A Row Of Each Well")
        self._merged_head = _muted(self, "table_in_merged")
        self._merged_head.setText("In Merged")
        self._merged_head.setToolTip("Tick A Channel To Draw It In The Merged View")
        self._grid.addWidget(self._show_head, 0, 1, Qt.AlignmentFlag.AlignHCenter)
        self._grid.addWidget(self._merged_head, 0, 2, Qt.AlignmentFlag.AlignHCenter)
        self._grid.setColumnMinimumWidth(3, 16)
        column.addLayout(self._grid)
        blend = _row()
        blend.addWidget(_word("Blend", self))
        self._blend = _combo("cmb_blend", "How Merged Mixes Its Channels. Screen Is What The Keyence Overlay Does", self,
                             [(words, key) for key, words in zcap.BLEND_LABELS.items()])
        self._blend.currentIndexChanged.connect(self._blended)
        blend.addWidget(self._blend)
        blend.addStretch(1)
        column.addLayout(blend)

    def ticked_show(self, kind, on):
        self._actions.apply(lambda S: zm.set_table(S, show={kind: on}))

    def ticked_merged(self, kind, on):
        self._actions.apply(lambda S: zm.set_table(S, in_merged={kind: on}))

    def moved_up(self, kind):
        self._actions.apply(zo.move_view_up, kind)

    def _blended(self, index):
        blend = self._blend.itemData(index)
        self._actions.apply(lambda S: zm.set_table(S, blend=blend))

    def _lay_out(self, order):
        """Cells go back in the grid only when the rows really change, since a hand may be on one."""
        if order == self._order:
            return
        for gone in [kind for kind in self._rows if kind not in order]:
            self._rows.pop(gone).delete()
        for row in self._rows.values():
            for cell in row.cells():
                self._grid.removeWidget(cell)
        for i, kind in enumerate(order):
            row = self._rows.get(kind)
            if row is None:
                row = self._rows[kind] = _TableRow(self, kind)
            self._grid.addWidget(row.name, i + 1, 0)
            self._grid.addWidget(row.show, i + 1, 1, Qt.AlignmentFlag.AlignHCenter)
            self._grid.addWidget(row.merged, i + 1, 2, Qt.AlignmentFlag.AlignHCenter)
            self._grid.addWidget(row.up, i + 1, 3)
        self._order = list(order)

    def sync(self, view):
        S = view.S
        table = S["table"]
        order = list(table["order"])
        self._lay_out(order)
        ticks = table["show"][S["layout"]]
        has_merged = zm.MERGED in order
        self._merged_head.setVisible(has_merged)
        for i, kind in enumerate(order):
            row = self._rows[kind]
            row.name.setText(zm.view_name(S, kind))
            _set_tick(row.show, ticks.get(kind))
            _set_tick(row.merged, table["in_merged"].get(kind, True))
            row.merged.setVisible(has_merged and kind != zm.MERGED)
            row.up.setVisible(i > 0)
        _set_combo(self._blend, S["blend"])


# --- boxes ----------------------------------------------------------------------------------------------------------------

class BoxesSection(QWidget):
    """Panels, Copy Box Sizes, and the box in hand by its numbers. The canvas holds which box that is, a tab here picks it, and
    a press on the figure moves the tab (contract section 7)."""

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_boxes")
        self._actions = actions
        self._view = None
        self._custom_aspect = False
        column = _column(self, spacing=3)
        first = _row()
        first.addWidget(_word("Panels", self, "How Many Zoom Levels, From 2 To 6, In The Whole Figure"))
        self._panels = NumberField(actions, "Panels", "field_panels", "How Many Zoom Levels, From 2 To 6, In The Whole Figure",
                                   self._panels_typed, self, width=34)
        first.addWidget(self._panels)
        self._copy = _button("Copy Box Sizes", "btn_copy_box_sizes", "Give The Boxes Of Every Other Well The Sizes Of This "
                             "Well's, Each Keeping Its Own Place", self._copy_pressed, self)
        first.addWidget(self._copy)
        first.addStretch(1)
        column.addLayout(first)
        column.addWidget(self._build_box())
        column.addWidget(self._build_choices())

    def _build_box(self):
        self._box = QWidget(self)
        self._box.setObjectName("zoom_box_editor")
        column = _column(self._box, spacing=3)
        tabs = _row(spacing=2)
        self._tabs = []
        for i in range(_MAX_PANELS):
            words, tip = ("Panel 1", "The Region Panel 1 Shows") if i == 0 else (f"Box {i}", f"The Box In Panel {i} That Opens "
                                                                                 f"Into Panel {i + 1}")
            tab = _tab(words, f"btn_box_tab_{i}", tip, lambda chosen=i: self._actions.select_box(chosen), self._box)
            tabs.addWidget(tab)
            self._tabs.append(tab)
        tabs.addStretch(1)
        column.addLayout(tabs)
        grid = _grid()
        self._fields = {}
        for at, (field, word) in enumerate((("x", "X"), ("y", "Y"), ("w", "Width"), ("h", "Height"))):
            grid.addWidget(_word(word, self._box), at // 2, 2 * (at % 2))
            self._fields[field] = NumberField(
                self._actions, word, f"field_box_{field}", f"{word} Of The Box, In File Pixels. Typing In Panel 1 Makes It A "
                "Custom Crop", lambda value, f=field: self._box_typed(f, value), self._box, width=62,
                on_focus=lambda focused: self._actions.canvas.set_box_field_focused(focused))
            grid.addWidget(self._fields[field], at // 2, 2 * (at % 2) + 1)
        grid.setColumnStretch(4, 1)
        column.addLayout(grid)
        self._info = _muted(self._box, "zoom_box_info", _BODY_W)
        self._info.setToolTip("Drag On The Figure, Or Use The Arrow Keys, With Shift For 10 Px")
        column.addWidget(self._info)
        return self._box

    def _build_choices(self):
        choices = QWidget(self)
        choices.setObjectName("zoom_box_choices")
        grid = _grid(choices)
        self._mode = _combo("cmb_panel1_mode", "What Panel 1 Shows In Every Well", choices, _PANEL1_MODES)
        self._mode.currentIndexChanged.connect(self._mode_chosen)
        grid.addWidget(_word("Panel 1 Shows", choices), 0, 0)
        grid.addWidget(self._mode, 0, 1, 1, 2)
        self._aspect = _combo("cmb_zoom_aspect", "The Shape Of The Zoom Panels", choices, [*_ASPECTS, ("Custom", _CUSTOM)])
        self._aspect.currentIndexChanged.connect(self._aspect_chosen)
        grid.addWidget(_word("Zoom Panels", choices), 1, 0)
        grid.addWidget(self._aspect, 1, 1)
        self._aspect_field = NumberField(self._actions, "Aspect Ratio", "field_aspect", "Zoom Panel Width Over Height, From "
                                         "0.2 To 5", self._aspect_typed, choices, width=50)
        grid.addWidget(self._aspect_field, 1, 2)
        self._interp = _combo("cmb_interp", "How A Panel Is Drawn Where It Is Enlarged Past The File's Pixels, Which Usually "
                              "Happens At Export", choices, _INTERPS)
        self._interp.currentIndexChanged.connect(lambda i: self._actions.apply(zo.set_interp, self._interp.itemData(i)))
        grid.addWidget(_word("Enlarging", choices), 2, 0)
        grid.addWidget(self._interp, 2, 1, 1, 2)
        grid.setColumnStretch(3, 1)
        return choices

    def _panels_typed(self, value):
        S = self._actions.apply(zo.set_panels, value)
        if S is not None and S["nPanels"] != zg.js_round(value):
            self._actions.say(zo.limit_note("Panels", value, S["nPanels"]))
            self._actions.sync()

    def _copy_pressed(self):
        well_id = self._view.selected_well
        if well_id is None:
            self._actions.say("Add Files First: There Are No Boxes To Copy.")
            self._actions.sync()
            return
        S = self._actions.apply(zo.copy_box_sizes, well_id)
        if S is not None:
            self._actions.flash(zo.copied_note(S, well_id))

    def _box_typed(self, field, value):
        well_id, i = self._view.selected_well, self._view.selected_box
        S = self._actions.apply(zo.set_box_field, well_id, i, field, value)
        note = None if S is None else zo.box_field_note(S, well_id, i, field, value)
        if note:
            self._actions.say(note)
            self._actions.sync()

    def _mode_chosen(self, index):
        mode = self._mode.itemData(index)
        if self._actions.apply(zo.set_panel1_mode, mode) is not None and mode == _CUSTOM:
            self._actions.select_box(0)

    def _aspect_chosen(self, index):
        aspect = self._aspect.itemData(index)
        self._custom_aspect = aspect == _CUSTOM
        if self._custom_aspect:
            self._actions.sync()
        else:
            self._actions.apply(zo.set_aspect, aspect)

    def _aspect_typed(self, value):
        S = self._actions.apply(zo.set_aspect, value)
        if S is not None and S["zoomAspect"] != value:
            self._actions.say(zo.limit_note("Aspect Ratio", value, S["zoomAspect"]))
            self._actions.sync()

    def sync(self, view):
        self._view = view
        S = view.S
        self._panels.show_value(str(S["nPanels"]))
        self._box.setVisible(view.selected_well is not None)
        if view.selected_well is not None:
            self._sync_box(S, zm._find_well(S, view.selected_well), view.selected_box)
        _set_combo(self._mode, S["panel1Mode"])
        preset = next((aspect for _, aspect in _ASPECTS if abs(aspect - S["zoomAspect"]) < 1e-6), None)
        shows_field = self._custom_aspect or preset is None
        _set_combo(self._aspect, _CUSTOM if shows_field else preset)
        self._aspect_field.setVisible(shows_field)
        self._aspect_field.show_value(f"{S['zoomAspect']:.3g}")
        _set_combo(self._interp, S["interp"])

    def _sync_box(self, S, well, i):
        for k, tab in enumerate(self._tabs):
            tab.setVisible(k < S["nPanels"])
            if k < S["nPanels"]:
                tab.setIcon(_color_icon(S["style"]["frameColors"][k]))
                _flag(tab, "on", k == i)
        box = well["chain"][i]
        for field, number in self._fields.items():
            number.show_value(str(box[field]))
        words = f"{box['w']} x {box['h']} File Px"
        um = well["scale"]["um_per_px"]
        if um is not None:
            words += f" = {box['w'] * um:.6g} x {box['h'] * um:.6g} um"
        self._info.setText(words)
