"""well_detection.py — find the circular PDMS wells on a whole-slide bright field. Qt-free.

Herb images a microscope slide holding several circular 6 mm PDMS wells (18 of them, 3 x 6, on the
slide this was built against) and needs the app to find them so Cellpose runs only inside the wells and
the counts split per well. The frame is a 2.52 GB BigTIFF, 50000 x 24933 uint16, with NO scale in the
file, so everything here is in PIXELS and the caller converts for display.

Anatomy, measured on that slide (2026-09-17): the well floor is flat glass and the surrounding PDMS is
machined, so the local standard deviation inside a well is ~8x lower (median ~450 vs ~3,500). Radially,
a ray leaving the centre crosses a flat floor (~31.7k), then a dark band — either a thin ring or a broad
on-glass shadow that still contains cells — then a sharp rise onto the PDMS. That sharp rise is the
physical wall. Three of the 18 wells have essentially no dark band left, so a second cue is needed:
the onset of PDMS texture.

Pipeline
  1. texture map = log local standard deviation (:func:`_log_local_sd`);
  2. candidate centres = a disc-vs-annulus matched filter on that map, scanned over radius and
     normalised by the in-frame fraction of each kernel, so the texture under a kernel that hangs off the
     image border is the mean of the part it covered rather than of the zero padding beyond it; a centre
     holding less than half of its disc (or under a quarter of its annulus) in frame scores -inf, which
     also sets the limit: a well clipped by more than half its area is never a candidate;
  3. per candidate, cast rays and take the first sharp dark->bright rise after a dark dip, falling back
     to the texture onset; fit a circle with iterative MAD rejection;
  4. the clearly-good fits set a consensus radius; every other candidate is re-fitted with the radius
     PINNED to that consensus and marked ``radius_fixed`` so the panel can say "check this fit";
  5. accept on radius agreement, rim support, angular coverage and fit RMS; cluster the accepted centres
     into rows and columns (the real grid is NOT rigid — row offsets reach ~0.9 mm and it is rotated ~1
     degree, so a lattice fit is wrong).

Deliberately NOT a Hough transform: plain Hough missed the two rim-less wells at every setting tried,
or invented circles on the smooth patches between wells.

Measured on the real slide through this module while it was ported off cv2 (2026-09-17): 18/18 wells,
3 x 6, mean diameter 6556.6 px, diameter CV 0.834%, the three rim-less wells recovered by the
fixed-radius refit, 1.4 s to read the overview and 8.6 s to detect, 250 MB peak RSS. That CV describes
the DETECTOR's output and not a part-to-part tolerance of the wells: three of the 18 radii are the
rim-less wells the fixed-radius refit pinned to the slide consensus, so they carry no independent
diameter and sit exactly at the median by construction. Over the 15 freely fitted wells alone the CV is
0.918%, which is the figure to quote when the question is how uniform the manufactured parts are. Read
all of these figures as the provenance they have: that slide lives on an external drive, so
``test_detects_all_eighteen_wells_of_the_real_slide`` SKIPS whenever the drive is absent and the numbers
above are NOT re-checked on an ordinary test run. Re-run that test with the drive mounted before quoting
any of them, and correct them here if the detector has moved.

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
from raman.session.experiment import PLATE_COLS, PLATE_ROWS

_logger = _get_logger("wells")

DETECTOR_ID = "well_detection/1"

#: Largest grid this app can NAME. `raman/session/pointlist_results.py`'s `_WELL_RE` is `^([A-D][1-6])__`,
#: so a returned spectrum from a well outside A1..D6 lands in the None bucket instead of erroring.
MAX_GRID_ROWS = len(PLATE_ROWS)          # 4
MAX_GRID_COLS = len(list(PLATE_COLS))    # 6

DEFAULT_OVERVIEW_TARGET_PX = 2800        # longest overview side; 2800 gives stride 18 on the real slide
TEXTURE_WINDOW_PX = 9                    # local-SD window on the overview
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
    """Move the Y/X axes last and average every other axis away — AFTER striding, never before."""
    a = np.moveaxis(np.asarray(sub), (iy, ix), (-2, -1))
    while a.ndim > 2:
        a = a.mean(axis=0)
    return np.asarray(a, dtype=np.float32)


def overview_from_array(plane, *, target_px: int = DEFAULT_OVERVIEW_TARGET_PX) -> Overview:
    """An :class:`Overview` from a plane the caller ALREADY holds in memory.

    This is the app's path: it is holding a float32 copy of the slide (4.99 GB for the real one), so
    striding that copy costs one 15 MB array and no second read of a 2.5 GB file.
    """
    a = np.asarray(plane)
    if a.ndim < 2:
        raise ValueError(f"plane must be at least 2-D, got shape {a.shape}")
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
            sub = np.asarray(zarr.open(series.aszarr(), mode="r")[sl])
        except Exception:
            _logger.warning("lazy strided read unavailable for %s — reading the whole series, which on a "
                            "whole-slide file costs gigabytes", path, exc_info=True)
            sub = np.asarray(series.asarray())[sl]
    return Overview(image=_collapse(sub, iy, ix), stride=s, frame_hw=hw)


# ------------------------------------------------------------------------------------ candidate centres
def _log_local_sd(img, win: int = TEXTURE_WINDOW_PX):
    """log(1 + local standard deviation) — high on the machined PDMS, low on a well's glass floor."""
    a = np.asarray(img, dtype=np.float32)
    m = ndi.uniform_filter(a, win, mode="reflect")
    m2 = ndi.uniform_filter(a * a, win, mode="reflect")
    return np.log(np.sqrt(np.maximum(m2 - m * m, 0.0)) + 1.0).astype(np.float32)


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


