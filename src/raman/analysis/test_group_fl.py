import numpy as np
import pytest

from raman.analysis import group_fl as gfl


def test_summary_medians_per_group():
    ids = np.array([10, 20, 30, 40])
    fl = np.array([100.0, 200.0, 300.0, 500.0])
    groups = {10: "A", 30: "A", 20: "B", 40: "B"}
    s = gfl.group_fl_summary(ids, fl, groups)
    assert s["A"]["n"] == 2 and s["A"]["median"] == 200.0   # median(100,300)
    assert s["B"]["n"] == 2 and s["B"]["median"] == 350.0   # median(200,500)
    assert s["A"]["pct_above"] is None                       # no threshold given


def test_pct_above_threshold():
    ids = np.array([1, 2, 3, 4])
    fl = np.array([10.0, 20.0, 30.0, 40.0])
    groups = {1: "A", 2: "A", 3: "A", 4: "A"}
    s = gfl.group_fl_summary(ids, fl, groups, threshold=25.0)
    assert s["A"]["n"] == 4
    assert s["A"]["pct_above"] == 50.0                       # 30,40 > 25 → 2/4


def test_nan_fl_dropped():
    ids = np.array([1, 2, 3])
    fl = np.array([np.nan, 50.0, 70.0])
    groups = {1: "A", 2: "A", 3: "A"}
    s = gfl.group_fl_summary(ids, fl, groups, threshold=60.0)
    assert s["A"]["n"] == 2                                   # NaN cell dropped
    assert s["A"]["median"] == 60.0                           # median(50,70)
    assert s["A"]["pct_above"] == 50.0                        # only 70 > 60


def test_group_id_absent_from_ids_skipped():
    ids = np.array([1, 2])
    fl = np.array([10.0, 20.0])
    groups = {1: "A", 99: "B"}                                # 99 not measured
    s = gfl.group_fl_summary(ids, fl, groups)
    assert set(s) == {"A"}
    assert s["A"]["n"] == 1


def test_group_all_nan_reports_zero():
    ids = np.array([1, 2])
    fl = np.array([np.nan, np.nan])
    groups = {1: "A", 2: "A"}
    s = gfl.group_fl_summary(ids, fl, groups, threshold=1.0)
    assert s["A"]["n"] == 0 and s["A"]["median"] is None
    assert s["A"]["pct_above"] is None


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        gfl.group_fl_summary(np.array([1, 2, 3]), np.array([1.0, 2.0]), {1: "A"})


def test_format_string():
    summ = {"A": {"n": 42, "median": 28000.0, "pct_above": 61.0},
            "B": {"n": 157, "median": 18000.0, "pct_above": 4.0}}
    out = gfl.format_group_fl_summary("Live/Dead", summ)
    assert out.startswith("[Live/Dead] ")
    assert "A: n=42, median 28000, 61% stained" in out
    assert "B: n=157, median 18000, 4% stained" in out


def test_format_empty_when_no_cells():
    assert gfl.format_group_fl_summary("X", {"A": {"n": 0, "median": None,
                                                   "pct_above": None}}) == ""


def test_format_no_threshold_omits_pct():
    summ = {"A": {"n": 5, "median": 12.0, "pct_above": None}}
    out = gfl.format_group_fl_summary("Ch", summ)
    assert "median 12" in out and "stained" not in out
