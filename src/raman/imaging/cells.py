"""
cells.py — Stage 4a: segment cells, classify by Raman-scan coverage, extract
per-cell mean spectra, save artifacts.

Reads: data/processed/<map_id>/processed.npz (Stage 3),
       data/interim/<map_id>/registration.json (Stage 2),
       the FL DAPI and BF TIFFs from cfg['registration'].

Writes (under data/processed/<map_id>/):
       cell_labels.npy, cells.parquet, per_cell_spectra.npz, cells_log.yaml
       and reports/figures/<map_id>/cells/segmentation_qc.png

Failure handling: if BF mask validation fails AND --allow-nucleus-only was not
passed, exits non-zero with a clear error. The QC figure is still written.

CLI:
    python src/cells.py --config configs/config.yaml [--map-id <id>] [--allow-nucleus-only] [--no-figures]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import platform
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

if __package__ in (None, ""):   # run as a script (`python src/raman/imaging/cells.py`), not `python -m`
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # -> src/ (contains raman/)
from raman.core import app_config

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from raman.imaging.registration import Similarity
from raman.imaging.segmentation import (
    segment_dapi_markers, segment_bf_mask, validate_bf_mask, watershed_cells,
)
from raman.imaging.cell_extraction import (
    scan_polygon_in_fl, compute_coverage_pct,
    raman_pixels_per_cell, per_cell_mean_spectrum,
)
from raman.imaging.register_landmarks import resolve_paths, load_image


def _classify_coverage(cov_pct: float, full_pct: float, partial_pct: float) -> str:
    if cov_pct >= full_pct:
        return "full"
    if cov_pct >= partial_pct:
        return "partial"
    return "outside"


def _filter_labels(labels: np.ndarray, *,
                   min_area_px: int, drop_border: bool) -> np.ndarray:
    """Drop small labels + (optionally) any label touching the FL image border.
    Renumber the survivors 1..K."""
    from skimage.measure import regionprops
    H, W = labels.shape
    keep_ids = []
    for rp in regionprops(labels):
        if rp.area < min_area_px:
            continue
        if drop_border:
            minr, minc, maxr, maxc = rp.bbox
            if minr == 0 or minc == 0 or maxr == H or maxc == W:
                continue
        keep_ids.append(rp.label)
    out = np.zeros_like(labels)
    for new_id, old_id in enumerate(keep_ids, start=1):
        out[labels == old_id] = new_id
    return out


def _save_qc_figure(dapi, dapi_mask, bf, bf_mask, labels, scan_polygon,
                    out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(2, 3, figsize=(14, 9))
    axes[0, 0].imshow(dapi, cmap="gray"); axes[0, 0].set_title("DAPI raw")
    axes[0, 1].imshow(dapi_mask, cmap="gray"); axes[0, 1].set_title("DAPI markers (mask)")
    axes[0, 2].imshow(labels > 0, cmap="gray"); axes[0, 2].set_title("Cell labels (binary)")
    axes[1, 0].imshow(bf, cmap="gray"); axes[1, 0].set_title("BF raw")
    axes[1, 1].imshow(bf_mask, cmap="gray"); axes[1, 1].set_title("BF mask")
    from skimage.color import label2rgb
    axes[1, 2].imshow(label2rgb(labels, bg_label=0))
    poly = np.vstack([scan_polygon, scan_polygon[:1]])
    axes[1, 2].plot(poly[:, 0], poly[:, 1], "y-", linewidth=2)
    axes[1, 2].set_title("Watershed labels + scan rectangle (yellow)")
    for ax in axes.flat:
        ax.set_xticks([]); ax.set_yticks([])
    fig.tight_layout()
    fig.savefig(out_path, dpi=130); plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description="Stage 4a: per-cell extraction")
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--map-id", default=None)
    ap.add_argument("--allow-nucleus-only", action="store_true",
                    help="If BF validation fails, fall back to nucleus-only labels "
                         "(every cell = its DAPI marker, no cytoplasm).")
    ap.add_argument("--no-figures", action="store_true")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    cfg = app_config.load_config(cfg_path)   # D1b: UTF-8 read + fail-fast validation (was yaml.safe_load)
    paths = resolve_paths(cfg, root)
    map_id = args.map_id or paths["map_id"]
    interim_dir = root / cfg["paths"]["interim_dir"] / map_id
    processed_dir = root / cfg["paths"]["processed_dir"] / map_id
    processed_dir.mkdir(parents=True, exist_ok=True)
    fig_dir = root / cfg["paths"]["reports_dir"] / "figures" / map_id / "cells"

    ccfg = cfg["cells"]
    um_per_px = float(ccfg["fl_um_per_px"])
    px_per_um2 = 1.0 / (um_per_px ** 2)
    min_nucleus_px = int(np.ceil(float(ccfg["dapi_min_nucleus_area_um2"]) * px_per_um2))
    min_cell_px = int(np.ceil(float(ccfg["min_cell_area_um2"]) * px_per_um2))
    _peak_um = ccfg.get("dapi_min_peak_distance_um")
    min_peak_distance_px = (int(np.ceil(float(_peak_um) / um_per_px))
                            if _peak_um else None)

    print(f"\n=== cells.py — {map_id} ===")
    print(f"  loading FL DAPI: {paths['fl_dapi'].name}")
    dapi = load_image(paths["fl_dapi"])
    print(f"  loading FL BF:   {paths['fl_bf'].name}")
    bf = load_image(paths["fl_bf"])

    seed_mode = "peak-on-DT" if min_peak_distance_px else "legacy-cc"
    print(f"  DAPI segmentation (min_area_px={min_nucleus_px}, seed={seed_mode}"
          + (f", min_peak_dist={min_peak_distance_px}px ~ {_peak_um}um" if min_peak_distance_px else "")
          + ")...")
    dapi_markers = segment_dapi_markers(
        dapi,
        sigma_px=float(ccfg["dapi_gaussian_sigma_px"]),
        otsu_offset=float(ccfg["dapi_otsu_offset"]),
        min_area_px=min_nucleus_px,
        erode_radius_px=int(ccfg["dapi_erode_radius_px"]),
        min_peak_distance_px=min_peak_distance_px,
    )
    n_markers = int(dapi_markers.max())
    print(f"    -> {n_markers} markers")

    print(f"  BF segmentation...")
    bf_mask = segment_bf_mask(
        bf,
        sigma_px=float(ccfg["bf_gaussian_sigma_px"]),
        otsu_offset=float(ccfg["bf_otsu_offset"]),
        close_radius_px=int(ccfg["bf_morph_close_radius_px"]),
        open_radius_px=int(ccfg.get("bf_morph_open_radius_px", 0)),
        fill_holes=bool(ccfg["bf_fill_holes"]),
    )
    ok, reason = validate_bf_mask(
        bf_mask, dapi_markers,
        min_fraction=float(ccfg["bf_min_mask_fraction"]),
        max_fraction=float(ccfg["bf_max_mask_fraction"]),
    )

    seg_method: str
    if ok:
        seg_method = "watershed"
        labels_raw = watershed_cells(dapi_markers, bf_mask)
    else:
        if not args.allow_nucleus_only:
            if not args.no_figures:
                reg_path = interim_dir / "registration.json"
                if reg_path.exists():
                    t = Similarity.from_dict(json.loads(reg_path.read_text())["similarity"])
                    poly = scan_polygon_in_fl(t)
                else:
                    poly = np.array([[0, 0], [0, 0], [0, 0], [0, 0]], float)
                _save_qc_figure(dapi, dapi_markers > 0, bf, bf_mask,
                                np.zeros_like(dapi_markers), poly,
                                fig_dir / "segmentation_qc.png")
            log = {
                "map_id": map_id, "status": "failed",
                "failed_check": "validate_bf_mask",
                "reason": reason,
                "run_timestamp": dt.datetime.now().isoformat(timespec="seconds"),
            }
            (processed_dir / "cells_log.yaml").write_text(yaml.safe_dump(log, sort_keys=False))
            print(f"  ERROR: {reason}")
            print(f"  QC figure: {fig_dir / 'segmentation_qc.png'}")
            print(f"  cells_log: {processed_dir / 'cells_log.yaml'}")
            print(f"  To proceed with nucleus-only labels (no measured cytoplasm), "
                  f"re-run with --allow-nucleus-only.")
            sys.exit(2)
        seg_method = "nucleus_only"
        labels_raw = dapi_markers.copy()
        print(f"  WARNING: BF validation failed ({reason})")
        print(f"  Falling back to nucleus_only labels per --allow-nucleus-only flag.")

    labels = _filter_labels(labels_raw, min_area_px=min_cell_px,
                            drop_border=bool(ccfg["drop_border_cells"]))
    n_cells = int(labels.max())
    print(f"  {n_cells} cells after area + border filtering")
    if n_cells == 0:
        # Spec: watershed that produces no surviving labels must abort loudly.
        if not args.no_figures:
            poly_for_qc = scan_polygon_in_fl(
                Similarity.from_dict(json.loads((interim_dir / "registration.json").read_text())["similarity"])
            )
            _save_qc_figure(dapi, dapi_markers > 0, bf, bf_mask,
                            np.zeros_like(dapi_markers), poly_for_qc,
                            fig_dir / "segmentation_qc.png")
        log = {
            "map_id": map_id, "status": "failed",
            "failed_check": "no_cells_after_filtering",
            "reason": ("Watershed + area + border filtering produced 0 cells. "
                       "Check DAPI/BF segmentation parameters and the QC figure."),
            "seg_method": seg_method,
            "n_dapi_markers": n_markers,
            "run_timestamp": dt.datetime.now().isoformat(timespec="seconds"),
        }
        (processed_dir / "cells_log.yaml").write_text(yaml.safe_dump(log, sort_keys=False))
        print(f"  ERROR: {log['reason']}")
        sys.exit(2)

    reg_path = interim_dir / "registration.json"
    t = Similarity.from_dict(json.loads(reg_path.read_text())["similarity"])
    proc_npz = np.load(processed_dir / "processed.npz")
    spectra = proc_npz["spectra"].astype(np.float64)
    wn = proc_npz["wavenumbers"]
    raman_xy = proc_npz["xy"]

    scan_poly = scan_polygon_in_fl(t)
    coverage = compute_coverage_pct(labels, scan_poly)

    from skimage.measure import regionprops
    # Pre-compute per-cell mean FL channel intensities by passing the FL images
    # as intensity_image arguments. regionprops returns intensity_mean as a
    # scalar (gray) — exactly what we want for "Hoechst Intensity" / "Bright
    # Field Intensity" scatter axes.
    rprops_dapi = {rp.label: rp for rp in regionprops(labels, intensity_image=dapi)}
    rprops_bf   = {rp.label: rp for rp in regionprops(labels, intensity_image=bf)}
    rows = []
    for rp in regionprops(labels):
        cid = int(rp.label)
        cov = float(coverage.get(cid, 0.0))
        scan_class = _classify_coverage(cov, float(ccfg["coverage_full_pct"]),
                                        float(ccfg["coverage_partial_pct"]))
        mean_dapi = float(rprops_dapi[cid].intensity_mean) if cid in rprops_dapi else float("nan")
        mean_bf   = float(rprops_bf[cid].intensity_mean)   if cid in rprops_bf   else float("nan")
        rows.append({
            "cell_id": cid,
            "centroid_x_fl": float(rp.centroid[1]),
            "centroid_y_fl": float(rp.centroid[0]),
            "centroid_x_um": float(rp.centroid[1]) * um_per_px,
            "centroid_y_um": float(rp.centroid[0]) * um_per_px,
            "area_um2": float(rp.area) * (um_per_px ** 2),
            "mean_dapi_intensity": mean_dapi,
            "mean_bf_intensity":   mean_bf,
            "coverage_pct": cov,
            "scan_class": scan_class,
            "bbox_min_row": int(rp.bbox[0]),
            "bbox_min_col": int(rp.bbox[1]),
            "bbox_max_row": int(rp.bbox[2]),
            "bbox_max_col": int(rp.bbox[3]),
            "seg_method": seg_method,
        })

    cell_to_raman = raman_pixels_per_cell(labels, t, raman_xy)
    cell_ids = np.array([r["cell_id"] for r in rows], dtype=np.int32)
    per_cell = per_cell_mean_spectrum(spectra, cell_to_raman,
                                      n_cells=cell_ids.size, n_wn=wn.size,
                                      cell_ids=cell_ids)
    for r in rows:
        r["n_raman_px"] = int(cell_to_raman.get(r["cell_id"], np.array([])).size)

    df = pd.DataFrame(rows)
    df = df[["cell_id", "centroid_x_fl", "centroid_y_fl",
             "centroid_x_um", "centroid_y_um", "area_um2",
             "mean_dapi_intensity", "mean_bf_intensity",
             "n_raman_px", "coverage_pct", "scan_class",
             "bbox_min_row", "bbox_min_col", "bbox_max_row", "bbox_max_col",
             "seg_method"]]

    np.save(processed_dir / "cell_labels.npy", labels.astype(np.uint16))
    df.to_parquet(processed_dir / "cells.parquet", index=False)
    np.savez(processed_dir / "per_cell_spectra.npz",
             spectra=per_cell.astype(np.float32),
             wavenumbers=wn,
             cell_ids=cell_ids)

    counts = df["scan_class"].value_counts().to_dict()
    n_px_in = df.loc[df["scan_class"] != "outside", "n_raman_px"]
    log = {
        "map_id": map_id,
        "status": "ok",
        "run_timestamp": dt.datetime.now().isoformat(timespec="seconds"),
        "seg_method": seg_method,
        "n_dapi_markers": n_markers,
        "n_cells_after_filtering": int(n_cells),
        "cells_by_class": {k: int(v) for k, v in counts.items()},
        "raman_px_per_cell": {
            "min": int(n_px_in.min()) if len(n_px_in) else 0,
            "median": float(n_px_in.median()) if len(n_px_in) else 0.0,
            "max": int(n_px_in.max()) if len(n_px_in) else 0,
        },
        "params": dict(ccfg),
        "environment": {"python": platform.python_version(),
                        "numpy": np.__version__},
    }
    (processed_dir / "cells_log.yaml").write_text(yaml.safe_dump(log, sort_keys=False))
    print(f"  cells by class: {counts}")
    print(f"  Raman px / cell (in-scan): min={log['raman_px_per_cell']['min']}, "
          f"median={log['raman_px_per_cell']['median']}, "
          f"max={log['raman_px_per_cell']['max']}")

    if not args.no_figures:
        _save_qc_figure(dapi, dapi_markers > 0, bf, bf_mask, labels, scan_poly,
                        fig_dir / "segmentation_qc.png")
        print(f"  QC figure -> {(fig_dir / 'segmentation_qc.png').relative_to(root)}")

    print(f"  artifacts -> {processed_dir.relative_to(root)}")


if __name__ == "__main__":
    main()
