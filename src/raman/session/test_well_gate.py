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


def test_the_two_percentages_are_a_pair_over_the_same_denominator():
    """The operator reads percent positive and percent negative side by side, so they have to be a
    pair: same denominator, adding to 100 of the cells that carry a reading.

    The fixture makes every count a DIFFERENT number so no denominator can stand in for another:
    7 cells, 2 removed by hand, 1 with no reading, 4 measured, 1 above the gate and 3 below it. With
    n_measured as the denominator the answers are 25 and 75. Over n_cells they would be 14.29 and
    42.86 (which do not even add up); over cells-minus-omitted, 20 and 60.
    """
    out = gate_wells([_rec("A1", [1.0, 2.0, 3.0, 90.0, np.nan, 500.0, 500.0],
                           excluded=[0, 0, 0, 0, 0, 1, 1])], threshold=50.0)
    w = out["wells"][0]
    assert (w["n_cells"], w["n_excluded"], w["n_measured"], w["n_unmeasured"]) == (7, 2, 4, 1)
    assert (w["n_positive"], w["n_negative"]) == (1, 3)
    assert w["pct_positive"] == pytest.approx(25.0)
    assert w["pct_negative"] == pytest.approx(75.0)
    assert w["pct_positive"] + w["pct_negative"] == pytest.approx(100.0)


@pytest.mark.parametrize("values, excluded, threshold", [
    ([10.0, 20.0, 30.0], None, 15.0),                                   # no NaN, nothing removed
    ([10.0, np.nan, 30.0, np.nan, 50.0], None, 20.0),                   # thirds: 33.33 / 66.67
    ([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0], [1, 0, 0, 0, 0, 0, 0], 6.5),  # one positive of six
    ([1.0, 2.0], None, 0.0),                                            # everything positive
    ([1.0, 2.0], None, 99.0),                                           # nothing positive
    ([1.0, np.nan, 3.0], [0, 0, 1], 2.0),                               # removed AND unmeasured
])
def test_the_percentages_sum_to_one_hundred_and_the_counts_partition_the_measured(
        values, excluded, threshold):
    """Stated as an invariant over several shapes, including the ones where it is easiest to break:
    a NaN in the middle, an omitted cell, an all-positive well and an all-negative one.

    The count assertion is exact and the percentage assertion is approximate on purpose. 100*1/3 and
    100*2/3 are not representable, so their sum is 100.00000000000001; demanding exact equality would
    force the code to derive one percentage from the other, which is a worse thing to read than a
    1e-14 residue.
    """
    out = gate_wells([_rec("A1", values, excluded=excluded)], threshold=threshold)
    w = out["wells"][0]
    assert w["n_positive"] + w["n_negative"] == w["n_measured"]
    assert w["pct_positive"] + w["pct_negative"] == pytest.approx(100.0)
    # ...and the two populations that are in NEITHER category are still on the row, so the reader can
    # see that the 100% is 100% of something smaller than the well.
    assert w["n_excluded"] + w["n_measured"] + w["n_unmeasured"] == w["n_cells"]


def test_cells_with_no_reading_are_in_neither_category():
    """The failure this guards is silent: counting an unmeasured cell as negative still yields two
    percentages that add to 100, so only the COUNTS can catch it. Four cells, two of them unreadable,
    and the one measured cell below the gate — n_negative must be 1, not 3."""
    out = gate_wells([_rec("A1", [10.0, np.nan, np.nan, 90.0])], threshold=50.0)
    w = out["wells"][0]
    assert (w["n_measured"], w["n_unmeasured"]) == (2, 2)
    assert (w["n_positive"], w["n_negative"]) == (1, 1), (
        "an unmeasured cell was counted as positive or negative")
    assert w["pct_negative"] == pytest.approx(50.0), "the denominator swallowed the unmeasured cells"


def test_omitted_cells_are_in_neither_category():
    """Same shape, other exclusion. A cell the operator removed in Targeting Setup is not a cell that
    failed the gate, and n_negative is the only place that distinction can go wrong quietly."""
    out = gate_wells([_rec("A1", [10.0, 10.0, 10.0, 90.0], excluded=[1, 1, 0, 0])], threshold=50.0)
    w = out["wells"][0]
    assert (w["n_excluded"], w["n_measured"]) == (2, 2)
    assert (w["n_positive"], w["n_negative"]) == (1, 1), "an omitted cell was counted as negative"


def test_a_well_with_no_readings_reports_no_percentage_for_either_category():
    """pct_positive already refused to report 0.0 here. pct_negative must refuse the same way, or a
    well that was never imaged plots as 100% negative, which is a far more inviting mistake."""
    w = gate_wells([_rec("A1", [np.nan, np.nan])], threshold=50.0)["wells"][0]
    assert w["pct_positive"] is None
    assert w["pct_negative"] is None, "an unimaged well reports itself as 100% negative"
    assert (w["n_positive"], w["n_negative"]) == (0, 0)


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


