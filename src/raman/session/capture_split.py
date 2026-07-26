"""capture_split.py — register a shared multi-well capture and cut wells out of it. Pure: no Qt, no
I/O. See the multi-well design §9.

A **capture** is one image covering N wells, acquired deliberately in a single exposure so that those
wells' fluorescence is comparable by construction — one lamp, one gain, one instant. A **region** is
the rectangle of that capture belonging to one well.

Two invariants keep the comparability claim true, and everything here exists to hold them:

* **Regions are stored in the PARENT's full-resolution frame.** The operator draws on a view that is
  downsampled for speed, so :func:`display_to_parent` scales back. The illumination model fitted over
  the capture is indexed in parent pixels, and every crop is taken there; a region recorded in display
  pixels would cut the wrong part of the image and look up the wrong illumination.
* **Every well cut from one capture carries that capture's id.** That id IS the record that these
  wells were imaged together. It is stored, not remembered, so a later comparison can state whether
  two wells are comparable rather than assume it.
"""
from __future__ import annotations

import math
import uuid as _uuid

from raman.session.experiment import plate_well_ids, well_status


def register_capture(exp, *, bf: str, fl: str | None = None, um_per_px=None,
                     acquired_at=None, capture_id: str | None = None) -> str:
    """Record a shared multi-well capture on ``exp`` and return its id.

    The bright field is required — it defines the geometry every region is drawn against, and the
    segmentation of every well cut from it. Fluorescence is optional, as it is for a single well.
    """
    if not bf:
        raise ValueError("a capture needs a bright field image")
    cap_id = capture_id or f"cap_{_uuid.uuid4().hex[:8]}"
    exp.captures[cap_id] = {
        "bf": str(bf),
        "fl": str(fl) if fl else None,
        "um_per_px": um_per_px,
        "acquired_at": acquired_at,
    }
    return cap_id


def display_to_parent(roi, scale: float):
    """Scale a region drawn on a ``scale``x-downsampled view back to full parent pixels.

    The origin rounds DOWN and the far edge rounds UP, so a region never loses its boundary pixels:
    a cell sitting on the edge stays inside the well it was drawn into rather than being clipped out
    of both neighbours.
    """
    scale = float(scale)
    if not scale > 0:
        raise ValueError(f"scale must be positive, got {scale}")
    x, y, w, h = (float(v) for v in roi)
    x0 = math.floor(x * scale)
    y0 = math.floor(y * scale)
    x1 = math.ceil((x + w) * scale)
    y1 = math.ceil((y + h) * scale)
    return (int(x0), int(y0), int(x1 - x0), int(y1 - y0))


def region_size_notice(regions: dict) -> str | None:
    """A non-blocking notice when a capture's regions differ in size, else ``None``.

    Freely-sized regions are the DECISION (design D6): cells sitting off-centre or spreading unevenly
    is the normal case, and forcing one size would misframe wells to suit the comparison view. But
    unequal crops are not directly stackable, and any per-area normalisation then has to be explicit —
    so the operator is told, not stopped.
    """
    sizes = {(int(r[2]), int(r[3])) for r in regions.values()}
    if len(sizes) < 2:
        return None
    shown = ", ".join(f"{w}x{h}" for w, h in sorted(sizes))
    return (f"These regions are different sizes ({shown}). That is allowed — but they are not "
            f"directly stackable for a side-by-side view, and any per-area comparison has to account "
            f"for it.")


def assign_regions(exp, capture_id: str, regions: dict) -> None:
    """Point each well in ``regions`` at its rectangle of ``capture_id``.

    **All or nothing.** Every well and region is validated before anything is written: a partial
    assignment would leave some wells cut from the capture and others not, with no record of which
    half succeeded.

    A well that already holds measurements is REFUSED — re-pointing it at a raw region would orphan
    its segmentation and spectra behind an image source that knows nothing about them.
    """
    if capture_id not in (exp.captures or {}):
        raise ValueError(f"unknown capture {capture_id!r}")
    valid = set(plate_well_ids())
    checked = {}
    for well_id, roi in regions.items():
        if well_id not in valid:
            raise ValueError(f"{well_id!r} is not a 24-well plate id (A1..D6)")
        x, y, w, h = (int(v) for v in roi)
        if w <= 0 or h <= 0:
            raise ValueError(f"region for {well_id} has no area: {w}x{h}")
        existing = exp.wells.get(well_id)
        if existing is not None and well_status(existing) == "acquired":
            raise ValueError(
                f"well {well_id} already holds measurements — assigning it a region would orphan "
                f"them behind an image source that knows nothing about them")
        checked[well_id] = [x, y, w, h]

    for well_id, roi in checked.items():                    # validated: now commit
        handle = exp.ensure_well(well_id)
        handle.source = {"kind": "crop", "capture": str(capture_id), "roi": roi}
        handle.status = well_status(handle)
