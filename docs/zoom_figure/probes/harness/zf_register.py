"""Registration check prototype: residual shift between a DIC panel and a stain panel, using the nuclei.
Written fresh here, not imported from the app, so it stays a second opinion on fl_autoalign. It does share the app's idea of
"smoothed gradient of bright field versus smoothed stain", because that is what correlates across the two modalities.

residual (rx, ry) means: the stain as given lands rx, ry pixels away from where the DIC says it belongs. Aligned means near (0, 0)."""
import numpy as np, cv2


def dic_map(a):
    a = cv2.GaussianBlur(a.astype(np.float32), (0, 0), 2)
    gx = cv2.Sobel(a, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(a, cv2.CV_32F, 0, 1)
    return cv2.GaussianBlur(cv2.magnitude(gx, gy), (0, 0), 4)


def fl_map(a):
    return cv2.GaussianBlur(a.astype(np.float32), (0, 0), 4)


def ncc0(a, b):
    a = a - a.mean()
    b = b - b.mean()
    d = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / d) if d > 0 else 0.0


def whole_crop(dic, fl, search=64):
    """dic is search px larger than fl on every side. One correlation surface."""
    win = dic_map(dic)
    tpl = fl_map(fl)
    r = cv2.matchTemplate(win, tpl, cv2.TM_CCOEFF_NORMED)
    _, peak, _, loc = cv2.minMaxLoc(r)
    z = (peak - float(np.median(r))) / max(1e-6, 1.4826 * float(np.median(np.abs(r - np.median(r)))))
    return dict(rx=loc[0] - search, ry=loc[1] - search, peak=round(peak, 3), at_zero=round(float(r[search, search]), 3), z=round(z, 1))


def nuclei(fl, min_area=150, max_area=6000, margin=0):
    m = (fl > 0).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, lab, stats, cent = cv2.connectedComponentsWithStats(m, connectivity=8)
    out = []
    for i in range(1, n):
        a = stats[i, cv2.CC_STAT_AREA]
        if min_area <= a <= max_area:
            out.append((int(cent[i][0]), int(cent[i][1]), int(a)))
    return out


def per_nucleus(dic, fl, search=40, half=96, max_n=300, min_ncc=0.3, agree_px=4):
    """dic is search px larger than fl on every side. Each nucleus votes with its own peak. Returns the median vote and how far they agree."""
    S = search
    dm = dic_map(dic)
    fm = fl_map(fl)
    H, W = fl.shape
    nuc = [c for c in nuclei(fl) if half <= c[0] < W - half and half <= c[1] < H - half]
    if len(nuc) > max_n:
        idx = np.linspace(0, len(nuc) - 1, max_n).astype(int)
        nuc = [nuc[i] for i in idx]
    votes = []
    peaks = []
    for x, y, a in nuc:
        tpl = fm[y - half:y + half, x - half:x + half]
        if float(tpl.std()) < 1e-3:
            continue
        win = dm[S + y - half - S:S + y + half + S, S + x - half - S:S + x + half + S]
        r = cv2.matchTemplate(win, tpl, cv2.TM_CCOEFF_NORMED)
        _, p, _, loc = cv2.minMaxLoc(r)
        peaks.append(p)
        if p >= min_ncc:
            votes.append((loc[0] - S, loc[1] - S))
    res = dict(nuclei=len(nuc), confident=len(votes), med_peak=round(float(np.median(peaks)), 3) if peaks else None)
    if len(votes) < 5:
        res.update(rx=None, ry=None, agree=0.0, spread=None, verdict="CANNOT TELL")
        return res
    v = np.array(votes, float)
    rx, ry = np.median(v[:, 0]), np.median(v[:, 1])
    dist = np.maximum(np.abs(v[:, 0] - rx), np.abs(v[:, 1] - ry))
    agree = float((dist <= agree_px).mean())
    spread = float(1.4826 * np.median(dist))
    conf_frac = len(votes) / max(1, len(nuc))
    res.update(rx=float(rx), ry=float(ry), agree=round(agree, 3), spread=round(spread, 2), conf_frac=round(conf_frac, 3))
    if agree < 0.5 or conf_frac < 0.3:
        res["verdict"] = "CANNOT TELL"
    elif max(abs(rx), abs(ry)) <= 3:
        res["verdict"] = "ALIGNED"
    else:
        res["verdict"] = f"MISALIGNED by ({rx:.0f}, {ry:.0f})"
    return res


def overlay(dic, fl, low=None, high=None):
    """DIC gray with stain screened in blue, for looking at."""
    d = dic.astype(np.float32)
    lo = np.percentile(d, 0.5) if low is None else low
    hi = np.percentile(d, 99.5) if high is None else high
    g = np.clip((d - lo) / max(1.0, hi - lo), 0, 1)
    v = np.clip(fl.astype(np.float32) / max(1.0, float(fl.max())), 0, 1)
    c = np.array([40, 90, 255], np.float32) / 255
    out = 1 - (1 - g[..., None]) * (1 - v[..., None] * c)
    return (out * 255 + 0.5).astype(np.uint8)
