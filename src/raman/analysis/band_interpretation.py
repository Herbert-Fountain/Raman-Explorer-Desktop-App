"""band_interpretation.py — read a per-wavenumber test result as chemistry, not just as statistics.

The statistical panels answer *whether* two groups differ and *where* in the spectrum. This module
adds the third question the operator actually asks at the bench — *what is it?* — by grouping the
significant wavenumbers into SPECTRAL REGIONS and offering every curated literature assignment that
overlaps each one. It is deliberately Qt-free and numpy-only: everything the operator reads below the
plots is produced here, so the science is unit-tested offscreen and the panel only calls ``setText``.

**Two things are called different names on purpose.** A *spectral region* is a run of consecutive
significant wavenumbers — an output of the test, and on the raw amplitude arm it can be 800 cm⁻¹
wide. A *band* is a curated literature assignment. The two must never share a word: "covers 3% of
this band" is unreadable when both objects in the sentence are bands, and no spectroscopist will
accept an 800 cm⁻¹ "band". Nothing the operator reads calls a run a band.

Four decisions carry the scientific weight:

**Regions, not channels.** A significance mask over ~668 wavenumbers is unreadable as a list. Maximal
stretches of CONSECUTIVE significant wavenumbers are grouped into one *region*, reported by span,
point count, direction, and the location of the largest |effect| inside it. Non-significant channels
are NEVER bridged: a region's span is a span that was significant end to end. It is additionally
split where the wavenumber STEP between two adjacent indices is an outlier (``gap_factor`` × the axis
median), so a stitched/merged axis with a hole in it cannot be reported as one continuous
1000-2900 cm⁻¹ span.

**Every overlapping assignment, never a winner.** Bands are genuinely shared — 1450 cm⁻¹ is CH₂
deformation in lipid *and* protein; 2935 cm⁻¹ is protein *and* lipid. Naming one would be a claim
the literature does not support, so all overlapping rows are returned, ordered by confidence tier and
then by how far the assignment's reported centre sits from the region's largest change, with the tier
and the citation shown for each. They are deliberately NOT ordered by how much of the region a row's
``lo..hi`` covers: that range is the cross-study spread of the reported CENTRE, so ranking on it
would put the assignments the literature agrees about LEAST at the top of a list read top-down.

**Coverage gaps are stated, not hidden.** The curated table is 40 cited bands and has real holes —
including one between 1750 and 2840 cm⁻¹, which is the TABLE's gap and must not be confused with the
biological cell-silent region ``SILENT_REGION`` (~1800-2700 cm⁻¹), where untreated cells have
essentially no Raman-active modes at all. The two are reported differently: a gap in the table means
"unannotated rather than uninteresting", while significance inside the cell-silent region is more
likely an artefact than chemistry and says so. A region with no overlapping row is reported as
``NO_ASSIGNMENT_TEXT`` plus whichever of those explanations applies, and counted in the covered
fraction, because silently omitting it would read as "this region is uninteresting".

**It is interpretation, not measurement.** ``INTERPRETATION_CAVEAT`` is rendered under every result.
It honours the asset's own provenance caveats: Raman SHIFT is excitation-independent so literature
positions transfer to 532 nm while relative INTENSITIES do not (so nothing here presents a peak
height as a literature-backed amplitude), and ``lo_cm1..hi_cm1`` is the cross-study reporting spread
of the band CENTRE, not the intrinsic line width.

Direction is carried by the caller's own group names ("higher in nuclear" / "higher in cytoplasm"),
never "A"/"B", and is rendered with the same ▲/▼/● glyph + Okabe-Ito colour vocabulary as the plots
above it (imported from :mod:`raman.analysis.diff_display`, so the two can never drift apart).
"""
from __future__ import annotations

import html as _html
from dataclasses import dataclass

import numpy as np

from raman.analysis import diff_display as _dd
from raman.analysis.chem_priors import band_assignments as _ba

DIRECTION_UP = "up"
DIRECTION_DOWN = "down"
DIRECTION_UNCLEAR = "unclear"

