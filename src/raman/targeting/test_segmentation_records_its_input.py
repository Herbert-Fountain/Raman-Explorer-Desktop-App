"""A segmentation records WHICH image Cellpose saw: "Segment on", and for fluorescence the color, its stain name
and the alignment offset/rotation it was shifted by.

``seg_params`` is the method record of a cell set — the manifest, slide-well and coverslip bundles copy it and
nothing else. It held only the Cellpose knobs, so a reopened well (or a coverslip cut from a slide) could not say
whether its cells, and every readout, gate and Raman target keyed to them, came from bright field, Blue or Green,
or at what offset.

Drives the REAL ``_on_segment_mosaic`` on a window built through the real ``open()`` against a real AppState
(the worker launch captured, Cellpose never run), then the real completion callback. Blue and Green carry
DISTINCT planes, names, offsets and rotations, so a record bound to the wrong color, or read at the wrong
moment, cannot pass.
"""
import json
from unittest.mock import MagicMock

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.app import dialogs
from raman.core import qt_worker
from raman.imaging import fl_slots
from raman.imaging import segment_mosaic
from raman.targeting.test_targeting_window import _mk

H, W = 48, 64
_COLORS = {"0": dict(base=1000, name="SA-beta-Gal", offset=[-4, 2], rot=0),
           "1": dict(base=20000, name="WholeCell", offset=[5, -3], rot=2)}
_CELLS = [{"id": 1, "x": 15.0, "y": 12.0, "outline": [[10, 8], [20, 8], [20, 16], [10, 16]]},
          {"id": 2, "x": 45.0, "y": 32.0, "outline": [[40, 28], [50, 28], [50, 36], [40, 36]]}]
_FL_KEYS = ("fl_cid", "fl_name", "fl_offset", "fl_rot")


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _bf():
    img = np.zeros((H, W), np.float32)
    return {"path": "/b/A1.tif", "img": img, "ov": img, "ds": 1, "lo": 0.0, "hi": 1.0, "W": W, "H": H}


def _plane(cid):
    yy, xx = np.mgrid[0:H, 0:W]
    return (_COLORS[cid]["base"] + 10 * yy + xx).astype(np.uint16)


def _res(cid):
    return {"path": f"/fl/{cid}.tif", "plane": _plane(cid), "collapse": "plane", "plane_sums": (),
            "warning": None, "capture_field": None, "resampled_from": None, "rot": 0}


def _load(tw, *, restoring=False):
    for cid, spec in _COLORS.items():
        if restoring:
            fl_slots.ensure_channel(tw._state["fl"], cid)
        assert tw._apply_fl_channel_loaded(_res(cid), cid, restoring=restoring, orig_name=f"{cid}.tif")
        fl_slots.channel(tw._state["fl"], cid).update(name=spec["name"], offset=list(spec["offset"]),
                                                      rot=spec["rot"])
    tw._refresh_readouts_indicator()                      # relabel the dropdown with the stain names


def _window(mode, cid):
    tw, *_ = _mk()
    tw.open()
    tw._apply_bf_loaded(_bf())
    _load(tw)
    # These tests are about what CELLPOSE was handed; the default model is nucleus-seeded since 2026-10-01.
    tw._seg_model_combo.blockSignals(True)
    tw._seg_model_combo.setCurrentIndex(tw._seg_model_combo.findData("cpsam"))
    tw._seg_model_combo.blockSignals(False)
    tw._seg_input_combo.setCurrentIndex(tw._seg_input_combo.findData(mode))
    tw._seg_fl_channel_combo.setCurrentIndex(tw._seg_fl_channel_combo.findData(cid))
    return tw


@pytest.fixture
def _launch(monkeypatch):
    """Capture the worker launch and the array handed to Cellpose instead of running it. The job itself
    (``work``) and its progress handler are captured too, so a test can run the job against a stub
    engine and feed the handler what that engine reports."""
    seen = {}
    monkeypatch.setattr(qt_worker, "run_task", lambda work, on_done=None, **kw: seen.update(
        work=work, on_done=on_done, on_progress=kw.get("on_progress")))
    monkeypatch.setattr(dialogs, "make_progress", lambda *a, **k: MagicMock())
    real_reader = segment_mosaic.make_array_reader
    monkeypatch.setattr(segment_mosaic, "make_array_reader",
                        lambda a: (seen.update(src=np.asarray(a)), real_reader(a))[1])

    def _run(tw):
        tw._on_segment_mosaic()
        assert seen.get("on_done") is not None, "the segmentation never launched"
        return seen
    return _run


def test_segmenting_on_green_records_green_its_name_offset_and_rotation(_app, _launch):
    tw = _window("fl", "1")
    seen = _launch(tw)
    green_in_bf_frame = fl_slots.shift_plane_to_bf(_plane("1"), (5, -3)).astype(np.float32)
    assert np.array_equal(seen["src"], green_in_bf_frame), "the control: Cellpose got shifted Green"
    seen["on_done"]([dict(c) for c in _CELLS])
    rec = tw._state["seg_params"]
    assert rec["n_cells"] == 2
    assert {k: rec.get(k) for k in ("input", *_FL_KEYS)} == {
        "input": "fl", "fl_cid": "1", "fl_name": "WholeCell", "fl_offset": [5, -3], "fl_rot": 2}, rec


