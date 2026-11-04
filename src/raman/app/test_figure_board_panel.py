"""The Figure Board surface: the grid the operator arranges, the one brightness, the gate drawn over
the cells, and an export that re-reads full resolution without freezing the window.

Two disciplines run through this file and are worth naming, because a test that has neither can pass
against a broken panel.

**Measure the RENDERED state.** A picture that was computed is not a picture that is on screen. Every
claim about what a panel shows is read back off the widget through ``panel_image``, and the pixel
claims (the gate rings, the scale bar, the label, a deviating brightness) are counted in the QImage
that panel is actually holding.

**Distinct values per well, always.** Equal values hide crossed wiring: three wells at the same
brightness would let a board that drew well A's pixels into well B's panel pass every assertion here.
So every well in these fixtures differs from every other, in its picture, in its readings and in its
metadata.
"""
import ast
import csv
import os
import pathlib

import numpy as np
import pytest
from qtpy.QtCore import QModelIndex, Qt
from qtpy.QtGui import QImage
from qtpy.QtWidgets import QAbstractButton, QApplication, QComboBox, QGroupBox, QLabel

from raman.app import figure_board_panel as panel_module
from raman.app.figure_board_panel import (
    _EXPORT_NO_GATE_CSV,
    _EXPORT_NO_LOADER,
    _MAX_FIGURE_PX,
    _NO_FL_PANEL,
    _NO_THRESHOLD,
    _UNSET_VALUE,
    FigureBoardPanel,
)
from raman.session import figure_board as fb


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


# --- fixtures ----------------------------------------------------------------------------------------

#: The thumbnail every fixture well stores, and the full frame it was decimated from. Not square and
#: not a round ratio, because the operator's real records are 711x706 out of 3553x3526 and a square
#: fixture cannot tell a board that uses one axis scale for both from one that keeps them apart.
_THUMB_HW = (100, 110)
_FULL_HW = (500, 561)


def _rec(well_id, *, floor=0.0, values=(100.0, 300.0, 900.0), um_per_px=0.5, no_fl=False,
         excluded=None, area=400.0):
    """One view record, in the shape ``well_view.read_view_record`` returns.

    ``floor`` shifts the whole fluorescence image, so two wells built with different floors are
    genuinely different pictures and a shared display range has something to be shared ACROSS.
    """
    rng = np.random.default_rng(abs(hash(well_id)) % 9973)
    h, w = _THUMB_HW
    n = len(values)
    rec = {
        "well_id": np.array(str(well_id)),
        "capture_id": np.array(""),
        "flatfield_scope": np.array(""),
        "full_shape": np.asarray(_FULL_HW, dtype=np.int64),
        "bf": (rng.random((h, w)) * 50.0).astype(np.float32),
        "cell_id": np.arange(1, n + 1),
        "x": np.linspace(40.0, _FULL_HW[1] - 40.0, n),
        "y": np.linspace(40.0, _FULL_HW[0] - 40.0, n),
        "area_px": np.full(n, float(area)),
        "fl": np.asarray(values, dtype=float),
        # DOUBLE the corrected column, so a board that gated the wrong quantity cannot pass.
        "fl_raw": np.asarray(values, dtype=float) * 2.0,
        "excluded": np.asarray(excluded if excluded is not None else np.zeros(n), dtype=np.int8),
    }
    if um_per_px is not None:
        rec["um_per_px"] = np.array(float(um_per_px))
    if not no_fl:
        rec["fl_image"] = (rng.random((1, h, w)) * 100.0 + float(floor)).astype(np.float32)
    return rec


def _wells():
    """Three wells that differ in every axis this panel can read."""
    return {"A1": _rec("A1", floor=0.0, values=(10.0, 20.0, 30.0)),
            "A2": _rec("A2", floor=800.0, values=(1000.0, 2000.0, 3000.0)),
            "A3": _rec("A3", floor=300.0, values=(400.0, 500.0, 600.0))}


class _Loads:
    """A record reader that counts its calls, so "read once" is checkable."""

    def __init__(self, records):
        self.records = dict(records)
        self.asked = []

    def __call__(self, well_ids):
        self.asked.append(list(well_ids))
        return [(w, self.records[w]) for w in well_ids if w in self.records]


def _panel(_app, records=None, *, gate=None, fields=None, loader=None, save_to=None, tick=True):
    records = _wells() if records is None else records
    reader = records if isinstance(records, _Loads) else _Loads(records)
    board = FigureBoardPanel(
        load_records=reader,
        available_wells=lambda: list(reader.records),
        resolve_field=(fields if fields is not None else (lambda w, k: (None, ""))),
        gate=gate,
        export_loader=loader,
        pick_save_path=(None if save_to is None else (lambda suggested: save_to)))
    board._reader = reader          # a handle for the tests; the panel itself never reads it
    if tick:
        board._set_every_well(True)
    return board


def _bits(image):
    """A QImage as an ``(h, w, 4)`` uint8 array, working on both Qt bindings."""
    img = image.convertToFormat(QImage.Format.Format_RGB32)
    ptr = img.constBits()
    try:
        ptr.setsize(img.sizeInBytes())
    except AttributeError:
        pass
    flat = np.frombuffer(memoryview(ptr), dtype=np.uint8)
    return flat.reshape(img.height(), img.bytesPerLine())[:, :img.width() * 4] \
               .reshape(img.height(), img.width(), 4).copy()


def _count_ink(image, ink):
    """How many pixels of ``image`` are close to the ``#RRGGBB`` colour ``ink``."""
    a = _bits(image).astype(int)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    want = (int(ink[1:3], 16), int(ink[3:5], 16), int(ink[5:7], 16))
    return int(((np.abs(r - want[0]) < 40) & (np.abs(g - want[1]) < 40)
                & (np.abs(b - want[2]) < 40)).sum())


def _shown(widget):
    """Is this widget shown, as the panel decided rather than as the desktop sees it?

    ``isVisible()`` is False for every child of a window nobody has shown, which is every widget in
    this file, so it cannot tell "the panel hid this" from "nothing is on screen". ``isHidden()``
    reports the explicit state, which is the one the panel sets.
    """
    return not widget.isHidden()


def _caption(board, well_id):
    """The notes printed under one panel. Read off the widget by POSITION in its own layout, not by
    ``findChildren`` order, so a panel that grew another label cannot silently move the answer."""
    holder = board._panel_labels[well_id].parentWidget()
    return holder.layout().itemAt(1).widget().text()


def _grid_position(board, well_id):
    """``(row, col)`` of one well's panel in the board's own layout, read off the QGridLayout."""
    label = board._panel_labels.get(well_id)
    if label is None:
        return None
    holder = label.parentWidget()
    index = board._board.indexOf(holder)
    if index < 0:
        return None
    row, col, _rs, _cs = board._board.getItemPosition(index)
    return (row, col)


# --- the grid the operator arranges --------------------------------------------------------------------

def test_every_ticked_well_gets_a_panel(_app):
    board = _panel(_app)
    assert board.board_wells() == ["A1", "A2", "A3"]
    assert board._board.count() == 3
    assert all(board.panel_image(w) is not None for w in ("A1", "A2", "A3"))


def test_unticking_a_well_takes_its_panel_off_the_board(_app):
    board = _panel(_app)
    board._chosen.discard("A2")
    board._sync_list()
    board.reload()
    assert board.board_wells() == ["A1", "A3"]
    assert board._board.count() == 2
    assert board.panel_image("A2") is None


def test_the_rows_and_columns_the_operator_sets_are_the_grid_that_is_drawn(_app):
    board = _panel(_app)
    board._rows.setValue(3)
    board._cols.setValue(1)
    assert [_grid_position(board, w) for w in ("A1", "A2", "A3")] == [(0, 0), (1, 0), (2, 0)]
    board._rows.setValue(1)
    board._cols.setValue(3)
    assert [_grid_position(board, w) for w in ("A1", "A2", "A3")] == [(0, 0), (0, 1), (0, 2)]


def test_a_grid_too_small_is_refused_and_every_well_is_still_drawn(_app):
    """The model refuses rather than truncating, and the board must not answer that by drawing two of
    the three wells the operator ticked. It falls back to the automatic grid and says so."""
    board = _panel(_app)
    board._rows.setValue(1)
    board._cols.setValue(2)
    assert board._board.count() == 3, "a well the operator ticked was dropped from the board"
    assert _shown(board._notice)
    said = board._notice.text()
    assert "would be dropped" in said and "automatic grid" in said, said


def test_dragging_a_panel_pushes_the_others_along_rather_than_swapping(_app):
    board = _panel(_app)
    board.move_panel_to(0, 2)
    assert board.board_wells() == ["A2", "A3", "A1"]


def test_a_real_drop_lands_where_qt_says_it_did(_app):
    """The index conversion, checked against Qt itself rather than against my reading of the docs.

    ``rowsMoved`` names the destination as the row the item would go BEFORE, counted while it is
    still in place, and ``move_panel`` takes an index in the finished list. Driving the model's own
    ``moveRow`` makes Qt emit the real signal with its real arguments, so the two orders must agree:
    the one the list is showing and the one the board is drawing.
    """
    board = _panel(_app)
    model = board._well_list.model()
    assert model.moveRow(QModelIndex(), 0, QModelIndex(), 3), "Qt would not perform the move"
    listed = [board._well_list.item(i).text() for i in range(board._well_list.count())]
    assert board.board_wells() == listed == ["A2", "A3", "A1"]
    assert model.moveRow(QModelIndex(), 2, QModelIndex(), 0), "Qt would not perform the move"
    listed = [board._well_list.item(i).text() for i in range(board._well_list.count())]
    assert board.board_wells() == listed == ["A1", "A2", "A3"]


