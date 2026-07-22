"""Unit tests for the Qt-free chem-priors band-assignment loader + geometry (ML-spec §6.5).

Covers the three families the viewer relies on: (a) schema validation (rejects malformed / unknown-field
/ out-of-order rows), (b) the measured-window partition (in/out, multi-membership preserved, nothing
dropped), and (c) the confidence->opacity + range->region/kernel mappings. Plus an integration check
that the SHIPPED asset loads, validates, fingerprints, and traces every row to a cited source.
"""
import copy
import math

import numpy as np
import pytest

from raman.analysis.chem_priors import band_assignments as ba


def _row(**over):
    base = dict(center_cm1=1004.0, lo_cm1=1000.0, hi_cm1=1006.0,
                biomolecule="protein (phenylalanine)", mode="ring breathing",
                source="Movasaghi 2007", source_confidence="core", n_sources=3)
    base.update(over)
    return base


# ---- (a) schema validation ---------------------------------------------------------------------

def test_parses_a_wellformed_row():
    rows = ba.parse_assignment_rows([_row()])
    assert len(rows) == 1
    r = rows[0]
    assert isinstance(r, ba.BandAssignment)
    assert r.center_cm1 == 1004.0 and r.n_sources == 3


def test_rejects_unknown_field():
    with pytest.raises(ValueError, match="unknown field"):
        ba.parse_assignment_rows([_row(extra_col=1)])


def test_rejects_missing_field():
    bad = _row()
    del bad["mode"]
    with pytest.raises(ValueError, match="missing field"):
        ba.parse_assignment_rows([bad])


def test_rejects_non_monotonic_range():
    # center outside [lo, hi] must be refused, not clamped.
    with pytest.raises(ValueError, match="lo_cm1 <= center_cm1 <= hi_cm1"):
        ba.parse_assignment_rows([_row(center_cm1=1200.0)])


def test_rejects_bad_confidence_tier():
    with pytest.raises(ValueError, match="source_confidence"):
        ba.parse_assignment_rows([_row(source_confidence="maybe")])


def test_rejects_bool_or_zero_n_sources():
    # bool is a subclass of int in Python — the validator must not accept True as n_sources.
    with pytest.raises(ValueError, match="n_sources"):
        ba.parse_assignment_rows([_row(n_sources=True)])
    with pytest.raises(ValueError, match="n_sources"):
        ba.parse_assignment_rows([_row(n_sources=0)])


def test_rejects_nonfinite_center():
    with pytest.raises(ValueError, match="finite number"):
        ba.parse_assignment_rows([_row(center_cm1=float("nan"))])


def test_rejects_empty_biomolecule():
    with pytest.raises(ValueError, match="biomolecule"):
        ba.parse_assignment_rows([_row(biomolecule="  ")])


def test_source_registry_enforced_when_supplied():
    with pytest.raises(ValueError, match="source registry"):
        ba.parse_assignment_rows([_row(source="Made Up 2099")],
                                 sources={"Movasaghi 2007": {}})
    # in-registry passes
    ba.parse_assignment_rows([_row(source="Movasaghi 2007")], sources={"Movasaghi 2007": {}})


def test_rows_returned_sorted_by_center():
    rows = ba.parse_assignment_rows([_row(center_cm1=1450.0, lo_cm1=1440.0, hi_cm1=1460.0),
                                     _row(center_cm1=1004.0)])
    assert [r.center_cm1 for r in rows] == [1004.0, 1450.0]


# ---- (b) measured-window partition -------------------------------------------------------------

def test_in_window_partition_keeps_everything():
    rows = ba.parse_assignment_rows([
        _row(center_cm1=1004.0),                                   # inside
        _row(center_cm1=2850.0, lo_cm1=2840.0, hi_cm1=2860.0,      # outside (above)
             biomolecule="lipid", mode="CH2 sym stretch"),
        _row(center_cm1=400.0, lo_cm1=395.0, hi_cm1=405.0,         # outside (below)
             biomolecule="carbohydrate (glycogen)", mode="ring"),
    ])
    wn = np.linspace(600.0, 1800.0, 500)
    inside, outside = ba.assignments_in_window(rows, wn)
    assert [r.center_cm1 for r in inside] == [1004.0]
    assert sorted(r.center_cm1 for r in outside) == [400.0, 2850.0]
    # nothing dropped
    assert len(inside) + len(outside) == len(rows)


