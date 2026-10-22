"""slide_bundle.py — write ONE coverslip's full, reopenable session bundle from a multi-coverslip slide.

The comparison record (``well_view.write_view_record``) is enough for the cross-well view, but for a
coverslip to be a standalone, reopenable well — showing its own cells and receiving its own Raman
results — it needs the same session ``.zip`` a normal single-well save writes. This builds that bundle
for a well cut from a slide, reusing the low-level writer ``session_io.write_session_zip``.

Two things make it a CROP well's bundle rather than a file well's, and both match what
``view_repair`` expects when it later cuts the well back out:

* **It carries the whole capture's bright field and EACH fluorescence colour's FILE**, not the crop,
  and the manifest records the CROP's shape so the loader knows what window to take. It also records
  the crop's ORIGIN, because the landmark pixels beside it are in the crop's own frame and nothing else
  in a bundle says which frame that is. Save Slide Wells (since 2026-09-21) keeps those files ONCE in
  the experiment folder and writes a REFERENCE to them per file (``shared=``, session schema 5, see
  :mod:`raman.session.shared_capture`); without ``shared`` the files are EMBEDDED, one member per
  colour (``fluorescence_<colour><ext>``, session schema 4) — the layout every well written before then
  has, which still opens exactly as it did.
* **It records the slide's landmarks and fitted pixel size**, so ``view_repair._calibration_ran``
  accepts the well's scale honestly — this is the first path that gives a slide-cut well a real
  calibration, and the guard exists because a bare ``pixel_size_um`` cannot be trusted without the
  landmarks that produced it.
"""
from __future__ import annotations

import csv as _csv
import io as _io
import json as _json
import os as _os

import numpy as np

from raman.core.landmarks import TARGET_ACCURACY_LIMIT_UM

_SCHEMA_VERSION = 4

#: The columns of ``mosaic_cells.csv``, named ONCE. Two writers produce this member — this module for a
#: slide-cut well's bundle, and the operator's File > Save Session in
#: ``raman.targeting.targeting_session`` — and each used to spell the header out for itself, so a column
#: added to one was silently absent from the other. Every reader is header-driven
#: (``csv.DictReader``: ``session_io._row_to_cell``, ``view_repair.bundle_cells``,
#: ``analysis.calibration.session_probe._cells_from_csv``), so appending a column here does not need a
#: session schema bump: an older build reads the columns it knows by name and ignores the rest.
CELL_COLUMNS = ("id", "x_px", "y_px", "area_px", "outline", "excluded", "excl_reason",
                "fl", "fl_raw", "provenance", "debris_metrics", "debris_policy", "flag", "nucleus")


def nucleus_column(cell) -> str:
    """The ``nucleus`` field the cells table stores for ``cell``: its own nucleus record
    (``raman.imaging.nucleus_link`` — centroid, area, outline, how many nuclei, and whether it is the
    segmenter's exact seed or derived from the nucleus mask) as compact JSON, or ``""`` for a cell with no
    nucleus. Added 2026-10-02 so a reopened session keeps which nucleus belongs to which cell; a table
    written before then has no such column, and the session load derives the link once from the saved
    nucleus mask instead."""
    from raman.imaging.nucleus_link import encode
    return encode(cell.get("nucleus"))


def debris_columns(cell) -> list:
    """``[debris_metrics, debris_policy]`` as the two JSON fields the cells table stores for ``cell``.

    The EVIDENCE a debris exclusion was made on: the per-cell metrics and the policy record that judged
    them (``debris_exclusion.mark``). Without them a reopened cell keeps ``excl_reason="debris"`` with
    nothing behind it, so ``debris_exclusion.redecide`` can only answer "cannot be re-derived" — the
    exclusion is kept, which is safe, but a later scale change can no longer re-derive the verdict, which
    is the whole reason the records are stored.

    Empty strings when a cell carries no verdict, which is almost every cell: two empty fields per kept
    cell is what these columns cost a table of thousands. ``NaN`` is written as ``NaN`` and read back as
    ``NaN`` by ``json``, and that is required rather than tolerated — an unmeasured darkness is a
    measurement, and the one that makes the size arm the only arm.
    """
    metrics, policy = cell.get("debris_metrics"), cell.get("debris_policy")
    return [_json.dumps(metrics) if metrics else "", _json.dumps(policy) if policy else ""]