def test_the_record_is_what_was_segmented_not_what_the_color_says_when_the_result_arrives(_app, _launch):
    """Cellpose runs for minutes; a nudge or a re-pick in that time must not rewrite the method record."""
    tw = _window("fl", "1")
    seen = _launch(tw)
    fl_slots.channel(tw._state["fl"], "1").update(offset=[9, 9], rot=1)
    tw._seg_fl_channel_combo.setCurrentIndex(tw._seg_fl_channel_combo.findData("0"))
    seen["on_done"]([dict(c) for c in _CELLS])
    rec = tw._state["seg_params"]
    assert (rec["fl_cid"], rec["fl_offset"], rec["fl_rot"]) == ("1", [5, -3], 2), rec


def test_both_records_the_color_and_bright_field_records_none(_app, _launch):
    tw = _window("both", "0")
    _launch(tw)["on_done"]([dict(c) for c in _CELLS])
    rec = tw._state["seg_params"]
    assert {k: rec.get(k) for k in ("input", *_FL_KEYS)} == {
        "input": "both", "fl_cid": "0", "fl_name": "SA-beta-Gal", "fl_offset": [-4, 2], "fl_rot": 0}, rec

    tw = _window("bf", "1")
    _launch(tw)["on_done"]([dict(c) for c in _CELLS])
    rec = tw._state["seg_params"]
    assert rec["input"] == "bf" and not any(k in rec for k in _FL_KEYS), (
        f"a bright-field run claims a fluorescence color: {rec}")


def test_a_restored_mosaic_that_falls_back_to_bright_field_records_bright_field(_app, _launch, monkeypatch):
    """A restored stitched mosaic has only bright field, so "Segment on: Fluorescence" segments bright field
    (and says so). The record must say what was segmented, not what was asked for."""
    tw = _window("fl", "1")
    tw._state["stitch"] = {"plan": {"W": W, "H": H, "ref": "bf"}}
    monkeypatch.setattr(segment_mosaic, "make_tile_reader", lambda plan, key: (lambda *a: None))
    _launch(tw)["on_done"]([dict(c) for c in _CELLS])
    rec = tw._state["seg_params"]
    assert rec["input"] == "bf" and not any(k in rec for k in _FL_KEYS), rec


def test_the_record_survives_the_manifest_and_reopening_restores_the_segmented_color(_app, _launch):
    tw = _window("fl", "1")
    _launch(tw)["on_done"]([dict(c) for c in _CELLS])
    saved = json.loads(json.dumps(tw._state["seg_params"]))          # what the manifest writes and reads

    reopened, *_ = _mk()
    reopened.open()
    reopened._apply_bf_loaded(_bf())                                  # a session open, in its own order
    reopened._restore_seg_params(saved)
    _load(reopened, restoring=True)
    assert reopened._state["seg_params"]["fl_cid"] == "1"
    assert reopened._state["seg_params"]["fl_offset"] == [5, -3]
    assert reopened._seg_fl_channel_combo.currentData() == "1", (
        "the reopened well offers Blue, not the Green its cells were segmented on")


def test_reopening_restores_the_recorded_color_over_the_operators_last_pick(_app):
    tw, *_ = _mk()
    tw.open()
    tw._apply_bf_loaded(_bf())
    _load(tw)
    combo = tw._seg_fl_channel_combo
    combo.setCurrentIndex(combo.findData("1"))                        # the operator picks Green, then Blue:
    combo.setCurrentIndex(combo.findData("0"))                        # the last pick in this process is Blue
    tw._apply_bf_loaded(_bf())
    tw._restore_seg_params({"flow_threshold": 0.4, "cellprob_threshold": 0.0, "input": "fl", "fl_cid": "1",
                            "fl_name": "WholeCell", "fl_offset": [5, -3], "fl_rot": 2, "n_cells": 2})
    _load(tw, restoring=True)
    assert combo.currentData() == "1"


def test_an_older_record_without_the_input_keys_still_restores_and_keeps_the_operators_color(_app):
    """Sessions saved before the input was recorded: the knobs restore as before, and the color stays the
    operator's own choice rather than being reset or guessed."""
    tw, *_ = _mk()
    tw.open()
    tw._apply_bf_loaded(_bf())
    _load(tw)
    combo = tw._seg_fl_channel_combo
    combo.setCurrentIndex(combo.findData("1"))
    tw._apply_bf_loaded(_bf())
    tw._restore_seg_params({"flow_threshold": 0.8, "cellprob_threshold": -3.0, "diameter_px": 0.0,
                            "model": "cpsam", "n_cells": 9941})
    _load(tw, restoring=True)
    assert tw._state["seg_params"]["cellprob_threshold"] == -3.0 and tw._seg_prob_thr.value() == -3.0
    assert combo.currentData() == "1"
    for junk in ({"flow_threshold": 0.8, "cellprob_threshold": -3.0, "fl_cid": "7"},
                 {"flow_threshold": 0.8, "cellprob_threshold": -3.0, "fl_cid": None},
                 {"flow_threshold": 0.8, "cellprob_threshold": -3.0, "fl_cid": ["1"]}):
        tw._restore_seg_params(junk)
        assert combo.currentData() == "1", f"{junk!r} moved the color"
