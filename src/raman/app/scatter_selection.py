"""Selection-highlight rendering for the live embedding scatters (Clustering sub-tabs / Results).

Extracted VERBATIM (Track B / B2.3) from napari_explorer.main(), where it was the nested closure
``_apply_selection_to_scatter``. It captured only ``pg`` (pyqtgraph, imported here at module scope), so the
body is unchanged. main() imports it as ``from scatter_selection import apply_selection_to_scatter as
_apply_selection_to_scatter`` — the local name is kept, so the two by-reference injection sites (into
build_clustering_widget and ResultsWindow) are byte-unchanged. Not a widget → absent from every a11y golden.
"""
import pyqtgraph as pg


def apply_selection_to_scatter(entry, ctx=None):
    """Re-render one embedding scatter with cyan pen + larger size on
    currently-selected cells. Called per-entry from the selection-refresh
    cascade so all open embeddings stay in sync with image selection."""
    # When the perplexity animation owns this scatter, its per-frame draw carries the selection
    # highlight itself; the static base_spots redraw here would clobber the animation frame (revert
    # it to the plain embedding), so skip it while the animation is active.
    if entry.get("_perp_active"):
        return
    sel = ctx.selected
    new_spots = []
    for i, base in enumerate(entry["base_spots"]):
        cid = int(entry["ids"][i])
        spot = dict(base)
        if cid in sel:
            spot["pen"] = pg.mkPen("cyan", width=2)
            spot["size"] = 14
        else:
            spot["pen"] = pg.mkPen(None)
            spot["size"] = 10
        new_spots.append(spot)
    entry["dots"].setData(new_spots)