def test_window_boundaries_inclusive():
    rows = ba.parse_assignment_rows([_row(center_cm1=600.0, lo_cm1=598.0, hi_cm1=602.0)])
    inside, outside = ba.assignments_in_window(rows, np.array([600.0, 1800.0]))
    assert len(inside) == 1 and not outside


def test_multi_membership_rows_are_independent_and_preserved():
    # An overlapping row (protein AND lipid) stays ONE row with BOTH classes — never split or merged.
    rows = ba.parse_assignment_rows([_row(center_cm1=1450.0, lo_cm1=1440.0, hi_cm1=1460.0,
                                          biomolecule="protein and lipid",
                                          mode="CH2 deformation")])
    inside, _ = ba.assignments_in_window(rows, np.linspace(600.0, 1800.0, 100))
    assert len(inside) == 1
    assert inside[0].classes == [ba.CLASS_PROTEIN, ba.CLASS_LIPID]


def test_empty_window_puts_everything_outside():
    rows = ba.parse_assignment_rows([_row()])
    inside, outside = ba.assignments_in_window(rows, np.array([]))
    assert not inside and len(outside) == 1
    inside2, outside2 = ba.assignments_in_window(rows, None)
    assert not inside2 and len(outside2) == 1


# ---- (c) confidence->opacity and range->region/kernel ------------------------------------------

def test_confidence_to_opacity_ordering():
    assert ba.confidence_to_opacity("core") > ba.confidence_to_opacity("extended") > 0.0
    # unknown tier degrades to a faint default, never raises
    assert ba.confidence_to_opacity("???") == pytest.approx(0.10)


def test_confidence_kappa_ordering_and_bounds():
    assert 0.0 < ba.confidence_kappa("extended") < ba.confidence_kappa("core") <= 1.0


def test_range_to_region_orders_low_high():
    assert ba.range_to_region(ba.BandAssignment(1004, 1006, 1000, "p", "m", "s", "core", 1)) == (1000.0, 1006.0)


def test_range_sigma_is_quarter_width():
    assert ba.range_sigma(1650.0, 1680.0) == pytest.approx((1680.0 - 1650.0) / 4.0)


def test_membership_kernel_peaks_at_the_curated_center_not_the_midpoint():
    """The kernel must peak at the row's CITED center_cm1, not at (lo+hi)/2. Probed with a genuinely
    asymmetric row (real amide I: centre 1655 inside 1650-1680, midpoint 1665) so the two candidates
    are distinct — a kernel centred on the midpoint fails this."""
    wn = np.linspace(1600.0, 1720.0, 1201)
    core = ba.BandAssignment(1655.0, 1650.0, 1680.0, "protein", "amide I", "Talari 2015", "core", 3)
    g = ba.membership_kernel(wn, core)
    assert wn[int(np.argmax(g))] == pytest.approx(1655.0, abs=0.2)     # curated centre
    assert wn[int(np.argmax(g))] != pytest.approx(1665.0, abs=0.2)     # NOT the midpoint
    assert g.sum() == pytest.approx(1.0, rel=1e-9)                     # kappa=1 for a core row
    # width still comes from the range: ~95% of the mass within +-2 sigma of the centre
    sigma = (1680.0 - 1650.0) / 4.0
    within = g[(wn >= 1655.0 - 2 * sigma) & (wn <= 1655.0 + 2 * sigma)].sum()
    assert within / g.sum() > 0.9
    # extended tier of the same geometry is uniformly fainter
    ext = ba.BandAssignment(1655.0, 1650.0, 1680.0, "protein", "amide I", "Talari 2015", "extended", 1)
    assert ba.membership_kernel(wn, ext).max() < g.max()


def test_membership_kernel_degenerate_range_is_a_delta():
    wn = np.array([998.0, 1000.0, 1002.0, 1004.0])
    pt = ba.BandAssignment(1000.0, 1000.0, 1000.0, "protein", "m", "Movasaghi 2007", "core", 1)
    g = ba.membership_kernel(wn, pt)
    assert g[np.argmax(g)] == pytest.approx(1.0)
    assert (g > 0).sum() == 1                                   # exactly one non-zero sample


