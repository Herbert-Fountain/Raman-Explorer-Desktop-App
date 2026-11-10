"""
targeted_acquisition.py -- end-to-end CLI: BF mosaic + landmarks -> WITec CSV.

Usage:
  python src/targeted_acquisition.py \
      --config configs/config.yaml \
      --bf path/to/bf_mosaic.tif \
      --landmarks path/to/landmarks.json \
      --pixel-size-um 0.5 \
      --out data/targeting/runs/2026-MM-DD/point_list.csv

landmarks.json schema (a tiny sidecar file you create by hand or via the napari
picker built in Task 7):

  {
    "pixel_pts": [[x0, y0], [x1, y1], [x2, y2], [x3, y3]],
    "stage_pts_um": [[X0, Y0], [X1, Y1], [X2, Y2], [X3, Y3]]
  }

Each landmark pair is one grid-corner clicked in the BF and its WITec stage µm
read off the instrument display.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import yaml
from skimage.io import imread

import os
if __package__ in (None, ""):   # run as a script (`python src/raman/targeting/targeted_acquisition.py`), not `python -m`
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # -> src/ (contains raman/)
from raman.imaging.cut_out_roi import detect_cut_out_roi
from raman.imaging.landmark_fit import fit_pixel_to_stage
from raman.targeting.targeting import build_target_list
from raman.targeting.pointlist_export import write_point_list_csv


def _run_cellpose(bf: np.ndarray) -> np.ndarray:
    """Run cellpose on the BF image; return integer label mask.

    torch's sparse invariant checks go on first, before either branch, as they do on the app's path
    (``segment_mosaic.make_cellpose_runner``). Cellpose builds its masks from a sparse tensor with the
    checks off, where a bad index is a memory error or a SEGFAULT with no traceback; with them on,
    building the tensor raises a Python ``RuntimeError`` saying which index is out of range for which
    dimension. See ``segment_mosaic._enable_sparse_invariant_checks``."""
    # Lazy import — cellpose is heavy
    from cellpose import models as cellpose_models
    from raman.imaging.segment_mosaic import _enable_sparse_invariant_checks
    _enable_sparse_invariant_checks()
    if hasattr(cellpose_models, "CellposeModel"):
        # cellpose v4 (cellpose-SAM)
        model = cellpose_models.CellposeModel(gpu=False)
        masks, *_ = model.eval(bf, diameter=None)
    else:
        # cellpose v3
        model = cellpose_models.Cellpose(model_type="cyto3", gpu=False)
        masks, *_ = model.eval(bf, channels=[0, 0], diameter=None)
    return masks.astype(np.int32)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", required=True, help="Path to YAML config")
    ap.add_argument("--bf", required=True, help="Path to BF mosaic image (TIFF/PNG)")
    ap.add_argument("--landmarks", required=True, help="Path to landmarks JSON sidecar")
    ap.add_argument("--pixel-size-um", type=float, required=True,
                    help="Physical size of one BF pixel in µm")
    ap.add_argument("--out", required=True, help="Output CSV path")
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text(encoding='utf-8'))
    tcfg = cfg["targeting"]

    # Load inputs
    bf = imread(args.bf)
    if bf.ndim == 3:
        bf = bf.mean(axis=-1)  # RGB → grayscale
    lm = json.loads(Path(args.landmarks).read_text())
    pixel_pts = np.array(lm["pixel_pts"], dtype=float)
    stage_pts = np.array(lm["stage_pts_um"], dtype=float)

    # 1. Landmark fit
    print(f"[landmark_fit] fitting with {len(pixel_pts)} landmarks...")
    cal = fit_pixel_to_stage(
        pixel_pts, stage_pts,
        min_landmarks=int(tcfg["landmark_min_count"]),
    )
    print(f"  RMS residual = {cal.rms_residual_um:.3f} µm")
    if cal.rms_residual_um > float(tcfg["landmark_max_rms_residual_um"]):
        sys.exit(
            f"ABORT: RMS residual {cal.rms_residual_um:.3f} µm exceeds "
            f"threshold {tcfg['landmark_max_rms_residual_um']} µm — "
            f"recheck landmark picks / stage readings."
        )

    # 2. Cut-out ROI
    print(f"[cut_out_roi] detecting cell-bearing region...")
    roi = detect_cut_out_roi(
        bf,
        pixel_size_um=args.pixel_size_um,
        downsample_factor=int(tcfg["roi_downsample_factor"]),
        window_size_px=int(tcfg["roi_window_size_px"]),
        buffer_um=float(tcfg["roi_buffer_um"]),
        min_component_frac=float(tcfg["roi_min_component_frac"]),
    )
    print(f"  ROI covers {roi.mean()*100:.1f}% of image")

    # 3. Cellpose segmentation (full image; filter to ROI in step 4)
    print(f"[cellpose] running segmentation...")
    labels = _run_cellpose(bf)
    print(f"  found {labels.max()} candidate cells (pre-ROI-filter)")

    # 4. Build target list
    print(f"[targeting] building target list...")
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=int(tcfg["blank_count"]),
        blank_min_distance_um=float(tcfg["blank_min_distance_um"]),
        min_cell_area_um2=float(tcfg["min_cell_area_um2"]),
        pixel_size_um=args.pixel_size_um,
        rng_seed=int(tcfg["rng_seed"]),
        centroid_erosion_px=int(tcfg.get("centroid_erosion_px", 2)),
    )
    n_cells = sum(1 for t in targets if t.kind == "cell")
    n_blanks = sum(1 for t in targets if t.kind == "blank")
    print(f"  {n_cells} cell targets + {n_blanks} blanks (after ROI filter)")

    # 5. Write CSV
    write_point_list_csv(targets, args.out)
    print(f"[pointlist_export] wrote {len(targets)} points to {args.out}")


if __name__ == "__main__":
    main()
