"""Unit tests for band_interpretation — the chemical reading of a per-wavenumber test result.

Qt-free: everything the operator will read below the plots is produced by pure functions, so the
science (which runs are formed, which assignments are offered, what is said when there is none) is
tested offscreen. The Qt half is only ``setText`` on a label.
"""
import re

import numpy as np
import pytest

from raman.analysis import band_interpretation as bi
from raman.analysis import diff_display as dd
from raman.analysis.chem_priors import band_assignments as ba


def _row(center, lo, hi, bio="protein (test)", mode="test mode", source="Movasaghi 2007",
         tier="core", n=2):
    return ba.BandAssignment(center_cm1=float(center), lo_cm1=float(lo), hi_cm1=float(hi),
                             biomolecule=bio, mode=mode, source=source,
                             source_confidence=tier, n_sources=int(n))


def _axis(n=40, lo=1000.0, hi=1400.0):
    return np.linspace(lo, hi, n)


# --- runs -----------------------------------------------------------------------------------

def test_contiguous_significant_wavenumbers_become_one_run():
    wn = _axis()
    sig = np.zeros(wn.size, dtype=bool)
    sig[5:12] = True
    runs = bi.significant_runs(wn, sig)
    assert len(runs) == 1
    assert list(runs[0]) == list(range(5, 12))


def test_separated_significant_stretches_become_separate_runs():
    wn = _axis()
    sig = np.zeros(wn.size, dtype=bool)
    sig[5:9] = True
    sig[20:23] = True
    runs = bi.significant_runs(wn, sig)
    assert [list(r) for r in runs] == [[5, 6, 7, 8], [20, 21, 22]]


def test_a_single_significant_channel_is_still_a_run():
    wn = _axis()
    sig = np.zeros(wn.size, dtype=bool)
    sig[7] = True
    assert [list(r) for r in bi.significant_runs(wn, sig)] == [[7]]


def test_nothing_significant_gives_no_runs():
    wn = _axis()
    assert bi.significant_runs(wn, np.zeros(wn.size, dtype=bool)) == []


def test_a_gap_in_the_wavenumber_axis_splits_a_run_of_adjacent_indices():
    """Adjacent INDICES are not adjacent WAVENUMBERS when the axis has a discontinuity (a merged or
    stitched window). Reporting 1000-2900 cm⁻¹ as one continuous band would be a false span."""
    wn = np.concatenate([np.linspace(1000.0, 1010.0, 6), np.linspace(2900.0, 2910.0, 6)])
    sig = np.ones(wn.size, dtype=bool)
    runs = bi.significant_runs(wn, sig)
    assert [list(r) for r in runs] == [[0, 1, 2, 3, 4, 5], [6, 7, 8, 9, 10, 11]]


def test_runs_reject_mismatched_lengths():
    with pytest.raises(ValueError):
        bi.significant_runs(_axis(10), np.zeros(9, dtype=bool))


# --- direction ------------------------------------------------------------------------------

def _interp(sig_slice, effect_value, **kw):
    wn = _axis()
    sig = np.zeros(wn.size, dtype=bool)
    sig[sig_slice] = True
    effect = np.zeros(wn.size)
    effect[sig_slice] = effect_value
    kw.setdefault("assignments", [])
    return bi.interpret(wn, effect, sig, positive_label="Nuclear",
                        negative_label="Cytoplasm", **kw)


def test_a_positive_effect_is_reported_as_higher_in_the_positive_group():
    run = _interp(slice(5, 10), +0.3).runs[0]
    assert run.direction == bi.DIRECTION_UP
    assert run.higher_in == "Nuclear"


def test_a_negative_effect_is_reported_as_higher_in_the_negative_group():
    run = _interp(slice(5, 10), -0.3).runs[0]
    assert run.direction == bi.DIRECTION_DOWN
    assert run.higher_in == "Cytoplasm"


def test_the_run_reports_its_span_and_the_location_of_its_largest_effect():
    wn = _axis()
    sig = np.zeros(wn.size, dtype=bool); sig[5:10] = True
    effect = np.zeros(wn.size)
    effect[5:10] = [0.1, 0.2, 0.9, 0.2, 0.1]
    r = bi.interpret(wn, effect, sig, positive_label="B", negative_label="A",
                     assignments=[]).runs[0]
    assert r.lo_cm1 == pytest.approx(wn[5])
    assert r.hi_cm1 == pytest.approx(wn[9])
    assert r.n_points == 5
    assert r.peak_cm1 == pytest.approx(wn[7])
    assert r.peak_effect == pytest.approx(0.9)