#: Exact wording for a spectral region the curated table does not cover. A constant so the panel, the
#: tests and any future export all say the same thing. "Region" and not "band": a run of significant
#: wavenumbers can be hundreds of cm⁻¹ wide, and "band" is reserved here for a literature assignment.
NO_ASSIGNMENT_TEXT = "No curated assignment covers this spectral region."

#: Why a region inside the table's coverage carries no row: the table is a selection, not a survey.
GAP_TEXT = ("The curated table covers selected, well-established bands and has real gaps, so this "
            "region is unannotated rather than uninteresting.")

#: The biological cell-silent region. NOT the same thing as the curated table's own 1750-2840 cm⁻¹
#: hole: this is a property of the SAMPLE (untreated cells have essentially no Raman-active modes
#: between the last C=O/C=C stretches and the CH-stretch envelope), which is why a "significant"
#: result here is read as a warning rather than as a coverage gap.
SILENT_REGION = (1800.0, 2700.0)

SILENT_REGION_TEXT = (
    "This falls in the cell-silent region (~1800–2700 cm⁻¹): untreated cells have essentially no "
    "Raman-active modes here — the exceptions are deliberately introduced alkyne, nitrile or C–D "
    "labels. Unless this sample carries one, a significant change here is more likely a cosmic ray, "
    "a baseline-fit artefact or a detector feature than chemistry. Inspect the raw spectra of both "
    "groups at this shift before interpreting it.")

OUTSIDE_TABLE_TEXT = ("This lies outside the range the curated table covers, which is a different "
                      "fact from a gap inside it — there is no annotation here to miss.")

#: The standing caveat rendered under every interpretation (see the module docstring).
INTERPRETATION_CAVEAT = (
    "Interpretation, not measurement. These are cited literature band assignments keyed on Raman "
    "shift — the shift is excitation-independent, so the positions transfer to 532 nm, but relative "
    "intensities do not, and the listed range is the cross-study spread of the reported band centre, "
    "not the peak width. Overlapping assignments are common: several biomolecules can contribute to "
    "one band, so a match shows which vibrational modes are consistent with the shift. It does not "
    "establish which molecule changed. Source counts are counts of citing reviews, not of "
    "independent groups — two of the cited reviews share senior authorship.")

#: One-line hedge shown permanently at the top of the box (the standing caveat above is long, sits at
#: the bottom, and an operator who scrolls to his band of interest and stops never reaches it).
INTERPRETATION_LEDE = ("Band assignments are necessary, not sufficient: they say which modes could "
                       "produce a shift at this position, not which molecule changed.")

#: Marks a region that did NOT also reach significance in the raw co-primary arm.
RAW_DISAGREE_MARK = "‡"

#: At most this many regions are rendered; the rest are counted, never silently dropped. An FDR
#: result over ~668 channels can produce 40+ regions, which is not a thing anyone reads in a label.
MAX_RENDERED_RUNS = 12

# core before extended (see _rank).
_TIER_RANK = {"core": 0, "extended": 1}

# glyph + colour per direction, taken from the plot legend so the text below the plots reads with the
# same vocabulary as the dots above it.
#
# KNOWN, DELIBERATE cross-tab collision: these are Okabe-Ito hues, and the Band Assignments tab uses
# the SAME palette for BIOMOLECULE CLASS — vermillion is COLOR_DOWN here and CLASS_LIPID there,
# bluish green is COLOR_UP here and CLASS_NUCLEIC there. An operator who learned "vermillion = lipid"
# one tab over can meet a vermillion ▼ immediately above a list of lipid rows. Matching the dots on
# the plots DIRECTLY above this text wins locally — the two panels are read together and a third
# vocabulary would be worse — and the direction is also spelled out in words ("Higher in Live"), so
# the colour is never the only carrier. Do not recolour to dodge this without re-checking the plots.
_DIRECTION_STYLE = {
    DIRECTION_UP: (_dd.LEGEND[0][0], _dd.COLOR_UP),
    DIRECTION_DOWN: (_dd.LEGEND[1][0], _dd.COLOR_DOWN),
    DIRECTION_UNCLEAR: (_dd.LEGEND[2][0], _dd.COLOR_NS),
}


