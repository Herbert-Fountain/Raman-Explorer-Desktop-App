"""Pure helpers for a single same-FOV multichannel fluorescence tiff overlaid on
the brightfield cells. No Qt / no global state — unit-testable. See
docs/superpowers/specs/2026-06-19-multichannel-fl-assignment-design.md."""
from __future__ import annotations

import numpy as np


def load_fl_stack(path):
    """Read a (possibly multichannel) FL tiff into a numpy array, raw layout."""
    import tifffile
    return np.asarray(tifffile.imread(str(path)))


def fl_fits_bf(bf_hw, fl_shape) -> bool:
    """Does an FL image of shape ``fl_shape`` belong to a BF of shape ``bf_hw``?

    Asked when images are attached to a well, BEFORE anything is recorded, so a mismatched pair is
    refused where the mistake was made. Deliberately mirrors :func:`as_channel_stack`'s layout rule
    rather than restating it loosely — an FL fits if it is exactly ``bf_hw``, or if removing exactly
    one axis leaves ``bf_hw`` **in order** (either channel layout).

    Order matters: an 800x600 FL against a 600x800 BF has the same pixel count in the wrong
    orientation, and accepting it would overlay the image transposed, sampling every per-cell readout
    from the wrong place.
    """
    try:
        h, w = int(bf_hw[0]), int(bf_hw[1])
        shape = tuple(int(n) for n in fl_shape)
    except (TypeError, ValueError, IndexError):
        return False
    if len(shape) == 2:
        return shape == (h, w)
    if len(shape) != 3:
        return False
    # Drop each axis in turn; the remaining pair must be (H, W) in that order.
    return any(shape[:ax] + shape[ax + 1:] == (h, w) for ax in range(3))


def _fl_spatial_dims(fl_shape):
    """The two spatial dims (fh, fw) of an FL array shape, dropping a channel axis (size <= 4). Returns
    None if it is not a 2-D image or a 3-D image with exactly one channel-sized axis."""
    shape = tuple(int(n) for n in fl_shape)
    if len(shape) == 2:
        return shape
    if len(shape) == 3:
        spatial = [n for n in shape if n > 4]
        if len(spatial) == 2:
            return (spatial[0], spatial[1])
    return None


def same_field_scale(bf_hw, fl_shape, *, tol=0.005, max_factor=8.0):
    """If an FL is the SAME FIELD OF VIEW as the BF at a uniform DIFFERENT resolution, return the linear
    scale factor from FL to BF (BF/FL, > 1 when the FL is lower-res); otherwise return None.

    The test is on the ASPECT RATIO, not exact size: two exports of one field come out a few pixels
    different and often at 1/k resolution (a Keyence "Full Scale" FL is 1/3 of the BF), so exact size
    never matches, yet the two spatial dims still scale to the BF's by the SAME factor. Both scale
    factors must agree within ``tol`` — a rotated or differently-shaped field disagrees and is left to
    be rejected — and the factor must be within ``[1/max_factor, max_factor]`` (a thumbnail is not a
    same-resolution copy).

    IMPORTANT LIMIT: this confirms the same SHAPE of view, NOT the same field. It cannot tell one field
    from another of proportional dimensions (every export of the same well is ~1/3, same aspect), so a
    caller that resamples on this basis MUST warn the operator to confirm the pair. That weakening is the
    deliberate trade for handling 1/3-resolution exports automatically instead of rejecting them — the
    old exact-size gate only ever caught a wrong same-experiment pair by a lucky few-pixel difference.
    """
    sp = _fl_spatial_dims(fl_shape)
    if sp is None:
        return None
    h, w = int(bf_hw[0]), int(bf_hw[1])
    fh, fw = sp
    if min(h, w, fh, fw) <= 0:
        return None
    sh, sw = h / fh, w / fw
    if abs(sh - sw) / min(sh, sw) > tol:              # different aspect ratio -> different/rotated field
        return None
    factor = (sh + sw) / 2.0
    if not (1.0 / max_factor <= factor <= max_factor):
        return None
    return factor


#: Largest relative size difference, per axis, treated as a different CANVAS of the same pixels rather
#: than a different resolution. No objective/export pair differs in resolution by under 2%, while two
#: exports of one stitched scan routinely differ by a few dozen pixels of stitch margin (Well A1 40x,
#: 2026-10-01: 11600x11535 vs 11544x11490 — a pure (-41, -40) px shift, no scale; see fl_autoalign).
CANVAS_TOL = 0.02
#: The largest per-axis difference the OPERATOR may confirm as the same well on a different canvas (Herb,
#: 2026-10-21: well D1's Hoechst export was 3.3% shorter than its DIC — a different stitch margin of the
#: same well). Between :data:`CANVAS_TOL` and this, the file is placed pixel-for-pixel only after "Place it
#: pixel-for-pixel and align it?"; beyond it, it is not this well's canvas and is refused.
CONFIRMED_CANVAS_TOL = 0.10


class CanvasNeedsConfirmation(ValueError):
    """A fluorescence file that is the bright field's pixel size on a canvas more than :data:`CANVAS_TOL` but
    at most :data:`CONFIRMED_CANVAS_TOL` different: placed only after the operator confirms it. ``text`` is
    :func:`size_difference_text`."""

    def __init__(self, bf_hw, fl_shape):
        self.bf_hw, self.fl_shape = tuple(bf_hw), tuple(fl_shape)
        self.text = size_difference_text(bf_hw, fl_shape)
        super().__init__(f"The fluorescence file is {self.text}, so it is placed only once you confirm it.")


class SizeRefused(ValueError):
    """A fluorescence file whose size does not fit the bright field by any rule, even confirmed."""

    def __init__(self, bf_hw, fl_shape):
        self.bf_hw, self.fl_shape = tuple(bf_hw), tuple(fl_shape)
        super().__init__(size_refusal_text("fluorescence", bf_hw, fl_shape)[len("The fluorescence "):])


