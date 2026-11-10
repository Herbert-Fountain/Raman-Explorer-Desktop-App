"""Characterization tests for ``segment_mosaic``.

These tests LOCK the module's CURRENT behavior so a future refactor can't
change it silently. They exercise only the pure, Cellpose-free pieces:

* ``iter_core_blocks``  -- the tiling / core-vs-read geometry,
* ``make_array_reader`` -- the in-memory crop reader,
* ``segment_mosaic`` / ``segment_mosaic_iter`` -- the seam-dedup engine
  (driven by a threshold "mock" segmenter, never real Cellpose),
* ``choose_block_size`` -- the block-size heuristic + clamping, and
* ``cells_to_stage``    -- the pixel->stage / area augmentation.

Cellpose-dependent helpers (``make_cellpose_runner``, ``autotune_block``,
``gpu_free_bytes``) are intentionally NOT invoked.

Golden numbers below were computed by actually running the functions.
"""
from __future__ import annotations

import numpy as np
import pytest
from scipy import ndimage as ndi

from raman.imaging.segment_mosaic import (
    iter_core_blocks,
    make_array_reader,
    segment_mosaic,
    segment_mosaic_iter,
    choose_block_size,
    cells_to_stage,
    run_segmentation_by_regions,
)


# --------------------------------------------------------------------------- #
# Helpers: a deterministic threshold "mock" segmenter (NOT Cellpose).
# --------------------------------------------------------------------------- #
def _mock_seg(img):
    """Connected-component label of the bright pixels — a stand-in for a real
    segmenter so we can characterize the mosaic engine without Cellpose."""
    lab, _ = ndi.label(np.asarray(img) > 15000)
    return lab


def _canvas_reader(canvas):
    def read_block(x0, y0, x1, y1):
        return canvas[y0:y1, x0:x1]
    return read_block


def _place_disks(W, H, centers, radius=12):
    """Paint disjoint bright disks; return (canvas, truth[(cx,cy),...])."""
    canvas = np.zeros((H, W), np.uint16)
    yy, xx = np.ogrid[:H, :W]
    placed, truth = [], []
    for (cy, cx) in centers:
        if any((cy - py) ** 2 + (cx - px) ** 2 < (2 * radius) ** 2
               for py, px in placed):
            continue
        placed.append((cy, cx))
        canvas[(yy - cy) ** 2 + (xx - cx) ** 2 <= radius ** 2] = 30000
        truth.append((cx, cy))
    return canvas, truth


# --------------------------------------------------------------------------- #
# iter_core_blocks: tiling geometry
# --------------------------------------------------------------------------- #
def test_iter_core_blocks_partition_and_read_superset():
    """The CORE rectangles tile the image exactly once (a partition), and each
    READ region is a superset of its core, clamped to the image bounds."""
    W, H, block, margin = 100, 100, 50, 10
    blocks = list(iter_core_blocks(W, H, block, margin))

    # 2x2 grid of 50-px cores over a 100x100 image.
    assert len(blocks) == 4

    # Cores partition the whole image: every pixel covered exactly once.
    cover = np.zeros((H, W), int)
    for rx0, ry0, rx1, ry1, cx0, cy0, cx1, cy1 in blocks:
        cover[cy0:cy1, cx0:cx1] += 1
    assert cover.min() == 1 and cover.max() == 1

    # Read region contains its core and stays inside the image.
    for rx0, ry0, rx1, ry1, cx0, cy0, cx1, cy1 in blocks:
        assert rx0 <= cx0 and ry0 <= cy0 and rx1 >= cx1 and ry1 >= cy1
        assert 0 <= rx0 and 0 <= ry0 and rx1 <= W and ry1 <= H

    # Exact geometry of the first (top-left) block: core padded by margin,
    # clamped at 0 on the left/top.
    assert blocks[0] == (0, 0, 60, 60, 0, 0, 50, 50)


def test_iter_core_blocks_edge_cases_single_block_and_zero_margin():
    """block >= both dimensions yields exactly one full-image block; margin 0
    makes the read region identical to the core."""
    # Single oversized block covers the whole (non-square) image.
    big = list(iter_core_blocks(30, 40, 64, 8))
    assert big == [(0, 0, 30, 40, 0, 0, 30, 40)]

    # margin == 0 -> read == core for every block.
    zero = list(iter_core_blocks(20, 20, 10, 0))
    assert zero  # non-empty
    for rx0, ry0, rx1, ry1, cx0, cy0, cx1, cy1 in zero:
        assert (rx0, ry0, rx1, ry1) == (cx0, cy0, cx1, cy1)

    # Non-divisible dimensions: last row/col cores are the ragged remainder,
    # and the final read region is still clamped to (W, H).
    ragged = list(iter_core_blocks(105, 105, 50, 10))
    assert len(ragged) == 9  # 3 cols x 3 rows (0,50,100)
    assert ragged[-1] == (90, 90, 105, 105, 100, 100, 105, 105)


# --------------------------------------------------------------------------- #
# make_array_reader
# --------------------------------------------------------------------------- #
def test_make_array_reader_crop_and_contiguity():
    arr = np.arange(100).reshape(10, 10).astype(np.uint16)
    rb = make_array_reader(arr)
    crop = rb(2, 3, 5, 7)  # (x0,y0,x1,y1)

    # Crop matches numpy [y0:y1, x0:x1] slicing and is C-contiguous.
    assert crop.shape == (4, 3)
    assert crop.flags["C_CONTIGUOUS"]
    assert np.array_equal(crop, arr[3:7, 2:5])

    # Float coordinates are truncated to int before slicing.
    assert np.array_equal(rb(2.9, 3.9, 5.1, 7.1), arr[3:7, 2:5])


def test_make_array_reader_accepts_a_channel_axis():
    """A (H,W,C) image (e.g. BF+FL stacked for a combined segmentation) reads through the SAME engine:
    the block keeps its channel axis so the runner can hand every channel to Cellpose."""
    arr = np.arange(4 * 5 * 2).reshape(4, 5, 2).astype(np.uint16)     # H=4, W=5, C=2
    rb = make_array_reader(arr)
    blk = rb(1, 1, 4, 3)                                              # x0,y0,x1,y1
    assert blk.shape == (2, 3, 2) and blk.flags["C_CONTIGUOUS"]       # (h,w,C)
    assert np.array_equal(blk, arr[1:3, 1:4, :])


def test_make_array_reader_rejects_non_image():
    with pytest.raises(ValueError):
        make_array_reader(np.zeros(5))                               # 1-D
    with pytest.raises(ValueError):
        make_array_reader(np.zeros((2, 2, 2, 2)))                    # 4-D


# --------------------------------------------------------------------------- #
# segment_mosaic: the seam-dedup engine (mock segmenter, no Cellpose)
# --------------------------------------------------------------------------- #
def test_segment_mosaic_counts_seam_straddling_disks_exactly_once():
    """Disks placed across block seams are each detected exactly once, matched
    within 3 px of ground truth, with contiguous ids 1..N and area == disk px.
    This mirrors the module's own self-test invariant."""
    W = H = 1000
    centers = [(120, 130), (500, 500), (512, 512), (90, 900), (905, 95),
               (950, 950), (512, 100), (100, 512), (700, 512)]
    canvas, truth = _place_disks(W, H, centers, radius=12)

    # block 512, margin 64 -> the x=512 / y=512 seams split several disks.
    cells = segment_mosaic(_canvas_reader(canvas), W, H, _mock_seg,
                           block=512, margin=64)

    # Every truth disk matched by exactly one detected cell (no misses/dupes).
    for tx, ty in truth:
        matches = [c for c in cells
                   if abs(c["x"] - tx) < 3 and abs(c["y"] - ty) < 3]
        assert len(matches) == 1, (tx, ty, len(matches))
    assert len(cells) == len(truth)

    # ids are a contiguous 1..N run in insertion order.
    assert [c["id"] for c in cells] == list(range(1, len(cells) + 1))

    # A radius-12 disk on this grid has 441 px (computed by running the code).
    for c in cells:
        assert c["area_px"] == 441

    # Each cell exposes exactly the base keys (no outline unless requested).
    assert set(cells[0]) == {"id", "x", "y", "area_px"}


def test_segment_mosaic_centroid_in_core_is_half_open():
    """A cell whose centroid sits exactly on a seam (x == block boundary) is
    assigned to the RIGHT core, because the keep rule is half-open
    ``cx0 <= gx < cx1``. It is therefore counted once, not zero or twice."""
    W = H = 100
    canvas = np.zeros((H, W), np.uint16)
    yy, xx = np.ogrid[:H, :W]
    # Symmetric disk centered at x=50 (the seam for block=50) -> centroid x=50.0.
    canvas[(yy - 30) ** 2 + (xx - 50) ** 2 <= 8 ** 2] = 30000

    cells = segment_mosaic(_canvas_reader(canvas), W, H, _mock_seg,
                           block=50, margin=20)

    assert len(cells) == 1
    assert cells[0]["x"] == pytest.approx(50.0)
    assert cells[0]["y"] == pytest.approx(30.0)


