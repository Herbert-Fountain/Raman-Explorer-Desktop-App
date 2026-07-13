"""acquisition_time.py — estimate WITec Raman acquisition time for the targeting
plan. Pure logic: no Qt, no I/O — unit-testable.

Model (deliberately SPECTROMETER INTEGRATION TIME ONLY):

    time_per_spot = integration_s * accumulations
    spots         = cells * points_per_cell         (nominal; see note)
    time          = spots * time_per_spot

It EXCLUDES stage-move / CCD-readout / manual per-band refocus overhead, which are
instrument- and operator-dependent and were not measured. The returned time is an
honest lower bound on wall-clock, not a wall-clock prediction. The caller labels it
as such.

Spot count is the NOMINAL ``cells * points_per_cell``. Because cell_sampling may
place fewer than N points inside a very small cell, the true spot count (and time)
can be marginally lower — so this is an upper bound on integration time for a given
points-per-cell.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class BandTime:
    """Per-band acquisition estimate."""
    index: int
    set_z_um: float
    n_cells: int
    n_spots: int
    seconds: float


@dataclass
class AcquisitionEstimate:
    """Whole-plan acquisition estimate: per-band breakdown + totals."""
    time_per_spot_s: float
    per_band: list          # list[BandTime], ascending set_z_um
    total_spots: int
    total_seconds: float


def _as_whole(value, name, minimum) -> int:
    """Coerce a whole-number count, REJECTING non-integral values rather than
    truncating them silently (a fractional accumulation / points-per-cell / cell
    count is a caller bug). ``5`` and ``5.0`` pass; ``5.5`` raises. Values below
    ``minimum`` raise."""
    f = float(value)
    if f != int(f):
        raise ValueError(f"{name} must be a whole number, got {value!r}")
    iv = int(f)
    if iv < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return iv


def time_per_spot_s(integration_s, accumulations) -> float:
    """Integration time for a single spot = ``integration_s * accumulations``.

    ``integration_s`` may be 0 (treated by the caller as "unset" → 0 total);
    ``accumulations`` must be a whole number >= 1. Negatives / non-integral
    accumulations raise ``ValueError``."""
    integ = float(integration_s)
    if integ < 0:
        raise ValueError("integration_s must be >= 0")
    accum = _as_whole(accumulations, "accumulations", minimum=1)
    return integ * accum


def _check_points_per_cell(points_per_cell) -> int:
    return _as_whole(points_per_cell, "points_per_cell", minimum=1)


def estimate(bands, points_per_cell, integration_s, accumulations,
             npts_by_band=None) -> AcquisitionEstimate:
    """Per-band + total acquisition estimate.

    ``bands`` is an iterable of ``(index, set_z_um, n_cells)``. Each band's spots =
    ``n_cells * points_per_cell``; its time = spots * time_per_spot. ``per_band`` is
    returned sorted by ``set_z_um`` ascending (the order the operator acquires the
    bands and the order the band list shows them).

    ``npts_by_band`` optionally maps ``{band_index: points_per_cell}`` to OVERRIDE
    the default ``points_per_cell`` for specific bands — so a run where the operator
    varied the points-per-cell from band to band (e.g. bands already exported at a
    different setting) estimates correctly. Bands not listed use ``points_per_cell``."""
    tps = time_per_spot_s(integration_s, accumulations)
    ppc_default = _check_points_per_cell(points_per_cell)
    overrides = {int(k): _check_points_per_cell(v)
                 for k, v in (npts_by_band or {}).items()}
    per = []
    total_spots = 0
    for index, set_z, n_cells in bands:
        n = _as_whole(n_cells, "n_cells", minimum=0)
        ppc = overrides.get(int(index), ppc_default)
        spots = n * ppc
        per.append(BandTime(index=int(index), set_z_um=float(set_z),
                            n_cells=n, n_spots=spots, seconds=spots * tps))
        total_spots += spots
    per.sort(key=lambda b: b.set_z_um)
    return AcquisitionEstimate(time_per_spot_s=tps, per_band=per,
                               total_spots=total_spots,
                               total_seconds=total_spots * tps)


def total_seconds(total_cells, points_per_cell, integration_s,
                  accumulations) -> float:
    """Whole-sample acquisition seconds = ``cells * points_per_cell *
    time_per_spot`` — used for the no-bands-yet total and the sensitivity table."""
    tps = time_per_spot_s(integration_s, accumulations)
    ppc = _check_points_per_cell(points_per_cell)
    n = _as_whole(total_cells, "total_cells", minimum=0)
    return n * ppc * tps


def sensitivity(total_cells, points_per_cell_values, integration_s,
                accumulations):
    """``[(points_per_cell, total_seconds), ...]`` over ``points_per_cell_values`` —
    "how does the total change if I add/remove points per cell?"."""
    return [(int(p), total_seconds(total_cells, p, integration_s, accumulations))
            for p in points_per_cell_values]


def format_duration(seconds) -> str:
    """Human-readable duration, rounded to the nearest second:
    ``"45 s"`` / ``"3 min 20 s"`` / ``"2 h 14 min"``. Negatives raise ``ValueError``."""
    s = float(seconds)
    if s < 0:
        raise ValueError("seconds must be >= 0")
    total = int(round(s))
    if total < 60:
        return f"{total} s"
    if total < 3600:
        return f"{total // 60} min {total % 60} s"
    return f"{total // 3600} h {(total % 3600) // 60} min"