def test_a_descending_wavenumber_axis_still_reports_a_low_to_high_span():
    wn = _axis()[::-1].copy()
    sig = np.zeros(wn.size, dtype=bool); sig[5:10] = True
    effect = np.zeros(wn.size); effect[5:10] = 0.3
    r = bi.interpret(wn, effect, sig, positive_label="B", negative_label="A",
                     assignments=[]).runs[0]
    assert r.lo_cm1 < r.hi_cm1


def test_a_non_finite_effect_leaves_the_direction_unstated_rather_than_guessed():
    wn = _axis()
    sig = np.zeros(wn.size, dtype=bool); sig[5:8] = True
    effect = np.full(wn.size, np.nan)
    r = bi.interpret(wn, effect, sig, positive_label="Nuclear", negative_label="Cytoplasm",
                     assignments=[]).runs[0]
    assert r.direction == bi.DIRECTION_UNCLEAR
    assert r.higher_in == ""
    html = bi.interpretation_html(bi.interpret(
        wn, effect, sig, positive_label="Nuclear", negative_label="Cytoplasm", assignments=[]))
    assert "Nuclear" not in html and "Cytoplasm" not in html


# --- candidates -----------------------------------------------------------------------------

def _run_over(lo_cm1, hi_cm1, rows, n=40, peak_at=None):
    """One run spanning [lo_cm1, hi_cm1] against `rows`, with its largest |effect| at `peak_at`."""
    wn = np.linspace(lo_cm1, hi_cm1, n)
    sig = np.ones(n, dtype=bool)
    if peak_at is None:
        effect = np.linspace(0.1, 0.5, n)
    else:
        effect = np.full(n, 0.1)
        effect[int(np.argmin(np.abs(wn - float(peak_at))))] = 0.9
    return bi.interpret(wn, effect, sig, positive_label="Dead", negative_label="Live",
                        assignments=rows).runs[0]


def test_every_overlapping_assignment_is_reported_never_just_the_best_one():
    rows = [_row(1450, 1440, 1460, bio="protein and lipid"),
            _row(1480, 1470, 1490, bio="nucleic acid (guanine, adenine)", tier="extended"),
            _row(1004, 1000, 1006, bio="protein (phenylalanine)")]
    run = _run_over(1445, 1485, rows)
    centers = sorted(c.center_cm1 for c in run.candidates)
    assert centers == [1450.0, 1480.0], "both overlapping bands must survive; 1004 does not overlap"


def test_candidates_are_ordered_by_confidence_tier_then_distance_from_the_peak():
    """Tier first, then nearest reported centre — NOT by how much of the region a row's lo..hi
    covers. That range is the cross-study spread of the CENTRE, so ranking on it makes the widest
    (= least agreed) row the top row of a list a bench reader takes top-down."""
    wide_extended = _row(1500, 1400, 1600, bio="wide extended", tier="extended")
    narrow_core = _row(1452, 1450, 1454, bio="narrow core", tier="core")
    far_core = _row(1560, 1550, 1570, bio="far core", tier="core")
    near_extended = _row(1448, 1444, 1452, bio="near extended", tier="extended")
    run = _run_over(1440, 1600, [wide_extended, narrow_core, far_core, near_extended],
                    peak_at=1450.0)
    bios = [c.biomolecule for c in run.candidates]
    assert bios == ["narrow core", "far core", "near extended", "wide extended"], (
        "core tier before extended, and within a tier the nearest reported centre first")


def test_a_wide_extended_assignment_never_outranks_a_core_one_on_the_real_asset():
    """The shipped-asset case the ranking bug actually produced: a 1234-1299 region peaking at the
    core amide-III / PO2- row 1240 [1230-1245] used to rank the extended 1265 [1258-1300] FIRST,
    purely because Talari reports that centre over a 42 cm⁻¹ spread instead of 15."""
    wn = np.linspace(1234.0, 1299.0, 66)
    eff = np.full(wn.size, 0.1); eff[int(np.argmin(np.abs(wn - 1240.0)))] = 0.9
    run = bi.interpret(wn, eff, np.ones(wn.size, dtype=bool),
                       positive_label="Dead", negative_label="Live").runs[0]
    assert run.candidates[0].center_cm1 == 1240.0
    assert run.candidates[0].source_confidence == "core"
    assert [c.center_cm1 for c in run.candidates].index(1265.0) > 0


