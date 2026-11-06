"""zoom_contrast_section.py — the Zoom Figure's Contrast fold: a tab per channel, its histogram and its numbers (spec 7.8).

**Contrast belongs to the channel.** The tabs are the selected well's channels, each marked with its color, and an edit lands on
what that channel draws with, its group's shared contrast or its own, so that its Merged and single views cannot disagree. A
press on a single-channel panel picks its tab, and a press on Merged leaves the tab where it was (spec 7.2).

**A drag on the histogram costs what a box drag does.** It moves the handle, the fields and the figure through the panel's
``live``, which redraws only the figure and makes no step, and its release is the one undo step (contract section 22). The
preview holds raw values per panel, so the numbers only remap and blend them. The histogram's axis is frozen for the length of a
drag, or the handle would run away from the hand (contract section 13).

The histogram drawn is the source's and not the file's when contrast is shared: the first channel's, or all of them pooled. A
histogram comes from what a pass left, so a channel opened from a project draws none until its pass lands.
"""
from __future__ import annotations

import math

import numpy as np
from qtpy.QtCore import QPointF, Qt
from qtpy.QtGui import QColor, QPainter, QPolygonF
from qtpy.QtWidgets import QSizePolicy, QWidget

from raman.app.zoom_figure_sections import _BODY_W, _word
from raman.app.zoom_sections import (NumberField, _button, _color_icon, _column, _combo, _flag, _in_rows, _muted, _row, _say_on,
                                     _set_combo, _set_tick, _tab, _tick, color_css)
from raman.core.app_logging import get_logger as _get_logger
from raman.session import zoom_contrast as zc
from raman.session import zoom_model as zm
from raman.session import zoom_ops as zo

_logger = _get_logger("raman.app.zoom_contrast_section")

_HIST_H = 70                     # The tool's, in device-independent pixels (contract section 13).
_AXIS_PCT = (0.01, 99.99)
_AXIS_PAD, _AXIS_PAD_OF_RANGE = 0.12, 0.0005
_WASH = QColor(255, 255, 255, 158)   # The tool's 62% white, outside the handles.
_HANDLE = QColor("#111111")
_BARS_GRAY = "#8a8a86"
_BARS_OF_PLANE = ("#b23a3a", "#3a8a3a", "#3a5fb2")
_PLANE_WORDS = ("R", "G", "B")
_SOURCES = (("First Well", "first"), ("All Wells Pooled", "pooled"))


