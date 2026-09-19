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
    """The overview must OWN its pixels, which is the point of the 15 MB claim in the docstring.

    A strided view of a float32 plane shares the parent's buffer, so an Overview holding one costs no new
    bytes but pins the whole 4.99 GB plane for as long as it is held — and the next task keeps the Overview
    in a Qt panel while dropping the plane. A frozen dataclass wrapping someone else's live buffer would
    also mutate under it, which is what "same array in, same Wells out" is supposed to rule out.
    """
    plane = np.arange(900 * 1500, dtype=np.float32).reshape(900, 1500)
    ov = overview_from_array(plane, target_px=300)
    assert ov.stride == 5 and ov.frame_hw == (900, 1500)
    assert ov.image.shape == (180, 300) and ov.image.dtype == np.float32
    assert np.array_equal(ov.image, plane[::5, ::5])
    assert not np.shares_memory(ov.image, plane), "the overview aliases the caller's plane"
    assert ov.image.flags["C_CONTIGUOUS"], "and it is not contiguous, so every filter pass pays for it"
    un_strided = overview_from_array(plane, target_px=2800)
    assert un_strided.stride == 1 and not np.shares_memory(un_strided.image, plane), \
        "at stride 1 the slice is already contiguous float32, which is where aliasing hides"


def test_overview_from_array_refuses_a_channel_first_plane():
    """An array handed over in memory carries no layout, so axes 0 and 1 are taken as Y and X — which is
    exactly the assumption ``read_overview`` refuses to make, locating Y/X from the tiff series' ``axes``
    string instead. A planar (3, H, W) plane must therefore be REFUSED rather than mis-read: it used to come
    back as ``frame_hw=(3, 900)`` and a (1, 300) image, and ``find_wells`` then died with "not enough values
    to unpack" from inside the candidate scan, with nothing pointing at the layout.
    """
    with pytest.raises(ValueError, match="channel-first"):
        overview_from_array(np.zeros((3, 900, 1500), np.uint16), target_px=300)
    # The control: channel-LAST is the layout this entry point does support, and it must still collapse.
    rgb = np.stack([np.full((900, 1500), 7.0, np.float32)] * 3, axis=-1)
    ov = overview_from_array(rgb, target_px=300)
    assert ov.frame_hw == (900, 1500) and ov.image.shape == (180, 300)
    assert np.allclose(ov.image, 7.0)