def test_the_widest_assignment_is_not_promoted_by_being_wide():
    """The generic form of the same defect: identical tier and identical centre, different spread.
    Under the old overlap-fraction key the wider row won; nothing about it is better evidence."""
    narrow = _row(1450, 1448, 1452, bio="narrow", tier="extended")
    wide = _row(1450, 1400, 1500, bio="wide", tier="extended")
    run = _run_over(1440, 1460, [narrow, wide], peak_at=1450.0)
    assert [c.biomolecule for c in run.candidates][0] == "narrow", (
        "a tie on tier and centre must not be broken by the width of the reporting spread")


def test_a_run_with_no_overlapping_assignment_says_so_explicitly():
    run = _run_over(2000.0, 2100.0, [_row(1450, 1440, 1460)])
    assert run.candidates == ()
    assert not run.covered


def test_the_covered_fraction_counts_runs_with_at_least_one_assignment():
    wn = np.linspace(1000.0, 2200.0, 121)          # 10 cm⁻¹ per point
    sig = np.zeros(wn.size, dtype=bool)
    sig[0:2] = True                                 # 1000-1010 -> phenylalanine 1004
    sig[100:103] = True                             # 2000-2020 -> the silent region, no assignment
    interp = bi.interpret(wn, np.ones(wn.size) * 0.2, sig, positive_label="B",
                          negative_label="A", assignments=[_row(1004, 1000, 1006)])
    assert interp.n_runs == 2
    assert interp.n_runs_covered == 1
    assert interp.n_runs_uncovered == 1
    assert interp.covered_fraction == pytest.approx(0.5)


def test_overlap_fraction_is_relative_to_the_run():
    run = _run_over(1400.0, 1500.0, [_row(1450, 1440, 1460)])
    assert run.candidates[0].overlap_cm1 == pytest.approx(20.0)
    assert run.candidates[0].overlap_fraction == pytest.approx(0.2)


def test_a_single_channel_run_still_matches_the_band_it_sits_in():
    wn = np.linspace(1000.0, 2000.0, 101)          # 10 cm⁻¹ per point; index 45 -> 1450
    sig = np.zeros(wn.size, dtype=bool); sig[45] = True
    run = bi.interpret(wn, np.ones(wn.size) * 0.3, sig, positive_label="B", negative_label="A",
                       assignments=[_row(1450, 1440, 1460)]).runs[0]
    assert run.lo_cm1 == run.hi_cm1 == pytest.approx(1450.0)
    assert [c.center_cm1 for c in run.candidates] == [1450.0]


# --- rendering ------------------------------------------------------------------------------

def _interp_over(lo_cm1, hi_cm1, rows, n=40, peak_at=None, **kw):
    """One all-significant Interpretation spanning [lo_cm1, hi_cm1] against `rows`."""
    wn = np.linspace(lo_cm1, hi_cm1, n)
    if peak_at is None:
        effect = np.linspace(0.1, 0.5, n)
    else:
        effect = np.full(n, 0.1)
        effect[int(np.argmin(np.abs(wn - float(peak_at))))] = 0.9
    return bi.interpret(wn, effect, np.ones(n, dtype=bool), positive_label="Dead",
                        negative_label="Live", assignments=rows, **kw)


def _html(sig_slice=slice(5, 10), effect_value=0.3, rows=None):
    wn = _axis()
    sig = np.zeros(wn.size, dtype=bool); sig[sig_slice] = True
    effect = np.zeros(wn.size); effect[sig_slice] = effect_value
    return bi.interpretation_html(bi.interpret(
        wn, effect, sig, positive_label="Dead", negative_label="Live",
        assignments=rows if rows is not None else []))


def test_the_rendering_reuses_the_plot_significance_glyphs_and_colours():
    up = _html(effect_value=+0.3)
    assert "▲" in up and f"{dd.COLOR_UP[0]:02x}{dd.COLOR_UP[1]:02x}{dd.COLOR_UP[2]:02x}" in up
    down = _html(effect_value=-0.3)
    assert "▼" in down and f"{dd.COLOR_DOWN[0]:02x}{dd.COLOR_DOWN[1]:02x}{dd.COLOR_DOWN[2]:02x}" in down


