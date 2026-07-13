"""Tests for heatmap_sort.heatmap_sort_order — the pure row-ordering used by the
Heatmap tab. Pinning the permutation semantics here keeps the Qt widget honest:
the same `order` is applied to the image rows, the sort variable, and the value
strip, so a wrong permutation would silently mis-map spectra to cells."""
import numpy as np
import pytest

from raman.analysis.heatmap_sort import heatmap_sort_order


def test_ascending_most_at_top():
    # pyqtgraph row 0 draws at the BOTTOM, so ascending order => largest at top.
    order = heatmap_sort_order([3.0, 1.0, 2.0], most_at_top=True)
    assert list(order) == [1, 2, 0]        # values 1, 2, 3 -> rows bottom..top


def test_most_at_bottom_reverses():
    order = heatmap_sort_order([3.0, 1.0, 2.0], most_at_top=False)
    assert list(order) == [0, 2, 1]        # values 3, 2, 1 -> rows bottom..top


def test_nan_treated_as_lowest_and_kept():
    order = heatmap_sort_order([2.0, np.nan, 1.0], most_at_top=True)
    assert list(order) == [1, 2, 0]        # NaN(-inf) at the low (bottom) end
    assert order[0] == 1                    # NaN row sits at the bottom for default


def test_nan_follows_low_end_when_flipped():
    order = heatmap_sort_order([2.0, np.nan, 1.0], most_at_top=False)
    # low end is now the TOP (last in order); NaN groups with it.
    assert order[-1] == 1


def test_is_a_permutation_with_nans():
    rng = np.random.default_rng(0)
    v = rng.normal(size=50)
    v[::7] = np.nan
    order = heatmap_sort_order(v)
    assert sorted(order.tolist()) == list(range(50))


def test_stable_for_ties():
    # Ties keep their original (acquisition) order.
    order = heatmap_sort_order([1.0, 1.0, 1.0, 0.0], most_at_top=True)
    assert list(order) == [3, 0, 1, 2]


def test_reordering_round_trips():
    # Applying `order` then inverting restores the original array.
    v = np.array([5.0, 2.0, 9.0, 1.0])
    order = heatmap_sort_order(v)
    reordered = v[order]
    inv = np.empty_like(order)
    inv[order] = np.arange(len(order))
    assert np.array_equal(reordered[inv], v)


def test_empty():
    assert list(heatmap_sort_order([])) == []