def _write_layout(path, layout, base):
    """Write ``base`` as one of the tiff layouts read_overview has to cope with, and return the array the
    strided read should reproduce.

    ``pyramid`` is the one that catches a dropped resolution level: a whole-slide export is commonly
    pyramidal, and ``series.aszarr()`` without a ``level`` hands back a zarr *Group* for such a file, which
    cannot be sliced at all.
    """
    if layout == "pyramid":
        with tifffile.TiffWriter(str(path), bigtiff=True) as tw:
            tw.write(base, tile=(256, 256), subifds=2)
            tw.write(base[::2, ::2], tile=(256, 256), subfiletype=1)
            tw.write(base[::4, ::4], tile=(256, 256), subfiletype=1)
        return base[::5, ::5].astype(np.float32)
    stack = {"gray": base, "rgb": np.stack([base, base // 2, base // 3], -1),
             "planar": np.stack([base, base // 2, base // 3], 0)}[layout]
    kw = {"gray": {}, "rgb": {"photometric": "rgb"},
          "planar": {"photometric": "rgb", "planarconfig": "separate"}}[layout]
    tifffile.imwrite(str(path), stack, tile=(256, 256), bigtiff=True, **kw)
    if layout == "gray":
        return base[::5, ::5].astype(np.float32)
    if layout == "rgb":
        return stack[::5, ::5].mean(axis=-1)
    return stack[:, ::5, ::5].mean(axis=0)


@pytest.mark.parametrize("layout", ["gray", "rgb", "planar", "pyramid"])
def test_read_overview_matches_a_plain_stride_for_every_tiff_layout(tmp_path, layout):
    """Channels must be collapsed AFTER striding, and Y/X found from the series axes — a planar tiff's
    first axis is the channel, so indexing shape[0] as the height reads 3 as the image height.

    The pixel values alone cannot fail on the one thing this function exists for, because the whole-series
    fallback returns exactly the same numbers as the lazy path. So the absence of the fallback's warning is
    asserted too: on the real 2.52 GB slide that fallback is a multi-gigabyte read, and on a pyramidal file
    it is what a missing ``level=0`` silently buys.
    """
    rng = np.random.default_rng(0)
    base = (rng.integers(0, 4000, (900, 1500)) + 20000).astype(np.uint16)
    path = tmp_path / f"{layout}.tif"
    want = _write_layout(path, layout, base)
    got = []
    said = _warnings_from(lambda: got.append(read_overview(path, target_px=300)))
    ov = got[0]
    assert "lazy strided read unavailable" not in said, "the read fell back to the whole series"
    assert ov.stride == 5 and ov.frame_hw == (900, 1500) and ov.image.shape == (180, 300)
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


def _one_well(r, gap_deg, shape_mult=6, seed=0):
    """A single well of radius ``r`` whose dark rim is MISSING over ``gap_deg`` of its circumference, so how
    much of the rim survives — and therefore how much of the fit rests on cue B — is the only thing varying.
    Returns the image and the true centre."""
    h = w = int(shape_mult * r)
    img = _slide([(w / 2.0, h / 2.0, r)], shape=(h, w), seed=seed,
                 rim_gaps=[(0.0, float(gap_deg))] if gap_deg > 0 else None)
    return img, w / 2.0, h / 2.0


@pytest.mark.parametrize("r", [40.0, 60.0, 90.0])
def test_the_fitted_radius_does_not_depend_on_which_rim_cue_found_the_wall(r):
    """A well's reported DIAMETER must not depend on how much of its dark rim survived.

    The two rim cues are averaged by the same MAD loop, which does not reject the minority one, so any offset
    between them walks straight into the fitted radius in proportion to ``texture_cue_frac``. It did: cue B
    used to threshold the local SD at a flat 8x the well floor's own SD and then add a flat 1 px, which put it
    about 1 overview px outside cue A and produced a clean monotone dose-response — +0.33% of the radius with
    the rim intact rising to +1.82% with the rim wholly gone, ~0.5% of PARENT diameter at stride 18 on a
    number the panel shows and the per-well size statistics consume.

    This drives the FREE fit directly, because that is the only place the bias is visible. End to end it is
    hidden exactly as it was on the real slide: a rim-less well usually fails the acceptance gate and is
    re-fitted with its radius PINNED to the slide consensus, so it reports the consensus rather than its own
    measurement. That is also why a slide whose rims are mostly gone is the dangerous case — there cue B
    passes the strong gate, SETS the consensus, and every well on the slide inherits the offset.
    """
    from raman.imaging.well_detection import _refine, _rim_cue_maps
    fits = {}
    for gap in (0, 90, 180, 270, 360):
        img, cx, cy = _one_well(r, gap)
        fit = _refine(img, cx, cy, r, maps=_rim_cue_maps(img))
        assert fit is not None, f"a {gap} degree rim gap lost the well entirely"
        fits[gap] = fit
    # The control first, and a check that the cue mix really did move — equal radii would otherwise prove
    # nothing about the cues if both scenes had been fitted from the dark band alone.
    assert fits[0]["texture_cue_frac"] < 0.02, "the intact rim must be fitted from the dark band"
    assert fits[360]["texture_cue_frac"] > 0.9, "the rim-less well must be fitted from the texture onset"
    assert 0.3 < fits[180]["texture_cue_frac"] < 0.7, "half a rim must give a genuinely MIXED fit"
    control = fits[0]["r"]
    for gap, fit in fits.items():
        off = abs(fit["r"] / control - 1)
        assert off < 0.2 * ACCEPT_RADIUS_TOL, (
            f"a {gap} degree rim gap moved the fitted radius by {100 * off:.2f}% of it "
            f"({fit['r']:.3f} against the intact rim's {control:.3f}), so the reported diameter depends on "
            f"the cue; texture_cue_frac was {fit['texture_cue_frac']:.2f}")


def test_cue_b_declines_rather_than_inventing_a_rim_when_the_pdms_is_barely_textured():
    """Cue B places the wall at the half-rise between the well floor's local SD and the PDMS plateau's, so it
    needs those two to be genuinely different. When they are not, the half-rise threshold sits inside the
    floor's own scatter, so the "onset" is found early and the rim comes back at the wrong radius: measured
    on a rim-less well at 1.56x contrast, dropping this guard gives 690 cue-B rim points at a median radius
    of 54.2 against a true 60 and a free fit of 50.6 — a well 16% too small, and one that could set the
    slide consensus. Declining is the only safe answer.

    The control is the same scene at 2.22x, where cue B must still fire and still be right: a guard that
    simply switched cue B off would pass the first half of this test.
    """
    from raman.imaging.well_detection import _rim_cue_maps, _rim_points

    def rim_less(pdms_sd):
        rng = np.random.default_rng(0)
        h = w = 360
        cx = cy = 180.0
        yy, xx = np.mgrid[0:h, 0:w]
        img = FLOOR_LEVEL + rng.normal(0, pdms_sd, (h, w))
        inside = np.hypot(xx - cx, yy - cy) <= R_OV
        img[inside] = FLOOR_LEVEL + rng.normal(0, 450.0, int(inside.sum()))   # the real slide's floor SD
        return np.clip(img, 0, 65535).astype(np.float32), cx, cy

    img, cx, cy = rim_less(700.0)                    # 1.56x: no plateau worth the name
    pts, _n = _rim_points(img, cx, cy, R_OV, maps=_rim_cue_maps(img))
    assert pts.size == 0 or pts[:, 3].sum() == 0, "cue B invented a rim out of the floor's own scatter"
    img, cx, cy = rim_less(1000.0)                   # 2.22x: above the guard, and it must still work
    pts, _n = _rim_points(img, cx, cy, R_OV, maps=_rim_cue_maps(img))
    assert pts.size and pts[:, 3].sum() > 0.9 * len(pts), "the control lost cue B altogether"
    found = np.hypot(pts[:, 1] - cx, pts[:, 2] - cy)
    assert abs(float(np.median(found)) - R_OV) < 0.02 * R_OV, "and the rim it found must be the wall"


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


def test_a_circle_the_detector_calls_unfittable_does_not_set_the_slide_consensus():
    """The consensus radius is what every ``radius_fixed`` well REPORTS as its diameter, so only a circle
    the detector would itself accept may vote on it.

    The smooth patch is the case that separates the two gates. It is support-rich and fully covered — 98.9%
    of its rays end up inliers, over all 36 angular bins — while fitting terribly: r = 49.42 overview px at
    an RMS of 6.3% of that radius, three times the 2% (``ACCEPT_RMS_FRAC``) the acceptance gate allows. A
    strong set that asked only for support and coverage therefore let a circle the detector was about to
    refuse into the vote that sizes every other well.

    With three real wells the median hides that, and every other scene in this file has at least two, which
    is why this went unseen. With ONE real well it does not hide: the consensus came out at the median of
    60.21 and 49.42, so the single genuine well was re-fitted with its radius pinned to 54.81 — 8.6% under
    the true radius, and 9.0% under its own excellent free fit of 60.21 — and handed back flagged
    ``radius_fixed``, as though its rim had been inferred rather than measured.
    """
    from raman.imaging.well_detection import (
        ACCEPT_RMS_FRAC, STRONG_ANG_COVERAGE, STRONG_INLIER_FRAC, _fit_candidates, _refine, _rim_cue_maps,
        _scan_candidates)
    ov = _smooth_patch(_slide([(80.0, 110.0, R_OV)], shape=(240, 440)), 218.0, 112.0, R_OV)
    r_dom, cands = _scan_candidates(ov, float(STRIDE), None, None)
    # The control first, at the seam and from the candidate the scan really produced: the patch has to be
    # support-strong AND fit badly, or this scene stops exercising the gate and the test would pass for the
    # wrong reason (the patch dropping out as a candidate, or failing to fit at all).
    maps = _rim_cue_maps(ov)
    patch = [_refine(ov, x, y, r_dom, maps=maps)
             for x, y, _sc in cands if math.hypot(x - 218.0, y - 112.0) < 5.0]
    assert patch and patch[0] is not None, "the smooth patch is no longer a candidate that fits at all"
    assert (patch[0]["inlier_frac"] >= STRONG_INLIER_FRAC
            and patch[0]["ang_coverage"] >= STRONG_ANG_COVERAGE), \
        "the patch is no longer support-strong, so this scene no longer reaches the consensus gate"
    assert patch[0]["rms"] >= ACCEPT_RMS_FRAC * patch[0]["r"], \
        "and the detector must still consider this circle unfittable"
    _fits, consensus = _fit_candidates(ov, cands, r_dom)
    assert abs(consensus - R_OV) < 0.02 * R_OV, (
        f"the slide consensus came out at {consensus:.2f} overview px against a true {R_OV}, so a circle "
        f"the acceptance gate refuses was allowed to vote on the diameter every pinned well reports")
    wells = find_wells(ov, stride=STRIDE)
    assert len(wells) == 1, "the smooth patch was accepted as a well"
    assert abs(wells[0].cx - 80.0 * STRIDE) < 2 * STRIDE, "the surviving circle is the real well"
    assert abs(wells[0].r - R_OV * STRIDE) < 0.02 * R_OV * STRIDE, (
        f"the one real well reported a radius of {wells[0].r / STRIDE:.2f} overview px against a true "
        f"{R_OV}, having been pinned to a consensus an unfittable circle helped set")
    assert wells[0].radius_fixed is False, \
        "a well whose own free fit is good must not come back flagged as inferred"


def test_a_frame_with_no_strong_fit_is_sized_by_the_free_fits_the_gate_would_accept():
    """With no "clearly good" fit on the frame, the consensus used to fall back to the matched filter's
    scanned radius ``r_dom`` — and that radius is not a measurement. Measured on this file's own scenes it
    runs 13-17% small on a well with a dark rim (50.99 against a true 60, 33.27 against 40, 76.48 against
    90), which is three times ``ACCEPT_RADIUS_TOL``: no free fit can agree with it, and the refit pinned to it
    fails too. So a frame whose only wells are clipped by its border came back EMPTY, even when a well's own
    free fit was excellent, and nothing said so.

    This scene is the smallest such frame: one well hanging 40% of its radius off the top. Its free fit
    comes back at r = 60.17 with an RMS of 0.40% of it, which passes every arm of the acceptance gate, but
    its angular coverage of 0.72 is under the strong gate's 0.85 because the frame cut the rest of its rim
    away — so it could not set the consensus, the consensus fell to r_dom = 52.30, and the well was refused.
    """
    from raman.imaging.well_detection import (
        ACCEPT_ANG_COVERAGE, ACCEPT_INLIER_FRAC, ACCEPT_RMS_FRAC, STRONG_ANG_COVERAGE, STRONG_INLIER_FRAC,
        _refine, _rim_cue_maps, _scan_candidates)
    ov = _slide([(120.0, 0.6 * R_OV, R_OV)], shape=(240, 240))
    r_dom, cands = _scan_candidates(ov, float(STRIDE), None, None)
    # The control first, at the seam and from the candidates the scan really produced: no free fit may be
    # strong (or this scene never reaches the fallback), one must pass every acceptance arm (or there is
    # nothing it could be sized by), and r_dom must be too far off to accept that fit (or the old fallback
    # would have worked and this test would pass for the wrong reason).
    maps = _rim_cue_maps(ov)
    free = [f for f in (_refine(ov, x, y, r_dom, maps=maps) for x, y, _sc in cands) if f is not None]

    def good(f):
        return math.isfinite(f["r"]) and f["rms"] < ACCEPT_RMS_FRAC * f["r"]

    assert free and not any(good(f) and f["inlier_frac"] >= STRONG_INLIER_FRAC
                            and f["ang_coverage"] >= STRONG_ANG_COVERAGE for f in free), \
        "a free fit on this frame is strong, so the scene no longer exercises the fallback"
    passing = [f for f in free if good(f) and f["inlier_frac"] >= ACCEPT_INLIER_FRAC
               and f["ang_coverage"] >= ACCEPT_ANG_COVERAGE]
    assert len(passing) == 1, "the clipped well's free fit no longer passes the acceptance arms"
    assert abs(r_dom / passing[0]["r"] - 1) >= ACCEPT_RADIUS_TOL, \
        "r_dom is close enough to the truth here that the old fallback would have accepted the well"
    wells = find_wells(ov, stride=STRIDE)
    assert len(wells) == 1, (f"the frame-clipped well was refused: its free fit of r = "
                             f"{passing[0]['r']:.2f} could not agree with a consensus of r_dom = {r_dom:.2f}")
    well = wells[0]
    assert abs(well.r / STRIDE - passing[0]["r"]) < 0.02 * passing[0]["r"], "it is sized by its own fit"
    assert abs(well.r - R_OV * STRIDE) < 0.02 * R_OV * STRIDE
    assert abs(well.cx - 120.0 * STRIDE) < 2 * STRIDE and abs(well.cy - 0.6 * R_OV * STRIDE) < 2 * STRIDE
    assert well.radius_fixed is False, "a radius measured from the well's own rim is not an inferred one"


def test_a_frame_nothing_can_size_warns_instead_of_returning_an_empty_slide_silently():
    """One well whose free fit is refused (a broad shadow drags it 7% small at 3.5% RMS) and nothing else on
    the frame to size it by: the consensus can only be the scanned ``r_dom``, which is biased small, and the
    detector returns no wells. That outcome is honest — nothing here measured the radius — but it used to be
    SILENT when no ``expected`` count was given, so the caller read an empty list as an empty slide. Both
    halves must now be said: that the consensus fell back to the scanned radius, and that nothing was found.
    """
    from raman.imaging.well_detection import (
        ACCEPT_ANG_COVERAGE, ACCEPT_INLIER_FRAC, ACCEPT_RMS_FRAC, _refine, _rim_cue_maps, _scan_candidates)
    ov = _slide([(120.0, 120.0, R_OV)], shape=(240, 240), shadow_arcs=[(0.0, 180.0)])
    r_dom, cands = _scan_candidates(ov, float(STRIDE), None, None)
    # The control: the scene really has a candidate, and no free fit the acceptance gate would take.
    maps = _rim_cue_maps(ov)
    free = [f for f in (_refine(ov, x, y, r_dom, maps=maps) for x, y, _sc in cands) if f is not None]
    assert free, "the shadowed well is no longer a candidate that fits at all"
    assert not any(math.isfinite(f["r"]) and f["rms"] < ACCEPT_RMS_FRAC * f["r"]
                   and f["inlier_frac"] >= ACCEPT_INLIER_FRAC and f["ang_coverage"] >= ACCEPT_ANG_COVERAGE
                   for f in free), "a free fit now passes the gate, so this scene no longer reaches r_dom"
    found = []
    said = _warnings_from(lambda: found.extend(find_wells(ov, stride=STRIDE)))
    assert found == []
    assert "scanned radius" in said, "the consensus fell back to r_dom without a word"
    assert "found no wells" in said, "an empty result was handed back as though the slide were empty"


def _fit(cx, cy, r=60.0, score=1.0):
    """One entry of the dict list ``_accept_and_grid`` consumes, good enough to pass the acceptance gate."""
    return {"cx": cx, "cy": cy, "r": r, "rms": 0.4, "inlier_frac": 0.99, "ang_coverage": 1.0,
            "texture_cue_frac": 0.0, "radius_fixed": False, "score": score, "cand": (cx, cy)}


def test_refuses_two_wells_that_cluster_into_the_same_grid_cell():
    """Two accepted circles can share a (row, col) and so share a well id, which the spec names as a silent
    loss: the duplicate rows collapse to one region, the acquired well vanishes from the combo, and the next
    sync deletes its region from state. This is the function that mints those ids, and it already refuses the
    other well-id hazard from the same spec bullet (a grid past 4 x 6) three lines earlier.

    Driven at the seam rather than through ``find_wells``, and deliberately so: the candidate stage suppresses
    peaks closer than 1.6 radii while a grid cell's diagonal is only about 1.41 radii, so no synthetic scene
    puts two candidates in one cell. It is reachable all the same, because the rim fit MOVES a centre after
    the candidates are chosen — two candidates 1.6 radii apart whose fits drift together end up past the
    overlap test at 1.05 radii but inside one cell — and it becomes reachable by construction the moment
    either of those two constants is retuned. So the guard is held here, where it can actually be exercised.
    """
    from raman.imaging.well_detection import _accept_and_grid
    # The control first: the same pair, far enough apart in x to be two columns, must be named normally. Its y
    # offset of 48 px is under the 60 px gap, so this is one row of two wells — the rotated-grid case.
    acc, row_of, col_of, rows, cols = _accept_and_grid([_fit(100.0, 100.0), _fit(240.0, 148.0)], 60.0)
    assert len(acc) == 2 and (rows, cols) == (1, 2)
    assert sorted((row_of[i], col_of[i]) for i in range(2)) == [(0, 0), (0, 1)]
    # Now diagonally inside one cell: 48 px apart in both x and y (under the 60 px gap, so one row group and
    # one column group), but 67.9 px apart overall, so the overlap test keeps both.
    with pytest.raises(ValueError, match="same grid cell"):
        _accept_and_grid([_fit(100.0, 100.0), _fit(148.0, 148.0)], 60.0)


def test_the_expected_trim_drops_the_worst_fit_and_not_the_dimmest_candidate():
    """When more circles are accepted than expected, the one dropped must be the worst FIT.

    Acceptance walks the fits best-supported first, so ranking the trim by the matched filter's candidate
    response instead put two different orderings of "weakest" in one function. The two disagree in general —
    a bright smooth patch scores well and fits badly — so the trim could keep a false positive in preference
    to a real well. Driven at the seam because no synthetic scene produces a high-scoring bad fit alongside
    a low-scoring good one on purpose.
    """
    from raman.imaging.well_detection import _accept_and_grid
    bright_but_ragged = {**_fit(100.0, 100.0, score=5.0), "inlier_frac": 0.30, "rms": 1.1}
    dim_but_clean = {**_fit(240.0, 100.0, score=1.0), "inlier_frac": 0.99, "rms": 0.2}
    # The control first: with nothing to trim, both of these pass the acceptance gate.
    both, _r, _c, _nr, _nc = _accept_and_grid([bright_but_ragged, dim_but_clean], 60.0)
    assert len(both) == 2
    kept, _r, _c, _nr, _nc = _accept_and_grid([bright_but_ragged, dim_but_clean], 60.0, want=1)
    assert len(kept) == 1
    assert kept[0]["cx"] == 240.0, "the trim kept the brighter candidate over the better fit"


def test_refuses_a_grid_larger_than_the_well_ids_can_name():
    img = _slide([(60.0, 55.0 + i * 98.0, 40.0) for i in range(5)], shape=(510, 130))
    with pytest.raises(ValueError, match="A1..D6"):
        find_wells(img, stride=STRIDE)


def test_two_runs_on_the_same_overview_return_identical_wells():
    """The first result's CONTENT is asserted before the two are compared, because a determinism test that
    only compares two calls to each other holds just as well on ``[] == []`` — it would stay green if the
    detector stopped finding the wells in this scene altogether."""
    img = _slide([(80.0, 110.0, R_OV), (218.0, 112.0, R_OV)], shape=(240, 320))
    first = find_wells(img, stride=STRIDE)
    assert len(first) == 2, "there is nothing to be deterministic about"
    assert all(abs(w.r - R_OV * STRIDE) < 0.02 * R_OV * STRIDE for w in first)
    assert first == find_wells(img, stride=STRIDE)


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


@pytest.mark.parametrize("bad", [-1, 0.5, 2.5, float("inf"), float("nan")])
def test_expected_zero_lets_the_detector_decide_and_a_bad_count_is_refused(bad):
    """``0`` is the spec's "let the detector decide". Anything that is not a whole count is a typo, and
    every such value used to cause the SAME silent data loss by a different route: ``-1`` was truthy, so
    ``len(acc) > -1`` held for every scene and one well was dropped without a word; ``0.5`` is truthy too
    and truncates to ``want = 0``, so EVERY well found was dropped and the caller got an empty slide.
    Silent loss on a bad input must be a refusal instead.

    The two non-finite values are here because the refusal has to be the documented one, whatever the route:
    an infinity raised ``OverflowError`` out of ``int()``, which a caller guarding a restored or spin-box
    value with ``except ValueError`` does not catch at all, and a NaN raised CPython's own ValueError, whose
    message never mentions ``expected``."""
    img = _three_in_a_row()
    assert len(find_wells(img, stride=STRIDE, expected=0)) == 3
    assert len(find_wells(img, stride=STRIDE, expected=3.0)) == 3, "a whole count as a float is fine"
    with pytest.raises(ValueError, match="expected"):
        find_wells(img, stride=STRIDE, expected=bad)


@pytest.mark.parametrize("kwargs", [
    {"min_diameter_px": -100.0},          # each bound has to be refused on its own: the cross-over check
    {"max_diameter_px": -100.0},          # needs BOTH to be given, so alone these used to slip past it
    {"min_diameter_px": 0.0},
    {"max_diameter_px": 0.0},
])
def test_find_wells_refuses_a_diameter_bound_that_is_not_a_positive_size(kwargs):
    """A negative or zero bound is never a search range. On its own it does not even fail loudly: it
    collapses the radius scan onto its 2-overview-pixel floor, so no candidate is ever found and the
    caller reads the empty list as "no wells on this slide"."""
    img = _slide([(80.0, 110.0, R_OV)], shape=(240, 240))
    with pytest.raises(ValueError, match="diameter_px"):
        find_wells(img, stride=STRIDE, **kwargs)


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