def test_degenerate_range_outside_the_window_contributes_nothing():
    """A lo==hi row (every source reports the same single wavenumber) is schema-legal, and the
    delta branch used to place its full kappa on the NEAREST sample however far away the centre
    was — so an unmeasured band voted at full strength from the window edge. That is the same
    smuggling the finite outer bin edges rule out for sigma>0; the two branches must agree."""
    wn = np.linspace(370.0, 3100.0, 668)
    inside = ba.BandAssignment(1004.0, 1004.0, 1004.0, "protein", "m", "Movasaghi 2007", "core", 1)
    outside = ba.BandAssignment(3400.0, 3400.0, 3400.0, "protein", "m", "Movasaghi 2007", "core", 1)
    assert float(ba.membership_kernel(wn, inside).sum()) == pytest.approx(1.0)
    assert float(ba.membership_kernel(wn, outside).sum()) == 0.0
    # ... and the boundary is the outer bin EDGE, not the outermost sample
    edge = float(ba.grid_bin_edges(wn)[-1])
    just_in = ba.BandAssignment(edge - 0.01, edge - 0.01, edge - 0.01, "protein", "m",
                                "Movasaghi 2007", "core", 1)
    just_out = ba.BandAssignment(edge + 0.01, edge + 0.01, edge + 0.01, "protein", "m",
                                 "Movasaghi 2007", "core", 1)
    assert float(ba.membership_kernel(wn, just_in).sum()) == pytest.approx(1.0)
    assert float(ba.membership_kernel(wn, just_out).sum()) == 0.0


def test_kernel_needs_two_samples_to_have_any_bin_geometry():
    """A single-sample axis has no spacing, so no bin width, so no defensible mass — RAISE.

    This originally returned zeros. That is worse than an error: ``membership_kernel([1660.0], r)``
    answering ``[0.]`` reads as "this band has no membership at 1660", which is a wrong scientific
    answer rather than a refusal, and a committed figure brief makes exactly that call. An empty
    axis still returns an empty array — there is no question being asked there, so nothing to refuse.
    """
    one = np.array([1004.0])
    row = ba.BandAssignment(1004.0, 1000.0, 1008.0, "protein", "m", "Movasaghi 2007", "core", 1)
    pt = ba.BandAssignment(1004.0, 1004.0, 1004.0, "protein", "m", "Movasaghi 2007", "core", 1)
    for r in (row, pt):
        with pytest.raises(ValueError, match="at least 2 wavenumber samples"):
            ba.membership_kernel(one, r)
    assert ba.membership_kernel(np.array([]), row).shape == (0,)


# ---- biomolecule classes + colour --------------------------------------------------------------

def test_biomolecule_classes_single_and_overlap():
    assert ba.biomolecule_classes("protein (phenylalanine)") == [ba.CLASS_PROTEIN]
    assert ba.biomolecule_classes("lipid") == [ba.CLASS_LIPID]
    assert ba.biomolecule_classes("nucleic acid (adenine)") == [ba.CLASS_NUCLEIC]
    assert ba.biomolecule_classes("carbohydrate (glycogen)") == [ba.CLASS_CARB]
    # order follows first appearance in the string (overlap preserved)
    assert ba.biomolecule_classes("protein (amide III); also nucleic acid (PO2-)") == \
        [ba.CLASS_PROTEIN, ba.CLASS_NUCLEIC]
    assert ba.biomolecule_classes("nonsense") == [ba.CLASS_OTHER]


def test_backbone_keyword_does_not_leak_protein_into_nucleic_acid():
    # regression: "DNA/RNA backbone" must NOT be classed as protein (the phosphodiester backbone is
    # nucleic-acid), while a genuine "protein (backbone)" row still is.
    assert ba.biomolecule_classes("nucleic acid (DNA/RNA backbone)") == [ba.CLASS_NUCLEIC]
    assert ba.biomolecule_classes("nucleic acid (cytosine); also DNA/RNA backbone") == [ba.CLASS_NUCLEIC]
    assert ba.biomolecule_classes("protein (backbone)") == [ba.CLASS_PROTEIN]


