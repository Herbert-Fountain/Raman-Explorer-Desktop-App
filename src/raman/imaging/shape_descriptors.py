"""shape_descriptors.py — per-cell outline shape descriptors. Pure numpy/scipy/skimage, no Qt.

Turns a stored cell OUTLINE POLYGON into a fixed-length, dimensionless feature vector suitable for
clustering. Design record: ``docs/superpowers/specs/2026-07-19-shape-clustering-design.md``.

WHY THE POLYGON AND NOT ``state["labels"]``. `segment_mosaic` is block-streaming and never builds a
full label array; `state["labels"]` is ALWAYS a reconstruction from these same outlines (via
`fl_channels.outlines_to_labels`), and that rasterization documents that *later cells overwrite
earlier ones on overlap*. There is no flag distinguishing an original mask from a reconstruction, and
nothing ever clears the key, so a re-segmented well can hold a mask keyed to the OLD cell numbering.
The stored polygon is therefore the single source of truth here. Where a raster is genuinely needed
(solidity; the +/-1 px perturbation used for the ICC gate) we rasterize THAT ONE CELL'S polygon alone
into a local bounding box — never the shared multi-cell array — so overlap-overwrite cannot
contaminate a descriptor.

TWO LOSSY STEPS UPSTREAM, both real and both mitigated here. `segment_mosaic._cell_outline` keeps
only the longest `find_contours` ring (holes and secondary components are discarded) and then runs
`approximate_polygon(tolerance=1.0)` — Douglas-Peucker at 1 px, which destroys exactly the
high-frequency boundary detail perimeter-like descriptors depend on, and destroys it in a
size-dependent way. Outlines are then re-serialized to CSV at 2 decimal places. The mitigations are
the arc-length resample (DP spaces vertices by curvature, not arc length) plus light smoothing along
arc length, and they are not taken on faith: `descriptor_repeatability` FAILS THE BUILD if any
descriptor drifts monotonically with object radius, and `perturbation_icc` drops any of the FIVE
INTERPRETABLE SCALARS that is not reproducible under a +/-1 px mask perturbation (it does not
evaluate the EFD columns — see `shape_feature_matrix`'s SCOPE LIMIT note).

UNITS. Everything is in PIXELS and every descriptor is dimensionless except the single optional
`log10_area_px` column. The pipeline must NEVER read `um_per_px`: it is unpersisted, is a routed
AppState field that can only be set to None (never popped), and is forcibly cleared when a committed
well is reopened. `log10(area_px)` is monotone in `log10(area_um^2)` up to an additive constant that
the scaler removes, so nothing is lost.
"""
from __future__ import annotations

import numpy as np

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("shape")

# --- descriptor layout -------------------------------------------------------------------------
# Block A: EFD invariants. Block B: interpretable scalars the auto-namer reads.
SCALAR_COLS = ("elongation", "solidity", "circularity",
               "curvature_extrema", "radial_sd")
SIZE_COL = "log10_area_px"

# Minimum distinct vertices for a traceable ring. Below this the "polygon" cannot carry a
# meaningful harmonic decomposition (order>=4 needs several independent boundary directions).
MIN_VERTICES = 6
# Cells smaller than this are debris, not cells; their boundary is almost entirely digitization.
MIN_AREA_PX = 20.0

#: Gaussian sigma (in resampled-ring samples) applied along arc length before descriptors. MEASURED,
#: not guessed. Mean perturbation ICC across the five scalars, and the curvature count specifically:
#:
#:     sigma  0.0 -> mean 0.790, curvature 0.402
#:     sigma  1.0 -> mean 0.813, curvature 0.524
#:     sigma  2.0 -> mean 0.887, curvature 0.910   <- shipped
#:     sigma  3.0 -> mean 0.886, curvature 0.920   (circularity starts washing out: 0.883 -> 0.870)
#:
#: 2.0 is the knee: past it the ICC gain flattens while circularity begins losing real signal. The
#: curvature count drives the choice, being a SECOND derivative that amplifies exactly the
#: digitization noise the smoothing exists to suppress.
#:
#: HISTORICAL NOTE, kept because the explanation was wrong TWICE and the second attempt is the more
#: instructive error. These figures replaced an earlier set in which the response was NON-monotonic
#: (sigma 1.0 at 0.813 against 0.862 for no smoothing), first explained as "sigma 1 distorts without
#: denoising" and then, after the curvature derivatives were made periodic and the numbers moved, as
#: an artifact of the one-sided endpoints. Both were wrong, and the second was wrong in the more
#: seductive way: a bug was fixed, a number moved, and the movement was attributed to the property
#: that had been fixed WITHOUT ablating the other property that changed with it.
#:
#: Ablated, the cause is stencil WIDTH, not periodicity. `np.gradient` applied twice gives, on the
#: interior, d2 = (p[i+2] - 2p[i] + p[i-2])/4 — a WIDER second difference than the shipped
#: p[i+1] - 2p[i] + p[i-1], which low-passes the curvature for free. A stencil that is fully periodic
#: but keeps that width reproduces the old non-monotonicity exactly (0.881 at sigma 0 against 0.826
#: at sigma 1) while being perfectly start-invariant. So:
#:
#:   * periodicity buys START-INVARIANCE (0 of 1290 trials flip, against 74 for np.gradient);
#:   * the sigma-0 ICC fell 0.862 -> 0.790 because the tight stencil stops smoothing the UNSMOOTHED
#:     contour for free. sigma 0 only ever looked good because the derivative was secretly smoothing
#:     it. At sigma >= 2 the explicit smoothing dominates and all three stencils agree.
#:
#: The shipped sigma has never changed; only the account of why.
DEFAULT_SMOOTH_SIGMA = 2.0



def efd_n_cols(order):
    """Number of Block-A columns for a given harmonic order.

    ONE definition so the count is never a number repeated in prose. Harmonic 1 contributes a single
    column (the first-ellipse aspect ratio); harmonics 2..order contribute four each."""
    return 4 * (int(order) - 1) + 1


def feature_names(order, *, include_size=False):
    """Ordered feature-vector column names for a given EFD order."""
    names = ["D1_norm"]
    for n in range(2, int(order) + 1):
        names += [f"efd{n}_p", f"efd{n}_q", f"efd{n}_phase_re", f"efd{n}_phase_im"]
    names += list(SCALAR_COLS)
    if include_size:
        names.append(SIZE_COL)
    return names