def test_the_rendering_names_the_real_groups_not_a_and_b():
    assert "Higher in Dead" in _html(effect_value=+0.3)
    assert "Higher in Live" in _html(effect_value=-0.3)


def test_the_rendering_states_the_gap_when_a_run_has_no_assignment():
    assert bi.NO_ASSIGNMENT_TEXT in _html()
    # The LITERAL wording, not the constant compared with itself: "in this window" said nothing
    # about what "window" meant, and it called the run a band by implication.
    assert bi.NO_ASSIGNMENT_TEXT == "No curated assignment covers this spectral region."


def test_the_rendering_carries_the_mode_biomolecule_tier_and_source():
    rows = [_row(1450, 1440, 1460, bio="protein and lipid", mode="CH2 deformation",
                 source="Talari 2015", tier="extended", n=3)]
    wn = np.linspace(1440.0, 1460.0, 11)
    sig = np.ones(wn.size, dtype=bool)
    html = bi.interpretation_html(bi.interpret(
        wn, np.ones(wn.size) * 0.2, sig, positive_label="Dead", negative_label="Live",
        assignments=rows))
    for token in ("CH2 deformation", "protein and lipid", "Talari 2015", "Extended", "3"):
        assert token in html, f"{token!r} missing from the rendered interpretation"


def test_the_rendering_carries_the_standing_caveat():
    html = _html()
    assert bi.INTERPRETATION_CAVEAT in html
    low = html.lower()
    assert "532" in html, "the caveat must say why literature positions transfer"
    assert "overlap" in low and "not" in low


def test_nothing_significant_renders_a_plain_sentence_not_an_empty_box():
    wn = _axis()
    html = bi.interpretation_html(bi.interpret(
        wn, np.zeros(wn.size), np.zeros(wn.size, dtype=bool),
        positive_label="Dead", negative_label="Live", assignments=[]))
    assert "no" in html.lower() and "significan" in html.lower()
    assert "▲" not in html and "▼" not in html
    assert bi.NO_ASSIGNMENT_TEXT not in html


def test_group_names_are_html_escaped():
    wn = _axis()
    sig = np.zeros(wn.size, dtype=bool); sig[5:8] = True
    html = bi.interpretation_html(bi.interpret(
        wn, np.ones(wn.size) * 0.2, sig, positive_label="<b>Dead</b>", negative_label="A & B",
        assignments=[]))
    assert "<b>Dead</b>" not in html
    assert "&lt;b&gt;Dead&lt;/b&gt;" in html


def test_the_summary_reports_how_many_wavenumbers_and_how_many_regions():
    wn = _axis()
    sig = np.zeros(wn.size, dtype=bool); sig[5:10] = True; sig[20:22] = True
    html = bi.interpretation_html(bi.interpret(
        wn, np.ones(wn.size) * 0.2, sig, positive_label="Dead", negative_label="Live",
        assignments=[]))
    assert "7" in html and "40" in html, "the summary states significant-of-tested"
    assert "2 spectral regions" in html


def test_a_run_of_significant_wavenumbers_is_never_called_a_band():
    """"Band" has to keep meaning a literature assignment. A run of significant channels can be
    800 cm⁻¹ wide on the raw amplitude arm, and calling both objects "band" makes a sentence like
    "covers 3% of this band" genuinely ambiguous about which one is meant."""
    rows = [_row(1450, 1440, 1460, bio="protein and lipid")]
    wn = np.linspace(1000.0, 2200.0, 121)
    sig = np.zeros(wn.size, dtype=bool)
    sig[44:47] = True                      # covered
    sig[100:103] = True                    # uncovered
    html = bi.interpretation_html(bi.interpret(
        wn, np.ones(wn.size) * 0.2, sig, positive_label="Dead", negative_label="Live",
        assignments=rows))
    # Only the SUMMARY and the region HEADINGS name the run; the candidate lines and the standing
    # caveat say "band" legitimately, about a literature assignment.
    assert "spectral regions" in html and "2 bands" not in html
    said_of_a_run = re.findall(r"<div style='padding-bottom:2px;'>(.*?)</div>", html)
    said_of_a_run += re.findall(r"<div style='padding:10px[^']*'>(.*?)</div>", html)
    assert len(said_of_a_run) == 3, f"expected 1 summary + 2 region headings, got {said_of_a_run}"
    for seg in said_of_a_run:
        assert "band" not in seg.lower(), f"a run is called a band in: {seg}"
    assert "band" not in bi.NO_ASSIGNMENT_TEXT.lower()
    # GAP_TEXT says "well-established bands" — of the TABLE, correctly — but must call the run a
    # region.
    assert "this region is unannotated" in bi.GAP_TEXT


