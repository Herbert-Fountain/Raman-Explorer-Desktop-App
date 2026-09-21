"""well_detection.py — find the circular PDMS wells on a whole-slide bright field. Qt-free.

Herb images a microscope slide holding several circular 6 mm PDMS wells (18 of them, 3 x 6, on the
slide this was built against) and needs the app to find them so Cellpose runs only inside the wells and
the counts split per well. The frame is a 2.52 GB BigTIFF, 50000 x 24933 uint16, with NO scale in the
file, so everything here is in PIXELS and the caller converts for display.

Anatomy, measured on that slide (2026-09-17, contrasts re-measured 2026-09-20): the well floor is flat
glass and the surrounding PDMS is machined, so the local standard deviation inside a well is several times
lower — in the 9 px window the candidate scan reads, a median of 447 against 3657 over the 18 wells, 7.2x.
Radially, a ray leaving the centre crosses a flat floor (~31.7k), then a dark band — either a thin ring or
a broad on-glass shadow that still contains cells — then a sharp rise onto the PDMS. That sharp rise is
the physical wall. Two of the 18 wells have essentially no dark band left and a third has one over only
part of its rim (95%, 99% and 37% of their inlier rim points come from the texture cue), so a second cue
is needed: the onset of PDMS texture.

Pipeline
  1. texture map = log local standard deviation (:func:`_log_local_sd`);
  2. candidate centres = a disc-vs-annulus matched filter on that map, scanned over radius and
     normalised by the in-frame fraction of each kernel, so the texture under a kernel that hangs off the
     image border is the mean of the part it covered rather than of the zero padding beyond it; a centre
     holding less than half of its disc (or under a quarter of its annulus) in frame scores -inf, which
     also sets the limit: a well clipped by more than half its area is never a candidate;
  3. per candidate, cast rays and take the first sharp dark->bright rise after a dark dip (cue A), falling
     back to the onset of PDMS texture (cue B); fit a circle with iterative MAD rejection;
  4. the clearly-good fits set a consensus radius (with none, the fits the acceptance gate would take on
     quality alone, such as wells clipped by the frame); every other candidate is re-fitted with the radius
     PINNED to that consensus and marked ``radius_fixed`` so the panel can say "check this fit";
  5. accept on radius agreement, rim support, angular coverage and fit RMS; cluster the accepted centres
     into rows and columns (the real grid is NOT rigid — row offsets reach ~0.9 mm and it is rotated ~1
     degree, so a lattice fit is wrong).

Deliberately NOT a Hough transform: plain Hough missed the two rim-less wells at every setting tried,
or invented circles on the smooth patches between wells.

The two cues are CALIBRATED against each other, because nothing downstream separates them: the MAD loop
averages a well's cue-A and cue-B rim points rather than rejecting the minority cue, so any systematic
offset between them lands in the fitted radius in proportion to ``texture_cue_frac`` — and the radius is a
diameter the panel shows the operator and the per-well size statistics consume. It did land there. Cue B
used to threshold the local SD at a flat 8x the well floor's own SD and then add a flat 1 px, and on
synthetic rim-less wells that put it about 1 overview px outside cue A: a well fitted with its rim intact
came out +0.33% of its radius, the same well with 90 degrees of rim missing +0.66%, with 180 gone +0.95%,
270 +1.44% and the rim wholly gone +1.82% — a clean monotone dose-response in ``texture_cue_frac``, worth
up to ~0.5% of PARENT diameter at stride 18, which is over half the whole diameter CV quoted below. Cue B
now thresholds at the half-rise IN VARIANCE between the floor's local SD and the PDMS plateau's, which is
where a box window straddling a step actually sits (:func:`_rim_points` derives it), and interpolates the
crossing to sub-sample. Re-measured the same way across radii 40, 60 and 90 and three noise seeds, the
worst disagreement between any rim gap and its intact-rim control is 0.35% of the radius, with no
monotone trend left; ``test_the_fitted_radius_does_not_depend_on_which_rim_cue_found_the_wall`` holds the
result at a fifth of ``ACCEPT_RADIUS_TOL``. Why this matters beyond tidiness: the old threshold was a
multiple of the FLOOR rather than a fraction of the rise, so where it fell depended on contrast — and the
contrast cue B actually sees on the real slide is much lower than the figure above, because cue B reads a
3 px window rather than a 9 px one. Measured there over the 18 wells: floors 267 to 333 (median 292),
plateaus 1014 to 4156 (median 1399), a contrast of 3.4x to 14x. A threshold of 8x the floor is 2336, which
is 167% of the median well's plateau: cue B would not have fired at all over most of that slide. It worked
only because the wells that NEEDED it are the three with the most texture around them (2866 to 4156).

Measured on the real slide through this module, re-measured 2026-09-20 after the cue-B plateau fix
below: 18/18 wells, 3 x 6, mean diameter 6557.0 parent px, diameter CV 0.884%, three wells sized by the
fixed-radius refit, 1.33 s to read the overview and 3.33 s to detect, 223 MB peak RSS against 115 MB at
rest (155 MB of that peak is reached by the read alone). The 3.33 s replaces an 8.6 s measured before the
two whole-image cue maps were hoisted out of the per-candidate loop (:func:`_rim_cue_maps`), and the
"appreciably under 8.6 s" that stood here in its place was an inference from a synthetic scene; it is now
a measurement.

Between 2026-09-17 and 2026-09-20 this module found 16 of those 18. The port off cv2 changed how cue B's
threshold is set, and a plain median over rays let the smooth patches beside the wells at column 1 drag it
under the local SD of the cells lying on those wells' own glass floors, so cue B measured a cell instead of
the wall. :func:`_plateau_sd` carries the measurement and the repair. The docstrings, the recorded fits in
the test and the commit messages all said 18/18 throughout, which is why they now say where each figure
came from and when.

The 0.884% diameter CV describes the DETECTOR's output and not a part-to-part tolerance of the wells:
three of the 18 radii are the ones the fixed-radius refit pinned to the slide consensus, so they carry no
independent diameter and sit exactly at the median by construction. Over the 15 freely fitted wells alone
the CV is 0.974%, which is the figure to quote when the question is how uniform the manufactured parts
are.

Read all of these figures as the provenance they have: that slide lives on an external drive (with a copy
beside the repo — ``test_detects_all_eighteen_wells_of_the_real_slide`` takes either), and it SKIPS when
neither is there, so the numbers above are not re-checked on a machine that has no copy. Re-run that test
against the real file before quoting any of them, and correct them here if the detector has moved.

The in-frame normalisation of step 2 is in the same position: it is unit-tested directly
(:func:`_masked_mean`), because no synthetic scene discriminates it end to end — the normalisation scales
the disc and the annulus term together, so a clipped well's score falls by roughly its in-frame fraction
and stays above the candidate threshold at every clip the -inf mask admits. The five frame-clipped wells
of the real slide are the only end-to-end evidence, and they sit behind that skipped test.

Everything is deterministic: same array in, same Wells out.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import ndimage as ndi
from scipy.signal import fftconvolve

from raman.core.app_logging import get_logger as _get_logger
from raman.session.capture_split import circle_box, circle_geometry, clip_box, in_circle
from raman.session.experiment import PLATE_COLS, PLATE_ROWS

_logger = _get_logger("wells")

DETECTOR_ID = "well_detection/1"

#: Largest grid this app can NAME. `raman/session/pointlist_results.py`'s `_WELL_RE` is `^([A-D][1-6])__`,
#: so a returned spectrum from a well outside A1..D6 lands in the None bucket instead of erroring.
MAX_GRID_ROWS = len(PLATE_ROWS)          # 4
MAX_GRID_COLS = len(list(PLATE_COLS))    # 6

DEFAULT_OVERVIEW_TARGET_PX = 2800        # longest overview side; 2800 gives stride 18 on the real slide
TEXTURE_WINDOW_PX = 9                    # local-SD window on the overview
RIM_SMOOTH_SIGMA = 1.0                   # cue A reads the image at this much Gaussian smoothing
RIM_TEXTURE_WINDOW_PX = 3                # cue B reads the local SD in this window, un-smoothed
CUE_B_MIN_CONTRAST = 2.0                 # cue B declines below this PDMS/floor local-SD ratio (the real
                                         # slide runs 3.4x to 14x, median 4.9 — see _rim_points)
PLATEAU_DARK_RAY_FRAC = 0.5              # a ray dimmer than this much of the median outer level is on a
                                         # smooth patch, not on machined PDMS, and does not get to lower
                                         # cue B's threshold (:func:`_plateau_sd`)
CANDIDATE_DOWNSAMPLE = 4                 # the matched filter runs on a further 4x-reduced texture map
CANDIDATE_SCORE_FRAC = 0.25              # keep candidates scoring >= this fraction of the best
STRONG_INLIER_FRAC = 0.80                # a "clearly good" free fit: these set the consensus radius
STRONG_ANG_COVERAGE = 0.85
STRONG_RADIUS_TOL = 0.03
ACCEPT_RADIUS_TOL = 0.05                 # accepted radius must be within 5% of the consensus
ACCEPT_INLIER_FRAC = 0.25
ACCEPT_ANG_COVERAGE = 0.40
ACCEPT_RMS_FRAC = 0.02                   # fit RMS below 2% of the radius
RAYS = 720
MIN_RIM_POINTS = 24
MIN_INLIERS = 12


@dataclass(frozen=True)
class Overview:
    """A strided view of a whole-slide plane, plus what it was strided from.

    ``image`` is 2-D float32; ``stride`` is the decimation factor, so an overview pixel (x, y) is parent
    pixel (x * stride, y * stride); ``frame_hw`` is the FULL-resolution (H, W), which a caller needs to
    clip a well's crop box (:func:`crop_box`).
    """
    image: np.ndarray
    stride: int
    frame_hw: tuple


@dataclass(frozen=True)
class Well:
    """One detected well, in FULL-RESOLUTION PARENT PIXELS.

    ``rms_px``, ``inlier_frac``, ``ang_coverage`` and ``radius_fixed`` are the fit quality the panel
    shows: ``radius_fixed`` True means the rim was partly inferred (the radius was pinned to the slide
    consensus and only the centre was solved), which is what "check this fit" means in the interface.
    ``texture_cue_frac`` is the fraction of inlier rim points that came from the texture-onset cue
    rather than the dark-band step — 1.0 on a well whose dark rim is gone.
    """
    cx: float
    cy: float
    r: float
    row: int
    col: int
    rms_px: float
    inlier_frac: float
    ang_coverage: float
    texture_cue_frac: float
    radius_fixed: bool
    score: float
    detector: str = DETECTOR_ID


# ----------------------------------------------------------------------------------- reading an overview
def stride_for(frame_hw, target_px: int = DEFAULT_OVERVIEW_TARGET_PX) -> int:
    """Decimation factor that brings the longest side of ``frame_hw`` down to about ``target_px``."""
    h, w = int(frame_hw[0]), int(frame_hw[1])
    return max(1, int(math.ceil(max(h, w) / float(target_px))))


def _collapse(sub, iy: int, ix: int):
    """Move the Y/X axes last and average every other axis away — AFTER striding, never before.

    The result is an OWNED, contiguous array rather than a view. On the app's in-memory path the input is a
    stride of a float32 plane of the whole slide, and a view of that would cost no new bytes but keep the
    parent's ~5 GB alive for as long as the :class:`Overview` is held, and would silently change if the
    parent were written to. Owning the 15 MB is also what lets the scipy filters below run on contiguous
    memory instead of a strided view.
    """
    a = np.moveaxis(np.asarray(sub), (iy, ix), (-2, -1))
    while a.ndim > 2:
        a = a.mean(axis=0)
    # ``np.array`` and not ``ascontiguousarray``: at stride 1 the strided slice is already contiguous
    # float32, so ascontiguousarray would hand back the caller's own buffer and the guarantee above would
    # hold at every stride but that one.
    return np.array(a, dtype=np.float32, order="C")


def overview_from_array(plane, *, target_px: int = DEFAULT_OVERVIEW_TARGET_PX) -> Overview:
    """An :class:`Overview` from a plane the caller ALREADY holds in memory, shaped (H, W) or (H, W, C).

    This is the app's path — the Slide Wells panel's Find Wells strides ``state["bf_img"]`` through it
    (plan Task 11). The app is holding a float32 copy of the slide (4.99 GB for the real one), so striding
    that copy costs one 15 MB array and no second read of a 2.5 GB file; and it is the frame the canvas
    shows, which a re-read of ``bf_path`` is not when a slide-cut well is open (that ``bf_img`` is a crop
    of the file, so circles found in the file would land displaced by the crop origin).

    Unlike :func:`read_overview`, which locates Y and X from the tiff series' own ``axes`` string, a bare
    array carries no layout at all, so axes 0 and 1 have to be TAKEN as Y and X. A channel-FIRST plane is
    therefore refused rather than mis-read: a ``(3, H, W)`` array used to come back as ``frame_hw=(3, 900)``
    and a ``(1, 300)`` image, and :func:`find_wells` then died on that with "not enough values to unpack"
    from deep inside the candidate scan, with nothing naming the real cause.
    """
    a = np.asarray(plane)
    if a.ndim < 2:
        raise ValueError(f"plane must be at least 2-D, got shape {a.shape}")
    if a.ndim > 2 and a.shape[-1] > 4:
        raise ValueError(f"plane must be (H, W) or (H, W, C) with at most 4 channels, got shape {a.shape}: "
                         f"axes 0 and 1 are read as Y and X, so this looks channel-first and would be "
                         f"strided as a {int(a.shape[0])}-pixel-tall image. Move the channel axis last, or "
                         f"read the file with read_overview, which finds Y/X in the tiff's own axes string")
    hw = (int(a.shape[0]), int(a.shape[1]))
    s = stride_for(hw, target_px)
    return Overview(image=_collapse(a[::s, ::s], 0, 1), stride=s, frame_hw=hw)


def read_overview(path, *, target_px: int = DEFAULT_OVERVIEW_TARGET_PX) -> Overview:
    """An :class:`Overview` read from a tiff WITHOUT materialising the full frame.

    tifffile's zarr view fetches only the tiles a stride touches, measured at 1.4 s / 152 MB on the real
    2.52 GB slide where a full read costs ~5 GB. Channels are collapsed AFTER striding, and the Y/X axes
    are located from the series' ``axes`` string so YX, YXS (interleaved RGB) and SYX (planar) all work.
    If zarr is unavailable the read falls back to the whole series, which on a whole-slide file is very
    expensive — hence the warning.
    """
    import tifffile
    with tifffile.TiffFile(str(path)) as tf:
        series = tf.series[0]
        axes = str(series.axes)
        if "Y" not in axes or "X" not in axes:
            raise ValueError(f"cannot find the Y/X axes of {path} (axes={axes!r})")
        iy, ix = axes.index("Y"), axes.index("X")
        hw = (int(series.shape[iy]), int(series.shape[ix]))
        s = stride_for(hw, target_px)
        sl = tuple(slice(None, None, s) if k in (iy, ix) else slice(None)
                   for k in range(len(series.shape)))
        try:
            import zarr
            # ``level=0`` is load-bearing, not decoration: on a PYRAMIDAL tiff — which is what a
            # whole-slide export commonly is — ``aszarr()`` with no level hands back a zarr *Group* of the
            # resolution levels, indexing it raises, and the fallback below then reads the entire frame.
            sub = np.asarray(zarr.open(series.aszarr(level=0), mode="r")[sl])
        except Exception:
            _logger.warning("lazy strided read unavailable for %s — reading the whole series, which on a "
                            "whole-slide file costs gigabytes", path, exc_info=True)
            sub = np.asarray(series.asarray())[sl]
    return Overview(image=_collapse(sub, iy, ix), stride=s, frame_hw=hw)


# ------------------------------------------------------------------------------------ candidate centres
def _local_sd(img, win: int):
    """Standard deviation of ``img`` in a ``win`` x ``win`` window, everywhere.

    One implementation for both texture cues — the wide window the matched filter scores on and the 3 x 3
    window the rim fit's texture onset reads — so the two cannot drift apart.

    Deliberately NOT shared with `raman/imaging/cut_out_roi.py`, which computes the same
    ``sqrt(E[X^2] - E[X]^2)`` on the same ``mode="reflect"`` edges (scipy's default, which that copy leaves
    implicit): there it is three statements inlined in the middle of ``detect_cut_out_roi`` rather than a
    helper that module exports, so importing it would mean either publishing a new name out of a module this
    one otherwise only takes its style from, or reaching into a private. The numbers are interchangeable;
    only the packaging is not. Written down here so the next reader does not have to make the comparison
    again.
    """
    a = np.asarray(img, dtype=np.float32)
    m = ndi.uniform_filter(a, win, mode="reflect")
    m2 = ndi.uniform_filter(a * a, win, mode="reflect")
    return np.sqrt(np.maximum(m2 - m * m, 0.0))


def _log_local_sd(img, win: int = TEXTURE_WINDOW_PX):
    """log(1 + local standard deviation) — high on the machined PDMS, low on a well's glass floor."""
    return np.log(_local_sd(img, win) + 1.0).astype(np.float32)


