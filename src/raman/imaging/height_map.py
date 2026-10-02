"""height_map.py — a BF-PIXEL-FRAME focus (Z) surface for cross-session re-acquisition.

A focus surface ``z(x, y)`` fit to a sparse set of ``(pixel, z)`` landmark samples, living in the
**bright-field pixel frame** rather than the WITec stage frame. This is the key difference from the
stage-frame :class:`~raman.imaging.focus_surface.FocusSurface` (P1-6): because the surface is
parameterised in BF pixels — frozen with the cell masks — a later visit can re-map it through THIS
visit's pixel→stage transform (Task 2.5b) instead of evaluating stale day-0 stage coordinates that a
re-mount has invalidated.

**Model (2026-07-19): the ORIGINAL thin-plate-spline RBF, in the pixel frame.** The coverslip is NOT
optically planar — over a well the focus spans a large tilt (~0-80 µm across this well's landmarks) PLUS
real focal-plane topography on top of it (a ±2.9 µm residual-after-tilt saddle/twist, 2026-07-04) that the
operator's eye tracks as *wavy* focal bands. An interpolating
thin-plate-spline (the model used before the 2026-07-16 plane rewrite, and before that a stage-frame RBF)
follows that topography; a plane — or even a single quadratic bend — flattens it, straightening the bands
and mis-planning focus. So with enough landmarks the surface is the **same thin-plate-spline RBF the
original used** (``scipy.interpolate.RBFInterpolator``, ``kernel='thin_plate_spline'``, ``smoothing=1.0``,
ALL landmarks — no outlier rejection), only fit in the pixel frame so the re-mount re-mapping still works.
A sparse re-visit (fewer than ``_TPS_MIN_POINTS`` landmarks) cannot support an interpolating spline without
wild swings, so it falls back to an offset+tilt plane. ``needs_refocus`` refuses to trust the surface
OUTSIDE the fit's convex hull — important here because an RBF extrapolates steeply — and
``rms_residual_um`` is a leave-one-out CV metric a caller can threshold. Pure numpy/scipy — no instrument.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.interpolate import RBFInterpolator
from scipy.spatial import Delaunay

# Interpolating spline only with comfortably more than a plane's 3 dof; a sparser set (a 4-6-landmark
# re-visit) gets the robust plane instead. smoothing=1.0 matches the original band-path RBF.
_TPS_MIN_POINTS = 10
_TPS_SMOOTHING = 1.0


def _plane_design(px: np.ndarray) -> np.ndarray:
    px = np.asarray(px, dtype=float).reshape(-1, 2)
    return np.column_stack([px[:, 0], px[:, 1], np.ones(len(px))])   # [x, y, 1] -> coef [a, b, c]


def _plane_loo_residuals(px: np.ndarray, z: np.ndarray) -> np.ndarray:
    """Per-landmark leave-one-out SIGNED residual (z_i − plane_without_i(x_i)) — an empty array with
    fewer than 4 points. The RMS is derived from these; the per-landmark values pinpoint a bad landmark."""
    n = len(z)
    if n < 4:
        return np.empty(0)
    idx = np.arange(n)
    err = np.empty(n)
    for i in range(n):
        m = idx != i
        coef, *_ = np.linalg.lstsq(_plane_design(px[m]), z[m], rcond=None)
        err[i] = z[i] - float((_plane_design(px[i:i + 1]) @ coef)[0])
    return err


def _tps_loo_residuals(px: np.ndarray, z: np.ndarray, smoothing: float) -> np.ndarray:
    """Per-landmark leave-one-out SIGNED residual of the thin-plate-spline — each landmark predicted from
    the OTHERS. Because the spline INTERPOLATES with no outlier rejection, the in-sample residual is ~0 and
    tells the operator nothing; this leave-one-out value is the honest per-landmark reliability signal, and
    its worst entry flags a likely mistyped Z. Empty array with fewer than 4 points."""
    n = len(z)
    if n < 4:
        return np.empty(0)
    idx = np.arange(n)
    err = np.empty(n)
    for i in range(n):
        m = idx != i
        f = RBFInterpolator(px[m], z[m], kernel="thin_plate_spline", smoothing=smoothing)
        err[i] = z[i] - float(f(px[i:i + 1])[0])
    return err


def _rms(residuals: np.ndarray) -> float:
    return float(np.sqrt(np.mean(residuals ** 2))) if residuals.size else float("inf")


@dataclass
class HeightMap:
    """A fitted BF-pixel-frame Z(x, y) focus surface plus its reliability metrics. ``kind`` records which
    model the fit selected: ``"tps"`` = thin-plate-spline RBF (curved, follows topography),
    ``"plane"`` = offset+tilt plane (the sparse-landmark fallback)."""
    _hull: "Delaunay | None"
    rms_residual_um: float          # leave-one-out CV RMS of the SELECTED model
    n_used: int
    kind: str = "plane"             # "tps" | "plane" | "flat"
    # (3,) plane [a, b, c]. For a TPS it is the plane through ALL its points, used OUTSIDE the hull
    # (2026-10-02): a spline extrapolates steeply, a plane does not. "flat" is [0, 0, mean z].
    coef: "np.ndarray | None" = None
    _rbf: "RBFInterpolator | None" = None   # the thin-plate-spline; None for a plane
    # Per-landmark leave-one-out SIGNED residual (µm), aligned to the FINITE fit points in input order.
    # Its worst entry flags a likely mistyped landmark Z; empty when there were too few points.
    loo_residuals_um: np.ndarray = None    # (n_used,) or empty
    kept_mask: np.ndarray = None           # bool over the INPUT points: which survived the finite filter

    @classmethod
    def fit_pixel_frame(cls, px, z) -> "HeightMap":
        """Fit the focus surface: a thin-plate-spline RBF (the original method) once there are
        ≥``_TPS_MIN_POINTS`` landmarks, else an offset+tilt plane. With 3 points the plane is exact (no
        leave-one-out check is possible), and with 1–2 the focus is FLAT at their mean (2026-10-02, Herb:
        "my samples these days are much flatter and will require less measures" — Z must not be the
        limiting factor)."""
        px = np.asarray(px, dtype=float).reshape(-1, 2)
        z = np.asarray(z, dtype=float).reshape(-1)
        # Drop any non-finite (pixel, z) sample: a single NaN/inf landmark Z would otherwise poison the
        # whole fit and hand a NaN focus Z to every in-hull cell (the hull is built from finite pixels).
        finite = np.isfinite(px).all(axis=1) & np.isfinite(z)
        px, z = px[finite], z[finite]
        if len(px) < 1:
            raise ValueError("need at least 1 landmark with a focus Z to fit a focus surface")
        if len(px) < 3:
            return cls(_hull=None, rms_residual_um=float("inf"), n_used=int(len(px)), kind="flat",
                       coef=np.array([0.0, 0.0, float(np.mean(z))]), _rbf=None,
                       loo_residuals_um=np.empty(0), kept_mask=finite)
        try:
            hull = Delaunay(px)
        except Exception:
            hull = None
        coef, *_ = np.linalg.lstsq(_plane_design(px), z, rcond=None)
        if len(px) >= _TPS_MIN_POINTS:
            try:
                rbf = RBFInterpolator(px, z, kernel="thin_plate_spline", smoothing=_TPS_SMOOTHING)
                _res = _tps_loo_residuals(px, z, _TPS_SMOOTHING)
                return cls(_hull=hull, rms_residual_um=_rms(_res), n_used=int(len(px)),
                           kind="tps", coef=np.asarray(coef, dtype=float), _rbf=rbf,
                           loo_residuals_um=_res, kept_mask=finite)
            except Exception:
                pass                     # singular/degenerate spline -> fall back to the plane
        _res = _plane_loo_residuals(px, z)
        return cls(_hull=hull, rms_residual_um=_rms(_res), n_used=int(len(px)), kind="plane",
                   coef=np.asarray(coef, dtype=float), _rbf=None, loo_residuals_um=_res, kept_mask=finite)

    def predict_pixel(self, xy):
        """Predicted focus Z (µm) at pixel ``xy`` — a scalar for one point, a ``(N,)`` array for many.
        Evaluates whichever model (spline or plane) the fit selected."""
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        if self._rbf is not None:
            z = np.asarray(self._rbf(xy), dtype=float).reshape(-1)
            if self.coef is not None and self._hull is not None:
                # Outside the landmarks the spline would extrapolate steeply; the plane through all of
                # them takes over there (2026-10-02, extrapolated targets are now acquired, not dropped).
                out = self._hull.find_simplex(xy) < 0
                if out.any():
                    z = z.copy()
                    z[out] = _plane_design(xy[out]) @ self.coef
        else:
            z = _plane_design(xy) @ self.coef
        return float(z[0]) if z.size == 1 else z

    def needs_refocus(self, xy):
        """``True`` where ``xy`` is OUTSIDE the fit's convex hull — there the surface is extrapolating
        (an RBF steeply so), so acquire a fresh autofocus instead of trusting it. Scalar ``bool`` for one
        point, a boolean mask for many. No hull (degenerate/collinear fit) → conservatively ``True``."""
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
