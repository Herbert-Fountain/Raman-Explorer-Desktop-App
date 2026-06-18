"""Throwaway: render PCA mode with UMAP projection enabled."""
import matplotlib
matplotlib.use("Agg")
import sys, json
from pathlib import Path
import yaml

sys.path.insert(0, str(Path(__file__).parent))
from register_landmarks import resolve_paths, load_image
from cell_data import load_cell_artifacts
from registration import Similarity
from cell_explorer import ExplorerState, build_window

cfg_path = Path(r"C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\configs\config.yaml")
with cfg_path.open(encoding="utf-8") as f:
    cfg = yaml.safe_load(f)
root = cfg_path.parent.parent
paths = resolve_paths(cfg, root)
artifacts = load_cell_artifacts(root / "data/processed", paths["map_id"])
reg = json.loads((root / "data/interim" / paths["map_id"] / "registration.json").read_text())
t = Similarity.from_dict(reg["similarity"])
fl_bf = load_image(paths["fl_bf"])
fl_dapi = load_image(paths["fl_dapi"])

state = ExplorerState(
    artifacts=artifacts, fl_bf=fl_bf, fl_dapi=fl_dapi, transform=t,
    band_center=2900.0, band_hw=80.0, mode="pca", pca_method="UMAP", pca_k=4,
)
fig, _ = build_window(state)
out = root / "reports" / "figures" / paths["map_id"] / "cells" / "polish_v1_pca_umap_k4.png"
fig.savefig(out, dpi=110, bbox_inches="tight")
print(f"saved {out.relative_to(root)}")
