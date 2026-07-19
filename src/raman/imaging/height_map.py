"""height_map.py — a BF-PIXEL-FRAME focus (Z) surface for cross-session re-acquisition.

A focus surface ``z(x, y)`` fit to a sparse set of ``(pixel, z)`` autofocus/landmark samples, living
in the **bright-field pixel frame** rather than the WITec stage frame. This is the key difference from
the stage-frame :class:`~raman.imaging.focus_surface.FocusSurface` it supersedes (P1-6): because the
surface is parameterised in BF pixels — which are frozen with the cell masks — a later visit can re-map
it through THIS visit's pixel→stage transform (Task 2.5b) instead of evaluating stale day-0 stage
coordinates that a re-mount has invalidated.

**Model (self-tuning, 2026-07-19).** An offset+tilt PLANE ``z = a·x + b·y + c`` is the base model, but
a real coverslip is not perfectly planar — over a well it carries a low-order **saddle/twist**
curvature on top of the dominant tilt (measured at ±2.9 µm on this rig, 2026-07-04). A pure plane
FLATTENS that curvature, which both misdraws the focal bands (straight where they should follow the
contour) and, worse, mis-plans focus for a fresh export by up to a full band width near the field
edges. So the fit UPGRADES to a degree-2 curvature surface — but only when (a) there are comfortably
more landmarks than the 6 quadratic parameters and (b) leave-one-out cross-validation says the
curvature genuinely GENERALISES (its LOOCV RMS is meaningfully lower than the plane's). A genuinely
planar well, or a sparse re-visit with only 4–6 landmarks, therefore stays a plane; a curved well
recovers its curvature. The model is chosen by the data, with no manual smoothing knob and without
discarding any landmark (unlike an RBF/TPS under MAD outlier rejection).

``needs_refocus`` refuses to trust the surface OUTSIDE the fit's convex hull (extrapolation), and
``rms_residual_um`` is the selected model's leave-one-out CV metric a caller can threshold. Pure
numpy/scipy — no instrument, no Qt.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import Delaunay

# Adopt the degree-2 curvature only with comfortably more landmarks than its 6 parameters (so a fold's
# fit stays over-determined and the LOOCV is meaningful), and only when the curvature's cross-validated
# error is at least this factor below the plane's — a margin that keeps marginal, noise-level "curvature"
# from being adopted on a well that is really planar.
_QUAD_MIN_POINTS = 10
_QUAD_IMPROVE = 0.95


def _design_matrix(px: np.ndarray, degree: int) -> np.ndarray:
    """Polynomial design matrix in the pixel frame. degree 1 = offset+tilt plane ``[x, y, 1]``;
    degree 2 = + curvature (saddle/twist) ``[x, y, x², xy, y², 1]``. The constant column is placed so
    that a degree-1 ``coef`` is exactly the old plane ``[a, b, c]`` (z = a·x + b·y + c), keeping every
    pre-existing HeightMap and stored snapshot valid."""
    px = np.asarray(px, dtype=float).reshape(-1, 2)
    x, y = px[:, 0], px[:, 1]
    if degree <= 1:
        return np.column_stack([x, y, np.ones(len(px))])
    return np.column_stack([x, y, x * x, x * y, y * y, np.ones(len(px))])


def _n_params(degree: int) -> int:
    return 3 if degree <= 1 else 6


def _loocv_rms(px: np.ndarray, z: np.ndarray, degree: int) -> float:
    """Leave-one-out CV RMS of a degree-``degree`` polynomial surface — the honest reliability metric
    AND the model-selection criterion. Each sample is predicted from the OTHERS, so inconsistent
    autofocus (or curvature the model cannot represent) shows up as a large RMS; the in-sample residual
    would under-report because the fit near-interpolates its own samples. Returns ``inf`` when there are
    too few points to leave one out and still over-determine the fit at this degree."""
    n = len(z)
    if n < _n_params(degree) + 1:
        return float("inf")
    idx = np.arange(n)
    err = np.empty(n)
    for i in range(n):
        m = idx != i
        A = _design_matrix(px[m], degree)
        coef, *_ = np.linalg.lstsq(A, z[m], rcond=None)
        err[i] = z[i] - float((_design_matrix(px[i:i + 1], degree) @ coef)[0])
    return float(np.sqrt(np.mean(err ** 2)))


@dataclass
class HeightMap:
    """A fitted BF-pixel-frame Z(x, y) focus surface plus its reliability metrics. ``degree`` records
    which model the cross-validated fit selected: 1 = offset+tilt plane, 2 = + curvature."""
    coef: np.ndarray            # (3,) plane [a,b,c]  OR  (6,) quadratic [a,b,d,e,f,c]
    _hull: "Delaunay | None"
    rms_residual_um: float      # leave-one-out CV RMS of the SELECTED model
    n_used: int
    degree: int = 1             # 1 = offset+tilt plane, 2 = + curvature (saddle/twist)

    @classmethod
    def fit_pixel_frame(cls, px, z) -> "HeightMap":
        """Fit the self-tuning focus surface (see the module docstring): an offset+tilt plane, upgraded
        to a degree-2 curvature surface only when there are ≥``_QUAD_MIN_POINTS`` landmarks AND the
        curvature cross-validates meaningfully better than the plane. Needs ≥4 points (3 for the plane
        + 1 to over-determine it, and ≥3 non-collinear for a convex hull)."""
        px = np.asarray(px, dtype=float).reshape(-1, 2)
        z = np.asarray(z, dtype=float).reshape(-1)
        # Drop any non-finite (pixel, z) sample first: a single NaN/inf landmark Z would otherwise make
        # lstsq return an all-NaN coef, and predict_pixel would then hand a NaN focus Z to every in-hull
        # cell (the hull is built from finite pixels, so needs_refocus would not flag it).
        finite = np.isfinite(px).all(axis=1) & np.isfinite(z)
        px, z = px[finite], z[finite]
        if len(px) < 4:
            raise ValueError(f"need >= 4 finite pixel samples to fit a focus surface, got {len(px)}")
        loocv1 = _loocv_rms(px, z, 1)
        degree, rms = 1, loocv1
        if len(px) >= _QUAD_MIN_POINTS:
            loocv2 = _loocv_rms(px, z, 2)
            # LOOCV already penalises overfitting; the extra margin keeps noise-level gains from
            # promoting a planar well to a spurious curvature.
            if np.isfinite(loocv2) and loocv2 <= loocv1 * _QUAD_IMPROVE:
                degree, rms = 2, loocv2
        A = _design_matrix(px, degree)
        coef, *_ = np.linalg.lstsq(A, z, rcond=None)
        try:
            hull = Delaunay(px)
        except Exception:
            hull = None
        return cls(coef=np.asarray(coef, dtype=float), _hull=hull,
                   rms_residual_um=float(rms), n_used=int(len(px)), degree=int(degree))

    def predict_pixel(self, xy):
        """Predicted focus Z (µm) at pixel ``xy`` — a scalar for one point, a ``(N,)`` array for many.
        Evaluates whichever model (plane or curvature) the fit selected."""
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        z = _design_matrix(xy, self.degree) @ self.coef
        return float(z[0]) if z.size == 1 else z

    def needs_refocus(self, xy):
        """``True`` where ``xy`` is OUTSIDE the fit's convex hull — there the surface is extrapolating,
        so acquire a fresh autofocus instead of trusting it. Scalar ``bool`` for one point, a boolean
        mask for many. No hull (degenerate/collinear fit) → conservatively ``True``."""
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        if self._hull is None:
            out = np.ones(xy.shape[0], dtype=bool)
        else:
            out = self._hull.find_simplex(xy) < 0        # <0 == outside the hull
        return bool(out[0]) if xy.shape[0] == 1 else out


@dataclass
class _StageMappedSurface:
    """A pixel-frame :class:`HeightMap` presented in STAGE µm coordinates via a per-visit pixel→stage
    transform. Exposes the duck-typed focus-surface interface (``predict_one``/``contains`` +
    vectorised ``predict_many``/``contains_many``) that :mod:`raman.imaging.focal_bands` consumes, so a
    pixel-frame surface drops straight into the existing band-assignment path."""
    _hm: HeightMap
    _pixel_to_stage: object        # registration.Similarity mapping pixel → stage

    def _to_pixel(self, xy):
        from raman.imaging.registration import apply_inverse_similarity
        return apply_inverse_similarity(self._pixel_to_stage,
                                        np.asarray(xy, dtype=float).reshape(-1, 2))

    def predict_one(self, x: float, y: float) -> float:
        return float(np.asarray(self._hm.predict_pixel(self._to_pixel([[x, y]]))).reshape(-1)[0])

    def contains(self, x: float, y: float) -> bool:
        return not bool(np.asarray(self._hm.needs_refocus(self._to_pixel([[x, y]]))).reshape(-1)[0])

    def predict_many(self, xy) -> np.ndarray:
        return np.asarray(self._hm.predict_pixel(self._to_pixel(xy)), dtype=float).reshape(-1)

    def contains_many(self, xy) -> np.ndarray:
        return ~np.asarray(self._hm.needs_refocus(self._to_pixel(xy)), dtype=bool).reshape(-1)


def stage_surface(height_map: HeightMap, pixel_to_stage) -> _StageMappedSurface:
    """Wrap a pixel-frame :class:`HeightMap` so it evaluates in STAGE µm through ``pixel_to_stage``
    (a :class:`registration.Similarity`). THIS is the P1-6b re-focus mechanism: a re-visit maps each
    day-N stage position back to its FROZEN BF pixel (via this visit's transform inverse) and reads the
    stored pixel-frame surface there — so a re-mounted slide gets correct Z, instead of the stale bug of
    evaluating a day-0 stage-frame surface at day-N stage coordinates."""
    return _StageMappedSurface(height_map, pixel_to_stage)
