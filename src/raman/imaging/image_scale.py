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

   **A fit measures the CAPTURE, not the well** (2026-09-23, Herb's decision: use the Raman measured
   coordinates for the pixel size wherever they exist). Every well cut from one capture is the same image
   at the same magnification, so a fit obtained in ANY well of it measures all of them; that number
   reaches a well with no fit of its own through ``state["capture_fit_um_per_px"]``
   (:func:`capture_fit_scale`), is preferred just below the well's own fit, and is reported under its OWN
   tag :data:`SCALE_SOURCE_CAPTURE_FIT` so a well with no landmarks never claims a fit. Only the
   MAGNITUDE travels — a capture's registration never does (the landmark pixels are well-local), which is
   what makes it safe.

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

#: What an operator can do about an image with no scale, for a line that refuses because of it. The last
#: sentence is there because the objective box ships at 40× and shows that with no scale in force, and
#: choosing the value it already shows emits nothing, so "pick the objective" alone sends an operator to a
#: box that appears to have been answered.
GIVE_A_SCALE_WORDS = ("Place landmarks, enter the well diameter or choose an imaging objective. The objective "
                      "the box shows now sets nothing until you change it.")

#: Provenance tags for a µm/px value. A measurement reported in µm must be able to say which of these
#: produced its scale — the whole content of the 2026-07-29 withdrawal is that a number whose origin
#: cannot be named is not evidence. ``PIXEL_SIZE_DEFAULT_UM`` is deliberately NOT one of these: it is a
#: placeholder, and a measurement must never be derived from it.
SCALE_SOURCE_FIT = "landmark_fit"          # paired landmarks: a scale AND a registration
SCALE_SOURCE_METADATA = "image_metadata"   # the file's own embedded physical field size
SCALE_SOURCE_OBJECTIVE = "objective"       # the operator's objective pick, via the S₁₁ table
SCALE_SOURCE_WELL_GEOMETRY = "well_geometry"   # a moulded well diameter over its measured one
#: A landmark fit measured in ANOTHER WELL OF THE SAME CAPTURE (see :func:`capture_fit_scale`). It is a
#: distinct tag on purpose: a well with no landmarks of its own that reported ``landmark_fit`` would be
#: making a false statement in the comparison table's provenance column, and ``view_repair`` deliberately
#: DISCARDS a stored source equal to ``landmark_fit`` — so a repaired record would lose the provenance and
#: keep the bare number, which is the 2026-07-28 mistake this whole split exists to prevent.
SCALE_SOURCE_CAPTURE_FIT = "capture_landmark_fit"