def test_segment_mosaic_empty_and_none_segmentation():
    """Background-only and ``run_seg -> None`` blocks produce no cells and do
    not crash; the progress callback still fires once per block with (done,
    total) counting up to the block total."""
    W = H = 100

    def rb(x0, y0, x1, y1):
        return np.zeros((y1 - y0, x1 - x0), np.uint16)

    # All-background labels.
    seen = []
    cells = segment_mosaic(rb, W, H, lambda img: np.zeros_like(img, np.int32),
                           block=50, margin=10,
                           progress=lambda d, t: seen.append((d, t)))
    assert cells == []
    assert seen == [(1, 4), (2, 4), (3, 4), (4, 4)]

    # run_seg returning None is tolerated (no cells, no exception).
    assert segment_mosaic(rb, W, H, lambda img: None,
                          block=50, margin=10) == []


def test_segment_mosaic_iter_yields_progress_and_returns_cells():
    """The generator yields ``(done, total)`` per block and delivers the final
    cell list via ``StopIteration.value``; the synchronous wrapper returns that
    same list."""
    def rb(x0, y0, x1, y1):
        a = np.zeros((y1 - y0, x1 - x0), np.uint16)
        a[2:5, 2:5] = 1
        return a

    seg_id = lambda img: img.astype(np.int32)

    gen = segment_mosaic_iter(rb, 10, 10, seg_id, block=64, margin=8)
    ticks = []
    try:
        while True:
            ticks.append(next(gen))
    except StopIteration as stop:
        result = stop.value

    # Single 64-px block over a 10x10 image -> one tick, one cell.
    assert ticks == [(1, 1)]
    assert result == [{"x": 3.0, "y": 3.0, "area_px": 9, "id": 1}]

    # The synchronous wrapper reproduces the generator's return value.
    assert segment_mosaic(rb, 10, 10, seg_id, block=64, margin=8) == result


# --------------------------------------------------------------------------- #
# choose_block_size: heuristic + clamping
# --------------------------------------------------------------------------- #
def test_choose_block_size_cpu_and_clamping():
    """On CPU the side is the fixed 3072 default (already a 512-multiple),
    clamped into [min_block, min(max_block, img_max)]."""
    # Large image, plenty of headroom -> the 3072 CPU default.
    assert choose_block_size(10000, 10000, gpu=False) == 3072

    # GPU requested but no free_bytes -> falls through to the CPU branch.
    assert choose_block_size(10000, 10000, gpu=True, free_bytes=None) == 3072

    # NOTE: current behavior -- min_block wins over a smaller image. With the
    # default min_block=1024, a 500x700 image still yields 1024 even though the
    # image is smaller than that. The clamp order is max(min_block, min(side,
    # max_block, img_max)), so min_block is applied last.
    assert choose_block_size(500, 700, gpu=False) == 1024

    # Lower the floor and img_max clamps the block down to the image size.
    assert choose_block_size(500, 700, gpu=False, min_block=256) == 700


def test_choose_block_size_gpu_scales_and_snaps_to_512():
    """On GPU the side scales with free VRAM, snaps down to a 512 multiple, and
    stays within [min_block, max_block] (and <= image)."""
    # Ample VRAM on a large image: the side snaps to a 512-multiple and stays below max_block=6144.
    # This was 4096 while the estimator assumed 700 bytes per block pixel; the MEASURED figure is 971
    # at Cellpose's defaults (see BYTES_PER_BLOCK_PX), so an honest estimate plans a smaller block —
    # about 23% fewer pixels. The old number was the optimism that let a block outgrow the card.
    assert choose_block_size(10000, 10000, gpu=True,
                             free_bytes=24 * 1024 ** 3) == 3584

    # Tiny VRAM would compute a sub-min side -> floored to min_block.
    assert choose_block_size(10000, 10000, gpu=True,
                             free_bytes=1 * 1024 ** 2) == 1024

    # Result is always a multiple of 512 across a sweep of VRAM sizes.
    for gb in (2, 4, 8, 12, 16, 32):
        side = choose_block_size(20000, 20000, gpu=True,
                                 free_bytes=gb * 1024 ** 3)
        assert side % 512 == 0
        assert 1024 <= side <= 6144


# --------------------------------------------------------------------------- #
# cells_to_stage
# --------------------------------------------------------------------------- #
def test_cells_to_stage_maps_coords_and_optional_area():
    """Each cell gains stage_x_um/stage_y_um from ``pixel_to_stage`` and, only
    when a truthy ``um_per_px`` is given, area_um2 = area_px * um_per_px**2.
    Input dicts are not mutated (fresh dicts are returned)."""
    cells = [
        {"id": 1, "x": 10.0, "y": 20.0, "area_px": 100},
        {"id": 2, "x": 0.0, "y": 0.0, "area_px": 50},
    ]
    to_stage = lambda x, y: (x * 2.0 + 1.0, y * 3.0 - 5.0)

    out = cells_to_stage(cells, to_stage)
    assert out[0]["stage_x_um"] == pytest.approx(21.0)
    assert out[0]["stage_y_um"] == pytest.approx(55.0)
    assert out[1]["stage_x_um"] == pytest.approx(1.0)
    assert out[1]["stage_y_um"] == pytest.approx(-5.0)
    # Without um_per_px there is no area_um2 key.
    assert "area_um2" not in out[0]

    with_um = cells_to_stage(cells, to_stage, um_per_px=0.5)
    assert with_um[0]["area_um2"] == pytest.approx(100 * 0.5 ** 2)
    assert with_um[1]["area_um2"] == pytest.approx(50 * 0.5 ** 2)

    # um_per_px == 0 is falsy -> no area_um2 (current behavior).
    zero_um = cells_to_stage(cells, to_stage, um_per_px=0)
    assert all("area_um2" not in c for c in zero_um)

    # Originals untouched.
    assert "stage_x_um" not in cells[0]
    assert "area_um2" not in cells[0]

# ==================================================================================================
# Segmentation tuning knobs — the app used exactly one (diameter) of Cellpose's many
# ==================================================================================================
#
# cellpose-SAM's eval() exposes flow_threshold, cellprob_threshold, normalize and min_size, and the
# runner passed none of them. Those are the levers that decide whether a faint or elongated cell is
# kept, which is the whole question when segmentation "misses a lot of cells".
#
# The contract that matters: a knob left unset must NOT be forwarded, so Cellpose's own default
# applies and today's behaviour is bit-for-bit unchanged until someone deliberately tunes it.

class _RecordingModel:
    def __init__(self):
        self.calls = []

    def eval(self, img, **kw):
        self.calls.append(kw)
        import numpy as _np
        return (_np.zeros((4, 4), dtype=_np.int32),)


def _runner_with(monkeypatch, **kw):
    """Build a runner over a recording stand-in for the Cellpose model."""
    from raman.imaging import segment_mosaic as sm
    model = _RecordingModel()

    class _FakeModels:
        CellposeModel = staticmethod(lambda **_kw: model)      # v4 shape: no `Cellpose` attribute

    import sys, types
    fake = types.ModuleType("cellpose.models")
    fake.CellposeModel = _FakeModels.CellposeModel
    monkeypatch.setitem(sys.modules, "cellpose.models", fake)
    monkeypatch.setitem(sys.modules, "cellpose", types.ModuleType("cellpose"))
    # The model cache is PROCESS-WIDE by design (one resident model, reused across runs), so a test
    # that does not clear it first would silently exercise a model built under another test's fake.
    sm.release_cellpose_model()
    run_seg, _gpu = sm.make_cellpose_runner(**kw)
    return run_seg, model


def test_unset_knobs_are_not_forwarded_so_cellpose_defaults_apply(monkeypatch):
    """An unset KNOB is still not forwarded, so cellpose's own default applies to each of them.

    ``niter`` is the ONE deliberate exception, added 2026-09-28: on an auto-diameter cellpose-SAM run
    cellpose uses a flat 200, which is a hard ceiling on cell EXTENT and was measured truncating every
    cell in Herb's 40x well at 348.4 px max-Feret. See
    :data:`~raman.imaging.segment_mosaic.AUTO_DIAMETER_NITER` for the measurement and for what it
    costs. This test previously asserted the no-argument call was byte-identical to cellpose's own, so
    it is the test that had to be changed to make that change — which is the point of it. Everything
    else about the call is still asserted exactly, so a SECOND silent addition fails here."""
    import numpy as np
    from raman.imaging import segment_mosaic as _sm
    run_seg, model = _runner_with(monkeypatch)
    run_seg(np.zeros((8, 8), dtype=np.float32))
    assert model.calls == [{"diameter": None, "niter": _sm.AUTO_DIAMETER_NITER}], model.calls


