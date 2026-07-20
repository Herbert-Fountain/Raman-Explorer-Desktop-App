"""embedding_scatter.py — the shared 2-D embedding scatter, lifted out of `_ClusteringPanel`.

`scatter_widget` is `_ClusteringPanel._embedding_widget`'s body, moved VERBATIM to module scope so a
second panel can build the same selection-aware scatter without subclassing the clustering panel or
re-implementing the `ctx.scatters` contract. The five free vars the method read off `self` in its
capture-binding preamble (`_analysis_plot_polish`, `_apply_selection_to_scatter`, `_cluster_palette`,
`_color_for_cid`, `_label_css`) are re-supplied as same-named keyword-only parameters — the E13
extraction recipe — so only the enclosing scope changed, not a single body line.

`_ClusteringPanel._embedding_widget` stays as a one-line delegator passing its five `self.` deps, so
its four call sites (`_build_pca` / `_build_umap` / `_build_tsne` and the k-means path) are unchanged.

WHY THIS SEAM EXISTS. Registering the returned entry in `ctx.scatters` buys the whole Results
selection spine for free: `ResultsWindow._refresh` re-styles every registered scatter via
`apply_selection_to_scatter`, then repaints the BF, then mirrors the selection into Explore; and
`ResultsWindow._on_bf_click` maps a BF click back to a cell id and calls `_refresh`. A panel that
builds its scatter through this function writes no selection code in either direction.

TWO CONTRACT HAZARDS a new caller must respect:

* **Do not set `entry["_perp_active"]`** — `apply_selection_to_scatter` early-returns on it, and the
  scatter silently stops responding to selection.
* `entry["_cluster_labels"]` alone is INERT. The whole-cluster click mode below fires only when
  `entry["_select_cluster_btn"]` is present AND checked. A panel that wants per-dot clicks only (the
  Shape Clusters tab) leaves `_select_cluster_btn` as None and drives class selection from its own
  legend, writing the class RGBA into `ctx.selected_colors` directly.

Note the length coupling the click handler assumes: `entry["ids"]` and `entry["_cluster_labels"]` are
indexed positionally against each other (`labels[idx]` where `idx` came from `ids.index(cid)`), so a
caller that sets `_cluster_labels` must keep it index-parallel with `ids`.
"""
from __future__ import annotations

from qtpy.QtCore import QSize
import pyqtgraph as pg

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("clustering")


