"""Image comparison prototype for a person or Claude to read. Opens inputs read-only.
compare(a_path, b_path, out_prefix) returns numbers, and writes
  <out_prefix>_sidebyside.png  A | B | difference (difference shrunk by MAX so a single pixel survives)
  <out_prefix>_worst.png       the worst region at 1:1, enlarged 4x, A | B | difference
"""
import json, os, sys
import numpy as np, cv2, tifffile
from PIL import Image
Image.MAX_IMAGE_PIXELS = None


def load(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".tif", ".tiff"):
        with tifffile.TiffFile(path) as tf:
            return tf.pages[0].asarray()
    with Image.open(path) as im:
        return np.asarray(im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else im.mode)).copy()


def to3(a):
    if a.ndim == 2:
        return a[..., None]
    return a


def best_shift(a, b, search=4, crop=1024):
    """Whole-pixel shift of b relative to a, by brute force on the busiest crop. (dx, dy) means b(x+dx, y+dy) = a(x, y)."""
    ga = to3(a).astype(np.float32).mean(axis=2)
    gb = to3(b).astype(np.float32).mean(axis=2)
    h, w = ga.shape
    c = min(crop, h - 2 * search - 2, w - 2 * search - 2)
    step = max(1, c // 2)
    best = (-1, 0, 0)
    for y in range(search, h - c - search, step):
        for x in range(search, w - c - search, step):
            v = float(ga[y:y + c:8, x:x + c:8].std())
            if v > best[0]:
                best = (v, x, y)
    _, x0, y0 = best
    ref = ga[y0:y0 + c, x0:x0 + c]
    res = {}
    for dy in range(-search, search + 1):
        for dx in range(-search, search + 1):
            res[(dx, dy)] = float(np.abs(ref - gb[y0 + dy:y0 + dy + c, x0 + dx:x0 + dx + c]).mean())
    k = min(res, key=res.get)
    return dict(dx=k[0], dy=k[1], mad_at_best=round(res[k], 4), mad_at_zero=round(res[(0, 0)], 4), crop=(x0, y0, c, c))


def _fit(a, maxw):
    f = max(1, int(np.ceil(a.shape[1] / maxw)))
    return f


def _display(a):
    a = to3(a)
    if a.shape[2] == 4:
        a = a[..., :3]
    if a.shape[2] == 1:
        a = np.repeat(a, 3, axis=2)
    if a.dtype != np.uint8:
        hi = max(1.0, float(np.percentile(a, 99.9)))
        a = np.clip(a.astype(np.float32) / hi * 255, 0, 255).astype(np.uint8)
    return a


def _heat(d):
    """0 stays black so an unchanged region is plainly black; any change shows at least dim red."""
    d = d.astype(np.float32)
    top = max(1.0, float(d.max()))
    v = d / top
    v[(d > 0) & (v < 0.25)] = 0.25
    out = np.zeros(d.shape + (3,), np.uint8)
    out[..., 0] = (v * 255).astype(np.uint8)
    out[..., 1] = (np.clip(v * 2 - 1, 0, 1) * 255).astype(np.uint8)
    return out


def compare(a_path, b_path, out_prefix, tol=0, maxw=800):
    a = load(a_path)
    b = load(b_path)
    r = dict(a=a_path, b=b_path, a_shape=list(a.shape), b_shape=list(b.shape), dtype=[str(a.dtype), str(b.dtype)])
    if a.shape != b.shape:
        r["same_shape"] = False
        h = min(a.shape[0], b.shape[0])
        w = min(a.shape[1], b.shape[1])
        a = a[:h, :w]
        b = b[:h, :w]
    else:
        r["same_shape"] = True
    d = np.abs(a.astype(np.int32) - b.astype(np.int32))
    d3 = to3(d)
    per = d3.max(axis=2)
    r.update(max=int(d.max()), mean=round(float(d.mean()), 5), rms=round(float(np.sqrt((d.astype(np.float64) ** 2).mean())), 5),
             pct_differing=round(float((per > tol).mean() * 100), 5), n_differing=int((per > tol).sum()), tol=tol)
    if r["n_differing"]:
        ys, xs = np.where(per > tol)
        r["bbox_xywh"] = [int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)]
    r["shift"] = best_shift(a, b)
    # side by side: images area-reduced, difference max-reduced
    f = _fit(per, maxw)
    h2, w2 = per.shape[0] // f, per.shape[1] // f
    da, db = _display(a), _display(b)
    sa = cv2.resize(da, (w2, h2), interpolation=cv2.INTER_AREA)
    sb = cv2.resize(db, (w2, h2), interpolation=cv2.INTER_AREA)
    # max pool keeps single pixels
    pool = per[:h2 * f, :w2 * f].reshape(h2, f, w2, f).max(axis=(1, 3))
    sd = _heat(pool)
    gap = np.full((h2, 6, 3), 128, np.uint8)
    Image.fromarray(np.hstack([sa, gap, sb, gap, sd])).save(out_prefix + "_sidebyside.png")
    # worst region
    k = 301
    if r["n_differing"]:
        blur = cv2.blur(per.astype(np.float32), (k, k))
        _, _, _, loc = cv2.minMaxLoc(blur)
        cx, cy = loc
    else:
        cx, cy = per.shape[1] // 2, per.shape[0] // 2
    x0 = int(np.clip(cx - k // 2, 0, max(0, per.shape[1] - k)))
    y0 = int(np.clip(cy - k // 2, 0, max(0, per.shape[0] - k)))
    r["worst_region_xywh"] = [x0, y0, k, k]
    ca, cb, cd = da[y0:y0 + k, x0:x0 + k], db[y0:y0 + k, x0:x0 + k], _heat(per[y0:y0 + k, x0:x0 + k])
    big = lambda z: cv2.resize(z, (z.shape[1] * 3, z.shape[0] * 3), interpolation=cv2.INTER_NEAREST)
    gap = np.full((ca.shape[0] * 3, 6, 3), 128, np.uint8)
    Image.fromarray(np.hstack([big(ca), gap, big(cb), gap, big(cd)])).save(out_prefix + "_worst.png")
    return r


if __name__ == "__main__":
    print(json.dumps(compare(sys.argv[1], sys.argv[2], sys.argv[3]), indent=1))
