"""debris_filter.py — tell debris from cells among the detections inside a well. Qt-free.

A Cellpose run inside a PDMS well returns cells, but also dust, PDMS crumbs, fibres, scratches and marks
on the well wall. Two measurements separate them:

* **area** — most junk is small;
* **darkness against a LOCAL QUADRATIC BACKGROUND SURFACE** — dust and crumbs are opaque, cells are not.

Why the surface is load-bearing and not a detail. The earlier version of this measurement compared each
object with the MEDIAN of the empty pixels around it. On the ramp of the wall's shadow the background
changes two-fold or more across one cell, so a perfectly ordinary cell sitting there reads as "dark":
that median rule flagged 13 real cells out of 33. Fitting ``z = a + bx + cy + dx^2 + exy + fy^2`` to the
empty pixels of the window and dividing every object pixel by the surface value at ITS OWN position
removes the ramp; the same cell then reads at 0.90 of its own background instead of 0.55.

The rule as validated (2026-09-17, on the diameter-90 run over all 18 wells):

    debris if area < MIN_AREA_PX
            or (p05_d < DARK_P05 and d_wall >= DARK_WALL_MARGIN_PX
                and (area < LARGE_AREA_PX or dark_frac >= LARGE_DARK_FRAC))

Validation, blind and double-labelled with an adjudicator, 366 objects (93% agreement between labellers),
reproduced by ``test_debris_filter.py`` from the committed feature table:

* of 145 objects labelled debris / wall-or-PDMS / fibre-or-scratch, the rule removes **101**;
* of 88 objects labelled cell or rounded cell, the **darkness arm removes 0**. The minimum-area arm
  removes 5, all of them between 214 and 499 px^2 — below the cutoff by design, not by mistake;
* every object the darkness arm flags in that set (14 of them) is labelled debris.

WHY THE THRESHOLDS ARE IN PIXELS. This slide's file carries no scale, so the app holds two numbers: the
objective/file default and the landmark fit (``measurement_scale()``). They differ by 19% here, which is
35% in area. The thresholds below were validated at 0.933 µm/px (``VALIDATED_UM_PER_PX``) and ship in
PIXELS so a later scale change cannot silently re-label anything; the interface shows the µm^2 equivalent
through whatever scale is current, and :func:`policy` records the pair beside every decision.

The wall margin exists because darkness is not trustworthy in the wall's shadow — both wall marks and
cells on the shadow ramp live there. The large-object clause exists because a black crumb resting on a
big spread cell darkens only a sliver of that cell's mask (measured 4%), while every large black crumb
found was at least 65% dark.
"""
from __future__ import annotations

import numpy as np

RULE_ID = "debris/1"

#: Below this an object is debris. 517 px^2 = 450 µm^2 at 0.933 µm/px (the validated scale).
MIN_AREA_PX = 517
#: At or above this, darkness alone is not enough — see ``LARGE_DARK_FRAC``. 2298 px^2 = 2000 µm^2.
LARGE_AREA_PX = 2298
#: The darkest 5% of an object's pixels, as a fraction of its own fitted background.
DARK_P05 = 0.70
#: Darkness is only trusted this far inside the wall: spec §5.2's 200 px (186.6 µm at 0.933 µm/px).
DARK_WALL_MARGIN_PX = 200.0
#: A large object must ALSO be this dark over this fraction of its mask.
LARGE_DARK_FRAC = 0.20
#: A pixel counts as dark below this fraction of its fitted background.
DARK_PIXEL_RATIO = 0.60
#: The scale the thresholds above were validated at (µm per pixel).
VALIDATED_UM_PER_PX = 0.933

#: Background ring around an object's bounding box, in pixels.
BACKGROUND_PAD_PX = 40
#: Cap on the background pixels the surface is fitted to (the fit is over-determined long before this).
MAX_BACKGROUND_SAMPLES = 4000
#: Fewer empty pixels than this and no surface is fitted — the object is left unmeasured, not guessed at.
MIN_BACKGROUND_SAMPLES = 60
#: Fixed seed for the sub-sample, so the same crop always yields the same features.
BACKGROUND_SAMPLE_SEED = 0
#: A fitted surface at or below this fraction of the background median anywhere under the object is not
#: believed, and the object is left UNMEASURED. Clamping it here instead is a guess, and it guesses dark:
#: a one-sided ring (a touching neighbour excluded) can extrapolate the surface through zero.
BACKGROUND_FLOOR_FRAC = 0.05

