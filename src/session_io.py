"""session_io.py — the Qt-free produce/decode halves of a session save/load (roadmap E6).

`write_session_zip(data)` assembles the artifact list and writes the session `.zip` via
`session_incremental` (unchanged big artifacts copied forward, already-compressed binaries STORED, atomic
verified replace). `read_session(path)` decodes a bundle back into the dict the app applies. Both are
Qt-free and safe on a worker thread (no Qt, no _log) — lifted verbatim from `TargetingWindow` so they
have a testable home and a session round-trip can be pinned. The four decode helpers `read_session` needs
(BF/FL array readers, the exclusions-log path, the Results embedding-cache path) are injected, since they
close over app config in the builder.
"""
from __future__ import annotations

import numpy as _np

# The session-bundle schema this app writes and knows how to read. `read_session` records the loaded
# bundle's version and flags a FORWARD-incompatible load (a session written by a newer app) so the caller
# can warn instead of silently mis-decoding. Older versions are read best-effort (all sub-datasets are
# already optional + guarded); a real migration chain would branch here on version once the layout
# changes.
_KNOWN_SCHEMA_VERSION = 3


def write_session_zip(data):
    """Heavy, Qt-free half of a session save. Assembles the artifact list and
    writes the zip via session_incremental: unchanged big artifacts are
    copied forward from the prior zip (skipping re-serialization), big
    already-compressed binaries are STORED (no wasteful re-DEFLATE), and the
    .tmp is verified before the atomic replace so a bad save can never
    overwrite the previous session. Safe on a worker thread (no Qt, no _log)."""
    import json as _json, os as _os, io as _io, hashlib as _hashlib
    import session_incremental as _si
    manifest = data["manifest"]
    with open(data["bf_path"], "rb") as _f:
        bf_bytes = _f.read()
    _bf_h = _hashlib.sha256(bf_bytes).hexdigest()
    manifest["bright_field"]["sha256"] = _bf_h
    fl_bytes = None; _fl_h = None
    if data.get("fl_path"):
        with open(data["fl_path"], "rb") as _ff:
            fl_bytes = _ff.read()
        _fl_h = _hashlib.sha256(fl_bytes).hexdigest()
        if manifest.get("fluorescence"):
            manifest["fluorescence"]["sha256"] = _fl_h

    entries = []

    def _add(name, produce, source_hash="", stored=False, copyforward=False):
        entries.append({"name": name, "produce": produce,
                        "source_hash": source_hash, "stored": stored,
                        "copyforward": copyforward})

    def _file_bytes(path):
        with open(path, "rb") as _f2:
            return _f2.read()

    # Big already-compressed binaries → STORED (skip wasteful re-DEFLATE).
    _add(data["bf_stored"], (lambda _b=bf_bytes: _b), _bf_h, stored=True)
    if fl_bytes is not None and data.get("fl_stored"):
        _add(data["fl_stored"], (lambda _b=fl_bytes: _b), _fl_h, stored=True)
    # labels: the big copy-forward win — hash the array cheaply, run the
    # expensive np.savez_compressed only when the labels actually changed.
    if data.get("labels") is not None:
        _lab = _np.ascontiguousarray(data["labels"])
        _lab_h = _hashlib.sha256(
            _lab.tobytes() + repr(_lab.shape).encode()
            + repr(_lab.dtype).encode()).hexdigest()

        def _produce_labels(_l=_lab):
            _lb = _io.BytesIO(); _np.savez_compressed(_lb, labels=_l)
            return _lb.getvalue()
        _add("labels.npz", _produce_labels, _lab_h, stored=True,
             copyforward=True)
    # nucleus mask (bool): same copy-forward win as labels — hash cheap,
    # savez_compressed only when it actually changed.
    if data.get("nucleus_mask") is not None:
        _nm = _np.ascontiguousarray(data["nucleus_mask"])
        _nm_h = _hashlib.sha256(
            _nm.tobytes() + repr(_nm.shape).encode()
            + repr(_nm.dtype).encode()).hexdigest()

        def _produce_nucleus(_m=_nm):
            _mb = _io.BytesIO()
            _np.savez_compressed(_mb, nucleus_mask=_m)
            return _mb.getvalue()
        _add("nucleus_mask.npz", _produce_nucleus, _nm_h, stored=True,
             copyforward=True)
    # Hand-drawn nucleus mask (bool, sub-project C part 2): same scheme.
    if data.get("nucleus_manual_mask") is not None:
        _mm = _np.ascontiguousarray(data["nucleus_manual_mask"])
        _mm_h = _hashlib.sha256(
            _mm.tobytes() + repr(_mm.shape).encode()
            + repr(_mm.dtype).encode()).hexdigest()

        def _produce_nuc_manual(_m=_mm):
            _mb = _io.BytesIO()
            _np.savez_compressed(_mb, nucleus_manual_mask=_m)
            return _mb.getvalue()
        _add("nucleus_manual_mask.npz", _produce_nuc_manual, _mm_h,
             stored=True, copyforward=True)
    # Text/CSV → always fresh (cheap; DEFLATE compresses text well).
    if data.get("point_list_path"):
        _add("point_list.csv",
             (lambda _p=data["point_list_path"]: _file_bytes(_p)))
    if data.get("scan_path"):
        _add("scan.csv", (lambda _p=data["scan_path"]: _file_bytes(_p)))
    if data.get("exclusions_log_path"):
        _add("exclusions_log.csv",
             (lambda _p=data["exclusions_log_path"]: _file_bytes(_p)))
    # Stitched-montage provenance (legacy tile path): raw tiles + manifest.
    st = data.get("stitch_plan")
    if st and st.get("plan"):
        _plan = st["plan"]; _tile_manifest = []; _seen = set()
        for _ch, _d in _plan["tiles"].items():
            for _idx, _tp in _d.items():
                _nm = _os.path.basename(_tp)
                if _nm in _seen or not _os.path.exists(_tp):
                    continue
                _seen.add(_nm)
                with open(_tp, "rb") as _tf2:
                    _tb = _tf2.read()
                _th = _hashlib.sha256(_tb).hexdigest()
                _add("tiles/" + _nm, (lambda _b=_tb: _b), _th,
                     stored=True, copyforward=True)
                _tile_manifest.append({
                    "name": _nm, "channel": _ch, "idx": int(_idx),
                    "sha256": _th, "bytes": len(_tb)})
        _stitch_bytes = _json.dumps({
            "source_folder": st.get("out_dir"),
            "channels": _plan["channels"], "um_per_px": _plan["um_per_px"],
            "overview_factor": st.get("overview_factor"),
            "bf_channel": st.get("bf_channel"),
            "tw": _plan["tw"], "th": _plan["th"],
            "W": _plan["W"], "H": _plan["H"],
            "positions": {str(_i): [int(_p[0]), int(_p[1])]
                          for _i, _p in _plan["pos"].items()},
            "n_tiles": len(_tile_manifest), "tiles": _tile_manifest,
        }, indent=2).encode("utf-8")
        _add("stitch.json", (lambda _b=_stitch_bytes: _b))
    if data.get("mosaic_cells_csv"):
        _mcb = data["mosaic_cells_csv"]
        if isinstance(_mcb, str):
            _mcb = _mcb.encode("utf-8")
        _add("mosaic_cells.csv", (lambda _b=_mcb: _b))
    for _jname, _jkey in (("fl_gates.json", "gates"),
                          ("region_polys.json", "region_polys"),
                          ("include_polys.json", "include_polys"),
                          ("blank_px.json", "blank_px"),
                          ("blank_ids.json", "blank_ids"),
                          ("blank_seq.json", "blank_seq"),
                          ("layer_display.json", "layer_display"),
                          ("nucleus_cell_status.json", "nucleus_cell_status"),
                          ("scale_bar.json", "scale_bar")):
        if data.get(_jkey):
            _jb = _json.dumps(data[_jkey], indent=2).encode("utf-8")
            _add(_jname, (lambda _b=_jb: _b))
    # Results caches are best-effort (recomputable): pre-read here so a glitch
    # SKIPS them rather than failing the whole session save.
    if data.get("results_emb_path"):
        try:
            _reb = _file_bytes(data["results_emb_path"])
            _add("results_embeddings.npz", (lambda _b=_reb: _b),
                 _hashlib.sha256(_reb).hexdigest(), stored=True)
        except Exception as _re:
            print(f"[session] results embedding cache skipped: {_re}",
                  flush=True)
    if data.get("results_snapshot"):
        try:
            _snap = data["results_snapshot"]
            _num = {k: _np.asarray(v) for k, v in _snap.items()
                    if k in ("ids", "band_a", "band_b", "area",
                             "pca", "pca_var", "cluster_kmeans3")}
            _rbuf = _io.BytesIO(); _np.savez_compressed(_rbuf, **_num)
            _rbytes = _rbuf.getvalue()
            _add("results.npz", (lambda _b=_rbytes: _b), stored=True)
            if data.get("results_csv"):
                _rc = data["results_csv"]
                if isinstance(_rc, str):
                    _rc = _rc.encode("utf-8")
                _add("results.csv", (lambda _b=_rc: _b))
        except Exception as _re:
            print(f"[session] results snapshot skipped: {_re}", flush=True)

    # Banded Raman analysis source: bundle the merged per-cell + per-point
    # npz INTO the session so it is SELF-CONTAINED (this is the acquired
    # data, not a recomputable cache — it must live in the bundle). Hash the
    # arrays cheaply and serialize only in produce() so an unchanged result
    # copies forward from the prior zip instead of re-serializing. Mirrors
    # labels.npz. The external band_results_npz path stays in the manifest
    # as a secondary fallback for old sessions.
    _br = data.get("band_results")
    if _br is not None:
        try:
            # COMPLETE content hash: cover every array write_merged_npz
            # serializes — the per-cell means, axis, ids, AND the gate-group
            # labels + per-point sub-spectra. Omitting groups/point_spectra
            # would let a re-merge that changed only those (same per-cell mean)
            # copy the STALE bundle forward. Mirrors labels.npz hashing its
            # full array bytes.
            _brhash = _hashlib.sha256()
            for _a in (_br.spectra, _br.wavenumbers, _br.cell_ids):
                _brhash.update(_np.ascontiguousarray(_a).tobytes())
            _brhash.update(repr(sorted(
                (int(_k), str(_v))
                for _k, _v in (_br.groups or {}).items())).encode())
            for (_knd, _cid), _subs in sorted(
                    (_br.point_spectra or {}).items()):
                for _s in sorted(_subs):
                    _brhash.update(f"{_knd}:{_cid}:{_s}:".encode())
                    _brhash.update(
                        _np.ascontiguousarray(_subs[_s]).tobytes())
            _br_h = _brhash.hexdigest()

            def _produce_band_results(_r=_br):
                import pointlist_results as _plr_w
                _bb = _io.BytesIO(); _plr_w.write_merged_npz(_r, _bb)
                return _bb.getvalue()
            _add("band_results.npz", _produce_band_results, _br_h,
                 stored=True, copyforward=True)
        except Exception as _bre:
            print(f"[session] band-results bundle skipped: {_bre}", flush=True)

    _si.write_zip_incremental(data["zip_path"], manifest, entries,
                              prior_path=data["zip_path"])


