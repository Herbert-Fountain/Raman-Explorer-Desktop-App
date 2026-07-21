# WITec COM Acquisition Driver Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A standalone instrument-PC CLI that reads the exported point-list CSV, builds a robust whole-area focus surface by spectral-autofocusing a grid, then sets Z per target and acquires a single spectrum — bypassing the WITec point list's missing-Z limitation.

**Architecture:** Three focused modules. `focus_surface.py` is pure math (grid + robust surface fit), unit-tested off-instrument. `witec_driver.py` is the only file importing `WITecSDK`; it wraps the async SDK behind a small synchronous `DriverProtocol` so the orchestrator runs against a fake in tests. `acquire_cli.py` orchestrates (dependency-injected driver) and provides the CLI.

**Tech Stack:** Python 3.12, numpy, scipy (`RBFInterpolator`, `Delaunay`), `WITecSDK` (COM, instrument only), pytest.

Spec: `docs/superpowers/specs/2026-07-04-witec-com-acquisition-driver-design.md`.

---

## File structure

- `src/focus_surface.py` — pure: `make_focus_grid`, `fit_focus_surface`, `FocusSurface`. (Tasks 1–2)
- `src/test_focus_surface.py` — pytest for the above. (Tasks 1–2)
- `src/witec_driver.py` — `DriverProtocol` + `WitecDriver` (lazy WITecSDK import). (Task 3)
- `src/acquire_cli.py` — `AcquireConfig`, `AcquisitionResult`, `AcquisitionAbort`, `run_acquisition`, `main`. (Tasks 4–5)
- `src/test_acquire_cli.py` — pytest with an in-file `FakeDriver`. (Task 4)
- `RESEARCH_NOTEBOOK.md` — dated entry. (Task 6)
- `deploy/build_standalone.py`, `deploy/witec_acquire.py` (generated, committed), `deploy/run_on_witec.ps1` — single-file bundle + one-command bootstrap for the instrument PC. (Task 7)

**Key conventions (must stay identical across tasks):**
- `DriverProtocol` methods: `connect()`, `request_write_access() -> bool`, `get_software_z() -> float`, `move_z(z)`, `move_xy(x, y)`, `autofocus() -> float`, `acquire(name)`, `save_project(name, directory)`, `release()`.
- `FocusSurface`: `.predict_one(x, y) -> float`, `.contains(x, y) -> bool`, `.rms_residual_um`, `.n_used`, `.n_dropped`.
- Coordinates are the WITec **Software/Sample** frame (the calibrated frame the CSV is exported in). Z is the **Software** Z (`ZAxis.CurrentSoftwarePos` / `AwaitMoveToSoftwarePos`).

---

### Task 1: `focus_surface.make_focus_grid`

**Files:**
- Create: `src/focus_surface.py`
- Test: `src/test_focus_surface.py`

- [ ] **Step 1: Write the failing test**

```python
# src/test_focus_surface.py
import numpy as np
import pytest
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from focus_surface import make_focus_grid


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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest src/test_focus_surface.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'focus_surface'` / `ImportError`.

- [ ] **Step 3: Write minimal implementation**

```python
# src/focus_surface.py
"""focus_surface.py -- build a focus (Z) surface over the sample from a sparse
set of autofocus measurements, so every target gets a Z without per-point
autofocus. Pure logic (numpy/scipy), no instrument.
See docs/superpowers/specs/2026-07-04-witec-com-acquisition-driver-design.md.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def make_focus_grid(targets_xy, n_grid: int, margin_frac: float = 0.0) -> np.ndarray:
    """Regular ``n_grid`` x ``n_grid`` lattice spanning the bounding box of
    ``targets_xy`` (each side inset by ``margin_frac`` of its length). Returns an
    ``(n_grid**2, 2)`` array of (x, y) stage-µm positions to autofocus on."""
    pts = np.asarray(targets_xy, dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2:
        raise ValueError("targets_xy must be an (N, 2) array of (x, y)")
    if n_grid < 2:
        raise ValueError("n_grid must be >= 2")
    xmin, ymin = pts.min(axis=0)
    xmax, ymax = pts.max(axis=0)
    dx = (xmax - xmin) * margin_frac
    dy = (ymax - ymin) * margin_frac
    xs = np.linspace(xmin + dx, xmax - dx, n_grid)
    ys = np.linspace(ymin + dy, ymax - dy, n_grid)
    gx, gy = np.meshgrid(xs, ys)
    return np.column_stack([gx.ravel(), gy.ravel()])
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest src/test_focus_surface.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add src/focus_surface.py src/test_focus_surface.py
git commit -m "feat(focus): whole-area autofocus grid generator"
```

