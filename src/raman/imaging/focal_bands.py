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
    n_raw_bins: int = 1           # ceil(Z-span / band_width); Band.index IS a raw bin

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
                        extrapolated_indices=idx_all[~inh].tolist(), n_raw_bins=0)

    zu = z[use]
    z0, z1 = float(zu.min()), float(zu.max())
    nbands = max(1, int(np.ceil((z1 - z0) / width)))
    b = np.floor((zu - z0) / width).astype(int)
    b = np.clip(b, 0, nbands - 1)          # top edge folds into the last band

    bands = []
    for bi in sorted(set(int(v) for v in b)):
        members = [int(use[k]) for k in range(use.size) if b[k] == bi]
        set_z = z0 + (bi + 0.5) * width
        bands.append(Band(index=int(bi), set_z_um=float(set_z),   # index = raw bin
                          target_indices=members))

    return BandPlan(
        bands=bands, predicted_z_um=z, in_hull=inh,
        tolerance_um=tol, band_width_um=width, z_min_um=z0, z_max_um=z1,
        extrapolated_indices=idx_all[~inh].tolist(), n_raw_bins=int(nbands),
    )


def band_index_field(grid_xy, surface, tolerance_um, z0_um, n_raw_bins):
    """Raw focal-bin index for each stage-µm (x, y) grid point, MATCHING
    assign_bands' `Band.index` (which is the raw bin): floor((predict_z - z0)/(2*tol)),
    clipped to [0, n_raw_bins-1]. Also returns an in-hull mask (surface.contains).
    A returned index with no matching Band in the plan is a Z-gap (no cells there) —
    the caller treats it as untinted / not-clickable.

    grid_xy: (N,2) stage µm; n_raw_bins = plan.n_raw_bins.
    Returns (band_idx (N,) int, in_hull (N,) bool).
    """
    tol = float(tolerance_um)
    if tol <= 0:
        raise ValueError("tolerance_um must be > 0")
    if n_raw_bins < 1:
        raise ValueError("n_raw_bins must be >= 1")
    width = 2.0 * tol
    xy = np.asarray(grid_xy, dtype=float).reshape(-1, 2)
    _pm = getattr(surface, "predict_many", None)
    _cm = getattr(surface, "contains_many", None)
    if _pm is not None and _cm is not None:        # vectorised (real FocusSurface)
        z = np.asarray(_pm(xy), dtype=float).reshape(-1)
        inh = np.asarray(_cm(xy), dtype=bool).reshape(-1)
    else:                                          # per-point fallback (test stubs)
        z = np.array([float(surface.predict_one(float(x), float(y))) for x, y in xy])
        inh = np.array([bool(surface.contains(float(x), float(y))) for x, y in xy])
    idx = np.floor((z - float(z0_um)) / width).astype(int)
    idx = np.clip(idx, 0, int(n_raw_bins) - 1)
    return idx, inh


def bin_blanks_to_bands(band_idx, in_hull, band_cells):
    """Group placed blanks into the bands that get exported.

    ``band_idx`` (n,) is each blank's raw focal-bin index (from ``band_index_field``);
    ``in_hull`` (n,) is whether that blank's Z was measured (True) or extrapolated
    (False); ``band_cells`` is the collection of band indices that actually contain cells
    (only those bands are ever exported). Returns ``(band_blanks, n_extrapolated)`` where

        band_blanks   = {band_idx: [blank_idx, ...]}  in input order, ONLY for blanks
                        landing in a cell-bearing band
        n_extrapolated = how many of those binned blanks were out-of-hull

    Out-of-hull blanks are kept (binned by their extrapolated Z), matching the cells'
    ``include_extrapolated=True`` treatment — requiring in-hull would silently drop
    blanks placed at substrate edges. This is pure so the "which blanks go to which
    band" rule is unit-tested away from the GUI / coordinate transforms.
    """
    cells = {int(b) for b in band_cells}
    band_blanks: dict = {}
    n_extrap = 0
    for i, (bi, inh) in enumerate(zip(np.asarray(band_idx).tolist(),
                                      np.asarray(in_hull).tolist())):
        if int(bi) in cells:
            band_blanks.setdefault(int(bi), []).append(int(i))
            if not inh:
                n_extrap += 1
    return band_blanks, n_extrap


