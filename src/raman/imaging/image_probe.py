"""image_probe.py — read an image's dimensions from its HEADER, without decoding it.

Used when images are attached to a well, so a fluorescence tiff whose dimensions do not match its
brightfield is rejected at the moment the mistake is made rather than surfacing much later as a
misaligned overlay or a per-cell readout sampled from the wrong pixels.

Header-only is the point: a brightfield mosaic here is ~800 Mpx, so decoding one to learn its width
would stall the dialog and burn a multi-GB transient to obtain two integers.
"""
from __future__ import annotations

import os

_TIFF_EXTS = (".tif", ".tiff")


def image_shape(path) -> tuple:
    """The image's array shape, read from metadata only.

    Returns the FULL shape — ``(H, W)`` for a single plane, ``(H, W, C)`` or ``(C, H, W)`` for a
    multichannel tiff. The channel axis is reported rather than silently dropped: which layout a file
    uses is the caller's question (:func:`raman.imaging.fl_channels.fl_fits_bf` answers it), and
    guessing here would hide a genuine size mismatch behind a plausible-looking pair of numbers.

    Raises whatever the underlying reader raises for a missing or unreadable file — never a guess.
    """
    path = str(path)
    if os.path.splitext(path)[1].lower() in _TIFF_EXTS:
        import tifffile
        with tifffile.TiffFile(path) as tf:
            return tuple(int(n) for n in tf.series[0].shape)
    # The brightfield picker also accepts .png/.bmp, so the probe cannot be tiff-only. Pillow reads
    # the header on open() and exposes (width, height) — transposed relative to array order.
    from PIL import Image
    prev = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = None          # a legitimate mosaic is far past the decompression-bomb cap
    try:
        with Image.open(path) as im:
            width, height = im.size
    finally:
        Image.MAX_IMAGE_PIXELS = prev
    return (int(height), int(width))