def canvas_fits_bf(bf_hw, fl_shape, *, confirmed=False) -> bool:
    """True when the FL is the BF's pixel size on a slightly different canvas: not an exact fit, and each
    spatial dim within :data:`CANVAS_TOL` of the BF's (:data:`CONFIRMED_CANVAS_TOL` when ``confirmed``). Such
    a file is placed at its native pixels (cropped / zero-padded at the bottom and right), never stretched —
    stretching it applies a scale that is not there and leaves a misregistration that grows across the frame."""
    if fl_fits_bf(bf_hw, fl_shape):
        return False
    sp = _fl_spatial_dims(fl_shape)
    if sp is None:
        return False
    h, w = int(bf_hw[0]), int(bf_hw[1])
    if min(h, w) <= 0:
        return False
    tol = CONFIRMED_CANVAS_TOL if confirmed else CANVAS_TOL
    return abs(sp[0] / h - 1.0) <= tol and abs(sp[1] / w - 1.0) <= tol


def resolution_factor(bf_hw, fl_shape):
    """The factor by which an FL is a DIFFERENT-RESOLUTION copy of the bright field (:func:`same_field_scale`),
    or None. A uniform factor within :data:`CONFIRMED_CANVAS_TOL` of 1 is not one (review of 2026-10-21): no
    export pair differs in resolution by a few percent, but two exports of one well routinely differ by a few
    percent of stitch margin on BOTH axes — which has the bright field's aspect, and was stretched unasked."""
    factor = same_field_scale(bf_hw, fl_shape)
    if factor is None or abs(factor - 1.0) <= CONFIRMED_CANVAS_TOL:
        return None
    return factor


def canvas_valid_box(bf_hw, fl_shape, rot=0):
    """``(row0, row1, col0, col1)`` of the FILE's own pixels in a canvas-placed plane (:func:`_canvas_to_bf`),
    after the plane is turned ``rot`` quarter turns (:func:`rotate_stack`); None when the file covers the whole
    canvas. Outside it is padding, which no readout may take for fluorescence (review of 2026-10-21: a cell on
    the band a file is short of read 0, and one across its edge a diluted mean)."""
    sp = _fl_spatial_dims(fl_shape) or tuple(int(n) for n in fl_shape[:2])
    h, w = int(bf_hw[0]), int(bf_hw[1])
    vh, vw = min(h, int(sp[0])), min(w, int(sp[1]))
    if vh >= h and vw >= w:
        return None
    r0, r1, c0, c1, hh, ww = 0, vh, 0, vw, h, w
    for _ in range(int(rot) % 4):          # np.rot90, k=1: new[i, j] = old[j, ww - 1 - i]
        r0, r1, c0, c1, hh, ww = ww - c1, ww - c0, r0, r1, ww, hh
    return (int(r0), int(r1), int(c0), int(c1))


def quarter_turned(bf_hw, fl_shape) -> bool:
    """Is this file the bright field's size turned a quarter turn: it fits the TURNED bright field as an exact or
    automatic-canvas size, and the bright field as it is by neither? Then it is not a stitch margin to place
    pixel-for-pixel (review of 2026-10-21); a near-square image that fits both ways is taken as it is."""
    sp = _fl_spatial_dims(fl_shape) or tuple(int(n) for n in fl_shape[:2])
    turned = (int(bf_hw[1]), int(bf_hw[0]))
    fits_turned = fl_fits_bf(turned, sp) or canvas_fits_bf(turned, sp)
    fits_as_is = fl_fits_bf(bf_hw, sp) or canvas_fits_bf(bf_hw, sp)
    return bool(fits_turned and not fits_as_is)


def canvas_needs_confirmation(bf_hw, fl_shape) -> bool:
    """Does this file fit only as a CONFIRMED canvas — no automatic rule takes it, a confirmed one would — and is
    it not simply the bright field turned a quarter turn (:func:`quarter_turned`)?"""
    return (fl_size_fit(bf_hw, fl_shape) is None and canvas_fits_bf(bf_hw, fl_shape, confirmed=True)
            and not quarter_turned(bf_hw, fl_shape))


def fl_size_fit(bf_hw, fl_shape, *, canvas_confirmed=False):
    """How an FL of ``fl_shape`` is brought to the BF's size: ``"exact"`` (already fits), ``"canvas"``
    (:func:`canvas_fits_bf` — crop/pad, no scaling; also a wider canvas the operator confirmed), ``"resampled"``
    (:func:`same_field_scale` — a different-resolution copy, interpolated), or None (refused)."""
    if fl_fits_bf(bf_hw, fl_shape):
        return "exact"
    if canvas_fits_bf(bf_hw, fl_shape):
        return "canvas"
    if resolution_factor(bf_hw, fl_shape) is not None:
        return "resampled"
    if canvas_confirmed and canvas_fits_bf(bf_hw, fl_shape, confirmed=True):
        return "canvas"
    return None


def size_difference_text(bf_hw, fl_shape) -> str:
    """'58 x 83 px against the bright field's 60 x 84 px: 3.3% fewer rows and 1.2% fewer columns' — the real
    sizes and how far apart they are, for the operator."""
    sp = _fl_spatial_dims(fl_shape) or tuple(int(n) for n in fl_shape[:2])
    h, w = int(bf_hw[0]), int(bf_hw[1])
    out = f"{int(sp[0])} x {int(sp[1])} px against the bright field's {h} x {w} px"
    parts = []
    for n, ref, what in ((sp[0], h, "rows"), (sp[1], w, "columns")):
        pct = (n / ref - 1.0) * 100.0 if ref else 0.0
        if f"{abs(pct):.1f}" != "0.0":
            parts.append(f"{abs(pct):.1f}% {'fewer' if pct < 0 else 'more'} {what}")
    return out + (": " + " and ".join(parts) if parts else "")


def size_refusal_text(label, bf_hw, fl_shape) -> str:
    """Why a fluorescence file was refused, with its real sizes (Herb, 2026-10-21: the old text said the two
    must be 'the same field of view' and suggested the rotate control for a file that was neither)."""
    if quarter_turned(bf_hw, fl_shape):
        # Not "rotate it with the rotate control": that turns a LOADED colour, and this file was not loaded.
        return (f"The {label} file is {size_difference_text(bf_hw, fl_shape)}: it is the bright field's size "
                f"turned a quarter turn, so it was not loaded. Export it in the bright field's orientation, then "
                f"add it again.")
    return (f"The {label} file is {size_difference_text(bf_hw, fl_shape)}. That is more than a different "
            f"stitch margin of the same well (up to {CONFIRMED_CANVAS_TOL:.0%} on each side) and not the same "
            f"image at another resolution, so it was not loaded. Check that it is this well's file.")


