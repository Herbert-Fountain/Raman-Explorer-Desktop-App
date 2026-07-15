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
    assert cb["kind"] == "continuous" and cb["label"] == "Cell area" and cb["vmax"] > cb["vmin"]


def test_colorbar_meta_threshold_and_band():
    spec = _spec(); wn = np.linspace(400, 3100, 6)
    s = ta.default_settings(); s.update(coloring_mode="fl", color_sub="threshold", threshold_mode="both")
    cb = pap.colorbar_meta(s, {"fl": np.arange(spec.shape[0], dtype=float), "spectra": spec, "wn": wn})
    assert cb["kind"] == "threshold" and cb["label"] == "Fluorescence"
    s2 = ta.default_settings(); s2.update(coloring_mode="band", band_lo=2850, band_hi=2960)
    cb2 = pap.colorbar_meta(s2, {"spectra": spec, "wn": wn})
    assert cb2["kind"] == "continuous" and "2850" in cb2["label"] and "cm" in cb2["label"]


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
    spots = entry["dots"].setData.call_args.args[0]       # the spots from _render_frame
    assert spots[0]["data"] == int(ids[0])                # #2: clicks can resolve to a cell
    assert spots[2]["size"] == 14                          # selected cell {2} highlighted during anim
    panel.deactivate()
    assert entry["_perp_active"] is False and active[-1] is False   # handed back on collapse