# --- per-well SIZE statistics, beside the fluorescence counts -------------------------------------

def _sized(well_id, fl, area_px, excluded=None, excl_reason=None, **scale):
    rec = _rec(well_id, fl, excluded=excluded)
    rec["area_px"] = np.asarray(area_px, dtype=float)
    if excl_reason is not None:
        rec["excl_reason"] = np.asarray(excl_reason, dtype=str)
    rec.update(scale)
    return rec


def test_the_row_reports_the_size_of_the_cells_it_counted_in_square_microns():
    out = gate_wells([_sized("A1", [1.0, 2.0, 3.0, 4.0], [100.0, 200.0, 300.0, 400.0],
                             um_per_px=2.0)], threshold=2.5)
    w = out["wells"][0]
    assert w["area_unit"] == "µm²"
    assert w["area_um_per_px"] == pytest.approx(2.0)
    assert w["area_scale_source"] == "landmark_fit"
    # 100..400 px^2 at 2 um/px = 400..1600 um^2
    assert w["area_median"] == pytest.approx(1000.0)
    assert w["area_mean"] == pytest.approx(1000.0)
    assert w["area_sd"] == pytest.approx(np.std([400.0, 800.0, 1200.0, 1600.0], ddof=1))
    assert w["area_min"] == pytest.approx(400.0) and w["area_max"] == pytest.approx(1600.0)


def test_a_well_with_no_scale_from_any_source_reports_no_area_at_all():
    """Not px^2 in the same column as um^2: one column holding two units cannot be averaged or
    plotted, which is the exact defect this table is written to prevent."""
    out = gate_wells([_sized("A1", [1.0, 2.0], [100.0, 200.0])], threshold=1.5)
    w = out["wells"][0]
    assert w["area_median"] is None and w["area_mean"] is None
    assert w["area_sd"] is None and w["area_min"] is None and w["area_max"] is None
    assert w["area_um_per_px"] is None
    assert out["wells_without_scale"] == ["A1"]


def test_the_image_scale_is_used_when_there_is_no_landmark_fit():
    out = gate_wells([_sized("A1", [1.0], [100.0], image_um_per_px=0.75488,
                             um_per_px_source="objective")], threshold=0.5)
    w = out["wells"][0]
    assert w["area_um_per_px"] == pytest.approx(0.75488)
    assert w["area_scale_source"] == "objective"
    assert w["area_median"] == pytest.approx(100.0 * 0.75488 ** 2)

    # The control for the PREFERENCE: with both present the landmark fit wins, exactly as
    # measurement_scale prefers it. Without this case, swapping the two checks in _area_scale would
    # leave the test above passing.
    both = gate_wells([_sized("A1", [1.0], [100.0], um_per_px=1.0, image_um_per_px=2.0,
                              um_per_px_source="objective")], threshold=0.5)["wells"][0]
    assert both["area_um_per_px"] == pytest.approx(1.0)
    assert both["area_scale_source"] == "landmark_fit"


def test_the_size_statistics_are_over_the_SAME_cells_the_counts_are():
    """Excluded cells are dropped from every other statistic in the app, so a size summary that kept
    them would disagree with the row it sits in. A cell with no fluorescence READING still has a size."""
    out = gate_wells([_sized("A1", [1.0, np.nan, 999.0], [100.0, 400.0, 9000.0],
                             excluded=[0, 0, 1], um_per_px=1.0)], threshold=0.5)
    w = out["wells"][0]
    assert (w["n_cells"], w["n_excluded"], w["n_measured"], w["n_unmeasured"]) == (3, 1, 1, 1)
    assert w["area_max"] == pytest.approx(400.0), "the excluded 9000 px^2 cell must be gone"
    assert w["area_median"] == pytest.approx(250.0), "the unmeasured cell's SIZE still counts"


def test_debris_removals_are_counted_apart_from_the_operators_own():
    out = gate_wells([_sized("A1", [1.0, 2.0, 3.0, 4.0], [100.0] * 4,
                             excluded=[0, 1, 1, 1],
                             excl_reason=["", "debris", "debris", "manual"],
                             um_per_px=1.0)], threshold=0.5)
    w = out["wells"][0]
    assert w["n_excluded"] == 3
    assert w["n_debris"] == 2, "Debris Removed is a SUBSET of Omitted, not a sibling of it"


def test_a_record_written_before_reasons_travelled_says_it_does_not_know():
    """None, not 0: a record with no excl_reason column cannot claim no debris was removed."""
    out = gate_wells([_sized("A1", [1.0, 2.0], [100.0, 100.0], excluded=[0, 1],
                             um_per_px=1.0)], threshold=0.5)
    assert out["wells"][0]["n_debris"] is None


