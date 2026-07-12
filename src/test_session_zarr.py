"""Round-trip equivalence for the RamanDataset <-> zarr store (session_zarr.py).

The regression net for the session-format migration (docs/ZARR_MIGRATION.md): every field the analysis
data model carries must survive write -> read BIT-for-BIT, because these exact per-cell-mean and per-point
values feed the crown-jewel permutation statistics. When the store is later wired into the live save/load
path, this test is what proves the migration lossless.
"""
import numpy as np
import pytest

import raman_dataset as rd

pytest.importorskip("zarr", reason="zarr not installed")
import session_zarr as sz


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


def test_the_store_is_a_single_file(tmp_path):
    """A session must be one document, not a directory of chunks (zip store)."""
    p = tmp_path / "one.rmz"
    sz.write_dataset_zarr(_full_dataset(), p)
    assert p.is_file()