def _canvas_to_bf(arr, bf_hw):
    """``arr`` placed on the BF's (H, W) canvas at its own pixel size, top-left anchored: pixel (0, 0)
    stays (0, 0); extra rows/columns at the bottom/right are cropped, missing ones are zero. Channel
    layout preserved. Any residual shift is the alignment offset's job (fl_autoalign)."""
    import numpy as np
    h, w = int(bf_hw[0]), int(bf_hw[1])
    if arr.ndim == 2:
        out = np.zeros((h, w), dtype=arr.dtype)
        hh, ww = min(h, arr.shape[0]), min(w, arr.shape[1])
        out[:hh, :ww] = arr[:hh, :ww]
        return out
    ch = next(i for i, n in enumerate(arr.shape) if int(n) <= 4)   # the channel axis (RGB/RGBA)
    moved = np.moveaxis(arr, ch, -1)
    out = np.zeros((h, w, moved.shape[2]), dtype=arr.dtype)
    hh, ww = min(h, moved.shape[0]), min(w, moved.shape[1])
    out[:hh, :ww] = moved[:hh, :ww]
    return np.moveaxis(out, -1, ch)


def resample_fl_to_bf(arr, bf_hw, *, canvas_confirmed=False):
    """Return ``arr`` brought to the BF's EXACT (H, W) when it does not already fit, else None — the
    caller keeps ``arr`` and lets the exact-size validation accept or reject it:

    * a few-percent size difference (:func:`canvas_fits_bf`) is a different CANVAS: placed at native
      pixels by :func:`_canvas_to_bf`, no interpolation (since 2026-10-01; it used to be stretched);
    * a same-field, different-resolution copy (per :func:`same_field_scale`) is resized. Channel layout is
      preserved; a per-channel cubic resize (the FL is typically upscaled from a reduced export) keeps
      peak memory to one plane over the full-size buffer rather than letting the interpolator hold every
      channel at once.

    See the LIMIT in :func:`same_field_scale`: same shape is not proof of same field, so a caller MUST
    warn when this returns a refitted array (:func:`fl_size_fit` says which kind)."""
    import numpy as np
    arr = np.asarray(arr)
    if fl_fits_bf(bf_hw, arr.shape):
        return None                                   # already the right size — nothing to do
    if canvas_fits_bf(bf_hw, arr.shape):
        return _canvas_to_bf(arr, bf_hw)
    if resolution_factor(bf_hw, arr.shape) is None:
        if canvas_confirmed and canvas_fits_bf(bf_hw, arr.shape, confirmed=True):
            return _canvas_to_bf(arr, bf_hw)          # a wider canvas the operator confirmed (2026-10-21)
        return None                                   # not a same-field copy — let it be rejected
    import cv2
    h, w = int(bf_hw[0]), int(bf_hw[1])
    if arr.ndim == 2:
        return cv2.resize(np.ascontiguousarray(arr), (w, h), interpolation=cv2.INTER_CUBIC)
    ch = next(i for i, n in enumerate(arr.shape) if int(n) <= 4)   # the channel axis (RGB/RGBA)
    moved = np.moveaxis(arr, ch, -1)                  # (fh, fw, C)
    out = np.empty((h, w, moved.shape[2]), dtype=arr.dtype)
    for c in range(moved.shape[2]):                   # per-channel to bound peak memory on ~gigapixel FL
        out[..., c] = cv2.resize(np.ascontiguousarray(moved[..., c]), (w, h),
                                 interpolation=cv2.INTER_CUBIC)
    return np.moveaxis(out, -1, ch)


def as_channel_stack(arr, bf_hw):
    """Normalize `arr` to channels-first (N, H, W). The channel axis is the one
    whose size is not in the BF spatial dims; the other two are (H, W). A 2-D
    input becomes (1, H, W). Raises if the layout can't be resolved.

    Returns a VIEW (np.moveaxis), never a copy — the real FL tiff is ~1 GB, so a
    contiguous copy here would both stall and double peak memory. PERFORMANCE
    CONTRACT: for the operator's channels-LAST tiffs (YXS / planarconfig=1) that
    view's plane axis is the FASTEST-varying one (``strides[0] == itemsize``),
    which is why :func:`collapse_single_stain` cannot use a plain axis-0 reduce.
    Do not "tidy" this into ``np.ascontiguousarray`` — see the layout guards
    ``test_as_channel_stack_channels_last_reduces_over_the_fastest_varying_axis``
    and ``..._channels_first_keeps_the_plane_axis_slowest``."""
    arr = np.asarray(arr)
    if arr.ndim == 2:
        return arr[None, ...]
    if arr.ndim == 3:
        spatial = {int(bf_hw[0]), int(bf_hw[1])}
        non_spatial = [ax for ax in range(3) if arr.shape[ax] not in spatial]
        if len(non_spatial) == 1:
            return np.moveaxis(arr, non_spatial[0], 0)
        # Ambiguous (e.g. a square image whose channel count equals H/W):
        # assume the array is already channels-first.
        return arr
    raise ValueError(f"FL tiff has unsupported ndim={arr.ndim}")


