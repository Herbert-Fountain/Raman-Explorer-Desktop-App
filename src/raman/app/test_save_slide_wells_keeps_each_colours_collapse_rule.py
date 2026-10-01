"""Saving a slide's coverslip wells records each colour's collapse rule in the capture, end to end.

The slide here was reopened from a schema-3 session: its one fluorescence file is a Keyence RGB export
with the stain in G, carried in the Blue row under collapse ``"max"`` (its readouts were measured on the
per-pixel max over the planes). Beside it sits an ordinary per-colour Red file (collapse ``"plane"``).
When a coverslip's bundle cannot be written (the exception is only logged), that well is later rebuilt
from the CAPTURE alone. The capture used to keep ``{cid: path}`` only, so the Blue colour was re-read by
the Blue row's plane rule, which refuses a file whose stain is in G: the well could not be opened.

Distinct values per colour and per coverslip, so a colour read by the other rule, cut from the other
box, or filed under the other colour lands on different numbers.
"""
import types

import numpy as np

# The shared real-controller fixtures, and the autouse guard that turns a stray modal dialog into a loud
# failure rather than a hang (imported, so pytest registers it for this module too).
from raman.app.test_napari_explorer_helpers import (  # noqa: F401
    _SLIDE_HW,
    _SLIDE_REGIONS,
    _no_modal_dialogs,
    _slide_controller,
)


def _v3_slide(tmp_path, state):
    """A loaded slide: a bright field, a Blue colour carried from a schema-3 session (collapse "max", its
    file's stain in G with Red above it on the right of each box) and a per-colour Red file. Returns the
    two files' full arrays."""
    import tifffile
    from raman.imaging import fl_slots
    h, w = _SLIDE_HW
    bf = tmp_path / "slide_BF.tif"
    tifffile.imwrite(str(bf), np.zeros(_SLIDE_HW, np.uint16))
    state["bf_img"] = np.zeros(_SLIDE_HW, np.float32)
    state["bf_path"] = str(bf)
    y, x = np.meshgrid(np.arange(h), np.arange(w), indexing="ij")
    v3 = np.zeros((h, w, 3), np.uint16)
    red = np.zeros((h, w, 3), np.uint16)
    for j, (rx, ry, rw, rh) in enumerate(_SLIDE_REGIONS.values()):
        box = (slice(ry, ry + rh), slice(rx, rx + rw))
        v3[box + (1,)] = (1000 * (j + 1) + 13 * y[box] + 5 * x[box]).astype(np.uint16)
        v3[(box[0], slice(rx + rw // 2, rx + rw), 0)] = 9000 + 100 * j       # above G, right half
        red[box + (0,)] = (70 * (j + 1) + 3 * y[box] + 2 * x[box]).astype(np.uint16)
    v3_path, red_path = tmp_path / "slide_v3_FL.tif", tmp_path / "slide_Red.tif"
    tifffile.imwrite(str(v3_path), v3, photometric="rgb")
    tifffile.imwrite(str(red_path), red, photometric="rgb")
    fl = {"channels": {}, "gates": {}, "gate_channel": None, "readout_flatfield": {}}
    fl_slots.ensure_channel(fl, "0").update(plane=v3.max(axis=2), path=str(v3_path), collapse="max",
                                            orig_name="slide_FL.tif", name="EdU")
    fl_slots.ensure_channel(fl, "2").update(plane=red[..., 0], path=str(red_path), collapse="plane",
                                            name="Stain Red")
    state["fl"] = fl
    state["slide_regions"] = dict(_SLIDE_REGIONS)
    state["mosaic_cells"] = []
    return v3, red


def test_a_coverslip_rebuilt_from_the_capture_reads_the_v3_colour_by_the_max_merge(tmp_path, monkeypatch):
    from raman.app.test_well_swap import _FakeEW, _FreshTW
    from raman.app.well_swap import WellSwapDriver
    from raman.imaging import fl_slots
    from raman.session import slide_bundle
    from raman.targeting.targeting_display import DisplayMixin
    ctrl, state, warned = _slide_controller(tmp_path, monkeypatch)
    v3, red = _v3_slide(tmp_path, state)

    def _disk_full(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(slide_bundle, "write_well_bundle", _disk_full)
    assert ctrl.save_slide_wells() is not None and not warned, warned
    exp = ctrl.get_experiment()
    (cap,) = exp.captures.values()
    assert cap["fl_channels"] == {"0": state["fl"]["channels"]["0"]["path"],
                                  "2": state["fl"]["channels"]["2"]["path"]}
    assert cap["fl_collapse"] == {"0": "max", "2": "plane"}, "the capture lost a colour's collapse rule"

    well = exp.well("A2")
    assert not well.bundle_path, "premise: the bundle write failed, so the well is rebuilt from the capture"
    rx, ry, rw, rh = (int(v) for v in _SLIDE_REGIONS["A2"])
    log = []
    tw = _FreshTW(log=log)
    for name in ("_read_fl_arrays", "_read_fl_channel", "_read_fl_channel_legacy"):
        setattr(tw, name, types.MethodType(getattr(DisplayMixin, name), tw))
    tw._read_bf_arrays = lambda path, roi=None: {"path": path,
                                                 "img": np.zeros((roi[3], roi[2]), np.float32)}
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True,
                       get_captures=lambda: exp.captures)
    d.materialize(well)

    fl = tw._state.get("fl")
    assert fl_slots.loaded_cids(fl) == ["0", "2"]
    blue = fl_slots.channel(fl, "0")
    want = v3.max(axis=2)[ry:ry + rh, rx:rx + rw]
    assert not np.array_equal(want, v3[ry:ry + rh, rx:rx + rw, 1]), "premise: max-merge is not the G plane"
    assert blue["collapse"] == "max" and np.array_equal(blue["plane"], want), \
        "the v3 colour was not rebuilt from the max-merge its readouts were measured on"
    red_rec = fl_slots.channel(fl, "2")
    assert red_rec["collapse"] == "plane"
    assert np.array_equal(red_rec["plane"], red[ry:ry + rh, rx:rx + rw, 0])
