"""Tests for raman_dataset.py — typed model of the analysis `art` dict (E17 Phase 1).

The core golden is the LOSSLESS from_art -> as_art round-trip (the migration is done without GUI
verification, so as_art must reproduce exactly what consumers read). Verified 13-key contract:
9 skeleton-nullable + 3 post-build-default (area_label/fl/fl_cid) + round_id (cross-session obs).
"""
import collections.abc as _abc

import numpy as np

from raman.session import raman_dataset as rd
from raman.session.raman_dataset import ALL_KEYS          # canonical 13-key contract (incl. round_id)


def _art_equal(a, b):
    """Key-by-key art comparison (dict == breaks on ndarray values)."""
    assert set(a) == set(b), f"key mismatch: {set(a) ^ set(b)}"
    for k in a:
        x, y = a[k], b[k]
        if isinstance(x, np.ndarray) or isinstance(y, np.ndarray):
            assert np.array_equal(np.asarray(x), np.asarray(y)), f"{k} arrays differ"
        elif isinstance(x, dict) and isinstance(y, dict):
            assert set(x) == set(y), f"{k} dict keys differ"
            for kk in x:
                xv, yv = x[kk], y[kk]
                if isinstance(xv, np.ndarray) or isinstance(yv, np.ndarray):
                    assert np.array_equal(np.asarray(xv), np.asarray(yv)), f"{k}[{kk}] differ"
                else:
                    assert xv == yv, f"{k}[{kk}] differ"
        else:
            assert x == y, f"{k} differ: {x!r} != {y!r}"
    return True


def _full_art():
    """A fully-populated (band-results/Path-C-shape) art with every key set."""
    ids = np.array([1, 2, 3])
    return {
        "ids": ids,
        "wn": np.linspace(600.0, 1800.0, 4),
        "spectra": np.arange(12, dtype=float).reshape(3, 4),
        "xs": np.array([1.0, 2.0, 3.0]),
        "ys": np.array([4.0, 5.0, 6.0]),
        "area": np.array([10.0, 20.0, 30.0]),
        "area_label": "Cell Area (µm²)",
        "built_from": "bandresults:live:7|bg=1",
        "point_spectra": {1: {0: np.ones(4), 1: np.full(4, 2.0)}, 2: {0: np.zeros(4)}},
        "gate_group": {1: "live", 2: "dead", 3: "live"},
        "fl": {"Live/Dead": np.array([0.1, 0.2, 0.3])},
        "fl_cid": {"Live/Dead": "0"},
        "round_id": np.array(["r1", "r1", "r2"], dtype=object),
        "batch_id": np.array(["batch:2026-05-01", "batch:2026-05-01", "batch:2026-06-15"], dtype=object),
        "experiment_id": "exp-abc",
        "well_id": "A1",
        "spectra_raw": np.arange(12, dtype=float).reshape(3, 4) + 0.5,
        "wn_raw": np.linspace(500.0, 1900.0, 4),          # native/uncropped axis (distinct from wn)
        "point_spectra_raw": {1: {0: np.ones(4) * 3, 1: np.full(4, 4.0)}, 2: {0: np.full(4, 5.0)}},
        "sample_meta": {"cell_type": np.array(["Huh7", "Huh7", "pHDF"], dtype=object)},
        "point_xy": {1: {0: (1.0, 2.0)}, 2: {0: (3.0, 4.0)}},
        "point_region": {1: {0: "nuclear"}},
        "point_fl": {1: {0: 0.5}},
    }


def _skeleton_art():
    """The 9-key skeleton (cells-mode: spectra/wn/point_spectra/gate_group None; no post-build keys)."""
    return {"ids": np.array([1, 2]), "wn": None, "spectra": None,
            "xs": np.array([1.0, 2.0]), "ys": np.array([3.0, 4.0]),
            "area": np.array([5.0, 6.0]), "built_from": "cells:2:1,2",
            "point_spectra": None, "gate_group": None}


def test_from_art_none_and_empty_yield_safe_defaults():
    for src in (None, {}):
        art = rd.RamanDataset.from_art(src).as_art()
        assert set(art) == ALL_KEYS
        assert art["ids"] is None and art["spectra"] is None and art["wn"] is None
        assert art["area_label"] == "Cell Area"          # post-build default
        assert art["fl"] == {} and art["fl_cid"] == {}
    assert rd.RamanDataset.from_art(None).n_obs == 0


def test_full_art_round_trips_losslessly():
    art = _full_art()
    back = rd.RamanDataset.from_art(art).as_art()
    _art_equal(back, art)                                 # every key reproduced exactly


