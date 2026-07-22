from pathlib import Path

import numpy as np
import pytest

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


# ---- refine_nucleus_mask (2026-07-22) ----------------------------------------
# The refinement is DEFINITIONAL, not cosmetic: a nucleus is inside a cell, and the
# interior of a closed nuclear outline is nucleus. It must never grow an object
# outward -- an outward-growing "fix" manufactures the area the adequacy gate checks
# without adding any nuclear evidence (measured: growing the aiSEGcell mask to
# nucleus-scale area scores WORSE against an FL weak label than a blind disc at the
# distance-transform peak), so the no-growth property is a tested invariant.
def _two_cells():
    labels = np.zeros((40, 40), dtype=np.int32)
    labels[4:20, 4:20] = 1
    labels[24:38, 24:38] = 2
    return labels


def test_refine_drops_mask_pixels_outside_every_cell():
    from raman.imaging.nucleus_seg import refine_nucleus_mask
    labels = _two_cells()
    mask = np.zeros((40, 40), dtype=bool)
    mask[8:14, 8:14] = True       # inside cell 1
    mask[30:34, 4:8] = True       # background: not in any cell
    out = refine_nucleus_mask(mask, labels)
    assert out[8:14, 8:14].all(), "an in-cell nucleus must survive untouched"
    assert not out[30:34, 4:8].any(), "mask pixels outside every cell must be dropped"
    assert not (out & (labels == 0)).any()


def test_refine_never_grows_an_object_outward():
    from raman.imaging.nucleus_seg import refine_nucleus_mask
    labels = _two_cells()
    mask = np.zeros((40, 40), dtype=bool)
    mask[8:14, 8:14] = True       # a solid, hole-free blob well inside cell 1
    out = refine_nucleus_mask(mask, labels)
    assert np.array_equal(out, mask), (
        "refinement must not dilate/grow a solid object: manufacturing area is exactly "
        "the failure mode the adequacy gate exists to catch")


def test_refine_fills_the_interior_of_a_closed_outline():
    from raman.imaging.nucleus_seg import refine_nucleus_mask
    labels = _two_cells()
    mask = np.zeros((40, 40), dtype=bool)
    mask[7:16, 7:16] = True
    mask[9:14, 9:14] = False      # a ring: the model outlined the nucleus, not filled it
    assert not mask[11, 11]
    out = refine_nucleus_mask(mask, labels)
    assert out[9:14, 9:14].all(), "the enclosed interior of a closed outline is nucleus"
    assert out[7:16, 7:16].all()


def test_refine_max_hole_px_refuses_an_implausibly_large_hole():
    from raman.imaging.nucleus_seg import refine_nucleus_mask
    labels = np.ones((40, 40), dtype=np.int32)
    mask = np.zeros((40, 40), dtype=bool)
    mask[5:35, 5:35] = True
    mask[8:32, 8:32] = False      # a 24x24 = 576 px hole, far bigger than a nucleus
    out = refine_nucleus_mask(mask, labels, max_hole_px=100)
    assert not out[20, 20], "a hole larger than any nucleus must not be filled"
    out2 = refine_nucleus_mask(mask, labels, max_hole_px=1000)
    assert out2[20, 20], "a hole under the cap is filled"


def test_refine_fill_holes_can_be_disabled():
    from raman.imaging.nucleus_seg import refine_nucleus_mask
    labels = np.ones((20, 20), dtype=np.int32)
    mask = np.zeros((20, 20), dtype=bool)
    mask[5:12, 5:12] = True
    mask[7:10, 7:10] = False
    out = refine_nucleus_mask(mask, labels, fill_holes=False)
    assert not out[8, 8]


def test_refine_is_bounded_by_the_hole_filled_input_everywhere():
    # The anti-fabrication invariant, stated as a set inclusion over a random mask:
    # the refined mask can never contain a pixel that is not (a) in a cell AND
    # (b) inside the filled input. Nothing is invented.
    from scipy import ndimage as ndi

    from raman.imaging.nucleus_seg import refine_nucleus_mask
    rng = np.random.default_rng(3)
    labels = (rng.random((60, 60)) < 0.5).astype(np.int32)
    labels[labels > 0] = 1
    mask = rng.random((60, 60)) < 0.3
    out = refine_nucleus_mask(mask, labels)
    bound = ndi.binary_fill_holes(mask & (labels > 0))
    assert not (out & ~bound).any()


def test_refine_empty_and_no_cells():
    from raman.imaging.nucleus_seg import refine_nucleus_mask
    labels = np.zeros((10, 10), dtype=np.int32)
    mask = np.ones((10, 10), dtype=bool)
    out = refine_nucleus_mask(mask, labels)
    assert out.dtype == bool and out.shape == (10, 10)
    assert not out.any(), "with no segmented cells, no mask pixel can be a nucleus"


