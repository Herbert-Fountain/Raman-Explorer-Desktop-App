"""One threshold, many wells, and a denominator that says what it is.

The operator's requirement: "if I say above 5000 FL is SA-B-Gal positive then I will be able to see
the number/percent of cells per well that fall into each category". The arithmetic is trivial; what
is not trivial is being honest about which cells were counted.
"""
import numpy as np
import pytest

from raman.session.well_gate import gate_wells


def _rec(well_id, fl, excluded=None, capture_id=""):
    fl = np.asarray(fl, dtype=float)
    return {"well_id": well_id, "capture_id": capture_id,
            "fl": fl, "fl_raw": fl,
            "excluded": np.asarray(excluded if excluded is not None
                                   else np.zeros(fl.size), dtype=np.int8)}


def test_counts_positive_and_negative_per_well():
    out = gate_wells([_rec("A1", [10.0, 20.0, 30.0, 40.0])], threshold=25.0)
    w = out["wells"][0]
    assert (w["n_positive"], w["n_negative"], w["n_measured"]) == (2, 2, 4)
    assert w["pct_positive"] == pytest.approx(50.0)


def test_the_threshold_is_strictly_greater_than():
    """A cell exactly ON the threshold is not above it. Stated because 'above 5000' is the operator's
    own wording and a silent >= would move every borderline cell."""
    out = gate_wells([_rec("A1", [4999.0, 5000.0, 5001.0])], threshold=5000.0)
    assert out["wells"][0]["n_positive"] == 1


def test_excluded_cells_are_dropped():
    """Excluding a cell drops its data from every other statistic in the app; a gate that kept them
    would disagree with every number beside it."""
    out = gate_wells([_rec("A1", [10.0, 100.0, 100.0], excluded=[0, 1, 1])], threshold=50.0)
    w = out["wells"][0]
    assert w["n_measured"] == 1 and w["n_positive"] == 0
    assert w["n_excluded"] == 2


def test_cells_with_no_reading_are_reported_not_silently_dropped():
    """THE denominator. A well where a third of the cells have no fluorescence value must not report
    a percentage of the other two thirds as though it were the whole well."""
    out = gate_wells([_rec("A1", [10.0, np.nan, 100.0, np.nan])], threshold=50.0)
    w = out["wells"][0]
    assert w["n_measured"] == 2, "cells with no reading were counted in the denominator"
    assert w["n_unmeasured"] == 2, "cells with no reading vanished from the report"
    assert w["pct_positive"] == pytest.approx(50.0)
    assert w["n_cells"] == 4, "the well's real cell count is no longer recoverable"


def test_a_well_with_no_readings_at_all_reports_none_not_zero_percent():
    """0% positive is a measurement. 'Nothing was measured' is not, and the two must not look alike —
    a well that was never given an FL image would otherwise plot as a real zero."""
    out = gate_wells([_rec("A1", [np.nan, np.nan])], threshold=50.0)
    w = out["wells"][0]
    assert w["pct_positive"] is None
    assert w["n_measured"] == 0
    assert "A1" in out["wells_without_readings"]


def test_wells_without_readings_are_named_so_they_can_be_chased():
    out = gate_wells([_rec("A1", [1.0, 2.0]), _rec("A2", [np.nan]), _rec("A3", [np.nan])],
                     threshold=0.5)
    assert out["wells_without_readings"] == ["A2", "A3"]


def test_the_same_threshold_is_applied_to_every_well():
    """The whole point: consistency across wells, not a per-well choice."""
    out = gate_wells([_rec("A1", [10.0, 90.0]), _rec("A2", [10.0, 10.0])], threshold=50.0)
    assert [w["n_positive"] for w in out["wells"]] == [1, 0]
    assert out["threshold"] == 50.0


def test_the_comparability_verdict_travels_with_the_counts():
    """A number and its caveat must not be separable — the caveat is what stops a Tier B comparison
    being read as a Tier A one."""
    out = gate_wells([_rec("A1", [1.0]), _rec("A2", [2.0])], threshold=0.5)
    assert out["comparability"]["comparable"] is False
    assert "imaged separately" in out["comparability"]["reason"]

    shared = [_rec("A1", [1.0], capture_id="cap"), _rec("A2", [2.0], capture_id="cap")]
    assert gate_wells(shared, threshold=0.5)["comparability"]["comparable"] is True


def test_the_quantity_used_is_recorded():
    """Raw and corrected are different numbers; a threshold means nothing without saying which."""
    out = gate_wells([_rec("A1", [1.0, 9.0])], threshold=5.0, quantity="fl_raw")
    assert out["quantity"] == "fl_raw"
    assert out["wells"][0]["n_positive"] == 1


def test_an_unknown_quantity_is_refused_rather_than_silently_defaulted():
    """Falling back to 'fl' would answer a question nobody asked, with a number that looks right."""
    with pytest.raises(ValueError):
        gate_wells([_rec("A1", [1.0])], threshold=1.0, quantity="brightness")


def test_the_pooled_values_come_back_for_a_histogram():
    """The threshold is chosen against the distribution, not typed blind, so the caller needs the
    values it is about to cut."""
    out = gate_wells([_rec("A1", [1.0, 2.0]), _rec("A2", [3.0, np.nan])], threshold=1.5)
    assert sorted(out["pooled"]) == [1.0, 2.0, 3.0], "NaN leaked into the pooled distribution"


def test_no_wells_is_an_empty_result_not_a_crash():
    out = gate_wells([], threshold=1.0)
    assert out["wells"] == [] and out["pooled"].size == 0
