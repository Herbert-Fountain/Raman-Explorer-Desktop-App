"""landmarks.py — pixel↔stage calibration landmarks (pure data helpers).

Generalizes the old fixed 4-grid-corner fiducial model to N arbitrary landmark
points. A landmark is a plain dict::

    {"label": str, "pixel": [x, y] | None, "stage": [x, y] | None}

``pixel`` is a bright-field image coordinate (col, row); ``stage`` is the WITec
stage position in µm (x, y). A landmark is *complete* (usable in the fit) only
when BOTH are filled. More well-spread complete landmarks make the least-squares
similarity fit better-conditioned, so this reduces coordinate error and lets the
calibration work even when a grid corner is missing.

No Qt, no I/O — unit-testable. The fit itself lives in landmark_fit.py /
registration.py and is unchanged; this module only prepares its inputs and
handles the session data model + legacy back-compat.
"""
from __future__ import annotations

import numpy as np

# The four grid corners remain the recommended, best-spread landmarks; they are
# now just the default labels rather than a hard requirement.
CORNER_LABELS = ["BOT-LEFT", "TOP-LEFT", "TOP-RIGHT", "BOT-RIGHT"]


def _coerce_pt(v):
    """Coerce a raw coordinate pair to ``[float, float]``, or ``None`` if it is
    missing or has any non-numeric / ``None`` component.

    Legacy sessions store a *blank* corner coordinate as ``[None, None]`` (the old
    UI always wrote both spin-box values, using ``None`` for an empty box), not as
    a bare ``None``. A plain ``v is not None`` check therefore isn't enough — it
    lets ``[None, None]`` through and ``float(None)`` raises. This treats any
    incomplete/garbage pair as unset so back-compat loading never crashes."""
    if v is None:
        return None
    try:
        return [float(v[0]), float(v[1])]
    except (TypeError, ValueError, IndexError):
        return None


def _coerce_z(v):
    """Coerce a raw focus-Z to float, or None if missing/non-numeric. Mirrors
    _coerce_pt so a garbage z never crashes session loading."""
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def default_corner_landmarks():
    """Four empty landmarks labelled as the grid corners (the common start)."""
    return [{"label": lbl, "pixel": None, "stage": None, "z": None}
            for lbl in CORNER_LABELS]


def complete_landmarks(landmarks):
    """The landmarks that have BOTH a pixel and a stage coordinate (in order)."""
    return [lm for lm in (landmarks or [])
            if lm.get("pixel") is not None and lm.get("stage") is not None]


def n_complete(landmarks):
    """How many landmarks are usable in the fit."""
    return len(complete_landmarks(landmarks))


def landmark_arrays(landmarks):
    """``(pixel (N,2), stage (N,2))`` float arrays over the COMPLETE landmarks, in
    order (N may be 0). Ready to hand to ``landmark_fit.fit_pixel_to_stage``."""
    comp = complete_landmarks(landmarks)
    pix = np.array([[float(lm["pixel"][0]), float(lm["pixel"][1])] for lm in comp],
                   dtype=float).reshape(-1, 2)
    stg = np.array([[float(lm["stage"][0]), float(lm["stage"][1])] for lm in comp],
                   dtype=float).reshape(-1, 2)
    return pix, stg


def corners_to_landmarks(corner_pixel_pts, stage_coords_um, labels=None):
    """Back-compat: build a landmark list from the legacy 4-corner session
    format. ``corner_pixel_pts`` is a slot list (``[x, y]`` or ``None`` per
    corner); ``stage_coords_um`` is a parallel list of ``[x, y]`` (or ``None``).
    Missing entries stay ``None`` so a session saved with a corner unset (or its
    coord blank) round-trips faithfully."""
    labels = labels or CORNER_LABELS
    cps = corner_pixel_pts or []
    stg = stage_coords_um or []
    n = max(len(cps), len(stg), len(labels))
    out = []
    for i in range(n):
        px = cps[i] if i < len(cps) else None
        st = stg[i] if i < len(stg) else None
        out.append({
            "label": labels[i] if i < len(labels) else f"P{i + 1}",
            "pixel": _coerce_pt(px),
            "stage": _coerce_pt(st),
            "z": None,
        })
    return out