def test_refine_rejects_mismatched_shapes():
    from raman.imaging.nucleus_seg import refine_nucleus_mask
    try:
        refine_nucleus_mask(np.zeros((10, 10), bool), np.zeros((10, 11), np.int32))
    except ValueError:
        return
    raise AssertionError("a mask/label shape mismatch must raise, not silently mis-align")


# ---- mask_quality ------------------------------------------------------------
def test_mask_quality_known_geometry():
    from raman.imaging.nucleus_seg import mask_quality
    labels = np.zeros((40, 40), dtype=np.int32)
    labels[0:10, 0:10] = 1        # 100 px cell
    labels[20:30, 20:30] = 2      # 100 px cell, no nucleus
    mask = np.zeros((40, 40), dtype=bool)
    mask[1:5, 1:6] = True         # 20 px in cell 1 -> 20%
    mask[35:38, 0:5] = True       # 15 px outside every cell
    q = mask_quality(mask, labels, [1, 2])
    assert abs(q["median_nucleus_area_fraction"] - 0.10) < 1e-9   # median of 0.20, 0.0
    assert q["n_cells"] == 2
    assert q["n_cells_zero_nucleus"] == 1
    assert abs(q["zero_nucleus_fraction"] - 0.5) < 1e-9
    assert abs(q["mask_outside_cells_fraction"] - 15.0 / 35.0) < 1e-9


def test_mask_quality_objects_per_cell():
    from raman.imaging.nucleus_seg import mask_quality
    labels = np.zeros((30, 30), dtype=np.int32)
    labels[0:12, 0:12] = 1
    labels[16:28, 16:28] = 2
    mask = np.zeros((30, 30), dtype=bool)
    mask[1:4, 1:4] = True         # cell 1, object A
    mask[7:10, 7:10] = True       # cell 1, object B (disconnected)
    mask[18:21, 18:21] = True     # cell 2, one object
    q = mask_quality(mask, labels, [1, 2])
    assert q["max_objects_per_cell"] == 2
    assert abs(q["mean_objects_per_cell"] - 1.5) < 1e-9
    assert abs(q["fraction_cells_multiple_objects"] - 0.5) < 1e-9


def test_mask_quality_object_size_in_microns():
    from raman.imaging.nucleus_seg import mask_quality
    labels = np.ones((30, 30), dtype=np.int32)
    mask = np.zeros((30, 30), dtype=bool)
    mask[10:20, 10:20] = True     # 100 px
    q = mask_quality(mask, labels, [1], um_per_px=0.5)
    assert abs(q["median_object_area_um2"] - 25.0) < 1e-6     # 100 px * 0.25 um2
    assert abs(q["median_object_eq_diameter_um"] - 2 * np.sqrt(25.0 / np.pi)) < 1e-6


def test_mask_quality_missing_inputs_report_none_not_a_pass():
    from raman.imaging.nucleus_seg import mask_quality
    q = mask_quality(None, None, [1])
    assert q["median_nucleus_area_fraction"] is None
    assert q["mask_outside_cells_fraction"] is None
    q2 = mask_quality(np.zeros((5, 5), bool), np.zeros((5, 6), np.int32), [1])
    assert q2["median_nucleus_area_fraction"] is None


def test_mask_quality_agrees_with_the_confound_gate_definitions():
    # The three shared keys must mean the SAME thing here as in the gate that blocks
    # the analysis, or "fixed at segmentation time" and "still blocked at analysis
    # time" would be measuring different quantities.
    from raman.imaging.nucleus_confound import mask_adequacy
    from raman.imaging.nucleus_seg import mask_quality
    rng = np.random.default_rng(5)
    labels = np.zeros((50, 50), dtype=np.int32)
    labels[2:20, 2:20] = 1
    labels[25:45, 25:45] = 2
    labels[2:20, 25:45] = 3
    mask = rng.random((50, 50)) < 0.12
    ids = [1, 2, 3]
    q = mask_quality(mask, labels, ids)
    a = mask_adequacy(mask, labels, ids)
    for k in ("median_nucleus_area_fraction", "zero_nucleus_fraction",
              "mask_outside_cells_fraction", "n_cells", "n_cells_zero_nucleus"):
        assert q[k] == a[k], k


def test_quality_lines_names_the_measured_value_and_the_threshold():
    from raman.imaging.nucleus_seg import mask_quality, quality_lines
    labels = np.zeros((40, 40), dtype=np.int32)
    labels[0:20, 0:20] = 1
    mask = np.zeros((40, 40), dtype=bool)
    mask[1:4, 1:4] = True                     # 9 px of a 400 px cell = 2.25%
    txt = "\n".join(quality_lines(mask_quality(mask, labels, [1])))
    assert "2.2%" in txt or "2.3%" in txt
    assert "10%" in txt
    assert "not finding nuclei" in txt.lower()