def test_skeleton_art_round_trips_and_adds_post_build_defaults():
    art = _skeleton_art()
    ds = rd.RamanDataset.from_art(art)
    back = ds.as_art()
    # the 9 skeleton keys round-trip
    for k in ("ids", "wn", "spectra", "xs", "ys", "area", "built_from",
              "point_spectra", "gate_group"):
        if isinstance(art[k], np.ndarray):
            assert np.array_equal(back[k], art[k])
        else:
            assert back[k] == art[k]
    # the 3 post-build keys are surfaced with their consumer defaults
    assert set(back) == ALL_KEYS
    assert back["area_label"] == "Cell Area" and back["fl"] == {} and back["fl_cid"] == {}


def test_built_from_is_verbatim():
    for tok in ("cells:3:1,2,3", "bandresults:live:7|bg=0", "/path/to/scan.txt"):
        ds = rd.RamanDataset.from_art({"built_from": tok})
        assert ds.built_from == tok and ds.as_art()["built_from"] == tok


def test_typed_accessors_and_no_array_copy():
    art = _full_art()
    ds = rd.RamanDataset.from_art(art)
    assert ds.n_obs == 3 and ds.n_var == 4
    assert ds.X is art["spectra"]                        # no copy of the big matrix
    assert ds.ids is art["ids"] and ds.area is art["area"]
    assert ds.area_label == "Cell Area (µm²)"
    assert ds.fl["Live/Dead"].tolist() == [0.1, 0.2, 0.3]
    assert ds.fl_cid == {"Live/Dead": "0"}
    assert rd.RamanDataset.from_art(_skeleton_art()).n_var == 0   # wn None -> 0


def test_fl_stays_name_keyed():
    # Phase 1 is behaviour-preserving: fl is name-keyed exactly like art (no cid re-keying).
    ds = rd.RamanDataset.from_art(_full_art())
    assert list(ds.fl.keys()) == ["Live/Dead"]
    assert list(ds.as_art()["fl"].keys()) == ["Live/Dead"]


# ---- E17 Phase 4: RamanDataset as a MutableMapping (the live `art` shim) ----

def test_ramandataset_is_a_mutable_mapping_and_truthy():
    ds = rd.RamanDataset()
    assert isinstance(ds, _abc.MutableMapping)
    assert bool(ds) is True                      # never the "missing" case behind `art or {}`
    assert (ds or {}) is ds


def test_dict_access_routes_to_typed_fields_both_ways():
    ds = rd.RamanDataset()
    ds["ids"] = np.array([1, 2, 3])
    assert ds.ids.tolist() == [1, 2, 3] and np.array_equal(ds["ids"], ds.ids)
    ds["spectra"] = np.zeros((3, 4))             # "spectra" key routes to the X field
    assert ds.X.shape == (3, 4) and ds["spectra"] is ds.X
    ds["area_label"] = "Cell Area (µm²)"
    assert ds.area_label == "Cell Area (µm²)"
    ds["fl"] = {"DAPI": np.array([1.0])}
    assert ds["fl"]["DAPI"].tolist() == [1.0] and ds.fl is ds["fl"]


def test_get_with_default_and_skeleton_presence():
    ds = rd.RamanDataset()
    assert ds.get("ids") is None                 # skeleton default
    assert ds.get("area_label", "Cell Area") == "Cell Area"
    assert (ds.get("fl") or {}) == {}            # the `or {}` idiom
    assert ds.get("missing") is None
    for k in ("ids", "wn", "spectra", "xs", "ys", "area", "built_from",
              "point_spectra", "gate_group", "area_label", "fl", "fl_cid", "round_id"):
        assert k in ds                           # all 13 keys present (routed)
    assert "missing" not in ds


def test_unknown_key_falls_through_to_extra_defensively():
    ds = rd.RamanDataset()
    ds["_probe"] = 7                             # not one of the 12 -> _extra (defensive)
    assert ds["_probe"] == 7 and ds.get("_probe") == 7
    assert "_probe" in ds


def test_fresh_ramandataset_reads_like_the_old_skeleton():
    art = rd.RamanDataset().as_art()
    for k in ("ids", "wn", "spectra", "xs", "ys", "area", "built_from",
              "point_spectra", "gate_group"):
        assert art[k] is None
    assert art["area_label"] == "Cell Area" and art["fl"] == {} and art["fl_cid"] == {}


