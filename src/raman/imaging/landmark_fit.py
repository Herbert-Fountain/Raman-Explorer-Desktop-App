"""
landmark_fit.py — pixel→stage µm calibration via similarity transform.

Thin wrapper around src/registration.py's similarity-fit machinery, specialized
for the targeted-Raman workflow:

  * Source coords = BF mosaic pixels (clicked grid corners)
  * Target coords = WITec stage µm (read from instrument display)

Adds a residual report so a bad calibration aborts the pipeline before any
acquisition burns instrument time.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.imaging.registration import Similarity, fit_similarity, residuals


@dataclass
class StageCalibration:
    """Result of pixel→stage µm landmark fit.

    Attributes
    ----------
    transform : Similarity from src/registration.py — maps pixel (x, y) → stage µm (x, y)
    residuals_um : (N,) float — per-landmark fit error in µm
    rms_residual_um : root-mean-square residual across all landmarks
    n_landmarks : count of landmark pairs used in the fit
    flip_axis : None | 'x' | 'y' — which axis (if any) had to be flipped on
        the pixel side to make a similarity-transform fit work. None means the
        pixel-Y and stage-Y axes already pointed the same direction.
    """
    transform: Similarity
    residuals_um: np.ndarray
    rms_residual_um: float
    n_landmarks: int
    flip_axis: str | None = None


def fit_pixel_to_stage(
    pixel_pts: np.ndarray,
    stage_pts_um: np.ndarray,
    *,
    min_landmarks: int = 3,
    source_size: tuple[int, int] | None = None,
    auto_flip: bool = True,
) -> StageCalibration:
    """Fit a similarity transform mapping BF pixels → WITec stage µm.

    Parameters
    ----------
    pixel_pts : (N, 2) — clicked landmark coordinates in BF, ordered (x, y) = (col, row)
    stage_pts_um : (N, 2) — corresponding WITec stage coordinates in µm, ordered (x, y)
    min_landmarks : minimum N (default 3 — the math needs 2 for similarity, but 3+
        lets us measure overdetermined-fit residuals)
    source_size : (H, W) shape of the BF image. Required for `auto_flip` to work,
        because flipping the source axis needs to know the image size to mirror
        coordinates around the midpoint.
    auto_flip : if True (default), try the fit with no-flip, with-x-flip, and
        with-y-flip, and keep whichever has the lowest RMS. This handles the
        common case where the camera Y axis and the stage Y axis point in
        opposite directions (image-Y-down vs world-Y-up convention) — a pure
        similarity can't express a mirror flip, so auto-flip is essentially
        free insurance.

    Returns
    -------
    StageCalibration with the transform + per-landmark and RMS residuals,
    and a `flip_axis` attribute recording which (if any) flip was chosen.

    Raises
    ------
    ValueError : if too few landmarks, or pixel/stage lengths mismatch.
    """
    pixel_pts = np.asarray(pixel_pts, dtype=float)
    stage_pts_um = np.asarray(stage_pts_um, dtype=float)

    if pixel_pts.shape[0] < min_landmarks:
        raise ValueError(
            f"Need at least {min_landmarks} landmarks, got {pixel_pts.shape[0]}"
        )
    if pixel_pts.shape != stage_pts_um.shape:
        raise ValueError(
            f"pixel_pts and stage_pts_um must have same length, "
            f"got {pixel_pts.shape} and {stage_pts_um.shape}"
        )

    # Build candidate flip list. auto_flip needs source_size — without it the
    # mirror operation can't compute the midpoint to flip around.
    if auto_flip and source_size is not None:
        candidates: list[str | None] = [None, "x", "y"]
    else:
        candidates = [None]

    best_transform: Similarity | None = None
    best_rms: float = float("inf")
    best_res: np.ndarray | None = None
    best_flip: str | None = None
    for flip in candidates:
        try:
            t = fit_similarity(
                pixel_pts, stage_pts_um,
                flip_axis=flip, source_size=source_size,
            )
            r = residuals(t, pixel_pts, stage_pts_um)
            rms = float(np.sqrt(np.mean(r ** 2)))
        except Exception:
            continue
        if rms < best_rms:
            best_transform = t
            best_rms = rms
            best_res = r
            best_flip = flip

    if best_transform is None:
        raise ValueError("All similarity-fit attempts (with/without flips) failed.")

    return StageCalibration(
        transform=best_transform,
        residuals_um=best_res,
        rms_residual_um=best_rms,
        n_landmarks=int(pixel_pts.shape[0]),
        flip_axis=best_flip,
    )
