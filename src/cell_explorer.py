"""
cell_explorer.py — Stage 4b: interactive single-cell Raman explorer.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import yaml
import matplotlib
# Qt backend has dramatically faster blit throughput than TkAgg on Windows,
# which the band-window drag depends on for smooth interaction. PySide6 is
# already a project dep; if it isn't available, we silently fall back to
# whatever matplotlib picks by default (TkAgg on most Windows installs).
try:
    matplotlib.use("QtAgg")
except Exception:
    pass
import matplotlib.pyplot as plt
import matplotlib.cm as mcm
from matplotlib.patches import Rectangle
from matplotlib.path import Path as MplPath
from matplotlib.widgets import Slider, RadioButtons, CheckButtons, PolygonSelector

sys.path.insert(0, str(Path(__file__).parent))
from cell_data import CellArtifacts, load_cell_artifacts, band_mean_per_cell, cell_color_lut
from cell_extraction import scan_polygon_in_fl
from registration import Similarity
from register_landmarks import resolve_paths, load_image, _percentile_clip
import json


# Display names ↔ internal state values for the FL channel radio.
# (Source TIFFs are named *_DAPI_*.tif so we keep the DAPI label.)
_CHANNEL_LABEL_TO_KEY = {"Bright Field": "bf", "DAPI": "dapi"}
_CHANNEL_KEY_TO_LABEL = {v: k for k, v in _CHANNEL_LABEL_TO_KEY.items()}

# Colormap options exposed in the dropdown.
_CMAP_OPTIONS = ["magma", "viridis", "inferno", "plasma", "cividis",
                 "turbo", "gray", "hot", "coolwarm"]

# Display names ↔ internal mode keys.
_MODE_LABELS = ["Band Explorer", "Scatter", "Heatmap", "PCA"]
_MODE_KEYS   = ["band_explorer", "scatter", "heatmap", "pca"]
_MODE_LABEL_TO_KEY = dict(zip(_MODE_LABELS, _MODE_KEYS))
_MODE_KEY_TO_LABEL = dict(zip(_MODE_KEYS, _MODE_LABELS))

# Display names ↔ internal toggle keys.
_TOGGLE_LABELS = ["Subtract Local Baseline", "Scale Bar"]

# Scatter-axis types. The order is the click-cycle order.
_SCATTER_AXIS_TYPES = ["band", "cell_area", "hoechst_intensity", "bf_intensity"]
_SCATTER_AXIS_LABELS = {
    "band":              "Band",                  # x = band_center±hw on the main slider (X) or band_b on B sliders (Y)
    "cell_area":         "Cell Area (µm²)",
    "hoechst_intensity": "DAPI Intensity",
    "bf_intensity":      "Bright Field Intensity",
}


@dataclass
class ExplorerState:
    artifacts: CellArtifacts
    fl_bf: np.ndarray
    fl_dapi: np.ndarray
    transform: Similarity
    band_center: float
    band_hw: float
    cmap_name: str = "magma"
    fl_channel: str = "bf"
    mode: str = "band_explorer"
    local_bg_on: bool = False
    scale_bar_on: bool = True
    selected_cell_ids: set = field(default_factory=set)
    group_a_cell_ids: Optional[frozenset] = None
    group_b_cell_ids: Optional[frozenset] = None
    last_clicked_cell_id: Optional[int] = None
    band_b_center: float = 1440.0
    band_b_hw: float = 15.0
    scatter_lock_x: bool = True   # if True, scatter x = state.band_center/hw
    scatter_x_type: str = "band"  # one of _SCATTER_AXIS_TYPES
    scatter_y_type: str = "band"
    pca_k: int = 3
    pca_method: str = "PCA"   # "PCA" or "UMAP" — both project to 2-D for k-means
    pca_x_pc: int = 1         # which PC for the X axis (click PCA x-label to cycle)
    pca_y_pc: int = 2         # which PC for the Y axis
    # Set by _draw_context_pca each time PCA runs; consumed by _draw_stats to
    # render the scree alongside the per-cell histogram (avoids redundant SVD).
    last_pca_var_explained: Optional[np.ndarray] = None
    # When True, exports use a white background; when False, transparent.
    export_background_white: bool = True


# --- view helpers ---------------------------------------------------------- #
def _fl_base(state: ExplorerState) -> np.ndarray:
    img = state.fl_bf if state.fl_channel == "bf" else state.fl_dapi
    disp = _percentile_clip(img)
    if state.fl_channel == "bf":
        return np.stack([disp, disp, disp], axis=-1)
    return np.stack([np.zeros_like(disp), np.zeros_like(disp), disp], axis=-1)


def _paint_cells(state: ExplorerState) -> tuple[np.ndarray, float, float]:
    """RGBA image (H, W, 4) of cells colored by mean intensity in current band,
    plus the (vmin, vmax) percentile-clipped value range used for the LUT —
    needed by `_draw_main` to render the matching color bar.
    Robust against non-contiguous cell IDs."""
    means = band_mean_per_cell(state.artifacts.spectra, state.artifacts.wavenumbers,
                               center=state.band_center, hw=state.band_hw,
                               local_bg=state.local_bg_on)
    # Build a label→value vector sized by the max label in the image (not by
    # cell_ids.max(), which can drift from the label image if IDs have gaps).
    max_label = int(state.artifacts.labels.max())
    values = np.full(max_label + 1, np.nan, dtype=np.float64)
    for k, cid in enumerate(state.artifacts.cell_ids):
        ci = int(cid)
        if 0 < ci <= max_label:
            values[ci - 1] = means[k]
    lut = cell_color_lut(values, cmap_name=state.cmap_name)
    # lut has shape (max_label + 2, 4): row 0 = bg (transparent),
    # rows 1..max_label+1 hold the cell colors. Index by label directly.
    rgba = lut[state.artifacts.labels]
    # Recover the (vmin, vmax) cell_color_lut used (same 2/98 percentile clip)
    # so the colorbar shown to the user matches the actual cell coloring.
    finite = np.isfinite(values)
    if finite.any():
        vmin = float(np.nanpercentile(values, 2.0))
        vmax = float(np.nanpercentile(values, 98.0))
        if vmax <= vmin:
            vmax = vmin + 1e-9
    else:
        vmin, vmax = 0.0, 1.0
    return rgba, vmin, vmax


def _draw_main(state: ExplorerState, ax_main, axes: dict):
    ax_main.clear()
    base = _fl_base(state)
    ax_main.imshow(base, interpolation="bilinear")
    rgba, vmin, vmax = _paint_cells(state)
    # Alpha blend: cells overlaid on top of FL
    ax_main.imshow(rgba, interpolation="nearest")
    # Scan polygon outline
    poly = scan_polygon_in_fl(state.transform)
    closed = np.vstack([poly, poly[:1]])
    ax_main.plot(closed[:, 0], closed[:, 1], "y-", linewidth=1.5, alpha=0.8)
    # Selection outlines: cyan = selected, red = Group A, green = Group B
    _outline_ids(state.selected_cell_ids, state.artifacts.labels, ax_main, color="cyan")
    if state.group_a_cell_ids:
        _outline_ids(state.group_a_cell_ids, state.artifacts.labels, ax_main, color="red")
    if state.group_b_cell_ids:
        _outline_ids(state.group_b_cell_ids, state.artifacts.labels, ax_main, color="lime")
    channel_label = _CHANNEL_KEY_TO_LABEL.get(state.fl_channel, state.fl_channel)
    title = (f"{channel_label} | {state.band_center:.0f} ± {state.band_hw:.0f} cm⁻¹"
             f" | {len(state.selected_cell_ids)} selected")
    seg_method = state.artifacts.log.get("seg_method", "watershed")
    if seg_method == "nucleus_only":
        title = "⚠ NUCLEUS-ONLY (cytoplasm not measured)   " + title
    ax_main.set_title(title, fontsize=10)
    ax_main.set_xticks([]); ax_main.set_yticks([])

    # Color bar — uses a FIGURE-LEVEL axes (created once in build_window) so
    # that ax_main.clear() above does NOT destroy it. Without this, the cbar
    # was silently invisible in the live UI even though static smoke renders
    # showed it (smoke didn't trigger the clear/recreate cycle).
    cax = axes.get("main_cbar")
    if cax is not None:
        cax.clear()
        sm = mcm.ScalarMappable(cmap=state.cmap_name,
                                norm=plt.Normalize(vmin=vmin, vmax=vmax))
        plt.colorbar(sm, cax=cax)
        # Label as a small TITLE above the bar — avoids the rotated-y-label
        # collision with the Selected-Cell Spectra panel's y-axis label.
        cax.set_title("Band\nL2 a.u.", fontsize=7, pad=4)
        cax.tick_params(labelsize=7)


def _outline_ids(ids, labels, ax, *, color):
    if not ids:
        return
    mask = np.isin(labels, list(ids))
    if not mask.any():
        return
    from skimage.measure import find_contours
    for contour in find_contours(mask.astype(float), 0.5):
        ax.plot(contour[:, 1], contour[:, 0], "-", color=color, linewidth=0.8, alpha=0.9)


def _draw_context_band_explorer(state: ExplorerState, ax_context):
    ax_context.clear()
    wn = state.artifacts.wavenumbers
    # Shade the integration window. Saved on the axes so the drag handler in
    # build_window can detect clicks inside it and update its position live.
    ax_context.band_span_rect = ax_context.axvspan(
        state.band_center - state.band_hw,
        state.band_center + state.band_hw,
        color="0.85", zorder=0,
    )
    # Plot each selected cell's spectrum (BEFORE drawing the glass annotations
    # so we can place them at the top of the real data y-range, not at 0.1).
    if not state.selected_cell_ids:
        ax_context.text(0.5, 0.5, "click cells in the FL panel to overlay their spectra",
                        ha="center", va="center", transform=ax_context.transAxes,
                        color="0.5")
    else:
        id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
        for cid in sorted(state.selected_cell_ids):
            k = id_to_row.get(int(cid))
            if k is None:
                continue
            y = state.artifacts.spectra[k]
            if np.isnan(y).all():
                continue
            ax_context.plot(wn, y, linewidth=0.9, label=f"cell {cid}")
        if len(state.selected_cell_ids) <= 12:
            ax_context.legend(fontsize=7, loc="upper left")
    # Group A/B mean ± std
    for group, color, name in [(state.group_a_cell_ids, "red", "A"),
                                (state.group_b_cell_ids, "green", "B")]:
        if not group:
            continue
        id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
        rows = [id_to_row[int(c)] for c in group if int(c) in id_to_row]
        if not rows:
            continue
        sub = state.artifacts.spectra[rows]
        m = np.nanmean(sub, axis=0); s = np.nanstd(sub, axis=0)
        ax_context.fill_between(wn, m - s, m + s, color=color, alpha=0.15)
        ax_context.plot(wn, m, color=color, linewidth=1.4, label=f"Group {name} mean±std (n={len(rows)})")
    # Glass-substrate band annotations — drawn LAST so they sit on top of the
    # data and so we know the y-limits for label placement (axes coords).
    for glass_band in (550.0, 1090.0):
        if wn.min() <= glass_band <= wn.max():
            ax_context.axvline(glass_band, color="0.7", linestyle=":", linewidth=0.6)
            ax_context.text(glass_band, 0.985, "glass", color="0.5", fontsize=7,
                            rotation=90, va="top", ha="right",
                            transform=ax_context.get_xaxis_transform())
    ax_context.set_xlabel("Raman shift (rel. 1/cm)")
    ax_context.set_ylabel("Intensity (L2-norm a.u.)")
    ax_context.set_title("Selected-Cell Spectra", fontsize=10)
    ax_context.text(0.5, -0.18,
                    "Tip: click cells in the main panel to overlay their spectra. "
                    "Press 'a' / 'b' to freeze the selection as Group A / B; 'g' to compare.",
                    transform=ax_context.transAxes, ha="center", va="top",
                    fontsize=7, color="0.40")


def _axis_values_and_label(state: ExplorerState, axis_type: str, side: str) -> tuple[np.ndarray, str]:
    """For an axis_type ∈ _SCATTER_AXIS_TYPES, return the per-cell value vector
    (aligned to state.artifacts.cell_ids, NaN-padded for missing cells) and
    the axis label string. `side` is 'x' or 'y' — for 'band' it controls which
    band sliders to use (A for x, B for y)."""
    df = state.artifacts.cells_df
    n = state.artifacts.cell_ids.size
    if axis_type == "band":
        center = state.band_center if side == "x" else state.band_b_center
        hw = state.band_hw if side == "x" else state.band_b_hw
        v = band_mean_per_cell(state.artifacts.spectra, state.artifacts.wavenumbers,
                               center=center, hw=hw, local_bg=state.local_bg_on)
        lbl = f"Band {center:.0f} ± {hw:.0f} cm⁻¹  (L2-norm a.u.)"
        return v, lbl
    # Per-cell scalar columns from cells.parquet.
    col_map = {
        "cell_area":         ("area_um2",            "Cell Area (µm²)"),
        "hoechst_intensity": ("mean_dapi_intensity", "Hoechst Intensity (per-cell mean, a.u.)"),
        "bf_intensity":      ("mean_bf_intensity",   "Bright Field Intensity (per-cell mean, a.u.)"),
    }
    col, label = col_map[axis_type]
    if col not in df.columns:
        # Backward compat for old cells.parquet without the intensity columns.
        return np.full(n, np.nan), label + "  [column missing — re-run cells.py]"
    cid_to_val = dict(zip(df["cell_id"].astype(int), df[col].astype(float)))
    v = np.array([cid_to_val.get(int(c), float("nan"))
                  for c in state.artifacts.cell_ids], dtype=np.float64)
    return v, label


def _draw_context_scatter(state: ExplorerState, ax_context):
    ax_context.clear()
    means_x, label_x = _axis_values_and_label(state, state.scatter_x_type, "x")
    means_y, label_y = _axis_values_and_label(state, state.scatter_y_type, "y")
    df = state.artifacts.cells_df
    id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
    in_scan_mask = df["scan_class"].isin(["full", "partial"])
    ids = df.loc[in_scan_mask, "cell_id"].astype(int).to_numpy()
    xs = np.array([means_x[id_to_row[c]] for c in ids if c in id_to_row])
    ys = np.array([means_y[id_to_row[c]] for c in ids if c in id_to_row])
    ax_context.scatter(xs, ys, s=12, c="0.4", alpha=0.7)
    # Selected cells highlighted
    sel = [c for c in ids if c in state.selected_cell_ids]
    if sel:
        sx = np.array([means_x[id_to_row[c]] for c in sel])
        sy = np.array([means_y[id_to_row[c]] for c in sel])
        ax_context.scatter(sx, sy, s=40, facecolors="none", edgecolors="cyan", linewidths=1.5)
    # Pickable axis labels — click to cycle the axis type.
    xlbl = ax_context.set_xlabel(label_x + "  ← click to change", fontsize=9, picker=True)
    ylbl = ax_context.set_ylabel(label_y + "  ← click to change", fontsize=9, picker=True)
    xlbl.set_gid("scatter_x_label"); ylbl.set_gid("scatter_y_label")
    ax_context.set_title(
        f"Two-Band Scatter ({len(xs)} in-scan cells) — gate: drag a polygon to select",
        fontsize=10,
    )
    ax_context.text(0.5, -0.18,
                    "Tip: click an axis label to cycle X/Y type "
                    "(Band → Cell Area → Hoechst → Bright Field). "
                    "Drag a polygon to gate cells. 'x' clears the drawn gate. "
                    "Right-click panel = export PNG.",
                    transform=ax_context.transAxes, ha="center", va="top",
                    fontsize=7, color="0.40")


def _draw_context_heatmap(state: ExplorerState, ax_context):
    ax_context.clear()
    wn = state.artifacts.wavenumbers
    df = state.artifacts.cells_df
    id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
    in_scan = df[df["scan_class"].isin(["full", "partial"])]["cell_id"].astype(int).to_numpy()
    rows = [id_to_row[int(c)] for c in in_scan if int(c) in id_to_row]
    if not rows:
        ax_context.text(0.5, 0.5, "no in-scan cells", ha="center", va="center",
                        transform=ax_context.transAxes); return
    sub = state.artifacts.spectra[rows]
    # Sort by mean(current band)
    i0 = int(np.searchsorted(wn, state.band_center - state.band_hw))
    i1 = int(np.searchsorted(wn, state.band_center + state.band_hw))
    sort_key = np.nansum(sub[:, i0:i1 + 1], axis=1)
    order = np.argsort(sort_key)[::-1]
    sub_sorted = sub[order]
    ids_sorted = np.asarray(in_scan)[order]
    # Stash so the click handler in build_window can map y-pixel → row → cell_id.
    ax_context.ids_sorted_heatmap = ids_sorted
    im = ax_context.imshow(sub_sorted, aspect="auto", cmap=state.cmap_name,
                           extent=[float(wn.min()), float(wn.max()), len(rows), 0])
    # Band-window indicator: a thin vertical line at the center and short tick
    # marks at the window edges (no full-height shading — it bleeds visually
    # over the heatmap data and obscures cells in the window).
    ax_context.axvline(state.band_center, color="cyan", linewidth=0.9, alpha=0.85)
    for x in (state.band_center - state.band_hw, state.band_center + state.band_hw):
        ax_context.axvline(x, color="cyan", linewidth=0.5, linestyle="--", alpha=0.6)
    # Bidirectional click highlight: cells selected on the main panel (or
    # already-frozen Groups A/B) get a horizontal cyan/red/green strip on
    # their corresponding row in the heatmap. Maps cell_id → sorted row index.
    if (state.selected_cell_ids or state.group_a_cell_ids or state.group_b_cell_ids):
        cid_to_row = {int(c): r for r, c in enumerate(ids_sorted)}
        for cid in state.selected_cell_ids:
            r = cid_to_row.get(int(cid))
            if r is not None:
                ax_context.axhspan(r, r + 1, color="cyan", alpha=0.30, zorder=3)
        for grp, color in ((state.group_a_cell_ids, "red"),
                           (state.group_b_cell_ids, "lime")):
            if grp:
                for cid in grp:
                    r = cid_to_row.get(int(cid))
                    if r is not None:
                        ax_context.axhspan(r, r + 1, color=color, alpha=0.22, zorder=2)
    ax_context.set_xlabel("Raman shift (rel. 1/cm)", fontsize=9)
    ax_context.set_ylabel(f"Cells, sorted by total integrated intensity in window\n"
                          f"(top row = highest in {state.band_center:.0f} ± {state.band_hw:.0f} cm⁻¹)",
                          fontsize=8)
    ax_context.set_title(f"Per-cell heatmap — {len(rows)} in-scan cells × {wn.size} wavenumbers",
                         fontsize=10)
    ax_context.text(0.5, -0.18,
                    "Each row = one cell's full spectrum, sorted top→bottom by band-window intensity. "
                    "Click a row → highlights that cell in the main panel. Adjust the window with the sliders.",
                    transform=ax_context.transAxes, ha="center", va="top",
                    fontsize=7, color="0.40")


def _draw_context_pca(state: ExplorerState, ax_context, ax_scree=None):
    """Render the PCA/UMAP scatter into ax_context AND the matching scree plot
    into ax_scree (a separate axes; can be None in headless smoke tests).
    Cells used in PCA are stashed on ax_context.cell_ids_pca for the pick handler."""
    ax_context.clear()
    df = state.artifacts.cells_df
    id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
    keep = df[(df["scan_class"].isin(["full", "partial"])) & (df["n_raman_px"] >= 5)]
    keep_cell_ids = keep["cell_id"].astype(int).to_numpy()
    rows = [id_to_row[int(c)] for c in keep_cell_ids if int(c) in id_to_row]
    # Track cell IDs in the same order as `rows` so a pick event index maps to a cell.
    cell_ids_pca = np.array([c for c in keep_cell_ids if int(c) in id_to_row], dtype=np.int32)
    ax_context.cell_ids_pca = np.array([], dtype=np.int32)  # default empty
    if len(rows) < state.pca_k + 1:
        ax_context.text(0.5, 0.5, f"only {len(rows)} usable cells — need ≥ {state.pca_k+1}",
                        ha="center", va="center", transform=ax_context.transAxes)
        if ax_scree is not None:
            ax_scree.clear(); ax_scree.set_axis_off()
        return
    X = state.artifacts.spectra[rows]
    finite = np.isfinite(X).all(axis=1)
    X = X[finite]
    cell_ids_pca = cell_ids_pca[finite]
    if X.shape[0] < state.pca_k + 1:
        ax_context.text(0.5, 0.5, "too few non-NaN cells",
                        ha="center", va="center", transform=ax_context.transAxes)
        if ax_scree is not None:
            ax_scree.clear(); ax_scree.set_axis_off()
        return

    # Always compute PCA — needed for the scree regardless of projection method.
    Xc = X - X.mean(axis=0, keepdims=True)
    _U, S, _Vt = np.linalg.svd(Xc, full_matrices=False)
    var_explained = (S ** 2) / (S ** 2).sum()
    # Compute all PC scores so the user can pick any PC pair (X/Y) via click.
    pc_scores = _U * S
    n_pcs = pc_scores.shape[1]
    # Clamp the chosen PC indices to what's available.
    xpc = max(1, min(int(state.pca_x_pc), n_pcs))
    ypc = max(1, min(int(state.pca_y_pc), n_pcs))
    pc_pca = np.column_stack([pc_scores[:, xpc - 1], pc_scores[:, ypc - 1]])

    method = state.pca_method
    if method == "UMAP":
        try:
            import umap
            reducer = umap.UMAP(n_components=2, random_state=42,
                                n_neighbors=min(15, X.shape[0] - 1))
            pc = reducer.fit_transform(X)
            axis_xlbl, axis_ylbl = "UMAP 1", "UMAP 2"
        except Exception as e:
            ax_context.text(0.5, 0.95,
                            f"UMAP failed: {e}\nfalling back to PCA",
                            ha="center", va="top", color="red", fontsize=8,
                            transform=ax_context.transAxes)
            method = "PCA"
            pc = pc_pca
            axis_xlbl = f"PC1  ({var_explained[0]*100:.1f}% var)"
            axis_ylbl = f"PC2  ({var_explained[1]*100:.1f}% var)"
    else:
        pc = pc_pca
        axis_xlbl = f"PC{xpc}  ({var_explained[xpc-1]*100:.1f}% var) — click to cycle"
        axis_ylbl = f"PC{ypc}  ({var_explained[ypc-1]*100:.1f}% var) — click to cycle"

    sil_text = ""
    suggested_k = None
    try:
        from sklearn.cluster import KMeans
        from sklearn.metrics import silhouette_score
        km = KMeans(n_clusters=int(state.pca_k), n_init=10, random_state=42).fit(pc)
        clusters = km.labels_
        if int(state.pca_k) >= 2 and pc.shape[0] > int(state.pca_k):
            sil = float(silhouette_score(pc, clusters))
            sil_text = f"   silhouette = {sil:+.3f}"
        # Auto-K: pick k in [2..6] with the best silhouette on the 2-D projection.
        # Recomputed every PCA redraw (~ms-scale at this dataset size).
        if pc.shape[0] >= 7:
            best_k, best_sil = None, -1.0
            for k_try in range(2, 7):
                try:
                    km_t = KMeans(n_clusters=k_try, n_init=5, random_state=42).fit(pc)
                    if len(set(km_t.labels_)) >= 2:
                        s_t = float(silhouette_score(pc, km_t.labels_))
                        if s_t > best_sil:
                            best_sil, best_k = s_t, k_try
                except Exception:
                    pass
            if best_k is not None:
                suggested_k = (best_k, best_sil)
    except Exception:
        clusters = (pc[:, 0] > 0).astype(int)
        sil_text = "   (sklearn missing — fallback split)"

    cmap_clusters = plt.get_cmap("tab10")
    # ONE scatter call so a pick event index maps directly to cell_ids_pca.
    colors = cmap_clusters(clusters % 10)
    # Larger marker (s=30) + larger pick tolerance (10pt). matplotlib's
    # PathCollection picker can miss clicks when tolerance is small relative
    # to the marker size; 10pt gives an ~14px click target.
    pca_scatter = ax_context.scatter(pc[:, 0], pc[:, 1], s=30, color=colors,
                                     alpha=0.85, picker=True, gid="pca_dots")
    pca_scatter.set_pickradius(10)
    # Stash PC scores for the gate handler (PolygonSelector in PCA mode).
    ax_context.pc_coords_pca = pc
    # Outline currently-selected cells.
    sel_mask = np.array([int(c) in state.selected_cell_ids for c in cell_ids_pca])
    if sel_mask.any():
        ax_context.scatter(pc[sel_mask, 0], pc[sel_mask, 1],
                           s=70, facecolors="none", edgecolors="cyan", linewidths=1.6)
    # Per-cluster legend (count only — colors are visible already).
    legend_handles = []
    for c in range(int(clusters.max()) + 1):
        n_c = int((clusters == c).sum())
        legend_handles.append(
            plt.Line2D([0], [0], marker="o", linestyle="",
                       color=cmap_clusters(c % 10), label=f"cluster {c} (n={n_c})")
        )
    ax_context.legend(handles=legend_handles, fontsize=7, loc="best")
    xlbl = ax_context.set_xlabel(axis_xlbl, fontsize=9,
                                 picker=(method == "PCA"))
    ylbl = ax_context.set_ylabel(axis_ylbl, fontsize=9,
                                 picker=(method == "PCA"))
    if method == "PCA":
        xlbl.set_gid("pca_x_label"); ylbl.set_gid("pca_y_label")
    suggest_str = ""
    if suggested_k is not None:
        sk, ssil = suggested_k
        if sk != int(state.pca_k):
            suggest_str = f"   (suggested k = {sk}, silhouette {ssil:+.3f})"
    ax_context.set_title(
        f"{method} 2-D projection + k-means (k={state.pca_k}, n={X.shape[0]} cells){sil_text}{suggest_str}\n"
        "Each dot = one cell; color = k-means cluster. Click a dot to highlight that cell in the main panel.",
        fontsize=9,
    )
    ax_context.text(0.5, -0.18,
                    "Tip: 'PCA k-means k' slider changes cluster count. PCA ↔ UMAP toggles projection. "
                    "Scree plot is the panel below.  Click a dot → highlights cell in main panel.",
                    transform=ax_context.transAxes, ha="center", va="top",
                    fontsize=7, color="0.40")

    # Stash for the pick handler in build_window AND for the stats panel scree.
    ax_context.cell_ids_pca = cell_ids_pca
    state.last_pca_var_explained = var_explained


def _draw_stats(state: ExplorerState, ax_stats):
    ax_stats.clear()
    ax_stats.set_axis_off()
    # Population histogram of mean(band) over in-scan cells
    df = state.artifacts.cells_df
    in_scan_mask = df["scan_class"].isin(["full", "partial"])
    means = band_mean_per_cell(state.artifacts.spectra, state.artifacts.wavenumbers,
                               center=state.band_center, hw=state.band_hw,
                               local_bg=state.local_bg_on)
    id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
    in_scan_ids = df.loc[in_scan_mask, "cell_id"].tolist()
    in_scan_vals = np.array([means[id_to_row[int(c)]] for c in in_scan_ids
                             if int(c) in id_to_row and np.isfinite(means[id_to_row[int(c)]])])

    # Left-side text panel — uses its own inset_axes so multi-line text cannot
    # bleed into the histogram on the right.
    ax_text = ax_stats.inset_axes([0.00, 0.05, 0.42, 0.90])
    ax_text.set_axis_off()
    if state.last_clicked_cell_id is not None:
        cid = int(state.last_clicked_cell_id)
        row = df[df["cell_id"] == cid]
        if len(row):
            r = row.iloc[0]
            k = id_to_row.get(cid)
            mean_band = means[k] if k is not None else float("nan")
            wn = state.artifacts.wavenumbers
            i0 = int(np.searchsorted(wn, state.band_center - state.band_hw))
            i1 = int(np.searchsorted(wn, state.band_center + state.band_hw))
            i0 = max(i0, 0); i1 = min(i1, wn.size - 1)
            if k is not None:
                y = state.artifacts.spectra[k, i0:i1 + 1]
                if np.isfinite(y).any():
                    peak_idx = int(np.nanargmax(y))
                    peak_wn = float(wn[i0 + peak_idx])
                else:
                    peak_wn = float("nan")
            else:
                peak_wn = float("nan")
            lines = [
                f"Last-clicked cell: {cid}",
                f"  Area:         {r['area_um2']:.1f} µm²",
                f"  Raman px:     {r['n_raman_px']}",
                f"  Scan cover:   {r['coverage_pct']:.1f}%  ({r['scan_class']})",
                f"  Mean(band):   {mean_band:.4g}  (L2-norm a.u.)",
                f"  Peak in win:  {peak_wn:.1f} cm⁻¹",
            ]
            ax_text.text(0.02, 0.97, "\n".join(lines), transform=ax_text.transAxes,
                         fontsize=9, family="monospace", va="top")
    else:
        ax_text.text(0.02, 0.5,
                     "Click a cell in the main panel to see its summary here.\n"
                     "Press 'a' / 'b' to freeze the current selection as Group A / B.",
                     transform=ax_text.transAxes, fontsize=9, color="0.4", va="center")

    # Right side: histogram in most modes, scree plot in PCA mode (scree
    # belongs in the stats strip so it doesn't collide with the PCA scatter's
    # x-axis label or the cluster legend).
    ax_right = ax_stats.inset_axes([0.50, 0.18, 0.48, 0.78])
    if state.mode == "pca" and state.last_pca_var_explained is not None:
        var_explained = state.last_pca_var_explained
        n_show = min(10, var_explained.size)
        x = np.arange(1, n_show + 1)
        ax_right.bar(x, var_explained[:n_show] * 100,
                     color="0.55", edgecolor="0.3", label="per-PC")
        ax_r2 = ax_right.twinx()
        ax_r2.plot(x, np.cumsum(var_explained[:n_show]) * 100,
                   "o-", color="tab:red", markersize=4, linewidth=1.2,
                   label="cumulative")
        ax_r2.set_ylabel("Cumulative (%)", fontsize=8, color="tab:red")
        ax_r2.tick_params(axis="y", labelcolor="tab:red", labelsize=7)
        ax_r2.set_ylim(0, 105)
        ax_right.set_xticks(x)
        ax_right.set_xlabel("PC #", fontsize=8)
        ax_right.set_ylabel("Variance (%)", fontsize=8)
        ax_right.set_title("PCA Scree — variance per component", fontsize=9)
        ax_right.tick_params(labelsize=7)
    elif in_scan_vals.size:
        ax_right.hist(in_scan_vals, bins=40, color="0.6", edgecolor="0.3")
        sel_vals = [means[id_to_row[int(c)]] for c in state.selected_cell_ids
                    if int(c) in id_to_row]
        for v in sel_vals:
            if np.isfinite(v):
                ax_right.axvline(v, color="cyan", linewidth=1.0, alpha=0.7)
        for grp, color, lbl in [(state.group_a_cell_ids, "red", "A"),
                                  (state.group_b_cell_ids, "green", "B")]:
            if grp:
                vals = [means[id_to_row[int(c)]] for c in grp if int(c) in id_to_row]
                if vals:
                    ax_right.axvline(float(np.nanmedian(vals)), color=color, linewidth=1.5,
                                     linestyle="--", label=f"{lbl} median (n={len(vals)})")
        ax_right.set_xlabel(f"Mean intensity in {state.band_center:.0f} ± {state.band_hw:.0f} cm⁻¹"
                            "  (L2-norm a.u.)", fontsize=8)
        ax_right.set_ylabel("Cell count", fontsize=8)
        ax_right.set_title("Distribution of selected band across all in-scan cells",
                           fontsize=9)
        ax_right.tick_params(labelsize=7)
        if state.group_a_cell_ids or state.group_b_cell_ids:
            ax_right.legend(fontsize=7)


def _on_click(event, state, axes, redraw_all):
    # Right-click anywhere in a major panel → export THAT panel to PNG.
    if event.button == 3 and event.inaxes is not None:
        _export_panel(event.inaxes, state, axes)
        return
    if event.button != 1:
        return
    # Band Explorer: left-click INSIDE the grey band-window rect → enter drag
    # mode. The motion handler uses BLIT rendering (cache background → draw
    # only the rect on top) so dragging is smooth at ~60fps. Without blitting,
    # matplotlib would full-redraw the figure on every mouse pixel and stutter.
    if (state.mode == "band_explorer"
            and event.inaxes is axes["context"]
            and event.xdata is not None):
        if (state.band_center - state.band_hw) <= float(event.xdata) <= (state.band_center + state.band_hw):
            rect = getattr(axes["context"], "band_span_rect", None)
            if rect is not None:
                fig = axes["context"].figure
                rect.set_animated(True)
                fig.canvas.draw()   # ensure the cached background is up to date
                bg = fig.canvas.copy_from_bbox(axes["context"].bbox)
                axes["_dragging_span"] = {
                    "start_xdata": float(event.xdata),
                    "start_center": float(state.band_center),
                    "bg": bg,
                    "rect": rect,
                }
                axes["context"].draw_artist(rect)
                fig.canvas.blit(axes["context"].bbox)
                return
    # Left-click on the main image panel → toggle cell selection.
    if event.inaxes is axes["main"]:
        x = int(round(event.xdata or -1)); y = int(round(event.ydata or -1))
        H, W = state.artifacts.labels.shape
        if not (0 <= x < W and 0 <= y < H):
            return
        cid = int(state.artifacts.labels[y, x])
        if cid == 0:
            return
        state.last_clicked_cell_id = cid
        if cid in state.selected_cell_ids:
            state.selected_cell_ids.discard(cid)
        else:
            state.selected_cell_ids.add(cid)
        redraw_all()
        return
    # Heatmap-mode click on context: row index → cell ID.
    if state.mode == "heatmap" and event.inaxes is axes["context"]:
        ids_sorted = getattr(axes["context"], "ids_sorted_heatmap", None)
        if ids_sorted is None or event.ydata is None:
            return
        row = int(event.ydata)   # extent was [.., .., N, 0] so y == row index
        if not (0 <= row < ids_sorted.size):
            return
        cid = int(ids_sorted[row])
        state.last_clicked_cell_id = cid
        if cid in state.selected_cell_ids:
            state.selected_cell_ids.discard(cid)
        else:
            state.selected_cell_ids.add(cid)
        redraw_all()
        return


def _export_panel(ax, state: ExplorerState, axes: dict,
                  *, dpi: int = 300) -> None:
    """Save just the clicked axis as a tight-bbox PNG (publication quality)."""
    import datetime as _dt
    fig = ax.figure
    # Identify which named panel was clicked (for the filename).
    name = "panel"
    for key, candidate in (("main", "main"), ("context", "context"),
                            ("stats", "stats")):
        if axes.get(key) is ax:
            name = candidate; break
    out_dir = (Path(__file__).parent.parent / "reports" / "figures" /
               state.artifacts.map_id / "cells" / "exports")
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    p = out_dir / f"{ts}_{state.mode}_{name}.png"
    renderer = fig.canvas.get_renderer()
    # Pull a tight bounding box that includes the axis labels + title, then
    # convert to inches in figure coords for savefig's bbox_inches argument.
    bbox = ax.get_tightbbox(renderer).transformed(fig.dpi_scale_trans.inverted())
    facecolor = "white" if state.export_background_white else "none"
    transparent = not state.export_background_white
    fig.savefig(p, dpi=dpi, bbox_inches=bbox.expanded(1.05, 1.10),
                facecolor=facecolor, transparent=transparent)
    print(f"exported {name} panel -> {p}  ({dpi} DPI, "
          f"bg={'white' if state.export_background_white else 'transparent'})")


def build_window(state: ExplorerState):
    fig = plt.figure(figsize=(15, 10))
    # Taller control bar (height_ratio 2.5 instead of 1.2) gives room for two
    # rows of sliders + a row of grouped control boxes, all without colliding.
    gs = fig.add_gridspec(
        nrows=3, ncols=2,
        height_ratios=[2.5, 7.5, 2.0],
        width_ratios=[1.0, 1.0],
        left=0.04, right=0.94, top=0.98, bottom=0.04,
        hspace=0.22, wspace=0.18,
    )
    ax_controls = fig.add_subplot(gs[0, :]); ax_controls.set_axis_off()
    ax_main = fig.add_subplot(gs[1, 0])
    ax_context = fig.add_subplot(gs[1, 1])
    ax_stats = fig.add_subplot(gs[2, :]); ax_stats.set_axis_off()
    # Persistent figure-level colorbar axis for the main panel — must NOT be a
    # child of ax_main (otherwise ax_main.clear() destroys it and the bar
    # silently disappears in the live UI). Position is computed from ax_main's
    # bounds at build time and tracked manually.
    p = ax_main.get_position()
    ax_cbar = fig.add_axes([p.x1 + 0.005, p.y0 + 0.02, 0.012, p.height - 0.04])

    wn = state.artifacts.wavenumbers

    # ---- Left half of control bar: sliders. Left margin x=0.16 gives the
    #      labels ("Wavenumber (1/cm)" etc.) enough room without clipping.
    ax_center = fig.add_axes([0.16, 0.955, 0.28, 0.022])
    ax_hw     = fig.add_axes([0.16, 0.920, 0.28, 0.022])
    s_center = Slider(ax_center, "Wavenumber (1/cm)",
                      float(wn.min()), float(wn.max()),
                      valinit=state.band_center, valstep=1.0)
    s_hw     = Slider(ax_hw, "Summation Filter +/- (1/cm)",
                      1.0, 200.0, valinit=state.band_hw, valstep=1.0)
    s_center.label.set_fontsize(9)
    s_hw.label.set_fontsize(9)

    # Band-B sliders for Scatter mode (visibility toggled by mode).
    ax_bcenter = fig.add_axes([0.16, 0.885, 0.28, 0.018])
    ax_bhw     = fig.add_axes([0.16, 0.860, 0.28, 0.018])
    s_bcenter = Slider(ax_bcenter, "B Wavenumber (1/cm)",
                       float(wn.min()), float(wn.max()),
                       valinit=state.band_b_center, valstep=1.0)
    s_bhw     = Slider(ax_bhw, "B Summation Filter +/-",
                       1.0, 200.0, valinit=state.band_b_hw, valstep=1.0)
    s_bcenter.label.set_fontsize(8); s_bhw.label.set_fontsize(8)

    # PCA-mode widgets (overlap the B-slider region; mutually exclusive with
    # scatter mode, so reusing the rows is fine).
    ax_k = fig.add_axes([0.16, 0.885, 0.20, 0.018])
    s_k = Slider(ax_k, "PCA k-means k", 2.0, 8.0, valinit=float(state.pca_k),
                 valstep=1.0, valfmt="%d")
    s_k.label.set_fontsize(8)
    ax_pca_method = fig.add_axes([0.38, 0.855, 0.06, 0.030])
    radio_pca_method = RadioButtons(ax_pca_method, ("PCA", "UMAP"),
                                    active=0 if state.pca_method == "PCA" else 1)
    for lbl in radio_pca_method.labels:
        lbl.set_fontsize(8)

    # ---- Right half of control bar: three grouped control boxes, all same
    #      height, drawn with matching Rectangle outlines so they read as a
    #      visually consistent toolbar row. Group anchors (in figure coords):
    #         Mode group     x = 0.50–0.62
    #         Channel group  x = 0.63–0.74
    #         Toggle group   x = 0.75–0.86
    #         Colormap group x = 0.87–0.99
    GROUP_TOP = 0.985
    GROUP_BOT = 0.840
    def _box(ax, x0, x1, title):
        # Draw a rectangle outline in figure coords on the controls axis,
        # plus a small title label above it. Pure visual styling.
        rect = Rectangle((x0, GROUP_BOT), x1 - x0, GROUP_TOP - GROUP_BOT,
                         transform=fig.transFigure, fill=False,
                         edgecolor="0.55", linewidth=0.8, zorder=0)
        fig.patches.append(rect)
        fig.text((x0 + x1) / 2, GROUP_TOP + 0.003, title,
                 ha="center", va="bottom", fontsize=8, color="0.30")

    _box(ax_controls, 0.500, 0.620, "Mode")
    _box(ax_controls, 0.630, 0.740, "Channel")
    _box(ax_controls, 0.750, 0.860, "Toggles")
    _box(ax_controls, 0.870, 0.940, "Colormap")

    ax_mode = fig.add_axes([0.505, 0.850, 0.110, 0.130])
    radio_mode = RadioButtons(ax_mode, _MODE_LABELS,
                              active=_MODE_KEYS.index(state.mode))
    for lbl in radio_mode.labels:
        lbl.set_fontsize(8)

    ax_channel = fig.add_axes([0.635, 0.870, 0.100, 0.105])
    radio_channel = RadioButtons(ax_channel, list(_CHANNEL_LABEL_TO_KEY.keys()),
                                 active=0 if state.fl_channel == "bf" else 1)
    for lbl in radio_channel.labels:
        lbl.set_fontsize(8)

    ax_toggles = fig.add_axes([0.755, 0.870, 0.100, 0.105])
    check_toggles = CheckButtons(ax_toggles, _TOGGLE_LABELS,
                                 (state.local_bg_on, state.scale_bar_on))
    for lbl in check_toggles.labels:
        lbl.set_fontsize(8)

    ax_cmap = fig.add_axes([0.875, 0.850, 0.060, 0.130])
    # Active index = current cmap (default to 0 if not in the list).
    try:
        cmap_active = _CMAP_OPTIONS.index(state.cmap_name)
    except ValueError:
        cmap_active = 0
        state.cmap_name = _CMAP_OPTIONS[0]
    radio_cmap = RadioButtons(ax_cmap, tuple(_CMAP_OPTIONS), active=cmap_active)
    for lbl in radio_cmap.labels:
        lbl.set_fontsize(7)

    axes = {"controls": ax_controls, "main": ax_main,
            "context": ax_context, "stats": ax_stats,
            "main_cbar": ax_cbar,
            "s_center": s_center, "s_hw": s_hw,
            "radio_mode": radio_mode, "s_bcenter": s_bcenter, "s_bhw": s_bhw,
            "radio_channel": radio_channel, "check_toggles": check_toggles,
            "radio_cmap": radio_cmap,
            "s_k": s_k, "radio_pca_method": radio_pca_method}

    def redraw_all():
        _draw_main(state, axes["main"], axes)
        if state.mode == "band_explorer":
            _draw_context_band_explorer(state, axes["context"])
        elif state.mode == "scatter":
            _draw_context_scatter(state, axes["context"])
        elif state.mode == "heatmap":
            _draw_context_heatmap(state, axes["context"])
        elif state.mode == "pca":
            _draw_context_pca(state, axes["context"], None)   # scree lives in stats panel now
        else:
            axes["context"].clear()
            axes["context"].text(0.5, 0.5, f"unknown mode '{state.mode}'",
                                 ha="center", va="center", color="0.5",
                                 transform=axes["context"].transAxes)
            axes["context"].set_xticks([]); axes["context"].set_yticks([])
        _draw_stats(state, axes["stats"])
        fig.canvas.draw_idle()

    # Sliders update STATE on every drag (cheap) but only trigger redraws on
    # mouse release (avoids 100s of redraws during a long drag).
    s_center.on_changed(lambda v: setattr(state, "band_center", float(v)))
    s_hw.on_changed(lambda v: setattr(state, "band_hw", float(v)))
    s_bcenter.on_changed(lambda v: setattr(state, "band_b_center", float(v)))
    s_bhw.on_changed(lambda v: setattr(state, "band_b_hw", float(v)))

    import time as _time

    def _on_motion(ev):
        # Blit pattern + 60Hz throttle. Without throttling, motion events
        # from a 125-1000Hz mouse queue faster than Tk can blit a 300k-pixel
        # bbox, so updates stall in bursts. Capping at ~60fps keeps the queue
        # drained and the cursor responsive.
        drag = axes.get("_dragging_span")
        if drag is None:
            return
        if ev.inaxes is not axes["context"] or ev.xdata is None:
            return
        now = _time.perf_counter()
        if now - drag.get("last_motion_ts", 0.0) < 0.016:   # ~60fps
            return
        drag["last_motion_ts"] = now
        wn = state.artifacts.wavenumbers
        new_center = drag["start_center"] + (float(ev.xdata) - drag["start_xdata"])
        new_center = max(float(wn.min()) + state.band_hw,
                         min(float(wn.max()) - state.band_hw, new_center))
        state.band_center = new_center
        rect = drag["rect"]
        left = new_center - state.band_hw
        right = new_center + state.band_hw
        rect.set_xy([[left, 0], [left, 1], [right, 1], [right, 0], [left, 0]])
        fig.canvas.restore_region(drag["bg"])
        axes["context"].draw_artist(rect)
        fig.canvas.blit(axes["context"].bbox)
    fig.canvas.mpl_connect("motion_notify_event", _on_motion)

    def _on_release(ev):
        # If we were dragging the band-window rect, finalize: turn off the
        # rect's animated flag (so it goes back into the normal cached
        # background on next redraw), sync the Wavenumber slider to the new
        # value, clear drag state, then full redraw (cells repaint by new
        # band, histogram updates, etc.).
        drag = axes.get("_dragging_span")
        if drag is not None:
            try:
                drag["rect"].set_animated(False)
            except Exception:
                pass
            axes["_dragging_span"] = None
            try:
                axes["s_center"].set_val(float(state.band_center))
            except Exception:
                pass
        # Redraw whenever the user releases the mouse — covers slider drags,
        # mode-radio clicks, click-selection on the main panel, and the drag
        # finalize above.
        redraw_all()
    fig.canvas.mpl_connect("button_release_event", _on_release)

    def _hide_slider(ax):
        """matplotlib Slider's set_visible(False) on its axes leaves the round
        handle artist visible. Walk every child artist and force-hide it."""
        ax.set_visible(False)
        for child in ax.get_children():
            try:
                child.set_visible(False)
            except Exception:
                pass

    def _show_slider(ax):
        ax.set_visible(True)
        for child in ax.get_children():
            try:
                child.set_visible(True)
            except Exception:
                pass

    def _set_mode(label):
        state.mode = _MODE_LABEL_TO_KEY.get(label, label)
        scatter_active = (state.mode == "scatter")
        pca_active     = (state.mode == "pca")
        (_show_slider if scatter_active else _hide_slider)(ax_bcenter)
        (_show_slider if scatter_active else _hide_slider)(ax_bhw)
        (_show_slider if pca_active     else _hide_slider)(ax_k)
        ax_pca_method.set_visible(pca_active)
        for child in ax_pca_method.get_children():
            try: child.set_visible(pca_active)
            except Exception: pass
        gating_active = scatter_active or pca_active
        axes["_poly_active"] = gating_active
        if "poly_selector" in axes:
            axes["poly_selector"].set_active(gating_active)
        redraw_all()
    radio_mode.on_clicked(_set_mode)
    # Apply the initial mode settings (visibility) once.
    _set_mode(_MODE_KEY_TO_LABEL.get(state.mode, state.mode))

    s_k.on_changed(lambda v: setattr(state, "pca_k", int(round(float(v)))))

    def _set_pca_method(label):
        state.pca_method = label
        redraw_all()
    radio_pca_method.on_clicked(_set_pca_method)

    def _set_channel(label):
        state.fl_channel = _CHANNEL_LABEL_TO_KEY.get(label, label)
        redraw_all()
    radio_channel.on_clicked(_set_channel)

    def _toggle(label):
        if label == "Subtract Local Baseline":
            state.local_bg_on = not state.local_bg_on
        elif label == "Scale Bar":
            state.scale_bar_on = not state.scale_bar_on
        redraw_all()
    check_toggles.on_clicked(_toggle)

    def _set_cmap(label):
        state.cmap_name = label
        redraw_all()
    radio_cmap.on_clicked(_set_cmap)

    # ---- Pick events: scatter axis-label cycling, PCA/UMAP dot selection ----
    def _on_pick(event):
        artist = event.artist
        gid = getattr(artist, "get_gid", lambda: None)()
        # Scatter mode: click an axis label to cycle axis type.
        if state.mode == "scatter":
            if gid == "scatter_x_label":
                idx = _SCATTER_AXIS_TYPES.index(state.scatter_x_type)
                state.scatter_x_type = _SCATTER_AXIS_TYPES[(idx + 1) % len(_SCATTER_AXIS_TYPES)]
                redraw_all()
                return
            if gid == "scatter_y_label":
                idx = _SCATTER_AXIS_TYPES.index(state.scatter_y_type)
                state.scatter_y_type = _SCATTER_AXIS_TYPES[(idx + 1) % len(_SCATTER_AXIS_TYPES)]
                redraw_all()
                return
        # PCA mode: click a dot → toggle that cell's selection. event.ind gives
        # the dot indices into the scatter call's data array, which we wrote
        # in the same order as ax_context.cell_ids_pca.
        if state.mode == "pca" and gid == "pca_dots":
            ids_arr = getattr(axes["context"], "cell_ids_pca", None)
            if ids_arr is None or ids_arr.size == 0:
                return
            for i in event.ind:
                cid = int(ids_arr[i])
                state.last_clicked_cell_id = cid
                if cid in state.selected_cell_ids:
                    state.selected_cell_ids.discard(cid)
                else:
                    state.selected_cell_ids.add(cid)
            redraw_all()
            return
        # PCA mode: click an axis label to cycle the chosen PC (X or Y).
        if state.mode == "pca" and gid in ("pca_x_label", "pca_y_label"):
            n_pcs_available = (state.last_pca_var_explained.size
                               if state.last_pca_var_explained is not None else 2)
            n_pcs_available = max(2, int(n_pcs_available))
            attr = "pca_x_pc" if gid == "pca_x_label" else "pca_y_pc"
            cur = int(getattr(state, attr))
            setattr(state, attr, (cur % n_pcs_available) + 1)   # cycle 1..N
            redraw_all()
    fig.canvas.mpl_connect("pick_event", _on_pick)

    # ---- Gating: drag a polygon in Scatter or PCA mode ----
    def _on_gate(verts):
        if not verts:
            return
        path = MplPath(np.asarray(verts))
        if state.mode == "scatter":
            means_x, _ = _axis_values_and_label(state, state.scatter_x_type, "x")
            means_y, _ = _axis_values_and_label(state, state.scatter_y_type, "y")
            df = state.artifacts.cells_df
            id_to_row = {int(c): k for k, c in enumerate(state.artifacts.cell_ids)}
            in_scan = df[df["scan_class"].isin(["full", "partial"])]["cell_id"].astype(int).to_numpy()
            for c in in_scan:
                k = id_to_row.get(int(c))
                if k is None:
                    continue
                x = means_x[k]; y = means_y[k]
                if np.isfinite(x) and np.isfinite(y) and path.contains_point((x, y)):
                    state.selected_cell_ids.add(int(c))
            redraw_all()
            return
        if state.mode == "pca":
            # The PCA scatter stashes its (N, 2) projection coords and the
            # cell_ids in the same row order; use those directly.
            pc = getattr(axes["context"], "pc_coords_pca", None)
            ids_arr = getattr(axes["context"], "cell_ids_pca", None)
            if pc is None or ids_arr is None or pc.shape[0] == 0:
                return
            inside = path.contains_points(pc)
            for cid in ids_arr[inside]:
                state.selected_cell_ids.add(int(cid))
            redraw_all()
            return

    def _make_poly_selector():
        sel = PolygonSelector(
            axes["context"], _on_gate, useblit=True,
            props=dict(color="cyan", linewidth=1.0, alpha=0.6),
        )
        sel.set_active(state.mode in ("scatter", "pca"))
        return sel

    axes["poly_selector"] = _make_poly_selector()
    axes["_make_poly_selector"] = _make_poly_selector

    fig.canvas.mpl_connect("button_press_event",
                           lambda e: _on_click(e, state, axes, redraw_all))

    def _on_key(ev):
        if ev.key == "c":
            state.selected_cell_ids.clear()
        elif ev.key == "a":
            state.group_a_cell_ids = frozenset(state.selected_cell_ids)
        elif ev.key == "b":
            state.group_b_cell_ids = frozenset(state.selected_cell_ids)
        elif ev.key == "r":
            state.group_a_cell_ids = None
            state.group_b_cell_ids = None
        elif ev.key == "s":
            import datetime as _dt
            out = (Path(__file__).parent.parent / "reports" / "figures" /
                   state.artifacts.map_id / "cells" / "screenshots")
            out.mkdir(parents=True, exist_ok=True)
            ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            p = out / f"{ts}_{state.mode}.png"
            fig.savefig(p, dpi=140)
            print(f"saved {p}")
        elif ev.key == "g":
            # Force Band Explorer mode (where A/B mean±std is rendered) so
            # the user sees the comparison after pressing 'g'.
            state.mode = "band_explorer"
            print(f"Group A: n={len(state.group_a_cell_ids) if state.group_a_cell_ids else 0}, "
                  f"Group B: n={len(state.group_b_cell_ids) if state.group_b_cell_ids else 0}")
        elif ev.key == "x":
            # Clear the drawn polygon gate (the matplotlib PolygonSelector has
            # no clear() that survives in current versions; the safe path is to
            # disconnect and recreate it). Selection-from-prior-gates persists
            # — use 'c' to clear selections.
            old = axes.get("poly_selector")
            if old is not None:
                try:
                    old.disconnect_events()
                    old.set_visible(False)
                except Exception:
                    pass
            axes["poly_selector"] = axes["_make_poly_selector"]()
            print("gate cleared (selections kept — press 'c' to clear those too)")
        elif ev.key == "t":
            state.export_background_white = not state.export_background_white
            print(f"export background = {'white' if state.export_background_white else 'transparent'}")
        elif ev.key == "q":
            plt.close(fig); return
        redraw_all()

    fig.canvas.mpl_connect("key_press_event", _on_key)

    redraw_all()
    return fig, axes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--map-id", default=None)
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    with cfg_path.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    paths = resolve_paths(cfg, root)
    map_id = args.map_id or paths["map_id"]

    cex = cfg.get("cell_explorer", {})
    artifacts = load_cell_artifacts(root / cfg["paths"]["processed_dir"], map_id)
    fl_bf = load_image(paths["fl_bf"])
    fl_dapi = load_image(paths["fl_dapi"])
    reg = json.loads((root / cfg["paths"]["interim_dir"] / map_id / "registration.json").read_text())
    transform = Similarity.from_dict(reg["similarity"])

    state = ExplorerState(
        artifacts=artifacts, fl_bf=fl_bf, fl_dapi=fl_dapi, transform=transform,
        band_center=float(cex.get("default_band_center", 2900.0)),
        band_hw=float(cex.get("default_band_hw", 80.0)),
        cmap_name=str(cex.get("default_cmap", "magma")),
        fl_channel=str(cex.get("default_fl_channel", "bf")),
    )
    fig, axes = build_window(state)
    plt.show()


if __name__ == "__main__":
    main()