class Histogram(QWidget):
    """Contract section 13's widget: counts on a log scale, a wash outside the handles, and a press that grabs the nearer handle
    and moves it at once. ``on_move(which, value)`` hears every move, and ``on_release()`` the end."""

    def __init__(self, on_move, on_release, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_histogram")
        self.setToolTip("Drag To Set Min And Max. Counts Are On A Log Scale")
        self.setFixedHeight(_HIST_H)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._on_move, self._on_release = on_move, on_release
        self._layers = []            # (histogram, color, opacity)
        self._range = (0, 1)
        self._low, self._high = 0.0, 1.0
        self._axis = (0.0, 1.0)
        self._dragging = None
        self._counted = {}           # (histogram's id, width) -> columns, so that a drag's frames only move a handle

    def show_hists(self, layers, value_range, low, high, plane_h=None):
        """``layers`` are ``(histogram, color, opacity)``. ``plane_h`` is what the axis is worked out from, the first layer's
        if not given. With no layers the widget is blank, and nothing can be dragged."""
        self._layers, self._range = layers, value_range
        self._low, self._high = low, high
        self._counted = {}
        if self._dragging is None and layers:
            self._axis = self._axis_for(layers[0][0] if plane_h is None else plane_h, value_range, low, high)
        self.update()

    def show_limits(self, low, high):
        self._low, self._high = low, high
        self.update()

    @staticmethod
    def _axis_for(h, value_range, low, high) -> tuple:
        """The tool's ``histAxisFor``: where the data is, with a margin, always widened to hold both handles."""
        h = np.asarray(h, dtype=np.float64)
        skip = zc.hist_ignore_zero(h)
        lo, hi = (zc._bin_value(zc._percentile_bin(h, pct, skip), h.size, value_range) for pct in _AXIS_PCT)
        pad = max((hi - lo) * _AXIS_PAD, (value_range[1] - value_range[0]) * _AXIS_PAD_OF_RANGE)
        a, b = min(max(value_range[0], lo - pad), low), max(min(value_range[1], hi + pad), high)
        return (a, b) if b > a else (a, a + 1)

    def _columns(self, h, width) -> np.ndarray:
        """Counts summed per column of pixels, with a dropped zero spike left out."""
        h = np.asarray(h, dtype=np.float64)
        a, b = self._axis
        values = self._range[0] + np.arange(h.size) * (self._range[1] - self._range[0]) / (h.size - 1)
        at = np.floor((values - a) / (b - a) * width).astype(np.int64)
        keep = (at >= 0) & (at < width) & (h > 0)
        if zc.hist_ignore_zero(h):
            keep[0] = False
        return np.bincount(at[keep], weights=h[keep], minlength=width)

    def _x(self, value, width) -> float:
        a, b = self._axis
        return (value - a) / (b - a) * width

    def _value_at(self, x) -> float:
        a, b = self._axis
        return a + x / max(1, self.width()) * (b - a)

    def paintEvent(self, _event):      # noqa: N802 (Qt naming)
        width, height = self.width(), self.height()
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor("#FFFFFF"))
            for h, color, opacity in self._layers:
                self._paint_bars(painter, h, color, opacity, width, height)
            if self._layers:
                self._paint_handles(painter, width, height)
        finally:
            painter.end()

    def _paint_bars(self, painter, h, color, opacity, width, height):
        columns = self._counted.get((id(h), width))
        if columns is None:
            columns = self._counted[id(h), width] = self._columns(h, width)
        top = columns.max(initial=0.0)
        if not top:
            return
        painter.setOpacity(opacity)
        fill = QColor(color)
        scale = (height - 2) / math.log1p(top)
        for x in np.flatnonzero(columns):
            bar = math.log1p(columns[x]) * scale
            painter.fillRect(int(x), int(height - bar), 1, math.ceil(bar), fill)
        painter.setOpacity(1.0)

    def _paint_handles(self, painter, width, height):
        low, high = self._x(self._low, width), self._x(self._high, width)
        if low > 0:
            painter.fillRect(0, 0, int(min(width, low)), height, _WASH)
        if high < width:
            painter.fillRect(int(max(0, high)), 0, int(width - max(0, high)), height, _WASH)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_HANDLE)
        for x in (low, high):
            at = max(1, min(width - 1, round(x)))
            painter.fillRect(at, 0, 1, height, _HANDLE)
            painter.drawPolygon(QPolygonF([QPointF(at - 5, 0), QPointF(at + 5, 0), QPointF(at, 7)]))

    def mousePressEvent(self, event):      # noqa: N802 (Qt naming)
        if event.button() != Qt.MouseButton.LeftButton or not self._layers:
            return
        value = self._value_at(event.position().x())
        self._dragging = "min" if abs(value - self._low) <= abs(value - self._high) else "max"
        self._on_move(self._dragging, value)

    def mouseMoveEvent(self, event):       # noqa: N802 (Qt naming)
        if self._dragging is not None:
            self._on_move(self._dragging, self._value_at(event.position().x()))

    def mouseReleaseEvent(self, event):    # noqa: N802 (Qt naming)
        if event.button() == Qt.MouseButton.LeftButton and self._dragging is not None:
            self._dragging = None
            self._on_release()