def convex_hull_polygon(points):
    """Ordered ``(M, 2)`` vertices of the convex hull of the given ``(N, 2)``
    points, or ``None`` if there are fewer than 3 points or they're collinear
    (no area). Vertices do not repeat the first point. This is the calibration
    trust region: targets outside it would require extrapolating the fit, so the
    pipeline discards them. Pure geometry (scipy.spatial.ConvexHull)."""
    pts = np.asarray(points, dtype=float).reshape(-1, 2)
    if pts.shape[0] < 3:
        return None
    try:
        from scipy.spatial import ConvexHull
        hull = ConvexHull(pts)
        return pts[hull.vertices]
    except Exception:
        # scipy raises QhullError for collinear / degenerate inputs (no area).
        return None


def landmark_hull(landmarks):
    """Convex hull polygon of the COMPLETE landmarks' pixel coords, or None."""
    pix, _stage = landmark_arrays(landmarks)
    return convex_hull_polygon(pix)


def cells_inside_hull(cells, hull, fac=1.0):
    """Filter ``cells`` (each a dict with pixel centroid ``x``, ``y``) to those whose overview-space
    centroid ``(x/fac, y/fac)`` lies inside the convex-hull polygon ``hull`` — the "no targets beyond
    the outer landmarks" export rule (targets outside the fiducial hull would extrapolate the fit, so
    they are discarded). Returns ``(kept_cells, n_outside)``. ``hull is None`` or no cells -> all
    kept, 0 outside. ``fac`` is the overview downsample factor so the centroids live in the same
    space as the hull (which is built from ``_corner_pts()``).

    Extracted from the two identical inline copies in napari_explorer.main() (roadmap E1b)."""
    cells = list(cells or [])
    if hull is None or not cells:
        return cells, 0
    from matplotlib.path import Path as _Path
    hp = _Path([(float(v[0]), float(v[1])) for v in hull])
    ins = hp.contains_points(np.array([[c["x"] / fac, c["y"] / fac] for c in cells], dtype=float))
    kept = [c for c, ok in zip(cells, ins) if ok]
    return kept, int((~ins).sum())


def sanitize_landmarks(raw):
    """Coerce a loaded/serialized landmark list into the canonical shape (label
    str, pixel [x,y]|None, stage [x,y]|None), dropping malformed entries. Used
    when restoring a session's ``landmarks`` field."""
    out = []
    for lm in (raw or []):
        if not isinstance(lm, dict):
            continue
        out.append({
            "label": str(lm.get("label", "")) or f"P{len(out) + 1}",
            "pixel": _coerce_pt(lm.get("pixel")),
            "stage": _coerce_pt(lm.get("stage")),
            "z": _coerce_z(lm.get("z")),
        })
    return out


def z_complete_landmarks(landmarks):
    """Landmarks usable in the FOCUS-SURFACE fit: pixel AND stage AND z all set.
    (Stage is required because the surface is fit in stage-µm coords.)"""
    return [lm for lm in complete_landmarks(landmarks)
            if lm.get("z") is not None]


def landmark_xyz_arrays(landmarks):
    """``(xy_stage (N,2), z (N,))`` float arrays over the Z-complete landmarks, in
    order. Feed ``np.column_stack([xy_stage, z])`` to focus_surface.fit_focus_surface."""
    zc = z_complete_landmarks(landmarks)
    xy = np.array([[float(l["stage"][0]), float(l["stage"][1])] for l in zc],
                  dtype=float).reshape(-1, 2)
    z = np.array([float(l["z"]) for l in zc], dtype=float).reshape(-1)
    return xy, z


def landmarks_pixels_only(landmarks):
    """Return the landmarks with stage µm + focus Z reset to None, PIXEL kept — the safe-state-default a
    committed well enters on reopen (P1-1). The BF pixel positions are frozen with the cell masks and
    still valid; the stage coords + Z belong to the prior mount and must be re-measured after re-mount.
    Non-mutating (returns fresh dicts)."""
    return [{**lm, "stage": None, "z": None} for lm in (landmarks or [])]