# How many background spectra ONE exported band's file must carry to be usable on its own.
#
# The correction being enabled here is for coverslip glass, whose intensity S0 is NOT a
# constant across the well: measured over a 300x300 um field at fixed Z it has CV 8.0% and a
# peak-to-peak spread of 22% of the mean, with a quadratic spatial trend explaining R^2 = 0.507
# (docs/evidence/substrate-2026-07-21/MEASURED-BLANK.md section 5). The correction therefore has
# to be a SURFACE, and the cheapest adequate one is a plane, S0(x, y) = a + b*x + c*y.
#
# BLANK_PLANE_MIN = 3 is algebra: a plane has three free parameters, so fewer than three points
# cannot determine one. With one or two blanks the best available correction is a single offset,
# which leaves the 8% field variation entirely uncorrected.
#
# BLANK_PLANE_TARGET = 10 is measurement, not taste: held-out prediction of S0 at a new location
# saturates at ~5% error with 10-20 blanks and does not improve past that (same section). Ten is
# the bottom of the measured range, so it is the point below which the export is knowingly worse
# than the method supports. Three-to-nine still fits a plane with residual degrees of freedom, so
# it warns rather than shouts. Attrition is real and argues for the upper end when placing: 5 of
# the 10 blanks in the one real acquisition (June 2026) landed on cells or debris and are not
# usable as background at all.
BLANK_PLANE_MIN = 3
BLANK_PLANE_TARGET = 10


def blank_export_report(band_idx, n_in_band, n_placed, n_binned_total):
    """Operator-facing warnings for what a per-band export does to the BLANKS —
    ``[(message, color), ...]``, empty only when this band's file can stand on its own.

    The per-band export is the only path that ever writes blanks during a banded
    acquisition, and it used to mention them only when there WERE some (``+ N blanks``
    appended if N > 0). A band with zero blanks therefore said nothing at all, and every
    archived session shows what that costs: sessions 13-17 placed 30 blanks and exported a
    band containing 0; sessions 18-23 placed 40 and exported a band containing 1. Blanks are
    binned by focal Z into the CELL-bearing bands, so with ~20 bands and 40 blanks a typical
    band holds a handful and several hold none — and if only one band is acquired, that is
    the difference between having a background reference and not having one.

    Zero is not the only failure. Placing 15 blanks and acquiring one or two bands yields
    ONE OR TWO background spectra, which is not zero and is not enough: see
    ``BLANK_PLANE_MIN`` / ``BLANK_PLANE_TARGET`` above for why the threshold is where it is.
    So the count is judged against what a substrate plane needs, and the SPLIT is stated
    either way — "this band's file carries 1 of your 15 placed blanks; the other 14 are in
    other bands" tells the operator, at the scope, that the rest of the background is only
    an argument for acquiring more bands.

    Three distinct losses are reported: this band has none (nothing to subtract for the cells
    in it); this band has too few to fit the substrate surface; and some placed blanks land in
    no exported band at all (they will never be measured however many bands are run). Pure so
    the wording and the arithmetic are tested away from Qt.
    """
    out = []
    n_in_band = int(n_in_band); n_placed = int(n_placed)
    n_binned_total = int(n_binned_total)
    _elsewhere = max(n_placed - n_in_band, 0)
    _split = (f"this band's file carries {n_in_band} of your {n_placed} placed blanks"
              + (f"; the other {_elsewhere} are in other bands" if _elsewhere else ""))
    if n_placed <= 0:
        out.append((f"band {band_idx}: NO blanks are placed, so this file contains no "
                    f"background points — background subtraction will not be available for "
                    f"these cells. Place blanks in Targeting Setup and re-export.", "orange"))
    elif n_in_band == 0:
        out.append((f"band {band_idx}: 0 of {n_placed} placed blanks fall in this band's "
                    f"focal range, so this file contains NO background points. If this is "
                    f"the only band you acquire, the run has no background reference.",
                    "red"))
    elif n_in_band < BLANK_PLANE_MIN:
        out.append((f"band {band_idx}: {_split}. The substrate is not uniform (glass S0 varies "
                    f"8% across the field), so the correction is fitted as a PLANE — which "
                    f"needs at least {BLANK_PLANE_MIN} background spectra and cannot be fitted "
                    f"from {n_in_band}. Acquire the other bands too, or place more blanks "
                    f"inside this band's focal range and re-export.", "red"))
    elif n_in_band < BLANK_PLANE_TARGET:
        out.append((f"band {band_idx}: {_split}. That fits a substrate plane, but "
                    f"{BLANK_PLANE_TARGET}-20 is what gets S0 to ~5% — and expect attrition "
                    f"(5 of the 10 blanks in the one real acquisition landed on cells or "
                    f"debris). Acquire the other bands too, or place more blanks.", "orange"))
    _lost = n_placed - n_binned_total
    if n_placed > 0 and _lost > 0:
        out.append((f"{_lost} of {n_placed} placed blanks fall outside every cell-bearing "
                    f"band and will NOT be measured by any band export — their focal Z is "
                    f"outside the range the cells occupy.", "orange"))
    return out


