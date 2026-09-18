"""Tests for well_detection — finding the circular PDMS wells on a whole-slide bright field.

The synthetic slides are built to the anatomy MEASURED on the real 18-well slide (2026-09-17): a flat
glass floor inside each well, machined PDMS around it with ~8x the local standard deviation, and a dark
band just inside the wall. Three scenes reproduce the three things that actually broke detection there:

* ``rim_gaps`` — a well whose dark rim is gone (the real wells at column 1 of every row: their inlier rim
  points came 100%, 99% and 38% from the texture-onset cue). Guards that cue.
* ``shadow_arcs`` — a broad dark shadow band well inside the wall over part of the circumference, so the
  first rise on those rays is at 0.86r and a FREE circle fit compromises between two radii. On the real
  slide that free fit came out 4.6% small with 12% RMS and was rejected. Guards the fixed-radius refit.
* ``_smooth_patch`` — a low-texture patch on the PDMS with no wall at all, like the smooth zone between
  the real wells that plain Hough turned into a circle. Guards the acceptance gate.
"""
import math
from pathlib import Path

import numpy as np
import pytest
import tifffile

from raman.imaging.well_detection import (
    ACCEPT_RADIUS_TOL, Well, circle_contains, circle_from_state, clipped_by_frame, crop_box,
    find_wells, overview_from_array, read_overview, stride_for, well_to_state,
)

FLOOR_LEVEL = 31700.0          # measured well-floor grey level
WELL_FLOOR_SD = 150.0          # glass floor: low texture
PDMS_SD = 3500.0               # machined PDMS: measured median local SD
RIM_DROP = 0.55                # the dark band just inside the wall
R_OV = 60.0                    # well radius in overview px
STRIDE = 18                    # the real slide's overview stride


def _slide(wells, shape=(240, 440), rim_gaps=None, shadow_arcs=None, seed=0):
    """A synthetic overview. ``wells`` = [(cx, cy, r)]. ``rim_gaps[i]`` = (deg0, deg1) where the dark rim
    is MISSING; ``shadow_arcs[i]`` = (deg0, deg1) carrying a broad dark band at 0.78r..0.86r."""
    rng = np.random.default_rng(seed)
    h, w = shape
    yy, xx = np.mgrid[0:h, 0:w]
    img = FLOOR_LEVEL + rng.normal(0, PDMS_SD, (h, w))
    for i, (cx, cy, r) in enumerate(wells):
        d = np.hypot(xx - cx, yy - cy)
        ang = np.degrees(np.arctan2(yy - cy, xx - cx)) % 360
        inside = d <= r
        img[inside] = FLOOR_LEVEL + rng.normal(0, WELL_FLOOR_SD, int(inside.sum()))
        if shadow_arcs and shadow_arcs[i] is not None:
            a0, a1 = shadow_arcs[i]
            band = inside & (d >= 0.78 * r) & (d <= 0.86 * r) & (ang >= a0) & (ang <= a1)
            img[band] = FLOOR_LEVEL * RIM_DROP + rng.normal(0, WELL_FLOOR_SD, int(band.sum()))
        rim = inside & (d >= r - max(2.0, 0.035 * r))
        if rim_gaps and rim_gaps[i] is not None:
            a0, a1 = rim_gaps[i]
            rim &= ~((ang >= a0) & (ang <= a1))
        img[rim] = FLOOR_LEVEL * RIM_DROP + rng.normal(0, WELL_FLOOR_SD, int(rim.sum()))
    return np.clip(img, 0, 65535).astype(np.float32)


def _smooth_patch(img, cx, cy, r):
    """Fade the texture out over a disc with NO edge and NO wall — a smooth patch, not a well."""
    h, w = img.shape
    yy, xx = np.mgrid[0:h, 0:w]
    weight = np.clip((r - np.hypot(xx - cx, yy - cy)) / (0.5 * r), 0.0, 1.0)
    mean = float(img.mean())
    return (mean + (img - mean) * (1.0 - 0.9 * weight)).astype(np.float32)


