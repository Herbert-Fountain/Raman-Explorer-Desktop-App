"""image_scale.py — recover the REAL micrometres-per-pixel of a microscopy image, so pixel
measurements become physical: the scale bar, the cell diameter that Cellpose is given, and cell area.

**A SCALE IS NOT A REGISTRATION, and conflating the two is a laser-safety bug.** A scale answers "how
many microns is one pixel" — a property of the optics and the file, which a re-mount does not change.
A registration answers "where is this pixel on the stage" — a property of the MOUNT, which a re-mount
destroys, and which only paired landmarks can re-establish. ``state["um_per_px"]`` is the REGISTRATION
scale and is read by four export interlocks as "is this mount registered"; a scale from any other
source belongs in ``state["image_um_per_px"]`` and is read back through :func:`measurement_scale`.
Writing a metadata scale into ``um_per_px`` would let a re-mounted slide export stage coordinates
built on the previous mount's fit (measured, 2026-09-07 — see the research notebook).

Four sources. :func:`measurement_scale` prefers the landmark fit, then whatever the loaders and the
panels wrote into ``image_um_per_px`` (sources 2–4, which share that one slot — each writer says which
of them it was, and the well-geometry writer in ``targeting_slide_regions`` states its own precedence
against a scale already standing there):

1. **A WITec landmark fit** (``abs(cal.transform.a)``) — the only source that is also a registration.
   It lives in ``state["um_per_px"]``, and its SCALE alone is kept a second time in
   ``state["fit_um_per_px"]`` (:func:`fit_scale`); the other two never occupy either. It is preferred
   not because it is
   necessarily the more accurate SCALE (a least-squares fit over 3–6 stage points has its own error,
   and source 2 below may well beat it) but because it is the operator's in-place measurement, and
   silently overriding it would substitute this code's assumption for their measurement — the same
   reasoning targeting_registration already applies when it WARNS about, rather than replaces, a
   fitted scale that disagrees with the locked one.

2. **The image's OWN embedded metadata** — authoritative and downsample-proof. BioTek Gen5 / Cytation
   TIFFs carry a ``<BTIImageMetaData>`` XML in the TIFF ImageDescription with the physical field size
   (``ImageWidthMicrons``) and the pixel dimensions. µm/px = ``ImageWidthMicrons / (image pixel width)``.
   Because both the micron span and the pixel count are read from the SAME image, this stays correct even
   when a montage was exported downsampled: the physical span is fixed, the pixel count shrinks, so the
   ratio grows to match (measured on real data: tiles 0.349 µm/px, the half-res stitched montage 0.698).

3. **The objective magnification** (a Keyence-style S₁₁ table) — a fallback for images with no embedded
   scale. µm/px = ``(S₁₁ = K/magnification) × binning / zoom × downsample``. The operator supplies the
   objective; binning/zoom/downsample default to 1.

4. **The slide's own moulded geometry** (:func:`well_geometry_um_per_px`) — for a slide of circular
   PDMS wells, the well diameter the operator states in millimetres over the diameter the detector
   measured in pixels. Measured on the image in hand, which source 3 is not: on both real well slides
   the 10× formula gives 0.755 µm/px where the fitted wells imply ~0.93.

WHY THE FIT HAS TWO SLOTS. ``um_per_px`` answers TWO questions at once — "how big is a pixel" and
"is this mount registered" — and the second answer has to be withdrawn without the first. A committed
well reopened runs ``targeting_export.apply_reopen_safe_state``, which sets ``um_per_px`` to None
because the re-mounted slide's pixel->stage map is unknown; that is correct and must stay. But it also
threw away the operator's MEASUREMENT of this image's pixel, so every cell area in that well silently
reverted to the objective's table value. Measured 2026-09-23 on well A5 of Herb's Doxo slide: 20
complete landmarks fit at 1.5182 um/px, the recorded scale was the objective's 0.754884, and every area
came out (1.5182/0.754884)^2 = 4.04x too small — including the debris rule's 450 um^2 floor, which
became 1821 um^2 and discarded 231 real objects. ``fit_um_per_px`` is that measurement and nothing
else: :func:`measurement_scale` reads it, NO export interlock does, and only a new bright field (a
different image) clears it. Unmounting a slide does not change how big a pixel is.

This is pure (regex, a division, and a dict read); the loaders call it and push the result into the
pixel-size widget and ``image_um_per_px``.
"""
from __future__ import annotations

import math
import re

#: The pixel-size widget's SHIPPED DEFAULT (µm/px). It is a placeholder, not a measurement of
#: anything — every existing session manifest carries it, and a scale bar drawn from it on
#: 2026-07-29 had to be withdrawn for exactly that reason. It is what a loader resets the widget to
#: when the new image supplies no scale of its own: an image with no scale must fall back to the
#: neutral default, never to the LAST image's number.
PIXEL_SIZE_DEFAULT_UM = 0.363

