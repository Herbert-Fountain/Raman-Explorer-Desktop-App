"""session_zarr.py — the analysis RamanDataset <-> a single-file zarr store (session-format migration).

Phase 1 of the migration planned in docs/ZARR_MIGRATION.md: a pure, Qt-free, unit-testable reader/writer
for the analysis payload (the AnnData-shaped `RamanDataset` in raman_dataset.py — X, wn, obs, the FL
readouts, the point-level spectra layer, the gate groups). It writes a **zarr v3 zip store** so a session
stays a single-file "document", with the ragged `point_spectra` layer flattened CSR-style (a contiguous
values matrix + parallel index columns) so it is chunked, compressed, and by-cell sliceable rather than a
Python dict-of-tiny-arrays held whole in RAM.

This module deliberately does NOT touch the live `.zip` save/load path (session_io.py). It is the proven
core that the staged rollout wires in later, behind a flag, once it round-trips a real session bit-for-bit
(see test_session_zarr.py). Dtype is preserved per-array: the writer follows each array's own dtype, so a
session round-trips bit-for-bit whatever the dtype. The live analysis spectra are now stored float32
(store-float32/compute-float64; see analysis_ingest._STORE_DTYPE), which this store carries through
faithfully; the compute path re-promotes to float64 at every boundary, so the crown-jewel permutation
stats stay double-precision.

Layout (group `/`):
    root.attrs           schema_version, area_label, built_from, fl_cid, fl_names, has_* flags
    X                    (n_obs, n_var) float  — preprocessed per-cell spectra
    wn                   (n_var,)              — wavenumber (var) axis
    obs/{ids,xs,ys,area} (n_obs,)              — per-cell columns (only those present)
    obs/round_id_codes   (n_obs,)              — acquisition-round categorical codes (cats in root.attrs)
    fl/<name>            (n_obs,)              — one array per FL channel; fl_cid carried in root.attrs
    point_spectra/values (n_points, n_var)     — CSR-flattened point spectra
    point_spectra/cell_ids, /subs  (n_points,) — parallel index columns
    gate_group/cell_ids, /labels               — per-cell gate label map
"""
from __future__ import annotations

import warnings

import numpy as np

SCHEMA_VERSION = 1

# obs columns that are simple per-cell numeric vectors (stored under obs/).
_OBS_COLS = ("ids", "xs", "ys", "area")


def _open_write(path):
    import zarr
    from zarr.storage import ZipStore
    store = ZipStore(str(path), mode="w")
    return store, zarr.open_group(store=store, mode="w")


def _new_array(group, name, data):
    """Create + fill a zarr array from `data`, chunked along axis 0. Returns nothing."""
    a = np.asarray(data)
    chunks = None
    if a.ndim >= 1 and a.shape[0] > 0:
        # chunk ~a few thousand rows so a large X / point matrix streams by blocks, not whole.
        row = int(min(a.shape[0], max(1, 4096)))
        chunks = (row,) + a.shape[1:]
    arr = group.create_array(name=name, shape=a.shape, dtype=a.dtype, chunks=chunks or a.shape)
    if a.size:
        arr[...] = a