def test_a_reorder_lands_in_the_grid_it_was_asked_for(_app):
    board = _panel(_app)
    board._rows.setValue(1)
    board._cols.setValue(3)
    board.move_panel_to(2, 0)
    assert [_grid_position(board, w) for w in ("A3", "A1", "A2")] == [(0, 0), (0, 1), (0, 2)]


def test_the_arrangement_survives_unticking_and_reticking_a_well(_app):
    """A well taken off the board and put back must come back where it was. Appending it instead
    would rearrange a figure the operator had already ordered, for a change they did not make."""
    board = _panel(_app)
    board.move_panel_to(0, 2)               # A2, A3, A1
    board._chosen.discard("A3")
    board._sync_list()
    board.reload()
    board._chosen.add("A3")
    board._sync_list()
    board.reload()
    assert board.board_wells() == ["A2", "A3", "A1"]


def test_a_drag_to_a_position_that_does_not_exist_is_refused_not_crashed(_app):
    board = _panel(_app)
    board.move_panel_to(0, 9)
    assert board.board_wells() == ["A1", "A2", "A3"]


# --- the labels ------------------------------------------------------------------------------------------

def test_a_panel_is_labelled_with_the_field_the_operator_chose(_app):
    agents = {"A1": "Doxorubicin", "A2": "Staurosporine", "A3": "DMSO"}
    board = _panel(_app, fields=lambda w, k: (agents.get(w) if k == "treatment_agent" else None,
                                              "well"))
    board._label_by.setCurrentIndex(board._label_by.findData("treatment_agent"))
    assert board.panel_label("A1") == "A1  Doxorubicin"
    assert board.panel_label("A2") == "A2  Staurosporine"


def test_a_field_nobody_filled_in_says_so_rather_than_leaving_a_bare_well_name(_app):
    board = _panel(_app, fields=lambda w, k: (None, ""))
    board._label_by.setCurrentIndex(board._label_by.findData("treatment_agent"))
    assert board.panel_label("A1") == f"A1  {_UNSET_VALUE}"


def test_the_label_menu_offers_every_field_the_parameter_editor_does(_app):
    from raman.app.experiment_panel import FIELD_SECTIONS
    board = _panel(_app)
    offered = [board._label_by.itemData(i) for i in range(board._label_by.count())]
    wanted = [key for _s, rows in FIELD_SECTIONS for (key, _l, _k, _o) in rows]
    assert offered[0] == "", "the first entry must be the well name alone"
    assert offered[1:] == wanted


def _undecorated(board, well_id):
    """The same panel's picture WITHOUT the label, the gate or the bar: the shading alone.

    Built from the board's own plane and its own range, so the only thing that can differ between
    this and ``panel_image`` is what :func:`_decorate` painted.
    """
    from raman.app.well_compare_dialog import _lut
    plane = board._planes[well_id]
    rng = board.panel_range(well_id)
    return panel_module._fit(
        panel_module._qimage(plane, levels=(rng.low, rng.high),
                             lut=_lut(board.fluorescence_colormap())),
        panel_module._PANEL_BOX, panel_module._PANEL_BOX)


def _label_plate_width(board, well_id):
    """How far right the label plate reaches, in panel pixels.

    Measured as the rightmost column of the top band that the decoration darkens. With the bar and
    the gate turned off, the plate is the only thing there is to darken it.
    """
    decorated = _bits(board.panel_image(well_id)).astype(int)
    plain = _bits(_undecorated(board, well_id)).astype(int)
    band = np.abs(decorated[:40, :, :3] - plain[:40, :, :3]).max(axis=(0, 2))
    changed = np.flatnonzero(band > 0)
    return int(changed.max()) + 1 if changed.size else 0


def test_the_label_is_drawn_into_the_picture_and_its_own_text_sizes_it(_app):
    """A label that exists only in a string is not on the figure. Something has to reach the pixels.

    THE GLYPHS ARE NOT ASSERTED, and that is a limitation of this environment rather than a gap left
    for convenience. Measured while writing this: under ``QT_QPA_PLATFORM=offscreen`` on this machine
    a ``drawText`` of a fifteen character string at 33 px puts FOUR non black pixels on the image and
    reports a fallback advance of 14 px per character, while the same call under the real windows
    platform puts 6943 pixels down and reports 263 px for the string. A glyph assertion here would be
    measuring the font stack, and it would fail on a correct panel.

    What IS checkable offscreen, and what proves the label's own text reached the painter, is the
    plate behind it: its width comes from ``QFontMetrics.horizontalAdvance`` of THIS label, so a
    longer value has to make a wider plate. A panel that painted a fixed plate, or that labelled
    every panel from one well, fails that.
    """
    agents = {"A1": "Doxorubicin hydrochloride and more", "A2": "X", "A3": "DMSO"}
    board = _panel(_app, fields=lambda w, k: (agents.get(w), "well"))
    board._show_bar.setChecked(False)
    short = _label_plate_width(board, "A1")            # the well name alone
    assert short > 0, "no label plate was painted at all"
    board._label_by.setCurrentIndex(board._label_by.findData("treatment_agent"))
    long_label = _label_plate_width(board, "A1")
    assert long_label > short + 20, (short, long_label)
    # ...and the plate follows the WELL's own value, not the first one on the board.
    assert _label_plate_width(board, "A2") < long_label


def test_the_label_sits_on_a_plate_so_it_reads_over_a_bright_panel(_app):
    """White text on a saturated panel is invisible, so the label is drawn on a translucent plate.

    Measured on A2, whose fluorescence sits at the top of the shared range and therefore comes out
    near white: the plate has to DARKEN a block of it. Checked separately from the width above,
    because that one is satisfied by the glyphs alone and would stay green with the plate deleted.
    """
    board = _panel(_app)
    board._show_bar.setChecked(False)
    decorated = _bits(board.panel_image("A2")).astype(int)
    plain = _bits(_undecorated(board, "A2")).astype(int)
    darker = ((plain[:40, :, :3] - decorated[:40, :, :3]).min(axis=2) > 20).sum()
    assert darker > 300, f"only {darker} pixels were darkened, so there is no plate behind the label"


def test_the_field_value_travels_with_its_own_well(_app):
    """Distinct values per well, so a board that labelled every panel from the first well passes
    nothing here. The tooltips are checked as well as the strings, because the tooltip is what is on
    the widget and the string is only what a method returned."""
    agents = {"A1": "Doxorubicin", "A2": "Staurosporine", "A3": "DMSO"}
    board = _panel(_app, fields=lambda w, k: (agents.get(w), "well"))
    board._label_by.setCurrentIndex(board._label_by.findData("treatment_agent"))
    assert [board.panel_label(w) for w in ("A1", "A2", "A3")] == \
        ["A1  Doxorubicin", "A2  Staurosporine", "A3  DMSO"]
    for well_id, agent in agents.items():
        assert agent in board._panel_labels[well_id].toolTip()


# --- the scale bar -----------------------------------------------------------------------------------------

def _bar_length(image):
    """The longest run of bar coloured pixels on any row of the bottom third of ``image``."""
    a = _bits(image).astype(int)
    bottom = a[int(a.shape[0] * 0.66):]
    white = (bottom[..., 0] > 235) & (bottom[..., 1] > 235) & (bottom[..., 2] > 235)
    best = 0
    for row in white:
        run = 0
        for on in row:
            run = run + 1 if on else 0
            best = max(best, run)
    return best


def test_a_bar_is_drawn_from_the_recorded_pixel_size(_app):
    board = _panel(_app)
    board._bar_um.setValue(50.0)
    assert _bar_length(board.panel_image("A1")) > 3


def test_a_shorter_bar_is_asked_for_and_a_shorter_bar_is_drawn(_app):
    board = _panel(_app)
    board._bar_um.setValue(100.0)
    long_bar = _bar_length(board.panel_image("A1"))
    board._bar_um.setValue(25.0)
    short_bar = _bar_length(board.panel_image("A1"))
    assert long_bar > short_bar + 2, (long_bar, short_bar)


def test_the_drawn_bar_is_the_model_s_length_moved_onto_the_drawn_picture(_app):
    """The number is the model's, and the only thing this panel does to it is the last fit. Getting
    that factor wrong draws a bar five times too short with a perfectly plausible label on it."""
    records = {"A1": _rec("A1", um_per_px=0.5)}
    board = _panel(_app, records)
    board._bar_um.setValue(50.0)
    image = board.panel_image("A1")
    bar = fb.scale_bar_for_record(records["A1"], 50.0, space="thumbnail")
    expected = bar.length_px * image.width() / float(_THUMB_HW[1])
    assert abs(_bar_length(image) - expected) <= 2.0, (_bar_length(image), expected)


def test_a_well_with_no_recorded_pixel_size_says_why_and_draws_no_bar(_app):
    board = _panel(_app, {"A1": _rec("A1", um_per_px=None)})
    said = _caption(board, "A1")
    assert "fabricated measurement" in said, said
    assert _bar_length(board.panel_image("A1")) < 4


def test_a_refused_bar_says_the_export_will_refuse_too(_app):
    """The board and the export do not measure the pixel size from the same place.

    On the operator's real plate every view record stores NaN and every bundle manifest stores
    0.363, so the preview honestly refuses a bar and the exported figure honestly carries one. Both
    are right about their own source. Without this sentence the operator meets the difference as a
    surprise in the file, which is the worst place to meet it.
    """
    board = _panel(_app, {"A1": _rec("A1", um_per_px=float("nan"))})
    said = _caption(board, "A1")
    assert "not a number" in said, said
    assert "applies the same rule" in said, said


