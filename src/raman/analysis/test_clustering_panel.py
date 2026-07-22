"""Pure unit tests for clustering_panel's ctx<->AppState persistence bridge, plus Qt tests for the
shared "Selected cell spectrum" viewer under the PCA/UMAP/t-SNE sub-tabs.

`tsne_anim_accessors` is the seam that makes the perplexity-animation panel's settings persist:
the panel's get/set_settings must read/write the LIVE targeting AppState under key
"tsne_animation" (ctx.app_state) — the SAME object the session save/restore chain
(targeting_session <-> tsne_animation.json) reads. Before this bridge existed the accessors
read/wrote a transient ctx attribute, so save wrote null and restore never reached the panel
(dead persistence in both directions). These tests exercise the bridge without Qt.

The spectrum-viewer tests build the real `_ClusteringPanel` offscreen and check that
`_show_cell_spectrum` maps a cell id to the right spectrum row, that None clears the curve, that
the panel registers `ctx.print_diag = _show_cell_spectrum` after build (the hook BOTH click
sources — embedding dots + the Results BF overview — reach), and that an embedding dot-click
routes through the LIVE hook.
"""
import types

import numpy as np
import pytest

from qtpy.QtGui import QFont
from qtpy.QtWidgets import QApplication

from raman.analysis.clustering_panel import tsne_anim_accessors, _ClusteringPanel
from raman.core.app_state import AppState


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _toy_ctx():
    """Minimal Results-style ctx: 3 cells, real float64 spectra + wavenumbers, plus the selection
    plumbing (`selected`/`selected_colors`/`refresh`/`scatters`) the embedding scatter reads."""
    wn = np.linspace(400.0, 1800.0, 6)
    spec = np.arange(3 * 6, dtype=np.float64).reshape(3, 6)   # cell rows 0,1,2
    ids = np.array([10, 20, 30])
    ctx = types.SimpleNamespace(
        get_data=lambda: (spec, ids),
        wavenumbers=wn,
        ids=ids,
        selected=set(),
        selected_colors={},
        refresh=lambda: None,
        scatters=[],
        print_diag=None,
    )
    return ctx, spec, ids, wn


def _make_panel(ctx):
    """Build the real _ClusteringPanel over stubbed deps (no embedding cache, no-op selection paint).
    The default sub-tab (clustering index 0 = PCA) builds on construction using the real sklearn PCA."""
    return _ClusteringPanel(
        ctx,
        _cache_load_embedding=lambda *a, **k: None,
        _cache_save_embedding=lambda *a, **k: None,
        _cluster_palette=[(31, 119, 180), (255, 127, 14), (44, 160, 44)],
        _embed_precompute={"status": {}, "in_flight": False},
        _embed_refresh={},
        _embedding_fit=lambda method, spec: None,
        _embedding_params_str=lambda method, n: f"{method}-{n}",
        _label_css={"color": "k"},
        _results_tab_state={"clustering": 0},
        _tick_font=QFont(),
        _color_for_cid=lambda cid, ctx=None: (128, 128, 128, 200),
        _silhouette_indicator_html=lambda s: "",
        _apply_selection_to_scatter=lambda entry, ctx=None: None,
    )


def test_add_perplexity_animation_adds_the_toggle(_app):
    """Guard against 'the perplexity toggle is gone': the t-SNE tab MUST get a visible, checked
    'Perplexity animation' group box. A silent build failure (the old `except: debug`) would omit
    it with no trace — this fails if that ever happens again."""
    import pyqtgraph as pg
    from qtpy.QtWidgets import QWidget, QVBoxLayout, QGroupBox
    ids = np.arange(30)
    ctx = types.SimpleNamespace(
        app_state=AppState(),
        get_data=lambda: (np.random.default_rng(0).random((30, 40)).astype(np.float64), ids),
        wavenumbers=np.linspace(400.0, 3100.0, 40),
        area=np.arange(30.0), fl={"Live/Dead": np.arange(30.0)}, fl_cid={"Live/Dead": "0"},
        ids=ids, selected=set(), selected_colors={}, refresh=lambda: None, scatters=[], print_diag=None,
    )
    panel = _make_panel(ctx)
    entry = {"dots": pg.ScatterPlotItem(), "ids": ids}
    holder = QWidget(); lay = QVBoxLayout(holder)
    panel._add_perplexity_animation(entry, lay, ctx)
    gbs = [lay.itemAt(i).widget() for i in range(lay.count())]
    gbs = [w for w in gbs if isinstance(w, QGroupBox) and w.title() == "Perplexity Animation"]
    assert len(gbs) == 1, "the Perplexity animation toggle must be present in the t-SNE tab"
    assert gbs[0].isChecked(), "shown (checked) by default"
    assert entry.get("_perp_anim_panel") is not None      # the controller is retained