# --- contour acquisition -----------------------------------------------------------------------
def _segments_properly_intersect(p1, p2, p3, p4):
    """True when segment p1-p2 and segment p3-p4 cross at an interior point."""
    def _orient(a, b, c):
        v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(v) < 1e-12:
            return 0
        return 1 if v > 0 else -1
    o1, o2 = _orient(p1, p2, p3), _orient(p1, p2, p4)
    o3, o4 = _orient(p3, p4, p1), _orient(p3, p4, p2)
    return o1 != o2 and o3 != o4 and o1 != 0 and o2 != 0 and o3 != 0 and o4 != 0


def is_simple_polygon(ring):
    """True when no two non-adjacent edges of the closed ring cross.

    `shapely` is NOT a declared dependency of this project (and `cv2` is importable only
    transitively via cellpose, so using it would silently violate the pinned requirements), so this
    is deliberately hand-rolled rather than delegated.

    VECTORIZED over edge pairs. The scan is inherently O(M^2), and real outlines are small — the
    upstream `approximate_polygon(tolerance=1.0)` leaves ~40 vertices on a typical cell — so a
    Python double loop is fine in production. It is NOT fine in the tail: this runs per cell on the
    compute path, and a pathological outline with several hundred vertices costs ~10^5 Python-level
    segment tests, enough to be felt. numpy keeps the same complexity with a ~100x constant."""
    p = np.asarray(ring, dtype=float)
    if len(p) > 1 and np.allclose(p[0], p[-1]):
        p = p[:-1]
    m = len(p)
    if m < 4:
        return True
    a = p
    b = np.roll(p, -1, axis=0)

    def _orient(p0, p1, p2):
        v = ((p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1])
             - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0]))
        return np.sign(np.where(np.abs(v) < 1e-12, 0.0, v))

    for i in range(m):
        # edges i+2 .. m-1, minus the wrap-around neighbour of edge 0
        js = np.arange(i + 2, m)
        if i == 0 and js.size:
            js = js[js != m - 1]
        if js.size == 0:
            continue
        a_i = np.repeat(a[i][None, :], js.size, axis=0)
        b_i = np.repeat(b[i][None, :], js.size, axis=0)
        o1 = _orient(a_i, b_i, a[js])
        o2 = _orient(a_i, b_i, b[js])
        o3 = _orient(a[js], b[js], a_i)
        o4 = _orient(a[js], b[js], b_i)
        cross = (o1 != o2) & (o3 != o4) & (o1 != 0) & (o2 != 0) & (o3 != 0) & (o4 != 0)
        if np.any(cross):
            return False
    return True


def contour_from_cell(cell):
    """Ordered, closed, consistently-oriented boundary polygon, or (None, reason).

    Returns ``(ring, None)`` where ring is an ``(M, 2)`` float array of ``[x, y]`` in full-res
    brightfield pixels, closed exactly once (first vertex repeated as last) and forced to a positive
    signed shoelace area so every cell traverses in the same direction. An EFD run on a
    reversed ring conjugates every harmonic, which would put a cell and its own re-traversal in
    different clusters.

    Returns ``(None, reason)`` for a cell with no ``outline`` key (legacy sessions; auto cells whose
    contour was not findable also simply lack the key), fewer than ``MIN_VERTICES`` distinct
    vertices, or a self-intersecting ring. NEVER falls back to the shared label array for those —
    mixing polygon-derived and raster-derived boundaries across cells is exactly the contamination
    this module exists to avoid."""
    raw = cell.get("outline") if hasattr(cell, "get") else None
    if raw is None or len(raw) == 0:
        return None, "no_outline"
    p = np.asarray(raw, dtype=float)
    if p.ndim != 2 or p.shape[1] != 2:
        return None, "outline_untraceable"
    if not np.all(np.isfinite(p)):
        return None, "non_finite"
    # unwrap an already-closed ring before counting DISTINCT vertices
    if len(p) > 1 and np.allclose(p[0], p[-1]):
        p = p[:-1]
    if len(np.unique(np.round(p, 6), axis=0)) < MIN_VERTICES:
        return None, "outline_untraceable"
    if not is_simple_polygon(p):
        return None, "outline_untraceable"
    from raman.imaging.cell_edit import signed_polygon_area
    if signed_polygon_area([(float(x), float(y)) for x, y in p]) < 0:
        p = p[::-1]
    return np.vstack([p, p[0]]), None


# --- resampling + smoothing --------------------------------------------------------------------
def resample_arclength(ring, n):
    """``(n, 2)`` points spaced uniformly along the ring's ARC LENGTH.

    Mandatory before the harmonic transform: `approximate_polygon` leaves vertices spaced by
    CURVATURE, so a raw stored outline has many vertices on wiggly stretches and few on straight
    ones. Feeding that directly to a Fourier transform weights the wiggly parts by vertex density,
    which is a segmentation artifact rather than shape.

    The cumulative-arc idiom (`concatenate([[0]], cumsum(seg))`) matches `cell_sampling` and
    `cell_geometry`; the interpolating CLOSED-ring resample itself is new — those modules walk an
    open medial axis with `searchsorted` and never interpolate a ring."""
    p = np.asarray(ring, dtype=float)
    if len(p) < 2 or not np.allclose(p[0], p[-1]):
        p = np.vstack([p, p[0]])
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    total = float(cum[-1])
    if not np.isfinite(total) or total <= 0:
        return None
    t = np.linspace(0.0, total, int(n), endpoint=False)
    return np.column_stack([np.interp(t, cum, p[:, 0]), np.interp(t, cum, p[:, 1])])


def smooth_ring(pts, sigma):
    """Gaussian smoothing along arc length, WRAPPED at the seam.

    The mitigation for the upstream Douglas-Peucker simplification plus the pixel staircase. Wrapping
    matters: a non-periodic filter would flatten the ring precisely at the arbitrary start vertex,
    manufacturing a fake low-curvature region whose position carries no shape information."""
    if sigma is None or sigma <= 0:
        return pts
    from scipy.ndimage import gaussian_filter1d
    return np.column_stack([
        gaussian_filter1d(pts[:, 0], sigma, mode="wrap"),
        gaussian_filter1d(pts[:, 1], sigma, mode="wrap"),
    ])