@dataclass(frozen=True)
class BandCandidate:
    """One curated assignment that overlaps a run, with how much of the run it covers."""
    assignment: object                 # a chem_priors.band_assignments.BandAssignment
    overlap_cm1: float                 # width of the intersection of the run and the band range
    overlap_fraction: float            # overlap / run width (1.0 for a single-wavenumber run)
    contains_peak: bool                # does the band range cover the run's largest-|effect| point

    @property
    def center_cm1(self):
        return float(self.assignment.center_cm1)

    @property
    def lo_cm1(self):
        return float(self.assignment.lo_cm1)

    @property
    def hi_cm1(self):
        return float(self.assignment.hi_cm1)

    @property
    def biomolecule(self):
        return str(self.assignment.biomolecule)

    @property
    def mode(self):
        return str(self.assignment.mode)

    @property
    def source(self):
        return str(self.assignment.source)

    @property
    def source_confidence(self):
        return str(self.assignment.source_confidence)

    @property
    def n_sources(self):
        return int(self.assignment.n_sources)


@dataclass(frozen=True)
class BandRun:
    """One contiguous stretch of significant wavenumbers — a *spectral region*, not "a band".

    Deliberately not called a band anywhere the operator can read: a run of significant channels can
    be 800 cm⁻¹ wide, and "band" has to keep meaning a literature assignment or the two are
    indistinguishable in a sentence like "covers 3% of this band"."""
    lo_cm1: float                      # low end of the span (always <= hi, whatever the axis order)
    hi_cm1: float
    n_points: int                      # significant wavenumbers in the run
    peak_cm1: float                    # where |effect| is largest inside the run
    peak_effect: float                 # the signed effect there (NaN if none was finite)
    direction: str                     # DIRECTION_UP / DIRECTION_DOWN / DIRECTION_UNCLEAR
    higher_in: str                     # the caller's group name; "" when the direction is unclear
    candidates: tuple = ()             # every overlapping assignment, ranked (see _rank)
    n_sig_raw: int = -1                # significant wavenumbers here in the RAW co-primary arm;
                                       # -1 when the caller has no comparable raw arm

    @property
    def covered(self):
        """True when the curated table has at least one assignment overlapping this region."""
        return bool(self.candidates)

    @property
    def disagrees_with_raw(self):
        """True when a raw co-primary arm WAS supplied and none of this region reached significance
        in it. ``False`` also covers "there is no raw arm" — a claim of disagreement needs evidence."""
        return self.n_sig_raw == 0


@dataclass(frozen=True)
class Interpretation:
    """The full reading of one test result: its regions, the coverage bookkeeping, and the
    provenance of the arm/correction the reading was taken FROM (see :func:`interpret`)."""
    runs: tuple
    n_sig: int
    n_tested: int
    positive_label: str
    negative_label: str
    arm_label: str = ""                # e.g. "Preprocessed arm" — WHICH co-primary arm was read
    correction_label: str = ""         # e.g. "Max-stat FWER"
    alpha: float = float("nan")
    arm_note: str = ""                 # one sentence on what the arm's units mean (caller-supplied:
                                       # only the panel knows whether its spectra are L2-normalised)
    peak_phrase: str = "largest change"  # what |effect| being largest MEANS for this caller. A
                                       # correlation's effect is Spearman ρ, and calling its extremum
                                       # "the largest change" would assert an intensity change the
                                       # test never measured.
    template_note: str = ""            # optional template-specific caution (e.g. DNA-vs-RNA)
    has_raw_arm: bool = False
    # Wavenumber envelope of the assignment table this reading was made against, so an uncovered
    # region can distinguish "a hole INSIDE the table" from "outside anything it covers" without the
    # renderer being handed the table a second time (two sources of that truth would drift).
    table_lo_cm1: float = float("nan")
    table_hi_cm1: float = float("nan")

    @property
    def n_runs(self):
        return len(self.runs)

    @property
    def n_runs_covered(self):
        return sum(1 for r in self.runs if r.covered)

    @property
    def n_runs_uncovered(self):
        return self.n_runs - self.n_runs_covered

    @property
    def n_sig_covered(self):
        """Significant WAVENUMBERS lying in a covered region. Reported alongside the region count
        because a 1-wavenumber region and a 29-wavenumber one are not equally informative, and a
        region-only fraction weights them the same."""
        return sum(int(r.n_points) for r in self.runs if r.covered)

    @property
    def covered_fraction(self):
        """Fraction of regions carrying at least one curated assignment (0.0 when there are none)."""
        return (self.n_runs_covered / self.n_runs) if self.n_runs else 0.0