def collapse_single_stain(stack):
    """Collapse a channels-first single-stain FL stack (N, H, W) to (1, H, W) by
    a per-pixel MAX projection across the N planes. An already-single (1, H, W)
    stack passes through unchanged in value; dtype is preserved.

    Use for a single fluorescence stain that arrives as a multi-plane / RGB tiff
    (only one plane carries signal). Max selects the signal plane's value at every
    pixel with no scaling or overflow, color-agnostically (blue Hoechst, green
    FITC, etc.). It is NOT for genuinely multi-stain composites - those should
    keep their channels separate."""
    arr = np.asarray(stack)
    if arr.ndim != 3:
        raise ValueError(
            f"expected a channels-first (N, H, W) stack, got ndim={arr.ndim}")
    # Chained pairwise np.maximum, NOT arr.max(axis=0): for a channels-LAST tiff
    # as_channel_stack returns a moveaxis VIEW whose plane axis is the fastest-
    # varying one, and the axis-0 reduction then runs an N-element inner loop —
    # ~1.9 s of a session open on a 1 GB stack, vs ~0.25 s here. Identical
    # output: max is a per-pixel SELECTION (no accumulation order to change).
    #
    # LAYOUT-DEPENDENT WIN. The predictor is not contiguity but whether the
    # REDUCED axis is the fastest-varying one; measured on 8000x8000x3 uint16,
    # `.max()` over the length-3 axis costs 60 ms channels-FIRST (plane axis
    # slowest) vs 772 ms on this view vs 697 ms channels-LAST over axis 2. So a
    # microscope that exported channels-FIRST would make this rewrite pointless
    # rather than wrong. The assumption is pinned by the layout guards named in
    # as_channel_stack's docstring; the numbers by
    # test_collapse_single_stain_bit_identical_through_as_channel_stack_on_both_layouts.
    n = arr.shape[0]
    if n < 2:                            # one plane (and the empty-stack error)
        return arr.max(axis=0, keepdims=True).astype(arr.dtype, copy=False)
    out = np.maximum(arr[0], arr[1])     # one fresh (H, W) buffer …
    for i in range(2, n):
        np.maximum(out, arr[i], out=out)  # … reused, so no per-plane temporary
    # astype restores a NON-NATIVE byte order (a big-endian tiff reads back as
    # '>u2', which the ufunc would return as native): a no-op, same object, for
    # the native dtypes every real FL tiff has.
    return out[None, ...].astype(arr.dtype, copy=False)


def validate_fl_dims(stack, bf_hw):
    """Raise ValueError if the FL (H, W) differs from the BF (H, W)."""
    _, h, w = stack.shape
    if (h, w) != (int(bf_hw[0]), int(bf_hw[1])):
        raise ValueError(
            f"Fluorescence image is {h} x {w} px but the bright field is "
            f"{int(bf_hw[0])} x {int(bf_hw[1])} px, so it cannot be placed on it.")


def rotate_stack(stack, k):
    """Rotate every channel plane by k*90 degrees CCW (k taken mod 4). Channel
    axis 0 is preserved; spatial axes (1, 2) rotate together."""
    return np.rot90(np.asarray(stack), k=int(k) % 4, axes=(1, 2))


def cell_mean_intensity(outline, image, valid_box=None):
    """Mean of `image` over pixels whose centers fall inside the `outline`
    polygon ([[x, y], ...] in image pixels). Rasterizes within the polygon bbox
    for speed. Returns NaN if the bbox is empty. ``valid_box`` (:func:`canvas_valid_box`) limits it to
    the file's own pixels of a canvas-placed plane: a cell wholly on the padding reads NaN, not 0."""
    from matplotlib.path import Path as _Path
    poly = np.asarray(outline, dtype=float)
    h, w = image.shape[:2]
    lo_y, hi_y, lo_x, hi_x = valid_box if valid_box is not None else (0, h, 0, w)
    x0 = max(0, lo_x, int(np.floor(poly[:, 0].min())))
    x1 = min(w, hi_x, int(np.ceil(poly[:, 0].max())) + 1)
    y0 = max(0, lo_y, int(np.floor(poly[:, 1].min())))
    y1 = min(h, hi_y, int(np.ceil(poly[:, 1].max())) + 1)
    if x1 <= x0 or y1 <= y0:
        return float("nan")
    xs, ys = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
    pts = np.column_stack([xs.ravel(), ys.ravel()])
    inside = _Path(poly).contains_points(pts).reshape(ys.shape)
    vals = np.asarray(image)[y0:y1, x0:x1][inside]
    return float(vals.mean()) if vals.size else float("nan")


def compute_cell_readouts(cells, image, offset=(0, 0), valid_box=None):
    """Return {cell_id: mean_intensity} for every cell that has an 'outline'.

    ``offset`` (dx, dy) is the operator's FL-to-BF alignment shift, in pixels: the FL image is displayed
    shifted by (dx, dy) relative to the bright field, so the FL value under a cell at bright-field pixel
    (x, y) is the FL pixel (x - dx, y - dy). Sampling therefore reads the outline shifted by -offset, so
    the readout is taken at the SAME place the operator aligned on screen. (0, 0) is a no-op.
    ``valid_box``: the file's own pixels of a canvas-placed plane (:func:`cell_mean_intensity`)."""
    import numpy as _np
    dx, dy = float(offset[0]), float(offset[1])
    shift = _np.asarray([dx, dy], dtype=float)
    out = {}
    for c in cells:
        poly = c.get("outline")
        if poly:
            p = _np.asarray(poly, dtype=float)
            out[c.get("id")] = cell_mean_intensity(p - shift if (dx or dy) else p, image, valid_box)
    return out


def outlines_to_labels(cells, shape, stop=None):
    """Rasterize each cell's 'outline' polygon into an integer label mask of the
    given (H, W) shape, using the cell 'id' as the label value. Cells without an
    outline (or id) are skipped; later cells overwrite earlier ones on overlap.
    Lets the BF overlay work for a session that has cells but no segmentation
    mask (e.g. one saved before masks were bundled).

    ``stop()`` (optional) is asked before each cell — Segment Cells draws the mask
    on its worker, where Cancel must be answered — and None is returned once it
    says True.

    A pixel is in a cell by matplotlib's rule (``Path.contains_points``), written
    out in :func:`_polygon_contains_pixels` because the worker must not call
    matplotlib.path (2026-10-22)."""
    h, w = int(shape[0]), int(shape[1])
    labels = np.zeros((h, w), dtype=np.int32)
    for c in cells:
        if stop is not None and stop():
            return None
        poly = c.get("outline")
        cid = c.get("id")
        if not poly or cid is None:
            continue
        poly = np.asarray(poly, dtype=float)
        x0 = max(0, int(np.floor(poly[:, 0].min())))
        x1 = min(w, int(np.ceil(poly[:, 0].max())) + 1)
        y0 = max(0, int(np.floor(poly[:, 1].min())))
        y1 = min(h, int(np.ceil(poly[:, 1].max())) + 1)
        if x1 <= x0 or y1 <= y0:
            continue
        inside = _polygon_contains_pixels(poly, x0, x1, y0, y1)
        labels[y0:y1, x0:x1][inside] = int(cid)
    return labels


