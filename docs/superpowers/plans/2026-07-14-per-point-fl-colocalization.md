# Per-point FL co-localization — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the pieces to test whether linking each Raman point to the FL over its laser-spot footprint predicts stain better than the current whole-cell-mean FL (spec: `docs/superpowers/specs/2026-07-14-per-point-fl-colocalization-design.md`).

**Architecture:** One new *pure* sampler (`fl_over_spot`) in `cell_geometry.py`, sampling a physical laser-spot disk (flat or Airy-weighted) in whatever image frame it's handed. A new `experiments/` script does the session I/O: it warps each Raman point into the **native-resolution FL frame** via the session's stored `Similarity` transform, samples per-point FL six ways (raw/corrected × global/flat/weighted), builds two *fixed* evaluation targets (T_local, T_cell), and runs the existing leakage-safe harness (`livedead_ml_experiment.py`) once per fixed target — reporting the full grid, dead-cell detection, the raw-vs-corrected Jaccard, and a synthetic positive control.

**Tech Stack:** numpy, scipy (`scipy.special.j1` for the Airy profile), scikit-learn (via the existing harness), the repo's `raman.imaging.{cell_geometry,registration,fl_channels,preprocess}`, `raman.analysis.point_provenance`, `raman.session.pointlist_results`.

**Key separation of concerns (from the writing-plans inspection):**
- `fl_over_spot()` is frame-agnostic: caller supplies an FL image, a point *in that image's pixel space*, and a radius *in that image's pixels*. Fully unit-testable with synthetic arrays — **no session needed** (Task 1).
- All coordinate alignment (warp point → FL frame; spot radius in FL-native px via `transform.scale`) lives in the experiment's loader (Task 3), against a real session.

---

## File structure

| File | Responsibility |
|---|---|
| `src/raman/imaging/cell_geometry.py` | **add** `fl_over_spot(point_xy, fl_images, radius_px, weight)` — pure disk sampler (flat/Airy). |
| `src/raman/imaging/test_cell_geometry.py` | **add** unit tests for `fl_over_spot`. |
| `experiments/pointfl_colocalization_experiment.py` | **new** — session load + frame warp + 6 label schemes + 2 fixed targets + harness runs + metrics + positive control + reporting. |
| `experiments/README.md` | **modify** — document the new script. |
| `RESEARCH_NOTEBOOK.md` | **modify** — dated entry when first run on real data. |

Note: no app or save-format change. Preprocessing uses `preprocessor_from_config(cfg)` for exact app parity (despike ON).

---

## Task 1: `fl_over_spot()` — the pure laser-spot FL sampler

**Files:**
- Modify: `src/raman/imaging/cell_geometry.py` (add function near `fl_at_point`, ~line 165)
- Test: `src/raman/imaging/test_cell_geometry.py`

- [ ] **Step 1: Write the failing tests**

Add to `src/raman/imaging/test_cell_geometry.py`:

