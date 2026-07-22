"""Shared, model-free band metrics (local linear baseline)."""
import numpy as np


def local_baseline(w, y, blo, bhi):
    def anchor(win):
        m = (w >= win[0]) & (w <= win[1])
        return float(np.median(w[m])), float(np.median(y[..., m]) if y.ndim == 1 else 0.0)
    x1 = float(np.median(w[(w >= blo[0]) & (w <= blo[1])]))
    x2 = float(np.median(w[(w >= bhi[0]) & (w <= bhi[1])]))
    m1 = (w >= blo[0]) & (w <= blo[1])
    m2 = (w >= bhi[0]) & (w <= bhi[1])
    Y = np.atleast_2d(y)
    y1 = np.median(Y[:, m1], axis=1)
    y2 = np.median(Y[:, m2], axis=1)
    slope = (y2 - y1) / (x2 - x1)
    base = y1[:, None] + slope[:, None] * (w[None, :] - x1)
    return base if y.ndim > 1 else base[0]


def band_height(w, Y, pkwin, blo, bhi):
    """Peak height above a local linear baseline, per row. Returns (heights, peak_wn)."""
    Y = np.atleast_2d(np.asarray(Y, dtype=float))
    Z = Y - local_baseline(w, Y, blo, bhi)
    m = (w >= pkwin[0]) & (w <= pkwin[1])
    zz = Z[:, m]
    idx = np.argmax(zz, axis=1)
    return zz[np.arange(zz.shape[0]), idx], w[m][idx]


def band_area(w, Y, pkwin, blo, bhi):
    Y = np.atleast_2d(np.asarray(Y, dtype=float))
    Z = Y - local_baseline(w, Y, blo, bhi)
    m = (w >= pkwin[0]) & (w <= pkwin[1])
    return np.trapezoid(Z[:, m], w[m], axis=1)


def band_metrics(w, y, lo, hi, blo, bhi, label=""):
    """Model-free metrics after a LINEAR baseline anchored on the medians of two
    flanking windows. Peak by parabolic vertex; FWHM by interpolated half-max crossings."""
    y = np.asarray(y, dtype=float)
    z = y - local_baseline(w, y, blo, bhi)
    m = (w >= lo) & (w <= hi)
    ww, zz = w[m], z[m]
    i = int(np.argmax(zz))
    if 0 < i < len(zz) - 1:
        y0_, y1_, y2_ = zz[i - 1], zz[i], zz[i + 1]
        den = (y0_ - 2 * y1_ + y2_)
        dx = 0.5 * (y0_ - y2_) / den if den != 0 else 0.0
        step = (ww[i + 1] - ww[i - 1]) / 2.0
        pk = ww[i] + dx * step
        hgt = y1_ - 0.25 * (y0_ - y2_) * dx
    else:
        pk, hgt = ww[i], zz[i]
    half = hgt / 2.0

    def cross(rng):
        prev = i
        for j in rng:
            if zz[j] < half:
                if zz[prev] == zz[j]:
                    return ww[j]
                t = (zz[prev] - half) / (zz[prev] - zz[j])
                return ww[prev] + t * (ww[j] - ww[prev])
            prev = j
        return np.nan
    left = cross(range(i - 1, -1, -1))
    right = cross(range(i + 1, len(zz)))
    fwhm = right - left if np.isfinite(left) and np.isfinite(right) else np.nan
    return dict(label=label, peak=float(pk), height=float(hgt), fwhm=float(fwhm),
                left_hw=float(pk - left), right_hw=float(right - pk),
                truncated=bool(not (np.isfinite(left) and np.isfinite(right))))