def write_dataset_zarr(ds, path) -> None:
    """Write a RamanDataset (or an art dict) to a single-file zarr zip store at `path`.

    Phase-0 scope — this serializes the CORE analysis payload and is bit-lossless for each of those
    arrays (dtype preserved). PERSISTED: the preprocessed spectra ``X`` (the ``spectra`` key) and the
    ``wn`` axis, the per-cell obs columns ``ids``/``xs``/``ys``/``area`` and the ``round_id``
    categorical, the name-keyed ``fl`` channels with ``fl_cid``, the ragged ``point_spectra`` layer,
    the ``gate_group`` map, and the ``area_label``/``built_from`` scalars. `ds` may be a RamanDataset
    or a plain art dict (wrapped via RamanDataset.from_art); None fields are omitted and reconstructed
    as None.

    DEFERRED — NOT written yet (persistence of the plate/experiment spine is Phase-0b): ``batch_id``,
    ``experiment_id``, ``well_id``, ``spectra_raw``, ``point_spectra_raw``, ``wn_raw``, ``sample_meta``,
    ``point_xy``, ``point_region``, ``point_fl``. Dropping them is acceptable for Phase 0 (``batch_id``
    and the raw spectra/``wn_raw`` are re-derived at the ingest choke-point on load; the reserved point
    slots are empty at v1) — the guard test_persisted_and_deferred_keys_partition_all_keys keeps this
    split honest so no future persisted field is silently dropped."""
    from raman.session import raman_dataset as _rd
    if not isinstance(ds, _rd.RamanDataset):
        ds = _rd.RamanDataset.from_art(ds)

    with warnings.catch_warnings():
        # zarr's ZipStore emits a benign "Duplicate name: zarr.json" UserWarning as it writes group +
        # array metadata into the archive; it does not affect correctness of the round-trip.
        warnings.simplefilter("ignore", UserWarning)
        store, root = _open_write(path)
        try:
            root.attrs["schema_version"] = SCHEMA_VERSION
            root.attrs["area_label"] = ds.area_label
            root.attrs["built_from"] = ds.built_from if ds.built_from is not None else ""
            root.attrs["has_built_from"] = ds.built_from is not None
            root.attrs["fl_cid"] = {str(k): int(v) for k, v in (ds.fl_cid or {}).items()}
            root.attrs["fl_names"] = list((ds.fl or {}).keys())

            if ds.X is not None:
                _new_array(root, "X", np.asarray(ds.X))
            if ds.wn is not None:
                _new_array(root, "wn", np.asarray(ds.wn))

            obs = root.create_group("obs")
            for col in _OBS_COLS:
                v = getattr(ds, col)
                if v is not None:
                    _new_array(obs, col, np.asarray(v))
            # round_id (per-cell acquisition round, object strings; 12->13-key contract) —
            # categorical-encoded like gate_group below, since zarr v3 has no stable unicode-array
            # spec. Codes live under obs/, the small categories list in root.attrs.
            if ds.round_id is not None:
                _rids = [str(r) for r in np.asarray(ds.round_id)]
                _rcats = sorted(set(_rids))
                _rcode = {c: i for i, c in enumerate(_rcats)}
                _new_array(obs, "round_id_codes",
                           np.asarray([_rcode[r] for r in _rids], dtype="int64"))
                root.attrs["round_id_categories"] = _rcats

            if ds.fl:
                flg = root.create_group("fl")
                for name, v in ds.fl.items():
                    if v is not None:
                        _new_array(flg, str(name), np.asarray(v))

            # point_spectra {cid: {sub: (n_var,)}} -> CSR (values, cell_ids, subs), sorted for determinism.
            if ds.point_spectra:
                rows, cids, subs = [], [], []
                for cid in sorted(ds.point_spectra, key=lambda c: int(c)):
                    for sub in sorted(ds.point_spectra[cid], key=lambda s: int(s)):
                        rows.append(np.asarray(ds.point_spectra[cid][sub]))
                        cids.append(int(cid)); subs.append(int(sub))
                psg = root.create_group("point_spectra")
                _new_array(psg, "values", np.stack(rows) if rows else np.zeros((0, ds.n_var)))
                _new_array(psg, "cell_ids", np.asarray(cids, dtype="int64"))
                _new_array(psg, "subs", np.asarray(subs, dtype="int64"))

            if ds.gate_group:
                # Categorical encoding (the AnnData obs pattern): int codes + a small categories list in
                # attrs, NOT a fixed-length unicode ARRAY — zarr v3 has no stable spec for the latter
                # (UnstableSpecificationWarning; may be unreadable by other zarr libs). Compact + portable.
                gg = root.create_group("gate_group")
                keys = sorted(ds.gate_group, key=lambda c: int(c))
                cats = sorted({str(ds.gate_group[c]) for c in keys})
                code = {c: i for i, c in enumerate(cats)}
                _new_array(gg, "cell_ids", np.asarray([int(c) for c in keys], dtype="int64"))
                _new_array(gg, "codes", np.asarray([code[str(ds.gate_group[c])] for c in keys], dtype="int64"))
                gg.attrs["categories"] = cats
        finally:
            store.close()