def test_turning_the_bar_off_removes_it(_app):
    board = _panel(_app)
    board._bar_um.setValue(100.0)
    with_bar = _bar_length(board.panel_image("A1"))
    board._show_bar.setChecked(False)
    assert _bar_length(board.panel_image("A1")) < with_bar


# --- one shared brightness ----------------------------------------------------------------------------------

def test_every_panel_is_drawn_on_one_range(_app):
    """Three deliberately different brightnesses, one range. This is the visual analogue of the
    shared threshold: per panel auto scaling makes identical wells look different."""
    board = _panel(_app)
    ranges = {w: board.panel_range(w) for w in board.board_wells()}
    lows = {(r.low, r.high) for r in ranges.values()}
    assert len(lows) == 1, ranges
    assert all(r.shared for r in ranges.values())


def test_two_wells_of_different_brightness_really_look_different(_app):
    """The claim the shared range exists to make, checked in PIXELS.

    A1's fluorescence sits near zero and A2's near 800, so on one range A2's panel has to come out
    plainly brighter. Under per panel auto scaling both would fill the ramp and the two would look
    the same, which is the error this whole board is against and the one no assertion on a
    DisplayRange object can see.
    """
    board = _panel(_app)
    dim = _bits(board.panel_image("A1"))[..., :3].mean()
    bright = _bits(board.panel_image("A2"))[..., :3].mean()
    assert bright > dim + 40, (dim, bright)


def test_the_shared_range_moves_when_a_panel_leaves_the_board(_app):
    """A range that did not move would be a range computed over something other than the panels."""
    board = _panel(_app)
    both = board.display_range()
    board._chosen.discard("A2")             # A2 is the bright one
    board._sync_list()
    board.reload()
    assert board.display_range().high < both.high


def test_a_deviating_panel_is_labelled_on_the_panel_and_above_the_board(_app):
    board = _panel(_app)
    board._override_well.setCurrentIndex(board._override_well.findText("A1"))
    board._override_low.setValue(0.0)
    board._override_high.setValue(5.0)
    board._on_apply_override()
    assert not board.panel_range("A1").shared
    assert board.panel_range("A2").shared
    assert _shown(board._deviation_lbl)
    assert "A1" in board._deviation_lbl.text()
    caption = _caption(board, "A1")
    assert "for this panel alone" in caption, caption


def test_a_deviating_panel_really_looks_different(_app):
    """The label is not the point on its own. A deviation nobody can see is not a deviation, and a
    deviation that changes no pixel means the override never reached the drawing."""
    board = _panel(_app)
    before = _bits(board.panel_image("A3"))
    board._override_well.setCurrentIndex(board._override_well.findText("A3"))
    board._override_low.setValue(0.0)
    board._override_high.setValue(5.0)
    board._on_apply_override()
    after = _bits(board.panel_image("A3"))
    assert not np.array_equal(before, after)
    # And ONLY that panel: an override that moved its neighbours would be a shared range in disguise.
    assert board.panel_range("A2").low == board.display_range().low


def _fraction_of_colour(image, rgb, tol=6):
    """What fraction of a panel's pixels sit at one exact colour map entry.

    A fraction rather than a count, because the panel is fitted into its box and the box size is a
    module constant. The tolerance absorbs the smooth rescale, which leaves a uniform field uniform
    but is not required to leave it byte identical.
    """
    a = _bits(image).astype(int)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    hit = ((np.abs(r - rgb[0]) <= tol) & (np.abs(g - rgb[1]) <= tol) & (np.abs(b - rgb[2]) <= tol))
    return float(hit.mean())


def _top_colour(board):
    """The colour map's top entry, which is what a pixel at or above the range's high is drawn as."""
    return tuple(int(v) for v in panel_module._lut(board.fluorescence_colormap())[255][:3])


def test_a_panel_on_its_own_brightness_is_drawn_at_the_range_that_was_typed(_app):
    """The DECISIVE check, and the one "the pixels changed" cannot make.

    Falling back to the panel's own automatic stretch also changes every pixel, so a test that only
    asserts a difference passes against a board that threw the typed range away. This one names the
    pixels the typed range has to produce: 99.1% of A1's fluorescence is above 1 (measured on this
    fixture), so a range ending at 1 puts nearly all of it at the top of the colour map and the panel
    comes out one flat colour. Under an automatic stretch the same panel spreads across the whole
    ramp, and under the shared range it is dark, so neither can pass this. Drawn at the typed range
    it measures 0.960; the floor below is well clear of both that and of the few percent of the panel
    that is the burned in label and the scale bar rather than image.
    """
    board = _panel(_app)
    plane = np.asarray(board._planes["A1"])
    assert float((plane >= 1.0).mean()) > 0.98, "the fixture no longer has the distribution assumed"
    board._override_well.setCurrentIndex(board._override_well.findText("A1"))
    board._override_low.setValue(0.0)
    board._override_high.setValue(1.0)
    board._on_apply_override()
    assert board.panel_range("A1").usable, \
        "the panel reports a range no renderer will use, so nothing can have been drawn at it"
    assert _fraction_of_colour(board.panel_image("A1"), _top_colour(board)) > 0.9, \
        "A1 was not drawn at the range that was typed"


def test_a_panel_on_its_own_brightness_keeps_the_colour_map(_app):
    """The same branch that carries the levels carries the colour map, so losing one loses the other.
    A panel that silently went grayscale while its neighbours stayed in the map is a figure whose
    panels are not comparable at all, and nothing on screen says so."""
    board = _panel(_app)
    board._override_well.setCurrentIndex(board._override_well.findText("A3"))
    board._override_low.setValue(300.0)
    board._override_high.setValue(400.0)
    board._on_apply_override()
    a = _bits(board.panel_image("A3"))[..., :3].astype(int)
    coloured = (np.abs(a[..., 0] - a[..., 1]) > 8) | (np.abs(a[..., 1] - a[..., 2]) > 8)
    assert coloured.mean() > 0.2, "the deviating panel came out grayscale"


def test_sharing_one_brightness_again_puts_every_panel_back(_app):
    board = _panel(_app)
    board._override_well.setCurrentIndex(board._override_well.findText("A1"))
    board._override_low.setValue(0.0)
    board._override_high.setValue(5.0)
    board._on_apply_override()
    board._on_clear_overrides()
    assert all(board.panel_range(w).shared for w in board.board_wells())
    assert not _shown(board._deviation_lbl)


def test_an_override_for_a_well_that_left_the_board_is_dropped_rather_than_raising(_app):
    """The model REFUSES a stale override, deliberately, so a board that ignored the refusal would
    take the tab down the next time a well was unticked."""
    board = _panel(_app)
    board._override_well.setCurrentIndex(board._override_well.findText("A2"))
    board._override_low.setValue(0.0)
    board._override_high.setValue(5.0)
    board._on_apply_override()
    board._chosen.discard("A2")
    board._sync_list()
    board.reload()
    assert board.board_wells() == ["A1", "A3"]
    assert "A2" not in board._overrides


def test_a_brightness_that_does_not_rise_is_refused_with_a_reason(_app):
    """A button that silently did nothing would read as a broken control, and a range that does not
    rise is not a brightness."""
    board = _panel(_app)
    board._override_well.setCurrentIndex(board._override_well.findText("A1"))
    board._override_low.setValue(500.0)
    board._override_high.setValue(5.0)
    board._on_apply_override()
    assert "A1" not in board._overrides
    assert board.panel_range("A1").shared
    assert _shown(board._notice)
    assert "rise from a low to a high" in board._notice.text(), board._notice.text()


def test_a_well_with_no_fluorescence_is_still_a_panel_and_says_so(_app):
    board = _panel(_app, {"A1": _rec("A1"), "A2": _rec("A2", no_fl=True)})
    assert board.panel_image("A2") is not None, "the bright field should still be drawn"
    caption = _caption(board, "A2")
    assert _NO_FL_PANEL in caption, caption


def test_a_well_with_no_fluorescence_does_not_pull_the_shared_range_to_zero(_app):
    """It is on the board, so it is a panel; it has nothing to say about brightness, so it must not
    contribute a floor of zeros to the pooled range."""
    with_fl = _panel(_app, {"A1": _rec("A1", floor=500.0)}).display_range()
    plus_blank = _panel(_app, {"A1": _rec("A1", floor=500.0),
                               "A2": _rec("A2", no_fl=True)}).display_range()
    assert (plus_blank.low, plus_blank.high) == (with_fl.low, with_fl.high)


def test_the_shared_range_is_printed_in_numbers(_app):
    board = _panel(_app)
    said = board._shared_lbl.text()
    rng = board.display_range()
    assert f"{rng.low:,.1f}" in said and f"{rng.high:,.1f}" in said, said


# --- the gate overlay -----------------------------------------------------------------------------------------

def test_with_no_threshold_the_overlay_is_offered_and_explained_rather_than_drawn(_app):
    board = _panel(_app, gate=lambda: None)
    assert not board._show_gate.isEnabled()
    assert board._gate_note.text() == _NO_THRESHOLD


def test_turning_the_overlay_on_rings_the_cells(_app):
    board = _panel(_app, gate=lambda: {"threshold": 500.0, "quantity": "fl"})
    plain = _count_ink(board.panel_image("A2"), "#00E5FF")
    board._show_gate.setChecked(True)
    assert _count_ink(board.panel_image("A2"), "#00E5FF") > plain