def test_quality_lines_clean_mask_says_so():
    from raman.imaging.nucleus_seg import mask_quality, quality_lines
    labels = np.zeros((40, 40), dtype=np.int32)
    labels[0:20, 0:20] = 1
    mask = np.zeros((40, 40), dtype=bool)
    mask[5:14, 5:14] = True                   # 81 of 400 px = 20%
    txt = "\n".join(quality_lines(mask_quality(mask, labels, [1])))
    assert "not finding nuclei" not in txt.lower()


# ---- coverage_two_pass now returns a refined mask ----------------------------
def test_coverage_two_pass_mask_has_no_out_of_cell_pixels():
    from raman.imaging.nucleus_seg import coverage_two_pass
    labels = np.zeros((30, 30), dtype=np.int32)
    labels[2:12, 2:12] = 1
    prob = np.zeros((30, 30), dtype=np.float32)
    prob[4:8, 4:8] = 0.9          # in cell 1
    prob[20:25, 20:25] = 0.95     # confident, but on bare substrate
    mask, status = coverage_two_pass(prob, labels, [1])
    assert status == {1: "auto"}
    assert mask[5, 5]
    assert not mask[22, 22], "a confident detection outside every cell is not a nucleus"


def test_coverage_two_pass_refinement_does_not_change_cell_status():
    from raman.imaging.nucleus_seg import coverage_two_pass
    labels = np.zeros((30, 30), dtype=np.int32)
    labels[2:12, 2:12] = 1
    labels[15:25, 15:25] = 2
    prob = np.zeros((30, 30), dtype=np.float32)
    prob[4:8, 4:8] = 0.9
    prob[17:20, 17:20] = 0.35     # cell 2 only at the relaxed threshold
    _m, st = coverage_two_pass(prob, labels, [1, 2])
    _m2, st2 = coverage_two_pass(prob, labels, [1, 2], refine=False)
    assert st == st2 == {1: "auto", 2: "relaxed"}, (
        "the cleanup must not change which cells count as having a nucleus -- that "
        "drives acquisition and exclusion")


def test_coverage_two_pass_refine_false_keeps_the_old_behaviour():
    from raman.imaging.nucleus_seg import coverage_two_pass
    labels = np.zeros((30, 30), dtype=np.int32)
    labels[2:12, 2:12] = 1
    prob = np.zeros((30, 30), dtype=np.float32)
    prob[20:25, 20:25] = 0.95
    mask, _st = coverage_two_pass(prob, labels, [1], refine=False)
    assert mask[22, 22]


def test_quality_is_measured_before_the_in_cell_cleanup_not_after():
    """`mask_outside_cells_fraction` must describe the MODEL, not the cleanup.

    ``refine_nucleus_mask`` is ``mask & (labels > 0)``, so a quality measurement taken after it
    reports ~0 out-of-cell pixels for ANY machine-produced mask -- on the real well it would say
    1.6e-06 where the truth is 0.465, and the criterion would be unfalsifiable forever. That
    fraction is the sharpest evidence that the model is firing on texture rather than nuclei, so
    the cleanup must never be able to silence it.
    """
    labels = np.zeros((40, 40), dtype=np.int32)
    labels[8:20, 8:20] = 1
    mask = np.zeros((40, 40), dtype=bool)
    mask[10:14, 10:14] = True        # 16 px inside the cell
    mask[30:34, 30:34] = True        # 16 px outside every cell
    raw = nucleus_seg.mask_quality(mask, labels, [1])
    assert raw["mask_outside_cells_fraction"] == pytest.approx(0.5), (
        "half this mask lies outside every cell and the metric must say so")
    refined = nucleus_seg.mask_quality(nucleus_seg.refine_nucleus_mask(mask, labels, fill_holes=False), labels, [1])
    assert refined["mask_outside_cells_fraction"] == pytest.approx(0.0), (
        "sanity: measuring after the cleanup is exactly what destroys the evidence")
    assert raw["mask_outside_cells_fraction"] > refined["mask_outside_cells_fraction"], (
        "the two must differ, or this test is not probing the binding it claims to")


def test_the_segmentation_step_measures_quality_on_the_raw_mask():
    """A binding guard, because the test above only proves the METRIC behaves correctly.

    The defect was in the WIRING: the Targeting Setup nucleus step measured quality on the
    already-refined mask, so the number it logged could never show an out-of-cell pixel. Source
    inspection is the proportionate check -- the call sits inside a Qt worker closure with no
    seam to reach it, and the property being guarded is exactly which name is passed.
    """
    src = (Path(__file__).resolve().parents[1]
           / "targeting" / "targeting_segmentation.py").read_text(encoding="utf-8")
    assert "mask_quality(_raw," in src, (
        "the nucleus step no longer measures quality on the RAW model output. Measuring after "
        "refine_nucleus_mask makes mask_outside_cells_fraction structurally ~0 for any mask, "
        "which destroys the sharpest evidence that the model is firing on texture.")
    assert "mask_quality(_mask," not in src, (
        "quality is being measured on the refined mask again -- see the comment at that call site")