def band_collection_status(band_cells, measured_ids):
    """``{band_idx: (n_measured, n_total)}`` — how many of each band's CURRENT cells have been measured.

    Band completion is a property of the CELLS (which are reliably recorded in ``measured_ids``), NOT of a
    stored band index. A band index only means ``floor((z - z0) / width)``, and ``z0`` is the minimum
    predicted-Z over the gated cell set, so it silently shifts whenever a cell is excluded, an FL gate is
    edited, or landmarks change over a multi-day collection — after which a persisted "band 4 collected"
    index no longer names the physical band those cells were collected under. Deriving completion here from
    the measured cell ids against the CURRENT plan is immune to that: ``n_measured == n_total`` is complete,
    ``0 < n_measured < n_total`` is partial, ``0`` is not started. ``band_cells`` is ``{band_idx:
    [cell_id, ...]}`` (from the current plan); ``measured_ids`` is the set of measured source labels.
    """
    measured = {int(c) for c in (measured_ids or ())}
    out = {}
    for bi, cids in (band_cells or {}).items():
        cids = [int(c) for c in cids]
        n_meas = sum(1 for c in cids if c in measured)
        out[int(bi)] = (n_meas, len(cids))
    return out


def one_focus_counts(band_cells, measured_at_one_focus):
    """``{band_idx: n}`` — how many of each band's CURRENT cells were last measured from an "All cells in the
    well" export, i.e. at one focus rather than at the band's own set-Z (2026-10-20). The band list says so
    instead of "✓ complete". Derived from the cells against the current plan, like
    :func:`band_collection_status`, so a renumbered plan still counts the right cells."""
    one = {int(c) for c in (measured_at_one_focus or ())}
    return {int(bi): sum(1 for c in cids if int(c) in one) for bi, cids in (band_cells or {}).items()}


def focus_spread(cell_ids, band_cells, bands):
    """How many focal bands the cells of an "All cells in the well" export fall in (Herb, 2026-10-20).

    ``cell_ids``: the cells the export writes. ``band_cells``: ``{band_idx: [cell_id, ...]}`` from the current
    plan — the ``{cid: band}`` map is built from it, never from ``cell_band``, so a plan without that key still
    answers. ``bands``: the plan's ``Band`` list (for each band's set-Z). Returns ``{"n_cells", "n_banded",
    "n_unbanded", "bands" (sorted indices hit), "z_min_um", "z_max_um"}``; the Z range is None with no band hit.
    """
    band_of = {int(c): int(bi) for bi, cids in (band_cells or {}).items() for c in cids}
    set_z = {int(b.index): float(b.set_z_um) for b in (bands or ())}
    cells = {int(c) for c in (cell_ids or ())}
    hit = sorted({band_of[c] for c in cells if c in band_of})
    zs = [set_z[b] for b in hit if b in set_z]
    n_banded = sum(1 for c in cells if c in band_of)
    return {"n_cells": len(cells), "n_banded": n_banded, "n_unbanded": len(cells) - n_banded, "bands": hit,
            "z_min_um": min(zs) if zs else None, "z_max_um": max(zs) if zs else None}


def focus_spread_sentence(spread):
    """The warning for an all-cells export whose cells span two or more focal bands, or ``""``.

    Herb, 2026-10-20: warn, still export — at one focus some cells may be out of focus, and the band export is
    the way to collect them band by band. Nothing is said for one band, or when there is no spread to report."""
    if not spread or len(spread.get("bands") or ()) < 2 or spread.get("z_min_um") is None:
        return ""
    out = (f"These {spread['n_cells']} cells fall in {len(spread['bands'])} focal bands, set-Z "
           f"{spread['z_min_um']:+.1f} to {spread['z_max_um']:+.1f} µm; at one focus some may be out of focus. "
           f"Choose “Only the selected focal band” to export band by band.")
    if spread.get("n_unbanded"):
        out += f" {spread['n_unbanded']} of them are in no band."
    return out


