import numpy as np
from raman.analysis import perplexity_animation_panel as pap
from raman.core import tsne_animation as ta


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