def _three_in_a_row(**kw):
    return _slide([(80.0, 110.0, R_OV), (218.0, 112.0, R_OV), (356.0, 104.0, R_OV)], **kw)


def _at(wells, row, col):
    hit = [w for w in wells if w.row == row and w.col == col]
    return hit[0] if hit else None


def _warnings_from(fn):
    """Run ``fn`` and return the WARNING records this module emitted, joined.

    A handler attached straight to ``raman.wells`` rather than ``caplog``: the application configures its
    own logging with ``propagate = False``, so a fixture hanging off the root logger captures nothing here
    and a "it warned" test would pass against a warning that was never emitted.
    """
    import logging
    records = []

    class _Sink(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("raman.wells")
    sink = _Sink(level=logging.WARNING)
    logger.addHandler(sink)
    try:
        fn()
    finally:
        logger.removeHandler(sink)
    return " ".join(records)


# ------------------------------------------------------------------------------- the overview reader
def test_stride_for_brings_the_longest_side_to_about_the_target():
    assert stride_for((24933, 50000), 2800) == 18          # the real slide
    assert stride_for((100, 100), 2800) == 1               # never upsample


def test_overview_from_array_strides_and_records_the_full_frame_size():
    plane = np.arange(900 * 1500, dtype=np.float32).reshape(900, 1500)
    ov = overview_from_array(plane, target_px=300)
    assert ov.stride == 5 and ov.frame_hw == (900, 1500)
    assert ov.image.shape == (180, 300) and ov.image.dtype == np.float32
    assert np.array_equal(ov.image, plane[::5, ::5])


@pytest.mark.parametrize("layout", ["gray", "rgb", "planar"])
def test_read_overview_matches_a_plain_stride_for_every_tiff_layout(tmp_path, layout):
    """Channels must be collapsed AFTER striding, and Y/X found from the series axes — a planar tiff's
    first axis is the channel, so indexing shape[0] as the height reads 3 as the image height."""
    rng = np.random.default_rng(0)
    base = (rng.integers(0, 4000, (900, 1500)) + 20000).astype(np.uint16)
    stack = {"gray": base, "rgb": np.stack([base, base // 2, base // 3], -1),
             "planar": np.stack([base, base // 2, base // 3], 0)}[layout]
    kw = {"gray": {}, "rgb": {"photometric": "rgb"},
          "planar": {"photometric": "rgb", "planarconfig": "separate"}}[layout]
    path = tmp_path / f"{layout}.tif"
    tifffile.imwrite(str(path), stack, tile=(256, 256), bigtiff=True, **kw)
    ov = read_overview(path, target_px=300)
    assert ov.stride == 5 and ov.frame_hw == (900, 1500) and ov.image.shape == (180, 300)
    if layout == "gray":
        want = base[::5, ::5].astype(np.float32)
    elif layout == "rgb":
        want = stack[::5, ::5].mean(axis=-1)
    else:
        want = stack[:, ::5, ::5].mean(axis=0)
    assert np.allclose(ov.image, want, atol=1e-3)


# -------------------------------------------------------------------------------- the matched filter
def test_masked_mean_averages_only_the_part_of_the_kernel_that_was_in_frame():
    """A kernel hanging off the frame must average the pixels it actually covered, nothing else.

    ``fftconvolve`` pads with zeros, so dividing by the whole kernel's weight would read that padding as
    real (and very low) texture and deflate the disc mean of a border-clipped well. This is guarded here
    rather than end to end because no synthetic scene discriminates it: the normalisation scales the disc
    and the annulus term together, so a clipped well's score falls by roughly its in-frame fraction and
    stays above the candidate threshold at every clip the ``fin >= 0.5`` mask admits. The five clipped
    wells of the real slide are the end-to-end evidence, and they live behind the skipped real-slide test.
    """
    from raman.imaging.well_detection import _disc, _masked_mean
    img = np.full((80, 80), 7.0, np.float32)
    mean, frac = _masked_mean(img, _disc(0.0, 10.0))
    assert mean[40, 40] == pytest.approx(7.0, abs=1e-3), "a kernel wholly in frame averages the image"
    assert frac[40, 40] == pytest.approx(1.0, abs=1e-3)
    assert mean[0, 40] == pytest.approx(7.0, abs=1e-3), "a kernel half off the top STILL averages 7"
    assert 0.45 < frac[0, 40] < 0.60, "and reports that about half of it was in frame"


def test_matched_score_refuses_a_centre_whose_disc_is_mostly_out_of_frame():
    """The limit the in-frame masking sets, so the panel's operator is not surprised by it: a well clipped
    by more than half its area (``fin < 0.5``) is never a candidate, because less than half a disc of flat
    texture cannot be told from the smooth patches between the real wells."""
    from raman.imaging.well_detection import _matched_score
    rng = np.random.default_rng(0)
    logsd = rng.normal(8.0, 0.1, (140, 240)).astype(np.float32)
    score = _matched_score(logsd, 30.0)
    assert not np.isfinite(score[0, 0]), "a corner centre holds about a quarter of its disc"
    assert np.isfinite(score[70, 120]), "a centre in the middle of the frame must score"


# ------------------------------------------------------------------------------------- the detector
def test_finds_every_well_of_a_regular_grid_with_its_row_and_column():
    centres = [(80.0, 90.0, R_OV), (218.0, 96.0, R_OV), (356.0, 86.0, R_OV),
               (84.0, 232.0, R_OV), (220.0, 238.0, R_OV), (358.0, 228.0, R_OV)]
    wells = find_wells(_slide(centres, shape=(320, 440)), stride=STRIDE)
    assert len(wells) == 6
    assert sorted((w.row, w.col) for w in wells) == [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2)]
    for (cx, cy, r), well in zip(centres, sorted(wells, key=lambda w: (w.row, w.col))):
        assert abs(well.cx - cx * STRIDE) < 2 * STRIDE
        assert abs(well.cy - cy * STRIDE) < 2 * STRIDE
        assert abs(well.r - r * STRIDE) < 0.02 * r * STRIDE


def test_finds_a_well_whose_dark_rim_is_gone_using_the_texture_onset():
    """The real slide has three of these; without the second cue they are simply not found."""
    wells = find_wells(_three_in_a_row(rim_gaps=[None, (0.0, 359.9), None]), stride=STRIDE)
    assert len(wells) == 3, "the rim-less middle well was lost"
    middle = _at(wells, 0, 1)
    assert middle is not None
    assert abs(middle.cx - 218.0 * STRIDE) < 2 * STRIDE and abs(middle.cy - 112.0 * STRIDE) < 2 * STRIDE
    assert middle.texture_cue_frac > 0.9, "its rim points must come from the texture cue, not a dip"


def test_recovers_a_well_whose_free_fit_is_rejected_by_pinning_the_radius():
    """A broad shadow inside the wall over half the circumference drags a free fit to a radius 6-7% small
    with 3-4% RMS — outside the acceptance gate. Re-fitting with the radius pinned to the slide consensus
    recovers it, and it comes back flagged so the panel can say "check this fit"."""
    wells = find_wells(_three_in_a_row(shadow_arcs=[None, (0.0, 180.0), None]), stride=STRIDE)
    assert len(wells) == 3, "the shadowed middle well was lost"
    middle = _at(wells, 0, 1)
    assert middle is not None and middle.radius_fixed is True
    assert abs(middle.r - R_OV * STRIDE) < 0.02 * R_OV * STRIDE
    assert abs(middle.cx - 218.0 * STRIDE) < 2 * STRIDE


def test_a_smooth_patch_on_the_pdms_is_not_a_well():
    img = _smooth_patch(_slide([(80.0, 110.0, R_OV), (356.0, 104.0, R_OV)], shape=(240, 440)),
                        218.0, 112.0, R_OV)
    wells = find_wells(img, stride=STRIDE)
    assert len(wells) == 2, "a textureless patch with no wall was accepted as a well"
    assert all(abs(w.cx - 218.0 * STRIDE) > R_OV * STRIDE for w in wells)


def test_refuses_a_grid_larger_than_the_well_ids_can_name():
    img = _slide([(60.0, 55.0 + i * 98.0, 40.0) for i in range(5)], shape=(510, 130))
    with pytest.raises(ValueError, match="A1..D6"):
        find_wells(img, stride=STRIDE)


def test_two_runs_on_the_same_overview_return_identical_wells():
    img = _slide([(80.0, 110.0, R_OV), (218.0, 112.0, R_OV)], shape=(240, 320))
    assert find_wells(img, stride=STRIDE) == find_wells(img, stride=STRIDE)


def test_well_geometry_is_plain_python_floats():
    """A numpy scalar here is a latent bug, not a loud one: json.dumps accepts np.float64 because it
    subclasses float, but yaml.safe_dump raises RepresenterError on it."""
    well = find_wells(_slide([(80.0, 110.0, R_OV)], shape=(240, 240)), stride=STRIDE)[0]
    for name in ("cx", "cy", "r", "rms_px", "inlier_frac", "score"):
        assert type(getattr(well, name)) is float, f"{name} is {type(getattr(well, name))}"
    assert type(well.row) is int and type(well.radius_fixed) is bool


def test_expected_drops_the_weakest_extras_but_never_invents_a_well():
    img = _three_in_a_row()
    assert len(find_wells(img, stride=STRIDE, expected=2)) == 2
    assert len(find_wells(img, stride=STRIDE, expected=9)) == 3


def test_expected_zero_lets_the_detector_decide_and_a_negative_count_is_refused():
    """``0`` is the spec's "let the detector decide". A negative is a typo, and it used to be TRUTHY:
    ``len(acc) > -1`` held for every scene, so the detector silently returned one well fewer than it
    found. Silent data loss on a bad input must be a refusal instead."""
    img = _three_in_a_row()
    assert len(find_wells(img, stride=STRIDE, expected=0)) == 3
    with pytest.raises(ValueError, match="expected"):
        find_wells(img, stride=STRIDE, expected=-1)


def test_the_diameter_bounds_steer_the_candidate_scan_and_do_not_clamp_the_fitted_radius():
    """What the two public bounds actually do, so the panel does not label them as a size constraint.

    They bound the radius the matched filter SCANS for candidate centres. The answer comes from the rim
    fit afterwards, so a bound range that excludes the true well still returns the true radius — loudly,
    because a fitted diameter outside an explicitly requested range is warned about rather than clamped
    (clamping would mis-size a well, and dropping it would throw away a well that is really there).
    """
    img = _three_in_a_row()
    true_r = R_OV * STRIDE
    inside = []
    quiet = _warnings_from(lambda: inside.extend(find_wells(
        img, stride=STRIDE, min_diameter_px=1.6 * true_r, max_diameter_px=2.4 * true_r)))
    assert len(inside) == 3                                  # the control: bounds that DO hold the wells
    assert all(abs(w.r - true_r) < 0.02 * true_r for w in inside)
    assert "outside the requested" not in quiet, "a range that holds the wells must say nothing"
    wrong = []
    said = _warnings_from(lambda: wrong.extend(find_wells(
        img, stride=STRIDE, min_diameter_px=3000.0, max_diameter_px=5000.0)))
    assert len(wrong) == 3, "the scan bounds must not be able to lose a well that is there"
    assert all(abs(w.r - true_r) < 0.02 * true_r for w in wrong), "the fitted radius is not clamped"
    assert "outside the requested" in said, "and the mismatch must be said out loud"


def test_find_wells_refuses_diameter_bounds_that_cross_over():
    """Inverted bounds used to return an empty list, which reads as "no wells on this slide"."""
    img = _slide([(80.0, 110.0, R_OV)], shape=(240, 240))
    with pytest.raises(ValueError, match="min_diameter_px"):
        find_wells(img, stride=STRIDE, min_diameter_px=5000.0, max_diameter_px=1000.0)


def test_a_well_clipped_by_the_frame_keeps_its_true_circle_and_a_clipped_box():
    """5 of the real slide's 18 wells extend past the frame. The circle is the truth; only the box clips."""
    img = _slide([(120.0, 0.95 * R_OV, R_OV), (300.0, 150.0, R_OV)], shape=(250, 440))
    wells = find_wells(img, stride=STRIDE)
    assert len(wells) == 2
    clipped = min(wells, key=lambda w: w.cy)
    frame_hw = (250 * STRIDE, 440 * STRIDE)
    assert clipped.cy < clipped.r, "the detected circle must still hang off the top of the frame"
    assert clipped_by_frame(clipped, frame_hw) is True
    x, y, w, h = crop_box(clipped, frame_hw)
    assert x >= 0 and y == 0 and h < 2 * clipped.r, "the crop box must be clipped to the frame"
    assert not clipped_by_frame(max(wells, key=lambda w: w.cy), frame_hw)


# ------------------------------------------------------------------------------ geometry and the record
def test_crop_box_is_derived_from_the_circle_and_clipped_to_the_frame():
    """Pinned to the real well A1's fit: cx 4195.81, cy 3785.53, r 3298.80 on a 24933x50000 frame."""
    well = Well(cx=4195.814238908854, cy=3785.5252292967225, r=3298.8021014489805, row=0, col=0,
                rms_px=16.85, inlier_frac=0.99, ang_coverage=1.0, texture_cue_frac=0.02,
                radius_fixed=False, score=1.0)
    assert crop_box(well, (24933, 50000)) == (897, 486, 6598, 6599)
    off_top = Well(**{**well.__dict__, "cx": 30033.2, "cy": 3165.0, "r": 3283.1})
    assert crop_box(off_top, (24933, 50000)) == (26750, 0, 6567, 6449)
    assert clipped_by_frame(off_top, (24933, 50000)) is True


def test_crop_box_refuses_a_well_that_is_entirely_off_the_frame():
    away = Well(cx=-9000.0, cy=100.0, r=100.0, row=0, col=0, rms_px=1.0, inlier_frac=1.0,
                ang_coverage=1.0, texture_cue_frac=0.0, radius_fixed=False, score=1.0)
    with pytest.raises(ValueError, match="entirely outside"):
        crop_box(away, (24933, 50000))


def test_circle_contains_is_the_membership_rule_and_rejects_a_bad_point():
    assert circle_contains(100.0, 100.0, 10.0, 105.0, 105.0) is True
    assert circle_contains(100.0, 100.0, 10.0, 120.0, 100.0) is False
    assert circle_contains(100.0, 100.0, 10.0, float("nan"), 100.0) is False
    assert circle_contains(100.0, 100.0, 10.0, None, 100.0) is False


def test_well_to_state_round_trips_through_circle_from_state():
    well = Well(cx=4195.8, cy=3785.5, r=3298.8, row=0, col=0, rms_px=16.8, inlier_frac=0.99,
                ang_coverage=1.0, texture_cue_frac=0.0, radius_fixed=True, score=2.0)
    record = well_to_state(well)
    assert record["kind"] == "circle" and record["detector"] == "well_detection/1"
    assert record["fit"]["radius_fixed"] is True
    assert circle_from_state(record) == (4195.8, 3785.5, 3298.8)


@pytest.mark.parametrize("bad", [
    {"kind": "rect", "cx": 1.0, "cy": 1.0, "r": 1.0},
    {"kind": "circle", "cx": 1.0, "cy": 1.0, "r": 0.0},
    {"kind": "circle", "cx": 1.0, "cy": 1.0, "r": float("nan")},
    {"kind": "circle", "cx": 1.0, "cy": 1.0},                 # truncated: no radius at all
    {"kind": "circle", "cx": 1.0, "cy": 1.0, "r": None},       # present but not a number
    "not a dict",
])
def test_circle_from_state_refuses_a_record_it_cannot_trust(bad):
    with pytest.raises(ValueError):
        circle_from_state(bad)


# ------------------------------------------------------------------------------------ the real slide
REAL_SLIDE = Path(r"E:\Experiments & Raw Data\Keyence Images\Date 9_15_26"
                  r"\Full Slide All Wells 10x\Full Slide All Wells 10x.tif")

#: (row, col) -> (cx, cy, r) in parent px, as measured on 2026-09-17. Column 1 holds the three
#: rim-less wells, and their r is the slide consensus the fixed-radius refit pinned them to — all
#: three read 3274.9 exactly — so those three rows record a detector output, not an independently
#: measured diameter.
REAL_FITS = {
    (0, 0): (4195.8, 3785.5, 3298.8), (0, 1): (12493.3, 3913.2, 3274.9),
    (0, 2): (20824.0, 3736.6, 3263.9), (0, 3): (30033.2, 3164.8, 3283.2),
    (0, 4): (38200.5, 3069.6, 3258.1), (0, 5): (46552.9, 3400.1, 3227.9),
    (1, 0): (4180.0, 12755.2, 3283.1), (1, 1): (12323.7, 12768.5, 3274.9),
    (1, 2): (21018.8, 12281.1, 3263.2), (1, 3): (29653.4, 11913.3, 3308.9),
    (1, 4): (38078.5, 12038.8, 3251.1), (1, 5): (46917.2, 11734.6, 3244.3),
    (2, 0): (4526.4, 21483.5, 3309.0), (2, 1): (12586.5, 21340.0, 3274.9),
    (2, 2): (20997.7, 20753.2, 3280.4), (2, 3): (29996.3, 21678.6, 3346.3),
    (2, 4): (38694.4, 21238.6, 3269.3), (2, 5): (46957.8, 20701.4, 3297.0),
}


@pytest.mark.skipif(not REAL_SLIDE.exists(), reason="the real 18-well slide is not mounted")
def test_detects_all_eighteen_wells_of_the_real_slide():
    ov = read_overview(REAL_SLIDE)
    assert ov.stride == 18 and ov.frame_hw == (24933, 50000)
    wells = find_wells(ov.image, stride=ov.stride, expected=18)
    assert len(wells) == 18
    assert sorted({w.row for w in wells}) == [0, 1, 2]
    assert sorted({w.col for w in wells}) == [0, 1, 2, 3, 4, 5]
    diam = np.array([2 * w.r for w in wells])
    assert abs(diam.mean() - 6556.6) < 0.02 * 6556.6
    # A spread bound on the DETECTOR, not on the manufactured parts: 3 of these 18 radii were pinned
    # to the slide consensus by the fixed-radius refit, so they cannot evidence a part-to-part
    # tolerance. Over the 15 free fits alone the CV was 0.918%, over all 18 it was 0.834%; the 1.5%
    # bound holds under either framing, which is why it is the bound asserted here.
    assert 100 * diam.std(ddof=1) / diam.mean() < 1.5, "the detector's 18 radii scattered by more than 1.5%"
    for (row, col), (cx, cy, r) in REAL_FITS.items():
        well = _at(wells, row, col)
        assert well is not None, f"well at row {row} col {col} missing"
        assert math.hypot(well.cx - cx, well.cy - cy) < 25.0
        assert abs(well.r - r) < ACCEPT_RADIUS_TOL * r
    # the three wells whose dark rim is gone are the ones the panel must flag
    assert {(w.row, w.col) for w in wells if w.radius_fixed} == {(0, 1), (1, 1), (2, 1)}
    # 5 wells extend past the frame; every crop box is still inside it
    assert sum(clipped_by_frame(w, ov.frame_hw) for w in wells) == 5
    for well in wells:
        x, y, w_, h_ = crop_box(well, ov.frame_hw)
        assert x >= 0 and y >= 0 and x + w_ <= 50000 and y + h_ <= 24933
