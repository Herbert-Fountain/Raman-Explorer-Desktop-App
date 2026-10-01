"""Re-derive, from the well zip alone, the numbers this folder rests on.

    python reproduce.py            # print the tables
    python reproduce.py --write    # also rewrite verified_numbers.json beside this file

READ-ONLY on `data/`. Nothing here writes into `data/`, and with no `--write` the
script writes nothing at all. Runtime ~40 s, nearly all of it the per-cell centroid
pass over the 3132 x 3132 label image.

What it establishes, in the order the tables print:

1.  THE COHORT.  1 059 segmented cells; 2 122 point spectra = 2 116 on cells + 6 bare
    coverslip blanks; exactly one all-zero row (cell 276, point 0), so 2 115 usable;
    142 cells carry >= 8 usable located points.
2.  THE SCALE.  The 20 manifest landmarks fit 1.518 190 9 um/px. The manifest's own
    `pixel_size_um = 0.363` and `image_um_per_px = 0.754884` are 4.18x and 2.01x too
    small and are never used here.
3.  THE PEDESTAL.  `point_spectra` are raw CCD counts with no baseline. The anti-Stokes
    region (wavenumber < -150) sits at ~691.8 counts on cells and on every blank, with
    a robust SD of 0.21 counts, so that is a constant electronic offset. A band-free
    1900-2200 window sits at ~739 counts. A locally baselined C-H band is ~33 counts.
    Therefore ~96 % of a RAW band mean is not band, per-channel sigma is 2.30 counts
    against the 27.2 a 739-photoelectron shot-noise limit would demand, and the honest
    null for a RAW band correlation is another band-free window, not zero.
4.  WHAT IS CELL SIGNAL.  Band heights above a two-flank local line, on cells and on the
    6 blanks. C-H and amide I are ~2-40x the blanks. Glass 1097 and 569 are ~0.9x the
    blanks -- the blanks are as bright there as the cells, so the strong fingerprint
    features are coverslip. Phenylalanine 1004 is NEGATIVE on cells AND on blanks, which
    is an estimator artefact of the local line, not an absence.
5.  THE WITHIN-CELL FIELD.  Within-cell Pearson r of each band height against distance
    from the cell's own mask centroid, over the 142-cell cohort, with a cluster bootstrap
    over whole cells. C-H, amide I and the substrate residual at glass 1097 all fall
    together; the band-free window does not. The fall is amount, not composition.

Every band height uses the same estimator (`band_local`) for cells, blanks and controls.
That identity is the point: a control is only a control if it goes through the same code.

float64 throughout. Cluster bootstrap seed = 20260923 (4 000 draws).
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import zipfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "src"))

WELL = os.path.join(
    REPO, "data", "targeting", "sessions",
    "Doxo Aquisition Test Attempt 2 9_22_26.rexp", "wells", "A5.zip",
)
SEED = 20260923

# Bands: (lo, hi, low flank, high flank) in cm-1. Heights are the window mean minus the
# straight line through the two flank means. No stiffness parameter, so nothing to tune.
BANDS = {
    "CH_2934":    (2884, 2984, (2700, 2760), (3080, 3140)),
    "CH2_2850":   (2835, 2865, (2700, 2760), (3080, 3140)),
    "CH3_2930":   (2915, 2955, (2700, 2760), (3080, 3140)),
    "amide_1655": (1630, 1680, (1500, 1530), (1760, 1800)),
    "glass_1097": (1077, 1117, (1010, 1040), (1160, 1190)),
    "glass_569":  (549, 589, (500, 520), (620, 650)),
    "phe_1004":   (995, 1015, (960, 985), (1025, 1045)),
    "null_1980":  (1960, 2000, (1900, 1930), (2030, 2060)),
    "null_2100":  (2080, 2120, (2030, 2060), (2150, 2180)),
    "line_2443":  (2430, 2460, (2330, 2400), (2500, 2570)),
}


def widx(wn, lo, hi):
    return np.where((wn >= lo) & (wn <= hi))[0]


def band_local(S, wn, lo, hi, flo, fhi):
    b, f1, f2 = widx(wn, lo, hi), widx(wn, *flo), widx(wn, *fhi)
    x1, x2 = wn[f1].mean(), wn[f2].mean()
    y1, y2 = S[:, f1].mean(1), S[:, f2].mean(1)
    base = y1 + (y2 - y1) * (wn[b].mean() - x1) / (x2 - x1)
    return S[:, b].mean(1) - base


def med_boot(vals, n=4000, seed=SEED):
    v = np.asarray(vals, float)
    v = v[np.isfinite(v)]
    rng = np.random.default_rng(seed)
    meds = np.median(v[rng.integers(0, len(v), size=(n, len(v)))], axis=1)
    return float(np.median(v)), float(np.percentile(meds, 2.5)), float(np.percentile(meds, 97.5))


def main(write=False):
    out = {}
    z = zipfile.ZipFile(WELL)
    man = json.loads(z.read("manifest.json"))
    br = np.load(io.BytesIO(z.read("band_results.npz")), allow_pickle=True)
    lab = np.load(io.BytesIO(z.read("labels.npz")), allow_pickle=True)
    labels = lab[lab.files[0]]

    wn = br["wavenumbers"].astype(np.float64)
    S = br["point_spectra"].astype(np.float64)
    kinds = br["point_kinds"]
    cid = br["point_cell_ids"].astype(int)
    sub = br["point_sub"].astype(int)
    cellm, blankm = kinds == "cell", kinds == "blank"
    dead = np.abs(S).max(1) == 0
    live = ~dead

    u = np.unique(labels)
    u = u[u > 0]
    print("=" * 74)
    print("1. THE COHORT")
    print("=" * 74)
    out["n_segmented_cells"] = int(len(u))
    out["max_label"] = int(u.max())
    out["labels_shape"] = list(labels.shape)
    out["n_point_spectra"] = int(len(cid))
    out["n_cell_points"] = int(cellm.sum())
    out["n_blank_points"] = int(blankm.sum())
    out["dead_rows"] = [f"c{cid[i]}_p{sub[i]}" for i in np.where(dead)[0]]
    out["n_usable_cell_points"] = int((cellm & live).sum())
    print(f"  segmented cells (labels.npz)      {out['n_segmented_cells']}"
          f"   (max label {out['max_label']}, image {labels.shape[0]}x{labels.shape[1]})")
    print(f"  point spectra                     {out['n_point_spectra']}"
          f"  = {out['n_cell_points']} on cells + {out['n_blank_points']} bare-coverslip blanks")
    print(f"  all-zero rows                     {out['dead_rows']}"
          f"  -> {out['n_usable_cell_points']} usable cell points")

    print()
    print("=" * 74)
    print("2. THE SCALE")
    print("=" * 74)
    from raman.imaging.registration import apply_inverse_similarity, fit_similarity
    lms = man["landmarks"]
    px = np.array([[l["pixel"][0], l["pixel"][1]] for l in lms], float)
    stg = np.array([[l["stage"][0], l["stage"][1]] for l in lms], float)
    fit = fit_similarity(px, stg)
    scale = float(abs(fit.a))
    out["n_landmarks"] = len(lms)
    out["um_per_px_landmark_fit"] = scale
    out["manifest_pixel_size_um"] = man.get("pixel_size_um")
    out["manifest_image_um_per_px"] = man.get("image_um_per_px")
    print(f"  landmarks used                    {len(lms)}")
    print(f"  landmark-fit scale                {scale!r} um/px")
    print(f"  manifest pixel_size_um            {man.get('pixel_size_um')}"
          f"   ({scale / float(man['pixel_size_um']):.4f}x too small)")
    print(f"  manifest image_um_per_px          {man.get('image_um_per_px')}"
          f"   ({scale / float(man['image_um_per_px']):.4f}x too small)")

    print()
    print("=" * 74)
    print("3. THE PEDESTAL  (the spectra are raw counts, no baseline)")
    print("=" * 74)
    nullw = widx(wn, 1900, 2200)
    anti = np.where(wn < -150)[0]
    ac = S[cellm & live][:, anti].mean(1)
    lvl_c = float(np.median(S[cellm & live][:, nullw].mean(1)))
    lvl_b = float(np.median(S[blankm][:, nullw].mean(1)))
    floor_c = float(np.median(ac))
    floor_sd = float(1.4826 * np.median(np.abs(ac - np.median(ac))))
    d2 = np.diff(S[:, nullw], n=2, axis=1)
    sig = 1.4826 * np.median(np.abs(d2 - np.median(d2, axis=1, keepdims=True)), axis=1) / np.sqrt(6)
    sigma = float(np.median(sig[cellm & live]))
    rawCH = S[:, widx(wn, 2884, 2984)].mean(1)
    rawCH_c = float(np.median(rawCH[cellm & live]))
    blCH_c = float(np.median(band_local(S, wn, *BANDS["CH_2934"])[cellm & live]))
    out["pedestal"] = {
        "anti_stokes_floor_counts_cells": floor_c,
        "anti_stokes_floor_robust_sd_counts": floor_sd,
        "anti_stokes_floor_counts_blanks": [float(v) for v in S[blankm][:, anti].mean(1)],
        "null_window_cm1": [1900, 2200],
        "null_window_level_counts_cells": lvl_c,
        "null_window_level_counts_blanks": lvl_b,
        "per_channel_sigma_counts": sigma,
        "shot_noise_if_level_were_photoelectrons": float(np.sqrt(lvl_c)),
        "raw_CH_window_mean_counts_cells": rawCH_c,
        "baselined_CH_counts_cells": blCH_c,
        "frac_of_raw_band_mean_that_is_not_band": 1.0 - blCH_c / rawCH_c,
        "frac_negative_values_in_crop": float((S[live][:, widx(wn, 370, 3100)] < 0).mean()),
    }
    print(f"  anti-Stokes floor (cells)         {floor_c:.4f} counts, robust SD {floor_sd:.4f}")
    print(f"  anti-Stokes floor (each blank)    "
          + " ".join(f"{v:.2f}" for v in S[blankm][:, anti].mean(1)))
    print(f"  band-free 1900-2200 level         {lvl_c:.4f} counts (cells), {lvl_b:.4f} (blanks)")
    print(f"  raw C-H window mean               {rawCH_c:.4f} counts")
    print(f"  locally baselined C-H             {blCH_c:.4f} counts")
    print(f"  -> not band                       {100 * out['pedestal']['frac_of_raw_band_mean_that_is_not_band']:.2f} %"
          "  of a RAW band mean")
    print(f"  per-channel sigma                 {sigma:.4f} counts"
          f"   vs {np.sqrt(lvl_c):.2f} if the level were photoelectrons")
    print(f"  negative values inside the crop   {out['pedestal']['frac_negative_values_in_crop']:.4f}"
          "   (nothing has been baselined)")

    print()
    print("=" * 74)
    print("4. WHAT IS CELL SIGNAL  (counts above a two-flank local line)")
    print("=" * 74)
    V = {k: band_local(S, wn, *v) for k, v in BANDS.items()}
    print(f"  {'band':12s} {'cells med':>10s} {'blanks med':>11s} {'blank sd':>9s} {'blank/cell':>11s}")
    out["bands"] = {}
    for k, v in V.items():
        c = float(np.median(v[cellm & live]))
        b = float(np.median(v[blankm]))
        bsd = float(v[blankm].std(ddof=1))
        ratio = b / c if c != 0 else float("nan")
        out["bands"][k] = {"cells_median_counts": c, "blanks_median_counts": b,
                           "blanks_sd_counts": bsd, "blank_over_cell": ratio}
        print(f"  {k:12s} {c:10.2f} {b:11.2f} {bsd:9.2f} {ratio:11.4f}")
    print("  (blank/cell near 1 means the blanks are as bright there as the cells:")
    print("   glass 1097 and glass 569 are coverslip, not cell chemistry.)")

    print()
    print("=" * 74)
    print("5. THE WITHIN-CELL FIELD  (amount, not composition)")
    print("=" * 74)
    stage = {}
    for line in z.read("point_list.csv").decode("utf-8-sig").splitlines():
        p = line.split(",")
        m = re.match(r"c(\d+)_p(\d+)$", p[0])
        if m:
            stage[(int(m.group(1)), int(m.group(2)))] = (float(p[1]), float(p[2]))
    ok = np.array([bool(cellm[i]) and (cid[i], sub[i]) in stage for i in range(len(cid))])
    st = np.array([stage[(cid[i], sub[i])] if ok[i] else (np.nan, np.nan) for i in range(len(cid))])
    pxy = np.full_like(st, np.nan)
    pxy[ok] = apply_inverse_similarity(fit, st[ok])
    H, W = labels.shape
    xi = np.clip(np.round(pxy[:, 0]), 0, W - 1)
    yi = np.clip(np.round(pxy[:, 1]), 0, H - 1)
    inown = np.zeros(len(cid), bool)
    for i in np.where(ok)[0]:
        inown[i] = labels[int(yi[i]), int(xi[i])] == cid[i]
    cents = {}
    for c in np.unique(cid[ok]):
        ys, xs = np.where(labels == c)
        cents[c] = (xs.mean(), ys.mean())
    rad = np.full(len(cid), np.nan)
    for i in np.where(ok)[0]:
        cx, cy = cents[cid[i]]
        rad[i] = np.hypot(pxy[i, 0] - cx, pxy[i, 1] - cy) * scale
    use = ok & live
    cells = [c for c in np.unique(cid[use]) if (use & (cid == c)).sum() >= 8]
    npts = int(sum((use & (cid == c)).sum() for c in cells))
    out["geometry"] = {
        "points_with_a_stage_coordinate": int(ok.sum()),
        "points_inside_their_own_mask": int(inown.sum()),
        "n_cells_ge8_usable_points": len(cells),
        "n_points_in_cohort": npts,
        "median_within_cell_point_span_um": float(np.median(
            [rad[use & (cid == c)].max() - rad[use & (cid == c)].min() for c in cells])),
    }
    print(f"  points with a stage coordinate    {ok.sum()}")
    print(f"  points inside their own mask      {inown.sum()} / {ok.sum()}")
    print(f"  cohort                            {len(cells)} cells with >= 8 usable points"
          f"  ({npts} points)")

    def wc(x, y):
        rs = []
        for c in cells:
            m = use & (cid == c)
            a, b = x[m], y[m]
            if np.std(a) == 0 or np.std(b) == 0:
                continue
            rs.append(np.corrcoef(a, b)[0, 1])
        rs = np.array(rs)
        med, lo, hi = med_boot(rs)
        return med, lo, hi, float((rs < 0).mean()), len(rs)

    print()
    print(f"  {'quantity':12s} {'median r vs distance from centroid':>36s}  {'% negative':>10s}")
    out["within_cell_r_vs_centroid_distance"] = {}
    for k in ["CH_2934", "amide_1655", "CH3_2930", "CH2_2850", "glass_1097", "glass_569",
              "phe_1004", "null_1980", "null_2100", "line_2443"]:
        med, lo, hi, fn, n = wc(V[k], rad)
        out["within_cell_r_vs_centroid_distance"][k] = {
            "median_r": med, "ci95": [lo, hi], "frac_negative": fn, "n_cells": n}
        print(f"  {k:12s} {med:+18.4f} [{lo:+.4f}, {hi:+.4f}]  {100 * fn:9.1f}%")
    med, lo, hi, fn, n = wc(rawCH, rad)
    out["within_cell_r_vs_centroid_distance"]["RAW_CH_window_mean"] = {
        "median_r": med, "ci95": [lo, hi], "frac_negative": fn, "n_cells": n}
    print(f"  {'RAW CH mean':12s} {med:+18.4f} [{lo:+.4f}, {hi:+.4f}]  {100 * fn:9.1f}%"
          "   <- raw or baselined, same slope")
    print()
    print("  How to read this. The two band-free windows are the null and they do not")
    print("  fall, so the design is calibrated. Glass 1097 DOES fall (-0.44 here; -0.68")
    print("  under the NNLS-referenced estimator in within-cell-fields-2026-09-23), on a")
    print("  band that cannot be the cell's chemistry -- so a band falling toward the cell")
    print("  edge is not evidence of composition. Phe 1004 'falls' too, and its height is")
    print("  negative on the blanks as well: that is the local line under a glass shoulder,")
    print("  not phenylalanine. The C-H trend is the same raw or baselined, so it is not a")
    print("  pedestal artefact either. What varies across a cell is how much cell was in")
    print("  the probe volume.")

    if write:
        p = os.path.join(HERE, "verified_numbers.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1, sort_keys=False)
        print()
        print("wrote", p)
    return out


if __name__ == "__main__":
    main(write="--write" in sys.argv)
