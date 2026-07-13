"""Tests for diff_display — the pure directional-significance classification behind the
diff/correlation plots' green (sig increase) / red (sig decrease) / blue (not
significant) point coloring. Pinning it keeps the coloring honest: the three masks must
partition every wavenumber exactly once and respect the SIGN of the effect."""
import numpy as np
import pytest

from raman.analysis.diff_display import (sig_point_classes, legend_html, LEGEND,
                          COLOR_UP, COLOR_DOWN, COLOR_NS)


def _partition_ok(cls, n):
    stacked = np.stack([cls["up"], cls["down"], cls["ns"]])
    return stacked.sum(0).tolist() == [1] * n     # exactly one True per column


def test_basic_up_down_ns():
    effect = np.array([1.0, -1.0, 2.0, -3.0, 0.5])
    sig    = np.array([True, True, False, True, False])   # idx2 (+) & idx4 (+) not sig
    cls = sig_point_classes(effect, sig)
    assert cls["up"].tolist()   == [True, False, False, False, False]
    assert cls["down"].tolist() == [False, True, False, True, False]
    assert cls["ns"].tolist()   == [False, False, True, False, True]
    assert _partition_ok(cls, 5)


def test_all_non_significant_all_ns():
    cls = sig_point_classes(np.array([5.0, -5.0, 0.0]), np.zeros(3, dtype=bool))
    assert cls["ns"].all()
    assert not cls["up"].any() and not cls["down"].any()


def test_significant_zero_effect_is_ns():
    # a 'significant' point with exactly-zero effect has no direction -> ns (blue),
    # so the three masks still partition.
    cls = sig_point_classes(np.array([0.0]), np.array([True]))
    assert cls["ns"].tolist() == [True]
    assert _partition_ok(cls, 1)


def test_nan_effect_is_ns():
    cls = sig_point_classes(np.array([np.nan, 1.0]), np.array([True, True]))
    assert cls["ns"].tolist() == [True, False]
    assert cls["up"].tolist() == [False, True]


def test_empty_arrays():
    cls = sig_point_classes(np.array([]), np.array([], dtype=bool))
    assert cls["up"].size == 0 and cls["down"].size == 0 and cls["ns"].size == 0


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        sig_point_classes(np.array([1.0, 2.0]), np.array([True]))


def test_legend_entries_match_colors():
    assert len(LEGEND) == 3
    assert LEGEND[0] == ("significant increase", COLOR_UP)
    assert LEGEND[1] == ("significant decrease", COLOR_DOWN)
    assert LEGEND[2] == ("not significant", COLOR_NS)


def test_legend_html_carries_all_three_hex_colors_and_texts():
    html = legend_html()
    for (text, (r, g, b)) in LEGEND:
        assert ("#%02x%02x%02x" % (r, g, b)) in html
        assert text in html
