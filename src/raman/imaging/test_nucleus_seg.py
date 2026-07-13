from pathlib import Path

import numpy as np

from raman.imaging import nucleus_seg
from raman.imaging.nucleus_seg import normalize_bf, tile_coords, stitch, points_in_mask


# ---- normalize_bf ----
def test_normalize_bf_full_range_ramp():
    ramp = np.arange(256, dtype=np.uint16).reshape(16, 16)
    out = normalize_bf(ramp, lo=0, hi=100)
    assert out.dtype == np.uint8
    assert out.min() == 0
    assert out.max() == 255
    assert out.shape == ramp.shape


def test_normalize_bf_clips_outliers():
    a = np.full((10, 10), 100.0)
    a[0, 0] = -5000.0       # low outlier
    a[0, 1] = 50000.0       # high outlier
    out = normalize_bf(a, lo=0.5, hi=99.5)
    assert out.dtype == np.uint8
    assert out[0, 0] == 0        # low outlier clamped to the rail
    assert out[0, 1] == 255      # high outlier clamped to the rail


def test_normalize_bf_constant_no_nan():
    a = np.full((8, 8), 42.0)
    out = normalize_bf(a)
    assert out.dtype == np.uint8
    assert np.all(out == 0)      # degenerate range → all zero, no div-by-zero
    assert not np.isnan(out.astype(float)).any()


# ---- tile_coords ----
def test_tile_coords_small_image_single_tile():
    coords = tile_coords((500, 700), tile=1024, overlap=128)
    assert coords == [(0, 0, 500, 700)]


def test_tile_coords_full_coverage_non_multiple():
    H, W = 2500, 3000
    coords = tile_coords((H, W), tile=1024, overlap=128)
    covered = np.zeros((H, W), dtype=bool)
    for (y0, x0, y1, x1) in coords:
        assert 0 <= y0 < y1 <= H
        assert 0 <= x0 < x1 <= W
        assert (y1 - y0) <= 1024 and (x1 - x0) <= 1024
        covered[y0:y1, x0:x1] = True
    assert covered.all()          # every pixel covered by >=1 tile


def test_tile_coords_interior_tiles_are_full_size():
    coords = tile_coords((2500, 3000), tile=1024, overlap=128)
    y0, x0, y1, x1 = coords[0]
    assert (y1 - y0, x1 - x0) == (1024, 1024)


# ---- stitch ----
def test_stitch_roundtrip():
    H, W = 1300, 1600
    truth = np.zeros((H, W), dtype=bool)
    truth[100:200, 150:400] = True
    truth[1000:1250, 1200:1550] = True
    coords = tile_coords((H, W), tile=1024, overlap=128)
    tiles = [truth[y0:y1, x0:x1].copy() for (y0, x0, y1, x1) in coords]
    out = stitch(tiles, coords, (H, W))
    assert np.array_equal(out, truth)


def test_stitch_or_on_overlap():
    # a nucleus present in only ONE of two overlapping tiles survives
    H, W = 1024, 1200
    coords = tile_coords((H, W), tile=1024, overlap=128)
    assert len(coords) >= 2
    tiles = [np.zeros((y1 - y0, x1 - x0), dtype=bool)
             for (y0, x0, y1, x1) in coords]
    tiles[0][10, 1014] = True      # inside tile-0, inside the overlap band
    out = stitch(tiles, coords, (H, W))
    assert out.sum() == 1


# ---- points_in_mask ----
def test_points_in_mask_inside_outside_oob():
    mask = np.zeros((100, 120), dtype=bool)
    mask[40:60, 50:70] = True       # rows 40-59, cols 50-69
    pts = np.array([
        [60, 50],     # x=60,y=50 -> mask[50,60] inside -> True
        [10, 10],     # inside False region -> False
        [-3, 40],     # x out of bounds -> False
        [200, 200],   # both out of bounds -> False
        [50, 40],     # x=50,y=40 -> mask[40,50] corner -> True
    ], dtype=float)
    got = points_in_mask(pts, mask)
    assert got.tolist() == [True, False, False, False, True]


def test_points_in_mask_empty():
    mask = np.zeros((10, 10), dtype=bool)
    got = points_in_mask(np.zeros((0, 2)), mask)
    assert got.shape == (0,)
    assert got.dtype == bool


# ---- model layer ----
def test_default_checkpoint_path_shape():
    p = nucleus_seg.default_checkpoint_path()
    assert isinstance(p, Path)
    assert p.name == "aisegcell_nucleus.ckpt"


def test_aisegcell_available_returns_bool():
    # Never raises regardless of whether aiSEGcell is installed.
    assert isinstance(nucleus_seg.aisegcell_available(), bool)


