"""Segment Cells hands off to its worker quickly: before the worker starts, the GUI thread makes no copy of the image
(2026-10-22; Herb's decision of 2026-10-21 that the window must never go Not Responding after Segment Cells).

Measured on Herb's Well A1 pair (11544 x 11490, nucleus-seeded, one well, the well placed by the press itself): the
press held the GUI thread 1.0 s on a light load and 5.1-5.6 s under heavy load before its worker started. Of the 1.0 s,
0.6 s built Cellpose's source — a float32 copy of the bright field and, for "Segment on: Bright field +
Fluorescence", a 2-channel float32 stack, 1.6 GB together — which nucleus-seeded never reads, and 0.15 s shifted the
nuclear stain into the bright-field frame, twice over. The well's placement (0.2 s) stays on the GUI thread: its circle
and its which-well question belong there, and its 0.17 s of detection could leave only by splitting the press in two.

Pinned on the real ``TargetingWindow`` through the operator's own press, with a real stain plane at a real alignment
offset and only the segmentation engine stood in:

* when the worker starts, no array the press made is alive — the source Cellpose would read is never built for a
  nucleus-seeded run, and the stain is shifted on the worker — whatever "Segment on" (hidden for nucleus-seeded) says;
* the engine still gets the stain shifted into the bright-field frame exactly as ``_segmentation_fl_plane`` gives it,
  and the stain is named once in the log, not twice;
* a stain of another size than the bright field is refused before any worker, whatever "Segment on" says (the check
  used to come only with "Segment on" reading fluorescence);
* with no stain loaded the run falls back to Cellpose-SAM, which still gets its float32 bright field.

Synthetic images are plumbing (a clean well floor, a ramp), not scientific values.
"""
import tracemalloc

import numpy as np
import pytest

from raman.imaging import fl_slots
from raman.targeting.test_a_failed_well_find_leaves_a_red_circle import _clean_in_well
from raman.targeting.test_one_well_is_named_after_its_filed_well import _app, rig  # noqa: F401 - fixtures
from raman.targeting.test_segment_cells_never_freezes import _nuclei, _run_cells

_SHAPE = (400, 400)                  # the clean well image's
_STAIN = "0"                         # the blue slot
_OFFSET = (5, -3)                    # the stain's alignment nudge, so the shift is a real copy
_MODES = ["bf", "fl", "both"]        # "Segment on", hidden for nucleus-seeded but still set


def _stain_plane(shape=_SHAPE):
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    return (1000 + 10 * yy + xx).astype(np.uint16)


def _load_stain(rig, plane):
    res = {"path": "/fl/blue.tif", "plane": plane, "collapse": "plane", "plane_sums": (), "warning": None,
           "capture_field": None, "resampled_from": None, "rot": 0}
    assert rig.tw._apply_fl_channel_loaded(res, _STAIN, orig_name="blue.tif")
    fl_slots.channel(rig.st["fl"], _STAIN).update(name="Hoechst", offset=list(_OFFSET))
    rig.tw._refresh_seg_fl_channel_combo()


def _choose(rig, *, model="nucleus_seeded", seg_on="both"):
    combo = rig.tw._seg_model_combo
    combo.setCurrentIndex(combo.findData(model))
    seg = rig.tw._seg_input_combo
    seg.setCurrentIndex(seg.findData(seg_on))
    fl = rig.tw._seg_fl_channel_combo
    if fl.count():
        fl.setCurrentIndex(fl.findData(_STAIN))


def _ready(rig, monkeypatch, *, seg_on="both", stain=True):
    """Well B3 of an experiment, its clean floor on screen with no well placed yet (the press places it), the stain
    loaded at its offset, nucleus-seeded chosen; run_task synchronous."""
    from raman.core import qt_worker
    monkeypatch.setattr(qt_worker, "_SYNC", True)
    _clean_in_well(rig, "B3")
    if stain:
        _load_stain(rig, _stain_plane())
    _choose(rig, seg_on=seg_on)


def _stand_in_engine(monkeypatch):
    """The nucleus-seeded engine, stood in: what it was handed recorded, the well's nuclei written, the cells
    returned."""
    import raman.imaging.nucleus_seeded as ns
    got = {}

    def _engine(bf, stain, regions, *, progress=None, on_region=None, nuclei_out=None, **_k):
        got.update(bf=bf, stain=stain, regions=dict(regions or {}))
        nuclei_out.update(mask=_nuclei(), boxes=[tuple(int(v) for v in roi) for _w, roi in sorted(regions.items())])
        cells = _run_cells()
        for i, (well, _roi) in enumerate(sorted(regions.items()), start=1):
            on_region(well, i, len(regions), len(cells))
        return cells
    monkeypatch.setattr(ns, "segment_nucleus_seeded_regions", _engine)
    return got


def _alive_at_launch(monkeypatch):
    """The numpy arrays made during the press and still alive when its worker starts — what the GUI thread built
    for the run before handing it off. tracemalloc's numpy domain, read the moment the run is launched."""
    from raman.core import qt_worker
    got = {}
    real_run = qt_worker.run_task

    def run_task(fn, **kw):
        if kw.get("name") == "cell-segmentation" and "sizes" not in got:
            snap = tracemalloc.take_snapshot().filter_traces(
                [tracemalloc.DomainFilter(True, np.lib.tracemalloc_domain)])
            got["sizes"] = sorted((t.size for t in snap.traces), reverse=True)
        return real_run(fn, **kw)
    monkeypatch.setattr(qt_worker, "run_task", run_task)
    return got


