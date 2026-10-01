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


#: How far a RECOVERED fit's landmarks may miss their own stage coordinates before the recovery is
#: refused, in µm. This is the SAME tolerance the running window holds a LIVE fit to — the config's
#: ``targeting.landmark_max_rms_residual_um``, whose default is this number, above which
#: ``targeting_registration`` reddens the fit readout and ``targeting_acquisition`` hard-aborts the
#: export. The recovery path had no such test until 2026-09-23: it adopted whatever least squares
#: returned and ``measurement_scale`` then preferred it over a correct image scale and named it
#: ``landmark_fit``, which ``MEASURED_SCALE_SOURCES`` treats as measured. Measured on landmarks whose
#: truth is 1.37 µm/px: one 300 µm typo on a single stage X recovers 1.2792 µm/px at 99 µm RMS, and a sign
#: flip on one stage Y — this project's documented old-session paste hazard — recovers +25% at ~1800 µm
#: RMS. The live window at least PRINTS "Fit RMS: 99.4 µm" beside such a fit; a reader of the file was
#: told nothing at all. Refusing here is not a loss: the bundle falls back to the image's own scale,
#: whose origin it can still name, instead of multiplying every area by a number nothing vouches for.
MAX_REFIT_RMS_UM = 5.0

#: The range a µm/px may plausibly lie in, as a SECOND and independent refusal. A fit can be perfect and
#: still not be a pixel size: landmarks that all carry the same stage coordinate (a paste that failed)
#: fit exactly, and the scale comes back at ~1e-16, which ``image_scale._positive`` accepts because it is
#: finite and positive. ``thresholds_for_scale`` then gives a debris floor of ~1e35 px², so every object
#: in the well is debris while the record says its scale was MEASURED. The bounds are deliberately wide —
#: six orders of magnitude either side of this project's 0.35–1.9 µm/px — because their job is to catch a
#: degenerate fit, not to second-guess an optical path.
MIN_PLAUSIBLE_UM_PER_PX = 1e-3
MAX_PLAUSIBLE_UM_PER_PX = 1e3

#: How far a RECORDED ``fit_um_per_px`` may sit from the fit its own landmarks still produce, as a
#: fraction, before the bundle is treated as contradicting itself. A THIRD refusal, and a different
#: question from the two above: those ask whether the landmarks are self-consistent, this one asks whether
#: they produce the number being admitted. Until 2026-09-23 they were conflated —
#: :func:`manifest_fit_detail` returned the RECORDED scale with the RE-DERIVED fit's residual and landmark
#: count beside it, so a manifest recording 1.0 µm/px whose own landmarks measure 1.37 at a numerically
#: perfect residual was advertised to the operator as "the landmark fit measured on well X of this capture
#: (5 landmarks, RMS 0.00 µm)": the number from one fit and the evidence from another (review finding).
#: 1% is generous by orders of magnitude — a record written by this app from these landmarks agrees to
#: ~1e-9 — and it is not the capture tolerance, because this is a bundle-internal question.
MAX_RECORDED_VS_REFIT_REL = 0.01


def _implausible(upp):
    """The sentence refusing ``upp`` as a pixel size, or None when it is within the bounds above."""
    if upp is None:
        return "a fit that produced no usable scale at all"
    if not (MIN_PLAUSIBLE_UM_PER_PX <= upp <= MAX_PLAUSIBLE_UM_PER_PX):
        return (f"{upp:.6g} um/px is outside any plausible pixel size "
                f"({MIN_PLAUSIBLE_UM_PER_PX:g} to {MAX_PLAUSIBLE_UM_PER_PX:g}), so it is a degenerate "
                f"fit and not a measurement of this image")
    return None


def _raw_refit_um_per_px(manifest):
    """``abs(a)`` of the similarity fitted to the manifest's own pairs, with NO test applied — what
    :func:`refit` measures before it decides whether to believe it. Exposed so a test can show what the
    unguarded path returned, and used nowhere else."""
    got = _fit_manifest(manifest)
    return None if got is None else got[0]


