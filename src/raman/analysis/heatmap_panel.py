"""heatmap_panel.py — the Results/Analysis "Heatmap" tab, extracted verbatim from napari_explorer.main()'s _build_heatmap_widget (roadmap E13 stage B). The main()-local deps (_explore_source, _label_css) are injected as keyword-only params with their original names, so the builder body moved unchanged; Qt/pyqtgraph/numpy/logger are module-level here (they lived inside main()). main() keeps a thin _build_heatmap_widget delegator."""

from qtpy.QtCore import Qt
from qtpy.QtWidgets import QLabel
import pyqtgraph as pg
import numpy as np

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("heatmap")


def build_heatmap_widget(ctx=None, *, _explore_source, _label_css):
    """Return a QWidget showing the (in-Raman-area) cells × wavenumbers
    heatmap. Cells outside the Raman scan area have no spectra data
    and would render as solid black rows — filtering them out makes
    the rendered range meaningful (one row per cell with real data).

    Results (ctx populated) uses the context's own get_data() — which
    returns the targeted-scan spectra."""
    # Results path: interactive + sortable. Rows can be ordered by a per-cell
    # variable (fluorescence / area / band mean), shown as a color strip pinned
    # to the heatmap's left edge, with static (non-draggable) colorbars for both
    # the sort variable and the Raman intensity.
    from raman.analysis import heatmap_sort as _hms
    from qtpy.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel as _QLabel,
        QPushButton)
    spec, ids = ctx.get_data()
    if spec is None or len(spec) == 0:
        lbl = QLabel("No spectra to display.")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return lbl
    img_data = np.nan_to_num(np.asarray(spec), nan=0.0)
    wn = np.asarray(ctx.wavenumbers)
    ids = np.asarray(ids)
    n_cells = int(img_data.shape[0])
    wn_min = float(wn.min()); wn_max = float(wn.max())
    # Robust intensity range (1st–99th pct) so a rare bright peak doesn't wash
    # the whole map to black; reordering rows never changes the value range, so
    # this is computed once and held fixed.
    _hlo, _hhi = (float(_x) for _x in np.percentile(img_data, [1, 99]))
    if _hhi <= _hlo:
        _hhi = _hlo + 1.0

    w = QWidget(); lay = QVBoxLayout(w)
    crow = QWidget(); cr = QHBoxLayout(crow); cr.setContentsMargins(0, 0, 0, 0)
    sort_combo = QComboBox()
    sort_combo.addItem("Acquisition order", None)
    _art0 = (_explore_source.get_art() or {})
    for _ch in ((_art0.get("fl") or {}).keys()):
        sort_combo.addItem(f"Fluorescence: {_ch}", f"Fluorescence: {_ch}")
    # Sort-by is intentionally limited to acquisition order + fluorescence for now
    # (Herb's request). Cell Area / Band A/B mean are still handled by _var_values
    # if re-added here later, but are kept off the menu to reduce clutter.
    # Direction as an explicit current-STATE label ("Currently: highest at top")
    # plus a separate "Flip" ACTION button — so it's never ambiguous whether the
    # control shows the present arrangement or what a click would switch to.
    _dir = {"top": True}
    dir_lbl = _QLabel(""); dir_lbl.setStyleSheet("color:#222; font-weight:600;")
    flip_btn = QPushButton("Flip ↕")
    flip_btn.setToolTip("Reverse the order — swap which end the highest values "
                        "are on.")
    reset_btn = QPushButton("Reset")
    reset_btn.setToolTip("Back to acquisition order (unsorted) and refit the view.")
    status_lbl = _QLabel(""); status_lbl.setStyleSheet("color:#555;")
    cr.addWidget(_QLabel("Sort rows by:")); cr.addWidget(sort_combo)
    cr.addWidget(dir_lbl); cr.addWidget(flip_btn); cr.addWidget(reset_btn)
    cr.addStretch(1); cr.addWidget(status_lbl)
    lay.addWidget(crow)

    # One GraphicsLayout so the strip sits flush against the heatmap and both
    # share the cell (Y) scale:  [Cell axis + strip] [heatmap] [intensity bar]
    # [variable bar].
    glw = pg.GraphicsLayoutWidget()
    strip_p = glw.addPlot(row=0, col=0)
    strip_p.setLabel("left", "Cell (in Raman area)", **_label_css)
    strip_p.hideAxis("bottom")
    strip_p.getViewBox().setMouseEnabled(x=False, y=False)
    strip_p.setMenuEnabled(False)
    strip_img = pg.ImageItem(axisOrder="row-major")
    strip_p.addItem(strip_img)
    strip_img.setImage(np.zeros((n_cells, 1), dtype=float), autoLevels=False)
    heat_p = glw.addPlot(row=0, col=1)
    heat_p.setLabel("bottom", "Raman Shift (cm⁻¹)", **_label_css)
    heat_p.hideAxis("left")
    heat_img = pg.ImageItem(axisOrder="row-major")
    heat_p.addItem(heat_img)
    heat_img.setImage(img_data, autoLevels=False)
    strip_p.setYLink(heat_p)           # strip scrolls/zooms with the heatmap
    # Static colorbars: plain labeled scales, no draggable contrast handles.
    try:
        heat_cbar = pg.ColorBarItem(colorMap=pg.colormap.get("magma"),
                                    label="Raman intensity (a.u.)", interactive=False)
        heat_cbar.setImageItem(heat_img); heat_cbar.setLevels((_hlo, _hhi))
        glw.addItem(heat_cbar, row=0, col=2)
    except Exception:
        heat_cbar = None
        try:
            heat_img.setColorMap(pg.colormap.get("magma"))
        except Exception:
            _logger.debug("heatmap fallback magma colormap not applied", exc_info=True)
        heat_img.setLevels((_hlo, _hhi))
    try:
        strip_cbar = pg.ColorBarItem(colorMap=pg.colormap.get("viridis"),
                                     interactive=False)
        strip_cbar.setImageItem(strip_img)
        glw.addItem(strip_cbar, row=0, col=3)
    except Exception:
        strip_cbar = None
    _glay = glw.ci.layout
    _glay.setColumnFixedWidth(0, 78)   # Cell axis + a ~30 px color strip
    _glay.setColumnStretchFactor(1, 1)  # heatmap absorbs the remaining width
    lay.addWidget(glw, 1)

    def _var_values(label):
        """Per-cell sort value aligned to the heatmap `ids` BY CELL ID (NaN
        where a cell has no readout), or None for acquisition order. Fetched
        live from the Explore art so it reflects the current gating."""
        if not label:
            return None
        from raman.session import raman_dataset as _rds
        rd = _rds.RamanDataset.from_art(_explore_source.get_art())
        art_ids = rd.ids
        if label == "Cell Area":
            src = rd.area
        elif label in ("Band A mean", "Band B mean"):
            _a, _b = _explore_source.band_means()
            src = _a if label == "Band A mean" else _b
        elif label.startswith("Fluorescence: "):
            src = rd.fl.get(label.split(": ", 1)[1])
        else:
            return None
        if art_ids is None or src is None:
            return None
        art_ids = np.asarray(art_ids); src = np.asarray(src, dtype=float)
        if src.size != art_ids.size:
            return None
        by_id = {int(i): float(x) for i, x in zip(art_ids, src)}
        return np.array([by_id.get(int(c), np.nan) for c in ids], dtype=float)

    def _set_strip_visible(vis):
        strip_img.setVisible(vis)
        if strip_cbar is not None:
            strip_cbar.setVisible(vis)

    def _redraw(*_a):
        label = sort_combo.currentData()
        most_top = _dir["top"]
        v = _var_values(label)
        if v is None:
            order = np.arange(n_cells)
            strip_p.setLabel("left", "Cell (in Raman area)", **_label_css)
            _set_strip_visible(False)
            dir_lbl.setVisible(False); flip_btn.setVisible(False)
            status_lbl.setText(f"{n_cells} cells · unsorted (acquisition order)")
        else:
            order = _hms.heatmap_sort_order(v, most_at_top=most_top)
            _end = "top" if most_top else "bottom"
            strip_p.setLabel("left", "Cell — sorted", **_label_css)
            _set_strip_visible(True)
            dir_lbl.setVisible(True); flip_btn.setVisible(True)
            dir_lbl.setText(f"Currently: highest at {_end}")
            _vs = v[order].astype(float)
            _fin = np.isfinite(_vs)
            if _fin.any():
                _lo = float(np.min(_vs[_fin])); _hi = float(np.max(_vs[_fin]))
            else:
                _lo, _hi = 0.0, 1.0
            if _hi <= _lo:
                _hi = _lo + 1.0
            # NaN (missing readout) -> the low end (renders as the lowest color).
            _col = np.where(_fin, _vs, _lo).reshape(-1, 1)
            strip_img.setImage(_col, autoLevels=False)
            strip_img.setRect(0.0, 0.0, 1.0, float(n_cells))
            if strip_cbar is not None:
                strip_cbar.setLevels((_lo, _hi))
                # Name the strip's colorbar after the variable it shows, so the two
                # colorbars are unambiguous: magma = "Raman intensity (a.u.)" for the
                # heatmap, viridis = e.g. "Fluorescence: Live/Dead" for this strip.
                strip_cbar.setLabel("left", str(label))
            else:
                strip_img.setLevels((_lo, _hi))
            strip_p.getViewBox().setXRange(0.0, 1.0, padding=0.0)
            _nmiss = int((~_fin).sum())
            status_lbl.setText(
                f"{n_cells} cells · sorted by {label} · highest at {_end}"
                + (f" · {_nmiss} missing" if _nmiss else ""))
        heat_img.setImage(img_data[order], autoLevels=False)
        heat_img.setRect(wn_min, 0.0, wn_max - wn_min, float(n_cells))
        heat_p.getViewBox().setRange(
            xRange=(wn_min, wn_max), yRange=(0, n_cells), padding=0.0)

    def _flip(*_a):
        _dir["top"] = not _dir["top"]
        _redraw()

    def _reset(*_a):
        sort_combo.blockSignals(True); sort_combo.setCurrentIndex(0)
        sort_combo.blockSignals(False)
        _dir["top"] = True
        _redraw()

    sort_combo.currentIndexChanged.connect(_redraw)
    flip_btn.clicked.connect(_flip)
    reset_btn.clicked.connect(_reset)
    _redraw()
    return w
