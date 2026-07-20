"""Round-trip equivalence for the RamanDataset <-> zarr store (session_zarr.py).

The regression net for the session-format migration (docs/ZARR_MIGRATION.md): every field the analysis
data model carries must survive write -> read BIT-for-BIT, because these exact per-cell-mean and per-point
values feed the crown-jewel permutation statistics. When the store is later wired into the live save/load
path, this test is what proves the migration lossless.
"""
import json

import numpy as np
import pytest

from raman.session import raman_dataset as rd

pytest.importorskip("zarr", reason="zarr not installed")
from raman.session import session_zarr as sz


def _full_dataset(seed=0):
    rng = np.random.default_rng(seed)
    n_obs, n_var = 5, 8
    ids = np.array([1, 2, 3, 4, 5], dtype=np.int64)
    ds = rd.RamanDataset(
        ids=ids,
        wn=np.linspace(400.0, 3100.0, n_var),
        X=rng.normal(size=(n_obs, n_var)),                 # float64 — bit-exactness matters
        xs=rng.normal(size=n_obs), ys=rng.normal(size=n_obs), area=rng.uniform(10, 200, n_obs),
        fl={"live": rng.uniform(0, 1, n_obs), "dead": rng.uniform(0, 1, n_obs)},
        fl_cid={"live": 0, "dead": 1},
        point_spectra={
            1: {0: rng.normal(size=n_var), 1: rng.normal(size=n_var)},
            2: {0: rng.normal(size=n_var)},
            4: {0: rng.normal(size=n_var), 1: rng.normal(size=n_var), 2: rng.normal(size=n_var)},
        },
        gate_group={1: "GroupA", 2: "GroupB", 4: "GroupA"},
        round_id=np.array(["r1", "r1", "r2", "r2", "r2"], dtype=object),
        area_label="Cell Area",
        built_from="sig123|bg=1",
    )
    assert ds.validate() == (True, [])          # the synthetic dataset is itself aligned
    return ds


def _assert_equal(a: rd.RamanDataset, b: rd.RamanDataset):
    for f in ("ids", "wn", "X", "xs", "ys", "area"):
        va, vb = getattr(a, f), getattr(b, f)
        assert (va is None) == (vb is None), f
        if va is not None:
            assert np.array_equal(va, vb), f"{f} differs"
            assert np.asarray(va).dtype == np.asarray(vb).dtype, f"{f} dtype differs"
    assert a.area_label == b.area_label
    assert a.built_from == b.built_from
    assert set(a.fl) == set(b.fl)
    for k in a.fl:
        assert np.array_equal(a.fl[k], b.fl[k]), f"fl[{k}] differs"
    assert a.fl_cid == b.fl_cid
    assert (a.gate_group or {}) == (b.gate_group or {})
    ra, rb = a.round_id, b.round_id
    assert (ra is None) == (rb is None), "round_id presence differs"
    if ra is not None:
        assert list(ra) == list(rb), "round_id differs"
    # point_spectra: same cells, same sub-points, bit-identical spectra
    pa, pb = a.point_spectra or {}, b.point_spectra or {}
    assert set(pa) == set(pb)
    for cid in pa:
        assert set(pa[cid]) == set(pb[cid])
        for sub in pa[cid]:
            assert np.array_equal(pa[cid][sub], pb[cid][sub]), f"point_spectra[{cid}][{sub}] differs"


def test_full_dataset_round_trips_bit_for_bit(tmp_path):
    ds = _full_dataset()
    p = tmp_path / "session.rmz"
    sz.write_dataset_zarr(ds, p)
    assert p.exists() and p.stat().st_size > 0
    back = sz.read_dataset_zarr(p)
    _assert_equal(ds, back)
    assert back.validate() == (True, [])          # still an aligned, valid dataset after the round-trip


def test_round_trips_from_a_plain_art_dict(tmp_path):
    art = _full_dataset().as_art()
    p = tmp_path / "session.rmz"
    sz.write_dataset_zarr(art, p)                  # accepts an art dict, not just a RamanDataset
    back = sz.read_dataset_zarr(p)
    _assert_equal(rd.RamanDataset.from_art(art), back)


def test_minimal_dataset_with_none_fields(tmp_path):
    ds = rd.RamanDataset(ids=np.array([7, 8]), wn=np.arange(3.0), X=np.zeros((2, 3)))
    p = tmp_path / "min.rmz"
    sz.write_dataset_zarr(ds, p)
    back = sz.read_dataset_zarr(p)
    assert np.array_equal(back.ids, ds.ids) and np.array_equal(back.X, ds.X)
    assert back.xs is None and back.ys is None and back.area is None
    assert back.point_spectra is None and back.gate_group is None
    assert back.fl == {} and back.fl_cid == {}