def significant_runs(wn, sig, *, gap_factor: float = 3.0):
    """Maximal stretches of CONSECUTIVE significant wavenumbers, as index arrays.

    ``wn`` (n,) is the wavenumber axis and ``sig`` (n,) the significance mask from the selected
    correction. Two significant wavenumbers join the same run only when their indices are adjacent
    AND the wavenumber step between them is not an outlier — ``gap_factor`` times the axis' median
    absolute step. The second condition matters on a stitched or merged axis: adjacent indices there
    can straddle a hundreds-of-cm⁻¹ hole, and reporting that as one band would state a span that was
    never measured. Non-significant channels are never bridged.

    Raises ``ValueError`` when the two inputs differ in length."""
    wn = np.asarray(wn, dtype=float).reshape(-1)
    sig = np.asarray(sig, dtype=bool).reshape(-1)
    if wn.shape[0] != sig.shape[0]:
        raise ValueError(f"wn ({wn.shape[0]}) and sig ({sig.shape[0]}) must have the same length")
    idx = np.flatnonzero(sig)
    if idx.size == 0:
        return []
    steps = np.abs(np.diff(wn)) if wn.size > 1 else np.asarray([])
    finite_steps = steps[np.isfinite(steps)] if steps.size else steps
    median_step = float(np.median(finite_steps)) if finite_steps.size else 0.0
    max_step = gap_factor * median_step if median_step > 0 else np.inf
    runs = [[int(idx[0])]]
    for prev, cur in zip(idx[:-1], idx[1:]):
        jump = abs(float(wn[cur]) - float(wn[prev]))
        if int(cur) == int(prev) + 1 and jump <= max_step:
            runs[-1].append(int(cur))
        else:
            runs.append([int(cur)])
    return [np.asarray(r, dtype=int) for r in runs]


def _rank(candidate, peak_cm1):
    """Sort key: confidence tier first, then distance from the region's largest change.

    NOT by how much of the region the assignment's range covers. ``lo_cm1..hi_cm1`` is the cross-study
    spread of the reported CENTRE (epistemic), not the band's physical width, so a wide range means
    the literature agrees LESS about where the band sits — ranking on it would promote the least
    constrained assignments to the top of a list that is read top-down. Overlap is still reported per
    candidate, as a distance, never as a rank.

    ``contains_peak`` is only the third key, for the same reason: a wide range is likelier to bracket
    the peak simply BECAUSE it is wide, so leading with it would re-introduce the width bias in
    binary form. The last two terms only break ties and make the order deterministic."""
    a = candidate.assignment
    return (_TIER_RANK.get(str(a.source_confidence), len(_TIER_RANK)),
            abs(float(a.center_cm1) - peak_cm1),
            -int(candidate.contains_peak),
            float(a.center_cm1))