def _fit_manifest(manifest):
    """``(um_per_px, rms_um, n)`` of the fit to the manifest's own pairs, or None.

    The same number the running window computes (``targeting_registration``: ``abs(cal.transform.a)``)
    from the same pairs, and the residual from the same ``registration.residuals``, so the file's answer
    and the window's cannot drift apart. Pure and cheap — a closed-form complex least squares over a
    handful of points — so a reader may call it per bundle. ``auto_flip`` is deliberately NOT applied: a
    flip changes the sign of the linear part, never its magnitude, and the magnitude is all that is
    asked for. The RMS is therefore the NO-FLIP residual, which is the conservative one: a mount whose
    Y axes oppose fits worse this way, so a fit this function calls good is good under any flip."""
    pix, stage = _paired(manifest)
    if not pix:
        return None
    try:
        import numpy as np

        from raman.imaging import registration as _reg
        from raman.imaging.image_scale import _positive
        src = np.asarray(pix, dtype=float)
        dst = np.asarray(stage, dtype=float)
        fit = _reg.fit_similarity(src, dst)
        res = _reg.residuals(fit, src, dst)
        return _positive(abs(fit.a)), float(np.sqrt(np.mean(np.asarray(res, dtype=float) ** 2))), len(pix)
    except Exception:
        logger.debug("could not re-fit a manifest's landmarks for its scale", exc_info=True)
        return None


def refit(manifest):
    """What the manifest's own landmarks measure AND whether it can be believed, or None for no pairs.

    ``{"um_per_px", "rms_um", "n_landmarks", "refusal"}``. ``refusal`` is a sentence naming why the
    number must not be used as this image's pixel size — a residual above :data:`MAX_REFIT_RMS_UM`, or a
    scale outside :data:`MIN_PLAUSIBLE_UM_PER_PX`…:data:`MAX_PLAUSIBLE_UM_PER_PX` — and None when there
    is nothing against it. The scale is returned either way, so a caller reporting to a human can state
    what was rejected rather than merely omitting it."""
    got = _fit_manifest(manifest)
    if got is None:
        return None
    upp, rms, n = got
    refusal = _implausible(upp)
    if refusal is None and rms > MAX_REFIT_RMS_UM:
        refusal = (f"the {n} paired landmarks miss their own stage coordinates by {rms:.1f} um RMS, "
                   f"above the {MAX_REFIT_RMS_UM:g} um this app holds a live fit to, so the "
                   f"{upp:.4f} um/px they imply is not a measurement of this image. Check the landmark "
                   f"stage coordinates (a sign flip or a decimal comma reads as a large residual)")
    return {"um_per_px": upp, "rms_um": rms, "n_landmarks": n, "refusal": refusal}


def refit_um_per_px(manifest):
    """The µm/px the manifest's own landmarks measure, or None when it cannot vouch for itself.

    :func:`refit` with its ``refusal`` applied, and the refusal said out loud at WARNING: a bundle that
    silently drops to the objective's table value is how well A5's areas came to be 4.04x wrong in the
    first place, and the operator can only tell a rejected fit from an absent one if it is stated."""
    got = refit(manifest)
    if got is None:
        return None
    if got["refusal"]:
        logger.warning("this bundle's landmark fit was NOT adopted as its measured pixel size: %s",
                       got["refusal"])
        return None
    return got["um_per_px"]