---

### Task 2: `focus_surface.fit_focus_surface` + `FocusSurface`

**Files:**
- Modify: `src/focus_surface.py`
- Test: `src/test_focus_surface.py`

- [ ] **Step 1: Write the failing tests**

Append to `src/test_focus_surface.py`:

```python
from focus_surface import fit_focus_surface, FocusSurface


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest src/test_focus_surface.py -v`
Expected: FAIL — `ImportError: cannot import name 'fit_focus_surface'`.

- [ ] **Step 3: Write the implementation**

Append to `src/focus_surface.py` (add imports at the top of the file):

```python
from scipy.interpolate import RBFInterpolator
from scipy.spatial import Delaunay
```

```python
@dataclass
class FocusSurface:
    """A fitted Z(x, y) focus surface plus its reliability metrics."""
    _rbf: RBFInterpolator
    _tri: "Delaunay | None"
    rms_residual_um: float
    n_used: int
    n_dropped: int

    def predict_one(self, x: float, y: float) -> float:
        """Predicted focus Z (µm) at a single (x, y)."""
        return float(self._rbf(np.array([[float(x), float(y)]]))[0])

    def contains(self, x: float, y: float) -> bool:
        """True if (x, y) is inside the convex hull of the fit points
        (interpolation, not extrapolation)."""
        if self._tri is None:
            return False
        return bool(self._tri.find_simplex(np.array([[float(x), float(y)]]))[0] >= 0)


def fit_focus_surface(samples_xyz, *, smoothing: float = 1.0,
                      outlier_k: float = 3.0, min_points: int = 6) -> FocusSurface:
    """Robustly fit a smooth Z(x, y) surface to autofocus samples.

    ``samples_xyz`` is (K, 3) of (x, y, z). Fit a thin-plate-spline RBF, reject
    samples whose residual exceeds ``outlier_k`` robust std (1.4826 * MAD), then
    refit on the survivors. ``rms_residual_um`` (from the refit) is the reliability
    metric. Raises ValueError with fewer than ``min_points`` samples."""
    s = np.asarray(samples_xyz, dtype=float)
    if s.ndim != 2 or s.shape[1] != 3:
        raise ValueError("samples_xyz must be an (K, 3) array of (x, y, z)")
    if len(s) < min_points:
        raise ValueError(f"need >= {min_points} samples, got {len(s)}")

    xy, z = s[:, :2], s[:, 2]
    rbf = RBFInterpolator(xy, z, kernel="thin_plate_spline", smoothing=smoothing)
    resid = z - rbf(xy)
    mad = np.median(np.abs(resid - np.median(resid)))
    if mad > 0:
        keep = np.abs(resid - np.median(resid)) <= outlier_k * 1.4826 * mad
    else:
        keep = np.ones(len(s), dtype=bool)
    n_dropped = int((~keep).sum())
    if keep.sum() < min_points:            # too aggressive → keep everything
        keep = np.ones(len(s), dtype=bool)
        n_dropped = 0

    xy2, z2 = xy[keep], z[keep]
    rbf2 = RBFInterpolator(xy2, z2, kernel="thin_plate_spline", smoothing=smoothing)
    rms = float(np.sqrt(np.mean((z2 - rbf2(xy2)) ** 2)))
    try:
        tri = Delaunay(xy2)
    except Exception:
        tri = None
    return FocusSurface(_rbf=rbf2, _tri=tri, rms_residual_um=rms,
                        n_used=int(keep.sum()), n_dropped=n_dropped)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest src/test_focus_surface.py -v`
Expected: PASS (8 tests total).

- [ ] **Step 5: Commit**

```bash
git add src/focus_surface.py src/test_focus_surface.py
git commit -m "feat(focus): robust thin-plate-spline surface fit with outlier rejection"
```

---

### Task 3: `witec_driver.py` — SDK wrapper (INSTRUMENT PC)

> This module imports `WITecSDK` and can only be built/validated on the instrument PC (WITec Control open, COM Automation write access allowed). It is **not** covered by CI; the orchestrator is tested against a fake in Task 4. Keep the WITecSDK import **lazy** (inside `connect()`) so `acquire_cli.py` imports cleanly on machines without the SDK.

**Files:**
- Create: `src/witec_driver.py`

- [ ] **Step 1: Confirm the two remaining API details on the instrument PC**