def candidates_for_span(lo_cm1, hi_cm1, peak_cm1, assignments):
    """EVERY assignment whose ``[lo_cm1, hi_cm1]`` range intersects the span, ranked by :func:`_rank`.

    Never collapses overlap to a single label — a shared band (1450 cm⁻¹ CH₂ deformation is lipid AND
    protein) legitimately returns several rows, and presenting one of them as the answer would be a
    claim the literature does not make. Endpoints are inclusive, so a single-wavenumber run still
    matches the band it sits in."""
    lo_cm1 = float(lo_cm1)
    hi_cm1 = float(hi_cm1)
    width = hi_cm1 - lo_cm1
    out = []
    for a in assignments or ():
        a_lo, a_hi = _ba.range_to_region(a)
        ov_lo = max(lo_cm1, a_lo)
        ov_hi = min(hi_cm1, a_hi)
        if ov_hi < ov_lo:
            continue
        overlap = float(ov_hi - ov_lo)
        out.append(BandCandidate(
            assignment=a, overlap_cm1=overlap,
            overlap_fraction=(overlap / width) if width > 0 else 1.0,
            contains_peak=bool(a_lo <= peak_cm1 <= a_hi)))
    out.sort(key=lambda c: _rank(c, peak_cm1))
    return tuple(out)


def _run_from_indices(indices, wn, effect, positive_label, negative_label, assignments,
                      sig_raw=None):
    vals = effect[indices]
    finite = np.isfinite(vals)
    if finite.any():
        # Largest |effect| among the finite values; ties take the first, matching ask_summary.
        local = int(np.flatnonzero(finite)[int(np.argmax(np.abs(vals[finite])))])
        peak_cm1 = float(wn[indices[local]])
        peak_effect = float(vals[local])
    else:
        # Unreachable from the real tests (significance needs a finite statistic), but a fabricated
        # direction would be a scientific claim invented by a display bug — so say nothing instead.
        peak_cm1 = float(np.min(wn[indices]))
        peak_effect = float("nan")
    if not np.isfinite(peak_effect) or peak_effect == 0.0:
        direction, higher_in = DIRECTION_UNCLEAR, ""
    elif peak_effect > 0:
        direction, higher_in = DIRECTION_UP, str(positive_label)
    else:
        direction, higher_in = DIRECTION_DOWN, str(negative_label)
    span = wn[indices]
    lo_cm1 = float(np.min(span))
    hi_cm1 = float(np.max(span))
    n_sig_raw = -1 if sig_raw is None else int(np.asarray(sig_raw, dtype=bool)[indices].sum())
    return BandRun(lo_cm1=lo_cm1, hi_cm1=hi_cm1, n_points=int(indices.size),
                   peak_cm1=peak_cm1, peak_effect=peak_effect, direction=direction,
                   higher_in=higher_in,
                   candidates=candidates_for_span(lo_cm1, hi_cm1, peak_cm1, assignments),
                   n_sig_raw=n_sig_raw)


