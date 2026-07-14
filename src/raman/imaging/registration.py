"""
registration.py — pure-numpy 2D similarity registration (scale + rotation +
translation, with optional mirror flip) and image warping helpers.

Why this form?
  The Mouse Ovary sibling project confirmed empirically that automated
  cross-modality registration (intensity correlation, edge matching, mutual
  information) does NOT work on this kind of small-FOV cellular data. A
  closed-form complex-LSQ similarity fit to a handful of human-picked
  landmarks gives ~1 Raman-pixel residual reliably and is interpretable.

Conventions:
  * All point arrays are shape (N, 2) and ordered as (x, y) = (col, row).
  * Image arrays are 2D (row, col), the matplotlib convention.
  * `apply_similarity` maps SOURCE points -> TARGET points.
  * `warp_image_into_target_frame` resamples a SOURCE image onto the TARGET
    grid by inverting the mapping (for each target pixel, look up source
    coordinate). Anti-aliasing relies on the linear interpolation in
    scipy.ndimage.map_coordinates; for big downsamples, smooth the source
    first.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Optional

import numpy as np
from scipy.ndimage import map_coordinates


@dataclass
class Similarity:
    """2D similarity transform with optional mirror flip on the SOURCE side.

    The forward mapping is:  target = a * mirror(source) + b   (complex form)
    where `a` is a complex number whose modulus is the uniform scale and whose
    argument is the rotation in radians.

    `flip_axis` (None/'x'/'y') is applied to source points BEFORE the complex
    fit, because a similarity (scale+rotation+translation) cannot express a
    mirror flip on its own. Set this when the two instruments have opposite
    handedness (e.g., slide coverslip-up vs coverslip-down) — diagnose by the
    fit producing implausibly large residuals.
    """
    a: complex
    b: complex
    flip_axis: Optional[str] = None      # None, 'x' (flip column), or 'y' (flip row)
    source_size: Optional[tuple] = None  # (H, W) = ndarray.shape of the source image, needed for flips

    @property
    def scale(self) -> float:
        return float(abs(self.a))

    @property
    def rotation_deg(self) -> float:
        return float(np.degrees(np.angle(self.a)))

    def to_dict(self) -> dict:
        return {
            "a_real": float(self.a.real), "a_imag": float(self.a.imag),
            "b_real": float(self.b.real), "b_imag": float(self.b.imag),
            "scale": self.scale, "rotation_deg": self.rotation_deg,
            "flip_axis": self.flip_axis, "source_size": list(self.source_size) if self.source_size else None,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Similarity":
        ss = d.get("source_size")
        return cls(
            a=complex(d["a_real"], d["a_imag"]),
            b=complex(d["b_real"], d["b_imag"]),
            flip_axis=d.get("flip_axis"),
            source_size=tuple(ss) if ss else None,
        )


def _apply_flip(pts: np.ndarray, flip_axis: Optional[str], source_size: Optional[tuple]) -> np.ndarray:
    if flip_axis is None:
        return pts
    if source_size is None:
        raise ValueError("source_size required when flip_axis is set")
    # source_size follows numpy ndarray.shape convention: (rows, cols) = (H, W)
    # X-axis = columns (width), Y-axis = rows (height).
    H, W = source_size
    out = pts.copy().astype(float)
    if flip_axis == "x":
        out[:, 0] = (W - 1) - out[:, 0]   # flip column index (x)
    elif flip_axis == "y":
        out[:, 1] = (H - 1) - out[:, 1]   # flip row index (y)
    else:
        raise ValueError(f"flip_axis must be None / 'x' / 'y', got {flip_axis!r}")
    return out


def fit_similarity(src_pts: np.ndarray, dst_pts: np.ndarray,
                   *, flip_axis: Optional[str] = None,
                   source_size: Optional[tuple] = None) -> Similarity:
    """Closed-form 2D similarity by complex least squares: solve w = a*z + b
    for complex a, b given source points z and target points w. With >=2 point
    pairs (4 real equations) the 4 unknowns (a.real, a.imag, b.real, b.imag)
    are over-determined for N>=3 — np.linalg.lstsq returns the LS solution."""
    src = np.asarray(src_pts, float)
    dst = np.asarray(dst_pts, float)
    if src.shape != dst.shape or src.shape[1] != 2 or src.shape[0] < 2:
        raise ValueError(f"need matching (N,2) arrays with N>=2; got {src.shape} and {dst.shape}")
    src_f = _apply_flip(src, flip_axis, source_size)
    z = src_f[:, 0] + 1j * src_f[:, 1]
    w = dst[:, 0] + 1j * dst[:, 1]
    A = np.column_stack([z, np.ones_like(z)])
    (a, b), *_ = np.linalg.lstsq(A, w, rcond=None)
    return Similarity(a=a, b=b, flip_axis=flip_axis, source_size=source_size)


def apply_similarity(t: Similarity, pts: np.ndarray) -> np.ndarray:
    """Map (N,2) source points -> (N,2) target points."""
    pts = np.asarray(pts, float)
    src_f = _apply_flip(pts, t.flip_axis, t.source_size)
    z = src_f[:, 0] + 1j * src_f[:, 1]
    w = t.a * z + t.b
    return np.column_stack([w.real, w.imag])


def apply_inverse_similarity(t: Similarity, pts: np.ndarray) -> np.ndarray:
    """Map (N,2) TARGET points -> (N,2) SOURCE points — the exact inverse of
    :func:`apply_similarity`.

    Forward is ``target = a·mirror(source) + b`` (the mirror = :func:`_apply_flip` is applied on the
    SOURCE side, BEFORE the complex map). So the inverse is ``mirror(source) = (target − b)/a``
    followed by un-mirroring; because a mirror is its own inverse, un-mirror is the SAME
    ``_apply_flip``. Reusing it keeps a single flip convention shared with the forward path
    (``source_size`` = ``(H, W)``), so the round-trip is exact by construction.

    Replaces the ``_um_to_xy`` stage-µm→pixel inverse that was reimplemented identically at two
    napari_explorer.py closure sites (roadmap P1)."""
    pts = np.asarray(pts, float)
    w = pts[:, 0] + 1j * pts[:, 1]
    z = (w - t.b) / t.a
    src_f = np.column_stack([z.real, z.imag])
    return _apply_flip(src_f, t.flip_axis, t.source_size)


def residuals(t: Similarity, src_pts: np.ndarray, dst_pts: np.ndarray) -> np.ndarray:
    """Per-landmark distance between (transform(src)) and dst, in target pixels."""
    mapped = apply_similarity(t, src_pts)
    return np.linalg.norm(mapped - np.asarray(dst_pts, float), axis=1)


def warp_image_into_target_frame(src_img: np.ndarray, t: Similarity,
                                 target_shape: tuple,
                                 *, order: int = 1, mode: str = "constant",
                                 cval: float = 0.0) -> np.ndarray:
    """Resample SOURCE image onto the TARGET (H, W) pixel grid.

    For every target pixel (xt, yt) we need the source coordinate (xs, ys).
    The forward transform is xt = T(xs); we invert it numerically by inverting
    the complex coefficients (similarity is closed under inversion).
    """
    # Invert: if w = a*z + b then z = (w - b)/a. Mirror is its own inverse,
    # applied AFTER the un-rotation (since we flipped BEFORE the rotation).
    Ht, Wt = int(target_shape[0]), int(target_shape[1])
    yt, xt = np.mgrid[0:Ht, 0:Wt].astype(np.float64)
    w = xt + 1j * yt
    z = (w - t.b) / t.a
    xs = z.real
    ys = z.imag
    if t.flip_axis is not None:
        # Un-mirror through the SAME _apply_flip the forward path uses, so the
        # (H, W)=source_size convention has ONE definition and cannot re-diverge
        # (finding D3 — this function previously re-derived the flip inline with the
        # opposite unpack order). A mirror is its own inverse; xs/ys are 2-D target
        # grids, so flatten to (N, 2), flip, and reshape back. _apply_flip raises if
        # source_size is missing.
        _flipped = _apply_flip(np.column_stack([xs.ravel(), ys.ravel()]),
                               t.flip_axis, t.source_size)
        xs = _flipped[:, 0].reshape(xs.shape)
        ys = _flipped[:, 1].reshape(ys.shape)
    # map_coordinates wants (row, col) ordering.
    warped = map_coordinates(src_img.astype(np.float64), [ys, xs],
                             order=order, mode=mode, cval=float(cval))
    return warped.reshape(Ht, Wt)


def make_alpha_overlay(rgb_base: np.ndarray, color_layer: np.ndarray,
                       color: tuple = (1.0, 0.0, 1.0),
                       *, alpha_scale: float = 0.7,
                       layer_lo_pct: float = 5.0,
                       layer_hi_pct: float = 99.0) -> np.ndarray:
    """Composite a single-channel `color_layer` (e.g., a warped Raman band image)
    as a tinted, percentile-clipped alpha-blend on top of an RGB base image.

    `rgb_base` must be float in [0,1] and shape (H, W, 3); `color_layer`
    must be (H, W) and may contain NaN where the warp had no data. Returns
    (H, W, 3) float in [0,1].
    """
    out = rgb_base.copy()
    layer = color_layer.astype(np.float64)
    valid = np.isfinite(layer)
    if not valid.any():
        return out
    lo = np.nanpercentile(layer, layer_lo_pct)
    hi = np.nanpercentile(layer, layer_hi_pct)
    if hi <= lo:
        return out
    norm = np.clip((layer - lo) / (hi - lo), 0.0, 1.0)
    norm = np.where(valid, norm, 0.0)
    a = (norm * alpha_scale)[..., None]
    tint = np.asarray(color, float)[None, None, :]
    out = (1 - a) * out + a * tint
    return np.clip(out, 0.0, 1.0)
