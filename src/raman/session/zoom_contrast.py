"""zoom_contrast.py — the Zoom Figure tool's contrast rules, on one channel's histogram, and the key that
says which channels share a contrast. Pure: numpy only, no file, no Qt.

**The rules are the tool's, unchanged.** Auto, Full Range and the bright background test are ported from
``tools/zoomfigure_html/ZoomFigure.html`` (``mapContrast`` L702, the histogram rules L732-785, ``newContrast``
L1437), as described in ``docs/zoom_figure/zoomfigure_contract.md`` sections 13 to 15. Contrast only decides
how a raw value is drawn. Nothing here changes a raw value, and a shared range makes panels comparable as
pixels, not as brightness between wells.

**A histogram is one channel's bin counts over the whole file:** 256 bins for uint8 and 65536 for uint16,
where a bin is its value, and 65536 for float32, spanning the file's own ``value_range``. Levels are absolute
raw values throughout. Counts are summed as float64, which is what the tool's JS sums them in, so a percentile
lands on the same bin and a uint32 count cannot wrap.

**Why Auto copes with the October Hoechst exports:** they are about 99% exact zero with up to 64% of the rest
at 65535. The zero spike is dropped, so Auto is 1 to 65535 on P9 A2 and 6 to 65535 on P5 B1, and no threshold
is applied. :func:`zero_and_saturated` and :func:`drawn_at_full_color` report those shares from the histogram,
so the numbers do not depend on how small the preview is.
"""
from __future__ import annotations

import unicodedata

import numpy as np

ROLE_GRAY = "Bright Field Or DIC"
ROLE_STAIN = "Stain"
ROLE_OVERLAY = "Finished Overlay"

# A JSON-able dict, as in contract section 3: {"min": [..], "max": [..], "gamma": 1, "invert": bool,
# "linked": bool, "auto": bool, "full": bool}. One min and max per plane, one gamma and invert for all.
Contrast = dict


def _counts(h) -> np.ndarray:
    return np.asarray(h, dtype=np.float64)


def _bin_value(i, bins, value_range):
    return value_range[0] + i * (value_range[1] - value_range[0]) / (bins - 1)


def _signal_start(value_range) -> int:
    """The first bin that is signal. Bin 0 is exact zero, unless a float file's range puts its lowest value there."""
    return 0 if value_range and value_range[0] != 0 else 1


def hist_ignore_zero(h) -> bool:
    """A big spike at exactly zero next to an empty neighbourhood is stitching padding, not signal."""
    h = _counts(h)
    h0 = h[0]
    if not h0:
        return False
    total = h.sum()
    if total == h0:
        return False
    return bool(h0 > 20 * h[1:4].max(initial=0.0) and h0 > 0.0002 * total)


def _percentile_bin(h, pct, skip_zero) -> int:
    """The first non-empty bin where the running sum reaches ``pct`` percent."""
    start = 1 if skip_zero else 0
    kept = h[start:]
    total = kept.sum()
    if not total:
        return 0
    hits = np.flatnonzero((np.cumsum(kept) >= total * pct / 100) & (kept > 0))
    return int(hits[0]) + start if hits.size else h.size - 1


def auto_from_hist(h, value_range, lo_pct=0.1, hi_pct=99.9) -> tuple[float, float]:
    """``(lo, hi)`` at the two percentiles, with a zero spike dropped."""
    h = _counts(h)
    skip = hist_ignore_zero(h)
    lo = _bin_value(_percentile_bin(h, lo_pct, skip), h.size, value_range)
    hi = _bin_value(_percentile_bin(h, hi_pct, skip), h.size, value_range)
    # A flat channel has nothing to stretch, so it is shown on the full data range: a dim constant image
    # stays dim and a bright one stays bright.
    if not hi > lo:
        return value_range[0], value_range[1]
    return lo, hi


def full_range_from_hist(h, value_range) -> tuple[float, float]:
    """Lowest signal value to the image maximum, or the full data range if there is none or only one."""
    h = _counts(h)
    start = _signal_start(value_range)
    filled = np.flatnonzero(h[start:])
    if not filled.size or filled[0] == filled[-1]:
        return value_range[0], value_range[1]
    return (_bin_value(int(filled[0]) + start, h.size, value_range),
            _bin_value(int(filled[-1]) + start, h.size, value_range))


def is_bright_background(h, value_range) -> bool:
    """Most pixels near the top of the data, as in bright field: the median non-zero bin is at least 60% of
    the last non-empty bin. Percentile contrast clips these images and leaves no room for a white label, so
    they start on Full Range. Dim and sparse images keep Auto, and RGB never qualifies.
    """
    if np.ndim(h) != 1 or value_range[0] != 0:
        return False
    h = _counts(h)
    filled = np.flatnonzero(h[1:])
    non_zero = h[1:].sum()
    if not filled.size or non_zero < h.sum() / 2:
        return False
    last = int(filled[-1]) + 1
    median_bin = int(np.searchsorted(np.cumsum(h[1:last + 1]), non_zero / 2)) + 1
    return bool(median_bin >= 0.6 * last)