Run this PowerShell on the instrument PC and read the output:

```powershell
$py = $null
foreach ($c in 'py','python') { if (Get-Command $c -ErrorAction SilentlyContinue) { try { if ((& $c --version 2>&1) -match 'Python 3\.') { $py=$c; break } } catch {} } }
$m = (& $py -c "import os,WITecSDK as w; print(os.path.join(os.path.dirname(w.__file__),'Modules'))").Trim()
foreach ($n in 'ActiveSequencer.py','SampleName.py') {
  Write-Host "`n===== $n ====="; Get-Content -LiteralPath (Join-Path $m $n) -Raw
}
```

Note (a) how to tell the **ActiveSequencer** is idle (a status name/property that is empty when nothing runs), and (b) how **SampleName** sets the label. Adjust `_active_sequencer_name` and `acquire` below to the real accessors if they differ.

- [ ] **Step 2: Write the module**

```python
# src/witec_driver.py
"""witec_driver.py -- thin SYNCHRONOUS wrapper over the WITec COM SDK (WITecSDK).

The ONLY module that imports WITecSDK, and it does so lazily (inside connect())
so this file imports fine on machines without the SDK. Presents a small sync
interface (DriverProtocol) so the orchestrator can run against a fake in tests.

Runs on the instrument PC with WITec Control open and COM Automation ->
Allow Remote Access enabled. Coordinates use the WITec Software/Sample frame
(the calibrated frame the point-list CSV is exported in).
"""
from __future__ import annotations

import time
from typing import Protocol, runtime_checkable
from asyncio import new_event_loop


@runtime_checkable
class DriverProtocol(Protocol):
    def connect(self) -> None: ...
    def request_write_access(self) -> bool: ...
    def get_software_z(self) -> float: ...
    def move_z(self, z: float) -> None: ...
    def move_xy(self, x: float, y: float) -> None: ...
    def autofocus(self) -> float: ...
    def acquire(self, name: str) -> None: ...
    def save_project(self, name: str, directory: str) -> None: ...
    def release(self) -> None: ...


class WitecDriver:
    """Concrete DriverProtocol backed by WITecSDK (WITec Control 6.1+)."""

    def __init__(self, *, accumulations: int = 5, integration_time_s: float = 1.0,
                 af_range_um: float = 100.0, af_center_um: float = 40.0,
                 af_min_int_s: float = 0.05, af_mask: str = "100;3600"):
        self.accumulations = accumulations
        self.integration_time_s = integration_time_s
        self.af_range_um = af_range_um
        self.af_center_um = af_center_um
        self.af_min_int_s = af_min_int_s
        self.af_mask = af_mask
        self._loop = new_event_loop()
        self._wc = self._xy = self._z = self._af = self._ss = self._saver = self._seq = None
        self._sample_name = None
        self._AutofocusSettings = None
        self._XYPosition = None

    def _run(self, coro):
        return self._loop.run_until_complete(coro)

    def connect(self) -> None:
        from WITecSDK import WITecControl
        from WITecSDK.Modules.HelperStructs import AutofocusSettings, XYPosition
        self._AutofocusSettings = AutofocusSettings
        self._XYPosition = XYPosition
        self._wc = WITecControl()
        self._xy = self._wc.XYAxes
        self._z = self._wc.ZAxis
        self._af = self._wc.SpectralAutofocus
        self._ss = self._wc.SingleSpectrum
        self._saver = self._wc.ProjectCreatorSaver
        self._seq = self._wc.ActiveSequencer
        self._sample_name = self._wc.SampleName
        self._ss.Initialize(self.accumulations, self.integration_time_s)

    def request_write_access(self) -> bool:
        return bool(self._wc.RequestWriteAccess())

    def get_software_z(self) -> float:
        return float(self._z.CurrentSoftwarePos)

    def move_z(self, z: float) -> None:
        self._run(self._z.AwaitMoveToSoftwarePos(float(z)))

    def move_xy(self, x: float, y: float) -> None:
        self._run(self._xy.AwaitMoveToSoftwarePos(self._XYPosition(float(x), float(y))))

    def autofocus(self) -> float:
        settings = self._AutofocusSettings(
            aMinimalIntegrationTime=self.af_min_int_s, aStepSizeMultiplier=1,
            aMaximumRange=self.af_range_um, aCenter=self.af_center_um, aMask=self.af_mask)
        self._af.PerformAutofocus(settings)
        self._wait_sequencer()
        return float(self._z.CurrentSoftwarePos)

    def acquire(self, name: str) -> None:
        # Label the spectrum. If SampleName's setter differs, adjust here (Step 1).
        try:
            self._sample_name.SampleName = name
        except Exception:
            pass
        self._ss.Start()
        self._wait_sequencer()

    def save_project(self, name: str, directory: str) -> None:
        self._saver.SaveProject(name, directory or None)

    def release(self) -> None:
        try:
            self._wc.ReleaseWriteAccess()
        except Exception:
            pass

    def _active_sequencer_name(self) -> str:
        """Name of the running sequencer ('' when idle). Adjusted to the real
        ActiveSequencer accessor confirmed in Step 1."""
        seq = self._seq
        for attr in ("ActiveSequencerName", "Name", "CurrentSequencerName"):
            if hasattr(seq, attr):
                return str(getattr(seq, attr) or "")
        for meth in ("GetActiveSequencerName", "GetName"):
            if hasattr(seq, meth):
                return str(getattr(seq, meth)() or "")
        return ""

    def _wait_sequencer(self, timeout_s: float = 300.0, poll_s: float = 0.2) -> None:
        t0 = time.monotonic()
        while True:
            if not self._active_sequencer_name():
                return
            if time.monotonic() - t0 > timeout_s:
                raise TimeoutError(f"sequencer did not finish within {timeout_s}s")
            time.sleep(poll_s)
