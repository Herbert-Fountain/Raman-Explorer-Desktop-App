"""Tests for results_snapshot.py — pure Results per-cell snapshot compute + CSV (E4).

Locks the behaviour extracted from napari_explorer.main(): the finite-mask filtering, the
full-length shape guards on band means / area, the group lookup, the PCA/KMeans block, and the CSV
column layout.
"""
import csv
import io

import numpy as np
import pytest

import results_snapshot as rs


def _art(spectra, ids, area=None, area_label="Cell Area"):
    a = {"ids": np.asarray(ids), "spectra": np.asarray(spectra, dtype=float)}
    if area is not None:
        a["area"] = np.asarray(area)
        a["area_label"] = area_label
    return a


def test_compute_snapshot_none_on_empty_or_invalid():
    assert rs.compute_snapshot(None) is None
    assert rs.compute_snapshot({}) is None
    assert rs.compute_snapshot({"ids": np.array([]), "spectra": np.zeros((0, 3))}) is None
    # all-nonfinite -> no finite rows -> None
    assert rs.compute_snapshot(_art(np.full((2, 3), np.nan), [1, 2])) is None


def test_compute_snapshot_filters_nonfinite_rows_across_fields():
    spec = np.array([[1.0, 2.0, 3.0],
                     [2.0, 3.0, 4.0],
                     [np.nan, 1.0, 1.0],   # row 2 (id=3) dropped
                     [4.0, 5.0, 6.0]])
    art = _art(spec, [1, 2, 3, 4], area=[10.0, 20.0, 30.0, 40.0], area_label="Cell Area (um2)")
    band_ab = (np.array([0.1, 0.2, 0.3, 0.4]), np.array([1.1, 1.2, 1.3, 1.4]))  # full length (4)
    groups = {1: "live", 4: "dead"}
    snap = rs.compute_snapshot(art, band_ab, groups)
    assert list(snap["ids"]) == [1, 2, 4]                  # id=3 dropped
    assert snap["ids"].dtype == int
    np.testing.assert_allclose(snap["band_a"], [0.1, 0.2, 0.4])   # indexed by finite mask
    np.testing.assert_allclose(snap["band_b"], [1.1, 1.2, 1.4])
    np.testing.assert_allclose(snap["area"], [10.0, 20.0, 40.0])
    assert snap["area_label"] == "Cell Area (um2)"
    assert list(snap["group"]) == ["live", "", "dead"]     # id=2 has no group -> ""


def test_compute_snapshot_band_length_mismatch_is_skipped():
    art = _art(np.eye(4) + 0.1, [1, 2, 3, 4])
    bad_band = (np.array([1.0, 2.0]), np.array([3.0, 4.0]))   # wrong length (2 != 4) -> skipped
    snap = rs.compute_snapshot(art, bad_band, {})
    assert "band_a" not in snap and "band_b" not in snap


def test_compute_snapshot_pca_and_kmeans_present_and_deterministic():
    rng = np.random.RandomState(0)
    spec = rng.rand(12, 6)
    art = _art(spec, list(range(12)))
    snap = rs.compute_snapshot(art, None, {})
    assert snap["pca"].shape == (12, 2)
    assert snap["pca_var"].ndim == 1 and snap["pca_var"][0] <= 100.0 + 1e-6
    assert snap["cluster_kmeans3"].shape == (12,)
    assert set(np.unique(snap["cluster_kmeans3"])) <= {0, 1, 2}
    snap2 = rs.compute_snapshot(art, None, {})
    np.testing.assert_allclose(snap["pca"], snap2["pca"])                 # deterministic
    np.testing.assert_array_equal(snap["cluster_kmeans3"], snap2["cluster_kmeans3"])


def test_compute_snapshot_no_kmeans_below_three_rows():
    art = _art(np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]), [1, 2])   # 2 rows
    snap = rs.compute_snapshot(art, None, {})
    # Edge quirk (preserved verbatim): PCA n_components is clamped to min(10, n-1, W), so with only
    # 2 cells it yields a SINGLE component -> pca is (2, 1), not (2, 2). (The save path wraps the
    # snapshot+CSV in try/except, so a downstream 2-column read on this just skips the snapshot.)
    assert snap["pca"].shape == (2, 1)
    assert "cluster_kmeans3" not in snap        # KMeans needs n>=3


def _rows(text):
    return list(csv.reader(io.StringIO(text)))


def test_snapshot_csv_full_columns_and_order():
    snap = {
        "ids": np.array([1, 2]),
        "band_a": np.array([1.5, 2.5]), "band_b": np.array([3.0, 4.0]),
        "area": np.array([10.0, 20.0]), "area_label": "Cell Area",
        "group": np.array(["live", "dead"], dtype=object),
        "pca": np.array([[0.5, 0.25], [0.75, 0.125]]),
        "cluster_kmeans3": np.array([0, 1]),
    }
    rows = _rows(rs.snapshot_csv(snap))
    assert rows[0] == ["cell_id", "band_a_mean", "band_b_mean", "Cell Area",
                       "group", "PC1", "PC2", "kmeans3_cluster"]
    assert rows[1] == ["1", "1.5", "3.0", "10.0", "live", "0.5", "0.25", "0"]
    assert rows[2] == ["2", "2.5", "4.0", "20.0", "dead", "0.75", "0.125", "1"]


def test_snapshot_csv_omits_absent_columns():
    rows = _rows(rs.snapshot_csv({"ids": np.array([7, 8]),
                                  "group": np.array(["a", "b"], dtype=object)}))
    assert rows[0] == ["cell_id", "group"]      # only present keys become columns
    assert rows[1] == ["7", "a"] and rows[2] == ["8", "b"]
    assert len(rows) == 3