def test_the_percentage_of_a_region_an_assignment_covers_is_never_printed():
    """The old "covers N% of this band" did arithmetic on lo..hi, teaching the reader that the
    parenthesised range is the band's extent — the exact misreading the asset's provenance caveat
    exists to prevent. Its meaning also inverted between a narrow region (always 100%) and a broad
    one (a few %). It is replaced by the distance from the region's largest change."""
    rows = [_row(1450, 1440, 1460, bio="protein and lipid")]
    narrow = bi.interpretation_html(_interp_over(1449, 1451, rows, peak_at=1450))   # engulfs it
    broad = bi.interpretation_html(_interp_over(1300, 1600, rows, peak_at=1400))    # engulfed
    for html in (narrow, broad):
        assert "% of this" not in html
        assert "covers 100%" not in html and "covers 0%" not in html
    assert "reported centre at the largest change" in narrow
    assert re.search(r"reported centre \d+ cm⁻¹ from the largest change", broad)


def test_the_reported_range_is_labelled_as_a_centre_spread_on_every_candidate_line():
    """A hedge the reader cannot scroll past. The standing caveat says it too, but it is 11 px, at
    the very bottom, after up to a dozen stanzas."""
    rows = [_row(1450, 1440, 1460, bio="protein and lipid")]
    html = bi.interpretation_html(_interp_over(1445, 1455, rows))
    assert "spread of the centre, not the band width" in html


def test_the_biomolecule_is_hedged_and_the_mode_carries_the_typographic_weight():
    """Bold is the strongest signal in the block and the biomolecule is the LEAST supported thing on
    the line — the shift reports a vibrational mode; the molecule is a downstream attribution."""
    rows = [_row(1450, 1440, 1460, bio="protein and lipid", mode="CH2 deformation")]
    html = bi.interpretation_html(_interp_over(1445, 1455, rows))
    assert "<b>CH2 deformation</b>" in html
    assert "<b>protein and lipid</b>" not in html
    assert "consistent with protein and lipid" in html


def test_no_candidate_is_flagged_as_explaining_the_effect():
    """"covers the largest change" landed on exactly one row, was the only per-entry emphasis in the
    block, and was derived from a single wavenumber's argmax|Δ| — which carries no uncertainty and
    moves under noise. It read as "this assignment is the answer"."""
    rows = [_row(1450, 1440, 1460), _row(1445, 1430, 1448, tier="extended")]
    html = bi.interpretation_html(_interp_over(1440, 1460, rows))
    assert "covers the largest change" not in html


def test_source_counts_are_called_citing_reviews_not_corroborating_sources():
    """The asset's own caveat 4: two of the cited reviews share senior authorship, so n_sources=2
    resting on those two is not two independent confirmations."""
    rows = [_row(1450, 1440, 1460, n=3, source="Talari 2015")]
    html = bi.interpretation_html(_interp_over(1445, 1455, rows))
    assert "3 citing reviews, see Talari 2015" in html
    assert "corroborating source" not in html
    assert "not of independent groups" in bi.INTERPRETATION_CAVEAT


# --- against the real curated asset ----------------------------------------------------------

def test_the_shipped_asset_reads_a_ch_stretch_run_as_lipid_and_protein():
    """The 2840-2950 cm⁻¹ CH-stretch region genuinely carries BOTH lipid and protein — the case the
    'never pick one winner' rule exists for."""
    wn = np.linspace(2840.0, 2950.0, 45)
    run = bi.interpret(wn, np.ones(wn.size) * 0.4, np.ones(wn.size, dtype=bool),
                       positive_label="Dead", negative_label="Live").runs[0]
    bios = " ; ".join(c.biomolecule for c in run.candidates).lower()
    assert len(run.candidates) >= 3
    assert "lipid" in bios and "protein" in bios


