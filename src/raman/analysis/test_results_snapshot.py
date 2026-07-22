"""Tests for results_snapshot.py — pure Results per-cell snapshot compute + CSV (E4).

Locks the behaviour extracted from napari_explorer.main(): the finite-mask filtering, the
full-length shape guards on band means / area, the group lookup, the PCA/KMeans block, and the CSV
column layout.
"""
import csv
import io

import numpy as np
import pytest

from raman.analysis import results_snapshot as rs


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


def _full_snap(verdict="ok"):
    snap = {
        "ids": np.array([1, 2]),
        "band_a": np.array([1.5, 2.5]), "band_b": np.array([3.0, 4.0]),
        "area": np.array([10.0, 20.0]), "area_label": "Cell Area",
        "group": np.array(["live", "dead"], dtype=object),
        "pca": np.array([[0.5, 0.25], [0.75, 0.125]]),
        "cluster_kmeans3": np.array([0, 1]),
    }
    if verdict is not None:
        snap["substrate_confound"] = {"verdict": verdict}
    return snap


def test_snapshot_csv_full_columns_and_order():
    """The clean-verdict export keeps the historical column names EXACTLY. A rename that fired on
    every run would train the reader to ignore it, so `PC1`/`kmeans3_cluster` must survive
    untouched when the substrate check passes."""
    rows = _rows(rs.snapshot_csv(_full_snap("ok")))
    assert rows[0] == ["cell_id", "band_a_mean", "band_b_mean", "Cell Area",
                       "group", "PC1", "PC2", "kmeans3_cluster"]
    assert rows[1] == ["1", "1.5", "3.0", "10.0", "live", "0.5", "0.25", "0"]
    assert rows[2] == ["2", "2.5", "4.0", "20.0", "dead", "0.75", "0.125", "1"]


def test_snapshot_csv_renames_embedding_columns_when_confounded():
    """A confounded embedding must not export a column a script can read as chemistry. The verdict
    lives in the column NAME, so a consumer keyed on `kmeans3_cluster` raises a KeyError rather
    than silently ingesting a beam-fill gradient."""
    rows = _rows(rs.snapshot_csv(_full_snap("confounded")))
    assert rows[0][-3:] == ["PC1__SUBSTRATE_CONFOUNDED", "PC2__SUBSTRATE_CONFOUNDED",
                            "kmeans3_cluster__SUBSTRATE_CONFOUNDED"]
    assert "kmeans3_cluster" not in rows[0]     # the readable-as-clean name is GONE, not duplicated
    assert rows[1][-1] == "0" and rows[2][-1] == "1"   # the labels themselves are unchanged


def test_snapshot_csv_marks_an_unverdicted_embedding_as_unchecked():
    """No verdict is not a clean verdict. A snapshot carrying embedding columns but no
    `substrate_confound` record means the check never ran, and exporting a bare `PC1` there is the
    silent pass this whole mechanism exists to remove."""
    rows = _rows(rs.snapshot_csv(_full_snap(None)))
    assert rows[0][-3:] == ["PC1__substrate_UNCHECKED", "PC2__substrate_UNCHECKED",
                            "kmeans3_cluster__substrate_UNCHECKED"]


def test_a_pca_only_snapshot_still_carries_a_verdict():
    """PC1/PC2 are exported whether or not K-means ran. A well too small to cluster must not
    export an unqualified `PC1` — the verdict has to be computed for the PCA columns themselves."""
    rng = np.random.default_rng(3)
    art = {"ids": np.array([1, 2]), "spectra": rng.random((2, 40)),
           "wn": np.linspace(400.0, 3100.0, 40)}
    snap = rs.compute_snapshot(art)
    assert "pca" in snap and "cluster_kmeans3" not in snap     # 2 cells: PCA yes, KMeans no
    assert isinstance(snap.get("substrate_confound"), dict)
    # (the 2-cell CSV crash this used to sidestep is fixed — see
    #  test_a_two_cell_well_renders_a_csv_with_only_the_component_that_exists)
    assert rs._sfx_from(snap, __import__(
        "raman.analysis.substrate_confound", fromlist=["x"]).csv_column_suffix) != ""