def read_dataset_zarr(path):
    """Inverse of :func:`write_dataset_zarr` -> a RamanDataset. Bit-lossless for arrays."""
    import zarr
    from zarr.storage import ZipStore
    from raman.session import raman_dataset as _rd

    store = ZipStore(str(path), mode="r")
    try:
        root = zarr.open_group(store=store, mode="r")
        attrs = dict(root.attrs)

        def _get(name):
            try:
                return root[name][...]
            except KeyError:
                return None

        kw = dict(
            X=_get("X"), wn=_get("wn"),
            ids=_get("obs/ids"), xs=_get("obs/xs"), ys=_get("obs/ys"), area=_get("obs/area"),
            area_label=attrs.get("area_label", "Cell Area"),
            built_from=(attrs.get("built_from") if attrs.get("has_built_from") else None),
        )

        # round_id: decode the categorical codes + categories back to the object string column.
        round_id = None
        _rid_codes = _get("obs/round_id_codes")
        if _rid_codes is not None:
            _rcats = list(attrs.get("round_id_categories", []))
            round_id = np.array([str(_rcats[int(c)]) for c in _rid_codes], dtype=object)

        fl, fl_cid = {}, {}
        for name in attrs.get("fl_names", []):
            v = _get(f"fl/{name}")
            if v is not None:
                fl[name] = v
        fl_cid = {k: int(v) for k, v in (attrs.get("fl_cid") or {}).items()}

        point_spectra = None
        ps_vals = _get("point_spectra/values")
        if ps_vals is not None:
            cids = _get("point_spectra/cell_ids")
            subs = _get("point_spectra/subs")
            point_spectra = {}
            for i in range(ps_vals.shape[0]):
                point_spectra.setdefault(int(cids[i]), {})[int(subs[i])] = ps_vals[i]

        gate_group = None
        gg_ids = _get("gate_group/cell_ids")
        if gg_ids is not None:
            codes = _get("gate_group/codes")
            cats = list(root["gate_group"].attrs.get("categories", []))
            gate_group = {int(gg_ids[i]): str(cats[int(codes[i])]) for i in range(len(gg_ids))}

        return _rd.RamanDataset(point_spectra=point_spectra, gate_group=gate_group,
                                fl=fl, fl_cid=fl_cid, round_id=round_id, **kw)
    finally:
        store.close()


# ---- Session raster artifacts (images + cell/nucleus label masks) -----------------------------------
# C1 (docs/ZARR_MIGRATION.md, "What the store looks like": the images/ and cells/ groups). These are the raw
# session rasters that live ALONGSIDE the analysis RamanDataset — the brightfield image, the FL image
# channels, and the integer cell / nucleus label masks (today the .npz members bf/fl + labels.npz). Standalone
# read/writer, still NOT wired into the live .zip save/load path (that wiring is C2, and is HUMAN-GATE). Kept
# lossless: dtype is preserved EXACTLY (uint8/uint16 image data, int32 masks) so a round-trip is bit-identical,
# the same contract write_dataset_zarr holds for the spectra that feed the permutation stats.

# The integer label-mask members; each is None-tolerant (absent -> omitted -> read back as None).
_MASK_KEYS = ("labels", "nucleus_mask", "nucleus_manual_mask")


def write_rasters_zarr(rasters, path) -> None:
    """Write the raw session raster artifacts to a single-file zarr zip store at `path`.

    `rasters` is a dict with any of: ``bf`` (an (H, W[, C]) image ndarray), ``fl`` (a {channel_name:
    (H, W) ndarray} map), and the integer label masks ``labels`` / ``nucleus_mask`` /
    ``nucleus_manual_mask``. Every field is optional; a None (or absent) field is omitted and reconstructed
    as None by :func:`read_rasters_zarr`. Dtype is preserved exactly (lossless), mirroring write_dataset_zarr;
    the FL channel names are carried in root.attrs["fl_names"] so the reader knows which images exist."""
    r = dict(rasters or {})
    fl = r.get("fl") or {}
    with warnings.catch_warnings():
        # benign ZipStore "Duplicate name: zarr.json" UserWarning (group + array metadata) — see above.
        warnings.simplefilter("ignore", UserWarning)
        store, root = _open_write(path)
        try:
            root.attrs["schema_version"] = SCHEMA_VERSION
            root.attrs["fl_names"] = [str(n) for n in fl.keys()]
            imgs = root.create_group("images")
            if r.get("bf") is not None:
                _new_array(imgs, "bf", np.asarray(r["bf"]))
            if fl:
                flg = imgs.create_group("fl")
                for name, v in fl.items():
                    if v is not None:
                        _new_array(flg, str(name), np.asarray(v))
            cells = root.create_group("cells")
            for key in _MASK_KEYS:
                v = r.get(key)
                if v is not None:
                    _new_array(cells, key, np.asarray(v))
        finally:
            store.close()