def read_session(path, *, read_bf_arrays, read_fl_arrays, exclusions_log_path, results_embcache_path):
    # Injected builder helpers (were closures over the app config in TargetingWindow); rebind to the
    # names the verbatim body below uses.
    _read_bf_arrays = read_bf_arrays
    _read_fl_arrays = read_fl_arrays
    _exclusions_log_path = exclusions_log_path
    _results_embcache_path = results_embcache_path
    """Qt-free half of a session open: read the zip, DECODE the BF/FL
    images (via the same _read_*_arrays used by interactive loads), and
    parse every sub-dataset into a plain bundle. Heavy I/O + decode;
    safe on a worker thread (no Qt, no _state mutation)."""
    import json as _json, os as _os, io as _io
    import zipfile as _zip, tempfile as _tf
    bundle = {"path": path, "warnings": [], "skipped": []}
    with _zip.ZipFile(path, "r") as z:
        names = set(z.namelist())
        bundle["names"] = names
        manifest = _json.loads(z.read("manifest.json"))
        bundle["manifest"] = manifest

        # Schema version: record it, and flag a FORWARD-incompatible load (session written by a newer
        # app) so the caller can warn. Older / missing versions are read best-effort below.
        _sv = manifest.get("schema_version")
        bundle["schema_version"] = _sv
        if isinstance(_sv, int) and _sv > _KNOWN_SCHEMA_VERSION:
            _w = (f"session schema v{_sv} is newer than this app (v{_KNOWN_SCHEMA_VERSION}); "
                  "some data may not load — update the app to read it fully")
            bundle["warnings"].append(_w)
            print(f"[session] WARNING: {_w}", flush=True)

        # BF (required) + FL (optional): extract both from the zip, then
        # DECODE them in PARALLEL on worker threads. numpy/tifffile release
        # the GIL during decode, so the two overlap; the small sub-datasets
        # below also parse while the decodes run. bf_hw is taken from the
        # manifest so the FL decode needn't wait on the BF decode.
        import threading as _threading
        bf_stored = manifest["bright_field"]["stored_as"]
        _suffix = _os.path.splitext(bf_stored)[1] or ".png"
        _tmp = _tf.NamedTemporaryFile(delete=False, suffix=_suffix)
        _tmp.write(z.read(bf_stored)); _tmp.close()

        _flm = manifest.get("fluorescence")
        _fl_tmp = None; _fl_rot = 0
        if _flm and _flm.get("stored_as") in names:
            _fls = _flm["stored_as"]
            _sfx = _os.path.splitext(_fls)[1] or ".tif"
            _tmpf = _tf.NamedTemporaryFile(delete=False, suffix=_sfx)
            _tmpf.write(z.read(_fls)); _tmpf.close()
            _fl_tmp = _tmpf.name
            _fl_rot = int(_flm.get("rot", 0))

        _bf_shape = manifest["bright_field"].get("shape")
        _bf_hw_hint = ((int(_bf_shape[0]), int(_bf_shape[1]))
                       if _bf_shape and len(_bf_shape) >= 2 else None)

        _dec = {}
        def _decode_bf():
            try:
                _dec["bf"] = _read_bf_arrays(_tmp.name)
            except Exception as _e:
                _dec["bf_err"] = _e
        _t_bf = _threading.Thread(target=_decode_bf, name="sess-bf-decode")
        _t_bf.start()

        _t_fl = None
        if _fl_tmp is not None and _bf_hw_hint is not None:
            def _decode_fl():
                try:
                    _dec["fl"] = _read_fl_arrays(_fl_tmp, _bf_hw_hint, _fl_rot)
                except Exception as _e:
                    _dec["fl_err"] = _e
            _t_fl = _threading.Thread(target=_decode_fl, name="sess-fl-decode")
            _t_fl.start()

        # Labels (optional).
        bundle["labels"] = None
        if "labels.npz" in names:
            try:
                with _io.BytesIO(z.read("labels.npz")) as _buf:
                    bundle["labels"] = _np.load(_buf)["labels"]
            except Exception as _e:
                bundle["skipped"].append("labels (segmentation)")
                print(f"[session] labels read skipped: {_e}", flush=True)

        # Nucleus mask (optional).
        bundle["nucleus_mask"] = None
        if "nucleus_mask.npz" in names:
            try:
                with _io.BytesIO(z.read("nucleus_mask.npz")) as _nbuf:
                    bundle["nucleus_mask"] = _np.load(_nbuf)["nucleus_mask"]
            except Exception as _ne:
                bundle["skipped"].append("nucleus mask")
                print(f"[session] nucleus_mask read skipped: {_ne}",
                      flush=True)
        bundle["nucleus_manual_mask"] = None
        if "nucleus_manual_mask.npz" in names:
            try:
                with _io.BytesIO(z.read("nucleus_manual_mask.npz")) as _mbuf:
                    bundle["nucleus_manual_mask"] = _np.load(
                        _mbuf)["nucleus_manual_mask"]
            except Exception as _me:
                bundle["skipped"].append("hand-drawn nucleus mask")
                print(f"[session] nucleus_manual_mask read skipped: {_me}",
                      flush=True)

        # Point list + scan: extract to temp files (read on disk later).
        bundle["point_list_path"] = None
        if "point_list.csv" in names:
            _tmpc = _tf.NamedTemporaryFile(delete=False, suffix=".csv")
            _tmpc.write(z.read("point_list.csv")); _tmpc.close()
            bundle["point_list_path"] = _tmpc.name
        bundle["scan_path"] = None
        if "scan.csv" in names:
            _tmps = _tf.NamedTemporaryFile(delete=False, suffix=".csv")
            _tmps.write(z.read("scan.csv")); _tmps.close()
            bundle["scan_path"] = _tmps.name
        # Exclusions audit trail → restore to the working path so it
        # continues (and stays complete) for this session.
        if "exclusions_log.csv" in names:
            try:
                with open(_exclusions_log_path(), "wb") as _elf:
                    _elf.write(z.read("exclusions_log.csv"))
            except Exception:
                pass

        # Results embedding cache → write straight to disk (no apply).
        if "results_embeddings.npz" in names:
            try:
                _rcp = _results_embcache_path()
                _rcp.parent.mkdir(parents=True, exist_ok=True)
                with open(_rcp, "wb") as _rf:
                    _rf.write(z.read("results_embeddings.npz"))
            except Exception as _re:
                bundle["skipped"].append("results embedding cache")
                print(f"[session] results cache restore skipped: {_re}",
                      flush=True)

        # Banded Raman data → extract the BUNDLED npz to a temp file so the
        # apply half rehydrates from it (self-contained), regardless of
        # whether the original external npz still exists on disk.
        bundle["band_results_npz_path"] = None
        if "band_results.npz" in names:
            try:
                _tmpbr = _tf.NamedTemporaryFile(delete=False, suffix=".npz")
                _tmpbr.write(z.read("band_results.npz")); _tmpbr.close()
                bundle["band_results_npz_path"] = _tmpbr.name
            except Exception as _bre:
                bundle["skipped"].append("band results (Raman spectra)")
                print(f"[session] band-results extract skipped: {_bre}",
                      flush=True)

        # Stitched montage (legacy/optional): extract tiles + build plan.
        bundle["stitch"] = None; bundle["stitch_ntiles"] = 0
        if "stitch.json" in names:
            try:
                import stitch_montage as _sm2
                _sj = _json.loads(z.read("stitch.json"))
                _tdir = _os.path.join(
                    _os.path.dirname(path),
                    _os.path.splitext(_os.path.basename(path))[0] + "_tiles")
                _os.makedirs(_tdir, exist_ok=True)
                _tnames = [n for n in names if n.startswith("tiles/")]
                for _n in _tnames:
                    _dst = _os.path.join(_tdir, _os.path.basename(_n))
                    if not _os.path.exists(_dst):
                        with open(_dst, "wb") as _of:
                            _of.write(z.read(_n))
                _plan2 = _sm2.build_plan(_tdir)
                if _sj.get("positions"):
                    try:
                        _sm2.apply_positions(_plan2, {
                            int(_k): tuple(_v)
                            for _k, _v in _sj["positions"].items()})
                    except Exception as _pe:
                        bundle["skipped"].append("refined positions")
                        print(f"[session] refined positions skip: {_pe}",
                              flush=True)
                bundle["stitch"] = {
                    "out_dir": _tdir,
                    "overview_factor": (_sj.get("overview_factor")
                                        or _sm2.overview_factor(_plan2)),
                    "um_per_px_full": _sj.get("um_per_px"),
                    "bf_fullres": None, "dapi_fullres": None,
                    "channels": _plan2["channels"],
                    "plan": _plan2,
                    "bf_channel": _sj.get("bf_channel") or _plan2["ref"],
                }
                bundle["stitch_ntiles"] = len(_tnames)
            except Exception as _se:
                bundle["skipped"].append("stitch")
                print(f"[session] stitch restore skipped: {_se}", flush=True)

        # Full-mosaic segmentation cells (optional).
        bundle["cells"] = None
        if "mosaic_cells.csv" in names:
            try:
                import csv as _csv_mc2
                import json as _json_mc2
                _rows = list(_csv_mc2.DictReader(
                    _io.StringIO(z.read("mosaic_cells.csv").decode())))

                def _row_to_cell(i, r):
                    cell = {
                        "id": int(r["id"]) if r.get("id") else i + 1,
                        "x": float(r["x_px"]), "y": float(r["y_px"]),
                        "area_px": int(float(r["area_px"]))
                        if r.get("area_px") else 0,
                    }
                    _ostr = r.get("outline")
                    if _ostr:
                        try:
                            cell["outline"] = _json_mc2.loads(_ostr)
                        except Exception:
                            pass
                    if str(r.get("excluded", "")).strip().lower() in (
                            "true", "1", "yes"):
                        cell["excluded"] = True
                    _rr = (r.get("excl_reason") or "").strip()
                    if _rr:
                        cell["excl_reason"] = _rr
                    _flstr = r.get("fl")
                    if _flstr:
                        try:
                            cell["fl"] = _json_mc2.loads(_flstr)
                        except Exception:
                            pass
                    _prov = (r.get("provenance") or "").strip().lower()
                    cell["provenance"] = (_prov if _prov in
                                          ("auto", "manual") else "auto")
                    return cell
                bundle["cells"] = [_row_to_cell(i, r)
                                   for i, r in enumerate(_rows)]
            except Exception as _ce:
                bundle["skipped"].append("cells")
                print(f"[session] cells parse skipped: {_ce}", flush=True)

        # Gates / region polys / blank spots (small JSON).
        bundle["gates"] = None
        if "fl_gates.json" in names:
            try:
                bundle["gates"] = _json.loads(z.read("fl_gates.json").decode())
            except Exception as _ge:
                bundle["skipped"].append("fl gates")
                print(f"[session] fl gates parse skipped: {_ge}", flush=True)
        bundle["region_polys"] = None
        if "region_polys.json" in names:
            try:
                bundle["region_polys"] = _json.loads(
                    z.read("region_polys.json").decode())
            except Exception as _rpe:
                bundle["skipped"].append("region polys")
                print(f"[session] region polys parse skipped: {_rpe}",
                      flush=True)
        bundle["include_polys"] = None
        if "include_polys.json" in names:
            try:
                bundle["include_polys"] = _json.loads(
                    z.read("include_polys.json").decode())
            except Exception as _ipe:
                bundle["skipped"].append("include polys")
                print(f"[session] include polys parse skipped: {_ipe}",
                      flush=True)
        bundle["blank_px"] = None
        if "blank_px.json" in names:
            try:
                bundle["blank_px"] = [
                    (float(p[0]), float(p[1])) for p in
                    _json.loads(z.read("blank_px.json").decode())]
            except Exception as _bpe:
                bundle["skipped"].append("blank px")
                print(f"[session] blank_px parse skipped: {_bpe}", flush=True)
        bundle["blank_ids"] = None; bundle["blank_seq"] = None
        if "blank_ids.json" in names:
            try:
                bundle["blank_ids"] = [int(v) for v in
                                       _json.loads(z.read("blank_ids.json").decode())]
            except Exception as _bie:
                bundle["skipped"].append("blank ids")
                print(f"[session] blank_ids parse skipped: {_bie}", flush=True)
        if "blank_seq.json" in names:
            try:
                bundle["blank_seq"] = int(_json.loads(z.read("blank_seq.json").decode()))
            except Exception as _bse:
                bundle["skipped"].append("blank seq")
                print(f"[session] blank_seq parse skipped: {_bse}", flush=True)
        bundle["layer_display"] = None
        if "layer_display.json" in names:
            try:
                import layer_display as _lds_r
                bundle["layer_display"] = _lds_r.from_json(
                    z.read("layer_display.json").decode())
            except Exception as _lde:
                bundle["skipped"].append("layer display")
                print(f"[session] layer_display parse skipped: {_lde}",
                      flush=True)
        bundle["nucleus_cell_status"] = None
        if "nucleus_cell_status.json" in names:
            try:
                _ncs = _json.loads(
                    z.read("nucleus_cell_status.json").decode())
                bundle["nucleus_cell_status"] = {int(k): str(v)
                                                 for k, v in _ncs.items()}
            except Exception as _ncse:
                bundle["skipped"].append("nucleus cell status")
                print(f"[session] nucleus_cell_status parse skipped: "
                      f"{_ncse}", flush=True)
        bundle["scale_bar"] = None
        if "scale_bar.json" in names:
            try:
                import scale_bar as _sb_r
                bundle["scale_bar"] = _sb_r.from_json(
                    z.read("scale_bar.json").decode())
            except Exception as _sbe:
                bundle["skipped"].append("scale bar")
                print(f"[session] scale_bar parse skipped: {_sbe}",
                      flush=True)

        # ---- Join the parallel image decodes + finalize the bundle ----
        _t_bf.join()
        if "bf_err" in _dec:
            raise _dec["bf_err"]          # BF is required → propagate
        bundle["bf"] = _dec["bf"]

        bundle["fl"] = None
        if _t_fl is not None:
            _t_fl.join()
            if "fl" in _dec:
                bundle["fl"] = _dec["fl"]
        elif _fl_tmp is not None:
            # No manifest shape to seed bf_hw → decode FL now that BF is done.
            try:
                _hw = (int(bundle["bf"]["img"].shape[0]),
                       int(bundle["bf"]["img"].shape[1]))
                _dec["fl"] = _read_fl_arrays(_fl_tmp, _hw, _fl_rot)
                bundle["fl"] = _dec["fl"]
            except Exception as _e:
                _dec["fl_err"] = _e
        if bundle["fl"] is not None:
            bundle["fl_rot"] = _fl_rot
            bundle["fl_channel_names"] = _flm.get("channel_names") or []
            bundle["fl_orig_name"] = _flm.get("filename")
        elif _fl_tmp is not None and "fl_err" in _dec:
            bundle["skipped"].append("FL image")
            print(f"[session] FL image read skipped: {_dec['fl_err']}",
                  flush=True)
    return bundle
