"""tune_segmentation.py — measure how Cellpose's settings change what gets segmented, on YOUR image.

    PYTHONPATH=src python scripts/tune_segmentation.py --bf path/to/A5_BF.tif --out tune_out

Runs the app's own segmentation runner over a grid of settings on one crop of a bright field, and
writes per-setting overlay PNGs, a contact sheet and a `report.md`.

WHY A CROP, AND WHY OVERLAYS
----------------------------
A full mosaic is ~800 Mpx; a grid of settings over it would take hours. A representative crop answers
the question in minutes. By default the crop is taken from the CENTRE, away from the bright edge halo
— pass ``--crop`` to aim it somewhere specific.

There is no ground truth here, so **cell count alone cannot say which setting is better**: a lower
threshold finds more objects, and some of those are debris. The report therefore carries, for every
setting, the count *plus* the area and elongation distributions, and — the part that actually decides
it — an overlay you can look at. Elongation matters specifically for spindly fibroblasts: a setting
that genuinely recovers them should raise the count of HIGH-aspect-ratio objects, whereas one that is
merely admitting noise raises the count of small round ones.

The runner is the app's own :func:`raman.imaging.segment_mosaic.make_cellpose_runner`, so whatever
wins here transfers to the app unchanged.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

#: The grid. Each entry is (label, kwargs for make_cellpose_runner). `baseline` is exactly what the
#: app does today — every other row is read against it.
DEFAULT_GRID = [
    ("baseline (what the app does now)", {}),
    ("cellprob -1", {"cellprob_threshold": -1.0}),
    ("cellprob -2", {"cellprob_threshold": -2.0}),
    ("flow 0.6", {"flow_threshold": 0.6}),
    ("flow 0.8", {"flow_threshold": 0.8}),
    ("cellprob -1 + flow 0.6", {"cellprob_threshold": -1.0, "flow_threshold": 0.6}),
    ("cellprob -2 + flow 0.8", {"cellprob_threshold": -2.0, "flow_threshold": 0.8}),
    ("pre-normalised whole crop", {"normalize": False}),
]


def load_crop(path, crop=None, size=2048):
    """A single-channel float32 crop of the bright field, plus its origin in the full image."""
    from skimage.io import imread
    from raman.targeting.targeting_display import _bf_gray_f32
    img = _bf_gray_f32(np.asarray(imread(str(path))))
    H, W = img.shape[:2]
    if crop:
        x, y, w, h = crop
    else:
        w = h = min(size, H, W)
        x, y = (W - w) // 2, (H - h) // 2       # centre: away from the bright edge halo
    x, y = max(0, int(x)), max(0, int(y))
    w, h = min(int(w), W - x), min(int(h), H - y)
    return np.ascontiguousarray(img[y:y + h, x:x + w]), (x, y)


def percentile_normalise(img, lo=1.0, hi=99.0):
    """Normalise ONCE over the whole crop — what `normalize=False` assumes has already happened.

    Per-block normalisation is the thing under test: Cellpose normalises each input it is given, and
    the app hands it blocks, so on a mosaic with uneven illumination the effective threshold drifts
    across the plate. Doing it once here removes that drift.
    """
    a = np.asarray(img, dtype=np.float32)
    p1, p99 = np.percentile(a, lo), np.percentile(a, hi)
    if p99 <= p1:
        return a
    return np.clip((a - p1) / (p99 - p1), 0.0, 1.0).astype(np.float32)


def mask_stats(labels):
    """Per-object area and elongation for a label image.

    Elongation is the major/minor axis ratio of the fitted ellipse. It is the statistic that separates
    "recovered a spindly fibroblast" from "admitted a speck": both raise the count, only the first
    raises the elongated fraction.
    """
    from skimage.measure import regionprops
    areas, elong = [], []
    for r in regionprops(np.asarray(labels, dtype=np.int32)):
        areas.append(float(r.area))
        minor = float(r.minor_axis_length)
        elong.append(float(r.major_axis_length) / minor if minor > 0 else np.nan)
    return np.array(areas, dtype=float), np.array(elong, dtype=float)


def summarise(labels):
    areas, elong = mask_stats(labels)
    n = int(areas.size)
    if not n:
        return {"n": 0, "area_median": None, "area_p10": None, "elong_median": None,
                "frac_elongated": None, "frac_small": None}
    finite = elong[np.isfinite(elong)]
    return {
        "n": n,
        "area_median": float(np.median(areas)),
        "area_p10": float(np.percentile(areas, 10)),
        "elong_median": (float(np.median(finite)) if finite.size else None),
        # >3:1 is comfortably spindly; a real pHDF sits well above it and debris does not.
        "frac_elongated": (float((finite > 3.0).mean()) if finite.size else None),
        # Objects below a quarter of the median area — where debris accumulates.
        "frac_small": float((areas < 0.25 * np.median(areas)).mean()),
    }


def save_overlay(img, labels, path, max_edge=1400):
    """The crop with mask boundaries drawn on it — the thing that actually decides which setting won."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from skimage.segmentation import find_boundaries

    step = max(1, int(np.ceil(max(img.shape[:2]) / max_edge)))
    small_img, small_lab = img[::step, ::step], np.asarray(labels)[::step, ::step]
    lo, hi = np.percentile(small_img, (2, 98))
    fig, ax = plt.subplots(figsize=(10, 10), dpi=110)
    ax.imshow(small_img, cmap="gray", vmin=lo, vmax=max(hi, lo + 1))
    edges = find_boundaries(small_lab, mode="outer")
    overlay = np.zeros(small_lab.shape + (4,), dtype=float)
    overlay[edges] = (0.15, 1.0, 0.15, 1.0)
    ax.imshow(overlay)
    ax.set_axis_off()
    fig.tight_layout(pad=0)
    fig.savefig(path, bbox_inches="tight", pad_inches=0)
    plt.close(fig)


