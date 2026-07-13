"""
render_bands.py — render band-image grids from EITHER the raw interim cube
OR the preprocessed cube. Output goes to reports/figures/<map_id>/bands/.

Use this to compare what bands look like with vs without preprocessing, and
to swap the band list (e.g. drop glass-contaminated 1090 in favor of NA at
785 or 1340).

CLI:
    python src/render_bands.py --config configs/config.yaml --source processed
    python src/render_bands.py --config configs/config.yaml --source raw
"""
from __future__ import annotations
import argparse
import sys
from pathlib import Path

import numpy as np
import yaml
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))  # import from ../src
from raman.session.raman_io import load_interim, to_grid
from raman.session.bands import band_integral


def load_cube(cfg: dict, root: Path, source: str, map_id: str):
    """Return (spectra, wavenumbers, xy, size_x, size_y, source_label)."""
    if source == "raw":
        rmap, _ = load_interim(root / cfg["paths"]["interim_dir"], map_id)
        return (rmap.spectra.astype(np.float64), rmap.wavenumbers,
                rmap.xy, rmap.size_x, rmap.size_y,
                "raw (CCD cts, linear-bg subtract on each band)")
    if source == "processed":
        d = root / cfg["paths"]["processed_dir"] / map_id / "processed.npz"
        z = np.load(d)
        # processed cube has already been baseline-removed + L2 normalized,
        # so do NOT subtract a band-local baseline again.
        return (z["spectra"].astype(np.float64), z["wavenumbers"],
                z["xy"], int(z["xy"][:, 0].max() + 1), int(z["xy"][:, 1].max() + 1),
                "processed (despike+arPLS+SG+L2, simple band sum)")
    raise SystemExit(f"unknown --source {source!r}")


def render_grid(spectra, wn, xy, size_x, size_y, bands, *,
                source_label: str, out_path: Path, subtract_bg: bool,
                origin: str = "upper", dpi: int = 130) -> None:
    n = len(bands); ncols = 3
    nrows = int(np.ceil(n / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(4.0 * ncols, 3.4 * nrows),
                             constrained_layout=True)
    axes = np.atleast_2d(axes).reshape(-1)
    for i, b in enumerate(bands):
        ax = axes[i]
        v = band_integral(spectra, wn, float(b["center"]), float(b["hw"]),
                          subtract_bg=subtract_bg, n_edge=4)
        g = to_grid(v, xy, size_x, size_y)
        vmin, vmax = np.nanpercentile(g, [2, 98])
        im = ax.imshow(g, origin=origin, cmap="magma", vmin=vmin, vmax=vmax)
        ax.set_title(f"{b['name']}\n{b['center']} ± {b['hw']} cm⁻¹", fontsize=10)
        ax.set_xticks([]); ax.set_yticks([])
        fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    for j in range(n, len(axes)):
        axes[j].axis("off")
    fig.suptitle(f"Band images — {source_label}\n(2–98% per-panel display clip)",
                 fontsize=11)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=dpi); plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--source", choices=["raw", "processed"], default="processed")
    ap.add_argument("--map-id", default=None)
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    with cfg_path.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    map_id = args.map_id or cfg["maps"][0]["id"]

    spectra, wn, xy, sx, sy, label = load_cube(cfg, root, args.source, map_id)
    bands = cfg.get("sanity_bands", [])

    # For raw: subtract a per-band local linear baseline (fluorescence bias removal).
    # For processed: cube already has global baseline removed — a second local
    # subtraction would over-correct, so skip it.
    subtract_bg = (args.source == "raw")

    out = root / cfg["paths"]["reports_dir"] / "figures" / map_id / "bands" / f"bands_{args.source}.png"
    spo = cfg.get("figures", {}).get("spatial_origin", "upper")
    dpi = int(cfg.get("figures", {}).get("dpi", 130))
    render_grid(spectra, wn, xy, sx, sy, bands,
                source_label=label, out_path=out,
                subtract_bg=subtract_bg, origin=spo, dpi=dpi)
    print(f"saved -> {out.relative_to(root)}")


if __name__ == "__main__":
    main()