def scatter_widget(coords, ids, x_label, y_label, color_overrides=None, ctx=None, *,
                   _analysis_plot_polish, _apply_selection_to_scatter, _cluster_palette,
                   _color_for_cid, _label_css):
    """Generic 2-D embedding scatter — used by all four methods.
    color_overrides (per-cell) supersedes the group/selection palette
    (used by PCA + K-means to color by cluster ID). Dots are clickable
    and selection-aware: clicking toggles the cell in the context selection,
    the cyan outline appears on the image, AND the dot itself gets a
    cyan pen + larger size (matching the cell-side outline)."""
    plot = pg.PlotWidget()
    plot.setLabel("bottom", x_label, **_label_css)
    plot.setLabel("left",   y_label, **_label_css)
    plot.showGrid(x=True, y=True, alpha=0.3)
    plot.getPlotItem().layout.setContentsMargins(15, 10, 15, 10)
    # Constrain to square-ish bounds so all embedding scatters share
    # the same visual footprint. Range is 420-560 px so the plot
    # adapts to dock width but stays close to square.
    plot.setMinimumSize(QSize(420, 420))
    plot.setMaximumSize(QSize(560, 560))
    _analysis_plot_polish(plot)
    # Selection plumbing — read the context's own sets (Results). `sel`/`colors`
    # are the SAME objects the rest of that context mutates, so set operations
    # below stay in sync. `do_refresh` repaints the owning view (the Explore BF);
    # `reg` is the per-context scatter registry.
    sel        = ctx.selected
    colors     = ctx.selected_colors
    do_refresh = ctx.refresh
    reg        = ctx.scatters
    # Build base spots (position + base color). Pen + size get added
    # in _apply_selection_to_scatter based on current selection.
    base_spots = []
    for i, cid in enumerate(ids):
        cid_i = int(cid)
        col = color_overrides[i] if color_overrides else _color_for_cid(cid_i, ctx)
        base_spots.append({"pos": (float(coords[i, 0]), float(coords[i, 1])),
                           "data": cid_i, "brush": pg.mkBrush(col)})
    dots = pg.ScatterPlotItem(
        hoverable=True,
        hoverPen=pg.mkPen("cyan", width=2), hoverBrush=pg.mkBrush("white"),
    )

    # Build the entry first so the click handler can read cluster-mode
    # state via closure. _add_clustering_overlay later writes into
    # entry["_cluster_labels"] and entry["_select_cluster_btn"] when the
    # user picks a clustering method — the click handler then auto-switches
    # to "toggle whole cluster" mode without any rewiring.
    entry = {"dots": dots, "base_spots": base_spots, "ids": ids,
             "_cluster_labels": None, "_select_cluster_btn": None}

    def _on_dot_clicked(plot_item, points):
        if not len(points):
            return
        btn = entry.get("_select_cluster_btn")
        labels = entry.get("_cluster_labels")
        in_cluster_mode = (btn is not None and btn.isChecked()
                           and labels is not None)
        if in_cluster_mode:
            # Use the first clicked dot to identify the target cluster,
            # then toggle every cell with that same cluster label.
            cid_clicked = int(points[0].data())
            try:
                idx = list(entry["ids"]).index(cid_clicked)
            except ValueError:
                return
            target = int(labels[idx])
            cluster_cids = {
                int(c) for i, c in enumerate(entry["ids"])
                if int(labels[i]) == target
            }
            # Match the cluster's palette color so the image-canvas
            # outline matches the dot color the user clicked. -1 is the
            # HDBSCAN noise bucket (grey in the embedding plot).
            if target == -1:
                cluster_rgba_01 = (128/255, 128/255, 128/255, 1.0)
            else:
                pal = _cluster_palette[target % len(_cluster_palette)]
                cluster_rgba_01 = (pal[0]/255, pal[1]/255, pal[2]/255, 1.0)
            # Whole-cluster toggle: if any member is currently selected,
            # remove them all; otherwise add them all.
            if cluster_cids & sel:
                sel.difference_update(cluster_cids)
                # Color cleanup happens in _selection_overlay_image_only.
                _logger.debug(f"[cluster-deselect] cluster {target}: "
                      f"removed {len(cluster_cids)} cells")
            else:
                sel.update(cluster_cids)
                for cid in cluster_cids:
                    colors[cid] = cluster_rgba_01
                _logger.debug(f"[cluster-select] cluster {target}: "
                      f"added {len(cluster_cids)} cells "
                      f"(outline RGB={tuple(int(c*255) for c in cluster_rgba_01[:3])})")
        else:
            # Read the per-cell spectrum hook LIVE, not the value captured at build time:
            # ResultsWindow hard-sets ctx.print_diag=None, and _ClusteringPanel registers
            # _show_cell_spectrum onto the SAME ctx only AFTER this scatter is built. A
            # build-time capture would freeze the None and the spectrum would never show.
            _diag = getattr(ctx, "print_diag", None)
            for p in points:
                cid = int(p.data())
                _logger.debug(f"[clustering-click] cell {cid}")
                if _diag is not None:
                    _diag(cid)
                if cid in sel:
                    sel.discard(cid)
                else:
                    sel.add(cid)
        do_refresh()
    dots.sigClicked.connect(_on_dot_clicked)
    plot.addItem(dots)

    # Register this scatter so selection refreshes can re-style its dots.
    reg.append(entry)
    _apply_selection_to_scatter(entry, ctx)  # initial paint reflects current selection
    return plot