```python
def test_fl_over_spot_constant_field_flat_equals_weighted():
    import numpy as np
    from raman.imaging import cell_geometry as cg
    fl = {"ch": np.full((40, 40), 7.0)}
    flat = cg.fl_over_spot((20, 20), fl, radius_px=5.0, weight="flat")["ch"]
    airy = cg.fl_over_spot((20, 20), fl, radius_px=5.0, weight="airy")["ch"]
    assert flat == np.float32(np.float32(7.0)) or abs(flat - 7.0) < 1e-4
    assert abs(airy - 7.0) < 1e-4          # weights sum to 1 over a constant field

def test_fl_over_spot_center_peaked_weighted_gt_flat():
    import numpy as np
    from raman.imaging import cell_geometry as cg
    yy, xx = np.mgrid[0:40, 0:40]
    fl = {"ch": 100.0 - np.hypot(xx - 20, yy - 20)}   # bright at center, falls off
    flat = cg.fl_over_spot((20, 20), fl, radius_px=6.0, weight="flat")["ch"]
    airy = cg.fl_over_spot((20, 20), fl, radius_px=6.0, weight="airy")["ch"]
    assert airy > flat            # center weighting pulls the value up on a center-peaked field

def test_fl_over_spot_flat_is_the_disk_mean():
    import numpy as np
    from raman.imaging import cell_geometry as cg
    a = np.arange(40 * 40, dtype=float).reshape(40, 40)
    r = 3.0
    got = cg.fl_over_spot((20, 15), {"ch": a}, radius_px=r, weight="flat")["ch"]
    yy, xx = np.mgrid[0:40, 0:40]
    disk = np.hypot(xx - 20, yy - 15) <= r
    assert abs(got - a[disk].mean()) < 1e-6

def test_fl_over_spot_subpixel_radius_is_center_pixel():
    import numpy as np
    from raman.imaging import cell_geometry as cg
    a = np.arange(40 * 40, dtype=float).reshape(40, 40)
    got = cg.fl_over_spot((20, 15), {"ch": a}, radius_px=0.3, weight="flat")["ch"]
    assert got == a[15, 20]

def test_fl_over_spot_out_of_bounds_center_is_nan():
    import numpy as np
    from raman.imaging import cell_geometry as cg
    got = cg.fl_over_spot((999, 999), {"ch": np.zeros((40, 40))}, radius_px=5.0)["ch"]
    assert got != got            # NaN

def test_fl_over_spot_clips_at_edge_without_crashing():
    import numpy as np
    from raman.imaging import cell_geometry as cg
    a = np.ones((40, 40))
    got = cg.fl_over_spot((1, 1), {"ch": a}, radius_px=5.0, weight="flat")["ch"]
    assert abs(got - 1.0) < 1e-9     # mean of in-bounds disk pixels, all ones

def test_fl_over_spot_multichannel():
    import numpy as np
    from raman.imaging import cell_geometry as cg
    out = cg.fl_over_spot((20, 20), {"a": np.full((40, 40), 2.0),
                                     "b": np.full((40, 40), 5.0)}, radius_px=4.0)
    assert set(out) == {"a", "b"} and abs(out["a"] - 2.0) < 1e-4 and abs(out["b"] - 5.0) < 1e-4
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest src/raman/imaging/test_cell_geometry.py -k fl_over_spot -v`
Expected: FAIL with `AttributeError: module ... has no attribute 'fl_over_spot'`.

- [ ] **Step 3: Implement `fl_over_spot`**

Add to `src/raman/imaging/cell_geometry.py` (after `fl_at_point`, reusing `_in_bounds`):

```python
def fl_over_spot(point_xy, fl_images, radius_px, weight="flat"):
    """Per-channel fluorescence over the laser-spot FOOTPRINT at a point.

    Samples each channel over a disk of radius ``radius_px`` (in this image's
    pixels) centered at ``point_xy`` = (x, y). ``weight``:
      - ``"flat"``  : uniform mean over the disk pixels.
      - ``"airy"``  : Airy-disk intensity weighting ``[2*J1(v)/v]**2`` with
                      ``v = 3.8317 * r/radius_px`` (3.8317 = first zero of J1, i.e.
                      the disk edge), so center pixels weigh more than edge pixels;
                      normalized over the in-disk pixels.
    ``fl_images`` is ``{channel: 2D array}`` in this frame. Returns
    ``{channel: float}``; NaN where the disk CENTER is out of bounds. A sub-pixel
    radius (< 0.5) collapses to the single center pixel. Caller is responsible for
    supplying the point + radius in THIS image's pixel space (see the experiment's
    FL-frame warp)."""
    import numpy as np
    from scipy.special import j1
    out = {}
    px, py = int(round(float(point_xy[0]))), int(round(float(point_xy[1])))
    R = int(np.ceil(float(radius_px)))
    for ch, img in (fl_images or {}).items():
        a = np.asarray(img, dtype=float)
        if a.ndim != 2 or not _in_bounds(px, py, a.shape):
            out[ch] = float("nan")
            continue
        if float(radius_px) < 0.5 or R == 0:
            out[ch] = float(a[py, px])
            continue
        y0, y1 = max(0, py - R), min(a.shape[0], py + R + 1)
        x0, x1 = max(0, px - R), min(a.shape[1], px + R + 1)
        patch = a[y0:y1, x0:x1]
        yy, xx = np.mgrid[y0:y1, x0:x1]
        r = np.hypot(xx - px, yy - py)
        disk = r <= float(radius_px)
        if not disk.any():
            out[ch] = float(a[py, px]); continue
        vals = patch[disk]
        if weight == "airy":
            v = 3.8317 * (r[disk] / float(radius_px))
            with np.errstate(invalid="ignore", divide="ignore"):
                w = np.where(v == 0.0, 1.0, (2.0 * j1(v) / v) ** 2)
            wsum = w.sum()
            out[ch] = float((vals * w).sum() / wsum) if wsum > 0 else float(vals.mean())
        else:
            out[ch] = float(vals.mean())
    return out
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest src/raman/imaging/test_cell_geometry.py -k fl_over_spot -v`
Expected: 7 passed.

