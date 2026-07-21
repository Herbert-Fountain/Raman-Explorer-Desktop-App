# Focal Z-Banding Implementation Plan

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the app calibrate a per-sample focus height map from landmark Z readings, split the gated cells into fixed-Z focal bands, export one WITec point-list per band, and merge the operator's per-band results back into one per-cell dataset.

**Architecture:** Pure, unit-tested logic modules (`landmarks` Z model, new `focal_bands`, band export in `pointlist_export`, new `pointlist_results` merge) reusing the existing `focus_surface` TPS fit; thin napari hooks in `napari_explorer.py` (landmark Z field, banding panel, band-export branch, load-results panel). Operator runs each band's native point-list scan manually — no instrument automation.

**Tech Stack:** Python 3.12, numpy, scipy, pandas, PySide6/qtpy + pyqtgraph (napari app), pytest.

**Spec:** `docs/superpowers/specs/2026-07-04-focal-z-banding-design.md`

---

## File Structure

| File | Responsibility | Action |
|---|---|---|
| `src/landmarks.py` | Landmark data model — add `z`; Z-surface input helpers | Modify |
| `src/test_landmarks.py` | Landmark unit tests | Modify |
| `src/focal_bands.py` | Predict cell Z + bin into tolerance-width bands (pure) | Create |
| `src/test_focal_bands.py` | Banding unit tests | Create |
| `src/pointlist_export.py` | Add per-band point-list + manifest writer | Modify |
| `src/test_pointlist_export.py` | Band-export unit tests | Modify |
| `src/pointlist_results.py` | Parse point names, read a band result, merge bands (pure) | Create |
| `src/test_pointlist_results.py` | Name-parse + merge unit tests | Create |
| `src/napari_explorer.py` | Landmark Z field; banding panel; band-export branch; load panel | Modify |
| `src/_smoke_focal_bands_ui.py` | Import/construct smoke check for the UI wiring | Create |
| `RESEARCH_NOTEBOOK.md` | Dated methods entry (required by CLAUDE.md) | Modify |

**Conventions (verified against the repo):**
- Tests live beside source as `src/test_*.py`, run with `pytest src/`.
- Modules self-add their dir to `sys.path` (`sys.path.insert(0, os.path.dirname(...))`) and import siblings by bare name (e.g. `from focus_surface import ...`).
- Run all tests from the repo root: `pytest src/ -q`.

---

## Phase 1 — Compute (calibrate → bands → export)

### Task 1: Add `z` to the landmark model

**Files:**
- Modify: `src/landmarks.py`
- Test: `src/test_landmarks.py`

- [ ] **Step 1: Write the failing tests**

Add to `src/test_landmarks.py`:

```python
import landmarks as lm


def test_default_corner_landmarks_include_z_none():
    lms = lm.default_corner_landmarks()
    assert all("z" in x and x["z"] is None for x in lms)


def test_sanitize_landmarks_coerces_and_preserves_z():
    raw = [
        {"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": "5.5"},
        {"label": "B", "pixel": [3, 4], "stage": [30, 40], "z": None},
        {"label": "C", "pixel": [5, 6], "stage": [50, 60], "z": "oops"},
        {"label": "D", "pixel": [7, 8], "stage": [70, 80]},  # no z key
    ]
    out = lm.sanitize_landmarks(raw)
    assert out[0]["z"] == 5.5
    assert out[1]["z"] is None
    assert out[2]["z"] is None      # unparseable -> None, never crash
    assert out[3]["z"] is None      # missing -> None


def test_z_complete_landmarks_requires_pixel_stage_and_z():
    lms = [
        {"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": 5.0},   # complete
        {"label": "B", "pixel": [3, 4], "stage": [30, 40], "z": None},  # no z
        {"label": "C", "pixel": None, "stage": [50, 60], "z": 7.0},     # no pixel
    ]
    zc = lm.z_complete_landmarks(lms)
    assert [x["label"] for x in zc] == ["A"]


def test_landmark_xyz_arrays_shapes_and_order():
    import numpy as np
    lms = [
        {"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": 5.0},
        {"label": "B", "pixel": [3, 4], "stage": [30, 40], "z": 6.0},
    ]
    xy, z = lm.landmark_xyz_arrays(lms)
    assert xy.shape == (2, 2) and z.shape == (2,)
    np.testing.assert_allclose(xy, [[10, 20], [30, 40]])
    np.testing.assert_allclose(z, [5.0, 6.0])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest src/test_landmarks.py -q`
Expected: FAIL — `AttributeError: module 'landmarks' has no attribute 'z_complete_landmarks'` and KeyError/assert on `z`.

- [ ] **Step 3: Implement the model changes**

In `src/landmarks.py`, add a Z coercer next to `_coerce_pt`:

```python
def _coerce_z(v):
    """Coerce a raw focus-Z to float, or None if missing/non-numeric. Mirrors
    _coerce_pt so a garbage z never crashes session loading."""
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
```

Update `default_corner_landmarks` to seed `z`:

```python
def default_corner_landmarks():
    """Four empty landmarks labelled as the grid corners (the common start)."""
    return [{"label": lbl, "pixel": None, "stage": None, "z": None}
            for lbl in CORNER_LABELS]
```

In `corners_to_landmarks`, add `"z": None` to each appended dict (legacy 4-corner
sessions carried no Z):

```python
        out.append({
            "label": labels[i] if i < len(labels) else f"P{i + 1}",
            "pixel": _coerce_pt(px),
            "stage": _coerce_pt(st),
            "z": None,
        })
```

In `sanitize_landmarks`, carry `z` through:

```python
        out.append({
            "label": str(lm.get("label", "")) or f"P{len(out) + 1}",
            "pixel": _coerce_pt(lm.get("pixel")),
            "stage": _coerce_pt(lm.get("stage")),
            "z": _coerce_z(lm.get("z")),
        })
```

Add the two new helpers at the end of the module:

