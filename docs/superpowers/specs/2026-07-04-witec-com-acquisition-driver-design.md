# WITec COM Automation Acquisition Driver — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-04
**Status:** Design approved; pending spec review → implementation plan.
**Scope:** One focused subsystem (a standalone acquisition CLI). Single implementation plan.

## Motivation / background

The targeting pipeline drives the WITec stage to per-cell Raman points the app
exports in stage-µm coordinates (from the landmark calibration). Over the full
tilted/warped sample the **X/Y land accurately but the focus (Z) drifts**, so
spectra go out of focus across the run.

Why the obvious fixes don't work (confirmed from official WITec/Oxford docs,
independently verified):

- The WITec **point list carries no Z**: its columns are `Name | Use | X | Y`,
  and CSV import is a strict 3-column `Name, X, Y` format. Per-point refocus in a
  point-list raster is only possible via the flat process-script tasks
  `autofocus` (spectral-intensity, slow, photobleaches) or `movezmicroscope`
  (a relative Z nudge).
- **TrueSurface corrects area/image scans only, never point lists.** Both its
  live closed-loop mode and its learn-then-follow mode apply the surface during a
  Raman *image*. A manually learned surface therefore cannot correct a point-list
  run — this is an architectural gap, not a settings mistake.
- **COM Automation is licensed** on the instrument (verified: write access
  granted). WITec Suite 6.2 ships the `WITecSDK` Python package exposing stage,
  spectral-autofocus, single-spectrum, and project-save modules.

**Therefore:** drive the acquisition ourselves in Python — build our own focus
surface and set Z per point — bypassing both the point list's missing Z and
TrueSurface's image-only correction.

## Goals

- A lean, standalone CLI on the instrument PC: exported point-list CSV → focus
  surface → per-target Z + single spectrum → saved WITec project.
- A **robust, whole-area** focus surface: no planar-tilt assumption; tolerant of
  local slide warp and of autofocus outliers.
- Safe (Z limits, dry-run, reliability gate) and testable (pure math separated
  from instrument I/O).

## Non-goals

- No napari-app/UI integration (standalone only — user decision).
- No per-cell autofocus (rejected: photobleaching). The surface tracks the
  support topography; per-cell thickness is an accepted residual.
- We do **not** use the WITec point list at all — the driver moves the stage
  directly.

## Architecture

Three modules, keeping pure logic separate from instrument I/O — mirroring the
repo's existing split (pure `landmark_fit` / `targeting` / `cell_sampling` with
pytest, plus the `napari_explorer` I/O shell).

### `src/focus_surface.py` — pure, unit-tested (no instrument, no WITecSDK)

- `make_focus_grid(targets_xy, n_grid, margin_frac) -> grid_xy` — a regular grid
  spanning the targets' bounding box (inset by `margin_frac`) so autofocus samples
  cover the whole measured area.
- `fit_focus_surface(samples_xyz, *, smoothing, outlier_k) -> FocusSurface` —
  robust fit: fit a smooth interpolant (thin-plate-spline / RBF), reject samples
  whose residual exceeds `outlier_k · MAD`, refit on the survivors.
- `FocusSurface` dataclass: `.predict(xy) -> z`, `.rms_residual_um`, `.n_used`,
  `.n_dropped`, `.hull` (for flagging targets that fall outside the sampled area
  → extrapolation).
- Reliability metric: residual RMS (µm), the direct analogue of the existing
  landmark-fit RMS the user already trusts.
- Depends only on numpy/scipy.

### `src/witec_driver.py` — thin instrument wrapper (the only WITecSDK importer)

A small `WitecDriver` class wrapping `WITecSDK`:

- `connect()`, `request_write_access()`, `release()`
- `move_xy(x, y)`, `get_z() -> z`, `set_z(z)`
- `autofocus() -> z` — runs `SpectralAutofocus`, returns the focused Z
- `acquire_single_spectrum(name)` — runs `SingleSpectrum`, labeled `name`
- `save_project(path)` — `ProjectCreatorSaver`

Defined against a `DriverProtocol` (typing.Protocol) so the orchestrator can be
tested with a fake, no instrument required. Exact SDK method names/signatures are
confirmed from the module sources during implementation (see Assumptions).

### `src/acquire_cli.py` — orchestrator + CLI

Flow: load config + CSV → build grid → for each grid point `{move_xy, autofocus,
record (x,y,z)}` → `fit_focus_surface` → reliability gate → optional first-point
sanity check → for each target `{z = surface.predict(x,y); clamp to Z-window;
move_xy + set_z; acquire_single_spectrum(name)}` → `save_project`. Includes
logging, dry-run, Ctrl-C handling, and a per-point completion log.

## Data flow