- [ ] **Step 5: Run the full cell_geometry suite + commit**

Run: `python -m pytest src/raman/imaging/test_cell_geometry.py -q`
Expected: all pass (no regression to `fl_at_point`/morphometrics tests).

```bash
git add src/raman/imaging/cell_geometry.py src/raman/imaging/test_cell_geometry.py
git commit -m "feat(imaging): fl_over_spot — laser-spot-footprint FL sampler (flat/Airy)"
```

---

## Task 2: Session audit helper (determine the real FL frame + transform)

**Rationale:** the experiment reads a saved session `.zip`. Before writing the loader we confirm, against a REAL session Herb provides, exactly what is stored: the native FL stack, the `Similarity` transform (Raman/mosaic → FL), `um_per_px`, and the label mask. This is a concrete diagnostic, not a placeholder — its printed output drives Task 3.

**Files:**
- Create: `experiments/pointfl_colocalization_experiment.py` (start with a `audit_session(path)` function + `__main__` that prints the audit).

- [ ] **Step 1: Write `audit_session`** that opens the zip and prints, for each of the pieces the loader needs: the names in the archive, the FL stack shape + dtype, whether a registration transform is present (and its `.scale`, `.rotation_deg`), the label-mask shape, `um_per_px`, and the count of cells/points. Reuse `raman.session.session_io.read_session` / `pointlist_results.read_merged_npz` where possible.

```python
# experiments/pointfl_colocalization_experiment.py  (audit portion)
import io, json, os, sys, zipfile
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

def audit_session(path):
    z = zipfile.ZipFile(path)
    names = z.namelist()
    print("archive entries:")
    for n in names:
        print("  ", n)
    # band results
    from raman.session import pointlist_results as plr
    # ... print cell/point counts, wn shape
    # FL stack + transform: locate however the session stores them (this is what
    # the audit DISCOVERS — print shapes/dtypes and the transform dict).
    # labels + um_per_px + landmarks/similarity: print shapes and transform.scale.
    ...
```

- [ ] **Step 2: Run it against a real session** Herb provides:

Run: `python experiments/pointfl_colocalization_experiment.py --audit <session.zip>`
Expected: printed inventory — confirm (a) native FL stack present + its shape, (b) the FL↔mosaic `Similarity` (or landmarks to fit one) present, (c) label mask shape, (d) `um_per_px`. **Record these** — Task 3 is written against them.

- [ ] **Step 3: Commit the audit tool**

```bash
git add experiments/pointfl_colocalization_experiment.py
git commit -m "chore(experiment): session audit for per-point FL loader"
```

> Tasks 3–6 below are specified against the known module interfaces; the exact
> archive key names for the FL stack + transform are filled in from Task 2's
> output before implementing Task 3 (they are session-format details, not design
> unknowns). Everything else is concrete now.

---

## Task 3: Per-point FL in the native FL frame (the 6 label schemes)

**Files:** extend `experiments/pointfl_colocalization_experiment.py`.