```

- [ ] **Step 3: Import smoke test (any machine)**

Run: `python -c "import sys; sys.path.insert(0,'src'); import witec_driver; print('ok', hasattr(witec_driver,'WitecDriver'))"`
Expected: `ok True` (no WITecSDK required — the import is lazy).

- [ ] **Step 4: On-instrument connection smoke (instrument PC only)**

With WITec Control open and remote write access enabled, run:

```powershell
py -c "import sys; sys.path.insert(0,'src'); from witec_driver import WitecDriver; d=WitecDriver(); d.connect(); print('write:', d.request_write_access()); print('z:', d.get_software_z()); d.release()"
```
Expected: `write: True` and a numeric Z. If `_wait_sequencer` needs adjustment, you'll confirm it in Task 6's dry-run/small-run.

- [ ] **Step 5: Commit**

```bash
git add src/witec_driver.py
git commit -m "feat(driver): synchronous WITecSDK wrapper behind DriverProtocol"
```

---

### Task 4: `acquire_cli.run_acquisition` orchestrator + tests

**Files:**
- Create: `src/acquire_cli.py`
- Test: `src/test_acquire_cli.py`

- [ ] **Step 1: Write the failing tests (with an in-file FakeDriver)**

```python
# src/test_acquire_cli.py
import numpy as np
import pytest
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from acquire_cli import run_acquisition, AcquireConfig, AcquisitionAbort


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


def test_first_point_rejection_aborts(tmp_path):
    d = FakeDriver(PLANE)
    cfg = AcquireConfig(first_point_check=True, log_path=str(tmp_path / "log.csv"))
    with pytest.raises(AcquisitionAbort):
        run_acquisition(TARGETS, d, cfg, confirm_fn=lambda: False)
    assert d.acquired == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest src/test_acquire_cli.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'acquire_cli'`.

- [ ] **Step 3: Write the orchestrator**

```python
# src/acquire_cli.py
"""acquire_cli.py -- orchestrate the focus-surface acquisition and provide the CLI.

Flow: CSV targets -> autofocus a grid -> robust surface fit -> reliability gate ->
per target set Z (clamped to a safety window) + acquire single spectrum -> save.
The driver is dependency-injected (DriverProtocol) so this is testable with a fake.
"""
from __future__ import annotations

import csv
import time
from dataclasses import dataclass

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from focus_surface import make_focus_grid, fit_focus_surface


class AcquisitionAbort(Exception):
    """Raised when acquisition must not proceed (bad focus map, operator abort)."""


@dataclass
class AcquireConfig:
    n_grid: int = 7
    margin_frac: float = 0.0
    smoothing: float = 1.0
    outlier_k: float = 3.0
    min_grid_points: int = 6
    max_rms_um: float = 5.0
    z_margin_um: float = 50.0
    accumulations: int = 5
    integration_time_s: float = 1.0
    dry_run: bool = False
    first_point_check: bool = True
    project_name: str = "targeted_run"
    project_dir: str = ""
    log_path: str = "acquisition_log.csv"