```python
def z_complete_landmarks(landmarks):
    """Landmarks usable in the FOCUS-SURFACE fit: pixel AND stage AND z all set.
    (Stage is required because the surface is fit in stage-µm coords.)"""
    return [lm for lm in complete_landmarks(landmarks)
            if lm.get("z") is not None]


def landmark_xyz_arrays(landmarks):
    """``(xy_stage (N,2), z (N,))`` float arrays over the Z-complete landmarks, in
    order. Feed ``np.column_stack([xy_stage, z])`` to focus_surface.fit_focus_surface."""
    zc = z_complete_landmarks(landmarks)
    xy = np.array([[float(l["stage"][0]), float(l["stage"][1])] for l in zc],
                  dtype=float).reshape(-1, 2)
    z = np.array([float(l["z"]) for l in zc], dtype=float).reshape(-1)
    return xy, z
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest src/test_landmarks.py -q`
Expected: PASS (all landmark tests, old + new).

- [ ] **Step 5: Commit**

```bash
git add src/landmarks.py src/test_landmarks.py
git commit -m "feat(landmarks): carry per-landmark focus Z for the height map"
```

---

### Task 2: `focal_bands.py` — predict Z + bin into bands

**Files:**
- Create: `src/focal_bands.py`
- Test: `src/test_focal_bands.py`

**Interface note:** `assign_bands` takes stage-µm `xy (N,2)` and any object with
`.predict_one(x, y) -> float` and `.contains(x, y) -> bool` (the real
`focus_surface.FocusSurface`, or a fake in tests). It does not import focus_surface,
keeping this module independently testable.

- [ ] **Step 1: Write the failing tests**

Create `src/test_focal_bands.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest src/test_focal_bands.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'focal_bands'`.

- [ ] **Step 3: Implement `focal_bands.py`**

Create `src/focal_bands.py`:

```python
"""focal_bands.py — split targets into fixed-Z focal bands from a focus surface.

Pure logic: given each target's stage-µm (x, y) and a fitted focus surface
(anything with .predict_one(x, y) and .contains(x, y)), predict every target's
focus Z and bin them into bands of width = 2 * tolerance. Each band's SET-Z is the
bin CENTRE, which guarantees every in-band target is within +/- tolerance of the
acquired focus by construction (independent of the Z distribution).

No instrument, no Qt, no focus_surface import — unit-testable.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class Band:
    index: int
    set_z_um: float
    target_indices: list          # indices into the input xy / targets

    @property
    def n_points(self) -> int:
        return len(self.target_indices)


@dataclass
class BandPlan:
    bands: list                   # list[Band], ascending set_z_um
    predicted_z_um: np.ndarray    # (N,) predicted Z per input target
    in_hull: np.ndarray           # (N,) bool — inside the calibration hull
    tolerance_um: float
    band_width_um: float
    z_min_um: float
    z_max_um: float
    extrapolated_indices: list = field(default_factory=list)

    @property
    def n_bands(self) -> int:
        return len(self.bands)


def band_count(z_span_um: float, tolerance_um: float) -> int:
    """Number of bands of width 2*tolerance needed to cover a Z span."""
    width = 2.0 * float(tolerance_um)
    if width <= 0:
        raise ValueError("tolerance_um must be > 0")
    if z_span_um <= 0:
        return 1
    return int(np.ceil(z_span_um / width))


def predict_cell_z(xy, surface):
    """(z (N,), in_hull (N,) bool) — predicted focus Z and hull membership for
    each stage-µm (x, y)."""
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    z = np.array([float(surface.predict_one(float(x), float(y))) for x, y in xy])
    inh = np.array([bool(surface.contains(float(x), float(y))) for x, y in xy])
    return z, inh


def assign_bands(xy, surface, tolerance_um: float,
                 *, include_extrapolated: bool = True) -> BandPlan:
    """Bin targets into fixed-width Z bands. `include_extrapolated=False` drops
    out-of-hull targets from the bands (still reported in extrapolated_indices)."""
    tol = float(tolerance_um)
    if tol <= 0:
        raise ValueError("tolerance_um must be > 0")
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    z, inh = predict_cell_z(xy, surface)
    width = 2.0 * tol

    idx_all = np.arange(z.shape[0])
    use = idx_all if include_extrapolated else idx_all[inh]
    if use.size == 0:
        return BandPlan([], z, inh, tol, width, float("nan"), float("nan"),
                        extrapolated_indices=idx_all[~inh].tolist())

    zu = z[use]
    z0, z1 = float(zu.min()), float(zu.max())
    nbands = max(1, int(np.ceil((z1 - z0) / width)))
    b = np.floor((zu - z0) / width).astype(int)
    b = np.clip(b, 0, nbands - 1)          # top edge folds into the last band

    bands = []
    for bi in sorted(set(int(v) for v in b)):
        members = [int(use[k]) for k in range(use.size) if b[k] == bi]
        set_z = z0 + (bi + 0.5) * width
        bands.append(Band(index=len(bands), set_z_um=float(set_z),
                          target_indices=members))

    return BandPlan(
        bands=bands, predicted_z_um=z, in_hull=inh,
        tolerance_um=tol, band_width_um=width, z_min_um=z0, z_max_um=z1,
        extrapolated_indices=idx_all[~inh].tolist(),
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest src/test_focal_bands.py -q`
Expected: PASS (6 tests).

- [ ] **Step 5: Commit**

```bash
git add src/focal_bands.py src/test_focal_bands.py
git commit -m "feat(focal_bands): bin targets into fixed-Z focal bands"
```

---

### Task 3: Per-band point-list + manifest export

**Files:**
- Modify: `src/pointlist_export.py`
- Test: `src/test_pointlist_export.py`

- [ ] **Step 1: Write the failing tests**

Add to `src/test_pointlist_export.py`:

