"""Integration test — runs the targeting pipeline on a real BF image from the
project. Skipped if the BF or test ROI aren't available (CI-safe)."""
from pathlib import Path

import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.imaging.landmark_fit import fit_pixel_to_stage
from raman.targeting.targeting import build_target_list
from raman.targeting.pointlist_export import write_point_list_csv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BF_PATH = (
    PROJECT_ROOT
    / "Single Cell Area Scan 5_26_26"
    / "Fluorescence Counter Images"
    / "260526_081658_IMM Session"
    / "260526_092800_A1 20X PL FL"
    / "A1_-1_1_1_Bright Field_001.tif"
)


@pytest.mark.skipif(not BF_PATH.exists(), reason="Real BF image not present")
def test_end_to_end_on_real_bf(tmp_path):
    from skimage.io import imread

    bf = imread(str(BF_PATH))
    if bf.ndim == 3:
        bf = bf.mean(axis=-1)

    # Use full image as ROI for this integration test (no cut-out in this BF)
    roi = np.ones(bf.shape, dtype=bool)

    # Synthetic landmarks: 4 corners of the image at known "stage" coords.
    # Pretend pixel size is 0.353 µm/px (matches the FL config in this project)
    px_um = 0.353
    H, W = bf.shape
    pixel_pts = np.array([[0, 0], [W - 1, 0], [0, H - 1], [W - 1, H - 1]], dtype=float)
    stage_pts = pixel_pts * px_um  # identity-like calibration, scaled by px size

    cal = fit_pixel_to_stage(pixel_pts, stage_pts)
    assert cal.rms_residual_um < 0.01, (
        f"Synthetic landmarks should fit perfectly, got {cal.rms_residual_um}"
    )

    # Run cellpose (slow — only in this integration test)
    from cellpose import models as cellpose_models
    if hasattr(cellpose_models, "CellposeModel"):
        model = cellpose_models.CellposeModel(gpu=False)
        masks, *_ = model.eval(bf, diameter=None)
    else:
        model = cellpose_models.Cellpose(model_type="cyto3", gpu=False)
        masks, *_ = model.eval(bf, channels=[0, 0], diameter=None)
    labels = masks.astype(np.int32)
    assert labels.max() > 0, "Cellpose found no cells in BF"

    # Build targets + write CSV
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=5, blank_min_distance_um=20.0,
        min_cell_area_um2=40.0, pixel_size_um=px_um,
    )
    cells = [t for t in targets if t.kind == "cell"]
    blanks = [t for t in targets if t.kind == "blank"]
    assert len(cells) > 0
    assert len(blanks) == 5

    out = tmp_path / "point_list.csv"
    write_point_list_csv(targets, out)
    # Round-trip: CSV is non-empty and parseable
    text = out.read_text()
    lines = text.strip().split("\n")
    assert len(lines) == len(targets)
    # Every line is 3 comma-separated fields
    for line in lines:
        assert line.count(",") == 2

    # Sanity: cell stage coords should be within the image-bounded µm range
    img_w_um = W * px_um
    img_h_um = H * px_um
    for c in cells:
        assert 0 <= c.x_um <= img_w_um + 1, f"Cell x_um={c.x_um} outside image"
        assert 0 <= c.y_um <= img_h_um + 1, f"Cell y_um={c.y_um} outside image"