def test_the_pooled_values_can_be_areas_without_the_threshold_following_them():
    """A threshold is set on fluorescence. The histogram may SHOW a size distribution, but "area" must
    never become something a recorded gate can be set on."""
    from raman.session.well_gate import POOLED_QUANTITIES, QUANTITIES, pooled_values
    assert "area" in POOLED_QUANTITIES and "area" not in QUANTITIES
    recs = [_sized("A1", [1.0, 2.0], [100.0, 400.0], um_per_px=1.0),
            _sized("A2", [3.0], [900.0])]                       # A2 has no scale
    got = pooled_values(recs, quantity="area")
    assert sorted(got["values"].tolist()) == [100.0, 400.0]
    assert got["unit"] == "µm²" and got["wells_without_scale"] == ["A2"]
    fl = pooled_values(recs, quantity="fl")
    assert sorted(fl["values"].tolist()) == [1.0, 2.0, 3.0] and fl["unit"] == ""
    with pytest.raises(ValueError):
        pooled_values(recs, quantity="nonsense")


# --- a column the record does not carry: degrade, never crash and never contradict the row --------

def test_a_readout_column_the_record_does_not_carry_does_not_crash_the_pooled_values():
    """The keep mask has to be sized on the column it subsets, not on a fixed one.

    ``read_view_obs`` skips keys a record does not carry, so a record can arrive with ``fl`` and no
    ``fl_raw``. A mask sized on ``fl`` indexed into an absent ``fl_raw`` raises IndexError inside
    whatever is painting the number; in Gate and Counts that escapes the Readout combo's slot and
    leaves the table showing the other readout's counts with nothing saying so. Degrading to "no
    values" is what every other length mismatch in this module already does.
    """
    from raman.session.well_gate import pooled_values
    rec = _sized("A1", [1.0, 2.0, 3.0], [100.0, 200.0, 300.0], um_per_px=1.0)
    rec.pop("fl_raw")
    got = pooled_values([rec], quantity="fl_raw")
    assert got["values"].size == 0


def test_a_row_never_reports_a_size_over_a_population_it_says_it_did_not_count():
    """``_area_stats`` promises its statistics are over the same cells the counts are.

    Sizing the exclusion mask on a different column than the counts breaks that promise silently: the
    row said it counted no cells and reported a median area over three of them.
    """
    rec = _sized("A1", [1.0, 2.0, 3.0], [100.0, 200.0, 300.0], um_per_px=1.0)
    rec.pop("fl_raw")
    w = gate_wells([rec], threshold=0.5, quantity="fl_raw")["wells"][0]
    assert (w["n_cells"], w["n_measured"]) == (0, 0)
    assert w["area_median"] is None, (
        f"the row counted no cells and still reported a median area of {w['area_median']}")


def test_the_records_scale_preference_IS_measurement_scales_and_not_a_second_copy():
    """Every micrometre per pixel that multiplies an area in the table, the CSV and the pooled
    histogram comes from ``_area_scale``, so it is ``_area_scale`` that has to agree with
    ``measurement_scale`` for the research notebook's claim of one rule to be true.

    Pinned over the cases two independent copies would answer differently, a non-finite scale among
    them: a second copy that drifts is exactly how a stored record and the live app come to disagree
    about which scale an area used.
    """
    from raman.imaging.image_scale import measurement_scale
    from raman.session.well_gate import _area_scale
    cases = [
        (2.0, 3.0, "objective"),                    # the fit wins over the image's own scale
        (None, 0.75488, "objective"),
        (0.0, 0.5, "image_metadata"),               # a non-positive fit is absent, not a scale
        (-1.0, 0.5, "image_metadata"),
        (float("nan"), 0.5, "image_metadata"),
        (float("inf"), 0.5, "image_metadata"),      # the case the two copies used to split on
        (1.0, float("inf"), "objective"),
        (None, float("inf"), "objective"),
        (None, None, ""),
        (None, 0.4, ""),                            # a scale whose origin nothing recorded
        ("nonsense", 0.5, "objective"),
    ]
    for fit, img, source in cases:
        record = {"um_per_px": fit, "image_um_per_px": img, "um_per_px_source": source}
        # The live app reads the SAME two numbers off AppState, under the key measurement_scale uses
        # for the image scale's provenance.
        state = {"um_per_px": fit, "image_um_per_px": img, "image_um_per_px_source": source}
        want_upp, want_source = measurement_scale(state)
        assert _area_scale(record) == (want_upp, want_source or ""), (
            f"the record side and the live app disagree for {record!r}: "
            f"{_area_scale(record)} against {(want_upp, want_source)}")