def test_each_knob_is_forwarded_when_set(monkeypatch):
    import numpy as np
    run_seg, model = _runner_with(monkeypatch, diameter=30.0, flow_threshold=0.7,
                                  cellprob_threshold=-1.5, normalize=False, min_size=40)
    run_seg(np.zeros((8, 8), dtype=np.float32))
    kw = model.calls[0]
    assert kw["diameter"] == 30.0
    assert kw["flow_threshold"] == 0.7
    assert kw["cellprob_threshold"] == -1.5
    assert kw["normalize"] is False
    assert kw["min_size"] == 40


def test_run_seg_passes_channel_axis_only_for_a_multichannel_image(monkeypatch):
    """A 2-D image keeps the plain call (byte-identical to today). A (H,W,C) image — the BF+FL combined
    input — must tell the model where the channel axis is, or the channels are mis-read as a Z stack."""
    import numpy as np
    run_seg, model = _runner_with(monkeypatch)
    run_seg(np.zeros((8, 8), dtype=np.float32))
    run_seg(np.zeros((8, 8, 2), dtype=np.float32))
    assert "channel_axis" not in model.calls[0], "a 2-D input keeps the plain call"
    assert model.calls[1].get("channel_axis") == 2, "a (H,W,C) input declares the channel axis"


def test_a_zero_cellprob_threshold_is_forwarded_not_treated_as_unset(monkeypatch):
    """0.0 IS Cellpose's default, but it is also a legitimate explicit choice — and it is falsy, which
    is exactly how a knob gets silently dropped."""
    import numpy as np
    run_seg, model = _runner_with(monkeypatch, cellprob_threshold=0.0)
    run_seg(np.zeros((8, 8), dtype=np.float32))
    assert model.calls[0]["cellprob_threshold"] == 0.0


def test_a_zero_flow_threshold_is_forwarded_not_treated_as_unset(monkeypatch):
    import numpy as np
    run_seg, model = _runner_with(monkeypatch, flow_threshold=0.0)
    run_seg(np.zeros((8, 8), dtype=np.float32))
    assert model.calls[0]["flow_threshold"] == 0.0


def test_model_defaults_are_per_model_with_a_safe_fallback():
    """Each model carries its own starting knobs (applied on a model switch); an unknown name falls back
    to cellpose-SAM's rather than raising, so a future model can't crash the switch handler."""
    from raman.imaging.segment_mosaic import MODEL_DEFAULTS, model_defaults
    for name in ("cpsam", "cyto3"):
        d = model_defaults(name)
        assert set(d) == {"flow_threshold", "cellprob_threshold", "diameter_px"}
        assert 0.0 <= d["flow_threshold"] <= 1.0 and -6.0 <= d["cellprob_threshold"] <= 6.0
    assert model_defaults("cyto3")["diameter_px"] == 0            # auto — cyto3 is diameter-sensitive
    assert model_defaults("no-such-model") is MODEL_DEFAULTS["cpsam"]   # forward-compatible fallback


def test_diameter_zero_still_means_auto(monkeypatch):
    import numpy as np
    run_seg, model = _runner_with(monkeypatch, diameter=0.0)
    run_seg(np.zeros((8, 8), dtype=np.float32))
    assert model.calls[0]["diameter"] is None, "0 is the app's 'auto' sentinel for diameter"


# ==================================================================================================
# (A) The auto diameter is estimated ONCE, not re-estimated on every tile
# ==================================================================================================
#
# The operator's "segmentation takes a really long time": with diameter=auto, cyto3 runs its
# style-based size model on EVERY block. Cellpose returns the diameter it estimated as the last element
# of eval()'s tuple; reusing that value for the rest of the mosaic skips the size model on all but the
# first cell-bearing tile. It does not change what Cellpose would have chosen — the estimate is taken
# from real cells and applied unchanged — it only stops paying for the same estimate N times.

def test_capture_auto_diameter_captures_a_plausible_estimate_from_a_cell_tile():
    from raman.imaging.segment_mosaic import _capture_auto_diameter
    masks = np.array([[0, 1], [1, 0]], np.int32)                   # this tile found a cell
    assert _capture_auto_diameter((masks, None, None, 42.0), None) == 42.0
    assert _capture_auto_diameter((masks, None, None, np.array([50.0])), None) == 50.0  # array form


def test_capture_auto_diameter_leaves_a_fixed_diameter_untouched():
    from raman.imaging.segment_mosaic import _capture_auto_diameter
    masks = np.array([[1]], np.int32)
    assert _capture_auto_diameter((masks, None, None, 42.0), 80.0) == 80.0  # operator- or already-set


def test_capture_auto_diameter_ignores_an_empty_tile():
    """An empty corner returns Cellpose's fallback default, not a measurement; capturing it would fix a
    wrong size onto the whole mosaic. Stay auto until a tile actually finds cells."""
    from raman.imaging.segment_mosaic import _capture_auto_diameter
    empty = np.zeros((4, 4), np.int32)
    assert _capture_auto_diameter((empty, None, None, 30.0), None) is None


def test_capture_auto_diameter_rejects_an_implausible_estimate():
    from raman.imaging.segment_mosaic import _capture_auto_diameter
    masks = np.array([[1]], np.int32)
    assert _capture_auto_diameter((masks, None, None, 2000.0), None) is None   # too big
    assert _capture_auto_diameter((masks, None, None, 1.0), None) is None      # too small


def test_capture_auto_diameter_stays_auto_when_no_diameter_is_returned():
    """cellpose-SAM returns a 3-tuple with no diameter — nothing to reuse, so it stays per-tile auto."""
    from raman.imaging.segment_mosaic import _capture_auto_diameter
    masks = np.array([[1]], np.int32)
    assert _capture_auto_diameter((masks, None, None), None) is None
    assert _capture_auto_diameter(masks, None) is None            # not even a tuple


class _RecordingV3Model:
    """A cyto3-shaped stand-in: eval() returns (masks, flows, styles, diams) and records the diameter it
    was called with, reporting a fixed estimate so the one-time reuse is observable."""

    def __init__(self, estimate=37.0, cells=True):
        self.calls = []
        self._estimate = estimate
        self._cells = cells

    def eval(self, img, **kw):
        self.calls.append(kw)
        masks = np.zeros((4, 4), np.int32)
        if self._cells:
            masks[1:3, 1:3] = 1
        return (masks, None, None, self._estimate)


def _v3_runner_with(monkeypatch, model, **kw):
    """Build a runner over a v3 (cyto3) recording model — the `Cellpose` attribute selects the v3 API."""
    from raman.imaging import segment_mosaic as sm
    import sys, types
    fake = types.ModuleType("cellpose.models")
    fake.Cellpose = lambda **_kw: model                           # presence of `Cellpose` ⇒ api == "v3"
    monkeypatch.setitem(sys.modules, "cellpose.models", fake)
    monkeypatch.setitem(sys.modules, "cellpose", types.ModuleType("cellpose"))
    sm.release_cellpose_model()
    run_seg, _gpu = sm.make_cellpose_runner(**kw)
    return run_seg


def test_auto_diameter_is_estimated_once_then_reused_across_tiles(monkeypatch):
    model = _RecordingV3Model(estimate=37.0, cells=True)
    run_seg = _v3_runner_with(monkeypatch, model, diameter=0.0)   # 0 == auto
    for _ in range(4):
        run_seg(np.zeros((8, 8), np.float32))
    diams = [c["diameter"] for c in model.calls]
    assert diams[0] is None, "the first tile still estimates (auto)"
    assert diams[1:] == [37.0, 37.0, 37.0], "later tiles reuse the estimate instead of re-estimating"


def test_an_explicit_diameter_is_never_overwritten_by_the_estimate(monkeypatch):
    model = _RecordingV3Model(estimate=37.0, cells=True)
    run_seg = _v3_runner_with(monkeypatch, model, diameter=80.0)  # operator set it in physical units
    for _ in range(3):
        run_seg(np.zeros((8, 8), np.float32))
    assert [c["diameter"] for c in model.calls] == [80.0, 80.0, 80.0]


def test_auto_diameter_keeps_estimating_until_a_tile_finds_cells(monkeypatch):
    """Empty leading tiles must not fix Cellpose's fallback default; auto continues until real cells."""
    model = _RecordingV3Model(estimate=30.0, cells=False)         # no cells in any tile
    run_seg = _v3_runner_with(monkeypatch, model, diameter=0.0)
    for _ in range(3):
        run_seg(np.zeros((8, 8), np.float32))
    assert [c["diameter"] for c in model.calls] == [None, None, None]


