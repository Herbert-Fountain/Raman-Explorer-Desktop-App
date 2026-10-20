"""well_detection.py — find the circular PDMS wells on a whole-slide bright field. Qt-free.

Herb images a microscope slide holding several circular 6 mm PDMS wells (18 of them, 3 x 6, on the
slide this was built against) and needs the app to find them so Cellpose runs only inside the wells and
the counts split per well. The frame is a 2.52 GB BigTIFF, 50000 x 24933 uint16, with NO scale in the
file, so everything here is in PIXELS and the caller converts for display.

READ THIS FIRST — WHICH HALF OF THIS FILE RUNS (2026-09-21)
    :func:`find_wells` is driven by the GENERALISING TWO-CUE ENGINE, whose section begins at
    :data:`RADIUS_FRAC` and whose design and measurements are the 2026-09-20 notebook entry "What a PDMS
    well actually looks like to a detector". It exists because the pipeline described below found 18 of 18
    wells on the slide it was built against and NOTHING AT ALL on the 2026-09-20 culture array — the slide
    Herb has cells on — whose PDMS is strongly striped and whose better-focused floors carry their own
    texture. In short: flatness SEARCHES the radius, darkness REFINES it, the slide has one radius that
    every circle is pinned to, the lattice arbitrates, and a slide that cannot agree on a size REFUSES and
    asks for one operator circle rather than guessing.

    The previous engine's helpers are still in this file and still under test, but ``find_wells`` no longer
    calls them. Live from that half: :func:`_local_sd`, :func:`_rim_cue_maps`, :func:`_rim_points`,
    :func:`_first_rise`, :func:`_plateau_sd`, :func:`_mad_keep` (all reached through
    :func:`_wall_quality`, which measures the wall around the circle the new engine returns) and
    :func:`_name_grid`. No longer reached: :func:`_log_local_sd`, :func:`_disc`, :func:`_masked_mean`,
    :func:`_matched_score`, :func:`_peaks`, :func:`_scan_candidates`, :func:`_fit_circle`,
    :func:`_robust_fit`, :func:`_fixed_r_fit`, :func:`_refine`, :func:`_passes_fit_quality`,
    :func:`_fit_candidates`, :func:`_accept_and_grid`. They were kept rather than deleted so this port
    is one line from being reverted if a real slide regresses; deleting them, and the tests that cover
    them alone, is the follow-up. Everything from here to the end of the "the rim fit" section describes
    that previous engine, not what ``find_wells`` does now.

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

Measured on the real slide through THE PREVIOUS ENGINE, re-measured 2026-09-20 after the cue-B plateau fix
below: 18/18 wells, 3 x 6, mean diameter 6557.0 parent px, diameter CV 0.884%, three wells sized by the
fixed-radius refit, 1.33 s to read the overview and 3.33 s to detect, 223 MB peak RSS against 115 MB at
rest (155 MB of that peak is reached by the read alone). The 3.33 s replaces an 8.6 s measured before the
two whole-image cue maps were hoisted out of the per-candidate loop (:func:`_rim_cue_maps`), and the
"appreciably under 8.6 s" that stood here in its place was an inference from a synthetic scene; it is now
a measurement. What the engine that now runs measures on the same file is at :func:`find_wells`: also
18/18 and 3 x 6, at one diameter of 6408 parent px for the whole slide, in 4.3 s.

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

    The four measured numbers are ``None`` — not 0.0 — on a well NOTHING measured: one recovered from the
    lattice, or one whose wall could not be read at the slide's radius. Zero would read as a wall followed
    perfectly, and these numbers are persisted into ``slide_region_wells`` and quoted in methods tables.
    """
    cx: float
    cy: float
    r: float
    row: int
    col: int
    rms_px: float | None
    inlier_frac: float | None
    ang_coverage: float | None
    texture_cue_frac: float | None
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
    return _name_grid(acc, consensus, want, notes)


def _name_grid(acc, consensus, want=None, notes=None, rank=None):
    """Trim to ``want``, cluster into rows and columns, and refuse a grid that cannot be NAMED:
    ``(kept fits, row_of, col_of, n_rows, n_cols)``.

    Shared by both detection paths, because "which grid can this app name" is a fact about the WELL IDS
    (``A1``..``D6``) and not about how the circles were found. ``rank`` orders the circles best-first for
    the ``want`` trim; it defaults to the rim fit's own quality, and the generalising engine passes its
    per-circle cue strength instead.
    """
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
        acc = sorted(acc, key=rank or (lambda f: (-f["inlier_frac"], f["rms"] / f["r"])))[:want]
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


# ----------------------------------------------------------------- the generalising two-cue engine
# Ported from the prototype proved against both real slides (``data/slide_wells_real/detector_v4.py``);
# every measurement behind it is in the 2026-09-20 notebook entry "What a PDMS well actually looks like
# to a detector", and every constant below cites the failure it exists for. What the matched filter above
# leads with — a flat disc against textured PDMS — is ONE cue, and on the 2026-09-20 culture array it
# found nothing at all: that slide's PDMS is strongly striped and its better-focused floors carry their
# own texture, so the filter's strongest response sat at the smallest radius searched (344 parent px
# against a validated 1,536).
#
# A well is therefore accepted on EITHER cue, each scored against ~300 places on the SAME slide that are
# not wells, so the threshold calibrates itself per image instead of carrying a constant between slides.

