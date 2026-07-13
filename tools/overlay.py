"""
overlay.py — apply a saved registration to ANY band from the processed cube
and render the overlay on top of the FL channel of choice (BF or DAPI).

Reuses the similarity transform from data/interim/<map_id>/registration.json
and the processed cube from data/processed/<map_id>/processed.npz.

CLI:
    python src/overlay.py --config configs/config.yaml --band-name "Lipid CH2 bend" --fl dapi
    python src/overlay.py --config configs/config.yaml --band-name "CH stretch" --fl bf

Outputs go to reports/figures/<map_id>/overlay/biology/.
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import yaml
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))  # import from ../src
from raman.session.raman_io import to_grid
from raman.session.bands import band_integral
from raman.imaging.registration import Similarity, warp_image_into_target_frame, make_alpha_overlay
from raman.imaging.register_landmarks import resolve_paths, load_image, _percentile_clip


def _band_image_from_processed(npz_path: Path, center: float, hw: float) -> tuple[np.ndarray, tuple]:
    """Build a (size_y, size_x) band image from the processed cube. The cube
    is already baseline-removed + L2 normalized, so no local bg subtraction."""
    z = np.load(npz_path)
    spectra = z["spectra"].astype(np.float64); wn = z["wavenumbers"]; xy = z["xy"]
    sx = int(xy[:, 0].max() + 1); sy = int(xy[:, 1].max() + 1)
    v = band_integral(spectra, wn, center, hw, subtract_bg=False)
    return to_grid(v, xy, sx, sy), (sx, sy)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--band-name", default="Lipid CH2 bend",
                    help="must match a name in cfg['sanity_bands']")
    ap.add_argument("--fl", choices=["bf", "dapi"], default="dapi")
    ap.add_argument("--tint", default="orange",
                    help="overlay color: 'orange'/'magenta'/'cyan'/'lime' or 'R,G,B' floats")
    ap.add_argument("--alpha", type=float, default=0.65)
    ap.add_argument("--source", choices=["processed", "raw"], default="processed")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    with cfg_path.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    paths = resolve_paths(cfg, root)
    band_cfg = next((b for b in cfg["sanity_bands"] if b["name"] == args.band_name), None)
    if band_cfg is None:
        raise SystemExit(f"--band-name {args.band_name!r} not in cfg['sanity_bands']")

    reg_path = paths["interim_map_dir"] / "registration.json"
    if not reg_path.exists():
        raise SystemExit(f"no registration found at {reg_path}; run register_landmarks.py first")
    reg_json = json.loads(reg_path.read_text())
    t = Similarity.from_dict(reg_json["similarity"])

    if args.source == "processed":
        npz = root / cfg["paths"]["processed_dir"] / paths["map_id"] / "processed.npz"
        raman_img, _ = _band_image_from_processed(npz, float(band_cfg["center"]),
                                                  float(band_cfg["hw"]))
    else:
        from raman.session.raman_io import load_interim
        rmap, _ = load_interim(root / cfg["paths"]["interim_dir"], paths["map_id"])
        v = band_integral(rmap.spectra.astype(np.float64), rmap.wavenumbers,
                          float(band_cfg["center"]), float(band_cfg["hw"]),
                          subtract_bg=True)
        raman_img = to_grid(v, rmap.xy, rmap.size_x, rmap.size_y)

    fl_path = paths["fl_bf"] if args.fl == "bf" else paths["fl_dapi"]
    fl_img = load_image(fl_path)

    warped = warp_image_into_target_frame(raman_img, t, fl_img.shape,
                                          order=1, mode="constant", cval=np.nan)

    tint_map = {"orange": (1.0, 0.55, 0.0), "magenta": (1.0, 0.0, 1.0),
                "cyan": (0.0, 1.0, 1.0), "lime": (0.4, 1.0, 0.2)}
    if args.tint in tint_map:
        color = tint_map[args.tint]
    else:
        color = tuple(float(c) for c in args.tint.split(","))

    fl_disp = _percentile_clip(fl_img, 1.0, 99.5)
    if args.fl == "dapi":
        base = np.stack([np.zeros_like(fl_disp), np.zeros_like(fl_disp), fl_disp], axis=-1)
    else:
        base = np.stack([fl_disp, fl_disp, fl_disp], axis=-1)
    out = make_alpha_overlay(base, warped, color=color, alpha_scale=args.alpha,
                             layer_lo_pct=5.0, layer_hi_pct=99.0)

    out_dir = paths["fig_dir"] / "biology"
    out_dir.mkdir(parents=True, exist_ok=True)
    safe = args.band_name.replace(" ", "_").replace("/", "-")
    out_path = out_dir / f"{safe}_{int(band_cfg['center'])}_on_{args.fl}_{args.source}.png"

    fig, ax = plt.subplots(figsize=(8, 8))
    ax.imshow(out, interpolation="bilinear")
    ax.set_title(f"{args.fl.upper()} + Raman {band_cfg['name']} "
                 f"({band_cfg['center']}±{band_cfg['hw']} cm⁻¹, {args.source}) "
                 f"\n[α {args.alpha:.2f}, similarity scale {t.scale:.2f} FL-px/Raman-px]",
                 fontsize=10)
    ax.set_xticks([]); ax.set_yticks([])
    fig.tight_layout(); fig.savefig(out_path, dpi=150); plt.close(fig)
    print(f"saved -> {out_path.relative_to(root)}")


if __name__ == "__main__":
    main()