def _cells_csv(cells) -> str:
    """The per-cell table as the CSV member a session bundle stores — the exact columns and encoding
    the live save writes, so ``view_repair.bundle_cells`` reads a slide-cut well's cells the same way
    it reads any other well's."""
    buf = _io.StringIO()
    w = _csv.writer(buf)
    w.writerow(list(CELL_COLUMNS))
    for c in cells:
        outline = c.get("outline")
        ol = _json.dumps([[round(float(px), 2), round(float(py), 2)] for px, py in outline]) \
            if outline else ""
        fl = _json.dumps(c.get("fl")) if c.get("fl") else ""
        fl_raw = _json.dumps(c.get("fl_raw")) if c.get("fl_raw") else ""
        w.writerow([c.get("id"), f"{float(c['x']):.1f}", f"{float(c['y']):.1f}",
                    int(c.get("area_px") or 0), ol,
                    "true" if c.get("excluded") else "false", c.get("excl_reason", ""),
                    fl, fl_raw, c.get("provenance", "auto"), *debris_columns(c), c.get("flag", ""),
                    nucleus_column(c)])
    return buf.getvalue()


def slide_fl_channels(fl) -> list:
    """The slide's fluorescence colours as a well bundle records them: one descriptor per PRESENT colour,
    in slot order (Blue, Green, Red).

    Each descriptor is ``{cid, slot, path, filename, name, mode, rot, offset, collapse, shape}``.
    ``path`` is the file to embed, or ``None`` when the colour has none to embed: a colour restored
    without its file (metadata only), or whose file is no longer on disk, still carries its name and
    provenance, because its readouts ride on the cells either way, but there are no bytes to copy.
    ``filename`` is the operator's ORIGINAL file name, not a scratch extract's.
    """
    from raman.imaging import fl_slots as _fls
    out = []
    for cid in _fls.present_cids(fl or {}):
        rec = _fls.channel(fl, cid) or {}
        plane = rec.get("plane")
        path = rec.get("path")
        embed = str(path) if plane is not None and path and _os.path.isfile(str(path)) else None
        offset = list(rec.get("offset") or [0, 0])[:2]
        out.append({
            "cid": cid,
            "slot": _fls.SLOT_BY_CID[cid].key,
            "path": embed,
            "filename": rec.get("orig_name") or (_os.path.basename(str(path)) if path else None),
            "name": str(rec.get("name") or ""),
            "mode": str(rec.get("mode") or "intensity"),
            "rot": int(rec.get("rot") or 0) % 4,
            "offset": [int(offset[0]), int(offset[1])],
            "collapse": str(rec.get("collapse") or "plane"),
            "shape": ([int(n) for n in np.asarray(plane).shape[:2]] if plane is not None else None),
        })
    return out


def crop_fl_state(fl, roi) -> dict:
    """One coverslip's fluorescence: every loaded colour's plane cut to ``roi`` (``(x, y, w, h)`` in
    parent pixels), every present colour's stain name, and the per-colour flat-field provenance, in the
    shape :func:`raman.session.well_view.write_view_record` reads.

    Each crop is a VIEW into the resident slide plane, never a copy; the record writer decimates each
    colour on its own, so writing N coverslips never holds a second full-resolution copy of any colour.
    """
    from raman.imaging import fl_slots as _fls
    from raman.session.well_source import apply_roi
    from raman.session.well_view import fl_state_from_planes
    fl = fl or {}
    planes = {cid: apply_roi(_fls.plane(fl, cid), roi) for cid in _fls.loaded_cids(fl)}
    names = {cid: str((_fls.channel(fl, cid) or {}).get("name") or "")
             for cid in _fls.present_cids(fl)}
    return fl_state_from_planes(planes, names=names, readout_flatfield=fl.get("readout_flatfield"))


#: What a slide-cut well's manifest states for the acquisition settings when the caller hands none in —
#: a caller with no Targeting window to read them from. Every key is STATED, never omitted: the restore
#: is unconditional (``_restore_params``), so a well that said nothing would be read as "keep whatever the
#: last-opened well held". Save Slide Wells always hands in the slide's own settings instead
#: (``targeting_session.acquisition_settings``), so these are not what an operator's wells open with.
_UNSTATED_ACQUISITION = {"blanks": 0, "points_per_cell": 1, "max_cells_per_well": 0,
                         "laser_power_mw": 0.0, "acq_objective": "", "acq_integration_s": 0.0,
                         "acq_accumulations": 1,
                         # The targeting accuracy limit (2026-10-21): stated at the default, as above.
                         "accuracy_limit_um": TARGET_ACCURACY_LIMIT_UM}


