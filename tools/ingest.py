"""
ingest.py — Stage 1 driver: parse the WITEC CSV, persist interim arrays,
render sanity figures that answer "what does the chemistry look like".

This stage only parses and reports. It does NOT drop pixels, baseline-correct,
normalize, or cluster — those are later, separately-toggleable stages. The
band images shown here use a simple per-band local linear-baseline subtraction
purely for *display contrast*; the saved interim arrays are still the raw
intensities from the CSV.

Usage:
    python src/ingest.py --config configs/config.yaml [--map-id huh7_singlecell_5_26_26] [--no-figures]
"""
from __future__ import annotations

import argparse
import datetime as dt
import platform
import sys
from pathlib import Path

import numpy as np
import yaml

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))  # import from ../src
from raman.session.raman_io import (  # noqa: E402
    load_witec_map,
    build_pixel_metadata,
    save_interim,
    to_grid,
)

# Spectral regions shaded on the mean-spectrum figure — for visual orientation only.
_REGIONS = {
    "fingerprint (400–1800)": (400, 1800),
    "silent (1800–2700)": (1800, 2700),
    "CH-stretch (2700–3100)": (2700, 3100),
}


def axis_stats(wavenumbers: np.ndarray, expected_n: int | None) -> dict:
    diffs = np.diff(wavenumbers)
    return {
        "n_points": int(wavenumbers.size),
        "expected_size_graph": expected_n,
        "size_graph_match": (expected_n is None) or (int(wavenumbers.size) == int(expected_n)),
        "min_cm_1": float(wavenumbers.min()),
        "max_cm_1": float(wavenumbers.max()),
        "monotonic_increasing": bool(np.all(diffs > 0)),
        "median_step_cm_1": float(np.median(diffs)),
        "min_step_cm_1": float(diffs.min()),
        "max_step_cm_1": float(diffs.max()),
    }


