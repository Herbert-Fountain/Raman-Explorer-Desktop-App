import numpy as np
import focal_bands as fb


class _PlaneSurface:
    """z = a*x + b*y + c; a disk of radius R around the origin is 'in hull'."""
    def __init__(self, a=0.01, b=0.0, c=0.0, radius=1000.0):
        self.a, self.b, self.c, self.R = a, b, c, radius

    def predict_one(self, x, y):
        return self.a * x + self.b * y + self.c

    def contains(self, x, y):
        return (x * x + y * y) ** 0.5 <= self.R


def test_band_count_matches_ceil():
    assert fb.band_count(10.0, 1.0) == 5      # span 10, width 2 -> 5
    assert fb.band_count(0.0, 1.0) == 1       # flat -> single band
    assert fb.band_count(2.1, 1.0) == 2


def test_every_cell_within_tolerance_of_its_band_set_z():
    surf = _PlaneSurface(a=0.01)                       # 0.01 µm/µm tilt
    xs = np.linspace(-500, 500, 51)                    # z ranges -5..+5 µm
    xy = np.column_stack([xs, np.zeros_like(xs)])
    tol = 1.0
    plan = fb.assign_bands(xy, surf, tolerance_um=tol)
    for band in plan.bands:
        for i in band.target_indices:
            assert abs(plan.predicted_z_um[i] - band.set_z_um) <= tol + 1e-9


def test_bands_are_ascending_and_cover_all_points():
    surf = _PlaneSurface(a=0.01)
    xy = np.column_stack([np.linspace(-500, 500, 51), np.zeros(51)])
    plan = fb.assign_bands(xy, surf, tolerance_um=1.0)
    zs = [b.set_z_um for b in plan.bands]
    assert zs == sorted(zs)
    covered = sorted(i for b in plan.bands for i in b.target_indices)
    assert covered == list(range(51))


def test_flat_surface_is_one_band():
    surf = _PlaneSurface(a=0.0)
    xy = np.column_stack([np.linspace(-500, 500, 11), np.zeros(11)])
    plan = fb.assign_bands(xy, surf, tolerance_um=1.0)
    assert plan.n_bands == 1


def test_extrapolated_points_are_flagged():
    surf = _PlaneSurface(a=0.01, radius=100.0)         # small hull
    xy = np.array([[0.0, 0.0], [500.0, 0.0]])          # 2nd is outside hull
    plan = fb.assign_bands(xy, surf, tolerance_um=1.0)
    assert plan.in_hull.tolist() == [True, False]
    assert plan.extrapolated_indices == [1]
