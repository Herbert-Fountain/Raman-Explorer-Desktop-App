"""zoom_align.py — where a stain sits on its reference, by the app's own aligner, from two files.

No Qt and no napari. See docs/superpowers/specs/2026-11-03-zoom-figure-tab-design.md sections 7.4 and 8.3.

This is the one place in the tab that holds whole planes, because ``fl_autoalign.estimate_fl_offset`` needs two whole
2-D arrays of one shape. A plane is held in the file's own data type (the aligner takes float32 a tile at a time), so the
worst moment is three planes of uint16, the reference, the stain and its placed copy: a true peak of 764 MiB on P5 B1 and
468 on P4 F1. Nothing is kept once the numbers are out. There is no cancel: the aligner has no hook for one.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from raman.imaging.fl_autoalign import estimate_fl_offset
from raman.imaging.fl_channels import canvas_needs_confirmation, resample_fl_to_bf, size_difference_text, size_refusal_text
from raman.imaging.zoom_sources import FileChanged, _open_bytes, _page_of, _read_region, canvas_fit, identity


@dataclass(frozen=True)
class AlignResult:
    """What one measure found. ``offset`` is ``[dx, dy]`` in the ``shift_plane_to_bf`` convention: stain pixel (x, y)
    lands on reference pixel (x + dx, y + dy). ``ok`` False with an offset is a refusal keeping its best match, which
    Herb may still choose to try. ``offset`` None means nothing could be measured. The hashes say which two files these
    numbers belong to, so a result that arrives after a file changed can be dropped."""
    ok: bool
    offset: list | None
    inliers: int
    tiles: int
    precision_px: float | None
    at_limit: bool
    reason: str
    stain_sha: str
    dic_sha: str


def _hashed(ident):
    """``ident`` with its SHA-256, or :class:`FileChanged` if the file is no longer the one ``ident`` names."""
    if ident.sha256:
        return ident
    now = identity(ident.path, with_hash=True)
    if (now.size, now.mtime_ns) != (ident.size, ident.mtime_ns):
        raise FileChanged(ident.path)
    return now


def _size_refusal(bf_hw, stain_hw):
    if canvas_needs_confirmation(bf_hw, stain_hw):
        return f"The stain file is {size_difference_text(bf_hw, stain_hw)}, so it is placed only once you confirm it."
    return size_refusal_text("stain", bf_hw, stain_hw)


def _layout(ident):
    """``(H, W, samples, axes, dtype)`` of the picture in a file."""
    import tifffile
    with _open_bytes(ident) as fh, tifffile.TiffFile(fh) as tf:
        page, h, w, samples = _page_of(tf, ident.path)
        return h, w, samples, page.axes, page.dtype


def _read_plane(ident, plane, layout):
    """One whole plane, in the file's own data type and through the reader's batches, so a save can land during it and
    a changed file raises :class:`FileChanged`."""
    h, w, _, axes, dtype = layout
    out = np.empty((h, w), dtype)
    _read_region(out, ident, axes, plane, 0, 0, w, h)
    return out


def measure(dic, stain, plane, *, confirmed=False, window=None) -> AlignResult:
    """The offset of ``plane`` of the file ``stain`` on the first plane of the file ``dic``, each a ``FileIdentity``.

    Reads both planes whole, places the stain by the app's own rules (``fl_channels.resample_fl_to_bf``: pixel for
    pixel from the top left through ``_canvas_to_bf``, or resampled first if it is a lower-resolution copy), and frees
    them. ``confirmed`` is the operator's yes to a wider canvas. A size no rule takes is refused with no offset, and
    without reading the pixels. ``window``, ``(x, y, w, h)`` in reference pixels, measures only that part, for a crop
    well, whose whole capture is often refused where its own window is accepted.

    Raises :class:`FileChanged` if either file is no longer what its identity says, and OSError if one has gone. A file cut
    short raises none of those, so a caller saying a file is unavailable must catch more than OSError. ValueError, naming
    the file, if its directory or tile tables are lost: a Keyence file keeps them at its end, so nearly any cut does that.
    ``tifffile.TiffFileError`` if the directory is broken, the pixels run out, or the file is 0 or 1 bytes. ``struct.error``
    if it is 2 to 15 bytes. ValueError also on a plane the file does not have or a window outside the reference."""
    dic, stain = _hashed(dic), _hashed(stain)
    dic_layout, stain_layout = _layout(dic), _layout(stain)
    bf_hw, stain_hw = dic_layout[:2], stain_layout[:2]
    if plane is None or not 0 <= plane < stain_layout[2]:
        raise ValueError(f"{stain.path} has {stain_layout[2]} planes, so plane {plane} cannot be measured.")
    if window is not None and not (min(window[:2]) >= 0 and min(window[2:]) > 0 and window[0] + window[2] <= bf_hw[1]
                                   and window[1] + window[3] <= bf_hw[0]):
        raise ValueError(f"The window {window} is not inside the reference, {bf_hw[1]} x {bf_hw[0]} px.")
    if canvas_fit(bf_hw, stain_hw, confirmed=confirmed) is None:
        return AlignResult(False, None, 0, 0, None, False, _size_refusal(bf_hw, stain_hw), stain.sha256, dic.sha256)
    reference = _read_plane(dic, 0, dic_layout)
    placed = _read_plane(stain, plane, stain_layout)
    moved = resample_fl_to_bf(placed, bf_hw, canvas_confirmed=confirmed)
    if moved is not None:                                  # None: it already fits
        placed = moved
    del moved
    if window is not None:
        x, y, w, h = window
        reference, placed = reference[y:y + h, x:x + w], placed[y:y + h, x:x + w]
    r = estimate_fl_offset(reference, placed)
    return AlignResult(r["ok"], r["offset"], r["inliers"], r["tiles"], r.get("precision_px"), r["at_limit"], r["reason"],
                       stain.sha256, dic.sha256)