def _acquisition_block(acquisition) -> dict:
    """The manifest's acquisition keys: ``acquisition`` over :data:`_UNSTATED_ACQUISITION`. A key this
    manifest does not know is refused rather than written, so a misspelt setting cannot be carried
    into every well under a name no reader looks for."""
    given = dict(acquisition or {})
    unknown = sorted(set(given) - set(_UNSTATED_ACQUISITION))
    if unknown:
        raise ValueError(f"unknown acquisition setting(s) for a well bundle: {', '.join(unknown)}")
    return {**_UNSTATED_ACQUISITION, **given}


#: The imaging-provenance keys a slide-cut well inherits from its SLIDE, written into the manifest's
#: display block. ``targeting_session._restore_imaging_controls`` skips any key whose value is None, so
#: a bundle that stated none of these left the boxes at their construction defaults: Herb's 10x culture
#: array reopened, per well, as "Imaging objective: 20x (0.45)" with "Expected wells 18" against the
#: slide's 15. That is not merely cosmetic — the objective combo is wired to
#: ``targeting_display._on_imaging_scale_changed``, which rewrites ``image_um_per_px`` from the Keyence
#: formula, so an operator "correcting" a wrong label would replace the slide's MEASURED well-geometry
#: scale with a computed one and move every cell area in that well.
_IMAGING_KEYS = ("imaging_objective", "imaging_binning", "imaging_zoom", "slide_wells_expected")


def _imaging_block(imaging) -> dict:
    """The display block's imaging-provenance keys from ``imaging``
    (``targeting_session._imaging_controls_manifest``), the ones that are stated. A key this manifest
    does not know is refused rather than written, for the reason :func:`_acquisition_block` gives; a key
    whose value is None is left out, which the restore reads as "keep what the box holds"."""
    given = dict(imaging or {})
    unknown = sorted(set(given) - set(_IMAGING_KEYS))
    if unknown:
        raise ValueError(f"unknown imaging control(s) for a well bundle: {', '.join(unknown)}")
    return {k: v for k, v in given.items() if v is not None}


def states_placeholder_acquisition(manifest) -> bool:
    """Does this manifest hold :data:`_UNSTATED_ACQUISITION` in place of the slide's settings?

    True for a well cut from a slide (it records a ``crop_origin``) whose ``acq_objective`` is ``""``.
    Every well Save Slide Wells wrote before 2026-09-21 is one: the writer then stated these fixed
    placeholders for every well, and such a bundle keeps them until Save Slide Wells is pressed again. The
    objective is the tell because nothing else writes ``""`` there: File > Save records the objective
    combo's text, and that combo is not editable and holds only real objectives. A bundle with no
    ``acq_objective`` key at all predates the field and is not claimed."""
    return (isinstance(manifest, dict) and manifest.get("crop_origin") is not None
            and manifest.get("acq_objective") == _UNSTATED_ACQUISITION["acq_objective"])


def _well_circle_block(well_id, well_circle, crop_origin):
    """The manifest's ``slide_region_wells``: ``{well_id: circle}`` with the circle moved into the WELL's
    frame, or ``None`` for a well with no circle (a coverslip, which every reader takes as its rectangle).

    The circle is recorded in the SLIDE's pixels (``state["slide_region_wells"]``); the well's cells, its
    labels and its bright-field window are in its own. So the centre is moved by ``-crop_origin``, the
    same origin the cells were translated by, and a circle with no origin to move it by is refused, not
    written in the slide's frame. The radius and the fit record do not depend on the frame. Coerced
    through ``capture_split.normalize_well_shapes``, the one reader of this record, so an unreadable
    circle is dropped here exactly as it would be dropped on reopen."""
    if well_circle is None:
        return None
    if crop_origin is None:
        raise ValueError(
            "a well bundle that records its well circle needs crop_origin: the circle is measured in "
            "the slide's pixels and the well's cells in its own, so it has to be moved by the origin "
            "they were translated by. Pass crop_origin=(x, y), the well's roi origin in the capture.")
    from raman.session.capture_split import normalize_well_shapes
    shape = normalize_well_shapes({str(well_id): well_circle}).get(str(well_id))
    if shape is None:
        return None
    shape["cx"] -= float(crop_origin[0])
    shape["cy"] -= float(crop_origin[1])
    return {str(well_id): shape}


def _shared_block(ref, capture_id):
    """One file's manifest reference: where it is kept, relative to the experiment folder, its
    fingerprint and the capture it belongs to (:mod:`raman.session.shared_capture`)."""
    return {"path": str(ref["path"]), "sha256": str(ref["sha256"]), "size": int(ref["size"]),
            "capture": str(capture_id)}


