"""slide_bundle.py — write ONE coverslip's full, reopenable session bundle from a multi-coverslip slide.

The comparison record (``well_view.write_view_record``) is enough for the cross-well view, but for a
coverslip to be a standalone, reopenable well — showing its own cells and receiving its own Raman
results — it needs the same session ``.zip`` a normal single-well save writes. This builds that bundle
for a well cut from a slide, reusing the low-level writer ``session_io.write_session_zip``.

Two things make it a CROP well's bundle rather than a file well's, and both match what
``view_repair`` expects when it later cuts the well back out:

* **It embeds the whole capture's bright field and EACH fluorescence colour's FILE**, not the crop — a
  crop well re-embeds the capture it was cut from, one member per colour (``fluorescence_<colour><ext>``,
  session schema 4), and the manifest records the CROP's shape so the loader knows what window to take.
  It also records the crop's ORIGIN, because the landmark pixels beside it are in the crop's own frame
  and nothing else in a bundle says which frame that is. The shared capture id is not here: it lives in
  the experiment index (the well's ``source``), set by
  :func:`raman.session.capture_split.assign_regions`.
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

_SCHEMA_VERSION = 4

#: The columns of ``mosaic_cells.csv``, named ONCE. Two writers produce this member — this module for a
#: slide-cut well's bundle, and the operator's File > Save Session in
#: ``raman.targeting.targeting_session`` — and each used to spell the header out for itself, so a column
#: added to one was silently absent from the other. Every reader is header-driven
#: (``csv.DictReader``: ``session_io._row_to_cell``, ``view_repair.bundle_cells``,
#: ``analysis.calibration.session_probe._cells_from_csv``), so appending a column here does not need a
#: session schema bump: an older build reads the columns it knows by name and ignores the rest.
CELL_COLUMNS = ("id", "x_px", "y_px", "area_px", "outline", "excluded", "excl_reason",
                "fl", "fl_raw", "provenance", "debris_metrics", "debris_policy")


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
                    fl, fl_raw, c.get("provenance", "auto"), *debris_columns(c)])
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
                         "acq_accumulations": 1}


def _acquisition_block(acquisition) -> dict:
    """The manifest's acquisition keys: ``acquisition`` over :data:`_UNSTATED_ACQUISITION`. A key this
    manifest does not know is refused rather than written, so a misspelt setting cannot be carried
    into every well under a name no reader looks for."""
    given = dict(acquisition or {})
    unknown = sorted(set(given) - set(_UNSTATED_ACQUISITION))
    if unknown:
        raise ValueError(f"unknown acquisition setting(s) for a well bundle: {', '.join(unknown)}")
    return {**_UNSTATED_ACQUISITION, **given}


def build_well_bundle_manifest(*, bf_filename, crop_hw, landmarks, um_per_px, crop_origin=None,
                               seg_params=None, fl_channels=(), readout_flatfield=None,
                               acquisition=None) -> dict:
    """The manifest for a slide-cut well's bundle (session schema 4). ``crop_hw`` is the well's own
    ``(h, w)`` — recorded as ``bright_field.shape`` so the loader cuts the right window out of the
    embedded capture; the landmarks and ``pixel_size_um`` are the slide's, so the calibration is the
    honest one.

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
    """
    if any((lm or {}).get("pixel") for lm in (landmarks or ())) and crop_origin is None:
        raise ValueError(
            "a well bundle that records landmark PIXELS needs crop_origin: a well cut from a slide "
            "stores its landmarks in its OWN frame, so the origin they are relative to has to be "
            "written beside them or a later reopen cannot tell that frame from the parent's. Pass "
            "crop_origin=(x, y) — the well's roi origin in the capture, which "
            "capture_split.write_slide_wells leaves in state['crop_origin'] — or crop_origin=(0, 0) "
            "for a bundle whose image IS the parent.")
    h, w = int(crop_hw[0]), int(crop_hw[1])
    prov = readout_flatfield or {}
    entries = [{
        "cid": ch["cid"], "slot": ch["slot"], "filename": ch.get("filename"),
        "stored_as": ch.get("stored_as"), "sha256": None, "rot": int(ch.get("rot") or 0),
        "offset": list(ch.get("offset") or [0, 0]), "name": ch.get("name") or "",
        "mode": ch.get("mode") or "intensity", "collapse": ch.get("collapse") or "plane",
        "shape": ch.get("shape"),
        "readout_flatfield": (dict(prov.get(ch["cid"])) if prov.get(ch["cid"]) else None),
    } for ch in fl_channels]
    return {
        "schema_version": _SCHEMA_VERSION,
        "app": "raman_cell_explorer.targeting_setup",
        "created": "",                                # stamped by the caller if it wants a timestamp
        "bright_field": {"filename": bf_filename, "stored_as": "bright_field.tif",
                         "sha256": None, "shape": [h, w]},
        "landmarks": [{"label": lm.get("label"),
                       "pixel": (list(lm["pixel"]) if lm.get("pixel") else None),
                       "stage": (list(lm["stage"]) if lm.get("stage") else None),
                       "z": lm.get("z")} for lm in (landmarks or [])],
        "pixel_size_um": (float(um_per_px) if um_per_px is not None else None),
        # The origin the landmark PIXELS above are relative to, in the capture's full-resolution frame.
        # Not derivable from anything else in the bundle: bright_field.shape is the crop's SIZE, and the
        # roi origin lives in the experiment index (capture_split.assign_regions) and in the comparison
        # record (well_view.write_view_record), neither of which travels with a bundle.
        "crop_origin": ([float(crop_origin[0]), float(crop_origin[1])]
                        if crop_origin is not None else None),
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
                    "view_rot": 0, "subtract_background": False},
        "revision": 0, "sensor_placement": None,
    }


def write_well_bundle(zip_path, *, bf_path, crop_hw, labels, cells, landmarks, um_per_px,
                      crop_origin=None, seg_params=None, fl_channels=(),
                      readout_flatfield=None, acquisition=None) -> str:
    """Write one coverslip's full session bundle to ``zip_path`` and return the path.

    ``bf_path`` is the CAPTURE's bright field (the whole slide), and each ``fl_channels`` descriptor
    (:func:`slide_fl_channels`) names one colour's CAPTURE file — the bundle embeds them whole, as a
    crop well's bundle does, each colour as its own member ``fluorescence_<colour><ext>`` keeping the
    file's own extension. ``labels`` is the segmentation mask cropped to this well (region-local,
    carrying the well's cell ids). ``cells`` are the well's cells translated into its own frame.
    ``readout_flatfield`` is the slide's per-colour provenance ``{cid: prov}``. ``crop_origin`` is the
    well's roi origin in the capture — the frame its ``landmarks`` pixels are relative to; it is refused
    as missing when the landmarks carry pixels. ``acquisition`` is the slide's acquisition settings
    (see :func:`build_well_bundle_manifest`).
    """
    from raman.session.session_io import write_session_zip
    channels = []
    for ch in fl_channels or ():
        entry = dict(ch)
        path = entry.get("path")
        ext = (_os.path.splitext(str(path))[1] or ".tif") if path else ""
        entry["stored_as"] = f"fluorescence_{entry.get('slot')}{ext}" if path else None
        channels.append(entry)
    manifest = build_well_bundle_manifest(
        bf_filename=_os.path.basename(str(bf_path)), crop_hw=crop_hw, landmarks=landmarks,
        um_per_px=um_per_px, crop_origin=crop_origin, seg_params=seg_params, fl_channels=channels,
        readout_flatfield=readout_flatfield, acquisition=acquisition)
    data = {
        "zip_path": str(zip_path), "manifest": manifest,
        "bf_path": str(bf_path), "bf_stored": "bright_field.tif",
        "fl_members": [{"cid": ch["cid"], "path": str(ch["path"]), "stored_as": ch["stored_as"]}
                       for ch in channels if ch.get("stored_as")],
        "labels": (np.ascontiguousarray(labels) if labels is not None else None),
        "mosaic_cells_csv": _cells_csv(cells),
    }
    write_session_zip(data)
    return str(zip_path)