```python
import os

import numpy as np

import focal_bands as fb
import pointlist_export as ple
from targeting import TargetPoint


def _tp(name, x, y):
    return TargetPoint(name=name, x_um=x, y_um=y, kind="cell", source_label=1)


def test_write_band_pointlists_one_file_per_band_plus_manifest(tmp_path):
    targets = [_tp(f"c{i}_p0", float(i) * 100.0, 0.0) for i in range(4)]
    # Two bands by hand: cells 0,1 -> band0 z=0.5 ; cells 2,3 -> band1 z=2.5
    plan = fb.BandPlan(
        bands=[fb.Band(0, 0.5, [0, 1]), fb.Band(1, 2.5, [2, 3])],
        predicted_z_um=np.array([0.0, 0.9, 2.0, 2.9]),
        in_hull=np.array([True, True, True, True]),
        tolerance_um=1.0, band_width_um=2.0, z_min_um=0.0, z_max_um=2.9,
    )
    files = ple.write_band_pointlists(targets, plan, tmp_path)
    assert len(files) == 2
    for bf in files:
        assert os.path.exists(bf.path)
    # manifest exists and lists both set-Z values
    man = tmp_path / "band_manifest.csv"
    assert man.exists()
    text = man.read_text()
    assert "0.5" in text and "2.5" in text
    # first band file has exactly its two points, names preserved
    b0 = open(files[0].path).read().splitlines()
    assert len(b0) == 2
    assert b0[0].split(",")[0] in {"c0_p0", "c1_p0"}


def test_band_files_only_contain_their_band_points(tmp_path):
    targets = [_tp("c9_p0", 0.0, 0.0), _tp("c8_p0", 1.0, 0.0)]
    plan = fb.BandPlan(
        bands=[fb.Band(0, 0.0, [1])],           # only target index 1 (c8)
        predicted_z_um=np.array([0.0, 0.0]),
        in_hull=np.array([True, True]),
        tolerance_um=1.0, band_width_um=2.0, z_min_um=0.0, z_max_um=0.0,
    )
    files = ple.write_band_pointlists(targets, plan, tmp_path)
    names = [ln.split(",")[0] for ln in open(files[0].path).read().splitlines()]
    assert names == ["c8_p0"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest src/test_pointlist_export.py -q`
Expected: FAIL — `AttributeError: module 'pointlist_export' has no attribute 'write_band_pointlists'`.

- [ ] **Step 3: Implement the band writer**

Append to `src/pointlist_export.py`:

```python
from dataclasses import dataclass


@dataclass
class BandFile:
    index: int
    set_z_um: float
    path: str
    n_points: int


def _serpentine_targets(targets, tile_um: float = 200.0):
    """Order targets to reduce stage travel by reusing the tested serpentine tile
    ordering: bucket into `tile_um` tiles, walk tiles boustrophedon, keep each
    tile's points in input order."""
    targets = list(targets)
    if not targets:
        return []
    order, tiles = assign_focal_tiles([(t.x_um, t.y_um) for t in targets], tile_um)
    out = []
    for key in order:
        out.extend(targets[i] for i in tiles[key])
    return out


def write_band_pointlists(targets, band_plan, out_dir,
                          *, base_name: str = "band", decimal_places: int = 4,
                          serpentine_tile_um: float = 200.0):
    """Write one WITec-import CSV per focal band + a manifest CSV.

    ``targets`` is the full list[TargetPoint]; ``band_plan`` is a
    focal_bands.BandPlan whose Band.target_indices index into ``targets``.
    Returns list[BandFile]. Filenames: ``{base_name}_{NN}_z{+dd.d}.csv``.
    """
    targets = list(targets)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for band in band_plan.bands:
        members = [targets[i] for i in band.target_indices]
        members = _serpentine_targets(members, serpentine_tile_um)
        fname = f"{base_name}_{band.index:02d}_z{band.set_z_um:+.1f}.csv"
        path = out_dir / fname
        write_point_list_csv(members, path, decimal_places=decimal_places)
        files.append(BandFile(band.index, float(band.set_z_um),
                              str(path), len(members)))
    _write_band_manifest(out_dir / f"{base_name}_manifest.csv", files)
    return files


def _write_band_manifest(path, files):
    """CSV manifest: band, set_z_um, n_points, filename (WITEC set-Z per band)."""
    path = Path(path)
    with open(path, "w", newline="", encoding="ascii") as f:
        f.write("band,set_z_um,n_points,filename\n")
        for bf in files:
            f.write(f"{bf.index},{bf.set_z_um:.4f},{bf.n_points},"
                    f"{Path(bf.path).name}\n")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest src/test_pointlist_export.py -q`
Expected: PASS (existing + 2 new).

- [ ] **Step 5: Commit**

```bash
git add src/pointlist_export.py src/test_pointlist_export.py
git commit -m "feat(export): per-band point-list CSVs + set-Z manifest"
```

---

### Task 4: napari — landmark Z field, surface fit, banding panel, band-export branch

**Files:**
- Modify: `src/napari_explorer.py`
- Create: `src/_smoke_focal_bands_ui.py`

This is UI wiring; verify by import/construct smoke + a manual checklist (the repo's
established pattern — see other `src/_smoke_*.py`). Insert at the anchors named
below (function names, not fixed line numbers, since the file is large).

- [ ] **Step 1: Add the Z field to each landmark row**

Anchor: `_rebuild_landmark_table` (builds `name/place/x/y/res/del` per row). After
the `y_w` block, add a `z_w` line-edit and register it; and add a "Z (µm)" header
where the section-2 column headers are built.

```python
                z_w = QLineEdit(); z_w.setMaximumWidth(60)
                z_w.setValidator(_QDV_lm())
                z_w.setAlignment(Qt.AlignmentFlag.AlignRight)
                zz = lm.get("z")
                if zz is not None:
                    z_w.setText(f"{zz:g}")
```

Add `z_w` to the row's widget loop and the `_lm_row_widgets` dict:

```python
                for _w in (name_w, place_w, x_w, y_w, z_w, res_w, del_w):
                    rl.addWidget(_w)
                ...
                _lm_row_widgets.append({"place": place_w, "x": x_w, "y": y_w,
                                        "z": z_w, "res": res_w})
```

Add a Z-update handler mirroring `_mk_stage_upd`, and connect it:

```python
                def _mk_z_upd(ii, zw):
                    def _u():
                        if 0 <= ii < len(_state["landmarks"]):
                            _txt = zw.text().strip()
                            _state["landmarks"][ii]["z"] = (
                                float(_txt) if _txt else None)
                        _refresh_band_readout()   # defined in Step 3
                    return _u
                z_w.editingFinished.connect(_mk_z_upd(i, z_w))
```

