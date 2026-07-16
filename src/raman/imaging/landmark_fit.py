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


def loo_residuals_um(
    pixel_pts: np.ndarray,
    stage_pts_um: np.ndarray,
    *,
    source_size: tuple[int, int] | None = None,
    auto_flip: bool = True,
) -> np.ndarray:
    """Leave-one-out (PRESS) residuals in µm — one per landmark.

    For each landmark ``i`` the pixel→stage similarity is refit on all the OTHER landmarks and the
    held-out landmark's predicted stage position is compared to its measured one. Where the in-sample
    :attr:`StageCalibration.rms_residual_um` can be dragged down by the very landmark that is wrong
    (a masked mis-click the least-squares fit partially absorbs), a mis-click instead shows up as a
    LARGE leave-one-out residual for exactly that landmark — because it never participated in the fit
    that predicts it. This is the honest re-registration accuracy estimate.

    Returns ``(N,)`` float, aligned to ``pixel_pts``. Needs ≥3 landmarks (each all-but-one subset must
    still be a fittable ≥2-point similarity).
    """
    pixel_pts = np.asarray(pixel_pts, dtype=float)
    stage_pts_um = np.asarray(stage_pts_um, dtype=float)
    n = pixel_pts.shape[0]
    if n < 3:
        raise ValueError(f"leave-one-out needs at least 3 landmarks, got {n}")
    # Determine the mirror flip ONCE from the full fit and hold it FIXED across every leave-one-out
    # subset. A 2-point subset (the n=3 case) cannot disambiguate a mirror on its own — re-auto-flipping
    # per subset would default to no-flip and falsely report a huge held-out residual for a perfectly
    # good, flipped calibration. The mount handedness is a property of the whole visit, not of a subset.
    flip = fit_pixel_to_stage(
        pixel_pts, stage_pts_um, min_landmarks=2,
        source_size=source_size, auto_flip=auto_flip).flip_axis
    idx = np.arange(n)
    out = np.empty(n, dtype=float)
    for i in range(n):
        keep = idx != i
        t = fit_similarity(pixel_pts[keep], stage_pts_um[keep],
                           flip_axis=flip, source_size=source_size)
        out[i] = float(residuals(t, pixel_pts[i:i + 1], stage_pts_um[i:i + 1])[0])
    return out


def gate_ok(
    pixel_pts: np.ndarray,
    stage_pts_um: np.ndarray,
    max_loo_um: float,
    *,
    source_size: tuple[int, int] | None = None,
    auto_flip: bool = True,
) -> bool:
    """Go / no-go re-registration gate: ``True`` iff the WORST leave-one-out residual is within
    ``max_loo_um``. A single masked mis-click that slips past the in-sample RMS check is caught here,
    so a bad re-registration aborts before any acquisition burns instrument time."""
    loo = loo_residuals_um(pixel_pts, stage_pts_um, source_size=source_size, auto_flip=auto_flip)
    return bool(np.max(loo) <= float(max_loo_um))


@dataclass
class AffineAdequacy:
    """How much a full 2-D AFFINE improves the pixel→stage fit over the 4-DOF similarity.

    A similarity (scale·rotation + translation) cannot express shear or an anisotropic (per-axis)
    scale. A physically real stage non-orthogonality shows up as a materially lower affine residual;
    a clean stage shows ~0 gain. ``linear_2x2`` is the fitted affine linear part ``L`` (``stage ≈ L @
    pixel + t``) — Task 2.3 carries it as an inherited invariant instead of re-absorbing the shear
    into a fresh per-visit fit.
    """
    similarity_rms_um: float
    affine_rms_um: float
    gain_um: float                 # similarity_rms − affine_rms (≥ 0; how much affine helps)
    linear_2x2: np.ndarray         # (2, 2) L with stage ≈ L @ [x, y] + t


def _fit_affine(pixel_pts: np.ndarray, stage_pts_um: np.ndarray):
    """Least-squares 2-D affine ``[x, y, 1] → [X, Y]``. Returns ``(L, t, rms_um)`` where ``L`` is the
    2×2 linear part, ``t`` the translation, and ``rms_um`` the per-point Euclidean RMS residual."""
    A = np.column_stack([pixel_pts, np.ones(len(pixel_pts))])   # (N, 3): [x, y, 1]
    M, *_ = np.linalg.lstsq(A, stage_pts_um, rcond=None)        # (3, 2): rows scale x, y, 1
    pred = A @ M
    err = pred - stage_pts_um
    rms = float(np.sqrt(np.mean(np.sum(err ** 2, axis=1))))
    L = M[:2, :].T                                              # stage = L @ [x, y] + t
    t = M[2, :]
    return L, t, rms