def test_round_id_obs_column_round_trips(tmp_path):
    # The 12->13-key contract added round_id (cross-session acquisition round). The zarr store must
    # carry it or the core obs column silently vanishes on a round-trip (session_zarr is the DECIDED
    # session format). Strings are categorical-encoded (zarr v3 has no stable unicode-array spec).
    ds = rd.RamanDataset(ids=np.array([1, 2, 3]), wn=np.arange(4.0), X=np.zeros((3, 4)),
                         round_id=np.array(["r1", "r1", "r2"], dtype=object))
    p = tmp_path / "rid.rmz"
    sz.write_dataset_zarr(ds, p)
    back = sz.read_dataset_zarr(p)
    assert list(back.round_id) == ["r1", "r1", "r2"]
    back.validate_or_raise()                       # still length-aligned to ids after the round-trip


def test_the_store_is_a_single_file(tmp_path):
    """A session must be one document, not a directory of chunks (zip store)."""
    p = tmp_path / "one.rmz"
    sz.write_dataset_zarr(_full_dataset(), p)
    assert p.is_file()


# The art-keys write_dataset_zarr actually serializes today (determined by READING the writer, not
# guessing): X(spectra)+wn+obs(ids/xs/ys/area)+round_id + fl/fl_cid + point_spectra + gate_group +
# area_label/built_from attrs.
_PERSISTED_KEYS = frozenset({
    "spectra", "wn", "ids", "xs", "ys", "area", "area_label", "built_from",
    "fl", "fl_cid", "round_id", "point_spectra", "gate_group",
})
# Phase-0 keys DEFERRED to Phase-0b persistence — deliberately NOT written yet. This set is the guard:
# if a future field becomes persisted it must move OUT of here (into _PERSISTED_KEYS), and a brand-new
# ALL_KEYS field must be classified into one set or the other or this test fails.
_DEFERRED_KEYS = frozenset({
    "batch_id", "experiment_id", "well_id",
    "spectra_raw", "point_spectra_raw", "wn_raw",
    "sample_meta", "point_xy", "point_region", "point_fl",
})


def test_persisted_and_deferred_keys_partition_all_keys():
    """A future persisted field can't be silently dropped: the set of ALL_KEYS NOT written by the zarr
    writer must EQUAL the explicit, documented DEFERRED set (and persisted + deferred must partition
    ALL_KEYS with no overlap and nothing left unclassified)."""
    from raman.session.raman_dataset import ALL_KEYS
    assert _PERSISTED_KEYS.isdisjoint(_DEFERRED_KEYS)
    assert _PERSISTED_KEYS | _DEFERRED_KEYS == ALL_KEYS, (
        "unclassified art keys", ALL_KEYS ^ (_PERSISTED_KEYS | _DEFERRED_KEYS))
    assert (ALL_KEYS - _PERSISTED_KEYS) == _DEFERRED_KEYS


def test_deferred_keys_are_not_recovered_by_a_round_trip(tmp_path):
    """Functional backstop for the partition guard: a dataset carrying every DEFERRED field, written
    and read back, comes back with those fields at their empty defaults (they are genuinely dropped),
    while a persisted column (round_id) survives — so the classification above reflects reality."""
    ds = _full_dataset()
    ds.batch_id = np.array(["batch:x"] * ds.n_obs, dtype=object)
    ds.experiment_id, ds.well_id = "exp-9", "B2"
    ds.X_raw = np.asarray(ds.X) + 0.5
    ds.wn_raw = np.asarray(ds.wn)
    ds.point_spectra_raw = {1: {0: np.zeros(ds.n_var)}}
    ds.sample_meta = {"cell_type": np.array(["Huh7"] * ds.n_obs, dtype=object)}
    ds.point_fl = {1: {0: 0.5}}
    p = tmp_path / "deferred.rmz"
    sz.write_dataset_zarr(ds, p)
    back = sz.read_dataset_zarr(p)
    assert back.batch_id is None and back.experiment_id is None and back.well_id is None
    assert back.X_raw is None and back.wn_raw is None and back.point_spectra_raw is None
    assert back.sample_meta == {} and back.point_fl is None
    assert list(back.round_id) == list(ds.round_id)     # a PERSISTED column really does survive


# ---- C1: session raster artifacts (images + cell/nucleus label masks) --------------------------------
def _rasters(seed=1):
    """A representative raster bundle: a uint16 BF image, two uint8 FL channels, and int32 label masks —
    the exact dtypes the real session carries, so the round-trip must preserve them EXACTLY (not upcast)."""
    rng = np.random.default_rng(seed)
    return {
        "bf": rng.integers(0, 65535, size=(40, 50), dtype=np.uint16),
        "fl": {"GFP": rng.integers(0, 255, size=(40, 50), dtype=np.uint8),
               "DAPI": rng.integers(0, 255, size=(40, 50), dtype=np.uint8)},
        "labels": rng.integers(0, 30, size=(40, 50), dtype=np.int32),
        "nucleus_mask": rng.integers(0, 30, size=(40, 50), dtype=np.int32),
        "nucleus_manual_mask": rng.integers(0, 5, size=(40, 50), dtype=np.int32),
    }