# ==================================================================================================
# The sensitivity ladder behind "Find More Cells"
# ==================================================================================================
#
# "Shape tolerance (flow)" and "Detection threshold" are Cellpose's names for real quantities, but a
# scientist at the bench has no way to know which direction helps or by how much. The ladder turns the
# two-knob space into one ordered question — "find more cells than that" — with each rung strictly
# more sensitive than the last, so repeated presses walk a defined path instead of wandering.

def test_the_first_rung_is_exactly_cellpose_defaults():
    """Rung 0 must be a no-op, or the button changes the result before it has been pressed."""
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS
    assert SENSITIVITY_STEPS[0]["flow_threshold"] == 0.4
    assert SENSITIVITY_STEPS[0]["cellprob_threshold"] == 0.0


def test_every_rung_is_strictly_more_sensitive_than_the_one_before():
    """Cellpose finds more when flow_threshold RISES and cellprob_threshold FALLS. A rung that moved
    either the other way would quietly find fewer cells on a button labelled 'find more'."""
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS
    for prev, cur in zip(SENSITIVITY_STEPS, SENSITIVITY_STEPS[1:]):
        assert cur["flow_threshold"] >= prev["flow_threshold"]
        assert cur["cellprob_threshold"] <= prev["cellprob_threshold"]
        assert (cur["flow_threshold"] > prev["flow_threshold"]
                or cur["cellprob_threshold"] < prev["cellprob_threshold"]), "a rung that changes nothing"


def test_the_ladder_is_bounded_and_stays_inside_cellpose_ranges():
    """It has to end. Past a point, lowering the threshold only adds debris, and a button that keeps
    promising more cells would be lying. The ceiling here was raised from 6 rungs to 8 when the ladder
    was extended to Cellpose's documented floor of -6 — the END is what this pins, not the length."""
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS
    assert 2 <= len(SENSITIVITY_STEPS) <= 8
    for s in SENSITIVITY_STEPS:
        assert 0.0 <= s["flow_threshold"] <= 1.0
        assert -6.0 <= s["cellprob_threshold"] <= 6.0


def test_next_step_from_the_defaults_is_the_second_rung():
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS, next_sensitivity_step
    idx, vals = next_sensitivity_step(0.4, 0.0)
    assert idx == 1 and vals == SENSITIVITY_STEPS[1]


def test_next_step_walks_the_ladder_one_rung_at_a_time():
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS, next_sensitivity_step
    flow, prob, seen = 0.4, 0.0, []
    while True:
        nxt = next_sensitivity_step(flow, prob)
        if nxt is None:
            break
        idx, vals = nxt
        seen.append(idx)
        flow, prob = vals["flow_threshold"], vals["cellprob_threshold"]
    assert seen == list(range(1, len(SENSITIVITY_STEPS))), seen


def test_the_top_rung_reports_no_further_step():
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS, next_sensitivity_step
    top = SENSITIVITY_STEPS[-1]
    assert next_sensitivity_step(top["flow_threshold"], top["cellprob_threshold"]) is None


def test_settings_beyond_the_top_rung_also_report_no_further_step():
    """Hand-tuned past the ladder: the button must not walk the operator BACKWARDS to a less sensitive
    rung than the one they chose themselves.

    The example used to be (1.0, -5.0), which is now rung 5 of the extended ladder rather than past
    it. Past the floor is past -6.
    """
    from raman.imaging.segment_mosaic import next_sensitivity_step
    assert next_sensitivity_step(1.0, -7.0) is None


def test_custom_settings_resume_at_the_first_genuinely_more_sensitive_rung():
    """Hand-tuned to somewhere mid-ladder: the next press must move FORWARD from there, not restart."""
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS, next_sensitivity_step
    mid = SENSITIVITY_STEPS[1]
    idx, vals = next_sensitivity_step(mid["flow_threshold"], mid["cellprob_threshold"])
    assert idx == 2
    # ...and from a setting more sensitive on one knob only, the next rung must beat it on BOTH.
    idx2, vals2 = next_sensitivity_step(0.4, -1.5)
    assert vals2["flow_threshold"] >= 0.4 and vals2["cellprob_threshold"] <= -1.5


def test_each_rung_has_plain_language_for_the_operator():
    """The button exists because 'flow threshold' means nothing at a bench."""
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS
    for s in SENSITIVITY_STEPS:
        assert s.get("label") and not any(t in s["label"].lower()
                                          for t in ("flow", "cellprob", "threshold"))


# ==================================================================================================
# GPU memory: the model was rebuilt per run, and the block estimate was optimistic
# ==================================================================================================
#
# MEASURED on the operator's card (24 GiB), 2026-07-27, after a crash on a second "Find More Cells"
# press. Three things stacked:
#   * every segmentation built a NEW CellposeModel and the old one stayed resident in the worker
#     closure — 3 runs consumed 4.25 GiB where one consumes 3.25 (~0.5 GiB leaked per run);
#   * a 1536x1536 block peaked at 971 bytes/px at Cellpose's defaults and 1216 bytes/px at the top
#     sensitivity rung — against a K of 700 the estimator assumed;
#   * so the block chosen from free VRAM was too big, and got bigger relative to the truth exactly as
#     sensitivity rose.

def test_the_measured_bytes_per_pixel_is_not_the_old_optimistic_700():
    from raman.imaging.segment_mosaic import BYTES_PER_BLOCK_PX
    assert BYTES_PER_BLOCK_PX >= 971, (
        "a 1536x1536 block measured 971 bytes/px at Cellpose defaults; an estimate below that plans "
        "blocks the card cannot hold")


def test_higher_sensitivity_reserves_more_memory_per_pixel():
    """A lower threshold puts more pixels above it, so mask reconstruction allocates more: measured
    971 -> 1216 bytes/px between the default and the top rung."""
    from raman.imaging.segment_mosaic import bytes_per_block_px
    at_default = bytes_per_block_px(0.0)
    at_top = bytes_per_block_px(-3.0)
    assert at_top > at_default
    assert at_top / at_default >= 1.2, "the measured ratio was 1216/971 = 1.25"


def test_the_memory_estimate_is_monotonic_in_sensitivity():
    from raman.imaging.segment_mosaic import bytes_per_block_px
    vals = [bytes_per_block_px(t) for t in (0.0, -1.0, -2.0, -3.0)]
    assert vals == sorted(vals), "reserving LESS as sensitivity rises is backwards"


def test_a_raised_threshold_never_reserves_less_than_the_default():
    """Above 0 there are fewer masks, but the weights and workspace still dominate — going below the
    measured default would re-introduce the crash from the other side."""
    from raman.imaging.segment_mosaic import BYTES_PER_BLOCK_PX, bytes_per_block_px
    assert bytes_per_block_px(3.0) >= BYTES_PER_BLOCK_PX


def test_choose_block_size_shrinks_the_block_as_sensitivity_rises():
    from raman.imaging.segment_mosaic import choose_block_size
    free = 8 * 2 ** 30
    default = choose_block_size(20000, 20000, True, free, cellprob_threshold=0.0)
    sensitive = choose_block_size(20000, 20000, True, free, cellprob_threshold=-3.0)
    assert sensitive < default, "a more sensitive run needs a smaller block, not the same one"


def test_choose_block_size_is_unchanged_on_cpu():
    """The CPU path has no VRAM ceiling to plan against; only the GPU branch uses the estimate."""
    from raman.imaging.segment_mosaic import choose_block_size
    assert (choose_block_size(20000, 20000, False, None, cellprob_threshold=0.0)
            == choose_block_size(20000, 20000, False, None, cellprob_threshold=-3.0))


def test_the_model_is_reused_across_runners_rather_than_rebuilt(monkeypatch):
    """The leak: each run built a new model and the previous stayed resident in the worker closure.
    Construction is also seconds long, so reuse is faster as well as safer."""
    from raman.imaging import segment_mosaic as sm
    import sys, types
    built = []

    class _M:
        def eval(self, img, **kw):
            import numpy as _np
            return (_np.zeros((4, 4), dtype=_np.int32),)

    fake = types.ModuleType("cellpose.models")
    fake.CellposeModel = lambda **kw: (built.append(kw), _M())[1]
    monkeypatch.setitem(sys.modules, "cellpose.models", fake)
    monkeypatch.setitem(sys.modules, "cellpose", types.ModuleType("cellpose"))
    sm.release_cellpose_model()                      # start from a known-empty cache
    sm.make_cellpose_runner(0.0)
    sm.make_cellpose_runner(0.0, cellprob_threshold=-2.0)
    sm.make_cellpose_runner(30.0, flow_threshold=0.8)
    assert len(built) == 1, f"a model was rebuilt per run ({len(built)} built)"
    sm.release_cellpose_model()