def test_validate_flags_misalignment_but_from_art_does_not_raise():
    good = rd.RamanDataset.from_art(_full_art())
    assert good.validate() == (True, [])
    # a length mismatch is flagged, not raised
    bad = rd.RamanDataset(ids=np.array([1, 2, 3]), xs=np.array([1.0, 2.0]))
    ok, problems = bad.validate()
    assert ok is False and any("xs" in p for p in problems)
    # fl / fl_cid key-set mismatch flagged
    bad2 = rd.RamanDataset(ids=np.array([1]), fl={"a": np.array([1.0])}, fl_cid={})
    ok2, problems2 = bad2.validate()
    assert ok2 is False and any("fl" in p for p in problems2)
    # constructing misaligned data must NOT raise (Phase 1 permissive)
    rd.RamanDataset.from_art({"ids": np.array([1, 2, 3]), "xs": np.array([1.0])})


def test_validate_or_raise_enforces_and_point_layer_subset():
    import pytest
    good = rd.RamanDataset.from_art(_full_art())
    assert good.validate_or_raise("ctx") is good           # valid → returns self, no raise
    # a point layer referencing a cell absent from ids is flagged AND raised by the enforcing variant
    bad = rd.RamanDataset(ids=np.array([1, 2]),
                          point_spectra={1: {0: np.zeros(3)}, 9: {0: np.zeros(3)}})
    ok, problems = bad.validate()
    assert ok is False and any("point_spectra" in p for p in problems)
    with pytest.raises(rd.DataModelError):
        bad.validate_or_raise("analysis_ingest")


def test_validate_flags_wavenumber_column_mismatch():
    import pytest
    # X's wavenumber columns must equal len(wn) — the var-axis alignment the choke-point advertises.
    bad = rd.RamanDataset(ids=np.array([1, 2]), wn=np.arange(5.0), X=np.zeros((2, 4)))  # 4 cols != 5 wn
    ok, problems = bad.validate()
    assert ok is False and any("wavenumber column" in p for p in problems)
    with pytest.raises(rd.DataModelError):
        bad.validate_or_raise("ingest")
    # matching columns pass
    assert rd.RamanDataset(ids=np.array([1, 2]), wn=np.arange(5.0), X=np.zeros((2, 5))).validate()[0]


def test_validate_flags_duplicate_and_nonfinite_ids():
    dup = rd.RamanDataset(ids=np.array([1, 2, 2]))
    ok, problems = dup.validate()
    assert ok is False and any("unique" in p for p in problems)
    nonfin = rd.RamanDataset(ids=np.array([1.0, np.nan]))
    ok2, problems2 = nonfin.validate()
    assert ok2 is False and any("non-finite" in p for p in problems2)


# ---- Task 1.3: round_id obs column (12→13-key contract) ----

def test_round_id_survives_roundtrip_and_validates():
    from raman.session.raman_dataset import RamanDataset, ALL_KEYS
    assert "round_id" in ALL_KEYS and len(ALL_KEYS) == 23
    art = {"ids": np.array([1, 2]), "wn": np.array([1.0]), "spectra": np.array([[1.], [2.]]),
           "xs": np.array([0, 1]), "ys": np.array([0, 0]), "area": np.array([1, 1]),
           "round_id": np.array(["r1", "r2"], dtype=object)}
    ds = RamanDataset.from_art(art); ds.validate_or_raise()
    assert list(ds.as_art()["round_id"]) == ["r1", "r2"]


def test_round_id_length_mismatch_raises():
    import pytest
    # round_id must be aligned to obs: a wrong length is genuine corruption → refuse.
    bad = rd.RamanDataset(ids=np.array([1, 2, 3]),
                          round_id=np.array(["r1", "r2"], dtype=object))   # 2 != 3
    ok, problems = bad.validate()
    assert ok is False and any("round_id" in p for p in problems)
    with pytest.raises(rd.DataModelError):
        bad.validate_or_raise("ingest")


# ---- Task B2: batch_id obs column + experiment_id/well_id identity scalars (composite key) ----

def test_spine_keys_round_trip():
    from raman.session.raman_dataset import RamanDataset, ALL_KEYS
    art = {
        "ids": np.array([1, 2]), "wn": np.array([100.0, 200.0]),
        "spectra": np.zeros((2, 2)), "xs": np.zeros(2), "ys": np.zeros(2), "area": np.zeros(2),
        "batch_id": np.array(["batch0", "batch0"], dtype=object),
        "experiment_id": "exp-abc", "well_id": "A1",
    }
    ds = RamanDataset.from_art(art)
    assert list(ds["batch_id"]) == ["batch0", "batch0"]
    assert ds["experiment_id"] == "exp-abc"
    assert ds["well_id"] == "A1"
    # lossless: as_art re-emits the new keys
    out = ds.as_art()
    assert out["experiment_id"] == "exp-abc" and out["well_id"] == "A1"
    assert {"batch_id", "experiment_id", "well_id"} <= ALL_KEYS


