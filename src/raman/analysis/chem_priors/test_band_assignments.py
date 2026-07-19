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