#: A well's radius as a fraction of the frame's SHORT side. The four real exports sit at 13%, 10%, 44%
#: and 48% — the last two are crops in which one well nearly fills the frame. A range fitted to the two
#: multi-well slides alone (4-20%) excluded both crops, after which the sweep picked a radius six to
#: eight times too small.
RADIUS_FRAC = (0.05, 0.55)
RADIUS_SWEEP_STEPS = 21
#: Short side, in pixels, the two-cue engine runs at — the size every one of its measurements was made at
#: (:func:`_engine_stride`).
OVERVIEW_SHORT = 1000
FLOOR_RING_FRAC = 0.85           # the ring the floor is read on, inside the wall
OUTER_RING_FRAC = 1.15           # the ring the surround is read on, outside the wall
RING_SAMPLES = 720
#: A ring must be at least this much inside the frame to count as a MEASUREMENT. It was an eighth, and on
#: an export whose wells span the full width a circle hugging the frame edge kept only the arc that
#: crosses the real well's wall, scored well on it, and landed 8,000 px from any well. A genuinely clipped
#: well — the 18-well slide has five — still keeps far more than half its ring.
RING_IN_FRAME_FRAC = 0.5
ACCEPT_STRENGTH = 1.5            # off the grid, a well must beat the slide's own non-well p95 by this
STRONG_STRENGTH = 3.0            # unambiguous enough to fit the lattice from
ON_GRID_STRENGTH = 1.2           # on a position the lattice predicts, confirming is a lower bar
N_BACKGROUND = 300               # non-well places sampled on the same slide
N_SEEDS = 24                     # candidate centres carried into the radius sweep
#: The share of candidates whose own wall sits within ``ACCEPT_RADIUS_TOL`` of the agreed radius, below
#: which the detector returns NO wells and asks for one circle. Measured on the four real exports: 89%,
#: 73%, 67% and 100% — all four of those succeed, so this threshold has no negative example behind it and
#: is a judgement, not a calibration. It sits below the worst real export with room to spare, on the view
#: that a wrong refusal costs the operator one circle while wrong wells cost a whole run.
MIN_RADIUS_AGREEMENT = 0.60
#: How much well-shaped flat area may be left uncovered by the circles returned, as a multiple of one
#: well's area. Without this check the detector returned THREE OF SIX wells at 100% confidence on a frame
#: holding two well sizes — the worst failure this code can have, because every other check judges the
#: circles that were FOUND and none of them can see a well that never became a candidate.
MAX_UNCOVERED_WELLS = 0.50
LEFTOVER_FLAT_PCTILE = 35        # "flat" = local SD under this percentile of the frame's own
LEFTOVER_OPEN_PX = 9             # opened by this much, so single pixels are not a well
EXPECTED_HINT_DEFAULT = 20       # how many candidates to carry when the operator gave no count


def _ring_angles(n, _cache={}):
    """``(cos, sin)`` for ``n`` angles round a circle, built once. The sweeps below evaluate hundreds of
    thousands of rings, and rebuilding the table per ring was a third of the prototype's whole run."""
    if n not in _cache:
        t = np.linspace(0, 2 * np.pi, n, endpoint=False)
        _cache[n] = (np.cos(t), np.sin(t))
    return _cache[n]


def _ring_mean(img, cx, cy, r, n=RING_SAMPLES):
    """Mean of ``img`` on the circle(s) ``(cx, cy, r)``, or ``nan`` where too little of a ring is in frame.

    ``cx``/``cy``/``r`` broadcast against each other and the answer has their common shape, because the
    sweeps evaluate rings in their hundreds of thousands and one Python call per ring cost 16 s on the
    culture array. Evaluated in chunks so the index arrays stay inside the detector's memory budget: a
    whole sweep at once would be a 780 MB int array.
    """
    cos, sin = _ring_angles(n)
    cxb, cyb, rb = np.broadcast_arrays(np.asarray(cx, np.float64), np.asarray(cy, np.float64),
                                       np.asarray(r, np.float64))
    shape = cxb.shape
    cxf, cyf, rf = cxb.reshape(-1), cyb.reshape(-1), rb.reshape(-1)
    H, W = img.shape
    out = np.empty(cxf.size, np.float64)
    chunk = max(1, 4096)
    for lo in range(0, cxf.size, chunk):
        hi = min(lo + chunk, cxf.size)
        xi = np.rint(cxf[lo:hi, None] + rf[lo:hi, None] * cos).astype(np.int32)
        yi = np.rint(cyf[lo:hi, None] + rf[lo:hi, None] * sin).astype(np.int32)
        ok = (xi >= 0) & (xi < W) & (yi >= 0) & (yi < H)
        vals = img[np.clip(yi, 0, H - 1), np.clip(xi, 0, W - 1)]
        cnt = ok.sum(axis=1)
        tot = np.where(ok, vals, 0.0).sum(axis=1)
        out[lo:hi] = np.where(cnt >= n * RING_IN_FRAME_FRAC, tot / np.maximum(cnt, 1), np.nan)
    return out.reshape(shape) if shape else float(out[0])


def _finite(v):
    """``nan`` (a ring too far out of frame to measure) reads as "not a well here", never as a score."""
    return np.where(np.isnan(v), -np.inf, v)


def _darkness(norm, cx, cy, r):
    """The wall is the darkest ring, measured against the FLOOR IT ENCLOSES.

    Measured on both slides: floor 0.49 / 0.74, wall minimum 0.22 at 0.98 r / 0.29 at 1.02 r, outside the
    wall 0.60 / 0.85. So "bright inside minus dark outside" is not what a well is on either slide — it
    scored the 18-well slide's true radius NEGATIVE — and this is.
    """
    r = np.asarray(r, np.float64)
    return _finite(_ring_mean(norm, cx, cy, r * FLOOR_RING_FRAC) - _ring_mean(norm, cx, cy, r))


def _flatness(tex, cx, cy, r):
    """The floor is flat and the machined surround is not: texture outside the wall minus inside it."""
    r = np.asarray(r, np.float64)
    return _finite(_ring_mean(tex, cx, cy, r * OUTER_RING_FRAC)
                   - _ring_mean(tex, cx, cy, r * FLOOR_RING_FRAC))