def test_add_perplexity_animation_threads_cbar_host_to_panel(_app):
    """The live colour-scale host (a QLabel to the RIGHT of the plot, created in _build_tsne) must
    reach the animation panel, which fills it while an animation is generated."""
    import pyqtgraph as pg
    from qtpy.QtWidgets import QWidget, QVBoxLayout, QLabel
    ids = np.arange(30)
    ctx = types.SimpleNamespace(
        app_state=AppState(),
        get_data=lambda: (np.random.default_rng(0).random((30, 40)).astype(np.float64), ids),
        wavenumbers=np.linspace(400.0, 3100.0, 40),
        area=np.arange(30.0), fl={"Live/Dead": np.arange(30.0)}, fl_cid={"Live/Dead": "0"},
        ids=ids, selected=set(), selected_colors={}, refresh=lambda: None, scatters=[], print_diag=None,
    )
    panel = _make_panel(ctx)
    entry = {"dots": pg.ScatterPlotItem(), "ids": ids}
    holder = QWidget(); lay = QVBoxLayout(holder)
    host = QLabel()
    panel._add_perplexity_animation(entry, lay, ctx, cbar_host=host)
    assert entry["_perp_anim_panel"]._cbar_host is host    # the panel can drive the side colorbar


# =================================================================================================
# Substrate confound: the verdict has to reach the SCREEN, not just the report object.
#
# The measured defect: on the shipped well PC1 reproduces a raw glass/cell band ratio at
# Spearman -0.977, the drawn neighbourhoods at +0.995, and a K-means-3 overlay explains 83% of it.
# These tests build a synthetic well with the same structure (a broad 1097+569 substrate
# endmember mixed into a cellular one at a varying fraction) and check the four places the verdict
# is supposed to surface: the banner above the plot, the axis label, the cluster read-out, and the
# entry the export reads.
# =================================================================================================
def _substrate_ctx(n=90, glass_hi=3.0):
    """A Results-style ctx whose spectra ARE contaminated by construction, with the RAW arm the
    diagnostic needs exposed exactly as ResultsWindow exposes it (ctx.get_raw)."""
    from raman.analysis.test_substrate_confound import _dataset, WN
    raw, pre, _ = _dataset(n=n, glass_lo=0.2, glass_hi=glass_hi)
    ids = np.arange(n)
    return types.SimpleNamespace(
        app_state=AppState(),
        get_data=lambda: (pre.astype(np.float64), ids),
        get_raw=lambda: (raw, WN),
        wavenumbers=WN, ids=ids, area=np.arange(float(n)),
        selected=set(), selected_colors={}, refresh=lambda: None, scatters=[], print_diag=None,
    )


def _banner_labels(widget):
    from qtpy.QtWidgets import QLabel
    return [w for w in widget.findChildren(QLabel)
            if w.objectName() == "substrateConfoundBanner"]


def test_pca_tab_paints_the_confound_banner_above_the_scatter(_app):
    """A screenshot of this tab must make the contamination unmissable. The banner is the first
    widget in the tab's layout — above the plot, because a caveat under a plot is read after the
    plot has already been believed."""
    from qtpy.QtWidgets import QLabel
    ctx = _substrate_ctx()
    panel = _make_panel(ctx)
    tab = panel._build_pca(ctx)
    banners = _banner_labels(tab)
    assert len(banners) == 1, "the PCA tab must carry exactly one substrate verdict banner"
    txt = banners[0].text()
    assert "NOT CHEMISTRY" in txt and "how much of the laser spot" in txt
    assert "Still valid here" in txt, "the banner says what the plot IS still good for"
    first = tab.layout().itemAt(0).widget()
    assert isinstance(first, QLabel) and first.objectName() == "substrateConfoundBanner"