# --- elliptic Fourier descriptors (Kuhl & Giardina 1982) ---------------------------------------
def efd(pts, order):
    """``(order, 4)`` array of the Kuhl-Giardina coefficients ``[a_n, b_n, c_n, d_n]``.

    Closed form, no fitting. `pts` is closed internally if it is not already."""
    p = np.asarray(pts, dtype=float)
    if len(p) < 2 or not np.allclose(p[0], p[-1]):
        p = np.vstack([p, p[0]])
    d = np.diff(p, axis=0)
    dt = np.linalg.norm(d, axis=1)
    dt[dt == 0] = 1e-12
    t = np.concatenate([[0.0], np.cumsum(dt)])
    T = float(t[-1])
    if not np.isfinite(T) or T <= 0:
        return None
    phi = 2.0 * np.pi * t / T
    coeffs = np.zeros((int(order), 4))
    for n in range(1, int(order) + 1):
        c = T / (2.0 * n * n * np.pi * np.pi)
        cos_p, sin_p = np.cos(n * phi), np.sin(n * phi)
        dcos, dsin = cos_p[1:] - cos_p[:-1], sin_p[1:] - sin_p[:-1]
        coeffs[n - 1, 0] = c * np.sum(d[:, 0] / dt * dcos)      # a_n
        coeffs[n - 1, 1] = c * np.sum(d[:, 0] / dt * dsin)      # b_n
        coeffs[n - 1, 2] = c * np.sum(d[:, 1] / dt * dcos)      # c_n
        coeffs[n - 1, 3] = c * np.sum(d[:, 1] / dt * dsin)      # d_n
    return coeffs


def efd_phasors(coeffs):
    """The complex ("analytic") form of the EFD coefficients: ``(p_n, q_n)``.

    Writing ``z(t) = x(t) + i y(t) = sum_n [ p_n e^{int} + q_n e^{-int} ]`` turns every nuisance
    transform into a pure phase factor, which is the whole reason this formulation is used::

        rotation theta  :  p_n -> e^{i theta} p_n ,  q_n -> e^{i theta} q_n
        start shift tau :  p_n -> e^{i n tau} p_n ,  q_n -> e^{-i n tau} q_n
        scale s         :  p_n -> s p_n ,            q_n -> s q_n
        reflection      :  p_n <-> conj(q_n)
    """
    a, b, c, d = coeffs[:, 0], coeffs[:, 1], coeffs[:, 2], coeffs[:, 3]
    p = ((a + d) + 1j * (c - b)) / 2.0
    q = ((a - d) + 1j * (c + b)) / 2.0
    return p, q


def efd_invariants(coeffs):
    """Translation-, scale-, rotation-, START-POINT- and reflection-invariant descriptor vector.

    Length ``efd_n_cols(order)``.

    WHY NOT KUHL-GIARDINA PHASE ALIGNMENT. The classical normalization estimates a start phase
    ``psi = 0.5*atan2(2(a1 b1 + c1 d1), a1^2 + c1^2 - b1^2 - d1^2)``, which is UNDEFINED as the first
    ellipse approaches a circle — i.e. for every round Huh7. Measured on 200 near-circles with 2%
    radius noise, ``sd(psi) = 0.850 rad``, spanning nearly the full range: that noise randomly rotates
    every higher harmonic, inflating round cells' descriptor variance and manufacturing spurious
    "Round A / Round B" classes. The formulation below has ``max per-column sd = 0.0063`` on the
    same inputs.

    WHY NOT SIMPLE PHASE DIFFERENCES either. The obvious repair — ``cos(phi_n - n*phi_1)`` — is NOT
    rotation invariant, and this was verified numerically before any of this shipped (error 5.6e-02
    under a 37 degree rotation). Rotation acts on the LEFT of the coefficient matrix
    ``M_n = [[a_n, b_n], [c_n, d_n]]`` while a start-vertex shift acts on the RIGHT by ``R(n tau)``;
    under a rotation theta EVERY harmonic's phase shifts by the SAME theta, so the difference picks
    up ``theta*(1 - n)``. The two group actions are different and need genuinely bi-invariant
    combinations, which is what the phasor products below are.

    COLUMNS (all divided by the harmonic-1 scale ``hypot(|p1|, |q1|)``):

    * ``D1_norm`` = ``||p1| - |q1|| / (|p1| + |q1|)`` — the first ellipse's minor/major axis ratio
      (1 = circle, -> 0 = degenerate line). The planning draft called harmonic 1 constant and
      proposed dropping it; that was wrong. Under KG normalization A1=1 and B1=C1=0, but D1 is the
      ASPECT RATIO and is among the most informative single numbers available — measured
      1.0000 / 0.5869 / 0.3252 / 0.1704 for aspect 1:1 / 2:1 / 4:1 / 8:1, strictly monotone.
    * per harmonic ``n = 2..order``: ``|p_n|``, ``|q_n|``, ``Re(I_n)``, ``|Im(I_n)|`` where
      ``w_n = p_n q_n`` (start-point invariant, since the ``e^{+in tau}`` and ``e^{-in tau}`` cancel;
      carries rotation phase ``e^{2 i theta}``) and ``I_n = w_n conj(w_1) / |w_1|`` (rotation
      invariant too, the ``e^{2 i theta}`` cancelling). Reflection conjugates ``I_n``, so ``Re`` is
      already invariant and ``|Im|`` restores invariance for the imaginary part. These two columns
      retain the relative-phase information that magnitudes alone discard.
    """
    p, q = efd_phasors(coeffs)
    scale = float(np.hypot(abs(p[0]), abs(q[0])))
    if not np.isfinite(scale) or scale <= 0:
        return None
    p = p / scale
    q = q / scale
    mag = abs(p[0]) + abs(q[0])
    d1_norm = float(abs(abs(p[0]) - abs(q[0])) / mag) if mag > 0 else 0.0
    w1 = p[0] * q[0]
    aw1 = abs(w1)
    out = [d1_norm]
    for n in range(2, coeffs.shape[0] + 1):
        wn = p[n - 1] * q[n - 1]
        inv = (wn * np.conj(w1) / aw1) if aw1 > 0 else 0.0 + 0.0j
        out.extend([float(abs(p[n - 1])), float(abs(q[n - 1])),
                    float(inv.real), float(abs(inv.imag))])
    return np.asarray(out, dtype=float)


