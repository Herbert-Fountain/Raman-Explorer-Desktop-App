"""Unit tests for the Qt-free per-cell band-score projection (spec 2026-07-19-band-score-axes)."""
import numpy as np
import pytest

from raman.analysis.chem_priors import band_assignments as ba
from raman.analysis.chem_priors import band_scores as bs


def _row(center, lo, hi, biomolecule, tier="core"):
    return ba.BandAssignment(center_cm1=center, lo_cm1=lo, hi_cm1=hi, biomolecule=biomolecule,
                             mode="m", source="Movasaghi 2007", source_confidence=tier, n_sources=1)


def test_specific_bands_excludes_multi_class_rows():
    table = [_row(1004, 1000, 1006, "protein (phenylalanine)"),
             _row(2850, 2840, 2860, "lipid"),
             _row(1450, 1440, 1460, "protein and lipid")]          # shared -> excluded
    spec = bs.specific_bands(table)
    assert [r.center_cm1 for r in spec["protein"]] == [1004]
    assert [r.center_cm1 for r in spec["lipid"]] == [2850]
    assert all(1450 not in [r.center_cm1 for r in rs] for rs in spec.values())


def test_shipped_asset_specific_band_counts():
    spec = bs.specific_bands(ba.load_band_assignments())
    assert len(spec["protein"]) == 14
    assert len(spec["lipid"]) == 9
    # 8 since the 2026-07-21 curation pass added the 811 cm-1 RNA A-form O-P-O backbone row.
    assert len(spec["nucleic acid"]) == 8
    assert len(spec.get("carbohydrate", [])) == 1      # why carbohydrate is not an axis (D2)


def test_rna_backbone_row_moves_only_the_nucleic_acid_axis():
    """Adding the 811 cm-1 row MOVES a shipped ML feature, so the blast radius is measured here
    rather than assumed. It is a nucleic-acid-SPECIFIC row, so ``specific_bands`` routes it to that
    axis alone: the protein and lipid columns -- and therefore ``lipid_protein_ratio``, the headline
    number for live/dead and nucleus-vs-cytoplasm -- must come out BIT-IDENTICAL.

    Probed with distinct random spectra rather than a flat one: equal values would hide a wrong
    binding, and on a flat spectrum every class scores the same by construction (D3)."""
    wn = np.linspace(370.0, 3100.0, 668)
    table = ba.load_band_assignments()
    without = [r for r in table if int(r.center_cm1) != 811]
    assert len(table) - len(without) == 1
    X = np.abs(np.random.default_rng(0).normal(size=(50, wn.size))) + 1.0

    s_with, s_without = bs.band_scores(wn, X, table), bs.band_scores(wn, X, without)
    assert np.array_equal(s_with["protein"], s_without["protein"])
    assert np.array_equal(s_with["lipid"], s_without["lipid"])
    r_with, _ = bs.lipid_protein_ratio(s_with)
    r_without, _ = bs.lipid_protein_ratio(s_without)
    assert np.array_equal(r_with, r_without)
    # the nucleic-acid axis DOES move -- that is the point of adding the row
    assert not np.array_equal(s_with["nucleic acid"], s_without["nucleic acid"])


def test_score_matrix_reports_measured_overlap():
    """D1: coupling is COMPUTED, not asserted. Protein/lipid must be non-zero on the real asset
    (amide I 1655/1670 sits on the lipid C=C 1660); protein/nucleic must be ~0.

    **0.251 -> 0.1089**, in two steps on consecutive days. 0.117 appears in older notes as an
    intermediate and is not a value this code can now produce.

    2026-07-21, ``membership_kernel`` became bin-integrated and unit-mass. The 0.251 was inflated by
    exactly the defect that removed: the two amide I rows are the WIDEST in the table (sigma 7.5,
    because the literature disagrees most about where amide I sits) and they alone carried 47% of
    the protein column's mass, so the protein axis was largely a copy of the one region that
    overlaps lipid. That is a genuine drop in measured coupling, not a rescale.

    2026-07-22, the cosine moved to closed form. The interim 0.117 was the SAMPLED value at the
    shipped 668-channel grid and was 7.8% above the truth -- see the grid-independence test below
    for why sampling this quantity at all was the mistake. The tolerance here is tight because the
    value is now exact rather than converged-to."""
    wn = np.linspace(370.0, 3100.0, 668)
    sm = bs.score_matrix(wn, ba.load_band_assignments())
    i = sm.classes.index("protein")
    j = sm.classes.index("lipid")
    k = sm.classes.index("nucleic acid")
    assert sm.overlap[i, j] == pytest.approx(0.1089, abs=0.001)
    assert sm.overlap[i, k] == pytest.approx(0.0, abs=0.01)
    assert sm.overlap[i, i] == pytest.approx(1.0, abs=1e-6)


