"""imgdiff.py — compare two images, in numbers and in pictures a person or Claude can read.

This is the last word on whether an export matches its preview, so it must never read as equal when they are not: a
single changed pixel, a one pixel shift and a different size all have to show (design section 9.2).

Built from the prototype ``docs/zoom_figure/probes/harness/zf_imgdiff.py``, with what it read as nothing put right:
its numbers rounded a small difference to zero, its shrink dropped the rows left over from a whole number of blocks,
it compared two sizes on their common part alone, and it called a flat picture shifted by (-4, -4). Inputs are opened
read-only. No Qt.
"""
from __future__ import annotations

import math
import os

import numpy as np
from PIL import Image

#: The longest side of a picture written here, and of one the rig writes. The Read tool shows an image at about 2000 px
#: on its long side, so a longer picture loses pixels on the way to whoever is judging it.
LONG_SIDE = 1500

_SEARCH = 4                 # how far a shift is looked for, in whole pixels
_CROP = 1024                # the side of the crop it is looked for on
_GAP = 6                    # the grey column between the panels of a side by side
_TIFF_EXTS = {".tif", ".tiff"}
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _is_16_bit_png_with_more_than_gray(path: str) -> bool:
    """A PNG whose header says 16 bits, in gray with alpha, RGB or RGBA. Bytes 24 and 25 are its depth and color type."""
    with open(path, "rb") as fh:
        head = fh.read(26)
    return head[:8] == _PNG_SIGNATURE and head[24:26] in (b"\x10\x04", b"\x10\x02", b"\x10\x06")


def _load_16_bit_png(path: str) -> np.ndarray:
    """RGB or RGBA with every bit kept, by OpenCV, whose order is BGR. Through ``fromfile``, as it cannot open a path
    outside the system's code page. It reads gray with alpha as RGBA."""
    import cv2
    pixels = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
    if pixels is None:
        raise ValueError(f"could not read {path}")
    return cv2.cvtColor(pixels, cv2.COLOR_BGRA2RGBA if pixels.shape[2] == 4 else cv2.COLOR_BGR2RGB)


def _load(image) -> np.ndarray:
    """``image`` as an array: an array as it comes, or a file opened read-only, the first page of a TIFF.

    Pillow keeps 16 bits only for plain gray. It has no such mode with color, so it cuts those PNGs to 8 with no word
    said, and 1000 against 1010 read as equal (measured, Pillow 12.2.0). They go to OpenCV instead."""
    if isinstance(image, np.ndarray):
        return image
    path = os.fspath(image)
    if os.path.splitext(path)[1].lower() in _TIFF_EXTS:
        import tifffile
        with tifffile.TiffFile(path) as tf:
            return tf.pages[0].asarray()
    if _is_16_bit_png_with_more_than_gray(path):
        return _load_16_bit_png(path)
    prev = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = None           # an export at 600 dpi can be past the decompression-bomb cap
    try:
        with Image.open(path) as im:
            return np.array(im.convert({"LA": "RGBA", "P": "RGBA", "1": "L"}.get(im.mode, im.mode)))
    finally:
        Image.MAX_IMAGE_PIXELS = prev


def _full_scale(image: np.ndarray):
    """The largest value ``image``'s type can say: 255, 65535, or 1.0 for floats."""
    return np.iinfo(image.dtype).max if image.dtype.kind in "iu" else 1.0


def _same_channels(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Both as height by width by channels, with the same channels. A gray repeats, and an image with no alpha is
    opaque, so RGB against an opaque RGBA reads equal and against a translucent one does not."""
    def _rgb(x):
        if x.ndim == 2:
            x = x[..., None]
        return np.repeat(x, 3, axis=2) if x.shape[2] == 1 else x

    def _opaque(x):
        return np.dstack([x, np.full(x.shape[:2], _full_scale(x), x.dtype)])

    a, b = _rgb(a), _rgb(b)
    if (a.shape[2], b.shape[2]) == (3, 4):
        a = _opaque(a)
    elif (a.shape[2], b.shape[2]) == (4, 3):
        b = _opaque(b)
    return a, b


def _difference(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The absolute difference per channel, on a canvas the size of the larger image.

    A pixel only one of them has differs at full scale, whatever its value. Comparing only the common part would read
    max 0 for an export one row short of its preview, and a caller takes max 0 as equal."""
    small_ints = {a.dtype.kind, b.dtype.kind} <= {"i", "u"} and max(a.dtype.itemsize, b.dtype.itemsize) <= 2
    kind = np.int32 if small_ints else np.float64
    canvas = (max(a.shape[0], b.shape[0]), max(a.shape[1], b.shape[1]), a.shape[2])
    h, w = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1])
    d = np.full(canvas, max(_full_scale(a), _full_scale(b)), kind)
    d[:h, :w] = np.abs(a[:h, :w].astype(kind) - b[:h, :w].astype(kind))
    return d


