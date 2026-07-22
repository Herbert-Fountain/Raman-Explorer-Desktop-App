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
    assert g.max() == pytest.approx(1.0, abs=1e-6)                     # kappa=1 for core at its centre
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


def test_narrow_range_rows_are_undersampled_by_the_point_sampled_kernel():
    """CHARACTERIZATION of a known, PRE-EXISTING limitation, pinned so it cannot drift silently.

    ``membership_kernel`` samples the Gaussian pointwise on the measurement grid. The app's cropped
    grid is ~4.09 cm-1 per bin, so a row whose sigma is comparable to (or below) the bin width has
    its peak under-sampled -- the row then contributes less to ``band_scores`` than its kappa
    suggests, and HOW much less depends on where the grid phase happens to fall relative to the
    centre. That phase dependence is the defect; the shipped grid is merely one draw from it.

    This is NOT introduced by the 811 row. The shipped 1004 phenylalanine row (sigma 1.5) currently
    samples at 0.96 of nominal only because a grid point lands near 1004 by luck: shift the grid by
    half a bin and the same row drops to 0.39. The 811 row (sigma 0.5 -- the honest min..max spread
    of six independently reported centres) is the extreme case, sampling at 0.12 here and 0.0002 at
    the worst phase. The fix belongs in how the kernel is sampled/normalised (integrate over the
    bin, or normalise each row's mass), NOT in inflating a literature range to suit the grid.
    """
    wn = np.linspace(370.0, 3100.0, 668)                 # the app's cropped analysis grid
    dw = float(wn[1] - wn[0])
    rows = {int(r.center_cm1): r for r in ba.load_band_assignments()}

    def _frac(c, shift=0.0):
        return float(ba.membership_kernel(wn + shift, rows[c]).max() / rows[c].kappa)

    # as shipped: 1004 is luckily phased, 811 is not
    assert _frac(1004) == pytest.approx(0.964, abs=0.02)
    assert _frac(811) == pytest.approx(0.115, abs=0.02)
    # worst grid phase (centre falls exactly between two samples) -- the honest worst case
    worst = {c: min(_frac(c, s) for s in np.linspace(0.0, dw, 41)) for c in (1004, 811)}
    assert worst[1004] == pytest.approx(0.394, abs=0.02)   # pre-existing 2.4x phase swing
    assert worst[811] < 1e-3                               # sigma below the bin width collapses
    assert worst[811] < worst[1004]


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
