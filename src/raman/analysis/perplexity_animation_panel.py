"""perplexity_animation_panel.py — Qt panel for the t-SNE perplexity animation.

The heavy work is a PURE module function `compute_animation` (runs on the worker thread); the
`PerplexityAnimationPanel` class only wires widgets, background execution, live playback, and
export. Deps are constructor-injected (no module globals)."""
from __future__ import annotations

import numpy as np

from raman.analysis import perplexity_sweep as _ps
from raman.analysis import sweep_coloring as _sc
from raman.core import tsne_animation as _ta
from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("perp_anim")


def perplexity_values(start: int, stop: int, step: int) -> list:
    start = int(start); stop = int(stop); step = max(1, int(step))
    if stop < start:
        start, stop = stop, start
    vals = list(range(start, stop + 1, step))
    if vals and vals[-1] != stop:
        vals.append(stop)
    return vals or [start]


def _color_scalar(settings, scalars) -> np.ndarray:
    """Per-cell scalar for the selected coloring variable (fluorescence / cell area / Raman band)."""
    mode = settings["coloring_mode"]
    if mode == "band":
        return _sc.band_scalar(scalars["spectra"], scalars["wn"],
                               settings["band_lo"], settings["band_hi"])
    if mode == "area":
        return np.asarray(scalars["area"], float)
    return np.asarray(scalars["fl"], float)      # fl


def _colors_for(settings, scalars) -> np.ndarray:
    """Fixed per-cell RGBA. The continuous ↔ top/bottom-percent threshold choice applies to ANY
    coloring variable (fl / area / band), not just fluorescence."""
    vals = _color_scalar(settings, scalars)
    if settings.get("color_sub") == "threshold":
        return _sc.threshold_colors(vals, pct=settings["threshold_pct"],
                                    mode=settings["threshold_mode"],
                                    pos_color=np.asarray(settings["pos_color"], float) / 255.0,
                                    neg_color=np.asarray(settings["neg_color"], float) / 255.0)
    return _sc.continuous_colors(vals, cmap=settings["cmap"])


def colorbar_meta(settings, scalars):
    """Describe the color scale for the current coloring mode so the GIF and the live view can
    draw a matching scale bar / legend. Returns a dict (kind + metadata) or None (nothing finite)."""
    mode = settings["coloring_mode"]
    # Title Case the descriptive words (units like "(a.u.)" / "cm⁻¹" / "µm²" stay as-is). Line 1 names
    # the variable + unit; for band, line 2 is the spectral window (the cm⁻¹ range, NOT the scale unit).
    if mode == "band":
        label = (f"Raman Band Intensity (a.u.)\n"
                 f"{settings['band_lo']:.0f}–{settings['band_hi']:.0f} cm⁻¹")
    elif mode == "area":
        label = scalars.get("area_label") or "Cell Area"     # e.g. "Cell Area (µm²)" / "(px²)"
    else:
        label = "Fluorescence Intensity (a.u.)"
    if settings.get("color_sub") == "threshold":     # threshold legend applies to ANY variable
        return {"kind": "threshold",
                "pos_color": (np.asarray(settings["pos_color"], float) / 255.0).tolist(),
                "neg_color": (np.asarray(settings["neg_color"], float) / 255.0).tolist(),
                "mode": settings["threshold_mode"], "pct": float(settings["threshold_pct"]),
                "label": label}
    vmin, vmax = _sc.continuous_range(_color_scalar(settings, scalars))
    if vmin is None:
        return None
    return {"kind": "continuous", "cmap": settings["cmap"], "vmin": vmin, "vmax": vmax, "label": label}


def figure_texts(settings, n_cells, substrate_note=None):
    """Auto (title, caption) for the animation figure. Pure — derived from the settings + the cell
    count. The title names the plot; the COLORING variable/band lives on the colorbar (not repeated
    in the title). The caption folds in genuinely useful, non-obvious context: what the continuity
    mode means (independent = an unbiased per-frame fit) and the standard t-SNE reading caveat.

    ``substrate_note`` (``substrate_confound.caption_line``) is prepended as the caption's FIRST
    line. This is the only text `sweep_gif` receives, so it is the only route by which the
    substrate verdict reaches an exported GIF — and the GIF is the artifact most likely to be
    shown to someone who never saw the red banner in the app. First line, not last: it is the one
    that gets read, and `sweep_gif` paints a leading "⚠" line in the banner's red."""
    title = "Single-Cell Raman t-SNE"          # coloring detail is on the colorbar, not duplicated here
    perps = f"perplexity {int(settings['perp_start'])}–{int(settings['perp_stop'])}"
    cont = "independent inits" if settings.get("continuity") == "independent" else "warm-started"
    if settings.get("color_sub") == "threshold":
        scale = f"top/bottom {float(settings['threshold_pct']):.0f}%"
    else:
        scale = str(settings.get("cmap", ""))
    caption = (f"n = {int(n_cells)} cells  ·  {perps} ({cont})  ·  {scale}  ·  "
               "t-SNE preserves local neighborhood structure, not global distances or cluster sizes")
    note = (substrate_note or "").strip()
    if note:
        caption = f"{note}\n{caption}"
    return title, caption


def zorder_indices(highlight, selected) -> list:
    """Draw order (a permutation of 0..N-1) that layers cells grey < colored < selected, so cells
    of interest are never hidden under the not-of-interest grey. `highlight` is a bool (N,) marking
    colored cells (None or a length mismatch => treat all as colored); `selected` is a bool (N,)
    marking clicked cells. The sort is STABLE, so within a tier the original order is preserved.
    Both renderers draw in this order (pyqtgraph list order / matplotlib passes) => later = on top."""
    n = len(selected)
    hl = None if highlight is None else np.asarray(highlight, bool)
    use_hl = hl is not None and hl.shape[0] == n
    key = [(2 if selected[i] else (1 if (bool(hl[i]) if use_hl else True) else 0)) for i in range(n)]
    return sorted(range(n), key=lambda i: key[i])


def compute_animation(spec, scalars, settings, *, progress=None):
    """Pure: fit the sweep, color, interpolate. `progress(frac)` is called 0..1 during fits.
    Returns {'frames','colors','perplexities','colorbar'}. Runs on the worker thread."""
    perps = perplexity_values(settings["perp_start"], settings["perp_stop"], settings["perp_step"])
    # fit keyframes with progress ticks
    embs, prev = [], None
    for i, p in enumerate(perps):
        init = prev if (settings["continuity"] == "warm" and prev is not None) else "pca"
        emb = _ps._fit_one(np.asarray(spec, float), p, init=init, seed=42)
        if prev is not None:
            emb = _ps.align_similarity(prev, emb)
        embs.append(emb); prev = emb
        if progress:
            progress((i + 1) / len(perps))
    keyframes = np.stack(embs, 0)
    frames, fp = _ps.interpolate_frames(keyframes, perps, tween=settings["tween"], ping_pong=True)
    colors = _colors_for(settings, scalars)
    return {"frames": frames, "colors": colors, "perplexities": fp,
            "colorbar": colorbar_meta(settings, scalars),
            "highlight": _sc.highlight_mask(colors)}   # colored cells draw above grey ones


# ---------------------------------------------------------------------------
# Qt panel. Kept deliberately below the pure functions, and every Qt/pyqtgraph
# import is deferred into a method so importing this module for `compute_animation`
# (the worker-thread entry point, unit-tested Qt-free) never drags in a GUI stack.
# ---------------------------------------------------------------------------