def read_rasters_zarr(path):
    """Inverse of :func:`write_rasters_zarr`. Returns a dict with keys ``bf`` (ndarray|None), ``fl``
    ({name: ndarray}, empty if none), and each of ``labels`` / ``nucleus_mask`` / ``nucleus_manual_mask``
    (ndarray|None). Bit-lossless for every array (dtype + values preserved)."""
    import zarr
    from zarr.storage import ZipStore

    store = ZipStore(str(path), mode="r")
    try:
        root = zarr.open_group(store=store, mode="r")
        attrs = dict(root.attrs)

        def _get(name):
            try:
                return root[name][...]
            except KeyError:
                return None

        fl = {}
        for name in attrs.get("fl_names", []):
            v = _get(f"images/fl/{name}")
            if v is not None:
                fl[name] = v

        out = {"bf": _get("images/bf"), "fl": fl}
        for key in _MASK_KEYS:
            out[key] = _get(f"cells/{key}")
        return out
    finally:
        store.close()


# ---- Session config blobs (small JSON state) --------------------------------------------------------
# C1 (docs/ZARR_MIGRATION.md, the `config/` group). The small JSON-serializable session state that the .zip
# manifest carries today: the FL gate config, the gating polygons, the blank bookkeeping, the display/scale-bar
# settings, the per-cell nucleus status map, and the stitch descriptor. These are exactly the PERSISTED _state
# slices already routed + given JSON-friendly to_dict shapes in Track A (sets->sorted lists, int-keyed dicts->
# str-keyed) — so they round-trip through zarr's JSON attrs losslessly. Stored as attrs on a `config/` group,
# one attr per blob. Standalone — NOT wired to the live save/load path (that is C2, 🔒).

# The config blobs the migration doc lists under config/ (for reference/tests; write is key-agnostic).
_CONFIG_KEYS = ("fl_gates", "region_polys", "include_polys", "blank_px", "blank_ids", "blank_seq",
                "layer_display", "nucleus_cell_status", "scale_bar", "stitch")


def write_config_zarr(config, path) -> None:
    """Write the small session config blobs to a single-file zarr zip store at `path`, one JSON attr per
    blob on a `config/` group. `config` is a dict of JSON-serializable values (the Track-A slice to_dict
    outputs); None-valued (or absent) blobs are simply omitted and reconstructed as absent by
    :func:`read_config_zarr`. Values are stored via zarr's JSON attrs, so the contract is JSON equivalence
    (tuples become lists, dict keys become strings) — which is already the to_dict canonical shape."""
    c = dict(config or {})
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)   # benign ZipStore "Duplicate name: zarr.json"
        store, root = _open_write(path)
        try:
            root.attrs["schema_version"] = SCHEMA_VERSION
            cfg = root.create_group("config")
            for k, v in c.items():
                if v is not None:
                    cfg.attrs[str(k)] = v
        finally:
            store.close()


def read_config_zarr(path):
    """Inverse of :func:`write_config_zarr` -> the config dict (only the blobs that were present), each value
    JSON-round-tripped. The `config/` group holds ONLY config attrs, so this returns all of them."""
    import zarr
    from zarr.storage import ZipStore

    store = ZipStore(str(path), mode="r")
    try:
        root = zarr.open_group(store=store, mode="r")
        return dict(root["config"].attrs)
    finally:
        store.close()
