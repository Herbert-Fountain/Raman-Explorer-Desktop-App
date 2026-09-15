"""A never-saved well built from its image source reads each colour file by the rule its source RECORDS.

A capture's colour map can hold a colour whose readouts were measured on the per-pixel maximum over its
file's planes (collapse ``"max"``): a slide reopened from a schema-3 session, whose coverslips were then
saved. Such a colour must be rebuilt with the legacy max-merge (``_read_fl_channel_legacy``). Read by its
row's plane rule instead it holds other pixels than its sibling wells, and when its stain sits in another
plane the file is refused and the well cannot be opened at all.

The fakes (``_FreshTW``) log the two readers under different kinds and give their results different
collapse rules; each case is ONE-HOT over the three colours with a distinct file per colour, so a rule
applied to the wrong colour cannot pass.
"""
import types

import numpy as np
import pytest

from raman.app.test_well_swap import _BF_HW, _FakeEW, _FreshTW
from raman.app.well_swap import WellSwapDriver
from raman.session.experiment import WellHandle

_BLUE, _GREEN, _RED = "/img/slide_Blue.tif", "/img/slide_Green.tif", "/img/slide_Red.tif"
_PARENT_HW = (20, 30)
_ROI = [12, 7, _BF_HW[1], _BF_HW[0]]                  # a window the size of the fake bright field


def _crop_driver(tw, log, capture):
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    d._get_captures = lambda: {"cap_1": capture}
    d._parent_hw = lambda _src: _PARENT_HW           # avoid probing a bright field that does not exist
    return d


def _crop_well():
    return WellHandle("A2", source={"kind": "crop", "capture": "cap_1", "roi": list(_ROI)})


@pytest.mark.parametrize("max_cid", ["0", "1", "2"])
def test_each_colour_of_a_capture_is_read_by_its_own_recorded_rule(max_cid):
    from raman.imaging import fl_slots
    log = []
    tw = _FreshTW(log=log)
    rules = {cid: ("max" if cid == max_cid else "plane") for cid in ("0", "1", "2")}
    files = {"0": _BLUE, "1": _GREEN, "2": _RED}
    d = _crop_driver(tw, log, {"bf": "/img/slide_BF.tif", "fl": _BLUE,
                               "fl_channels": dict(files), "fl_collapse": dict(rules)})
    d.materialize(_crop_well())

    roi = tuple(_ROI)
    legacy = [(c[1], c[4], c[5]) for c in log if c[0] == "read_fl_legacy"]
    assert legacy == [(files[max_cid], roi, _PARENT_HW)], \
        "the max colour must be read by the max-merge, with its region and the capture's shape"
    planes = [(c[1], c[4], c[5], c[6]) for c in log if c[0] == "read_fl"]
    assert planes == [(files[cid], fl_slots.SLOT_BY_CID[cid].key, roi, _PARENT_HW)
                      for cid in ("0", "1", "2") if cid != max_cid]
    applies = [(c[1], c[2]) for c in log if c[0] == "apply_fl"]
    assert applies == [(cid, files[cid]) for cid in ("0", "1", "2")], "each file in its own row"
    fl = tw._state.get("fl")
    assert {cid: fl_slots.channel(fl, cid)["collapse"] for cid in ("0", "1", "2")} == rules
    assert not any(c[0] == "log" for c in log), \
        "a recorded per-colour rule is not the legacy single-file notice"


def test_a_capture_recorded_before_rules_reads_every_colour_by_its_plane_rule():
    """Backward compatibility: no rule map means every colour file is read by its row's plane rule."""
    log = []
    tw = _FreshTW(log=log)
    d = _crop_driver(tw, log, {"bf": "/img/slide_BF.tif", "fl": _BLUE,
                               "fl_channels": {"0": _BLUE, "2": _RED}})
    d.materialize(_crop_well())
    assert [c[1] for c in log if c[0] == "read_fl"] == [_BLUE, _RED]
    assert not any(c[0] == "read_fl_legacy" for c in log)


def test_a_max_colour_whose_stain_is_in_another_plane_opens_with_the_max_merge_pixels(tmp_path):
    """The REAL readers on real files. The Blue colour's file is a schema-3 slide's single RGB export
    with its stain in G: the Blue row's plane rule refuses it, so rebuilding the well by that rule could
    not open it. Recorded as ``"max"`` it opens holding exactly the per-pixel max over the file's planes,
    cut to the well. The Red colour beside it is an ordinary per-colour file and keeps the plane rule —
    distinct values per colour, so a colour read by the other rule lands on different numbers."""
    import tifffile
    from raman.imaging import fl_slots
    from raman.targeting.targeting_display import DisplayMixin
    h, w = _PARENT_HW
    y, x = np.meshgrid(np.arange(h), np.arange(w), indexing="ij")
    blue_arr = np.zeros((h, w, 3), np.uint16)
    blue_arr[..., 1] = (3000 + 31 * y + 7 * x).astype(np.uint16)        # the stain, in the GREEN plane
    blue_arr[:, w // 2:, 0] = 6000                                     # Red above Green on the right
    blue_path = str(tmp_path / "slide_v3_FL.tif")
    tifffile.imwrite(blue_path, blue_arr, photometric="rgb")
    red_arr = np.zeros((h, w, 3), np.uint16)
    red_arr[..., 0] = (500 + 3 * y + 11 * x).astype(np.uint16)
    red_path = str(tmp_path / "slide_Red.tif")
    tifffile.imwrite(red_path, red_arr, photometric="rgb")

    rx, ry, rw, rh = _ROI
    want_blue = blue_arr.max(axis=2)[ry:ry + rh, rx:rx + rw]
    assert not any(np.array_equal(want_blue, blue_arr[ry:ry + rh, rx:rx + rw, i]) for i in range(3)), \
        "premise: the max-merge is not any single plane of the well, so a plane read cannot pass"
    with pytest.raises(ValueError, match="Green row"):
        DisplayMixin._read_fl_channel(None, blue_path, _BF_HW, 0, "blue")   # premise: the plane rule refuses

    log = []
    tw = _FreshTW(log=log)
    for name in ("_read_fl_arrays", "_read_fl_channel", "_read_fl_channel_legacy"):
        setattr(tw, name, types.MethodType(getattr(DisplayMixin, name), tw))
    d = _crop_driver(tw, log, {"bf": "/img/slide_BF.tif", "fl": blue_path,
                               "fl_channels": {"0": blue_path, "2": red_path},
                               "fl_collapse": {"0": "max", "2": "plane"}})
    d.materialize(_crop_well())

    fl = tw._state.get("fl")
    assert fl_slots.loaded_cids(fl) == ["0", "2"], "the well did not open with both colours"
    blue = fl_slots.channel(fl, "0")
    assert blue["collapse"] == "max"
    assert np.array_equal(blue["plane"], want_blue), "Blue does not hold the max-merge of its file"
    red = fl_slots.channel(fl, "2")
    assert red["collapse"] == "plane"
    assert np.array_equal(red["plane"], red_arr[ry:ry + rh, rx:rx + rw, 0]), "Red is not its own plane"