def band_plan_snapshot(bands, band_cells, round_cell_ids, *, tolerance_um, z0_um,
                       coeffs=None, surface_kind=None):
    """A compact, JSON-native record of a round's focal-band geometry, for the round's acquisition_session.
    ``bands`` is the plan's Band list (each with ``index`` + ``set_z_um``); ``band_cells`` is
    ``{band_idx: [cell_id...]}`` from the plan; ``round_cell_ids`` is the set of cells THIS round measured.
    ``surface_kind`` names the fitted BF-pixel-frame focus model — ``"tps"`` (thin-plate-spline RBF) or
    ``"plane"`` — so the round's geometry is recorded HONESTLY for a methods section. ``coeffs`` are the
    plane's ``[a, b, c]`` when it is a plane (a spline has no closed-form coefficients, so ``coeffs`` is
    ``None`` for a ``"tps"`` — the surface is reproduced from the landmarks, not the snapshot). O(n_bands)
    — the per-cell Z lives in cell_collect_z, so this stores only counts + set-Z per band, not cell lists."""
    rc = {int(c) for c in (round_cell_ids or ())}
    out_bands = []
    for b in bands:
        cids = [int(c) for c in (band_cells or {}).get(int(b.index), [])]
        out_bands.append({"index": int(b.index), "set_z_um": float(b.set_z_um),
                          "n_round_cells": sum(1 for c in cids if c in rc)})
    snap = {
        "tolerance_um": float(tolerance_um),
        "band_width_um": 2.0 * float(tolerance_um),
        "z0_um": (None if z0_um is None else float(z0_um)),
        "n_bands": len(out_bands),
        "bands": out_bands,
    }
    if surface_kind is not None or coeffs is not None:
        snap["surface"] = {"frame": "bf_pixel",
                           "kind": (surface_kind or "plane")}
        if coeffs is not None:                       # a plane's [a,b,c]; a spline has none
            snap["surface"]["coeffs"] = [float(x) for x in coeffs]
    return snap


def snapshot_review_header(session_id, acq_date):
    """Header line naming the round whose stored geometry is being reviewed read-only. The round context
    lives here (once) rather than being repeated per row, so a reviewer can tell WHICH round's focal
    geometry the rows below belong to. Returns a single str."""
    _id = str(session_id) if session_id is not None else "?"
    _dt = f" ({acq_date})" if acq_date else ""
    return f"Reviewing round {_id}{_dt} — read-only"


def snapshot_review_rows(snapshot):
    """Read-only band-list rows reconstructed from a round's stored band-plan snapshot (for reviewing a
    completed round whose cells are no longer candidates). The round is named by snapshot_review_header
    above, so the rows themselves drop any "this round" phrasing (which is wrong during review — there is
    no active round) and just report each band's set-Z and how many cells that round collected. Returns
    list[str]."""
    rows = []
    for b in (snapshot or {}).get("bands", []):
        rows.append(f"#{int(b['index']):02d}  z {float(b['set_z_um']):+.1f} µm  "
                    f"{int(b.get('n_round_cells', 0))} cells collected")
    return rows


def collected_review_header(snapshot):
    """Header for the read-only band list rendered from a top-level ``collected_band_snapshot`` — the
    display-only band geometry a single-round or LEGACY well carries when it has no per-round
    ``AcquisitionSession`` (the multi-round path uses :func:`snapshot_review_header`). Kept OFF the
    acquisition-session path on purpose: attaching a session reclassifies the well as *committed*, which
    invalidates the day-0 calibration on reopen and makes the frozen-labels guard fatal on pre-existing
    orphan cells — neither is wanted just to correct what the band list shows.

    When the snapshot was RECONSTRUCTED (e.g. backfilled for a legacy well from its own incremental save
    history, where a z0 shift had renumbered the live recompute) this says so explicitly, with its source,
    so reconstructed geometry can NEVER be mistaken for geometry recorded live at collection time. Returns
    a single str."""
    snap = snapshot or {}
    if snap.get("reconstructed"):
        src = snap.get("reconstructed_from")
        return (f"Collected focal bands — RECONSTRUCTED"
                + (f" (from {src})" if src else "") + " — read-only")
    return "Collected focal bands — read-only"


def identify_collected_band(cell_ids, cell_band):
    """Which band a loaded result file belongs to. `cell_ids` = source_label ints
    found in the file; `cell_band` = {cell_id: band_idx} from the current plan.
    Returns (band_idx | None, n_matched, n_unmatched); band = the MODE band index
    over matched cells (robust to a few stragglers), None if nothing matches."""
    from collections import Counter
    matched = [cell_band[c] for c in cell_ids if c in cell_band]
    n_unmatched = sum(1 for c in cell_ids if c not in cell_band)
    if not matched:
        return None, 0, n_unmatched
    band = Counter(matched).most_common(1)[0][0]
    return int(band), len(matched), n_unmatched