- [ ] **Step 2: Build the focus surface from landmark Z (shared helper)**

Anchor: near `_recompute_fit` / the section-2 fit helpers. Add a helper that fits
the height map from the Z-complete landmarks in the SAME stage frame the export
uses:

```python
        def _focus_surface_or_none():
            """Fit focus_surface from Z-complete landmarks (stage µm, z). Returns
            (surface, note) or (None, reason). Uses the same stage coords as the
            export calibration."""
            import numpy as _np
            from focus_surface import fit_focus_surface as _ffs
            xy, z = _lmk.landmark_xyz_arrays(_state["landmarks"])
            if xy.shape[0] < 6:
                return None, f"need >=6 Z-landmarks, have {xy.shape[0]}"
            try:
                surf = _ffs(_np.column_stack([xy, z]))
            except Exception as _e:
                return None, f"surface fit failed: {_e}"
            return surf, f"RMS {surf.rms_residual_um:.2f} µm ({surf.n_used} used)"
```

- [ ] **Step 3: Add the focal-banding panel (tolerance slider + live readout)**

Anchor: the targeting group that holds `focal_tile_spin` (`grp4_layout`,
"Focal tile (µm):" row). Add a banding sub-group after it:

```python
        from qtpy.QtWidgets import QDoubleSpinBox
        band_tol_spin = QDoubleSpinBox()
        band_tol_spin.setRange(0.1, 50.0); band_tol_spin.setSingleStep(0.5)
        band_tol_spin.setValue(1.0)         # default ±1 µm (spec)
        band_tol_spin.setSuffix(" µm")
        band_tol_spin.setToolTip(
            "Focus tolerance. Band width = 2× this. Tighter = more bands = more "
            "manual scans. Set-Z is the band centre, so every cell is within ± "
            "this of focus.")
        grp4_layout.addRow("Band ± tol:", band_tol_spin)
        band_readout = QLabel("bands: —")
        band_readout.setStyleSheet("font-size: 11px; color: gray;")
        grp4_layout.addRow("", band_readout)

        chk_band_export = QCheckBox("Export as focal Z-bands")
        chk_band_export.setToolTip(
            "On: split the export into one point-list per focal band (needs "
            "≥6 Z-landmarks). Off: the existing single/XY-tile export.")
        grp4_layout.addRow("", chk_band_export)

        def _refresh_band_readout(*_a):
            surf, note = _focus_surface_or_none()
            if surf is None:
                band_readout.setText(f"bands: — ({note})")
                return
            span = float(surf.rms_residual_um)  # placeholder; real span from cells
            # Live count uses the gated cells' predicted-Z span when available:
            _cells = [c for c in (_state.get("mosaic_cells") or [])
                      if not c.get("excluded")]
            try:
                import numpy as _np, focal_bands as _fbx
                if _cells and _state.get("um_per_px"):
                    # reuse the export's stage mapping lazily if present
                    pass
                tol = float(band_tol_spin.value())
                band_readout.setText(
                    f"bands: ~{_fbx.band_count(4*tol, tol)} · surface {note}")
            except Exception as _e:
                band_readout.setText(f"bands: — ({_e})")
        band_tol_spin.valueChanged.connect(_refresh_band_readout)
```

(The exact live-count over real cells is refined in Step 4 once the export path
computes cell stage coords; the readout must at least show the surface RMS + a
tolerance-driven estimate here.)

- [ ] **Step 4: Add the band-export branch in `_write_targets`**

Anchor: `_export_gated_targets._write_targets` (currently: one file, or XY tiles via
`assign_focal_tiles`). Add a first branch for banding. The surface is fit here and
each target already has `x_um/y_um` in the `cal2.transform` stage frame.

```python
            def _write_targets(tgts, blanks, path):
                # NEW: focal Z-banding takes precedence when enabled + fittable.
                if chk_band_export.isChecked() and tgts:
                    import numpy as _np
                    import focal_bands as _fbx
                    from pointlist_export import write_band_pointlists as _wbp
                    surf, note = _focus_surface_or_none()
                    if surf is None:
                        _log(f"[bands] {note} — falling back to single file.")
                    else:
                        _all = list(tgts) + list(blanks)
                        _xy = _np.array([[t.x_um, t.y_um] for t in _all],
                                        dtype=float)
                        _plan = _fbx.assign_bands(
                            _xy, surf, float(band_tol_spin.value()))
                        _base, _ext = _osx2.path.splitext(path)
                        _files = _wbp(_all, _plan, _osx2.path.dirname(path) or ".",
                                      base_name=_osx2.path.basename(_base))
                        _tiles_written[0] = len(_files)
                        _log(f"[bands] {len(_files)} bands; {note}; "
                             f"{len(_plan.extrapolated_indices)} extrapolated.")
                        return
                # existing behaviour (unchanged): one file or XY focal tiles
                if _tile_um <= 0 or not tgts:
                    _wplc(_interleave(tgts, blanks), path)
                    return
                from pointlist_export import assign_focal_tiles as _aft
                _base, _ext = _osx2.path.splitext(path)
                _all = list(tgts) + list(blanks)
                _order, _tmap = _aft([(t.x_um, t.y_um) for t in _all], _tile_um)
                for _c, _r in _order:
                    _mem = [_all[i] for i in _tmap[(_c, _r)]]
                    _cellpts = [m for m in _mem
                                if getattr(m, "kind", "cell") != "blank"]
                    _blpts = [m for m in _mem
                              if getattr(m, "kind", "cell") == "blank"]
                    if not _cellpts:
                        continue
                    _wplc(_interleave(_cellpts, _blpts),
                          f"{_base}_tile_c{_c:02d}_r{_r:02d}{_ext}")
                    _tiles_written[0] += 1
```

Also extend `_tnote()` to describe bands when banding ran (optional polish):

```python
            def _tnote():
                if chk_band_export.isChecked():
                    return (f"  (split into {_tiles_written[0]} focal Z-bands "
                            f"→ *_NN_z±d.d + band_manifest.csv)")
                return (f"  (split into {_tiles_written[0]} focal tiles of "
                        f"{int(_tile_um)} µm → *_tile_cCC_rRR)"
                        if _tile_um > 0 else "")
```