def _polygon_contains_pixels(poly, x0, x1, y0, y1):
    """``matplotlib.path.Path(poly).contains_points`` of the pixel centres ``x0 … x1 - 1`` by ``y0 … y1 - 1``, as a
    ``(y1 - y0, x1 - x0)`` bool, EXACTLY — without matplotlib. Segment Cells draws its label image on the worker
    thread, and matplotlib.path on a worker thread has hard-crashed this app (notebook 2026-07; the debris driver
    keeps it out for the same reason).

    The rule is matplotlib's own crossing test (``point_in_path_impl`` in its ``_path.h``), on the polygon closed
    back to its first vertex: an edge (x0, y0) -> (x1, y1) flips a point (tx, ty) when its end points straddle the
    point's row, ``(y0 >= ty) != (y1 >= ty)``, and ``((y1 - ty) * (x0 - x1) >= (x1 - tx) * (y0 - y1)) == (y1 >= ty)``
    — evaluated here in that order in float64, so a point on an edge or a vertex lands as matplotlib puts it.
    Fewer than three vertices contain nothing, as there. Each edge is evaluated only on the rows it spans (it
    cannot flip a point on any other row), which is what keeps this fast. Pinned pixel for pixel against
    matplotlib in ``test_fl_channels``."""
    inside = np.zeros((y1 - y0, x1 - x0), dtype=bool)
    n = len(poly)
    if n < 3:
        return inside
    tx = np.arange(x0, x1, dtype=np.float64)[None, :]
    rows = np.arange(y0, y1, dtype=np.float64)
    for k in range(n):
        ax, ay = float(poly[k - 1, 0]), float(poly[k - 1, 1])      # the edge from the previous vertex (closing at k=0)
        bx, by = float(poly[k, 0]), float(poly[k, 1])
        lo = max(0, int(np.floor(min(ay, by))) - y0)
        hi = min(y1 - y0, int(np.floor(max(ay, by))) + 1 - y0)
        if lo >= hi:
            continue
        ty = rows[lo:hi, None]
        above_b = by >= ty
        straddle = (ay >= ty) != above_b
        if straddle.any():
            inside[lo:hi] ^= straddle & ((((by - ty) * (ax - bx)) >= ((bx - tx) * (ay - by))) == above_b)
    return inside


def cells_in_polygon(cells, poly):
    """Return the set of cell ids whose outline is INSIDE or TOUCHING the polygon
    `poly` ([[x, y], ...] in image px). A cell counts if any of: an outline vertex
    is inside poly, a poly vertex is inside the cell outline (a polygon drawn
    entirely within a large cell), or (fallback when no outline) the centroid is
    inside poly. A bounding-box test rejects far cells first. Used to exclude cells
    under hand-drawn FL-debris regions."""
    from matplotlib.path import Path as _Path
    poly = np.asarray(poly, dtype=float)
    if poly.shape[0] < 3:
        return set()
    ppath = _Path(poly)
    px0, py0 = poly[:, 0].min(), poly[:, 1].min()
    px1, py1 = poly[:, 0].max(), poly[:, 1].max()
    out = set()
    for c in cells:
        cid = c.get("id")
        if cid is None:
            continue
        outline = c.get("outline")
        if outline:
            o = np.asarray(outline, dtype=float)
            if (o[:, 0].max() < px0 or o[:, 0].min() > px1
                    or o[:, 1].max() < py0 or o[:, 1].min() > py1):
                continue                                  # bboxes disjoint
            if ppath.contains_points(o).any():
                out.add(cid); continue
            if _Path(o).contains_points(poly).any():
                out.add(cid); continue
        cx, cy = c.get("x"), c.get("y")
        if cx is not None and cy is not None and \
                ppath.contains_point((float(cx), float(cy))):
            out.add(cid)
    return out


def unique_channel_names(cids, cid_to_name):
    """Map each cid (in the given order) to a UNIQUE display name.

    The analysis ``art["fl"]`` / ``art["fl_cid"]`` dicts are keyed by the channel's *display name*;
    if two channels share a name the second silently overwrites the first, dropping a whole channel's
    per-cell readouts from the analysis (a real data-loss bug). This guarantees uniqueness so no
    channel is ever lost: duplicates get a ``" (2)"``, ``" (3)"``… suffix — the first occurrence in
    ``cids`` order keeps the raw name — and the suffix counter bumps past any already-taken name (so a
    raw name that itself looks like a suffix can't double-collide). A cid with no (or an empty) name
    falls back to ``str(cid)``. The stable cid remains the identity for gating; this only makes the
    *display* keys distinct. Returns ``{cid: unique_name}`` in the input order."""
    out = {}
    used = set()
    for cid in cids:
        base = ((cid_to_name or {}).get(cid) or str(cid))
        name = base
        k = 2
        while name in used:
            name = f"{base} ({k})"
            k += 1
        used.add(name)
        out[cid] = name
    return out


def cells_content_token(cells):
    """Content signature of the Explore *cells-mode* source, for cache invalidation. Returns a
    string that changes **iff** the built ``art`` would change.

    The old token (``cells:<count>:<channel-cids>``) hashed only the cell COUNT and the channel set,
    so swapping one cell for another with the same id-count + channels — or re-excluding a cell, or
    recomputing FL readouts — left the token unchanged and the Explore/Results panel served a STALE
    build. This hashes each cell's id + its FL readouts (``cid -> value``, sorted) in list order,
    plus the channel set, so any of those changes re-triggers a rebuild. Keeps the readable
    ``cells:<count>:<channels>:`` prefix + a 16-hex content digest. Setter and comparer must both
    call this so the equality check stays symmetric."""
    import hashlib
    h = hashlib.md5()
    chans = set()
    for c in (cells or []):
        cid = int(c.get("id", -1))
        flr = c.get("fl") or {}
        chans.update(flr.keys())
        parts = ";".join(f"{k}={flr[k]}" for k in sorted(flr))
        h.update(f"{cid}|{parts}\n".encode())
    return f"cells:{len(cells or [])}:{','.join(sorted(chans))}:{h.hexdigest()[:16]}"