def interpret(wn, effect, sig, *, positive_label, negative_label, assignments=None,
              gap_factor: float = 3.0, sig_raw=None, arm_label: str = "",
              correction_label: str = "", alpha=None, arm_note: str = "",
              template_note: str = "", peak_phrase: str = "largest change") -> Interpretation:
    """Read a per-wavenumber result as spectral regions with candidate assignments.

    ``wn`` (n,) is the tested wavenumber axis, ``effect`` (n,) the SIGNED per-wavenumber effect
    (``delta = mean_B − mean_A`` for a two-group compare, the paired mean difference for
    nuclear-vs-cytoplasm) and ``sig`` (n,) the significance mask of the selected correction.

    ``positive_label`` / ``negative_label`` are the caller's OWN group names, used verbatim: a region
    whose peak effect is positive is reported as higher in ``positive_label`` ("higher in nuclear"),
    negative as higher in ``negative_label``. They must match the sign convention of ``effect``.

    ``sig_raw`` (optional, same axis as ``sig``) is the significance mask of the RAW co-primary arm.
    These panels are deliberately co-primary, and a region significant only in the preprocessed arm
    is a composition/shape effect under L2 — a materially weaker claim than one significant in both.
    Pass it ONLY when the two arms are on the same wavenumber axis; the reading then marks the
    regions that did not also reach significance in raw. Omitting it says "not compared", not "agree".

    ``arm_label`` / ``correction_label`` / ``alpha`` / ``arm_note`` are display provenance: WHICH arm,
    correction and α produced ``sig``, and one caller-supplied sentence on what that arm's units mean
    (only the panel knows whether its spectra are L2-normalised). ``template_note`` is an optional
    template-specific caution rendered with the caveat.

    ``assignments`` defaults to the shipped curated table (:func:`band_assignments.load_band_assignments`);
    pass a list to test against a fixture, or to interpret against a filtered subset."""
    wn = np.asarray(wn, dtype=float).reshape(-1)
    effect = np.asarray(effect, dtype=float).reshape(-1)
    if effect.shape[0] != wn.shape[0]:
        raise ValueError(f"effect ({effect.shape[0]}) and wn ({wn.shape[0]}) must have the same length")
    if sig_raw is not None:
        sig_raw = np.asarray(sig_raw, dtype=bool).reshape(-1)
        if sig_raw.shape[0] != wn.shape[0]:
            raise ValueError(f"sig_raw ({sig_raw.shape[0]}) and wn ({wn.shape[0]}) must have the "
                             "same length — pass None when the two arms' axes differ")
    if assignments is None:
        assignments = _ba.load_band_assignments()
    runs = tuple(_run_from_indices(ix, wn, effect, positive_label, negative_label, assignments,
                                   sig_raw=sig_raw)
                 for ix in significant_runs(wn, sig, gap_factor=gap_factor))
    _spans = [_ba.range_to_region(a) for a in (assignments or ())]
    return Interpretation(runs=runs, n_sig=int(np.asarray(sig, dtype=bool).sum()),
                          n_tested=int(wn.shape[0]), positive_label=str(positive_label),
                          negative_label=str(negative_label), arm_label=str(arm_label),
                          correction_label=str(correction_label),
                          alpha=(float("nan") if alpha is None else float(alpha)),
                          arm_note=str(arm_note), template_note=str(template_note),
                          peak_phrase=str(peak_phrase or "largest change"),
                          has_raw_arm=sig_raw is not None,
                          table_lo_cm1=(min(s[0] for s in _spans) if _spans else float("nan")),
                          table_hi_cm1=(max(s[1] for s in _spans) if _spans else float("nan")))


# --- rendering ------------------------------------------------------------------------------

def _hex(rgb):
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def _plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _tier_text(tier):
    """'core' -> 'Core' for display; the stored key stays lowercase (it is matched against the asset)."""
    t = str(tier)
    return t[:1].upper() + t[1:]


def _candidate_html(c, peak_cm1, peak_phrase):
    """One curated assignment, as the operator reads it.

    Three things are deliberate here. (1) NO percentage: the old ``covers N% of this band`` did
    arithmetic on ``lo..hi``, which teaches the reader that the parenthesised range is the band's
    extent — the exact misreading the asset's provenance caveat L2 exists to prevent — and its
    meaning inverted between a region narrower than the assignment (always 100%) and one much wider
    (a few %). It is replaced by the distance from the region's largest change, which is what
    actually decides the reading and carries no width bias. (2) The bold weight is on the SHIFT and
    the vibrational MODE — what the measurement genuinely reports — and the biomolecule, a downstream
    attribution, sits behind the literal hedge "consistent with". (3) ``n_sources`` is rendered as
    "citing review(s)", not "corroborating sources": the asset's own caveat 4 records that two of the
    cited reviews share senior authorship, so a count of two is not two independent confirmations."""
    d = abs(c.center_cm1 - peak_cm1)
    near = (f" · reported centre {d:.0f} cm⁻¹ from the {peak_phrase}"
            if d >= 1.0 else f" · reported centre at the {peak_phrase}")
    return (
        "<li style='margin-bottom:3px;'>"
        f"<b>{c.center_cm1:g} cm⁻¹</b> · <b>{_html.escape(c.mode)}</b><br>"
        f"<span style='font-size:11px;'>consistent with {_html.escape(c.biomolecule)}<br>"
        f"{_tier_text(c.source_confidence)} confidence · reported at "
        f"{c.lo_cm1:g}–{c.hi_cm1:g} cm⁻¹ across studies (spread of the centre, not the band width) · "
        f"{_plural(c.n_sources, 'citing review')}, see {_html.escape(c.source)}{near}</span></li>")