```
CSV(name,X,Y)  →  targets
targets extent →  autofocus grid  →  driver: move+autofocus  →  (x,y,z) samples
(x,y,z)        →  robust FocusSurface  (+ RMS reliability)
per target     →  z = surface.predict(x,y)  →  driver: move + set_z + acquire
all spectra    →  one .wip project, each labeled by target name
```

## Focus method (scientific core)

- WITec **spectral autofocus** maximizes the CCD/Raman signal over a Z search,
  giving the Z of the **support surface** at that (x, y). Grid points sit on
  background, **not on the cells we will measure**, so no target is pre-bleached.
- A **robust smooth surface** over the whole grid captures warp and local
  variation (not just a single tilt). Outlier rejection guards against a failed
  autofocus (e.g. a grid point landing on debris) corrupting the fit.
- **Explicit limitation:** the surface tracks the support/glass topography, not
  each cell's individual thickness. Capturing per-cell thickness would require
  per-cell autofocus (the bleaching we are avoiding). A future option is a single
  global "cell-top offset" constant if the user characterizes it.

## Acquisition & saving

- **Protocol (confirmed default, from `config.yaml`):** 532 nm, 5 accumulations
  × 1 s per point; grating/power to match the current instrument configuration.
  Held as config parameters.
- **Saving:** one WITec project (`.wip`) per run; each spectrum labeled by its
  target name (e.g. `cell_0007_p0`), so downstream analysis re-links spectra to
  cells exactly as the existing WITec-export parsing already does.

## Coordinate frame

Targets are already in the WITec stage-µm frame (landmark calibration in the
app). The driver moves the stage to those coordinates directly — the same frame
WITec uses. A **first-point sanity check** (move to target #1, operator confirms
it lands on the cell) validates the frame before committing to the full run.

**Operating assumption:** the sample is already loaded and the stage coordinate
system from the calibration is live and will **not** be reset between export and
acquisition, so the exported coordinates remain valid. At start-up the driver
reads the current stage Z as the known-good `z_center` for the Z-safety window.

## Safety & error handling

- **Z-safety window:** `[z_center − z_margin, z_center + z_margin]`, where
  `z_center` defaults to the current stage Z at start-up (a known-good focus) and
  `z_margin` is configurable (conservative default). Absolute `z_min`/`z_max` may
  be set instead. The driver never drives outside the window; a predicted Z
  outside it is clamped + warned, or the point is skipped + logged.
- **Autofocus failure / implausible Z** at a grid point → dropped by the robust
  fit; too few valid grid points → abort with a clear message.
- **Reliability gate:** surface residual RMS above `max_rms_residual_um` →
  warn/abort (the focus map is untrustworthy).
- **Dry-run mode:** plan only — parse, build grid, print the plan; no motion, no
  acquisition.
- **Ctrl-C:** release write access, save the partial project, exit cleanly.

## Configuration parameters (defaults; ★ = confirm before first real run)

- `input_csv`, `output_project`
- grid: `n_grid` (default 7×7), `margin_frac`
- surface: `smoothing`, `outlier_k`, `max_rms_residual_um` (reliability gate)
- acquisition (confirmed): `laser_nm` (532), `accumulations` (5), `integration_time_s` (1)
- Z-safety (confirmed): `z_margin_um` default **±50 µm** around the start-up Z;
  absolute `z_min_um`/`z_max_um` optional
- autofocus: search range/step (from `SpectralAutofocus` defaults/config)
- flags: `dry_run`, `first_point_check`

## Testing

- **Pure `focus_surface.py`:** pytest — grid generation; fit accuracy on
  synthetic tilted+warped surfaces; outlier rejection; RMS reporting;
  extrapolation/hull flagging.
- **Orchestrator:** run against a **fake driver** that simulates a known surface
  plus noise; assert every target is visited at the surface-predicted Z within
  tolerance and that the project is saved.
- **On instrument:** dry-run → a small real grid + a few points → visual focus
  check → full run.

## Delivery (incremental)

- **Phase 1 (MVP):** everything above, single run.
- **Phase 2 (later):** resume-on-restart (skip completed points); adaptive grid
  densification where residuals are high; richer per-point metadata; optional app
  hook.

## Assumptions to confirm at implementation

Read the real module sources before writing `witec_driver.py`:

- `SpectralAutofocus.py` — does it return the focused Z, or is Z read back via
  `ZAxis` after it completes?
- `SingleSpectrum.py` — does it auto-save into the project, and what does it
  return / how is the label set?
- Stage move — which of `XYAxes` / `ScanTable` / `SamplePositioner` (C# example)
  is the right XY+Z move, and its units/blocking behavior.
- `ProjectCreatorSaver.py` — how to name and save the `.wip`.