def test_shipped_pure_nucleic_bands_are_nucleic_only():
    # 785 (pyrimidine/backbone) and 1094 (PO2- phosphodiester) are pure nucleic-acid — no protein class.
    rows = {int(r.center_cm1): r for r in ba.load_band_assignments()}
    for c in (785, 1094):
        assert rows[c].classes == [ba.CLASS_NUCLEIC], f"band {c} misclassified: {rows[c].classes}"
        assert rows[c].primary_class == ba.CLASS_NUCLEIC


def test_class_colors_are_distinct_and_cover_every_class():
    for cls in ba.CLASS_ORDER:
        assert cls in ba.CLASS_COLORS
    cols = list(ba.CLASS_COLORS.values())
    assert len(set(cols)) == len(cols)          # no two classes share a colour


# ---- content fingerprint -----------------------------------------------------------------------

def test_fingerprint_is_key_order_independent_but_value_sensitive():
    rows = [_row()]
    fp = ba.compute_fingerprint(rows)
    reordered = [dict(reversed(list(rows[0].items())))]
    assert ba.compute_fingerprint(reordered) == fp             # key order does not matter
    mutated = [_row(center_cm1=1005.0)]
    assert ba.compute_fingerprint(mutated) != fp               # a value edit does


# ---- integration: the shipped asset ------------------------------------------------------------

def test_shipped_asset_loads_and_validates():
    asset = ba.load_band_assignment_asset()
    assert asset.schema_version == ba.SCHEMA_VERSION
    assert len(asset.assignments) >= 30
    # every row traces to a source that is documented in the asset's registry
    for r in asset.assignments:
        assert r.source in asset.sources
    # coverage across the four biomolecule families the spec asks for
    seen = set()
    for r in asset.assignments:
        seen.update(r.classes)
    assert {ba.CLASS_PROTEIN, ba.CLASS_LIPID, ba.CLASS_NUCLEIC, ba.CLASS_CARB} <= seen
    # overlap is actually represented (multi-contributor rows exist)
    assert any(len(r.classes) > 1 for r in asset.assignments)


def test_shipped_asset_fingerprint_matches():
    # guards against a silent edit to the scientific table without re-stamping
    asset = ba.load_band_assignment_asset(verify_fingerprint=True)
    assert asset.fingerprint  # a fingerprint is actually stored


# ---- the curated RNA A-form backbone row (2026-07-21 curation pass) ----------------------------

def test_shipped_asset_carries_the_rna_a_form_backbone_row():
    """The ~811 cm-1 O-P-O phosphodiester symmetric stretch, the A-form (RNA) backbone marker.

    Values are pinned literally because they are the CURATION DECISION, not an implementation
    detail: centre 811 is the modal centre across six independent measurement-grade lineages and
    is what both tier-1 sources that read the band directly off unmixed single-cell spectra report
    (Chan 2009, Ilin 2015); lo..hi = 811..813 is the min..max of those six reported centres. The
    tier-3 corroborators (polarized oriented fibers; normal-coordinate calculation) deliberately do
    NOT widen the range -- see docs/planning/band-assignment-curation-requests.md.
    """
    rows = {int(r.center_cm1): r for r in ba.load_band_assignments()}
    assert 811 in rows, "the RNA A-form O-P-O backbone marker is missing from the curated table"
    r = rows[811]
    assert (r.lo_cm1, r.hi_cm1) == (811.0, 813.0)
    assert r.classes == [ba.CLASS_NUCLEIC], f"must be nucleic-acid-only, got {r.classes}"
    assert r.source_confidence == "extended"      # conformation marker, not a chemical-identity one
    assert r.n_sources == 6
    assert "A-form" in r.biomolecule or "A-form" in r.mode


def test_rna_backbone_row_sits_in_the_previously_uncovered_785_to_830_gap():
    """Criterion G (gap value): before this row, a real effect at 811 rendered as 'No curated
    assignment covers this spectral region'. Probes the ACTUAL coverage, not the row's own numbers:
    no OTHER curated row's [lo, hi] may reach 811."""
    rows = ba.load_band_assignments()
    covering = [r for r in rows if r.lo_cm1 <= 811.0 <= r.hi_cm1]
    assert [int(r.center_cm1) for r in covering] == [811], \
        f"811 should be covered by exactly the new row, got {[r.center_cm1 for r in covering]}"