def test_pca_tab_renames_the_contaminated_axis(_app):
    """'PC1 (79.2%)' names a component after its variance and invites the reader to call it
    chemistry. When PC1 IS the glass fraction, the axis has to say so."""
    import pyqtgraph as pg
    ctx = _substrate_ctx()
    panel = _make_panel(ctx)
    tab = panel._build_pca(ctx)                 # keep the tab alive: its plots die with it
    plots = tab.findChildren(pg.PlotWidget)
    labels = [p.getAxis("bottom").labelText or "" for p in plots]
    scatter_x = [t for t in labels if t.startswith("PC1")]
    assert scatter_x, f"no PC1 axis found among {labels}"
    assert "cell-vs-glass beam fill" in scatter_x[0], scatter_x[0]
    # PC2 is not the contamination and must keep its own name.
    ys = [p.getAxis("left").labelText or "" for p in plots]
    assert any(t.startswith("PC2") and "beam fill" not in t for t in ys), ys


def test_tsne_style_tab_gets_a_banner_without_any_components(_app):
    """UMAP/t-SNE have no components to test — the neighbourhood statistic and the L2 share carry
    the verdict there, and the banner must still appear."""
    ctx = _substrate_ctx()
    panel = _make_panel(ctx)
    # _build_umap's embedding fit is stubbed out in _make_panel, so drive the report + banner path
    # the same way it does, on the coordinates a UMAP would have produced.
    from sklearn.decomposition import PCA
    spec, _ids = ctx.get_data()
    coords = PCA(n_components=2, random_state=0).fit_transform(spec)
    report = panel._substrate_report(ctx, spec, coords)
    assert report.verdict == "confounded"
    assert panel._confound_banner(report) is not None


def test_cluster_readout_contradicts_the_silhouette_score(_app):
    """Silhouette says the clusters are TIGHT and nothing about what they are tight ON. Next to a
    3-colour scatter that reads as a chemical finding, so the same line has to carry the verdict —
    and the verdict has to be parked on the entry the export reads."""
    from qtpy.QtWidgets import QWidget, QVBoxLayout, QLabel
    import pyqtgraph as pg
    ctx = _substrate_ctx()
    panel = _make_panel(ctx)
    spec, ids = ctx.get_data()
    from sklearn.decomposition import PCA
    coords = PCA(n_components=5, random_state=0).fit_transform(spec)
    entry = {"ids": ids, "dots": pg.ScatterPlotItem(),
             "base_spots": [{"brush": None} for _ in ids]}
    holder = QWidget(); lay = QVBoxLayout(holder)
    panel._add_clustering_overlay(entry, coords, lay, ctx)   # defaults to K-means, so it runs
    sil = [w for w in holder.findChildren(QLabel) if "silhouette" in w.text()]
    assert sil, "the silhouette read-out is present"
    assert "beam-fill bins" in sil[0].text()
    assert entry["_cluster_confound"]["cluster_eta2"] >= 0.25


def test_cluster_verdict_does_not_outlive_the_labels_it_was_measured_for(_app):
    """A verdict measured for K=3 says nothing about the next clustering. Switching the overlay
    back to None must clear both the labels and their verdict, or a stale 'confounded' could ride
    out with a different set of labels."""
    from qtpy.QtWidgets import QWidget, QVBoxLayout, QComboBox
    import pyqtgraph as pg
    ctx = _substrate_ctx()
    panel = _make_panel(ctx)
    spec, ids = ctx.get_data()
    from sklearn.decomposition import PCA
    coords = PCA(n_components=5, random_state=0).fit_transform(spec)
    entry = {"ids": ids, "dots": pg.ScatterPlotItem(),
             "base_spots": [{"brush": None} for _ in ids]}
    holder = QWidget(); lay = QVBoxLayout(holder)
    panel._add_clustering_overlay(entry, coords, lay, ctx)
    assert entry["_cluster_confound"] is not None
    holder.findChildren(QComboBox)[0].setCurrentText("None")
    assert entry["_cluster_labels"] is None and entry["_cluster_confound"] is None