def assign_groups(readouts, thresholds):
    """Map {cell_id: readout} -> {cell_id: group_index|None}. The group index is
    the number of thresholds the readout is strictly greater than: one threshold
    -> 0/1; two thresholds -> 0/1/2 (a negative / uncertain / positive gray zone).
    None if the readout is missing/NaN. Thresholds need not be pre-sorted. The
    continuous readout value is never modified — this only derives a label."""
    th = sorted(float(t) for t in thresholds)
    out = {}
    for cid, v in readouts.items():
        if v is None or v != v:          # None or NaN
            out[cid] = None
        else:
            out[cid] = sum(1 for t in th if float(v) > t)
    return out


def resolve_gates(cells, gates):
    """Apply gate configs to cells. `gates` maps channel name ->
    {"thresholds": [t, ...], "groups": [g0, g1, ...]} with
    len(groups) == len(thresholds) + 1 and each g = {"name", "exclude", "target"}.
    A cell's group index comes from its readout vs the (sorted) thresholds.
    Returns (excluded_ids: set, targets: {f'{chan}:{group_name}': [cell_ids]});
    excluded cells are removed from every target list. The continuous per-cell
    readout itself is never touched — gating only derives labels/selection."""
    excluded = set()
    targets = {}
    for c in cells:
        cid = c.get("id")
        fl = c.get("fl") or {}
        for chan, g in gates.items():
            v = fl.get(chan)
            if v is None or v != v:
                continue
            th = sorted(float(t) for t in g["thresholds"])
            gi = sum(1 for t in th if float(v) > t)
            groups = g["groups"]
            if gi >= len(groups):                # safety clamp
                gi = len(groups) - 1
            grp = groups[gi]
            if grp.get("exclude"):
                excluded.add(cid)
            if grp.get("target"):
                targets.setdefault(f"{chan}:{grp['name']}", []).append(cid)
    for label in list(targets):
        targets[label] = [i for i in targets[label] if i not in excluded]
    return excluded, targets


def cap_gate_targets(cells, gates, targets):
    """Cap each targeted gate to its optional per-group ``limit`` ("top N"),
    keeping the most extreme-fluorescence cells.

    ``targets`` is :func:`resolve_gates`'s second return value —
    ``{f'{chan}:{name}': [cell_ids]}``. Each group in ``gates[chan]['groups']``
    may carry an integer ``limit`` (0 / absent = no cap). Ranking uses the
    "extremes of fluorescence" rule: the LOWEST band (below the bottom threshold)
    keeps its lowest-FL cells; every higher band keeps its highest-FL cells. In
    the single-threshold workflow that means negatives keep their lowest-FL cells
    (most confident negatives) and positives keep their highest-FL cells
    (strongest positives). Cells missing the channel readout sort to the end, so
    they are never preferentially kept.

    Returns a new dict ``{label: [ids]}`` — capped and ordered by rank. The
    continuous per-cell readouts are never modified; only which ids export is
    affected."""
    by_id = {c.get("id"): c for c in cells}
    out = {}
    for label, ids in targets.items():
        chan, _, name = str(label).partition(":")
        g = gates.get(chan) or {}
        groups = g.get("groups") or []
        gi = next((k for k, gg in enumerate(groups)
                   if gg.get("name") == name), None)
        cap = 0
        if gi is not None:
            try:
                cap = int(groups[gi].get("limit") or 0)
            except (TypeError, ValueError):
                cap = 0
        if cap <= 0 or len(ids) <= cap:
            out[label] = list(ids)
            continue
        # Only the lowest band ranks ascending (keep dimmest); any higher band
        # keeps its brightest. Unknown group → keep brightest (safe default).
        descending = (gi is None) or (gi != 0)

        def _key(i, _desc=descending, _chan=chan):
            v = ((by_id.get(i) or {}).get("fl") or {}).get(_chan)
            if v is None or v != v:                 # missing / NaN → sort last
                return float("-inf") if _desc else float("inf")
            return float(v)

        out[label] = sorted(ids, key=_key, reverse=descending)[:cap]
    return out


def gate_rank_direction(gates, label):
    """Return "highest" or "lowest": which end of the gated FL channel the top-N
    cap keeps for target ``label`` (``f'{chan}:{name}'``). Mirrors
    :func:`cap_gate_targets` — the lowest band keeps its lowest-FL cells; every
    higher band (and an unknown group) keeps its highest-FL cells."""
    chan, _, name = str(label).partition(":")
    groups = (gates.get(chan) or {}).get("groups") or []
    gi = next((k for k, gg in enumerate(groups) if gg.get("name") == name), None)
    return "lowest" if gi == 0 else "highest"


def cid(index) -> str:
    """Canonical FL channel id: the stack plane index as a decimal string ("0", "1", ...).

    The stable identity key for per-cell readouts (``c["fl"]``) and gates. It is a STRING because
    those dicts round-trip through JSON (mosaic_cells.csv / fl_gates.json), which stringifies keys;
    keeping the canonical type a string avoids int-vs-str equality misses in :func:`resolve_gates`."""
    return str(int(index))