def landmarks_shifted(landmarks, ox, oy):
    """Return COPIES of ``landmarks`` with every PIXEL coordinate moved into the frame whose origin is
    ``(ox, oy)`` (``pixel = [x - ox, y - oy]``), and ``label``, ``stage`` and ``z`` untouched. The
    nested ``pixel`` and ``stage`` lists are rebuilt too, not aliased, so a well's copy can be edited
    in place without moving the slide's own fiducial.

    The landmark sibling of ``raman.session.capture_split._translated_cell``. When one image's
    segmentation is cut into per-crop frames, the landmarks that calibrate it must be cut the same way:
    the fit maps pixel -> stage, and a constant offset between the landmarks and the cells is absorbed
    by the fit's TRANSLATION instead of appearing as residual, so a mismatched frame shifts every
    exported coordinate while the fit RMS stays 0.

    ``stage`` is a physical stage position and a crop does not move the stage, so it must not change;
    ``z`` is a focus height, likewise. A landmark with no placed pixel keeps ``None``.

    A pixel that falls OUTSIDE the crop is kept, negative or past the far edge. One slide's landmarks
    are shifted into every well's frame, so a landmark clicked in a neighbouring well is still a
    correctly placed constraint on the same global fit; dropping it would leave every well that holds
    no fiducial of its own with too few landmarks to fit at all."""
    out = []
    for lm in (landmarks or []):
        px = lm.get("pixel")
        shifted = {**lm, "pixel": ([float(px[0]) - float(ox), float(px[1]) - float(oy)]
                                   if px else None)}
        # The stage list is rebuilt as well, because ONE slide's landmark list is shifted into EVERY
        # well: sharing the list object would let a later in-place edit in one well move the slide's
        # own fiducial and every other well's copy of it. Rebuilt only when it is there, so a landmark
        # that arrived without a stage key keeps exactly the keys it arrived with.
        if shifted.get("stage"):
            shifted["stage"] = list(shifted["stage"])
        out.append(shifted)
    return out