def test_the_tsne_FIGURE_BOX_itself_carries_the_verdict_not_just_the_tab(_app):
    """The banner lives OUTSIDE the white figure box, and the white box is the figure.

    `#tsnePlotBox` exists so the live view matches the exported GIF, and it is a visually
    delimited white rectangle — the natural thing to crop out of a screenshot for a slide. A
    verdict that sits above it does not travel with the plot it is about. So the one-line verdict
    has to be INSIDE the box, under the scatter, where the caption is.
    """
    from qtpy.QtWidgets import QLabel, QWidget
    from sklearn.decomposition import PCA
    ctx = _substrate_ctx()
    panel = _make_panel(ctx)
    # stand in for the real t-SNE fit (slow, and irrelevant to where the verdict is painted)
    panel._embedding_fit = lambda method, spec: PCA(n_components=2, random_state=0).fit_transform(spec)
    tab = panel._build_tsne(ctx)
    box = [w for w in tab.findChildren(QWidget) if w.objectName() == "tsnePlotBox"]
    assert len(box) == 1, "the t-SNE white figure box"
    inside = [w.text() for w in box[0].findChildren(QLabel) if w.text()]
    assert any("SUBSTRATE CONFOUND" in t for t in inside), inside
    assert any("not chemistry" in t for t in inside), inside
    # ...and it is visible, unlike the title/caption hosts which wait for an animation.
    warn = [w for w in box[0].findChildren(QLabel) if "SUBSTRATE CONFOUND" in w.text()]
    assert warn[0].isVisibleTo(box[0])


def test_a_ctx_without_a_raw_arm_gets_the_amber_incomplete_banner_not_a_clean_plot(_app):
    """A legacy/rehydrated art carries no `spectra_raw`. That is 'we could not check', which must
    look different from 'we checked and it is fine' — and must never look like nothing."""
    ctx, *_ = _toy_ctx()                       # no get_raw at all
    panel = _make_panel(ctx)
    tab = panel._build_pca(ctx)
    banners = _banner_labels(tab)
    assert len(banners) == 1
    assert "INCOMPLETE" in banners[0].text()
    assert "Unmeasured is not the same as clean" in banners[0].text()


def test_a_mismatched_raw_arm_is_refused_rather_than_aligned_by_luck(_app):
    """Scoring cell i's embedding coordinate against cell j's raw spectrum would fabricate a
    verdict. A row-count mismatch has to refuse, not truncate."""
    ctx = _substrate_ctx(n=40)
    raw, wn = ctx.get_raw()
    ctx.get_raw = lambda: (raw[:10], wn)       # deliberately wrong length
    panel = _make_panel(ctx)
    gp = panel._glass_proxy(ctx, 40)
    assert not gp.valid
    assert any("cannot be matched cell for cell" in r for r in gp.reasons), gp.reasons


def test_the_glass_proxy_is_measured_once_per_panel(_app):
    """All three sub-tabs embed the same matrix; re-measuring the proxy per tab would triple a
    band-fit over every cell for no new information."""
    ctx = _substrate_ctx()
    calls = {"n": 0}
    raw, wn = ctx.get_raw()

    def _counting():
        calls["n"] += 1
        return raw, wn
    ctx.get_raw = _counting
    panel = _make_panel(ctx)
    spec, _ids = ctx.get_data()
    panel._glass_proxy(ctx, len(spec))
    panel._glass_proxy(ctx, len(spec))
    panel._glass_proxy(ctx, len(spec))
    assert calls["n"] == 1


def test_show_cell_spectrum_sets_curve_for_clicked_cell(_app):
    ctx, spec, ids, wn = _toy_ctx()
    panel = _make_panel(ctx)
    panel._show_cell_spectrum(20)                 # id 20 → row 1
    xs, ys = panel._spec_curve.getData()
    assert np.array_equal(np.asarray(xs), np.asarray(wn))
    assert np.array_equal(np.asarray(ys), spec[1])
    # A DISTINCT id must move the curve to that cell's row (guards a wrong-binding no-op).
    panel._show_cell_spectrum(30)                 # id 30 → row 2
    _, ys2 = panel._spec_curve.getData()
    assert np.array_equal(np.asarray(ys2), spec[2])


