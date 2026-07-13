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
if __package__ in (None, ""):   # run as a script (`python src/raman/targeting/acquire_cli.py`), not `python -m`
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # -> src/ (contains raman/)
from raman.imaging.focus_surface import make_focus_grid, fit_focus_surface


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
    # RELEASE THE INSTRUMENT ON ANY FAILURE while write access is held. A noisy autofocus / sample tilt
    # beyond the Z window is the common case, and every early exit here (too-few-points, RMS-too-high, or
    # an exception from move_xy/autofocus/fit) previously skipped driver.release(), leaving the operator's
    # WITec Control UI locked until they killed the Python process. release() is idempotent (the acquire
    # finally / first-point path may release again), so the catch-all is safe.
    try:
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
        if samples:
            zv = [s[2] for s in samples]
            logger(f"[acquire] grid autofocus Z span: {min(zv):.2f} .. {max(zv):.2f} um "
                   f"({max(zv) - min(zv):.2f} um across {len(samples)} pts; "
                   f"{n_grid_dropped} dropped outside +/-{cfg.z_margin_um:.0f} window)")
        if len(samples) < cfg.min_grid_points:
            raise AcquisitionAbort(
                f"only {len(samples)} valid autofocus points (need "
                f">= {cfg.min_grid_points}); focus map cannot be built. If many were "
                f"dropped, the sample's focus spread exceeds the Z-safety window -- "
                f"raise --z-margin-um.")

        surface = fit_focus_surface(samples, smoothing=cfg.smoothing,
                                    outlier_k=cfg.outlier_k, min_points=cfg.min_grid_points)
        logger(f"[acquire] surface: {surface.n_used} used, {surface.n_dropped} outliers, "
               f"RMS = {surface.rms_residual_um:.3f} um")
        if surface.rms_residual_um > cfg.max_rms_um:
            raise AcquisitionAbort(
                f"surface RMS {surface.rms_residual_um:.3f} um exceeds "
                f"max_rms_um {cfg.max_rms_um} um -- focus map is unreliable.")
    except BaseException:
        try:
            driver.release()
        except Exception:
            pass
        raise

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
        driver.release()   # planning-only path still holds write access — release before returning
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
    save_error = None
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
        # driver.release() MUST run even if the save or log-write raises, or the WITec
        # write-lock leaks and the instrument UI stays locked out. Guard each independently.
        try:
            driver.save_project(cfg.project_name, cfg.project_dir)
        except Exception as exc:
            save_error = exc
            logger(f"[acquire] ERROR: SaveProject failed — data may be unsaved: {exc}")
        try:
            _write_log(cfg.log_path, plan[:acquired], acquired=True)
        except Exception as exc:
            logger(f"[acquire] WARNING: writing the acquisition log failed: {exc}")
        driver.release()
    if save_error is not None:
        raise save_error          # surface the save failure — never report success on unsaved data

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
    ap.add_argument("--backend", choices=["com", "ui"], default="com",
                    help="com = WITecSDK/COM (witec_driver); ui = GUI automation "
                         "(witec_ui_driver, UIA) for when COM is unavailable")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-first-point-check", action="store_true")
    args = ap.parse_args(argv)

    targets = read_targets_csv(args.csv)
    print(f"[acquire] {len(targets)} targets from {args.csv} (backend={args.backend})")

    if args.backend == "ui":
        from raman.targeting.witec_ui_driver import WitecUIDriver
        driver = WitecUIDriver(accumulations=args.accumulations,
                               integration_time_s=args.integration_time_s,
                               af_range_um=args.af_range_um, af_center_um=args.af_center_um,
                               af_min_int_s=args.af_min_int_s, af_mask=args.af_mask)
    else:
        from raman.targeting.witec_driver import WitecDriver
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
