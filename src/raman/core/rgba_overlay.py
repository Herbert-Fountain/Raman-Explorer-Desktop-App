"""The levels every RGBA overlay in this app is drawn with — one constant, for every module.

An RGBA array is ALREADY in display bytes: its levels are the byte range, full stop. Left to itself
pyqtgraph auto-levels an ``ImageItem`` to the array's own min/max on every ``setImage``, which for an
overlay means the picture is stretched by 255/brightest-byte-present — so the colour on screen is not
the colour the code wrote, while the colorbar beside it does not move. The operator then reads a
colour off a scale the pixel was never drawn on.

It was measured in both windows that draw such overlays. In Explore's Measured Points reading the
array holds only ``(0, 0, 0, 0)`` and ``(120, 120, 120, 55)``, so the levels became ``[0, 120]`` and
the 26-grey footprint was painted 116-grey at more than twice the opacity asked for; a well-scoped
gradient whose cells all sit low on the slide-wide scale was painted 1.8x too bright and fully
opaque. In the Results window the measured-cell fills are ``(0, 110, 0, 150)`` and the group colours
peak at 190, so ``ResultsWindow._cov`` auto-levelled to ``[0, 150]`` or ``[0, 190]`` depending on
which groups happened to be named — the same defect, on a window whose overlay is read as "which
cells are in which group".

This constant lives in ``raman.core`` rather than in either window so that both import the SAME
levels, and so that the static guard in :mod:`raman.core.test_rgba_overlay` can hold every module in
the package to it rather than only the one it was first found in.
"""
from __future__ import annotations

#: The levels EVERY RGBA overlay is drawn with: the byte range.
RGBA_LEVELS = (0, 255)


#: The fluorescence overlay colours, ``name -> (r, g, b)``. Here rather than in
#: :mod:`raman.targeting.targeting_common`, where it used to live, so that a module which is not part of
#: the Targeting layer can draw the same overlay in the same colour: imports point DOWN the layer order
#: (app -> targeting/analysis -> imaging -> session -> core), so a figure built in ``raman.analysis``
#: cannot reach into ``raman.targeting`` for a colour. ``targeting_common._FL_COLORS`` is now an alias
#: bound to THIS object, so the two cannot drift apart and no existing reader had to change.
FL_COLORS = {"blue": (40, 90, 255), "green": (0, 220, 0),
             "magenta": (230, 0, 230), "cyan": (0, 210, 210),
             "red": (255, 40, 40), "gray": (235, 235, 235)}


def fl_lut(color_name):
    """The 256 x 4 uint8 lookup table a fluorescence channel is drawn through: constant hue, alpha
    proportional to intensity.

    Lifted out of ``TargetingDisplay._fl_lut``, unchanged, because the Targeting canvas is no longer the
    only thing that draws a fluorescence channel — the exported cell figure draws one too, and an
    operator comparing the two must be comparing the same mapping. An unknown name falls back to blue,
    as it always did: a missing colour is a display question, not a data one.

    Alpha ramping with intensity is what makes this a LUT lookup rather than a colour: a dim pixel is
    transparent and a bright one is opaque, so the stain's shape reads over the bright field. It is also
    why the RGBA the lookup produces must be drawn with :data:`RGBA_LEVELS` — the brightest byte present
    in a dim field is nowhere near 255, and pyqtgraph would stretch to it.
    """
    import numpy as _np
    r, g, b = FL_COLORS.get(color_name, FL_COLORS["blue"])
    lut = _np.zeros((256, 4), dtype=_np.ubyte)
    lut[:, 0] = r
    lut[:, 1] = g
    lut[:, 2] = b
    lut[:, 3] = _np.arange(256, dtype=_np.ubyte)   # alpha proportional to intensity
    return lut


