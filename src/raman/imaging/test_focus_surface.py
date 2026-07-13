import numpy as np
import pytest
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.imaging.focus_surface import make_focus_grid, fit_focus_surface, FocusSurface


# ---- make_focus_grid ---------------------------------------------------------

def test_grid_shape_and_bounds():
    targets = [(0.0, 0.0), (100.0, 0.0), (0.0, 60.0), (100.0, 60.0), (40.0, 30.0)]
    grid = make_focus_grid(targets, n_grid=7, margin_frac=0.0)
    assert grid.shape == (49, 2)
    assert grid[:, 0].min() == pytest.approx(0.0)
    assert grid[:, 0].max() == pytest.approx(100.0)
    assert grid[:, 1].min() == pytest.approx(0.0)
    assert grid[:, 1].max() == pytest.approx(60.0)


def test_grid_margin_insets():
    targets = [(0.0, 0.0), (100.0, 100.0)]
    grid = make_focus_grid(targets, n_grid=3, margin_frac=0.1)
    assert grid[:, 0].min() == pytest.approx(10.0)
    assert grid[:, 0].max() == pytest.approx(90.0)


def test_grid_rejects_bad_input():
    with pytest.raises(ValueError):
        make_focus_grid([(0.0, 0.0)], n_grid=1)
    with pytest.raises(ValueError):
        make_focus_grid([1.0, 2.0, 3.0], n_grid=3)


# ---- fit_focus_surface -------------------------------------------------------

def _sample_on(fn, n=7, x0=0.0, x1=100.0, y0=0.0, y1=60.0):
    xs = np.linspace(x0, x1, n)
    ys = np.linspace(y0, y1, n)
    gx, gy = np.meshgrid(xs, ys)
    xy = np.column_stack([gx.ravel(), gy.ravel()])
    z = np.array([fn(x, y) for x, y in xy])
    return np.column_stack([xy, z])


def test_recovers_tilted_plane():
    plane = lambda x, y: 0.03 * x - 0.02 * y + 5.0
    surf = fit_focus_surface(_sample_on(plane), smoothing=0.0)
    assert surf.predict_one(50.0, 30.0) == pytest.approx(plane(50.0, 30.0), abs=0.05)
    assert surf.rms_residual_um < 0.05


def test_recovers_curved_surface():
    bowl = lambda x, y: 3.0 * np.sin(x / 40.0) + 2.0 * np.cos(y / 30.0)
    surf = fit_focus_surface(_sample_on(bowl, n=9), smoothing=0.0)
    assert surf.predict_one(50.0, 30.0) == pytest.approx(bowl(50.0, 30.0), abs=0.3)


def test_rejects_outlier():
    plane = lambda x, y: 0.03 * x - 0.02 * y + 5.0
    s = _sample_on(plane)
    s[10, 2] += 40.0  # one wild autofocus failure
    surf = fit_focus_surface(s, smoothing=1.0, outlier_k=3.0)
    assert surf.n_dropped >= 1
    assert surf.predict_one(50.0, 30.0) == pytest.approx(plane(50.0, 30.0), abs=1.0)


def test_too_few_points_raises():
    with pytest.raises(ValueError):
        fit_focus_surface(np.array([[0.0, 0.0, 1.0], [1.0, 1.0, 2.0]]), min_points=6)


def test_contains_hull():
    plane = lambda x, y: 1.0
    surf = fit_focus_surface(_sample_on(plane))
    assert surf.contains(50.0, 30.0) is True
    assert surf.contains(1000.0, 1000.0) is False