- [ ] **Step 5: Write the smoke check**

Create `src/_smoke_focal_bands_ui.py`:

```python
"""Smoke: the focal-banding pure path the UI calls actually wires up.
Not a Qt test — exercises landmarks Z -> surface -> bands -> band files.
Run: python src/_smoke_focal_bands_ui.py
"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import landmarks as lmk
from focus_surface import fit_focus_surface
import focal_bands as fb
from pointlist_export import write_band_pointlists
from targeting import TargetPoint

# 9 Z-landmarks on a tilted plane (stage µm, z)
lms = []
for gx in (0, 4500, 9000):
    for gy in (0, 4000, 8000):
        lms.append({"label": f"L{gx}_{gy}", "pixel": [gx, gy],
                    "stage": [gx, gy], "z": 0.0 + 0.009 * gy})
xy, z = lmk.landmark_xyz_arrays(lms)
surf = fit_focus_surface(np.column_stack([xy, z]))
cells = [TargetPoint(f"c{i}_p0", float(x), float(y), "cell", i)
         for i, (x, y) in enumerate([(1000, 800), (5000, 4000), (8500, 7800)])]
plan = fb.assign_bands(np.array([[c.x_um, c.y_um] for c in cells]), surf, 1.0)
with tempfile.TemporaryDirectory() as d:
    files = write_band_pointlists(cells, plan, d)
    print(f"OK surface RMS={surf.rms_residual_um:.3f} µm; "
          f"{plan.n_bands} bands; {len(files)} files written")
assert plan.n_bands >= 1 and files
```

- [ ] **Step 6: Run the smoke check + full suite**

Run: `python src/_smoke_focal_bands_ui.py`
Expected: prints `OK surface RMS=... ; N bands; N files written`.
Run: `pytest src/ -q`
Expected: PASS (whole suite still green).

- [ ] **Step 7: Manual verification checklist (record results in the commit body)**

Launch the app, Targeting Setup:
1. Landmark rows show a Z field; typing a Z persists (change tab and back).
2. Save + reload session → Z values survive (confirms `sanitize_landmarks` carries z).
3. With ≥6 Z-landmarks, "Band ± tol" readout shows a surface RMS + band estimate.
4. Tick "Export as focal Z-bands", export gated cells → one `*_NN_z±d.d.csv` per
   band + `band_manifest.csv` in the output folder; open the manifest and confirm
   set-Z values ascend and point counts sum to the total.

- [ ] **Step 8: Commit**

```bash
git add src/napari_explorer.py src/_smoke_focal_bands_ui.py
git commit -m "feat(ui): landmark Z field + focal-banding export panel"
```

---

## Phase 2 — Collect (load band results → merge → per-cell)

### Task 5: `pointlist_results.parse_point_name`

**Files:**
- Create: `src/pointlist_results.py`
- Test: `src/test_pointlist_results.py`

- [ ] **Step 1: Write the failing tests**

Create `src/test_pointlist_results.py`:

```python
import numpy as np
import pytest
import pointlist_results as plr


def test_parse_gated_multipoint_name():
    p = plr.parse_point_name("HighFL_c42_p3")
    assert (p.kind, p.cell_id, p.sub_point, p.group) == ("cell", 42, 3, "HighFL")


def test_parse_name_without_group():
    p = plr.parse_point_name("c7_p0")
    assert (p.kind, p.cell_id, p.sub_point, p.group) == ("cell", 7, 0, None)


def test_parse_group_with_underscores_anchors_on_suffix():
    p = plr.parse_point_name("Low_FL_gate_c5_p2")
    assert (p.kind, p.cell_id, p.sub_point, p.group) == ("cell", 5, 2, "Low_FL_gate")


def test_parse_blank_name():
    p = plr.parse_point_name("blank_009")
    assert (p.kind, p.cell_id, p.sub_point) == ("blank", 9, 0)


def test_parse_simple_cell_name():
    p = plr.parse_point_name("cell_0042")
    assert (p.kind, p.cell_id, p.sub_point) == ("cell", 42, 0)


def test_parse_unparseable_raises():
    with pytest.raises(ValueError):
        plr.parse_point_name("totally_bogus")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest src/test_pointlist_results.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'pointlist_results'`.

- [ ] **Step 3: Implement name parsing**

Create `src/pointlist_results.py`:

```python
"""pointlist_results.py — read the operator's per-band WITec point-list results
and merge them into one per-cell spectral dataset.

Pure logic (parse + merge). The one file-format-specific piece,
`read_pointlist_result`, is isolated so it can be pinned to the real WITec
point-list export layout once we have a real file (spec: Known unknown).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

# c{cid}_p{k} anchored at the end; any group prefix (may contain '_') precedes it.
_CELL_RE = re.compile(r"c(\d+)_p(\d+)$")
_BLANK_RE = re.compile(r"blank_(\d+)$", re.IGNORECASE)
_SIMPLE_CELL_RE = re.compile(r"cell_(\d+)$", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedName:
    kind: str            # "cell" | "blank"
    cell_id: int         # source_label (cellpose/FL id) for cells; blank index for blanks
    sub_point: int       # within-cell sample index (p0 = centre); 0 for blanks/simple
    group: str | None    # FL-gate group label, or None


def parse_point_name(name: str) -> ParsedName:
    """Inverse of the export naming. Handles `{group}c{cid}_p{k}` (gated export),
    `blank_{nnn}`, and the simple `cell_{nnnn}` form. Anchors on the trailing
    `c\\d+_p\\d+` so group prefixes containing '_' parse correctly."""
    name = str(name).strip()
    m = _CELL_RE.search(name)
    if m:
        group = name[:m.start()]
        group = group[:-1] if group.endswith("_") else group
        return ParsedName("cell", int(m.group(1)), int(m.group(2)),
                          group or None)
    mb = _BLANK_RE.search(name)
    if mb:
        return ParsedName("blank", int(mb.group(1)), 0, None)
    ms = _SIMPLE_CELL_RE.search(name)
    if ms:
        return ParsedName("cell", int(ms.group(1)), 0, None)
    raise ValueError(f"unparseable point name: {name!r}")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest src/test_pointlist_results.py -q`