def test_the_shipped_asset_leaves_the_silent_region_honestly_unannotated():
    wn = np.linspace(2000.0, 2200.0, 40)
    interp = bi.interpret(wn, np.ones(wn.size) * 0.4, np.ones(wn.size, dtype=bool),
                          positive_label="Dead", negative_label="Live")
    assert interp.runs[0].candidates == ()
    assert interp.n_runs_uncovered == 1
    assert bi.NO_ASSIGNMENT_TEXT in bi.interpretation_html(interp)


# --- why a region is uncovered: three different facts -----------------------------------------

def test_the_cell_silent_region_warns_about_artefacts_instead_of_inviting_interpretation():
    """1800-2700 cm⁻¹ is a property of the SAMPLE, not a hole in the table: untreated cells have
    essentially no Raman-active modes there, so a "significant" result is far more often a cosmic
    ray, a baseline-fit artefact or a detector feature than chemistry. Telling the operator it is
    "unannotated rather than uninteresting" there is an invitation to over-interpret an artifact."""
    html = bi.interpretation_html(_interp_over(2101.0, 2138.0, []))
    assert bi.SILENT_REGION_TEXT in html
    assert bi.GAP_TEXT not in html, "the generic gap sentence must be REPLACED here, not appended"
    assert "cosmic ray" in html


def test_a_gap_inside_the_tables_range_still_reads_as_a_coverage_gap():
    """The counterpart: 1150-1200 cm⁻¹ is squarely inside what the table covers and simply has no
    curated row, which IS "unannotated rather than uninteresting"."""
    html = bi.interpretation_html(_interp_over(1150.0, 1200.0, None))
    assert bi.GAP_TEXT in html
    assert bi.SILENT_REGION_TEXT not in html


def test_outside_the_tables_range_is_a_different_fact_from_a_gap_inside_it():
    html = bi.interpretation_html(_interp_over(300.0, 360.0, None))
    assert bi.OUTSIDE_TABLE_TEXT in html
    assert bi.GAP_TEXT not in html


# --- which arm, which correction, which alpha --------------------------------------------------

def test_the_reading_names_the_arm_correction_and_alpha_it_was_taken_from():
    """These panels are deliberately co-primary — a raw and a preprocessed difference plot are
    stacked one above the other. Unlabelled, this block silently summarises one of the two."""
    html = bi.interpretation_html(_interp_over(1440.0, 1460.0, None, arm_label="Preprocessed arm",
                                               correction_label="Max-stat FWER", alpha=0.05))
    assert "Preprocessed arm" in html
    assert "Max-stat FWER @ α=0.05" in html


def test_a_region_significant_only_in_the_preprocessed_arm_is_marked():
    wn = np.linspace(1000.0, 1500.0, 51)
    sig = np.zeros(wn.size, dtype=bool); sig[10:14] = True; sig[30:34] = True
    sig_raw = np.zeros(wn.size, dtype=bool); sig_raw[10:14] = True   # only the FIRST region agrees
    interp = bi.interpret(wn, np.ones(wn.size) * 0.3, sig, positive_label="Dead",
                          negative_label="Live", assignments=[], sig_raw=sig_raw)
    assert [r.disagrees_with_raw for r in interp.runs] == [False, True]
    html = bi.interpretation_html(interp)
    assert "did not also reach significance in the raw co-primary arm" in html
    # ...and the mark is on the HEADING of the region that disagrees, and only that one. Checking
    # `mark in html` would pass on the legend sentence alone, with nothing actually marked.
    heads = re.findall(r"<div style='padding:10px[^']*'>(.*?)</div>", html)
    assert len(heads) == 2
    assert bi.RAW_DISAGREE_MARK not in heads[0], "this region held in both arms"
    assert bi.RAW_DISAGREE_MARK in heads[1], "this one is preprocessed-only and must say so"


def test_without_a_raw_arm_nothing_is_marked_as_agreeing_or_disagreeing():
    """Omitting sig_raw means "not compared". Rendering it as agreement would be the same class of
    error the marking exists to prevent, in the opposite direction."""
    interp = _interp_over(1440.0, 1460.0, None)
    assert interp.has_raw_arm is False
    assert all(not r.disagrees_with_raw for r in interp.runs)
    html = bi.interpretation_html(interp)
    assert bi.RAW_DISAGREE_MARK not in html
    assert "co-primary" not in html


