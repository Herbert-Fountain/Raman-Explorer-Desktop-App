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
    panel = PerplexityAnimationPanel(
        ctx=ctx, dots_item=MagicMock(), get_settings=lambda: settings["val"],
        set_settings=lambda d: settings.__setitem__("val", d),
        cluster_palette=[(200, 0, 0, 255)], run_task=fake_run_task)
    assert panel.root is not None                         # built a widget
    panel._on_generate()                                  # should schedule a background task
    assert "fn" in calls                                  # Generate wired to run_task