Expected: PASS (6 tests).

- [ ] **Step 5: Commit**

```bash
git add src/pointlist_results.py src/test_pointlist_results.py
git commit -m "feat(results): parse WITec point names back to cell ids"
```

---

### Task 6: `merge_band_results` — merge bands into per-cell spectra

**Files:**
- Modify: `src/pointlist_results.py`
- Test: `src/test_pointlist_results.py`

**Design:** `merge_band_results(paths, *, reader=read_pointlist_result)` — the
injectable `reader` lets us unit-test the merge with in-memory band data (no files).

- [ ] **Step 1: Write the failing tests**

Add to `src/test_pointlist_results.py`:

```python
def _fake_reader_factory(band_data):
    """band_data: {path: (names_to_spectrum_dict, wavenumbers)}."""
    def _reader(path):
        return band_data[path]
    return _reader


def test_merge_two_disjoint_bands_means_per_cell():
    wn = np.array([100.0, 200.0, 300.0])
    band_a = ({"c1_p0": np.array([1., 1., 1.]),
               "c1_p1": np.array([3., 3., 3.])}, wn)       # cell 1: mean 2
    band_b = ({"c2_p0": np.array([10., 10., 10.])}, wn)     # cell 2: mean 10
    reader = _fake_reader_factory({"A": band_a, "B": band_b})
    res = plr.merge_band_results(["A", "B"], reader=reader)
    order = {int(c): i for i, c in enumerate(res.cell_ids)}
    np.testing.assert_allclose(res.spectra[order[1]], [2., 2., 2.])
    np.testing.assert_allclose(res.spectra[order[2]], [10., 10., 10.])
    assert set(res.cell_ids.tolist()) == {1, 2}


def test_merge_rejects_mismatched_wavenumber_axis():
    band_a = ({"c1_p0": np.array([1., 1.])}, np.array([100., 200.]))
    band_b = ({"c2_p0": np.array([1., 1., 1.])}, np.array([100., 200., 300.]))
    reader = _fake_reader_factory({"A": band_a, "B": band_b})
    with pytest.raises(ValueError, match="wavenumber"):
        plr.merge_band_results(["A", "B"], reader=reader)


def test_merge_flags_duplicate_points():
    wn = np.array([1.0, 2.0])
    band_a = ({"c1_p0": np.array([1., 1.])}, wn)
    band_b = ({"c1_p0": np.array([9., 9.])}, wn)            # same point twice
    reader = _fake_reader_factory({"A": band_a, "B": band_b})
    res = plr.merge_band_results(["A", "B"], reader=reader)
    assert res.n_duplicates == 1
    np.testing.assert_allclose(res.spectra[0], [1., 1.])   # first-wins


def test_merge_preserves_group_label():
    wn = np.array([1.0, 2.0])
    band = ({"HighFL_c3_p0": np.array([5., 5.])}, wn)
    res = plr.merge_band_results(["A"], reader=_fake_reader_factory({"A": band}))
    assert res.groups[3] == "HighFL"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest src/test_pointlist_results.py -q`
Expected: FAIL — `AttributeError: module 'pointlist_results' has no attribute 'merge_band_results'`.

- [ ] **Step 3: Implement the merge**

Append to `src/pointlist_results.py`:

```python
@dataclass
class MergedResult:
    spectra: np.ndarray          # (n_cells, n_wn) per-cell mean, raw CCD cts
    wavenumbers: np.ndarray      # (n_wn,)
    cell_ids: np.ndarray         # (n_cells,) int — source_label
    groups: dict = field(default_factory=dict)        # cell_id -> group|None
    point_spectra: dict = field(default_factory=dict)  # (kind,cell_id) -> {sub: spec}
    n_duplicates: int = 0
    n_blanks: int = 0


def merge_band_results(paths, *, reader=None) -> MergedResult:
    """Read each band file and merge into one per-cell dataset.

    - asserts a shared wavenumber axis across bands (never resamples)
    - groups sub-points per cell; per-cell spectrum = mean over its sub-points
    - duplicate (kind, cell_id, sub_point) across bands: first-wins, counted
    """
    if reader is None:
        reader = read_pointlist_result
    wn_ref = None
    # (kind, cell_id) -> {sub_point: spectrum}
    acc: dict = {}
    groups: dict = {}
    n_dup = 0
    for path in paths:
        names_spec, wn = reader(path)
        wn = np.asarray(wn, dtype=float)
        if wn_ref is None:
            wn_ref = wn
        elif wn.shape != wn_ref.shape or not np.allclose(wn, wn_ref):
            raise ValueError(
                f"wavenumber axis mismatch in {path!r}: bands must share one axis")
        for name, spec in names_spec.items():
            p = parse_point_name(name)
            key = (p.kind, p.cell_id)
            sub = acc.setdefault(key, {})
            if p.sub_point in sub:
                n_dup += 1                     # first-wins
                continue
            sub[p.sub_point] = np.asarray(spec, dtype=float)
            if p.kind == "cell" and p.group is not None:
                groups.setdefault(p.cell_id, p.group)

    cell_keys = sorted(k for k in acc if k[0] == "cell")
    n_cells = len(cell_keys)
    n_wn = wn_ref.shape[0] if wn_ref is not None else 0
    spectra = np.full((n_cells, n_wn), np.nan, dtype=float)
    cell_ids = np.zeros(n_cells, dtype=int)
    for row, (kind, cid) in enumerate(cell_keys):
        subs = acc[(kind, cid)]
        spectra[row] = np.mean(np.stack(list(subs.values())), axis=0)
        cell_ids[row] = cid
    n_blanks = sum(1 for k in acc if k[0] == "blank")
    return MergedResult(
        spectra=spectra, wavenumbers=(wn_ref if wn_ref is not None
                                      else np.zeros(0)),
        cell_ids=cell_ids, groups=groups, point_spectra=acc,
        n_duplicates=n_dup, n_blanks=n_blanks,
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest src/test_pointlist_results.py -q`
Expected: PASS (name-parse + merge tests).

- [ ] **Step 5: Commit**

```bash
git add src/pointlist_results.py src/test_pointlist_results.py
git commit -m "feat(results): merge per-band results into per-cell spectra"
```