def _witec_like_grid(n=668, lo=374.0, hi=3096.8, end_ratio=0.7224):
    """A NON-uniform axis with the character of the real WITec detector grid this app runs on:
    668 channels over 374..3097 cm-1 whose spacing shrinks monotonically from ~4.80 to ~3.47 cm-1
    (grating dispersion). ``np.linspace`` is NOT a stand-in for it -- a uniform grid cannot expose a
    kernel that is right only for constant bin widths."""
    a = 2.0 / (1.0 + float(end_ratio))
    t = np.linspace(0.0, 1.0, n)
    return lo + (hi - lo) * (a * t + (1.0 - a) * t * t)


def test_witec_like_grid_fixture_really_is_non_uniform():
    """The non-uniform fixture must actually be non-uniform, or every test built on it is vacuous."""
    d = np.diff(_witec_like_grid())
    assert (d > 0).all()
    assert d[-1] / d[0] == pytest.approx(0.7224, rel=0.01)      # ~38% denser at the CH-stretch end
    # a linear-dispersion model of the measured 4.80 -> 3.47 cm-1 profile; it reproduces the RATIO
    # (which is what the density tests probe) to within 1%, the endpoints to within ~1.3%
    assert d[0] == pytest.approx(4.74, abs=0.02)
    assert d[-1] == pytest.approx(3.43, abs=0.02)


def test_grid_bin_edges_are_the_sample_midpoints_on_a_non_uniform_axis():
    """Bin edges are derived from the MIDPOINTS between samples, so each sample owns its Voronoi
    cell and the bins tile the axis with no gap and no overlap. The outer bins are closed by half
    of the nearest interior spacing -- deliberately FINITE, so a band centred outside the measured
    window cannot dump its whole mass into an edge bin and masquerade as measured.

    Probed on an axis whose four spacings are all DISTINCT, so a formula that assumes a constant
    step (or that reuses one spacing for both ends) cannot pass by coincidence."""
    wn = np.array([100.0, 104.0, 110.0, 112.0, 122.0])          # steps 4, 6, 2, 10 -- all distinct
    e = ba.grid_bin_edges(wn)
    assert e.size == wn.size + 1
    assert list(e) == [98.0, 102.0, 107.0, 111.0, 117.0, 127.0]
    assert (np.diff(e) > 0).all()                               # no zero/negative-width bins
    # the outer half-bins use their OWN end spacing (2.0 low, 5.0 high), not a shared one
    assert wn[0] - e[0] == pytest.approx(2.0)
    assert e[-1] - wn[-1] == pytest.approx(5.0)


def test_grid_bin_edges_refuse_an_unordered_axis():
    """Midpoint edges are only meaningful on a non-decreasing axis. Both scrambles below were
    MEASURED against the unguarded code and both fail silently rather than loudly: [100,120,105,110]
    yields a bin of NEGATIVE width and hence a membership mass of -0.68, and [100,110,105,120]
    yields all-positive masses attached to the WRONG channels. Refuse and say so rather than compute
    a quietly wrong prior (the same contract ``RamanPreprocessor.fit`` enforces upstream).

    Equal neighbours are legal — a duplicated channel is a zero-width bin, which is harmless."""
    for scrambled in ([100.0, 120.0, 105.0, 110.0], [100.0, 110.0, 105.0, 120.0]):
        with pytest.raises(ValueError, match="non-decreasing"):
            ba.grid_bin_edges(np.array(scrambled))
    e = ba.grid_bin_edges(np.array([100.0, 104.0, 104.0, 110.0]))
    assert list(e) == [98.0, 102.0, 104.0, 107.0, 113.0]
    assert (np.diff(e) >= 0).all()