def efd_reconstruct(coeffs, n_out=256, centroid=(0.0, 0.0)):
    """Inverse transform: the closed curve implied by ``coeffs``, as ``(n_out, 2)``."""
    order = coeffs.shape[0]
    t = np.linspace(0, 2 * np.pi, int(n_out), endpoint=False)
    x = np.full(int(n_out), float(centroid[0]))
    y = np.full(int(n_out), float(centroid[1]))
    for n in range(1, order + 1):
        a, b, c, d = coeffs[n - 1]
        x = x + a * np.cos(n * t) + b * np.sin(n * t)
        y = y + c * np.cos(n * t) + d * np.sin(n * t)
    return np.column_stack([x, y])


def choose_order(pts, order_max=8, order_min=4, power_frac=0.99):
    """Smallest order capturing ``power_frac`` of the harmonic power, clamped to [min, max].

    A FIXED order of 8 on a Douglas-Peucker-simplified, pixel-staircase boundary spends its top
    harmonics encoding digitization noise, which is then handed to the clusterer as if it were
    shape. Choosing by cumulative power lets a smooth well use fewer harmonics and a genuinely
    complex one use more. The chosen order is recorded in the run params and shown in the panel, so
    the descriptor length is never a silent variable."""
    c = efd(pts, int(order_max))
    if c is None:
        return int(order_min)
    p, q = efd_phasors(c)
    power = np.abs(p) ** 2 + np.abs(q) ** 2
    total = float(power.sum())
    if not np.isfinite(total) or total <= 0:
        return int(order_min)
    cum = np.cumsum(power) / total
    k = int(np.searchsorted(cum, float(power_frac)) + 1)
    return int(min(max(k, int(order_min)), int(order_max)))


# --- single-cell rasterization (never the shared labels array) ---------------------------------
def rasterize_cell(ring, pad=2):
    """``(mask, (x0, y0))`` — this ONE cell's polygon filled into a local bounding box.

    Deliberately local: rasterizing into the shared multi-cell label array would let a neighbouring
    cell's overlap silently overwrite part of this boundary (`outlines_to_labels` is last-writer-wins),
    which would corrupt solidity and every perturbation-based reproducibility number."""
    from skimage.draw import polygon as _sk_polygon
    p = np.asarray(ring, dtype=float)
    x0 = int(np.floor(p[:, 0].min())) - int(pad)
    y0 = int(np.floor(p[:, 1].min())) - int(pad)
    w = int(np.ceil(p[:, 0].max())) - x0 + int(pad) + 1
    h = int(np.ceil(p[:, 1].max())) - y0 + int(pad) + 1
    if w <= 0 or h <= 0 or w * h > 50_000_000:
        return None, (0, 0)
    mask = np.zeros((h, w), dtype=bool)
    rr, cc = _sk_polygon(p[:, 1] - y0, p[:, 0] - x0, shape=mask.shape)
    mask[rr, cc] = True
    return mask, (x0, y0)


# --- interpretable scalars ----------------------------------------------------------------------
def _perimeter(pts):
    """Closed-ring perimeter of the SMOOTHED, RESAMPLED contour.

    This module's own definition, deliberately NOT `cell_geometry.morphometrics`' perimeter, which
    comes from `regionprops` on a raster. The two are different measurements (a raster perimeter
    counts staircase steps) and mixing them inside one feature vector would make circularity
    incomparable between cells depending on which path produced it."""
    p = np.asarray(pts, dtype=float)
    closed = np.vstack([p, p[0]])
    return float(np.sum(np.linalg.norm(np.diff(closed, axis=0), axis=1)))


#: Gaussian sigma for the curvature signal, as a FRACTION of the ring's sample count — so the
#: smoothing spans a fixed fraction of the perimeter and the descriptor stays scale-invariant.
CURV_SMOOTH_FRAC = 6.0 / 256.0
#: Peak prominence as a multiple of MEAN |curvature|. See _curvature_extrema for why the mean and
#: not the range.
CURV_PROMINENCE = 1.5


def _curvature_extrema(pts, prominence=CURV_PROMINENCE, smooth_frac=CURV_SMOOTH_FRAC):
    """Count of significant curvature maxima on the smoothed ring — a protrusion count.

    Replaces the draft's `convexity_defect_frac`, which is largely redundant with solidity (both are
    hull-versus-object ratios). Protrusion count is what actually separates a spindly fibroblast
    from a lobed one at the same solidity.

    TWO CORRECTIONS FORCED BY THE QUALITY GATES, both worth stating because the naive version looks
    perfectly reasonable and is badly wrong:

    1. Curvature is a SECOND derivative, so it amplifies the pixel staircase that survives the
       outline's Douglas-Peucker simplification. The curvature SIGNAL is therefore smoothed along
       arc length (wrapped) before peak finding — smoothing the contour alone is not enough.

    2. Prominence is relative to MEAN |curvature|, not to its RANGE. A range-relative threshold
       self-defeats on a smooth shape: for a disk the true curvature is constant, so the range
       collapses to noise and `0.15 * range` admits every noise wiggle. Measured, the range-relative
       version reported 16-56 "protrusions" on a PERFECT DISK at every smoothing level tried, and
       scored ICC 0.18 under a +/-1 px perturbation — it was measuring the segmenter. Mean |curvature|
       is 1/R for a circle and does not collapse, so noise stays far below threshold. With the
       shipped constants a disk gives 0 protrusions at r = 10, 20, 40 and 60; a 4:1 ellipse gives 2
       (its two tips); and 6-harmonic synthetic blobs give 5-6.
    """
    from scipy.signal import find_peaks
    from scipy.ndimage import gaussian_filter1d
    p = np.asarray(pts, dtype=float)
    # PERIODIC central differences w.r.t. the (uniform) arc-length parameter.
    #
    # `np.gradient` is NOT periodic: it one-sides the two endpoints, so k[0] and k[-1] came from
    # extrapolated edges even though a closed ring has no endpoints. The consequence that matters is
    # not a wrong value at one index but a START-DEPENDENT COUNT: rolling an already-resampled ring,
    # i.e. changing nothing whatsoever except which sample is called first, moved the protrusion
    # count on 74 of 1290 trials (30 rings x 43 offsets). With this stencil it is 0 of 1290.
    #
    # Deliberately NOT cited as evidence: the low k[0] on a snapped disk. That was in an earlier
    # version of this comment, and it does not survive its control — the shipped stencil gives
    # k[0] = 0.0034 against the old 0.0038, so the notch is the pixel staircase at that point of the
    # ring, not an endpoint artifact. Only k[-1] genuinely improves (0.0133 -> 0.0069). Under a
    # periodic stencil index 0 is not a seam at all, so singling it out cannot show anything.
    d1 = (np.roll(p, -1, axis=0) - np.roll(p, 1, axis=0)) / 2.0
    d2 = np.roll(p, -1, axis=0) - 2.0 * p + np.roll(p, 1, axis=0)
    num = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    den = (d1[:, 0] ** 2 + d1[:, 1] ** 2) ** 1.5
    with np.errstate(divide="ignore", invalid="ignore"):
        k = np.where(den > 1e-12, num / den, 0.0)
    if not np.any(np.isfinite(k)):
        return 0.0
    k = np.nan_to_num(k)
    sigma = max(float(smooth_frac) * len(k), 1.0)
    k = gaussian_filter1d(k, sigma, mode="wrap")
    scale = float(np.mean(np.abs(k)))
    if not np.isfinite(scale) or scale <= 0:
        return 0.0
    # search a tripled ring so a peak sitting on the arbitrary seam is not missed, then count only
    # the peaks belonging to the middle copy
    trip = np.concatenate([k, k, k])
    peaks, _ = find_peaks(trip, prominence=float(prominence) * scale)
    n = len(k)
    return float(np.sum((peaks >= n) & (peaks < 2 * n)))