def _uncovered_reason(run, table_lo, table_hi):
    """WHY this region carries no assignment — three different facts, never one generic sentence.

    A region in the biological cell-silent window is not an annotation gap at all: untreated cells
    have essentially no Raman-active modes between ~1800 and ~2700 cm⁻¹, so "unannotated rather than
    uninteresting" would invite an operator to interpret a cosmic ray. A region outside the table's
    own wavenumber envelope is a third case again — there is nothing there to have missed."""
    mid = 0.5 * (float(run.lo_cm1) + float(run.hi_cm1))
    if SILENT_REGION[0] <= mid <= SILENT_REGION[1]:
        return SILENT_REGION_TEXT
    if np.isfinite(table_lo) and np.isfinite(table_hi) and (
            run.hi_cm1 < table_lo or run.lo_cm1 > table_hi):
        return OUTSIDE_TABLE_TEXT
    return GAP_TEXT


def _run_html(run, table_lo, table_hi, peak_phrase):
    glyph, rgb = _DIRECTION_STYLE.get(run.direction, _DIRECTION_STYLE[DIRECTION_UNCLEAR])
    col = _hex(rgb)
    # The GLYPH carries the direction colour; the WORDS do not. Measured against the app's real
    # (light) panel background #efebe9 the two direction hues reach only 3.6:1 / 3.3:1 — fine for the
    # plot dots they were pinned for (graphical objects, 3:1 floor) but below the 4.5:1 text floor,
    # and "Higher in Dead" is the load-bearing phrase in this block. Setting the words in the
    # inherited palette colour fixes the contrast without pinning a second, theme-fragile constant.
    where = (f" · <b>Higher in {_html.escape(run.higher_in)}</b>"
             if run.higher_in else " · <b>Direction not available</b>")
    mark = (f" <b>{RAW_DISAGREE_MARK}</b>" if run.disagrees_with_raw else "")
    head = (f"<div style='padding:10px 0 1px 0; font-size:13px;'>"
            f"<span style='color:{col}; font-size:15px;'>{glyph}</span> "
            f"<b>{run.lo_cm1:.0f}–{run.hi_cm1:.0f} cm⁻¹</b>{where}{mark}"
            f"<span style='font-size:12px;'> — {_plural(run.n_points, 'wavenumber')}, "
            f"{peak_phrase} at {run.peak_cm1:.0f} cm⁻¹</span></div>")
    if not run.candidates:
        # Same <ul> wrapper and margins as a covered region: the uncovered case is often the most
        # interesting result, and as a bare <div> it ran straight into the next heading.
        return head + ("<ul style='margin-left:-18px;'><li style='margin-bottom:3px;'><i>"
                       + NO_ASSIGNMENT_TEXT + "</i> " + _uncovered_reason(run, table_lo, table_hi)
                       + "</li></ul>")
    return head + ("<ul style='margin-left:-18px;'>"
                   + "".join(_candidate_html(c, run.peak_cm1, peak_phrase)
                             for c in run.candidates) + "</ul>")


def _provenance_html(interp):
    """WHICH arm, correction and α this reading was taken from — the first line of the block.

    Group Stats and the Ask tab are deliberately co-primary (a raw and a preprocessed arm are plotted
    one above the other), and this block reads exactly ONE of them. Unlabelled, a region significant
    only in the preprocessed arm renders identically to one significant in both."""
    bits = []
    if interp.arm_label:
        bits.append(_html.escape(interp.arm_label))
    if interp.correction_label:
        _a = "" if not np.isfinite(interp.alpha) else f" @ α={interp.alpha:g}"
        bits.append(_html.escape(interp.correction_label) + _a)
    if not bits:
        return ""
    line = " · ".join(bits)
    return f"<div style='padding-bottom:2px;'><b>{line}</b></div>"


