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
from raman.app.zoom_sections import (_INDENT, _INNER_W, _SWATCH, NumberField, _breakable, _button, _color_icon, _column, _combo,
                                     _fit_list, _flag, _in_rows, _muted, _row, _say_on, _set_combo, _set_style, _set_tick,
                                     _sized_by_nothing, _swatch_style, _tab, _tick)
from raman.core.app_logging import get_logger as _get_logger
from raman.session import zoom_caption as zcap
from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_ops as zo

_logger = _get_logger("raman.app.zoom_figure_sections")

_BODY_W = _INNER_W - _INDENT            # A fold's body is indented by this.
_MAX_PANELS = 6                         # The tool's. ``zoom_ops.set_panels`` keeps to it, and a tab or tick stands for each.
_ROW_NAME_W = 190                       # What the table has beside Show, In Merged and its arrows. A longer name wraps.
_LARGE_MPX = 100                        # The tool's "Large figure" hint (contract section 4).
_FRAME_PALETTE = (("Black", "#000000"), ("White", "#ffffff"), ("Red", "#ff0000"), ("Yellow", "#ffff00"), ("Green", "#00ff00"),
                  ("Cyan", "#00ffff"), ("Magenta", "#ff00ff"), ("Blue", "#0000ff"))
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
_SHORTEST_ROW_NAME = 8                  # Characters One Panel Of's list holds at least: a well's label can be any length.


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
        self.name = _WrappedLabel(_ROW_NAME_W, section)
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
            row.name.ensurePolished()
            name = _breakable(zm.view_name(S, kind), row.name, _ROW_NAME_W)
            if row.name.text() != name:
                row.name.setText(name)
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
        self._tab_rows = _column(spacing=2)
        self._tabs = []
        for i in range(_MAX_PANELS):
            words, tip = ("Panel 1", "The Region Panel 1 Shows") if i == 0 else (f"Box {i}", f"The Box In Panel {i} That Opens "
                                                                                 f"Into Panel {i + 1}")
            tab = _tab(words, f"btn_box_tab_{i}", tip, lambda chosen=i: self._actions.select_box(chosen), self._box)
            self._tabs.append(tab)
        column.addLayout(self._tab_rows)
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
        self._aspect.setMinimumWidth(84)        # or the QSS's padding clips Square 1:1 by a pixel (placement.audit)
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
        _in_rows(self._tab_rows, self._tabs, _BODY_W)
        box = well["chain"][i]
        for field, number in self._fields.items():
            number.show_value(str(box[field]))
        words = f"{box['w']} x {box['h']} File Px"
        um = well["scale"]["um_per_px"]
        if um is not None:
            words += f" = {box['w'] * um:.6g} x {box['h'] * um:.6g} um"
        self._info.setText(words)


# --- the scale bar --------------------------------------------------------------------------------------------------------

