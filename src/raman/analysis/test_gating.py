"""Tests for gating.py — the pure cell-selection math extracted from explore_window's dot-plot
closures (P0-3 / CODEBASE_HEALTH). These pin the science-critical decision of which cells get
selected, which was previously untested inside Qt closures.
"""
import numpy as np

from raman.analysis import gating


class TestSelectInPolygon:
    def test_square_selects_enclosed_ids(self):
        ids = np.array([10, 20, 30, 40])
        xv = np.array([1.0, 5.0, 9.0, 5.0])
        yv = np.array([1.0, 5.0, 9.0, -5.0])
        square = [(0, 0), (6, 0), (6, 6), (0, 6)]          # encloses (1,1) and (5,5)
        got = gating.select_in_polygon(square, xv, yv, ids)
        assert got == {10, 20}

    def test_fewer_than_three_vertices_selects_nothing(self):
        ids = np.array([1, 2])
        assert gating.select_in_polygon([(0, 0), (1, 1)], [0.5], [0.5], ids) == set()

    def test_empty_ids(self):
        assert gating.select_in_polygon([(0, 0), (1, 0), (1, 1)], [], [], np.array([])) == set()

    def test_nonfinite_coords_fall_outside(self):
        ids = np.array([1, 2])
        xv = np.array([1.0, np.nan])
        yv = np.array([1.0, 1.0])
        square = [(0, 0), (2, 0), (2, 2), (0, 2)]
        assert gating.select_in_polygon(square, xv, yv, ids) == {1}

    def test_returns_python_ints(self):
        ids = np.array([7], dtype=np.int64)
        got = gating.select_in_polygon([(0, 0), (2, 0), (2, 2), (0, 2)], [1.0], [1.0], ids)
        assert got == {7} and all(type(c) is int for c in got)


class TestThresholdSplit:
    def test_strictly_greater_is_positive(self):
        ids = np.array([1, 2, 3, 4])
        yv = np.array([0.0, 5.0, 10.0, 5.0])
        pos_ids, neg_ids, npos, nneg = gating.threshold_split(yv, ids, t=5.0)
        assert pos_ids == {3}                    # only 10 > 5; the two 5.0 are NOT > 5
        assert neg_ids == {1, 2, 4}              # finite and <= 5 (used to label the negative group)
        assert npos == 1 and nneg == 3

    def test_nonfinite_excluded_from_both_counts(self):
        ids = np.array([1, 2, 3])
        yv = np.array([10.0, np.nan, 1.0])
        pos_ids, neg_ids, npos, nneg = gating.threshold_split(yv, ids, t=5.0)
        assert pos_ids == {1}
        assert neg_ids == {3}                    # NaN cell 2 is in NEITHER set
        assert npos == 1 and nneg == 1           # the NaN cell is in neither count

    def test_all_below(self):
        ids = np.array([1, 2])
        pos_ids, neg_ids, npos, nneg = gating.threshold_split(np.array([1.0, 2.0]), ids, t=5.0)
        assert pos_ids == set() and neg_ids == {1, 2} and npos == 0 and nneg == 2

    def test_counts_are_python_ints(self):
        pos_ids, neg_ids, npos, nneg = gating.threshold_split(np.array([9.0]), np.array([1]), t=1.0)
        assert type(npos) is int and type(nneg) is int and pos_ids == {1}