def test_snapshot_csv_suffix_touches_only_embedding_columns():
    """The rename is scoped to what the embedding produced. Band means, area and group are
    measurements, not projections, and a substrate verdict says nothing about them."""
    rows = _rows(rs.snapshot_csv(_full_snap("confounded")))
    assert rows[0][:5] == ["cell_id", "band_a_mean", "band_b_mean", "Cell Area", "group"]


def test_snapshot_csv_omits_absent_columns():
    rows = _rows(rs.snapshot_csv({"ids": np.array([7, 8]),
                                  "group": np.array(["a", "b"], dtype=object)}))
    assert rows[0] == ["cell_id", "group"]      # only present keys become columns
    assert rows[1] == ["7", "a"] and rows[2] == ["8", "b"]
    assert len(rows) == 3


# =================================================================================================
# Reproducibility of the Results snapshot (roadmap: "Make the Results PCA bit-reproducible").
#
# `PCA` was constructed with no `random_state` while the module docstring claimed the snapshot was
# "deterministic (PCA + KMeans random_state=42)". Only KMeans was seeded. At the shapes this app
# produces, sklearn's `svd_solver='auto'` selects the RANDOMIZED solver, which draws from the global
# RNG. `cluster_kmeans3` — an exported per-cell label written into results.csv — is derived from those
# coordinates.
#
# SIZE MATTERS IN THIS TEST. On a small matrix sklearn picks an exact solver and the result is
# deterministic even unseeded, so a small fixture would pass with the bug present and prove nothing.
# `test_the_fixture_is_large_enough_to_use_the_randomized_solver` guards the guard.
# =================================================================================================
import logging as _logging

import numpy as _np
import pytest as _pytest

from raman.analysis import results_snapshot as _rs

_N_CELLS, _N_WN = 600, 120          # > 500 rows and 10 comps << 0.8*min(shape) => randomized solver


