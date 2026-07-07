from pathlib import Path

import numpy as np

import nucleus_seg
from nucleus_seg import normalize_bf, tile_coords, stitch, points_in_mask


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
    from nucleus_seg import stitch_prob, tile_coords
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