def test_batch_id_length_is_validated():
    ds = rd.RamanDataset(ids=np.array([1, 2]), batch_id=np.array(["b"], dtype=object))  # wrong length
    ok, problems = ds.validate()
    assert not ok and any("batch_id" in p for p in problems)


# ---- Task C1: first-class raw per-cell + per-point spectra (A19) ----

def test_raw_arrays_round_trip_and_validate():
    import numpy as np
    from raman.session.raman_dataset import RamanDataset, ALL_KEYS
    art = {
        "ids": np.array([1, 2]), "wn": np.array([100.0, 200.0]), "spectra": np.zeros((2, 2)),
        "spectra_raw": np.ones((2, 2)),
        "point_spectra_raw": {1: {0: np.array([1.0, 2.0])}},
    }
    ds = RamanDataset.from_art(art)
    assert ds["spectra_raw"].shape == (2, 2)
    assert {"spectra_raw", "point_spectra_raw"} <= ALL_KEYS
    # X_raw row-count is validated against n_obs
    bad = RamanDataset(ids=np.array([1, 2]), X_raw=np.ones((1, 2)))
    ok, problems = bad.validate()
    assert not ok and any("spectra_raw" in p or "X_raw" in p for p in problems)


# ---- Task C1b: wn_raw — the native/uncropped axis for spectra_raw/point_spectra_raw ----

def test_wn_raw_native_axis_round_trips():
    from raman.session.raman_dataset import RamanDataset, ALL_KEYS
    assert "wn_raw" in ALL_KEYS and len(ALL_KEYS) == 23
    # spectra_raw is on the NATIVE axis (3 cols) while the preprocessed wn is cropped (2 cols); wn_raw
    # carries that native axis so the raw spectra stay interpretable independent of the crop.
    art = {"ids": np.array([1, 2]), "wn": np.array([100.0, 200.0]), "spectra": np.zeros((2, 2)),
           "spectra_raw": np.ones((2, 3)), "wn_raw": np.array([90.0, 100.0, 200.0])}
    ds = RamanDataset.from_art(art)
    assert np.array_equal(ds["wn_raw"], [90.0, 100.0, 200.0])
    assert np.array_equal(ds.as_art()["wn_raw"], [90.0, 100.0, 200.0])   # lossless re-emit


# ---- Task D1: open sample_meta columns + reserved per-point xy/region/fl slots ----

def test_sample_meta_and_point_slots_round_trip_and_validate():
    import numpy as np
    from raman.session.raman_dataset import RamanDataset, ALL_KEYS
    art = {
        "ids": np.array([1, 2]), "wn": np.array([100.0, 200.0]), "spectra": np.zeros((2, 2)),
        "sample_meta": {"cell_type": np.array(["Huh7", "Huh7"], dtype=object)},
        "point_xy": {1: {0: (10.0, 20.0)}}, "point_region": {}, "point_fl": {},
    }
    ds = RamanDataset.from_art(art)
    assert ds["sample_meta"]["cell_type"][1] == "Huh7"
    assert ds["point_xy"][1][0] == (10.0, 20.0)
    assert {"sample_meta", "point_xy", "point_region", "point_fl"} <= ALL_KEYS
    # a sample_meta column of the wrong length is flagged
    bad = RamanDataset(ids=np.array([1, 2]),
                       sample_meta={"treatment": np.array(["Dox"], dtype=object)})
    ok, problems = bad.validate()
    assert not ok and any("sample_meta" in p and "treatment" in p for p in problems)


def test_validate_flags_stray_cids_in_the_new_point_layers():
    from raman.session.raman_dataset import RamanDataset
    # point_spectra_raw / point_xy / point_region / point_fl are cid-keyed layers; a key absent from
    # ids is a dangling reference the same way a stray point_spectra key is, and must be flagged.
    for layer in ("point_spectra_raw", "point_xy", "point_region", "point_fl"):
        ds = RamanDataset(ids=np.array([1, 2]), **{layer: {99: {0: 0.5}}})   # 99 not in ids
        ok, problems = ds.validate()
        assert not ok and any(layer in p for p in problems), (layer, problems)
    # a point_fl referencing ONLY present cells passes (guard is not a blanket reject)
    good = RamanDataset(ids=np.array([1, 2]), point_fl={1: {0: 0.5}})
    assert good.validate() == (True, [])