_CMAPS = ("magma", "inferno", "viridis", "plasma", "cividis", "turbo", "gray")
_MODE_LABELS = (("Fluorescence", "fl"), ("Cell Area", "area"), ("Raman Band", "band"))
_FLMODE_LABELS = (("Top And Bottom", "both"), ("Top Only", "positive"), ("Bottom Only", "negative"))


class PerplexityAnimationPanel:
    """Qt controller for the t-SNE perplexity-sweep animation embedded under the clustering
    t-SNE tab. It only wires widgets: the sweep+coloring+interpolation is the pure
    `compute_animation` (run on a worker thread via the injected `run_task`); playback drives the
    injected `dots_item` scatter; export renders frames + writes a looping GIF. Every dependency is
    constructor-injected (no module globals), and all settings persist through `get_settings` /
    `set_settings` (which read/write `self._state['tsne_animation']` at the call site)."""

    def __init__(self, *, ctx, entry, get_settings, set_settings, cluster_palette,
                 run_task, on_active=None, parent=None, get_gif_store=None, cbar_host=None):
        self.ctx = ctx
        self.entry = entry
        self.dots_item = entry["dots"]
        self._ids = entry.get("ids")               # row i -> cell id, for click-to-select spots
        self._on_active = on_active if callable(on_active) else (lambda active: None)
        self._get_settings = get_settings
        self._set_settings = set_settings
        self._get_gif_store = get_gif_store if callable(get_gif_store) else self._default_gif_store
        self._cbar_host = cbar_host        # QLabel to the RIGHT of the plot for the live colorbar
        self._cluster_palette = list(cluster_palette or [])
        self.run_task = run_task
        self._parent = parent
        # animation state (filled by _on_ready)
        self._frames = None
        self._colors = None
        self._perps = None
        self._colorbar = None
        self._highlight = None            # bool (N,): colored cells (drawn above the grey ones)
        self._idx = 0
        self._playing = False
        self._busy = None                 # shared dialogs.Busy for the perplexity-sweep progress
        self._label_item = None
        self._timer = None
        self._band_timer = None
        self._gallery_list = None          # QVBoxLayout of saved-animation rows (built in _build)
        self._gallery_box = None           # the "Saved animations" group box
        self._sync = {"on": False}          # band region <-> spin-box re-entrancy guard
        self._loading = True
        s = _ta.sanitize(self._get_settings() or {})
        self._pos_color = list(s["pos_color"])
        self._neg_color = list(s["neg_color"])
        self.root = None
        self._build(s)
        self._loading = False

    @staticmethod
    def _default_gif_store():
        from raman.session.gif_store import ZipGifStore
        if not hasattr(PerplexityAnimationPanel, "_fallback_store"):
            PerplexityAnimationPanel._fallback_store = ZipGifStore()
        return PerplexityAnimationPanel._fallback_store

    # ---- construction --------------------------------------------------
    def _build(self, s):
        from qtpy.QtCore import QTimer
        from qtpy.QtWidgets import (QWidget, QVBoxLayout, QFormLayout, QHBoxLayout,
                                     QRadioButton, QButtonGroup, QComboBox, QPushButton)
        content = QWidget()
        outer = QVBoxLayout(content)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(6)
        form = QFormLayout()
        form.setSpacing(6)

        self._sp_start = self._int_spin(2, 200, s["perp_start"])
        self._sp_stop = self._int_spin(2, 200, s["perp_stop"])
        self._sp_step = self._int_spin(1, 100, s["perp_step"])
        form.addRow("Perplexity start", self._sp_start)
        form.addRow("Perplexity stop", self._sp_stop)
        form.addRow("Perplexity step", self._sp_step)

        self._rb_warm = QRadioButton("Warm start")
        self._rb_indep = QRadioButton("Independent")
        gc = QButtonGroup(content); gc.addButton(self._rb_warm); gc.addButton(self._rb_indep)
        self._grp_cont = gc
        (self._rb_warm if s["continuity"] == "warm" else self._rb_indep).setChecked(True)
        help_btn = QPushButton("?"); help_btn.setFixedWidth(24)
        help_btn.clicked.connect(self._explain_continuity)
        cont_row = QHBoxLayout()
        cont_row.addWidget(self._rb_warm); cont_row.addWidget(self._rb_indep)
        cont_row.addWidget(help_btn); cont_row.addStretch(1)
        cont_w = QWidget(); cont_w.setLayout(cont_row)
        form.addRow("Continuity", cont_w)

        self._cmb_mode = QComboBox()
        for label, key in _MODE_LABELS:
            self._cmb_mode.addItem(label, key)
        self._cmb_mode.setCurrentIndex(max(0, self._cmb_mode.findData(s["coloring_mode"])))
        self._cmb_mode.wheelEvent = lambda e: e.ignore()
        form.addRow("Color by", self._cmb_mode)
        outer.addLayout(form)

        outer.addWidget(self._build_cmap_box(s))
        outer.addWidget(self._build_fl_box(s))
        outer.addWidget(self._build_thr_box(s))
        outer.addWidget(self._build_band_box(s))
        outer.addLayout(self._build_playback_form(s))
        outer.addWidget(self._build_buttons())
        outer.addWidget(self._build_gallery())

        self._timer = QTimer(content); self._timer.timeout.connect(self._tick)
        self._band_timer = QTimer(content); self._band_timer.setSingleShot(True)
        self._band_timer.setInterval(40); self._band_timer.timeout.connect(self._persist)

        # The parent Clustering panel now owns ONE outer scroll area for the whole tab, so this
        # panel exposes its content directly — no nested scroll (nested scroll traps wheel events).
        self.root = content
        self._content = content
        self._update_visibility()
        self._wire_signals()

    def _build_cmap_box(self, s):
        from qtpy.QtWidgets import QWidget, QHBoxLayout, QLabel, QComboBox
        box = QWidget(); lay = QHBoxLayout(box); lay.setContentsMargins(0, 0, 0, 0)
        self._cmb_cmap = QComboBox()
        for c in _CMAPS:
            self._cmb_cmap.addItem(c.capitalize(), c)   # display "Magma"; data "magma" -> matplotlib
        self._cmb_cmap.setCurrentIndex(max(0, self._cmb_cmap.findData(s["cmap"])))
        self._cmb_cmap.wheelEvent = lambda e: e.ignore()
        lay.addWidget(QLabel("Colormap")); lay.addWidget(self._cmb_cmap); lay.addStretch(1)
        self._cmap_box = box
        return box

    def _build_fl_box(self, s):
        from qtpy.QtWidgets import QWidget, QHBoxLayout, QLabel, QRadioButton, QButtonGroup
        box = QWidget(); lay = QHBoxLayout(box); lay.setContentsMargins(0, 0, 0, 0)
        self._rb_cont = QRadioButton("Continuous")
        self._rb_thresh = QRadioButton("Threshold")
        g = QButtonGroup(box); g.addButton(self._rb_cont); g.addButton(self._rb_thresh)
        self._grp_flsub = g
        (self._rb_thresh if s["color_sub"] == "threshold" else self._rb_cont).setChecked(True)
        lay.addWidget(QLabel("Coloring")); lay.addWidget(self._rb_cont)
        lay.addWidget(self._rb_thresh); lay.addStretch(1)
        self._fl_box = box
        return box

    def _build_thr_box(self, s):
        from qtpy.QtWidgets import QWidget, QHBoxLayout, QLabel, QComboBox
        box = QWidget(); lay = QHBoxLayout(box); lay.setContentsMargins(0, 0, 0, 0)
        self._sp_flpct = self._float_spin(0.1, 49.9, s["threshold_pct"], step=0.5, decimals=1)
        self._cmb_flmode = QComboBox()
        for label, key in _FLMODE_LABELS:
            self._cmb_flmode.addItem(label, key)
        self._cmb_flmode.setCurrentIndex(max(0, self._cmb_flmode.findData(s["threshold_mode"])))
        self._cmb_flmode.wheelEvent = lambda e: e.ignore()
        self._sw_pos = self._swatch(self._pos_color)
        self._sw_pos.clicked.connect(lambda: self._pick_color("pos"))
        self._sw_neg = self._swatch(self._neg_color)
        self._sw_neg.clicked.connect(lambda: self._pick_color("neg"))
        lay.addWidget(QLabel("Percent")); lay.addWidget(self._sp_flpct)
        lay.addWidget(QLabel("Ends")); lay.addWidget(self._cmb_flmode)
        lay.addWidget(QLabel("High")); lay.addWidget(self._sw_pos)
        lay.addWidget(QLabel("Low")); lay.addWidget(self._sw_neg)
        lay.addStretch(1)
        self._thr_box = box
        return box

    def _build_band_box(self, s):
        from qtpy.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel
        import pyqtgraph as pg
        box = QWidget(); lay = QVBoxLayout(box); lay.setContentsMargins(0, 0, 0, 0)
        self._band_plot = pg.PlotWidget()
        self._band_plot.setMinimumHeight(120)      # was a 90px MAX cap → squashed; the scroll area
        self._band_plot.setMaximumHeight(170)      # (self.root) now handles any overflow
        self._band_plot.setLabel("bottom", "Wavenumber (cm⁻¹)")
        wn = getattr(self.ctx, "wavenumbers", None)
        if wn is not None and len(np.asarray(wn)) > 1:
            wn = np.asarray(wn, float)
            self._band_plot.setXRange(float(wn.min()), float(wn.max()))
            # Show the mean spectrum so the region can be dragged over a real peak (like the
            # spectral viewer); guarded so a bare/empty ctx never breaks the build.
            try:
                spec, _ids = self.ctx.get_data()
                if spec is not None and len(spec):
                    mean_sp = np.asarray(spec, float).mean(axis=0)
                    if mean_sp.shape[0] == wn.shape[0]:
                        self._band_plot.plot(wn, mean_sp, pen=pg.mkPen((70, 70, 200), width=1))
            except Exception:
                _logger.debug("band-viewer mean spectrum unavailable", exc_info=True)
        self._band_region = pg.LinearRegionItem(values=(s["band_lo"], s["band_hi"]))
        self._band_plot.addItem(self._band_region)
        self._sp_blo = self._float_spin(0.0, 5000.0, s["band_lo"], step=10.0, decimals=1)
        self._sp_bhi = self._float_spin(0.0, 5000.0, s["band_hi"], step=10.0, decimals=1)
        spins = QHBoxLayout()
        spins.addWidget(QLabel("Band low")); spins.addWidget(self._sp_blo)
        spins.addWidget(QLabel("Band high")); spins.addWidget(self._sp_bhi); spins.addStretch(1)
        lay.addWidget(self._band_plot); lay.addLayout(spins)
        self._band_box = box
        return box

    def _build_playback_form(self, s):
        from qtpy.QtWidgets import QFormLayout, QCheckBox
        form = QFormLayout(); form.setSpacing(6)
        self._sp_fps = self._int_spin(1, 60, s["fps"])
        self._sp_tween = self._int_spin(1, 120, s["tween"])
        self._sp_dpi = self._int_spin(72, 600, s["dpi"])
        self._chk_label = QCheckBox("Show perplexity label")
        self._chk_label.setChecked(bool(s["show_label"]))
        self._chk_axes = QCheckBox("Show axis labels")
        self._chk_axes.setChecked(bool(s.get("show_axes", False)))
        self._chk_grid = QCheckBox("Show grid lines")
        self._chk_grid.setChecked(bool(s.get("show_grid", False)))
        form.addRow("Frames per second", self._sp_fps)
        form.addRow("Tween steps", self._sp_tween)
        form.addRow("Export DPI", self._sp_dpi)
        form.addRow("", self._chk_label)
        form.addRow("", self._chk_axes)
        form.addRow("", self._chk_grid)
        return form

    def _build_buttons(self):
        from qtpy.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy
        box = QWidget(); lay = QVBoxLayout(box); lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self._btn_gen = QPushButton("Generate")
        self._btn_play = QPushButton("Play"); self._btn_play.setEnabled(False)
        self._btn_export = QPushButton("Export GIF"); self._btn_export.setEnabled(False)
        self._btn_save_sess = QPushButton("Save To Session"); self._btn_save_sess.setEnabled(False)
        self._btn_gen.clicked.connect(self._on_generate)
        self._btn_play.clicked.connect(self._toggle_play)
        self._btn_export.clicked.connect(self._on_export)
        self._btn_save_sess.clicked.connect(self._on_save_to_session)
        row.addWidget(self._btn_gen); row.addWidget(self._btn_play)
        row.addWidget(self._btn_export); row.addWidget(self._btn_save_sess); row.addStretch(1)
        self._status = QLabel(""); self._status.setStyleSheet("color: gray;")
        # A status line can hold a full file path. Wrap it AND let the layout ignore its width, so no
        # message (a long export path, spaces or not) can ever widen the panel / bring back the
        # horizontal scroll bar — it wraps within the panel instead. Ignored is what makes it robust
        # for no-space paths, where word-wrap alone can't break the single long token.
        self._status.setWordWrap(True)
        self._status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addLayout(row); lay.addWidget(self._status)
        return box

    # ---- widget helpers ------------------------------------------------
    def _int_spin(self, lo, hi, val):
        from qtpy.QtWidgets import QSpinBox
        w = QSpinBox(); w.setRange(int(lo), int(hi)); w.setValue(int(val))
        w.setKeyboardTracking(False); w.wheelEvent = lambda e: e.ignore()
        return w

    def _float_spin(self, lo, hi, val, *, step=1.0, decimals=1):
        from qtpy.QtWidgets import QDoubleSpinBox
        w = QDoubleSpinBox(); w.setDecimals(int(decimals)); w.setRange(float(lo), float(hi))
        w.setSingleStep(float(step)); w.setValue(float(val))
        w.setKeyboardTracking(False); w.wheelEvent = lambda e: e.ignore()
        return w

    def _swatch(self, rgba):
        from qtpy.QtWidgets import QPushButton
        b = QPushButton(); b.setFixedSize(26, 20)
        self._paint_swatch(b, rgba)
        return b

    def _paint_swatch(self, btn, rgba):
        r, g, b, _a = [int(x) for x in rgba]
        btn.setStyleSheet(f"background-color: rgb({r},{g},{b}); border: 1px solid #888;")

    def _pick_color(self, which):
        from raman.app import dialogs
        from qtpy.QtGui import QColor
        cur = self._pos_color if which == "pos" else self._neg_color
        c = dialogs.pick_color(self, QColor(*[int(x) for x in cur]))
        if c is None:
            return
        rgba = [c.red(), c.green(), c.blue(), 255]
        if which == "pos":
            self._pos_color = rgba; self._paint_swatch(self._sw_pos, rgba)
        else:
            self._neg_color = rgba; self._paint_swatch(self._sw_neg, rgba)
        self._persist()

    # ---- signal wiring + persistence -----------------------------------
    def _wire_signals(self):
        for w in (self._sp_start, self._sp_stop, self._sp_step, self._sp_fps,
                  self._sp_tween, self._sp_dpi, self._sp_flpct):
            w.valueChanged.connect(self._persist)
        self._rb_warm.toggled.connect(self._persist)
        self._cmb_cmap.currentIndexChanged.connect(self._persist)
        self._cmb_flmode.currentIndexChanged.connect(self._persist)
        self._cmb_mode.currentIndexChanged.connect(self._on_mode_changed)
        self._rb_cont.toggled.connect(self._on_mode_changed)
        self._chk_label.toggled.connect(self._on_toggle_label)
        self._chk_axes.toggled.connect(self._persist)   # persist axis/grid toggles like every other
        self._chk_grid.toggled.connect(self._persist)   # control (else a toggle-then-save loses them)
        self._band_region.sigRegionChanged.connect(self._region_to_spins)
        self._sp_blo.valueChanged.connect(self._spins_to_region)
        self._sp_bhi.valueChanged.connect(self._spins_to_region)

    def _persist(self, *args):
        if self._loading:
            return
        self._current_settings()

    def _on_mode_changed(self, *args):
        self._update_visibility()
        self._persist()

    def _update_visibility(self):
        mode = self._cmb_mode.currentData() or "fl"
        is_band = mode == "band"
        thresh = self._rb_thresh.isChecked()      # threshold applies to fl / area / band alike
        self._fl_box.setVisible(True)             # the Continuous/Threshold sub-toggle: every mode
        self._thr_box.setVisible(thresh)          # percent / ends / High-Low colors when thresholding
        self._band_box.setVisible(is_band)
        # A continuous colormap drives every continuous mode; only threshold hides it.
        self._cmap_box.setVisible(not thresh)

    def _current_settings(self):
        d = dict(self._get_settings() or {})
        d.update(
            perp_start=self._sp_start.value(),
            perp_stop=self._sp_stop.value(),
            perp_step=self._sp_step.value(),
            continuity="warm" if self._rb_warm.isChecked() else "independent",
            coloring_mode=self._cmb_mode.currentData() or "fl",
            color_sub="threshold" if self._rb_thresh.isChecked() else "continuous",
            threshold_pct=self._sp_flpct.value(),
            threshold_mode=self._cmb_flmode.currentData() or "both",
            cmap=self._cmb_cmap.currentData() or "magma",
            band_lo=self._sp_blo.value(),
            band_hi=self._sp_bhi.value(),
            pos_color=list(self._pos_color),
            neg_color=list(self._neg_color),
            fps=self._sp_fps.value(),
            tween=self._sp_tween.value(),
            dpi=self._sp_dpi.value(),
            show_label=bool(self._chk_label.isChecked()),
            show_axes=bool(self._chk_axes.isChecked()),
            show_grid=bool(self._chk_grid.isChecked()),
        )
        s = _ta.sanitize(d)
        self._set_settings(s)
        return s

    def _region_to_spins(self):
        if self._sync["on"]:
            return
        self._sync["on"] = True
        try:
            lo, hi = self._band_region.getRegion()
            self._sp_blo.setValue(float(lo)); self._sp_bhi.setValue(float(hi))
        finally:
            self._sync["on"] = False
        self._band_timer.start()

    def _spins_to_region(self, *args):
        if self._sync["on"]:
            return
        self._sync["on"] = True
        try:
            self._band_region.setRegion((float(self._sp_blo.value()), float(self._sp_bhi.value())))
        finally:
            self._sync["on"] = False
        self._band_timer.start()

    def _explain_continuity(self):
        from raman.app import dialogs
        dialogs.info(
            self,
            "Warm start seeds each t-SNE fit from the previous (aligned) layout, so the same cells "
            "drift smoothly as perplexity changes — best for a fluid animation, but consecutive "
            "frames are NOT statistically independent fits.\n\n"
            "Independent gives every perplexity its own PCA-initialized fit (each an honest, "
            "unbiased t-SNE). Use it when you will read structure from the individual frames; the "
            "motion between them is choppier.")

    # ---- generate (background sweep) -----------------------------------
    def _resolve_fl(self, settings):
        fl = getattr(self.ctx, "fl", None)
        if isinstance(fl, dict):
            if not fl:
                return None
            ch = settings.get("fl_channel") or ""
            if ch in fl:
                return fl[ch]
            return next(iter(fl.values()))          # first channel when none is pinned
        return fl

    def _scalars(self, spec, settings):
        wn = getattr(self.ctx, "wavenumbers", None)
        return {
            "spectra": spec,
            "wn": np.asarray(wn, float) if wn is not None else None,
            "area": getattr(self.ctx, "area", None),
            "area_label": self._area_label(),
            "fl": self._resolve_fl(settings),
        }

    def _area_label(self):
        """The area colorbar label WITH its unit. Prefer the authoritative `ctx.area_label`
        (produced by analysis_ingest); else reconstruct it from the pixel calibration exactly as
        analysis_ingest does (µm² when `um_per_px` is set, else px²); else fall back to a unit-less
        'Cell area' rather than fabricate a unit we can't verify."""
        lbl = getattr(self.ctx, "area_label", None)
        if lbl:
            return str(lbl)
        st = getattr(self.ctx, "app_state", None)
        try:
            umpp = st.get("um_per_px") if st is not None else None
        except Exception:
            umpp = None
        if umpp:
            return "Cell Area (µm²)"
        if st is not None:
            return "Cell Area (px²)"     # app_state present but uncalibrated -> genuinely px²
        return "Cell area"               # no context to tell -> no fabricated unit

    def _on_generate(self):
        spec, _ids = self.ctx.get_data()
        if spec is None or len(spec) < 4:
            self._status.setText("Need ≥ 4 cells with valid spectra to animate.")
            return
        spec = np.asarray(spec, float)
        settings = self._current_settings()
        scalars = self._scalars(spec, settings)
        self._make_dialog()
        self.run_task(
            lambda t: compute_animation(spec, scalars, settings, progress=t.report),
            on_done=self._on_ready, on_progress=self._on_prog,
            busy=(self._btn_gen, self._status, "Fitting perplexity sweep…"),
            name="perp-sweep")

    def _make_dialog(self):
        # Modeless (modal=False) so the user can watch the sweep build. Determinate 0..100 —
        # switched from Busy's default indeterminate bar by the first progress() call.
        from raman.app import dialogs
        try:
            self._busy = dialogs.Busy(self, title="Perplexity sweep", modal=False)
            self._busy.show("Fitting perplexity sweep…")
            self._busy.progress(0, 100)
        except Exception:
            self._busy = None
            _logger.debug("perp-sweep progress dialog unavailable", exc_info=True)

    def _close_dialog(self):
        if self._busy is not None:
            self._busy.close()
            self._busy = None

    def _on_prog(self, frac):
        if self._busy is None:
            return
        try:
            self._busy.progress(max(0, min(100, int(float(frac) * 100))), 100)
        except Exception:
            _logger.debug("perp-sweep progress update failed", exc_info=True)

    def _on_ready(self, res):
        self._close_dialog()
        if isinstance(res, Exception):
            self._status.setText("Sweep failed — see log.")
            _logger.warning("perplexity sweep failed: %r", res)
            return
        self._frames = np.asarray(res["frames"], float)
        self._colors = np.asarray(res["colors"], float)
        self._perps = np.asarray(res["perplexities"], float)
        self._colorbar = res.get("colorbar")
        _hl = res.get("highlight")
        self._highlight = None if _hl is None else np.asarray(_hl, bool)
        self._activate(True)                 # the animation now owns the scatter
        self._fix_view_range()               # pin the view to the whole-sweep extent (matches the GIF)
        self._idx = 0
        self._render_frame(0)
        self._update_live_cbar()
        self._update_live_texts()            # live title + caption (match the exported GIF)
        self._btn_play.setEnabled(True)
        self._btn_export.setEnabled(True)
        self._btn_save_sess.setEnabled(True)
        self._status.setText(f"{int(self._frames.shape[0])} frames ready.")
        self._start_playback()

    def _activate(self, active):
        """Mark the scatter as animation-owned so the static selection-redraw won't clobber it
        (entry['_perp_active']), and signal the host to hide/restore the cluster overlay."""
        try:
            self.entry["_perp_active"] = bool(active)
        except Exception:
            pass
        try:
            self._on_active(bool(active))
        except Exception:
            _logger.debug("perp on_active callback failed", exc_info=True)
        if not active:
            self._restore_view_range()         # hand the view back to auto-range for the static scatter
            self._hide_live_cbar()             # clear the side colorbar when the animation stops
            self._hide_live_texts()            # and the live title + caption

    def deactivate(self):
        """Stop the animation and hand the scatter back to the host (called when the animation
        group box is collapsed). The host restores the static embedding + cluster overlay."""
        self._playing = False
        if self._timer is not None:
            self._timer.stop()
        try:
            self._btn_play.setText("Play")
        except Exception:
            _logger.debug("perp deactivate button reset failed", exc_info=True)
        self._activate(False)

    # ---- playback ------------------------------------------------------
    def _render_frame(self, k):
        import pyqtgraph as pg
        frame = self._frames[k]
        cols = self._colors
        hl = self._highlight
        sel = getattr(self.ctx, "selected", None) or set()
        ids = self._ids
        n = int(frame.shape[0])
        spots, selected = [], []
        for i in range(n):
            rgba = tuple(int(round(float(c) * 255)) for c in cols[i])
            cid = int(ids[i]) if ids is not None else None
            hot = cid is not None and cid in sel
            # `data`=cid so a click resolves to a cell (loads its Raman spectrum, like the static
            # scatter); selected cells keep the cyan-pen highlight during the animation.
            spots.append({"pos": (float(frame[i, 0]), float(frame[i, 1])),
                          "data": cid, "brush": pg.mkBrush(rgba),
                          "pen": pg.mkPen("cyan", width=2) if hot else None,
                          "size": 14 if hot else 10})
            selected.append(hot)
        # layer grey < colored < selected so cells of interest draw on top of the grey background.
        spots = [spots[i] for i in zorder_indices(hl, selected)]
        try:
            self.dots_item.setData(spots)
        except Exception:
            _logger.debug("scatter setData failed during animation", exc_info=True)
        self._update_live_label(k)

    def _fix_view_range(self):
        """Pin the live scatter's view to the WHOLE-sweep extent (the SAME limits as the exported GIF)
        and turn OFF per-frame auto-ranging, so the animation plays inside one stable frame big enough
        for every frame instead of rescaling each frame. No-op without a real ViewBox (bare/test ctx)."""
        if self._frames is None:
            return
        try:
            from raman.analysis.sweep_gif import _axis_limits
            vb = self.dots_item.getViewBox()
            if vb is None:
                return
            (x0, x1), (y0, y1) = _axis_limits(self._frames)
            vb.disableAutoRange()
            vb.setRange(xRange=(x0, x1), yRange=(y0, y1), padding=0)
        except Exception:
            _logger.debug("fix live view range failed", exc_info=True)

    def _restore_view_range(self):
        """Re-enable auto-ranging so the static scatter fits itself again once the animation stops."""
        try:
            vb = self.dots_item.getViewBox()
            if vb is not None:
                vb.enableAutoRange()
        except Exception:
            _logger.debug("restore live view range failed", exc_info=True)

    def _update_live_label(self, k):
        if self._perps is None:
            return
        show = bool(self._chk_label.isChecked())
        item = self._ensure_label_item()
        if item is None:
            return
        try:
            item.setVisible(show)
            if show:
                item.setText(f"Perplexity = {float(self._perps[k]):.0f}")
        except Exception:
            _logger.debug("live perplexity label update skipped", exc_info=True)

    def _hide_live_cbar(self):
        host = self._cbar_host
        if host is None:
            return
        try:
            host.clear(); host.setFixedWidth(0); host.setVisible(False)
        except Exception:
            _logger.debug("hide live colorbar failed", exc_info=True)

    def _substrate_note(self):
        """The one-line substrate verdict for the embedding this animation is drawn on, or None.

        The t-SNE tab parks its :class:`SubstrateReport` on ``entry["_substrate_report"]`` before
        building this panel; this is the seam by which the verdict reaches the exported GIF, which
        has no banner of its own. Never raises — a missing note must not cost the user an export,
        but note that "" and None both mean CLEAN here, so the seam is guarded rather than
        swallowed silently: a diagnostic that cannot be read leaves the report's own "caveat"
        wording in place upstream."""
        try:
            from raman.analysis import substrate_confound as _sc
            return _sc.caption_line(self.entry.get("_substrate_report")) or None
        except Exception:
            _logger.debug("substrate caption note unavailable", exc_info=True)
            return None

    def _update_live_texts(self):
        """Set the live title + caption (from the SAME figure_texts as the export) into the hosts the
        t-SNE tab provides, so the live view carries them too — no more live/GIF discrepancy. No-op
        when the hosts are absent (bare/test ctx) or no animation is generated.

        NO ``substrate_note`` here, deliberately: the t-SNE tab paints the verdict permanently into
        its own red host inside the same white figure box, so adding it to the caption as well
        prints it twice, three lines apart, in the live view. The export paths DO pass it — the GIF
        has no such host, and the caption is its only way in. Both views end up carrying the verdict
        exactly once."""
        th = self.entry.get("_perp_title_host"); ch = self.entry.get("_perp_caption_host")
        if (th is None and ch is None) or self._frames is None:
            return
        try:
            title, caption = figure_texts(self._current_settings(), int(self._frames.shape[1]))
            if th is not None:
                th.setText(title); th.setVisible(True)
            if ch is not None:
                ch.setText(caption); ch.setVisible(True)
        except Exception:
            _logger.debug("live title/caption update skipped", exc_info=True)

    def _hide_live_texts(self):
        for _k in ("_perp_title_host", "_perp_caption_host"):
            w = self.entry.get(_k)
            if w is not None:
                try:
                    w.setVisible(False)
                except Exception:
                    _logger.debug("hide live title/caption failed", exc_info=True)

    def _update_live_cbar(self):
        """Live color scale bar shown to the RIGHT of the plot (outside it): a labelled colorbar with
        a HORIZONTAL title on top + proper units, rendered by sweep_gif.render_colorbar_image and set
        as the host QLabel's pixmap. Only continuous modes get a bar (threshold has its legend in the
        GIF); hidden when there is no continuous scale. Non-fatal on any hiccup."""
        host = self._cbar_host
        if host is None:
            return
        cb = self._colorbar
        if not cb or cb.get("kind") != "continuous":
            self._hide_live_cbar()
            return
        try:
            import numpy as _np
            from qtpy.QtGui import QImage, QPixmap
            from qtpy.QtWidgets import QApplication
            from raman.analysis import sweep_gif as _sg
            _app = QApplication.instance()
            fam = _app.font().family() if _app is not None else None   # match the plot's Qt font (#6)
            arr = _sg.render_colorbar_image(cb, font_family=fam)
            if arr is None:
                self._hide_live_cbar()
                return
            a = _np.ascontiguousarray(arr, dtype=_np.uint8)
            h, w = int(a.shape[0]), int(a.shape[1])
            qimg = QImage(a.data, w, h, 4 * w, QImage.Format_RGBA8888)
            host.setPixmap(QPixmap.fromImage(qimg.copy()))   # copy: own the pixels, free the buffer
            host.setFixedWidth(w); host.setVisible(True)
        except Exception:
            _logger.debug("live colorbar update skipped", exc_info=True)

    def _ensure_label_item(self):
        if self._label_item is not None:
            return self._label_item
        try:
            import pyqtgraph as pg
            vb = self.dots_item.getViewBox()
            if vb is None:
                return None
            item = pg.TextItem(color=(20, 20, 20), anchor=(0, 0))
            vb.addItem(item)
            x, y = self._label_anchor()
            item.setPos(x, y)
            self._label_item = item
            return item
        except Exception:
            _logger.debug("live perplexity label unavailable", exc_info=True)
            return None

    def _label_anchor(self):
        pts = self._frames.reshape(-1, 2)
        return float(pts[:, 0].min()), float(pts[:, 1].max())

    def _start_playback(self):
        if self._frames is None:
            return
        self._playing = True
        self._btn_play.setText("Pause")
        fps = int(self._sp_fps.value())
        self._timer.setInterval(max(1, int(round(1000.0 / max(1, fps)))))
        self._timer.start()

    def _toggle_play(self):
        if self._frames is None:
            return
        if self._playing:
            self._playing = False
            self._timer.stop()
            self._btn_play.setText("Play")
        else:
            self._start_playback()

    def _tick(self):
        if self._frames is None or not self._playing:
            return
        self._idx = (self._idx + 1) % int(self._frames.shape[0])
        self._render_frame(self._idx)

    def _on_toggle_label(self, checked=False):
        self._persist()
        if self._frames is not None:
            self._update_live_label(self._idx)

    # ---- export --------------------------------------------------------
    def _on_export(self):
        if self._frames is None:
            return
        from raman.app import dialogs
        settings = self._current_settings()
        import os as _os
        from raman.core.tsne_animation import suggested_gif_name as _suggest
        _default_dir = _os.path.expanduser("~")
        from raman.analysis import sweep_gif as _sg0
        _default = _sg0.unique_gif_path(_default_dir, _suggest(settings)[:-4])
        path = dialogs.get_save_file(
            self, "Export animation GIF", start_dir=_default, filt="GIF image (*.gif)")
        if not path:
            return
        show_label = bool(settings["show_label"])
        show_axes = bool(settings["show_axes"])
        show_grid = bool(settings["show_grid"])
        frames, colors, perps = self._frames, self._colors, self._perps
        colorbar = self._colorbar
        highlight = self._highlight
        fps, dpi = int(settings["fps"]), int(settings["dpi"])
        title, caption = figure_texts(settings, int(self._frames.shape[1]),   # auto title + caption
                                      substrate_note=self._substrate_note())  # ...+ the verdict
        from qtpy.QtWidgets import QApplication as _QA
        fam = _QA.instance().font().family() if _QA.instance() else None   # match the live colorbar font

        def _work(_task):
            from raman.analysis import sweep_gif as _sg
            imgs = _sg.render_frames(frames, colors, dpi=dpi, perplexities=perps,
                                     show_label=show_label, colorbar=colorbar,
                                     show_axes=show_axes, show_grid=show_grid,
                                     highlight=highlight, title=title, caption=caption,
                                     font_family=fam)
            _sg.write_gif(imgs, path, fps=fps)
            return path

        self.run_task(_work, on_done=self._on_exported,
                      busy=(self._btn_export, self._status, "Rendering GIF…"),
                      name="perp-gif-export")

    def _on_exported(self, res):
        if isinstance(res, Exception):
            self._status.setText("GIF export failed — see log.")
            _logger.warning("perplexity GIF export failed: %r", res)
            return
        import os as _os
        try:
            n = _os.path.getsize(res)
        except OSError:
            n = 0
        self._status.setText(f"Saved GIF: {res}" + self._large_gif_note(n))

    @staticmethod
    def _large_gif_note(n_bytes):
        """Advisory suffix for large animated GIFs. A high-DPI sweep is a valid GIF but can run to
        tens of MB / thousands of px per frame; Windows Photos (and some viewers) fail to open GIFs
        that big even though the file is fine, while a web browser opens them reliably. Empty for
        normal-size exports so the common case stays quiet."""
        mb = n_bytes / 1e6
        if mb >= 25:
            return (f"  —  {mb:.0f} MB is large; if Windows Photos won't open it, drag it into a "
                    f"web browser, or re-export at a lower DPI (≈150–200 is plenty for an animation).")
        return ""

    # ---- save to session -----------------------------------------------
    def _on_save_to_session(self):
        if self._frames is None:
            return
        import uuid
        from raman.core.tsne_animation import suggested_gif_name as _suggest
        s = self._current_settings()
        # Render OFF the UI thread (a default sweep is ~240 frames — rendering inline froze the app,
        # the same UI-freeze class the stats Run had). The store.put + gallery refresh happen back on
        # the main thread in _on_saved_to_session.
        frames, colors, perps = self._frames, self._colors, self._perps
        colorbar, highlight = self._colorbar, self._highlight
        dpi, fps = int(s["dpi"]), int(s["fps"])
        show_label, show_axes, show_grid = bool(s["show_label"]), bool(s["show_axes"]), bool(s["show_grid"])
        title, caption = figure_texts(s, int(self._frames.shape[1]),   # same auto title+caption as export
                                      substrate_note=self._substrate_note())
        entry = {"id": uuid.uuid4().hex, "name": _suggest(s)[:-4], "settings": s}
        from qtpy.QtWidgets import QApplication as _QA
        fam = _QA.instance().font().family() if _QA.instance() else None   # match the live colorbar font

        def _work(_task):
            from raman.analysis import sweep_gif as _sg
            return _sg.render_gif_bytes(
                frames, colors, dpi=dpi, fps=fps, perplexities=perps, show_label=show_label,
                colorbar=colorbar, show_axes=show_axes, show_grid=show_grid, highlight=highlight,
                title=title, caption=caption, font_family=fam)

        self.run_task(_work, on_done=lambda res, _e=entry: self._on_saved_to_session(res, _e),
                      busy=(self._btn_save_sess, self._status, "Saving to session…"),
                      name="perp-gif-save")

    def _on_saved_to_session(self, res, entry):
        if isinstance(res, Exception):
            self._status.setText("Save to session failed — see log.")
            _logger.warning("perp save-to-session render failed: %r", res)
            return
        self._get_gif_store().put(entry, res)
        self._mark_session_dirty()
        self._refresh_gallery()
        self._status.setText(f"Saved to session: {entry['name']}")

    def _mark_session_dirty(self):
        """Flag the session unsaved after a saved-animation add/delete — the gif store is mutated in
        place, so AppState's whole-value dirty hook can't see it."""
        _st = getattr(self.ctx, "app_state", None)
        _cb = getattr(_st, "_dirty_cb", None)
        if callable(_cb):
            try:
                _cb("tsne_gif_store")
            except Exception:
                pass

    # ---- saved-animations gallery --------------------------------------
    def _build_gallery(self):
        from qtpy.QtWidgets import QGroupBox, QVBoxLayout, QPushButton
        box = QGroupBox("Saved Animations"); box.setCheckable(True); box.setChecked(True)
        lay = QVBoxLayout(box); lay.setContentsMargins(6, 6, 6, 6)
        self._gallery_list = QVBoxLayout(); self._gallery_list.setSpacing(3)
        lay.addLayout(self._gallery_list)
        btn_open = QPushButton("Open From Another Session")
        btn_open.clicked.connect(self._on_open_other_session)   # Task 11
        lay.addWidget(btn_open)
        self._gallery_box = box
        self._refresh_gallery()
        return box

    def _clear_layout(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)

    def _refresh_gallery(self):
        if getattr(self, "_gallery_list", None) is None:
            return
        from qtpy.QtWidgets import QWidget, QHBoxLayout, QLabel, QPushButton
        self._clear_layout(self._gallery_list)
        for m in self._get_gif_store().list_entries():
            row = QWidget(); rl = QHBoxLayout(row); rl.setContentsMargins(0, 0, 0, 0)
            kb = max(1, int(m.get("n_bytes", 0)) // 1024)
            rl.addWidget(QLabel(f"{m['name']}  ({kb} KB)")); rl.addStretch(1)
            for label, slot in (("View", lambda _c, i=m["id"]: self._view_gif(i)),
                                ("Export", lambda _c, i=m["id"], nm=m["name"]: self._export_saved_gif(i, nm)),
                                ("Apply settings", lambda _c, e=m: self._apply_entry_settings(e)),
                                ("Delete", lambda _c, i=m["id"]: self._delete_entry(i))):
                b = QPushButton(label); b.clicked.connect(slot); rl.addWidget(b)
            self._gallery_list.addWidget(row)

    def _apply_entry_settings(self, entry):
        s = _ta.sanitize(entry.get("settings") or {})
        self._set_settings(s)
        self._apply_settings_to_widgets(s)     # push into the controls (see below)

    def _delete_entry(self, gif_id):
        self._get_gif_store().delete(gif_id)
        self._mark_session_dirty()
        self._refresh_gallery()

    # ---- file-dialog anchoring -----------------------------------------
    def _sessions_dir_hint(self):
        """Best folder to anchor GIF open/save dialogs. Prefer the directory of the
        currently loaded/saved session (that IS the sessions folder in use); fall back to
        the project's ``data/targeting/sessions`` derived from this package's location;
        finally the home directory. Never raises — dialogs must always open somewhere."""
        import os as _os
        try:                                       # 1) folder of the live session zip
            src = getattr(self._get_gif_store(), "source_zip", None)
            if src:
                d = _os.path.dirname(src)
                if _os.path.isdir(d):
                    return d
        except Exception:
            _logger.debug("sessions-dir hint: store source_zip unavailable", exc_info=True)
        try:                                       # 2) <repo>/data/targeting/sessions
            # .../src/raman/analysis/<this file> -> four dirnames up == repo root
            root = _os.path.dirname(_os.path.dirname(_os.path.dirname(
                _os.path.dirname(_os.path.abspath(__file__)))))
            d = _os.path.join(root, "data", "targeting", "sessions")
            if _os.path.isdir(d):
                return d
        except Exception:
            _logger.debug("sessions-dir hint: repo-relative fallback failed", exc_info=True)
        return _os.path.expanduser("~")            # 3) home

    def _export_saved_gif(self, gif_id, name):
        """Export a session-bundled GIF to a user-chosen file. Reads the bytes lazily from the
        store (no re-render), so this works for imported/foreign GIFs too. Defaults the filename
        from the saved animation's name and de-duplicates it against the target folder."""
        from raman.app import dialogs
        from raman.analysis import sweep_gif as _sg0
        _default = _sg0.unique_gif_path(self._sessions_dir_hint(), name or "animation")
        path = dialogs.get_save_file(
            self, "Export saved GIF", start_dir=_default, filt="GIF image (*.gif)")
        if not path:
            return
        try:
            data = self._get_gif_store().get_bytes(gif_id)
        except Exception as e:
            self._status.setText("Could not read GIF — see log.")
            _logger.warning("export saved gif read: %r", e)
            return
        try:
            with open(path, "wb") as f:
                f.write(data)
        except OSError as e:
            self._status.setText("Could not write GIF — see log.")
            _logger.warning("export saved gif write: %r", e)
            return
        kb = max(1, len(data) // 1024)
        self._status.setText(f"Exported GIF ({kb} KB): {path}" + self._large_gif_note(len(data)))

    def _build_gif_movie_dialog(self, data, title):
        """Build a FREELY-RESIZABLE modal dialog that plays `data` (GIF bytes) via QMovie and scales
        the movie to fit the window, preserving aspect ratio, on every resize.

        Two things matter here:
        - Lifetime: the QMovie AND its QBuffer device are BOTH parented to the dialog, so they are
          destroyed together with it (Qt keeps their Python wrappers alive via that ownership). The
          movie must never outlive its device — an orphaned movie with a still-running timer reads
          the freed device on close and crashes the app.
        - Resizability: showing the movie at its native (export-DPI) size forces a huge, un-shrinkable
          window. A fit-to-window QLabel (rescales the movie on resize) + a small minimum makes the
          dialog freely resizable; the initial size is capped to ~70% of the screen. Returns (dlg, mv)."""
        from qtpy.QtCore import QBuffer, QByteArray, QSize, Qt
        from qtpy.QtGui import QMovie
        from qtpy.QtWidgets import QDialog, QVBoxLayout, QLabel, QApplication, QSizePolicy
        from raman.app import dialogs as _dialogs

        class _FitMovieLabel(QLabel):
            """A QLabel that rescales its QMovie to fit its own size (aspect-preserving) on resize."""
            def __init__(self, parent=None):
                super().__init__(parent)
                self._native = None
                self._fitting = False
                self.setAlignment(Qt.AlignCenter)
                self.setMinimumSize(160, 120)          # small floor -> the dialog can shrink freely
                # IGNORE the content-driven size hint: take exactly the space the layout gives. Without
                # this, every movie frame changes the label's sizeHint (= the pixmap size) -> the layout
                # re-runs -> resizeEvent -> setScaledSize -> the sizeHint changes again = a zoom/jitter
                # feedback loop synchronised with the animation (the reported glitch).
                self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            def set_native(self, size):
                self._native = size
            def _refit(self):
                if self._fitting:                      # guard: setScaledSize must not re-enter a resize
                    return
                mv = self.movie()
                if mv is not None and self._native is not None and self._native.isValid() \
                        and self._native.width() > 0 and self._native.height() > 0:
                    self._fitting = True
                    try:
                        mv.setScaledSize(self._native.scaled(self.size(), Qt.KeepAspectRatio))
                    finally:
                        self._fitting = False
            def resizeEvent(self, ev):
                super().resizeEvent(ev)
                self._refit()

        dlg = QDialog(self.root); dlg.setWindowTitle(title)
        _dialogs.style_dialog(dlg, self)     # shared themed look + capture-hiding
        dlg.setSizeGripEnabled(True)
        lay = QVBoxLayout(dlg); lay.setContentsMargins(0, 0, 0, 0)
        label = _FitMovieLabel(); lay.addWidget(label)
        buf = QBuffer(dlg); buf.setData(QByteArray(data)); buf.open(QBuffer.ReadOnly)
        # CacheNone (not CacheAll): re-decode each frame at the CURRENT scaled size. With CacheAll,
        # frame 0 gets cached at native size before setScaledSize runs, so every loop redraws it
        # oversized — a shift at the end of each loop cycle. CacheNone keeps every frame consistent.
        mv = QMovie(dlg); mv.setCacheMode(QMovie.CacheNone); mv.setDevice(buf); label.setMovie(mv)
        # Native frame size straight from the GIF logical-screen header (bytes 6-9, little-endian) —
        # reliable without decoding a frame (QMovie yields no pixmap until it is shown/started).
        native = QSize(0, 0)
        if len(data) >= 10 and bytes(data[:3]) == b"GIF":
            native = QSize(data[6] | (data[7] << 8), data[8] | (data[9] << 8))
        label.set_native(native)
        # initial window size: the native frame capped to ~70% of the available screen (aspect kept)
        init_w, init_h = 720, 560
        if native.isValid() and native.width() > 0:
            try:
                avail = QApplication.primaryScreen().availableGeometry()
                fit = native.scaled(int(avail.width() * 0.7), int(avail.height() * 0.7), Qt.KeepAspectRatio)
                init_w, init_h = fit.width(), fit.height()
            except Exception:
                _logger.debug("gif viewer initial-size fit failed", exc_info=True)
        # Set the scaled size BEFORE the movie starts, so even frame 0 (decoded at start, before the
        # first resizeEvent) is already at the right size — no oversized first frame on the first loop.
        if native.isValid() and native.width() > 0:
            mv.setScaledSize(native.scaled(QSize(int(init_w), int(init_h)), Qt.KeepAspectRatio))
        dlg.finished.connect(mv.stop)          # stop the movie's timer before the device is torn down
        dlg.resize(int(init_w), int(init_h))
        return dlg, mv

    def _show_gif_dialog(self, data, title):
        dlg, mv = self._build_gif_movie_dialog(data, title)
        mv.start()
        try:
            dlg.exec_()
        finally:
            mv.stop()                          # belt-and-suspenders: stopped before dlg is GC'd

    def _view_gif(self, gif_id):
        try:
            data = self._get_gif_store().get_bytes(gif_id)
        except Exception as e:
            self._status.setText("Could not read GIF — see log."); _logger.warning("view gif: %r", e)
            return
        self._show_gif_dialog(data, "Saved animation")

    def _apply_settings_to_widgets(self, s):
        """Push a settings dict `s` into the live controls so `_current_settings()` reads it back.
        Attribute names are matched to THIS file (perplexity spins are `_sp_start/_sp_stop/_sp_step`;
        coloring mode is the `_cmb_mode` combo; the continuous/threshold + warm/independent choices
        are radio pairs). Guarded so a missing optional control never crashes Apply."""
        try:
            self._sp_start.setValue(int(s["perp_start"])); self._sp_stop.setValue(int(s["perp_stop"]))
            self._sp_step.setValue(int(s["perp_step"]))
            (self._rb_warm if s["continuity"] == "warm" else self._rb_indep).setChecked(True)
            self._set_combo_data(self._cmb_mode, s["coloring_mode"])
            (self._rb_thresh if s["color_sub"] == "threshold" else self._rb_cont).setChecked(True)
            self._sp_flpct.setValue(float(s["threshold_pct"]))
            self._set_combo_data(self._cmb_flmode, s["threshold_mode"])
            self._set_combo_data(self._cmb_cmap, s["cmap"])
            self._sp_blo.setValue(float(s["band_lo"])); self._sp_bhi.setValue(float(s["band_hi"]))
            self._pos_color = list(s["pos_color"]); self._paint_swatch(self._sw_pos, self._pos_color)
            self._neg_color = list(s["neg_color"]); self._paint_swatch(self._sw_neg, self._neg_color)
            self._sp_fps.setValue(int(s["fps"])); self._sp_tween.setValue(int(s["tween"]))
            self._sp_dpi.setValue(int(s["dpi"]))
            self._chk_label.setChecked(bool(s["show_label"]))
            self._chk_axes.setChecked(bool(s["show_axes"])); self._chk_grid.setChecked(bool(s["show_grid"]))
            self._update_visibility()
        except Exception:
            _logger.debug("apply settings to widgets: some controls not present", exc_info=True)

    @staticmethod
    def _set_combo_data(combo, value):
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    # ---- open + import from another session ----------------------------
    def _import_foreign_gif(self, meta, reader):
        import uuid
        try:                                  # reader raises on a missing/corrupt member (sha256) —
            data = reader(meta["id"])         # degrade gracefully, exactly like _view_foreign
        except Exception as e:
            self._status.setText("Could not import GIF — see log.")
            _logger.warning("import foreign gif: %r", e)
            return
        entry = {"id": uuid.uuid4().hex, "name": meta.get("name", "imported"),
                 "settings": meta.get("settings", {})}
        self._get_gif_store().put(entry, data)
        self._refresh_gallery()

    def _on_open_other_session(self):
        from qtpy.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout,
                                    QWidget, QLabel, QPushButton)
        from raman.app import dialogs as _dialogs
        path = _dialogs.get_open_file(
            self, "Open session file", start_dir=self._sessions_dir_hint(), filt="Session (*.zip)")
        if not path:
            return
        from raman.session import session_io as _sio
        try:
            meta, reader = _sio.read_tsne_gifs_meta(path)
        except Exception as e:
            self._status.setText("Could not read that session — see log.")
            _logger.warning("open other session: %r", e); return
        dlg = QDialog(self.root); dlg.setWindowTitle("Animations in that session")
        _dialogs.style_dialog(dlg, self)     # shared themed look + capture-hiding
        lay = QVBoxLayout(dlg)
        if not meta:
            lay.addWidget(QLabel("That session has no saved animations."))
        for m in meta:
            row = QWidget(); rl = QHBoxLayout(row); rl.setContentsMargins(0, 0, 0, 0)
            rl.addWidget(QLabel(m["name"])); rl.addStretch(1)
            bview = QPushButton("View"); bview.clicked.connect(
                lambda _c, mm=m, rd=reader: self._view_foreign(mm, rd))
            bimp = QPushButton("Import"); bimp.clicked.connect(
                lambda _c, mm=m, rd=reader: self._import_foreign_gif(mm, rd))
            rl.addWidget(bview); rl.addWidget(bimp); lay.addWidget(row)
        dlg.resize(460, 360); dlg.exec_()

    def _view_foreign(self, meta, reader):
        # reuse the QMovie viewer with foreign bytes
        try:
            data = reader(meta["id"])
        except Exception as e:
            self._status.setText("Could not read GIF — see log."); _logger.warning("view foreign: %r", e); return
        self._show_gif_dialog(data, meta.get("name", "animation"))