def test_membership_kernel_mass_is_invariant_to_grid_phase_and_density():
    """THE property the bin-integrated kernel exists to guarantee, and the regression guard against
    reverting to point sampling.

    A row's total contribution to a class column must be a property of the ROW, not of where the
    detector's channels happen to fall. Point sampling failed that badly: on the app's own cropped
    grid the shipped 1004 phenylalanine row (sigma 1.5) sampled at 0.96 of nominal only because a
    channel landed near 1004 by luck -- half a bin over it fell to 0.39, a 2.4x swing on a
    textbook-solid CORE band -- and the 811 RNA row (sigma 0.5) swung by a factor of 2153.
    Integrating the Gaussian over each bin makes the total an erf difference between the OUTER
    window edges only, so the interior partition drops out identically.

    Scanned across 41 grid phases AND across three sampling densities AND onto the non-uniform
    WITec-like axis. Tolerance 1e-9 (relative) is not slack: the only residual dependence is the
    Gaussian tail beyond the window edge, which is < 1e-300 for these interior rows."""
    rows = {int(r.center_cm1): r for r in ba.load_band_assignments()}
    lin = np.linspace(370.0, 3100.0, 668)
    dw = float(lin[1] - lin[0])
    probes = (811, 830, 853, 1004, 1655)       # sigma 0.5, 1.75, 2.0, 1.5, 7.5 -- distinct widths
    for c in probes:
        r = rows[c]
        masses = [float(ba.membership_kernel(lin + s, r).sum())
                  for s in np.linspace(0.0, dw, 41)]
        assert min(masses) > 0.0, f"row {c} lost all its mass at some grid phase"
        assert max(masses) / min(masses) - 1.0 < 1e-9, \
            f"row {c} mass swings {max(masses) / min(masses):.4g}x with grid phase"
        # ... and the same total on coarser/finer/non-uniform samplings of the same window
        for other in (np.linspace(370.0, 3100.0, 334), np.linspace(370.0, 3100.0, 2003),
                      _witec_like_grid()):
            assert float(ba.membership_kernel(other, r).sum()) == \
                pytest.approx(masses[0], rel=1e-9), f"row {c} mass depends on grid density"


def test_membership_kernel_does_not_reweight_bands_by_local_grid_density():
    """A point-sampled kernel counts SAMPLES, so a spectral region the detector happens to sample
    densely is silently up-weighted. The real WITec axis is ~38% denser at 3097 than at 374 cm-1,
    which inflated the CH-stretch bands relative to the fingerprint ones for no physical reason.

    Probed with two rows of IDENTICAL width (sigma 5.0) placed in the sparse and dense halves of
    the non-uniform axis: their masses must match. The point-sampled kernel gives 1.29x here, and
    on the real axis it moved the lipid class's above-2700 mass fraction from 42.0% to 46.4%."""
    wn = _witec_like_grid()
    sparse = ba.BandAssignment(800.0, 790.0, 810.0, "protein", "m", "Movasaghi 2007", "core", 1)
    dense = ba.BandAssignment(2900.0, 2890.0, 2910.0, "lipid", "m", "Movasaghi 2007", "core", 1)
    assert sparse.sigma == dense.sigma                          # only the position differs
    m_sparse = float(ba.membership_kernel(wn, sparse).sum())
    m_dense = float(ba.membership_kernel(wn, dense).sum())
    assert m_dense / m_sparse == pytest.approx(1.0, rel=1e-9)


