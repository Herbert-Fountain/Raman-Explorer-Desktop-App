import numpy as np
import pytest
from raman.analysis import perplexity_animation_panel as pap
from raman.core import tsne_animation as ta


@pytest.fixture(scope="module")
def _app():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _spec(n=50):
    rng = np.random.default_rng(0)
    return np.vstack([rng.normal(0, 1, (n // 2, 6)), rng.normal(5, 1, (n - n // 2, 6))]).astype(float)


def test_compute_animation_returns_frames_colors_perps():
    spec = _spec(); wn = np.linspace(400, 3100, 6)
    s = ta.default_settings(); s.update(perp_start=5, perp_stop=15, perp_step=5,
                                        coloring_mode="area", tween=3)
    scalars = {"area": np.arange(spec.shape[0], dtype=float), "fl": None,
               "spectra": spec, "wn": wn}
    res = pap.compute_animation(spec, scalars, s, progress=lambda f: None)
    F = res["frames"]
    assert F.ndim == 3 and F.shape[1] == spec.shape[0] and F.shape[2] == 2
    assert res["colors"].shape == (spec.shape[0], 4)
    assert res["perplexities"].shape[0] == F.shape[0]      # one perplexity per frame
    cb = res["colorbar"]                                   # area -> a continuous scale bar
    assert cb["kind"] == "continuous" and cb["label"] == "Cell Area" and cb["vmax"] > cb["vmin"]


def test_zorder_indices_layers_grey_then_colored_then_selected():
    # highlight marks colored cells; selected marks clicked cells. Draw order must be
    # grey(0) first, colored(1) next, selected(2) last (on top), stable within each tier.
    highlight = np.array([False, True, False, True, True])   # rows 1,3,4 colored; 0,2 grey
    selected = [False, False, False, True, False]            # row 3 clicked
    order = pap.zorder_indices(highlight, selected)
    assert order == [0, 2, 1, 4, 3]                          # grey [0,2], colored [1,4], selected [3]
    # the last-drawn (top) cell is the selected one; grey cells are drawn first (bottom)
    assert order[-1] == 3
    assert set(order[:2]) == {0, 2}


def test_zorder_indices_none_highlight_treats_all_colored():
    # no highlight mask (continuous with all-finite, or a bare ctx): everyone is 'colored' (tier 1)
    # except selected, and the sort is stable so unselected keep their original order.
    order = pap.zorder_indices(None, [False, True, False])
    assert order == [0, 2, 1]                                # row 1 selected -> drawn last


def test_zorder_indices_length_mismatch_falls_back_to_all_colored():
    # a highlight of the wrong length must not crash or mis-order: treat all as colored.
    order = pap.zorder_indices(np.array([True]), [False, False, False])
    assert order == [0, 1, 2]                                # stable identity when no tiers differ


def test_colorbar_meta_threshold_and_band():
    spec = _spec(); wn = np.linspace(400, 3100, 6)
    s = ta.default_settings(); s.update(coloring_mode="fl", color_sub="threshold", threshold_mode="both")
    cb = pap.colorbar_meta(s, {"fl": np.arange(spec.shape[0], dtype=float), "spectra": spec, "wn": wn})
    assert cb["kind"] == "threshold" and cb["label"] == "Fluorescence Intensity (a.u.)"
    s2 = ta.default_settings(); s2.update(coloring_mode="band", band_lo=2850, band_hi=2960)
    cb2 = pap.colorbar_meta(s2, {"spectra": spec, "wn": wn})
    assert cb2["kind"] == "continuous" and "2850" in cb2["label"] and "cm" in cb2["label"]


def test_colorbar_labels_carry_units():
    # The scale bar must state the UNIT of the color values (intensity a.u. / area µm²), not just the
    # band's spectral window. cm⁻¹ describes the band, NOT the colorbar's quantity.
    spec = _spec(); wn = np.linspace(400, 3100, 6)
    n = spec.shape[0]
    # band: color = mean Raman intensity in a.u.; the cm⁻¹ range is the window (both present)
    sb = ta.default_settings(); sb.update(coloring_mode="band", color_sub="continuous",
                                          band_lo=1400, band_hi=1510)
    cbb = pap.colorbar_meta(sb, {"spectra": spec, "wn": wn})
    assert "a.u." in cbb["label"] and "1400" in cbb["label"] and "cm" in cbb["label"]
    # fl: intensity a.u.
    sf = ta.default_settings(); sf.update(coloring_mode="fl", color_sub="continuous")
    cbf = pap.colorbar_meta(sf, {"fl": np.arange(n, dtype=float), "spectra": spec, "wn": wn})
    assert "a.u." in cbf["label"]
    # area: uses the calibrated area_label (unit included) when the scalars carry it
    sa = ta.default_settings(); sa.update(coloring_mode="area", color_sub="continuous")
    cba = pap.colorbar_meta(sa, {"area": np.arange(n, dtype=float), "spectra": spec, "wn": wn,
                                 "area_label": "Cell Area (µm²)"})
    assert "µm²" in cba["label"]


def test_threshold_colors_generalize_to_area_and_band():
    # the top/bottom-% gate now colors by cell area or Raman band, not just fluorescence
    spec = _spec(); wn = np.linspace(400, 3100, 6)
    n = spec.shape[0]
    scalars = {"area": np.arange(n, dtype=float), "fl": np.zeros(n),
               "spectra": spec, "wn": wn, "area_label": "Cell Area (µm²)"}
    for mode in ("area", "band"):
        s = ta.default_settings(); s.update(coloring_mode=mode, color_sub="threshold",
                                            threshold_pct=25.0, threshold_mode="both",
                                            band_lo=800, band_hi=2200)   # overlaps the coarse wn axis
        cols = pap._colors_for(s, scalars)
        assert cols.shape == (n, 4)
        assert len(np.unique(cols, axis=0)) >= 2          # threshold actually split the cells
        cb = pap.colorbar_meta(s, scalars)
        assert cb["kind"] == "threshold"                  # a threshold legend for area/band too


def test_compute_animation_progress_is_called():
    spec = _spec(); s = ta.default_settings(); s.update(perp_start=5, perp_stop=15, perp_step=5)
    seen = []
    pap.compute_animation(spec, {"area": np.arange(spec.shape[0], dtype=float),
                                 "fl": np.arange(spec.shape[0], dtype=float), "spectra": spec,
                                 "wn": np.linspace(400, 3100, 6)}, s, progress=seen.append)
    assert seen and seen[-1] >= 0.99                        # reaches ~done


def test_panel_builds_and_generate_wires_to_run_task(_app):
    # _app: the shared QApplication fixture (see conftest / test_targeting_window `_app`)
    import numpy as np
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from raman.core import tsne_animation as ta
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel

    spec = _spec(40); ids = np.arange(40)
    ctx = SimpleNamespace(get_data=lambda: (spec, ids), wavenumbers=np.linspace(400, 3100, 6),
                          area=np.arange(40, dtype=float), fl={"Live/Dead": np.arange(40, dtype=float)},
                          fl_cid={"Live/Dead": "0"}, ids=ids)
    calls = {}
    def fake_run_task(fn, **kw):
        calls["fn"] = fn; calls["kw"] = kw
        return MagicMock()
    settings = {"val": ta.default_settings()}
    entry = {"dots": MagicMock(), "ids": ids}
    panel = PerplexityAnimationPanel(
        ctx=ctx, entry=entry, get_settings=lambda: settings["val"],
        set_settings=lambda d: settings.__setitem__("val", d),
        cluster_palette=[(200, 0, 0, 255)], run_task=fake_run_task)
    assert panel.root is not None                         # built a widget
    panel._on_generate()                                  # should schedule a background task
    assert "fn" in calls                                  # Generate wired to run_task


def test_on_ready_activates_and_spots_carry_cid(_app):
    import numpy as np
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from raman.core import tsne_animation as ta
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel

    ids = np.arange(6)
    ctx = SimpleNamespace(get_data=lambda: (_spec(6), ids), wavenumbers=np.linspace(400, 3100, 6),
                          area=np.arange(6, dtype=float), fl=None, fl_cid={}, ids=ids, selected={2})
    active = []
    entry = {"dots": MagicMock(), "ids": ids}
    panel = PerplexityAnimationPanel(
        ctx=ctx, entry=entry, get_settings=lambda: ta.default_settings(),
        set_settings=lambda d: None, cluster_palette=[(200, 0, 0, 255)],
        run_task=lambda *a, **k: MagicMock(), on_active=active.append)
    panel._on_ready({"frames": np.zeros((2, 6, 2)),
                     "colors": np.tile([1.0, 0.0, 0.0, 1.0], (6, 1)),
                     "perplexities": np.array([10.0, 10.0]),
                     "colorbar": {"kind": "continuous", "cmap": "magma", "vmin": 0, "vmax": 5,
                                  "label": "Cell area"}})
    assert entry["_perp_active"] is True                  # scatter is now animation-owned (#3 guard)
    assert active and active[-1] is True                  # host told to hide the cluster overlay (#6)
    spots = entry["dots"].setData.call_args.args[0]       # the spots from _render_frame (z-ordered)
    by_cid = {sp["data"]: sp for sp in spots}
    assert set(by_cid) == {int(i) for i in ids}           # #2: every cell present, clicks resolve
    assert by_cid[2]["size"] == 14                        # selected cell {2} highlighted during anim
    assert spots[-1]["data"] == 2                         # selected drawn LAST => on top (z-order)
    panel.deactivate()
    assert entry["_perp_active"] is False and active[-1] is False   # handed back on collapse


def test_on_ready_live_layers_grey_below_colored(_app):
    # The LIVE pyqtgraph path must layer grey cells BEHIND colored ones, driven by self._highlight
    # (set from res["highlight"] in _on_ready). Feed a mixed highlight with NOTHING selected and
    # assert the grey-cell spots form the leading (bottom) block, colored spots the trailing (top).
    # Mutation-resistance: if _render_frame ignored self._highlight, order would be [0..5] and the
    # grey rows {0,2,4} would NOT be the first three spots -> this fails.
    import numpy as np
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from raman.core import tsne_animation as ta
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel

    ids = np.arange(6)
    ctx = SimpleNamespace(get_data=lambda: (_spec(6), ids), wavenumbers=np.linspace(400, 3100, 6),
                          area=np.arange(6, dtype=float), fl=None, fl_cid={}, ids=ids, selected=set())
    entry = {"dots": MagicMock(), "ids": ids}
    panel = PerplexityAnimationPanel(
        ctx=ctx, entry=entry, get_settings=lambda: ta.default_settings(),
        set_settings=lambda d: None, cluster_palette=[(200, 0, 0, 255)],
        run_task=lambda *a, **k: MagicMock())
    grey = [0.5, 0.5, 0.5, 1.0]; red = [1.0, 0.0, 0.0, 1.0]
    colors = np.array([grey, red, grey, red, grey, red])          # rows 0,2,4 grey; 1,3,5 colored
    panel._on_ready({"frames": np.zeros((1, 6, 2)), "colors": colors,
                     "perplexities": np.array([10.0]),
                     "colorbar": {"kind": "threshold", "pos_color": red, "neg_color": [0, 0, 1, 1],
                                  "mode": "positive", "pct": 50.0, "label": "Fluorescence"},
                     "highlight": np.array([False, True, False, True, False, True])})
    spots = entry["dots"].setData.call_args.args[0]
    order = [sp["data"] for sp in spots]
    assert set(order[:3]) == {0, 2, 4}      # grey cells drawn first (bottom)
    assert set(order[3:]) == {1, 3, 5}      # colored cells drawn last (on top)


def test_save_to_session_puts_entry_in_store(_app):
    import numpy as np
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel

    ids = np.arange(6)
    store = ZipGifStore()
    # Save-to-session renders OFF the UI thread via run_task; drive it synchronously here so the
    # _work render + on_done (store.put) both run in-test.
    def _sync_run_task(fn, on_done=None, **kw):
        res = fn(MagicMock())
        if on_done is not None:
            on_done(res)
        return MagicMock()
    ctx = SimpleNamespace(get_data=lambda: (_spec(6), ids), wavenumbers=np.linspace(400, 3100, 6),
                          area=np.arange(6, dtype=float), fl=None, fl_cid={}, ids=ids, selected=set())
    entry = {"dots": MagicMock(), "ids": ids}
    panel = PerplexityAnimationPanel(
        ctx=ctx, entry=entry, get_settings=lambda: ta.default_settings(),
        set_settings=lambda d: None, cluster_palette=[(200, 0, 0, 255)],
        run_task=_sync_run_task, get_gif_store=lambda: store)
    panel._on_ready({"frames": np.zeros((2, 6, 2)),
                     "colors": np.tile([1.0, 0.0, 0.0, 1.0], (6, 1)),
                     "perplexities": np.array([4.0, 6.0]), "colorbar": None,
                     "highlight": np.array([True] * 6)})
    panel._on_save_to_session()
    entries = store.list_entries()
    assert len(entries) == 1
    assert entries[0]["settings"]["fps"] == ta.default_settings()["fps"]
    assert store.get_bytes(entries[0]["id"])[:6] in (b"GIF87a", b"GIF89a")   # real GIF bytes stored


def test_apply_entry_settings_restores_controls(_app):
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    captured = {}
    ctx = SimpleNamespace(get_data=lambda: (_spec(6), np.arange(6)),
                          wavenumbers=np.linspace(400, 3100, 6), area=np.arange(6.0),
                          fl=None, fl_cid={}, ids=np.arange(6), selected=set())
    panel = PerplexityAnimationPanel(
        ctx=ctx, entry={"dots": MagicMock(), "ids": np.arange(6)},
        get_settings=lambda: ta.default_settings(),
        set_settings=lambda d: captured.update(d), cluster_palette=[(200, 0, 0, 255)],
        run_task=lambda *a, **k: MagicMock(), get_gif_store=lambda: ZipGifStore())
    # A FULL settings dict, every field distinct from default_settings(), so a control that Apply
    # forgets to set (the broad try/except would swallow it) makes _current_settings() disagree ->
    # the exact field goes red. Guards all ~18 controls, not just 3.
    want = ta.sanitize({
        "perp_start": 3, "perp_stop": 7, "perp_step": 2, "continuity": "warm",
        "coloring_mode": "band", "color_sub": "threshold", "threshold_pct": 25.0,
        "threshold_mode": "positive", "band_lo": 900.0, "band_hi": 2100.0, "cmap": "viridis",
        "pos_color": [10, 20, 30, 255], "neg_color": [40, 50, 60, 255],
        "fps": 24, "tween": 33, "show_label": False, "dpi": 150,
        "show_axes": True, "show_grid": True,
    })
    panel._apply_entry_settings({"settings": want})
    got = panel._current_settings()
    for key in ("perp_start", "perp_stop", "perp_step", "continuity", "coloring_mode", "color_sub",
                "threshold_pct", "threshold_mode", "band_lo", "band_hi", "cmap", "pos_color",
                "neg_color", "fps", "tween", "show_label", "dpi", "show_axes", "show_grid"):
        assert got[key] == want[key], f"Apply-settings dropped control: {key}"


def test_delete_entry_removes_from_store_and_gallery(_app):
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    store = ZipGifStore()
    store.put({"id": "g1", "name": "one", "settings": ta.default_settings()}, b"GIF89a-x")
    panel = PerplexityAnimationPanel(
        ctx=SimpleNamespace(), entry={"dots": MagicMock(), "ids": np.arange(6)},
        get_settings=lambda: ta.default_settings(), set_settings=lambda d: None,
        cluster_palette=[(200, 0, 0, 255)], run_task=lambda *a, **k: MagicMock(),
        get_gif_store=lambda: store)
    panel._delete_entry("g1")
    assert store.list_entries() == []


def test_import_foreign_gif_copies_into_current_store(_app, tmp_path):
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from raman.core import tsne_animation as ta
    from raman.session import gif_store as gs, session_io as sio
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    # a foreign session zip with one saved gif
    foreign = gs.ZipGifStore(scratch_dir=str(tmp_path / "f"))
    foreign.put({"id": "fg", "name": "foreign", "settings": ta.default_settings()}, b"GIF89a-foreign")
    zp = tmp_path / "other.zip"; sio.write_gif_members(str(zp), foreign)
    meta, reader = sio.read_tsne_gifs_meta(str(zp))
    dest = gs.ZipGifStore(scratch_dir=str(tmp_path / "d"))
    panel = PerplexityAnimationPanel(
        ctx=SimpleNamespace(), entry={"dots": MagicMock(), "ids": np.arange(6)},
        get_settings=lambda: ta.default_settings(), set_settings=lambda d: None,
        cluster_palette=[(200, 0, 0, 255)], run_task=lambda *a, **k: MagicMock(),
        get_gif_store=lambda: dest)
    panel._import_foreign_gif(meta[0], reader)
    out = dest.list_entries()
    assert len(out) == 1 and out[0]["name"] == "foreign"
    assert out[0]["id"] != "fg"                       # fresh id
    assert dest.get_bytes(out[0]["id"]) == b"GIF89a-foreign"


def test_import_foreign_gif_handles_corrupt_reader(_app):
    # A reader raises (missing member / sha256 mismatch) on a corrupt foreign session. Import must
    # degrade gracefully like _view_foreign — no uncaught exception out of the Qt slot, nothing added.
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    store = ZipGifStore()
    panel = PerplexityAnimationPanel(
        ctx=SimpleNamespace(), entry={"dots": MagicMock(), "ids": np.arange(6)},
        get_settings=lambda: ta.default_settings(), set_settings=lambda d: None,
        cluster_palette=[(200, 0, 0, 255)], run_task=lambda *a, **k: MagicMock(),
        get_gif_store=lambda: store)

    def bad_reader(_id):
        raise ValueError("gif failed its integrity check")
    panel._import_foreign_gif({"id": "x", "name": "corrupt", "settings": {}}, bad_reader)  # must not raise
    assert store.list_entries() == []          # nothing imported on failure


def test_axis_grid_toggles_persist(_app):
    # The 'Show axis labels'/'Show grid lines' checkboxes must persist on toggle, like every other
    # control — else a toggle-then-save (no regenerate) loses the setting.
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    captured = {}
    ctx = SimpleNamespace(get_data=lambda: (_spec(6), np.arange(6)),
                          wavenumbers=np.linspace(400, 3100, 6), area=np.arange(6.0),
                          fl=None, fl_cid={}, ids=np.arange(6), selected=set())
    panel = PerplexityAnimationPanel(
        ctx=ctx, entry={"dots": MagicMock(), "ids": np.arange(6)},
        get_settings=lambda: ta.default_settings(),
        set_settings=lambda d: captured.update(d), cluster_palette=[(200, 0, 0, 255)],
        run_task=lambda *a, **k: MagicMock(), get_gif_store=lambda: ZipGifStore())
    panel._chk_axes.setChecked(True)           # emits toggled -> _persist -> _set_settings
    assert captured.get("show_axes") is True
    panel._chk_grid.setChecked(True)
    assert captured.get("show_grid") is True


def test_gif_viewer_movie_is_parented_to_dialog(_app):
    # Regression (app-crash on viewer close): the QMovie AND its QBuffer device must be parented to
    # the viewer dialog so they are torn down WITH it. An unparented movie kept alive past the dialog
    # (the old self._view_keep bug) had a freed device + a running timer on close -> the next timer
    # tick read freed memory and crashed the whole app.
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from raman.core import tsne_animation as ta
    from raman.analysis import sweep_gif as sg
    from raman.session.gif_store import ZipGifStore
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    panel = PerplexityAnimationPanel(
        ctx=SimpleNamespace(), entry={"dots": MagicMock(), "ids": np.arange(6)},
        get_settings=lambda: ta.default_settings(), set_settings=lambda d: None,
        cluster_palette=[(200, 0, 0, 255)], run_task=lambda *a, **k: MagicMock(),
        get_gif_store=lambda: ZipGifStore())
    frames = np.zeros((2, 5, 2)); frames[1] = 1.0
    data = sg.render_gif_bytes(frames, np.tile([1.0, 0, 0, 1], (5, 1)), dpi=50, fps=10, perplexities=[2, 3])
    dlg, mv = panel._build_gif_movie_dialog(data, "t")
    try:
        assert mv.parent() is dlg                                  # movie dies WITH the dialog
        assert mv.device() is not None and mv.device().parent() is dlg   # so does its QBuffer device
        # RESIZABLE: the central fit-label has a small explicit minimum (a plain native-size label
        # would force a huge, un-shrinkable window), and the dialog is not fixed-size. Resizing the
        # label rescales the movie to fit within the new bounds (aspect-preserving).
        from qtpy.QtWidgets import QLabel, QSizePolicy
        central = dlg.findChild(QLabel)
        assert central is not None
        assert (central.minimumWidth(), central.minimumHeight()) == (160, 120)
        assert dlg.maximumWidth() >= 10000 and dlg.maximumHeight() >= 10000    # not fixed-size
        # Anti-glitch: the label must IGNORE its content size hint. Otherwise each movie frame changes
        # its sizeHint -> layout re-runs -> resize -> setScaledSize -> a zoom/jitter feedback loop.
        assert central.sizePolicy().horizontalPolicy() == QSizePolicy.Ignored
        assert central.sizePolicy().verticalPolicy() == QSizePolicy.Ignored
        # fit-to-window: on resize the label rescales the movie to fit its bounds, aspect preserved.
        # (In the live shown dialog, resizeEvent calls this; a hidden widget gets no resize event, so
        # drive the fit directly here.)
        central.resize(300, 220); central._refit()
        ss = mv.scaledSize()
        assert 0 < ss.width() <= 300 and 0 < ss.height() <= 220    # movie scaled to fit the window
    finally:
        dlg.deleteLater()


def test_live_colorbar_renders_into_host_and_hides_for_threshold(_app):
    # The live scale bar lives in a host QLabel to the RIGHT of the plot: a continuous colorbar sets
    # its pixmap + reserves width + shows it; a threshold (or absent) scale clears + hides it.
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from qtpy.QtWidgets import QLabel
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    host = QLabel()
    panel = PerplexityAnimationPanel(
        ctx=SimpleNamespace(), entry={"dots": MagicMock(), "ids": np.arange(6)},
        get_settings=lambda: ta.default_settings(), set_settings=lambda d: None,
        cluster_palette=[(200, 0, 0, 255)], run_task=lambda *a, **k: MagicMock(),
        get_gif_store=lambda: ZipGifStore(), cbar_host=host)
    panel._colorbar = {"kind": "continuous", "cmap": "magma", "vmin": 0.0, "vmax": 5.0,
                       "label": "Cell Area (µm²)"}
    panel._update_live_cbar()
    pm = host.pixmap()
    assert pm is not None and not pm.isNull()          # a colorbar image was drawn
    assert not host.isHidden() and host.maximumWidth() > 0   # shown + width reserved to the right
    # threshold -> the side bar is cleared and hidden (its legend is in the GIF instead)
    panel._colorbar = {"kind": "threshold", "label": "Fluorescence intensity (a.u.)"}
    panel._update_live_cbar()
    assert host.isHidden() and host.maximumWidth() == 0
    pm2 = host.pixmap()
    assert pm2 is None or pm2.isNull()


def test_figure_texts_band_continuous():
    from raman.analysis.perplexity_animation_panel import figure_texts
    s = ta.sanitize({"coloring_mode": "band", "band_lo": 2850, "band_hi": 2960, "perp_start": 2,
                     "perp_stop": 10, "continuity": "independent", "color_sub": "continuous", "cmap": "magma"})
    title, caption = figure_texts(s, 300)
    # the title names the plot; the coloring variable/band is on the colorbar, NOT duplicated here
    assert title == "Single-Cell Raman t-SNE"
    assert "Raman Band Intensity" not in title and "2850" not in title
    assert "n = 300 cells" in caption and "perplexity 2" in caption and "10" in caption
    assert "independent" in caption and "local neighborhood" in caption   # the useful non-obvious bits


def test_figure_texts_title_is_constant_and_caption_carries_details():
    from raman.analysis.perplexity_animation_panel import figure_texts
    # the title no longer varies with coloring mode (the colorbar carries that); the caption still does
    for mode in ("fl", "area", "band"):
        t, _c = figure_texts(ta.sanitize({"coloring_mode": mode}), 10)
        assert t == "Single-Cell Raman t-SNE"
    _t, cap = figure_texts(ta.sanitize({"coloring_mode": "band", "color_sub": "threshold",
                                        "threshold_pct": 15}), 42)
    assert "top/bottom 15%" in cap and "n = 42 cells" in cap


def test_gif_viewer_no_size_shift_across_loop(_app):
    # Regression (shift at the end of each loop cycle): every displayed frame — including frame 0 when
    # the movie loops — must be the SAME size. Under CacheAll, frame 0 was cached at native size before
    # setScaledSize ran, so it redrew oversized on each loop. CacheNone + a pre-start scaled size keep
    # every frame consistent.
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from qtpy.QtCore import Qt
    from qtpy.QtTest import QTest
    from raman.core import tsne_animation as ta
    from raman.analysis import sweep_gif as sg
    from raman.session.gif_store import ZipGifStore
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    panel = PerplexityAnimationPanel(
        ctx=SimpleNamespace(), entry={"dots": MagicMock(), "ids": np.arange(6)},
        get_settings=lambda: ta.default_settings(), set_settings=lambda d: None,
        cluster_palette=[(200, 0, 0, 255)], run_task=lambda *a, **k: MagicMock(),
        get_gif_store=lambda: ZipGifStore())
    fr = np.zeros((4, 5, 2))                                  # 4 DISTINCT same-size frames
    for i in range(4):
        fr[i] = float(i)
    data = sg.render_gif_bytes(fr, np.tile([1.0, 0, 0, 1], (5, 1)), dpi=40, fps=20,
                               perplexities=[2, 3, 4, 5])
    dlg, mv = panel._build_gif_movie_dialog(data, "t")
    dlg.setAttribute(Qt.WA_DontShowOnScreen, True); dlg.resize(400, 300); dlg.show()
    sizes = []
    mv.frameChanged.connect(lambda _i: sizes.append((mv.currentPixmap().width(),
                                                      mv.currentPixmap().height())))
    mv.start(); QTest.qWait(700); mv.stop(); dlg.close()      # 700ms >> one 4-frame@20fps loop
    valid = [s for s in sizes if s[0] > 0 and s[1] > 0]
    assert len(valid) >= 5, f"movie should advance through a loop, got {len(valid)} frames"
    assert len(set(valid)) == 1, f"displayed frame size shifted across the loop: {set(valid)}"


# --- exporting a saved gif + sessions-folder anchoring (gallery Export button) -----------------

def _mk_panel(store):
    """Build a headless PerplexityAnimationPanel wired to `store` (matches the fixtures above)."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from raman.core import tsne_animation as ta
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    return PerplexityAnimationPanel(
        ctx=SimpleNamespace(), entry={"dots": MagicMock(), "ids": np.arange(6)},
        get_settings=lambda: ta.default_settings(), set_settings=lambda d: None,
        cluster_palette=[(200, 0, 0, 255)], run_task=lambda *a, **k: MagicMock(),
        get_gif_store=lambda: store)


def test_gif_store_source_zip_property():
    from raman.session.gif_store import ZipGifStore
    assert ZipGifStore().source_zip is None
    s = ZipGifStore(source_zip="X.zip")
    assert s.source_zip == "X.zip"
    s.retarget("Y.zip")                        # retarget must keep the accessor honest
    assert s.source_zip == "Y.zip"


def test_large_gif_note_only_warns_when_large():
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel as P
    assert P._large_gif_note(0) == ""
    assert P._large_gif_note(5 * 10**6) == ""             # 5 MB stays quiet (common case)
    note = P._large_gif_note(60 * 10**6)                  # 60 MB warns about Photos
    assert "browser" in note and "DPI" in note


def test_gallery_row_has_export_button(_app):
    from qtpy.QtWidgets import QPushButton
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    store = ZipGifStore()
    store.put({"id": "g1", "name": "one", "settings": ta.default_settings()}, b"GIF89a-x")
    panel = _mk_panel(store)
    panel._refresh_gallery()
    labels = [b.text() for b in panel._gallery_box.findChildren(QPushButton)]
    assert "Export" in labels                             # the newly added per-row action
    for kept in ("View", "Apply settings", "Delete"):     # alongside, not replacing, the rest
        assert kept in labels


def test_export_saved_gif_writes_exact_store_bytes(_app, tmp_path, monkeypatch):
    import qtpy.QtWidgets as QtW
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    store = ZipGifStore(scratch_dir=str(tmp_path / "store"))
    payload = b"GIF89a-real-bytes-\x00\x01\x02"
    store.put({"id": "g1", "name": "one", "settings": ta.default_settings()}, payload)
    panel = _mk_panel(store)
    dest = tmp_path / "exported.gif"
    monkeypatch.setattr(QtW.QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(dest), "GIF image (*.gif)")))
    panel._export_saved_gif("g1", "one")
    assert dest.exists() and dest.read_bytes() == payload   # lazy read -> byte-exact copy, no re-render


def test_export_saved_gif_cancel_writes_nothing(_app, tmp_path, monkeypatch):
    import qtpy.QtWidgets as QtW
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    store = ZipGifStore(scratch_dir=str(tmp_path / "store"))
    store.put({"id": "g1", "name": "one", "settings": ta.default_settings()}, b"GIF89a-x")
    panel = _mk_panel(store)
    monkeypatch.setattr(QtW.QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: ("", "")))   # user cancelled
    panel._export_saved_gif("g1", "one")
    assert list(tmp_path.glob("*.gif")) == []               # nothing written on cancel


def test_live_view_pins_axes_to_whole_sweep_extent(_app):
    """When a sweep becomes ready the live scatter's view is pinned to the WHOLE-sweep extent (the
    same limits the GIF uses) with auto-ranging OFF, so the animation plays inside one fixed frame
    instead of rescaling per frame; stopping it restores auto-range for the static scatter."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import numpy as np
    from raman.core import tsne_animation as ta
    from raman.session.gif_store import ZipGifStore
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel
    from raman.analysis.sweep_gif import _axis_limits
    dots = MagicMock(); vb = MagicMock(); dots.getViewBox.return_value = vb   # stable ViewBox to assert on
    panel = PerplexityAnimationPanel(
        ctx=SimpleNamespace(), entry={"dots": dots, "ids": np.arange(5)},
        get_settings=lambda: ta.default_settings(), set_settings=lambda d: None,
        cluster_palette=[(200, 0, 0, 255)], run_task=lambda *a, **k: MagicMock(),
        get_gif_store=lambda: ZipGifStore())
    frames = np.random.default_rng(3).normal(0, 1, (4, 5, 2))
    panel._on_ready({"frames": frames, "colors": np.tile([1.0, 0, 0, 1], (5, 1)),
                     "perplexities": [2, 3, 4, 5], "colorbar": None, "highlight": None})
    (x0, x1), (y0, y1) = _axis_limits(frames)
    assert vb.disableAutoRange.called                              # per-frame auto-range turned OFF
    vb.setRange.assert_called_once_with(xRange=(x0, x1), yRange=(y0, y1), padding=0)  # whole-sweep extent
    panel.deactivate()
    assert vb.enableAutoRange.called                              # static scatter gets auto-range back


def test_sessions_dir_hint_prefers_loaded_session_folder(_app, tmp_path):
    import os
    from raman.session.gif_store import ZipGifStore
    sess = tmp_path / "sessions"; sess.mkdir()
    store = ZipGifStore(source_zip=str(sess / "S1.zip"))     # file need not exist; the dir does
    panel = _mk_panel(store)
    assert os.path.normpath(panel._sessions_dir_hint()) == os.path.normpath(str(sess))


def test_status_long_path_does_not_widen_panel(_app):
    """Regression: exporting sets the status line to a full file path. It must WRAP inside the panel
    and never widen it into a horizontal scroll bar (the Export button brought the scroll bar back).
    The panel is placed in a widgetResizable scroll area at the ~615 px pane width the real HiDPI
    Results pane has, and given a no-space path — the worst case, an unbreakable token word-wrap alone
    can't split — so the guard exercises the Ignored size-policy half of the fix. (Without the fix the
    panel's minimum jumps to ~940 px and this scroll bar appears — verified out of band.)"""
    from qtpy.QtCore import Qt
    from qtpy.QtWidgets import QScrollArea
    from raman.session.gif_store import ZipGifStore
    panel = _mk_panel(ZipGifStore())
    sa = QScrollArea(); sa.setWidgetResizable(True); sa.setWidget(panel.root)
    sa.setAttribute(Qt.WA_DontShowOnScreen, True); sa.resize(615, 700); sa.show()
    panel._status.setText("Exported GIF (14683 KB): /home/user/code/RamanExplorer/data/targeting/"
                          "sessions/tsne_area_top-bottom-25pct_p2-10_10fps.gif")
    panel._status.updateGeometry(); panel.root.updateGeometry()
    for _ in range(6):
        _app.processEvents()
    assert sa.horizontalScrollBar().maximum() == 0    # the long path wrapped; the panel did not widen


def test_figure_texts_NEVER_carries_a_substrate_verdict():
    """`figure_texts` is the ONLY text `sweep_gif` receives, so it is the only route by which
    anything can be burned into an exported GIF frame.

    It used to take a ``substrate_note`` and prepend "\u26a0 SUBSTRATE CONFOUND ..." as the caption's
    first line, which `sweep_gif._split_caption` then painted in red above the plot. Removed on
    2026-07-22 at the operator's instruction along with the rest of the on-plot warnings: a GIF that
    ends up in a talk must not assert a substrate caveat he did not ask for and that need not hold
    on a different coverslip. Checking the parameter is GONE, not merely unused, is the point --
    an optional kwarg left in place is an invitation to start passing it again.
    """
    import inspect
    from raman.analysis.perplexity_animation_panel import figure_texts
    assert "substrate_note" not in inspect.signature(figure_texts).parameters

    for mode in ("fl", "area", "band"):
        _t, cap = figure_texts(ta.sanitize({"coloring_mode": mode}), 300)
        for marker in ("SUBSTRATE", "substrate", "confound", "beam fill", "coverslip", "\u26a0"):
            assert marker not in cap, (mode, cap)
        assert "\n" not in cap, "a lone caption line -- the warning line is what added the break"
        assert "n = 300 cells" in cap          # ...and the ordinary caption is intact


def test_the_animation_panel_no_longer_reads_a_verdict_off_the_entry():
    """`_substrate_note` was the seam: it pulled the t-SNE tab's SubstrateReport off
    `entry["_substrate_report"]` and turned it into the GIF caption's warning line. It is gone, so
    the seam is closed at the panel end as well as at `figure_texts`.

    The report is STILL parked on the entry by the t-SNE tab -- it is a measurement a deliberate
    caller may want -- which is exactly why the guard is on the reader and not on the entry."""
    import pyqtgraph as pg
    from raman.analysis import substrate_confound as sc
    entry = {"dots": pg.ScatterPlotItem(), "ids": np.arange(4),
             "_substrate_report": sc.SubstrateReport(verdict="confounded")}
    panel = pap.PerplexityAnimationPanel.__new__(pap.PerplexityAnimationPanel)
    panel.entry = entry
    assert not hasattr(panel, "_substrate_note")


def test_the_live_caption_and_the_export_caption_are_now_identical(_app):
    """They used to differ on purpose: the live t-SNE figure box had its own red verdict host, so
    the caption omitted the verdict there and carried it only in the export. With the verdict gone
    from both, that asymmetry has no reason to exist -- and a live view that still disagrees with
    the GIF it is supposed to preview is the bug the shared `figure_texts` was introduced to kill.
    """
    import pyqtgraph as pg
    from qtpy.QtWidgets import QLabel
    from raman.analysis import substrate_confound as sc
    title_host, cap_host = QLabel(), QLabel()
    entry = {"dots": pg.ScatterPlotItem(), "ids": np.arange(4),
             "_perp_title_host": title_host, "_perp_caption_host": cap_host,
             "_substrate_report": sc.SubstrateReport(verdict="confounded")}
    panel = pap.PerplexityAnimationPanel.__new__(pap.PerplexityAnimationPanel)
    panel.entry = entry
    panel._frames = np.zeros((3, 7, 2))
    panel._current_settings = lambda: ta.default_settings()
    panel._update_live_texts()
    _t, exported = pap.figure_texts(ta.default_settings(), 7)
    assert cap_host.text() == exported
    assert "SUBSTRATE" not in cap_host.text()