def _radial_sd(pts):
    """SD / mean of the centroid->boundary distance. Scale-invariant roughness."""
    p = np.asarray(pts, dtype=float)
    r = np.linalg.norm(p - p.mean(axis=0), axis=1)
    m = float(r.mean())
    return float(r.std() / m) if m > 0 else 0.0


def scalar_descriptors(ring, pts):
    """The Block-B interpretable scalars, as a dict. `ring` is the raw closed polygon,
    `pts` the smoothed arc-length resample."""
    from raman.imaging.cell_edit import polygon_area
    from raman.imaging.cell_sampling import _elongation_and_axis

    area = float(polygon_area([(float(x), float(y)) for x, y in np.asarray(ring)[:-1]]))
    per = _perimeter(pts)
    circ = (4.0 * np.pi * area / (per * per)) if per > 0 else 0.0
    circ = float(min(circ, 1.0))                       # digitization can push it just over 1

    mask, _ = rasterize_cell(ring)
    solidity = float("nan")
    elong = float("nan")
    if mask is not None and mask.sum() >= 3:
        from skimage.measure import regionprops, label as _sk_label
        props = regionprops(_sk_label(mask.astype(np.uint8)))
        if props:
            biggest = max(props, key=lambda r: r.area)
            try:
                solidity = float(biggest.solidity)
            except Exception:
                solidity = float("nan")
        # elongation via the ONE platform definition of a principal axis — never a second PCA
        coords = np.argwhere(mask).astype(float)
        e, _axis = _elongation_and_axis(coords)
        # _elongation_and_axis returns inf for a degenerate (zero-width) covariance; clip so one
        # pathological cell cannot dominate every Euclidean distance in the feature space
        elong = float(np.clip(e, 1.0, 20.0)) if np.isfinite(e) else 20.0

    return {
        "elongation": elong,
        "solidity": solidity,
        "circularity": circ,
        "curvature_extrema": _curvature_extrema(pts),
        "radial_sd": _radial_sd(pts),
        "_area_px": area,
    }


# --- the one feature-matrix entry point ---------------------------------------------------------
DROP_REASONS = {
    "no_outline": "No outline stored for this cell",
    "outline_untraceable": "Outline could not be traced (mask may be split or too thin)",
    "too_small": "Too small (area {area:.0f} px²; minimum {minimum:.0f})",
    "touches_border": "Touches the image edge (truncated cell)",
    "seam_truncated": "Reassembled from pieces across a segmentation tile seam",
    "non_finite": "A shape measurement was not finite",
}


def drop_reason_text(reason, **kw):
    """Human-readable text for a machine drop reason. Rendered in the panel, not logged —
    a dropped cell is usually a segmentation failure the user can go and fix."""
    return DROP_REASONS.get(reason, reason).format(**kw)


def cell_descriptors(cell, *, order=None, n_resample=256, smooth_sigma=DEFAULT_SMOOTH_SIGMA,
                     order_max=8, order_min=4, power_frac=0.99):
    """``(row_dict, None)`` or ``(None, reason)`` for a single cell. Pure; no state touched."""
    ring, reason = contour_from_cell(cell)
    if ring is None:
        return None, reason
    pts = resample_arclength(ring, n_resample)
    if pts is None:
        return None, "outline_untraceable"
    pts = smooth_ring(pts, smooth_sigma)
    use_order = int(order) if order else choose_order(
        pts, order_max=order_max, order_min=order_min, power_frac=power_frac)
    coeffs = efd(pts, use_order)
    if coeffs is None:
        return None, "non_finite"
    inv = efd_invariants(coeffs)
    if inv is None:
        return None, "non_finite"
    sc = scalar_descriptors(ring, pts)
    if sc["_area_px"] < MIN_AREA_PX:
        return None, "too_small"
    row = {"efd": inv, "order": use_order, **sc}
    return row, None


#: A descriptor whose ICC under a +/-1 px boundary perturbation is below this is measuring the
#: SEGMENTER, not the cell, and is dropped from the clustering feature set. Standard morphometrics
#: practice. NOT to be relaxed to keep a descriptor that fails it.
ICC_FLOOR = 0.75
#: How many cells to subsample for the runtime ICC gate. Each costs three descriptor evaluations.
ICC_SAMPLE_N = 24


