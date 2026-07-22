"""substrate_confound.py — is this embedding CHEMISTRY, or is it cell-versus-glass?

The Results "Clustering" tab draws PCA / UMAP / t-SNE over the L2-normalised per-cell
spectra and lets the user overlay K-means / HDBSCAN on the result. On the well this
module was written against, the first principal component of that matrix reproduces a
band-ratio measured on the RAW spectra — coverslip glass over cell material — at
Spearman rho = -0.977, the drawn 2-D neighbourhoods reproduce it at 0.995, and a
K-means-3 overlay explains 83% of its variance. The embedding is a beam-fill gradient:
it sorts cells by how much cell was in the laser spot. Nothing about it is chemical.

The evidence that the ~1097 and ~569 cm-1 bands are substrate rather than cellular is in
``docs/evidence/substrate-2026-07-21/`` (README.md and MEASURED-BLANK.md): FWHM 117.2-117.6
against a 13.8 cm-1 instrument response, measured on 645 off-cell area-scan pixels and 10
acquired blanks, with no CH stretch and no phenylalanine. That is what this module
assumes; it does not re-derive it. What it DOES do, every time, on the data a run is
about to embed, is:

1. **Validate the proxy before using it.** ``h(1097)`` is NOT pure glass — a real cellular
   phosphodiester band sits under the broad one. So the glass proxy is only accepted when
   the feature in this session still behaves like the measured substrate: broad (a
   molecular band cannot be), riding with its 569 cm-1 partner, and in the amplitude ratio
   the two measured substrates showed. Fail any of those and no proxy-based criterion may
   gate on it. Whether that reads as "not evaluated" or as a clean pass depends on WHY it
   failed — see "THE SUBSTRATE-FREE CASE" below; the one thing it never becomes is a
   confound verdict.
2. **Corroborate on a second, independent band.** The whole verdict is computed twice:
   once from 1097 (where PO2- could hide) and once from 569 (where it cannot). A hard
   criterion trips only when BOTH agree, so "the 1097 band is partly cellular" cannot by
   itself produce a confound verdict.
3. **Look past PC1, but weight by what the plot actually shows.** Every retained component
   is tested, not just the first — on a different well the mixing axis need not be the
   leading one — plus a method-agnostic neighbourhood statistic that works for t-SNE and
   UMAP, where no single axis need correlate with anything. A contaminated component only
   withdraws the WHOLE plot when it is big enough to be what the reader is looking at
   (``COMPONENT_VARIANCE_MIN``); a contaminated minority direction is reported as a note
   naming that component instead. Testing ten components with no weighting means a well with
   two real chemistries on PC1 and a little substrate on PC5 reads as "not chemistry", which
   is false — and a verdict that fires on wells like that is one nobody reads by the third well.

MECHANISM — and one thing this module used to say that our own measurement refutes. The
coverslip is optically semi-infinite under a dry objective: a cell sits ON the glass and
displaces none of it, and measured substrate transmission is NOT monotone in cell thickness
(``MEASURED-BLANK.md`` section 5). So the axis is not "how much glass was in the spot". It is
**how much CELL was in the spot**: the substrate contribution is there under every spectrum and
changes little, so what varies is the cell signal riding on top of it, and L2 normalisation
turns that balance into the largest direction in the matrix. Measured on the shipped session:
72% of the proxy's variance comes from the CH-stretch (cell-amount) denominator, and
rho(PC1, log h(CH)) = +0.766 against rho(PC1, log h(1097)) = -0.733. "Cell-versus-glass" is
the right name for the axis; "the glass varied" is the wrong story about why.

WHAT THE VERDICT DOES — AND NO LONGER DOES (2026-07-22). This module used to paint itself into
the Clustering tab: a red banner over the scatter, the offending axis renamed, the cluster
silhouette line contradicted, a red sub-caption burned into the exported perplexity GIF, and a
suffix welded onto every exported embedding column name. **All of that is gone.** It is a
measurement now, and nothing else: it computes a verdict that a caller may read, and it draws,
prints, exports and annotates nothing on its own.

The reason is not that the measurement was wrong — on the shipped session it is right, and the
evidence above still stands. It is that a permanent on-plot caveat is a claim about the
INSTRUMENT, and this instrument is not fixed. Kerr, Byrne & Hennelly (*Anal. Methods* 7,
5041-5052, 2015) measured cells on nine substrates at five excitation wavelengths: at 532 nm —
the only wavelength this project uses — glass scores 0.9822 against a CaF2 benchmark, marginally
the best non-CaF2 result at that wavelength and above IR-polished CaF2's 0.9817. Glass is
catastrophic at 785/830 nm, which is where its reputation comes from and which is not this
instrument. A caveat that says "this axis is glass" is therefore a statement about one well on
one coverslip, and painting it on every plot forever — including plots of a well acquired on a
different substrate — is a false statement, not a cautious one. The operator changes substrate;
the annotation would not.

THE SUBSTRATE-FREE CASE, which is what made that wrong rather than merely annoying. The proxy
validates by looking for the MEASURED glass signature (a ~117 cm-1 width at 1097, the 569 partner,
their 0.5 amplitude ratio). On a substrate that does not produce that signature the checks all
fail — and an earlier version read that failure as "could not verify" and emitted an amber
"do not read this plot as chemistry". That is exactly backwards: a well with no detectable
substrate is the GOOD case. :func:`glass_proxy` now separates the two, and the separation is
measured rather than assumed:

* **the signature is absent** — the bands were measured and are not there (h(1097) does not rise
  above its own local baseline while the CH stretch does; or the width says molecular; or 1097 and
  569 do not move together; or their ratio is not the substrate's). ``GlassProxy.absent`` is True,
  and :func:`assess` returns a clean, silent ``"ok"``.
* **the measurement could not be made** — no RAW arm, a mismatched axis, a window off the recorded
  range, a dead CH stretch, too few cells. ``GlassProxy.absent`` stays False and the verdict is
  ``"caveat"``, which is honest but, since nothing is displayed or exported, is silent too.

"Absent" means the signature THIS module can recognise is absent. A different substrate with a
different Raman signature is invisible to it, and it says so as a note rather than pretending the
silence is a clean bill of health for a substrate it never measured.

Everything here is pure numpy/scipy/sklearn on arrays the caller already holds — no Qt, no
I/O. :func:`assess` is the whole decision and takes a plain metrics dict.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

# --------------------------------------------------------------------------
# Windows (cm^-1)
# --------------------------------------------------------------------------
#: The broad substrate band and the flanks its local linear baseline is anchored on.
#: Peak search is wide (1020-1180) because the measured peak wanders 1093.6-1097.6 between
#: cell populations, and the flanks avoid every strong cellular feature (the 1004 Phe line,
#: the 1200-1350 amide III region, 1450 CH2 deformation).
BAND_1097 = (1020.0, 1180.0)
FLANK_1097 = ((820.0, 900.0), (1380.0, 1460.0))

#: The substrate's Si-O-Si bending partner. Independent of 1097 in the one way that
#: matters: no cellular phosphodiester stretch can hide here, so a verdict corroborated on
#: this band is not a verdict about PO2-.
BAND_569 = (500.0, 650.0)
FLANK_569 = ((400.0, 450.0), (740.0, 780.0))

#: The CH stretch — the cell-amount denominator. Strongest genuinely cellular feature,
#: dominated by CH2/CH3 of lipid and protein, and measured at +0.33 counts off-cell against
#: 181.86 on-cell, i.e. the substrate contributes essentially nothing to it.
BAND_CH = (2850.0, 3000.0)
FLANK_CH = ((2600.0, 2750.0), (3050.0, 3100.0))

#: The two windows whose share of the L2 norm is measured. These are the bands themselves,
#: not the wider search windows: what is being asked is how much of the vector every
#: distance is computed from is substrate.
SUBSTRATE_WINDOWS = ((1050.0, 1150.0), (500.0, 650.0))

# --------------------------------------------------------------------------
# Thresholds. Every one names the value MEASURED on the shipped session and the
# value that would have let that session through.
# --------------------------------------------------------------------------
#: HARD. |Spearman| between a retained component's scores and the glass proxy, taken as the
#: SMALLER of the two independent proxies (1097-based and 569-based) so a partly-cellular
#: 1097 band cannot trip it alone. At 0.50 the component and the proxy share a quarter of
#: their rank variance: the coordinate is then still majority something else, and a
#: confound of that size is a caveat rather than a redefinition of the axis. It is
#: deliberately the same bar ``nucleus_confound.AMOUNT_COUPLING_R_MAX`` sets, because it is
#: the same claim — a quantity measured BEFORE normalisation must not predict a coordinate
#: computed after it.
#: Measured on the shipped session: PC1 = -0.977 (1097 proxy) and -0.971 (569 proxy).
#: Would have passed at |r| < 0.50.
COMPONENT_PROXY_R_MAX = 0.50

#: HARD, and it gates the HEADLINE rather than the measurement. Share of the RETAINED variance a
#: component must carry before ITS contamination is allowed to withdraw the whole plot. Every
#: component is still tested and every tripping one is still reported and still renames its axis —
#: this decides only whether the verdict is "this embedding is not chemistry" or "this axis is not
#: chemistry".
#:
#: Why it has to exist: without it the criterion scans all 10 retained components unweighted, so a
#: well with two genuinely separated chemistries on PC1 (AUC 1.000, 57.5% of the variance) and a
#: little substrate on PC2 (7.7%) — or on PC5 (0.275%) — is declared "NOT CHEMISTRY" in full. That
#: is false about the picture the reader is looking at, and a red banner that fires on wells like
#: that is one nobody reads by the third well.
#:
#: 0.25 = a component that is a minority direction of the embedding. Measured: the shipped session's
#: PC1 carries 0.834 of the retained variance (79.1% of the total) and is far above it; the two
#: reproduced false alarms sit at 0.116 and 0.003.
COMPONENT_VARIANCE_MIN = 0.25

#: HARD, and inseparable from the one above. A Spearman over n cells has sd ~ 1/sqrt(n-1),
#: so at 20 cells an |r| of 0.5 between two independent noise series is unremarkable.
#: Magnitude alone would refuse small, clean wells. Measured: p < 1e-300.
COMPONENT_PROXY_P_MAX = 0.01

#: HARD. The method-agnostic statistic: Spearman between each cell's glass proxy and the
#: MEAN proxy of its ``NEIGHBOUR_K`` nearest neighbours in the 2-D coordinates actually
#: drawn. It asks the only question a reader of a t-SNE plot asks — "do points near each
#: other resemble each other?" — of the cell-to-glass balance rather than of chemistry, and it
#: works where no axis is interpretable. Its null is not a guess: permuting the proxy on
#: this session gives 0.037 (PCA) and 0.011 (t-SNE), so 0.60 sits ~16 sd above chance while
#: still leaving r^2 = 0.36 of tolerance for genuine, mild structure. The comparison is ONE-SIDED
#: (>= , not |.|) on purpose: only positive autocorrelation means "near each other = same glass
#: fraction", and the leave-one-out construction pushes the statistic NEGATIVE on small datasets,
#: which must never read as a confound.
#: Measured: 0.995 (PCA PC1-2) and 0.996 (t-SNE). Would have passed at < 0.60.
NEIGHBOURHOOD_R_MAX = 0.60

#: HARD, and the one that rides with an exported label. Epsilon-squared: the fraction of
#: the glass proxy's variance explained by cluster membership (Kruskal-Wallis, so it does
#: not assume normality and is not wrecked by the raw arm's cosmic-ray tail). Below 0.25
#: the clusters are majority not beam-fill bins. Measured: 0.828 for K-means-3 on the
#: PCA representation and 0.699 on the t-SNE coordinates, against -0.0009 for a permuted
#: proxy. Would have passed at < 0.25.
CLUSTER_PROXY_ETA2_MAX = 0.25

#: HARD. Median over cells of the share of the squared L2 norm falling in
#: ``SUBSTRATE_WINDOWS``. This is the confound at its source: PCA, t-SNE, UMAP and K-means
#: all consume Euclidean distance between unit vectors, so a window that owns most of the
#: norm owns most of every distance. The two windows are 54 of 668 retained channels =
#: 8.1%; a band that carries its channel share carries 8.1%. The ceiling is set from the
#: largest enrichment a legitimate band reaches in this same data — the CH stretch, 17.3%
#: of the norm over 6.4% of the axis, 2.7x — rounded up to 3.1x. Anything under it and the
#: substrate is not dominating the metric.
#: Measured: 0.575 (1050-1150 alone: 0.323; Amide I, for scale: 0.0009).
#: Would have passed at < 0.25.
#:
#: THIS ONE IS CONDITIONAL, TWICE OVER, and both conditions cost a red test.
#:
#: (a) CONDITIONAL ON THE PROXY. The criterion is WINDOW-based and blind to what is in the window:
#: a real, large cellular band at 1095 scores exactly like glass, and a synthetic well built to
#: have one put 45% of its norm in 1050-1150 and was duly declared "confounded" by an earlier
#: draft. So it may only be read as substrate once the proxy has validated these windows in THIS
#: session.
#:
#: (b) CONDITIONAL ON A COUPLING CRITERION ALSO FIRING. This number is a property of the COVERSLIP,
#: not of the embedding: it says how big the substrate bands are, and nothing whatever about
#: whether anything drawn is organised by them. On this instrument they are always big — 57.5-60%
#: in every well measured — so as a standalone hard criterion it fires on every well the proxy
#: validates, forever, which is a permanent red banner. It becomes a FINDING only alongside a
#: dominant contaminated component, a substrate-organised neighbourhood, or substrate-binned
#: clusters; alone it is a NOTE, saying the metric is dominated by the coverslip but that this
#: embedding is not sorted by it.
L2_SUBSTRATE_SHARE_MAX = 0.25

#: SOFT. Share of a component's squared loading mass in ``SUBSTRATE_WINDOWS``. Reported,
#: never gated on, and the reason is measured: PC1 — the component that IS the contamination
#: — puts only 0.186 of its loading there, because L2 closure spreads a substrate change
#: across the whole axis as a compensating tilt. PC3, far less coupled to the proxy, puts
#: 0.500. Loading mass is a hint about where a component looks, not about what it measures;
#: gating on it would miss the worst case and refuse innocent ones.
LOADING_SHARE_NOTE = 0.30

#: VALIDATION (hard, on the proxy itself). Pooled-mean FWHM of the 1097 band, cm^-1. The
#: instrument response measured on the Rayleigh line of the same acquisition is 13.8, and
#: the two measured substrates are 117.2 +- 1.3 and 117.6 +- 0.2. 60 is >4x the instrument
#: response and about half the measured substrate width: a band narrower than that is a
#: plausible molecular phosphodiester and this module must not call it glass.
#: Measured: 116.7. The proxy would have been REFUSED at FWHM < 60.
MIN_BAND_FWHM = 60.0

#: VALIDATION (hard). Spearman across cells between h(1097) and h(569). The measured
#: substrate carries both; if they no longer move together, the 1097 feature in this
#: session is not the one the evidence identified. Measured: +0.990. Refused at < 0.80.
PARTNER_BAND_R_MIN = 0.80

#: VALIDATION (hard). Median h(569)/h(1097). The two independently measured substrates give
#: 0.499 (10 acquired blanks) and 0.523 (645 off-cell area-scan pixels). The window is wide
#: on purpose: MEASURED-BLANK.md records the Si-O-Si bending region as the one part that did
#: NOT reproduce between those two acquisitions (peak differs by 3.8 cm^-1, FWHM by 4.1), so
#: a tight window would refuse a real substrate. Measured here: 0.511.
#: Refused outside 0.30-0.90.
PARTNER_RATIO_RANGE = (0.30, 0.90)

#: Neighbours used by the neighbourhood statistic. 15 is large enough that the mean is not
#: dominated by one neighbour and small enough to stay local in a 2000-cell embedding.
NEIGHBOUR_K = 15

#: SOFT. Below this many cells every correlation here is noisy and the neighbourhood
#: statistic has no room to be local.
WARN_MIN_CELLS = 20

#: Fraction of cells whose band heights are non-positive (so the log-ratio proxy is
#: undefined) above which the proxy is refused rather than computed on a biased subset.
#: Measured: 0 of 2035 for all three bands.
MAX_UNUSABLE_FRACTION = 0.50


# --------------------------------------------------------------------------
# Band metrics (model-free, local linear baseline)
# --------------------------------------------------------------------------
def _baseline(wn, X, lo_flank, hi_flank):
    """Straight line through the MEDIAN intensity of two flanking windows, per row.

    Median, not mean: the RAW arm is not despiked (see the raw-arm cosmic-spike note in
    ``analysis_ingest``), and one spike inside a flank would tilt the whole baseline.
    Returns (n, n_wn) or None when either flank is off the recorded axis.
    """
    w = np.asarray(wn, dtype=float)
    m1 = (w >= lo_flank[0]) & (w <= lo_flank[1])
    m2 = (w >= hi_flank[0]) & (w <= hi_flank[1])
    if not m1.any() or not m2.any():
        return None
    x1, x2 = float(np.median(w[m1])), float(np.median(w[m2]))
    if x2 == x1:
        return None
    y1 = np.median(X[:, m1], axis=1)
    y2 = np.median(X[:, m2], axis=1)
    slope = (y2 - y1) / (x2 - x1)
    return y1[:, None] + slope[:, None] * (w[None, :] - x1)


def band_height(spectra, wn, band, flanks):
    """Peak height of ``band`` above a local linear baseline, per spectrum.

    ``spectra`` is (n, n_wn) (a 1-D spectrum is accepted); ``band`` the (lo, hi) peak-search
    window; ``flanks`` the ((lo1, hi1), (lo2, hi2)) baseline anchors. Returns (n,) float, or
    None when the band or a flank is outside the recorded axis — the caller reports "not
    evaluated" rather than a silently wrong amount.
    """
    X = np.atleast_2d(np.asarray(spectra, dtype=float))
    w = np.asarray(wn, dtype=float)
    inw = (w >= float(band[0])) & (w <= float(band[1]))
    if not inw.any() or X.shape[1] != w.size:
        return None
    base = _baseline(w, X, flanks[0], flanks[1])
    if base is None:
        return None
    return (X - base)[:, inw].max(axis=1)


def band_fwhm(spectrum, wn, band, flanks):
    """Full width at half maximum of ``band`` in ONE spectrum (normally the pooled mean),
    by interpolated half-max crossings above the same local linear baseline.

    Returns (fwhm, peak_wn), either of which is None when the band is truncated at the edge
    of the search window — a truncated width must not be reported as a narrow one.
    """
    y = np.atleast_2d(np.asarray(spectrum, dtype=float))
    w = np.asarray(wn, dtype=float)
    if y.shape[0] != 1 or y.shape[1] != w.size:
        return None, None
    base = _baseline(w, y, flanks[0], flanks[1])
    if base is None:
        return None, None
    z = (y - base)[0]
    inw = (w >= float(band[0])) & (w <= float(band[1]))
    if inw.sum() < 3:
        return None, None
    ww, zz = w[inw], z[inw]
    i = int(np.argmax(zz))
    half = zz[i] / 2.0
    if not np.isfinite(half) or half <= 0:
        return None, None

    def _cross(order):
        prev = i
        for j in order:
            if zz[j] < half:
                if zz[prev] == zz[j]:
                    return float(ww[j])
                t = (zz[prev] - half) / (zz[prev] - zz[j])
                return float(ww[prev] + t * (ww[j] - ww[prev]))
            prev = j
        return None
    left = _cross(range(i - 1, -1, -1))
    right = _cross(range(i + 1, len(zz)))
    if left is None or right is None:
        return None, float(ww[i])
    return float(right - left), float(ww[i])


# --------------------------------------------------------------------------
# The glass proxy, and its validation
# --------------------------------------------------------------------------
@dataclass
class GlassProxy:
    """Two independent per-cell glass-fraction proxies plus the numbers that say whether
    they may be used at all.

    ``primary`` is log(h(1097)/h(CH)) and ``corroborating`` is log(h(569)/h(CH)) — the same
    quantity read off a band no cellular phosphodiester can occupy. ``valid`` is False when
    the 1097 feature in this session does not behave like the measured substrate, in which
    case both arrays are still returned (for reporting) but no criterion may gate on them.

    ``valid=False`` covers two situations that must not be confused, and keeping them apart is
    the whole point of the split below:

    * ``absent=True`` — the bands WERE measured and the measured substrate's signature is not in
      this session. A negative result, and the good case: nothing here is glass-confounded, and
      :func:`assess` returns a silent ``"ok"``.
    * ``absent=False`` — the checks could not be run at all (no RAW arm, an axis mismatch, a dead
      CH stretch, too few cells). Genuinely unknown, and reported as ``"caveat"``.

    ``reasons`` holds the could-not-measure sentences; ``absent_reasons`` holds the measured
    "this is not that substrate" ones. A proxy is only ``absent`` when ``reasons`` is empty —
    if any part of the check could not run, we do not get to call the answer negative.
    """
    primary: object = None
    corroborating: object = None
    usable: object = None          # (n,) bool — rows where both proxies are defined
    valid: bool = False
    absent: bool = False
    reasons: list = field(default_factory=list)
    absent_reasons: list = field(default_factory=list)
    metrics: dict = field(default_factory=dict)


def glass_proxy(spectra_raw, wn_raw):
    """Measure the glass proxy on the RAW spectra and decide whether it may be trusted.

    ``spectra_raw`` is (n_cells, n_wn) background-subtracted, PRE-normalisation counts —
    ``art["spectra_raw"]`` — on the ``wn_raw`` axis. It must be the raw arm: on the
    L2-normalised matrix the ratio is partly a function of the very closure under test.

    Validation, all measured on these spectra, none assumed:
      * the substrate bands RISE above their own local baseline at all — the first thing that is
        false on a substrate this module cannot see (see ``absent_reasons`` below);
      * the 1097 band is BROAD (``MIN_BAND_FWHM``) — a molecular band cannot be;
      * it moves with its 569 partner across cells (``PARTNER_BAND_R_MIN``);
      * their amplitude ratio matches the two measured substrates (``PARTNER_RATIO_RANGE``).

    Every failure is filed under ``absent_reasons`` (measured: the signature is not here — the
    good case) or ``reasons`` (could not measure — genuinely unknown). See :class:`GlassProxy`.
    """
    out = GlassProxy()
    if spectra_raw is None or wn_raw is None:
        out.reasons.append("no RAW per-cell spectra in this dataset")
        return out
    X = np.atleast_2d(np.asarray(spectra_raw, dtype=float))
    w = np.asarray(wn_raw, dtype=float)
    if X.ndim != 2 or X.shape[1] != w.size or X.shape[0] < 2:
        out.reasons.append("RAW spectra do not match the RAW wavenumber axis")
        return out
    h97 = band_height(X, w, BAND_1097, FLANK_1097)
    h57 = band_height(X, w, BAND_569, FLANK_569)
    hch = band_height(X, w, BAND_CH, FLANK_CH)
    if h97 is None or h57 is None or hch is None:
        out.reasons.append("the 1097, 569 or CH-stretch window is outside the recorded axis")
        return out

    def _pos(h):
        return float(np.mean(np.isfinite(h) & (h > 0)))

    usable = np.isfinite(h97) & np.isfinite(h57) & np.isfinite(hch)
    usable &= (h97 > 0) & (h57 > 0) & (hch > 0)
    out.usable = usable
    out.metrics["n_cells"] = int(X.shape[0])
    out.metrics["n_proxy_cells"] = int(usable.sum())
    out.metrics["unusable_fraction"] = float(1.0 - usable.mean())
    # Per band, not just the intersection. The intersection cannot tell "there is no substrate
    # band" from "these are not usable cell spectra", and those two need opposite verdicts.
    out.metrics["positive_fraction_1097"] = _pos(h97)
    out.metrics["positive_fraction_569"] = _pos(h57)
    out.metrics["positive_fraction_ch"] = _pos(hch)
    with np.errstate(divide="ignore", invalid="ignore"):
        out.primary = np.where(usable, np.log(np.maximum(h97, 1e-12) / np.maximum(hch, 1e-12)), np.nan)
        out.corroborating = np.where(usable, np.log(np.maximum(h57, 1e-12) / np.maximum(hch, 1e-12)), np.nan)

    mean_spec = X.mean(axis=0)
    fwhm, peak = band_fwhm(mean_spec, w, BAND_1097, FLANK_1097)
    out.metrics["band_1097_fwhm"] = fwhm
    out.metrics["band_1097_peak"] = peak
    # The pooled-mean height, kept because it is what disambiguates a None width. `band_fwhm`
    # returns None both when the band runs off the window edge (unmeasurable) and when there is no
    # band above the baseline at all (absent), and those are opposite answers.
    _mh = band_height(mean_spec, w, BAND_1097, FLANK_1097)
    out.metrics["band_1097_mean_height"] = None if _mh is None else float(_mh[0])
    if usable.sum() >= 3:
        from scipy import stats as _st
        out.metrics["partner_band_r"] = float(_st.spearmanr(h97[usable], h57[usable]).statistic)
        out.metrics["partner_band_ratio"] = float(np.median(h57[usable] / h97[usable]))
    else:
        out.metrics["partner_band_r"] = None
        out.metrics["partner_band_ratio"] = None
    # How much of the proxy's spread comes from the substrate band rather than from the
    # cell-amount denominator. Reported, not gated: the proxy is a MIXING ratio by design,
    # and both of its terms describe the same defect (how much cell was in the beam).
    if usable.sum() >= 3:
        vg = float(np.var(np.log(h97[usable])))
        vp = float(np.var(out.primary[usable]))
        out.metrics["numerator_variance_share"] = (vg / vp) if vp > 0 else None

    _min_pos = 1.0 - MAX_UNUSABLE_FRACTION
    p97, p57, pch = (out.metrics["positive_fraction_1097"], out.metrics["positive_fraction_569"],
                     out.metrics["positive_fraction_ch"])
    if pch < _min_pos:
        # The CH stretch is the strongest genuinely cellular feature there is. If it does not rise
        # above its own baseline in most cells, these are not usable cell spectra and nothing can
        # be concluded from them — including that the substrate is absent.
        out.reasons.append(
            f"the CH-stretch denominator is non-positive in {1.0 - pch:.0%} of cells (needs to be "
            f"positive in > {_min_pos:.0%}), so these spectra cannot carry a band ratio at all")
    elif min(p97, p57) < _min_pos:
        # THE substrate-free case, and the reason it is filed as a measured absence rather than as
        # a failure: the same cells give a good CH stretch, so the spectra are fine — there is
        # simply no substrate band rising above its own local baseline for the ratio to be about.
        out.absent_reasons.append(
            f"the substrate bands do not rise above their own local baseline: h(1097) is positive "
            f"in {p97:.0%} of cells and h(569) in {p57:.0%} (each needs > {_min_pos:.0%}), while "
            f"the CH stretch is positive in {pch:.0%} of the same cells. The spectra are fine; "
            "there is no substrate feature in them")
    elif out.metrics["unusable_fraction"] > MAX_UNUSABLE_FRACTION:
        out.reasons.append(
            f"{out.metrics['unusable_fraction']:.0%} of cells have a non-positive 1097, 569 or "
            f"CH band height (threshold <= {MAX_UNUSABLE_FRACTION:.0%}), so the ratio would be "
            "measured on a biased subset")
    mh = out.metrics.get("band_1097_mean_height")
    if fwhm is None and (mh is None or mh <= 0):
        out.absent_reasons.append(
            "no 1097 band rises above its local baseline in the pooled mean spectrum"
            + (f" (peak height {mh:+.3g} counts)" if mh is not None else "")
            + ", so there is no width to measure and no substrate feature to be confounded by")
    elif fwhm is None:
        out.reasons.append("the 1097 band width could not be measured (truncated at the window edge)")
    elif fwhm < MIN_BAND_FWHM:
        out.absent_reasons.append(
            f"the 1097 band is only {fwhm:.0f} cm-1 wide (threshold >= {MIN_BAND_FWHM:.0f}); at that "
            "width it is a plausible molecular phosphodiester band, not the 117 cm-1 substrate "
            "feature the evidence identified")
    r_p = out.metrics.get("partner_band_r")
    if r_p is None and out.absent_reasons:
        # THE case that made a permanent on-plot caveat wrong. The partner correlation is
        # undefined here because there is no band pair to correlate — `usable` is empty precisely
        # BECAUSE h(1097) never rises above its baseline. That is a consequence of the absence
        # already measured above, not an independent thing we failed to check, and filing it as
        # one is what turned "no substrate detected" into an amber warning on a clean well.
        pass
    elif r_p is None:
        out.reasons.append("too few cells to check the 1097/569 partner correlation")
    elif r_p < PARTNER_BAND_R_MIN:
        out.absent_reasons.append(
            f"the 1097 and 569 bands do not move together across cells (Spearman {r_p:+.2f}, "
            f"threshold >= {PARTNER_BAND_R_MIN:.2f}), so they are not one source")
    ratio = out.metrics.get("partner_band_ratio")
    if ratio is not None and not (PARTNER_RATIO_RANGE[0] <= ratio <= PARTNER_RATIO_RANGE[1]):
        out.absent_reasons.append(
            f"h(569)/h(1097) = {ratio:.2f} is outside the measured substrate's "
            f"{PARTNER_RATIO_RANGE[0]:.2f}-{PARTNER_RATIO_RANGE[1]:.2f} (blanks 0.50, off-cell "
            "area scan 0.52)")
    out.valid = not out.reasons and not out.absent_reasons
    # Only a check that RAN in full may return a negative. If any part of it could not be made,
    # the answer is "unknown", never "absent" — that is the one direction in which being wrong
    # here would put a clean-looking verdict on a well nobody actually checked.
    out.absent = bool(out.absent_reasons) and not out.reasons
    return out


# --------------------------------------------------------------------------
# Coupling metrics
# --------------------------------------------------------------------------
def _spearman(a, b):
    """Spearman rho + two-sided p over the rows finite in both, or (None, None)."""
    a = np.asarray(a, dtype=float).ravel()
    b = np.asarray(b, dtype=float).ravel()
    if a.size != b.size or a.size < 3:
        return None, None
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 3:
        return None, None
    from scipy import stats as _st
    res = _st.spearmanr(a[ok], b[ok])
    r = float(res.statistic)
    return (None, None) if not np.isfinite(r) else (r, float(res.pvalue))


def component_coupling(scores, proxy_primary, proxy_corroborating=None, variance_ratio=None):
    """Per-component |Spearman| against the glass proxy, on the components actually retained.

    ``scores`` is (n_cells, n_components) — the PCA scores the panel clusters on, not just
    the two it plots. Returns a list of dicts, one per component, each carrying ``r``
    (1097 proxy), ``r_corroborating`` (569 proxy), ``p`` and ``r_min`` = the smaller
    magnitude of the two SIGNED consistently. ``r_min`` is what :func:`assess` gates on, so
    a partly-cellular 1097 band cannot produce a verdict on its own.

    ``variance_ratio`` is the estimator's ``explained_variance_ratio_``. It adds
    ``variance_share`` — the component's share of the RETAINED variance, i.e. of the thing
    actually embedded, not of the 668-channel total — which is how much of the picture that
    component IS. ``None`` when the caller did not supply it, and a None share is treated by
    :func:`assess` as eligible for the headline: the house rule is that an unmeasured quantity
    is never a free pass, and here a free pass would silence a real confound.
    """
    S = np.atleast_2d(np.asarray(scores, dtype=float))
    if S.ndim != 2 or S.shape[0] < 3:
        return []
    shares = None
    if variance_ratio is not None:
        v = np.asarray(variance_ratio, dtype=float).ravel()
        tot = float(np.nansum(v))
        if v.size >= S.shape[1] and np.isfinite(tot) and tot > 0:
            shares = v[:S.shape[1]] / tot
    out = []
    for k in range(S.shape[1]):
        r, p = _spearman(S[:, k], proxy_primary)
        rc, pc = (None, None) if proxy_corroborating is None else _spearman(S[:, k], proxy_corroborating)
        r_min = None
        if r is not None:
            r_min = abs(r) if rc is None else min(abs(r), abs(rc))
        out.append({"component": k, "r": r, "p": p, "r_corroborating": rc,
                    "p_corroborating": pc, "r_min": r_min,
                    "variance_share": None if shares is None else float(shares[k])})
    return out


def loading_substrate_share(components, wn, windows=SUBSTRATE_WINDOWS):
    """Per-component share of squared loading mass inside the substrate windows.

    Returns a list of floats (None where a component is degenerate), or [] when the axis
    does not match. Reported only — see ``LOADING_SHARE_NOTE`` for why it is not a gate.
    """
    if components is None or wn is None:
        return []
    C = np.atleast_2d(np.asarray(components, dtype=float))
    w = np.asarray(wn, dtype=float)
    if C.shape[1] != w.size:
        return []
    m = np.zeros(w.size, dtype=bool)
    for lo, hi in windows:
        m |= (w >= lo) & (w <= hi)
    if not m.any():
        return []
    tot = (C ** 2).sum(axis=1)
    return [float((C[k, m] ** 2).sum() / tot[k]) if tot[k] > 0 else None for k in range(C.shape[0])]


def l2_substrate_share(spectra, wn, windows=SUBSTRATE_WINDOWS):
    """Median over cells of the share of the squared L2 norm inside the substrate windows,
    plus the window's share of the axis for scale.

    Measured on the matrix actually embedded (the preprocessed, L2-normalised one), because
    that is the vector every Euclidean distance in this tab is computed from.
    """
    out = {"l2_substrate_share": None, "l2_channel_share": None, "l2_share_by_window": {}}
    if spectra is None or wn is None:
        return out
    X = np.atleast_2d(np.asarray(spectra, dtype=float))
    w = np.asarray(wn, dtype=float)
    if X.shape[1] != w.size:
        return out
    sq = X ** 2
    tot = sq.sum(axis=1)
    ok = np.isfinite(tot) & (tot > 0)
    if not ok.any():
        return out
    m = np.zeros(w.size, dtype=bool)
    for lo, hi in windows:
        wm = (w >= lo) & (w <= hi)
        m |= wm
        if wm.any():
            out["l2_share_by_window"][f"{lo:.0f}-{hi:.0f}"] = float(
                np.median(sq[ok][:, wm].sum(axis=1) / tot[ok]))
    if not m.any():
        return out
    out["l2_substrate_share"] = float(np.median(sq[ok][:, m].sum(axis=1) / tot[ok]))
    out["l2_channel_share"] = float(m.sum() / w.size)
    return out


def neighbourhood_coupling(coords, proxy, k=NEIGHBOUR_K):
    """Does proximity in the DRAWN plot mean a similar cell-to-glass balance?

    Spearman between each cell's proxy and the mean proxy of its ``k`` nearest neighbours in
    ``coords``. Method-agnostic: it is the only one of these statistics that means the same
    thing for a t-SNE map, where no axis is interpretable and a linear correlation with a
    coordinate can be zero while the layout is entirely a beam-fill gradient.

    Returns (r, p, n_used) — (None, None, n) when there are too few finite rows.
    """
    if coords is None or proxy is None:
        return None, None, 0
    C = np.atleast_2d(np.asarray(coords, dtype=float))
    v = np.asarray(proxy, dtype=float).ravel()
    if C.ndim != 2 or C.shape[0] != v.size:
        return None, None, 0
    ok = np.isfinite(v) & np.isfinite(C).all(axis=1)
    n = int(ok.sum())
    if n < 12:
        return None, None, n
    from sklearn.neighbors import NearestNeighbors
    Cu, vu = C[ok], v[ok]
    # Shrink the neighbourhood on small datasets. At n = 20 a 15-neighbour mean is most of the
    # dataset, so it converges on the global mean and — being a leave-one-out mean — turns
    # NEGATIVELY correlated with the left-out value. That artifact is one-sided and the gate is
    # one-sided the other way, so it can never manufacture a confound; capping k at n/5 keeps the
    # statistic local enough to still detect one.
    kk = int(min(k, max(3, n // 5), n - 1))
    nn = NearestNeighbors(n_neighbors=kk + 1).fit(Cu)
    _d, idx = nn.kneighbors(Cu)
    r, p = _spearman(vu, vu[idx[:, 1:]].mean(axis=1))
    return r, p, n


def cluster_coupling(labels, proxy):
    """Do the cluster labels partition the cell-to-glass balance?

    Kruskal-Wallis epsilon-squared over the labelled cells (HDBSCAN's -1 noise label is
    excluded — it is not a cluster), plus the per-cluster median proxy so the direction is
    visible. Returns a dict; ``eta2`` is None when fewer than two clusters survive.
    """
    out = {"cluster_eta2": None, "cluster_p": None, "n_clusters": 0,
           "cluster_medians": {}, "n_clustered": 0}
    if labels is None or proxy is None:
        return out
    lab = np.asarray(labels).ravel()
    v = np.asarray(proxy, dtype=float).ravel()
    if lab.size != v.size:
        return out
    ok = np.isfinite(v) & (lab != -1)
    groups, meds = [], {}
    for u in np.unique(lab[ok]):
        g = v[ok & (lab == u)]
        meds[int(u)] = float(np.median(g)) if g.size else None
        if g.size > 1:
            groups.append(g)
    out["cluster_medians"] = meds
    out["n_clusters"] = len(groups)
    out["n_clustered"] = int(sum(g.size for g in groups))
    if len(groups) < 2:
        return out
    from scipy import stats as _st
    try:
        kr = _st.kruskal(*groups)
    except ValueError:
        return out                       # every value identical -> no partition to measure
    n = out["n_clustered"]
    if n > len(groups):
        out["cluster_eta2"] = float((float(kr.statistic) - len(groups) + 1) / (n - len(groups)))
    out["cluster_p"] = float(kr.pvalue)
    return out


# --------------------------------------------------------------------------
# Verdict
# --------------------------------------------------------------------------
@dataclass
class SubstrateReport:
    """The verdict plus every number behind it.

    ``verdict`` is ``"confounded"`` (the embedding is principally a cell-versus-glass
    mixing axis and must not be read as chemistry), ``"caveat"`` (a soft criterion tripped
    or something could not be measured) or ``"ok"``. It is NEVER "blocked": the plot is
    still drawn. ``findings`` are finished sentences naming the measured value AND the
    threshold, so the reason survives being copied out of the report.

    NOTHING here is displayed or exported automatically. The report is a return value: a caller
    that wants the verdict asks for it. See the module docstring for why the banner, the axis
    renaming, the GIF caption and the exported column suffix were all removed.
    """
    verdict: str = "ok"
    findings: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    not_evaluated: list = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    @property
    def confounded(self):
        return self.verdict == "confounded"

    @property
    def clean(self):
        return self.verdict == "ok"

    def to_dict(self):
        """JSON-native record, for a caller that wants to persist the verdict deliberately."""
        def _plain(v):
            if isinstance(v, (np.floating, float)):
                return None if not np.isfinite(float(v)) else float(v)
            if isinstance(v, (np.integer, int)):
                return int(v)
            if isinstance(v, dict):
                return {str(k): _plain(x) for k, x in v.items()}
            if isinstance(v, (list, tuple)):
                return [_plain(x) for x in v]
            return v
        return {"verdict": self.verdict, "findings": list(self.findings),
                "warnings": list(self.warnings), "notes": list(self.notes),
                "not_evaluated": list(self.not_evaluated),
                "metrics": _plain(self.metrics)}


def _worst_component(comps, min_variance_share=None):
    """The retained component most coupled to the proxy, by the corroborated |r|.

    With ``min_variance_share`` only components that carry at least that share of the retained
    variance are eligible — the "is this big enough to BE the plot?" filter behind
    ``COMPONENT_VARIANCE_MIN``. A component whose share was never measured stays eligible.
    """
    best = None
    for c in comps or []:
        if c.get("r_min") is None:
            continue
        if min_variance_share is not None and not _is_dominant(c, min_variance_share):
            continue
        if best is None or c["r_min"] > best["r_min"]:
            best = c
    return best


def _is_dominant(comp, min_variance_share=COMPONENT_VARIANCE_MIN):
    """Does this component carry enough of the embedding to speak for the whole plot?

    An unmeasured share (the caller passed no ``explained_variance_ratio``) counts as dominant:
    "we did not measure how big it is" must not become "so ignore it".
    """
    share = (comp or {}).get("variance_share")
    return share is None or float(share) >= float(min_variance_share)


def _component_trips(comp):
    """Is this component coupled to the proxy hard enough, and significantly enough, to count?"""
    return (comp.get("r_min") is not None and comp["r_min"] >= COMPONENT_PROXY_R_MAX
            and comp.get("p") is not None and comp["p"] < COMPONENT_PROXY_P_MAX)


def assess(metrics):
    """Turn a metrics dict into a :class:`SubstrateReport`. Pure: no arrays, no I/O.

    A criterion whose metric is None is NEVER a pass — it lands in ``not_evaluated`` and
    pushes the verdict to "caveat", because the two easiest checks to lose (everything
    proxy-based needs the RAW arm) are exactly the ones that catch the confound. A
    rehydrated art carrying no ``spectra_raw`` must not print "check passed".

    The ONE exception is ``substrate_absent``: there the proxy-based criteria are unevaluated
    because the thing they measure is not in the data, which is a negative result rather than a
    missing one. That returns a clean, silent "ok" — see the module docstring.
    """
    m = dict(metrics or {})
    rep = SubstrateReport(metrics=m)

    if m.get("substrate_absent"):
        # Measured, and the answer was no. Every proxy-based criterion below is inapplicable
        # rather than unevaluated, so none of them may push this to "caveat": an amber
        # "do not read this plot as chemistry" on a well with no detectable substrate is a
        # false alarm, and it is the false alarm that made a permanent on-plot caveat wrong.
        for why in (m.get("substrate_absent_reasons") or []):
            rep.notes.append(
                f"No substrate signature in this session — {why}. The substrate-confound "
                "criteria do not apply here. (This looks for the MEASURED coverslip-glass "
                "signature; a different substrate with a different Raman signature would be "
                "invisible to it, so this is 'no glass confound', not a survey of every "
                "substrate that could exist.)")
        rep.verdict = "ok"
        return rep

    if not m.get("proxy_valid"):
        for why in (m.get("proxy_invalid_reasons") or ["the glass proxy was not measured"]):
            rep.not_evaluated.append(
                f"Glass-fraction proxy not validated on this session — {why}. Every "
                "substrate-coupling criterion below is therefore unmeasured, NOT passed.")
    else:
        comps = m.get("components") or []
        worst = _worst_component(comps)
        if worst is None and not m.get("has_component_scores", bool(comps)):
            # t-SNE and UMAP have no linear components to test. That is not a missing check —
            # the neighbourhood statistic exists precisely to cover them — so it is a note, not a
            # "not evaluated" that would push every nonlinear tab to "caveat" forever.
            rep.notes.append(
                "This embedding has no linear components, so the per-component test does not "
                "apply; the verdict rests on the neighbourhood statistic and the substrate share "
                "of the L2 norm.")
        elif worst is None:
            rep.not_evaluated.append(
                "Component-to-proxy coupling: not evaluated (component scores were supplied but "
                "no component could be scored against the proxy).")
        else:
            # Every tripping component is reported. Only a DOMINANT one may speak for the plot:
            # withdrawing a picture whose visible structure is chemistry because a 0.3%-of-variance
            # direction carries the substrate is false, and false alarms are how the real one stops
            # being read. The rest are named as axis notes, and still rename their axes.
            tripped = [c for c in comps if _component_trips(c)]
            lead = _worst_component(tripped, COMPONENT_VARIANCE_MIN)
            if lead is not None:
                rep.findings.append(
                    f"Component {lead['component'] + 1} is the substrate, not chemistry: its scores "
                    f"track the glass/cell band ratio measured on the RAW spectra at Spearman "
                    f"{lead['r']:+.3f} (p = {lead['p']:.1e}), and {lead['r_corroborating']:+.3f} on "
                    "the independent 569 cm-1 substrate band where no cellular phosphodiester can "
                    f"hide (thresholds |rho| < {COMPONENT_PROXY_R_MAX:.2f} or p >= "
                    f"{COMPONENT_PROXY_P_MAX:g})"
                    + (f", and it carries {lead['variance_share']:.0%} of this embedding's variance "
                       f"(threshold < {COMPONENT_VARIANCE_MIN:.0%} would have made it an axis note)"
                       if lead.get("variance_share") is not None else "")
                    + ". A ratio measured BEFORE normalisation cannot predict a coordinate computed "
                    "after it unless the coordinate IS that ratio.")
            for c in tripped:
                if c is lead:
                    continue
                rep.notes.append(
                    f"Component {c['component'] + 1} tracks the glass/cell ratio at Spearman "
                    f"{c['r']:+.3f}"
                    + (f", but carries only {c['variance_share']:.1%} of this embedding's retained "
                       f"variance (a component speaks for the whole plot at "
                       f"{COMPONENT_VARIANCE_MIN:.0%})" if c.get("variance_share") is not None
                       else " on a component too small to define the plot")
                    + ". That axis is substrate; the picture as a whole is not withdrawn, and the "
                      "axis is labelled if it is drawn.")

        r_nb = m.get("neighbourhood_r")
        if r_nb is None:
            rep.not_evaluated.append(
                "Neighbourhood coupling: not evaluated (no drawn coordinates, or too few cells).")
        elif r_nb >= NEIGHBOURHOOD_R_MAX:
            rep.findings.append(
                f"Position in this plot is beam fill: a cell's glass/cell ratio matches the "
                f"mean of its {NEIGHBOUR_K} nearest neighbours here at Spearman {r_nb:+.3f} "
                f"(threshold < {NEIGHBOURHOOD_R_MAX:.2f}; permuting the proxy gives ~0.02). Points "
                "that sit together filled the laser spot to the same degree; they are not the same "
                "chemistry.")

        eta2 = m.get("cluster_eta2")
        if eta2 is not None and eta2 >= CLUSTER_PROXY_ETA2_MAX:
            meds = m.get("cluster_medians") or {}
            spread = ""
            vals = [v for v in meds.values() if v is not None]
            if len(vals) >= 2:
                spread = (f" Median glass/cell ratio runs {np.exp(min(vals)):.2f} to "
                          f"{np.exp(max(vals)):.2f}x across the clusters.")
            rep.findings.append(
                f"These clusters are beam-fill bins: cluster membership explains "
                f"{eta2:.0%} of the raw glass/cell ratio (epsilon-squared {eta2:.3f}, p = "
                f"{(m.get('cluster_p') or 0):.1e}; threshold < {CLUSTER_PROXY_ETA2_MAX:.2f})."
                + spread)

    # Two dependencies, both load-bearing (see L2_SUBSTRATE_SHARE_MAX):
    #  (a) the proxy must have validated these windows as substrate in THIS session — the criterion
    #      is window-based and a real, large cellular band at 1095 scores exactly like glass;
    #  (b) something about THIS embedding must also be substrate-organised. The share measures the
    #      coverslip, not the plot: it is 57-60% in every well this instrument produces, so on its
    #      own it would condemn every embedding forever, including the clean ones.
    coupling_fired = bool(rep.findings)      # the three criteria above are the only ones before this
    share = m.get("l2_substrate_share")
    ch = m.get("l2_channel_share")
    _windows = ("1050-1150 and 500-650 cm-1 carry a median {s:.0%} of each cell's squared L2 norm"
                + (" on {c:.0%} of the axis" if ch else ""))
    if share is None:
        rep.not_evaluated.append(
            "Substrate share of the L2 norm: not evaluated (no preprocessed matrix or axis).")
    elif share < L2_SUBSTRATE_SHARE_MAX:
        pass
    elif not m.get("proxy_valid"):
        rep.notes.append(
            _windows.format(s=share, c=ch)
            + ", which is where the substrate bands would be — but this session's 1097 feature did "
              "NOT validate as substrate, so this is a note about where the norm sits and not "
              "evidence of contamination.")
    elif coupling_fired:
        rep.findings.append(
            f"The substrate windows own the distance metric: 1050-1150 and 500-650 cm-1 carry a "
            f"median {share:.0%} of each cell's squared L2 norm"
            + (f" while being {ch:.0%} of the axis" if ch else "")
            + f" (threshold < {L2_SUBSTRATE_SHARE_MAX:.0%}). PCA, t-SNE, UMAP and K-means all "
              "consume Euclidean distance between these unit vectors, so most of every distance "
              "drawn here is substrate — which is the mechanism behind the coupling measured above.")
    else:
        rep.notes.append(
            _windows.format(s=share, c=ch)
            + f" (threshold {L2_SUBSTRATE_SHARE_MAX:.0%}), so most of every distance drawn here is "
              "substrate. On its own that is a property of this coverslip rather than of this "
              "embedding — it is true of every well measured on this instrument — and nothing "
              "here is sorted by it: no dominant component, neighbourhood or cluster criterion "
              "tripped. Reported, not a verdict.")

    n = m.get("n_proxy_cells")
    if n is not None and n < WARN_MIN_CELLS:
        rep.warnings.append(
            f"Only {n} cells carry a usable glass proxy (threshold >= {WARN_MIN_CELLS}); every "
            "correlation above is noisy at that size.")

    for c in (m.get("components") or []):
        sh = c.get("loading_substrate_share")
        if sh is not None and sh >= LOADING_SHARE_NOTE:
            rep.notes.append(
                f"Reported, not a threshold: component {c['component'] + 1} puts {sh:.0%} of its "
                "squared loading mass in the substrate windows. Loading mass is a weak indicator "
                "here — L2 closure spreads a substrate change across the whole axis, so the "
                "component that IS the contamination need not look like it.")

    nvs = m.get("numerator_variance_share")
    if nvs is not None:
        rep.notes.append(
            f"The proxy is a MIXING ratio: {nvs:.0%} of its variance comes from the substrate band "
            f"and {1.0 - nvs:.0%} from the CH-stretch denominator — how much CELL was in the spot. "
            "On the shipped session that split is 28/72, so the axis is driven mostly by the cell "
            "term. The coverslip is not being displaced (it is optically semi-infinite under a dry "
            "objective); it is simply always there, and what changes is how much cell sits on top "
            "of it. This does not weaken the verdict, but the axis is 'cell-versus-glass', not "
            "'the glass varied'.")

    rep.verdict = ("confounded" if rep.findings else
                   "caveat" if (rep.warnings or rep.not_evaluated) else "ok")
    return rep


def embedding_confound_metrics(*, spectra, wn, coords, spectra_raw=None, wn_raw=None,
                               components=None, scores=None, cluster_labels=None,
                               proxy=None, explained_variance_ratio=None):
    """Every metric :func:`assess` reads, measured on the cells a tab is about to draw.

    ``spectra`` / ``wn`` are the preprocessed matrix and axis being embedded; ``coords`` the
    2-D coordinates actually plotted; ``scores`` the full component representation the
    clustering runs on (PCA only — None for t-SNE/UMAP, where the neighbourhood statistic
    carries the verdict); ``components`` the PCA loadings; ``explained_variance_ratio`` the
    estimator's, which decides whether a contaminated component is big enough to speak for the
    whole plot (omit it and every component is treated as if it were); ``cluster_labels`` the
    current overlay labels or None. ``proxy`` lets a caller reuse a :class:`GlassProxy` already
    measured for this dataset instead of re-measuring per tab.

    Every array is indexed by the SAME rows in the same order — this function does not
    re-align anything, so a caller that filters rows must filter all of them together.
    """
    gp = proxy if proxy is not None else glass_proxy(spectra_raw, wn_raw)
    m = {"proxy_valid": bool(gp.valid),
         "proxy_invalid_reasons": list(gp.reasons),
         # "We looked and it is not there" vs "we could not look". `assess` turns the first into a
         # silent ok and the second into a caveat; collapsing them is what put an amber warning on
         # a well acquired on a substrate this proxy cannot see.
         "substrate_absent": bool(gp.absent),
         "substrate_absent_reasons": list(gp.absent_reasons),
         # Distinguishes "this embedding has no components" (t-SNE/UMAP — covered by the
         # neighbourhood statistic) from "components were supplied and none could be scored"
         # (a real gap). Collapsing the two would put every nonlinear tab in permanent caveat.
         "has_component_scores": scores is not None}
    m.update(gp.metrics)

    comps = []
    if gp.valid and scores is not None:
        comps = component_coupling(scores, gp.primary, gp.corroborating,
                                   variance_ratio=explained_variance_ratio)
        shares = loading_substrate_share(components, wn)
        for k, c in enumerate(comps):
            c["loading_substrate_share"] = shares[k] if k < len(shares) else None
    m["components"] = comps

    if gp.valid:
        r_nb, p_nb, n_nb = neighbourhood_coupling(coords, gp.primary)
        m["neighbourhood_r"], m["neighbourhood_p"], m["n_neighbourhood_cells"] = r_nb, p_nb, n_nb
        if cluster_labels is not None:
            m.update(cluster_coupling(cluster_labels, gp.primary))
    else:
        m["neighbourhood_r"] = m["neighbourhood_p"] = None
        m["n_neighbourhood_cells"] = 0

    m.update(l2_substrate_share(spectra, wn))
    return m

# --------------------------------------------------------------------------
# There is deliberately NO presentation layer below this line.
# --------------------------------------------------------------------------
# `banner_html`, `caption_line`, `cluster_verdict_html`, `banner_bullets`, `axis_notes`,
# `csv_column_suffix` and `STILL_VALID_USES` were removed on 2026-07-22. They painted the verdict
# into the Clustering tab (a red banner, a renamed axis, a contradicted silhouette line), burned it
# into the exported perplexity GIF, and welded a suffix onto every exported embedding column name.
#
# Two reasons, and the second is the load-bearing one:
#
#   1. The operator asked for it. A permanent on-plot caveat about coverslip glass is not a durable
#      statement about an instrument whose substrate can change, and at 532 nm glass is not the
#      problem its 785/830 nm reputation suggests (see the module docstring for the measurement).
#   2. It was WRONG on the case it most needed to be right about. On a substrate whose signature
#      this proxy cannot see, every proxy-based check fails, and the old code read that as
#      "unverified" and showed an amber warning. A well with no detectable substrate is the good
#      case; it now returns a silent `ok` (see `GlassProxy.absent` and `assess`).
#
# The MEASUREMENT is untouched and still exercised by the tests next door. A caller that wants the
# verdict calls `assess(embedding_confound_metrics(...))` and decides for itself what to do with
# it. If any of this is ever displayed again it must be something the operator asked for and can
# turn off — not a fixture of every plot.