def _disc(r0: float, r1: float):
    R = int(math.ceil(r1))
    yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
    d = np.hypot(xx, yy)
    return ((d >= r0) & (d <= r1)).astype(np.float32)


def _masked_mean(img, kernel):
    """(mean of ``img`` under ``kernel``, fraction of the kernel that was in frame) at every pixel.

    Dividing by ``den`` rather than by the kernel's own weight is what keeps a border-clipped well's
    texture comparable to an unclipped one's: ``fftconvolve`` pads with zeros, and the kernel weight would
    average that padding in as real (and very low) texture. The second return is how much of the kernel
    was actually in frame, which :func:`_matched_score` masks on.
    """
    num = fftconvolve(img, kernel, mode="same")
    den = fftconvolve(np.ones_like(img), kernel, mode="same")
    return num / np.maximum(den, 1e-3), den / kernel.sum()


def _matched_score(logsd, r: float):
    """texture(annulus 1.08r..1.3r) minus texture(disc 0.9r): high where a flat disc sits in texture."""
    inner, fin = _masked_mean(logsd, _disc(0.0, 0.9 * r))
    outer, fout = _masked_mean(logsd, _disc(1.08 * r, 1.3 * r))
    score = outer - inner
    score[(fin < 0.5) | (fout < 0.25)] = -np.inf     # need at least half the disc inside the frame
    return score


