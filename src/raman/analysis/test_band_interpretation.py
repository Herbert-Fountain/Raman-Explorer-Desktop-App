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

def _run_over(lo_cm1, hi_cm1, rows, n=40):
    """One run spanning [lo_cm1, hi_cm1] against `rows`."""
    wn = np.linspace(lo_cm1, hi_cm1, n)
    sig = np.ones(n, dtype=bool)
    effect = np.linspace(0.1, 0.5, n)
    return bi.interpret(wn, effect, sig, positive_label="Dead", negative_label="Live",
                        assignments=rows).runs[0]


def test_every_overlapping_assignment_is_reported_never_just_the_best_one():
    rows = [_row(1450, 1440, 1460, bio="protein and lipid"),
            _row(1480, 1470, 1490, bio="nucleic acid (guanine, adenine)", tier="extended"),
            _row(1004, 1000, 1006, bio="protein (phenylalanine)")]
    run = _run_over(1445, 1485, rows)
    centers = sorted(c.center_cm1 for c in run.candidates)
    assert centers == [1450.0, 1480.0], "both overlapping bands must survive; 1004 does not overlap"


def test_candidates_are_ordered_by_overlap_then_confidence():
    wide_extended = _row(1450, 1400, 1500, bio="wide", tier="extended")
    narrow_core = _row(1450, 1448, 1452, bio="narrow", tier="core")
    same_span_extended = _row(1450, 1400, 1500, bio="wide extended twin", tier="extended")
    same_span_core = _row(1450, 1400, 1500, bio="wide core twin", tier="core")
    run = _run_over(1440, 1460, [narrow_core, wide_extended, same_span_core, same_span_extended])
    bios = [c.biomolecule for c in run.candidates]
    # The three that cover the WHOLE run come first (overlap), core before extended within them.
    assert bios[0] == "wide core twin"
    assert set(bios[:3]) == {"wide", "wide core twin", "wide extended twin"}
    assert bios[3] == "narrow", "a band covering 20% of the run ranks below ones covering all of it"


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


def test_the_summary_reports_how_many_wavenumbers_and_how_many_bands():
    wn = _axis()
    sig = np.zeros(wn.size, dtype=bool); sig[5:10] = True; sig[20:22] = True
    html = bi.interpretation_html(bi.interpret(
        wn, np.ones(wn.size) * 0.2, sig, positive_label="Dead", negative_label="Live",
        assignments=[]))
    assert "7" in html and "40" in html, "the summary states significant-of-tested"
    assert "2 bands" in html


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