def _background(norm, tex, r, avoid):
    """``(darkness p95, flatness p95)`` at places on THIS slide that are not wells.

    Seeded, so the same slide gives the same thresholds; the answer is a 95th percentile over ~300 places,
    so which places exactly is immaterial. Centres are drawn from the whole frame and not from the box that
    keeps a ring wholly inside it: when one well fills the frame that box collapses to a sliver and the
    background would then be measured on a thin strip at the edge.
    """
    rng = np.random.default_rng(0)
    H, W = norm.shape
    lo = 0.25 * r
    xs = rng.uniform(lo, max(W - lo, lo + 1.0), N_BACKGROUND)
    ys = rng.uniform(lo, max(H - lo, lo + 1.0), N_BACKGROUND)
    if avoid:
        ax = np.array([a[0] for a in avoid], np.float64)
        ay = np.array([a[1] for a in avoid], np.float64)
        far = np.hypot(xs[:, None] - ax[None, :], ys[:, None] - ay[None, :]).min(axis=1) >= 1.2 * r
        xs, ys = xs[far], ys[far]
    if xs.size == 0:
        return 1e-3, 1e-3
    d = _darkness(norm, xs, ys, np.full(xs.shape, float(r)))
    f = _flatness(tex, xs, ys, np.full(xs.shape, float(r)))
    d, f = d[np.isfinite(d)], f[np.isfinite(f)]
    return (max(float(np.percentile(d, 95)) if d.size else 0.0, 1e-3),
            max(float(np.percentile(f, 95)) if f.size else 0.0, 1e-3))


def _strength(norm, tex, cx, cy, r, thr):
    """How far past this slide's own non-well background a circle is, ON ITS BETTER CUE.

    Neither cue finds every well and which one fails is slide-specific: darkness misses 2 of the 18-well
    slide's wells, where column 2 borders a smooth zone with no visible wall and scores 0.00, and flatness
    is the cue that is thin on the striped array. So the maximum, not a sum and not a vote.
    """
    r = np.full(np.shape(np.asarray(cx, np.float64) + np.asarray(cy, np.float64)), float(r)) \
        if np.isscalar(r) or np.ndim(r) == 0 else np.asarray(r, np.float64)
    return np.maximum(_darkness(norm, cx, cy, r) / thr[0], _flatness(tex, cx, cy, r) / thr[1])


def _offset_grid(span, step):
    """The ``(dx, dy)`` offsets of a square search, as two flat arrays."""
    d = np.arange(-span, span + 1, step, dtype=np.float64)
    dx, dy = np.meshgrid(d, d, indexing="xy")
    return dx.reshape(-1), dy.reshape(-1)


def _best_offset(score_fn, cx, cy, span, step):
    """``(best score, x, y)`` over a square offset search around ``(cx, cy)``."""
    dx, dy = _offset_grid(span, step)
    s = np.asarray(score_fn(cx + dx, cy + dy), np.float64)
    k = int(np.argmax(np.where(np.isfinite(s), s, -np.inf)))
    return float(s[k]), float(cx + dx[k]), float(cy + dy[k])