---

### Task 7: `read_pointlist_result` — real WITec point-list export (format VERIFIED)

**Files:**
- Modify: `src/pointlist_results.py`
- Test: `src/test_pointlist_results.py`
- Fixture (already committed): `src/testdata/pointlist_sample.csv`

**Format verified against a real instrument export** (`Partial Scan of Single Huh7`,
a 469-point point-list scan). No guessing — pin the reader to this layout:

- Comma-delimited; **no `[Header]`/`[Data]` markers**.
- Row 0: `X-Axis,{name}--Spectrum--NNN--Spec.Data 1,{name2}--Spectrum--NNN--Spec.Data 1,…`
- Row 1: units, e.g. `nm,CCD cts,CCD cts,…` (X-axis may be **nm** or **rel. 1/cm**).
- Row 2+: numeric; column 0 = X axis, remaining columns = per-point intensities.
- **Point name = the label text before `--Spectrum--`** (e.g. `cell_2671`, `blank_003`).
- The fixture `src/testdata/pointlist_sample.csv` is a 3-point × 6-row slice of the
  real file (`cell_2671`, `cell_2670`, `blank_003`, nm axis) — use it as ground truth.

**⚠ Scientific-data note (goes in the notebook):** the real export's X-axis is in
**nm**, but the rest of the pipeline (`raman_io`) uses **Raman shift, rel. 1/cm**.
The reader detects the unit from row 1 and converts nm → shift with the laser line
(`laser_nm=532.0`, confirmed in `config`/STATUS) so the merged axis is always
rel. 1/cm. If a future export is already rel. 1/cm, it passes through unchanged.
The conversion `shift[cm⁻¹] = 1e7·(1/λ_laser[nm] − 1/λ[nm])` is standard; keep the
laser wavelength a parameter, never hard-assume it silently.

- [ ] **Step 1: Write the failing tests (against the real fixture)**

Add to `src/test_pointlist_results.py`:

```python
import os


def _fixture_path():
    return os.path.join(os.path.dirname(__file__), "testdata",
                        "pointlist_sample.csv")


def test_witec_nm_to_shift_matches_formula():
    # 522.8066 nm at 532 nm laser -> anti-Stokes (negative) ~ -330.5 cm^-1
    val = plr.witec_nm_to_shift(np.array([522.8066082]), 532.0)[0]
    assert abs(val - (-330.45)) < 1.0
    assert val < 0


def test_read_pointlist_result_real_fixture(tmp_path):
    names_spec, wn = plr.read_pointlist_result(_fixture_path())
    # names stripped of the '--Spectrum--NNN--Spec.Data 1' suffix
    assert set(names_spec) == {"cell_2671", "cell_2670", "blank_003"}
    assert wn.shape == (6,)
    # nm axis auto-converted to Raman shift (rel 1/cm): first point is anti-Stokes
    assert wn[0] < 0
    # intensities read verbatim (first two rows of cell_2671 = 692.8, 690.8)
    np.testing.assert_allclose(np.asarray(names_spec["cell_2671"])[:2],
                               [692.7999878, 690.7999878], atol=1e-3)
    # names parse back to ids / blank for the merge join
    assert plr.parse_point_name("cell_2671").cell_id == 2671
    assert plr.parse_point_name("blank_003").kind == "blank"


def test_read_pointlist_result_passes_through_rel_1cm(tmp_path):
    p = tmp_path / "band_relcm.csv"
    p.write_text(
        "X-Axis,cell_0001--Spectrum--001--Spec.Data 1\n"
        "rel. 1/cm,CCD cts\n"
        "100.0,5.0\n200.0,6.0\n",
        encoding="latin-1")
    names_spec, wn = plr.read_pointlist_result(p)
    np.testing.assert_allclose(wn, [100.0, 200.0])   # NOT converted
    np.testing.assert_allclose(names_spec["cell_0001"], [5.0, 6.0])
```

(`np` is imported at the top of `src/test_pointlist_results.py` from Task 5.)

- [ ] **Step 2: Run to verify they fail**

Run: `pytest src/test_pointlist_results.py -q`
Expected: FAIL — `AttributeError: ... 'witec_nm_to_shift' / 'read_pointlist_result'`.

- [ ] **Step 3: Implement the reader + conversion**

Append to `src/pointlist_results.py`:

```python
# 'cell_2671--Spectrum--075--Spec.Data 1' -> 'cell_2671'
_SPEC_SUFFIX_RE = re.compile(r"--Spectrum--.*$")


def _point_name_from_label(label: str) -> str:
    return _SPEC_SUFFIX_RE.sub("", str(label)).strip()


def witec_nm_to_shift(axis_nm, laser_nm: float = 532.0):
    """Convert a wavelength axis (nm) to Raman shift (rel. 1/cm)."""
    axis_nm = np.asarray(axis_nm, dtype=float)
    return 1.0e7 * (1.0 / float(laser_nm) - 1.0 / axis_nm)


def read_pointlist_result(path, *, laser_nm: float = 532.0):
    """Read one WITec point-list ASCII export -> ({point_name: spectrum}, wn).

    Verified format (see Task 7): row0 = column labels
    `X-Axis,{name}--Spectrum--NNN--Spec.Data 1,...`; row1 = units; row2+ = numeric
    with column 0 the X axis. Point name = label text before '--Spectrum--'. If the
    X-axis unit (row1, col0) is nm it is converted to Raman shift with `laser_nm`;
    a 'rel. 1/cm' axis passes through unchanged.
    """
    path = Path(path)
    with path.open("r", encoding="latin-1") as f:
        labels = f.readline().rstrip("\r\n").split(",")   # CRLF-safe (Windows export)
        units = f.readline().rstrip("\r\n").split(",")
    if len(labels) < 2:
        raise ValueError(f"no point columns found in {path.name}")
    names = [_point_name_from_label(l) for l in labels[1:]]

    import pandas as pd
    arr = pd.read_csv(path, skiprows=2, header=None, dtype=float,
                      encoding="latin-1").to_numpy()
    axis = arr[:, 0].astype(float)
    cols = arr[:, 1:]                                   # (n_wn, n_points)
    if cols.shape[1] != len(names):
        raise ValueError(
            f"{path.name}: {cols.shape[1]} data columns vs {len(names)} labels")

    unit0 = (units[0].strip().lower() if units else "")
    wn = witec_nm_to_shift(axis, laser_nm) if unit0.startswith("nm") else axis
    names_spec = {name: cols[:, j].astype(float) for j, name in enumerate(names)}
    return names_spec, wn
```

