"""A LEGACY max-merge fluorescence load leaves an audit line of what each merged plane carried.

The legacy reader (`_read_fl_channel_legacy`, collapse "max") is kept for a never-saved experiment well
whose image source names one pre-per-colour `fl` file, and for colours migrated from schema-3 sessions.
It is the only path that still merges a file's planes by the per-pixel maximum. Before per-colour
channels, an interactive or well-swap load of such a file logged the peak of every plane, so a two-stain
composite being summed into one readout was visible. The per-colour rewrite dropped the peaks that
`_read_fl_arrays` still computes, so the merge left no record at all (review finding 21).

Real TargetingWindow widgets over a REAL AppState (test_fl_channels_window._window), the real legacy
reader and the real apply, with a DISTINCT peak per plane so a wrong or reordered plane list is visible.
"""
import numpy as np
import pytest

from raman.imaging import fl_channels
from raman.targeting.test_fl_channels_window import _H, _W, _app, _res, _window  # noqa: F401

_PEAKS = [900, 800, 0]            # stain A, stain B, an empty plane — distinct per plane


def _three_plane_stack():
    p0 = np.full((_H, _W), 10, np.uint16); p0[0, 0] = _PEAKS[0]
    p1 = np.full((_H, _W), 20, np.uint16); p1[1, 1] = _PEAKS[1]
    p2 = np.zeros((_H, _W), np.uint16)
    return np.stack([p0, p1, p2])


def _merge_lines(w):
    return [(msg, col) for msg, col in w.logs if "maximum" in msg]


def test_the_legacy_reader_carries_the_peak_of_every_plane_it_merged(_app, monkeypatch):
    monkeypatch.setattr(fl_channels, "load_fl_stack", lambda _p: _three_plane_stack())
    res = _window()._read_fl_channel_legacy("legacy.tif", (_H, _W), 0)
    assert res["collapse"] == "max"
    assert res["plane_peaks"] == _PEAKS, "the per-plane peaks _read_fl_arrays measured were dropped"


@pytest.mark.parametrize("cid, label", [("0", "Blue"), ("2", "Red")])
def test_a_legacy_max_merge_load_logs_each_planes_peak_and_says_they_were_merged_by_maximum(
        _app, monkeypatch, cid, label):
    """The well-swap call shape (restoring=False). The line names the row the merged plane went into."""
    monkeypatch.setattr(fl_channels, "load_fl_stack", lambda _p: _three_plane_stack())
    w = _window()
    res = w._read_fl_channel_legacy("legacy.tif", (_H, _W), 0)
    w._apply_fl_channel_loaded(res, cid, orig_name="legacy.tif")
    lines = _merge_lines(w)
    assert len(lines) == 1, f"expected one merge audit line, got {w.logs}"
    msg, _col = lines[0]
    assert label in msg and "3" in msg and str(_PEAKS) in msg, msg


def test_a_single_plane_legacy_file_merged_nothing_and_logs_no_merge_line(_app, monkeypatch):
    monkeypatch.setattr(fl_channels, "load_fl_stack", lambda _p: _three_plane_stack()[:1])
    w = _window()
    res = w._read_fl_channel_legacy("legacy.tif", (_H, _W), 0)
    assert res["plane_peaks"] is None
    w._apply_fl_channel_loaded(res, "0", orig_name="legacy.tif")
    assert _merge_lines(w) == []
    assert any(msg.startswith("Loaded Blue fluorescence") for msg, _c in w.logs), "control: the load ran"


def test_a_plane_rule_load_logs_its_plane_sums_and_no_merge_line(_app):
    """Control: only the max-merge says "maximum"; a colour row's plane rule keeps its sums line."""
    w = _window()
    res = dict(_res("1"), plane_sums=(5, 60, 700))
    w._apply_fl_channel_loaded(res, "1", orig_name="green.tif")
    assert _merge_lines(w) == []
    assert any("[5, 60, 700]" in msg for msg, _c in w.logs)