def _rim_points(img, cx, cy, r, n_rays=RAYS, band=(0.70, 1.35), step=0.5, smooth=1.0):
    """Rim samples ``(angle, x, y, from_texture_cue)``, the number of rays that were in frame, and the
    well's floor level. Rays that leave the frame are DROPPED, not extrapolated."""
    H, W = img.shape
    sm = ndi.gaussian_filter(img, smooth) if smooth > 0 else np.asarray(img, np.float32)
    yy, xx = np.mgrid[-1:1:41j, -1:1:41j]
    keep = xx * xx + yy * yy <= 1
    px, py = cx + 0.6 * r * xx[keep], cy + 0.6 * r * yy[keep]
    ok = (px >= 0) & (px < W - 1) & (py >= 0) & (py < H - 1)
    if ok.sum() < 50:                               # centre too far outside the frame to sample a floor
        return np.zeros((0, 4)), 0, float("nan")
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
    a32 = np.asarray(img, np.float32)               # cue B on the UN-smoothed image
    m1 = ndi.uniform_filter(a32, 3)
    m2 = ndi.uniform_filter(a32 * a32, 3)
    sd3 = np.sqrt(np.maximum(m2 - m1 * m1, 0.0))
    tex = ndi.map_coordinates(sd3, [Y.ravel(), X.ravel()], order=1, mode="nearest").reshape(X.shape)
    t_hi = max(8.0 * float(np.median(ndi.map_coordinates(sd3, [py[ok], px[ok]], order=1))), 0.06 * level)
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
        if k is None:                               # cue B: the onset of PDMS texture, sustained
            hit = np.nonzero((tex[i] > t_hi) & (tex_med[i] > 0.5 * t_hi) & valid)[0]
            if hit.size == 0:
                continue
            k = hit[0] + 1.0 / step                 # a 3x3 SD rises one pixel before the step itself
            cue = 1
        rr = radii[0] + k * step
        pts.append((ang[i], cx + rr * math.cos(ang[i]), cy + rr * math.sin(ang[i]), cue))
    return np.array(pts, dtype=np.float64).reshape(-1, 4), n_in_frame, level


def _robust_fit(pts, iters=8, floor_px=0.75):
    """Free circle fit with iterative MAD rejection: centre AND radius from the rim points."""
    x, y = pts[:, 1], pts[:, 2]
    keep = np.ones(len(x), bool)
    cx = cy = r = float("nan")
    for _ in range(iters):
        if keep.sum() < MIN_INLIERS:
            break
        cx, cy, r = _fit_circle(x[keep], y[keep])
        res = np.hypot(x - cx, y - cy) - r
        s = 1.4826 * np.median(np.abs(res[keep] - np.median(res[keep])))
        new = np.abs(res) <= max(3.0 * s, floor_px)
        if (new == keep).all():
            break
        keep = new
    return cx, cy, r, keep, np.hypot(x - cx, y - cy) - r