LABELS = ("kept", "small", "dark")


def wall_distance_px(x, y, *, cx, cy, r):
    """Distance from a point INWARD from the well wall: ``r - hypot(x - cx, y - cy)``.

    Negative outside the circle, so a detection outside the well is never treated as far from the wall.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    return float(r) - np.hypot(x - float(cx), y - float(cy))


def _design(yy, xx, sy, sx):
    """Quadratic design matrix ``[1, u, v, u^2, uv, v^2]`` in window coordinates scaled to about +-1."""
    u, v = (xx - sx) / sx, (yy - sy) / sy
    return np.column_stack([np.ones_like(u), u, v, u * u, u * v, v * v])


def object_features(image, object_mask, *, occupied=None, pad_px=BACKGROUND_PAD_PX):
    """Darkness features for one detection, measured against its own fitted background.

    Parameters
    ----------
    image : (H, W) — a WINDOW of the well crop around this one detection, at least its bounding box
        +- ``pad_px``, in the RAW grey levels the camera wrote. Never a display-stretched copy: every ratio
        below is a ratio of real intensities. And never the whole well crop: finding this detection's
        pixels is a pass over every pixel of ``object_mask``, which on a 6600 x 6600 well crop is ~60 ms
        per detection — minutes per slide at ~9,100 detections — for features bit-identical to a window's.
        Take every box from one ``scipy.ndimage.find_objects`` over the label image, and slice ``image``,
        ``object_mask`` and ``occupied`` with it.
    object_mask : (H, W) bool — this detection's pixels.
    occupied : (H, W) bool, optional — every OTHER detection's pixels in the same window. They are
        excluded from the background, because a bright neighbour inside the pad ring tilts the fitted
        surface up and makes an ordinary object read as dark (measured: p05 0.75 instead of 1.00, and with
        a brighter neighbour the object is classified "dark" outright).
    pad_px : the background ring around the object's bounding box.

    Returns
    -------
    dict with ``area_px``, ``mean_d``, ``p05_d``, ``dark_frac_d``, ``grad`` (background range across the
    window over its median — how steep the ramp was) and ``n_background``; or **None** when the object is
    empty, has too few empty pixels around it to fit a surface, or the fitted surface falls to
    ``BACKGROUND_FLOOR_FRAC`` of the background median or below anywhere under the object. None means the
    DARKNESS is unmeasured, not the object: its area is its mask's pixel count, fit or no fit. So pass
    :func:`classify` the real area with NaN for ``p05_d`` and ``dark_frac`` only — the darkness arm then
    never removes it and the size arm still does. A NaN area keeps a crumb the validated rule removes.
    """
    image = np.asarray(image)
    obj = np.asarray(object_mask, dtype=bool)
    if obj.shape != image.shape:
        raise ValueError(f"object_mask shape {obj.shape} does not match image shape {image.shape}")
    if occupied is not None:
        occupied = np.asarray(occupied)
        if occupied.shape != image.shape:
            raise ValueError(f"occupied shape {occupied.shape} does not match image shape {image.shape}")
    rr, cc = np.nonzero(obj)
    if rr.size == 0:
        return None
    h, w = image.shape
    r0, r1 = max(0, int(rr.min()) - pad_px), min(h, int(rr.max()) + pad_px + 1)
    c0, c1 = max(0, int(cc.min()) - pad_px), min(w, int(cc.max()) + pad_px + 1)
    # Everything from here on touches the window only — converting or OR-ing the whole array would cost
    # O(H x W) per detection. Object indices become window-relative.
    img = np.asarray(image[r0:r1, c0:c1], dtype=np.float32)
    taken = obj[r0:r1, c0:c1]
    if occupied is not None:
        taken = np.asarray(occupied[r0:r1, c0:c1], dtype=bool) | taken
    rr, cc = rr - r0, cc - c0
    by, bx = np.nonzero(~taken)
    if by.size < MIN_BACKGROUND_SAMPLES:
        return None
    if by.size > MAX_BACKGROUND_SAMPLES:
        sel = np.random.default_rng(BACKGROUND_SAMPLE_SEED).choice(
            by.size, MAX_BACKGROUND_SAMPLES, replace=False)
        by, bx = by[sel], bx[sel]
    sy, sx = (r1 - r0) / 2.0, (c1 - c0) / 2.0
    background = img[by, bx].astype(np.float64)
    design = _design(by.astype(float), bx.astype(float), sy, sx)
    coef, *_ = np.linalg.lstsq(design, background, rcond=None)
    median = max(float(np.median(background)), 1.0)
    surface = _design(rr.astype(float), cc.astype(float), sy, sx) @ coef
    if np.any(surface <= BACKGROUND_FLOOR_FRAC * median):
        return None
    ratio = img[rr, cc].astype(np.float64) / surface
    fitted = design @ coef
    return {"area_px": int(rr.size), "mean_d": float(ratio.mean()),
            "p05_d": float(np.percentile(ratio, 5)),
            "dark_frac_d": float((ratio < DARK_PIXEL_RATIO).mean()),
            "grad": float((fitted.max() - fitted.min()) / median),
            "n_background": int(by.size)}


def classify(area_px, p05_d, d_wall_px, dark_frac, *, min_area_px=MIN_AREA_PX, dark_p05=DARK_P05,
             wall_margin_px=DARK_WALL_MARGIN_PX, large_area_px=LARGE_AREA_PX,
             large_dark_frac=LARGE_DARK_FRAC, remove_dark=True):
    """Label each detection ``"kept"``, ``"small"`` or ``"dark"``. All four inputs must be the same shape.

    ``"small"`` wins when both apply, so the interface's two counters never double-count one object.
    Every comparison against NaN is False, so an object whose background could not be fitted
    (``object_features`` returned None) is never ``"dark"`` — but it is still ``"small"`` below
    ``min_area_px``, because its area comes from its mask, not from the fit. Pass that real area and NaN
    for ``p05_d`` and ``dark_frac`` only: a NaN area is never small either, and switches the size arm off.
    """
    area = np.asarray(area_px, dtype=float)
    p05 = np.asarray(p05_d, dtype=float)
    d_wall = np.asarray(d_wall_px, dtype=float)
    dark = np.asarray(dark_frac, dtype=float)
    if not (area.shape == p05.shape == d_wall.shape == dark.shape):
        raise ValueError(f"classify needs four arrays of the same shape, got area {area.shape}, "
                         f"p05_d {p05.shape}, d_wall_px {d_wall.shape}, dark_frac {dark.shape}")
    out = np.full(area.shape, "kept", dtype=object)
    if remove_dark:
        is_dark = ((p05 < dark_p05) & (d_wall >= wall_margin_px)
                   & ((area < large_area_px) | (dark >= large_dark_frac)))
        out[is_dark] = "dark"
    out[area < min_area_px] = "small"
    return out


#: The four per-cell metrics a stored verdict is re-derived from — :func:`classify`'s four inputs.
VERDICT_METRICS = ("area_px", "p05_d", "d_wall_px", "dark_frac_d")
#: The thresholds :func:`is_debris` reads from a stored :func:`policy` record: record key -> classify keyword.
_POLICY_TO_CLASSIFY = {"min_area_px": "min_area_px", "dark_p05": "dark_p05",
                       "dark_wall_margin_px": "wall_margin_px", "large_area_px": "large_area_px",
                       "large_dark_frac": "large_dark_frac", "remove_dark": "remove_dark"}


def is_debris(metrics, policy):
    """Re-derive ONE stored verdict: ``True`` (debris), ``False`` (not debris), or ``None`` (cannot say).

    This is the rule the gate recompute injects into ``debris_exclusion.redecide``: ``metrics`` is the
    cell's stored ``debris_metrics`` and ``policy`` the :func:`policy` record stored beside it. It is
    :func:`classify` on one-element arrays and nothing else, with every threshold taken from the STORED
    record, because a verdict is re-derived by what judged it.

    ``None`` whenever the record cannot re-derive the verdict — and ``None`` is not ``False``, since
    ``False`` frees the cell and puts its Raman back in every statistic:

    * a metric in :data:`VERDICT_METRICS` is absent or ``None``. A driver that could not MEASURE an
      object's darkness stores NaN for ``p05_d`` and ``dark_frac_d``, which is a measurement ("unmeasured")
      and is judged exactly as :func:`classify` judges it — the size arm still applies;
    * the area is not finite: a NaN area switches the validated size arm off, so it is not a record;
    * a threshold is absent. It is never filled from this module: a record that quotes a default the
      verdict did not use is a false record, and re-deriving from it re-labels;
    * the record's ``rule`` is not :data:`RULE_ID`: this build implements one rule, not a later one.
    """
    if not metrics or not policy or policy.get("rule") != RULE_ID:
        return None
    if any(metrics.get(k) is None for k in VERDICT_METRICS):
        return None
    if any(policy.get(k) is None for k in _POLICY_TO_CLASSIFY):
        return None
    area = float(metrics["area_px"])
    if not np.isfinite(area):
        return None
    label = classify([area], [float(metrics["p05_d"])], [float(metrics["d_wall_px"])],
                     [float(metrics["dark_frac_d"])],
                     **{kw: policy[key] for key, kw in _POLICY_TO_CLASSIFY.items()})[0]
    return bool(label != "kept")


def policy(*, min_area_px=MIN_AREA_PX, dark_p05=DARK_P05, wall_margin_px=DARK_WALL_MARGIN_PX,
           large_area_px=LARGE_AREA_PX, large_dark_frac=LARGE_DARK_FRAC, remove_dark=True,
           pad_px=BACKGROUND_PAD_PX, um_per_px=None) -> dict:
    """The record stored beside every debris decision, so a later scale change re-derives rather than
    silently re-labels. ``um_per_px`` is the scale in force when the decision was made, if known.

    Every override either function takes is an override here too: every threshold :func:`classify`
    accepts, and ``pad_px``, the background ring :func:`object_features` accepts. The caller is meant to
    build ONE settings dict, hand each function the values it uses, and hand this function all of them. A
    record that quotes a module default while the verdict came from an override is a false record, and
    re-deriving from a false record re-labels. The ring is not a detail: it decides whether a crowded
    object is measured at all. ``DARK_PIXEL_RATIO``, ``BACKGROUND_FLOOR_FRAC``, ``MIN_BACKGROUND_SAMPLES``,
    ``MAX_BACKGROUND_SAMPLES`` and ``BACKGROUND_SAMPLE_SEED`` are quoted from the module because
    ``object_features`` reads them from there too; the last two choose which empty pixels the surface is
    fitted to, and a different choice moves the features.
    """
    return {"rule": RULE_ID, "min_area_px": int(min_area_px), "dark_p05": float(dark_p05),
            "dark_wall_margin_px": float(wall_margin_px),
            "large_area_px": int(large_area_px), "large_dark_frac": float(large_dark_frac),
            "dark_pixel_ratio": float(DARK_PIXEL_RATIO),
            "background_floor_frac": float(BACKGROUND_FLOOR_FRAC), "background_pad_px": int(pad_px),
            "min_background_samples": int(MIN_BACKGROUND_SAMPLES),
            "max_background_samples": int(MAX_BACKGROUND_SAMPLES),
            "background_sample_seed": int(BACKGROUND_SAMPLE_SEED), "remove_dark": bool(remove_dark),
            "validated_um_per_px": float(VALIDATED_UM_PER_PX),
            "um_per_px": None if um_per_px is None else float(um_per_px)}


def area_um2(area_px, um_per_px):
    """``area_px`` in µm^2 at ``um_per_px`` — for DISPLAY only. The rule itself never leaves pixels."""
    return np.asarray(area_px, dtype=float) * float(um_per_px) ** 2