#: Provenance tags for a µm/px value. A measurement reported in µm must be able to say which of these
#: produced its scale — the whole content of the 2026-07-29 withdrawal is that a number whose origin
#: cannot be named is not evidence. ``PIXEL_SIZE_DEFAULT_UM`` is deliberately NOT one of these: it is a
#: placeholder, and a measurement must never be derived from it.
SCALE_SOURCE_FIT = "landmark_fit"          # paired landmarks: a scale AND a registration
SCALE_SOURCE_METADATA = "image_metadata"   # the file's own embedded physical field size
SCALE_SOURCE_OBJECTIVE = "objective"       # the operator's objective pick, via the S₁₁ table
SCALE_SOURCE_WELL_GEOMETRY = "well_geometry"   # a moulded well diameter over its measured one

#: How each source is named to the operator ("0.7549 µm/px, from the imaging objective you picked") —
#: one table, so every sentence that says where a scale came from says it the same way. Its keys are
#: also the TRUSTED sources: a scale that can name its origin. ``measurement_scale`` still returns a
#: value whose source was never recorded, but nothing may be derived through it as though it could.
SCALE_SOURCE_WORDS = {
    SCALE_SOURCE_FIT: "the landmark fit",
    SCALE_SOURCE_METADATA: "the image file's own metadata",
    SCALE_SOURCE_OBJECTIVE: "the imaging objective you picked",
    SCALE_SOURCE_WELL_GEOMETRY: "the well diameter you entered",
}

#: The sources that MEASURED this image's pixel: its own metadata, the wells' moulded diameter over the
#: diameter the detector measured, and the landmark fit. The objective pick is trusted (it can name its
#: origin) but not measured — it is the Keyence table's number for the lens, and on these exports it has
#: been the least trustworthy number in the chain: 0.755 µm/px on the 18-well slide, whose wells measure
#: ~0.93, 24% off. A size converted into pixels on the operator's behalf, such as the well slide's validated
#: cell diameter, is converted only at one of these.
MEASURED_SCALE_SOURCES = frozenset({SCALE_SOURCE_FIT, SCALE_SOURCE_METADATA, SCALE_SOURCE_WELL_GEOMETRY})

#: How far a landmark fit's scale may differ from the image's OWN scale before the app says so out loud,
#: as a fraction of the image scale (0.10 = 10%). A WARNING and never a block: which of the two is right
#: is not settled by this code. On A5 the two are 101.1% apart (1.5182 against 0.754884, an area factor
#: of 4.045, and the ratio 2.011 is consistent with the 2x save-time downsample this project has already
#: measured on Keyence exports); on the 18-well slide the wells-vs-objective disagreement is a genuine
#: 24%. So the sentence states BOTH numbers, names which one areas are using, and proceeds — the same
#: choice ``targeting_registration`` already makes when a fresh fit disagrees with the locked one.
SCALE_DISAGREEMENT_TOL = 0.10