def build_well_bundle_manifest(*, bf_filename, crop_hw, landmarks, um_per_px, crop_origin=None,
                               seg_params=None, fl_channels=(), readout_flatfield=None,
                               acquisition=None, well_id=None, well_circle=None,
                               image_um_per_px=None, image_um_per_px_source=None,
                               fit_um_per_px=None,
                               shared=None, imaging=None, well_diameter_mm=None) -> dict:
    """The manifest for a slide-cut well's bundle (session schema 4, or 5 with ``shared``). ``crop_hw``
    is the well's own ``(h, w)`` — recorded as ``bright_field.shape`` so the loader cuts the right
    window out of the capture; the landmarks and ``pixel_size_um`` are the slide's, so the calibration
    is the honest one.

    ``shared`` is ``{"capture": id, "bf": ref, "fl": {cid: ref}}`` (refs from
    :func:`raman.session.shared_capture.store`): the bright field, and each colour ``fl`` names, is then
    recorded as a reference to the experiment's kept copy (``stored_as`` None, a ``shared`` block, the
    file's own ``sha256``) instead of a member, and the manifest is stamped schema 5. A crop origin is
    required with it: the kept file is the whole capture, and without the origin no reader can say
    where the well is.

    ``fl_channels`` are :func:`slide_fl_channels` descriptors, each already given its member name as
    ``stored_as`` (``None`` for a colour with no file). One ``fluorescence_channels`` entry is written
    per colour with that colour's OWN flat-field provenance out of ``readout_flatfield``
    (``{cid: prov}``) and its stain name, so a reopened coverslip keeps every colour's readouts, names
    and provenance whether or not its file decodes. No legacy ``fluorescence`` block is written.
    ``sha256`` is filled per colour by ``write_session_zip``.

    ``acquisition`` is the slide's acquisition settings under the manifest's own keys
    (``targeting_session.acquisition_settings``: blanks, points per cell, the per-well sample size,
    laser power, objective, integration, accumulations), so a well opens with the settings its slide had
    when Save Slide Wells was pressed. ``None`` states :data:`_UNSTATED_ACQUISITION`.

    ``well_circle`` is this well's circle as the slide records it (slide pixels), written under
    ``well_id`` in the well's own frame (:func:`_well_circle_block`), so the debris rule's darkness arm
    has a wall to measure from inside the opened well. ``image_um_per_px`` / ``image_um_per_px_source``
    are the slide's MEASUREMENT scale and where it came from (a crop does not change µm/px), written
    beside ``pixel_size_um`` and never into it: ``pixel_size_um`` is the landmark fit, which the export
    interlocks read as a registration. Both are read back through ``image_scale.measurement_scale``.

    ``imaging`` is the slide's imaging provenance (:data:`_IMAGING_KEYS`) and ``well_diameter_mm`` the
    diameter stated for its wells, so an opened well shows what its SLIDE was imaged at rather than the
    app's construction defaults. Both are omitted when the caller does not know them, which the restore
    reads as "keep what the box holds".
    """
    if any((lm or {}).get("pixel") for lm in (landmarks or ())) and crop_origin is None:
        raise ValueError(
            "a well bundle that records landmark PIXELS needs crop_origin: a well cut from a slide "
            "stores its landmarks in its OWN frame, so the origin they are relative to has to be "
            "written beside them or a later reopen cannot tell that frame from the parent's. Pass "
            "crop_origin=(x, y) — the well's roi origin in the capture, which "
            "capture_split.write_slide_wells leaves in state['crop_origin'] — or crop_origin=(0, 0) "
            "for a bundle whose image IS the parent.")
    if shared is not None and crop_origin is None:
        raise ValueError("a well bundle that references the experiment's kept capture needs "
                         "crop_origin: the kept file is the whole capture, and the origin is the only "
                         "record of where in it this well is.")
    h, w = int(crop_hw[0]), int(crop_hw[1])
    from raman.imaging.image_scale import measurement_scale
    img_upp, img_src = measurement_scale({"image_um_per_px": image_um_per_px,
                                          "image_um_per_px_source": image_um_per_px_source})
    # The slide's fit as a MEASUREMENT. Defaults to `um_per_px`, which on this path IS the fit; passed
    # separately only where the two differ — a COMMITTED slide reopens with its registration stood down
    # (um_per_px None) and its measured pixel size intact, and a well cut from it must inherit the
    # measurement, not the absence of a registration.
    _fit_upp = um_per_px if fit_um_per_px is None else fit_um_per_px
    prov = readout_flatfield or {}
    fl_refs = (shared or {}).get("fl") or {}
    entries = []
    for ch in fl_channels:
        ref = fl_refs.get(ch["cid"])
        entry = {
            "cid": ch["cid"], "slot": ch["slot"], "filename": ch.get("filename"),
            "stored_as": None if ref else ch.get("stored_as"),
            "sha256": str(ref["sha256"]) if ref else None, "rot": int(ch.get("rot") or 0),
            "offset": list(ch.get("offset") or [0, 0]), "name": ch.get("name") or "",
            "mode": ch.get("mode") or "intensity", "collapse": ch.get("collapse") or "plane",
            "shape": ch.get("shape"),
            "readout_flatfield": (dict(prov.get(ch["cid"])) if prov.get(ch["cid"]) else None),
        }
        if ref:
            entry["shared"] = _shared_block(ref, shared["capture"])
        entries.append(entry)
    if shared is not None:
        from raman.session.shared_capture import REFERENCE_SCHEMA_VERSION
        bf_ref = shared["bf"]
        bright_field = {"filename": bf_filename, "stored_as": None, "sha256": str(bf_ref["sha256"]),
                        "shape": [h, w], "shared": _shared_block(bf_ref, shared["capture"])}
        schema = REFERENCE_SCHEMA_VERSION
    else:
        bright_field = {"filename": bf_filename, "stored_as": "bright_field.tif", "sha256": None,
                        "shape": [h, w]}
        schema = _SCHEMA_VERSION
    man = {
        "schema_version": schema,
        "app": "raman_cell_explorer.targeting_setup",
        "created": "",                                # stamped by the caller if it wants a timestamp
        "bright_field": bright_field,
        "landmarks": [{"label": lm.get("label"),
                       "pixel": (list(lm["pixel"]) if lm.get("pixel") else None),
                       "stage": (list(lm["stage"]) if lm.get("stage") else None),
                       "z": lm.get("z")} for lm in (landmarks or [])],
        "pixel_size_um": (float(um_per_px) if um_per_px is not None else None),
        # The SAME number under the key that unambiguously means "the landmark fit's µm/px". On this
        # path `pixel_size_um` already is the fit, but on an ordinary session save it is the hidden
        # pixel-size widget's placeholder, so one key meant two things and every reader had to guess —
        # which is how a rebuilt record came to be handed 0.363 as Herb's well A5's measured scale.
        # `manifest_scale` reads THIS key and nothing else.
        "fit_um_per_px": (float(_fit_upp) if _fit_upp is not None else None),
        # The origin the landmark PIXELS above are relative to, in the capture's full-resolution frame.
        # Not derivable from anything else in the bundle: bright_field.shape is the crop's SIZE, and the
        # roi origin lives in the experiment index (capture_split.assign_regions) and in the comparison
        # record (well_view.write_view_record), neither of which travels with a bundle.
        "crop_origin": ([float(crop_origin[0]), float(crop_origin[1])]
                        if crop_origin is not None else None),
        # This well's circle, in the well's own frame; None for a coverslip (a rectangle).
        "slide_region_wells": _well_circle_block(well_id, well_circle, crop_origin),
        # The slide's MEASUREMENT scale and its source. Not pixel_size_um, which is the landmark fit.
        "image_um_per_px": img_upp, "image_um_per_px_source": img_src,
        # The slide's acquisition settings, every key stated (see _UNSTATED_ACQUISITION).
        **_acquisition_block(acquisition),
        "focal_tile_um": 0, "output_csv": "", "avg_cell_diam_px": None,
        "seg_params": seg_params, "roi_source": "polygon", "scan": None,
        "fluorescence_channels": entries,
        "fl_gate_channel": None,
        "display": {"bf_visible": True, "fl_opacity": 70,
                    "fl_channels": {e["cid"]: {"visible": True, "bc": [0, 0]} for e in entries},
                    "bc": {"bf": [0, 0]}, "flatfield": False,
                    "flatfield_method": "local", "view_flip_h": False, "view_flip_v": False,
                    "view_rot": 0, "subtract_background": False,
                    # What the SLIDE was imaged at, so the opened well does not show the app's
                    # construction defaults instead (see _IMAGING_KEYS).
                    **_imaging_block(imaging)},
        "revision": 0, "sensor_placement": None,
        # Says this bundle is exactly what a cut of ``capture`` wrote. A session save builds its own
        # manifest and never carries this key, so a well opened and saved on its own since the cut
        # loses it — which is how Save Slide Wells tells a re-cuttable well from one holding work the
        # slide does not have (experiment_store.cut_capture_of).
        "slide_cut": ({"capture": str(shared["capture"])} if shared is not None else None),
    }
    # The well diameter the operator STATED for this slide, in millimetres — a TOP-LEVEL key on a real
    # session save (targeting_session), and the entry the wells' µm/px was derived from. Stated only
    # when the caller knows it: the restore reads a missing key as "keep what the entry holds", and a
    # cut well that stated nothing kept whatever the last-opened well had left there.
    if well_diameter_mm is not None:
        man["well_diameter_mm"] = float(well_diameter_mm)
    return man


