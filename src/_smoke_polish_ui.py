"""Throwaway: render the polished UI in each mode (Agg, no display)."""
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

out_dir = root / "reports" / "figures" / paths["map_id"] / "cells"
out_dir.mkdir(parents=True, exist_ok=True)

for mode in ("band_explorer", "scatter", "heatmap", "pca"):
    state = ExplorerState(
        artifacts=artifacts, fl_bf=fl_bf, fl_dapi=fl_dapi, transform=t,
        band_center=2900.0, band_hw=80.0, mode=mode,
    )
    # Seed a clicked cell so the stats panel shows real text in every mode.
    full = artifacts.cells_df[artifacts.cells_df["scan_class"] == "full"]
    if len(full):
        state.last_clicked_cell_id = int(full.iloc[0]["cell_id"])
        state.selected_cell_ids = {int(c) for c in full.head(3)["cell_id"]}
    fig, _axes = build_window(state)
    p = out_dir / f"polish_v1_{mode}.png"
    fig.savefig(p, dpi=110, bbox_inches="tight")
    print(f"saved {p.relative_to(root)}")