def test_show_cell_spectrum_none_clears(_app):
    ctx, spec, ids, wn = _toy_ctx()
    panel = _make_panel(ctx)
    panel._show_cell_spectrum(10)
    panel._show_cell_spectrum(None)
    xs, ys = panel._spec_curve.getData()
    assert xs is None or len(np.asarray(xs)) == 0
    assert ys is None or len(np.asarray(ys)) == 0


def test_show_cell_spectrum_unknown_id_clears(_app):
    ctx, spec, ids, wn = _toy_ctx()
    panel = _make_panel(ctx)
    panel._show_cell_spectrum(20)
    panel._show_cell_spectrum(9999)               # no such cell → clear, don't crash
    xs, _ = panel._spec_curve.getData()
    assert xs is None or len(np.asarray(xs)) == 0


def test_panel_registers_print_diag_hook(_app):
    ctx, *_ = _toy_ctx()
    assert ctx.print_diag is None                 # ResultsWindow hard-sets None
    panel = _make_panel(ctx)
    assert ctx.print_diag == panel._show_cell_spectrum


def test_dot_click_routes_through_live_hook(_app):
    """A single-cell embedding dot-click must reach _show_cell_spectrum via the LIVE ctx.print_diag
    (registered AFTER the scatter was built) — the old build-time capture read None and never fired."""
    ctx, spec, ids, wn = _toy_ctx()
    panel = _make_panel(ctx)
    assert ctx.scatters, "the PCA scatter registered itself on ctx.scatters"
    entry = ctx.scatters[-1]
    dots = entry["dots"]
    fake_point = types.SimpleNamespace(data=lambda: 20)   # id 20 → row 1
    # sigClicked is (plotItem, points, event); the slot binds only the first two.
    dots.sigClicked.emit(dots, [fake_point], None)
    _, ys = panel._spec_curve.getData()
    assert np.array_equal(np.asarray(ys), spec[1])
    assert 20 in ctx.selected                              # existing toggle behavior preserved


def test_set_writes_into_app_state_so_save_sees_it():
    st = AppState()
    ctx = types.SimpleNamespace(app_state=st)
    _get, _set = tsne_anim_accessors(ctx)
    _set({"perp_stop": 40, "coloring_mode": "band"})
    # save reads self._state.get("tsne_animation"): it MUST find the panel's settings.
    assert st.get("tsne_animation") == {"perp_stop": 40, "coloring_mode": "band"}


def test_get_reads_restored_settings_from_app_state():
    st = AppState()
    # restore writes self._state["tsne_animation"] = sanitized_bundle:
    st["tsne_animation"] = {"perp_stop": 35, "coloring_mode": "area"}
    ctx = types.SimpleNamespace(app_state=st)
    _get, _set = tsne_anim_accessors(ctx)
    assert _get() == {"perp_stop": 35, "coloring_mode": "area"}


def test_roundtrip_through_shared_state():
    # A single shared AppState: what the panel sets is exactly what a save would serialize,
    # and what a restore writes is exactly what the panel reads back.
    st = AppState()
    ctx = types.SimpleNamespace(app_state=st)
    _get, _set = tsne_anim_accessors(ctx)
    _set({"fps": 24})
    saved = st.get("tsne_animation")          # save-side read
    st["tsne_animation"] = dict(saved)        # restore-side write (fresh dict)
    assert _get() == {"fps": 24}


def test_missing_app_state_falls_back_to_ctx_attr():
    # No app_state (no BF loaded / bare ctx): the panel must still work in-session via a ctx attr,
    # and not crash.
    ctx = types.SimpleNamespace()
    _get, _set = tsne_anim_accessors(ctx)
    assert _get() is None
    _set({"tween": 8})
    assert getattr(ctx, "tsne_animation") == {"tween": 8}
    assert _get() == {"tween": 8}