def test_stitch_prob_max_on_overlap():
    from raman.imaging.nucleus_seg import stitch_prob, tile_coords
    H, W = 1024, 1200
    coords = tile_coords((H, W), tile=1024, overlap=128)
    assert len(coords) >= 2
    tiles = [np.zeros((y1 - y0, x1 - x0), dtype=np.float32)
             for (y0, x0, y1, x1) in coords]
    # a high value in tile 0's overlap band; tile 1 has 0 there -> max keeps it
    tiles[0][10, 1014] = 0.9
    out = stitch_prob(tiles, coords, (H, W))
    assert out.dtype == np.float32
    assert abs(float(out[10, 1014]) - 0.9) < 1e-6
    assert abs(float(out.max()) - 0.9) < 1e-6


def test_coverage_two_pass_auto_relaxed_none():
    from raman.imaging.nucleus_seg import coverage_two_pass
    labels = np.zeros((40, 30), dtype=np.int32)
    labels[2:12, 2:12] = 1        # cell 1
    labels[2:12, 15:25] = 2       # cell 2
    labels[20:30, 2:12] = 3       # cell 3
    prob = np.zeros((40, 30), dtype=np.float32)
    prob[5:8, 5:8] = 0.9          # cell 1: high-conf blob  -> auto
    prob[5:8, 18:21] = 0.35       # cell 2: only mid-conf   -> relaxed
    # cell 3: nothing                                        -> none
    mask, status = coverage_two_pass(prob, labels, [1, 2, 3], hi=0.5, lo=0.3)
    assert status == {1: "auto", 2: "relaxed", 3: "none"}
    assert mask[6, 6]            # cell 1 pass-1 pixel present
    assert mask[6, 19]           # cell 2 relaxed pixel present
    assert not mask[25, 6]       # cell 3 nothing
    assert (mask & (prob < 0.5)).any()                       # some relaxed added
    assert not (mask & (labels == 0)).any()                  # nothing in background


def test_coverage_two_pass_empty_cellids():
    from raman.imaging.nucleus_seg import coverage_two_pass
    labels = np.zeros((10, 10), dtype=np.int32)
    prob = np.zeros((10, 10), dtype=np.float32)
    mask, status = coverage_two_pass(prob, labels, [], hi=0.5, lo=0.3)
    assert status == {}
    assert not mask.any()


# ---- status_from_mask (manual nucleus-edit status recompute, 2026-07-11) ----
def test_status_from_mask_overlap_vs_none():
    from raman.imaging.nucleus_seg import status_from_mask
    labels = np.zeros((10, 10), dtype=np.int32)
    labels[0:5, 0:5] = 1      # cell 1 top-left
    labels[0:5, 5:10] = 2     # cell 2 top-right
    mask = np.zeros((10, 10), dtype=bool)
    mask[1:3, 1:3] = True     # a nucleus inside cell 1 only
    st = status_from_mask(mask, labels, [1, 2])
    assert st[1] != "none", "a cell whose footprint overlaps the mask must NOT be 'none'"
    assert st[2] == "none", "a cell with no mask overlap must be 'none'"


def test_status_from_mask_flips_none_to_manual_on_new_overlap():
    from raman.imaging.nucleus_seg import status_from_mask
    labels = np.zeros((6, 6), dtype=np.int32); labels[:, :] = 1
    mask = np.zeros((6, 6), dtype=bool); mask[2:4, 2:4] = True
    # cell 1 was auto-classified 'none'; the user hand-drew a nucleus into it.
    st = status_from_mask(mask, labels, [1], prev_status={1: "none"})
    assert st[1] == "manual", "gaining a nucleus via editing must mark the cell 'manual', not 'none'"


def test_status_from_mask_preserves_prior_auto_relaxed():
    from raman.imaging.nucleus_seg import status_from_mask
    labels = np.zeros((6, 12), dtype=np.int32)
    labels[:, 0:6] = 1; labels[:, 6:12] = 2
    mask = np.ones((6, 12), dtype=bool)     # both cells overlap
    st = status_from_mask(mask, labels, [1, 2], prev_status={1: "auto", 2: "relaxed"})
    assert st == {1: "auto", 2: "relaxed"}, "un-changed overlapping cells keep their segmentation provenance"


def test_status_from_mask_erasing_flips_has_to_none():
    from raman.imaging.nucleus_seg import status_from_mask
    labels = np.ones((6, 6), dtype=np.int32)
    mask = np.zeros((6, 6), dtype=bool)     # nucleus erased -> no overlap
    st = status_from_mask(mask, labels, [1], prev_status={1: "auto"})
    assert st[1] == "none", "erasing a cell's nucleus must flip it back to 'none'"
