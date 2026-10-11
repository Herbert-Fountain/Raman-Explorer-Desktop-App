"""nucleus_confound.py — does a nuclear-vs-cytoplasm comparison measure the NUCLEUS,
or does it measure cell THICKNESS?

The Ask tab's "Nuclear vs Cytoplasm" template labels every acquired Raman point
nuclear or cytoplasmic against an aiSEGcell nucleus mask and runs a within-cell
paired test. On the well this module was written against, that comparison was
reproduced at ``r = +0.9996`` by a control that never loads the mask at all — it
simply calls each cell's sampler point 0 "nuclear" and the rest "cytoplasm".
``cell_sampling`` defines point 0 as the distance-transform peak, i.e. the cell's
THICKEST interior point. The template was measuring cell centre vs cell edge.

There are two independent defects, and only one of them is a segmentation problem:

1. **Mask adequacy.** A mask that finds 2% of a cell's area, misses a third of the
   cells entirely and puts half its pixels outside any cell is not finding nuclei.
   A better mask fixes this.

2. **Normalisation closure.** The point spectra are L2-normalised, so each spectrum
   states a COMPOSITION (shares of one unit of total signal), not an AMOUNT. Two
   regions that differ in how much cell is under the laser therefore differ in
   apparent composition even when their chemistry is identical: the constant,
   non-cellular part of the signal (substrate, background) makes up a larger share
   of the thin region's unit vector and a smaller share of the thick region's. A
   nucleus is thicker than the surrounding cytoplasm by construction, so **a
   perfect mask still yields a confounded comparison.** Better segmentation cannot
   fix this; only thickness-matched sampling, or reporting the un-normalised amount
   alongside the normalised composition, can.

Everything here is pure numpy/scipy on arrays the caller already has — no Qt, no
I/O — so the thresholds and the verdict are unit-testable away from the GUI.
:func:`assess` is the whole decision, and it takes a plain metrics dict.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

# --------------------------------------------------------------------------
# Thresholds.
#
# Each is justified from the well that motivated this module (2051 measured cells,
# 5330 acquired points, aiSEGcell nucleus mask). "would have passed at" states the
# value that would have let that session through, so the margin is explicit rather
# than implied. HARD thresholds refuse the run; SOFT ones let it run under a label.
# --------------------------------------------------------------------------

#: HARD. Pearson r between the difference spectrum the run would produce and the
#: difference spectrum of a MASK-FREE control (sampler point 0 vs points 1..n-1 on
#: the same paired cells). At r = 1 the mask contributes nothing and the result is
#: a geometric artifact wearing a biological label. 0.90 leaves 19% of the variance
#: for the mask to explain, which is already generous — a mask that genuinely
#: relocated the nuclear label away from the cell centre would sit far below it.
#: Measured: +0.9996. Would have passed at r < 0.90.
GEOMETRIC_CONTROL_R_MAX = 0.90

#: HARD. |Pearson r| ACROSS CELLS between each cell's log AMOUNT ratio (the
#: un-normalised CH-stretch band area of its nuclear points over its cytoplasm
#: points) and its mean paired difference over the CH window of the L2-NORMALISED
#: spectra. This is the confound stated as a mechanism: an amount, measured before
#: normalisation, must not predict a composition, measured after it. When it does,
#: the "composition difference" IS the amount difference re-expressed. 0.50 is a
#: quarter of the variance — far outside sampling noise at tens of cells.
#: Measured: +0.67. Would have passed at |r| < 0.50.
AMOUNT_COUPLING_R_MAX = 0.50

#: HARD, and inseparable from the one above: the coupling must be large AND not
#: chance. A correlation over n cells has sd ~ 1/sqrt(n-1), so at 8 cells an |r| of
#: 0.6 between two independent noise series is unremarkable (p ~ 0.1) and gating on
#: magnitude alone would refuse small, perfectly clean wells. Both conditions must
#: hold. Measured on the motivating well: r = +0.66 over 270 cells, p ~ 1e-35.
AMOUNT_COUPLING_P_MAX = 0.01

#: REPORTED, NOT A GATE. Pearson r across cells between each cell's mean paired
#: difference over the fingerprint window and over the CH window. Strongly negative
#: on the motivating well (-0.87) and it is what first exposed the problem, but it
#: is necessary and NOT sufficient: L2 normalisation propagates ANY localised
#: fingerprint change into an opposite CH change, so one genuine, cell-varying
#: fingerprint band reproduces the same anticorrelation (verified in
#: test_nucleus_confound). Gating on it would refuse real biology, so it is printed
#: as corroboration and the block rests on AMOUNT_COUPLING_R_MAX, which cannot be
#: produced by a composition change at matched amount.
CLOSURE_R_REPORT_ONLY = -0.50

#: HARD. Ratio of the median un-normalised CH-stretch band area (an amount, not a
#: share) between the two labelled groups. This is the quantity L2 normalisation
#: divides out, so it is the size of the confound at its source.
#:
#: THIS IS THE ONLY NET FOR A *SYSTEMATIC* AMOUNT OFFSET. AMOUNT_COUPLING_R_MAX is a
#: correlation ACROSS cells and is blind by construction to a thickness difference that
#: is the same in every cell. So this threshold is set from the size of the artifact it
#: ADMITS, not from what feels close to matched -- the earlier justification ("well
#: beyond what thickness-matched sampling produces") was an assertion about sampling,
#: not a bound on the artifact, and 1.50 let through more than it stopped.
#:
#: On a two-component model of a 532 nm point spectrum (constant substrate + variable
#: cell content, L2-normalised), an amount ratio of 1.50x induces a spurious normalised
#: difference of max|delta| ~ 0.043 -- about 3x LARGER than a genuine 10% band change at
#: matched amount (~0.015). A demonstration at 1.40x passed every criterion and produced
#: max|delta| = 0.036. At 1.10x the induced artifact is ~0.011, comparable to a 7% real
#: change, which is the loosest value at which the artifact no longer dominates a
#: realistic effect. Re-derive on real spectra with net_band_area before trusting the
#: exact figure; the model dependence is real, but the DIRECTION of the correction is
#: not in doubt -- the pass condition must bound the thing the gate exists to stop.
#: Measured on the shipped session: 2.93x.
CH_AMOUNT_RATIO_MAX = 1.10

#: HARD. Median (nucleus pixels / cell pixels) over the segmented cells. A nucleus
#: occupies roughly 10-30% of a spread adherent cell's 2D footprint (a ~12 um
#: nucleus in a ~26 um cell is ~20%). A median below 10% means the mask is finding
#: sub-nuclear fragments, not nuclei. Measured: 2.2%. Would have passed at >= 10%.
MIN_NUCLEUS_AREA_FRACTION = 0.10

#: HARD. Fraction of nucleus-mask pixels that fall outside every segmented cell.
#: Nuclei are inside cells by definition; anything outside is a false positive or a
#: registration error. 25% is generous for boundary disagreement between two
#: independent segmentations. Measured: 46.5%. Would have passed at < 25%.
MAX_MASK_OUTSIDE_CELLS = 0.25

#: SOFT. Fraction of segmented cells with no nucleus pixel at all. Every viable
#: adherent cell has one nucleus, so a high value means the mask missed them; those
#: cells simply drop out of the paired test, which biases WHICH cells are analysed
#: without directly confounding the ones that remain. Measured: 33.5%.
WARN_ZERO_NUCLEUS_FRACTION = 0.20

#: SOFT. Below this many paired cells the sign-flip null is too coarse for the
#: corrections to resolve anything (2^n arrangements), and the confound statistics
#: above are themselves noisy.
WARN_MIN_PAIRED_CELLS = 20

#: SOFT. Fraction of cells whose sampler point count N could not be taken from the
#: session's recorded per-band ``band_npts`` and was inferred from the surviving
#: spectra instead. A wrong N moves every point except point 0 (measured on the
#: motivating well: 12.6 px median, 55 px p90, 200 px max ~= 72 um), which silently
#: relabels points against the mask.
WARN_UNRECORDED_NPTS_FRACTION = 0.20

#: Windows (cm^-1). The CH-stretch band is the cell-amount proxy: it is the
#: strongest cellular feature and is dominated by CH2/CH3 of lipid and protein, so
#: its area tracks how much cell sat under the laser. The fingerprint window is
#: everything the biological reading is normally drawn from.
CH_WINDOW = (2800.0, 3020.0)
FINGERPRINT_WINDOW = (400.0, 1800.0)
#: Half-width (cm^-1) of the flanks used for the local linear baseline under
#: :func:`net_band_area`.
BAND_BASELINE_PAD = 100.0

#: Below this many cells the mask-free geometric control is too noisy to compare a
#: difference spectrum against, and it is reported as undefined rather than passed.
MIN_CONTROL_CELLS = 5


# --------------------------------------------------------------------------
# Metrics (each independently testable)
# --------------------------------------------------------------------------
def net_band_area(spectra, wn, lo, hi, pad=BAND_BASELINE_PAD):
    """Area of a band above a LOCAL LINEAR baseline, per spectrum.

    ``spectra`` is (n, n_wn) (a 1-D spectrum is accepted and returns a scalar
    array of length 1); ``wn`` is the matching wavenumber axis. The baseline is the
    straight line through the mean intensity of the ``pad``-wide flank just below
    ``lo`` and the flank just above ``hi``, so the huge, spectrally-smooth
    fluorescence/offset pedestal of a raw Raman spectrum is removed without
    re-running a full baseline fit. On the motivating well this reproduced the
    arPLS-corrected CH integral at r = 0.999.

    Returns (n,) float; NaN where a flank is empty (the band sits at the edge of
    the recorded axis) so the caller can report "not evaluated" rather than a
    silently wrong amount.
    """
    X = np.atleast_2d(np.asarray(spectra, dtype=float))
    w = np.asarray(wn, dtype=float)
    inw = (w >= float(lo)) & (w <= float(hi))
    lo_f = (w >= float(lo) - float(pad)) & (w < float(lo))
    hi_f = (w > float(hi)) & (w <= float(hi) + float(pad))
    if not inw.any() or not lo_f.any() or not hi_f.any():
        return np.full(X.shape[0], np.nan)
    yl = X[:, lo_f].mean(1)
    yh = X[:, hi_f].mean(1)
    xl = float(w[lo_f].mean())
    xh = float(w[hi_f].mean())
    if xh == xl:
        return np.full(X.shape[0], np.nan)
    t = (w[inw] - xl) / (xh - xl)
    line = yl[:, None] + (yh - yl)[:, None] * t[None, :]
    return np.trapezoid(X[:, inw] - line, w[inw], axis=1)


def mask_adequacy(nucleus_mask, cell_labels, cell_ids):
    """Is the nucleus mask plausibly a set of nuclei?

    ``nucleus_mask`` (H, W) bool, ``cell_labels`` (H, W) int cell-footprint labels
    (0 = background), ``cell_ids`` the cells the analysis considers. Returns
    ``median_nucleus_area_fraction``, ``n_cells``, ``n_cells_zero_nucleus``,
    ``zero_nucleus_fraction`` and ``mask_outside_cells_fraction``. Any input
    missing -> every value ``None`` (reported as "not evaluated", never as a pass).
    """
    out = {"median_nucleus_area_fraction": None, "n_cells": None,
           "n_cells_zero_nucleus": None, "zero_nucleus_fraction": None,
           "mask_outside_cells_fraction": None}
    if nucleus_mask is None or cell_labels is None:
        return out
    mask = np.asarray(nucleus_mask, dtype=bool)
    lab = np.asarray(cell_labels)
    if mask.shape != lab.shape:
        return out
    ids = [int(c) for c in (cell_ids or [])]
    if ids:
        from scipy import ndimage as _ndi
        nuc_px = np.atleast_1d(np.asarray(_ndi.sum(mask, lab, ids), dtype=float))
        cell_px = np.atleast_1d(np.asarray(_ndi.sum(lab > 0, lab, ids), dtype=float))
        frac = nuc_px / np.maximum(cell_px, 1.0)
        out["median_nucleus_area_fraction"] = float(np.median(frac))
        out["n_cells"] = len(ids)
        out["n_cells_zero_nucleus"] = int((nuc_px == 0).sum())
        out["zero_nucleus_fraction"] = float((nuc_px == 0).mean())
    total = float(mask.sum())
    if total > 0:
        # Row-chunked so this never materialises a second full-frame boolean of a
        # 190-megapixel mosaic just to count an intersection.
        inside = 0
        for y0 in range(0, mask.shape[0], 2048):
            sl = slice(y0, y0 + 2048)
            inside += int(np.count_nonzero(mask[sl] & (lab[sl] > 0)))
        out["mask_outside_cells_fraction"] = float(1.0 - inside / total)
    return out


def geometric_control_labels(point_spectra, cell_ids=None):
    """The MASK-FREE control labelling: sampler point 0 -> "nuclear", every other
    point -> "cytoplasm". ``cell_sampling`` places point 0 at the distance-transform
    peak, so this is "cell centre vs everywhere else" and knows nothing about nuclei.
    Restricted to ``cell_ids`` when given, so the control runs on exactly the cells
    the real comparison paired."""
    keep = None if cell_ids is None else {int(c) for c in cell_ids}
    return {(int(c), int(s)): ("nuclear" if int(s) == 0 else "cytoplasm")
            for c, subs in (point_spectra or {}).items()
            if keep is None or int(c) in keep
            for s in subs}


def delta_correlation(delta_a, delta_b):
    """Pearson r between two difference spectra, or None if either is degenerate."""
    a = np.asarray(delta_a, dtype=float).ravel()
    b = np.asarray(delta_b, dtype=float).ravel()
    if a.size < 3 or a.size != b.size:
        return None
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 3:
        return None
    a, b = a[ok], b[ok]
    if a.std() == 0 or b.std() == 0:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def closure_correlation(deltas, wn, fingerprint=FINGERPRINT_WINDOW, ch=CH_WINDOW):
    """The closure signature: correlation ACROSS CELLS between each cell's mean
    paired difference in the fingerprint window and in the CH-stretch window.

    ``deltas`` is (n_cells, n_wn) per-cell (nuclear - cytoplasm) differences of the
    L2-NORMALISED spectra; ``wn`` the matching axis. Strongly negative = the two
    regions differ mostly in how much total signal they gave, and normalisation has
    turned that into an apparent composition difference. Returns None when either
    window is absent from ``wn`` or there are too few cells.
    """
    d = np.asarray(deltas, dtype=float)
    w = np.asarray(wn, dtype=float)
    if d.ndim != 2 or d.shape[0] < 3 or d.shape[1] != w.size:
        return None
    fp = (w >= fingerprint[0]) & (w <= fingerprint[1])
    chm = (w >= ch[0]) & (w <= ch[1])
    if not fp.any() or not chm.any():
        return None
    return delta_correlation(d[:, fp].mean(1), d[:, chm].mean(1))


def amount_coupling(point_spectra_raw, wn_raw, labels, deltas, cell_ids, wn,
                    band=CH_WINDOW):
    """Does a cell's un-normalised AMOUNT ratio predict its normalised COMPOSITION
    difference?

    For every paired cell: ``log(median CH band area of its nuclear points / median
    of its cytoplasm points)`` — measured before normalisation — against that same
    cell's mean paired Δ over the CH window of the L2-normalised spectra. Pearson r
    across cells. A composition difference measured at matched amount cannot produce
    this correlation; normalisation closure produces it by construction.

    Returns (r or None, n_cells_used). ``deltas`` rows must align to ``cell_ids``.
    """
    d = np.asarray(deltas, dtype=float)
    w = np.asarray(wn, dtype=float)
    if (not point_spectra_raw) or wn_raw is None or d.ndim != 2 or d.shape[1] != w.size:
        return None, 0
    chm = (w >= band[0]) & (w <= band[1])
    if not chm.any():
        return None, 0
    lr, dv = [], []
    for row, cid in zip(d, [int(c) for c in cell_ids]):
        subs = (point_spectra_raw or {}).get(cid)
        if not subs:
            continue
        nuc, cyt = [], []
        for s, spec in subs.items():
            lab = (labels or {}).get((cid, int(s)))
            if lab == "nuclear":
                nuc.append(np.asarray(spec, dtype=float))
            elif lab == "cytoplasm":
                cyt.append(np.asarray(spec, dtype=float))
        if not nuc or not cyt:
            continue
        an = net_band_area(np.vstack(nuc), wn_raw, band[0], band[1])
        ac = net_band_area(np.vstack(cyt), wn_raw, band[0], band[1])
        an, ac = float(np.median(an)), float(np.median(ac))
        if not (np.isfinite(an) and np.isfinite(ac)) or an <= 0 or ac <= 0:
            continue
        lr.append(np.log(an / ac))
        dv.append(float(row[chm].mean()))
    if len(lr) < MIN_CONTROL_CELLS:
        return None, len(lr)
    return delta_correlation(lr, dv), len(lr)


def correlation_p(r, n):
    """Two-sided p for a Pearson r over n pairs (the usual t transform). None when
    undefined. Used to stop a small, clean well being refused for a correlation that
    is entirely ordinary at its sample size."""
    if r is None or n is None or n < 3:
        return None
    r = float(r)
    if abs(r) >= 1.0:
        return 0.0
    from scipy import stats as _st
    t = abs(r) * np.sqrt((n - 2) / (1.0 - r * r))
    return float(2.0 * _st.t.sf(t, n - 2))


def amount_ratio(point_spectra_raw, wn_raw, labels, cell_ids=None, band=CH_WINDOW):
    """How much more total Raman signal did one labelled group give than the other?

    ``point_spectra_raw`` is ``{cell_id: {sub: raw spectrum}}`` on the ``wn_raw``
    axis (background-subtracted, NOT normalised — the amount L2 divides out).
    ``labels`` is ``{(cell_id, sub): 'nuclear'|'cytoplasm'}``. Restricted to
    ``cell_ids`` when given. The statistic is the ratio of MEDIAN net band areas —
    median, not mean, because the raw arm is not despiked and a single cosmic ray
    can dominate a mean band area.

    Returns ``ratio`` (nuclear/cytoplasm), the two medians and the two point counts;
    ``ratio`` is None when either group is empty, the band is off the axis, or the
    cytoplasm median is not positive.
    """
    out = {"ch_amount_ratio": None, "ch_amount_nuclear": None,
           "ch_amount_cytoplasm": None, "n_amount_nuclear": 0, "n_amount_cytoplasm": 0}
    if not point_spectra_raw or wn_raw is None:
        return out
    keep = None if cell_ids is None else {int(c) for c in cell_ids}
    rows, tags = [], []
    for c, subs in point_spectra_raw.items():
        if keep is not None and int(c) not in keep:
            continue
        for s, spec in subs.items():
            lab = (labels or {}).get((int(c), int(s)))
            if lab in ("nuclear", "cytoplasm"):
                rows.append(np.asarray(spec, dtype=float))
                tags.append(lab)
    if not rows:
        return out
    areas = net_band_area(np.vstack(rows), wn_raw, band[0], band[1])
    tags = np.asarray(tags)
    nuc = areas[(tags == "nuclear") & np.isfinite(areas)]
    cyt = areas[(tags == "cytoplasm") & np.isfinite(areas)]
    out["n_amount_nuclear"] = int(nuc.size)
    out["n_amount_cytoplasm"] = int(cyt.size)
    if nuc.size and cyt.size:
        mn, mc = float(np.median(nuc)), float(np.median(cyt))
        out["ch_amount_nuclear"] = mn
        out["ch_amount_cytoplasm"] = mc
        if mc > 0 and mn > 0:
            out["ch_amount_ratio"] = mn / mc
    return out


def sub0_share(labels, cell_ids=None):
    """Fraction of the points labelled "nuclear" that are sampler point 0, plus the
    counts behind it. With the radial sampling pattern (centre + spokes at ~70% of
    the way to the edge) a nucleus covering even a quarter of the cell contains only
    the centre point, so a high share is EXPECTED and is reported to explain the
    geometric-control correlation — it is not itself a threshold."""
    keep = None if cell_ids is None else {int(c) for c in cell_ids}
    nuc = [(int(c), int(s)) for (c, s), v in (labels or {}).items()
           if v == "nuclear" and (keep is None or int(c) in keep)]
    n0 = sum(1 for _c, s in nuc if s == 0)
    return {"n_nuclear_points_used": len(nuc), "n_nuclear_points_sub0": n0,
            "sub0_share_of_nuclear": (float(n0) / len(nuc)) if nuc else None,
            "n_cells_with_nuclear_point": len({c for c, _s in nuc})}


# --------------------------------------------------------------------------
# Verdict
# --------------------------------------------------------------------------
@dataclass
class ConfoundReport:
    """The verdict plus every number behind it.

    ``verdict`` is ``"blocked"`` (a hard criterion tripped — the caller must not run
    or display the comparison), ``"warn"`` (runs, but the result may not be read as
    biology without the caveats) or ``"ok"``. ``blockers`` / ``warnings`` are
    finished sentences naming the measured value AND the threshold, so the reason
    survives being copied out of the app.
    """
    verdict: str = "ok"
    blockers: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    not_evaluated: list = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    @property
    def blocked(self):
        return self.verdict == "blocked"

    def to_dict(self):
        """JSON-native record for the saved session result."""
        return {"verdict": self.verdict, "blockers": list(self.blockers),
                "warnings": list(self.warnings), "notes": list(self.notes),
                "not_evaluated": list(self.not_evaluated),
                "metrics": {k: (None if v is None else
                                (float(v) if isinstance(v, (float, np.floating)) else
                                 int(v) if isinstance(v, (int, np.integer)) else v))
                            for k, v in self.metrics.items()}}


def _fmt(v, spec=".3g"):
    return "not evaluated" if v is None else format(float(v), spec)


def assess(metrics):
    """Turn a metrics dict into a :class:`ConfoundReport`. Pure: no arrays, no I/O.

    A criterion whose metric is None is NEVER treated as a pass — it is listed under
    ``not_evaluated`` so the absence is visible. That matters because the two
    cheapest checks to lose (the amount ratio needs raw spectra, the mask numbers
    need a cell label image) are the two that a caller is most likely not to have.
    """
    m = dict(metrics or {})
    rep = ConfoundReport(metrics=m)

    r_geo = m.get("geometric_control_r")
    if r_geo is None:
        rep.not_evaluated.append(
            "Mask-free geometric control: not evaluated (fewer than "
            f"{MIN_CONTROL_CELLS} cells contribute both a point 0 and another point).")
    elif r_geo >= GEOMETRIC_CONTROL_R_MAX:
        rep.blockers.append(
            f"The nucleus mask is not what produced this difference: r = {r_geo:+.4f} "
            f"(threshold < {GEOMETRIC_CONTROL_R_MAX:+.2f}) against a control that never "
            "loads the mask and simply calls each cell's sampler point 0 'nuclear'. "
            "cell_sampling places point 0 at the distance-transform peak, so this "
            "comparison is cell centre vs cell edge.")

    r_cpl = m.get("amount_coupling_r")
    if r_cpl is None:
        rep.not_evaluated.append(
            "Amount-to-composition coupling: not evaluated (no un-normalised per-point "
            "spectra, the CH-stretch band is outside a recorded axis, or fewer than "
            f"{MIN_CONTROL_CELLS} cells give both regions an amount).")
    else:
        p_cpl = m.get("amount_coupling_p")
        if (abs(r_cpl) >= AMOUNT_COUPLING_R_MAX
                and p_cpl is not None and p_cpl < AMOUNT_COUPLING_P_MAX):
            rep.blockers.append(
                f"Normalisation closure, not chemistry: how much MORE total signal a "
                f"cell's 'nuclear' points gave predicts that same cell's normalised "
                f"CH-band difference, r = {r_cpl:+.2f} across "
                f"{m.get('n_amount_coupling_cells')} cells, p = {p_cpl:.1e} "
                f"(thresholds |r| < {AMOUNT_COUPLING_R_MAX:.2f} or p >= "
                f"{AMOUNT_COUPLING_P_MAX:g}). An amount measured BEFORE normalisation "
                "cannot predict a composition measured after it unless the composition "
                "difference is the amount difference re-expressed.")

    r_clo = m.get("closure_r")
    if r_clo is not None and r_clo <= CLOSURE_R_REPORT_ONLY:
        rep.notes.append(
            f"Corroborating (not a threshold): across cells the fingerprint difference "
            f"runs opposite to the CH-stretch difference, r = {r_clo:+.2f}. Under L2 "
            "normalisation this also happens when ONE real fingerprint band varies "
            "cell to cell, so it is reported rather than gated on.")

    ratio = m.get("ch_amount_ratio")
    if ratio is None:
        rep.not_evaluated.append(
            "Signal-amount ratio: not evaluated (no un-normalised per-point spectra, "
            "or the CH-stretch band is outside the recorded axis).")
    else:
        worst = max(ratio, 1.0 / ratio) if ratio > 0 else None
        if worst is not None and worst >= CH_AMOUNT_RATIO_MAX:
            rep.blockers.append(
                f"The two groups are not thickness-matched: the un-normalised "
                f"CH-stretch band area is {ratio:.2f}x higher in the 'nuclear' points "
                f"(threshold {1.0 / CH_AMOUNT_RATIO_MAX:.2f}-{CH_AMOUNT_RATIO_MAX:.2f}x). "
                "The spectra are L2-normalised, so a difference in AMOUNT is reported "
                "as a difference in COMPOSITION.")

    afrac = m.get("median_nucleus_area_fraction")
    if afrac is None:
        rep.not_evaluated.append(
            "Mask adequacy: not evaluated (no cell label image alongside the mask).")
    elif afrac < MIN_NUCLEUS_AREA_FRACTION:
        rep.blockers.append(
            f"The mask is not finding nuclei: it covers a median {afrac:.1%} of each "
            f"cell's area (threshold >= {MIN_NUCLEUS_AREA_FRACTION:.0%}). A nucleus is "
            "roughly 10-30% of a spread adherent cell's footprint.")

    outside = m.get("mask_outside_cells_fraction")
    if outside is not None and outside >= MAX_MASK_OUTSIDE_CELLS:
        rep.blockers.append(
            f"{outside:.1%} of nucleus-mask pixels fall outside every segmented cell "
            f"(threshold < {MAX_MASK_OUTSIDE_CELLS:.0%}). Nuclei are inside cells; the "
            "rest is false positive or misregistration.")

    zero = m.get("zero_nucleus_fraction")
    if zero is not None and zero >= WARN_ZERO_NUCLEUS_FRACTION:
        rep.warnings.append(
            f"{zero:.1%} of segmented cells have no nucleus pixel at all "
            f"({m.get('n_cells_zero_nucleus')} of {m.get('n_cells')}; threshold < "
            f"{WARN_ZERO_NUCLEUS_FRACTION:.0%}). Those cells drop out of the paired "
            "test, so the analysed cells are a mask-selected subset.")

    npaired = m.get("n_paired_cells")
    if npaired is not None and npaired < WARN_MIN_PAIRED_CELLS:
        rep.warnings.append(
            f"Only {npaired} cells contribute both regions (threshold >= "
            f"{WARN_MIN_PAIRED_CELLS}). The sign-flip null has 2^{npaired} "
            "arrangements, and the confound statistics above are themselves noisy.")

    unrec = m.get("unrecorded_npts_fraction")
    if unrec is not None and unrec >= WARN_UNRECORDED_NPTS_FRACTION:
        rep.warnings.append(
            f"{unrec:.1%} of cells have no recorded points-per-cell for their focal "
            f"band (threshold < {WARN_UNRECORDED_NPTS_FRACTION:.0%}), so their point "
            "positions were inferred from the surviving spectra. A wrong count moves "
            "every point except point 0, which can relabel points against the mask.")

    share = m.get("sub0_share_of_nuclear")
    if share is not None:
        rep.notes.append(
            f"{share:.1%} of the points labelled 'nuclear' are the sampler's point 0 "
            f"({m.get('n_nuclear_points_sub0')} of {m.get('n_nuclear_points_used')}), "
            "the cell's thickest interior point. With the radial sampling pattern the "
            "spokes sit at ~70% of the way to the edge, so even a nucleus covering a "
            "quarter of the cell contains only the centre point — 'nuclear' and "
            "'centre' are close to the same label by construction.")

    # An unmeasurable criterion is NOT a pass. `not_evaluated` used to leave the verdict at
    # "ok", so an art carrying `point_spectra_raw = {}` -- a legacy or rehydrated session,
    # exactly what `session_probe.raw_availability` exists to detect -- printed "Confound
    # check passed" with the two closure criteria never measured. Those two are precisely
    # the ones that catch a thickness artifact, so their absence is the opposite of clean.
    # Everything downstream (the CONFOUNDED header, the READ WITH CAUTION note on the
    # chemistry, the persisted record) keys on `verdict != "ok"`, so this one line wires
    # the caveat through all of them.
    rep.verdict = ("blocked" if rep.blockers else
                   "warn" if (rep.warnings or rep.not_evaluated) else "ok")
    return rep


def region_confound_metrics(*, deltas, cell_ids, point_spectra, labels, wn,
                            nucleus_mask=None, cell_labels=None, all_cell_ids=None,
                            point_spectra_raw=None, wn_raw=None,
                            unrecorded_npts_fraction=None):
    """Every metric :func:`assess` reads, measured on the points a run is about to
    compare — not on the session as a whole.

    ``deltas`` / ``cell_ids`` come straight from
    ``nucleus_points.paired_cell_deltas``; ``labels`` from
    ``nucleus_points.label_points``. The geometric control is re-paired over the
    SAME ``cell_ids`` and the SAME spectra, so the only thing that differs between
    it and the real comparison is which points were called nuclear.
    """
    from raman.imaging import nucleus_points as _ncp

    d = np.asarray(deltas, dtype=float)
    ids = [int(c) for c in cell_ids]
    m = {"n_paired_cells": len(ids)}

    # --- the mask-free geometric control, on the same cells and spectra ---
    sub = {int(c): point_spectra[c] for c in point_spectra if int(c) in set(ids)}
    geo_labels = geometric_control_labels(sub)
    gdel, gids, _gc = _ncp.paired_cell_deltas(sub, geo_labels)
    m["n_geometric_control_cells"] = len(gids)
    m["geometric_control_r"] = (
        delta_correlation(d.mean(0), gdel.mean(0))
        if (d.size and len(gids) >= MIN_CONTROL_CELLS) else None)

    m["closure_r"] = closure_correlation(d, wn) if d.size else None
    r_cpl, n_cpl = amount_coupling(point_spectra_raw, wn_raw, labels, d, ids, wn)
    m["amount_coupling_r"], m["n_amount_coupling_cells"] = r_cpl, n_cpl
    m["amount_coupling_p"] = correlation_p(r_cpl, n_cpl)
    m.update(amount_ratio(point_spectra_raw, wn_raw, labels, ids))
    m.update(mask_adequacy(nucleus_mask, cell_labels,
                           all_cell_ids if all_cell_ids is not None else ids))
    m.update(sub0_share(labels, ids))
    m["unrecorded_npts_fraction"] = unrecorded_npts_fraction
    return m


def region_confound_report(**kwargs):
    """:func:`region_confound_metrics` followed by :func:`assess`."""
    return assess(region_confound_metrics(**kwargs))


@dataclass
class RegionComparison:
    """Everything a nuclear-vs-cytoplasm run needs, plus its verdict."""
    positions: dict = field(default_factory=dict)
    labels: dict = field(default_factory=dict)
    deltas: object = None
    cell_ids: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    pooled: tuple = ()
    report: ConfoundReport = field(default_factory=ConfoundReport)
    reconstruction: object = None

    @property
    def blocked(self):
        return self.report.blocked


def prepare_region_comparison(*, cells_by_id, point_spectra, nucleus_mask, wn,
                              sample_points=None, band_npts=None, cell_band=None,
                              default_npts=None, cell_labels=None,
                              point_spectra_raw=None, wn_raw=None, um_per_px=None):
    """The whole guarded data path in one pure call: recover point positions, label
    them against the mask, build the paired per-cell differences, and measure the
    confound on exactly those points.

    Deliberately free of Qt and of live application state so the caller can run it
    on a worker thread (it takes ~10 s on a 2000-cell well) and so the decision it
    produces is testable without a GUI. It does NOT run the statistical test — the
    caller does that only if the verdict permits.

    ``um_per_px`` is the scale in force, handed to the position replay because the export placed
    with it (see ``nucleus_points._replay_points``).
    """
    from raman.imaging import nucleus_points as _ncp

    rec = _ncp.reconstruct_point_positions_detailed(
        cells_by_id, point_spectra, sample_points=sample_points,
        band_npts=band_npts, cell_band=cell_band, default_npts=default_npts,
        um_per_px=um_per_px)
    # Each cell's points against its OWN nucleus (nucleus_link). Judged against the cells handed in: the
    # Ask panel hands the analysed (non-excluded) cells, so an excluded neighbour does not compete for a
    # nucleus it shares with a cell that has no stored record (one with a record is unaffected).
    labels = _ncp.label_points(rec.positions, nucleus_mask, cells=cells_by_id)
    deltas, cell_ids, counts = _ncp.paired_cell_deltas(point_spectra, labels)
    report = assess(region_confound_metrics(
        deltas=deltas, cell_ids=cell_ids, point_spectra=point_spectra, labels=labels,
        wn=wn, nucleus_mask=nucleus_mask, cell_labels=cell_labels,
        all_cell_ids=sorted(cells_by_id), point_spectra_raw=point_spectra_raw,
        wn_raw=wn_raw, unrecorded_npts_fraction=rec.unrecorded_npts_fraction))
    return RegionComparison(
        positions=rec.positions, labels=labels, deltas=deltas, cell_ids=cell_ids,
        counts=counts, pooled=_ncp.pooled_region_means(point_spectra, labels),
        report=report, reconstruction=rec)


# --------------------------------------------------------------------------
# Wording (shared by the panel and by anything else that reports a verdict)
# --------------------------------------------------------------------------
BLOCK_HEADLINE = ("Nuclear vs cytoplasm — NOT RUN. This comparison is not measuring "
                  "the nucleus.")

WARN_HEADLINE_PREFIX = "CONFOUNDED — "

#: Printed under every blocked verdict. The single most important sentence in this
#: module: it stops the reader concluding that re-segmenting is the fix.
DEEPER_POINT = (
    "A better nucleus mask would fix the segmentation lines above. It would NOT fix "
    "the geometric or closure lines: under L2 normalisation any two regions that "
    "differ in THICKNESS produce a composition-like difference, and a nucleus is "
    "thicker than the surrounding cytoplasm by construction. Mask quality and "
    "normalisation closure are two independent defects and only the first one is a "
    "segmentation problem. What this needs is thickness-matched sampling, or the "
    "un-normalised amount reported alongside the normalised composition.")


def report_lines(report):
    """The verdict as plain lines, newest reader first: what happened, then why,
    then what would and would not fix it. Used verbatim by the Ask panel and safe
    to print to a terminal."""
    out = []
    if report.blocked:
        out.append(BLOCK_HEADLINE)
        out.append("The test was not run: there is no result to save, plot or interpret.")
        out.append("")
        out.append("Measured on the exact points this run would have compared:")
        out.extend(f"  - {b}" for b in report.blockers)
    elif report.verdict == "warn":
        out.append("This comparison ran, but it carries caveats that change how it "
                   "may be read:")
        out.extend(f"  - {w}" for w in report.warnings)
    elif report.not_evaluated and not report.warnings:
        out.append(
            "Confound check INCOMPLETE — it passed every criterion it could measure. The "
            "criteria it could NOT measure are listed below and have not been ruled out. "
            "The amount and closure criteria are precisely the ones that catch a thickness "
            "artifact, so an unmeasured one is not a clean result.")
    else:
        m = report.metrics
        out.append(
            "Confound check passed: mask-free geometric control r = "
            f"{_fmt(m.get('geometric_control_r'), '+.3f')}, un-normalised CH amount "
            f"ratio {_fmt(m.get('ch_amount_ratio'), '.2f')}"
            f"{'x' if m.get('ch_amount_ratio') is not None else ''}, amount-to-composition "
            f"coupling {_fmt(m.get('amount_coupling_r'), '+.2f')}, median "
            f"nucleus/cell area {_fmt(m.get('median_nucleus_area_fraction'), '.1%')}.")
    if report.blocked and report.warnings:
        out.append("")
        out.append("Also noted:")
        out.extend(f"  - {w}" for w in report.warnings)
    if report.notes:
        out.append("")
        out.extend(f"  - {n}" for n in report.notes)
    if report.not_evaluated:
        out.append("")
        out.append("Not evaluated (absence is not a pass):")
        out.extend(f"  - {n}" for n in report.not_evaluated)
    if report.verdict != "ok":
        out.append("")
        out.append(DEEPER_POINT)
    return out
