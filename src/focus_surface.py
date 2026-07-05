"""focus_surface.py -- build a focus (Z) surface over the sample from a sparse
set of autofocus measurements, so every target gets a Z without per-point
autofocus. Pure logic (numpy/scipy), no instrument.
See docs/superpowers/specs/2026-07-04-witec-com-acquisition-driver-design.md.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.interpolate import RBFInterpolator
from scipy.spatial import Delaunay


def make_focus_grid(targets_xy, n_grid: int, margin_frac: float = 0.0) -> np.ndarray:
    """Regular ``n_grid`` x ``n_grid`` lattice spanning the bounding box of
    ``targets_xy`` (each side inset by ``margin_frac`` of its length). Returns an
    ``(n_grid**2, 2)`` array of (x, y) stage-µm positions to autofocus on."""
    pts = np.asarray(targets_xy, dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2:
        raise ValueError("targets_xy must be an (N, 2) array of (x, y)")
    if n_grid < 2:
        raise ValueError("n_grid must be >= 2")
    xmin, ymin = pts.min(axis=0)
    xmax, ymax = pts.max(axis=0)
    dx = (xmax - xmin) * margin_frac
    dy = (ymax - ymin) * margin_frac
    xs = np.linspace(xmin + dx, xmax - dx, n_grid)
    ys = np.linspace(ymin + dy, ymax - dy, n_grid)
    gx, gy = np.meshgrid(xs, ys)
    return np.column_stack([gx.ravel(), gy.ravel()])


@dataclass
class FocusSurface:
    """A fitted Z(x, y) focus surface plus its reliability metrics."""
    _rbf: RBFInterpolator
    _tri: "Delaunay | None"
    rms_residual_um: float
    n_used: int
    n_dropped: int

    def predict_one(self, x: float, y: float) -> float:
        """Predicted focus Z (µm) at a single (x, y)."""
        return float(self._rbf(np.array([[float(x), float(y)]]))[0])

    def contains(self, x: float, y: float) -> bool:
        """True if (x, y) is inside the convex hull of the fit points
        (interpolation, not extrapolation)."""
        if self._tri is None:
            return False
        return bool(self._tri.find_simplex(np.array([[float(x), float(y)]]))[0] >= 0)

    def predict_many(self, xy) -> np.ndarray:
        """Predicted focus Z (µm) at many (x, y) at once — vectorised
        (RBFInterpolator evaluates a whole (N,2) batch in one call)."""
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        return np.asarray(self._rbf(xy), dtype=float).reshape(-1)

    def contains_many(self, xy) -> np.ndarray:
        """Boolean mask over (N,2) points: inside the fit's convex hull —
        vectorised (Delaunay.find_simplex handles a whole batch)."""
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        if self._tri is None:
            return np.zeros(xy.shape[0], dtype=bool)
        return self._tri.find_simplex(xy) >= 0


def _loocv_rms(xy, z, smoothing) -> float:
    """Leave-one-out cross-validation RMS -- an honest reliability metric. The
    training residual under-estimates true error because a low-smoothing spline
    near-interpolates its own (possibly noisy) samples; LOOCV predicts each point
    from the others, so noisy/inconsistent autofocus shows up as a large RMS."""
    n = len(z)
    if n < 4:
        return 0.0
    idx = np.arange(n)
    err = np.empty(n)
    for i in range(n):
        m = idx != i
        f = RBFInterpolator(xy[m], z[m], kernel="thin_plate_spline", smoothing=smoothing)
        err[i] = z[i] - f(xy[i:i + 1])[0]
    return float(np.sqrt(np.mean(err ** 2)))


def fit_focus_surface(samples_xyz, *, smoothing: float = 1.0,
                      outlier_k: float = 3.0, min_points: int = 6) -> FocusSurface:
    """Robustly fit a smooth Z(x, y) surface to autofocus samples.

    ``samples_xyz`` is (K, 3) of (x, y, z). Fit a thin-plate-spline RBF, reject
    samples whose residual exceeds ``outlier_k`` robust std (1.4826 * MAD), then
    refit on the survivors. ``rms_residual_um`` is a leave-one-out CV RMS (the
    reliability metric). Raises ValueError with fewer than ``min_points`` samples."""
    s = np.asarray(samples_xyz, dtype=float)
    if s.ndim != 2 or s.shape[1] != 3:
        raise ValueError("samples_xyz must be an (K, 3) array of (x, y, z)")
    if len(s) < min_points:
        raise ValueError(f"need >= {min_points} samples, got {len(s)}")

    xy, z = s[:, :2], s[:, 2]
    rbf = RBFInterpolator(xy, z, kernel="thin_plate_spline", smoothing=smoothing)
    resid = z - rbf(xy)
    mad = np.median(np.abs(resid - np.median(resid)))
    if mad > 0:
        keep = np.abs(resid - np.median(resid)) <= outlier_k * 1.4826 * mad
    else:
        keep = np.ones(len(s), dtype=bool)
    n_dropped = int((~keep).sum())
    if keep.sum() < min_points:            # too aggressive -> keep everything
        keep = np.ones(len(s), dtype=bool)
        n_dropped = 0

    xy2, z2 = xy[keep], z[keep]
    rbf2 = RBFInterpolator(xy2, z2, kernel="thin_plate_spline", smoothing=smoothing)
    rms = _loocv_rms(xy2, z2, smoothing)
    try:
        tri = Delaunay(xy2)
    except Exception:
        tri = None
    return FocusSurface(_rbf=rbf2, _tri=tri, rms_residual_um=rms,
                        n_used=int(keep.sum()), n_dropped=n_dropped)
