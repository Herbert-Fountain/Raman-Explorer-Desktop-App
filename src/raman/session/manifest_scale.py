"""manifest_scale.py — the µm/px a SAVED bundle can vouch for, and where it came from. Qt-free.

``image_scale.measurement_scale`` answers this for the LIVE state. A reader that is not the running
Targeting window — the figure board, the view-record repair, the calibration probe, the reporting tool
below — has only a manifest, and until 2026-09-23 each of them answered it differently and two of them
answered it wrongly, by reading ``manifest["pixel_size_um"]``.

**``pixel_size_um`` is not the fit.** On the ordinary session save it is the hidden pixel-size WIDGET,
which the landmark fit never touches and which ships at ``image_scale.PIXEL_SIZE_DEFAULT_UM`` = 0.363, a
placeholder (``targeting_session``). On a well cut from a slide it IS the slide's fit
(``slide_bundle``). One key, two meanings, and every reader had to guess. Measured on Herb's well A5 of
the Doxo slide: 20 complete landmarks that fit at 1.5182 µm/px, ``pixel_size_um`` 0.363,
``image_um_per_px`` 0.754884 from the objective, and no record of the fit anywhere — so
``view_repair`` offered 0.363 as the measured scale (a 50 µm bar 4.18x too long) and the calibration
probe reported every cell area 17.5x too small.

So this module reads ONE unambiguous key, ``fit_um_per_px``, and RECOVERS it for every bundle written
before that key existed by re-fitting the manifest's OWN landmarks. That recovery is the point:
``view_repair``'s rule is that a repair must recover a value, not merely avoid losing it, and a
manifest's complete landmarks are a second, independent source for exactly this number — 20 pixel↔stage
pairs, a closed-form similarity fit, no pixels read and no session opened. A bundle whose landmarks were
never paired has no fitted scale and is said to have none, which is what the 2026-07-28 mistake was.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: The manifest key that means "the landmark fit's µm/px", and the only one that does.
FIT_KEY = "fit_um_per_px"
#: The key that does NOT mean it, named here so a reader can see the trap rather than fall into it.
WIDGET_KEY = "pixel_size_um"


def _paired(manifest):
    """The manifest's landmarks that carry BOTH a pixel and a stage coordinate, as ``(pixels, stages)``.

    Fewer than 3 pairs and there is no fit: 2 pairs determine a similarity exactly, with no residual and
    no way to notice a mistyped stage coordinate, and the app's own ``landmark_min_count`` is 3. So a
    2-point "fit" is refused here rather than reported as a measurement."""
    pix, stage = [], []
    for lm in (manifest or {}).get("landmarks") or []:
        if not isinstance(lm, dict):
            continue
        p, s = lm.get("pixel"), lm.get("stage")
        if p is None or s is None:
            continue
        try:
            pix.append([float(p[0]), float(p[1])])
            stage.append([float(s[0]), float(s[1])])
        except (TypeError, ValueError, IndexError):
            continue
    return (pix, stage) if len(pix) >= 3 else ([], [])


def refit_um_per_px(manifest):
    """``abs(a)`` of the similarity fitted to the manifest's OWN complete landmarks, or None.

    The same number the running window computes (``targeting_registration``: ``abs(cal.transform.a)``),
    from the same pairs, re-derived from the file. Pure and cheap — a closed-form complex least squares
    over a handful of points — so a reader may call it per bundle. ``auto_flip`` is deliberately NOT
    applied: a flip changes the sign of the linear part, never its magnitude, and this function is only
    ever asked for the magnitude."""
    pix, stage = _paired(manifest)
    if not pix:
        return None
    try:
        import numpy as np

        from raman.imaging import registration as _reg
        from raman.imaging.image_scale import _positive
        fit = _reg.fit_similarity(np.asarray(pix, dtype=float), np.asarray(stage, dtype=float))
        return _positive(abs(fit.a))
    except Exception:
        logger.debug("could not re-fit a manifest's landmarks for its scale", exc_info=True)
        return None


def manifest_fit_um_per_px(manifest):
    """The LANDMARK FIT's µm/px this manifest can vouch for, or None.

    ``manifest["fit_um_per_px"]`` when it is a usable positive number, else the fit re-derived from the
    manifest's own paired landmarks (:func:`refit_um_per_px`). NEVER ``pixel_size_um`` — see this
    module's header for what that key actually holds and what reading it cost.

    None means "no scale this file can vouch for", and a caller that draws or multiplies must treat it
    as absent rather than substitute a default."""
    from raman.imaging.image_scale import _positive
    stated = _positive((manifest or {}).get(FIT_KEY))
    return stated if stated is not None else refit_um_per_px(manifest)


def manifest_measurement_scale(manifest):
    """``(um_per_px, source)`` a MEASUREMENT taken from this bundle may use — the same preference
    ``image_scale.measurement_scale`` applies to the live state, asked of it rather than re-implemented.

    The landmark fit (recorded or recovered) first, then the image's own scale with the origin the
    manifest recorded for it. ``(None, None)`` when the bundle states neither, which is what makes an
    area from it honest px² instead of µm² at a number nobody chose."""
    from raman.imaging.image_scale import measurement_scale
    man = manifest or {}
    return measurement_scale({"fit_um_per_px": manifest_fit_um_per_px(man),
                              "image_um_per_px": man.get("image_um_per_px"),
                              "image_um_per_px_source": man.get("image_um_per_px_source")})
