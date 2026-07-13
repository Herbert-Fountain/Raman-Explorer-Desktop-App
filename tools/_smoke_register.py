"""Smoke test the registration pipeline end-to-end without the GUI.

Synthesizes a plausible landmark set (4 corners of the Raman scan mapped to a
plausible region in the FL image) and runs do_fit_and_save. The resulting
overlay won't be biologically meaningful, but if it RUNS and produces
finite-valued, correctly-shaped outputs, the plumbing is correct.
"""
from pathlib import Path
import sys, os, json
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))  # repo/src (contains raman/)
import numpy as np
from raman.core import app_config

import matplotlib
matplotlib.use("Agg")

from raman.session.raman_io import load_interim
from raman.session.bands import band_image
from raman.imaging.register_landmarks import resolve_paths, load_image, do_fit_and_save

cfg_path = Path(r"C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\configs\config.yaml")
cfg = app_config.load_config(cfg_path)   # D1b: UTF-8 read + fail-fast validation (was yaml.safe_load)
root = cfg_path.parent.parent
paths = resolve_paths(cfg, root)

rmap, _ = load_interim(root / cfg["paths"]["interim_dir"], paths["map_id"])
band_cfg = next(b for b in cfg["sanity_bands"] if b["name"] == "CH stretch")
raman_img = band_image(rmap, float(band_cfg["center"]), float(band_cfg["hw"]))
print(f"Raman band image shape: {raman_img.shape}")

dst_img = load_image(paths["fl_bf"])
dapi_img = load_image(paths["fl_dapi"])
print(f"FL BF shape: {dst_img.shape}   FL DAPI shape: {dapi_img.shape}")

# Synthetic landmarks: 4 corners of the Raman scan -> a centered ~600 px square
# in the 1992x1992 FL image. This is just to exercise the pipeline.
H, W = raman_img.shape
src_pts = np.array([[5, 5], [W-6, 5], [W-6, H-6], [5, H-6]], float)
# Target: corners of a 1200x1200 box centered in 1992x1992
c = 1992 // 2; half = 600
dst_pts = np.array([[c-half, c-half], [c+half, c-half], [c+half, c+half], [c-half, c+half]], float)

do_fit_and_save(src_pts, dst_pts, None, raman_img, dst_img, dapi_img,
                paths, band_cfg)

# Quick checks on the saved files
reg = json.loads((paths["interim_map_dir"] / "registration.json").read_text())
print(f"\nsaved similarity: scale={reg['similarity']['scale']:.3f}, "
      f"rotation={reg['similarity']['rotation_deg']:.3f}°, "
      f"rms_resid={reg['rms_residual_px']:.3e} px")
warped = np.load(paths["interim_map_dir"] / "raman_band_in_fl_frame.npy")
finite = np.isfinite(warped)
print(f"warped Raman shape: {warped.shape}  finite fraction: {finite.mean():.3f}  "
      f"range[{np.nanmin(warped):.2f}, {np.nanmax(warped):.2f}]")