def manifest_fit_detail(manifest):
    """The fitted µm/px this manifest can vouch for, with where it came from — or None.

    ``{"um_per_px", "origin", "rms_um", "n_landmarks"}``, ``origin`` being ``"recorded"`` (the bundle's
    own :data:`FIT_KEY`, written by the app that made the fit and shown to the operator with its residual
    at the time) or ``"recovered"`` (re-derived here from the bundle's own pairs). ``rms_um`` is the
    recovery's residual and is None for a recorded scale whose landmarks are gone — a committed well's
    are reduced to pixels-only.

    This is what lets a caller STATE the residual, so a reader can tell A5's 2.19 µm fit from a 99 µm
    one instead of reading both as "the landmark fit"."""
    from raman.imaging.image_scale import _positive
    stated = _positive((manifest or {}).get(FIT_KEY))
    if stated is not None and _implausible(stated) is None:
        got = refit(manifest) or {}
        own = None if got.get("refusal") else _positive(got.get("um_per_px"))
        agrees = own is not None and abs(own - stated) / stated <= MAX_RECORDED_VS_REFIT_REL
        if got and not agrees:
            logger.warning(
                "this bundle records %.6f um/px as its fitted pixel size, but its own %s paired landmarks "
                "%s. The recorded number is what the operator was shown when the fit was made and it "
                "stands as this bundle's own scale, but the landmarks do NOT vouch for it, so no residual "
                "is quoted for it and it is not propagated to the other wells of its capture. Re-register "
                "the slide, or check the landmark stage coordinates.",
                stated, got.get("n_landmarks"),
                (got["refusal"] if got.get("refusal") else
                 f"fit at {own:.6f} um/px, {(own - stated) / stated * 100.0:+.1f}% away"))
        # The residual and the landmark count are attached ONLY when they are evidence FOR this number —
        # when the pairs reproduce it. Until 2026-09-23 they were copied from the re-derived fit whatever it
        # said, so a manifest recording 1.0 um/px whose own landmarks measure 1.37 was advertised as
        # "(5 landmarks, RMS 0.00 um)": the number from one fit and its support from another (review
        # finding). What the landmarks DO say travels under `refit`, where a reader can weigh it — and
        # where :func:`fit_contradiction` reads it — instead of being mistaken for this number's residual.
        # A recorded fit is still not second-guessed as this bundle's OWN scale (the 2026-09-23 decision):
        # a committed well's landmarks are reduced to pixels-only and can no longer produce anything.
        return {"um_per_px": stated, "origin": "recorded",
                "rms_um": (got.get("rms_um") if agrees else None),
                "n_landmarks": (got.get("n_landmarks") if agrees else None),
                "refit": ({"um_per_px": got.get("um_per_px"), "rms_um": got.get("rms_um"),
                           "n_landmarks": got.get("n_landmarks"),
                           "refusal": got.get("refusal")} if got else None)}
    if stated is not None:
        logger.warning("this bundle records %r as its fitted pixel size, which is not one: %s",
                       stated, _implausible(stated))
    got = refit(manifest)
    if got is None or got["refusal"]:
        if got is not None:
            logger.warning("this bundle's landmark fit was NOT adopted as its measured pixel size: %s",
                           got["refusal"])
        return None
    return {"um_per_px": got["um_per_px"], "origin": "recovered", "rms_um": got["rms_um"],
            "n_landmarks": got["n_landmarks"]}


def refit_worst_residual_um(manifest):
    """``(worst_um, n_landmarks)`` of the fit to this bundle's OWN landmark pairs, or ``(None, 0)``.

    The worst IN-SAMPLE residual, which is the radius Targeting draws for its error circle
    (``targeting_registration``: ``worst_um = max(abs(r) for r in cal.residuals_um)``). It is recovered
    here, from the same pairs and the same fit :func:`_fit_manifest` uses for the scale, because that
    radius is RUNTIME state — ``AppState._fit_worst_px`` is never persisted, and a well bundle carries no
    ``calibration_records`` either — so a reopened well knows its own position accuracy only by
    re-deriving it. Measured on well A5 of Herb's Doxo slide: its 20 recorded pairs give 3.4994 µm worst
    against 2.1860 µm RMS, which is the number the running window showed when the fit was made.

    ``None`` when the same tests :func:`refit` applies refuse the fit, because a residual recovered from
    landmarks that do not agree with each other is not a position accuracy — it is the disagreement. The
    refusal is already logged there.
    """
    got = refit(manifest)
    if got is None or got.get("refusal"):
        return None, 0
    pix, stage = _paired(manifest)
    try:
        import numpy as np

        from raman.imaging import registration as _reg
        src = np.asarray(pix, dtype=float)
        dst = np.asarray(stage, dtype=float)
        res = np.asarray(_reg.residuals(_reg.fit_similarity(src, dst), src, dst), dtype=float)
        worst = float(np.max(np.abs(res)))
        if not (np.isfinite(worst) and worst > 0):
            return None, 0
    except Exception:
        logger.debug("could not recover a manifest's worst landmark residual", exc_info=True)
        return None, 0
    return worst, int(len(pix))