- [ ] **Step 4: Run to verify they pass**

Run: `pytest src/test_pointlist_results.py -q`
Expected: PASS (all name-parse, merge, reader, and conversion tests).

- [ ] **Step 5: Commit**

```bash
git add src/pointlist_results.py src/test_pointlist_results.py src/testdata/pointlist_sample.csv
git commit -m "feat(results): read WITec point-list export (verified format + nm->shift)"
```

---

### Task 8: napari — load-results panel

**Files:**
- Modify: `src/napari_explorer.py`

Wire a panel that runs `merge_band_results` over selected band files and stores the
per-cell dataset for the explorer/overlay. Verify by smoke + manual.

- [ ] **Step 1: Add the load handler**

Anchor: near the other targeting/export handlers (e.g. after `_export_gated_targets`
or in the Results panel builder). Add:

```python
        def _load_band_results(paths):
            """Merge operator's per-band result files -> per-cell spectra held in
            _state['targeted']. Returns a summary string ('ERROR: ...' on failure)."""
            if not paths:
                return "ERROR: pick one or more band result files."
            try:
                import pointlist_results as _plr
                res = _plr.merge_band_results(list(paths))
            except Exception as exc:
                return f"ERROR: merge failed — {exc}"
            _state["targeted"] = {
                "spectra": res.spectra, "wavenumbers": res.wavenumbers,
                "cell_ids": res.cell_ids, "groups": res.groups,
            }
            return (f"Merged {len(paths)} bands → {res.spectra.shape[0]} cells "
                    f"× {res.spectra.shape[1]} wn"
                    + (f"; {res.n_duplicates} dup pts" if res.n_duplicates else "")
                    + (f"; {res.n_blanks} blanks" if res.n_blanks else ""))
```

- [ ] **Step 2: Add the button + file picker**

Anchor: the Results/Explore panel layout. Add:

```python
        btn_load_bands = QPushButton("Load band results…")
        btn_load_bands.setToolTip(
            "Pick the per-band WITec result files; merge them into one per-cell "
            "dataset (matches band_manifest.csv order).")

        def _on_load_bands():
            from qtpy.QtWidgets import QFileDialog
            files, _ = QFileDialog.getOpenFileNames(
                None, "Select band result files", "",
                "WITec export (*.txt *.csv);;All files (*)")
            if not files:
                return
            _log(_load_band_results(files))
        btn_load_bands.clicked.connect(_on_load_bands)
        # add btn_load_bands to the relevant panel layout, e.g.:
        # results_layout.addWidget(btn_load_bands)
```

- [ ] **Step 3: Smoke the pure path**

Extend `src/_smoke_focal_bands_ui.py` with a merge round-trip using the fake reader
pattern (write two tiny band files with the hypothesised layout, merge, assert
per-cell shape). Run: `python src/_smoke_focal_bands_ui.py` → prints an extra
`OK merged N cells` line.

- [ ] **Step 4: Manual verification (record in commit body)**

Export a banded run, run 2–3 bands on the instrument (or use the sample files),
click "Load band results…", select the files → log shows `Merged N bands → M cells`;
open the explorer and confirm the merged per-cell spectra render.

- [ ] **Step 5: Commit**

```bash
git add src/napari_explorer.py src/_smoke_focal_bands_ui.py
git commit -m "feat(ui): load + merge per-band results into per-cell spectra"
```

---

### Task 9: Research notebook entry + full-suite gate

**Files:**
- Modify: `RESEARCH_NOTEBOOK.md`

- [ ] **Step 1: Run the full suite**

Run: `pytest src/ -q`
Expected: PASS (all prior + new: landmarks, focal_bands, pointlist_export,
pointlist_results).

- [ ] **Step 2: Write the notebook entry (newest first)**

Prepend a dated entry to `RESEARCH_NOTEBOOK.md` covering: motivation (tilted sample,
2-D point list, topography-loop conflict); what was built (landmark Z → TPS height
map → tolerance-width bands with **bin-centre set-Z** → per-band export → per-cell
merge); the **methodological decisions** (focus on cells not substrate; fitted
surface not plane; bin-centre guarantees ±tol; ascending-Z acquisition; no spectral
resampling on merge; blanks banded by cell-surface Z; extrapolation reported); and
verification (unit suite + the manual instrument checklist results). Reference the
spec and this plan.

- [ ] **Step 3: Commit**

```bash
git add RESEARCH_NOTEBOOK.md
git commit -m "docs(notebook): focal Z-banding — calibration, bands, merge methods"
```

---

## Deferred (out of scope — spec Phase 3)

- Per-band acquisition **status tracking** (mark bands done live during a run).
- A hook for a future automation bridge to drive per-band Z-set + scan trigger.

## Self-Review notes

- **Spec coverage:** landmark Z (Task 1) · surface fit reuse (Task 4 Step 2) ·
  banding math (Task 2) · band export + manifest (Task 3) · UI panel/branch
  (Task 4) · name parse (Task 5) · merge + shared-axis/duplicate guards (Task 6) ·
  real-file reader / Known unknown (Task 7) · load panel (Task 8) · methodological
  notebook entry (Task 9). All spec sections map to a task.
- **Types are consistent across tasks:** `BandPlan`/`Band` (Task 2) are consumed
  verbatim by `write_band_pointlists` (Task 3) and the UI branch (Task 4);
  `ParsedName` (Task 5) is consumed by `merge_band_results` (Task 6);
  `read_pointlist_result` signature `(path)->({name:spectrum}, wn)` (Task 7)
  matches the `reader` contract merge expects (Task 6).
- **Known-unknown isolation:** only Task 7 depends on the real file format; Tasks
  5–6 are fully testable without it (injected `reader`).