def _best_shift(a: np.ndarray, b: np.ndarray) -> tuple[int, int]:
    """The whole-pixel shift ``(dx, dy)`` for which ``b(x + dx, y + dy) = a(x, y)``, by brute force on a's busiest crop.

    A tie goes to the smallest move: every shift of a flat picture matches equally, and that is no shift at all."""
    h, w = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1])
    ga = a[:h, :w, :3].astype(np.float32).mean(axis=2)
    gb = b[:h, :w, :3].astype(np.float32).mean(axis=2)
    search = min(_SEARCH, (min(h, w) - 1) // 3)
    if search == 0:
        return (0, 0)
    side = min(_CROP, h - 2 * search, w - 2 * search)
    stride = max(1, side // 2)
    _, x0, y0 = max(((float(ga[y:y + side:8, x:x + side:8].std()), x, y)
                     for y in range(search, h - side - search + 1, stride)
                     for x in range(search, w - side - search + 1, stride)), key=lambda crop: crop[0])
    ref = ga[y0:y0 + side, x0:x0 + side]
    cost = {(dx, dy): float(np.abs(ref - gb[y0 + dy:y0 + dy + side, x0 + dx:x0 + dx + side]).mean())
            for dy in range(-search, search + 1) for dx in range(-search, search + 1)}
    return min(cost, key=lambda shift: (cost[shift], abs(shift[0]) + abs(shift[1])))


def _shrink_by_max(per_pixel: np.ndarray, factor: int) -> np.ndarray:
    """Each block of ``factor`` by ``factor`` as its largest value, the last ones short where the size does not divide.
    So a single changed pixel survives, in any row."""
    rows = np.arange(0, per_pixel.shape[0], factor)
    cols = np.arange(0, per_pixel.shape[1], factor)
    return np.maximum.reduceat(np.maximum.reduceat(per_pixel, rows, axis=0), cols, axis=1)


def _heat(d: np.ndarray) -> np.ndarray:
    """Black where nothing changed, and any change at least dim red, so that a small one among big ones still shows."""
    v = d.astype(np.float32) / max(1.0, float(d.max()))
    v[(d > 0) & (v < 0.25)] = 0.25
    out = np.zeros(d.shape + (3,), np.uint8)
    out[..., 0] = (v * 255).astype(np.uint8)
    out[..., 1] = (np.clip(v * 2 - 1, 0, 1) * 255).astype(np.uint8)
    return out


def _panel(image: np.ndarray, canvas: tuple[int, int], top: float, factor: int) -> np.ndarray:
    """``image`` to look at: its RGB in 8 bits, on the common canvas, averaged down by ``factor``."""
    rgb = image[..., :3]
    if rgb.dtype != np.uint8:
        rgb = np.clip(rgb.astype(np.float32) / top * 255, 0, 255).astype(np.uint8)
    placed = np.zeros(canvas + (3,), np.uint8)
    placed[:rgb.shape[0], :rgb.shape[1]] = rgb
    return np.asarray(Image.fromarray(placed).reduce(factor))


def _write_pictures(a: np.ndarray, b: np.ndarray, per_pixel: np.ndarray, out_dir: str) -> tuple[str, str]:
    """``side_by_side.png`` (a, b and the difference) and ``difference.png``, each within :data:`LONG_SIDE`."""
    os.makedirs(out_dir, exist_ok=True)
    h, w = per_pixel.shape
    difference = os.path.join(out_dir, "difference.png")
    Image.fromarray(_heat(_shrink_by_max(per_pixel, math.ceil(max(h, w) / LONG_SIDE)))).save(difference)

    # Three panels and two gaps across. Less 3 because each panel can round up by one pixel.
    factor = max(math.ceil(h / LONG_SIDE), math.ceil(3 * w / (LONG_SIDE - 2 * _GAP - 3)))
    # One top for both, so that a brightness difference between them still shows. Only 16-bit and float images use it.
    top = 255.0 if a.dtype == b.dtype == np.uint8 else max(
        1.0, float(np.percentile(a[..., :3], 99.9)), float(np.percentile(b[..., :3], 99.9)))
    panels = [_panel(a, (h, w), top, factor), _panel(b, (h, w), top, factor), _heat(_shrink_by_max(per_pixel, factor))]
    gap = np.full((panels[0].shape[0], _GAP, 3), 128, np.uint8)
    side_by_side = os.path.join(out_dir, "side_by_side.png")
    Image.fromarray(np.hstack([panels[0], gap, panels[1], gap, panels[2]])).save(side_by_side)
    return side_by_side, difference


def compare(a, b, *, tol: int = 0, out_dir: str | None = None) -> dict:
    """How ``a`` differs from ``b``, each a path or an array.

    Returns ``max``, ``mean`` and ``rms`` of the absolute difference over all channels, unrounded, and ``pct_differing``
    and ``bbox`` ``(x, y, w, h)`` of the pixels differing by more than ``tol`` (``bbox`` is None if there are none).
    ``tol`` forgives only those two: ``max`` still says how big a forgiven change was. ``best_shift`` is ``(dx, dy)``
    with ``b(x + dx, y + dy) = a(x, y)``. ``same_shape`` is False if the sizes differ, and the pixels only one image has
    then count as differing at full scale. With ``out_dir``, ``side_by_side`` and ``difference`` are the paths of the
    pictures, otherwise None.
    """
    a, b = _same_channels(_load(a), _load(b))
    d = _difference(a, b)
    per_pixel = d.max(axis=2)
    differing = per_pixel > tol
    cols, rows = np.flatnonzero(differing.any(axis=0)), np.flatnonzero(differing.any(axis=1))
    bbox = None
    if cols.size:
        bbox = (int(cols[0]), int(rows[0]), int(cols[-1] - cols[0]) + 1, int(rows[-1] - rows[0]) + 1)
    side_by_side, difference = _write_pictures(a, b, per_pixel, out_dir) if out_dir is not None else (None, None)
    return {"max": d.max().item(), "mean": float(d.mean()),
            "rms": float(np.sqrt(np.square(d, dtype=np.float64).mean())),
            "pct_differing": float(differing.mean() * 100), "bbox": bbox, "best_shift": _best_shift(a, b),
            "same_shape": a.shape[:2] == b.shape[:2], "tol": tol,
            "side_by_side": side_by_side, "difference": difference}