def crop_origin_or_none(raw):
    """``(x, y)`` floats for a bundle's recorded crop origin, or ``None`` when it is absent or
    malformed, so a junk value read out of an old manifest is "unknown" rather than an exception in
    the middle of a session restore — the restore reads this ABOVE the try that swallows a malformed
    landmark record, because the origin has to be assigned on every path, so anything raised here
    would abort the cells, the gates, the flat-field and the display along with it.

    The shape is checked before :func:`_coerce_pt` rather than leaning on its exception set, which
    covers only TypeError/ValueError/IndexError: a manifest whose origin is a JSON object raises
    KeyError instead, and a bare ``"45"`` indexes happily and would be read as the real origin
    ``(4.0, 5.0)`` — the one value that switches the export's frame interlock off.

    Returns a TUPLE, unlike every other coordinate pair in this module, because this value is not a
    landmark field: it is ``state["crop_origin"]``, which its one producer — the slide split in
    ``capture_split.write_slide_wells`` — writes as a tuple of floats.
    ``(45.0, 5.0) == [45.0, 5.0]`` is False, so a restore that handed back the manifest's JSON list
    would make a freshly cut well and the same well reopened hold values that compare unequal — and
    the one representation is what lets a caller compare them at all. ``(0.0, 0.0)`` is a REAL origin
    (a well at the parent's top-left corner) and is distinct from ``None``: test with ``is not None``."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        return None
    pt = _coerce_pt(raw)
    return None if pt is None else (pt[0], pt[1])


def landmark_pixel_z_arrays(landmarks):
    """``(xy_pixel (N,2), z (N,))`` float arrays over the Z-complete landmarks, in order — the BF-PIXEL
    frame sibling of :func:`landmark_xyz_arrays`. Feed to ``height_map.HeightMap.fit_pixel_frame`` so
    the focus surface is anchored to the frozen pixel frame (and can be re-mapped through a re-visit's
    transform), not to re-mount-invalidated stage coordinates. Z-complete landmarks have pixel set."""
    zc = z_complete_landmarks(landmarks)
    px = np.array([[float(l["pixel"][0]), float(l["pixel"][1])] for l in zc],
                  dtype=float).reshape(-1, 2)
    z = np.array([float(l["z"]) for l in zc], dtype=float).reshape(-1)
    return px, z


# ---- Targeting accuracy instead of the landmark hull (2026-10-02) -----------------------------------------
#
# The pixel->stage map is ONE similarity transform for the whole image, so it extrapolates; what used to
# stop it was the rule that every cell outside the landmarks' convex hull is dropped. On the 40-landmark
# session of 2026-07-07 (Save_Session_21_Date_7_7_26.zip), fits on 3-12 CENTRAL landmarks predicted the
# other landmarks 5-7 mm away to a median 2.0-2.9 um and a worst 4.4-6.1 um — no worse than inside — so the
# hull is replaced by each cell's EXPECTED error, and a cell is held back only when that is too large.

#: The default radius (um) within which a target is expected to land with 95% confidence, above which a cell
#: is held back unless the operator includes it. The operator can set another in the Fit Accuracy panel
#: (Herb, 2026-10-21: "default set a >1 um rather than >10 um"); 5 um keeps 677 of the 722 cells of the six
#: passage-4 wells of 2026-10-20 and stays well inside a cell at 40x.
TARGET_ACCURACY_LIMIT_UM = 5.0
#: Per-axis error (um) of one point that no fit can show — clicking a landmark, reading the stage. It was
#: 2.0 um until 2026-10-21, which put the tightest reachable limit near 5 um whatever the fit; the fits of
#: 2026-10-20 scatter 0.3-0.9 um. With the exact small-sample factor and the doubled distance term below, a
#: 0.5 um floor keeps >= 95% of held-out landmarks inside their r95 (13 real landmark sets, 3-8 landmarks).
POINT_ERROR_FLOOR_UM = 0.5
#: The rule an AccuracyRegion applies, by the date it was adopted. A focal-band plan records it with its limit,
#: so a well reopened later is re-banded under the rule its bands were exported with.
ACCURACY_RULE = "2026-10-21"
#: The rule before: the large-sample factor 2.4477, a 2 um per-point floor and the single distance term, at a
#: fixed 10 um. Kept only for re-banding a round whose bands were exported under it, so its cells do not move.
LEGACY_ACCURACY_RULE = "2026-10-02"
LEGACY_ACCURACY_LIMIT_UM = 10.0
_LEGACY_FLOOR_UM = 2.0
_LEGACY_R95_2D = 2.4477


def r95_factor(n):
    """The 95% radius of a 2-D prediction, in units of the fit's per-axis scatter, for a similarity fit to
    ``n`` landmarks: ``sqrt(nu * (20 ** (2 / nu) - 1))`` with ``nu = 2n - 4`` degrees of freedom — the exact
    F(2, nu) quantile, because the scatter is itself estimated from the same few landmarks. 6.16 at three
    landmarks, 3.73 at four, 2.79 at eight, tending to 2.4477 (the chi-square value) with many. Infinite
    below three, where the fit has no scatter to estimate."""
    nu = 2 * int(n) - 4
    if nu <= 0:
        return float("inf")
    return float(np.sqrt(nu * (20.0 ** (2.0 / nu) - 1.0)))


class AccuracyRegion:
    """Where the landmark fit is trusted, as an expected-error radius per point instead of a hull.

    For a least-squares similarity fit to ``n`` landmarks with per-axis scatter ``sigma``, a target at
    pixel ``p`` lands within ``r95(p) = q(n) * sigma * sqrt(1 + 1/n + 2 |p - c|^2 / S)`` of where it is sent
    with ~95% confidence (``c`` the landmarks' centroid, ``S`` the sum of their squared distances from it;
    the "1 +" is the point's own error; ``q`` is :func:`r95_factor`). ``sigma`` is the fit's scatter on
    ``2n - 4`` degrees of freedom, floored at :data:`POINT_ERROR_FLOOR_UM`. The distance term is doubled
    because a similarity fit's rotation and scale errors both grow with distance; without it coverage beyond
    1.5 landmark radii fell to 92-93%. Validated 2026-10-21 on 13 real landmark sets (up to 300 random
    subsets of 3-8 landmarks each, every held-out landmark checked against its r95): 98.5, 97.7, 96.8, 96.6
    and 95.3% inside for 3, 4, 5, 6 and 8 landmarks.

    ``lm_px`` are the landmark pixels in the SAME space the cells are divided into (``x / fac``), as the
    hull was. ``include_all`` keeps every cell (the operator's override)."""

    def __init__(self, lm_px, rms_um, *, limit_um=TARGET_ACCURACY_LIMIT_UM, include_all=False,
                 rule=ACCURACY_RULE):
        self.lm_px = np.asarray(lm_px, dtype=float).reshape(-1, 2)
        n = len(self.lm_px)
        ssr = float(rms_um) ** 2 * n if rms_um is not None and np.isfinite(rms_um) else 0.0
        dof = 2 * n - 4
        self.rule = LEGACY_ACCURACY_RULE if rule == LEGACY_ACCURACY_RULE else ACCURACY_RULE
        _legacy = self.rule == LEGACY_ACCURACY_RULE
        self.sigma_um = max(np.sqrt(ssr / dof) if dof > 0 else 0.0,
                            _LEGACY_FLOOR_UM if _legacy else POINT_ERROR_FLOOR_UM)
        self.factor = _LEGACY_R95_2D if _legacy else r95_factor(n)
        self._dist_weight = 1.0 if _legacy else 2.0
        self.centroid = self.lm_px.mean(axis=0) if n else np.zeros(2)
        self.spread = float(((self.lm_px - self.centroid) ** 2).sum()) if n else 0.0
        self.limit_um = float(limit_um)
        self.include_all = bool(include_all)

    def expected_error_um(self, px):
        """95% expected targeting error (um) at each pixel of ``px`` (``(N, 2)``, landmark space)."""
        px = np.asarray(px, dtype=float).reshape(-1, 2)
        n = max(len(self.lm_px), 1)
        far = ((px - self.centroid) ** 2).sum(axis=1) / self.spread if self.spread > 0 else np.inf
        return self.factor * self.sigma_um * np.sqrt(1.0 + 1.0 / n + self._dist_weight * far)

    def filter_cells(self, cells, fac=1.0):
        """``(kept, n_held_back)``: the cells whose expected error is within :attr:`limit_um` — or all of
        them under ``include_all``. Same contract as :func:`cells_inside_hull`."""
        cells = list(cells or [])
        if not cells or self.include_all:
            return cells, 0
        err = self.expected_error_um([[c["x"] / fac, c["y"] / fac] for c in cells])
        ok = err <= self.limit_um
        return [c for c, k in zip(cells, ok) if k], int((~ok).sum())

    def beyond_limit(self, cells, fac=1.0):
        """The cells whose expected error is over :attr:`limit_um`, whether or not the operator chose to
        include them (``include_all``): what the limit holds back, to be stated and asked about."""
        cells = list(cells or [])
        if not cells:
            return []
        err = self.expected_error_um([[c["x"] / fac, c["y"] / fac] for c in cells])
        return [c for c, e in zip(cells, err) if e > self.limit_um]

    def radius_px(self):
        """Radius (landmark-space px) around :attr:`centroid` inside which the expected error is within
        the limit — the region is a disc. 0 when nowhere is (the limit is below :meth:`best_error_um`)."""
        n = max(len(self.lm_px), 1)
        k = ((self.limit_um / (self.factor * self.sigma_um)) ** 2 - 1.0 - 1.0 / n) / self._dist_weight
        return float(np.sqrt(k * self.spread)) if k > 0 and self.spread > 0 else 0.0

    def best_error_um(self):
        """The smallest expected error anywhere (um), at the landmarks' centroid: a limit below this keeps
        no cell, and only more landmarks (or a tighter fit) lower it."""
        n = max(len(self.lm_px), 1)
        return float(self.factor * self.sigma_um * np.sqrt(1.0 + 1.0 / n))

    def worst_error_um(self, cells, fac=1.0):
        """The largest expected error over ``cells`` (um), or None for no cells."""
        cells = list(cells or [])
        if not cells:
            return None
        return float(self.expected_error_um([[c["x"] / fac, c["y"] / fac] for c in cells]).max())