def _summary_html(interp):
    """How many wavenumbers, in how many regions, and how many of those the table reaches.

    "Fall within the reported centre-spread of" and not "have an assignment": overlapping a row's
    ``lo..hi`` is a statement about where the literature puts that band's CENTRE, not a property the
    region possesses. The significant-wavenumber count rides alongside the region count because a
    1-wavenumber region and a 29-wavenumber one are not equally informative."""
    # "0 of 1 region ... fall within" is wrong English; the verb follows the SUBJECT, which is
    # singular whenever the denominator is 1.
    covered_verb = "falls" if (interp.n_runs_covered == 1 or interp.n_runs == 1) else "fall"
    txt = (f"<b>{_plural(interp.n_sig, 'significant wavenumber')}</b> of {interp.n_tested} tested "
           f"fall in <b>{_plural(interp.n_runs, 'spectral region')}</b>. "
           f"{interp.n_runs_covered} of {interp.n_runs} "
           f"{'region' if interp.n_runs == 1 else 'regions'} "
           f"({interp.n_sig_covered} of {interp.n_sig} significant wavenumbers) {covered_verb} "
           f"within the reported centre-spread of at least one curated assignment")
    if interp.n_runs_uncovered:
        txt += (f"; {interp.n_runs_uncovered} "
                + ("has" if interp.n_runs_uncovered == 1 else "have") + " none")
    return f"<div style='padding-bottom:2px;'>{txt}.</div>"


def interpretation_html(interp, *, caveat: bool = True,
                        max_runs: int = MAX_RENDERED_RUNS) -> str:
    """The whole reading as a QLabel-ready rich-text block (pure string; the panel drops it into a
    label). Provenance line first (which arm, correction and α), then one scannable stanza per
    spectral region — direction and span first, candidate assignments beneath — followed by the
    standing :data:`INTERPRETATION_CAVEAT`.

    ``max_runs`` caps how many regions are rendered — the remainder are COUNTED in a trailing
    sentence, never dropped in silence — because an FDR result over ~668 channels can produce 40+ of
    them in one label.

    With nothing significant it renders one plain sentence rather than an empty frame: there is
    nothing to interpret, and a blank box reads as a broken panel."""
    if not interp.runs:
        return ("<div>No wavenumber reached significance, so there is nothing "
                "to interpret.</div>")
    parts = []
    prov = _provenance_html(interp)
    if prov:
        parts.append(prov)
    parts.append(_summary_html(interp))
    if interp.arm_note:
        parts.append(f"<div style='font-size:11px; padding-bottom:2px;'>"
                     f"{_html.escape(interp.arm_note)}</div>")
    if interp.has_raw_arm:
        parts.append(f"<div style='font-size:11px; padding-bottom:2px;'>Regions marked "
                     f"<b>{RAW_DISAGREE_MARK}</b> did not also reach significance in the raw "
                     f"co-primary arm.</div>")
    shown = interp.runs if max_runs is None else interp.runs[:max(1, int(max_runs))]
    parts.extend(_run_html(r, interp.table_lo_cm1, interp.table_hi_cm1, interp.peak_phrase)
                 for r in shown)
    hidden = len(interp.runs) - len(shown)
    if hidden > 0:
        parts.append(f"<div style='padding:8px 0 0 0;'><i>{_plural(hidden, 'further region')} "
                     f"not shown.</i></div>")
    if interp.template_note:
        parts.append("<div style='font-size:11px; padding-top:8px;'>"
                     + _html.escape(interp.template_note) + "</div>")
    if caveat:
        parts.append("<div style='font-size:11px; padding-top:8px;'>"
                     + INTERPRETATION_CAVEAT + "</div>")
    return "".join(parts)
