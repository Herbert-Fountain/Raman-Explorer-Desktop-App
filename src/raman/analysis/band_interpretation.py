"""band_interpretation.py — read a per-wavenumber test result as chemistry, not just as statistics.

The statistical panels answer *whether* two groups differ and *where* in the spectrum. This module
adds the third question the operator actually asks at the bench — *what is it?* — by grouping the
significant wavenumbers into BANDS and offering every curated literature assignment that overlaps
each one. It is deliberately Qt-free and numpy-only: everything the operator reads below the plots
is produced here, so the science is unit-tested offscreen and the panel only calls ``setText``.

Four decisions carry the scientific weight:

**Runs, not channels.** A significance mask over ~668 wavenumbers is unreadable as a list. Maximal
stretches of CONSECUTIVE significant wavenumbers are grouped into one *run* — what a spectroscopist
reads as "a band" — reported by span, point count, direction, and the location of the largest
|effect| inside it. Non-significant channels are NEVER bridged: a run's span is a span that was
significant end to end. A run is additionally split where the wavenumber STEP between two adjacent
indices is an outlier (``gap_factor`` × the axis median), so a stitched/merged axis with a hole in
it cannot be reported as one continuous 1000-2900 cm⁻¹ band.

**Every overlapping assignment, never a winner.** Bands are genuinely shared — 1450 cm⁻¹ is CH₂
deformation in lipid *and* protein; 2935 cm⁻¹ is protein *and* lipid. Naming one would be a claim
the literature does not support, so all overlapping rows are returned, ordered by how much of the
run they cover and then by confidence tier, with the tier and the citation shown for each.

**Coverage gaps are stated, not hidden.** The curated table is 40 cited bands and has real holes
(e.g. the ~1750-2840 cm⁻¹ silent region). A run with no overlapping row is reported as
``NO_ASSIGNMENT_TEXT`` — "no curated assignment in this window" — and counted in the covered
fraction, because silently omitting it would read as "this band is uninteresting" when the truth is
"this band is unannotated".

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

#: Exact wording for a run the curated table does not cover. A constant so the panel, the tests and
#: any future export all say the same thing.
NO_ASSIGNMENT_TEXT = "No curated assignment in this window."

#: The standing caveat rendered under every interpretation (see the module docstring).
INTERPRETATION_CAVEAT = (
    "Interpretation, not measurement. These are cited literature band assignments keyed on Raman "
    "shift — the shift is excitation-independent, so the positions transfer to 532 nm, but relative "
    "intensities do not, and the listed range is the cross-study spread of the reported band centre, "
    "not the peak width. Overlapping assignments are common: several biomolecules can contribute to "
    "one band, so a match shows which vibrational modes are consistent with the shift. It does not "
    "establish which molecule changed.")

# core before extended when two assignments cover the run equally (see _rank).
_TIER_RANK = {"core": 0, "extended": 1}

# glyph + colour per direction, taken from the plot legend so the text below the plots reads with the
# same vocabulary as the dots above it.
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
    """One contiguous stretch of significant wavenumbers, read as a band."""
    lo_cm1: float                      # low end of the span (always <= hi, whatever the axis order)
    hi_cm1: float
    n_points: int                      # significant wavenumbers in the run
    peak_cm1: float                    # where |effect| is largest inside the run
    peak_effect: float                 # the signed effect there (NaN if none was finite)
    direction: str                     # DIRECTION_UP / DIRECTION_DOWN / DIRECTION_UNCLEAR
    higher_in: str                     # the caller's group name; "" when the direction is unclear
    candidates: tuple = ()             # every overlapping assignment, ranked (see _rank)

    @property
    def covered(self):
        """True when the curated table has at least one assignment overlapping this run."""
        return bool(self.candidates)


@dataclass(frozen=True)
class Interpretation:
    """The full reading of one test result: its runs plus the coverage bookkeeping."""
    runs: tuple
    n_sig: int
    n_tested: int
    positive_label: str
    negative_label: str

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
    def covered_fraction(self):
        """Fraction of runs carrying at least one curated assignment (0.0 when there are no runs)."""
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
    """Sort key: most of the run covered first, then confidence tier, then nearest the run's peak.

    Overlap before tier is deliberate — "which assignments span this band" is the question, and a
    core row that clips one edge of a broad run is a weaker reading of that run than an extended row
    covering all of it. The tier is still shown for every candidate, so nothing is hidden by the
    order. The final two terms only break ties, and make the order deterministic."""
    a = candidate.assignment
    return (-candidate.overlap_fraction,
            _TIER_RANK.get(str(a.source_confidence), len(_TIER_RANK)),
            abs(float(a.center_cm1) - peak_cm1),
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


def _run_from_indices(indices, wn, effect, positive_label, negative_label, assignments):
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
    return BandRun(lo_cm1=lo_cm1, hi_cm1=hi_cm1, n_points=int(indices.size),
                   peak_cm1=peak_cm1, peak_effect=peak_effect, direction=direction,
                   higher_in=higher_in,
                   candidates=candidates_for_span(lo_cm1, hi_cm1, peak_cm1, assignments))


def interpret(wn, effect, sig, *, positive_label, negative_label, assignments=None,
              gap_factor: float = 3.0) -> Interpretation:
    """Read a per-wavenumber result as bands with candidate assignments.

    ``wn`` (n,) is the tested wavenumber axis, ``effect`` (n,) the SIGNED per-wavenumber effect
    (``delta = mean_B − mean_A`` for a two-group compare, the paired mean difference for
    nuclear-vs-cytoplasm) and ``sig`` (n,) the significance mask of the selected correction.

    ``positive_label`` / ``negative_label`` are the caller's OWN group names, used verbatim: a run
    whose peak effect is positive is reported as higher in ``positive_label`` ("higher in nuclear"),
    negative as higher in ``negative_label``. They must match the sign convention of ``effect``.

    ``assignments`` defaults to the shipped curated table (:func:`band_assignments.load_band_assignments`);
    pass a list to test against a fixture, or to interpret against a filtered subset."""
    wn = np.asarray(wn, dtype=float).reshape(-1)
    effect = np.asarray(effect, dtype=float).reshape(-1)
    if effect.shape[0] != wn.shape[0]:
        raise ValueError(f"effect ({effect.shape[0]}) and wn ({wn.shape[0]}) must have the same length")
    if assignments is None:
        assignments = _ba.load_band_assignments()
    runs = tuple(_run_from_indices(ix, wn, effect, positive_label, negative_label, assignments)
                 for ix in significant_runs(wn, sig, gap_factor=gap_factor))
    return Interpretation(runs=runs, n_sig=int(np.asarray(sig, dtype=bool).sum()),
                          n_tested=int(wn.shape[0]), positive_label=str(positive_label),
                          negative_label=str(negative_label))


# --- rendering ------------------------------------------------------------------------------

def _hex(rgb):
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def _plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _tier_text(tier):
    """'core' -> 'Core' for display; the stored key stays lowercase (it is matched against the asset)."""
    t = str(tier)
    return t[:1].upper() + t[1:]


def _candidate_html(c):
    pct = int(round(100.0 * c.overlap_fraction))
    peak_note = " · covers the largest change" if c.contains_peak else ""
    return (
        "<li style='margin-bottom:3px;'>"
        f"<b>{c.center_cm1:g} cm⁻¹</b> ({c.lo_cm1:g}–{c.hi_cm1:g}) · "
        f"{_html.escape(c.mode)} · <b>{_html.escape(c.biomolecule)}</b><br>"
        f"<span style='font-size:11px;'>{_tier_text(c.source_confidence)} confidence, "
        f"{_plural(c.n_sources, 'corroborating source')} · {_html.escape(c.source)} · "
        f"covers {pct}% of this band{peak_note}</span></li>")


def _run_html(run):
    glyph, rgb = _DIRECTION_STYLE.get(run.direction, _DIRECTION_STYLE[DIRECTION_UNCLEAR])
    col = _hex(rgb)
    where = (f" · <b style='color:{col};'>Higher in {_html.escape(run.higher_in)}</b>"
             if run.higher_in else
             " · <b style='color:%s;'>Direction not available</b>" % col)
    head = (f"<div style='padding:6px 0 1px 0;'>"
            f"<span style='color:{col}; font-size:15px;'>{glyph}</span> "
            f"<b>{run.lo_cm1:.0f}–{run.hi_cm1:.0f} cm⁻¹</b>{where}"
            f"<span> — {_plural(run.n_points, 'wavenumber')}, "
            f"largest change at {run.peak_cm1:.0f} cm⁻¹</span></div>")
    if not run.candidates:
        return head + (
            "<div style='padding:0 0 2px 18px;'><i>" + NO_ASSIGNMENT_TEXT + "</i> "
            "The curated table covers selected, well-established bands and has real gaps, so this "
            "band is unannotated rather than uninteresting.</div>")
    return head + ("<ul style='margin-left:-18px;'>"
                   + "".join(_candidate_html(c) for c in run.candidates) + "</ul>")


def _summary_html(interp):
    pct = int(round(100.0 * interp.covered_fraction))
    txt = (f"<b>{_plural(interp.n_sig, 'significant wavenumber')}</b> of {interp.n_tested} tested "
           f"fall in <b>{_plural(interp.n_runs, 'band')}</b>. "
           f"{interp.n_runs_covered} of {interp.n_runs} ({pct}%) have at least one curated "
           f"literature assignment")
    if interp.n_runs_uncovered:
        txt += (f"; {interp.n_runs_uncovered} "
                + ("has" if interp.n_runs_uncovered == 1 else "have") + " none")
    return f"<div style='padding-bottom:2px;'>{txt}.</div>"


def interpretation_html(interp, *, caveat: bool = True) -> str:
    """The whole reading as a QLabel-ready rich-text block (pure string; the panel drops it into a
    label). One scannable stanza per run — direction and span first, candidate assignments beneath —
    followed by the standing :data:`INTERPRETATION_CAVEAT`.

    With nothing significant it renders one plain sentence rather than an empty frame: there is no
    band to interpret, and a blank box reads as a broken panel."""
    if not interp.runs:
        return ("<div>No wavenumber reached significance, so there is no band "
                "to interpret.</div>")
    parts = [_summary_html(interp)]
    parts.extend(_run_html(r) for r in interp.runs)
    if caveat:
        parts.append("<div style='font-size:11px; padding-top:8px;'>"
                     + INTERPRETATION_CAVEAT + "</div>")
    return "".join(parts)