def test_moving_the_threshold_changes_what_is_ringed(_app):
    """The panel keeps no threshold of its own. Only the gate callable moved here, and the picture
    has to follow it."""
    cut = {"threshold": 2500.0}
    board = _panel(_app, gate=lambda: {"threshold": cut["threshold"], "quantity": "fl"})
    board._show_gate.setChecked(True)
    high = _count_ink(board.panel_image("A2"), "#00E5FF")     # A2 has 1000, 2000, 3000
    cut["threshold"] = 500.0
    board._redraw()
    low = _count_ink(board.panel_image("A2"), "#00E5FF")
    assert low > high > 0, (low, high)


def test_the_overlay_reads_the_quantity_the_gate_names(_app):
    """``fl_raw`` is twice ``fl`` in the fixture, so a board that gated the wrong column cannot pass."""
    board = _panel(_app, gate=lambda: {"threshold": 1500.0, "quantity": "fl"})
    board._show_gate.setChecked(True)
    corrected = _count_ink(board.panel_image("A2"), "#00E5FF")
    raw = _panel(_app, gate=lambda: {"threshold": 1500.0, "quantity": "fl_raw"})
    raw._show_gate.setChecked(True)
    assert _count_ink(raw.panel_image("A2"), "#00E5FF") > corrected


def test_a_record_the_gate_cannot_be_drawn_over_says_why(_app):
    """The model refuses a record with no readings column, and the refusal reaches the panel rather
    than the panel drawing nothing and looking like a well with no cells."""
    broken = _rec("A1")
    broken.pop("fl")
    board = _panel(_app, {"A1": broken},
                   gate=lambda: {"threshold": 1.0, "quantity": "fl"})
    board._show_gate.setChecked(True)
    caption = _caption(board, "A1")
    assert "carries no fl column" in caption, caption


def test_an_omitted_cell_is_not_drawn(_app):
    """Excluding a cell drops it from every statistic in this application, so it must not appear as a
    ring on a figure of the gate's own result."""
    every = _rec("A1", values=(10.0, 20.0, 30.0))
    minus = _rec("A1", values=(10.0, 20.0, 30.0), excluded=[0, 0, 1])
    board = _panel(_app, {"A1": every}, gate=lambda: {"threshold": 5.0, "quantity": "fl"})
    board._show_gate.setChecked(True)
    all_rings = _count_ink(board.panel_image("A1"), "#00E5FF")
    fewer = _panel(_app, {"A1": minus}, gate=lambda: {"threshold": 5.0, "quantity": "fl"})
    fewer._show_gate.setChecked(True)
    assert _count_ink(fewer.panel_image("A1"), "#00E5FF") < all_rings


