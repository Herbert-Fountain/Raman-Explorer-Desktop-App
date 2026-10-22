"""well_area.py — a well's MEASURED area, and the cells per cm² it gives. Qt-free; json, zipfile and numpy.

Herb, 2026-10-22: Cells/cm² is "the number of nuclei per area within the user defined well circle". So it
is calculated, not typed: the cells kept after exclusions — debris, cells outside the well circle and cells
with no nucleus are already excluded, so each kept cell has a nucleus inside the circle — divided by the
area of that well's circle. It replaced "live cells seeded per well ÷ 1.9 cm²", the growth area of one
24-well plate well, which was several-fold wrong for a 6 mm PDMS well. The seeded number stays a parameter
that can be recorded; it is no longer divided by anything.

**The scale is the landmark fit only** (Herb, 2026-10-22: "the well size is calculable from the WITec
coordinates"): the image's own pixel→stage fit, as :func:`raman.session.manifest_scale.manifest_fit_detail`
reads it from a saved bundle. With no fit there is no area, and the reason says so. The microscope
objective's nominal µm/px is NOT used: on this project it was once measured 2x off (a save-time downsample),
which is 4x in an area.

**A cached fact, the has_spectra pattern.** The circle and the fit are read from the well's saved bundle
(one small zip member, ``manifest.json``), and the result is kept in the experiment index beside the
bundle's ``{mtime, size}`` stamp (:mod:`raman.session.experiment_store`). A bundle saved again is measured
again; a bundle that is not on this PC keeps what was recorded.
"""
from __future__ import annotations

import json
import math
import os

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("well_area")

NO_CIRCLE = "no well circle was placed on its image"
NO_FIT = "its image has no landmark fit, so the circle cannot be measured in µm"


def _circle_of(manifest, well_id):
    """The well's circle from a manifest's ``slide_region_wells``: its own entry, else the ONLY circle (a
    one-well image's one circle is that well's, whatever it was first named), else None."""
    from raman.session.capture_split import normalize_well_shapes
    shapes = normalize_well_shapes((manifest or {}).get("slide_region_wells"))
    if str(well_id) in shapes:
        return shapes[str(well_id)]
    return next(iter(shapes.values())) if len(shapes) == 1 else None


def area_from_manifest(manifest, well_id) -> dict:
    """``{"cm2", "diameter_mm", "r_px", "um_per_px", "circle", "why"}`` for one well bundle's manifest.

    ``cm2`` is None when there is no area to give, and ``why`` then says why in a phrase that completes
    "No number: …"."""
    from raman.session.manifest_scale import manifest_fit_detail
    circle = _circle_of(manifest, well_id)
    if circle is None:
        return {"cm2": None, "why": NO_CIRCLE}
    fit = manifest_fit_detail(manifest)
    if not fit or not fit.get("um_per_px"):
        return {"cm2": None, "why": NO_FIT}
    upp = float(fit["um_per_px"])
    r_um = float(circle["r"]) * upp
    return {"cm2": math.pi * (r_um * 1e-4) ** 2, "diameter_mm": 2.0 * r_um / 1000.0,
            "r_px": float(circle["r"]), "um_per_px": upp,
            "circle": ("placed by hand" if circle.get("operator_edited")
                       else str(circle.get("detector") or "found")),
            "why": None}


def file_stamp(path):
    """``{"mtime", "size"}`` of a file, or None — the same stamp the index keeps beside ``has_spectra``."""
    try:
        st = os.stat(str(path))
    except OSError:
        return None
    return {"mtime": int(st.st_mtime), "size": int(st.st_size)}


def probe_well_area(bundle_path, well_id) -> "dict | None":
    """The measured area of the well saved at ``bundle_path``, stamped; None when the bundle cannot be read.

    None is "could not tell", not "no area": an unreadable file must not be recorded as a well with no
    circle, or the next good read would be skipped as already known."""
    import zipfile
    stamp = file_stamp(bundle_path)
    try:
        with zipfile.ZipFile(str(bundle_path)) as z:
            manifest = json.loads(z.read("manifest.json").decode("utf-8"))
    except Exception:
        _logger.debug("could not read the manifest of %r to measure its well", bundle_path, exc_info=True)
        return None
    if not isinstance(manifest, dict):
        return None
    return dict(area_from_manifest(manifest, well_id), stamp=stamp)


def kept_cells(view_path) -> "int | None":
    """How many cells the well's comparison record (``views/<id>.npz``) keeps after exclusions, or None
    when there is no readable record. Reads two small arrays; the thumbnails are not decompressed."""
    import numpy as np
    if not view_path or not os.path.isfile(str(view_path)):
        return None
    try:
        with np.load(str(view_path), allow_pickle=False) as z:
            n = int(np.asarray(z["fl"]).size) if "fl" in z.files else 0
            excluded = (np.asarray(z["excluded"], dtype=bool) if "excluded" in z.files
                        else np.zeros(n, dtype=bool))
    except Exception:
        _logger.debug("could not read the comparison record %r", view_path, exc_info=True)
        return None
    if excluded.size != n:
        excluded = np.zeros(n, dtype=bool)
    return int((~excluded).sum())


def density_words(n_kept, fact) -> tuple:
    """``(value, basis)`` for the Derived box: the number, and one line saying what it was divided from."""
    if not fact:
        return "—", ("Not measured: the well's circle is read from its file saved in this experiment, "
                     "and this well is not saved there yet.")
    if fact.get("cm2") is None:
        return "—", f"No number: {fact.get('why') or NO_CIRCLE}."
    if n_kept is None:
        return "—", ("No cell count yet: it is read from the well's comparison record, written when "
                     "you come back to the plate from the well.")
    cm2 = float(fact["cm2"])
    basis = (f"{n_kept:,} cells kept in the well circle ÷ {cm2:.3f} cm² (circle Ø "
             f"{float(fact.get('diameter_mm') or 0.0):.2f} mm, {fact.get('circle') or 'found'}; "
             f"landmark fit {float(fact.get('um_per_px') or 0.0):.4f} µm/px)")
    return f"{n_kept / cm2:,.0f}", basis