#: How each source is named to the operator ("0.7549 µm/px, from the imaging objective you picked") —
#: one table, so every sentence that says where a scale came from says it the same way. Its keys are
#: also the TRUSTED sources: a scale that can name its origin. ``measurement_scale`` still returns a
#: value whose source was never recorded, but nothing may be derived through it as though it could.
SCALE_SOURCE_WORDS = {
    SCALE_SOURCE_FIT: "the landmark fit",
    SCALE_SOURCE_CAPTURE_FIT: "the landmark fit measured in another well of this capture",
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
MEASURED_SCALE_SOURCES = frozenset({SCALE_SOURCE_FIT, SCALE_SOURCE_CAPTURE_FIT, SCALE_SOURCE_METADATA,
                                    SCALE_SOURCE_WELL_GEOMETRY})

#: How far a landmark fit's scale may differ from the image's OWN scale before the app says so out loud,
#: as a fraction of the image scale (0.10 = 10%). A WARNING and never a block: which of the two is right
#: is not settled by this code. On A5 the two are 101.1% apart (1.5182 against 0.754884, an area factor
#: of 4.045, and the ratio 2.011 is consistent with the 2x save-time downsample this project has already
#: measured on Keyence exports); on the 18-well slide the wells-vs-objective disagreement is a genuine
#: 24%. So the sentence states BOTH numbers, names which one areas are using, and proceeds — the same
#: choice ``targeting_registration`` already makes when a fresh fit disagrees with the locked one.
SCALE_DISAGREEMENT_TOL = 0.10

#: How far a well's OWN fit may differ from the fit recorded for its CAPTURE before the two are reported
#: as disagreeing, as a fraction (0.01 = 1%). Far tighter than :data:`SCALE_DISAGREEMENT_TOL` and measured
#: rather than picked: every well of a capture is the same image at the same magnification, so two honest
#: fits on it must agree to a fraction of a percent. On A5 the 20-landmark fit (1.518191) and a fit-free
#: control over all 190 landmark pairs (1.518461) agree to 0.018%, and the pairwise scale SD is 0.55% of
#: the scale. Beyond this the two numbers are REPORTED with both wells named and the well's own fit kept —
#: never averaged, and never silently resolved in favour of the newer or the lower-RMS one.
CAPTURE_FIT_AGREEMENT_TOL = 0.01

#: The state slots a CAPTURE-level measurement lives in: the scale, and the provenance of the well it was
#: measured in (:func:`remember_capture_fit`). A sibling of :data:`ImageState.fit_um_per_px` and, like it,
#: read by :func:`measurement_scale` and by NO export interlock — see :func:`capture_fit_scale`.
CAPTURE_FIT_KEY = "capture_fit_um_per_px"
CAPTURE_FIT_PROVENANCE_KEY = "capture_fit_provenance"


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


def capture_fit_scale(state):
    """The µm/px a landmark fit measured in ANOTHER WELL OF THIS CAPTURE, or None.

    **A fit measures the CAPTURE, not the well.** Every well cut from one capture is the same image at the
    same magnification — one exposure, one objective, one file, and the capture id IS that file's SHA-256 —
    so a crop cannot change µm/px and a fit obtained anywhere in the capture is a measurement of every
    well in it. Measured 2026-09-23 on Herb's Doxo slide: well A5's 20 paired landmarks fit at 1.518191
    µm/px while its 14 siblings carry four unpaired landmark rows each and reported the objective table's
    0.754884, so one plate table pooled square micrometres converted at two scales 2.011x apart.

    **Only the MAGNITUDE travels, never the map.** A5's landmark pixels are well-local ([137.8, 1635.2] in
    its own 3132x3132 crop, whose origin in the slide is [21132, 252]), so its pixel->stage transform is
    meaningless in A1's frame; ``abs(cal.transform.a)`` is the one frame-independent part of it, and it is
    all a capture-level scale carries. That is why this is safe, and why it belongs in a slot NO export
    interlock reads: an unregistered well's areas become measured while its coordinate export stays
    refused (:mod:`raman.session.capture_scale`, and ``targeting_export`` for the two refusals).

    Preferred BELOW the well's own fit (:func:`fit_scale`) and above the image's own scale."""
    if state is None:
        return None
    return _positive(state.get(CAPTURE_FIT_KEY))


def measured_fit_scale(state):
    """``(um_per_px, source)`` of the landmark fit that measures THIS image — its own, else its capture's.

    The one place the own-fit-beats-capture-fit preference is written, so the record side (a view record's
    ``um_per_px`` and its ``um_per_px_source``) and :func:`measurement_scale` cannot drift apart. Returns
    ``(None, None)`` when no fit anywhere measures this image."""
    own = fit_scale(state)
    if own is not None:
        return own, SCALE_SOURCE_FIT
    cap = capture_fit_scale(state)
    if cap is not None:
        return cap, SCALE_SOURCE_CAPTURE_FIT
    return None, None


def remember_capture_fit(state, detail):
    """Put the CAPTURE's measured scale (and where it was measured) into ``state`` — the ONE writer.

    ``detail`` is a believable capture-fit record (:func:`raman.session.capture_scale.capture_fit`) or
    None. Both slots are assigned UNCONDITIONALLY, so "assign only when there is one" cannot read as
    "keep the previously-open well's capture scale" — one AppState serves the whole run.

    It writes :data:`CAPTURE_FIT_KEY` and never ``um_per_px``: a capture-level number is a measurement,
    not a registration, and four export interlocks read ``um_per_px`` as "is this mount registered"."""
    if state is None:
        return
    state[CAPTURE_FIT_KEY] = None if detail is None else _positive(detail.get("um_per_px"))
    state[CAPTURE_FIT_PROVENANCE_KEY] = None if detail is None else dict(detail)


def capture_fit_words(prov):
    """A capture-measured scale's origin, named with the well it was measured in: "the landmark fit
    measured on well A5 of this capture (20 landmarks, RMS 2.19 µm)".

    Falls back to the plain table entry when the provenance is missing or unreadable, because the tag is
    still true — what would not be true is naming a well or a residual that is not on record."""
    if not isinstance(prov, dict):
        return SCALE_SOURCE_WORDS[SCALE_SOURCE_CAPTURE_FIT]
    where = prov.get("measured_in")
    if not where:
        return SCALE_SOURCE_WORDS[SCALE_SOURCE_CAPTURE_FIT]
    bits = []
    n = prov.get("n_landmarks")
    if n:
        bits.append(f"{int(n)} landmarks")
    rms = _positive(prov.get("rms_um"))
    if rms is not None:
        bits.append(f"RMS {rms:.2f} µm")
    said = f"the landmark fit measured on well {where} of this capture"
    return said + (f" ({', '.join(bits)})" if bits else "")


def in_force_words(state):
    """How the scale IN FORCE is named to the operator, capture provenance included.

    :func:`source_words` for every other origin; :func:`capture_fit_words` when the number was measured in
    another well of this capture, because "the landmark fit" said in a well that has no landmarks is the
    false statement the separate tag exists to prevent."""
    _, source = measurement_scale(state)
    if source == SCALE_SOURCE_CAPTURE_FIT:
        return capture_fit_words((state or {}).get(CAPTURE_FIT_PROVENANCE_KEY))
    return source_words(source)


def measurement_scale_of_record(um_per_px, image_um_per_px, source):
    """``(um_per_px, source)`` for a STORED record (a view record, a manifest) rather than a live state.

    A record keeps the FITTED scale in one field and names its origin in another, so the field alone
    cannot say whether that number was measured in this well or in a sibling of its capture. This routes
    it by the recorded origin and then asks :func:`measurement_scale`, so the stored record and the
    running app resolve the same preference through the same function."""
    fitted = _positive(um_per_px)
    is_capture = (source == SCALE_SOURCE_CAPTURE_FIT)
    return measurement_scale({
        "um_per_px": None if is_capture else fitted,
        CAPTURE_FIT_KEY: fitted if is_capture else None,
        "image_um_per_px": image_um_per_px,
        "image_um_per_px_source": (None if source == SCALE_SOURCE_FIT or is_capture else source)})


def measurement_scale(state):
    """The µm/px a MEASUREMENT may use and where it came from: ``(um_per_px, source)``.

    Returns ``(None, None)`` when no source has supplied a scale, which is what makes a cell area
    report honest ``px²`` instead of µm² at some other image's scale. Prefers the landmark fit
    (:func:`fit_scale`: ``state["um_per_px"]``, else the persisted ``state["fit_um_per_px"]``) because it
    measures the actual imaging path in place, then the fit measured in another well of the SAME CAPTURE
    (:func:`capture_fit_scale`, reported as :data:`SCALE_SOURCE_CAPTURE_FIT`); falls back to the image's
    own scale (``state["image_um_per_px"]`` — file metadata or the objective pick). Both own-fit slots
    report :data:`SCALE_SOURCE_FIT`, because they hold the same measurement.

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
    fit, fit_source = measured_fit_scale(state)
    if fit is not None:
        return fit, fit_source
    img = _pos(state.get("image_um_per_px"))
    if img is not None:
        # The source is reported EXACTLY as recorded, and stays None when nothing recorded it. Naming
        # an unrecorded origin "image_metadata" because that is the usual one would manufacture the
        # very provenance this split exists to protect; a caller that must print the source can say
        # so instead. A present value with a None source is still unambiguous — (None, None) is the
        # only "no scale" answer.
        return img, (state.get("image_um_per_px_source") or None)
    return None, None


def named_scale(state):
    """The µm/px a size in µm may be converted at on the operator's behalf, or None when there is none.

    :func:`measurement_scale`, provided that scale can name its origin. A value with no recorded origin
    cannot be told from :data:`PIXEL_SIZE_DEFAULT_UM`, so it is refused, by the rule
    :func:`raman.imaging.debris_filter.scale_provenance` and :func:`scale_bar_refusal` apply. The
    pixel-size widget is deliberately not an input: it holds that placeholder on any image with no scale."""
    upp, source = measurement_scale(state)
    return upp if source in SCALE_SOURCE_WORDS else None


def no_named_scale_reason(state):
    """Why :func:`named_scale` has nothing for this image, as a clause for the operator; None when it has."""
    upp, source = measurement_scale(state)
    if upp is None:
        return "this image has no pixel size in force"
    if source not in SCALE_SOURCE_WORDS:
        return f"the {upp:.4f} µm/px on this image cannot say where it came from"
    return None


def source_words(source):
    """How a µm/px's origin is NAMED to the operator, including when nothing recorded one.

    One sentence-building rule, so every line that says where a scale came from says it the same way —
    and so an unrecorded origin is said out loud rather than filled in with the usual one (see
    :func:`measurement_scale`)."""
    return SCALE_SOURCE_WORDS.get(source, "a source that was not recorded")


def scale_bar_refusal(state):
    """Why a bar must not be drawn over this image, as one sentence for the operator, or None when it may.

    A drawn bar is a claim a reader measures off the page, so it needs the scale in force, and that scale
    has to be able to name its origin. The pixel-size widget is deliberately not consulted: it holds
    :data:`PIXEL_SIZE_DEFAULT_UM` on any image with no scale, and a bar drawn from it is the 2026-07-29
    withdrawal again (and again on 2026-11-03: see the notebook). A value with no recorded origin is
    refused as well, by the rule :func:`raman.imaging.debris_filter.scale_provenance` already applies,
    because it cannot be told from that placeholder."""
    upp, source = measurement_scale(state)
    if upp is None:
        # The last sentence is there because the objective box ships at 40× and shows that with no scale in
        # force, and choosing the value it already shows emits nothing, so "pick the objective" alone sends
        # an operator to a box that appears to have been answered.
        return ("No scale bar: this image has no pixel size in force, and a bar drawn without one would be "
                "a fabricated measurement. It appears once you place landmarks, enter the well diameter or "
                "choose an imaging objective. The objective the box shows now sets nothing until you "
                "change it.")
    if source not in SCALE_SOURCE_WORDS:
        return (f"No scale bar: the {upp:.4f} µm/px on this image cannot say where it came from, so a bar "
                f"drawn from it could be a fabricated measurement. Place landmarks, enter the well diameter "
                f"or choose an imaging objective to give it a scale that can.")
    return None


def scale_disagreement(state, tol=SCALE_DISAGREEMENT_TOL):
    """The numbers of a landmark fit that disagrees with the image's OWN scale by more than ``tol``.

    ``None`` when either scale is absent or the two agree within ``tol``; otherwise a dict of both
    numbers, both origins, the relative difference, the factor it puts on every AREA, and which scale is
    actually in force. Advisory: nothing here blocks anything, and nothing here overrides the operator's
    fit — which of the two is right is not settled by this code (see :data:`SCALE_DISAGREEMENT_TOL`).

    The comparison is against the IMAGE's scale, not against the placeholder, because the placeholder is
    not a measurement of anything and "the fit is 318% away from 0.363" would say nothing about the data.

    The fit compared is the one IN FORCE (:func:`measured_fit_scale`), so under the 2026-09-23 rule this
    also fires in a well whose fit was measured elsewhere in its capture — all 15 wells of Herb's slide
    rather than A5 alone — and ``fit_words`` names which well it was measured in so those 14 do not assert
    a fit of their own.
    """
    if state is None:
        return None
    fit, fit_source = measured_fit_scale(state)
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
            "fit_source": fit_source,
            # WHOSE fit, in words. Under the 2026-09-23 rule the fit in force in a well with no landmarks
            # of its own is its CAPTURE's, and a sentence that said "the landmark fit" there would have 14
            # wells asserting a fit they do not have.
            "fit_words": (capture_fit_words(state.get(CAPTURE_FIT_PROVENANCE_KEY))
                          if fit_source == SCALE_SOURCE_CAPTURE_FIT else SCALE_SOURCE_WORDS[fit_source]),
            "in_force": in_force, "in_force_source": in_force_source,
            "in_force_words": in_force_words(state)}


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
    return (f"WARNING: {d['fit_words']} measures {d['fit']:.4f} µm/px, but this image's own scale is "
            f"{d['image']:.4f} µm/px, from {source_words(d['image_source'])} — "
            f"{d['rel'] * 100:+.1f}% apart (said above ±{d['tol'] * 100:.0f}%), so the same cell is "
            f"{d['area_factor']:.2f}x bigger in µm² under one than under the other. Every area in µm² "
            f"and the debris rule's µm² cutoffs are using {float(d['in_force']):.4f} µm/px, from "
            f"{d['in_force_words']}. Nothing is blocked. Check whether this image was "
            f"saved at full resolution (a 2x save-time downsample gives exactly this ratio) and whether "
            f"the landmark stage coordinates are right.")


def capture_fit_disagreement(state, tol=CAPTURE_FIT_AGREEMENT_TOL):
    """The numbers of a well's OWN fit that disagrees with the fit recorded for its CAPTURE, or None.

    ``{"own", "capture", "measured_in", "rel", "area_factor", "tol"}`` when the two differ by more than
    ``tol`` (:data:`CAPTURE_FIT_AGREEMENT_TOL`) and both exist. The well's own fit stays IN FORCE either
    way: the two are reported, never averaged and never silently resolved by recency or residual, because
    which of two fits of one capture is right is a measurement question and not this code's to settle."""
    if state is None:
        return None
    own, cap = fit_scale(state), capture_fit_scale(state)
    if own is None or cap is None:
        return None
    rel = (own - cap) / cap
    if abs(rel) <= abs(float(tol)):
        return None
    prov = state.get(CAPTURE_FIT_PROVENANCE_KEY) or {}
    return {"own": own, "capture": cap, "measured_in": prov.get("measured_in"), "rel": rel,
            "area_factor": (own / cap) ** 2, "tol": abs(float(tol)),
            "capture_words": capture_fit_words(prov)}


def capture_fit_disagreement_sentence(state, tol=CAPTURE_FIT_AGREEMENT_TOL):
    """:func:`capture_fit_disagreement` as ONE line, or None when there is nothing to say.

    States both numbers, which well the other one was measured in, what the difference does to an area,
    that this well's own fit is the one in force, and that nothing was averaged — so a reader cannot take
    the number they see for a blend of two measurements."""
    d = capture_fit_disagreement(state, tol)
    if d is None:
        return None
    return (f"WARNING: this well's own landmarks fit at {d['own']:.4f} µm/px, but {d['capture_words']} "
            f"measures {d['capture']:.4f} µm/px — {d['rel'] * 100:+.1f}% apart (said above "
            f"±{d['tol'] * 100:.0f}%), and every well of one capture is the same image at the same "
            f"magnification, so the two cannot both be right ({d['area_factor']:.2f}x on every area in "
            f"µm²). This well's OWN fit is in force; the two have NOT been averaged and neither has been "
            f"discarded. Check the stage coordinates of both wells' landmarks.")


def capture_fit_contest_words(prov):
    """"...and well B5 of this capture fits at 1.6000 µm/px, 16.8% away", or "" when nothing contradicts it.

    A capture's recorded fit carries the fits of the OTHER wells that disagree with it
    (``capture_scale.CONTESTED_KEY``), because a disagreement between two measurements of one image is a
    fact about the record and not an event that happened once. Every well reporting at the contested number
    is entitled to know, not only the well that lost."""
    rows = [r for r in ((prov or {}).get("contested") or []) if isinstance(r, dict)]
    kept = _positive((prov or {}).get("um_per_px"))
    said = []
    for row in rows:
        other = _positive(row.get("um_per_px"))
        if other is None or kept is None:
            continue
        said.append(f"well {row.get('measured_in')} of this capture fits at {other:.4f} µm/px, "
                    f"{(other - kept) / kept * 100:+.1f}% away")
    return "" if not said else (" ".join(said))


def capture_fit_contest_sentence(state):
    """The line every well of a CONTESTED capture is told, or None. One image, two measurements of it, and
    only the operator can tell which is right — so the number in force is named, the well that contradicts
    it is named, and it is said that nothing was averaged."""
    if state is None:
        return None
    prov = state.get(CAPTURE_FIT_PROVENANCE_KEY) or {}
    words = capture_fit_contest_words(prov)
    cap = _positive(prov.get("um_per_px"))
    if not words or cap is None:
        return None
    return (f"WARNING: the pixel size recorded for this capture is contested — it was measured on well "
            f"{prov.get('measured_in')} at {cap:.4f} µm/px, but {words}, and every well cut from one "
            f"capture is the same image at the same magnification, so they cannot both be right. The "
            f"recorded one is the better-supported fit (more landmarks, then the smaller residual); the "
            f"two have NOT been averaged and neither has been discarded. Check both wells' landmark stage "
            f"coordinates before trusting an area in µm² from this capture.")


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