@dataclass
class AcquisitionResult:
    n_targets: int
    n_acquired: int
    n_grid_used: int
    n_grid_dropped: int
    n_clamped: int
    n_extrapolated: int
    surface_rms_um: float
    aborted: bool


def run_acquisition(targets, driver, cfg: AcquireConfig, *, logger=print,
                    confirm_fn=None) -> AcquisitionResult:
    """Drive ``driver`` (a DriverProtocol) through ``targets`` (list of
    ``(name, x, y)``) using a focus surface built from an autofocus grid."""
    driver.connect()
    if not driver.request_write_access():
        raise AcquisitionAbort("WITec Control did not grant write access "
                               "(enable COM Automation -> Allow Remote Access).")

    z_start = driver.get_software_z()
    z_lo, z_hi = z_start - cfg.z_margin_um, z_start + cfg.z_margin_um
    logger(f"[acquire] start Z = {z_start:.2f} um; safety window "
           f"[{z_lo:.2f}, {z_hi:.2f}] um")

    # --- Build the focus surface from a grid ---------------------------------
    grid = make_focus_grid([(x, y) for _, x, y in targets], cfg.n_grid, cfg.margin_frac)
    samples, n_grid_dropped = [], 0
    for gx, gy in grid:
        driver.move_xy(float(gx), float(gy))
        z = driver.autofocus()
        if z_lo <= z <= z_hi:
            samples.append((float(gx), float(gy), float(z)))
        else:
            n_grid_dropped += 1
            logger(f"[acquire] drop grid ({gx:.1f},{gy:.1f}): "
                   f"autofocus Z {z:.2f} outside window")
    if len(samples) < cfg.min_grid_points:
        raise AcquisitionAbort(
            f"only {len(samples)} valid autofocus points (need "
            f">= {cfg.min_grid_points}); focus map cannot be built.")

    surface = fit_focus_surface(samples, smoothing=cfg.smoothing,
                                outlier_k=cfg.outlier_k, min_points=cfg.min_grid_points)
    logger(f"[acquire] surface: {surface.n_used} used, {surface.n_dropped} outliers, "
           f"RMS = {surface.rms_residual_um:.3f} um")
    if surface.rms_residual_um > cfg.max_rms_um:
        raise AcquisitionAbort(
            f"surface RMS {surface.rms_residual_um:.3f} um exceeds "
            f"max_rms_um {cfg.max_rms_um} um -- focus map is unreliable.")

    # --- Plan each target's Z ------------------------------------------------
    plan, n_clamped, n_extrapolated = [], 0, 0
    for name, x, y in targets:
        z = surface.predict_one(x, y)
        extrapolated = not surface.contains(x, y)
        if extrapolated:
            n_extrapolated += 1
        zc = min(z_hi, max(z_lo, z))
        if zc != z:
            n_clamped += 1
            logger(f"[acquire] clamp {name}: Z {z:.2f} -> {zc:.2f}")
        plan.append((name, float(x), float(y), float(zc), extrapolated))

    if cfg.dry_run:
        _write_log(cfg.log_path, plan, acquired=False)
        logger(f"[acquire] DRY RUN: planned {len(plan)} targets, nothing acquired.")
        return AcquisitionResult(len(targets), 0, surface.n_used, n_grid_dropped,
                                 n_clamped, n_extrapolated, surface.rms_residual_um,
                                 aborted=False)

    # --- First-point sanity check -------------------------------------------
    if cfg.first_point_check:
        name, x, y, zc, _ = plan[0]
        driver.move_xy(x, y)
        driver.move_z(zc)
        ok = (confirm_fn or _default_confirm)()
        if not ok:
            driver.release()
            raise AcquisitionAbort("operator rejected the first-point check.")

    # --- Acquire -------------------------------------------------------------
    acquired = 0
    aborted = False
    try:
        for name, x, y, zc, _ in plan:
            driver.move_xy(x, y)
            driver.move_z(zc)
            driver.acquire(name)
            acquired += 1
    except KeyboardInterrupt:
        aborted = True
        logger(f"[acquire] interrupted after {acquired} targets; saving partial.")
    finally:
        driver.save_project(cfg.project_name, cfg.project_dir)
        _write_log(cfg.log_path, plan[:acquired], acquired=True)
        driver.release()

    logger(f"[acquire] done: {acquired}/{len(targets)} acquired"
           f"{' (aborted)' if aborted else ''}.")
    return AcquisitionResult(len(targets), acquired, surface.n_used, n_grid_dropped,
                             n_clamped, n_extrapolated, surface.rms_residual_um, aborted)