def test_row_total_mass_is_the_confidence_weight_not_the_range_width():
    """DESIGN decision (2026-07-21): each row is normalised to UNIT mass before ``kappa``, so
    ``lo..hi`` controls the SPREAD of a row's influence and never its TOTAL.

    ``lo_cm1..hi_cm1`` is the cross-study spread of the reported CENTRE -- how much the literature
    DISAGREES about where the band sits. Letting it set the total mass turned epistemic uncertainty
    into a weighting: the least-constrained assignments got the loudest vote. That is the same error
    ``band_interpretation._rank`` was corrected for, one module over.

    It also inverted ``confidence_kappa``: the extended 1265 cm-1 row (sigma 10.5, kappa 0.5) used
    to carry ~3x the mass of the CORE 1004 phenylalanine row (sigma 1.5, kappa 1.0) -- 3.1x on the
    uniform grid probed below, 3.0x on the real WITec axis -- the row we trust less outvoting the
    one we trust more, 3 to 1. After normalisation kappa is the only per-row weight, which is
    exactly what its docstring claims it is."""
    wn = np.linspace(370.0, 3100.0, 668)
    narrow = ba.BandAssignment(1004.0, 1003.0, 1005.0, "protein", "m", "Movasaghi 2007", "core", 1)
    wide = ba.BandAssignment(1004.0, 984.0, 1024.0, "protein", "m", "Movasaghi 2007", "core", 1)
    assert wide.sigma == pytest.approx(20.0 * narrow.sigma)     # a 20x width probe, not 1.1x
    assert float(ba.membership_kernel(wn, narrow).sum()) == pytest.approx(1.0, rel=1e-9)
    assert float(ba.membership_kernel(wn, wide).sum()) == pytest.approx(1.0, rel=1e-9)
    # kappa survives as the ONE per-row weight: same geometry, half the trust, half the mass
    ext = ba.BandAssignment(1004.0, 984.0, 1024.0, "protein", "m", "Movasaghi 2007", "extended", 1)
    assert float(ba.membership_kernel(wn, ext).sum()) == pytest.approx(0.5, rel=1e-9)
    # on the SHIPPED table: trust, not literature disagreement, now orders the two rows
    rows = {int(r.center_cm1): r for r in ba.load_band_assignments()}
    m1265 = float(ba.membership_kernel(wn, rows[1265]).sum())   # extended, sigma 10.5
    m1004 = float(ba.membership_kernel(wn, rows[1004]).sum())   # core,     sigma 1.5
    assert m1265 == pytest.approx(0.5 * m1004, rel=1e-6)


def test_kernel_mass_outside_the_measured_window_is_not_smuggled_back_in():
    """The outer bins are finite, so a row's mass is kappa times the fraction of its Gaussian the
    window actually MEASURES. A band centred outside the window keeps ~nothing (``band_scores``
    then reports NaN rather than a fabricated number), and a band sitting exactly on the window's
    outermost EDGE keeps exactly half. Re-normalising each row back to kappa would break both, and
    would let an unmeasured band vote at full strength."""
    wn = np.linspace(370.0, 3100.0, 668)
    outside = ba.BandAssignment(2850.0, 2840.0, 2860.0, "lipid", "m", "Movasaghi 2007", "core", 1)
    assert float(ba.membership_kernel(np.linspace(370.0, 500.0, 200), outside).sum()) < 1e-12
    # centred on the outer bin EDGE (half a channel past the last sample) -> exactly half retained
    edge = float(ba.grid_bin_edges(wn)[-1])
    assert edge == pytest.approx(3102.05, abs=0.01)
    on_edge = ba.BandAssignment(edge, edge - 10.0, edge + 10.0, "lipid", "m", "Movasaghi 2007",
                                "core", 1)
    assert float(ba.membership_kernel(wn, on_edge).sum()) == pytest.approx(0.5, rel=1e-9)
    # centred on the last SAMPLE, the outer half-bin is still measured -> a bit more than half
    on_last = ba.BandAssignment(3100.0, 3090.0, 3110.0, "lipid", "m", "Movasaghi 2007", "core", 1)
    assert float(ba.membership_kernel(wn, on_last).sum()) == pytest.approx(0.659, abs=0.002)


def test_membership_kernel_converges_to_the_delta_branch_as_the_range_narrows():
    """The sigma<=0 delta is not a special case bolted on the side: it is the limit of the
    bin-integrated kernel as the reported spread shrinks, so nothing jumps at the boundary."""
    wn = np.linspace(990.0, 1020.0, 8)                          # coarse: ~4.3 cm-1 bins
    delta = ba.membership_kernel(wn, ba.BandAssignment(1004.0, 1004.0, 1004.0, "protein", "m",
                                                       "Movasaghi 2007", "core", 1))
    tiny = ba.membership_kernel(wn, ba.BandAssignment(1004.0, 1003.999, 1004.001, "protein", "m",
                                                      "Movasaghi 2007", "core", 1))
    assert tiny == pytest.approx(delta, abs=1e-9)
    assert float(delta.sum()) == pytest.approx(1.0)


# ---- source registry: modality is recorded so criterion A can be re-applied ---------------------