def _positive(v):
    """``float(v)`` when it is a finite positive number, else None. A non-positive, non-finite or
    non-numeric scale is treated as ABSENT rather than propagated into an area: an infinite um/px would
    otherwise multiply every cell area into infinity silently."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def fit_scale(state):
    """The LANDMARK FIT's um/px — live registration or persisted measurement — or None.

    ``state["um_per_px"]`` while a fit stands in this session, else ``state["fit_um_per_px"]``, the same
    number kept as a MEASUREMENT after the registration it came from was stood down (see this module's
    header). Never the image's own scale and never the pixel-size widget's placeholder.

    This is what a RECORD of the fitted scale is written from (the session manifest, the comparison
    view record), so that one preference lives here and cannot drift between the writers."""
    if state is None:
        return None
    return _positive(state.get("um_per_px")) or _positive(state.get("fit_um_per_px"))


def measurement_scale(state):
    """The µm/px a MEASUREMENT may use and where it came from: ``(um_per_px, source)``.

    Returns ``(None, None)`` when no source has supplied a scale, which is what makes a cell area
    report honest ``px²`` instead of µm² at some other image's scale. Prefers the landmark fit
    (:func:`fit_scale`: ``state["um_per_px"]``, else the persisted ``state["fit_um_per_px"]``) because it
    measures the actual imaging path in place; falls back to the image's own scale
    (``state["image_um_per_px"]`` — file metadata or the objective pick). Both fit slots report
    :data:`SCALE_SOURCE_FIT`, because they hold the same measurement.

    **Do not use this to decide whether to export stage coordinates.** It answers "how big is a pixel",
    not "is this mount registered", and it deliberately returns a value in exactly the case the export
    interlocks must refuse: a re-mounted slide whose bright field still carries its own metadata. Those
    interlocks read ``state["um_per_px"]`` directly and must keep doing so.

    Takes any mapping (AppState or a plain dict), so a caller with a dict stand-in still works. A
    non-positive, non-finite or non-numeric scale is treated as absent rather than propagated into an
    area: an infinite µm/px would otherwise multiply every cell area into infinity silently, and this
    is the ONE preference rule, so the record side reading it must not need a guard of its own."""
    _pos = _positive
    if state is None:
        return None, None
    fit = fit_scale(state)
    if fit is not None:
        return fit, SCALE_SOURCE_FIT
    img = _pos(state.get("image_um_per_px"))
    if img is not None:
        # The source is reported EXACTLY as recorded, and stays None when nothing recorded it. Naming
        # an unrecorded origin "image_metadata" because that is the usual one would manufacture the
        # very provenance this split exists to protect; a caller that must print the source can say
        # so instead. A present value with a None source is still unambiguous — (None, None) is the
        # only "no scale" answer.
        return img, (state.get("image_um_per_px_source") or None)
    return None, None


def source_words(source):
    """How a µm/px's origin is NAMED to the operator, including when nothing recorded one.

    One sentence-building rule, so every line that says where a scale came from says it the same way —
    and so an unrecorded origin is said out loud rather than filled in with the usual one (see
    :func:`measurement_scale`)."""
    return SCALE_SOURCE_WORDS.get(source, "a source that was not recorded")


def scale_disagreement(state, tol=SCALE_DISAGREEMENT_TOL):
    """The numbers of a landmark fit that disagrees with the image's OWN scale by more than ``tol``.

    ``None`` when either scale is absent or the two agree within ``tol``; otherwise a dict of both
    numbers, both origins, the relative difference, the factor it puts on every AREA, and which scale is
    actually in force. Advisory: nothing here blocks anything, and nothing here overrides the operator's
    fit — which of the two is right is not settled by this code (see :data:`SCALE_DISAGREEMENT_TOL`).

    The comparison is against the IMAGE's scale, not against the placeholder, because the placeholder is
    not a measurement of anything and "the fit is 318% away from 0.363" would say nothing about the data.
    """
    if state is None:
        return None
    fit = fit_scale(state)
    img = _positive(state.get("image_um_per_px"))
    if fit is None or img is None:
        return None
    rel = (fit - img) / img
    if abs(rel) <= abs(float(tol)):
        return None
    in_force, in_force_source = measurement_scale(state)
    return {"fit": fit, "image": img,
            "image_source": state.get("image_um_per_px_source") or None,
            "rel": rel, "area_factor": (fit / img) ** 2, "tol": abs(float(tol)),
            "in_force": in_force, "in_force_source": in_force_source}


def scale_disagreement_sentence(state, tol=SCALE_DISAGREEMENT_TOL):
    """:func:`scale_disagreement` as ONE line for the operator, or None when there is nothing to say.

    States BOTH numbers, both origins, what the disagreement does to an AREA, and which scale the areas
    and the debris cutoffs are using — the line that would have caught A5's 4.04x in a second. It ends
    by saying that nothing is blocked, so the operator is not left hunting for a refusal that is not
    there, and it names the two things worth checking: a save-time downsample (the 2.011 ratio measured
    on A5) and the landmark stage coordinates."""
    d = scale_disagreement(state, tol)
    if d is None:
        return None
    return (f"WARNING: the landmark fit measures {d['fit']:.4f} µm/px, but this image's own scale is "
            f"{d['image']:.4f} µm/px, from {source_words(d['image_source'])} — "
            f"{d['rel'] * 100:+.1f}% apart (said above ±{d['tol'] * 100:.0f}%), so the same cell is "
            f"{d['area_factor']:.2f}x bigger in µm² under one than under the other. Every area in µm² "
            f"and the debris rule's µm² cutoffs are using {float(d['in_force']):.4f} µm/px, from "
            f"{source_words(d['in_force_source'])}. Nothing is blocked. Check whether this image was "
            f"saved at full resolution (a 2x save-time downsample gives exactly this ratio) and whether "
            f"the landmark stage coordinates are right.")


#: Keyence objective sheet: the base scaling S₁₁ (µm/px at zoom=1, no binning) is K/magnification for
#: every objective on the sheet (4×→1.88721, 10×→0.75488, 20×→0.37744, 40×→0.18872 — NA/type do not
#: change it). K is that shared constant.
KEYENCE_S11_K = 7.54884


def keyence_um_per_px(magnification, binning=1.0, zoom=1.0, downsample=1.0):
    """µm/px for a Keyence objective: ``(K/magnification) × binning / zoom × downsample``.

    ``downsample`` accounts for a save-time reduction (a montage exported below full resolution); leave
    it 1 for an image saved at 100%. Raises on a non-positive magnification/zoom."""
    mag = float(magnification)
    zoom = float(zoom)
    if mag <= 0 or zoom <= 0:
        raise ValueError("magnification and zoom must be positive")
    return (KEYENCE_S11_K / mag) * float(binning) / zoom * float(downsample)


def well_geometry_um_per_px(diameter_mm, diameter_px):
    """µm/px from a well's MOULDED diameter in mm over its MEASURED diameter in pixels.

    **The wells are a ruler.** Both real well slides carry no scale at all — no embedded metadata, no
    ``.ktf`` sidecar — and source 3 above is measurably wrong on them: the 10× objective formula gives
    0.755 µm/px where the fitted wells imply ~0.93. What those files DO carry is the moulded geometry of
    the slide itself: a 6 mm well, which ``well_detection`` fits to within ~1.6% of its diameter. The
    operator states the well size (they bought the slide), the detector measures it in pixels, and the
    ratio is a scale measured on the image in hand rather than looked up in a table.

    It is a SCALE and never a registration, so its place is ``image_um_per_px`` under
    :data:`SCALE_SOURCE_WELL_GEOMETRY`; see this module's header for why writing it into
    ``um_per_px`` would be a laser-safety bug.

    Raises ``ValueError`` on a non-positive or non-finite diameter either side — including a
    non-numeric one — rather than returning inf, 0 or NaN: this number multiplies every cell area on
    the slide and converts the debris rule's µm² cutoffs into pixels, so a typo in the well size has to
    stop here rather than silently rescale a published area."""
    def _pos(name, value):
        try:
            out = float(value)
        except (TypeError, ValueError):
            out = float("nan")
        if not (math.isfinite(out) and out > 0):
            raise ValueError(f"a well's {name} must be a positive number, not {value!r}; a scale "
                             f"derived from it would scale every cell area on the slide.")
        return out
    mm = _pos("moulded diameter in millimetres", diameter_mm)
    px = _pos("measured diameter in pixels", diameter_px)
    return mm * 1000.0 / px


def _xml_num(desc, tag):
    m = re.search(rf"<{tag}>([^<]*)</{tag}>", desc)
    if not m:
        return None
    try:
        return float(m.group(1))
    except (TypeError, ValueError):
        return None


def _xml_str(desc, tag):
    m = re.search(rf"<{tag}>([^<]*)</{tag}>", desc)
    return m.group(1).strip() if m else None


def scale_from_biotek(description, image_width_px, image_height_px=None):
    """µm/px from a BioTek Gen5 ImageDescription XML + the image's ACTUAL pixel dimensions.

    Returns ``{"um_per_px", "objective", "na", "binning", "source"}`` or ``None`` when the description is
    not BioTek metadata or lacks the physical field size. The pixel dimensions must be those of the SAME
    image the description came from (so a downsampled export is handled by construction). When both the
    width and height micron spans are present they are averaged (a cross-check on square pixels)."""
    if not description or "BTIImageMetaData" not in description:
        return None
    iw = _xml_num(description, "ImageWidthMicrons")
    ih = _xml_num(description, "ImageHeightMicrons")
    if iw is None or not image_width_px:
        return None
    umpp = iw / float(image_width_px)
    if ih is not None and image_height_px:
        umpp = (umpp + ih / float(image_height_px)) / 2.0
    return {"um_per_px": float(umpp),
            "objective": _xml_str(description, "DisplayedObjectiveSize"),
            "na": _xml_num(description, "NumericalAperture"),
            "binning": _xml_str(description, "Binning"),
            "source": "biotek_metadata"}


def read_tiff_description(path):
    """The TIFF ImageDescription string of ``path`` (page 0), or ``None`` if unreadable / absent."""
    try:
        import tifffile
        with tifffile.TiffFile(path) as t:
            return t.pages[0].tags["ImageDescription"].value
    except Exception:
        return None


def scale_from_tiff(path):
    """The embedded µm/px scale of a TIFF at ``path`` from its own metadata, or ``None``.

    Reads the physical field size AND the pixel dimensions from the same file, so the result is correct
    regardless of any downsample the export applied (and independent of any crop the app takes later —
    a crop does not change µm/px). Currently recognises BioTek Gen5 / Cytation metadata."""
    try:
        import tifffile
        with tifffile.TiffFile(path) as t:
            shape = t.series[0].shape
            try:
                desc = t.pages[0].tags["ImageDescription"].value
            except Exception:
                desc = None
    except Exception:
        return None
    if not shape or len(shape) < 2:
        return None
    h, w = int(shape[0]), int(shape[1])
    return scale_from_biotek(desc, w, h)