def test_rasters_round_trip_bit_for_bit(tmp_path):
    """Every raster survives write -> read bit-identical, dtype included (image/mask values are lossless)."""
    r = _rasters()
    p = tmp_path / "rasters.rmz"
    sz.write_rasters_zarr(r, p)
    got = sz.read_rasters_zarr(p)
    np.testing.assert_array_equal(got["bf"], r["bf"])
    assert got["bf"].dtype == r["bf"].dtype
    assert set(got["fl"]) == set(r["fl"])
    for name, arr in r["fl"].items():
        np.testing.assert_array_equal(got["fl"][name], arr)
        assert got["fl"][name].dtype == arr.dtype
    for key in ("labels", "nucleus_mask", "nucleus_manual_mask"):
        np.testing.assert_array_equal(got[key], r[key])
        assert got[key].dtype == r[key].dtype


def test_rasters_none_tolerant(tmp_path):
    """Absent fields (only bf given) come back as {} / None, never as an error — mirrors write_dataset_zarr."""
    p = tmp_path / "partial.rmz"
    sz.write_rasters_zarr({"bf": np.zeros((3, 3), np.uint8)}, p)
    got = sz.read_rasters_zarr(p)
    np.testing.assert_array_equal(got["bf"], np.zeros((3, 3), np.uint8))
    assert got["fl"] == {}
    assert got["labels"] is None and got["nucleus_mask"] is None and got["nucleus_manual_mask"] is None


def test_rasters_empty_bundle(tmp_path):
    """An entirely-empty bundle still writes a valid single-file store and reads back all-None."""
    p = tmp_path / "empty.rmz"
    sz.write_rasters_zarr({}, p)
    assert p.is_file()
    got = sz.read_rasters_zarr(p)
    assert got["bf"] is None and got["fl"] == {} and got["labels"] is None


def test_rasters_store_is_single_file(tmp_path):
    """The raster store is one .rmz document, not a directory of chunks."""
    p = tmp_path / "one_rasters.rmz"
    sz.write_rasters_zarr(_rasters(), p)
    assert p.is_file()


# ---- C1b: session config blobs (small JSON state) ----------------------------------------------------
def _config():
    """Representative config, shaped like the Track-A slice to_dict outputs (JSON-canonical: lists, str keys,
    primitives) — the exact blobs the migration doc lists under config/."""
    return {
        "fl_gates": {"threshold": 1234.5, "mode": "above"},
        "region_polys": [[[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]]],
        "include_polys": [],
        "blank_px": [[10.0, 20.0], [30.0, 40.0]],
        "blank_ids": [1, 2, 3],
        "blank_seq": 7,
        "layer_display": {"bf": {"opacity": 0.8}, "fl": {"GFP": {"opacity": 0.5}}},
        "nucleus_cell_status": {"5": "measured", "6": "remaining"},
        "scale_bar": {"length_um": 50, "thickness": 3, "font": 12},
        "stitch": {"cols": 4, "rows": 3},
    }


def test_config_round_trip_json_equivalent(tmp_path):
    """Every config blob survives write -> read equal after JSON normalization (zarr attrs are JSON, which is
    exactly the persisted to_dict contract)."""
    cfg = _config()
    p = tmp_path / "config.rmz"
    sz.write_config_zarr(cfg, p)
    got = sz.read_config_zarr(p)
    assert got == json.loads(json.dumps(cfg))
    # spot-check a couple of representative blobs literally
    assert got["blank_seq"] == 7
    assert got["region_polys"] == [[[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]]]
    assert got["nucleus_cell_status"] == {"5": "measured", "6": "remaining"}


def test_config_none_and_absent_omitted(tmp_path):
    """None-valued and absent blobs are dropped, not stored as null — read returns only the present keys."""
    p = tmp_path / "partial.rmz"
    sz.write_config_zarr({"blank_seq": 3, "fl_gates": None}, p)   # fl_gates None; the other 8 absent
    got = sz.read_config_zarr(p)
    assert got == {"blank_seq": 3}


def test_config_empty(tmp_path):
    """An empty config still writes a valid single-file store with an empty config group."""
    p = tmp_path / "empty_cfg.rmz"
    sz.write_config_zarr({}, p)
    assert p.is_file()
    assert sz.read_config_zarr(p) == {}
