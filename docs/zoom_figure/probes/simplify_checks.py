"""Throwaway, read-only. Two checks behind simplifications in the design. Opens images read-only; no Qt, no napari.

1. Does the tool's own Auto rule, unchanged, give a real window on the sparse Hoechst files? If so the design needs
   no new contrast rule. Rule from ZoomFigure.html L732-762: drop the zero bin when h0 > 20*max(h1,h2,h3) and
   h0 > 0.0002*total, then take the 0.1 and 99.9 percentiles of what remains.
2. Boxes stored in the unflipped frame: forward array transform against the stated inverse, for all 16 orientations.
"""
import sys

import numpy as np
import tifffile

sys.dont_write_bytecode = True

FILES = {
    "P9 A2 Hoechst": (r"E:\Keyence Images\Passage 9 pHDFs\Well A2\P9_10_16_26_A2_Hoechst.tif", 2),
    "P4 A1 Hoechst": (r"E:\Keyence Images\Passage 4 pHDFs\Well A1\P4_10_16_26_A1_Hoechst.tif", 2),
    "P5 B1 Hoechst": (r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif", 2),
    "P5 B1 Actin file": (r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif", None),
}


def auto(h):
    total = int(h.sum())
    h = h.copy()
    spike = h[0] > 20 * max(h[1], h[2], h[3]) and h[0] > 0.0002 * total
    if spike:
        h[0] = 0
    kept = int(h.sum())
    c = np.cumsum(h)
    lo = int(np.searchsorted(c, 0.001 * kept))
    hi = int(np.searchsorted(c, 0.999 * kept))
    return spike, lo, hi, total


for name, (path, plane) in FILES.items():
    a = tifffile.imread(path, key=0)
    v = a if plane is None else a[..., plane]
    h = np.bincount(v.ravel(), minlength=65536)
    spike, lo, hi, total = auto(h)
    nz = v[v > 0]
    med = float(np.median(nz))
    print(f"{name}: zero spike dropped {spike}; Auto {lo}..{hi}; zero {h[0] / total:.2%}; "
          f"saturated of non-zero {h[65535] / max(1, total - h[0]):.1%}; median non-zero {med:.0f} shows at "
          f"{(med - lo) / max(1, hi - lo):.0%}")
    del a, v


def forward(a, fh, fv, rot):
    out = a
    if fh:
        out = out[:, ::-1]
    if fv:
        out = out[::-1]
    return np.rot90(out, k=-(rot // 90))


def inverse(box, W, H, fh, fv, rot):
    x, y, w, h = box
    if rot == 0:
        r = (x, y, w, h)
    elif rot == 90:
        r = (y, H - x - w, h, w)
    elif rot == 180:
        r = (W - x - w, H - y - h, w, h)
    else:
        r = (W - y - h, x, h, w)
    rx, ry, rw, rh = r
    if fh:
        rx = W - rx - rw
    if fv:
        ry = H - ry - rh
    return rx, ry, rw, rh


rng = np.random.default_rng(1)
H, W = 90, 140
a = rng.integers(0, 60000, (H, W), dtype=np.int64)
bad = 0
n = 0
for fh in (False, True):
    for fv in (False, True):
        for rot in (0, 90, 180, 270):
            view = forward(a, fh, fv, rot)
            VH, VW = view.shape
            for _ in range(200):
                w = int(rng.integers(1, VW + 1)); h = int(rng.integers(1, VH + 1))
                x = int(rng.integers(0, VW - w + 1)); y = int(rng.integers(0, VH - h + 1))
                rx, ry, rw, rh = inverse((x, y, w, h), W, H, fh, fv, rot)
                got = forward(a[ry:ry + rh, rx:rx + rw], fh, fv, rot)
                n += 1
                if not np.array_equal(got, view[y:y + h, x:x + w]):
                    bad += 1
print(f"inverse against forward array transform: {bad} mismatches of {n}")