#: Share of informative pixels drawn as "off" (below the window) and as full colour (above it). The 2/98
#: split used before 2026-10-01 put the top of the window at the 98th percentile, which for a SPARSE stain
#: lands in the cytoplasm or the background: on the Well A1 40x Hoechst (nuclei ~1% of the frame) the
#: window was 329-5,598 counts while nuclei sit at ~12,500 (peaks ~41,500), so nuclei and cytoplasm
#: saturated together and the whole cell looked stained. 0.35% (the saturation ImageJ's contrast tools
#: default to) gave 293-19,969 there, and was no worse than 2/98 on seven other real files (dense
#: Hoechst, EdU 4x/20x, Live/Dead blue, DAPI, LaminB1, an unlabelled FL), 2026-10-01 notebook entry.
FL_WINDOW_CLIP_PCT = 0.35


def fl_display_window(image):
    """The automatic display window ``(lo, hi)`` a fluorescence channel is drawn over (display only —
    no readout uses it).

    The 0.35th and 99.65th percentiles of the pixels that carry information: an exact 0 (the zero
    padding a near-same-size file is placed on, a canvas border) and, for integer images, the dtype
    maximum (camera-saturated pixels, often a whole debris blob) are left out, because a large patch of
    either moves the percentiles without telling anything about the stain. When nothing informative
    remains, every finite pixel is used; ``hi`` is always above ``lo``."""
    import numpy as _np
    a = _np.asarray(image)
    if _np.issubdtype(a.dtype, _np.integer):
        keep = (a > 0) & (a < _np.iinfo(a.dtype).max)
    else:
        keep = _np.isfinite(a) & (a != 0)
    v = a[keep]
    if v.size == 0:
        v = a[_np.isfinite(a)] if not _np.issubdtype(a.dtype, _np.integer) else a.ravel()
    if v.size == 0:
        return 0.0, 1.0
    lo, hi = (float(x) for x in _np.percentile(v, [FL_WINDOW_CLIP_PCT, 100.0 - FL_WINDOW_CLIP_PCT]))
    if hi <= lo:
        hi = lo + 1.0
    return lo, hi


#: Where the bright field's FLOOR (its most common grey level — the empty well bottom / background) is
#: placed in the display window: a little below mid-grey, so both darker and brighter cell features read.
BF_FLOOR_AT = 0.45


def bf_display_window(image):
    """The automatic display window ``(lo, hi)`` of a bright field (display only).

    The 2nd–98th percentile window, as before, but SLID so the floor — the histogram mode of the
    informative pixels — sits at :data:`BF_FLOOR_AT` of it; the
    width (the contrast) is unchanged. Herb's 40x single-well images (2026-10-02) put 19–29% of the frame
    in the overexposed area outside the well, which pins the 98th percentile at 65,535, so the floor
    displayed at 2–19% grey (Well A1: 2%) — "too dark"; he brightened it to a floor of ~46% grey at the
    same contrast. A field whose floor already sits there is not moved."""
    import numpy as _np
    a = _np.asarray(image)
    if a.size == 0:
        return 0.0, 1.0
    lo, hi = (float(x) for x in _np.percentile(a, [2.0, 98.0]))
    if hi <= lo:
        return lo, lo + 1.0
    # Pixels exactly at the image's own maximum or minimum are clipping (an overexposed rim) or padding,
    # whatever the dtype — the app hands this a float32 grey, where "the dtype maximum" means nothing. On
    # A1 the 21% clipped at 65,535 would otherwise be the histogram's mode, i.e. the "floor".
    finite = a[_np.isfinite(a)] if not _np.issubdtype(a.dtype, _np.integer) else a.ravel()
    if finite.size == 0:
        return lo, hi
    v = finite[(finite > finite.min()) & (finite < finite.max())]
    if v.size == 0:
        return lo, hi
    counts, edges = _np.histogram(v, bins=512)
    k = int(_np.argmax(counts))
    floor = 0.5 * float(edges[k] + edges[k + 1])
    width = hi - lo
    lo = floor - BF_FLOOR_AT * width
    return lo, lo + width
