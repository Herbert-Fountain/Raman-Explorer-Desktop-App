"""Throwaway, read-only: does "flips, then np.rot90 clockwise" reproduce Targeting Setup's on-screen view?

Rebuilds the canvas's exact recipe with real pyqtgraph and no napari: a PlotWidget, ViewBox invertX/invertY
as targeting_display._apply_view_flip does, then PlotWidget.rotate as _apply_view_rot does. Grabs the widget
and compares it with the numpy mapping, for all 16 orientations. Also reads the saved orientation on real wells.
"""
import glob
import json
import os
import sys
import zipfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.dont_write_bytecode = True

import numpy as np
from qtpy import QtWidgets
import pyqtgraph as pg

app = QtWidgets.QApplication([])
pg.setConfigOption("imageAxisOrder", "row-major")

H, W = 120, 200
img = np.zeros((H, W), np.uint8)
img[10:30, 10:60] = 255           # a bar near the top left
img[40:110, 10:30] = 180          # a leg below it
img[90:110, 150:190] = 90         # a block bottom right
img[10:20, 180:190] = 130         # a small block top right


def mapped(a, flip_h, flip_v, rot):
    out = a
    if flip_h:
        out = out[:, ::-1]
    if flip_v:
        out = out[::-1]
    return np.rot90(out, k=-(rot // 90))


def grab(flip_h, flip_v, rot):
    pw = pg.PlotWidget()
    pw.resize(700, 700)
    pw.setBackground("k")
    pi = pw.getPlotItem()
    pi.hideAxis("left")
    pi.hideAxis("bottom")
    vb = pw.getViewBox()
    vb.setAspectLocked(True)
    item = pg.ImageItem(img, levels=(0, 255))
    vb.addItem(item)
    vb.invertX(bool(flip_h))
    vb.invertY(not bool(flip_v))
    vb.setRange(xRange=(0, W), yRange=(0, H), padding=0)
    pw.show()
    app.processEvents()
    pw.resetTransform()
    if rot:
        pw.rotate(rot)
    app.processEvents()
    qi = pw.grab().toImage().convertToFormat(pw.grab().toImage().Format.Format_Grayscale8)
    p = qi.constBits()
    arr = np.frombuffer(p, np.uint8, qi.sizeInBytes()).reshape(qi.height(), qi.bytesPerLine())[:, :qi.width()].copy()
    pw.close()
    pw.deleteLater()
    return arr


def best_match(screen, target):
    """Correlate the non-black bounding box of the grab against the target, resized to the same size."""
    import cv2
    ys, xs = np.nonzero(screen > 40)
    crop = screen[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    t = (target > 40)
    ty, tx = np.nonzero(t)
    tcrop = target[ty.min():ty.max() + 1, tx.min():tx.max() + 1]
    c = cv2.resize(crop, (tcrop.shape[1], tcrop.shape[0]), interpolation=cv2.INTER_AREA).astype(np.float32)
    return float(np.corrcoef(c.ravel(), tcrop.astype(np.float32).ravel())[0, 1])


print("flip_h flip_v rot  corr_with_mapping  best_other_orientation")
worst = 1.0
for fh in (False, True):
    for fv in (False, True):
        for rot in (0, 90, 180, 270):
            screen = grab(fh, fv, rot)
            good = best_match(screen, mapped(img, fh, fv, rot))
            others = []
            for fh2 in (False, True):
                for fv2 in (False, True):
                    for rot2 in (0, 90, 180, 270):
                        m2 = mapped(img, fh2, fv2, rot2)
                        if m2.shape == mapped(img, fh, fv, rot).shape and not np.array_equal(m2, mapped(img, fh, fv, rot)):
                            others.append(best_match(screen, m2))
            worst = min(worst, good)
            print(f"{fh!s:6} {fv!s:6} {rot:3}  {good:.3f}  {max(others):.3f}")
print("worst correlation with the mapping:", round(worst, 3))

S = r"C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\data\targeting\sessions"
seen = {}
for z in sorted(glob.glob(os.path.join(S, "*.rexp", "wells", "*.zip"))):
    try:
        with zipfile.ZipFile(z) as zf:
            m = json.loads(zf.read("manifest.json"))
    except Exception as exc:
        print("skip", z, exc)
        continue
    d = m.get("display") or {}
    key = (bool(d.get("view_flip_h")), bool(d.get("view_flip_v")), int(d.get("view_rot") or 0) % 360)
    seen.setdefault(key, []).append(os.path.basename(os.path.dirname(os.path.dirname(z)))[:32] + "/" + os.path.basename(z)[:-4])
print("\nsaved orientation (flip_h, flip_v, rot) in manifest['display'], well count and first wells:")
for k, v in sorted(seen.items(), key=lambda kv: -len(kv[1])):
    print(k, len(v), v[:6])