def start_contrast(h, value_range, role, *, min_is_white=False, lo_pct=0.1, hi_pct=99.9) -> Contrast:
    """The contrast a channel opens on, which still follows its source (``auto``) until someone edits it.

    Bright Field Or DIC takes the bright background rule on its own histogram. A Stain keeps Auto, since that
    rule describes transmitted light. A Finished Overlay takes ``h`` as one histogram per plane and opens linked
    on one range covering them all: stretched per plane, a neutral gray turns yellow (contract section 16).
    """
    if role == ROLE_OVERLAY:
        ranges = [auto_from_hist(plane, value_range, lo_pct, hi_pct) for plane in h]
        lo, hi = [min(r[0] for r in ranges)] * len(ranges), [max(r[1] for r in ranges)] * len(ranges)
        linked, full = True, False
    else:
        full = role == ROLE_GRAY and is_bright_background(h, value_range)
        one = full_range_from_hist(h, value_range) if full else auto_from_hist(h, value_range, lo_pct, hi_pct)
        lo, hi = [one[0]], [one[1]]
        linked = False
    return {"min": lo, "max": hi, "gamma": 1, "invert": bool(min_is_white), "linked": linked, "auto": True,
            "full": full}


def map_raw(raw, lo, hi, gamma, invert) -> np.ndarray:
    """Raw values to 0..1: clip, then gamma (above 1 brightens mid-tones), then invert.

    ``lo`` and ``hi`` may be one value per plane. Worked in float64 even for a Float32 preview buffer, as the
    tool does: left in Float32, a level or two moves.
    """
    lo, hi = np.asarray(lo, dtype=np.float64), np.asarray(hi, dtype=np.float64)
    t = np.clip((np.asarray(raw, dtype=np.float64) - lo) * (1 / np.maximum(1e-30, hi - lo)), 0, 1)
    if gamma and gamma != 1:
        t = t ** (1 / gamma)
    return 1 - t if invert else t


def to_8bit(v) -> np.ndarray:
    """0..1 to uint8. ``rint`` rounds halves to even, which is exactly the tool's ``Uint8ClampedArray``; a plain
    ``astype`` would truncate and darken half of all pixels by one level (contract section 11).

    After :func:`map_raw` this matches the tool on every value with gamma, invert or RGB. Its gray path with
    neither multiplies in another order, so a few exact ties differ by one level: measured 2026-11-03 under
    Node, at most 2 of some 50000 integer values on ranges from real files, and none of 5 million Float32 ones.
    """
    return np.rint(np.clip(np.asarray(v, dtype=np.float64) * 255, 0, 255)).astype(np.uint8)


def drawn_at_full_color(h, hi, value_range=None) -> float:
    """The share of the signal at or above the top of the range, as a fraction. Pass ``value_range`` for a float
    file, whose bins are not its values.
    """
    h = _counts(h)
    start = _signal_start(value_range)
    signal = h[start:].sum()
    if not signal:
        return 0.0
    values = _bin_value(np.arange(start, h.size), h.size, value_range or (0, h.size - 1))
    return float(h[start:][values >= hi].sum() / signal)


def zero_and_saturated(h, value_range=None) -> tuple[float, float]:
    """The share of all pixels at exact zero, and the share of the rest in the top bin, as fractions. A float
    file has no zero bin unless its range starts at zero, so pass ``value_range`` for one.
    """
    h = _counts(h)
    total = float(h.sum())
    if not total:
        return 0.0, 0.0
    zero = float(h[0]) if _signal_start(value_range) else 0.0
    signal = total - zero
    return zero / total, float(h[-1]) / signal if signal else 0.0


def fold_name(name) -> str:
    """A stain's name with case, spaces and punctuation gone, so ``Live/Dead`` and ``Live & Dead`` are one stain.
    Letters beyond ASCII stay, or alpha-SMA and beta-SMA would become one stain too.
    """
    return "".join(ch for ch in unicodedata.normalize("NFKC", str(name or "")).casefold() if ch.isalnum())


def share_key(role, name, color, dtype, min_is_white) -> str:
    """Which channels share a contrast under Use Same Contrast. The tool's key is ``channels:dtype`` plus
    ``:white``, so channels are only ever shared when comparable in data type and polarity. To that:

    - Bright Field Or DIC keys by role, whatever it is called.
    - A Stain keys by its folded name, else its color, since a blank stain takes its color's name. The word
      ``stain`` keeps one named "3" off a Finished Overlay's key.
    - A Finished Overlay keeps the tool's ``3:dtype``, so an old project's RGB group carries across.
    """
    polarity = ":white" if min_is_white else ""
    if role == ROLE_OVERLAY:
        return f"3:{dtype}{polarity}"
    if role == ROLE_STAIN:
        return f"{fold_name(name) or fold_name(color)}:stain:{dtype}{polarity}"
    return f"{role}:{dtype}{polarity}"