def _peaks(score, min_dist: float, thr: float = 0.0):
    """Local maxima of ``score`` above ``thr``, no two within ``min_dist``, strongest first."""
    finite = np.where(np.isfinite(score), score, -1e9)
    mf = ndi.maximum_filter(finite, size=int(2 * min_dist) | 1)
    ys, xs = np.nonzero((score == mf) & (score > thr))
    out = []
    for k in np.argsort(-score[ys, xs]):
        y, x = ys[k], xs[k]
        if all((x - a) ** 2 + (y - b) ** 2 >= min_dist ** 2 for a, b, _ in out):
            out.append((float(x), float(y), float(score[y, x])))
    return out


# ------------------------------------------------------------------------------------------- the rim fit
def _fit_circle(x, y):
    """Algebraic (Kasa) circle fit — linear least squares, no starting guess."""
    A = np.column_stack([2 * x, 2 * y, np.ones_like(x)])
    b = x * x + y * y
    (cx, cy, c), *_ = np.linalg.lstsq(A, b, rcond=None)
    return cx, cy, math.sqrt(max(c + cx * cx + cy * cy, 0.0))


def _first_rise(prof, deriv, valid, level, dip_len, rise_frac=0.12, dip_frac=0.75):
    """Sub-sample index of the FIRST sharp dark->bright rise that follows a dark dip, or None.

    That rise is the wall. Requiring the dip first is what stops a bright cell inside the well, or the
    far side of the broad on-glass shadow, from being read as the edge.
    """
    thr = rise_frac * level
    for k in np.nonzero((deriv > thr) & valid)[0]:
        lo = max(0, k - dip_len)
        if not valid[lo:k + 1].all() or prof[lo:k + 1].min() >= dip_frac * level:
            continue
        end = k
        while end + 1 < len(deriv) and deriv[end + 1] > thr:
            end += 1
        m = k + int(np.argmax(deriv[k:end + 1]))
        off = 0.0
        if 0 < m < len(deriv) - 1:                  # parabolic refinement of the steepest sample
            y0, y1, y2 = deriv[m - 1], deriv[m], deriv[m + 1]
            den = y0 - 2 * y1 + y2
            off = 0.0 if den == 0 else float(np.clip(0.5 * (y0 - y2) / den, -0.5, 0.5))
        return m + off
    return None


