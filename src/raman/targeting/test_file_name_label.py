"""A long file name never widens the fixed-width left column.

The left column of Targeting Setup is a fixed-width scroll area with no horizontal scroll bar. A file name
with no spaces (``HDF7_2D_26_Fluorescence_Green.tif``) cannot word-wrap, so a plain QLabel demands its whole
width, and once the "Show" checkbox sat beside it the column grew past the panel and pushed every Remove
button off screen (measured on the real window with native metrics: 20 of 54 px of Remove visible). The file
labels now shorten a name that does not fit in the middle, keep the full name as their text and tooltip, and
still word-wrap a sentence (the orange "File not found — add it again").
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QGroupBox

from raman.targeting.file_name_label import FileNameLabel
from raman.targeting.test_layer_show_checkboxes import _bf, _mk, _res

_LONG = "HDF7_2D_26_Fluorescence_Green_stitched_fullres_export_v2.tif"
_SHORT = "G.tif"


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def test_a_long_name_asks_for_no_width_but_keeps_its_whole_name(_app):
    lbl = FileNameLabel(_LONG)
    lbl.setWordWrap(True)
    assert lbl.minimumSizeHint().width() == 0
    assert lbl.text() == _LONG and lbl.toolTip() == _LONG
    lbl.resize(80, 20)
    assert not lbl.grab().isNull()                      # paints (elided) without raising


def test_a_sentence_still_wraps_like_a_plain_label(_app):
    from qtpy.QtWidgets import QLabel
    text = "File not found — add it again"
    lbl, plain = FileNameLabel(text), QLabel(text)
    for w in (lbl, plain):
        w.setWordWrap(True)
    assert lbl.minimumSizeHint() == plain.minimumSizeHint()
    assert lbl.toolTip() == ""


def _group_width(panel, title):
    (grp,) = [g for g in panel.findChildren(QGroupBox) if g.title() == title]
    return grp.minimumSizeHint().width()


def _window_with_names(bf_name, fl_name):
    tw, *_ = _mk()
    panel = tw.open()
    bf = _bf()
    bf["path"] = f"/b/{bf_name}"
    tw._apply_bf_loaded(bf)
    assert tw._apply_fl_channel_loaded(_res("1"), "1", orig_name=fl_name) is True
    return tw, panel


def test_the_load_groups_are_no_wider_for_a_long_name_than_for_a_short_one(_app):
    _tw_s, short = _window_with_names(_SHORT, _SHORT)
    tw_l, long_ = _window_with_names(_LONG, _LONG)
    for title in ("Load Bright Field Image", "Load Fluorescence Channel Images"):
        assert _group_width(long_, title) == _group_width(short, title), title
    assert tw_l._lbl_bf_filename.text() == _LONG
    assert tw_l._fl_row_widgets["1"]["file"].text() == _LONG