def _quadrant_ink(image, ink, *, bottom_right=True):
    """Ring pixels in one corner of a panel, so a mark drawn at the wrong SCALE is visible as a mark
    in the wrong PLACE."""
    a = _bits(image).astype(int)
    h, w = a.shape[:2]
    part = a[h // 2:, w // 2:] if bottom_right else a[:h // 2, :w // 2]
    b, g, r = part[..., 0], part[..., 1], part[..., 2]
    want = (int(ink[1:3], 16), int(ink[3:5], 16), int(ink[5:7], 16))
    return int(((np.abs(r - want[0]) < 40) & (np.abs(g - want[1]) < 40)
                & (np.abs(b - want[2]) < 40)).sum())


def test_the_marks_land_where_the_cells_are(_app):
    """A mark is a claim about a POSITION, so counting rings is not enough.

    The record's cells run from the top left of the full frame to the bottom right of it, and the
    panel draws a decimated thumbnail scaled again to fit its box. Leave either step out and every
    mark piles up towards the top left corner, which reads as a segmentation failure rather than as
    a units bug.
    """
    board = _panel(_app, gate=lambda: {"threshold": 5.0, "quantity": "fl"})
    board._show_gate.setChecked(True)
    image = board.panel_image("A1")
    assert _quadrant_ink(image, "#00E5FF", bottom_right=True) > 0, \
        "the last cell's mark never reached the bottom right of the panel"
    assert _quadrant_ink(image, "#00E5FF", bottom_right=False) > 0


def test_a_cell_whose_size_was_never_recorded_is_still_marked(_app):
    """The model reports a NaN radius rather than inventing an area. A mark of unknown size is still
    a mark: dropping it would take a real cell off a figure of the gate's own result."""
    sizeless = _rec("A1")
    sizeless.pop("area_px")
    board = _panel(_app, {"A1": sizeless}, gate=lambda: {"threshold": 5.0, "quantity": "fl"})
    board._show_gate.setChecked(True)
    assert _count_ink(board.panel_image("A1"), "#00E5FF") > 0


def test_the_marks_keep_their_colour_over_a_grayscale_panel(_app):
    """The overlay's whole content is WHICH colour a cell got.

    A grayscale panel is a Format_Grayscale8 image, and QPainter maps a pen through the image's own
    format, so a cyan ring drawn on one comes out grey and a positive cell becomes indistinguishable
    from a negative one. Grayscale is one click away in this panel and is also where a bright field
    fallback lands, so this is not a corner.
    """
    board = _panel(_app, gate=lambda: {"threshold": 5.0, "quantity": "fl"})
    board._show_gate.setChecked(True)
    board._cmap.setCurrentIndex(board._cmap.findText("Grayscale"))
    assert board.fluorescence_colormap() is None
    assert _count_ink(board.panel_image("A1"), "#00E5FF") > 0, \
        "the gate marks lost their colour on a grayscale panel"


def test_the_overlay_legend_names_every_colour_it_draws(_app):
    board = _panel(_app, gate=lambda: {"threshold": 500.0, "quantity": "fl"})
    said = board._gate_note.text()
    for word in ("cyan", "grey", "white", "small dot"):
        assert word in said, said


# --- reading the records --------------------------------------------------------------------------------------

def test_the_records_are_read_through_the_app_s_one_background_primitive(_app, monkeypatch):
    """Not a hand rolled thread, and named by group so a fast run of ticks cannot queue up reads
    nobody is waiting for."""
    from raman.core import qt_worker
    seen = []
    real = qt_worker.run_task

    def _spy(fn, **kw):
        seen.append(kw.get("group"))
        return real(fn, **kw)

    monkeypatch.setattr(qt_worker, "run_task", _spy)
    _panel(_app)
    assert "figure-board-read" in seen


def test_a_record_is_read_once_and_not_again(_app):
    board = _panel(_app)
    asked = len(board._reader.asked)
    board._redraw()
    board.reload()
    assert len(board._reader.asked) == asked, board._reader.asked


def test_a_superseded_read_does_not_paint_over_a_newer_board(_app):
    board = _panel(_app)
    stale = board._generation - 1
    board._on_records(stale, [("A1", _rec("A1", floor=99999.0))], ["A1"])
    assert board.display_range().high < 5000.0, "a superseded read repainted the board"


def test_a_well_read_again_is_redrawn_from_the_record_it_now_has(_app):
    """A record can be replaced, by a repair or by a re-save, and the picture has to follow it.

    The plane a panel draws is cached per well and the cache is skipped when it already holds one, so
    a board that only updated ``_records`` would go on drawing pixels from a record it no longer has.
    """
    board = _panel(_app, {"A1": _rec("A1", floor=0.0)})
    before = board.display_range().high
    board._on_records(board._generation, [("A1", _rec("A1", floor=5000.0))], ["A1"])
    assert board.display_range().high > before + 1000.0, (before, board.display_range().high)


def test_a_read_that_fails_names_the_wells_rather_than_drawing_nothing(_app):
    board = _panel(_app, tick=False)
    board._chosen = {"A1"}
    board._on_records(board._generation, None, ["A1"], error=OSError("no"))
    assert _shown(board._notice)
    assert "A1" in board._notice.text()


def test_a_read_that_lands_after_the_panel_is_gone_does_not_raise(_app):
    """A mode switch rebuilds this tab, and writing into a deleted widget takes the app down.

    The label the handler probes is destroyed for real, not stubbed, so the RuntimeError the guard
    exists for is the one Qt actually raises.
    """
    from qtpy.QtCore import QCoreApplication, QEvent
    board = _panel(_app)
    token = board._generation
    board._status.setParent(None)
    board._status.deleteLater()
    # ``processEvents`` does NOT collect a deferred delete here (measured on both bindings), so the
    # widget would still be alive and the test would prove nothing about a torn down panel.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    with pytest.raises(RuntimeError):
        board._status.text()                    # the C++ half really is gone
    board._on_records(token, [("A1", _rec("A1"))], ["A1"])


def test_a_board_with_no_ticked_well_says_what_to_do(_app):
    board = _panel(_app, tick=False)
    assert _shown(board._notice)
    assert "Tick the wells" in board._notice.text()


# --- the export --------------------------------------------------------------------------------------------------

def _full(well_id, *, size=(400, 440), values=(10.0, 20.0, 30.0), um_per_px=0.5):
    """One well at full resolution, as a loader hands it over.

    ``.copy()`` and not a reshaped view: a view of a flat buffer keeps the buffer alive behind it, and
    a residency claim measured on one is measuring the wrong object.
    """
    rng = np.random.default_rng(abs(hash(well_id)) % 977)
    h, w = size
    fl = np.ascontiguousarray((rng.random((1, h, w)) * 900.0).astype(np.float32)).copy()
    bf = np.ascontiguousarray((rng.random((h, w)) * 50.0).astype(np.float32)).copy()
    n = len(values)
    obs = {"well_id": well_id, "cell_id": np.arange(1, n + 1),
           "x": np.linspace(30.0, w - 30.0, n), "y": np.linspace(30.0, h - 30.0, n),
           "area_px": np.full(n, 900.0), "fl": np.asarray(values, dtype=float),
           "fl_raw": np.asarray(values, dtype=float) * 2.0,
           "excluded": np.zeros(n, dtype=np.int8), "capture_id": "", "flatfield_scope": ""}
    return fb.FullPanel(well_id=well_id, fluorescence=fl, bright_field=bf, um_per_px=um_per_px,
                        obs=obs)


class _Loader:
    def __init__(self, fail=()):
        self.asked = []
        self.fail = set(fail)

    def __call__(self, panel):
        self.asked.append(panel.well_id)
        if panel.well_id in self.fail:
            raise OSError(f"{panel.well_id} cannot be read")
        return _full(panel.well_id)


def _export(_app, tmp_path, *, gate=None, dpi=100, inches=1.5, loader=None, records=None):
    loader = _Loader() if loader is None else loader
    out = str(tmp_path / "figure.png")
    board = _panel(_app, records, gate=gate, loader=loader, save_to=out)
    board._dpi.setValue(dpi)
    board._panel_w.setValue(inches)
    board._panel_h.setValue(inches)
    if gate is not None:
        board._show_gate.setChecked(True)
    board._on_export()
    return board, loader, out


def test_the_plan_turns_inches_and_a_resolution_into_pixels(_app):
    board = _panel(_app, loader=_Loader())
    board._rows.setValue(1)
    board._cols.setValue(3)
    board._dpi.setValue(200)
    board._panel_w.setValue(2.0)
    board._panel_h.setValue(1.5)
    plan = board.export_plan()
    assert plan.panel_px == (300, 400)
    assert plan.figure_px == (300, 1200)


def test_the_export_runs_through_run_task(_app, tmp_path, monkeypatch):
    from raman.core import qt_worker
    seen = []
    real = qt_worker.run_task

    def _spy(fn, **kw):
        seen.append(kw.get("group"))
        return real(fn, **kw)

    monkeypatch.setattr(qt_worker, "run_task", _spy)
    _export(_app, tmp_path)
    assert "figure-board-export" in seen


def test_the_export_re_reads_full_resolution_rather_than_enlarging_the_thumbnail(_app, tmp_path):
    """The decisive check is not that a loader exists but that its pixels are the ones on the figure.

    The board's own thumbnail for this well is a FLAT field, and the full resolution panel is not, so
    a figure drawn from the thumbnail would come out uniform.
    """
    flat = _rec("A1")
    flat["fl_image"] = np.zeros((1,) + _THUMB_HW, dtype=np.float32)
    board, loader, out = _export(_app, tmp_path, records={"A1": flat})
    assert loader.asked == ["A1"]
    written = QImage(out)
    assert not written.isNull()
    panel = _bits(written)[:, :, :3]
    assert panel.std() > 5.0, "the figure is flat, so it was drawn from the thumbnail"


def test_the_export_writes_the_figure_at_the_resolution_it_was_asked_for(_app, tmp_path):
    board, _loader, out = _export(_app, tmp_path, dpi=150, inches=1.0)
    written = QImage(out)
    assert (written.height(), written.width()) == board.export_plan().figure_px
    assert abs(written.dotsPerMeterX() - round(150 / 0.0254)) <= 1


def test_the_per_cell_table_is_written_beside_the_figure(_app, tmp_path):
    _board, _loader, out = _export(_app, tmp_path,
                                   gate=lambda: {"threshold": 1500.0, "quantity": "fl"})
    beside = out.replace(".png", "_cells.csv")
    assert os.path.exists(beside)
    with open(beside, encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    header = next(r for r in rows if r and r[0] == "Well")
    assert header == list(fb.PER_CELL_COLUMNS)
    body = rows[rows.index(header) + 1:]
    assert {r[0] for r in body} == {"A1", "A2", "A3"}
    assert all(r[header.index("Comparability Note")] for r in body), \
        "the comparability caveat must be on every row, not once at the top"


def test_with_no_threshold_no_table_is_written_and_the_reason_is_said(_app, tmp_path):
    board, _loader, out = _export(_app, tmp_path, gate=None)
    assert not os.path.exists(out.replace(".png", "_cells.csv"))
    assert _EXPORT_NO_GATE_CSV in board._export_note.text(), board._export_note.text()


def test_the_table_is_written_in_the_shipped_default_state(_app, tmp_path):
    """The DEFAULT export, with the Show Gate Overlay tick box exactly as it ships.

    ``_export`` above ticks the overlay on whenever it is given a gate, so every other table test in
    this file runs in a state the operator has to reach by hand. This one does not touch the tick
    box. Whether rings are painted on the picture is a choice about the picture; whether the gate
    calls are written down is a choice about the record, and tying the second to the first meant the
    artifact that outlives the figure was missing from every default export.
    """
    loader = _Loader()
    out = str(tmp_path / "figure.png")
    board = _panel(_app, gate=lambda: {"threshold": 1500.0, "quantity": "fl"}, loader=loader,
                   save_to=out)
    assert not board._show_gate.isChecked(), "this test is about the state the board ships in"
    assert board._gate_values() == (1500.0, "fl"), "the threshold this test needs is not set"
    board._on_export()
    beside = out.replace(".png", "_cells.csv")
    assert os.path.exists(beside), "no per cell table in the default export"
    assert _EXPORT_NO_GATE_CSV not in board._export_note.text(), board._export_note.text()
    with open(beside, encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    header = next(r for r in rows if r and r[0] == "Well")
    body = rows[rows.index(header) + 1:]
    assert {r[0] for r in body} == {"A1", "A2", "A3"}
    assert {r[header.index("Threshold")] for r in body} == {"1500.0"}


def test_the_note_says_whether_a_table_is_coming_before_the_export_runs(_app, tmp_path):
    """The table is half of what the button produces and it follows no control in that box, so the
    line that says what the export will make has to name it either way."""
    with_gate = _panel(_app, gate=lambda: {"threshold": 1500.0, "quantity": "fl"},
                       loader=_Loader(), save_to=str(tmp_path / "a.png"))
    assert "per cell table is written beside it" in with_gate._export_note.text(), \
        with_gate._export_note.text()
    without = _panel(_app, gate=None, loader=_Loader(), save_to=str(tmp_path / "b.png"))
    assert _EXPORT_NO_GATE_CSV in without._export_note.text(), without._export_note.text()


def test_the_table_does_not_drag_the_overlay_onto_the_picture_with_it(_app, tmp_path):
    """The other half of the same rule. Untying the table from the tick box must not tie the picture
    to the threshold: with the overlay off, no panel may carry a ring."""
    out = str(tmp_path / "figure.png")
    board = _panel(_app, gate=lambda: {"threshold": 1500.0, "quantity": "fl"},
                   loader=_Loader(), save_to=out)
    assert not board._show_gate.isChecked()
    seen = []
    fb.stream_export(board.export_plan(), _Loader(), lambda r: seen.append(r.overlay))
    assert len(seen) == 3 and all(o is None for o in seen), seen
    board._show_gate.setChecked(True)
    drawn = []
    fb.stream_export(board.export_plan(), _Loader(), lambda r: drawn.append(r.overlay))
    assert all(o is not None for o in drawn), "the overlay never reaches the export at all"


# --- the export and the brightness the operator approved ------------------------------------------------------

def _override(board, well_id, low, high):
    board._override_well.setCurrentIndex(board._override_well.findText(well_id))
    board._override_low.setValue(low)
    board._override_high.setValue(high)
    board._on_apply_override()


def test_the_export_plan_carries_the_brightness_each_panel_is_drawn_at(_app, tmp_path):
    """One ``display`` on the plan can only describe a board where every panel shares one. The plan
    has to carry the deviating panel too, or the screen and the file disagree about the contrast a
    scientific image was read under and nothing records which one the reader is looking at."""
    board = _panel(_app, loader=_Loader(), save_to=str(tmp_path / "figure.png"))
    _override(board, "A2", 100.0, 120.0)
    plan = board.export_plan()
    assert (plan.display_for("A2").low, plan.display_for("A2").high) == (100.0, 120.0)
    assert plan.display_for("A2").shared is False
    for well in ("A1", "A3"):
        assert plan.display_for(well).low == board.display_range().low
        assert plan.display_for(well).high == board.display_range().high


def test_the_exported_figure_is_drawn_at_the_brightness_the_board_shows(_app, tmp_path):
    """In the FILE's pixels, not on the plan. A2 is put on a range that ends below every pixel it
    has, so its cell of the figure must come out at the colour map's top colour while A1's, on the
    shared range, must not."""
    out = str(tmp_path / "figure.png")
    board = _panel(_app, loader=_Loader(), save_to=out)
    board._rows.setValue(1)
    board._cols.setValue(3)
    board._dpi.setValue(100)
    board._panel_w.setValue(1.5)
    board._panel_h.setValue(1.5)
    _override(board, "A2", 0.0, 1.0)
    order = [p.well_id for p in board.export_plan().layout.panels]
    board._on_export()
    written = QImage(out)
    assert not written.isNull()
    cell = board.export_plan().panel_px[1]
    top = _top_colour(board)
    got = {}
    for i, well in enumerate(order):
        middle = written.copy(int(i * cell + cell // 2 - 30), int(cell // 2 - 30), 60, 60)
        got[well] = _fraction_of_colour(middle, top)
    assert got["A2"] > 0.95, got
    assert got["A1"] < 0.1 and got["A3"] < 0.1, got


def test_the_export_says_which_panels_were_not_on_the_shared_brightness(_app, tmp_path):
    """The deviation notice lives on screen only. Nothing in the file records that one panel was
    contrasted differently, so the operator is told at the moment they write it."""
    board, _loader, out = _export(_app, tmp_path)
    _override(board, "A3", 100.0, 120.0)
    board._on_export()
    said = board._export_note.text()
    assert "A3" in said and "100.0 to 120.0" in said, said
    assert "own brightness" in said, said


def test_a_well_that_cannot_be_read_is_named_and_the_others_are_still_drawn(_app, tmp_path):
    board, loader, out = _export(_app, tmp_path, loader=_Loader(fail={"A2"}))
    assert sorted(loader.asked) == ["A1", "A2", "A3"]
    assert os.path.exists(out)
    said = board._export_note.text()
    assert "Wrote 2 panels" in said and "A2" in said, said


def test_a_figure_too_big_is_refused_before_anything_is_read(_app, tmp_path):
    loader = _Loader()
    board = _panel(_app, gate=None, loader=loader, save_to=str(tmp_path / "figure.png"))
    board._dpi.setValue(1200)
    board._panel_w.setValue(20.0)
    board._panel_h.setValue(20.0)
    assert not board._export_btn.isEnabled()
    assert f"{_MAX_FIGURE_PX:,}" in board._export_note.text()
    board._on_export()
    assert loader.asked == [], "a refused figure still read the wells"


def test_export_progress_reaches_the_operator_while_it_runs(_app, tmp_path):
    """Every panel, not just the last one. The counter is the only thing on screen during a run that
    takes minutes, and a counter that only appears at the end is a frozen window with a receipt."""
    loader = _Loader()
    out = str(tmp_path / "figure.png")
    board = _panel(_app, loader=loader, save_to=out)
    board._dpi.setValue(100)
    board._panel_w.setValue(1.5)
    board._panel_h.setValue(1.5)
    seen = []
    original = board._export_note.setText
    board._export_note.setText = lambda text: (seen.append(text), original(text))[-1]
    board._on_export()
    assert "Exported 1 of 3 panels." in seen, seen
    assert "Exported 3 of 3 panels." in seen, seen
    assert "Wrote 3 panels" in seen[-1], seen[-1]


def test_the_export_counts_the_panels_as_it_goes(_app, tmp_path):
    board = _panel(_app, loader=_Loader(), save_to=str(tmp_path / "figure.png"))
    board._on_export_progress(board._export_generation, (2, 3))
    assert board._export_note.text() == "Exported 2 of 3 panels."


def test_a_superseded_export_result_does_not_overwrite_a_newer_one(_app, tmp_path):
    board = _panel(_app, loader=_Loader(), save_to=str(tmp_path / "figure.png"))
    board._export_note.setText("current")
    board._on_exported(board._export_generation - 1, {"report": None, "image": "x", "saved": True})
    assert board._export_note.text() == "current"
    board._on_export_progress(board._export_generation - 1, (1, 2))
    assert board._export_note.text() == "current"


def test_the_export_really_paints_on_a_worker_thread(_app, tmp_path):
    """Not in synchronous mode. On a real background thread, which is the whole point.

    Qt allows painting on a QImage outside the GUI thread and does NOT allow it on a QPixmap, so an
    export that reached for one would abort here and nowhere else. The rest of this file runs
    inline, where a QPixmap would work perfectly well and prove nothing.
    """
    from raman.core.qt_wait import wait_for
    from raman.core.qt_worker import set_synchronous
    loader = _Loader()
    out = str(tmp_path / "threaded.png")
    board = _panel(_app, loader=loader, save_to=out)
    board._dpi.setValue(100)
    board._panel_w.setValue(1.5)
    board._panel_h.setValue(1.5)
    previous = set_synchronous(False)
    try:
        board._on_export()
        assert wait_for(lambda: "Wrote" in board._export_note.text()), board._export_note.text()
    finally:
        set_synchronous(previous)
    assert os.path.exists(out)
    assert not QImage(out).isNull(), "the worker thread produced no readable image"


def test_the_export_names_the_panels_that_got_a_bar_and_the_ones_that_did_not(_app, tmp_path):
    """The figure is the thing that leaves the building, so what it carries has to be stated.

    A2's bundle records no pixel size and the other two do, which is the shape of the real plate: a
    figure where two panels have a bar and one does not, and nothing on screen saying which.
    """
    class _Mixed(_Loader):
        def __call__(self, panel):
            self.asked.append(panel.well_id)
            return _full(panel.well_id,
                         um_per_px=(None if panel.well_id == "A2" else 0.5))

    loader = _Mixed()
    out = str(tmp_path / "figure.png")
    board = _panel(_app, loader=loader, save_to=out)
    board._dpi.setValue(100)
    board._panel_w.setValue(1.5)
    board._panel_h.setValue(1.5)
    board._bar_um.setValue(50.0)
    board._on_export()
    said = board._export_note.text()
    assert "No scale bar on A2" in said, said
    assert "2 panels carry a scale bar" in said, said


def test_with_no_bar_asked_for_the_export_says_nothing_about_bars(_app, tmp_path):
    loader = _Loader()
    out = str(tmp_path / "figure.png")
    board = _panel(_app, loader=loader, save_to=out)
    board._dpi.setValue(100)
    board._panel_w.setValue(1.5)
    board._panel_h.setValue(1.5)
    board._show_bar.setChecked(False)
    board._on_export()
    assert "scale bar" not in board._export_note.text(), board._export_note.text()


def test_a_board_with_no_full_resolution_reader_refuses_export_with_a_reason(_app):
    board = _panel(_app, loader=None)
    assert not board._export_btn.isEnabled()
    assert board._export_note.text() == _EXPORT_NO_LOADER


def test_each_panel_lands_in_its_own_cell_of_the_figure(_app, tmp_path):
    """Three panels, three cells. A painter that drew every panel at the origin would leave two
    cells white, and the figure would look like an export that failed halfway."""
    loader = _Loader()
    out = str(tmp_path / "figure.png")
    board = _panel(_app, loader=loader, save_to=out)
    board._rows.setValue(1)
    board._cols.setValue(3)
    board._dpi.setValue(100)
    board._panel_w.setValue(1.5)
    board._panel_h.setValue(1.5)
    board._on_export()
    figure = _bits(QImage(out))[..., :3]
    cells = [figure[:, i * 150:(i + 1) * 150] for i in range(3)]
    for i, cell in enumerate(cells):
        assert cell.mean() < 240, f"cell {i} of the figure is blank"


def _cyan_centroid(image):
    a = _bits(image).astype(int)
    b, g, r = a[..., 0], a[..., 1], a[..., 2]
    keep = (r < 40) & (np.abs(g - 229) < 40) & (np.abs(b - 255) < 40)
    ys, xs = np.nonzero(keep)
    assert ys.size, "no mark was drawn at all"
    return float(xs.mean()), float(ys.mean())


def test_the_exported_marks_are_moved_onto_the_reduced_panel(_app):
    """A mark is a claim about a position, and the export moves the picture TWICE before it is drawn.

    The frame is reduced by an integer stride and then fitted into its cell, and the two axes do not
    share a factor. One cell, near the right hand edge, so getting either wrong moves the mark by
    several times the tolerance here. Counting rings could not see it: a mark pushed off one edge
    still leaves cyan somewhere on the panel.
    """
    from raman.app.well_compare_dialog import _lut
    plan = fb.plan_export(fb.layout_board(["A1"], rows=1, cols=1), dpi=100, panel_width_in=1.0,
                          panel_height_in=1.0, threshold=5.0, quantity="fl")
    source = _full("A1", size=(400, 440), values=(30.0,))
    source.obs["x"] = np.asarray([400.0])
    source.obs["y"] = np.asarray([360.0])
    held = []
    fb.stream_export(plan, lambda _p: source, held.append)
    image = panel_module._export_panel_image(plan, held[0], "", _lut("inferno"))
    # 400 by 440 strided by 4 is 100 by 110, fitted into a 100 by 100 cell is 100 by 90.
    assert (image.width(), image.height()) == (100, 90)
    want = (400.0 * (100 / 400) * (100 / 110), 360.0 * (110 / 440) * (90 / 100))
    got = _cyan_centroid(image)
    assert abs(got[0] - want[0]) <= 3 and abs(got[1] - want[1]) <= 3, (got, want)


def test_the_exported_figure_carries_the_gate_the_board_shows(_app, tmp_path):
    board, _loader, out = _export(_app, tmp_path,
                                  gate=lambda: {"threshold": 15.0, "quantity": "fl"})
    figure = QImage(out)
    assert _count_ink(figure, "#00E5FF") > 0, "the gate overlay never reached the figure"
    # And in the right PLACE: the last cell sits at the bottom right of its panel, and it only lands
    # there if the reduction and the last fit were both carried onto the marks.
    panel = figure.copy(0, 0, 150, 150)
    assert _quadrant_ink(panel, "#00E5FF", bottom_right=True) > 0, \
        "the marks were not moved onto the reduced panel"


def test_turning_the_overlay_off_keeps_it_out_of_the_figure(_app, tmp_path):
    loader = _Loader()
    out = str(tmp_path / "figure.png")
    board = _panel(_app, gate=lambda: {"threshold": 15.0, "quantity": "fl"}, loader=loader,
                   save_to=out)
    board._dpi.setValue(100)
    board._panel_w.setValue(1.5)
    board._panel_h.setValue(1.5)
    board._show_gate.setChecked(False)
    board._on_export()
    assert _count_ink(QImage(out), "#00E5FF") == 0


def test_the_summary_says_a_small_panel_was_enlarged_because_it_was(_app):
    """The sentence used to say the opposite of the picture: "drawn at their own resolution rather than
    enlarged", over an image ``_fit`` had just scaled up. The picture is measured first, so this test
    cannot pass on the wording alone. If ``_fit`` ever stops enlarging, the first assert says so, and the
    sentence has to change with it."""
    from raman.app.well_compare_dialog import _lut
    plan = fb.plan_export(fb.layout_board(["A1"], rows=1, cols=1), dpi=100, panel_width_in=3.0,
                          panel_height_in=3.0)
    held = []
    report = fb.stream_export(plan, lambda _p: _full("A1", size=(100, 100)), held.append)
    image = panel_module._export_panel_image(plan, held[0], "", _lut("inferno"))
    assert (image.width(), image.height()) == (300, 300), "a 100 px well was not enlarged to its panel"
    assert report.enlarged == ["A1"]
    summary = FigureBoardPanel._export_summary({"report": report, "image": "figure.png", "saved": True})
    assert "rather than enlarged" not in summary, summary
    assert "Smaller than the panel size asked for: A1." in summary, summary
    assert "enlarged to fill" in summary, summary


# --- the stain under its rings, on screen -------------------------------------------------------------

_CELL_XY = (300.0, 250.0)                # where the bright field has the cell, in the full frame
_ALIGN = (100, -50)                      # dx and dy differ in size AND sign


def _well_with_a_nucleus_away_from_its_cell(*, recorded=True):
    """One cell, and a thumbnail whose one nucleus sits where the FILE has it, ``_ALIGN`` from the cell.
    The thumbnail is decimated from the file's pixels, unshifted, as every saved record's is. No scale
    and no gate, so the picture holds the label and the stain and nothing else bright."""
    rec = _rec("A1", values=(30.0,), um_per_px=None)
    rec["x"], rec["y"] = np.asarray([_CELL_XY[0]]), np.asarray([_CELL_XY[1]])
    scale_y, scale_x = _THUMB_HW[0] / _FULL_HW[0], _THUMB_HW[1] / _FULL_HW[1]
    row = int(round((_CELL_XY[1] - _ALIGN[1]) * scale_y))
    col = int(round((_CELL_XY[0] - _ALIGN[0]) * scale_x))
    image = (np.random.default_rng(5).random((1, *_THUMB_HW)) * 5.0).astype(np.float32)
    # Nine across, so its pixels reach the board's upper percentile and the background stays dark. A
    # smaller nucleus leaves the range on the noise, and then half the picture is as bright as it is.
    image[0, row - 4:row + 5, col - 4:col + 5] = 900.0
    rec["fl_image"] = image
    rec["fl_offsets"] = {"0": list(_ALIGN)}
    if recorded:
        rec["fl_image_cids"] = np.array(["0"])
        rec["fl_flat_cid"] = np.array("0")
    return rec


def _bright_centroid(image):
    """Where the brightest place is, in the picture's pixels, below the label's corner."""
    a = _bits(image)[..., :3].astype(float).sum(axis=2)
    a[: image.height() // 5, :] = 0.0
    ys, xs = np.nonzero(a >= 0.8 * a.max())
    return float(xs.mean()), float(ys.mean())


@pytest.mark.parametrize("recorded", [True, False], ids=["colour_recorded", "schema_3_record"])
def test_the_board_draws_the_stain_under_its_rings(_app, recorded):
    """The picture the operator approves on screen has to be the one the export writes. A thumbnail is
    stored unshifted, so the board moves it by the colour's offset at thumbnail scale, or the rings miss
    the nuclei here while they hit them in the file."""
    board = _panel(_app, {"A1": _well_with_a_nucleus_away_from_its_cell(recorded=recorded)})
    image = board.panel_image("A1")
    got = _bright_centroid(image)
    want = (_CELL_XY[0] * image.width() / _FULL_HW[1], _CELL_XY[1] * image.height() / _FULL_HW[0])
    assert abs(got[0] - want[0]) <= 5 and abs(got[1] - want[1]) <= 5, (got, want)


def test_a_record_with_no_offset_is_drawn_where_it_is(_app):
    """The control. A record read by anything but the experiment tab has no offsets to apply."""
    rec = _well_with_a_nucleus_away_from_its_cell()
    del rec["fl_offsets"]
    image = _panel(_app, {"A1": rec}).panel_image("A1")
    got = _bright_centroid(image)
    want = ((_CELL_XY[0] - _ALIGN[0]) * image.width() / _FULL_HW[1],
            (_CELL_XY[1] - _ALIGN[1]) * image.height() / _FULL_HW[0])
    assert abs(got[0] - want[0]) <= 5 and abs(got[1] - want[1]) <= 5, (got, want)


def test_the_experiment_tab_hands_the_board_each_wells_offsets(_app, tmp_path):
    """Wired, not merely written. A saved record does not hold the offset, so the tab reads it out of
    the well's bundle, and a bundle that is not there is a board with nothing to move, not a failure."""
    import json
    import zipfile
    panel = _experiment_panel(tmp_path)
    panel._board_wells()
    ((_wid, before),) = panel._board_records(["A1"])
    assert before["fl_offsets"] == {}
    with zipfile.ZipFile(tmp_path / "A1.zip", "w") as zf:
        zf.writestr("manifest.json", json.dumps({
            "schema_version": 4,
            "fluorescence_channels": [{"cid": "0", "slot": "blue", "stored_as": None, "rot": 0,
                                       "offset": [68, 31], "collapse": "plane"}]}))
    panel._board_wells()
    ((_wid, record),) = panel._board_records(["A1"])
    assert record["fl_offsets"] == {"0": [68, 31]}


# --- one way to draw a well ------------------------------------------------------------------------------------------

def test_the_board_shades_a_well_exactly_as_compare_wells_does(_app):
    """Not "similarly". The same bytes.

    Compare Wells hands back a QPixmap, which may only be touched on the GUI thread, and a full
    resolution export paints for minutes on a worker thread, so this module needs a QImage twin of
    that function. A twin is a second way to draw a well unless something holds the two together, and
    a comment cannot. Both maps are checked, because the colour path and the grayscale path are
    different branches.
    """
    from raman.app.well_compare_dialog import _lut, _pixmap
    rng = np.random.default_rng(7)
    plane = (rng.random((37, 51)) * 900.0).astype(np.float32)
    for name in ("inferno", None):
        lut = _lut(name)
        # At the thumbnail's own width nothing is resized, so what is left is the SHADING alone, and
        # that has to be identical to the byte.
        mine = panel_module._qimage(plane, levels=(10.0, 800.0), lut=lut)
        theirs = _pixmap(plane, max_edge=51, levels=(10.0, 800.0), lut=lut).toImage()
        assert mine.size() == theirs.size()
        assert np.array_equal(_bits(mine), _bits(theirs)), f"the two differ in the {name} map"

        # Scaled, the two agree to within one level and not always to the byte. MEASURED, not
        # assumed: under PyQt5 they are identical, and under PySide6 about 8% of the pixels differ by
        # exactly 1, because one path smooth scales a QPixmap and the other a QImage. That is a
        # rounding difference in Qt's resampler, not a second display transform, and pinning it at 1
        # is what would catch the day it becomes one.
        big_mine = panel_module._fit(mine, 320, 320)
        big_theirs = _pixmap(plane, max_edge=320, levels=(10.0, 800.0), lut=lut).toImage()
        assert big_mine.size() == big_theirs.size()
        drift = np.abs(_bits(big_mine).astype(int) - _bits(big_theirs).astype(int))
        assert drift.max() <= 1, f"the {name} map drifts by {drift.max()} once scaled"


def test_the_board_defaults_to_the_map_compare_wells_defaults_to(_app):
    from raman.app.well_compare_dialog import _FL_COLORMAPS
    board = _panel(_app)
    assert board.fluorescence_colormap() == _FL_COLORMAPS[0][1]


def test_switching_the_map_changes_the_pixels_and_no_number(_app):
    board = _panel(_app)
    before = _bits(board.panel_image("A2"))
    rng_before = board.display_range()
    board._cmap.setCurrentIndex(board._cmap.findText("Grayscale"))
    after = _bits(board.panel_image("A2"))
    assert not np.array_equal(before, after)
    assert (board.display_range().low, board.display_range().high) == (rng_before.low,
                                                                       rng_before.high)


def test_a_damaged_thumbnail_gets_compare_wells_own_sentence(_app):
    """One reader, one verdict. A picture this app calls damaged in one window must not render
    without comment in another."""
    from raman.app.well_compare_dialog import _REPAIR_TEXT
    broken = _rec("A1")
    broken["fl_image"] = np.full((1,) + _THUMB_HW, np.nan, dtype=np.float32)
    board = _panel(_app, {"A1": broken})
    assert board.panel_notes("A1") == _REPAIR_TEXT


# --- the explanations keep room for themselves ----------------------------------------------------------------------

def test_a_long_explanation_keeps_enough_height_for_itself(_app):
    """A wrapped label that is given one line's height paints the rest over its neighbour.

    MEASURED on the first build of this panel, at 360 px wide with text needing 95 px: the layout
    allocated 38 px and the gate legend was painted straight across the Brightness box below it.
    Pinning the width did not fix it and neither did the size policy's heightForWidth flag, so the
    height is pinned explicitly on every text change and this is the guard on that.
    """
    board = _panel(_app, gate=lambda: {"threshold": 5.0, "quantity": "fl"})
    for name in ("_gate_note", "_shared_lbl", "_export_note"):
        label = getattr(board, name)
        if not label.text():
            continue
        wanted = label.heightForWidth(label.width())
        assert label.minimumHeight() >= wanted, (name, label.minimumHeight(), wanted)
    legend = board._gate_note
    one_line = legend.fontMetrics().height()
    assert legend.minimumHeight() > 2 * one_line, "the legend has room for one line of a paragraph"


def test_an_explanation_that_shrinks_gives_its_height_back(_app):
    """The pin is a MINIMUM, so it has to be recomputed downward too. A panel that only ever grew
    would keep a paragraph's worth of blank space under a one line sentence for the rest of the
    session."""
    board = _panel(_app, gate=lambda: {"threshold": 5.0, "quantity": "fl"})
    tall = board._gate_note.minimumHeight()
    board._gate_note.setText("Short.")
    assert board._gate_note.minimumHeight() < tall


# --- the board is emptied properly ------------------------------------------------------------------------------------

def test_a_redraw_leaves_no_old_panel_still_parented_to_the_board(_app):
    """``takeAt`` plus ``deleteLater`` without ``setParent(None)`` leaves a widget parented and still
    painting at its old geometry. That has cost this project three separate bugs."""
    board = _panel(_app)
    before = len(board._board_host.findChildren(QLabel))
    board._chosen = {"A1"}
    board._sync_list()
    board.reload()
    after = len(board._board_host.findChildren(QLabel))
    assert after < before, (before, after)


# --- the tab, inside the Experiment window ---------------------------------------------------------------------------

def _experiment_panel(tmp_path, *, folder=True):
    """The real Experiment tab, built headless on a fake container, as its own tests build it."""
    from raman.app import experiment_panel as ep
    from raman.session.experiment import WellHandle, new_experiment
    exp = new_experiment(name="Fake", experiment_id="testexp")
    view = tmp_path / "A1.npz"
    np.savez_compressed(str(view), **{k: v for k, v in _rec("A1").items()})
    exp.add_well(WellHandle("A1", bundle_path=str(tmp_path / "A1.zip"), view_path=str(view)))
    exp.set_active("A1")
    if folder:
        exp.folder = str(tmp_path)
    return ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                               cluster_palette=[(80, 80, 80, 255)] * 3)


def _tab_index(panel, title):
    tabs = panel._right_tabs
    return next((i for i in range(tabs.count()) if tabs.tabText(i) == title), -1)


def test_the_experiment_window_carries_a_figure_board_tab(_app, tmp_path):
    """Wired, not merely written. A panel nothing constructs is a panel nothing tests either."""
    panel = _experiment_panel(tmp_path)
    index = _tab_index(panel, "Figure Board")
    assert index >= 0, [panel._right_tabs.tabText(i) for i in range(panel._right_tabs.count())]
    assert panel._right_tabs.widget(index) is panel._figure_board
    assert isinstance(panel._figure_board, FigureBoardPanel)


def test_the_tab_offers_the_wells_that_have_a_record(_app, tmp_path):
    """A1 has a view record on disk and the other 23 plate positions do not, so exactly one well is
    on offer. Reading the record proves the whole path from the container to the picture."""
    panel = _experiment_panel(tmp_path)
    board = panel._figure_board
    board._set_every_well(True)
    assert board.board_wells() == ["A1"]
    assert board.panel_image("A1") is not None


def test_the_tab_reads_the_gate_from_the_window_and_keeps_none_of_its_own(_app, tmp_path):
    """One threshold across the window. Moving it in Gate and Counts has to move the board's dots."""
    panel = _experiment_panel(tmp_path)
    board = panel._figure_board
    board._set_every_well(True)
    assert board._gate_values() == (None, "fl"), "no gate is applied yet, so the board must say so"
    panel._gate_panel._threshold.setValue(150.0)
    assert board._gate_values() == (150.0, "fl")
    panel._gate_panel._quantity.setCurrentIndex(panel._gate_panel._quantity.findData("fl_raw"))
    assert board._gate_values()[1] == "fl_raw"


def test_the_tab_labels_panels_from_the_plate_s_own_parameters(_app, tmp_path):
    from raman.session.experiment import WellHandle  # noqa: F401  (documents where the value lives)
    panel = _experiment_panel(tmp_path)
    panel._get_experiment().set_field("A1", "treatment_agent", "Doxorubicin")
    board = panel._figure_board
    board._set_every_well(True)
    board._label_by.setCurrentIndex(board._label_by.findData("treatment_agent"))
    assert board.panel_label("A1") == "A1  Doxorubicin"


def test_an_experiment_with_a_folder_can_export_at_full_resolution(_app, tmp_path):
    """The control case for the refusal below. Run FIRST, so "the button is disabled" is a fact about
    the missing folder and not about a board that never offers an export at all."""
    panel = _experiment_panel(tmp_path)
    board = panel._figure_board
    board._set_every_well(True)
    assert board._export_btn.isEnabled()
    assert "at 300 dpi" in board._export_note.text(), board._export_note.text()


def test_an_experiment_with_no_folder_offers_no_full_resolution_export(_app, tmp_path):
    """An in-memory experiment has no bundles to re-read, and the board says that rather than
    offering a button that cannot do what it says."""
    panel = _experiment_panel(tmp_path, folder=False)
    board = panel._figure_board
    board._set_every_well(True)
    assert not board._export_btn.isEnabled()
    assert board._export_note.text() == _EXPORT_NO_LOADER


def test_showing_the_tab_picks_up_a_well_recorded_since_it_was_last_looked_at(_app, tmp_path):
    """A well is recorded by being opened and left, which happens while this tab is not in front."""
    from raman.session.experiment import WellHandle
    panel = _experiment_panel(tmp_path)
    board = panel._figure_board
    assert board._order == ["A1"]
    view = tmp_path / "A3.npz"
    np.savez_compressed(str(view), **{k: v for k, v in _rec("A3").items()})
    panel._get_experiment().add_well(WellHandle("A3", view_path=str(view)))
    panel._on_right_tab_changed(_tab_index(panel, "Figure Board"))
    assert board._order == ["A1", "A3"]


# --- the house writing style ---------------------------------------------------------------------------------------------

def _has_dash(text):
    """Em dash, en dash, or a hyphen joining two clauses. A hyphenated word is not a dash."""
    return "—" in text or "–" in text or " - " in text


def test_the_dash_checker_can_actually_fail():
    """Run FIRST. "No offenders" is unfalsifiable until the checker is shown to reject real
    sentences, and to accept an ordinary hyphenated word."""
    assert _has_dash("Tick the wells you want — then drag them into order")
    assert _has_dash("Exported 2 of 3 panels – the rest are still reading")
    assert _has_dash("Figure Board - one grid across the plate")
    assert not _has_dash("Well-known")
    assert not _has_dash("Tick the wells you want.")


def _authored_strings():
    """Every string literal this module writes that is not a docstring."""
    tree = ast.parse(pathlib.Path(panel_module.__file__).read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and body and isinstance(body[0], ast.Expr) \
                and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            docstrings.add(body[0].value)
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n not in docstrings]


def test_no_string_this_module_authors_uses_a_dash():
    literals = _authored_strings()
    # Anchored, so a scan reading the wrong file cannot pass by finding nothing.
    assert "Figure Board" in literals
    assert _NO_THRESHOLD in literals
    bad = [s for s in literals if _has_dash(s)]
    assert not bad, "strings using a dash instead of separate sentences:\n  " + \
                    "\n  ".join(map(repr, bad))


def test_no_rendered_label_or_tooltip_uses_a_dash(_app):
    """The rendered surface too, because a sentence can be assembled rather than written. Sentences
    that come out of the MODEL are excluded: they are that module's to style, and its own scan owns
    them."""
    board = _panel(_app, gate=lambda: {"threshold": 500.0, "quantity": "fl"})
    seen = []
    for kind in (QLabel, QAbstractButton, QGroupBox, QComboBox):
        for widget in board.findChildren(kind):
            for getter in ("text", "title", "toolTip", "placeholderText"):
                fn = getattr(widget, getter, None)
                if callable(fn):
                    seen.append(fn())
            for i in range(widget.count() if isinstance(widget, QComboBox) else 0):
                seen.append(widget.itemText(i))
    assert "Figure Board" in seen, "the walk is not reaching this panel's labels"
    assert "Export Figure And Table" in seen, "the walk is not reaching the buttons"
    assert "Grid" in seen, "the walk is not reaching the group box titles"
    bad = [s for s in seen if s and _has_dash(s)]
    assert not bad, f"rendered strings using a dash: {bad}"


def test_every_button_and_panel_title_is_title_case(_app):
    from test_ui_titlecase import _is_title_case
    board = _panel(_app)
    labels = [w.text() for w in board.findChildren(QAbstractButton) if w.text()]
    labels += [w.title() for w in board.findChildren(QGroupBox) if w.title()]
    assert "Export Figure And Table" in labels, "the walk is not reaching the buttons"
    bad = [s for s in labels if not _is_title_case(s)]
    assert not bad, f"not Title Case: {bad}"
