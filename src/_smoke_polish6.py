"""Throwaway: verify Polish 6 — scree as separate panel, PCA dots pickable,
heatmap rows clickable, gate-clear scaffolded. Renders smoke figures and
exercises the click handlers programmatically."""
import matplotlib
matplotlib.use("Agg")
import sys, json
from pathlib import Path
import yaml
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from register_landmarks import resolve_paths, load_image
from cell_data import load_cell_artifacts
from registration import Similarity
from cell_explorer import ExplorerState, build_window, _on_click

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

out = root / "reports" / "figures" / paths["map_id"] / "cells"

# --- PCA mode with scree as separate panel ---
state_pca = ExplorerState(
    artifacts=artifacts, fl_bf=fl_bf, fl_dapi=fl_dapi, transform=t,
    band_center=2900.0, band_hw=80.0, mode="pca",
)
fig_pca, axes_pca = build_window(state_pca)
fig_pca.savefig(out / "polish_v2_pca.png", dpi=110, bbox_inches="tight")
print(f"saved polish_v2_pca.png  (scree visible={axes_pca['scree'].get_visible()}, "
      f"pca cell_ids stash size={getattr(axes_pca['context'], 'cell_ids_pca', np.array([])).size})")

# --- Heatmap mode: simulate a click on row 0 and verify the cell is selected ---
state_hm = ExplorerState(
    artifacts=artifacts, fl_bf=fl_bf, fl_dapi=fl_dapi, transform=t,
    band_center=2900.0, band_hw=80.0, mode="heatmap",
)
fig_hm, axes_hm = build_window(state_hm)
ids = getattr(axes_hm["context"], "ids_sorted_heatmap", None)
assert ids is not None and ids.size > 0, "heatmap should stash ids_sorted_heatmap"

class _Ev:  # fake matplotlib event
    button = 1
    def __init__(self, ax, x, y): self.inaxes = ax; self.xdata = x; self.ydata = y

_on_click(_Ev(axes_hm["context"], 1000.0, 0.5), state_hm, axes_hm, lambda: None)
top_cell = int(ids[0])
assert top_cell in state_hm.selected_cell_ids, \
    f"heatmap row 0 click should select cell {top_cell}; selected={state_hm.selected_cell_ids}"
fig_hm.savefig(out / "polish_v2_heatmap.png", dpi=110, bbox_inches="tight")
print(f"saved polish_v2_heatmap.png  (clicked row 0 -> cell {top_cell} selected = "
      f"{top_cell in state_hm.selected_cell_ids})")

# --- Scatter mode + verify gate clear scaffolding exists ---
state_sc = ExplorerState(
    artifacts=artifacts, fl_bf=fl_bf, fl_dapi=fl_dapi, transform=t,
    band_center=2900.0, band_hw=80.0, mode="scatter",
)
fig_sc, axes_sc = build_window(state_sc)
assert "poly_selector" in axes_sc and "_make_poly_selector" in axes_sc, \
    "scatter mode should have poly_selector + factory"
fig_sc.savefig(out / "polish_v2_scatter.png", dpi=110, bbox_inches="tight")
print("saved polish_v2_scatter.png  (gate clear factory present)")

print("\nALL OK")