def run_grid(img, grid, diameter=0.0):
    from raman.imaging import segment_mosaic as sm
    normalised = percentile_normalise(img)
    rows = []
    for label, kw in grid:
        # `normalize=False` only means anything if the input has already been normalised once.
        payload = normalised if kw.get("normalize") is False else img
        t0 = time.time()
        try:
            run_seg, gpu = sm.make_cellpose_runner(diameter, **kw)
            labels = run_seg(payload)
            row = summarise(labels)
            row.update(label=label, kw=kw, seconds=round(time.time() - t0, 1), gpu=bool(gpu),
                       error=None, labels=labels)
        except Exception as exc:
            row = {"label": label, "kw": kw, "n": None, "error": f"{type(exc).__name__}: {exc}",
                   "seconds": round(time.time() - t0, 1), "labels": None}
        print(f"  {label:<34} n={row.get('n')}  ({row['seconds']}s)"
              + (f"  ERROR {row['error']}" if row.get("error") else ""))
        rows.append(row)
    return rows


def write_report(rows, out_dir, bf_path, origin, shape):
    base = rows[0] if rows else None
    lines = [
        "# Segmentation tuning sweep", "",
        f"- image: `{bf_path}`",
        f"- crop: {shape[1]}x{shape[0]} px at ({origin[0]}, {origin[1]})",
        "",
        "**No ground truth was used.** A higher count is not automatically better — a lower threshold",
        "admits debris as well as cells. Read `elongated` (fraction of objects with a >3:1 axis ratio)",
        "and `small` (fraction below a quarter of the median area) alongside it: recovering spindly",
        "fibroblasts should raise `elongated`, whereas admitting noise raises `small`. Then look at the",
        "overlays, which are the actual evidence.", "",
        "| setting | cells | vs baseline | median area | elongated | small | median elong | s |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if r.get("error"):
            lines.append(f"| {r['label']} | — | — | — | — | — | — | {r['seconds']} | ")
            continue
        delta = ("—" if not base or base.get("n") in (None, 0) or r is base
                 else f"{(r['n'] - base['n']) / base['n']:+.1%}")
        def _f(v, spec="{:.2f}"):
            return "—" if v is None else spec.format(v)
        lines.append(
            f"| {r['label']} | {r['n']} | {delta} | {_f(r['area_median'], '{:.0f}')} | "
            f"{_f(r['frac_elongated'], '{:.1%}')} | {_f(r['frac_small'], '{:.1%}')} | "
            f"{_f(r['elong_median'])} | {r['seconds']} |")
    lines += ["", "## Overlays", ""]
    for r in rows:
        if r.get("png"):
            lines.append(f"### {r['label']}\n\n![{r['label']}]({os.path.basename(r['png'])})\n")
    errs = [r for r in rows if r.get("error")]
    if errs:
        lines += ["## Settings that failed", ""] + [f"- **{r['label']}** — {r['error']}" for r in errs]
    (open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8")
     .write("\n".join(lines) + "\n"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bf", required=True, help="a bright-field tiff to test on")
    ap.add_argument("--out", default="tune_out", help="output directory")
    ap.add_argument("--crop", default=None, help="x,y,w,h in full-image pixels (default: centre)")
    ap.add_argument("--size", type=int, default=2048, help="side of the default centre crop")
    ap.add_argument("--diameter", type=float, default=0.0, help="cell diameter px (0 = auto)")
    a = ap.parse_args(argv)

    crop = tuple(int(v) for v in a.crop.split(",")) if a.crop else None
    os.makedirs(a.out, exist_ok=True)
    img, origin = load_crop(a.bf, crop, a.size)
    print(f"[tune] crop {img.shape[1]}x{img.shape[0]} at {origin} from {a.bf}")
    print(f"[tune] {len(DEFAULT_GRID)} settings; diameter={a.diameter or 'auto'}")

    rows = run_grid(img, DEFAULT_GRID, diameter=a.diameter)
    for i, r in enumerate(rows):
        if r.get("labels") is None:
            continue
        png = os.path.join(a.out, f"{i:02d}_{r['label'].replace(' ', '_').replace('+', 'and')}.png")
        save_overlay(img, r["labels"], png)
        r["png"] = png
        del r["labels"]                      # keep the JSON small
    write_report(rows, a.out, a.bf, origin, img.shape)
    with open(os.path.join(a.out, "results.json"), "w", encoding="utf-8") as fh:
        json.dump(rows, fh, indent=2, default=str)
    print(f"[tune] wrote {a.out}/report.md — read it, then LOOK at the overlays before choosing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