def test_releasing_the_model_lets_the_next_run_rebuild_it(monkeypatch):
    """The cache must be droppable — a GPU left in a bad state has to be recoverable without a
    restart."""
    from raman.imaging import segment_mosaic as sm
    import sys, types
    built = []

    class _M:
        def eval(self, img, **kw):
            import numpy as _np
            return (_np.zeros((4, 4), dtype=_np.int32),)

    fake = types.ModuleType("cellpose.models")
    fake.CellposeModel = lambda **kw: (built.append(kw), _M())[1]
    monkeypatch.setitem(sys.modules, "cellpose.models", fake)
    monkeypatch.setitem(sys.modules, "cellpose", types.ModuleType("cellpose"))
    sm.release_cellpose_model()
    sm.make_cellpose_runner(0.0)
    sm.release_cellpose_model()
    sm.make_cellpose_runner(0.0)
    assert len(built) == 2
    sm.release_cellpose_model()


# --- sparse-invariant checks --------------------------------------------------------------------

def _stand_in_cellpose(monkeypatch, api, gpu=False):
    """Put a stand-in ``cellpose`` package in ``sys.modules`` and return what it records.

    The stand-in model notes whether torch's sparse invariant checks are on at the two moments that
    matter: when it is BUILT (``seen["build"]``) and each time it SEGMENTS (``seen["eval"]``). ``api``
    picks the shape: ``"v4"`` has ``CellposeModel`` only, as cellpose 4 does, and ``"v3"`` has
    ``Cellpose`` as well, as cellpose 3 does. Each mask is a 4x4 block of zeros.

    ``gpu`` is the answer that both ``cellpose.core.use_gpu()`` and ``torch.cuda.is_available()`` give,
    so the device is the same on every machine. Without the second, checks that came on only when torch
    saw a GPU (or only when it saw none) would pass on one kind of machine and fail only on the other;
    a seeded defect of the first kind passed here, on a machine with a GPU, and would have failed only
    on CI, which has none. Shared with the test of the command line's own Cellpose build in
    ``raman/targeting/test_targeted_acquisition.py``."""
    import sys, types
    import numpy as _np
    import torch
    monkeypatch.setattr(torch.cuda, "is_available", lambda: gpu)
    checks = torch.sparse.check_sparse_tensor_invariants
    seen = {"build": [], "eval": []}

    class _M:
        def eval(self, img, **kw):
            seen["eval"].append(checks.is_enabled())
            return (_np.zeros((4, 4), dtype=_np.int32),)

    def _build(**kw):
        seen["build"].append(checks.is_enabled())
        return _M()

    models = types.ModuleType("cellpose.models")
    models.CellposeModel = _build
    if api == "v3":
        models.Cellpose = _build                       # cellpose 3 has both; 4 has no `Cellpose`
    core = types.ModuleType("cellpose.core")
    core.use_gpu = lambda: gpu                         # the same device on every machine
    pkg = types.ModuleType("cellpose")
    pkg.models, pkg.core = models, core
    for name, mod in (("cellpose", pkg), ("cellpose.models", models), ("cellpose.core", core)):
        monkeypatch.setitem(sys.modules, name, mod)
    return seen


@pytest.mark.parametrize("gpu", [False, True], ids=["no GPU", "GPU"])
@pytest.mark.parametrize("api", ["v3", "v4"])
def test_segmentation_enables_torch_sparse_invariant_checks(monkeypatch, api, gpu):
    """Cellpose reconstructs masks through a torch sparse COO tensor built with invariant checks
    DISABLED — it warns on every single run that this causes memory errors and SEGFAULTs when an
    invariant is violated. On GPU a bad index is an illegal memory access inside a kernel: it is
    asynchronous, it surfaces at an unrelated synchronisation point, and it ends the process with no
    Python traceback. That is the signature of the crash reported 2026-07-27, which logged nothing at
    all — not even faulthandler's "Fatal Python error".

    Enabling the checks converts that native death into a catchable Python error. MEASURED cost on
    the operator's real A5 brightfield: 34.6s -> 35.8s (3.5%), with identical output (6059 cells
    either way). Cheap enough that the trade is not close.

    Real torch, stand-in Cellpose. The stand-in records the state of the checks at the two moments
    that matter, when the model is BUILT and when it SEGMENTS, because checks switched on only after
    the build, or switched back off before ``eval`` (``check_sparse_tensor_invariants`` is also a
    context manager that restores the old state on exit), would pass a test that looks only at the
    end. A runner segments many blocks, so it is called twice. A second run, which reuses the cached
    model and builds nothing, must turn the checks on too. Both API shapes are covered: cellpose 4
    (``CellposeModel`` only) and cellpose 3 (``Cellpose`` as well), which the cyto3 side environment
    runs through this same function. So are both devices, as ``_stand_in_cellpose`` explains.

    Until 2026-11-09 this test built the REAL model. Wherever the ``cpsam`` weights are not already in
    cellpose's model folder (``~/.cellpose/models`` or ``CELLPOSE_LOCAL_MODELS_PATH``; every CI runner),
    that fetched all 1.23 GB from huggingface.co, and on 2026-11-05 and 2026-11-09 the download
    outran the 120 s per-test limit in all three CI jobs and turned main red. What is under test is
    this module's ordering, not Cellpose.
    """
    torch = pytest.importorskip("torch")
    import numpy as _np
    from raman.imaging import segment_mosaic as sm
    checks = torch.sparse.check_sparse_tensor_invariants
    seen = _stand_in_cellpose(monkeypatch, api, gpu)

    tile = _np.zeros((4, 4), dtype=_np.uint16)
    was = checks.is_enabled()
    sm.release_cellpose_model()                        # empty cache, so the first run BUILDS
    try:
        checks.disable()
        run_seg, _gpu = sm.make_cellpose_runner(0.0)
        assert seen["build"] == [True], (
            "the Cellpose model was built with sparse invariant checks off; they must be on before "
            "any Cellpose work, since off is the documented SEGFAULT path")
        run_seg(tile)
        run_seg(tile)
        assert seen["eval"] == [True, True], (
            "segmentation ran with sparse invariant checks off; that is the documented SEGFAULT path")

        checks.disable()
        run_again, _gpu = sm.make_cellpose_runner(0.0)
        run_again(tile)
        assert seen == {"build": [True], "eval": [True, True, True]}, (
            f"a run on the cached model must turn the checks on too, not only the run that builds "
            f"it: {seen}")
    finally:
        sm.release_cellpose_model()
        (checks.enable if was else checks.disable)()


#: Every function under ``src`` that builds a Cellpose model, as (path under src, function). The test
#: below finds them and holds each to turning the sparse checks on first.
_CELLPOSE_BUILDERS = {
    # The app's segmentation, and the cyto3 side environment, which runs this same function.
    ("raman/imaging/segment_mosaic.py", "make_cellpose_runner"),
    # The command line (`python -m raman.targeting.targeted_acquisition`), which builds its own; the
    # real-image test in src/test_targeting_integration.py runs Cellpose through it.
    ("raman/targeting/targeted_acquisition.py", "_run_cellpose"),
}

#: Cellpose's model classes in cellpose 3 and 4 whose ``eval`` can make masks, which is where the sparse
#: tensor is built. That includes cellpose 3's ``SizeModel``, whose ``eval`` segments in order to
#: measure the diameter.
_CELLPOSE_MODEL_CLASSES = {"Cellpose", "CellposeModel", "CellposeDenoiseModel", "SizeModel"}


def _name_of(node):
    """``CellposeModel`` for ``models.CellposeModel`` and for a bare ``CellposeModel``, else None."""
    import ast
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else None


def _called_name(call):
    """``CellposeModel`` for ``models.CellposeModel(...)`` and for a bare ``CellposeModel(...)``."""
    return _name_of(call.func)


def _uses_a_model_class(node, calls_only):
    """Whether ``node`` uses one of Cellpose's model classes. In app code any read of the name counts:
    ``cls = models.Cellpose if v3 else models.CellposeModel`` builds through ``cls(...)``, a call the
    class name is not part of. In a test only a call counts, because tests assign the names to
    stand-ins all the time (``fake.CellposeModel = _FakeModels.CellposeModel``)."""
    import ast
    if calls_only:
        return isinstance(node, ast.Call) and _called_name(node) in _CELLPOSE_MODEL_CLASSES
    return _name_of(node) in _CELLPOSE_MODEL_CLASSES and isinstance(node.ctx, ast.Load)


def _own_nodes(scope):
    """Every node in ``scope``'s own body: the functions and classes defined inside it are scopes of
    their own and are not entered."""
    import ast
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(node))


