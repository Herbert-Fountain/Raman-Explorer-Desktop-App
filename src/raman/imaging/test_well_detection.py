"""Tests for well_detection — finding the circular PDMS wells on a whole-slide bright field.

The synthetic slides are built to the anatomy MEASURED on the real 18-well slide (2026-09-17): a flat
glass floor inside each well, machined PDMS around it with ~8x the local standard deviation, and a dark
band just inside the wall. Three scenes reproduce the three things that actually broke detection there:

* ``rim_gaps`` — a well whose dark rim is gone (the real wells at column 1 of every row: 95%, 99% and 37%
  of their inlier rim points come from the texture-onset cue). Guards that cue.
* ``shadow_arcs`` — a broad dark shadow band well inside the wall over part of the circumference, so the
  first rise on those rays is at 0.86r and a FREE circle fit compromises between two radii, coming out 6-7%
  small at 3-4% RMS and failing the acceptance gate. Guards the fixed-radius refit.
* ``_rim_less_well_beside_smooth_pdms`` — a rim-less well with cells on its floor and a smooth PDMS patch
  beside it, the anatomy that cost the real slide two of its eighteen wells. Guards cue B's plateau.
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


#: A 2 x 3 grid, the smallest scene with enough unambiguous wells for the lattice to be fitted
#: (``_arbitrate_on_the_lattice`` needs four), which is what recovers a well whose wall is gone.
GRID_2X3 = [(80.0, 90.0, R_OV), (218.0, 96.0, R_OV), (356.0, 86.0, R_OV),
            (84.0, 232.0, R_OV), (220.0, 238.0, R_OV), (358.0, 228.0, R_OV)]


def test_finds_a_well_whose_dark_rim_is_gone_from_the_lattice_the_others_define():
    """The real slide has three of these — two with no wall left at all — and this is what recovers them.

    A wall that is not there casts no edge vote, so the missing well produces no candidate of its own. What
    finds it is the grid the other five imply: a position the lattice predicts is judged at the confirming
    bar (``ON_GRID_STRENGTH``) rather than the discovering one, and the flat floor still there is enough to
    confirm it. Recovered is not measured, so it comes back flagged ``radius_fixed`` — which is exactly what
    "check this fit" means in the panel.

    In a 2 x 3 grid and not three in a row, because two neighbours cannot tell you the pitch between them:
    with a middle well missing from a row of three the measured step is twice the truth and the lattice
    predicts nothing where the well is. That is a stated limit of this detector, not an accident of the
    scene (:func:`~raman.imaging.well_detection._arbitrate_on_the_lattice`).
    """
    wells = find_wells(_slide(GRID_2X3, shape=(320, 440),
                              rim_gaps=[None, (0.0, 359.9), None, None, None, None]), stride=STRIDE)
    assert len(wells) == 6, "the rim-less well was lost"
    missing = _at(wells, 0, 1)
    assert missing is not None
    assert abs(missing.cx - 218.0 * STRIDE) < 3 * STRIDE and abs(missing.cy - 96.0 * STRIDE) < 3 * STRIDE
    assert missing.radius_fixed is True, "a well recovered from the lattice must say so"
    # And its fit numbers are ABSENT, not zero. Nothing read this circle's wall, and an rms of 0.0 px
    # saved into ``slide_region_wells`` reads as a PERFECT fit to every later reader of that record and
    # to any methods table quoting it. The convention this codebase already uses for a circle nobody
    # fitted is None (``targeting_slide_regions._circle_state``: silence about a fit is not evidence of
    # one). ``fit_verdict`` short-circuits on ``radius_fixed``, so this is invisible in the panel and
    # shows up only where it is persisted — which is why nothing caught it.
    assert missing.rms_px is None and missing.inlier_frac is None, \
        "a wall nobody read must not be saved as a wall followed perfectly"
    assert missing.ang_coverage is None and missing.texture_cue_frac is None
    assert well_to_state(missing)["fit"]["rms_px"] is None, \
        "and the stored record must not float() that absence back into a 0.0"
    measured = _at(wells, 0, 0)
    assert measured is not None and type(measured.rms_px) is float, \
        "the control: a well whose wall WAS read still carries its residual, as a plain float"


def test_the_expected_trim_ranks_a_circle_with_no_wall_reading_last_among_equals():
    """The trim's tie-break is the wall residual, and a circle nothing measured has none.

    Ordered as ``math.inf`` and not as the 0.0 the absence used to be stored as: 0.0 sorted an unmeasured
    circle AHEAD of every measured well, so an ``expected`` trim kept the guesses and dropped the
    measurements. ``sorted`` reaches the tie-break only on equal cue strength, which is also the one place
    a ``None`` in the key raises instead of sorting.
    """
    from raman.imaging.well_detection import _trim_rank
    measured = {"score": 5.0, "rms": 12.0}
    unmeasured = {"score": 5.0, "rms": None}
    assert sorted([unmeasured, measured], key=_trim_rank) == [measured, unmeasured]
    assert _trim_rank({"score": 9.0, "rms": None}) < _trim_rank(measured), \
        "cue strength still decides first: a strong unmeasured circle outranks a weak measured one"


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


def _rim_less_well_beside_smooth_pdms(*, patch=True, cells=True, seed=0):
    """One rim-less well with cells on its glass floor, and PDMS whose texture sweeps from machined to
    smooth around it — the anatomy measured at the real slide's column 1, rows 0 and 1.

    ``patch`` and ``cells`` switch the two halves of that anatomy off, which is what makes the control
    arms of the test below possible. Returns the image and the true centre.
    """
    rng = np.random.default_rng(seed)
    r = 90.0
    h = w = int(3.0 * r)
    cx = cy = w / 2.0
    yy, xx = np.mgrid[0:h, 0:w]
    ang = np.arctan2(yy - cy, xx - cx)
    # log-linear sweep from machined PDMS to a smooth patch, so the per-ray outer levels are a CONTINUUM
    # with a dark tail rather than two clean populations: that is what the real slide shows (the per-ray
    # outer local SD around its r1c1 runs 386 at the 10th percentile to 4769 at the 90th).
    smooth = (1 - np.cos(ang)) / 2.0 if patch else np.zeros_like(ang)
    img = (FLOOR_LEVEL + rng.normal(0, 1.0, (h, w)) * (PDMS_SD * (420.0 / PDMS_SD) ** smooth))
    inside = np.hypot(xx - cx, yy - cy) <= r
    img[inside] = FLOOR_LEVEL + rng.normal(0, 450.0, int(inside.sum()))      # NO dark rim anywhere
    if cells:
        for _ in range(90):                                                  # cells on the glass floor
            a, rr = rng.uniform(0, 2 * np.pi), rng.uniform(0.72, 0.95) * r
            blob = np.hypot(xx - (cx + rr * math.cos(a)), yy - (cy + rr * math.sin(a))) <= 2.0
            img[blob] = FLOOR_LEVEL + rng.normal(0, 1500.0, int(blob.sum()))
    return np.clip(img, 0, 65535).astype(np.float32), cx, cy, r


def test_a_smooth_patch_beside_a_well_must_not_drag_cue_b_onto_the_cells_on_its_floor():
    """Cue B's threshold is the half-rise between the well floor's local SD and the PDMS plateau's, so the
    PLATEAU has to be the level the machined PDMS reaches — not the level a smooth patch beside the well
    drags the average down to. Where it is, the threshold falls below the local SD of the cells lying on the
    well's own glass floor, cue B stops at the first cell it meets, and the rim comes back several per cent
    small.

    This is the real slide's failure, and it cost two of its eighteen wells. Around its well at row 1,
    column 1 the per-ray outer local SD runs from 386 (10th percentile, on the smooth patch) to 4769 (90th,
    on machined PDMS); the plain median of those rays is 2303, which puts the threshold at 1642, and at that
    threshold 56% of the rays stop before 0.95 r — on cells, not on the wall — and the rim points land a
    median 18.2 overview px inside a 182 px radius. Dropping the dark tail first gives 2957, a threshold of
    2102, and 35% of rays stopping early instead of 56%.

    On this synthetic copy of that anatomy, dropping the guard gives a median rim radius of 75.5 against a
    true 90 — 16% small — and a free fit the acceptance gate refuses, so the well is lost outright. The two
    controls are what stop this passing for the wrong reason: the same scene without the patch, and without
    the cells, must both still be fitted right, so a "guard" that merely raised the threshold everywhere
    would not pass.
    """
    from raman.imaging.well_detection import _rim_cue_maps, _passes_fit_quality, _refine, _rim_points

    def rim_radius(**kw):
        img, cx, cy, r = _rim_less_well_beside_smooth_pdms(**kw)
        maps = _rim_cue_maps(img)
        pts, _n = _rim_points(img, cx, cy, r, maps=maps)
        assert pts.size and pts[:, 3].mean() > 0.9, "the scene must be fitted from the texture cue"
        found = float(np.median(np.hypot(pts[:, 1] - cx, pts[:, 2] - cy)))
        return found, r, (cx, cy), _refine(img, cx, cy, r, fixed_r=r, maps=maps)

    found, r, (cx, cy), pinned = rim_radius()
    assert abs(found - r) < 0.02 * r, (
        f"cue B put the rim at {found:.2f} against a true {r:.1f} — it stopped on the cells inside the "
        f"well, because the smooth patch beside it dragged the plateau, and so the threshold, down")
    # This well is recovered the way the real slide's two were: the radius pinned to the slide consensus,
    # the centre solved from the rim points. That only works if the rim points are ON the wall.
    assert pinned is not None and _passes_fit_quality(pinned), "the pinned refit must survive the gate"
    assert math.hypot(pinned["cx"] - cx, pinned["cy"] - cy) < 0.02 * r, "and land on the well"
    for control in ({"patch": False}, {"cells": False}):
        found, r, _c, _fit = rim_radius(**control)
        assert abs(found - r) < 0.02 * r, (
            f"the control scene ({control}) came back at {found:.2f} against a true {r:.1f}: the guard "
            f"must not move cue B on a well that never had this problem")


def test_the_plateau_ignores_the_rays_in_its_dark_tail_and_is_the_plain_median_without_one():
    """The estimator itself, away from any image: it is the median of the rays whose outer band is at least
    half the plain median — so a minority of dark rays cannot pull it down, and on rays that all agree it is
    EXACTLY the plain median, which is what keeps it from moving the calibrated cue-B threshold on an
    ordinary well. The last arm states the limit rather than leaving it in prose: a MAJORITY of dark rays
    defeats it, because then the plain median is itself the dark level.
    """
    from raman.imaging.well_detection import _plateau_sd

    def plateau(values):
        tex = np.repeat(np.asarray(values, float)[:, None], 10, axis=1)
        return _plateau_sd(tex, np.ones_like(tex, bool), outer_frac=0.0)

    machined = np.linspace(2500.0, 5000.0, 40)          # unevenly machined PDMS, as the real slide is
    assert plateau(machined) == pytest.approx(float(np.median(machined))), "no dark tail: it must not move"
    with_tail = np.concatenate([machined, np.linspace(300.0, 1200.0, 24)])    # 38% of rays on a patch
    assert plateau(with_tail) == pytest.approx(float(np.median(machined)), rel=1e-9), (
        "the dark rays must be dropped, not averaged in")
    assert float(np.median(with_tail)) < 0.85 * plateau(with_tail), (
        "and the plain median really would have been dragged down — otherwise this proves nothing")
    # the honest limit, stated as a test rather than only in prose: a MAJORITY of dark rays defeats it
    mostly_dark = np.concatenate([machined, np.linspace(300.0, 1200.0, 60)])
    assert plateau(mostly_dark) < 0.5 * float(np.median(machined)), (
        "with most of the annulus smooth the plain median is itself the dark level, so almost nothing is "
        "dropped and the estimate stays down there — this is the limit, not a bug to paper over")


def test_one_radius_for_the_slide_stops_a_shadowed_well_reporting_its_own_wrong_size():
    """A broad dark shadow inside the wall over half the circumference is what pulled a per-well radius 6-7%
    small, and on the real slide a thick rim pulled one 12.5% LARGE — a failure Herb caught by eye in a
    figure when no number had flagged it.

    Pinning is what removes the whole class: the slide has one radius, agreed by its wells, and every circle
    carries it, so a shadow on one well cannot change the size of that well or of any other. Measured on its
    neighbours' agreement here, not on its own rim.
    """
    wells = find_wells(_three_in_a_row(shadow_arcs=[None, (0.0, 180.0), None]), stride=STRIDE)
    assert len(wells) == 3, "the shadowed middle well was lost"
    middle = _at(wells, 0, 1)
    assert middle is not None
    assert abs(middle.r - R_OV * STRIDE) < ACCEPT_RADIUS_TOL * R_OV * STRIDE
    assert abs(middle.cx - 218.0 * STRIDE) < 2 * STRIDE
    assert len({round(w.r, 6) for w in wells}) == 1, "the shadowed well reported a size of its own"


def test_a_smooth_patch_off_the_grid_is_not_a_well():
    """A flat patch with no wall at all, where the lattice says no well belongs — the anatomy of the smooth
    zones between the real slide's wells, which plain Hough turned into circles.

    What rejects it is the lattice and not a threshold, so the scene needs a grid to be off: on a frame with
    fewer than four unambiguous wells there is nothing to arbitrate with, and by the flatness cue alone a
    well-sized flat patch IS a well. That limit is stated at
    :func:`~raman.imaging.well_detection._arbitrate_on_the_lattice` rather than papered over here.
    """
    img = _smooth_patch(_slide(GRID_2X3, shape=(320, 440)), 160.0, 160.0, R_OV)
    wells = find_wells(img, stride=STRIDE)
    assert len(wells) == 6, "the off-grid flat patch changed the count"
    for well in wells:
        assert math.hypot(well.cx - 160.0 * STRIDE, well.cy - 160.0 * STRIDE) > R_OV * STRIDE, \
            "a textureless patch with no wall, off the grid, was accepted as a well"


@pytest.mark.parametrize("scene,why", [
    ("leftover_flat_area", "some wells are probably a different size"),
    ("no_radius_agreement", "do not agree on a size"),
])
def test_every_refusal_reaches_the_operator_and_names_the_next_action(scene, why):
    """An empty list is not a refusal, and the difference is invisible in the return value.

    So both channels are asserted, for BOTH of the two refusals this detector has: the ``notes`` list a panel
    shows, and this module's own WARNING log for a caller that passes no ``notes``. Returning nothing without
    a word is what let one frame read as an empty slide. Each sentence has to name what the operator should
    do NEXT, because the operator is the only one who can act on it.

    The second scene reaches the agreement refusal through a search range that excludes its wells, which is
    one route to it rather than the only one — what is under test here is the channels, not the cause.
    """
    if scene == "leftover_flat_area":
        img, kw = _neg_two_sizes(), {}
    else:
        img, kw = _three_in_a_row(), {"min_diameter_px": 3000.0, "max_diameter_px": 5000.0}
    notes, found = [], []
    said = _warnings_from(lambda: found.extend(find_wells(img, stride=1, notes=notes, **kw)))
    assert found == [], f"{scene} was expected to refuse"
    assert any(why in str(n) for n in notes), f"{scene}: notes were {notes!r}"
    assert any("press Find Wells again" in str(n) for n in notes), \
        f"{scene}: the refusal names no next action: {notes!r}"
    assert why in said, f"{scene}: the refusal was not logged either"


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
    """Asserted on the naming step itself, which both detection paths share: a well id outside A1..D6 files
    its returned spectra under no well at all, so the grid has to be refused rather than quietly renamed.

    Not driven through ``find_wells`` on a five-row scene any more, because what such a scene exercises is
    whichever radius the sweep settles on — it refused on the leftover-flat check instead and never reached
    the naming step, so the test passed for a reason that had nothing to do with well ids.
    """
    from raman.imaging.well_detection import _name_grid
    five_rows = [_fit(60.0, 55.0 + i * 98.0, r=40.0) for i in range(5)]
    with pytest.raises(ValueError, match="A1..D6"):
        _name_grid(five_rows, 40.0)
    seven_cols = [_fit(55.0 + i * 98.0, 60.0, r=40.0) for i in range(7)]
    with pytest.raises(ValueError, match="A1..D6"):
        _name_grid(seven_cols, 40.0)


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
    for name in ("cx", "cy", "r", "score"):
        assert type(getattr(well, name)) is float, f"{name} is {type(getattr(well, name))}"
    assert type(well.row) is int and type(well.radius_fixed) is bool
    # This scene's lone well comes back with no wall reading at all (``radius_fixed``), so its four
    # measured numbers are ABSENT here rather than zero — pinned, because a 0.0 in this record is what
    # reads as a wall followed perfectly. Their float-ness where they ARE measured is asserted on the
    # lattice scene's measured well, which is the well that has a wall to read.
    assert well.radius_fixed is True, "the control for the four assertions below"
    for name in ("rms_px", "inlier_frac", "ang_coverage", "texture_cue_frac"):
        assert getattr(well, name) is None, f"{name} is {getattr(well, name)!r}, not absent"


def test_expected_drops_the_weakest_extras_but_never_invents_a_well():
    img = _three_in_a_row()
    notes = []
    assert len(find_wells(img, stride=STRIDE, expected=2, notes=notes)) == 2
    # The trim makes the returned count EQUAL what the caller asked for, so a caller comparing the two
    # cannot see that a circle — possibly a real well — was thrown away. The detector has to say it.
    assert notes and "3" in notes[0] and "2" in notes[0], notes
    assert len(find_wells(img, stride=STRIDE, expected=3, notes=notes)) == 3
    assert len(notes) == 1, "a run that dropped nothing must not claim it did"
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


def test_the_diameter_bounds_narrow_the_radius_sweep_and_a_range_that_excludes_the_wells_refuses():
    """What the two public bounds actually do, so a panel wiring them does not label them as a well size.

    They narrow the radii the flatness sweep VISITS. The answer still comes from the darkness sweep, which
    reaches out to 1.9x what flatness found, so a range a little off still lands on the truth — but a range
    that excludes the wells outright leaves the sweep with nothing to agree on, and the detector REFUSES and
    asks for one circle instead of reporting a size no well has. That is a change from the previous detector,
    which returned the true wells and logged that the range was wrong; nothing in the app passes these bounds
    yet, and being asked for one circle is a better answer than a number the request contradicts.
    """
    img = _three_in_a_row()
    true_r = R_OV * STRIDE
    inside = []
    quiet = _warnings_from(lambda: inside.extend(find_wells(
        img, stride=STRIDE, min_diameter_px=1.6 * true_r, max_diameter_px=2.4 * true_r)))
    assert len(inside) == 3                                  # the control: bounds that DO hold the wells
    assert all(abs(w.r - true_r) < ACCEPT_RADIUS_TOL * true_r for w in inside)
    assert "do not agree" not in quiet, "a range that holds the wells must not refuse"
    notes, wrong = [], []
    said = _warnings_from(lambda: wrong.extend(find_wells(
        img, stride=STRIDE, min_diameter_px=3000.0, max_diameter_px=5000.0, notes=notes)))
    assert wrong == [], "a range that excludes the wells must not report a size instead"
    assert "do not agree on a size" in said
    assert any("Draw one circle" in str(n) for n in notes), f"notes were {notes!r}"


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
#: The whole-slide bright field this detector was built against. It lives on an external drive; a copy is
#: kept next to the repo, and either will do, so a run with the drive unplugged is not automatically a run
#: that skipped this test — which is how the 16-of-18 regression this file now guards reached a commit.
REAL_SLIDE_PATHS = (
    Path(r"E:\Experiments & Raw Data\Keyence Images\Date 9_15_26"
         r"\Full Slide All Wells 10x\Full Slide All Wells 10x.tif"),
    Path(__file__).resolve().parents[3] / "data" / "slide_wells_real" / "Full Slide All Wells 10x.tif",
)
REAL_SLIDE = next((p for p in REAL_SLIDE_PATHS if p.exists()), REAL_SLIDE_PATHS[0])

#: (row, col) -> (cx, cy) in PARENT px: this detector's own output on the real 18-well slide, re-cut on
#: 2026-09-21 when the generalising two-cue engine replaced the matched-filter-plus-rim-fit one. It is a
#: regression record and not an independent survey — the detector is deterministic, so what the tolerance
#: below is for is failing on a change nobody meant to make.
#:
#: There is no per-well radius in it any more, and that is the substantive change rather than a tidy-up: the
#: slide has ONE radius, agreed by its wells and carried by every circle (3,204 parent px here, a diameter of
#: 6,408 against the 6,557 the previous detector reported and the 6,500 the validated 2026-09-17 result gives
#: — -1.4% of validated, inside ``ACCEPT_RADIUS_TOL``). A per-well radius is what let a thick rim size one
#: well 12.5% large on this slide, caught by eye in a figure when no number had flagged it.
#:
#: The tolerance is 80 parent px, a little over two engine pixels. The engine runs on a view of the overview
#: decimated to a ~1,000 px short side (36 parent px per engine px here) and refines centres at a 2-px step,
#: so 72 parent px is this detector's own centre granularity — 1.1% of a well diameter, on a circle the
#: operator can drag. Asking for less would be asking the record to be finer than the measurement.
REAL_CENTRES = {
    (0, 0): (3996.0, 3528.0),    (0, 1): (12348.0, 3636.0),   (0, 2): (20556.0, 3996.0),
    (0, 3): (29700.0, 3276.0),   (0, 4): (38160.0, 3024.0),   (0, 5): (46260.0, 3204.0),
    (1, 0): (3816.0, 12816.0),   (1, 1): (12204.0, 12384.0),  (1, 2): (20700.0, 12528.0),
    (1, 3): (29304.0, 11808.0),  (1, 4): (38088.0, 12024.0),  (1, 5): (46908.0, 11736.0),
    (2, 0): (4752.0, 21672.0),   (2, 1): (12276.0, 21096.0),  (2, 2): (20700.0, 20592.0),
    (2, 3): (29700.0, 21744.0),  (2, 4): (38664.0, 21240.0),  (2, 5): (46944.0, 20340.0),
}
REAL_RADIUS_PX = 3204.0

#: The wells the panel flags "check this fit", and under this detector that means one thing: the well was
#: RECOVERED FROM THE LATTICE, so nothing measured its wall. They are the two wells of column 1 whose dark
#: rim is gone — 95% and 99% of their rim points came from the texture cue under the previous detector — and
#: a wall that is not there casts no edge vote, so they produce no candidate of their own and the grid the
#: other sixteen define is what puts them back. That the recovered set is exactly those two, and not a
#: neighbour, is the end-to-end evidence for the lattice on real data.
REAL_RADIUS_FIXED = {(0, 1), (1, 1)}


@pytest.mark.skipif(not REAL_SLIDE.exists(), reason="the real 18-well slide is not mounted")
def test_detects_all_eighteen_wells_of_the_real_slide():
    ov = read_overview(REAL_SLIDE)
    assert ov.stride == 18 and ov.frame_hw == (24933, 50000)
    wells = find_wells(ov.image, stride=ov.stride, expected=18)
    assert len(wells) == 18
    assert sorted({w.row for w in wells}) == [0, 1, 2]
    assert sorted({w.col for w in wells}) == [0, 1, 2, 3, 4, 5]
    for (row, col), (cx, cy) in REAL_CENTRES.items():
        well = _at(wells, row, col)
        assert well is not None, f"well at row {row} col {col} missing"
        assert math.hypot(well.cx - cx, well.cy - cy) < 80.0
        assert well.r == REAL_RADIUS_PX, "every circle on a slide carries the one radius its wells agreed"
    assert {(w.row, w.col) for w in wells if w.radius_fixed} == REAL_RADIUS_FIXED
    # 4 wells extend past the frame; every crop box is still inside it. It was 5 under the previous
    # detector: this one reports 3,204 px where that reported a mean 3,278, and at the smaller radius
    # r0c3 no longer reaches the edge. The circle is the truth and only the box clips, either way.
    assert sum(clipped_by_frame(w, ov.frame_hw) for w in wells) == 4
    for well in wells:
        x, y, w_, h_ = crop_box(well, ov.frame_hw)
        assert x >= 0 and y >= 0 and x + w_ <= 50000 and y + h_ <= 24933


@pytest.mark.skipif(not REAL_SLIDE.exists(), reason="the real 18-well slide is not mounted")
def test_the_real_slide_yields_eighteen_wells_and_not_one_circle_more():
    """The other direction, which counting to 18 does not prove: nothing that is not a well is accepted.

    A detector could be loosened into finding 18 by taking a smooth patch and losing a real well somewhere
    else, and the count would read the same. So this asserts what a false positive would have to break: no
    candidate is proposed away from a well, the smooth zones BETWEEN the wells score below the bar a circle
    off the lattice has to clear, no two accepted circles overlap, and the only circles running past the
    frame are the five that genuinely do.
    """
    from raman.imaging.well_detection import (
        ACCEPT_STRENGTH, N_SEEDS, TEXTURE_WINDOW_PX, _background, _engine_stride, _hough_seeds, _local_sd,
        _pick_radius, _refine_candidates, _strength)
    from skimage.feature import canny
    ov = read_overview(REAL_SLIDE)
    wells = find_wells(ov.image, stride=ov.stride, expected=18)
    assert len(wells) == 18
    # Re-derived at the seam rather than re-run, so the candidates asserted on are the ones find_wells saw.
    k = _engine_stride(min(ov.image.shape))
    es = ov.stride * k
    eng = np.ascontiguousarray(ov.image[::k, ::k])
    lo, hi = np.percentile(eng, [1, 99])
    norm = np.clip((eng - lo) / max(float(hi - lo), 1e-6), 0, 1).astype(np.float32)
    tex = _local_sd(norm, TEXTURE_WINDOW_PX)
    edges = canny(norm, sigma=2.0, low_threshold=0.08, high_threshold=0.2)
    r, _dark, agree, _c = _pick_radius(norm, tex, edges, 18)
    assert agree == 1.0, f"the 18 wells no longer agree on one radius ({100 * agree:.0f}%)"
    seeds = _hough_seeds(edges, r, max(N_SEEDS, 36))
    thr = _background(norm, tex, r, avoid=seeds)
    cands = _refine_candidates(norm, tex, seeds, r, thr)
    strong = [c for c in cands if c[2] >= ACCEPT_STRENGTH]
    assert len(strong) == 16, ("the candidate stage proposed something that is not one of the 16 wells "
                              f"whose wall votes for it (got {len(strong)})")
    for x, y, _s, _lat in strong:
        near = min(math.hypot(x * es - w.cx, y * es - w.cy) for w in wells)
        assert near < 0.25 * REAL_RADIUS_PX, (
            f"candidate at ({x * es:.0f},{y * es:.0f}) is {near:.0f} parent px from any accepted well")
    # the smooth, textureless patches between the wells: what plain Hough turned into circles
    for (ra, ca), (rb, cb) in (((1, 2), (1, 3)), ((2, 2), (2, 3))):
        a, b = _at(wells, ra, ca), _at(wells, rb, cb)
        mx, my = 0.5 * (a.cx + b.cx) / es, 0.5 * (a.cy + b.cy) / es
        here = float(_strength(norm, tex, mx, my, float(r), thr))
        assert here < ACCEPT_STRENGTH, (
            f"the smooth zone between r{ra}c{ca} and r{rb}c{cb} scores {here:.2f} on its better cue, at or "
            f"above the {ACCEPT_STRENGTH} a circle off the lattice must clear")
    for i, a in enumerate(wells):
        for b in wells[i + 1:]:
            gap = math.hypot(a.cx - b.cx, a.cy - b.cy) / (a.r + b.r)
            assert gap > 1.0, (f"r{a.row}c{a.col} and r{b.row}c{b.col} overlap ({gap:.3f} of the summed "
                               f"radii apart)")
    assert {(w.row, w.col) for w in wells if clipped_by_frame(w, ov.frame_hw)} == {
        (0, 4), (1, 5), (2, 3), (2, 5)}



# ------------------------------------------------------- the generalising detector: synthetic negatives
# The negative examples ported from ``data/slide_wells_real/detector_negatives.py`` (2026-09-20 notebook
# entry "What a PDMS well actually looks like to a detector"). All four real exports pass, so nothing on
# disk exercises the refusals, and a threshold with no negative example is a guess. Each frame is built to
# look like the real ones where it matters — a flat mid-grey floor, a dark wall, a brighter STRIPED
# surround, which is what the culture array's PDMS is — and to break exactly one assumption:
#
#   one_size (the control)  a plain regular grid             -> 6/6, or the negatives prove nothing
#   two_sizes               wells of two different radii     -> no one well size; MUST refuse
#   off_grid                a grid plus a TEXTURED dark disc -> the disc is off the grid; MUST be rejected
#
# The control runs first, and these three are a REGRESSION guard rather than a new capability: the shipped
# detector already passed all three, and its weakness was the real culture array, not these.
NEG_HW = (1400, 2400)
NEG_FLOOR, NEG_WALL, NEG_PDMS = 0.55, 0.18, 0.80
NEG_R = 150


def _neg_canvas(rng):
    """The bright, strongly STRIPED surround. A uniform surround is not what broke the flatness cue."""
    y = np.arange(NEG_HW[0])[:, None]
    return (NEG_PDMS + 0.05 * np.sin(y / 7.0) + 0.02 * rng.normal(size=NEG_HW)).astype(np.float32)


def _neg_well(img, cx, cy, r, rng, wall=6):
    yy, xx = np.mgrid[0:NEG_HW[0], 0:NEG_HW[1]]
    d = np.hypot(xx - cx, yy - cy)
    img[d < r] = NEG_FLOOR + 0.01 * rng.normal(size=img.shape)[d < r]   # a flat floor, faintly noisy
    img[(d >= r - wall) & (d < r + wall)] = NEG_WALL
    return img


def _neg_one_size(seed=7):
    rng = np.random.default_rng(seed)
    img = _neg_canvas(rng)
    for cy in (350, 1050):
        for cx in (400, 1200, 2000):
            _neg_well(img, cx, cy, NEG_R, rng)
    return img


def _neg_two_sizes(seed=7):
    rng = np.random.default_rng(seed)
    img = _neg_canvas(rng)
    for cx, r in ((400, NEG_R), (1200, NEG_R), (2000, 90)):
        _neg_well(img, cx, 350, r, rng)
    for cx, r in ((400, 90), (1200, NEG_R), (2000, 90)):
        _neg_well(img, cx, 1050, r, rng)
    return img


def _neg_off_grid(seed=7):
    rng = np.random.default_rng(seed)
    img = _neg_one_size(seed)
    yy, xx = np.mgrid[0:NEG_HW[0], 0:NEG_HW[1]]
    # TEXTURED, deliberately: the real false positives are dark stripes in striped PDMS, not flat discs.
    # Drawn as a uniformly flat dark disc this is a second kind of WELL, and the detector refuses on it —
    # correctly. Asking it to reject a flat disc of well size would be asking it to be wrong.
    disc = np.hypot(xx - 1600, yy - 700) < NEG_R
    img[disc] = (NEG_WALL + 0.06 + 0.05 * np.sin(yy[disc] / 7.0)
                 + 0.02 * rng.normal(size=int(disc.sum())))
    return img


def test_a_ring_mostly_outside_the_frame_is_not_a_measurement_and_a_clipped_well_still_is():
    """``RING_IN_FRAME_FRAC``, at the level where it acts, with the control first.

    A circle hugging a frame corner keeps about 29% of its ring, and everything the engine decides rests on
    ring means: scored on that sliver a circle can land thousands of pixels from any well and still look
    good, which on an export whose wells span the full width is how the prototype's exhaustive scan produced
    a well 8,000 px from one. A GENUINELY clipped well — the 18-well slide has four — keeps 67% here and must
    still be measurable, which is the control and the reason the bar is a half rather than higher.

    Proved at this level and not end to end on purpose: the phantom above came from the exhaustive centre
    scan, which this port does not run (:func:`~raman.imaging.well_detection._hough_seeds`), and lowering
    this constant to an eighth was checked against all four real exports and moved none of them. So the
    end-to-end failure is not available to assert, and claiming it would be claiming evidence this port
    does not have.
    """
    from raman.imaging.well_detection import _ring_mean
    img = np.ones((200, 200), np.float32)
    assert not math.isnan(_ring_mean(img, 20.0, 60.0, 40.0)), \
        "a well clipped by one edge keeps two thirds of its ring and must still be measured"
    assert math.isnan(_ring_mean(img, 5.0, 5.0, 40.0)), \
        "a circle hugging the corner keeps under a third of its ring and is not a measurement"


def test_the_negatives_control_a_plain_grid_of_one_size_is_found():
    """THE CONTROL, and it runs first: a negative test whose control fails is evidence of nothing."""
    wells = find_wells(_neg_one_size(), stride=1, expected=6)
    assert len(wells) == 6, f"the control frame's six wells came back as {len(wells)}"
    assert sorted({w.row for w in wells}) == [0, 1]
    assert sorted({w.col for w in wells}) == [0, 1, 2]
    for well in wells:
        assert abs(well.r - NEG_R) < 0.05 * NEG_R, f"r={well.r:.0f} against a drawn {NEG_R}"


def test_wells_of_two_different_sizes_are_refused_and_not_returned_as_a_subset():
    """The worst failure this code can have, and the one the leftover-flat-area check exists for.

    Six wells, three at r=150 and three at r=90. Every other check in the detector judges the circles that
    were FOUND, and none of them can see a well that never became a candidate: the prototype returned the
    three large wells and reported 100% agreement, silently dropping half the slide at full confidence. So
    a refusal here is the pass and any non-empty answer is the failure — a plausible-looking three
    included.
    """
    notes = []
    wells = find_wells(_neg_two_sizes(), stride=1, expected=6, notes=notes)
    assert wells == [], (f"returned {len(wells)} well(s) on a frame holding two well sizes: "
                         f"{[(w.row, w.col, round(w.r)) for w in wells]}")
    assert any("different size" in str(n) for n in notes), \
        f"the refusal must name what the operator should do next, got {notes!r}"


def test_a_textured_dark_disc_off_the_grid_is_rejected_and_the_real_wells_are_kept():
    """The lattice arbitrates: a dark patch that is not on the grid is not a well however dark it is.

    A regression guard rather than a proof of the lattice's rejection arm, and the distinction is worth
    stating. Turning the lattice off entirely (2026-09-21) leaves this test green and the culture array at
    15/15 — the distractor here, and the striped PDMS there, are both already below the bar a circle off the
    lattice has to clear under this port's Hough seeding. What the lattice demonstrably does here is RECOVER:
    off, the 18-well slide drops to 16 and the rim-less synthetic well is lost. The prototype's five false
    wells on the array came from a candidate list its exhaustive scan flooded, which this port does not run.
    """
    wells = find_wells(_neg_off_grid(), stride=1, expected=6)
    assert len(wells) == 6, f"the off-grid distractor changed the count to {len(wells)}"
    for well in wells:
        assert math.hypot(well.cx - 1600, well.cy - 700) > NEG_R, \
            f"the off-grid distractor at (1600, 700) came back as a well at ({well.cx}, {well.cy})"


# ------------------------------------------------------------- the generalising detector: real exports
#: The four real Keyence exports, git-ignored and local. Same skip-if-absent idiom as ``REAL_SLIDE``: a
#: machine without the files skips, and a machine with them must pass.
#:
#: The two WHOLE-SLIDE exports are found automatically. ``truth_r`` is the validated wall radius in PARENT
#: px — the 18-well slide's from the 2026-09-17 validated 18-circle result, the culture array's from the
#: 15-circle fit Herb corrected twice by eye — and the detector must land within ``ACCEPT_RADIUS_TOL`` of
#: it. Measured 2026-09-21: 3,204 px (-1.4%) and 1,566 px (+2.0%).
REAL_DIR = Path(__file__).resolve().parents[3] / "data" / "slide_wells_real"
REAL_SLIDES = {
    "18well": (REAL_SLIDE, 18, (3, 6), 3250.0),
    "array": (REAL_DIR / "culture_array_9_20"
              / "10x Full PDMS Culture Array Attempt 3 Better Focus Channel.tif", 15, (3, 5), 1536.0),
}

#: The two CROPS, in which one well nearly fills the frame, and where the detector REFUSES and asks for one
#: circle. That is not a shortcoming of the port, it is what the flatness cue can and cannot see: flatness
#: compares a ring at 0.85 r with one at 1.15 r, and a ring has to be at least half inside the frame to be
#: a measurement (``RING_IN_FRAME_FRAC``), so on a crop whose well spans ~96% of the short side the OUTER
#: ring of the true radius is never measurable and the search cue is structurally blind to it. Measured on
#: the single-well export: at the true radius the sweep has one usable candidate and scores ``nan``.
#:
#: The prototype returned 1/1 here, and that was luck rather than a measurement — its winning radius scored
#: 0.06816 against 0.06766 for a radius seven times too small, a margin of 0.7%, and at this module's
#: overview stride the coin lands the other way. A refusal costs the operator one circle; a radius seven
#: times wrong costs a run, so refusing is the answer this port keeps.
#:
#: Given one circle both crops are found, and for the 3-well export that holds across a RANGE of operator
#: radii, which was checked rather than assumed (2026-09-20 notebook entry).
REAL_CROPS = {
    "3well": (REAL_DIR / "3 Wells 10x.tif", 3, (3, 1), (7200.0, 7350.0, 7500.0)),
    "single": (REAL_DIR / "Untreated pHDF 10x Single 6 mm PDMS Well.tif", 1, (1, 1), (8177.0,)),
}


@pytest.mark.parametrize("name", sorted(REAL_SLIDES))
def test_the_generalising_detector_finds_every_well_of_each_real_slide(name):
    path, count, grid, truth_r = REAL_SLIDES[name]
    if not path.exists():
        pytest.skip(f"the real {name} export is not mounted")
    ov = read_overview(path)
    wells = find_wells(ov.image, stride=ov.stride, expected=count)
    assert len(wells) == count, (f"{name}: {len(wells)} wells, expected {count} — "
                                 f"{[(w.row, w.col) for w in wells]}")
    rows, cols = len({w.row for w in wells}), len({w.col for w in wells})
    assert (rows, cols) == grid, f"{name}: grid {rows}x{cols}, expected {grid[0]}x{grid[1]}"
    # One radius per slide, every circle pinned to it: a spread here would mean the pin was not applied,
    # and the pin is what stopped a thick rim sizing one well 12.5% large.
    assert len({round(w.r, 6) for w in wells}) == 1, \
        f"{name}: the wells came back at {sorted({round(w.r) for w in wells})} different radii"
    got = wells[0].r
    assert abs(got - truth_r) < ACCEPT_RADIUS_TOL * truth_r, \
        f"{name}: radius {got:.0f} parent px is {100 * (got - truth_r) / truth_r:+.1f}% off validated"
    # No two accepted circles overlap: counting to the right number does not prove that on its own.
    for i, a in enumerate(wells):
        for b in wells[i + 1:]:
            assert math.hypot(a.cx - b.cx, a.cy - b.cy) > a.r + b.r, \
                f"{name}: r{a.row}c{a.col} and r{b.row}c{b.col} overlap"


@pytest.mark.parametrize("name", sorted(REAL_CROPS))
def test_a_crop_whose_well_fills_the_frame_refuses_and_then_works_from_one_operator_circle(name):
    """A refusal is a route to an answer, not a dead end — so both halves are asserted together."""
    path, count, grid, radii = REAL_CROPS[name]
    if not path.exists():
        pytest.skip(f"the real {name} export is not mounted")
    ov = read_overview(path)
    notes = []
    assert find_wells(ov.image, stride=ov.stride, expected=count, notes=notes) == [], \
        f"{name}: a frame whose search cue cannot see the true radius must not report one"
    assert any("Draw one circle" in str(n) for n in notes), \
        f"the refusal must name the next action, got {notes!r}"
    for radius_px in radii:
        wells = find_wells(ov.image, stride=ov.stride, expected=count, radius_px=radius_px)
        assert len(wells) == count, f"{name} radius_px={radius_px:.0f}: {len(wells)} wells, want {count}"
        rows, cols = len({w.row for w in wells}), len({w.col for w in wells})
        assert (rows, cols) == grid, f"{name}: grid {rows}x{cols}, expected {grid[0]}x{grid[1]}"
        assert all(abs(w.r - radius_px) < 1e-6 for w in wells), \
            "an operator-supplied radius is the answer, not a starting guess"


def test_an_operator_supplied_radius_skips_the_radius_sweep_entirely():
    """Asserted on a SPY and not on the result: a sweep that ran and was then overruled would return the
    same wells at the same radius, so the result alone cannot tell the two apart."""
    from raman.imaging import well_detection as wd
    calls = []
    real = wd._pick_radius

    def _spy(*a, **kw):
        calls.append(1)
        return real(*a, **kw)

    wd._pick_radius = _spy
    try:
        with_sweep = find_wells(_neg_one_size(), stride=1, expected=6)
        assert calls, "the control run did not reach the radius sweep at all"
        calls.clear()
        pinned = find_wells(_neg_one_size(), stride=1, expected=6, radius_px=float(NEG_R))
    finally:
        wd._pick_radius = real
    assert calls == [], "radius_px was given and the radius sweep ran anyway"
    assert len(pinned) == len(with_sweep) == 6
    assert all(w.r == float(NEG_R) for w in pinned)