class ContrastSection(QWidget):
    """Spec 7.8, for the selected well. A tab stays by its channel's id, and goes where a press on the figure says."""

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setObjectName("zoom_contrast")
        self._actions = actions
        self._view = None
        self._channel = None             # the id of the channel whose tab is showing
        self._plane = 0                  # a Finished Overlay's R, G or B
        self._kind_seen = None
        self._tabs = {}
        self._body = QWidget(self)
        self._body.setObjectName("zoom_contrast_body")
        _column(self).addWidget(self._body)
        column = _column(self._body, spacing=3)
        self._tab_rows = _column(spacing=2)
        column.addLayout(self._tab_rows)
        ticks = _row()
        self._same = _tick("Use Same Contrast", "tick_same_contrast", "Every Channel Of This Group Draws With One Range. "
                           "Unticking Keeps It, So Ticking Again Brings It Back", self._same_ticked, self)
        ticks.addWidget(self._same)
        self._invert = _tick("Invert", "tick_invert", "Draw This Gray Channel Inverted", self._invert_ticked, self)
        ticks.addWidget(self._invert)
        ticks.addStretch(1)
        column.addLayout(ticks)
        column.addWidget(self._build_planes())
        self._who = _muted(self, "zoom_contrast_who", _BODY_W)
        column.addWidget(self._who)
        self._hist = Histogram(self._dragged, self._released, self)
        column.addWidget(self._hist)
        column.addLayout(self._build_numbers())
        column.addLayout(self._build_auto())
        column.addWidget(self._build_source())
        self._full = _muted(self, "zoom_drawn_at_full_color", _BODY_W)
        self._full.setToolTip("The Share Of This File's Signal At Or Above Max, From Its Whole Histogram, However Small The "
                              "Preview")
        column.addWidget(self._full)
        self._signal = _muted(self, "zoom_contrast_signal", _BODY_W)
        column.addWidget(self._signal)

    def _build_planes(self):
        self._planes = QWidget(self)
        self._planes.setObjectName("zoom_overlay_planes")
        row = _row(self._planes, spacing=2)
        self._plane_tabs = []
        for i, words in enumerate(_PLANE_WORDS):
            tab = _tab(words, f"btn_plane_{words.lower()}", f"Edit The {words} Plane Of This Finished Overlay",
                       lambda chosen=i: self._plane_chosen(chosen), self._planes)
            row.addWidget(tab)
            self._plane_tabs.append(tab)
        row.addSpacing(8)
        self._link = _tick("Link", "tick_link_planes", "All Three Planes Take One Range, Which Keeps A Neutral Gray Neutral",
                           self._link_ticked, self._planes)
        row.addWidget(self._link)
        row.addStretch(1)
        return self._planes

    def _build_numbers(self):
        row = _row()
        row.addWidget(_word("Min", self))
        self._min = NumberField(self._actions, "Min", "field_contrast_min", "Raw Values At And Below This Draw As Black",
                                lambda value: self._limit_typed("min", "Min", value), self, width=54)
        row.addWidget(self._min)
        row.addWidget(_word("Max", self))
        self._max = NumberField(self._actions, "Max", "field_contrast_max", "Raw Values At And Above This Draw At Full Color",
                                lambda value: self._limit_typed("max", "Max", value), self, width=54)
        row.addWidget(self._max)
        row.addWidget(_word("Gamma", self))
        self._gamma = NumberField(self._actions, "Gamma", "field_contrast_gamma", "Above 1 Brightens The Mid Tones. On A Stain, "
                                  "Anything But 1 Is Stated In The Legend", self._gamma_typed, self, width=38)
        row.addWidget(self._gamma)
        row.addStretch(1)
        return row

    def _build_auto(self):
        row = _row(spacing=4)
        row.addWidget(_button("Auto", "btn_contrast_auto", "Min And Max From The Histogram's Percentiles. A Spike At Exact Zero "
                              "Is Left Out", self._auto_pressed, self))
        self._low_pct = NumberField(self._actions, "Lower Percentile", "field_pct_low", "Auto's Lower Percentile",
                                    lambda value: self._percentile_typed(0, value), self, width=38)
        row.addWidget(self._low_pct)
        row.addWidget(_word("To", self))
        self._high_pct = NumberField(self._actions, "Upper Percentile", "field_pct_high", "Auto's Upper Percentile",
                                     lambda value: self._percentile_typed(1, value), self, width=42)
        row.addWidget(self._high_pct)
        row.addWidget(_word("%", self))
        row.addStretch(1)
        row.addWidget(_button("Full Range", "btn_contrast_full", "The Lowest Signal To The Image's Maximum. These Values Are "
                              "Then Fixed, And Do Not Follow The Wells", self._full_pressed, self))
        return row

    def _build_source(self):
        self._source_row = QWidget(self)
        self._source_row.setObjectName("zoom_contrast_source")
        row = _row(self._source_row)
        row.addWidget(_word("Values From", self._source_row))
        self._source = _combo("cmb_contrast_source", "Where A Shared Group's Auto Comes From. Values You Set Are Kept",
                              self._source_row, _SOURCES)
        self._source.currentIndexChanged.connect(self._source_chosen)
        row.addWidget(self._source)
        row.addStretch(1)
        return self._source_row

    # --- what a hand does -----------------------------------------------------------------------------------------------

    def _resolved(self, S):
        return zm.resolved_contrast(S, zm._find_channel(S, self._channel)[1])

    def _tab_chosen(self, channel_id):
        self._channel, self._plane = channel_id, 0
        kind = zm._kind_of(zm._find_channel(self._actions.state(), channel_id)[1])
        self._actions.select_kind(kind)

    def _plane_chosen(self, plane):
        self._plane = plane
        self.sync(self._view)

    def _dragged(self, which, value):
        """No step and no sync: only the figure and this section's own numbers, so a drag costs what a box drag does."""
        S = zo.set_contrast_limit(self._actions.state(), self._channel, which, value, self._plane)
        self._actions.live(S, "contrast")
        contrast = self._resolved(S)
        self._hist.show_limits(contrast["min"][self._plane], contrast["max"][self._plane])
        self._min.show_value(zm._number(contrast["min"][self._plane]))
        self._max.show_value(zm._number(contrast["max"][self._plane]))

    def _released(self):
        self._actions.commit(self._actions.state())

    def _limit_typed(self, which, word, value):
        S = self._actions.apply(zo.set_contrast_limit, self._channel, which, value, self._plane)
        if S is None:
            return
        got = self._resolved(S)[which][self._plane]
        if abs(got - value) > 0.5:
            self._actions.say(zo.limit_note(word, value, got))
            self._actions.sync()

    def _gamma_typed(self, value):
        S = self._actions.apply(zo.set_gamma, self._channel, value)
        if S is not None and self._resolved(S)["gamma"] != value:
            self._actions.say(zo.limit_note("Gamma", value, self._resolved(S)["gamma"]))
            self._actions.sync()

    def _invert_ticked(self, on):
        self._actions.apply(zo.set_invert, self._channel, on)

    def _link_ticked(self, on):
        self._actions.apply(zo.set_linked, self._channel, on, self._plane)

    def _same_ticked(self, on):
        self._actions.apply(zo.set_same_contrast, self._channel, on)

    def _auto_pressed(self):
        self._actions.apply(zo.run_auto, self._channel, self._actions.pixels.hists_of)

    def _full_pressed(self):
        self._actions.apply(zo.run_full_range, self._channel, self._actions.pixels.hists_of)

    def _percentile_typed(self, i, value):
        S = self._actions.apply(zo.set_percentile, self._channel, i, value, self._actions.pixels.hists_of)
        if S is not None and not self._resolved(S)["auto"]:
            self._actions.flash("Percentile Saved. Press Auto To Apply It.")

    def _source_chosen(self, index):
        S = self._actions.apply(zo.set_contrast_source, self._source.itemData(index), self._actions.pixels.hists_of)
        if S is not None and not self._resolved(S)["auto"]:
            self._actions.flash("Your Contrast Values Are Kept. Press Auto To Take New Ones From This Source.")

    # --- what it shows --------------------------------------------------------------------------------------------------

    def _pick_channel(self, view, channels):
        """The tab a press on a single-channel panel asked for, or the one showing, or the first stain, as the mock opens on
        Hoechst rather than on the DIC behind it."""
        if view.selected_kind != self._kind_seen:
            self._kind_seen = view.selected_kind
            asked = next((c for c in channels if zm._kind_of(c) == view.selected_kind), None)
            if asked is not None and asked["id"] != self._channel:
                self._channel, self._plane = asked["id"], 0
        ids = [c["id"] for c in channels]
        if self._channel not in ids:
            first = next((c for c in channels if c["role"] == zc.ROLE_STAIN), channels[0])
            self._channel, self._plane = first["id"], 0

    def _sync_tabs(self, channels):
        ids = [c["id"] for c in channels]
        for gone in [i for i in self._tabs if i not in ids]:
            tab = self._tabs.pop(gone)
            tab.hide()                       # now, or it would hold its room in the row until it is deleted
            tab.deleteLater()
        for c in channels:
            tab = self._tabs.get(c["id"])
            if tab is None:
                tab = self._tabs[c["id"]] = _tab(c["name"], "btn_contrast_tab", "Edit This Channel's Contrast",
                                                 lambda chosen=c["id"]: self._tab_chosen(chosen), self)
                tab.setMaximumWidth(_BODY_W)    # A name longer than the fold is cut here, and whole in the tooltip and the well.
            tab.setText(c["name"])
            tab.setToolTip(f"Edit The Contrast Of {c['name']}")
            tab.setIcon(_color_icon(color_css(c["color"])))
            _flag(tab, "on", c["id"] == self._channel)
        _in_rows(self._tab_rows, [self._tabs[i] for i in ids], _BODY_W)

    def _members(self, S, c) -> list:
        return [(w, o) for w in S["wells"] for o in w["channels"] if o["contrast_key"] == c["contrast_key"]]

    def _who_words(self, S, c, contrast, shared) -> str:
        how = "Auto" if contrast["auto"] else "Fixed Values"
        if contrast["auto"] and contrast["full"]:
            how = "Full Range"
        if not shared:
            return f"{how}, For This Channel Alone"
        members = self._members(S, c)
        if len(members) < 2:
            return how
        names = ", ".join(zm._well_name(S, w) for w, _ in members)
        return f"{how}, Shared By {names}"

    def sync(self, view):
        self._view = view
        S = view.S
        well = zm._find_well(S, view.selected_well) if view.selected_well is not None else None
        self._body.setVisible(well is not None)
        if well is None:
            return
        self._pick_channel(view, well["channels"])
        self._sync_tabs(well["channels"])
        c = zm._find_channel(S, self._channel)[1]
        contrast = zm.resolved_contrast(S, c)
        is_overlay = c["role"] == zc.ROLE_OVERLAY
        shared = c["contrast_key"] not in S["unshared"]
        _set_tick(self._same, shared)
        self._planes.setVisible(is_overlay)
        if is_overlay:
            for i, tab in enumerate(self._plane_tabs):
                _flag(tab, "on", i == self._plane)
            _set_tick(self._link, contrast["linked"])
        plane = self._plane if is_overlay else 0
        self._min.show_value(zm._number(contrast["min"][plane]))
        self._max.show_value(zm._number(contrast["max"][plane]))
        self._gamma.show_value(f"{contrast['gamma']:g}")
        self._invert.setVisible(c["role"] == zc.ROLE_GRAY)
        _set_tick(self._invert, contrast["invert"])
        self._low_pct.show_value(f"{S['autoPct'][0]:g}")
        self._high_pct.show_value(f"{S['autoPct'][1]:g}")
        _say_on(self._who, self._who_words(S, c, contrast, shared))
        self._source_row.setVisible(shared and len(self._members(S, c)) > 1)
        _set_combo(self._source, S["contrastSource"])
        self._sync_hist(S, c, contrast, plane)
        _say_on(self._signal, view.status.channel_states[c["id"]]["signal"])

    def _sync_hist(self, S, c, contrast, plane):
        read = zo.source_hists(S, c["id"], self._actions.pixels.hists_of)
        if read is None:
            self._hist.show_hists([], (0, 1), 0, 1)
            _say_on(self._full, "")
            return
        planes, value_range = read
        low, high = contrast["min"][plane], contrast["max"][plane]
        if c["role"] == zc.ROLE_OVERLAY:
            layers = ([(h, _BARS_OF_PLANE[k], 0.45) for k, h in enumerate(planes)] if contrast["linked"]
                      else [(planes[plane], _BARS_OF_PLANE[plane], 0.9)])
        else:
            layers = [(planes[0], color_css(c["color"]) if c["color"] else _BARS_GRAY, 0.9)]
        self._hist.show_hists(layers, value_range, low, high, plane_h=planes[plane])
        own = self._actions.pixels.hists_of(c)
        words = ""
        if own is not None and c["role"] == zc.ROLE_STAIN:
            hist = own[0][c["file"]["plane"] or 0]
            words = f"Drawn At Full Color: {zc.drawn_at_full_color(hist, high, own[1]) * 100:.0f}% Of Signal"
        _say_on(self._full, words)