def test_every_cellpose_build_under_src_turns_on_the_sparse_checks_first():
    """A static tripwire for the guarantee above: every function under ``src`` that builds a Cellpose
    model calls ``_enable_sparse_invariant_checks()`` earlier in its own body.

    The behavioural test above covers ``make_cellpose_runner`` only. Until 2026-11-10 two other places
    built a model with the checks off: the command line in ``targeted_acquisition``, and the real-image
    test ``src/test_targeting_integration.py``, which held a copy of the command line's code. Both were
    found by reading, not by any test. This scans every ``.py`` under ``src``, tests included. In app
    code any read of a model class's name counts as a build, so a class held in a variable and called
    later is seen; in a test only a call to one counts, since tests assign them to stand-ins.

    It does not see a class reached through ``getattr`` or a string, a name imported under an alias
    (``from cellpose.models import CellposeModel as CM``), or code outside ``src``. It reads line order,
    not control flow, so a guard under a condition that is false at run time still satisfies it. So it is
    a tripwire and not a proof; the behavioural tests (above, and in
    ``raman/targeting/test_targeted_acquisition.py``) are the proof. If it goes red, call
    ``segment_mosaic._enable_sparse_invariant_checks()`` before the build, record the function in
    ``_CELLPOSE_BUILDERS``, and give it a behavioural test with ``_stand_in_cellpose``."""
    import ast
    import os
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))    # src
    found, unguarded = set(), []
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            in_a_test = name.startswith("test_")
            for scope in ast.walk(tree):
                if not isinstance(scope, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                own = list(_own_nodes(scope))
                builds = [n.lineno for n in own if _uses_a_model_class(n, calls_only=in_a_test)]
                if not builds:
                    continue
                where = getattr(scope, "name", "<module>")
                found.add((rel, where))
                guards = [n.lineno for n in own
                          if isinstance(n, ast.Call) and _called_name(n) == "_enable_sparse_invariant_checks"]
                if not guards or min(guards) >= min(builds):
                    unguarded.append(f"{rel}:{min(builds)} in {where}")

    assert not unguarded, (
        "a Cellpose model is built before _enable_sparse_invariant_checks() has run in the same "
        f"function, which is the documented SEGFAULT path: {unguarded}")
    new, gone = sorted(found - _CELLPOSE_BUILDERS), sorted(_CELLPOSE_BUILDERS - found)
    assert not new, (
        f"new Cellpose builders, not yet recorded: {new}. Each turns the sparse checks on first (the "
        "assert above holds); record it in _CELLPOSE_BUILDERS and give it a behavioural test")
    assert not gone, (
        f"recorded Cellpose builders that no longer build one where recorded: {gone}. If one was "
        "renamed or moved, update its entry; delete an entry only if that code no longer builds a model")


# --- run_segmentation_job: the whole off-thread body, Qt-free ------------------------------------
#
# Extracted from the napari thread_worker generator so segmentation could move onto the project's own
# qt_worker.run_task like every other background job. Being Qt-free, the order of operations that
# matters for crash diagnosis is testable without a GPU, a window, or a thread.

def _fake_runner(_img):
    """Stand-in for Cellpose: label two blobs so a block yields cells."""
    import numpy as _np
    m = _np.zeros(_img.shape[:2], dtype=_np.int32)
    m[2:8, 2:8] = 1
    return m


def _job_env(monkeypatch, n_px=64, block=32):
    import numpy as _np
    from raman.imaging import segment_mosaic as sm
    monkeypatch.setattr(sm, "make_cellpose_runner", lambda d, **k: (_fake_runner, False))
    monkeypatch.setattr(sm, "gpu_free_bytes", lambda: None)
    monkeypatch.setattr(sm, "autotune_block", lambda *a, **k: block)
    img = _np.zeros((n_px, n_px), dtype=_np.uint16)
    return sm, sm.make_array_reader(img), n_px, n_px


def test_run_segmentation_job_calls_on_start_before_loading_the_model(monkeypatch):
    """THE crash-diagnosis guard. The 2026-07-27 fatal thread-state error struck INSIDE
    make_cellpose_runner. A breadcrumb written after it records nothing about the run that died, which
    is exactly how one earlier crash was misread. on_start must fire first, always."""
    sm, read_block, W, H = _job_env(monkeypatch)
    seen = []
    monkeypatch.setattr(sm, "make_cellpose_runner",
                        lambda d, **k: (seen.append("model"), (_fake_runner, False))[1])
    sm.run_segmentation_job(read_block, W, H, diameter=0, knobs={}, margin=8,
                            on_start=lambda: seen.append("start"))
    assert seen[0] == "start", seen
    assert "model" in seen, seen


def test_run_segmentation_job_reports_the_plan_before_any_block(monkeypatch):
    """The block size / GPU / free-VRAM line replaces the old sentinel yield; it must arrive before
    the first block, because it is what a crash mid-run is diagnosed from."""
    sm, read_block, W, H = _job_env(monkeypatch)
    events = []
    sm.run_segmentation_job(read_block, W, H, diameter=0, knobs={}, margin=8,
                            on_plan=lambda blk, gpu, vram: events.append(("plan", blk)),
                            progress=lambda d, t: events.append(("progress", d, t)))
    assert events[0][0] == "plan", events[:3]
    assert any(e[0] == "progress" for e in events), events


def test_run_segmentation_job_returns_cells(monkeypatch):
    sm, read_block, W, H = _job_env(monkeypatch)
    cells = sm.run_segmentation_job(read_block, W, H, diameter=0, knobs={}, margin=8)
    assert cells is not sm.CANCELLED
    assert isinstance(cells, list) and cells


def test_run_segmentation_job_stops_at_a_block_boundary_when_cancelled(monkeypatch):
    """Cancellation is cooperative and must be observed BETWEEN blocks, not by killing a thread mid
    CUDA call."""
    sm, read_block, W, H = _job_env(monkeypatch)
    seen = []
    out = sm.run_segmentation_job(
        read_block, W, H, diameter=0, knobs={}, margin=8,
        progress=lambda d, t: seen.append(d),
        is_cancelled=lambda: len(seen) >= 1)          # cancel after the first block
    assert out is sm.CANCELLED, out
    assert len(seen) < 9, f"kept going after cancel: {seen}"


def test_run_segmentation_job_can_be_cancelled_before_the_model_loads(monkeypatch):
    """The model load is seconds long; a cancel during it must not be ignored until it finishes."""
    sm, read_block, W, H = _job_env(monkeypatch)
    loaded = []
    monkeypatch.setattr(sm, "make_cellpose_runner",
                        lambda d, **k: (loaded.append(1), (_fake_runner, False))[1])
    out = sm.run_segmentation_job(read_block, W, H, diameter=0, knobs={}, margin=8,
                                  is_cancelled=lambda: True)
    assert out is sm.CANCELLED
    assert not loaded, "loaded the model despite being cancelled first"


def test_the_cancelled_sentinel_is_legible_if_it_ever_leaks():
    """It can only reach a cell list through a bug, and 'CANCELLED' in a traceback beats
    '<object object at 0x...>'."""
    from raman.imaging.segment_mosaic import CANCELLED
    assert "CANCEL" in repr(CANCELLED).upper()


# --- the sensitivity ladder reaches Cellpose's floor ----------------------------------------------

def test_the_ladder_runs_all_the_way_to_cellposes_documented_floor():
    """The operator ran out of rungs at -3.0 and the button simply went grey. Cellpose's own tooltip
    documents cellprob_threshold's usable range as (-6, 6), so -3 was leaving most of the range
    unused. MEASURED on the real A5 well: -3 -> -6 takes 9941 cells to 18558."""
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS
    assert SENSITIVITY_STEPS[-1]["cellprob_threshold"] == -6.0, "the ladder stops short of the floor"


def test_every_rung_is_strictly_more_sensitive_than_the_last():
    """A rung that relaxes one knob while tightening the other is not 'more cells', and
    next_sensitivity_step would either skip it or walk backwards."""
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS
    for a, b in zip(SENSITIVITY_STEPS, SENSITIVITY_STEPS[1:]):
        assert b["flow_threshold"] >= a["flow_threshold"], (a, b)
        assert b["cellprob_threshold"] <= a["cellprob_threshold"], (a, b)
        assert (b["flow_threshold"] > a["flow_threshold"]
                or b["cellprob_threshold"] < a["cellprob_threshold"]), f"{a} and {b} are the same rung"


def test_pressing_from_every_rung_advances_until_the_floor():
    """The whole point of the button: from ANY rung there is a next one, until the floor. A gap here
    is a button that stops working halfway up for no reason the operator can see."""
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS, next_sensitivity_step
    for i, step in enumerate(SENSITIVITY_STEPS[:-1]):
        nxt = next_sensitivity_step(step["flow_threshold"], step["cellprob_threshold"])
        assert nxt is not None, f"rung {i} ({step['label']}) is a dead end"
        assert nxt[0] == i + 1, f"rung {i} skipped to {nxt[0]}"
    last = SENSITIVITY_STEPS[-1]
    assert next_sensitivity_step(last["flow_threshold"], last["cellprob_threshold"]) is None


def test_the_rungs_past_the_measured_cliff_warn_about_debris():
    """MEASURED: -4 -> -5 takes objects under 100 px from 4.7% to 22.5% of the total. Recall bought at
    that price is a scientific choice, not a free win, and the label is where the operator learns it
    before pressing rather than after."""
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS
    for step in SENSITIVITY_STEPS:
        if step["cellprob_threshold"] <= -5.0:
            low = step["label"].lower()
            assert any(w in low for w in ("debris", "under 100", "1 object in", "check")), (
                f"rung {step['cellprob_threshold']} promises more cells without saying what else "
                f"arrives: {step['label']!r}")


def test_the_exhausted_hint_names_the_lever_that_is_left():
    """'You are at the maximum' with no next step is a dead end. The detection threshold really is
    spent at -6; the diameter is not."""
    from raman.imaging.segment_mosaic import LADDER_EXHAUSTED_HINT
    assert "diameter" in LADDER_EXHAUSTED_HINT.lower()
    assert "-6" in LADDER_EXHAUSTED_HINT


# --- stepping BACK down the ladder ----------------------------------------------------------------

def test_previous_step_walks_the_ladder_back_one_rung_at_a_time():
    """The mirror of next_sensitivity_step. Going up is easy to undo only if going down is defined —
    an operator who pressed one rung too far should not have to work out which two numbers to retype."""
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS, prev_sensitivity_step
    for i, step in enumerate(SENSITIVITY_STEPS):
        if i == 0:
            continue
        prev = prev_sensitivity_step(step["flow_threshold"], step["cellprob_threshold"])
        assert prev is not None, f"rung {i} ({step['label']}) cannot be undone"
        assert prev[0] == i - 1, f"rung {i} stepped back to {prev[0]}, not {i - 1}"


def test_there_is_nothing_below_cellposes_own_defaults():
    """Rung 0 IS Cellpose's default. Going below it would be inventing a setting less sensitive than
    the tool ships with, which is not what "fewer" means here."""
    from raman.imaging.segment_mosaic import SENSITIVITY_STEPS, prev_sensitivity_step
    base = SENSITIVITY_STEPS[0]
    assert prev_sensitivity_step(base["flow_threshold"], base["cellprob_threshold"]) is None


def test_stepping_back_from_hand_tuned_settings_lands_below_them():
    """Hand-tuned between rungs: stepping back must go DOWN from where they are, never up."""
    from raman.imaging.segment_mosaic import prev_sensitivity_step
    got = prev_sensitivity_step(0.85, -3.5)
    assert got is not None
    _idx, step = got
    assert step["flow_threshold"] <= 0.85 and step["cellprob_threshold"] >= -3.5
    assert step["flow_threshold"] < 0.85 or step["cellprob_threshold"] > -3.5


def test_up_then_down_returns_to_the_same_rung():
    """The two must compose, or the buttons disagree about where the operator is."""
    from raman.imaging.segment_mosaic import (SENSITIVITY_STEPS, next_sensitivity_step,
                                              prev_sensitivity_step)
    for i, step in enumerate(SENSITIVITY_STEPS[:-1]):
        up = next_sensitivity_step(step["flow_threshold"], step["cellprob_threshold"])
        back = prev_sensitivity_step(up[1]["flow_threshold"], up[1]["cellprob_threshold"])
        assert back is not None and back[0] == i, f"rung {i} did not survive a round trip"


# --------------------------------------------------------------------------- #
# run_segmentation_by_regions -- segment each coverslip on its OWN crop, then
# combine into one slide-frame list. The per-coverslip segmentation itself is
# stubbed (monkeypatched run_segmentation_job); we test the orchestration:
# crop isolation, per-crop enhancement, coordinate combine, cancel, on_region.
# --------------------------------------------------------------------------- #
def _tagged_image():
    """A 100x400 image with a distinct bright value painted inside each of two coverslip regions, so a
    stub segmenter can prove it only ever saw one region's crop."""
    img = np.zeros((100, 400), np.uint16)
    img[10:20, 10:20] = 111       # inside region A2 (x 0..100)
    img[10:20, 210:220] = 222     # inside region A4 (x 200..300)
    return img, {"A2": (0, 0, 100, 100), "A4": (200, 0, 100, 100)}


def test_run_segmentation_by_regions_isolates_each_crop_and_combines(monkeypatch):
    from raman.imaging import segment_mosaic as sm
    img, regions = _tagged_image()
    saw = []

    def fake_job(read_block, W, H, **kw):
        crop = read_block(0, 0, W, H)
        saw.append((W, H, int(crop.max())))
        return [{"id": 1, "x": 5.0, "y": 5.0, "area_px": 10, "outline": [[5.0, 5.0]]}]

    monkeypatch.setattr(sm, "run_segmentation_job", fake_job)
    done = []
    out = sm.run_segmentation_by_regions(
        img, regions, diameter=0, knobs={}, margin=128,
        on_region=lambda w, i, n, c: done.append((w, i, n, c)))

    assert len(out) == 2
    assert sorted((c["x"], c["y"]) for c in out) == [(5.0, 5.0), (205.0, 5.0)]
    assert [c["id"] for c in out] == [1, 2]                      # renumbered across coverslips
    assert {s[2] for s in saw} == {111, 222}                     # each pass saw ONLY its coverslip
    assert all((s[0], s[1]) == (100, 100) for s in saw)          # and only that crop's size
    assert done == [("A2", 1, 2, 1), ("A4", 2, 2, 1)]           # per-coverslip count reported


def test_run_segmentation_by_regions_enhances_each_crop(monkeypatch):
    from raman.imaging import segment_mosaic as sm
    img, regions = _tagged_image()
    maxes = []
    monkeypatch.setattr(sm, "run_segmentation_job",
                        lambda read_block, W, H, **kw: maxes.append(int(read_block(0, 0, W, H).max())) or [])
    sm.run_segmentation_by_regions(img, regions, diameter=0, knobs={}, margin=128,
                                   enhance=lambda a: (a.astype(np.uint16) * 2))
    assert sorted(maxes) == [222, 444]                           # each crop enhanced before segmenting


def test_run_segmentation_by_regions_propagates_cancel(monkeypatch):
    from raman.imaging import segment_mosaic as sm
    img, regions = _tagged_image()
    monkeypatch.setattr(sm, "run_segmentation_job", lambda *a, **k: sm.CANCELLED)
    assert sm.run_segmentation_by_regions(img, regions, diameter=0, knobs={}, margin=128) is sm.CANCELLED


def test_run_segmentation_by_regions_checks_cancel_before_each_coverslip(monkeypatch):
    """A cancel that arrives between coverslips stops the run WITHOUT segmenting the next one."""
    from raman.imaging import segment_mosaic as sm
    img, regions = _tagged_image()
    calls = {"n": 0}

    def fake_job(read_block, W, H, **kw):
        calls["n"] += 1
        return []

    monkeypatch.setattr(sm, "run_segmentation_job", fake_job)
    # cancelled from the very start -> not one coverslip is segmented
    out = sm.run_segmentation_by_regions(img, regions, diameter=0, knobs={}, margin=128,
                                         is_cancelled=lambda: True)
    assert out is sm.CANCELLED and calls["n"] == 0


def _circle_slide():
    """A 200x600 slide with two CIRCLE wells lying wholly inside the frame, so each stored box is
    exactly its circle's bounding box, and a bright mark in A1's box CORNER — inside the box, outside
    the disc. NOT clipped: box origin and circle origin coincide here, so a driver that shifted by
    the wrong one would pass. :func:`_clipped_circle_slide` is the clipped case."""
    img = np.zeros((200, 600), np.uint16)
    img[5:10, 5:10] = 111                                   # A1's box corner, outside A1's circle
    shapes = {"A1": {"kind": "circle", "cx": 100.0, "cy": 100.0, "r": 95.0},
              "A2": {"kind": "circle", "cx": 400.0, "cy": 100.0, "r": 95.0}}
    regions = {"A1": (5, 5, 190, 190), "A2": (305, 5, 190, 190)}
    return img, regions, shapes


def test_run_segmentation_by_regions_drops_detections_outside_the_CIRCLE(monkeypatch):
    """Out-of-circle detections are outside the sample by construction — the box's corner is PDMS.
    Kept, they would be counted, targeted and measured as cells of that well."""
    from raman.imaging import segment_mosaic as sm
    img, regions, shapes = _circle_slide()

    def fake_job(read_block, W, H, **kw):
        # region-local: one at the crop's centre (inside the disc), one in its corner (outside).
        return [{"id": 1, "x": 95.0, "y": 95.0, "area_px": 50, "outline": [[95.0, 95.0]]},
                {"id": 2, "x": 2.0, "y": 2.0, "area_px": 50, "outline": [[2.0, 2.0]]}]

    monkeypatch.setattr(sm, "run_segmentation_job", fake_job)
    dropped = []
    out = sm.run_segmentation_by_regions(
        img, regions, shapes=shapes, diameter=90, knobs={}, margin=128,
        on_dropped=lambda w, n: dropped.append((w, n)))
    assert [(c["x"], c["y"]) for c in out] == [(100.0, 100.0), (400.0, 100.0)], \
        "only the in-circle detection of each well survives, in PARENT coordinates"
    assert [c["id"] for c in out] == [1, 2], "renumbered into one slide-frame sequence"
    assert dropped == [("A1", 1), ("A2", 1)], "the operator is told how many were dropped, per well"


def test_run_segmentation_by_regions_with_no_shapes_keeps_every_detection(monkeypatch):
    """CONTROL: the coverslip path is untouched. Without it, a green test above could be a driver
    that had simply stopped returning cells."""
    from raman.imaging import segment_mosaic as sm
    img, regions, _shapes = _circle_slide()
    monkeypatch.setattr(sm, "run_segmentation_job", lambda read_block, W, H, **kw: [
        {"id": 1, "x": 95.0, "y": 95.0, "area_px": 50, "outline": [[95.0, 95.0]]},
        {"id": 2, "x": 2.0, "y": 2.0, "area_px": 50, "outline": [[2.0, 2.0]]}])
    out = sm.run_segmentation_by_regions(img, regions, diameter=0, knobs={}, margin=128)
    assert len(out) == 4


def _clipped_circle_slide():
    """A 200x600 slide with two CIRCLE wells that run OFF the frame, each stored box clipped to it —
    as 5 of the 18 wells on the real slide are. A1 runs off the LEFT edge, A2 off the TOP, so the box
    origin differs from the circle's own origin (cx - r, cy - r) on each axis in turn:

        A1  circle (60, 100) r 95  ->  bounding box (-35, 5, 190, 190)  ->  stored (0, 5, 155, 190)
        A2  circle (400, 60) r 95  ->  bounding box (305, -35, 190, 190) ->  stored (305, 0, 190, 155)

    Each well's crop carries a distinct tag (111 / 222) inside its disc, so a stub segmenter can tell
    which well it was handed. Per well, two detections in PARENT coordinates: one inside the disc
    near the clipped edge, and one in the box corner, outside the disc. Both are placed so that a
    circle shifted by its own origin instead of the box's reverses the verdict: the near-edge cell
    falls outside that wrong circle and the corner cell inside it."""
    img = np.zeros((200, 600), np.uint16)
    img[95:100, 55:60] = 111                                 # inside A1's disc
    img[55:60, 395:400] = 222                                # inside A2's disc
    shapes = {"A1": {"kind": "circle", "cx": 60.0, "cy": 100.0, "r": 95.0},
              "A2": {"kind": "circle", "cx": 400.0, "cy": 60.0, "r": 95.0}}
    regions = {"A1": (0, 5, 155, 190), "A2": (305, 0, 190, 155)}
    # parent (x, y): true-disc distance / wrong-circle distance, r = 95
    near_edge = {"A1": (5.0, 55.0),                          # 71.1 in  / 100.6 out
                 "A2": (345.0, 5.0)}                         # 77.8 in  / 105.5 out
    corner = {"A1": (150.0, 150.0),                          # 102.96 out / 74.3 in
              "A2": (330.0, 150.0)}                          # 114.0 out  / 89.0 in
    return img, regions, shapes, near_edge, corner


def test_run_segmentation_by_regions_crops_the_CLIPPED_box(monkeypatch):
    """apply_roi REFUSES a window running off the image rather than clipping it, so an unclipped
    box would raise instead of segmenting. The stored box is already clipped; prove the driver
    crops it as given, and judges each detection against the circle placed in THAT crop's frame —
    shifted by the box origin, never the circle's own. On a clipped well the two differ, and the
    wrong one keeps PDMS-corner detections and drops real cells along the clipped edge."""
    from raman.imaging import segment_mosaic as sm
    img, regions, shapes, near_edge, corner = _clipped_circle_slide()
    sizes = {}

    def fake_job(read_block, W, H, **kw):
        tag = int(read_block(0, 0, W, H).max())
        well = {111: "A1", 222: "A2"}[tag]
        sizes[well] = (W, H)
        ox, oy = regions[well][0], regions[well][1]
        return [{"id": i, "x": px - ox, "y": py - oy, "area_px": 50, "outline": [[px - ox, py - oy]]}
                for i, (px, py) in enumerate((near_edge[well], corner[well]), start=1)]

    monkeypatch.setattr(sm, "run_segmentation_job", fake_job)
    dropped = []
    out = sm.run_segmentation_by_regions(img, regions, shapes=shapes, diameter=90, knobs={},
                                         margin=128, on_dropped=lambda w, n: dropped.append((w, n)))
    assert sizes == {"A1": (155, 190), "A2": (190, 155)}, "each crop is the CLIPPED box, as stored"
    assert [(c["x"], c["y"]) for c in out] == [near_edge["A1"], near_edge["A2"]], \
        "the in-disc cell by each clipped edge is kept and each box-corner detection dropped"
    assert dropped == [("A1", 1), ("A2", 1)]


def test_the_well_slide_diameter_default_is_a_named_measured_constant():
    """90 px is a MEASURED decision, not a tuning knob: on the real slide it recovered 59% of 69
    blind-verified missed cells (against 9% at auto) and cut the run from 26 min to 7.5 min."""
    from raman.imaging.segment_mosaic import (
        WELL_SLIDE_DIAMETER_PX, WELL_SLIDE_DIAMETER_VALIDATED_UM_PER_PX,
    )
    assert WELL_SLIDE_DIAMETER_PX == 90
    # The scale it was validated at is part of the decision (spec decision 2): the fitted-well scale,
    # not the objective formula's 0.755, at which 90 px would be a 35% smaller cell in area.
    assert WELL_SLIDE_DIAMETER_VALIDATED_UM_PER_PX == 0.933


def test_the_well_slide_diameter_is_the_validated_microns_at_the_scale_it_is_given():
    """The measured default is a CELL SIZE — 90 px at 0.933 µm/px, 84 µm — so another image is given
    those microns in its own pixels. At the validated scale it must be the shipped 90 exactly; with no
    usable scale it is 0 (Cellpose's auto), never 90 guessed through a pixel size nobody measured."""
    from raman.imaging.segment_mosaic import (
        WELL_SLIDE_DIAMETER_PX, WELL_SLIDE_DIAMETER_UM, WELL_SLIDE_DIAMETER_VALIDATED_UM_PER_PX,
        well_slide_diameter_px,
    )
    assert WELL_SLIDE_DIAMETER_UM == pytest.approx(83.97)
    assert well_slide_diameter_px(WELL_SLIDE_DIAMETER_VALIDATED_UM_PER_PX) == WELL_SLIDE_DIAMETER_PX
    assert well_slide_diameter_px(0.755) == 111          # the 10x objective's table scale
    assert well_slide_diameter_px(1.9157) == 44          # 6 mm over the culture array's 3,132 px wells
    for no_scale in (None, 0.0, -0.5, float("nan"), float("inf")):
        assert well_slide_diameter_px(no_scale) == 0, no_scale


def test_run_segmentation_by_regions_reads_an_unreadable_shape_as_a_rectangle(monkeypatch):
    """A shape entry the canonical reader refuses (here: no radius) means "this well is a rectangle",
    as it does everywhere else in capture_split. Read raw, it would raise a KeyError AFTER the wells
    before it had been segmented, throwing the whole run away."""
    from raman.imaging import segment_mosaic as sm
    img, regions, shapes = _circle_slide()
    shapes = {"A1": {"kind": "circle", "cx": 100.0, "cy": 100.0}, "A2": shapes["A2"]}
    monkeypatch.setattr(sm, "run_segmentation_job", lambda read_block, W, H, **kw: [
        {"id": 1, "x": 95.0, "y": 95.0, "area_px": 50, "outline": [[95.0, 95.0]]},
        {"id": 2, "x": 2.0, "y": 2.0, "area_px": 50, "outline": [[2.0, 2.0]]}])
    out = sm.run_segmentation_by_regions(img, regions, shapes=shapes, diameter=90, knobs={},
                                         margin=128)
    assert [(c["x"], c["y"]) for c in out] == [(100.0, 100.0), (7.0, 7.0), (400.0, 100.0)], \
        "A1 keeps both detections (a rectangle); A2 is still judged by its circle"