def _plateau_sd(tex, inside, outer_frac: float = 0.80):
    """The PDMS local-SD plateau a band of rays sees: over the rays that are NOT in the dark tail, the
    median of each ray's median over the OUTER ``1 - outer_frac`` of its in-frame samples.

    Cue B needs the high end of the texture rise to place the wall (see :func:`_rim_points`), and the per-ray
    outer slice is the estimate that does not depend on how the band happens to be composed. A quantile of
    the whole band moves with the candidate radius, because the radius decides what fraction of each ray lies
    beyond the wall; the outer slice is past the wall for any candidate within about 20% of the truth, and
    combining across rays rather than taking each ray's own keeps a frame-clipped or locally smooth ray from
    setting its own threshold. Rays with no in-frame outer samples are skipped; ``nan`` if none is left,
    which makes cue B decline.

    What combining across rays must NOT do is let the smooth places take the threshold down with them, and a
    plain median across rays did. The PDMS is machined unevenly: around the real slide's well at row 1,
    column 1 the per-ray outer local SD runs 386 at the 10th percentile to 4769 at the 90th, because part of
    that annulus is one of the smooth, textureless patches between the wells. The plain median of that
    spread is 2303, putting cue B's threshold at 1642 — under the local SD of the CELLS lying on the well's
    own glass floor, so 56% of the rays stopped at a cell before 0.95 r and the rim points landed a median
    18.2 overview px inside a 182 px radius. That is the whole of why the shipped detector found 16 of the
    18 wells rather than 18 (2026-09-20).

    So the dark tail is dropped first: rays dimmer than ``PLATEAU_DARK_RAY_FRAC`` of the plain median are
    not looking at machined PDMS, and the estimate is the median of the rest. On that well it keeps 497 of
    720 rays and gives 2957, a threshold of 2102, at which 35% of rays stop early instead of 56% and the
    median rim point lands 3.7 px inside rather than 18.2. One pass and not a loop: iterating re-derives the
    cut from the lifted median and keeps climbing on a broad continuum — over 30 rounds the well at row 0,
    column 0 walked from 2516 to 4350 and was still moving — which would make the answer depend on an
    arbitrary iteration count rather than on the image.

    The property that matters as much as the lift is what it does where there is no dark tail: nothing at
    all. Where every ray is within a factor of two of the median none is dropped and the answer is EXACTLY
    the plain median, so the cue-A/cue-B calibration this module guards is untouched on an ordinary well —
    which is also why the fixed fraction here is not a quantile. A 75th percentile would have lifted a
    uniform synthetic field's plateau by 9.6% on sampling noise alone and walked straight into that
    calibration.

    It is robust to a MINORITY of dark rays and not to a majority: with most of the annulus smooth the plain
    median is itself the smooth level and almost nothing is dropped. That is the honest limit, and it fails
    the safe way — a threshold that is too low gives a rim that is too small, which the acceptance gate's
    radius arm refuses rather than reporting.
    """
    cut = max(1, int(outer_frac * tex.shape[1]))
    out_tex, out_ok = tex[:, cut:], inside[:, cut:]
    usable = out_ok.any(axis=1)
    if not usable.any():
        return float("nan")
    per_ray = np.nanmedian(np.where(out_ok[usable], out_tex[usable], np.nan), axis=1)
    # ``lit`` can never come back empty, so there is no emptiness guard here to go stale: a local SD is
    # non-negative and at least half of any sample sits at or above its own median, so at least half the
    # rays clear half of it. A guard for that case was written, could not be made to go red by any
    # mutation, and was removed rather than left standing as decoration.
    lit = per_ray >= PLATEAU_DARK_RAY_FRAC * float(np.median(per_ray))
    return float(np.median(per_ray[lit]))


def _rim_cue_maps(img):
    """The two whole-image maps the rim fit reads: ``(smoothed image for cue A, 3 x 3 local SD for cue B)``.

    Neither depends on the candidate being fitted, so :func:`find_wells` builds them ONCE and hands them to
    every :func:`_refine`. At real overview size (1386 x 2778 float32) these four filter passes cost 0.092 s
    and about 75 MB of transient allocation, and an 18-well slide asks for 54 or more rim fits.
    """
    return (ndi.gaussian_filter(np.asarray(img, np.float32), RIM_SMOOTH_SIGMA),
            _local_sd(img, RIM_TEXTURE_WINDOW_PX))