def test_the_overlap_is_a_property_of_the_table_not_of_the_instrument():
    """D1 is published as structural and session-independent, so it must not move with the grid.

    It nearly stopped being so. While ``membership_kernel`` was point-SAMPLED, the cosine of the
    L2-normalised columns converged as the sampling refined and was grid-invariant to ~1%
    (0.2533 / 0.2511 / 0.2536 at 334 / 668 / 20000 channels). Bin-integrating the kernel put a bin
    WIDTH into every entry, and the sampled cosine stopped converging that way: 0.1387 / 0.1174 /
    0.1089 over the same grids -- a 0.0298 spread against the old 0.0025, i.e. 12x worse, and a
    334-channel instrument would have failed the test above. That is the same defect class the
    kernel change set out to remove, relocated into the statistic least able to tolerate it.

    Two Gaussians have a closed-form overlap integral, so the honest fix is to stop sampling: the
    value is now a property of the curated table alone. This test pins that -- it fails if anyone
    reintroduces a grid into ``ScoreMatrix.overlap``.
    """
    table = ba.load_band_assignments()
    grids = [np.linspace(370.0, 3100.0, n) for n in (334, 668, 2003, 20000)]
    # ...and a NON-UNIFORM axis, because the app's real WITec grid is ~4.80 cm-1 per channel at 370
    # and ~3.47 at 3100. A uniform-only check would miss a bin-width dependence entirely.
    grids.append(370.0 + (3100.0 - 370.0) * np.linspace(0.0, 1.0, 668) ** 1.15)
    values = []
    for wn in grids:
        sm = bs.score_matrix(wn, table)
        values.append(sm.overlap[sm.classes.index("protein"), sm.classes.index("lipid")])
    spread = max(values) - min(values)
    assert spread < 1e-9, (
        f"protein/lipid overlap moved with the measurement axis: {values} (spread {spread:.2e}). "
        "D1 is reported as a structural property of the band table -- if it depends on the "
        "instrument, two labs reading the same table publish different coupling.")


def test_class_column_mass_is_the_sum_of_its_rows_confidence_weights():
    """Score-level consequence of the 2026-07-21 unit-mass kernel: a class column's mass is exactly
    ``sum(kappa)`` over that class's specific rows — a number readable straight off the curated
    table, on any detector grid. Before, it was ``sum(kappa * sigma * sqrt(2 pi) / bin width)``, so
    it depended on how wide the literature's disagreement was AND on the instrument."""
    wn = np.linspace(370.0, 3100.0, 668)
    table = ba.load_band_assignments()
    sm = bs.score_matrix(wn, table)
    spec = bs.specific_bands(table)
    for i, c in enumerate(sm.classes):
        expect = sum(ba.confidence_kappa(r.source_confidence) for r in spec[c])
        assert sm.mass[i] == pytest.approx(expect, rel=1e-9), f"class {c} column mass"
    assert {c: round(float(m), 6) for c, m in zip(sm.classes, sm.mass)} == \
        {"protein": 10.0, "lipid": 7.0, "nucleic acid": 6.0}