def fit_contradiction(detail):
    """Why a bundle's stated fit may not be propagated BEYOND the bundle that states it, or None.

    A fit recorded in a manifest is that bundle's own scale and is not second-guessed there: the operator
    was shown it, with its residual, when it was made. But a CAPTURE-level record advertises the number to
    every other well cut from the same image, by name and with a landmark count and a residual beside it
    (:mod:`raman.session.capture_scale`), so at that scope the question is not "was this number recorded"
    but "do the landmarks in this file produce it". When they exist and do not, the answer is stated and
    the number stays where it was recorded.

    Returns None when the detail carries no re-derivable landmarks (nothing contradicts it) or when they
    reproduce the number, which is the control every caller should run first."""
    from raman.imaging.image_scale import _positive
    if not isinstance(detail, dict):
        return None
    ref = detail.get("refit")
    stated = _positive(detail.get("um_per_px"))
    if not isinstance(ref, dict) or stated is None:
        return None
    if ref.get("refusal"):
        return (f"its own {ref.get('n_landmarks')} paired landmarks cannot vouch for a scale at all "
                f"({ref['refusal']})")
    own = _positive(ref.get("um_per_px"))
    if own is None or abs(own - stated) / stated <= MAX_RECORDED_VS_REFIT_REL:
        return None
    return (f"its own {ref.get('n_landmarks')} paired landmarks fit at {own:.6f} um/px, "
            f"{(own - stated) / stated * 100.0:+.1f}% away from the {stated:.6f} um/px it records")


def manifest_fit_um_per_px(manifest):
    """The LANDMARK FIT's µm/px this manifest can vouch for, or None.

    ``manifest["fit_um_per_px"]`` when it is a usable, plausible number, else the fit re-derived from the
    manifest's own paired landmarks — and only when that fit can vouch for itself (:func:`refit`). NEVER
    ``pixel_size_um`` — see this module's header for what that key actually holds and what reading it
    cost.

    None means "no scale this file can vouch for", and a caller that draws or multiplies must treat it
    as absent rather than substitute a default."""
    detail = manifest_fit_detail(manifest)
    return None if detail is None else detail["um_per_px"]


def manifest_measurement_scale(manifest, capture_fit=None):
    """``(um_per_px, source)`` a MEASUREMENT taken from this bundle may use — the same preference
    ``image_scale.measurement_scale`` applies to the live state, asked of it rather than re-implemented.

    The bundle's own landmark fit (recorded or recovered) first, then ``capture_fit`` — the µm/px measured
    in another well of the same CAPTURE, which a caller that can reach the experiment index passes in
    (:func:`raman.session.capture_scale.capture_fit_for_bundle`); this module deliberately does not go
    looking for it, so a manifest alone still answers — then the image's own scale with the origin the
    manifest recorded for it. ``(None, None)`` when the bundle states none of them, which is what makes an
    area from it honest px² instead of µm² at a number nobody chose."""
    from raman.imaging.image_scale import CAPTURE_FIT_KEY, measurement_scale
    man = manifest or {}
    return measurement_scale({"fit_um_per_px": manifest_fit_um_per_px(man),
                              CAPTURE_FIT_KEY: capture_fit,
                              "image_um_per_px": man.get("image_um_per_px"),
                              "image_um_per_px_source": man.get("image_um_per_px_source")})
