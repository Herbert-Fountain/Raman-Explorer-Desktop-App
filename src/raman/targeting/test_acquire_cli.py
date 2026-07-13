import numpy as np
import pytest
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.targeting.acquire_cli import (run_acquisition, AcquireConfig, AcquisitionAbort,
                         read_targets_csv)


class FakeDriver:
    def __init__(self, surface_fn, noise=0.0, z_start=0.0):
        self.surface_fn = surface_fn
        self.noise = noise
        self._z = z_start
        self._xy = (0.0, 0.0)
        self.acquired = []          # (name, x, y, z)
        self.saved = None
        self.released = False
        self._rng = np.random.default_rng(0)

    def connect(self): pass
    def request_write_access(self): return True
    def get_software_z(self): return self._z
    def move_z(self, z): self._z = z
    def move_xy(self, x, y): self._xy = (x, y)

    def autofocus(self):
        x, y = self._xy
        n = self._rng.normal(0.0, self.noise) if self.noise else 0.0
        self._z = self.surface_fn(x, y) + n
        return self._z

    def acquire(self, name):
        self.acquired.append((name, self._xy[0], self._xy[1], self._z))

    def save_project(self, name, directory): self.saved = (name, directory)
    def release(self): self.released = True


PLANE = lambda x, y: 0.02 * x + 0.01 * y          # gentle tilt, within +/-50
TARGETS = [(f"cell_{i:03d}", float(x), float(y))
           for i, (x, y) in enumerate([(10, 10), (90, 10), (10, 50), (90, 50), (50, 30)])]


def test_visits_every_target_at_surface_z(tmp_path):
    d = FakeDriver(PLANE)
    cfg = AcquireConfig(first_point_check=False, log_path=str(tmp_path / "log.csv"))
    res = run_acquisition(TARGETS, d, cfg)
    assert res.n_acquired == len(TARGETS)
    for name, x, y, z in d.acquired:
        assert z == pytest.approx(PLANE(x, y), abs=0.5)
    assert d.saved is not None
    assert d.released is True
    assert res.surface_rms_um < 0.5


def test_dry_run_acquires_nothing(tmp_path):
    d = FakeDriver(PLANE)
    cfg = AcquireConfig(first_point_check=False, dry_run=True, log_path=str(tmp_path / "log.csv"))
    res = run_acquisition(TARGETS, d, cfg)
    assert d.acquired == []
    assert d.saved is None
    assert res.n_acquired == 0
    assert d.released is True          # planning-only path must not leave the instrument locked


def test_z_safety_clamps(tmp_path):
    steep = lambda x, y: 1.0 * x            # x up to 90 -> z up to 90, window is +/-50
    d = FakeDriver(steep)
    cfg = AcquireConfig(first_point_check=False, z_margin_um=50.0,
                        max_rms_um=1e6, log_path=str(tmp_path / "log.csv"))
    res = run_acquisition(TARGETS, d, cfg)
    assert res.n_clamped >= 1
    for _, _, _, z in d.acquired:
        assert -50.0 <= z <= 50.0


def test_reliability_gate_aborts(tmp_path):
    d = FakeDriver(PLANE, noise=5.0)
    cfg = AcquireConfig(first_point_check=False, max_rms_um=1.0,
                        log_path=str(tmp_path / "log.csv"))
    with pytest.raises(AcquisitionAbort):
        run_acquisition(TARGETS, d, cfg)
    assert d.released is True          # an RMS-too-high abort must release, not leave the WITec UI locked


def test_too_few_focus_points_abort_releases_the_instrument(tmp_path):
    # every autofocus lands far outside the Z-safety window -> all grid points dropped -> too-few-points
    # abort. Before the fix this raise skipped driver.release(), leaving the instrument locked.
    d = FakeDriver(lambda x, y: 1.0e6)
    cfg = AcquireConfig(first_point_check=False, z_margin_um=10.0, log_path=str(tmp_path / "log.csv"))
    with pytest.raises(AcquisitionAbort):
        run_acquisition(TARGETS, d, cfg)
    assert d.released is True


def test_an_exception_during_the_focus_grid_releases_the_instrument(tmp_path):
    d = FakeDriver(PLANE)
    d.autofocus = lambda: (_ for _ in ()).throw(RuntimeError("autofocus hardware fault"))
    cfg = AcquireConfig(first_point_check=False, log_path=str(tmp_path / "log.csv"))
    with pytest.raises(RuntimeError):
        run_acquisition(TARGETS, d, cfg)
    assert d.released is True          # a driver fault mid-grid must still release write access


def test_first_point_rejection_aborts(tmp_path):
    d = FakeDriver(PLANE)
    cfg = AcquireConfig(first_point_check=True, log_path=str(tmp_path / "log.csv"))
    with pytest.raises(AcquisitionAbort):
        run_acquisition(TARGETS, d, cfg, confirm_fn=lambda: False)
    assert d.acquired == []


def test_read_targets_csv(tmp_path):
    p = tmp_path / "points.csv"
    p.write_text("cell_0001,100.5,200.25\nblank_001,50.0,50.0\n", encoding="ascii")
    targets = read_targets_csv(str(p))
    assert targets == [("cell_0001", 100.5, 200.25), ("blank_001", 50.0, 50.0)]


def test_read_targets_csv_skips_blank_lines(tmp_path):
    p = tmp_path / "points.csv"
    p.write_text("cell_0001,1.0,2.0\n\n  \ncell_0002,3.0,4.0\n", encoding="ascii")
    assert len(read_targets_csv(str(p))) == 2
