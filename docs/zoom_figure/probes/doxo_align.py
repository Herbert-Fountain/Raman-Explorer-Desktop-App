"""Read-only: the app's aligner on Doxo's whole capture and on each crop well.
Loads fl_autoalign by file path so no raman package code runs."""
import importlib.util
import json
import os
import time
import zipfile
import glob

import cv2
import numpy as np
import tifffile

REPO = r"C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project"
spec = importlib.util.spec_from_file_location("fa", os.path.join(REPO, r"src\raman\imaging\fl_autoalign.py"))
fa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fa)

REXP = os.path.join(REPO, r"data\targeting\sessions\Doxo Experiment 9_22_26.rexp")
cap = glob.glob(os.path.join(REXP, "captures", "cap_*"))[0]
bf_p = glob.glob(os.path.join(cap, "bright_field-*.tif"))[0]
fl_p = glob.glob(os.path.join(cap, "fluorescence_blue-*.tif"))[0]

t = time.time()
bf = tifffile.imread(bf_p, key=0)
fl = tifffile.imread(fl_p, key=0)
print("read", bf.shape, bf.dtype, fl.shape, fl.dtype, round(time.time() - t, 1), "s")
if bf.ndim == 3:
    print("bf planes equal", np.array_equal(bf[..., 0], bf[..., 1]))
    bf = bf[..., 0]
plane = fl[..., 2]
del fl
h, w = bf.shape
t = time.time()
up = cv2.resize(plane.astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
print("resample", up.shape, round(time.time() - t, 1), "s")

t = time.time()
whole = fa.estimate_fl_offset(bf, up)
print("WHOLE", {k: whole.get(k) for k in ("ok", "offset", "inliers", "tiles", "precision_px", "reason")}, round(time.time() - t, 1), "s")

rows = []
for z in sorted(glob.glob(os.path.join(REXP, "wells", "*.zip"))):
    with zipfile.ZipFile(z, "r") as zf:
        m = json.loads(zf.read("manifest.json").decode("utf-8"))
    ox, oy = [int(v) for v in m["crop_origin"]]
    H, W = m["bright_field"]["shape"]
    a = bf[oy:oy + H, ox:ox + W]
    b = up[oy:oy + H, ox:ox + W]
    t = time.time()
    r = fa.estimate_fl_offset(a, b)
    nz = float((b > 0).mean())
    print(os.path.basename(z)[:-4], (ox, oy), {k: r.get(k) for k in ("ok", "offset", "inliers", "tiles", "precision_px")},
          "reason=", (r.get("reason") or "")[:70], round(time.time() - t, 2), "s")
    rows.append(r)
print("ok wells", sum(bool(r["ok"]) for r in rows), "of", len(rows))