def test_every_registered_source_records_its_kind_modality_and_tier():
    """Admitting PRIMARY papers alongside the four review compilations means two source kinds now
    coexist, and per criterion A different MODALITIES carry different evidential weight. Every
    registry entry must therefore say what it is, how it was measured, and which tier that puts it
    in -- otherwise a future reader cannot re-apply criterion A without re-reading the papers."""
    asset = ba.load_band_assignment_asset()
    assert len(asset.sources) >= 13
    for name, meta in asset.sources.items():
        for key in ("role", "source_kind", "modality", "evidence_tier"):
            assert isinstance(meta.get(key), str) and meta[key].strip(), \
                f"source {name!r} is missing a non-empty {key!r}"
        assert meta["source_kind"] in ("review compilation", "primary measurement",
                                       "primary computation"), \
            f"source {name!r} has an unrecognised source_kind {meta['source_kind']!r}"


def test_tier3_sources_are_registered_but_excluded_from_n_sources():
    """Criterion A: polarized-fiber, resonance/UVRR, SERS and computational sources may corroborate
    but must never be the warrant. They are kept in the registry (so the exclusion is auditable and
    re-checkable) and are explicitly marked tier-3."""
    asset = ba.load_band_assignment_asset()
    tier3 = {n for n, m in asset.sources.items() if m.get("evidence_tier", "").startswith("tier-3")}
    assert {"Benevides 1997", "Brown 1975"} <= tier3
    # ... and no row may name a tier-3 source as its PRIMARY citation
    for r in asset.assignments:
        assert r.source not in tier3, f"row {r.center_cm1} is warranted by tier-3 source {r.source}"


def test_provenance_caveats_document_how_n_sources_treats_primary_papers():
    """The registry now mixes review compilations and primary papers, so the counting rule is a
    provenance decision that has to travel WITH the asset, not live only in a planning doc.

    Asserted against the n_sources caveat SPECIFICALLY, and on the load-bearing phrases rather than
    on a single word: a bare `"primary" in text` check passes even after the two-source-kind rule is
    deleted, because "primary" also occurs in "never a row's primary 'source'" elsewhere in the same
    caveat. (Verified by mutation - the loose version of this test survived that edit.)"""
    caveats = ba.load_band_assignment_asset().provenance_caveats
    n_caveat = [c for c in caveats if "n_sources counts" in c]
    assert len(n_caveat) == 1, "expected exactly one caveat defining what n_sources counts"
    text = n_caveat[0].lower()
    for phrase in ("review compilations", "primary papers", "outranks", "tier-1/tier-2", "tier-3"):
        assert phrase in text, f"the n_sources caveat no longer states {phrase!r}"
    # and the modality tiers are defined in their own caveat
    assert any("tier-1 = unpolarized" in c and "tier-3 =" in c for c in caveats)


def test_tampered_fingerprint_is_rejected(tmp_path):
    import json
    from pathlib import Path
    doc = json.loads(Path(ba._ASSET_PATH).read_text(encoding="utf-8"))
    # A schema-VALID edit (n_sources stays a positive int) so validation passes and the fingerprint
    # check is what must catch the silent change.
    doc["assignments"][0]["n_sources"] = doc["assignments"][0]["n_sources"] + 1
    p = tmp_path / "tampered.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        ba.load_band_assignment_asset(p, verify_fingerprint=True)


def test_a_single_wavenumber_is_refused_not_answered_with_zero():
    """One sample defines no bin, so the bin-integrated kernel has no defensible value.

    It used to return ``[0.]``, which reads as "this band has no membership here" -- a wrong
    scientific answer, not an error. ``docs/figures/briefs/04_Methods.md`` documents exactly this
    call and expects the old point-sampled 0.8007, so the silent zero was on a path to a slide.
    """
    row = next(r for r in ba.load_band_assignments() if r.center_cm1 == 1655)
    with pytest.raises(ValueError, match="at least 2 wavenumber samples"):
        ba.membership_kernel([1660.0], row)
    # The escape hatch named in that message must actually work.
    sigma = ba.range_sigma(row.lo_cm1, row.hi_cm1)
    peak = ba.confidence_kappa(row.source_confidence) * np.exp(
        -0.5 * ((1660.0 - row.center_cm1) / sigma) ** 2)
    assert peak == pytest.approx(0.80, abs=0.01), (
        "the documented point-density value must still be derivable by the route the error "
        f"message recommends, got {peak}")
