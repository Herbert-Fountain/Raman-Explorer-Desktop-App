"""Automatic fluorescence alignment in the live Targeting window (2026-10-01).

Built on the REAL TargetingWindow widgets over a REAL AppState (the test_fl_channels_window harness).
The bright field and fluorescence are a synthetic cell field (test_fl_autoalign._field) with a KNOWN
misregistration, so the asserted offset is a measurement, not a value the test fed in. The rendered
overlay position is asserted, not only the stored offset."""
import numpy as np
from qtpy.QtCore import QPointF

from raman.imaging import fl_slots
from raman.imaging.test_fl_autoalign import _field, _misregister
from raman.targeting.test_fl_channels_window import _app, _capture_worker, _window  # noqa: F401

_SHIFT = [-41, -39]                       # the Well A1 40x pair's measured shift


def _cell_window(monkeypatch, dx=_SHIFT[0], dy=_SHIFT[1]):
    """A window whose bright field is the synthetic field, plus the misregistered blue plane."""
    bf, fl = _field()
    w = _window(bf.shape)
    w._state["bf_img"] = bf
    jobs = _capture_worker(monkeypatch)
    return w, jobs, _misregister(fl, dx, dy)


def _reader(plane, size_fit="exact", source_hw=None):
    def _read(path, bf_hw, rot, key):
        return {"path": path, "plane": plane, "collapse": "plane", "plane_sums": (), "warning": None,
                "capture_field": None, "resampled_from": None, "rot": rot, "size_fit": size_fit,
                "source_hw": source_hw}
    return _read


def _drawn_at(w, cid):
    p = w._fl_items[cid].mapToParent(QPointF(0, 0))
    return [int(round(p.x())), int(round(p.y()))]


def test_a_loaded_color_is_aligned_automatically_and_drawn_there(_app, monkeypatch):
    w, jobs, moved = _cell_window(monkeypatch)
    w._read_fl_channel = _reader(moved)
    w._load_fl_channel_async("/x/blue.tif", "0")
    fn, on_done, _ = jobs[0]
    on_done(fn())
    assert fl_slots.channel(w._state["fl"], "0")["offset"] == _SHIFT
    assert _drawn_at(w, "0") == _SHIFT, "the overlay must be DRAWN at the measured offset"
    assert [w._spn_fl_dx.value(), w._spn_fl_dy.value()] == _SHIFT
    assert any("aligned automatically" in m and c is None for m, c in w.logs)


def test_an_unmatchable_color_keeps_its_offset_and_says_so(_app, monkeypatch):
    w, jobs, _moved = _cell_window(monkeypatch)
    _, unrelated = _field(seed=7)
    w._read_fl_channel = _reader(unrelated)
    w._load_fl_channel_async("/x/blue.tif", "0")
    fn, on_done, _ = jobs[0]
    on_done(fn())
    assert fl_slots.channel(w._state["fl"], "0")["offset"] == [0, 0]
    assert any("could not be aligned automatically" in m and c == "orange" for m, c in w.logs)


def test_a_replace_takes_the_new_files_measured_offset_and_names_the_old_one(_app, monkeypatch):
    w, jobs, moved = _cell_window(monkeypatch)
    w._read_fl_channel = _reader(moved)
    w._load_fl_channel_async("/x/blue.tif", "0")
    fn, on_done, _ = jobs.pop()
    on_done(fn())
    fl_slots.channel(w._state["fl"], "0")["offset"] = [5, 6]           # a manual nudge on the OLD file
    w._load_fl_channel_async("/x/blue_v2.tif", "0")
    fn, on_done, _ = jobs.pop()
    on_done(fn())
    assert fl_slots.channel(w._state["fl"], "0")["offset"] == _SHIFT
    assert any("replacing the previous offset (5, 6)" in m for m, _c in w.logs)


def test_the_size_fit_is_kept_on_the_record_and_a_canvas_fit_is_reported(_app, monkeypatch):
    w, jobs, moved = _cell_window(monkeypatch)
    w._read_fl_channel = _reader(moved, size_fit="canvas", source_hw=(3056, 3245))
    w._load_fl_channel_async("/x/blue.tif", "0")
    fn, on_done, _ = jobs[0]
    on_done(fn())
    assert fl_slots.channel(w._state["fl"], "0")["size_fit"] == "canvas"
    assert any("3056×3245" in m and "not stretched" in m for m, _c in w.logs)


def test_the_auto_align_button_measures_and_applies_through_the_nudge(_app, monkeypatch):
    w, jobs, moved = _cell_window(monkeypatch)
    w._read_fl_channel = _reader(moved)
    monkeypatch.setattr(type(w), "_measure_fl_offset", staticmethod(lambda bf, p: {"ok": False,
                                                                                   "reason": "off"}))
    w._load_fl_channel_async("/x/blue.tif", "0")                     # loaded WITHOUT an alignment
    fn, on_done, _ = jobs.pop()
    on_done(fn())
    assert fl_slots.channel(w._state["fl"], "0")["offset"] == [0, 0]
    monkeypatch.undo()
    jobs = _capture_worker(monkeypatch)
    assert w._btn_auto_fl_align.isEnabled()
    n_dirty = len(w.dirty)
    w._btn_auto_fl_align.click()
    assert len(jobs) == 1 and jobs[0][2] == "fl-align"
    fn, on_done, _ = jobs[0]
    on_done(fn())
    assert fl_slots.channel(w._state["fl"], "0")["offset"] == _SHIFT
    assert _drawn_at(w, "0") == _SHIFT
    assert len(w.dirty) > n_dirty, "an applied alignment is a saved change"
    assert w._state.get("_fl_aligning") is False


def test_an_auto_align_that_finishes_after_the_plane_changed_is_dropped(_app, monkeypatch):
    w, jobs, moved = _cell_window(monkeypatch)
    w._read_fl_channel = _reader(moved)
    w._load_fl_channel_async("/x/blue.tif", "0")
    fn, on_done, _ = jobs.pop()
    on_done(fn())
    fl_slots.channel(w._state["fl"], "0")["offset"] = [0, 0]
    w._btn_auto_fl_align.click()
    fn, on_done, _ = jobs.pop()
    fl_slots.channel(w._state["fl"], "0")["plane"] = moved.copy()     # replaced meanwhile
    on_done(fn())
    assert fl_slots.channel(w._state["fl"], "0")["offset"] == [0, 0]
    assert any("Dropped" in m for m, _c in w.logs)