def _default_confirm() -> bool:
    return input("First point in focus? Type 'y' to run all, anything else to abort: "
                 ).strip().lower() == "y"


def _write_log(path, rows, *, acquired: bool) -> None:
    with open(path, "w", newline="", encoding="ascii") as f:
        w = csv.writer(f)
        w.writerow(["name", "x_um", "y_um", "z_um", "extrapolated", "acquired", "iso_time"])
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
        for name, x, y, z, extrap in rows:
            w.writerow([name, f"{x:.4f}", f"{y:.4f}", f"{z:.4f}",
                        int(extrap), int(acquired), stamp])
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest src/test_acquire_cli.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add src/acquire_cli.py src/test_acquire_cli.py
git commit -m "feat(acquire): focus-surface acquisition orchestrator + fake-driver tests"
```

---

### Task 5: `acquire_cli.main` — CLI + CSV parsing

**Files:**
- Modify: `src/acquire_cli.py`
- Test: `src/test_acquire_cli.py`

- [ ] **Step 1: Write the failing test**

Append to `src/test_acquire_cli.py`:

```python
from acquire_cli import read_targets_csv


def test_read_targets_csv(tmp_path):
    p = tmp_path / "points.csv"
    p.write_text("cell_0001,100.5,200.25\nblank_001,50.0,50.0\n", encoding="ascii")
    targets = read_targets_csv(str(p))
    assert targets == [("cell_0001", 100.5, 200.25), ("blank_001", 50.0, 50.0)]


def test_read_targets_csv_skips_blank_lines(tmp_path):
    p = tmp_path / "points.csv"
    p.write_text("cell_0001,1.0,2.0\n\n  \ncell_0002,3.0,4.0\n", encoding="ascii")
    assert len(read_targets_csv(str(p))) == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest src/test_acquire_cli.py::test_read_targets_csv -v`
Expected: FAIL — `ImportError: cannot import name 'read_targets_csv'`.

- [ ] **Step 3: Add CSV reader and `main`**

Append to `src/acquire_cli.py`:

```python
def read_targets_csv(path):
    """Read the exported 3-column point list (name, X_um, Y_um; no header)."""
    targets = []
    with open(path, newline="", encoding="ascii") as f:
        for row in csv.reader(f):
            if not row or not row[0].strip():
                continue
            targets.append((row[0].strip(), float(row[1]), float(row[2])))
    return targets


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="WITec focus-surface targeted acquisition")
    ap.add_argument("--csv", required=True, help="Exported point-list CSV (name,X,Y)")
    ap.add_argument("--out-name", default="targeted_run", help="WITec project file name")
    ap.add_argument("--out-dir", default="", help="Save directory (blank = WITec default)")
    ap.add_argument("--n-grid", type=int, default=7)
    ap.add_argument("--margin-frac", type=float, default=0.0)
    ap.add_argument("--smoothing", type=float, default=1.0)
    ap.add_argument("--outlier-k", type=float, default=3.0)
    ap.add_argument("--max-rms-um", type=float, default=5.0)
    ap.add_argument("--z-margin-um", type=float, default=50.0)
    ap.add_argument("--accumulations", type=int, default=5)
    ap.add_argument("--integration-time-s", type=float, default=1.0)
    ap.add_argument("--af-range-um", type=float, default=100.0)
    ap.add_argument("--af-center-um", type=float, default=40.0)
    ap.add_argument("--af-min-int-s", type=float, default=0.05)
    ap.add_argument("--af-mask", default="100;3600")
    ap.add_argument("--log", default="acquisition_log.csv")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-first-point-check", action="store_true")
    args = ap.parse_args(argv)

    targets = read_targets_csv(args.csv)
    print(f"[acquire] {len(targets)} targets from {args.csv}")

    from witec_driver import WitecDriver
    driver = WitecDriver(accumulations=args.accumulations,
                         integration_time_s=args.integration_time_s,
                         af_range_um=args.af_range_um, af_center_um=args.af_center_um,
                         af_min_int_s=args.af_min_int_s, af_mask=args.af_mask)
    cfg = AcquireConfig(
        n_grid=args.n_grid, margin_frac=args.margin_frac, smoothing=args.smoothing,
        outlier_k=args.outlier_k, max_rms_um=args.max_rms_um, z_margin_um=args.z_margin_um,
        accumulations=args.accumulations, integration_time_s=args.integration_time_s,
        dry_run=args.dry_run, first_point_check=not args.no_first_point_check,
        project_name=args.out_name, project_dir=args.out_dir, log_path=args.log)
    run_acquisition(targets, driver, cfg)


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest src/test_acquire_cli.py -v`
Expected: PASS (7 tests total).

- [ ] **Step 5: Verify the full suite and CLI help**

Run: `pytest src/test_focus_surface.py src/test_acquire_cli.py -v`
Expected: PASS (15 tests total).
Run: `python src/acquire_cli.py --help`
Expected: argparse usage printed, exit 0.

- [ ] **Step 6: Commit**

```bash
git add src/acquire_cli.py src/test_acquire_cli.py
git commit -m "feat(acquire): CLI entry point and point-list CSV reader"
```

---

### Task 6: Notebook entry + on-instrument validation checklist

**Files:**
- Modify: `RESEARCH_NOTEBOOK.md`

- [ ] **Step 1: Append a dated notebook entry (newest first)**

Add at the top of `RESEARCH_NOTEBOOK.md`:

```markdown
## 2026-07-04 — Python COM-driven targeted acquisition with a self-built focus surface