def test_none_app_state_falls_back_to_ctx_attr():
    ctx = types.SimpleNamespace(app_state=None)
    _get, _set = tsne_anim_accessors(ctx)
    _set({"dpi": 300})
    assert getattr(ctx, "tsne_animation") == {"dpi": 300}


def test_tsne_gifs_accessor_returns_live_store_from_app_state():
    from raman.analysis.clustering_panel import tsne_gifs_accessors
    from raman.session.gif_store import ZipGifStore
    import types
    st = AppState()
    ctx = types.SimpleNamespace(app_state=st)
    get_store = tsne_gifs_accessors(ctx)
    store = get_store()                                  # creates + stashes an empty store
    assert isinstance(store, ZipGifStore)
    assert st.get("tsne_gif_store") is store             # same object session save will read
    assert get_store() is store                          # idempotent


def test_tsne_gifs_accessor_falls_back_without_app_state():
    from raman.analysis.clustering_panel import tsne_gifs_accessors
    from raman.session.gif_store import ZipGifStore
    import types
    ctx = types.SimpleNamespace()
    store = tsne_gifs_accessors(ctx)()
    assert isinstance(store, ZipGifStore)
    assert getattr(ctx, "tsne_gif_store") is store


def test_tsne_figure_box_fits_narrow_pane_without_hscroll(_app):
    """Regression: the t-SNE figure (scatter + fixed ~258 px side colorbar + wrapped caption) must fit
    a narrow Results pane WITHOUT a horizontal scroll bar. On a 150 %-scaled HiDPI display the pane is
    only ~615 logical px; the old hard 420 px scatter minimum pushed the figure's minimum to ~694 px
    and forced a horizontal scroll bar (colorbar clipped off the right) the moment the animation's
    colorbar appeared. This faithfully rebuilds clustering_panel._build_tsne's white_box and checks
    scroll behaviour at a 600 px viewport, using the REAL _TSNE_SCATTER_MIN_W so the guard tracks the
    code — and proves, inline, that the pre-fix 420 px minimum overflowed the same pane."""
    import pyqtgraph as pg
    from qtpy.QtCore import Qt, QSize
    from qtpy.QtGui import QPixmap
    from qtpy.QtWidgets import QScrollArea, QWidget, QVBoxLayout, QHBoxLayout, QLabel
    from raman.analysis.clustering_panel import _TSNE_SCATTER_MIN_W
    from raman.analysis.perplexity_animation_panel import figure_texts
    from raman.core import tsne_animation as ta

    def _hbar_max(scatter_min_w):
        scatter = pg.PlotWidget(); scatter.setMinimumSize(QSize(420, 420))
        scatter.setMinimumWidth(scatter_min_w)                 # mirrors _build_tsne's override
        cbar = QLabel(); pm = QPixmap(258, 380); pm.fill(Qt.white)
        cbar.setPixmap(pm); cbar.setFixedWidth(258)            # ~2.35in * 110dpi live colorbar
        title = QLabel("Single-Cell Raman t-SNE"); title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cap = QLabel(); cap.setWordWrap(True); cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cap.setText(figure_texts(ta.default_settings(), 2044)[1])
        box = QWidget(); wb = QVBoxLayout(box); wb.setContentsMargins(8, 6, 8, 6); wb.setSpacing(4)
        wb.addWidget(title)
        mid = QHBoxLayout(); mid.setContentsMargins(0, 0, 0, 0); mid.setSpacing(0)
        mid.addWidget(scatter); mid.addWidget(cbar); wb.addLayout(mid); wb.addWidget(cap)
        content = QWidget(); outer = QVBoxLayout(content)
        row = QHBoxLayout(); row.addStretch(1); row.addWidget(box); row.addStretch(1); outer.addLayout(row)
        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setWidget(content)
        sa.setAttribute(Qt.WA_DontShowOnScreen, True); sa.resize(600, 820); sa.show()
        for _ in range(6):
            _app.processEvents()
        return sa.horizontalScrollBar().maximum()

    assert _hbar_max(_TSNE_SCATTER_MIN_W) == 0            # fixed: fits a 600 px pane, no hscroll
    assert _hbar_max(420) > 0                             # mutation proof: the old minimum overflowed
