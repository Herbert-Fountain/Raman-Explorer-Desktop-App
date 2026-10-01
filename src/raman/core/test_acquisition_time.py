import pytest

from raman.core import acquisition_time as at


def test_time_per_spot_is_integration_times_accumulations():
    assert at.time_per_spot_s(2.0, 5) == 10.0
    assert at.time_per_spot_s(0.0, 5) == 0.0
    assert at.time_per_spot_s(1.5, 1) == 1.5


def test_time_per_spot_rejects_negatives():
    with pytest.raises(ValueError):
        at.time_per_spot_s(-1.0, 5)
    with pytest.raises(ValueError):
        at.time_per_spot_s(2.0, 0)          # need >= 1 accumulation
    with pytest.raises(ValueError):
        at.time_per_spot_s(2.0, -3)


def test_estimate_per_band_and_totals():
    # two bands: 10 cells @ z=-3, 5 cells @ z=-1; 3 pts/cell; 2 s × 5 accums = 10 s/spot
    bands = [(1, -1.0, 5), (0, -3.0, 10)]   # deliberately out of Z order
    est = at.estimate(bands, points_per_cell=3, integration_s=2.0, accumulations=5)
    assert est.time_per_spot_s == 10.0
    # per_band sorted ascending set_z_um
    assert [b.set_z_um for b in est.per_band] == [-3.0, -1.0]
    b0, b1 = est.per_band
    assert (b0.index, b0.n_cells, b0.n_spots, b0.seconds) == (0, 10, 30, 300.0)
    assert (b1.index, b1.n_cells, b1.n_spots, b1.seconds) == (1, 5, 15, 150.0)
    assert est.total_spots == 45
    assert est.total_seconds == 450.0


def test_estimate_per_band_npts_override():
    # bands: band 0 = 10 cells, band 1 = 5 cells; default 3 pts/cell, but band 0 was
    # exported at 2 pts/cell. tps = 2 s x 5 = 10 s.
    bands = [(0, -3.0, 10), (1, -1.0, 5)]
    est = at.estimate(bands, points_per_cell=3, integration_s=2.0, accumulations=5,
                      npts_by_band={0: 2})
    b0, b1 = est.per_band
    assert (b0.index, b0.n_spots, b0.seconds) == (0, 20, 200.0)   # 10 x 2
    assert (b1.index, b1.n_spots, b1.seconds) == (1, 15, 150.0)   # 10 x 3 (default)
    assert est.total_spots == 35
    assert est.total_seconds == 350.0


def test_estimate_npts_override_rejects_bad_value():
    with pytest.raises(ValueError):
        at.estimate([(0, 0.0, 10)], points_per_cell=3, integration_s=2.0,
                    accumulations=5, npts_by_band={0: 0})


def test_estimate_empty_bands_is_zero():
    est = at.estimate([], points_per_cell=5, integration_s=2.0, accumulations=5)
    assert est.per_band == []
    assert est.total_spots == 0
    assert est.total_seconds == 0.0


def test_estimate_rejects_bad_points_per_cell():
    with pytest.raises(ValueError):
        at.estimate([(0, 0.0, 10)], points_per_cell=0,
                    integration_s=2.0, accumulations=5)


def test_estimate_rejects_negative_n_cells():
    with pytest.raises(ValueError):
        at.estimate([(0, 0.0, -1)], points_per_cell=3,
                    integration_s=2.0, accumulations=5)


def test_total_seconds_and_sensitivity_reject_negatives():
    with pytest.raises(ValueError):
        at.total_seconds(-1, 2, 3.0, 4)
    with pytest.raises(ValueError):
        at.sensitivity(-1, [1], integration_s=2.0, accumulations=5)


def test_non_integral_counts_are_rejected_not_truncated():
    # counts come from spinboxes (always int) in-app, but the pure contract must
    # reject a fractional count rather than silently floor it.
    with pytest.raises(ValueError):
        at.time_per_spot_s(2.0, 2.5)            # fractional accumulations
    with pytest.raises(ValueError):
        at.estimate([(0, 0.0, 10)], points_per_cell=2.5,
                    integration_s=2.0, accumulations=5)
    with pytest.raises(ValueError):
        at.total_seconds(100, 1.5, 2.0, 5)      # fractional points/cell
    # integral-valued floats still pass
    assert at.time_per_spot_s(2.0, 5.0) == 10.0


def test_total_seconds_matches_nominal_formula():
    # 100 cells × 2 pts × (3 s × 4 accums = 12 s) = 2400 s
    assert at.total_seconds(100, 2, 3.0, 4) == 2400.0
    assert at.total_seconds(0, 5, 3.0, 4) == 0.0


def test_sensitivity_scales_linearly_with_points_per_cell():
    # tps = 2 × 5 = 10 s; 100 cells
    rows = at.sensitivity(100, [1, 2, 5], integration_s=2.0, accumulations=5)
    assert rows == [(1, 1000.0), (2, 2000.0), (5, 5000.0)]


def test_estimate_takes_each_bands_planned_spectra_over_the_nominal_product():
    """A band's planned count (small cells take fewer points; its blanks are spectra too) replaces
    cells x points/cell, and a band without one keeps the nominal product."""
    est = at.estimate([(0, 1.0, 10), (1, 2.0, 4)], 5, integration_s=2.0, accumulations=1,
                      spots_by_band={0: 43})
    assert [(b.index, b.n_spots) for b in est.per_band] == [(0, 43), (1, 20)]
    assert est.total_spots == 63 and est.total_seconds == 126.0


def test_planned_sensitivity_anchors_the_current_row_on_the_plan():
    """The current points/cell row IS the planned total (so it matches the headline beside it); the
    what-if rows are the planned cells at that count, plus the same blanks."""
    rows = at.planned_sensitivity(5, 2, 16, 4, [1, 4, 10], integration_s=2.0, accumulations=1)
    assert rows == [(1, 14.0), (4, 32.0), (10, 104.0)]


def test_format_duration_boundaries_and_rounding():
    assert at.format_duration(0) == "0 s"
    assert at.format_duration(45) == "45 s"
    assert at.format_duration(59.4) == "59 s"
    assert at.format_duration(60) == "1 min 0 s"
    assert at.format_duration(200) == "3 min 20 s"
    assert at.format_duration(3600) == "1 h 0 min"
    assert at.format_duration(8040) == "2 h 14 min"
    # rounds to nearest second before formatting
    assert at.format_duration(59.6) == "1 min 0 s"


def test_format_duration_half_second_boundaries_are_pinned():
    # Python's round() is round-half-to-even; pin the contract so a future
    # rounding change can't silently shift labels.
    assert at.format_duration(0.5) == "0 s"       # round(0.5) == 0
    assert at.format_duration(59.5) == "1 min 0 s"  # round(59.5) == 60
    assert at.format_duration(30.5) == "30 s"     # round(30.5) == 30


def test_format_duration_rejects_negative():
    with pytest.raises(ValueError):
        at.format_duration(-5)
