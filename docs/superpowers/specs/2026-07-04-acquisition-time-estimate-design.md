# Acquisition metadata + time estimate — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-04
**Status:** Design approved (Herb, 2026-07-04); ready to implement.
**Scope:** One new right-panel section in Target Setup that records acquisition
provenance (laser power, objective) and auto-estimates Raman acquisition time for
the whole sample, per focal band, and as a function of points-per-cell.

## Motivation

The operator plans a multi-band Raman run and needs to know, before committing,
**how long acquisition will take** — for the whole sample, for each focal band
(run one at a time), and how that time scales if they add or remove sample points
per cell. Today none of this is surfaced; the operator guesses. This section makes
the time budget explicit and records the acquisition parameters needed for the
paper's methods section.

## Decisions (this session)

| Decision | Choice |
|---|---|
| Time model | **Integration only:** `spots × integration_s × accumulations`. Clearly labeled "spectrometer integration only — excludes stage/readout/refocus overhead". No fabricated overhead constants. |
| Points/cell effect | **Live totals + a sensitivity table** (Points/cell = 1, 2, 3, 5, 10). |
| Laser power / objective | **Provenance metadata only** (do not affect time). Persisted for methods. |
| Spot count | **Nominal** `cells × Points/cell` (labeled `≈`; very small cells may place fewer points at export). Instant and always available; exact placed-point counts are a later refinement once the sample-point cache lands. |
| Placement | New group box in the right panel (`cov_layout`), **after "4. Focal Z-banding", before "5. Collection coverage"**. |

## Architecture

Pure arithmetic in a new **`src/acquisition_time.py`** (no Qt, no I/O), unit-tested
with `pytest` — matching the repo pattern (pure logic tested, napari is glue). The
napari section is thin wiring that reads live widget values + `_state["band_plan"]`
and formats the module's output into labels.

### `src/acquisition_time.py` (pure, tested)

```python
@dataclass
class BandTime:
    index: int
    set_z_um: float
    n_cells: int
    n_spots: int
    seconds: float

@dataclass
class AcquisitionEstimate:
    time_per_spot_s: float
    per_band: list        # list[BandTime], ascending set_z_um
    total_spots: int
    total_seconds: float

def time_per_spot_s(integration_s, accumulations) -> float
def estimate(bands, points_per_cell, integration_s, accumulations) -> AcquisitionEstimate
    # bands: iterable of (index, set_z_um, n_cells)
def total_seconds(total_cells, points_per_cell, integration_s, accumulations) -> float
def sensitivity(total_cells, points_per_cell_values, integration_s, accumulations) -> list[tuple[int, float]]
def format_duration(seconds) -> str   # "2 h 14 min" / "3 min 20 s" / "45 s"
```

Validation: negative `integration_s` / `accumulations` / cells / points → `ValueError`.
`integration_s == 0` is allowed and yields `0` (the section treats it as "unset").

### napari wiring (`src/napari_explorer.py`)

New `grp_acq = QGroupBox("Acquisition & time estimate")`, inserted at
`cov_layout.indexOf(grp_cov)` so it lands immediately before Collection coverage
regardless of insert-order bookkeeping.

Widgets:
- `laser_power_spin` — `QDoubleSpinBox`, suffix `" mW"`, `specialValueText("—")` at 0
  (so 0 reads as unset, not a fabricated value).
- `acq_obj_combo` — `QComboBox` `20× / 50×`, default `50×`.
- `integration_spin` — `QDoubleSpinBox`, suffix `" s"`, 2 decimals.
- `accum_spin` — `QSpinBox`, min 1.
- `lbl_acq_total` (bold), `lbl_acq_bands` (per-band, monospace), `lbl_acq_sens`
  (sensitivity, monospace), and a static grey note label for the integration-only
  caveat. (Labels, not a QTableWidget — consistent with the existing band list.)

`_update_acq_estimate()`:
- Reads `integration_spin`, `accum_spin`, `pts_per_cell_spin` (existing spinner —
  **not duplicated**), and `_state["band_plan"]`.
- If integration ≤ 0 → show "Enter integration time to estimate." and clear the
  rest.
- If a band plan exists → build `bands = [(idx, set_z, len(cells))]` from
  `band_plan["band_cells"]` + `{b.index: b.set_z_um for b in plan.bands}`, call
  `estimate(...)`, render total + per-band table. `total_cells = Σ band cell counts`.
- Else (no bands yet) → total over included cells
  (`[c for c in mosaic_cells if not c.get("excluded")]`) via `total_seconds(...)`,
  and the per-band area shows "Compute bands for the per-band breakdown."
- Always render the sensitivity table over `total_cells`.

Triggers (all call `_update_acq_estimate`):
- `integration_spin.valueChanged`, `accum_spin.valueChanged`.
- extend the existing `pts_per_cell_spin.valueChanged` handler.
- a call at the end of `_refresh_band_list` (so compute / export / collect refresh
  the times).
- one initial call after building the section.

### Persistence

Save in the params dict (~line 7776) alongside `points_per_cell`:
`laser_power_mw`, `acq_objective`, `acq_integration_s`, `acq_accumulations`.
Restore in the params block (~line 8160), mirroring the existing setters; the
setters' `valueChanged` naturally refreshes the estimate.

## Methodological note (for the notebook)

The estimate is **spectrometer integration time only** —
`spots × integration × accumulations` — and is labeled as such in the UI. It
deliberately excludes stage-move, CCD-readout, and manual per-band refocus time,
which are instrument/operator dependent and were not measured; the number is an
honest lower bound on wall-clock, not a wall-clock prediction. Spot count is the
nominal `cells × points-per-cell`; because `cell_sampling` may place fewer than N
points in very small cells, the true spot count (and time) can be marginally lower,
so the figure is an upper bound on integration time for a given N.

## Testing

- `src/test_acquisition_time.py` (pytest): `time_per_spot_s`, `estimate`
  (per-band + totals + ascending-Z order), `total_seconds`, `sensitivity`,
  `format_duration` (s / min / h boundaries, rounding), and `ValueError` on
  negatives.
- napari glue: `py_compile` + manual (GUI needs OpenGL, can't run headless).

## Non-goals (YAGNI)

- No overhead/refocus modeling (explicitly excluded per the decision above).
- No exact placed-point counting yet (nominal N; upgrade after the cache lands).
- No CSV/methods export of the metadata (persisted in-session for now).