def shape_feature_matrix(cells, *, include_size=False, order=None, n_resample=256,
                         smooth_sigma=DEFAULT_SMOOTH_SIGMA, order_max=8, order_min=4, power_frac=0.99,
                         exclude_border=True, image_shape=None, icc_gate=True,
                         icc_sample_n=ICC_SAMPLE_N, seed=None):
    """THE feature-matrix entry point — one function so the drop policy cannot drift.

    Returns ``(X, kept_ids, names, dropped, meta)``:

    * ``X``      — ``(n_kept, n_features)`` float64
    * ``kept_ids`` — cell ids, index-parallel with X's rows
    * ``names``  — column names, index-parallel with X's columns
    * ``dropped``— ``{cell_id: machine_reason}``. A dropped cell gets NO cluster label anywhere: it
      is absent from the labels map, never zero-filled into a class it was never assigned to.
    * ``meta``   — ``{"icc", "dropped_features", "orders", "reasons"}``

    THE ICC GATE RUNS ON THE REAL CELLS, not against a hardcoded blocklist. Which descriptors
    survive a +/-1 px boundary perturbation is a property of THIS well's segmentation quality, not a
    universal constant, so it is measured per run and reported. At the shipped defaults all five
    scalars clear the floor on synthetic data (mean ICC 0.887, lowest 0.764 for solidity); a
    descriptor that fails on a particular well is dropped from the FEATURE SET for that run only.
    Dropped descriptors are still computed and still shown in the cluster-profile table as
    descriptive medians — they just get no vote in the clustering.

    SCOPE LIMIT, stated because the phrase "the feature set" overstates it: `perturbation_icc`
    reports only the ``SCALAR_COLS``, so the gate can drop at most those 5 of the ~34 columns. The
    ~29 EFD columns are NEVER evaluated and can never be dropped, however irreproducible they are —
    and the high harmonics are exactly where +/-1 px boundary noise lands hardest. Extending the ICC
    to the EFD block is the obvious improvement; it is not done here because the EFD columns are not
    individually interpretable, so dropping a scattered subset of harmonics would leave a descriptor
    whose length and meaning vary per run. The honest present position is that the gate protects the
    interpretable scalars and the block-variance weighting limits what an unreliable EFD block can
    contribute overall."""
    cells = list(cells or [])
    rows, ids, dropped, orders, rings = [], [], {}, [], []
    for c in cells:
        cid = c.get("id")
        if cid is None:
            continue
        cid = int(cid)
        # A cell reassembled across a tiling seam. `segment_mosaic` recovers it from its fragments
        # with an exact area and centroid, but its OUTLINE is re-traced from the reassembled mask and
        # the reassembly is exact only for a cell its fragments fully cover — so the boundary is the
        # one thing about it that may still be part-cell. Since every descriptor here is a boundary
        # measurement, such a cell is excluded under the same setting that excludes frame-clipped
        # ones, and for the same reason.
        #
        # This is the consumer the `truncated` flag was created for. `touches_border` below only sees
        # the OUTER mosaic frame; a seam-truncated cell sits nowhere near it and passes that check.
        if exclude_border and c.get("truncated"):
            dropped[cid] = "seam_truncated"
            continue
        if exclude_border and image_shape is not None and touches_border(c, image_shape):
            dropped[cid] = "touches_border"
            continue
        row, reason = cell_descriptors(
            c, order=order, n_resample=n_resample, smooth_sigma=smooth_sigma,
            order_max=order_max, order_min=order_min, power_frac=power_frac)
        if row is None:
            dropped[cid] = reason
            continue
        vals = list(row["efd"]) + [row[k] for k in SCALAR_COLS]
        if include_size:
            vals.append(float(np.log10(max(row["_area_px"], 1.0))))
        if not np.all(np.isfinite(vals)):
            dropped[cid] = "non_finite"
            continue
        rows.append(vals)
        ids.append(cid)
        orders.append(row["order"])
        ring, _ = contour_from_cell(c)
        if ring is not None:
            rings.append(ring)

    # EFD length varies with the chosen order, so a mixed-order batch cannot be stacked. Settle on
    # the modal order and recompute the minority at that order rather than silently truncating.
    if rows and len({len(r) for r in rows}) > 1:
        modal = int(np.bincount(np.asarray(orders)).argmax())
        rows, ids, orders2 = [], [], []
        for c in cells:
            cid = c.get("id")
            if cid is None or int(cid) in dropped:
                continue
            row, reason = cell_descriptors(
                c, order=modal, n_resample=n_resample, smooth_sigma=smooth_sigma)
            if row is None:
                dropped[int(cid)] = reason
                continue
            vals = list(row["efd"]) + [row[k] for k in SCALAR_COLS]
            if include_size:
                vals.append(float(np.log10(max(row["_area_px"], 1.0))))
            if not np.all(np.isfinite(vals)):
                dropped[int(cid)] = "non_finite"
                continue
            rows.append(vals); ids.append(int(cid)); orders2.append(modal)
        orders = orders2

    if not rows:
        return (np.zeros((0, 0)), [], [], dropped,
                {"icc": {}, "dropped_features": [], "orders": [], "reasons": dict(dropped)})

    X = np.asarray(rows, dtype=float)
    used_order = int(orders[0]) if orders else (order or order_max)
    names = feature_names(used_order, include_size=include_size)

    icc, drop_feats = {}, []
    if icc_gate and len(rings) >= 4:
        rng = np.random.default_rng(seed if seed is not None else 0)
        idx = rng.permutation(len(rings))[:int(icc_sample_n)]
        icc = perturbation_icc([rings[i] for i in idx], order=used_order,
                               n_resample=n_resample, smooth_sigma=smooth_sigma)
        drop_feats = [k for k, v in icc.items() if v < ICC_FLOOR]
        if drop_feats:
            keep = [i for i, nm in enumerate(names) if nm not in drop_feats]
            X = X[:, keep]
            names = [names[i] for i in keep]
    return X, ids, names, dropped, {"icc": icc, "dropped_features": drop_feats,
                                    "orders": orders, "reasons": dict(dropped)}


def synthetic_disk(r, n=200, cx=0.0, cy=0.0, aspect=1.0):
    """A closed polygon disk/ellipse of radius r, SNAPPED TO THE PIXEL GRID.

    Snapping is the point: an ideal float circle has no digitization error, so a repeatability sweep
    over ideal circles would pass trivially and prove nothing. Rounding to integer pixel coordinates
    reproduces the staircase that real `find_contours` output has, which is what actually makes
    perimeter-like descriptors size-dependent."""
    t = np.linspace(0, 2 * np.pi, int(n), endpoint=False)
    x = np.round(cx + r * aspect * np.cos(t))
    y = np.round(cy + r * np.sin(t))
    pts = np.column_stack([x, y])
    # drop consecutive duplicates the rounding introduced at small r
    keep = np.any(np.diff(np.vstack([pts, pts[0]]), axis=0) != 0, axis=1)
    pts = pts[keep]
    return np.vstack([pts, pts[0]])