def _fixed_r_fit(pts, radius, iters=10, floor_px=0.75):
    """Centre only, radius PINNED to ``radius``.

    The start is a Hough vote — every rim point votes on a circle of ``radius`` around itself — so a bad
    candidate centre is discarded rather than refined; then trimmed Gauss-Newton on the centre. This is
    what recovers a well whose rim survives over too little of its circumference for a free fit: on the
    real slide the free fits of the three rim-less wells came out 4.6% small with 12% RMS, or with only
    35-56% ray support, and all three failed the acceptance gate.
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
        res = np.hypot(x - cx, y - cy) - radius
        s = 1.4826 * np.median(np.abs(res[keep] - np.median(res[keep])))
        new = np.abs(res) <= max(3.0 * s, floor_px)
        if (new == keep).all():
            break
        keep = new
    return cx, cy, radius, keep, np.hypot(x - cx, y - cy) - radius


def _refine(img, cx, cy, r, n_rays=RAYS, rounds=3, fixed_r=None):
    """Re-sample the rim around the current circle and re-fit, ``rounds`` times. None if it never fit."""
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
        pts, n_frame, _level = _rim_points(img, cx, cy, r if fixed_r is None else fixed_r, n_rays=n_rays)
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


def find_wells(overview, *, stride, expected=None, min_diameter_px=None, max_diameter_px=None):
    """Detect circular wells in a strided overview; return :class:`Well`s in PARENT pixels, row-major.

    ``stride`` is the overview's decimation factor (see :class:`Overview`). ``expected`` is a HINT: when
    more wells are accepted than expected, the weakest-scoring extras are dropped; when fewer are found
    nothing is invented — the caller gets what was there and a warning is logged. ``0`` (and ``None``)
    means "let the detector decide"; a negative count is refused, because it used to be truthy and so
    silently dropped a well that had been found.

    ``min_diameter_px``/``max_diameter_px`` bound the radius the matched filter SCANS, in PARENT pixels.
    They are a search range and NOT a constraint on the answer: the radius returned comes from the rim fit
    and the consensus gate, so a range that excludes the real wells still returns their true radius and
    logs a warning. That is the deliberate choice — clamping the fit would mis-size a well and gating the
    acceptance on the range would discard a well that is really there, and being told the range was wrong
    is better than either. A caller wiring these to an operator control must therefore label them as a
    search range, not as a well size. Bounds that cross over are refused.

    Raises ``ValueError`` when the clustered grid is larger than ``MAX_GRID_ROWS`` x ``MAX_GRID_COLS``,
    because a well id outside A1..D6 silently routes returned spectra to the None bucket.
    """
    ov = np.asarray(overview, dtype=np.float32)
    if ov.ndim != 2:
        raise ValueError(f"overview must be 2-D, got shape {ov.shape}")
    s = float(stride)
    if not s >= 1:
        raise ValueError(f"stride must be >= 1, got {stride!r}")
    if expected is not None and int(expected) < 0:
        raise ValueError(f"expected must be a well count, or 0 to let the detector decide, "
                         f"got {expected!r}")
    want = int(expected) if expected else None        # 0 and None both mean "let the detector decide"
    if min_diameter_px and max_diameter_px and float(min_diameter_px) >= float(max_diameter_px):
        raise ValueError(f"min_diameter_px ({min_diameter_px}) must be below max_diameter_px "
                         f"({max_diameter_px})")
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
    r_dom *= cd

    fits = []
    for x, y, sc in cands:
        f = _refine(ov, x, y, r_dom) or {"cx": x, "cy": y, "r": float("nan"), "rms": float("nan"),
                                         "inlier_frac": 0.0, "ang_coverage": 0.0,
                                         "texture_cue_frac": 0.0, "radius_fixed": False}
        fits.append(dict(f, score=sc, cand=(x, y)))
    strong = {i for i, f in enumerate(fits)
              if f["inlier_frac"] >= STRONG_INLIER_FRAC and f["ang_coverage"] >= STRONG_ANG_COVERAGE}
    consensus = float(np.median([fits[i]["r"] for i in strong])) if strong else r_dom
    for i, f in enumerate(fits):
        if i in strong and abs(f["r"] / consensus - 1) < STRONG_RADIUS_TOL:
            continue
        sx, sy = (f["cx"], f["cy"]) if np.isfinite(f["r"]) else f["cand"]
        pinned = _refine(ov, sx, sy, consensus, fixed_r=consensus)
        if pinned:
            fits[i] = dict(pinned, score=f["score"], cand=f["cand"])
    acc = []
    for f in sorted(fits, key=lambda f: -f["inlier_frac"]):
        ok = (np.isfinite(f["r"]) and abs(f["r"] / consensus - 1) < ACCEPT_RADIUS_TOL
              and f["inlier_frac"] >= ACCEPT_INLIER_FRAC and f["ang_coverage"] >= ACCEPT_ANG_COVERAGE
              and f["rms"] < ACCEPT_RMS_FRAC * f["r"])
        if ok and not any(math.hypot(f["cx"] - g["cx"], f["cy"] - g["cy"]) < f["r"] for g in acc):
            acc.append(f)
    if want is not None and len(acc) > want:
        _logger.warning("well detection accepted %d circles but %d were expected — dropping the %d "
                        "weakest", len(acc), want, len(acc) - want)
        acc = sorted(acc, key=lambda f: -f["score"])[:want]
    if want is not None and len(acc) < want:
        _logger.warning("well detection found only %d of the %d expected wells — add the rest by hand",
                        len(acc), want)
    if not acc:
        return []
    ys = np.array([f["cy"] for f in acc])
    xs = np.array([f["cx"] for f in acc])
    rows = sorted(_split_1d(ys, consensus), key=lambda g: ys[g].mean())
    cols = sorted(_split_1d(xs, consensus), key=lambda g: xs[g].mean())
    if len(rows) > MAX_GRID_ROWS or len(cols) > MAX_GRID_COLS:
        raise ValueError(f"detected a {len(rows)}x{len(cols)} grid of wells, but well ids only reach "
                         f"{MAX_GRID_ROWS}x{MAX_GRID_COLS} (A1..D6)")
    row_of = {i: ri for ri, g in enumerate(rows) for i in g}
    col_of = {i: ci for ci, g in enumerate(cols) for i in g}
    out = []
    for i in sorted(range(len(acc)), key=lambda i: (row_of[i], col_of[i])):
        f = acc[i]
        out.append(Well(cx=float(f["cx"] * s), cy=float(f["cy"] * s), r=float(f["r"] * s),
                        row=int(row_of[i]), col=int(col_of[i]), rms_px=float(f["rms"] * s),
                        inlier_frac=float(f["inlier_frac"]), ang_coverage=float(f["ang_coverage"]),
                        texture_cue_frac=float(f["texture_cue_frac"]),
                        radius_fixed=bool(f["radius_fixed"]), score=float(f["score"])))
    _logger.info("well detection: %d wells, %d rows x %d cols, mean diameter %.0f parent px",
                 len(out), len(rows), len(cols), float(np.mean([2 * w.r for w in out])))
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
    """
    h, w = int(frame_hw[0]), int(frame_hw[1])
    x0 = max(0, int(math.floor(well.cx - well.r)))
    y0 = max(0, int(math.floor(well.cy - well.r)))
    x1 = min(w, int(math.ceil(well.cx + well.r)))
    y1 = min(h, int(math.ceil(well.cy + well.r)))
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"well at ({well.cx:.1f}, {well.cy:.1f}) r={well.r:.1f} lies entirely outside "
                         f"the {h}x{w} frame")
    return (x0, y0, x1 - x0, y1 - y0)


def circle_contains(cx, cy, r, x, y) -> bool:
    """Is the point inside the circle? Membership for a circular well (a non-finite point is outside)."""
    try:
        return bool((float(x) - float(cx)) ** 2 + (float(y) - float(cy)) ** 2 <= float(r) ** 2)
    except (TypeError, ValueError):
        return False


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
    """
    if not isinstance(record, dict) or record.get("kind") != "circle":
        raise ValueError(f"not a circular well record: {record!r}")
    try:
        cx, cy, r = float(record["cx"]), float(record["cy"]), float(record["r"])
    except (KeyError, TypeError) as exc:
        # A truncated or hand-edited record must fail the same way a malformed one does, or the restore
        # path's `except ValueError` lets a KeyError through and the session fails to open at all.
        raise ValueError(f"circular well record is missing a geometry field: {record!r}") from exc
    if not (math.isfinite(cx) and math.isfinite(cy) and math.isfinite(r)) or r <= 0:
        raise ValueError(f"circular well record has a bad geometry: cx={cx}, cy={cy}, r={r}")
    return cx, cy, r