def migrate_fl_identity(name_keyed, channel_names, report=False):
    """Migrate an old NAME-keyed FL dict (per-cell readouts or a gates dict) to id-keyed.

    ``channel_names`` is the ordered index->name list (the manifest 'channel_names'). Each key is
    mapped, in order, by: (a) already a decimal id in range -> kept; (b) exact name match in
    ``channel_names`` -> its index; (c) ``ch<N>`` fallback -> N; (d) SINGLE-channel fallback -> "0"
    (recovers a renamed single-stain session, e.g. gate keyed "Live/Dead" after the channel was
    renamed "Live&Dead"); otherwise unmapped. Values are copied verbatim (gate configs unchanged).

    Returns the id-keyed dict, or ``(dict, unmapped_keys)`` when ``report=True`` — it never silently
    drops a key without surfacing it to the caller (so the GUI can warn on data it couldn't map)."""
    n = len(channel_names or [])
    name_to_id = {}
    for i, nm in enumerate(channel_names or []):
        name_to_id.setdefault(nm, str(i))           # first index wins on duplicate names
    out, unmapped = {}, []
    for k, v in (name_keyed or {}).items():
        ks = str(k)
        if ks.isdigit() and int(ks) < n:            # (a) already an id
            cid_ = ks
        elif ks in name_to_id:                      # (b) exact current name
            cid_ = name_to_id[ks]
        elif ks.startswith("ch") and ks[2:].isdigit() and int(ks[2:]) < n:  # (c) chN fallback
            cid_ = str(int(ks[2:]))
        elif n == 1:                                # (d) single-channel: unambiguous
            cid_ = "0"
        else:
            unmapped.append(k)
            continue
        out[cid_] = v
    return (out, unmapped) if report else out


def estimate_flatfield(image, cell_mask=None, method="local", order=2, grid=24,
                       stride=4, sigma=80, dark_pct=2.0):
    """Estimate a multiplicative illumination field from an image's own
    background, for per-image flat-field correction of uneven excitation.

    ``method``:
      - ``"local"`` (default): a smoothed **background map** — background pixels
        (cells/saturation/debris excluded) are filled outward to the nearest clean
        value and Gaussian-smoothed at scale ``sigma`` (in strided px). Follows
        *patchy / multi-directional* non-uniformity that a global surface can't.
      - ``"polynomial"``: a low-order (``order``) 2-D polynomial fit to robust
        per-tile background medians on a ``grid`` lattice. Smooth global trend only.

    Common: cells (``cell_mask``), saturated pixels and the darkest debris are
    excluded from the background; ``stride`` subsamples for speed (the field is
    smooth, so a strided estimate is accurate). Returns a small model dict with
    ``ok`` False when too little background exists (caller skips correction). The
    continuous pixel data is never modified — this only produces the model."""
    import numpy as np
    img = np.asarray(image)
    if img.ndim == 3:
        # Single-stain: collapse like readouts, by per-pixel max over the channel
        # axis. Chained np.maximum, NOT img.max(axis=2), for the same reason as in
        # collapse_single_stain: on a channels-LAST image axis 2 is the FASTEST-
        # varying one, so the reduction degrades to a 3-element inner loop
        # (697 ms vs 73 ms measured on 8000x8000x3 uint16). Bit-identical — max is
        # a per-pixel SELECTION. Guarded by
        # test_estimate_flatfield_rgb_collapse_is_bit_identical_to_the_axis2_max.
        n = img.shape[2]
        if n < 2:                             # one plane (and the empty-image error)
            img = img.max(axis=2)
        else:
            acc = np.maximum(img[..., 0], img[..., 1])
            for k in range(2, n):
                np.maximum(acc, img[..., k], out=acc)
            img = acc
    img = img[::stride, ::stride].astype(np.float32)
    H, W = img.shape
    finite = np.isfinite(img)
    if not finite.any():
        return {"ok": False, "offset": 0.0, "mean": 1.0}
    vmax = float(np.nanmax(img[finite]))
    offset = float(np.nanpercentile(img[finite], dark_pct))
    usable = finite & (img < 0.98 * vmax) & (img > offset)   # drop saturation+debris
    if cell_mask is not None:
        cm = np.asarray(cell_mask)
        cm = cm[::stride, ::stride] if cm.shape != img.shape else cm
        usable &= ~cm.astype(bool)
    if int(usable.sum()) < 200:
        return {"ok": False, "offset": offset, "mean": 1.0}

    if method == "local":
        from scipy import ndimage as _ndi
        ind = _ndi.distance_transform_edt(~usable, return_distances=False,
                                          return_indices=True)
        filled = img[tuple(ind)]              # nearest clean-background value
        field = _ndi.gaussian_filter(filled.astype(np.float32), float(sigma))
        return {"ok": True, "method": "local", "map": field,
                "stride": int(stride), "offset": offset,
                "mean": max(float(np.mean(field)), 1e-6)}

    ys = np.linspace(0, H, grid + 1).astype(int)
    xs = np.linspace(0, W, grid + 1).astype(int)
    px, py, pv, pw = [], [], [], []
    for gy in range(grid):
        for gx in range(grid):
            ysl = slice(ys[gy], ys[gy + 1]); xsl = slice(xs[gx], xs[gx + 1])
            tu = usable[ysl, xsl]
            n = int(tu.sum())
            if n < 50:
                continue
            px.append(0.5 * (xs[gx] + xs[gx + 1]))
            py.append(0.5 * (ys[gy] + ys[gy + 1]))
            pv.append(float(np.median(img[ysl, xsl][tu]))); pw.append(n)
    terms = [(i, j) for i in range(order + 1) for j in range(order + 1 - i)]
    if len(pv) < len(terms) + 2:
        return {"ok": False, "offset": offset, "mean": 1.0}
    px = np.array(px); py = np.array(py); pv = np.array(pv)
    w = np.sqrt(np.array(pw, dtype=float))
    nx = (px / max(W - 1, 1)) * 2 - 1; ny = (py / max(H - 1, 1)) * 2 - 1
    A = np.column_stack([(nx ** i) * (ny ** j) for (i, j) in terms]) * w[:, None]
    coeffs, *_ = np.linalg.lstsq(A, pv * w, rcond=None)
    mean = float(np.average(pv, weights=w ** 2))
    return {"ok": True, "method": "polynomial", "coeffs": coeffs, "terms": terms,
            "offset": offset, "mean": max(mean, 1e-6), "order": order}