def _rim_points(img, cx, cy, r, n_rays=RAYS, band=(0.70, 1.35), step=0.5, maps=None):
    """Rim samples ``(angle, x, y, from_texture_cue)`` and the number of rays that were in frame. Rays
    that leave the frame are DROPPED, not extrapolated.

    ``maps`` is the :func:`_rim_cue_maps` pair for ``img``; passing it in is what keeps the whole-image
    filters out of the per-candidate loop. Left None it is computed here, so this helper stays usable alone.
    """
    H, W = img.shape
    sm, sd3 = _rim_cue_maps(img) if maps is None else maps
    yy, xx = np.mgrid[-1:1:41j, -1:1:41j]
    keep = xx * xx + yy * yy <= 1
    px, py = cx + 0.6 * r * xx[keep], cy + 0.6 * r * yy[keep]
    ok = (px >= 0) & (px < W - 1) & (py >= 0) & (py < H - 1)
    if ok.sum() < 50:                               # centre too far outside the frame to sample a floor
        return np.zeros((0, 4)), 0
    floor = ndi.map_coordinates(sm, [py[ok], px[ok]], order=1)
    level = float(np.median(floor))
    radii = np.arange(band[0] * r, band[1] * r, step)
    ang = np.linspace(0, 2 * np.pi, n_rays, endpoint=False)
    X = cx + np.outer(np.cos(ang), radii)
    Y = cy + np.outer(np.sin(ang), radii)
    inside = (X >= 0) & (X <= W - 1) & (Y >= 0) & (Y <= H - 1)
    prof = ndi.map_coordinates(sm, [Y.ravel(), X.ravel()], order=1, mode="nearest").reshape(X.shape)
    deriv = np.gradient(prof, step, axis=1)
    dip_len = max(4, int(round(0.10 * r / step)))
    # Cue B reads the UN-smoothed image's local SD (``sd3``), which is why the pair is built together.
    tex = ndi.map_coordinates(sd3, [Y.ravel(), X.ravel()], order=1, mode="nearest").reshape(X.shape)
    sd_floor = float(np.median(ndi.map_coordinates(sd3, [py[ok], px[ok]], order=1)))
    sd_pdms = _plateau_sd(tex, inside)
    # Cue B's threshold, and it is CALIBRATED rather than guessed. A box window straddling a step reads
    #     sd^2(u) ~= p(u) * sd_pdms^2 + (1 - p(u)) * sd_floor^2
    # with p the fraction of the window already past the step, so the half-rise IN VARIANCE — not in SD —
    # sits on the step itself whatever the two levels happen to be. Measured on synthetic rim-less wells,
    # this lands the onset 0.24 to 0.32 overview px inside the true wall at floor/PDMS local SDs of
    # 150/3500, 450/3500 and 450/1500 and at radii 40, 60 and 182, which is where cue A puts it too.
    # What this replaced was a threshold at a flat 8x the floor SD plus a flat +1 px, on the reasoning that
    # "a 3x3 SD rises one pixel before the step". That reasoning does not survive measurement: because the
    # threshold was a multiple of the FLOOR rather than a fraction of the rise, where it fell depended on
    # the contrast. At the test scenes' 23x contrast it put cue B +0.5 px out; at 7.8x +3.0 px out; and at
    # 3.3x it never fired at all, because the threshold sat above the PDMS plateau — which on the real slide
    # is not a hypothetical: measured in this 3 px window its wells run 3.4x to 14x, median 4.9, so a flat
    # 8x the floor sat at 167% of the median well's plateau. Since the MAD loop averages the two cues rather
    # than rejecting the minority one, the offset went straight into the reported diameter in proportion to
    # ``texture_cue_frac``.
    t_half = math.sqrt(0.5 * (sd_floor ** 2 + sd_pdms ** 2))
    # Below this contrast the "plateau" is the floor's own noise and an onset would be meaningless, so cue B
    # declines rather than inventing rim points. The margin here is thinner than it looks: the real slide's
    # 18 wells measure 3.4x to 14x (median 4.9) in this window, so its worst well clears the gate by 1.7x,
    # not by the 3.9x an earlier reading of "7.8x" here implied.
    cue_b_usable = math.isfinite(t_half) and sd_pdms >= CUE_B_MIN_CONTRAST * sd_floor
    sus = max(4, int(round(0.02 * r / step)))
    tex_med = ndi.median_filter(tex, size=(1, sus), origin=(0, -(sus // 2)))   # median of the NEXT `sus`
    pts, n_in_frame = [], 0
    for i in range(n_rays):
        valid = inside[i]
        if valid.sum() < len(radii) * 0.3:
            continue
        n_in_frame += 1
        k = _first_rise(prof[i], deriv[i], valid, level, dip_len)
        cue = 0
        if k is None and cue_b_usable:              # cue B: the onset of PDMS texture, sustained
            hit = np.nonzero((tex[i] > t_half) & (tex_med[i] > t_half) & valid)[0]
            # A crossing at the very first sample has nothing to interpolate against, and it means the
            # texture was already up at 0.70 r — which is not a well floor, so that ray is dropped.
            if hit.size == 0 or hit[0] == 0:
                continue
            j = int(hit[0])
            lo_t, hi_t = tex[i][j - 1], tex[i][j]
            frac = 0.0 if hi_t == lo_t else float(np.clip((t_half - lo_t) / (hi_t - lo_t), 0.0, 1.0))
            k = (j - 1) + frac                      # sub-sample crossing, in index units like cue A's
            cue = 1
        if k is None:
            continue
        rr = radii[0] + k * step
        pts.append((ang[i], cx + rr * math.cos(ang[i]), cy + rr * math.sin(ang[i]), cue))
    return np.array(pts, dtype=np.float64).reshape(-1, 4), n_in_frame


def _mad_keep(res, keep, floor_px):
    """The rejection step both fits share: which residuals survive one MAD pass.

    The scale is a MAD of the CURRENT inliers, rescaled to a standard deviation by 1.4826, and the window is
    never narrower than ``floor_px`` so an almost-perfect fit does not reject its own rim. One
    implementation because the free and the pinned fit must stay comparable: the pinned fit's RMS is judged
    against the same ``ACCEPT_RMS_FRAC`` gate as the free one's.
    """
    s = 1.4826 * np.median(np.abs(res[keep] - np.median(res[keep])))
    return np.abs(res) <= max(3.0 * s, floor_px)


def _robust_fit(pts, iters=8, floor_px=0.75):
    """Free circle fit with iterative MAD rejection: centre AND radius from the rim points."""
    x, y = pts[:, 1], pts[:, 2]
    keep = np.ones(len(x), bool)
    cx = cy = r = float("nan")
    for _ in range(iters):
        if keep.sum() < MIN_INLIERS:
            break
        cx, cy, r = _fit_circle(x[keep], y[keep])
        new = _mad_keep(np.hypot(x - cx, y - cy) - r, keep, floor_px)
        if (new == keep).all():
            break
        keep = new
    return cx, cy, r, keep, np.hypot(x - cx, y - cy) - r


def _fixed_r_fit(pts, radius, iters=10, floor_px=0.75):
    """Centre only, radius PINNED to ``radius``.

    The start is a Hough vote — every rim point votes on a circle of ``radius`` around itself — so a bad
    candidate centre is discarded rather than refined; then trimmed Gauss-Newton on the centre. This is
    what recovers a well whose rim survives over too little of its circumference for a free fit, and what
    keeps a well the free fit sized badly from reporting that size. The synthetic ``shadow_arcs`` scene is
    the clean case: a broad dark band inside the wall over half the circumference drags a free fit 6-7%
    small at 3-4% RMS, outside the acceptance gate, and the pinned refit recovers it.

    On the real slide it is subtler, and the claim that stood here — that the three rim-less wells free-fit
    4.6% small at 12% RMS and all three failed the gate — was measured before the cue-B plateau was fixed
    (:func:`_plateau_sd`) and is no longer true of any of them. Their free fits now land within 1.9% of the
    consensus at 1.0-1.8% RMS and would pass the acceptance gate on their own; what they do not pass is the
    STRONG gate, on support (51-73% against 80%), so they do not vote on the consensus and are re-fitted
    against it. That is the path this branch is really exercised by: not "the free fit was unusable" but
    "the free fit was not good enough to size the slide".
    """
    x, y = pts[:, 1], pts[:, 2]
    x0, y0 = x.min() - radius - 2, y.min() - radius - 2
    wd = int(x.max() + radius + 4 - x0) + 1
    ht = int(y.max() + radius + 4 - y0) + 1
    acc = np.zeros((ht, wd), np.float32)
    th = np.linspace(0, 2 * np.pi, max(8, int(2 * np.pi * radius)), endpoint=False)
    for xi, yi in zip(x, y):
        vx = np.round(xi + radius * np.cos(th) - x0).astype(int)
        vy = np.round(yi + radius * np.sin(th) - y0).astype(int)
        np.add.at(acc, (vy, vx), 1.0)
    acc = ndi.gaussian_filter(acc, 1.5)
    iy, ix = np.unravel_index(int(np.argmax(acc)), acc.shape)
    cx, cy = ix + x0, iy + y0
    keep = np.abs(np.hypot(x - cx, y - cy) - radius) <= max(3.0, 0.02 * radius)
    for _ in range(iters):
        if keep.sum() < MIN_INLIERS:
            break
        for _gn in range(5):
            dx, dy = x[keep] - cx, y[keep] - cy
            d = np.hypot(dx, dy)
            jac = np.column_stack([-dx / d, -dy / d])
            shift, *_ = np.linalg.lstsq(jac, -(d - radius), rcond=None)
            cx, cy = cx + shift[0], cy + shift[1]
        new = _mad_keep(np.hypot(x - cx, y - cy) - radius, keep, floor_px)
        if (new == keep).all():
            break
        keep = new
    return cx, cy, radius, keep, np.hypot(x - cx, y - cy) - radius


def _refine(img, cx, cy, r, n_rays=RAYS, rounds=3, fixed_r=None, maps=None):
    """Re-sample the rim around the current circle and re-fit, ``rounds`` times. None if it never fit.

    ``maps`` is the :func:`_rim_cue_maps` pair, passed straight through so the whole-image filters are built
    once per slide rather than once per round per candidate.
    """
    # The three ``fixed_r`` tests below ask ``is not None`` rather than truthiness, because a pinned radius
    # is an optional argument and 0.0 is a legal float. That is style hygiene and NOT a guard with evidence
    # behind it, so it is deliberately not mutation-proved, and the claim it used to carry — that a zero
    # would fall back to a free fit and come back unflagged — is retracted. A zero pin is unreachable to
    # begin with: :func:`find_wells` pins to the median of the accepted free fits, or to the scanned
    # ``r_dom``, whose search grid is floored at 2 overview px. Nor does a zero handed straight to this
    # private helper quietly free-fit — it reaches :func:`_rim_points` as the empty band
    # ``arange(0.70 * 0, 1.35 * 0)`` and numpy raises out of its gradient. Reaching that unflagged free fit
    # takes reverting all three tests TOGETHER; revert any one of them alone and a zero pin still yields no
    # well at all, so no single-statement mutation can go red on the claim.
    info = None
    for _ in range(rounds):
        pts, n_frame = _rim_points(img, cx, cy, r if fixed_r is None else fixed_r,
                                   n_rays=n_rays, maps=maps)
        if len(pts) < MIN_RIM_POINTS:
            return info
        if fixed_r is not None:
            ncx, ncy, nr, keep, res = _fixed_r_fit(pts, fixed_r)
        else:
            ncx, ncy, nr, keep, res = _robust_fit(pts)
        if not np.isfinite(nr) or keep.sum() < MIN_INLIERS:
            return info
        cx, cy, r = ncx, ncy, nr
        bins = np.unique((pts[keep, 0] / (2 * np.pi) * 36).astype(int))
        info = {"cx": cx, "cy": cy, "r": r, "rms": float(np.sqrt(np.mean(res[keep] ** 2))),
                "inlier_frac": float(keep.sum() / max(n_frame, 1)),
                "ang_coverage": float(len(bins) / 36),
                "texture_cue_frac": float(pts[keep, 3].mean()),
                "radius_fixed": fixed_r is not None}
    return info


def _split_1d(vals, gap):
    """Indices of ``vals`` grouped by gaps larger than ``gap`` — a 1-D clustering, not a lattice fit."""
    order = np.argsort(vals)
    groups, cur = [], [order[0]]
    for a, b in zip(order[:-1], order[1:]):
        if vals[b] - vals[a] > gap:
            groups.append(cur)
            cur = []
        cur.append(b)
    groups.append(cur)
    return groups


def _scan_candidates(ov, s, min_diameter_px, max_diameter_px):
    """Scan radius with the matched filter and return ``(r_dom, [(x, y, score)])`` in OVERVIEW pixels.

    ``r_dom`` is the radius whose response was strongest over the whole image, which is what every rim fit
    starts from; the candidates are its local maxima, thinned to those scoring at least
    ``CANDIDATE_SCORE_FRAC`` of the best. The two diameter bounds are PARENT pixels and steer this scan only.
    """
    oh, ow = ov.shape
    cd = CANDIDATE_DOWNSAMPLE
    logsd = _log_local_sd(ov)
    small = logsd[:oh // cd * cd, :ow // cd * cd].reshape(oh // cd, cd, ow // cd, cd).mean(axis=(1, 3))
    lo = (min_diameter_px / 2 / s / cd) if min_diameter_px else min(oh, ow) / cd / 40
    hi = (max_diameter_px / 2 / s / cd) if max_diameter_px else min(oh, ow) / cd / 2
    lo = max(float(lo), 2.0)
    coarse = np.geomspace(lo, max(float(hi), lo * 1.05), 20)
    best = max(((r, max([p[2] for p in _peaks(_matched_score(small, r), 1.6 * r)], default=-1.0))
                for r in coarse), key=lambda b: b[1])[0]
    fine = [(r, _peaks(_matched_score(small, r), 1.6 * r)) for r in best * np.linspace(0.9, 1.1, 9)]
    r_dom, cands = max(fine, key=lambda b: max([p[2] for p in b[1]], default=-1.0))
    top = max([p[2] for p in cands], default=0.0)
    cands = [(x * cd + (cd - 1) / 2, y * cd + (cd - 1) / 2, sc)
             for x, y, sc in cands if sc >= CANDIDATE_SCORE_FRAC * top]
    return r_dom * cd, cands


def _passes_fit_quality(f) -> bool:
    """The acceptance gate's QUALITY arms — a finite radius, rim support, angular coverage and fit RMS —
    without its radius-agreement arm.

    One statement, because two gates read it: :func:`_accept_and_grid` adds radius agreement with the
    consensus, and :func:`_fit_candidates` falls back to the free fits that pass it when no fit is strong
    enough to set the consensus. "Would the detector accept this fit on its own merits" must mean the same
    thing in both places.
    """
    return bool(np.isfinite(f["r"]) and f["inlier_frac"] >= ACCEPT_INLIER_FRAC
                and f["ang_coverage"] >= ACCEPT_ANG_COVERAGE and f["rms"] < ACCEPT_RMS_FRAC * f["r"])


def _fit_candidates(ov, cands, r_dom):
    """Fit every candidate's rim and return ``(fits, consensus)``, both in OVERVIEW pixels.

    Each candidate gets a free fit first. The clearly-good free fits set the consensus radius; every other
    candidate is then re-fitted with its radius PINNED to that consensus and comes back flagged
    ``radius_fixed``, which is what recovers a well whose rim survives over too little of its circumference
    to size itself. A voter within ``STRONG_RADIUS_TOL`` of the consensus keeps its own free fit.

    "Clearly good" means the same thing here as at the acceptance gate, ``ACCEPT_RMS_FRAC`` included, and
    deliberately so: the consensus is the diameter every ``radius_fixed`` well REPORTS, so a circle this
    detector is about to refuse as unfittable must not get a vote on it. Support and angular coverage alone
    were not enough — the smooth patch between the wells free-fits 98.9% of its rays as inliers over all 36
    angular bins while landing 17.6% under the true radius at an RMS of 6.3% of it, and on a frame holding
    only one real well the median cannot outvote that.

    With no strong fit, the voters are the free fits that pass the acceptance gate's quality arms
    (:func:`_passes_fit_quality`) — typically wells clipped by the frame, whose rim is measured well but
    over too little of the circle for the strong gate's 0.85 coverage. Only when there are none either does
    the consensus fall back to the scanned ``r_dom``, and that fallback is a warning and NOT a working path:
    ``r_dom`` is the matched filter's best kernel radius, not a rim measurement, and on this module's
    synthetic walled wells it runs 13-17% small (50.99 against a true 60, 33.27 against 40, 76.48 against
    90) — about three times ``ACCEPT_RADIUS_TOL``, so a free fit cannot agree with it and a refit pinned to
    it fails too. A frame that reaches it will normally return no wells.
    """
    # Built once for the whole slide: neither map depends on the candidate, and recomputing them per rim
    # fit cost 0.092 s and ~75 MB of transient on every one of the 54-plus fits an 18-well slide asks for.
    maps = _rim_cue_maps(ov)
    fits = []
    for x, y, sc in cands:
        f = _refine(ov, x, y, r_dom, maps=maps) or {
            "cx": x, "cy": y, "r": float("nan"), "rms": float("nan"), "inlier_frac": 0.0,
            "ang_coverage": 0.0, "texture_cue_frac": 0.0, "radius_fixed": False}
        fits.append(dict(f, score=sc, cand=(x, y)))
    strong = {i for i, f in enumerate(fits)
              if f["inlier_frac"] >= STRONG_INLIER_FRAC and f["ang_coverage"] >= STRONG_ANG_COVERAGE
              and np.isfinite(f["r"]) and f["rms"] < ACCEPT_RMS_FRAC * f["r"]}
    voters = strong or {i for i, f in enumerate(fits) if _passes_fit_quality(f)}
    if voters:
        consensus = float(np.median([fits[i]["r"] for i in voters]))
    else:
        consensus = r_dom
        _logger.warning("well detection: none of the %d candidate circle(s) fitted well enough to set the "
                        "slide's consensus radius, so it falls back to the matched filter's scanned radius "
                        "(%.1f overview px), which runs well under the true radius on a walled well — "
                        "wells that have to be sized by it will most likely be refused", len(fits), r_dom)
    for i, f in enumerate(fits):
        if i in voters and abs(f["r"] / consensus - 1) < STRONG_RADIUS_TOL:
            continue
        sx, sy = (f["cx"], f["cy"]) if np.isfinite(f["r"]) else f["cand"]
        pinned = _refine(ov, sx, sy, consensus, fixed_r=consensus, maps=maps)
        if pinned:
            fits[i] = dict(pinned, score=f["score"], cand=f["cand"])
    return fits, consensus


def _accept_and_grid(fits, consensus, want=None, notes=None):
    """Gate the fits, then name what survives: ``(accepted fits, row_of, col_of, n_rows, n_cols)``.

    Acceptance is radius agreement with the consensus, rim support, angular coverage and fit RMS, taking the
    best-supported fits first so a weaker circle overlapping one already accepted is dropped. When more
    circles survive than ``want`` expects, the extras dropped are the worst FITS on that same ranking — rim
    support, with relative RMS as the tie-break because support saturates near 1 on every good fit — and NOT
    the faintest candidates. The matched filter's candidate response measures a different thing and
    disagrees with fit quality in general: a bright smooth patch between the wells scores well and fits
    badly, so trimming on the response could drop a real well in favour of a false positive. Rows and
    columns then come from 1-D gap clustering rather than a lattice fit, because the real grid is not rigid.

    Raises ``ValueError`` when the grid cannot be named: larger than ``MAX_GRID_ROWS`` x ``MAX_GRID_COLS``,
    or with two accepted circles in one cell. Both are refusals rather than quiet repairs, and the second
    refuses rather than dropping the duplicate because a degenerate clustering discredits the OTHER wells'
    labels too: the gap clustering chains, so one false positive sitting between two real wells can merge
    two whole columns into one and mislabel every well in them.
    """
    acc = []
    for f in sorted(fits, key=lambda f: -f["inlier_frac"]):
        ok = _passes_fit_quality(f) and abs(f["r"] / consensus - 1) < ACCEPT_RADIUS_TOL
        if ok and not any(math.hypot(f["cx"] - g["cx"], f["cy"] - g["cy"]) < f["r"] for g in acc):
            acc.append(f)
    if want is not None and len(acc) > want:
        _logger.warning("well detection accepted %d circles but %d were expected — dropping the %d "
                        "weakest", len(acc), want, len(acc) - want)
        dropped = len(acc) - want
        # Also into ``notes``, because the RETURN VALUE cannot carry this: after the trim the caller's
        # count matches what it asked for, so a caller comparing the two sees nothing, and a log
        # WARNING reaches no operator. A dropped circle may be a real well.
        if notes is not None:
            notes.append(f"{len(acc)} wells were found but {want} were expected, so the {dropped} "
                         f"worst-fitting circle(s) were dropped. If a well is missing, set the expected "
                         f"count to zero and detect again to see every circle that was found.")
        acc = sorted(acc, key=lambda f: (-f["inlier_frac"], f["rms"] / f["r"]))[:want]
    if want is not None and len(acc) < want:
        _logger.warning("well detection found only %d of the %d expected wells — add the rest by hand",
                        len(acc), want)
    if not acc:
        return [], {}, {}, 0, 0
    ys = np.array([f["cy"] for f in acc])
    xs = np.array([f["cx"] for f in acc])
    rows = sorted(_split_1d(ys, consensus), key=lambda g: ys[g].mean())
    cols = sorted(_split_1d(xs, consensus), key=lambda g: xs[g].mean())
    if len(rows) > MAX_GRID_ROWS or len(cols) > MAX_GRID_COLS:
        raise ValueError(f"detected a {len(rows)}x{len(cols)} grid of wells, but well ids only reach "
                         f"{MAX_GRID_ROWS}x{MAX_GRID_COLS} (A1..D6)")
    row_of = {i: ri for ri, g in enumerate(rows) for i in g}
    col_of = {i: ci for ci, g in enumerate(cols) for i in g}
    cells = [(row_of[i], col_of[i]) for i in range(len(acc))]
    if len(set(cells)) != len(cells):
        clashed = sorted(c for c in set(cells) if cells.count(c) > 1)
        raise ValueError(f"two or more detected wells clustered into the same grid cell(s) {clashed} of a "
                         f"{len(rows)}x{len(cols)} grid, so they would be given the same well id and one "
                         f"would silently replace the other")
    return acc, row_of, col_of, len(rows), len(cols)


def find_wells(overview, *, stride, expected=None, min_diameter_px=None, max_diameter_px=None,
               notes=None):
    """Detect circular wells in a strided overview; return :class:`Well`s in PARENT pixels, row-major.

    ``stride`` is the overview's decimation factor (see :class:`Overview`). ``expected`` is a HINT: when
    more wells are accepted than expected, the worst-FITTING extras are dropped; when fewer are found
    nothing is invented — the caller gets what was there and a warning is logged. ``0`` (and ``None``)
    means "let the detector decide"; anything that is not a whole count is refused, because a negative and
    a fraction were both truthy and each silently dropped wells that had been found. That refusal is always
    a ``ValueError`` naming ``expected``, including for a non-finite value, which is why finiteness is
    tested before the conversion rather than left to it.

    ``min_diameter_px``/``max_diameter_px`` bound the radius the matched filter SCANS, in PARENT pixels.
    They are a search range and NOT a constraint on the answer: the radius returned comes from the rim fit
    and the consensus gate, so a range that excludes the real wells still returns their true radius and
    logs a warning. That is the deliberate choice — clamping the fit would mis-size a well and gating the
    acceptance on the range would discard a well that is really there, and being told the range was wrong
    is better than either. A caller wiring these to an operator control must therefore label them as a
    search range, not as a well size. A bound that is not a positive size is refused, as are bounds that
    cross over.

    ``notes`` is an optional list the detector APPENDS operator-facing sentences to: facts a caller
    cannot recover from the return value. At present there is one — that more wells were accepted than
    ``expected`` and the extras were dropped, which the returned count cannot show BECAUSE it was trimmed
    to match. A caller with a status area should show them; the same facts are logged either way.

    Raises ``ValueError`` when the clustered grid cannot be named — larger than ``MAX_GRID_ROWS`` x
    ``MAX_GRID_COLS``, or with two wells landing in one cell — because a well id outside A1..D6 silently
    routes returned spectra to the None bucket, and a repeated id silently loses a well.
    """
    ov = np.asarray(overview, dtype=np.float32)
    if ov.ndim != 2:
        raise ValueError(f"overview must be 2-D, got shape {ov.shape}")
    s = float(stride)
    if not s >= 1:
        raise ValueError(f"stride must be >= 1, got {stride!r}")
    # Validate BEFORE converting: `int()` is what made every bad count silent. A negative was truthy, so
    # `len(acc) > -1` dropped a well; a fraction is truthy too and truncates to 0, so `len(acc) > 0` dropped
    # every well that was found and handed back an empty slide.
    # Finiteness FIRST, and not left to the conversion: `int(float("inf"))` raises `OverflowError`, which a
    # caller guarding a restored or spin-box-derived count with `except ValueError` does not catch at all,
    # and `int(float("nan"))` raises CPython's own ValueError, whose message never mentions `expected`.
    if expected is not None and (not math.isfinite(float(expected)) or int(expected) != expected
                                 or int(expected) < 0):
        raise ValueError(f"expected must be a whole well count, or 0 to let the detector decide, "
                         f"got {expected!r}")
    want = int(expected) if expected else None        # 0 and None both mean "let the detector decide"
    # Each bound is checked on its own, because the cross-over refusal below needs BOTH to be given: a lone
    # negative or zero bound slipped past it and silently collapsed the radius scan onto its 2-pixel floor,
    # so nothing was found at all and the caller read that as an empty slide.
    for _name, _val in (("min_diameter_px", min_diameter_px), ("max_diameter_px", max_diameter_px)):
        if _val is not None and not float(_val) > 0:
            raise ValueError(f"{_name} must be a positive diameter in parent pixels, or None for the "
                             f"detector's own range, got {_val!r}")
    if min_diameter_px and max_diameter_px and float(min_diameter_px) >= float(max_diameter_px):
        raise ValueError(f"min_diameter_px ({min_diameter_px}) must be below max_diameter_px "
                         f"({max_diameter_px})")

    r_dom, cands = _scan_candidates(ov, s, min_diameter_px, max_diameter_px)
    fits, consensus = _fit_candidates(ov, cands, r_dom)
    acc, row_of, col_of, n_rows, n_cols = _accept_and_grid(fits, consensus, want, notes)
    if not acc:
        # Said out loud even without ``expected``: an empty list otherwise reads as an empty slide.
        _logger.warning("well detection found no wells: %d candidate circle(s), none accepted at a consensus "
                        "radius of %.0f parent px — place the wells by hand", len(cands), consensus * s)
        return []
    out = []
    for i in sorted(range(len(acc)), key=lambda i: (row_of[i], col_of[i])):
        f = acc[i]
        out.append(Well(cx=float(f["cx"] * s), cy=float(f["cy"] * s), r=float(f["r"] * s),
                        row=int(row_of[i]), col=int(col_of[i]), rms_px=float(f["rms"] * s),
                        inlier_frac=float(f["inlier_frac"]), ang_coverage=float(f["ang_coverage"]),
                        texture_cue_frac=float(f["texture_cue_frac"]),
                        radius_fixed=bool(f["radius_fixed"]), score=float(f["score"])))
    _logger.info("well detection: %d wells, %d rows x %d cols, mean diameter %.0f parent px",
                 len(out), n_rows, n_cols, float(np.mean([2 * w.r for w in out])))
    if min_diameter_px or max_diameter_px:
        lo_d = float(min_diameter_px) if min_diameter_px else 0.0
        hi_d = float(max_diameter_px) if max_diameter_px else float("inf")
        stray = [2 * w.r for w in out if not lo_d <= 2 * w.r <= hi_d]
        if stray:
            _logger.warning("%d of %d wells fitted a diameter outside the requested search range of "
                            "%.0f to %.0f parent px (%.0f to %.0f found) — the range steers the candidate "
                            "scan only, so these are the measured fits, not clamped values",
                            len(stray), len(out), lo_d, hi_d, min(stray), max(stray))
    return out


# --------------------------------------------------------------------------------- circle <-> crop box
def clipped_by_frame(well, frame_hw) -> bool:
    """Does this well's circle extend past the image? 5 of the real slide's 18 wells do."""
    h, w = int(frame_hw[0]), int(frame_hw[1])
    return bool(well.cx - well.r < 0 or well.cy - well.r < 0
                or well.cx + well.r > w or well.cy + well.r > h)


def crop_box(well, frame_hw):
    """The well's bounding box as ``(x, y, w, h)`` ints, CLIPPED to the frame.

    The circle is the truth and the box is derived: ``apply_roi`` refuses an off-image window, so the box
    must be clipped — but the circle must NOT be, or a frame-clipped well's centre and radius would be
    silently wrong and membership would re-derive a smaller well.

    The rounding and the clamp are ``capture_split.circle_box`` and ``clip_box`` — the ONE statement of
    the box a circular well is cut by, so the detector and the region code cannot disagree about it.
    """
    h, w = int(frame_hw[0]), int(frame_hw[1])
    box = clip_box(circle_box({"cx": well.cx, "cy": well.cy, "r": well.r}), w, h)
    if box is None:
        raise ValueError(f"well at ({well.cx:.1f}, {well.cy:.1f}) r={well.r:.1f} lies entirely outside "
                         f"the {h}x{w} frame")
    return box


def circle_contains(cx, cy, r, x, y) -> bool:
    """Is the point inside the circle? Membership for a circular well (a non-finite point is outside).

    Delegates to ``capture_split.in_circle``, the membership rule the region code applies, so there is
    one statement of it rather than two that could drift."""
    return in_circle({"cx": cx, "cy": cy, "r": r}, x, y)


def well_to_state(well) -> dict:
    """The ``state["slide_region_wells"][well_id]`` record for a well. Plain Python, no numpy scalars."""
    return {"kind": "circle", "cx": float(well.cx), "cy": float(well.cy), "r": float(well.r),
            "fit": {"rms_px": float(well.rms_px), "inlier_frac": float(well.inlier_frac),
                    "ang_coverage": float(well.ang_coverage),
                    "texture_cue_frac": float(well.texture_cue_frac),
                    "radius_fixed": bool(well.radius_fixed)},
            "detector": str(well.detector)}


def circle_from_state(record):
    """``(cx, cy, r)`` from a saved record, validated. Raises ``ValueError`` on anything else.

    Reading ``r`` back is deliberate: ``CircleROI.setSize`` accepts a non-square size, so a restore that
    trusted the widget's width and height could bring a well back as an ellipse.

    The validation is ``capture_split.circle_geometry``, the same one ``normalize_well_shapes`` drops
    by, so a record this refuses is exactly a record membership reads as a rectangle.
    """
    return circle_geometry(record)