- [ ] **Step 1** — `recover_point_xy(session)`: per-point (x, y) in the mosaic frame via `raman.analysis.point_provenance.provenance_from_cells(point_spectra, mosaic_cells, labels)` → `points` list carries `xy`. (Deterministic outline placement; flag `provenance_complete`.)
- [ ] **Step 2** — `fl_frame(session)`: load the native FL stack + the `Similarity` transform (from Task 2's keys). Collapse multi-plane FL like the app (`img.max(axis=2)` per `estimate_flatfield`). Return `{fl_raw_image, transform, um_per_px_fl}` where `um_per_px_fl = um_per_px_mosaic / transform.scale`.
- [ ] **Step 3** — `spot_radius_fl_px(cfg_na, laser_nm, um_per_px_fl)` = `(1.22*laser_nm/1000/cfg_na / 2) / um_per_px_fl`. Print it (the §7 headroom check).
- [ ] **Step 4** — for each point: warp its mosaic (x,y) into FL coords via `registration.apply_similarity(transform, xy)`, then sample:
  - `global`: the whole-cell-mean FL (existing per-cell readout, `fl_by_id`).
  - `local_flat`: `cell_geometry.fl_over_spot(fl_xy, {"ch": fl_img}, radius_px, "flat")`.
  - `local_weighted`: same with `"airy"`.
  For each on **raw** and **flat-field-corrected** FL image (Task 4) → the 6 schemes.
- [ ] **Step 5** — unit-test the warp+radius math with a synthetic identity transform (scale 1 ⇒ FL px == mosaic px; flat local == `fl_at_point`-like disk mean). Commit.

---

## Task 4: Flat-field, re-estimated and applied per-pixel

**Files:** extend the experiment.

- [ ] **Step 1** — `corrected_fl_image(fl_raw, labels_in_fl_frame)`: `model = fl_channels.estimate_flatfield(fl_raw, cell_mask=labels>0, method="local")`; build the divisor field `D[y,x] = flatfield_divisor(model, x, y, fl_raw.shape)` and return `fl_raw / D` (clamped by the function's own floor). Sample all "corrected" schemes on this image.
- [ ] **Step 2** — report the raw→corrected change magnitude (median divisor spread) so §4.2's "smooth, ~constant within a cell" expectation is visible. Commit.

---

## Task 5: Fixed evaluation targets + harness integration

**Files:** extend the experiment; import helpers from `livedead_ml_experiment.py` (`oof_regression`, `strat_bins`, `boot_ci`, `reg_approaches`, preprocessing via `preprocessor_from_config`).

- [ ] **Step 1** — build the two FIXED evaluation targets per point: `T_local` = the local-flat footprint FL (raw + corrected); `T_cell` = the whole-cell-mean FL (raw + corrected).
- [ ] **Step 2** — for each fixed target T: run every training-label scheme through the harness (point-level, grouped-by-cell OOF, shared folds/seed), producing OOF predictions scored against T. Preprocess via `preprocessor_from_config(cfg)` (app parity).
- [ ] **Step 3** — continuous metrics (§5.1): Spearman ρ / Pearson / R² per (label scheme × fixed target), bootstrap CI, permutation control. **Paired** Δ (local − global) at fixed target with a paired-bootstrap CI over cells.
- [ ] **Step 4** — commit.

---

## Task 6: Dead-cell detection, Jaccard, positive control, reporting

**Files:** extend the experiment.

- [ ] **Step 1** — dead-cell detection (§5.2): dead ≡ top-k% whole-cell-mean FL, k∈{5%,10%}; per model print **R-precision (=Precision@k=Recall@k)**, enrichment = Rprec/k, PR-AUC, ROC-AUC (footnoted), and the degenerate baselines (random=k, call-all-dead, null, morphology). Bootstrap + paired CIs.
- [ ] **Step 2** — `dead_set_jaccard(raw_fl_by_id, corrected_fl_by_id, k)` = `|A∩B|/|A∪B|` of the two top-k dead sets; print for k∈{5%,10%}.
- [ ] **Step 3** — synthetic **positive control** (§6.8): build a synthetic per-point FL = `alpha * (a chosen preprocessed Raman band intensity at that point) + noise`, injected through the REAL point positions/spot; rebuild global (cell-mean of the synthetic) vs local labels; confirm local-trained recovers ρ ≫ global-trained. If it does not, print "UNDERPOWERED — null is uninterpretable."
- [ ] **Step 4** — reporting: model card + dataset card (N cells, N points, points/cell, N_pos@k, per-fold train/test) on the run; print the FULL grid. Commit.
- [ ] **Step 5** — `RESEARCH_NOTEBOOK.md` dated entry with the headline result + caveats (when first run on real data). `experiments/README.md` entry. Commit.

---

## Self-review notes

- **Spec coverage:** §4.1 sampler → Task 1; §4.2/§4.3 six schemes + inputs → Tasks 2–4; §4.4 preprocessing parity → Task 5 (`preprocessor_from_config`); §4.5 decoupled label/target → Task 5; §5.1 continuous → Task 5; §5.2 dead detection + Jaccard → Task 6; §6.8 positive control → Task 6; §5.3 cards → Task 6. Covered.
- **Session-format keys** (FL stack, transform) are the one thing filled in from Task 2's real-session audit — a discovery step with concrete code, not a design gap.
- **Type consistency:** `fl_over_spot(point_xy, fl_images, radius_px, weight)` used identically in Tasks 1, 3. `apply_similarity(transform, pts)` per `registration.py`. `estimate_flatfield`/`flatfield_divisor` per `fl_channels.py`.