def flatfield_divisor(model, x, y, shape, floor=0.2):
    """The normalized correction divisor at image point (x, y) for a model from
    :func:`estimate_flatfield` (either method). Clamped to ``floor`` so the dim
    corner can't blow up noise. Returns 1.0 for a not-ok model (no correction)."""
    if not model or not model.get("ok"):
        return 1.0
    if model.get("method") == "local":
        m = model["map"]; s = model["stride"]
        yi = int(round(float(y) / s)); xi = int(round(float(x) / s))
        yi = 0 if yi < 0 else (m.shape[0] - 1 if yi >= m.shape[0] else yi)
        xi = 0 if xi < 0 else (m.shape[1] - 1 if xi >= m.shape[1] else xi)
        d = float(m[yi, xi]) / model["mean"]
        return d if d > floor else floor
    H, W = int(shape[0]), int(shape[1])
    nx = (float(x) / max(W - 1, 1)) * 2 - 1
    ny = (float(y) / max(H - 1, 1)) * 2 - 1
    f = 0.0
    for (i, j), c in zip(model["terms"], model["coeffs"]):
        f += c * (nx ** i) * (ny ** j)
    d = f / model["mean"]
    return d if d > floor else floor


def correct_readouts(readouts, cells, model, shape, floor=0.2, origin=(0, 0)):
    """Apply a flat-field ``model`` to per-cell mean readouts ({id: mean}). Each
    cell is divided by the normalized illumination field at its centroid — the
    field is ~constant across one cell, so a per-cell scalar equals the mean of
    the per-pixel correction, with no full-image array to materialize.

    ``origin`` is the ``(x, y)`` offset of the cells' frame inside the frame the
    MODEL was fitted in, and ``shape`` is that model frame's shape. For an ordinary
    per-image correction both are the image's own, so the defaults apply. For a well
    cropped out of a shared multi-well capture, the cells carry WELL coordinates
    while the capture-scoped model is indexed in PARENT coordinates — the origin is
    what bridges them. Omitting it looks up every cell at the wrong place in the
    illumination field, which is worse than not correcting at all.

    The correction is purely MULTIPLICATIVE (divide only, no additive-offset
    subtraction). A camera/dark offset cannot be separated from the multiplicative
    gain using a single image without a dark reference — the dim-corner background
    is confounded with the offset — so subtracting an image-estimated offset would
    over-subtract and distort the result. The measured effect here is dominantly
    multiplicative, so division by the field is the correct, non-degenerate
    choice. Cells missing a centroid or readout pass through unchanged."""
    if not model or not model.get("ok"):
        return dict(readouts)
    by_id = {c.get("id"): c for c in cells}
    ox, oy = float(origin[0]), float(origin[1])
    out = {}
    for cid, v in readouts.items():
        c = by_id.get(cid) or {}
        x = c.get("x"); y = c.get("y")
        if v is None or v != v or x is None or y is None:
            out[cid] = v; continue
        out[cid] = float(v) / flatfield_divisor(model, x + ox, y + oy, shape, floor)
    return out


def compute_readouts_dual(cells, image, *, flatfield_on, cell_mask=None,
                          method="local", floor=0.2, field=None, offset=(0, 0), valid_box=None):
    """Per-cell FL readout that keeps BOTH the raw and the (optionally) corrected value.

    Returns ``(raw, active, provenance)``:
      * ``raw`` — ``{cell_id: outline-mean intensity}``, the UNCORRECTED readout, always computed
        and NEVER discarded.
      * ``active`` — ``raw``, or the flat-field-corrected readout when ``flatfield_on`` and an
        illumination model actually fits (``estimate_flatfield(...).ok``); this is the value the
        app currently uses for gating/display.
      * ``provenance`` — ``{"applied": bool, "method": str | None, "scope": str | None}`` recording
        whether the correction was applied, with which method, and over which FRAME it was fitted.

    This is the data-integrity contract: the raw readout is preserved alongside the corrected one,
    and the modification is recorded, so no raw data is thrown away. When ``flatfield_on`` is False
    (or no illumination model fits) ``active`` is exactly ``raw`` and ``applied`` is False.

    ``field`` selects the correction's SCOPE, which matters whenever wells are compared:

    * ``None`` (default) — fit on ``image`` itself; ``scope='image'``. Correct for a well that is its
      own acquisition.
    * ``{"model", "shape", "origin"}`` — a model already fitted on the shared multi-well **capture**
      this well was cropped from, plus the well's parent-frame offset; ``scope='capture'``. The
      per-image fit is SKIPPED, because refitting on the crop is exactly the mistake: it flattens the
      gradient within each well and normalises each to its own illumination level, leaving the
      between-well difference untouched — measurably identical to applying no correction at all (see
      ``test_per_crop_flatfield_leaves_the_between_well_difference_uncorrected``). Wells imaged in one
      exposure are only comparable if ONE model spans them.

    ``valid_box`` (:func:`canvas_valid_box`): the file's own pixels of a canvas-placed plane. The readouts
    sample only there, and a per-image illumination model is fitted only there — the zero padding would read
    as a dark band of illumination and boost every cell beside it (review of 2026-10-21)."""
    raw = compute_cell_readouts(cells, image, offset=offset, valid_box=valid_box)
    provenance = {"applied": False, "method": None, "scope": None}
    active = dict(raw)
    if not flatfield_on:
        return raw, active, provenance
    if field:
        model = field.get("model") or {}
        if model.get("ok"):
            active = correct_readouts(raw, cells, model, field.get("shape") or image.shape[:2],
                                      floor=floor, origin=field.get("origin") or (0, 0))
            provenance = {"applied": True, "method": str(model.get("method") or method),
                          "scope": "capture"}
        return raw, active, provenance
    if valid_box is not None:
        r0, r1, c0, c1 = valid_box
        model = estimate_flatfield(image[r0:r1, c0:c1],
                                   cell_mask=None if cell_mask is None else cell_mask[r0:r1, c0:c1],
                                   method=method)
        _shape, _origin = (r1 - r0, c1 - c0), (-c0, -r0)
    else:
        model = estimate_flatfield(image, cell_mask=cell_mask, method=method)
        _shape, _origin = image.shape[:2], (0, 0)
    if model.get("ok"):
        active = correct_readouts(raw, cells, model, _shape, floor=floor, origin=_origin)
        provenance = {"applied": True, "method": str(method), "scope": "image"}
    return raw, active, provenance
