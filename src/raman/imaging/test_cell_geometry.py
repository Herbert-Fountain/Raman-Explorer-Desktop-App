"""Planted-geometry tests for cell_geometry.py — pure per-point spatial provenance.

Each test builds a mask whose geometry has a known answer (disk, ellipse) and checks the
descriptor against the hand-computed value, so a regression in the math fails loudly.
"""
import numpy as np
import pytest

from raman.imaging import cell_geometry as cg


def _disk(R, pad=10):
    S = 2 * R + 2 * pad
    c = S // 2
    yy, xx = np.ogrid[:S, :S]
    mask = (yy - c) ** 2 + (xx - c) ** 2 <= R * R
    return mask, (c, c)          # (x, y) centre


def _ellipse(a, b, pad=10):     # a = semi-axis along x, b = semi-axis along y
    S = 2 * max(a, b) + 2 * pad
    c = S // 2
    yy, xx = np.ogrid[:S, :S]
    mask = ((xx - c) / a) ** 2 + ((yy - c) / b) ** 2 <= 1.0
    return mask, (c, c)


# ---- ELLA radial d'1 -----------------------------------------------------------------
def test_radial_ella_centre_mid_edge():
    mask, (cx, cy) = _disk(40)
    nuc = (cx, cy)
    # centre → 0
    d1, d2, r = cg.radial_ella((cx, cy), nuc, mask)
    assert r == pytest.approx(0.0, abs=1e-6)
    # halfway to the edge → ~0.5 (d1=20, d2≈20)
    d1, d2, r = cg.radial_ella((cx + 20, cy), nuc, mask)
    assert d1 == pytest.approx(20, abs=0.5)
    assert r == pytest.approx(0.5, abs=0.08)
    # near the membrane → high
    d1, d2, r = cg.radial_ella((cx + 36, cy), nuc, mask)
    assert r > 0.85


def test_radial_ella_nan_on_empty_mask():
    d1, d2, r = cg.radial_ella((5, 5), (0, 0), np.zeros((10, 10), bool))
    assert np.isnan(r)


# ---- nucleus region + signed distance ------------------------------------------------
def test_region_and_nucleus_dist():
    cell, (cx, cy) = _disk(40)
    S = cell.shape[0]
    c = S // 2
    yy, xx = np.ogrid[:S, :S]
    nucleus = (yy - c) ** 2 + (xx - c) ** 2 <= 15 * 15      # concentric R=15 nucleus
    # centre: inside the nucleus, ~15 px from its edge, negative
    region, sd = cg.region_and_nucleus_dist((cx, cy), nucleus)
    assert region == "nucleus" and sd < 0 and abs(sd) == pytest.approx(15, abs=2)
    # 25 px out: cytoplasm, ~10 px beyond the nucleus edge, positive
    region, sd = cg.region_and_nucleus_dist((cx + 25, cy), nucleus)
    assert region == "cytoplasm" and sd == pytest.approx(10, abs=2)
    # no nucleus mask → cytoplasm / NaN
    region, sd = cg.region_and_nucleus_dist((cx, cy), None)
    assert region == "cytoplasm" and np.isnan(sd)


# ---- morphology-adaptive medial-axis frame -------------------------------------------
def test_medial_axis_elongated_cell():
    mask, (cx, cy) = _ellipse(60, 14)          # spindly along x
    # centre sits mid-axis
    s_c, t_c = cg.medial_axis_coords((cx, cy), mask)
    assert s_c == pytest.approx(0.5, abs=0.18)
    assert abs(t_c) < 0.25
    # two symmetric points about the centre → s values symmetric about 0.5 (sum ≈ 1),
    # robust to the arbitrary sign of the principal-axis eigenvector
    s1, _ = cg.medial_axis_coords((cx + 40, cy), mask)
    s2, _ = cg.medial_axis_coords((cx - 40, cy), mask)
    assert (s1 + s2) == pytest.approx(1.0, abs=0.2)
    assert abs(s1 - s2) > 0.4                   # they are far apart along the axis
    # an off-axis point has non-trivial lateral offset
    _, t_off = cg.medial_axis_coords((cx, cy + 9), mask)
    assert abs(t_off) > 0.2


def test_medial_axis_round_cell_is_finite():
    mask, (cx, cy) = _disk(30)
    s, t = cg.medial_axis_coords((cx + 5, cy), mask)
    assert 0.0 <= s <= 1.0 and -1.0 <= t <= 1.0     # degenerate but well-formed


