"""height_map.py — a BF-PIXEL-FRAME focus (Z) surface for cross-session re-acquisition.

An offset+tilt plane ``z = a·x + b·y + c`` fit to a sparse set of ``(pixel, z)`` autofocus samples,
living in the **bright-field pixel frame** rather than the WITec stage frame. This is the key
difference from the stage-frame :class:`~raman.imaging.focus_surface.FocusSurface` it supersedes
(P1-6): because the surface is parameterised in BF pixels — which are frozen with the cell masks —
a later visit can re-map it through THIS visit's pixel→stage transform (Task 2.5b) instead of
evaluating stale day-0 stage coordinates that a re-mount has invalidated.

The coverslip is optically near-planar over a well, so a plane (3 parameters) is both robust with few
landmarks and honest: ``needs_refocus`` refuses to trust the plane OUTSIDE the fit's convex hull
(extrapolation), and ``rms_residual_um`` is a leave-one-out CV metric a caller can threshold. Pure
numpy/scipy — no instrument, no Qt.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import Delaunay


def _loocv_plane_rms(px: np.ndarray, z: np.ndarray) -> float:
    """Leave-one-out CV RMS of the offset+tilt plane — the honest reliability metric. Each sample is
    predicted from the OTHERS, so inconsistent autofocus shows up as a large RMS (the in-sample
    residual would under-report because a plane with few points near-interpolates its own samples)."""
    n = len(z)
    if n < 4:
        return 0.0
    idx = np.arange(n)
    err = np.empty(n)
    for i in range(n):
        m = idx != i
        A = np.column_stack([px[m], np.ones(int(m.sum()))])
        coef, *_ = np.linalg.lstsq(A, z[m], rcond=None)
        err[i] = z[i] - (coef[0] * px[i, 0] + coef[1] * px[i, 1] + coef[2])
    return float(np.sqrt(np.mean(err ** 2)))


@dataclass
class HeightMap:
    """A fitted BF-pixel-frame Z(x, y) offset+tilt plane plus its reliability metrics."""
    coef: np.ndarray            # (3,) [a, b, c] for z = a·x + b·y + c (pixel frame)
    _hull: "Delaunay | None"
    rms_residual_um: float      # leave-one-out CV RMS
    n_used: int

    @classmethod
    def fit_pixel_frame(cls, px, z) -> "HeightMap":
        """Fit ``z = a·x + b·y + c`` (least squares) to ``(pixel, z)`` samples. Needs ≥4 points (3 for
        the plane + 1 to over-determine it, and ≥3 non-collinear for a convex hull)."""
        px = np.asarray(px, dtype=float).reshape(-1, 2)
        z = np.asarray(z, dtype=float).reshape(-1)
        if len(px) < 4:
            raise ValueError(f"need >= 4 pixel samples to fit an offset+tilt plane, got {len(px)}")
        A = np.column_stack([px, np.ones(len(px))])      # [x, y, 1]
        coef, *_ = np.linalg.lstsq(A, z, rcond=None)
        try:
            hull = Delaunay(px)
        except Exception:
            hull = None
        return cls(coef=np.asarray(coef, dtype=float), _hull=hull,
                   rms_residual_um=_loocv_plane_rms(px, z), n_used=int(len(px)))

    def predict_pixel(self, xy):
        """Predicted focus Z (µm) at pixel ``xy`` — a scalar for one point, a ``(N,)`` array for many."""
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        a, b, c = self.coef
        z = a * xy[:, 0] + b * xy[:, 1] + c
        return float(z[0]) if z.size == 1 else z

    def needs_refocus(self, xy):
        """``True`` where ``xy`` is OUTSIDE the fit's convex hull — there the plane is extrapolating, so
        acquire a fresh autofocus instead of trusting the surface. Scalar ``bool`` for one point, a
        boolean mask for many. No hull (degenerate/collinear fit) → conservatively ``True``."""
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