def test_the_narrowest_curated_row_actually_reaches_the_nucleic_acid_score():
    """Regression guard tied to a REAL loss of curated evidence. The 811 cm-1 RNA A-form backbone
    row was admitted deliberately (six independent lineages), but its sigma of 0.5 is far below the
    ~4.1 cm-1 channel spacing, so the point-sampled kernel handed it 0.019% of the nucleic-acid
    column on the real WITec axis (0.48% on the uniform stand-in probed below) — present in the
    table, absent from the feature, a 437x under-count. It now carries its tier weight and nothing
    more: 0.5 of the column's 6.0."""
    wn = np.linspace(370.0, 3100.0, 668)
    table = ba.load_band_assignments()
    row811 = next(r for r in table if int(r.center_cm1) == 811)
    sm = bs.score_matrix(wn, table)
    col = float(sm.mass[sm.classes.index("nucleic acid")])
    assert float(ba.membership_kernel(wn, row811).sum()) / col == pytest.approx(0.5 / 6.0, rel=1e-6)


def test_score_matrix_omits_classes_with_no_specific_bands():
    table = [_row(1004, 1000, 1006, "protein (phenylalanine)")]
    sm = bs.score_matrix(np.linspace(900.0, 1100.0, 200), table)
    assert sm.classes == ("protein",)


def test_boosted_class_scores_higher():
    wn = np.linspace(900.0, 1100.0, 400)
    table = [_row(1004, 1000, 1006, "protein (phenylalanine)"),
             _row(1094, 1088, 1100, "nucleic acid (DNA/RNA backbone)")]
    flat = np.ones((1, wn.size))
    boosted = flat.copy()
    boosted[0, np.abs(wn - 1004) < 3] += 5.0
    s_flat = bs.band_scores(wn, flat, table)
    s_boost = bs.band_scores(wn, boosted, table)
    assert s_boost["protein"][0] > s_flat["protein"][0]
    assert s_boost["nucleic acid"][0] == pytest.approx(s_flat["nucleic acid"][0], rel=1e-9)


def test_kernel_scale_invariance_but_not_band_addition(monkeypatch):
    """D3: the score is a weighted MEAN. Duplicating EVERY band of a class (a pure kernel rescale)
    leaves it unchanged; adding ONE band legitimately moves it (a new sample in the mean)."""
    wn = np.linspace(900.0, 1100.0, 400)
    rng = np.random.default_rng(0)
    X = rng.normal(size=(3, wn.size))
    one = [_row(1004, 1000, 1006, "protein (phenylalanine)")]
    doubled = one * 2                                    # every band duplicated -> kernel x2
    plus_other = one + [_row(1032, 1028, 1035, "protein (phenylalanine)")]
    base = bs.band_scores(wn, X, one)["protein"]
    assert bs.band_scores(wn, X, doubled)["protein"] == pytest.approx(base, rel=1e-9)
    assert not np.allclose(bs.band_scores(wn, X, plus_other)["protein"], base)


def test_cross_class_comparability_on_a_flat_spectrum():
    """D3: on a flat spectrum every class scores the same value regardless of band count."""
    wn = np.linspace(370.0, 3100.0, 668)
    flat = np.ones((1, wn.size))
    s = bs.band_scores(wn, flat, ba.load_band_assignments())
    vals = [s[c][0] for c in ("protein", "lipid", "nucleic acid")]
    assert vals[0] == pytest.approx(vals[1], rel=1e-6)
    assert vals[0] == pytest.approx(vals[2], rel=1e-6)


def test_kappa_cancels_for_a_single_band():
    """A one-band class is kappa-invariant: the score is a MEAN, so the tier weight appears in both
    numerator and denominator and cancels. This pins the scale, NOT the tier weighting."""
    wn = np.linspace(990.0, 1020.0, 400)
    core = bs.band_scores(wn, np.ones((1, wn.size)),
                          [_row(1004, 1000, 1006, "protein (x)", tier="core")])["protein"][0]
    ext = bs.band_scores(wn, np.ones((1, wn.size)),
                         [_row(1004, 1000, 1006, "protein (x)", tier="extended")])["protein"][0]
    assert ext == pytest.approx(core, rel=1e-9)


