"""Compare Wells words an UNRECORDED colour as unknown: it neither vouches for one stain nor says two.

A well whose record predates colours reads a channel id that is not a colour. Beside a Green well it may
be the same stain (a v3 green overlay migrates into Green when reopened) or a different one, and the
records cannot tell. The banner must not go green (that vouches for one stain), and the caption and the
ratio line must not say "not the same stain" (that is a claim about stains nobody recorded). Records are
written by the real writer from a real ``AppState``, with distinct values per well.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.app import well_compare_dialog as wcd
from raman.core.app_state import AppState
from raman.session.well_compare import compare_records
from raman.session.well_view import fl_state_from_planes, read_view_record, write_view_record

_PRE_COLOUR_KEYS = ("fl_flat_cid", "fl_raw_flat_cid", "fl_channel_names", "fl_image_cids",
                    "fl_image_names", "fl_flatfield_scopes", "fl_colours_recorded")


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _record(tmp_path, well_id, cid, level, *, name):
    st = AppState()
    st["bf_img"] = np.zeros((60, 80), np.uint16)
    st["labels"] = np.zeros((60, 80), np.int32)
    st["fl"] = fl_state_from_planes({cid: np.full((60, 80), level, np.float32)}, names={cid: name},
                                    readout_flatfield={cid: {"applied": True, "scope": "capture"}})
    st["mosaic_cells"] = [{"id": 1, "x": 3.0, "y": 4.0, "area_px": 20.0, "fl": {cid: float(level)},
                           "fl_raw": {cid: float(level)}}]
    path = tmp_path / f"{well_id}.npz"
    write_view_record(st, str(path), well_id=well_id, capture_id="cap_001")
    return dict(read_view_record(str(path)))


def _view(tmp_path):
    old = _record(tmp_path, "A1", "0", 100.0, name="EdU")
    for key in _PRE_COLOUR_KEYS:
        old.pop(key, None)
    new = _record(tmp_path, "A3", "1", 900.0, name="EdU")
    result = compare_records([old, new])
    images = {str(r["well_id"]): {"bf": r.get("bf"), "fl": r.get("fl_image")} for r in (old, new)}
    return wcd.WellCompareView(result, images=images)


def test_an_unrecorded_colour_is_not_called_a_different_stain(_app, tmp_path):
    d = _view(tmp_path)
    assert "not the same stain" not in d.range_text(), d.range_text()
    assert "not the same stain" not in d.ratio_text(), d.ratio_text()
    assert "not the same stain" not in d.banner_text(), d.banner_text()


def test_an_unrecorded_colour_does_not_get_the_confident_verdict(_app, tmp_path):
    d = _view(tmp_path)
    assert wcd._WARN[0].lower() in d._banner.styleSheet().lower(), "an unknown stain match went green"
    assert "A brighter panel is a brighter well" not in d.range_text(), d.range_text()
    assert "Descriptive only" in d.ratio_text(), d.ratio_text()


def test_an_unrecorded_colour_says_why_it_cannot_be_matched(_app, tmp_path):
    d = _view(tmp_path)
    assert "not recorded" in d.range_text() or "before colours were tracked" in d.range_text(), \
        d.range_text()
    assert "cannot" in d.ratio_text(), d.ratio_text()