def _engine_stride(short):
    """How much further to decimate the caller's overview before the two-cue engine runs on it.

    The engine's own measurements were all made at a short side of about 1,000 px, and the cost that fixes
    is the Hough seeding: its accumulator is built per radius over the whole frame, so 21 of them cost 19 s
    on the 18-well slide's stride-18 overview and 37 s on the culture array's stride-9 one — the entire time
    budget spent before the sweep has an answer. Decimating to the size the algorithm was proved at brings
    those to about 2 and 5 s. The factor is the integer that lands closest to that short side, so an
    overview already near it is left alone.

    Nothing measured is lost to this: every radius and centre the engine returns is scaled back, and the
    rim quality the panel shows is read on the caller's own overview, not on this view.
    """
    short = int(short)
    return max(1, min(range(1, max(2, short // 200)),
                      key=lambda k: abs(short / float(k) - OVERVIEW_SHORT)))


def _hough_seeds(edges, r, n):
    """The ``n`` strongest circle centres of radius ``r`` an edge map votes for: ``[(x, y)]``.

    The ONLY seed for the candidate stage, and it is the seed the prototype's measurements were made with.
    An exhaustive scan of the strength cue over a grid was tried both routinely and as a fallback and is
    not used, because every version of it MANUFACTURES wells:

    * routinely, it floods the candidate list, and the lattice below is only as good as the wells it is
      fitted to — with 22 candidates past ``STRONG_STRENGTH`` instead of 18, the junk between the rows
      chained the 18-well slide's three rows into two and the detector returned 12 of its 18 wells;
    * as a fallback when Hough seeds fewer than three unambiguous circles, it put EIGHT wells on a
      synthetic frame holding three, and gating its finds at ``STRONG_STRENGTH`` instead of
      ``ACCEPT_STRENGTH`` did not fix that. The reason is structural: both thresholds are multiples of what
      a non-well place scores on the same frame, and on a frame whose surround is near-uniform noise that
      denominator is tiny, so an extreme of the noise over a thousand grid positions clears any fixed
      multiple of it. The scan has no edge vote to keep it honest and the threshold cannot supply one.

    All four real exports are unaffected by its removal (measured 2026-09-21), and what recovers a well
    whose wall is gone — the case the fallback was there for — is the lattice, which is what recovers the
    18-well slide's two wall-less wells. The honest limit that leaves is written down at
    :func:`_arbitrate_on_the_lattice`: on a frame with fewer than four unambiguous wells there is no
    lattice, so a rim-less well among only two or three is not found, and a well-sized flat patch among
    them is not rejected. The operator sees every circle on the image before anything is segmented.
    """
    from skimage.transform import hough_circle, hough_circle_peaks
    _acc, cx, cy, _rad = hough_circle_peaks(hough_circle(edges, [int(r)]), [int(r)],
                                            total_num_peaks=int(n),
                                            min_xdistance=int(0.7 * r), min_ydistance=int(0.7 * r))
    return [(float(x), float(y)) for x, y in zip(cx, cy)]


def _sweep_radii(short, r_lo=None, r_hi=None):
    """The radii the coarse flatness sweep visits, in overview px, log-spaced.

    ``r_lo``/``r_hi`` are the caller's search range when it gave one; they narrow the sweep and never
    clamp the answer, and a range that leaves nothing to sweep falls back to the detector's own.
    """
    lo = max(float(r_lo) if r_lo else RADIUS_FRAC[0] * short, 4.0)
    hi = float(r_hi) if r_hi else RADIUS_FRAC[1] * short
    if not hi > lo:
        lo, hi = max(RADIUS_FRAC[0] * short, 4.0), RADIUS_FRAC[1] * short
    out = np.unique(np.geomspace(lo, max(hi, lo * 1.05), RADIUS_SWEEP_STEPS).astype(int))
    return out[out >= 4]


def _pick_radius(norm, tex, edges, expect, progress=None, r_lo=None, r_hi=None):
    """``(radius, darkness score, agreement, [(x, y)])`` — the slide's ONE well radius, in overview px.

    Two passes, because the two cues have very different shapes. MEASURED half-maximum peak width at a
    true well centre, as a fraction of the true radius:

    ==========  =======  =====  ======  ======
    cue         18-well  array  3-well  single
    ==========  =======  =====  ======  ======
    darkness      0%       5%     0%      0%
    flatness      5%      10%    25%      0%
    ==========  =======  =====  ======  ======

    Darkness is a razor-sharp peak — on the 3-well export it reads 0.002 at 0.96 of the radius and 0.238
    at 1.01 — so it is an excellent REFINER and a hopeless search: a coarse sweep steps straight past it.
    An earlier version that searched with darkness alone reported 18/18 and 15/15 and looked finished; it
    was landing within 2% of the answer by luck of where its grid fell, and on the third export the same
    code picked a radius more than six times too small. Two green slides were not evidence the search
    worked. Flatness is broad enough to be found by a coarse sweep, but its peak sits at 0.85-0.95 of the
    true radius, because it compares a ring at 0.85 r with one at 1.15 r and is largest just as the outer
    ring clears the wall. So flatness SEARCHES and darkness REFINES.

    Then each candidate centre is refined ON FLATNESS before the darkness sweep, and skipping that step
    biases every radius low by 5-11% (-5.4, -6.8, -6.7, -11.3 against -0.8, +1.9, +5.5, +0.6 with it): a
    seed sits several percent off the well's centre, and an off-centre circle reaches its darkest ring at a
    SMALLER radius, inside the shadow ring rather than on the wall.

    Each candidate then finds its OWN wall by a 1-D darkness sweep and the slide's radius is their median.
    That sweep spans a wide range on purpose: narrowed to 0.8-1.6x the coarse estimate it could not
    represent a well of a different size at all, so on a frame with wells at two radii the smaller three
    fell outside every candidate's sweep, nothing disagreed, and the detector returned the three large
    wells at 100% agreement. The range must be wide enough for disagreement to EXIST.
    """
    coarse = _sweep_radii(min(norm.shape), r_lo, r_hi)
    best_r, best_score = int(coarse[0]), -np.inf
    for i, r in enumerate(coarse):
        # Flatness is measured AT CENTRES A CIRCLE OF THIS RADIUS IS VOTED FOR, and the vote is what makes
        # the sweep work on a crop where one well nearly fills the frame. Scored instead at the flattest
        # places an exhaustive grid could find, the single-well export's sweep peaked at the SMALLEST radius
        # it searched: inside one 8,000 px well any small ring-pair sits on flat floor and scores higher
        # (0.069) than the well's own wall does (0.050), so the radius came out seven times too small
        # (2026-09-21). An edge vote is the circularity prior that rules those places out.
        vals = sorted((v for v in (_best_offset(
            lambda ax, ay: _flatness(tex, ax, ay, float(r)), x, y, 6, 2)[0]
            for x, y in _hough_seeds(edges, float(r), N_SEEDS)) if np.isfinite(v)), reverse=True)
        score = float(np.median(vals[:max(expect, 3)])) if vals else -np.inf
        if score > best_score:
            best_r, best_score = int(r), score
        if progress is not None:
            progress(0.05 + 0.55 * (i + 1) / len(coarse))
    r_flat = best_r
    span_c = max(6, int(0.10 * r_flat))
    grid = np.unique(np.arange(0.55 * r_flat, 1.90 * r_flat, max(1.0, 0.012 * r_flat)).astype(int))
    grid = grid[grid >= 3]
    per_well, centres = [], []
    for x, y in _hough_seeds(edges, float(r_flat), N_SEEDS):
        _s2, cx, cy = _best_offset(lambda ax, ay: _flatness(tex, ax, ay, float(r_flat)),
                                   x, y, span_c, 3)
        centres.append((cx, cy))
        vals = [(_best_offset(lambda ax, ay: _darkness(norm, ax, ay, float(rr)), cx, cy, 4, 2)[0], int(rr))
                for rr in grid]
        vals = [v for v in vals if np.isfinite(v[0]) and v[0] > 0]
        if vals:
            per_well.append(max(vals))
    if progress is not None:
        progress(0.70)
    if not per_well:
        return int(r_flat), -np.inf, 0.0, centres
    # Only candidates whose wall is at least half as clear as the best one get a vote. At a quarter, the
    # junk circles a sparse image proposes each find a "wall" somewhere and outvote the real wells; at a
    # half they drop out, while a genuinely differently sized well — whose wall is just as clear as any
    # other — keeps its vote. Agreement is then judged over every voter, not over the strongest few: the
    # wells that disagree are exactly the ones a "top N by strength" list drops.
    cut = max(p for p, _ in per_well) * 0.50
    top = [v for v in per_well if v[0] >= cut]
    radii = [rr for _p, rr in top]
    r = int(round(float(np.median(radii))))
    agree = sum(1 for v in radii if abs(v - r) <= ACCEPT_RADIUS_TOL * r) / float(len(radii))
    return r, float(np.median([p for p, _ in top])), agree, centres


def _lattice_positions(centres, r, shape):
    """Every position of the grid the found wells imply, EXTRAPOLATED to fill the frame.

    Extrapolation is the point: a whole edge column can be missed, and a lattice built only from the rows
    and columns that were found cannot invent one.
    """
    H, W = shape
    out = []
    for axis, limit in ((0, W), (1, H)):
        vals = np.sort(np.array([c[axis] for c in centres], np.float64))
        groups = [[vals[0]]]
        for v in vals[1:]:
            (groups[-1].append(v) if v - groups[-1][-1] < 1.1 * r else groups.append([v]))
        cent = np.array([np.median(g) for g in groups], np.float64)
        if len(cent) >= 2:
            step = float(np.median(np.diff(cent)))
            if step > 0.5 * r:                      # a step under half a well is clustering noise
                lo = cent[0]
                while lo - step > 0.15 * r:
                    lo -= step
                    cent = np.r_[lo, cent]
                hi = cent[-1]
                while hi + step < limit - 0.15 * r:
                    hi += step
                    cent = np.r_[cent, hi]
        out.append(cent)
    return [(float(x), float(y)) for y in out[1] for x in out[0]]


def _uncovered_flat_wells(tex, kept, r):
    """The largest flat region left UNCOVERED by the circles returned, in units of one well's area.

    This is the only check that can see a well which never became a candidate — every other one judges the
    circles that were found. A well floor is a large flat region whatever its size, so what is left over
    after the accepted circles are erased is a well-shaped thing that was missed.
    """
    flat = ndi.binary_opening(tex < np.percentile(tex, LEFTOVER_FLAT_PCTILE),
                              np.ones((LEFTOVER_OPEN_PX, LEFTOVER_OPEN_PX)))
    yy, xx = np.ogrid[0:flat.shape[0], 0:flat.shape[1]]
    for cx, cy in kept:
        flat[(xx - cx) ** 2 + (yy - cy) ** 2 < (1.15 * r) ** 2] = False
    lab, n_lab = ndi.label(flat)
    if n_lab == 0:
        return 0.0
    biggest = int(np.bincount(lab.ravel())[1:].max())
    return biggest / (math.pi * r * r)


def _wall_quality(ov, cx, cy, r, maps):
    """How well the circle this detector is RETURNING follows the wall: rms / support / coverage / cue mix.

    Measured, not fitted. The circle is already decided — its centre by the strength refine the lattice
    confirmed, its radius by what the slide's wells agreed on — so this re-reads the rim with the two-cue
    sampler above and reports the residuals of THAT circle. ``None`` when the wall could not be read at
    all, which is what makes the well come back flagged ``radius_fixed``, i.e. "check this fit".
    """
    pts, n_frame = _rim_points(ov, cx, cy, r, maps=maps)
    if len(pts) < MIN_RIM_POINTS:
        return None
    res = np.hypot(pts[:, 1] - cx, pts[:, 2] - cy) - r
    keep = _mad_keep(res, np.ones(len(res), bool), 0.75)
    if keep.sum() < MIN_INLIERS:
        return None
    bins = np.unique((pts[keep, 0] / (2 * np.pi) * 36).astype(int))
    return {"rms": float(np.sqrt(np.mean(res[keep] ** 2))),
            "inlier_frac": float(keep.sum() / max(n_frame, 1)),
            "ang_coverage": float(len(bins) / 36),
            "texture_cue_frac": float(pts[keep, 3].mean())}


def _refine_candidates(norm, tex, seeds, r, thr):
    """Each seed refined on STRENGTH and de-duplicated: ``[(x, y, strength, from_lattice)]``."""
    out = []
    for x, y, *_ in seeds:
        s, nx, ny = _best_offset(lambda ax, ay: _strength(norm, tex, ax, ay, float(r), thr), x, y, 6, 2)
        if not np.isfinite(s) or any(math.hypot(nx - k[0], ny - k[1]) < 1.4 * r for k in out):
            continue
        out.append((nx, ny, s, False))
    return out


def _arbitrate_on_the_lattice(norm, tex, cands, r, thr):
    """``([(x, y, strength, from_lattice)], n_recovered, n_rejected_off_grid)``.

    A moulded slide's wells sit on a regular grid, so a dark patch that is NOT on the grid is not a well
    however dark it is — which is exactly what striped PDMS produces. The grid is fitted from the
    candidates that are unambiguous, and then every grid position is judged at a LOWER bar, because a
    position the grid predicts needs only confirming, not discovering. Without this the culture array gains
    five false wells: its weakest true well scores 1.4x the slide's own background, so no single threshold
    both admits that well and excludes a dark stripe.

    Fewer than four unambiguous wells and there is no lattice to fit, so the answer is every candidate that
    beat the slide's own background. That is this detector's honest limit and it cuts both ways: on such a
    frame a well whose wall is gone casts no edge vote and is not found, and a well-sized flat patch is not
    rejected either. Four and not three, because two neighbours cannot tell you the pitch between them — a
    missing middle well leaves a step twice its true size, and the lattice then predicts nothing where the
    missing well is.
    """
    strong = [c for c in cands if c[2] >= STRONG_STRENGTH]
    if len(strong) < 4:
        return [c for c in cands if c[2] >= ACCEPT_STRENGTH], 0, 0
    kept, filled = [], 0
    for x, y in _lattice_positions([(c[0], c[1]) for c in strong], float(r), norm.shape):
        near = [c for c in cands if math.hypot(x - c[0], y - c[1]) < 0.6 * r]
        if near:
            best = max(near, key=lambda c: c[2])
            if best[2] >= ON_GRID_STRENGTH:
                kept.append(best)
            continue
        s, nx, ny = _best_offset(lambda ax, ay: _strength(norm, tex, ax, ay, float(r), thr), x, y, 10, 2)
        if s >= ON_GRID_STRENGTH and not any(math.hypot(nx - k[0], ny - k[1]) < 1.4 * r for k in kept):
            kept.append((nx, ny, s, True))
            filled += 1
    off_grid = len([c for c in cands if c[2] >= ACCEPT_STRENGTH]) - len([k for k in kept if not k[3]])
    return kept, filled, off_grid


def find_wells(overview, *, stride, expected=None, min_diameter_px=None, max_diameter_px=None,
               notes=None, radius_px=None, progress=None):
    """Detect circular wells in a strided overview; return :class:`Well`s in PARENT pixels, row-major.

    Measured on the four real exports, 2026-09-21 (overview read excluded; peak RSS over a ~160 MB resident
    baseline that the read itself accounts for):

    ================  =======================  ==============  ======  ======
    export            automatic result         radius vs val.  time    +RSS
    ================  =======================  ==============  ======  ======
    18-well slide     18/18, 3 x 6             3,204  -1.4%    4.3 s   5 MB
    culture array     15/15, 3 x 5             1,566  +2.0%    9.0 s   3 MB
    3-well crop       REFUSES, then 3/3        —               14.3 s  1 MB
    single-well crop  REFUSES, then 1/1        —               3.6 s   2 MB
    ================  =======================  ==============  ======  ======

    The previous engine found 18/18 on the first and NOTHING on the second. Both crops refuse because the
    search cue cannot see a radius whose outer ring leaves the frame, and both are then found from one
    operator circle (``radius_px``); the reasoning is with ``REAL_CROPS`` in this module's tests.

    ``stride`` is the overview's decimation factor (see :class:`Overview`). ``expected`` is a HINT: when
    more wells are accepted than expected, the worst-FITTING extras are dropped; when fewer are found
    nothing is invented — the caller gets what was there and a warning is logged. ``0`` (and ``None``)
    means "let the detector decide"; anything that is not a whole count is refused, because a negative and
    a fraction were both truthy and each silently dropped wells that had been found. That refusal is always
    a ``ValueError`` naming ``expected``, including for a non-finite value, which is why finiteness is
    tested before the conversion rather than left to it.

    ``radius_px`` is a well radius the OPERATOR has given, in parent pixels, by drawing one circle on one
    well: it skips the radius sweep entirely rather than seeding it, because a moulded slide's wells are the
    same size, so one circle is the whole answer. It is the route out of every refusal below.

    ``min_diameter_px``/``max_diameter_px`` narrow the radii the flatness sweep VISITS, in PARENT pixels.
    They are a search range and not a clamp — the answer comes from the darkness sweep, which reaches to
    1.9x what flatness found — but a range that excludes the wells outright leaves nothing for the sweep's
    candidates to agree on, and the detector then REFUSES and asks for one circle rather than reporting a
    size the request contradicts. A caller wiring these to an operator control must label them as a search
    range, not as a well size. A bound that is not a positive size is refused, as are bounds that cross over.

    ``notes`` is an optional list the detector APPENDS operator-facing sentences to: facts a caller cannot
    recover from the return value. Two kinds reach it — every REFUSAL, because an empty list otherwise reads
    as an empty slide, and the trim that drops circles to match ``expected``, which the returned count cannot
    show because it was trimmed to match. A caller with a status area should show them; the same facts are
    logged either way. Each sentence names what the operator should do next.

    ``progress`` is an optional callable taking a fraction from 0 to 1. The cost is dominated by the radius
    sweep, so it ticks per radius, which is what makes a 4-15 s run legible on a worker thread.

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

    if radius_px is not None and not float(radius_px) > 0:
        raise ValueError(f"radius_px must be a positive well radius in parent pixels, or None to search "
                         f"for one, got {radius_px!r}")
    # The engine runs on a view of the caller's overview at the short side its measurements were made at,
    # and ``es`` is the one factor that takes anything it returns back to PARENT pixels.
    k = _engine_stride(min(ov.shape))
    eng = np.ascontiguousarray(ov[::k, ::k])
    es = s * k
    lo, hi = np.percentile(eng, [1, 99])
    # Contrast-normalised per image, because both cues are differences of grey levels and the threshold they
    # are judged against is measured on this same image: an absolute level would not carry between slides.
    norm = np.clip((eng - lo) / max(float(hi - lo), 1e-6), 0, 1).astype(np.float32)
    tex = _local_sd(norm, TEXTURE_WINDOW_PX)
    from skimage.feature import canny
    edges = canny(norm, sigma=2.0, low_threshold=0.08, high_threshold=0.2)
    if progress is not None:
        progress(0.05)
    n_hint = want or EXPECTED_HINT_DEFAULT
    if radius_px is not None:
        # One circle drawn on one well is enough, because a moulded slide's wells are the same size — so an
        # operator radius is the ANSWER and the sweep is skipped, not merely seeded.
        r = float(radius_px) / es
        agree = 1.0
    else:
        r, _dark, agree, _seed_centres = _pick_radius(
            norm, tex, edges, n_hint, progress=progress,
            r_lo=(float(min_diameter_px) / 2 / es) if min_diameter_px else None,
            r_hi=(float(max_diameter_px) / 2 / es) if max_diameter_px else None)
        if agree < MIN_RADIUS_AGREEMENT:
            return _refuse(
                notes, f"The wells on this image do not agree on a size — only {100 * agree:.0f}% of the "
                       f"circles found fit a radius of {r * es:.0f} px, and "
                       f"{100 * MIN_RADIUS_AGREEMENT:.0f}% is needed. Draw one circle on one well and press "
                       f"Find Wells again; the rest are the same size.")
    if _bounds_exclude(r * es, min_diameter_px, max_diameter_px):
        _logger.warning("well detection settled on a diameter of %.0f parent px, outside the requested "
                        "search range — the range steers the radius sweep only, so this is the measured "
                        "answer and not a clamped one", 2 * r * es)
    seeds = _hough_seeds(edges, r, max(N_SEEDS, 2 * n_hint))
    thr = _background(norm, tex, r, avoid=seeds)
    cands = _refine_candidates(norm, tex, seeds, r, thr)
    if progress is not None:
        progress(0.85)
    kept, filled, off_grid = _arbitrate_on_the_lattice(norm, tex, cands, r, thr)
    if not kept:
        return _refuse(notes, f"No wells were found on this slide at a radius of {r * es:.0f} px. Place "
                              f"them by hand, or draw one circle on a well and press Find Wells again.")
    uncovered = _uncovered_flat_wells(tex, [(c[0], c[1]) for c in kept], r)
    if uncovered > MAX_UNCOVERED_WELLS:
        return _refuse(
            notes, f"{len(kept)} well(s) were found at a radius of {r * es:.0f} px, but a flat area "
                   f"{uncovered:.1f}x the size of one of them is left over, so some wells are probably a "
                   f"different size. Draw one circle on a well that was missed and press Find Wells again.")
    # The wall around the circle this detector is about to RETURN, read on the CALLER's overview and not on
    # the decimated engine view, so the residuals are in the finest pixels available. Built once for the
    # slide: neither cue map depends on the circle.
    maps = _rim_cue_maps(ov)
    fits = []
    for cx, cy, strength, from_lattice in kept:
        wall = None if from_lattice else _wall_quality(ov, cx * k, cy * k, r * k, maps)
        # None and not 0.0 where there is no wall reading: a zero rms is indistinguishable from a wall
        # followed perfectly, and this record is saved and quoted. Absence is the codebase's own
        # convention for a circle nobody fitted (``targeting_slide_regions._circle_state``).
        fits.append({"cx": cx, "cy": cy, "r": r, "score": float(strength),
                     "rms": float(wall["rms"]) if wall else None,
                     "inlier_frac": float(wall["inlier_frac"]) if wall else None,
                     "ang_coverage": float(wall["ang_coverage"]) if wall else None,
                     "texture_cue_frac": float(wall["texture_cue_frac"]) if wall else None,
                     # Every circle carries the slide's ONE radius, so what this flag reports is whether
                     # THIS well's own wall was read at that radius. False means it was, and the numbers
                     # beside it are that measurement; True means the well was recovered from the lattice
                     # or its wall could not be followed, which is what "check this fit" means.
                     "radius_fixed": wall is None})
    acc, row_of, col_of, n_rows, n_cols = _name_grid(fits, r, want, notes, rank=_trim_rank)
    if not acc:
        return _refuse(notes, f"No wells were found on this slide at a radius of {r * es:.0f} px. Place "
                              f"them by hand, or draw one circle on a well and press Find Wells again.")
    out = []
    for i in sorted(range(len(acc)), key=lambda i: (row_of[i], col_of[i])):
        f = acc[i]
        # Geometry is in ENGINE px and scales by ``es``; the wall RMS was measured on the caller's own
        # overview (:func:`_wall_quality`), so it scales by ``s`` — the two are not the same factor.
        out.append(Well(cx=float(f["cx"] * es), cy=float(f["cy"] * es), r=float(f["r"] * es),
                        row=int(row_of[i]), col=int(col_of[i]),
                        rms_px=None if f["rms"] is None else float(f["rms"] * s),
                        inlier_frac=_or_none(f["inlier_frac"]),
                        ang_coverage=_or_none(f["ang_coverage"]),
                        texture_cue_frac=_or_none(f["texture_cue_frac"]),
                        radius_fixed=bool(f["radius_fixed"]), score=float(f["score"])))
    if progress is not None:
        progress(1.0)
    _logger.info("well detection: %d wells, %d rows x %d cols, diameter %.0f parent px (%d recovered from "
                 "the lattice, %d rejected off-grid, %.0f%% of the circles agreed on the radius, %.2f "
                 "wells of flat area left uncovered)", len(out), n_rows, n_cols,
                 float(np.mean([2 * w.r for w in out])), filled, off_grid, 100 * agree, uncovered)
    return out


def _refuse(notes, said):
    """Log an operator-facing refusal, append it to ``notes``, and return no wells.

    A refusal is not an empty slide, and the difference is invisible in the return value — so it is said
    in both channels: ``notes`` reaches the panel's status box, the log reaches the session log. Every one
    of these sentences names what the operator should do next, because the operator is the only one who
    can act on it.
    """
    _logger.warning("well detection: %s", said)
    if notes is not None:
        notes.append(said)
    return []


def _trim_rank(f):
    """Best-first order for the ``expected`` trim: strongest cue first, then the closest wall.

    A circle NOTHING measured ranks last among equals. Its wall residual is ``None``, and ``sorted``
    compares the second element only on a tie — which is exactly where a ``None`` raises instead of
    sorting — so the absence is ordered as ``math.inf``, the far end of "how far is the wall".
    """
    return (-f["score"], math.inf if f["rms"] is None else f["rms"])


def _or_none(v):
    """``float(v)``, or ``None`` when there is no measurement to convert. Plain float, never np.float32."""
    return None if v is None else float(v)


def _bounds_exclude(radius_px, min_diameter_px, max_diameter_px) -> bool:
    """Did the radius the slide settled on fall outside the diameter range the caller asked to search?

    The bounds steer the sweep and do NOT clamp the answer: a range that excludes the real wells still
    returns their true radius, and a warning saying the range was wrong is better than either a mis-sized
    well or a well discarded for being the size it is.
    """
    d = 2.0 * float(radius_px)
    return bool((min_diameter_px and d < float(min_diameter_px))
                or (max_diameter_px and d > float(max_diameter_px)))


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
    """The ``state["slide_region_wells"][well_id]`` record for a well. Plain Python, no numpy scalars.

    A measurement that was never made is written as ``None`` and NOT ``float()``-ed into a 0.0: this record
    is what a session save carries and what a later reader quotes, and a wall RMS of 0.0 px for a circle
    whose wall was never read is a fabricated quality number.
    """
    return {"kind": "circle", "cx": float(well.cx), "cy": float(well.cy), "r": float(well.r),
            "fit": {"rms_px": _or_none(well.rms_px), "inlier_frac": _or_none(well.inlier_frac),
                    "ang_coverage": _or_none(well.ang_coverage),
                    "texture_cue_frac": _or_none(well.texture_cue_frac),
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


#: The detector id a single well found by :func:`find_single_well` carries in its saved record.
SINGLE_WELL_DETECTOR = "single-well dark floor v1"
#: How closely the dark region must match its own equal-area circle to be taken as the well. Set on the
#: real 40x single-well crops of 2026-10-01: Well A1 0.984 (a clean disc — accepted); Well A5 0.931 and
#: Well B5 0.814 (refused: B5's floor carries a bright ring inside the wall, so its dark region is not
#: the well, and a circle fitted to it cut off part of the floor).
SINGLE_WELL_MIN_IOU = 0.95


def find_single_well(overview, *, stride, notes=None, best=None):
    """The ONE round well of a single-well crop, found by its floor being darker than everything around
    it, or None.

    ``best``, a list, receives the circle a refusal for NOT BEING A CLEAN DISC nearly accepted —
    ``{"cx", "cy", "r", "overlap"}`` in parent pixels — so the panel can start the operator's own red circle
    there (Herb, 2026-10-20). Nothing is appended when no floor was seen at all, or when the well is found.

    :func:`find_wells` refuses a single-well crop (its search cue cannot see a radius whose outer ring
    leaves the frame) and asks for one drawn circle. This is the step before that request: smooth the
    overview, split it at Otsu's threshold, keep the largest dark region with its holes filled (cells
    on the floor are bright in places), and take the circle of the same area at its centroid. It is
    accepted only when the region IS a disc — its intersection-over-union with that circle at least
    :data:`SINGLE_WELL_MIN_IOU` — because a wrong circle would silently drop every real cell it cuts
    off. A refusal appends an operator sentence to ``notes``.

    The wall itself is not read, so the record's fit numbers are None and ``radius_fixed`` is True:
    "check this fit", in the panel's words."""
    import cv2
    from scipy import ndimage as ndi
    from skimage.filters import threshold_otsu
    ov = np.asarray(overview, dtype=np.float32)
    if ov.ndim != 2 or min(ov.shape) < 32:
        raise ValueError(f"overview must be a 2-D image of at least 32 px, got shape {ov.shape}")
    s = float(stride)

    def _no(said):
        _refuse(notes, said)
        return None
    sm = cv2.GaussianBlur(ov, (0, 0), 8)
    if not float(sm.max()) > float(sm.min()):
        return _no("The image is uniform, so no well can be seen on it. Draw one circle on the "
                              "well and press Find Wells again.")
    lab, n = ndi.label(sm < threshold_otsu(sm))
    if n == 0:
        return _no("No dark well floor was found on this image. Draw one circle on the well "
                              "and press Find Wells again.")
    region = ndi.binary_fill_holes(lab == (int(np.argmax(np.bincount(lab.ravel())[1:])) + 1))
    ys, xs = np.nonzero(region)
    cy, cx, r = float(ys.mean()), float(xs.mean()), float(np.sqrt(region.sum() / np.pi))
    yy, xx = np.ogrid[:region.shape[0], :region.shape[1]]
    disc = (yy - cy) ** 2 + (xx - cx) ** 2 <= r * r
    iou = float((region & disc).sum() / max((region | disc).sum(), 1))
    if iou < SINGLE_WELL_MIN_IOU:
        if best is not None:
            best.append({"cx": cx * s, "cy": cy * s, "r": r * s, "overlap": iou})
        return _no(f"The dark floor on this image is not a clean circle ({100 * iou:.0f}% "
                              f"overlap with a circle, {100 * SINGLE_WELL_MIN_IOU:.0f}% needed), so the well "
                              f"was not placed automatically. Draw one circle on the well and press Find "
                              f"Wells again.")
    _logger.info("single-well detection: centre (%.0f, %.0f), radius %.0f parent px, disc overlap %.3f",
                 cx * s, cy * s, r * s, iou)
    return Well(cx=cx * s, cy=cy * s, r=r * s, row=0, col=0, rms_px=None, inlier_frac=None,
                ang_coverage=None, texture_cue_frac=None, radius_fixed=True, score=iou,
                detector=SINGLE_WELL_DETECTOR)