class ScaleSection(QWidget):
    """Spec 7.9, with Delivery 1's two sources: Typed and None. A typed value stays on its well and in this document. Use Last
    Value offers what was typed in this panel's life and no longer, since nothing typed is stored outside the figure. Beside
    every value is what it implies, so a wrong number can be caught at a glance."""

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_scale")
        self._actions = actions
        self._view = None
        self._last_typed = None
        column = _column(self, spacing=3)
        size = _row()
        size.addWidget(_word("Pixel Size", self))
        self._pixel = NumberField(actions, "Pixel Size", "field_pixel_size", "This Well's Pixel Size, From Your Microscope's "
                                  "Settings. Nothing Is Guessed, And Blank Means No Bar", self._pixel_typed, self, width=70,
                                  blank_ok=True)
        size.addWidget(self._pixel)
        size.addWidget(_word("um/px", self))
        size.addStretch(1)
        column.addLayout(size)
        offers = _row()
        self._use_last = _button("Use Last Value", "btn_use_last_value", "Use The Pixel Size Typed Last. The Record Says So",
                                 self._use_last_pressed, self)
        offers.addWidget(self._use_last)
        self._use_all = _button("Use For All Wells", "btn_use_for_all_wells", "Give Every Other Well This Pixel Size, Once. A "
                                "Well Added Later Does Not Take It", self._use_all_pressed, self)
        offers.addWidget(self._use_all)
        offers.addStretch(1)
        column.addLayout(offers)
        self._state = _muted(self, "zoom_scale_state", _BODY_W)
        column.addWidget(self._state)
        column.addWidget(self._build_bar())
        self._bar_words = _muted(self, "zoom_bar_words", _BODY_W)
        column.addWidget(self._bar_words)

    def _build_bar(self):
        bar = QWidget(self)
        bar.setObjectName("zoom_scale_bar")
        column = _column(bar, spacing=3)
        length = _row()
        length.addWidget(_word("Length", bar))
        self._mode = _combo("cmb_bar_mode", "Choose The Bar's Length Yourself, Or Take A Round Number Near A Quarter Of Its "
                            "Panel", bar, _BAR_MODES)
        self._mode.currentIndexChanged.connect(self._mode_chosen)
        length.addWidget(self._mode)
        self._length = NumberField(self._actions, "Length", "field_bar_length", "The Bar's Length In um", self._length_typed,
                                   bar, width=56, blank_ok=True)
        length.addWidget(self._length)
        self._length_unit = _word("um", bar)
        length.addWidget(self._length_unit)
        length.addStretch(1)
        column.addLayout(length)
        self._blank = _muted(bar, "zoom_bar_blank", _BODY_W)
        column.addWidget(self._blank)
        shown = _row(spacing=4)
        shown.addWidget(_word("Show On", bar))
        self._panel_ticks = []
        for i in range(_MAX_PANELS):
            tick = _tick(str(i + 1), f"tick_bar_panel_{i}", f"Draw A Bar On Panel {i + 1}",
                         lambda on, k=i: self._actions.apply(zo.set_bar_panel, k, on), bar)
            shown.addWidget(tick)
            self._panel_ticks.append(tick)
        shown.addStretch(1)
        column.addLayout(shown)
        looks = _row()
        looks.addWidget(_word("Color", bar))
        self._color = _combo("cmb_bar_color", "The Bar And Its Text", bar, _BAR_COLORS)
        self._color.currentIndexChanged.connect(lambda i: self._actions.apply(zo.set_style, "barColor", self._color.itemData(i)))
        looks.addWidget(self._color)
        self._outline = _tick("Outline", "tick_bar_outline", "An Edge Around The Bar And Its Text, So They Read On A Bright Picture",
                              lambda on: self._actions.apply(zo.set_style, "barOutline", on), bar)
        looks.addWidget(self._outline)
        looks.addStretch(1)
        column.addLayout(looks)
        grid = _grid()
        self._numbers = {}
        for at, (field, word, tip) in enumerate((("barThick", "Bar %", "Bar Thickness"), ("barText", "Text %", "Text Size"),
                                                 ("barMargin", "Margin %", "Distance From The Panel's Edge"),
                                                 ("barGap", "Gap %", "Space Between Text And Bar"))):
            grid.addWidget(_word(word, bar), at // 2, 2 * (at % 2))
            self._numbers[field] = NumberField(self._actions, word.removesuffix(" %"), f"field_{field}",
                                               f"{tip}, {_PERCENT_WORDS}", lambda value, f=field: self._actions.apply(zo.set_style, f, value),
                                               bar, width=44)
            grid.addWidget(self._numbers[field], at // 2, 2 * (at % 2) + 1)
        grid.setColumnStretch(4, 1)
        column.addLayout(grid)
        return bar

    def _pixel_typed(self, value):
        if value is not None and value > 0:
            self._last_typed = value
        well_id = self._view.selected_well
        if well_id is not None:
            self._actions.apply(zm.set_typed_scale, well_id, value)

    def _use_last_pressed(self):
        self._actions.apply(zm.set_typed_scale, self._view.selected_well, self._last_typed, "Use Last Value")

    def _use_all_pressed(self):
        self._actions.apply(zm.use_for_all_wells, self._view.selected_well)

    def _mode_chosen(self, index):
        self._actions.apply(zo.set_bar_mode, self._mode.itemData(index), self._view.selected_well)

    def _length_typed(self, value):
        self._actions.apply(zo.set_bar_length, value)

    def sync(self, view):
        self._view = view
        S = view.S
        scale_style = S["style"]["scale"]
        has_well = view.selected_well is not None
        self._pixel.setEnabled(has_well)
        scale = zm._find_well(S, view.selected_well)["scale"] if has_well else None
        um = scale["um_per_px"] if scale else None
        self._pixel.show_value("" if um is None else f"{um:g}")
        self._use_last.setVisible(has_well and um is None and self._last_typed is not None)
        if self._last_typed is not None:
            self._use_last.setText(f"Use Last Value {self._last_typed:g} um/px")
        self._use_all.setVisible(um is not None and len(S["wells"]) > 1)
        self._sync_state(S, view, scale)
        _set_combo(self._mode, scale_style["mode"])
        manual = scale_style["mode"] == "manual"
        self._length.setVisible(manual)
        self._length_unit.setVisible(manual)
        self._length.show_value("" if scale_style["lengthUm"] is None else f"{scale_style['lengthUm']:g}")
        _say_on(self._blank, "The Length Is Blank, So The Automatic Length Is Used." if manual and not scale_style["lengthUm"]
                else "")
        for i, tick in enumerate(self._panel_ticks):
            tick.setVisible(i < S["nPanels"])
            _set_tick(tick, zo.bar_shown(S, i))
        _set_combo(self._color, scale_style["color"] if scale_style["color"] == "#000000" else "#ffffff")
        _set_tick(self._outline, zm.outline_on(S, "scale"))
        for field, number in self._numbers.items():
            number.show_value(f"{zo.style_value(S, field):g}")

    def _sync_state(self, S, view, scale):
        if scale is None:
            _say_on(self._state, "")
            _say_on(self._bar_words, "")
            return
        well = zm._find_well(S, view.selected_well)
        if scale["um_per_px"] is None:
            _say_on(self._state, f"None: {scale.get('reason', '')}".rstrip(": "), amber=True)
        else:
            _say_on(self._state, f"{scale['state']} {scale['um_per_px']:g} um/px, {zm._whole_image_text(well)}",
                    amber=scale["state"] in zm._SCALE_AMBER)
        _say_on(self._bar_words, zo.bar_words(S, well["id"]))


# --- style ----------------------------------------------------------------------------------------------------------------

class _ColorRow(QWidget):
    """One panel's frame: the tool's palette, with the color in force ringed, and Other for any color."""

    def __init__(self, actions, i, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_frame_colors")
        self._actions, self._i, self._color = actions, i, "#000000"
        row = _row(self, spacing=2)
        name = QLabel(f"P{i + 1}", self)
        name.setFixedWidth(18)
        row.addWidget(name)
        self._swatches = {}
        for word, color in _FRAME_PALETTE:
            swatch = QToolButton(self)
            swatch.setObjectName(f"swatch_frame_{i}_{color[1:]}")
            swatch.setToolTip(f"Panel {i + 1}'s Frame, And The Box That Opens Into It, In {word}")
            swatch.setFixedSize(_SWATCH, _SWATCH)
            swatch.clicked.connect(lambda _checked=False, chosen=color: actions.apply(zo.set_frame_color, i, chosen))
            row.addWidget(swatch)
            self._swatches[color] = swatch
        row.addSpacing(4)
        row.addWidget(_button("Other", f"btn_frame_color_{i}", f"Any Color For Panel {i + 1}'s Frame", self._other, self))
        row.addStretch(1)

    def _other(self):
        chosen = _pick_color(self, self._color)
        if chosen is not None:
            self._actions.apply(zo.set_frame_color, self._i, chosen)

    def set_color(self, color):
        self._color = color
        for name, swatch in self._swatches.items():
            ring = "2px solid #2C6E8F" if name == color.lower() else "1px solid #8A8A90"
            _set_style(swatch, f"QToolButton {{ background: {name}; border: {ring}; border-radius: 2px; }}")
            swatch.setProperty("on", name == color.lower())


class _ColorButton(QToolButton):
    """A color that is one press from the app's color dialog."""

    def __init__(self, actions, field, tip, name, parent=None):
        super().__init__(parent)
        self.setObjectName(name)
        self.setToolTip(tip)
        self.setFixedSize(_SWATCH + 4, _SWATCH + 4)
        self._color = "#000000"
        self.clicked.connect(lambda _checked=False: self._pressed(actions, field))

    def _pressed(self, actions, field):
        chosen = _pick_color(self, self._color)
        if chosen is not None:
            actions.apply(zo.set_style, field, chosen)

    def set_color(self, color):
        self._color = color
        _set_style(self, _swatch_style(color))


class StyleSection(QWidget):
    """Spec 7.6 and the tool's Style: frame colors, line sizes as percent of panel height, how rows align, the background and
    the well label with its Outline."""

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_style")
        self._actions = actions
        column = _column(self, spacing=3)
        self._frames = [_ColorRow(actions, i, self) for i in range(_MAX_PANELS)]
        for row in self._frames:
            column.addWidget(row)
        grid = _grid()
        self._numbers = {}
        fields = (("frameT", "Frame"), ("boxT", "Box Line"), ("gap", "Gap"), ("margin", "Margin"), ("labelSize", "Label Size"),
                  ("labelInset", "Label Inset"))
        for at, (field, word) in enumerate(fields):
            grid.addWidget(_word(word, self), at // 2, 2 * (at % 2))
            self._numbers[field] = NumberField(actions, word, f"field_{field}", f"{word}, {_PERCENT_WORDS}",
                                               lambda value, f=field: actions.apply(zo.set_style, f, value), self, width=44)
            grid.addWidget(self._numbers[field], at // 2, 2 * (at % 2) + 1)
        grid.setColumnStretch(4, 1)
        column.addLayout(grid)
        align = _row()
        align.addWidget(_word("Rows Align", self))
        self._align = _combo("cmb_row_align", "Panel 1's Width Follows Each Image's Shape, So Rows Can Differ Slightly In Width",
                             self, _ROW_ALIGNS)
        self._align.currentIndexChanged.connect(lambda i: actions.apply(zo.set_style, "rowAlign", self._align.itemData(i)))
        align.addWidget(self._align)
        align.addStretch(1)
        column.addLayout(align)
        corner = _row()
        corner.addWidget(_word("Label At", self))
        self._corner = _combo("cmb_label_corner", "Which Corner Of Its Panel The Well Label Sits In", self, _CORNERS)
        self._corner.currentIndexChanged.connect(lambda i: actions.apply(zo.set_style, "labelCorner", self._corner.itemData(i)))
        corner.addWidget(self._corner)
        corner.addStretch(1)
        column.addLayout(corner)
        looks = _row()
        looks.addWidget(_word("Label", self))
        self._label_color = _ColorButton(actions, "labelColor", "The Well Label's Color", "btn_label_color", self)
        looks.addWidget(self._label_color)
        self._bold = _tick("Bold", "tick_label_bold", "The Well Label In Bold",
                           lambda on: actions.apply(zo.set_style, "labelBold", on), self)
        looks.addWidget(self._bold)
        self._outline = _tick("Outline", "tick_label_outline", "An Edge Around The Well Label, So It Reads On A Bright Picture",
                              lambda on: actions.apply(zo.set_style, "labelOutline", on), self)
        looks.addWidget(self._outline)
        looks.addSpacing(8)
        looks.addWidget(_word("Background", self))
        self._bg = _ColorButton(actions, "bg", "The Figure's Background, Between And Around Its Panels", "btn_background", self)
        looks.addWidget(self._bg)
        looks.addStretch(1)
        column.addLayout(looks)

    def sync(self, view):
        S = view.S
        style = S["style"]
        for i, row in enumerate(self._frames):
            row.setVisible(i < S["nPanels"])
            row.set_color(style["frameColors"][i])
        for field, number in self._numbers.items():
            number.show_value(f"{zo.style_value(S, field):g}")
        _set_combo(self._align, style["rowAlign"])
        _set_combo(self._corner, style["label"]["corner"])
        self._label_color.set_color(style["label"]["color"])
        self._bg.set_color(style["bg"])
        _set_tick(self._bold, style["label"]["bold"])
        _set_tick(self._outline, zm.outline_on(S, "label"))


# --- export options -------------------------------------------------------------------------------------------------------

def _ratio_words(ratio) -> str:
    return "" if ratio is None else f"{ratio:.1f}" if ratio >= 10 else f"{ratio:.2f}"


def _ratio_table(rows) -> str:
    """The tool's table of file pixels per output pixel, with an enlarged panel in bold (contract section 20)."""
    if not rows:
        return ""
    head = "".join(f"<th>P{i + 1}</th>" for i in range(len(rows[0][1])))
    body = ""
    for name, ratios in rows:
        cells = "".join(f"<td>{'<b>' if r is not None and r < 0.9995 else ''}{_ratio_words(r)}</td>" for r in ratios)
        body += f"<tr><td>{html.escape(name)}&nbsp;</td>{cells}</tr>"
    return f"<table cellspacing='3'><tr><th align='left'>File / Output</th>{head}</tr>{body}</table>"


class ExportOptionsSection(QWidget):
    """Spec 7.10: panel height, DPI and a Figure Width that solves for height, what the figure comes to, the enlargement
    warning, Preview Size, and panels by themselves. The figure's own buttons are the footer's."""

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_export_options")
        self._actions = actions
        column = _column(self, spacing=3)
        grid = _grid()
        self._height = NumberField(actions, "Panel Height", "field_panel_height", "Each Panel's Height In The File, In Pixels",
                                   lambda value: actions.apply(zo.set_panel_height, value), self, width=52)
        self._dpi = NumberField(actions, "DPI", "field_dpi", "What The File Says Its Size On Paper Is. It Changes No Pixel",
                                lambda value: actions.apply(zo.set_dpi, value), self, width=52)
        self._width = NumberField(actions, "Figure Width", "field_figure_width", "The Figure's Width On Paper. The Panel "
                                  "Height Is Solved From It", lambda value: actions.apply(zo.set_figure_width, value), self,
                                  width=52)
        grid.addWidget(_word("Panel Height", self), 0, 0)
        grid.addWidget(self._height, 0, 1)
        grid.addWidget(_word("DPI", self), 0, 2)
        grid.addWidget(self._dpi, 0, 3)
        grid.addWidget(_word("Figure Width", self), 1, 0)
        grid.addWidget(self._width, 1, 1)
        grid.addWidget(_word("mm", self), 1, 2)
        grid.setColumnStretch(4, 1)
        column.addLayout(grid)
        self._size = _muted(self, "zoom_figure_size", _BODY_W)
        column.addWidget(self._size)
        self._table = _WrappedLabel(_BODY_W, self)
        self._table.setObjectName("zoom_ratio_table")
        self._table.setToolTip("File Pixels Per Output Pixel, By Row And Panel. Below 1 A Panel Is Enlarged")
        column.addWidget(self._table)
        self._warning = _muted(self, "zoom_enlarged_words", _BODY_W)
        column.addWidget(self._warning)
        self._no_enlarging = _button("Set Height So Nothing Is Enlarged", "btn_no_enlargement", "The Tallest Panel Height At "
                                     "Which Every Panel Shows Its File's Own Pixels Or Fewer", self._no_enlarging_pressed, self)
        column.addWidget(self._no_enlarging)
        preview = _row()
        preview.addWidget(_word("Preview Size", self))
        self._preview = _combo("cmb_preview_size", "How Large The Figure Is On Screen. A Small Preview Of A Sparse Stain Is Much "
                               "Dimmer Than Its Export, So Export Pixels Shows It As The File Will, And The Canvas Scrolls", self,
                               _PREVIEW_SIZES)
        self._preview.currentIndexChanged.connect(lambda i: actions.set_preview_exact(self._preview.itemData(i)))
        preview.addWidget(self._preview)
        preview.addStretch(1)
        column.addLayout(preview)
        column.addWidget(self._build_panels())

    def _build_panels(self):
        self._panels = QWidget(self)
        self._panels.setObjectName("zoom_single_panels")
        column = _column(self._panels, spacing=3)
        chooser = _row()
        chooser.addWidget(_word("One Panel Of", self._panels, "A Panel By Itself: Its Picture With No Frame, Box, Label Or Bar"))
        self._row = _combo("cmb_export_row", "Which Row To Export A Panel Of", self._panels)
        _sized_by_nothing(self._row, _SHORTEST_ROW_NAME)
        chooser.addWidget(self._row, 1)
        column.addLayout(chooser)
        buttons = _row(spacing=2)
        self._panel_buttons = []
        for i in range(_MAX_PANELS):
            button = _button(f"P{i + 1}", f"btn_export_panel_{i}", f"Export Panel {i + 1} Of This Row As A PNG, With No "
                             "Annotations", lambda chosen=i: self._panel_pressed(chosen), self._panels)
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            buttons.addWidget(button)
            self._panel_buttons.append(button)
        buttons.addSpacing(6)
        buttons.addWidget(_button("All As Zip", "btn_export_zip", "Export Every Filled Panel Of Every Row As A PNG, In One Zip",
                                  lambda: self._actions.exports.press_zip(), self._panels))
        buttons.addStretch(1)
        column.addLayout(buttons)
        return self._panels

    def _no_enlarging_pressed(self):
        self._actions.apply(lambda S: zo.set_panel_height(S, zo.height_with_no_enlargement(S)))

    def _panel_pressed(self, i):
        self._actions.exports.press_panel(max(0, self._row.currentIndex()), i)

    def sync(self, view):
        S = view.S
        self._height.show_value(str(S["export"]["panelH"]))
        self._dpi.show_value(str(S["export"]["dpi"]))
        has_figure = bool(S["wells"]) and S["layout"] == zm.LAYOUT_ZOOM
        self._width.setVisible(has_figure)
        self._panels.setVisible(has_figure)
        self._table.setVisible(has_figure)
        _set_combo(self._preview, view.preview_exact)
        if not has_figure:
            _say_on(self._size, "")
            _say_on(self._warning, "")
            self._no_enlarging.setVisible(False)
            return
        printed = zoom_export.printed_size(S)
        self._width.show_value(f"{printed['width_mm']:.0f}")
        mpx = printed["width_px"] * printed["height_px"] / 1e6
        large = (f". Large Figure: {mpx:.0f} Megapixels, About {mpx * 4 / 1000:.1f} GB Of Memory For The Frame Alone"
                 if mpx >= _LARGE_MPX else "")
        _say_on(self._size, f"Figure {printed['width_px']} x {printed['height_px']} Px{large}")
        rows, enlarged = zo.panel_ratios(S)
        table = _ratio_table(rows)
        if self._table.text() != table:
            self._table.setText(table)
        words = (f"Past The File's Own Pixels: {'; '.join(enlarged)}. The Export Still Works, And These Panels Are Interpolated."
                 if enlarged else "")
        _say_on(self._warning, words)
        self._no_enlarging.setVisible(bool(enlarged))
        self._sync_panels(S, rows)

    def _sync_panels(self, S, rows):
        names = [name for name, _ in rows]
        current = [self._row.itemText(i) for i in range(self._row.count())]
        if names != current:
            at = self._row.currentIndex()
            self._row.clear()
            self._row.addItems(names)
            self._row.setCurrentIndex(min(max(at, 0), len(names) - 1))
            _fit_list(self._row)
        for i, button in enumerate(self._panel_buttons):
            button.setVisible(i < S["nPanels"])