#: Radius (px) below which digitization dominates the boundary and circularity is measurably biased
#: (0.71 at r=6 vs 0.998 at r=60 on a perfect disk). The build gate is applied at or above this
#: radius; smaller objects are reported separately rather than silently averaged in.
REPEATABILITY_MIN_R = 12
#: Build-gate tolerances. A descriptor passes on EITHER, because relative drift is undefined for a
#: descriptor whose true value is ~0 on the probe shape (radial_sd on a disk), while absolute drift
#: is uninformative for one whose natural range is large.
REPEATABILITY_REL_TOL = 0.20
REPEATABILITY_ABS_TOL = 0.05


def descriptor_repeatability(radii=None, n=400, min_r=REPEATABILITY_MIN_R, **kw):
    """Per-descriptor drift across an OBJECT-SIZE sweep.

    ``{name: {"values", "radii", "drift", "abs_drift", "gated"}}``.

    Standard morphometrics practice and a BUILD GATE, not a diagnostic. Every descriptor here claims
    to be scale-invariant; this measures whether that is true on PIXEL-SNAPPED shapes. It is not
    pedantry — digitization inflates a measured perimeter proportionally more for a small object than
    a large one, so a naive circularity silently encodes SIZE. A descriptor that trends
    monotonically with radius would smuggle area back into a feature set whose whole promise is that
    size is a separate, toggleable column.

    TWO drift numbers are reported, and the gate passes on either:

    * ``drift`` — range / mean magnitude. Dimensionless, so one tolerance fits every descriptor —
      but UNDEFINED in practice when the true value is ~0 on the probe shape. `radial_sd` on a
      perfect disk is exactly this case: measured 0.040 -> 0.002 across the sweep, an absolute
      movement of 0.038 that the relative metric reports as a drift of 4.3 purely because it is
      dividing by a near-zero mean.
    * ``abs_drift`` — the raw range. Meaningful for the bounded descriptors (solidity, circularity,
      radial_sd all live on comparable scales), uninformative for unbounded ones.

    ``gated`` is the subset at or above ``min_r``; below that radius digitization dominates and the
    numbers are reported for the record rather than gated on."""
    radii = list(radii if radii is not None else range(5, 61, 5))
    rows = {}
    for r in radii:
        for aspect, tag in ((1.0, "disk"), (2.0, "ellipse")):
            ring = synthetic_disk(r, n=n, aspect=aspect)
            cell = {"id": 1, "outline": ring.tolist()}
            row, reason = cell_descriptors(cell, **kw)
            if row is None:
                continue
            for k in SCALAR_COLS:
                rows.setdefault((tag, k), []).append((r, float(row[k])))
    out = {}
    for (tag, k), pairs in rows.items():
        rr = np.asarray([p[0] for p in pairs], dtype=float)
        v = np.asarray([p[1] for p in pairs], dtype=float)
        ok = np.isfinite(v)
        rr, v = rr[ok], v[ok]
        if v.size < 2:
            continue
        sel = rr >= float(min_r)
        vg = v[sel] if sel.sum() >= 2 else v
        denom = float(np.mean(np.abs(vg))) or 1.0
        out[f"{tag}:{k}"] = {
            "values": v, "radii": rr, "gated": vg,
            "drift": float(np.ptp(vg) / denom),
            "abs_drift": float(np.ptp(vg)),
        }
    return out


def repeatability_failures(rep, rel_tol=REPEATABILITY_REL_TOL, abs_tol=REPEATABILITY_ABS_TOL):
    """Descriptors failing BOTH drift tolerances — the build-gate verdict, in one place so the
    test and the panel's Details disclosure cannot apply different rules."""
    return {k: {"drift": round(v["drift"], 4), "abs_drift": round(v["abs_drift"], 4)}
            for k, v in rep.items()
            if v["drift"] > rel_tol and v["abs_drift"] > abs_tol}


def _perturb_ring(ring, px):
    """Dilate (px>0) or erode (px<0) this cell's polygon by |px| pixels, via its own local raster.

    Note skimage 0.26's `binary_dilation` has NO `iterations=` parameter, so the footprint carries
    the radius instead."""
    from skimage.morphology import dilation, erosion, disk as _disk
    from skimage.measure import find_contours
    mask, (x0, y0) = rasterize_cell(ring, pad=int(abs(px)) + 3)
    if mask is None:
        return None
    fp = _disk(int(abs(px)))
    m2 = dilation(mask, fp) if px > 0 else erosion(mask, fp)
    if m2.sum() < 8:
        return None
    conts = find_contours(m2.astype(float), 0.5)
    if not conts:
        return None
    c = max(conts, key=len)                      # same selection rule as segment_mosaic
    out = np.column_stack([c[:, 1] + x0, c[:, 0] + y0])
    return np.vstack([out, out[0]])