def affine_gain_um(
    pixel_pts: np.ndarray,
    stage_pts_um: np.ndarray,
    *,
    source_size: tuple[int, int] | None = None,
    auto_flip: bool = True,
) -> AffineAdequacy:
    """Report how much a full affine beats the similarity fit (``similarity_rms − affine_rms``, in µm)
    and return the fitted affine linear part ``L``. ``gain_um`` materially > 0 means the stage has a
    real shear / anisotropic scale the similarity cannot capture; ~0 means a similarity is adequate.
    A general affine already subsumes mirror flips, so a similarity that merely needs a flip (handled
    by ``fit_pixel_to_stage``'s ``auto_flip``) reports ~0 gain, not a false shear."""
    pixel_pts = np.asarray(pixel_pts, dtype=float)
    stage_pts_um = np.asarray(stage_pts_um, dtype=float)
    sim = fit_pixel_to_stage(pixel_pts, stage_pts_um, source_size=source_size, auto_flip=auto_flip)
    L, _t, affine_rms = _fit_affine(pixel_pts, stage_pts_um)
    return AffineAdequacy(
        similarity_rms_um=sim.rms_residual_um,
        affine_rms_um=affine_rms,
        gain_um=float(sim.rms_residual_um - affine_rms),
        linear_2x2=L,
    )


@dataclass
class ScaleVerification:
    """Result of comparing a re-visit's fitted scale against the inherited (day-0) scale."""
    ok: bool
    scale_ref: float
    scale_new: float
    rel_change: float              # scale_new / scale_ref − 1  (signed)
    tol: float


def _scale_of(t) -> float:
    """Extract the uniform scale from a Similarity, a StageCalibration (its .transform), or a plain
    2×2 linear matrix (sqrt|det| = the area-scale)."""
    if hasattr(t, "scale"):
        return float(t.scale)
    if hasattr(t, "transform"):
        return float(t.transform.scale)
    arr = np.asarray(t, dtype=float)
    if arr.shape == (2, 2):
        return float(np.sqrt(abs(np.linalg.det(arr))))
    raise TypeError(f"cannot extract scale from {type(t).__name__}")


def verify_inherited_scale(t_ref, t_new, tol: float) -> ScaleVerification:
    """Lock-and-verify the pixel→stage SCALE across visits (spec §3). The µm/pixel scale is an optical
    constant of the objective, not a property of how the coverslip was re-mounted, so a re-visit should
    INHERIT day-0's scale rather than re-fit it. This checks that a fresh fit's scale has not drifted:
    ``ok`` iff ``|scale(t_new)/scale(t_ref) − 1| ≤ tol``. A failure means either the optics changed or
    the re-registration landmarks are bad — either way, do not trust the new scale."""
    s_ref = _scale_of(t_ref)
    s_new = _scale_of(t_new)
    rel = float(s_new / s_ref - 1.0)
    return ScaleVerification(ok=bool(abs(rel) <= float(tol)), scale_ref=s_ref,
                             scale_new=s_new, rel_change=rel, tol=float(tol))


@dataclass
class InheritedFit:
    """A re-visit pose fit that FIXES the inherited day-0 linear part ``L`` and solves only the
    re-mount rotation + translation (``stage ≈ R(θ) · L · pixel + t``)."""
    linear_2x2: np.ndarray         # total linear part R · L (maps pixel → stage before translation)
    rotation_deg: float            # the fitted re-mount rotation θ ON TOP of L
    translation_um: np.ndarray     # (2,) t
    residuals_um: np.ndarray       # (N,) per-landmark Euclidean residual
    rms_residual_um: float


def fit_rotation_translation_given_linear(
    pixel_pts: np.ndarray,
    stage_pts_um: np.ndarray,
    linear_2x2: np.ndarray,
) -> InheritedFit:
    """Constrained re-visit fit that CARRIES the day-0 stage shear/scale as an invariant.

    The stage's intrinsic non-orthogonality (the affine linear part ``L`` from :func:`affine_gain_um`)
    is a property of the instrument, not of how the slide was re-mounted — so on a re-visit it must be
    INHERITED, not re-fit. Re-fitting a fresh similarity/affine every visit would let the re-mount
    rotation silently re-absorb (or re-introduce) shear, drifting the geometry. Here ``L`` is fixed and
    only a rigid rotation ``R(θ)`` + translation ``t`` are solved (orthogonal Procrustes / Kabsch on
    ``u = L · pixel → stage``), so ``stage ≈ R(θ) · L · pixel + t`` with the shear untouched.
    """
    px = np.asarray(pixel_pts, dtype=float)
    stage = np.asarray(stage_pts_um, dtype=float)
    L = np.asarray(linear_2x2, dtype=float)
    u = (L @ px.T).T                                   # inherited-linear-transformed pixels
    u_c, s_c = u.mean(axis=0), stage.mean(axis=0)
    U, S = u - u_c, stage - s_c
    H = U.T @ S                                        # 2×2 cross-covariance
    A_svd, _sv, Bt_svd = np.linalg.svd(H)
    dsign = np.sign(np.linalg.det(Bt_svd.T @ A_svd.T))   # reflection guard → proper rotation (det +1)
    R = Bt_svd.T @ np.diag([1.0, dsign]) @ A_svd.T
    t = s_c - R @ u_c
    total_L = R @ L
    pred = (total_L @ px.T).T + t
    err = pred - stage
    res = np.sqrt(np.sum(err ** 2, axis=1))
    return InheritedFit(
        linear_2x2=total_L,
        rotation_deg=float(np.degrees(np.arctan2(R[1, 0], R[0, 0]))),
        translation_um=t,
        residuals_um=res,
        rms_residual_um=float(np.sqrt(np.mean(res ** 2))),
    )