def test_extended_band_is_down_weighted_within_a_mixed_class():
    """The case where kappa genuinely changes the answer: a class holding one core and one extended
    band, over a spectrum peaked on the EXTENDED band. The extended evidence must count for half
    (band_assignments._KAPPA), pulling the score below the equal-weight projection."""
    wn = np.linspace(900.0, 1200.0, 600)
    core_row = _row(1004, 1000, 1006, "protein (x)", tier="core")
    ext_row = _row(1128, 1120, 1136, "protein (x)", tier="extended")
    X = np.ones((1, wn.size))
    X[0, np.abs(wn - 1128) < 4] += 10.0                  # the peak sits on the extended band

    # Unit-amplitude kernels, independent of whatever kappa the loader applies.
    g_core = ba.membership_kernel(wn, core_row) / ba.confidence_kappa("core")
    g_ext = ba.membership_kernel(wn, ext_row) / ba.confidence_kappa("extended")

    def _project(w_core, w_ext):
        col = w_core * g_core + w_ext * g_ext
        return float((X[0] @ col) / col.sum())

    got = bs.band_scores(wn, X, [core_row, ext_row])["protein"][0]
    assert got == pytest.approx(_project(1.0, 0.5), rel=1e-9)   # kappa pinned literally
    assert got < _project(1.0, 1.0) - 0.05                      # equal weighting scores higher


def test_zero_kernel_mass_gives_nan_not_inf():
    """A class whose bands all fall outside the measured window must not silently score 0."""
    wn = np.linspace(370.0, 500.0, 200)
    table = [_row(2850, 2840, 2860, "lipid")]          # entirely outside wn
    s = bs.band_scores(wn, np.ones((1, wn.size)), table)
    assert np.isnan(s["lipid"][0])


def test_ratio_rejects_nonpositive_and_tiny_denominators():
    """D6: a sign-only guard is not enough — a denominator of 1e-9 is positive yet yields a ~1e9
    ratio that would collapse every other cell under pyqtgraph autorange."""
    scores = {"protein": np.array([1.0, 2.0, 0.0, -0.5, 1e-9]),
              "lipid":   np.array([2.0, 1.0, 1.0,  1.0, 1.0])}
    ratio, counts = bs.lipid_protein_ratio(scores)
    assert ratio[0] == pytest.approx(2.0)
    assert ratio[1] == pytest.approx(0.5)
    assert np.isnan(ratio[2]) and np.isnan(ratio[3]) and np.isnan(ratio[4])
    assert counts["n_nonpositive"] == 2          # 0.0 and -0.5
    assert counts["n_below_eps"] == 1            # 1e-9


def test_ratio_unavailable_when_no_positive_denominator():
    scores = {"protein": np.array([0.0, -1.0]), "lipid": np.array([1.0, 1.0])}
    ratio, counts = bs.lipid_protein_ratio(scores)
    assert ratio is None
    assert counts["n_nonpositive"] == 2


def test_ratio_unavailable_when_an_operand_class_is_missing():
    """score_matrix() OMITS a class with no class-specific rows, so a scores dict lacking either
    operand is a state this module itself produces. The axis must report as unavailable, not raise."""
    for scores in ({"protein": np.array([1.0, 2.0, 3.0])},
                   {"lipid": np.array([1.0, 2.0, 3.0])},
                   {}):
        ratio, counts = bs.lipid_protein_ratio(scores)
        assert ratio is None
        assert counts == {"n_nonpositive": 0, "n_below_eps": 0}


def test_labels_and_columns_say_associated_bands():
    """Spec §1: every user-visible string AND every export column says 'associated bands'."""
    for text in bs.score_labels().values():
        assert "associated bands" in text.lower() or "band ratio" in text.lower()
    cols = bs.score_columns()
    assert cols["protein"] == "protein_assoc_band_score"
    assert cols["nucleic acid"] == "nucleic_acid_assoc_band_score"
    assert cols[bs.RATIO_KEY] == "lipid_protein_band_ratio"
    assert set(bs.score_labels()) == set(cols)