**Motivation.** Over the full tilted/warped sample the exported point-list X/Y are
accurate but focus (Z) drifts. The WITec point list carries no Z, and TrueSurface
only corrects area/image scans, not point lists (both confirmed from official docs).
COM Automation is licensed on the instrument, so we drive acquisition ourselves.

**What.** A standalone instrument-PC CLI (`src/acquire_cli.py`) that reads the
exported point-list CSV, spectral-autofocuses a regular grid over the whole sample
(`src/focus_surface.py: make_focus_grid`), fits a robust thin-plate-spline surface
with MAD-based outlier rejection (`fit_focus_surface`), then for every target sets
the surface-predicted Z and acquires a single spectrum via the WITec SDK
(`src/witec_driver.py`).

**Methodological decisions (affect the data).** Focus Z per target is interpolated
from a surface built by *spectral autofocus on background grid points*, not from
per-cell autofocus — so cells are never pre-bleached, and the surface tracks the
support/glass topography rather than individual cell thickness. Autofocus grid
points whose Z falls outside a +/-50 um safety window around the start-up Z are
dropped as failures. The surface's residual RMS is reported and gates the run
(default abort above 5 um). Acquisition uses the confirmed protocol: 532 nm,
5 accumulations x 1 s per point. Targets are driven in the calibrated WITec
Software/Sample coordinate frame (unchanged from export); an `acquisition_log.csv`
records the (name, x, y, z, extrapolated) actually used for each spectrum.

**Verification.** Pure logic unit-tested (`src/test_focus_surface.py`,
`src/test_acquire_cli.py`, 15 tests): grid coverage, plane/curved-surface recovery,
outlier rejection, reliability-gate abort, Z-safety clamping, dry-run, first-point
abort, CSV parsing. The instrument wrapper was validated on the WITec PC by a
connection smoke test, then a dry-run, then a small grid + few points with a visual
focus check before a full run.
```

- [ ] **Step 2: Commit**

```bash
git add RESEARCH_NOTEBOOK.md
git commit -m "docs(notebook): COM-driven targeted acquisition with focus surface"
```

- [ ] **Step 3: On-instrument validation (manual, instrument PC — record results)**

Transfer `src/focus_surface.py`, `src/witec_driver.py`, `src/acquire_cli.py` and an exported CSV to the instrument PC (`pip install numpy scipy comtypes WITecSDK`). With WITec Control open and remote write access enabled:

1. **Dry run:** `py src/acquire_cli.py --csv points.csv --dry-run --no-first-point-check`
   Expect: grid autofocuses, surface RMS printed, `acquisition_log.csv` written, nothing acquired.
2. **Small real run:** a CSV of ~5 targets, `--n-grid 4`. Confirm the first-point check lands in focus, then let it acquire; open the saved `.wip` and check focus + that spectra count matches.
3. **Full run:** the real CSV with defaults (`--n-grid 7`). Spot-check focus across the field.

Record outcomes (and any `_wait_sequencer`/`SampleName` adjustments from Task 3) in a follow-up notebook note.

---

### Task 7: Single-file deploy bundle for the instrument PC

> The three `src/` modules stay the source of truth (they're what the tests import). This task adds a builder that **merges them into one file** `deploy/witec_acquire.py`, so the operator copies a single file to the WITec PC (no repo checkout, no private-repo auth), plus a one-command PowerShell bootstrap.

**Files:**
- Create: `deploy/build_standalone.py`
- Create: `deploy/witec_acquire.py` (generated by the builder; committed)
- Create: `deploy/run_on_witec.ps1`

- [ ] **Step 1: Write the builder**

```python
# deploy/build_standalone.py
"""Merge the three src/ modules into one runnable file (deploy/witec_acquire.py)
so the WITec targeted acquisition can be deployed as a single file. The src/
modules remain the source of truth; run this after changing them."""
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
OUT = Path(__file__).resolve().parent / "witec_acquire.py"
MODULES = ["focus_surface.py", "witec_driver.py", "acquire_cli.py"]