# ---- FL at point ---------------------------------------------------------------------
def test_fl_at_point_constant_and_gradient_and_oob():
    S = 60
    const = np.full((S, S), 7.0)
    grad = np.tile(np.arange(S, dtype=float), (S, 1))    # value == x column index
    fl = {"ch1": const, "ch2": grad}
    out = cg.fl_at_point((30, 25), fl, k=3)
    assert out["ch1"] == pytest.approx(7.0)
    assert out["ch2"] == pytest.approx(30.0, abs=1.0)    # median of 3x3 around x=30
    # out of bounds → NaN
    out = cg.fl_at_point((999, 999), fl)
    assert np.isnan(out["ch1"]) and np.isnan(out["ch2"])
    # no images → empty dict
    assert cg.fl_at_point((1, 1), None) == {}


# ---- FL over the laser-spot footprint ------------------------------------------------
def test_fl_over_spot_constant_field_flat_equals_weighted():
    fl = {"ch": np.full((40, 40), 7.0)}
    flat = cg.fl_over_spot((20, 20), fl, radius_px=5.0, weight="flat")["ch"]
    airy = cg.fl_over_spot((20, 20), fl, radius_px=5.0, weight="airy")["ch"]
    assert flat == pytest.approx(7.0)          # disk mean of a constant
    assert airy == pytest.approx(7.0)          # weights normalize over a constant field


def test_fl_over_spot_center_peaked_weighted_gt_flat():
    yy, xx = np.mgrid[0:40, 0:40]
    fl = {"ch": 100.0 - np.hypot(xx - 20, yy - 20)}     # bright at center, falls off
    flat = cg.fl_over_spot((20, 20), fl, radius_px=6.0, weight="flat")["ch"]
    airy = cg.fl_over_spot((20, 20), fl, radius_px=6.0, weight="airy")["ch"]
    assert airy > flat            # center weighting pulls the value up on a peaked field


def test_fl_over_spot_flat_is_the_disk_mean():
    a = np.arange(40 * 40, dtype=float).reshape(40, 40)
    r = 3.0
    got = cg.fl_over_spot((20, 15), {"ch": a}, radius_px=r, weight="flat")["ch"]
    yy, xx = np.mgrid[0:40, 0:40]
    disk = np.hypot(xx - 20, yy - 15) <= r
    assert got == pytest.approx(a[disk].mean())


def test_fl_over_spot_subpixel_radius_is_center_pixel():
    a = np.arange(40 * 40, dtype=float).reshape(40, 40)
    got = cg.fl_over_spot((20, 15), {"ch": a}, radius_px=0.3, weight="flat")["ch"]
    assert got == a[15, 20]


def test_fl_over_spot_out_of_bounds_center_is_nan():
    got = cg.fl_over_spot((999, 999), {"ch": np.zeros((40, 40))}, radius_px=5.0)["ch"]
    assert np.isnan(got)


def test_fl_over_spot_clips_at_edge_without_crashing():
    a = np.ones((40, 40))
    got = cg.fl_over_spot((1, 1), {"ch": a}, radius_px=5.0, weight="flat")["ch"]
    assert got == pytest.approx(1.0)          # mean of in-bounds disk pixels (all ones)


def test_fl_over_spot_multichannel():
    out = cg.fl_over_spot((20, 20), {"a": np.full((40, 40), 2.0),
                                     "b": np.full((40, 40), 5.0)}, radius_px=4.0)
    assert set(out) == {"a", "b"}
    assert out["a"] == pytest.approx(2.0) and out["b"] == pytest.approx(5.0)


def test_fl_over_spot_uint16_dtype_ok():
    # the real FL tif is uint16 and ~10^8 px; sampling must widen only the patch,
    # not the whole image — verify a non-float input yields the correct float result.
    a = (np.arange(40 * 40).reshape(40, 40) % 7).astype(np.uint16)
    got = cg.fl_over_spot((20, 15), {"ch": a}, radius_px=3.0, weight="flat")["ch"]
    yy, xx = np.mgrid[0:40, 0:40]
    disk = np.hypot(xx - 20, yy - 15) <= 3.0
    assert got == pytest.approx(a[disk].astype(float).mean())
    assert isinstance(got, float)


# ---- morphometrics -------------------------------------------------------------------
def test_morphometrics_disk_vs_ellipse():
    disk, _ = _disk(35)
    m = cg.morphometrics(disk)
    assert m["elongation"] == pytest.approx(1.0, abs=0.2)
    assert m["solidity"] > 0.95
    assert 0.85 < m["circularity"] <= 1.0
    assert m["area"] == pytest.approx(np.pi * 35 * 35, rel=0.1)

    ell, _ = _ellipse(60, 14)
    me = cg.morphometrics(ell)
    assert me["elongation"] > 3.0                        # ~ a/b = 60/14
    assert me["solidity"] > 0.95                         # ellipse is convex
    assert me["circularity"] < m["circularity"]          # less round than the disk


def test_morphometrics_tiny_mask_is_safe():
    m = cg.morphometrics(np.zeros((5, 5), bool))
    assert m["area"] == 0.0 and m["elongation"] == 1.0 and np.isnan(m["solidity"])