def write_well_bundle(zip_path, *, bf_path, crop_hw, labels, cells, landmarks, um_per_px,
                      fit_um_per_px=None,
                      crop_origin=None, seg_params=None, fl_channels=(),
                      readout_flatfield=None, acquisition=None, well_id=None, well_circle=None,
                      image_um_per_px=None, image_um_per_px_source=None, shared=None,
                      bf_filename=None, imaging=None, well_diameter_mm=None) -> str:
    """Write one coverslip's full session bundle to ``zip_path`` and return the path.

    ``bf_path`` is the CAPTURE's bright field (the whole slide), and each ``fl_channels`` descriptor
    (:func:`slide_fl_channels`) names one colour's CAPTURE file. Without ``shared`` the bundle embeds
    them whole, as a crop well's bundle did before 2026-09-21, each colour as its own member
    ``fluorescence_<colour><ext>`` keeping the file's own extension. With ``shared`` —
    ``{"capture": id, "bf": ref, "fl": {cid: ref}}``, the experiment's kept copies
    (:func:`raman.session.shared_capture.store`) — nothing is embedded: the manifest references them
    (schema 5) and ``bf_path`` may be ``None``. ``bf_filename`` is the name the bright field shows as
    (the operator's original file name); it defaults to ``bf_path``'s basename.

    ``labels`` is the segmentation mask cropped to this well (region-local,
    carrying the well's cell ids). ``cells`` are the well's cells translated into its own frame.
    ``readout_flatfield`` is the slide's per-colour provenance ``{cid: prov}``. ``crop_origin`` is the
    well's roi origin in the capture — the frame its ``landmarks`` pixels are relative to; it is refused
    as missing when the landmarks carry pixels. ``acquisition`` is the slide's acquisition settings, and
    ``well_id`` / ``well_circle`` / ``image_um_per_px`` / ``image_um_per_px_source`` the well's circle and
    the slide's measurement scale (see :func:`build_well_bundle_manifest`).
    """
    from raman.session.session_io import write_session_zip
    fl_refs = (shared or {}).get("fl") or {}
    channels = []
    for ch in fl_channels or ():
        entry = dict(ch)
        path = entry.get("path")
        ext = (_os.path.splitext(str(path))[1] or ".tif") if path else ""
        embed = path and entry.get("cid") not in fl_refs
        entry["stored_as"] = f"fluorescence_{entry.get('slot')}{ext}" if embed else None
        channels.append(entry)
    manifest = build_well_bundle_manifest(
        bf_filename=bf_filename or _os.path.basename(str(bf_path)), crop_hw=crop_hw,
        landmarks=landmarks,
        um_per_px=um_per_px, fit_um_per_px=fit_um_per_px,
        crop_origin=crop_origin, seg_params=seg_params, fl_channels=channels,
        readout_flatfield=readout_flatfield, acquisition=acquisition, well_id=well_id,
        well_circle=well_circle, image_um_per_px=image_um_per_px,
        image_um_per_px_source=image_um_per_px_source, shared=shared, imaging=imaging,
        well_diameter_mm=well_diameter_mm)
    data = {
        "zip_path": str(zip_path), "manifest": manifest,
        "bf_path": None if shared is not None else str(bf_path), "bf_stored": "bright_field.tif",
        "fl_members": [{"cid": ch["cid"], "path": str(ch["path"]), "stored_as": ch["stored_as"]}
                       for ch in channels if ch.get("stored_as")],
        "labels": (np.ascontiguousarray(labels) if labels is not None else None),
        "mosaic_cells_csv": _cells_csv(cells),
    }
    write_session_zip(data)
    return str(zip_path)
