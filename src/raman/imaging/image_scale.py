"""image_scale.py — recover the REAL micrometres-per-pixel of a microscopy image, so pixel
measurements become physical: the scale bar, the cell diameter that Cellpose is given, and cell area.

Two sources, in order of trust:

1. **The image's OWN embedded metadata** — authoritative and downsample-proof. BioTek Gen5 / Cytation
   TIFFs carry a ``<BTIImageMetaData>`` XML in the TIFF ImageDescription with the physical field size
   (``ImageWidthMicrons``) and the pixel dimensions. µm/px = ``ImageWidthMicrons / (image pixel width)``.
   Because both the micron span and the pixel count are read from the SAME image, this stays correct even
   when a montage was exported downsampled: the physical span is fixed, the pixel count shrinks, so the
   ratio grows to match (measured on real data: tiles 0.349 µm/px, the half-res stitched montage 0.698).

2. **The objective magnification** (a Keyence-style S₁₁ table) — a fallback for images with no embedded
   scale. µm/px = ``(S₁₁ = K/magnification) × binning / zoom × downsample``. The operator supplies the
   objective; binning/zoom/downsample default to 1.

This is pure (regex + a division); the loaders call it and push the result into the pixel-size widget.
"""
from __future__ import annotations

import re

#: The pixel-size widget's SHIPPED DEFAULT (µm/px). It is a placeholder, not a measurement of
#: anything — every existing session manifest carries it, and a scale bar drawn from it on
#: 2026-07-29 had to be withdrawn for exactly that reason. It is what a loader resets the widget to
#: when the new image supplies no scale of its own: an image with no scale must fall back to the
#: neutral default, never to the LAST image's number.
PIXEL_SIZE_DEFAULT_UM = 0.363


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