def band_integral(spectra: np.ndarray, wn: np.ndarray, center: float, hw: float,
                  *, subtract_bg: bool = True, n_edge: int = 4) -> np.ndarray:
    """Sum-of-counts over [center-hw, center+hw], optionally minus a linear baseline
    drawn between the means of N edge points on each side. Mirrors the WITEC
    Control "Sum" filter with "Subtract Background" on — purely for display
    contrast, not the canonical preprocessing for downstream analysis."""
    i0 = int(np.searchsorted(wn, center - hw))
    i1 = int(np.searchsorted(wn, center + hw))
    i0 = max(i0, 0); i1 = min(i1, wn.size - 1)
    if i1 <= i0:
        i1 = min(i0 + 1, wn.size - 1)
    x = wn[i0:i1 + 1]
    win = spectra[:, i0:i1 + 1].astype(np.float64)
    if subtract_bg and win.shape[1] >= 2:
        nL = int(min(max(n_edge, 1), win.shape[1] // 2 if win.shape[1] >= 2 else 1))
        left = win[:, :nL].mean(1)
        right = win[:, -nL:].mean(1)
        xl = x[:nL].mean(); xr = x[-nL:].mean()
        slope = (right - left) / (xr - xl + 1e-12)
        base = left[:, None] + slope[:, None] * (x[None, :] - xl)
        win = win - base
    return win.sum(1)


def make_figures(rmap, fig_dir: Path, bands: list[dict], spatial_origin: str = "upper",
                 dpi: int = 130) -> list[str]:
    fig_dir.mkdir(parents=True, exist_ok=True)
    wn = rmap.wavenumbers
    spec = rmap.spectra.astype(np.float64)
    saved = []

    def shade_regions(ax):
        for lo, hi in _REGIONS.values():
            ax.axvspan(lo, hi, color="0.92", alpha=0.6, zorder=0)

    # 1) Mean / median spectrum with band markers ------------------------------
    mean = spec.mean(0)
    median = np.median(spec, 0)
    p10, p90 = np.percentile(spec, [10, 90], axis=0)
    fig, ax = plt.subplots(figsize=(11, 4.2))
    shade_regions(ax)
    ax.fill_between(wn, p10, p90, color="tab:blue", alpha=0.18, label="10–90th pct")
    ax.plot(wn, mean, color="tab:blue", lw=1.2, label="mean")
    ax.plot(wn, median, color="tab:red", lw=0.8, ls="--", label="median")
    ymin, ymax = ax.get_ylim()
    ytxt = ymax - 0.04 * (ymax - ymin)
    for b in bands:
        c = float(b["center"])
        if wn.min() <= c <= wn.max():
            ax.axvline(c, color="0.4", lw=0.6, ls=":")
            ax.text(c, ytxt, b["name"], rotation=90, ha="right", va="top",
                    fontsize=7, color="0.25")
    ax.set_xlabel("Raman shift (rel. 1/cm)"); ax.set_ylabel("Intensity (CCD cts)")
    ax.set_title(f"{rmap.map_id} — raw mean / median spectrum (n={rmap.n_pixels} px)")
    ax.legend(fontsize=8, loc="upper left")
    fig.tight_layout(); p = fig_dir / "01_mean_spectrum.png"
    fig.savefig(p, dpi=dpi); plt.close(fig); saved.append(str(p))

    # 2) Total-intensity spatial map (sum over all wavenumbers) ----------------
    total = spec.sum(1)
    grid = to_grid(total, rmap.xy, rmap.size_x, rmap.size_y)
    fig, ax = plt.subplots(figsize=(5.4, 4.6))
    im = ax.imshow(grid, origin=spatial_origin, cmap="viridis")
    ax.set_xlabel("x (px)"); ax.set_ylabel("y (px)")
    ax.set_title(f"{rmap.map_id} — total intensity / pixel\n"
                 f"(includes fluorescence baseline — dominated by acquisition variability)")
    fig.colorbar(im, ax=ax, label="Σ CCD cts (all wavenumbers)")
    fig.tight_layout(); p = fig_dir / "02_total_intensity_map.png"
    fig.savefig(p, dpi=dpi); plt.close(fig); saved.append(str(p))

    # 3) Example spectra (intensity extremes + a few random pixels) ------------
    rng = np.random.default_rng(0)
    order = np.argsort(total)
    picks = {
        "min total":  order[0],
        "10th pct":   order[int(0.10 * len(order))],
        "median":     order[len(order) // 2],
        "90th pct":   order[int(0.90 * len(order))],
        "max total":  order[-1],
    }
    rand_idx = rng.choice(rmap.n_pixels, size=3, replace=False)
    fig, ax = plt.subplots(figsize=(11, 4.2))
    shade_regions(ax)
    for lbl, idx in picks.items():
        ax.plot(wn, spec[idx], lw=0.9, label=f"{lbl} (px {idx})")
    for idx in rand_idx:
        ax.plot(wn, spec[idx], lw=0.5, color="0.55", alpha=0.7)
    ax.set_xlabel("Raman shift (rel. 1/cm)"); ax.set_ylabel("Intensity (CCD cts)")
    ax.set_title(f"{rmap.map_id} — example raw spectra (grey = random pixels)")
    ax.legend(fontsize=8, loc="upper left")
    fig.tight_layout(); p = fig_dir / "03_example_spectra.png"
    fig.savefig(p, dpi=dpi); plt.close(fig); saved.append(str(p))

    # 4) Band-image grid — what does the chemistry look like? ------------------
    # Each panel: linear-baseline-subtracted integral over [c-hw, c+hw], displayed
    # on a per-panel percentile-clipped scale so a few hot pixels don't crush
    # contrast. NOT L2 normalized so absolute biology shows through; expect some
    # acquisition-drift veining.
    n = len(bands)
    ncols = 3
    nrows = int(np.ceil(n / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(4.0 * ncols, 3.4 * nrows),
                             constrained_layout=True)
    axes = np.atleast_2d(axes).reshape(-1)
    for i, b in enumerate(bands):
        ax = axes[i]
        v = band_integral(spec, wn, float(b["center"]), float(b["hw"]),
                          subtract_bg=True, n_edge=4)
        g = to_grid(v, rmap.xy, rmap.size_x, rmap.size_y)
        vmin, vmax = np.nanpercentile(g, [2, 98])
        im = ax.imshow(g, origin=spatial_origin, cmap="magma", vmin=vmin, vmax=vmax)
        ax.set_title(f"{b['name']}\n{b['center']} ± {b['hw']} cm⁻¹", fontsize=10)
        ax.set_xticks([]); ax.set_yticks([])
        fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    for j in range(n, len(axes)):
        axes[j].axis("off")
    fig.suptitle(f"{rmap.map_id} — band images (linear-bg subtracted, 2–98% display clip)",
                 fontsize=12)
    p = fig_dir / "04_band_images.png"
    fig.savefig(p, dpi=dpi); plt.close(fig); saved.append(str(p))

    return saved


def ingest_one(map_cfg: dict, cfg: dict, root: Path, make_figs: bool) -> dict:
    raw_dir = root / cfg["paths"]["raw_dir"]
    interim_dir = root / cfg["paths"]["interim_dir"]
    reports_dir = root / cfg["paths"]["reports_dir"]
    ing = cfg["ingest"]

    src = raw_dir / map_cfg["relpath"]
    map_id = map_cfg["id"]
    meta = {k: map_cfg.get(k) for k in
            ("sample_type", "cell_line", "session_date", "objective", "laser_nm", "notes")}

    rmap = load_witec_map(
        src, map_id,
        meta=meta,
        data_marker=ing.get("data_marker", "[Data]"),
        delimiter=ing.get("delimiter", ","),
        intensity_dtype=np.dtype(ing.get("intensity_dtype", "float32")),
    )
    meta_df = build_pixel_metadata(
        rmap, um_spacing_convention=ing.get("um_spacing_convention", "extent_over_size")
    )
    out_dir = save_interim(rmap, interim_dir, meta_df)

    stats = axis_stats(rmap.wavenumbers, ing.get("expected_size_graph"))
    st = src.stat()
    log = {
        "map_id": map_id,
        "run_timestamp": dt.datetime.now().isoformat(timespec="seconds"),
        "random_seed": cfg["project"]["random_seed"],
        "source": {
            "path": str(src.relative_to(root)),
            "size_bytes": st.st_size,
            "mtime": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
        },
        "parser": {"format": ing.get("format"), "delimiter": ing.get("delimiter"),
                   "intensity_dtype": ing.get("intensity_dtype")},
        "shape": {"n_pixels": rmap.n_pixels, "n_wavenumbers": rmap.n_wavenumbers,
                  "size_x": rmap.size_x, "size_y": rmap.size_y},
        "header": rmap.header,
        "axis": stats,
        "metadata_carried": list(meta_df.columns),
        "environment": {"python": platform.python_version(), "numpy": np.__version__},
        "outputs": {"interim_dir": str(out_dir.relative_to(root))},
    }

    if make_figs:
        fig_dir = reports_dir / "figures" / map_id
        spo = cfg.get("figures", {}).get("spatial_origin", "upper")
        dpi = int(cfg.get("figures", {}).get("dpi", 130))
        bands = cfg.get("sanity_bands", [])
        log["outputs"]["figures"] = [str(Path(p).relative_to(root))
                                     for p in make_figures(rmap, fig_dir, bands,
                                                           spatial_origin=spo, dpi=dpi)]

    with (out_dir / "ingest_log.yaml").open("w") as f:
        yaml.safe_dump(log, f, sort_keys=False, allow_unicode=True)

    return log


def main():
    ap = argparse.ArgumentParser(description="Stage 1 Raman map ingestion")
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--map-id", default=None, help="ingest only this map id (default: all)")
    ap.add_argument("--no-figures", action="store_true")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    with cfg_path.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    maps = cfg["maps"]
    if args.map_id:
        maps = [m for m in maps if m["id"] == args.map_id]
        if not maps:
            raise SystemExit(f"map id {args.map_id!r} not in config")

    for m in maps:
        print(f"\n=== Ingesting {m['id']} ===")
        log = ingest_one(m, cfg, root, make_figs=not args.no_figures)
        s, a = log["shape"], log["axis"]
        print(f"  pixels={s['n_pixels']} grid={s['size_x']}x{s['size_y']} "
              f"wn={s['n_wavenumbers']}  axis [{a['min_cm_1']:.1f}, {a['max_cm_1']:.1f}] cm-1")
        print(f"  size_graph match: {a['size_graph_match']}  monotonic: {a['monotonic_increasing']}  "
              f"median step: {a['median_step_cm_1']:.3f} cm-1")
        print(f"  interim -> {log['outputs']['interim_dir']}")
        if "figures" in log["outputs"]:
            for fp in log["outputs"]["figures"]:
                print(f"  figure  -> {fp}")


if __name__ == "__main__":
    main()