def test_a_raw_mask_on_a_different_axis_is_refused_rather_than_silently_misaligned():
    wn = np.linspace(1000.0, 1500.0, 51)
    with pytest.raises(ValueError):
        bi.interpret(wn, np.ones(51) * 0.3, np.ones(51, dtype=bool), positive_label="B",
                     negative_label="A", assignments=[], sig_raw=np.ones(40, dtype=bool))


# --- volume, notes, and the effect word --------------------------------------------------------

def test_a_result_with_more_regions_than_fit_says_how_many_are_not_shown():
    wn = np.linspace(400.0, 3100.0, 400)
    sig = np.zeros(wn.size, dtype=bool)
    sig[::4] = True                                    # 100 isolated single-channel regions
    interp = bi.interpret(wn, np.ones(wn.size) * 0.3, sig, positive_label="Dead",
                          negative_label="Live", assignments=[])
    assert interp.n_runs == 100
    html = bi.interpretation_html(interp, max_runs=5)
    assert html.count("Higher in Dead") == 5
    assert "95 further regions not shown." in html, "the remainder is counted, never dropped silently"


def test_a_template_note_rides_with_the_caveat_when_the_caller_gives_one():
    note = "The phosphodiester bands (785, 1094 cm⁻¹) do not distinguish DNA from RNA."
    html = bi.interpretation_html(_interp_over(1088.0, 1100.0, None, template_note=note))
    assert note in html
    assert note not in bi.interpretation_html(_interp_over(1088.0, 1100.0, None))


def test_a_correlation_peak_is_never_described_as_the_largest_change():
    """Spearman ρ is a rank statistic. Its extremum is the strongest correlation, not an intensity
    change in any units — and this block sits under a plot whose y-axis is literally labelled ρ."""
    html = bi.interpretation_html(_interp_over(1440.0, 1460.0, None,
                                               peak_phrase="strongest correlation"))
    assert "strongest correlation at" in html
    assert "largest change" not in html


def test_the_direction_colour_is_on_the_glyph_and_never_on_the_words():
    """MEASURED against the app's real (light) panel background #efebe9: COLOR_UP reaches 3.59:1 and
    COLOR_DOWN 3.27:1. That clears the 3:1 floor for GRAPHICAL objects — which is what they were
    pinned for, the plot dots — but not the 4.5:1 floor for text, and "Higher in Dead" is the
    load-bearing phrase of this block at 12 px bold. The ▲/▼ glyph carries the same information, so
    colouring it and leaving the words in the inherited palette loses nothing and fixes the
    contrast, without pinning a second theme-fragile constant."""
    for value in (+0.3, -0.3):
        html = _html(effect_value=value)
        glyph_spans = re.findall(r"<span style='color:(#[0-9a-fA-F]{6}); font-size:15px;'>(.)</span>",
                                 html)
        assert len(glyph_spans) == 1 and glyph_spans[0][1] in "▲▼"
        words = re.search(r"<b[^>]*>Higher in \w+</b>", html).group(0)
        assert "color" not in words, f"the direction words carry a fixed colour: {words}"


def test_the_only_hard_coded_colours_are_the_shared_direction_palette():
    """MEASURED by rendering the real panel: the app runs napari's DARK theme, so a fixed dark
    foreground ("color:#222" / "#555" / "#666", the convention the sibling labels use) renders the
    band names and spans as near-invisible grey on grey at the bench. Everything except the three
    Okabe-Ito direction colours — which are chosen to read on both backgrounds, and are the same
    vocabulary as the dots on the plots — must therefore INHERIT the widget palette."""
    rows = [_row(1450, 1440, 1460, bio="protein and lipid")]
    wn = np.linspace(1000.0, 2200.0, 121)
    sig = np.zeros(wn.size, dtype=bool)
    sig[44:47] = True          # 1440-1460, covered
    sig[100:103] = True        # 2000-2020, uncovered -> exercises the gap branch too
    html = bi.interpretation_html(bi.interpret(
        wn, np.ones(wn.size) * 0.2, sig, positive_label="Dead", negative_label="Live",
        assignments=rows))
    allowed = {f"#{r:02x}{g:02x}{b:02x}"
               for r, g, b in (dd.COLOR_UP, dd.COLOR_DOWN, dd.COLOR_NS)}
    found = set(re.findall(r"color:\s*(#[0-9a-fA-F]{3,6})", html))
    assert found <= allowed, f"theme-fixed colours leaked into the interpretation: {found - allowed}"