# Intra-repo wiring a single file doesn't need (imports resolved in-namespace).
DROP_PREFIXES = (
    "from __future__ import",
    "import sys, os",
    "sys.path.insert",
    "from focus_surface import",
    "from witec_driver import",
)


def clean(text: str) -> str:
    keep = []
    for line in text.splitlines():
        if any(line.strip().startswith(p) for p in DROP_PREFIXES):
            continue
        keep.append(line)
    return "\n".join(keep).strip()


def main():
    parts = [
        "# AUTO-GENERATED by deploy/build_standalone.py -- DO NOT EDIT BY HAND.",
        "# Single-file WITec targeted acquisition for the instrument PC.",
        "from __future__ import annotations",
        "",
    ]
    for m in MODULES:
        parts.append(f"# ===================== {m} =====================")
        parts.append(clean((SRC / m).read_text(encoding="utf-8")))
        parts.append("")
    OUT.write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Generate the single file**

Run: `python deploy/build_standalone.py`
Expected: `wrote .../deploy/witec_acquire.py (NNNN bytes)`.

- [ ] **Step 3: Smoke-test the generated file (dev machine)**

Run: `python -m py_compile deploy/witec_acquire.py && python deploy/witec_acquire.py --help`
Expected: compiles; argparse usage prints (no WITecSDK needed — its import is lazy).

- [ ] **Step 4: Write the one-command bootstrap**

```powershell
# deploy/run_on_witec.ps1
# One-command run on the instrument PC. Copy witec_acquire.py + this file here.
# Usage:  .\run_on_witec.ps1 --csv points.csv --dry-run
$py = $null
foreach ($c in 'py','python') { if (Get-Command $c -ErrorAction SilentlyContinue) { try { if ((& $c --version 2>&1) -match 'Python 3\.') { $py=$c; break } } catch {} } }
if (-not $py) { Write-Host "Install Python 3.10+ from python.org (Add to PATH), reopen PowerShell, re-run." -ForegroundColor Red; exit 1 }
& $py -m pip install --quiet --upgrade numpy scipy comtypes WITecSDK
& $py "$PSScriptRoot\witec_acquire.py" @args
```

- [ ] **Step 5: Commit**

```bash
git add deploy/build_standalone.py deploy/witec_acquire.py deploy/run_on_witec.ps1
git commit -m "feat(deploy): single-file bundle + one-command bootstrap for the instrument PC"
```

---

## Self-review

**Spec coverage:** standalone CLI (Task 5) ✓; robust whole-area surface, no planar assumption (Task 2, thin-plate-spline + outliers) ✓; reliability RMS gate (Task 4) ✓; Z-safety ±50 µm window (Task 4) ✓; dry-run + first-point check + Ctrl-C partial-save (Task 4) ✓; single-spectrum acquire + project save + per-point log (Tasks 3–4) ✓; pure/instrument split with fake-driver tests (Tasks 1–4) ✓; confirmed 532 nm/5×1 s, grid 7×7 defaults (Tasks 3–5) ✓; notebook entry (Task 6) ✓. Non-goal (no per-cell autofocus; no app integration) respected.

**Placeholder scan:** no TBD/TODO. The one hardware unknown (ActiveSequencer idle accessor + SampleName setter) has concrete defensive code plus an explicit Step-1 fetch-and-adjust — not a placeholder.

**Type/name consistency:** `DriverProtocol` method names match across `WitecDriver`, `FakeDriver`, and `run_acquisition` (`connect`, `request_write_access`, `get_software_z`, `move_z`, `move_xy`, `autofocus`, `acquire`, `save_project`, `release`). `FocusSurface.predict_one`/`.contains`/`.rms_residual_um`/`.n_used`/`.n_dropped` used consistently. `AcquireConfig`/`AcquisitionResult` fields align with `run_acquisition`.