def _press(rig):
    launched = getattr(rig.tw, "_seg_launches", 0)
    rig.tw._on_segment_cells_pressed()
    assert not rig.tw._segmentation_in_flight(), "control: the synchronous run has finished"
    return getattr(rig.tw, "_seg_launches", 0) != launched


# ---- before the worker: no copy of the image ------------------------------------------------------------------

@pytest.mark.parametrize("seg_on", _MODES)
def test_a_nucleus_seeded_press_hands_off_with_no_copy_of_the_image(rig, monkeypatch, seg_on):
    """Before: a float32 copy of the bright field (640 KB here) and for "both" a 2-channel stack (1.3 MB), built for
    Cellpose and never read, and the stain shifted (320 KB) once or twice — all alive when the worker started."""
    _ready(rig, monkeypatch, seg_on=seg_on)
    got = _stand_in_engine(monkeypatch)
    seen = _alive_at_launch(monkeypatch)
    tracemalloc.start()
    try:
        assert _press(rig), "the press did not start a run: " + " | ".join(m for m, _c in rig.logs[-3:])
    finally:
        tracemalloc.stop()
    assert "sizes" in seen and got, "control: the run was launched and the engine ran"
    assert rig.st.get("slide_regions"), "control: the press placed the well itself"
    frame = _SHAPE[0] * _SHAPE[1]                    # one byte a pixel: less than any copy of the image
    big = [s for s in seen["sizes"] if s >= frame // 4]
    assert big == [], f"arrays made on the GUI thread and alive as the worker starts: {big} bytes"


@pytest.mark.parametrize("seg_on", _MODES)
def test_the_engine_gets_the_stain_shifted_into_the_bright_field_frame(rig, monkeypatch, seg_on):
    """The bit-for-bit guarantee: the plane the run segments is what ``_segmentation_fl_plane`` gives — the chosen
    colour shifted by its offset — and the bright field is the session's own array, not a copy."""
    _ready(rig, monkeypatch, seg_on=seg_on)
    got = _stand_in_engine(monkeypatch)
    want = rig.tw._segmentation_fl_plane()
    assert _press(rig)
    assert got["stain"].dtype == want.dtype and np.array_equal(got["stain"], want), "the stain differs"
    assert np.array_equal(want, fl_slots.shift_plane_to_bf(_stain_plane(), _OFFSET)), "control: a real shift"
    assert got["bf"] is rig.st.get("bf_img") or np.shares_memory(got["bf"], rig.st.get("bf_img"))
    assert list(got["regions"]) == ["B3"], got["regions"]


@pytest.mark.parametrize("seg_on", _MODES)
def test_the_stain_is_named_once(rig, monkeypatch, seg_on):
    _ready(rig, monkeypatch, seg_on=seg_on)
    _stand_in_engine(monkeypatch)
    assert _press(rig)
    named = [m for m, _c in rig.logs if "shifted by its alignment offset" in m]
    assert len(named) == 1, named
    assert "Blue" in named[0] and "(+5, -3)" in named[0], named


# ---- refused before any worker ------------------------------------------------------------------------------------

@pytest.mark.parametrize("seg_on", _MODES)
def test_a_stain_of_another_size_is_refused_before_any_worker(rig, monkeypatch, seg_on):
    _ready(rig, monkeypatch, seg_on=seg_on)
    fl_slots.channel(rig.st["fl"], _STAIN)["plane"] = _stain_plane((300, 400))
    got = _stand_in_engine(monkeypatch)
    assert not _press(rig), "a run was started"
    assert not got, "the engine ran"
    reason = rig.tw._lbl_seg_reason.text()
    assert "different sizes" in reason and "(400, 400)" in reason and "(300, 400)" in reason, reason


# ---- the fallback still builds Cellpose's source ------------------------------------------------------------------

def test_with_no_stain_loaded_cellpose_sam_still_gets_its_float32_bright_field(rig, monkeypatch):
    """Nucleus-seeded with no stain falls back to Cellpose-SAM, which reads the source the seeded run no longer
    builds — the bright field, as float32, inside the well the press placed."""
    from raman.imaging import segment_mosaic
    _ready(rig, monkeypatch, seg_on="both", stain=False)
    rig.tw._chk_seg_by_region.setChecked(True)
    rig.tw._place_single_well_now()
    got = {}

    def _engine(src, regions, **kw):
        got.update(src=np.asarray(src), regions=dict(regions or {}))
        return []
    monkeypatch.setattr(segment_mosaic, "run_segmentation_by_regions", _engine)
    assert _press(rig)
    assert any("segmenting with Cellpose-SAM instead" in m for m, _c in rig.logs), rig.logs[-5:]
    assert got["src"].dtype == np.float32 and np.array_equal(got["src"], rig.st["bf_img"].astype(np.float32))
    assert list(got["regions"]) == ["B3"], got["regions"]