def perturbation_icc(rings, delta_px=1, **kw):
    """Per-descriptor ICC(1) under a +/-1 px mask perturbation. ``{name: icc}``.

    The reproducibility gate. Each cell contributes three "measurements" — as-drawn, dilated by
    delta, eroded by delta — and ICC is the fraction of total variance that is BETWEEN cells rather
    than between perturbations of the same cell. A descriptor that cannot survive a one-pixel
    boundary wobble is measuring segmentation noise, and any clustering built on it would be
    clustering the segmenter. Anything below 0.75 is DROPPED from the feature set, not merely
    flagged.

    Reports the five SCALAR_COLS only. The ~29 EFD columns are not evaluated and so can never be
    dropped, however irreproducible they are — see `shape_feature_matrix`'s SCOPE LIMIT note for why
    that is a deliberate present limitation rather than an oversight."""
    per_cell = []
    for ring in rings:
        # The UNPERTURBED ring goes through the SAME rasterize -> find_contours round trip as the
        # two perturbed variants (a zero-radius perturbation is an identity on the mask but not on
        # the path). Comparing an analytic ring against two rasterized ones would confound the
        # perturbation effect with a rasterization effect, and did: it under-reported ICC for the
        # curvature count by ~0.3 purely because the reference had no pixel staircase.
        variants = [_perturb_ring(ring, 0), _perturb_ring(ring, delta_px),
                    _perturb_ring(ring, -delta_px)]
        rows = []
        for v in variants:
            if v is None:
                continue
            row, _ = cell_descriptors({"id": 1, "outline": np.asarray(v).tolist()}, **kw)
            if row is not None:
                rows.append(row)
        if len(rows) >= 2:
            per_cell.append(rows)
    out = {}
    for k in SCALAR_COLS:
        groups = [[float(r[k]) for r in rows if np.isfinite(r[k])] for rows in per_cell]
        groups = [g for g in groups if len(g) >= 2]
        if len(groups) < 2:
            continue
        means = np.array([np.mean(g) for g in groups])
        grand = float(np.mean(means))
        n_avg = float(np.mean([len(g) for g in groups]))
        ms_between = float(n_avg * np.sum((means - grand) ** 2) / max(len(groups) - 1, 1))
        within = [np.sum((np.asarray(g) - np.mean(g)) ** 2) for g in groups]
        dfw = sum(len(g) for g in groups) - len(groups)
        ms_within = float(np.sum(within) / dfw) if dfw > 0 else 0.0
        denom = ms_between + (n_avg - 1.0) * ms_within
        out[k] = float((ms_between - ms_within) / denom) if denom > 0 else 0.0
    return out


def prototype_shape(rings, *, order=8, n_out=256, n_resample=256, smooth_sigma=DEFAULT_SMOOTH_SIGMA,
                    member_ids=None, feature_dist=None):
    """Per-class prototype geometry for the legend glyph.

    Returns ``{medoid_id, medoid_ring, efd_median_ring, efd_median_valid, spread_rings,
    median_area_px}``.

    PRIMARY GLYPH IS THE MEDOID — a REAL cell, the one nearest the class centre. A coefficient-wise
    median in EFD space is not the shape of any cell that exists and can reconstruct a
    self-intersecting curve; the medoid cannot lie, and it is what a reviewer asks to see. The
    EFD-median reconstruction is drawn behind it, dashed, and only when it is a simple closed curve
    (``efd_median_valid``).

    The per-coefficient statistic is a MEDIAN, not a mean, so one mis-segmented blob cannot bend the
    glyph. Spread is the 10th and 90th percentile shapes reconstructed IN COEFFICIENT SPACE, not a
    radial envelope — a radial band is multivalued for non-star-convex shapes, i.e. exactly the
    branched fibroblasts that matter most."""
    from raman.imaging.cell_edit import polygon_area
    coeffs, areas, kept = [], [], []
    for i, ring in enumerate(rings):
        pts = resample_arclength(ring, n_resample)
        if pts is None:
            continue
        pts = smooth_ring(pts, smooth_sigma)
        c = efd(pts, order)
        if c is None:
            continue
        coeffs.append(c)
        areas.append(polygon_area([(float(x), float(y)) for x, y in np.asarray(ring)[:-1]]))
        kept.append(i)
    if not coeffs:
        return None
    C = np.stack(coeffs)                                   # (n, order, 4)
    med_area = float(np.median(areas))

    if feature_dist is not None and len(feature_dist) == len(rings):
        medoid_local = int(np.argmin([feature_dist[i] for i in kept]))
    else:                                                  # fall back to EFD-space centrality
        flat = C.reshape(len(C), -1)
        medoid_local = int(np.argmin(np.linalg.norm(flat - np.median(flat, axis=0), axis=1)))
    medoid_idx = kept[medoid_local]

    def _ring_from(coef):
        r = efd_reconstruct(coef, n_out=n_out)
        a = polygon_area([(float(x), float(y)) for x, y in r])
        if a > 0 and med_area > 0:                         # match the class's median AREA
            r = r * float(np.sqrt(med_area / a))
        return r

    med_ring = _ring_from(np.median(C, axis=0))
    spread = {"p10": _ring_from(np.percentile(C, 10, axis=0)).tolist(),
              "p90": _ring_from(np.percentile(C, 90, axis=0)).tolist()}
    return {
        "medoid_id": (int(member_ids[medoid_idx]) if member_ids is not None else int(medoid_idx)),
        "medoid_ring": np.asarray(rings[medoid_idx]).tolist(),
        "efd_median_ring": med_ring.tolist(),
        "efd_median_valid": bool(is_simple_polygon(med_ring)),
        "spread_rings": spread,
        "median_area_px": med_area,
    }


def touches_border(cell, image_shape, margin=1.0):
    """True when the cell's outline reaches the image edge — a truncated half-cell.

    Excluded by default: a clipped cell's boundary is partly the IMAGE frame, not the cell, so its
    solidity, circularity and high harmonics are alien to every intact cell. Left in, they reliably
    form their own spurious "class".

    KNOWN GAP — this only catches the OUTER mosaic frame. `segment_mosaic` runs Cellpose in
    overlapping blocks, and a cell clipped at an INTERNAL block seam is truncated in exactly the same
    way while sitting nowhere near the mosaic edge, so it passes this check. Worse, clipping shifts a
    truncated fragment's centroid away from the cut, which can land it inside each neighbouring
    block's own core region and defeat the centroid-based dedup — turning one cell into two half-cells
    with wrong areas rather than one.

    This function still cannot see the seams — the block grid is not recorded per cell. But the gap
    is now closed from the other end: `segment_mosaic` detects seam-truncated cells itself, reassembles
    them from their fragments, and tags them `truncated`, and `shape_feature_matrix` drops those under
    the same `exclude_border` setting (reason ``seam_truncated``). So a seam-truncated cell no longer
    reaches the descriptors, even though this particular check would not have caught it."""
    raw = cell.get("outline") if hasattr(cell, "get") else None
    if raw is None or len(raw) == 0 or image_shape is None:
        return False
    p = np.asarray(raw, dtype=float)
    h, w = float(image_shape[0]), float(image_shape[1])
    return bool(p[:, 0].min() <= margin or p[:, 1].min() <= margin
                or p[:, 0].max() >= w - 1 - margin or p[:, 1].max() >= h - 1 - margin)