@_pytest.fixture
def raman_logs():
    """`app_logging` sets propagate=False on the `raman` logger, so pytest's caplog never sees these
    records. Attach to the real logger."""
    records = []

    class _Collect(_logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    lg = _logging.getLogger("raman")
    h = _Collect(level=_logging.DEBUG)
    lg.addHandler(h)
    prev = lg.level
    lg.setLevel(_logging.DEBUG)
    try:
        yield records
    finally:
        lg.removeHandler(h)
        lg.setLevel(prev)


def _big_art(n=_N_CELLS, w=_N_WN):
    rng = _np.random.default_rng(7)
    return {"ids": _np.arange(n), "spectra": rng.normal(size=(n, w)),
            "area": _np.linspace(1.0, 2.0, n), "area_label": "Cell Area (µm²)"}


def test_the_fixture_is_large_enough_to_use_the_randomized_solver():
    """Guard-the-guard: prove an UNSEEDED PCA on this exact matrix is nondeterministic.

    Without this, the reproducibility tests below could pass simply because sklearn chose an exact
    solver, and they would keep passing if someone removed `random_state` again.
    """
    from sklearn.decomposition import PCA
    spec = _big_art()["spectra"]
    a = PCA(n_components=10).fit_transform(spec)
    b = PCA(n_components=10).fit_transform(spec)
    assert not _np.array_equal(a, b), (
        "unseeded PCA is deterministic at this size — the fixture is too small to detect the bug"
    )


def test_pca_coordinates_are_bit_reproducible():
    a = _rs.compute_snapshot(_big_art())
    b = _rs.compute_snapshot(_big_art())
    assert _np.array_equal(a["pca"], b["pca"]), "PCA coordinates differ between identical runs"
    assert _np.array_equal(a["pca_var"], b["pca_var"])


def test_the_exported_cluster_label_is_bit_reproducible():
    """`cluster_kmeans3` is written into the session's results.csv; it is derived from the PCA coords,
    so seeding KMeans alone never made it reproducible."""
    a = _rs.compute_snapshot(_big_art())
    b = _rs.compute_snapshot(_big_art())
    assert _np.array_equal(a["cluster_kmeans3"], b["cluster_kmeans3"])


def test_a_failing_pca_is_reported_and_not_swallowed(monkeypatch, raman_logs):
    import sklearn.decomposition as _skd

    def _boom(*a, **k):
        raise RuntimeError("LAPACK exploded")

    monkeypatch.setattr(_skd, "PCA", _boom)
    snap = _rs.compute_snapshot(_big_art(n=10, w=8))
    assert snap is not None and "pca" not in snap
    assert "cluster_kmeans3" not in snap, "clusters cannot exist without the coords they come from"
    assert any("PCA embedding omitted" in m for m in raman_logs), (
        "a failed PCA left the snapshot silently without its embedding"
    )


def test_a_failing_kmeans_is_reported_and_leaves_the_pca_intact(monkeypatch, raman_logs):
    import sklearn.cluster as _skc

    def _boom(*a, **k):
        raise RuntimeError("no clusters today")

    monkeypatch.setattr(_skc, "KMeans", _boom)
    snap = _rs.compute_snapshot(_big_art(n=10, w=8))
    assert "pca" in snap and "cluster_kmeans3" not in snap
    assert any("K-means cluster labels omitted" in m for m in raman_logs)


def test_a_failing_band_join_is_reported(raman_logs):
    snap = _rs.compute_snapshot(_big_art(n=10, w=8), band_ab=object())   # not unpackable
    assert snap is not None and "band_a" not in snap
    assert any("Band A/B columns omitted" in m for m in raman_logs)


def test_a_two_cell_well_renders_a_csv_with_only_the_component_that_exists():
    """A 2-cell well has ONE principal component, and the CSV must say so rather than crash.

    `compute_snapshot` sets ncomp = min(10, n_cells - 1, n_wn), so two finite cells yield a single
    component and `snap["pca"]` has shape (2, 1). The writer used to emit a `PC2` header and then
    index `pca[i, 1]`, raising IndexError. That is worse than a visible crash: `snapshot_csv` is
    called from `targeting_session._save_session` inside a try that logs "results snapshot skipped",
    so a 2-cell well silently lost its ENTIRE results.csv from the saved session.

    PC2 is dropped rather than padded because with two points a second principal axis is not missing
    data, it is not defined — and the header must agree with the row either way, or every column
    after it is misaligned.
    """
    rng = np.random.default_rng(3)
    art = {"ids": np.array([1, 2]), "spectra": rng.random((2, 40)),
           "wn": np.linspace(400.0, 3100.0, 40)}
    snap = rs.compute_snapshot(art)
    assert snap["pca"].shape == (2, 1), "premise: 2 cells must give exactly one component"

    rows = _rows(rs.snapshot_csv(snap))          # must not raise

    sub = rs._sfx_from(snap, __import__(
        "raman.analysis.substrate_confound", fromlist=["x"]).csv_column_suffix)
    assert f"PC1{sub}" in rows[0], rows[0]
    assert not any(c.startswith("PC2") for c in rows[0]), (
        f"PC2 was exported for a well that has only one component: {rows[0]}")
    # Header and body must agree, or a consumer silently reads the wrong column.
    assert len(rows) == 3 and all(len(r) == len(rows[0]) for r in rows[1:]),         f"header/row width mismatch: header {len(rows[0])}, rows {[len(r) for r in rows[1:]]}"
    assert float(rows[1][rows[0].index(f"PC1{sub}")]) == pytest.approx(
        float(snap["pca"][0, 0])), "PC1 value did not survive the render"
