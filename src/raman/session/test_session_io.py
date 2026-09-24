"""Tests for session_io — the extracted Qt-free session produce/decode (roadmap E6).

Covers the module contract + a real read of a minimal session zip (manifest + labels), exercising the
zip parsing, the injected BF-decode helper, and the bundle assembly. The FULL write→read round-trip over
a real bright-field bundle is roadmap P0 (needs an image fixture + session_incremental).
"""
import io
import json
import zipfile
import inspect

import numpy as np
import pytest

from raman.session import session_io


def test_module_exposes_the_two_io_functions():
    assert callable(session_io.write_session_zip)
    assert callable(session_io.read_session)


def test_read_session_injects_the_four_helpers_as_kwonly():
    params = inspect.signature(session_io.read_session).parameters
    assert set(params) == {"path", "read_bf_arrays", "read_fl_arrays", "read_fl_channel",
                           "exclusions_log_path", "results_embcache_path", "progress_cb"}
    for k in ("read_bf_arrays", "read_fl_arrays", "exclusions_log_path", "results_embcache_path"):
        assert params[k].kind == inspect.Parameter.KEYWORD_ONLY
        assert params[k].default is inspect.Parameter.empty          # the four stay REQUIRED
    # read_fl_channel (session schema v4, 2026-09-14) is the per-color reader for a color whose file
    # became one plane by taking that color's own RGB plane (collapse "plane"); read_fl_arrays keeps
    # its role as the per-file max-merge reader, now called once per "max" color (a v3 session's
    # image). It is OPTIONAL so the helper stubs of sessions without fluorescence keep working — and
    # when it is absent a "plane" color is NOT decoded (it stays metadata-only with an error) rather
    # than re-read by the max-merge, which would silently change its pixel values
    # (test_session_fl_v4.py::test_a_plane_color_is_never_decoded_by_the_max_merge_reader).
    assert params["read_fl_channel"].kind == inspect.Parameter.KEYWORD_ONLY
    assert params["read_fl_channel"].default is None
    # progress_cb is an OPTIONAL keyword-only load-progress hook (default None -> silent no-op).
    assert params["progress_cb"].kind == inspect.Parameter.KEYWORD_ONLY
    assert params["progress_cb"].default is None


def _minimal_session_zip(path, labels=None, schema_version=3):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": schema_version,
            "bright_field": {"stored_as": "bf.png", "shape": [2, 3]},
        }))
        z.writestr("bf.png", b"FAKE-BF-BYTES")          # decoded by the injected stub reader
        if labels is not None:
            buf = io.BytesIO()
            np.savez_compressed(buf, labels=labels)
            z.writestr("labels.npz", buf.getvalue())


def _zip_with_mosaic_cells(path, header, row):
    import csv as _csv
    buf = io.StringIO(); _w = _csv.writer(buf); _w.writerow(header); _w.writerow(row)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}}))
        z.writestr("bf.png", b"FAKE-BF-BYTES")
        z.writestr("mosaic_cells.csv", buf.getvalue())


def test_read_session_parses_fl_raw_column(tmp_path):
    # A new session stores BOTH the corrected `fl` and the preserved raw `fl_raw`.
    zp = tmp_path / "s.zip"
    _zip_with_mosaic_cells(
        zp,
        ["id", "x_px", "y_px", "area_px", "outline", "excluded", "excl_reason",
         "fl", "fl_raw", "provenance"],
        [1, "10.0", "20.0", 50, json.dumps([[0, 0], [4, 0], [4, 4], [0, 4]]),
         "false", "", json.dumps({"0": 5.0}), json.dumps({"0": 8.0}), "auto"])
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    c = bundle["cells"][0]
    assert c["fl"] == {"0": 5.0}
    assert c["fl_raw"] == {"0": 8.0}          # the always-preserved raw round-trips


def test_read_session_reports_progress_when_a_callback_is_given(tmp_path):
    # The load-progress dialog is driven by fractional milestones the read emits. Confirm the callback
    # is invoked with non-decreasing fractions in [0,1] ending at 1.0, and that omitting it is a no-op.
    zp = tmp_path / "s.zip"
    _minimal_session_zip(zp, labels=np.array([[0, 1], [1, 0]], dtype=np.int32))
    seen = []
    session_io.read_session(str(zp), progress_cb=seen.append, **_read_helpers(tmp_path))
    assert seen, "progress_cb must be called at read milestones"
    assert all(0.0 <= f <= 1.0 for f in seen)
    assert seen == sorted(seen), "fractions are non-decreasing"
    assert seen[-1] == 1.0, "the read ends at 100%"
    # A callback that raises must NOT break the load (side-effect only).
    def _boom(_f):
        raise RuntimeError("progress sink exploded")
    b = session_io.read_session(str(zp), progress_cb=_boom, **_read_helpers(tmp_path))
    assert b["bf"] is not None, "a throwing progress callback cannot corrupt the decoded bundle"


def test_read_session_old_cells_without_fl_raw_still_load(tmp_path):
    # Backward compat: a pre-fl_raw session (no fl_raw column) loads with fl_raw simply absent.
    zp = tmp_path / "s.zip"
    _zip_with_mosaic_cells(
        zp,
        ["id", "x_px", "y_px", "area_px", "outline", "excluded", "excl_reason",
         "fl", "provenance"],
        [1, "10.0", "20.0", 50, json.dumps([[0, 0], [4, 0], [4, 4], [0, 4]]),
         "false", "", json.dumps({"0": 5.0}), "auto"])
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    c = bundle["cells"][0]
    assert c["fl"] == {"0": 5.0}
    assert "fl_raw" not in c                   # absent, no crash


def test_read_session_decodes_manifest_and_labels(tmp_path):
    labels = np.array([[0, 1, 1], [2, 2, 0]], dtype=np.int32)
    zp = tmp_path / "s.zip"
    _minimal_session_zip(zp, labels=labels)
    bf_calls = []

    bundle = session_io.read_session(
        str(zp),
        read_bf_arrays=lambda p: bf_calls.append(p) or {"bf_img": np.zeros((2, 3))},
        read_fl_arrays=lambda *a, **k: None,
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz",
    )

    assert bundle["path"] == str(zp)
    assert bundle["manifest"]["schema_version"] == 3
    assert np.array_equal(bundle["labels"], labels)     # labels.npz decoded through the real path
    assert len(bf_calls) == 1                            # the injected BF decoder was invoked once
    # optional datasets absent → gracefully None, not raised
    assert bundle["nucleus_mask"] is None
    assert bundle["point_list_path"] is None
    assert bundle["band_results_npz_path"] is None


def _read_helpers(tmp_path):
    return dict(
        read_bf_arrays=lambda p: {"bf_img": np.zeros((2, 2))},
        read_fl_arrays=lambda *a, **k: None,
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz",
    )


def test_write_then_read_round_trips_bf_and_labels(tmp_path):
    """P0 session round-trip golden: write_session_zip(data) → read_session(zip) preserves the stored BF
    bytes, the labels array, and the manifest — the end-to-end save/load integrity E6 must not break."""
    bf = tmp_path / "bf.png"
    bf.write_bytes(b"FAKE-BF-IMAGE-BYTES")
    labels = np.array([[0, 1, 1], [2, 2, 0]], dtype=np.int32)
    nuc = np.array([[False, True, True], [False, False, False]])
    out = tmp_path / "session.zip"
    data = {
        "manifest": {"schema_version": 3,
                     "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}},
        "bf_path": str(bf), "bf_stored": "bf.png",
        "labels": labels, "nucleus_mask": nuc,
        "zip_path": str(out),
    }

    session_io.write_session_zip(data)
    assert out.exists()

    # the BF bytes are stored byte-exact in the zip
    with zipfile.ZipFile(out) as z:
        assert z.read("bf.png") == b"FAKE-BF-IMAGE-BYTES"

    bundle = session_io.read_session(str(out), **_read_helpers(tmp_path))
    assert np.array_equal(bundle["labels"], labels)              # labels survive save→load
    assert np.array_equal(bundle["nucleus_mask"], nuc)          # nucleus mask too
    assert bundle["manifest"]["bright_field"]["stored_as"] == "bf.png"
    assert bundle["manifest"]["bright_field"]["sha256"]        # write stamped the BF hash


def test_band_results_xy_survives_copyforward_when_only_xy_changes(tmp_path):
    """§7/H5: session_io._brhash MUST include the per-point planned XY. Save a
    band_results with point_spectra but NO xy, then re-save to the SAME zip (the
    incremental copyforward path) with the SAME point_spectra but xy now populated.
    If xy were omitted from the content hash, the hash would be unchanged, copyforward
    would reuse the stale xy-less band_results.npz, and the load-bearing Phase-2 grid
    positions would never reach disk."""
    from raman.session import pointlist_results as plr
    bf = tmp_path / "bf.png"; bf.write_bytes(b"BF")
    out = tmp_path / "session.zip"
    wn = np.array([1.0, 2.0])
    ps = {("cell", 5): {0: np.array([1.0, 1.0])}}

    def _data(br, rev):
        return {"manifest": {"schema_version": 3, "bright_field": {"stored_as": "bf.png"},
                             "revision": rev},
                "bf_path": str(bf), "bf_stored": "bf.png", "zip_path": str(out),
                "band_results": br}

    def _read_br():
        with zipfile.ZipFile(out) as z:
            return plr.read_merged_npz(io.BytesIO(z.read("band_results.npz")))

    r0 = plr.MergedResult(spectra=np.array([[1.0, 1.0]]), wavenumbers=wn,
                          cell_ids=np.array([5]), point_spectra=ps)
    session_io.write_session_zip(_data(r0, 1))
    assert _read_br().sample_points == {}                      # no xy yet

    r1 = plr.MergedResult(spectra=np.array([[1.0, 1.0]]), wavenumbers=wn,
                          cell_ids=np.array([5]), point_spectra=ps,
                          sample_points={5: {0: (12.0, 34.0)}})
    session_io.write_session_zip(_data(r1, 2))                 # same zip -> incremental copyforward
    assert _read_br().sample_points == {5: {0: (12.0, 34.0)}}  # xy reached disk (hash caught the change)


def test_band_results_round_provenance_survives_copyforward(tmp_path):
    """Regression (dual-persona review): _brhash must also fold round_id/cell_round/blank_round —
    write_merged_npz serializes them, so a round-only backfill (same spectra/point_spectra, new round
    binding) that hashes identically would copy-forward the stale, round-less npz and silently lose the
    cross-visit round assignment. Sibling of the XY-fold bug."""
    from raman.session import pointlist_results as plr
    bf = tmp_path / "bf.png"; bf.write_bytes(b"BF")
    out = tmp_path / "session.zip"
    wn = np.array([1.0, 2.0])
    ps = {("cell", 5): {0: np.array([1.0, 1.0])}}

    def _data(br, rev):
        return {"manifest": {"schema_version": 3, "bright_field": {"stored_as": "bf.png"},
                             "revision": rev},
                "bf_path": str(bf), "bf_stored": "bf.png", "zip_path": str(out),
                "band_results": br}

    def _read_br():
        with zipfile.ZipFile(out) as z:
            return plr.read_merged_npz(io.BytesIO(z.read("band_results.npz")))

    r0 = plr.MergedResult(spectra=np.array([[1.0, 1.0]]), wavenumbers=wn,
                          cell_ids=np.array([5]), point_spectra=ps)
    session_io.write_session_zip(_data(r0, 1))
    assert _read_br().cell_round == {}                         # no round yet

    r1 = r0.with_round("r1")                                    # round-only change, same spectra
    session_io.write_session_zip(_data(r1, 2))                  # same zip -> incremental copyforward
    assert _read_br().cell_round == {5: "r1"}                   # round reached disk (hash caught it)


def test_save_survives_a_point_list_path_that_was_never_written(tmp_path):
    """Regression: a focal-tiled / multi-gate export sets state['point_list_path'] to a base name it never
    writes (only per-tile / per-group files exist). The unconditional _file_bytes(open) there raised
    FileNotFoundError and aborted the whole Save. Save must now succeed and simply OMIT the missing
    point-list (it is regenerable), like the results caches."""
    bf = tmp_path / "bf.png"; bf.write_bytes(b"BF")
    out = tmp_path / "session.zip"
    data = {
        "manifest": {"schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [1, 1]}},
        "bf_path": str(bf), "bf_stored": "bf.png", "zip_path": str(out),
        "point_list_path": str(tmp_path / "never_written.csv"),      # does NOT exist
    }
    session_io.write_session_zip(data)                              # must NOT raise
    assert out.exists()
    with zipfile.ZipFile(out) as z:
        assert "point_list.csv" not in z.namelist()                # missing file omitted, not fatal

    # positive control: an EXISTING point list IS bundled byte-exact.
    pl = tmp_path / "written.csv"; pl.write_bytes(b"x_um,y_um\n1,2\n")
    data["point_list_path"] = str(pl)
    session_io.write_session_zip(data)
    with zipfile.ZipFile(out) as z:
        assert z.read("point_list.csv") == b"x_um,y_um\n1,2\n"


def test_read_session_records_current_schema_without_warning(tmp_path):
    zp = tmp_path / "s.zip"
    _minimal_session_zip(zp, schema_version=session_io._KNOWN_SCHEMA_VERSION)
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["schema_version"] == session_io._KNOWN_SCHEMA_VERSION == 5
    assert bundle["warnings"] == []
    assert bundle["fl_channels"] == [] and bundle["fl_gate_channel"] is None


def test_read_session_reads_an_older_v3_session_without_a_newer_schema_warning(tmp_path):
    zp = tmp_path / "v3.zip"
    _minimal_session_zip(zp, schema_version=3)
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["schema_version"] == 3
    assert not any("newer than this app" in w for w in bundle["warnings"])


def test_read_session_warns_on_newer_schema(tmp_path):
    zp = tmp_path / "future.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 99,
            "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}}))
        z.writestr("bf.png", b"X")
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["schema_version"] == 99
    assert any("newer than this app" in w for w in bundle["warnings"])   # forward-incompat flagged


def test_read_session_records_a_corrupt_optional_field_as_skipped(tmp_path):
    # A present-but-undecodable optional dataset must be recorded in bundle["skipped"] (surfaced to the
    # user), not silently dropped.
    zp = tmp_path / "corrupt.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}}))
        z.writestr("bf.png", b"X")
        z.writestr("labels.npz", b"NOT-A-VALID-NPZ")     # np.load will raise → skipped
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["labels"] is None
    assert any("labels" in s for s in bundle["skipped"])


def test_read_session_clean_load_skips_nothing(tmp_path):
    zp = tmp_path / "clean.zip"
    _minimal_session_zip(zp, labels=np.array([[0, 1], [1, 0]], dtype=np.int32))
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["skipped"] == []


def test_read_session_without_labels_is_fine(tmp_path):
    zp = tmp_path / "s2.zip"
    _minimal_session_zip(zp, labels=None)
    bundle = session_io.read_session(
        str(zp),
        read_bf_arrays=lambda p: {"bf_img": np.zeros((2, 3))},
        read_fl_arrays=lambda *a, **k: None,
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz",
    )
    assert bundle["labels"] is None
    assert bundle["manifest"]["bright_field"]["stored_as"] == "bf.png"


def test_read_session_merges_the_bundled_embedding_cache_instead_of_clobbering(tmp_path):
    """B4 regression: the Results embedding cache is a LIVE working file. Loading a session used to
    write the zip's copy over it byte-for-byte, so every UMAP/t-SNE computed since that session was
    last saved was silently discarded and had to be refit (5-30 s each) on the next visit.

    The load must MERGE. Distinct coordinate values per entry so a wrong binding can't hide."""
    from raman.analysis import embedding_cache as ec

    spec = np.arange(160, dtype=np.float32).reshape(40, 4)
    other = spec + 1.0
    k_live = ec.cache_key("umap", "p", other)     # computed after the last save -> only on disk
    k_bundle = ec.cache_key("tsne", "q", spec)    # only in the session zip

    cache = tmp_path / "emb.npz"
    np.savez(cache, **{k_live: np.full((40, 2), 11.0, dtype=np.float32)})

    buf = io.BytesIO()
    np.savez(buf, **{k_bundle: np.full((40, 2), 22.0, dtype=np.float32)})
    zp = tmp_path / "s.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}}))
        z.writestr("bf.png", b"FAKE-BF-BYTES")
        z.writestr("results_embeddings.npz", buf.getvalue())

    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))

    got = np.load(cache, allow_pickle=False)
    assert got[k_live][0, 0] == 11.0, "the load destroyed an embedding computed since the last save"
    assert got[k_bundle][0, 0] == 22.0, "the bundled embedding was not restored"
    assert bundle["skipped"] == []


def test_load_without_exclusions_log_clears_prior_session_carryover(tmp_path):
    """Regression: the exclusions audit log is a single PER-PROCESS working file, so
    loading session A (with exclusions) then session B (without one) must CLEAR A's
    rows from the working file — otherwise saving B bakes A's audit trail into B's zip.
    Mirrors the band_results / tsne_gif_store carryover-clears: the load path must clear
    the working log BEFORE its conditional restore."""
    import csv
    from raman.core import exclusion_log as _elog

    # One shared working path == the per-process temp file in production.
    work = tmp_path / "excl.csv"
    helpers = dict(
        read_bf_arrays=lambda p: {"bf_img": np.zeros((2, 3))},
        read_fl_arrays=lambda *a, **k: None,
        exclusions_log_path=lambda: str(work),
        results_embcache_path=lambda: tmp_path / "emb.npz",
    )

    # Session A: a zip bundling an exclusions log with a distinctive row (cell 999).
    a_buf = io.StringIO()
    csv.writer(a_buf).writerows([
        _elog.HEADER,
        ["2026-01-01T00:00:00", "999", "1.0", "2.0", "50",
         "exclude", "manual", "false", "tester"],
    ])
    zip_a = tmp_path / "A.zip"
    with zipfile.ZipFile(zip_a, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}}))
        z.writestr("bf.png", b"FAKE-BF-BYTES")
        z.writestr("exclusions_log.csv", a_buf.getvalue())

    # Session B: NO exclusions log bundled.
    zip_b = tmp_path / "B.zip"
    _minimal_session_zip(zip_b, labels=np.array([[0, 1], [1, 0]], dtype=np.int32))

    # Load A → working log holds A's rows; load B → must clear the carryover.
    session_io.read_session(str(zip_a), **helpers)
    assert "999" in work.read_text()                       # precondition: A's row is present
    session_io.read_session(str(zip_b), **helpers)

    # Root cause: loading B (no bundled log) must not leave A's rows in the working file.
    residual = work.read_text() if work.exists() else ""
    assert "999" not in residual, "prior session's exclusion rows carried over"

    # End-to-end guarantee: saving B must not bundle A's exclusion rows.
    bf = tmp_path / "bf.png"; bf.write_bytes(b"FAKE-BF-IMAGE-BYTES")
    out_b = tmp_path / "B_saved.zip"
    session_io.write_session_zip({
        "manifest": {"schema_version": 3,
                     "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}},
        "bf_path": str(bf), "bf_stored": "bf.png",
        "labels": np.array([[0, 1], [1, 0]], dtype=np.int32),
        "zip_path": str(out_b),
        "exclusions_log_path": str(work),
    })
    with zipfile.ZipFile(out_b) as z:
        bundled = (z.read("exclusions_log.csv").decode()
                   if "exclusions_log.csv" in z.namelist() else "")
    assert "999" not in bundled, "prior session's exclusion rows leaked into B's saved zip"


def test_read_session_parses_tsne_animation_block(tmp_path):
    import zipfile, json
    zp = tmp_path / "s.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}}))
        z.writestr("bf.png", b"FAKE-BF-BYTES")
        z.writestr("tsne_animation.json", json.dumps({"perp_stop": 40, "coloring_mode": "band"}))
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["tsne_animation"]["perp_stop"] == 40
    assert bundle["tsne_animation"]["coloring_mode"] == "band"


def test_read_session_without_tsne_animation_is_none(tmp_path):
    zp = tmp_path / "s.zip"
    _zip_with_mosaic_cells(zp, ["id", "x_px", "y_px", "area_px", "outline",
                                "excluded", "excl_reason", "fl", "provenance"],
                           [1, "1.0", "1.0", 1, "", "false", "", "", "auto"])
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["tsne_animation"] is None            # absent -> None, no crash


def test_read_session_parses_the_cell_spectra_figure_block(tmp_path):
    """The Cell Spectra Figure tab's settings travel as their own JSON member, like every other
    settings block. What comes back is what the file said; the sanitising (and the asPLS stiffness
    floor) happens on the restore side, so a corrupt value cannot be laundered by the reader."""
    import zipfile, json
    zp = tmp_path / "s.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}}))
        z.writestr("bf.png", b"FAKE-BF-BYTES")
        z.writestr("cell_spectra_figure.json", json.dumps({"trace_spacing": 1.25,
                                                           "baseline_method": "airpls"}))
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["cell_spectra_figure"]["trace_spacing"] == 1.25
    assert bundle["cell_spectra_figure"]["baseline_method"] == "airpls"


def test_read_session_without_a_cell_spectra_figure_block_is_none(tmp_path):
    """Absence must read as absence — None, not {} and not a crash — so the restore can tell "this
    session saved no figure settings" from "this session saved these"."""
    zp = tmp_path / "s.zip"
    _zip_with_mosaic_cells(zp, ["id", "x_px", "y_px", "area_px", "outline",
                                "excluded", "excl_reason", "fl", "provenance"],
                           [1, "1.0", "1.0", 1, "", "false", "", "", "auto"])
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["cell_spectra_figure"] is None


def test_an_unparseable_cell_spectra_figure_block_is_skipped_and_named(tmp_path):
    """A settings member that will not parse must be reported in ``skipped`` and leave the key None,
    not take the whole session load down with it."""
    import zipfile, json
    zp = tmp_path / "s.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}}))
        z.writestr("bf.png", b"FAKE-BF-BYTES")
        z.writestr("cell_spectra_figure.json", "{not json at all")
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["cell_spectra_figure"] is None
    assert any("cell_spectra_figure" in str(x) for x in bundle["skipped"])


def test_write_session_zip_carries_the_cell_spectra_figure_block(tmp_path):
    """The save side: the settings the panel stored have to end up IN the zip, or "persist into the
    session" is only a claim about memory."""
    import zipfile, json
    from raman.analysis import cell_spectra_figure as csf
    settings = csf.sanitize({"trace_spacing": 1.75, "outline_thickness": 4.5})
    bf = tmp_path / "bf.png"; bf.write_bytes(b"FAKE-BF-IMAGE-BYTES")
    out = tmp_path / "saved.zip"
    session_io.write_session_zip({
        "manifest": {"schema_version": 3,
                     "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}},
        "bf_path": str(bf), "bf_stored": "bf.png",
        "zip_path": str(out),
        "cell_spectra_figure": settings,
    })
    with zipfile.ZipFile(out) as z:
        assert "cell_spectra_figure.json" in z.namelist()
        back = json.loads(z.read("cell_spectra_figure.json").decode())
    assert back["trace_spacing"] == 1.75 and back["outline_thickness"] == 4.5
    assert csf.from_json(json.dumps(back)) == settings


def test_session_gif_store_roundtrips(tmp_path):
    from raman.session import gif_store as gs
    from raman.session import session_io as sio
    # Build a store with two GIFs, ask session_io to write ONLY the gif members+manifest into a zip,
    # then read them back lazily and confirm bytes survive.
    store = gs.ZipGifStore(scratch_dir=str(tmp_path / "sc"))
    store.put({"id": "g1", "name": "one", "settings": {"fps": 10}}, b"GIF89a-one")
    store.put({"id": "g2", "name": "two", "settings": {"fps": 20}}, b"GIF89a-two")
    zp = tmp_path / "sess.zip"
    sio.write_gif_members(str(zp), store)                     # test helper writes manifest+members
    meta, reader = sio.read_tsne_gifs_meta(str(zp))
    ids = sorted(m["id"] for m in meta)
    assert ids == ["g1", "g2"]
    assert reader("g1") == b"GIF89a-one" and reader("g2") == b"GIF89a-two"


def test_read_tsne_gifs_meta_absent_is_empty(tmp_path):
    from raman.session import session_io as sio
    import zipfile
    zp = tmp_path / "empty.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", "{}")
    meta, reader = sio.read_tsne_gifs_meta(str(zp))
    assert meta == []


def test_gif_store_rebuilt_from_loaded_session_reads_lazily(tmp_path):
    from raman.session import gif_store as gs
    from raman.session import session_io as sio
    store = gs.ZipGifStore(scratch_dir=str(tmp_path / "sc"))
    store.put({"id": "g1", "name": "one", "settings": {"fps": 10}}, b"GIF89a-one")
    zp = tmp_path / "sess.zip"
    sio.write_gif_members(str(zp), store)
    meta, _reader = sio.read_tsne_gifs_meta(str(zp))
    rebuilt = gs.ZipGifStore(source_zip=str(zp), meta=meta)     # no scratch: bytes come from the zip
    assert rebuilt.get_bytes("g1") == b"GIF89a-one"
    m, produce, _h = next(iter(rebuilt.entries_for_save()))     # re-save carries it forward
    assert produce() == b"GIF89a-one"


# ---- Task 3.3: write_session_zip threads the concurrent-write guard (crit-5) ----

def test_write_session_zip_refuses_a_stale_commit(tmp_path):
    bf = tmp_path / "bf.png"; bf.write_bytes(b"BF"); out = tmp_path / "s.zip"

    def _data(rev, **extra):
        d = {"manifest": {"schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [1, 1]},
                          "revision": rev},
             "bf_path": str(bf), "bf_stored": "bf.png", "zip_path": str(out)}
        d.update(extra); return d

    session_io.write_session_zip(_data(1))                        # on-disk revision 1
    session_io.write_session_zip(_data(5))                        # a concurrent process advances to 5
    with pytest.raises(Exception, match="revision|concurrent"):   # we loaded rev 1 → commit refused
        session_io.write_session_zip(_data(2, expected_revision=1))
    with zipfile.ZipFile(out) as z:                              # on-disk session untouched (still 5)
        assert json.loads(z.read("manifest.json"))["revision"] == 5


# ---- Task 3.3: union-at-commit — a new round must NOT drop the prior round (P0-2) ----

def test_committing_a_second_round_unions_and_preserves_the_first(tmp_path):
    import numpy as np
    from raman.session.session_io import assemble_committed_round
    from raman.session.pointlist_results import merge_band_results, read_merged_npz
    from raman.core.acquisition_session import AcquisitionSession
    wn = np.array([1.0, 2.0])
    r1 = merge_band_results(["r1.txt"],
                            reader=lambda p: ({"c5_p0": np.array([1., 1.])}, wn)).with_round("r1")
    bf = tmp_path / "bf.png"; bf.write_bytes(b"BF"); out = tmp_path / "s.zip"
    labels = np.array([[5, 6]], dtype=np.int32)
    session_io.write_session_zip({
        "manifest": {"schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [1, 2]}},
        "bf_path": str(bf), "bf_stored": "bf.png", "labels": labels, "zip_path": str(out),
        "band_results": r1,
        "acquisition_sessions": [{"session_id": "r1", "acq_date": "2026-07-15",
                                  "measured_cell_ids": [5]}]})
    bundle = session_io.read_session(str(out), **_read_helpers(tmp_path))
    loaded = read_merged_npz(bundle["band_results_npz_path"])          # the seed, as the app reloads it

    upd = assemble_committed_round(                                    # COMMIT round r2 (cell 6)
        loaded_band_results=loaded, draft_band_paths=["r2.txt"],
        reader=lambda p: ({"c6_p0": np.array([2., 2.])}, wn),
        draft_session=AcquisitionSession("r2", "2026-07-17", []),
        calibration_record=None, round_background=None,
        prior_sessions=bundle["acquisition_sessions"], prior_calibration_records=[],
        prior_round_backgrounds={}, loaded_revision=0)
    assert set(int(c) for c in upd["band_results"].cell_ids) == {5, 6}   # UNION, not draft-only
    assert upd["acquisition_sessions"][-1]["measured_cell_ids"] == [6]   # draft stamped with NEW cells
    assert upd["revision"] == 1 and upd["expected_revision"] == 0

    session_io.write_session_zip({
        "manifest": {"schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [1, 2]},
                     "revision": upd["revision"]},
        "bf_path": str(bf), "bf_stored": "bf.png", "labels": labels, "zip_path": str(out),
        "band_results": upd["band_results"], "acquisition_sessions": upd["acquisition_sessions"]})
    merged2 = read_merged_npz(session_io.read_session(
        str(out), **_read_helpers(tmp_path))["band_results_npz_path"])
    assert ("cell", 5) in merged2.point_spectra                       # PRIOR round survives the commit
    assert ("cell", 6) in merged2.point_spectra                       # new round present


def test_assemble_committed_round_attaches_the_calibration_record(tmp_path):
    import numpy as np
    from raman.session.session_io import assemble_committed_round
    from raman.session.pointlist_results import merge_band_results
    from raman.core.acquisition_session import AcquisitionSession
    from raman.analysis.calibration_record import CalibrationRecord, resolve_inherited_from
    wn = np.array([1.0, 2.0])
    r1 = merge_band_results(["r1.txt"],
                            reader=lambda p: ({"c5_p0": np.array([1., 1.])}, wn)).with_round("r1")
    calib = CalibrationRecord(session_id="r2", timestamp="2026-07-17T09:00", operator="hdf25",
                              inherited_from="r1")
    upd = assemble_committed_round(
        loaded_band_results=r1, draft_band_paths=["r2.txt"],
        reader=lambda p: ({"c6_p0": np.array([2., 2.])}, wn),
        draft_session=AcquisitionSession("r2", "2026-07-17", []),
        calibration_record=calib, round_background=np.array([0.1, 0.2]),
        prior_sessions=[{"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [5]}],
        prior_calibration_records=[], prior_round_backgrounds={"r1": np.array([0.0, 0.0])},
        loaded_revision=3)
    assert len(upd["calibration_records"]) == 1 and upd["calibration_records"][0]["session_id"] == "r2"
    assert "r2" in upd["round_backgrounds"] and "r1" in upd["round_backgrounds"]   # per-round bg carried
    assert upd["revision"] == 4
    # the attached record's inherited_from resolves to a real prior session
    from raman.core.acquisition_session import sessions_from_jsonable
    from raman.analysis.calibration_record import records_from_jsonable
    recs = records_from_jsonable(upd["calibration_records"])
    sess = sessions_from_jsonable(upd["acquisition_sessions"])
    assert resolve_inherited_from(recs, sess)["r2"].session_id == "r1"


# ---- Task 1.7: frozen-labels invariant for COMMITTED wells only ----

def _session_with_mismatched_labels_hash(tmp_path, acquisition_sessions):
    """A zip whose manifest labels_sha256 does NOT match its labels.npz. `acquisition_sessions`
    (a list) is written only when non-empty, so [] models a legacy (un-committed) well."""
    labels = np.array([[1, 2]], dtype=np.int32)
    wrong = session_io.labels_sha256(np.array([[9, 9]], dtype=np.int32))   # deliberately != labels
    zp = tmp_path / "mismatch.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [1, 2]},
            "labels_sha256": wrong}))
        z.writestr("bf.png", b"BF")
        buf = io.BytesIO(); np.savez_compressed(buf, labels=labels)
        z.writestr("labels.npz", buf.getvalue())
        if acquisition_sessions:
            z.writestr("acquisition_sessions.json", json.dumps(acquisition_sessions))
    return zp


def test_committed_well_labels_hash_mismatch_raises(tmp_path):
    zp = _session_with_mismatched_labels_hash(tmp_path, acquisition_sessions=["r1"])
    with pytest.raises(Exception, match="labels.*changed|orphan"):
        session_io.read_session(str(zp), **_read_helpers(tmp_path))


def test_legacy_well_with_mismatched_hash_still_loads(tmp_path):
    # Same mismatch, but NO acquisition-session list → legacy well → must NOT raise (controlled
    # comparison isolates the `committed` gate as the only difference from the test above).
    zp = _session_with_mismatched_labels_hash(tmp_path, acquisition_sessions=[])
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))   # must NOT raise
    assert bundle["labels"] is not None


# ---- Task 1.6: canonical labels_sha256 + persist sessions/backgrounds/calib records ----

def test_sessions_backgrounds_and_labels_hash_roundtrip(tmp_path):
    from raman.session.session_io import labels_sha256
    from raman.core.acquisition_session import AcquisitionSession, sessions_to_jsonable
    bf = tmp_path / "bf.png"; bf.write_bytes(b"BF"); out = tmp_path / "s.zip"
    labels = np.array([[1, 2]], dtype=np.int32)
    session_io.write_session_zip({
        "manifest": {"schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [1, 2]}},
        "bf_path": str(bf), "bf_stored": "bf.png", "labels": labels, "zip_path": str(out),
        "acquisition_sessions": sessions_to_jsonable([
            AcquisitionSession("r1", "2026-07-15", [1]), AcquisitionSession("r2", "2026-07-17", [2])]),
        "round_backgrounds": {"r1": np.array([0.1, 0.2]), "r2": np.array([0.3, 0.4])},
    })
    bundle = session_io.read_session(str(out), **_read_helpers(tmp_path))
    assert [s["session_id"] for s in bundle["acquisition_sessions"]] == ["r1", "r2"]
    assert np.allclose(bundle["round_backgrounds"]["r2"], [0.3, 0.4])
    assert bundle["manifest"]["labels_sha256"] == labels_sha256(labels)   # canonical, both sides


def test_labels_sha256_matches_the_inline_labels_npz_member_hash(tmp_path):
    # The extracted helper must equal the recipe still used for the labels.npz member source_hash,
    # so the top-level invariant field and the member hash never disagree.
    from raman.session.session_io import labels_sha256
    labels = np.array([[3, 0, 5], [5, 2, 0]], dtype=np.int32)
    import hashlib
    lab = np.ascontiguousarray(labels)
    expected = hashlib.sha256(lab.tobytes() + repr(lab.shape).encode()
                              + repr(lab.dtype).encode()).hexdigest()
    assert labels_sha256(labels) == expected


def test_array_hashes_keep_the_historical_digest_without_copying_the_array():
    """The label and nucleus-mask hashes are compared against hashes stored in sessions already on disk,
    so the digest must stay byte-identical to ``sha256(a.tobytes() + repr(a.shape) + repr(a.dtype))``. That
    spelling built two full copies of the array before hashing (``tobytes`` and the ``+``): 8 bytes per
    pixel for an int32 mask, measured as a 2,075 MB transient on a 9569 x 27100 slide at every save and
    every reopen (2026-09-15)."""
    import hashlib
    from raman.core.mem_probe import traced_peak
    from raman.session.session_io import labels_sha256
    cases = [np.array([[3, 0, 5], [5, 2, 0]], dtype=np.int32), np.zeros((0, 4), dtype=np.int32),
             np.arange(24, dtype=np.uint16).reshape(4, 6)[:, ::2],          # not contiguous
             np.array([[True, False], [False, True]]),                        # a nucleus mask
             np.arange(6, dtype=">i4").reshape(2, 3)]                          # other byte order
    for a in cases:
        c = np.ascontiguousarray(a)
        want = hashlib.sha256(c.tobytes() + repr(c.shape).encode() + repr(c.dtype).encode()).hexdigest()
        assert labels_sha256(a) == want, (a.dtype, a.shape)
    big = np.arange(10_000_000, dtype=np.int32).reshape(2000, 5000)          # 40 MB, contiguous
    # Through ``traced_peak``, because tracemalloc's peak is per PROCESS. This test used to call
    # ``reset_peak()`` and then read the ABSOLUTE peak, which LOOKS like it is already corrected and
    # is not: reset_peak sets peak := current, and current already carries whatever another owner
    # still holds. It reported "hashing a 40 MB mask allocated 115 MB" against this 10 MB bound
    # whenever anything else in the process had tracing on. See raman.core.mem_probe.
    with traced_peak() as probe:
        labels_sha256(big)
    assert probe.peak < big.nbytes // 4, (
        f"hashing a {big.nbytes / 1e6:.0f} MB mask allocated {probe.peak / 1e6:.0f} MB")


def test_legacy_session_without_new_members_loads_defaults(tmp_path):
    # Backward compat: an old session with none of the new members loads with empty defaults.
    zp = tmp_path / "legacy.zip"
    _minimal_session_zip(zp, labels=np.array([[1, 2]], dtype=np.int32))
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["acquisition_sessions"] == []
    assert bundle["round_backgrounds"] == {}
    assert bundle["calibration_records"] == []


def test_read_tsne_gifs_meta_reader_rejects_corrupt_member(tmp_path):
    # The reader from read_tsne_gifs_meta is what cross-session Import/View use; its sha256 guard
    # protects against a tampered/corrupt foreign session. Corrupt one member (leaving the manifest
    # sha intact) and assert the reader raises rather than silently importing bad bytes.
    import zipfile
    from raman.session import gif_store as _gs
    from raman.session import session_io as _sio
    store = _gs.ZipGifStore(scratch_dir=str(tmp_path / "sc"))
    store.put({"id": "g1", "name": "one", "settings": {}}, b"GIF89a-original")
    zp = tmp_path / "sess.zip"
    _sio.write_gif_members(str(zp), store)
    # overwrite the member with corrupt bytes, keeping tsne_gifs.json (with the ORIGINAL sha) intact
    import json
    with zipfile.ZipFile(zp, "r") as z:
        manifest = z.read(_gs.GIF_MANIFEST)
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", "{}")
        z.writestr(_gs.GIF_MANIFEST, manifest)
        z.writestr(_gs.gif_member("g1"), b"CORRUPTED")     # sha no longer matches the manifest
    meta, reader = _sio.read_tsne_gifs_meta(str(zp))
    assert meta and meta[0]["id"] == "g1"
    import pytest
    with pytest.raises(ValueError):                        # integrity guard fires
        reader("g1")


# --- duplicate session_id must fail at LOAD, not later as a silently inverted trend ---

def test_validate_acquisition_sessions_refuses_duplicate_ids():
    from raman.session.session_io import validate_acquisition_sessions
    from raman.session.raman_dataset import DataModelError
    good = [{"session_id": "r1", "acq_date": "2026-01-01", "measured_cell_ids": [1]},
            {"session_id": "r2", "acq_date": "2026-01-11", "measured_cell_ids": [2]}]
    validate_acquisition_sessions(good)                       # unique ids → fine
    validate_acquisition_sessions([])                         # legacy / no rounds → fine
    dup = good + [{"session_id": "r1", "acq_date": "2026-02-01", "measured_cell_ids": [3]}]
    with pytest.raises(DataModelError, match="r1"):
        validate_acquisition_sessions(dup)


def test_validate_acquisition_sessions_refuses_a_duplicate_even_when_dates_agree():
    # One round IS one session; a repeated id is a modelling error regardless of the dates, and would
    # silently merge two rounds into one keyspace slot (session_id keys round_id AND round_backgrounds).
    from raman.session.session_io import validate_acquisition_sessions
    from raman.session.raman_dataset import DataModelError
    with pytest.raises(DataModelError, match="r1"):
        validate_acquisition_sessions([{"session_id": "r1", "acq_date": "2026-01-01"},
                                       {"session_id": "r1", "acq_date": "2026-01-01"}])


def test_validate_acquisition_sessions_accepts_session_objects_not_only_dicts():
    from raman.core.acquisition_session import AcquisitionSession
    from raman.session.session_io import validate_acquisition_sessions
    from raman.session.raman_dataset import DataModelError
    validate_acquisition_sessions([AcquisitionSession("r1", "2026-01-01", [1])])
    with pytest.raises(DataModelError, match="r1"):
        validate_acquisition_sessions([AcquisitionSession("r1", "2026-01-01", [1]),
                                       AcquisitionSession("r1", "2026-02-01", [2])])


def test_a_rounds_background_is_derived_from_the_blanks_that_round_measured(tmp_path):
    # THE fix for "built but never fed": the caller passed a state key nobody ever set, so
    # round_backgrounds stayed empty forever and §4.4's per-round normalisation had nothing to run on.
    # The blanks in the draft ARE this round's blanks, so the background is derived here rather than
    # supplied -- there is no way for the caller to forget it, and no way for it to disagree with the
    # blanks actually measured.
    import numpy as np
    from raman.session.session_io import assemble_committed_round
    from raman.session.pointlist_results import merge_band_results
    from raman.core.acquisition_session import AcquisitionSession
    wn = np.array([1.0, 2.0])
    r1 = merge_band_results(["r1.txt"], reader=lambda p: (
        {"c5_p0": np.array([1., 1.]), "blank_1": np.array([1., 1.])}, wn)).with_round("r1")
    upd = assemble_committed_round(
        loaded_band_results=r1, draft_band_paths=["r2.txt"],
        reader=lambda p: ({"c6_p0": np.array([2., 2.]), "blank_2": np.array([5., 5.])}, wn),
        draft_session=AcquisitionSession("r2", "2026-07-17", []),
        calibration_record=None, round_background=None,      # <- NOT supplied: derived
        prior_sessions=[{"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [5]}],
        prior_calibration_records=[], prior_round_backgrounds={}, loaded_revision=0)
    # r2's background is r2's OWN blank (5.0), not the pooled mean of both rounds' blanks (3.0)
    np.testing.assert_allclose(upd["round_backgrounds"]["r2"], [5.0, 5.0])
    assert upd["band_results"].blank_round[2] == "r2"          # the blank is traceable to its round
    assert upd["band_results"].blank_round[1] == "r1"          # ...and r1's keeps r1


def test_an_explicit_background_still_wins_over_the_derived_one(tmp_path):
    # The derivation is a default, not a lock: a caller with a better background (a dedicated blank
    # acquisition outside the point list) can still supply it.
    import numpy as np
    from raman.session.session_io import assemble_committed_round
    from raman.session.pointlist_results import merge_band_results
    from raman.core.acquisition_session import AcquisitionSession
    wn = np.array([1.0, 2.0])
    r1 = merge_band_results(["r1.txt"], reader=lambda p: ({"c5_p0": np.array([1., 1.])}, wn)).with_round("r1")
    upd = assemble_committed_round(
        loaded_band_results=r1, draft_band_paths=["r2.txt"],
        reader=lambda p: ({"c6_p0": np.array([2., 2.]), "blank_9": np.array([5., 5.])}, wn),
        draft_session=AcquisitionSession("r2", "2026-07-17", []),
        calibration_record=None, round_background=np.array([0.7, 0.7]),
        prior_sessions=[{"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [5]}],
        prior_calibration_records=[], prior_round_backgrounds={}, loaded_revision=0)
    np.testing.assert_allclose(upd["round_backgrounds"]["r2"], [0.7, 0.7])


def test_a_round_that_measured_no_blanks_records_no_background_rather_than_a_borrowed_one(tmp_path):
    import numpy as np
    from raman.session.session_io import assemble_committed_round
    from raman.session.pointlist_results import merge_band_results
    from raman.core.acquisition_session import AcquisitionSession
    wn = np.array([1.0, 2.0])
    r1 = merge_band_results(["r1.txt"], reader=lambda p: (
        {"c5_p0": np.array([1., 1.]), "blank_1": np.array([1., 1.])}, wn)).with_round("r1")
    upd = assemble_committed_round(          # r2 has cells but NO blanks of its own
        loaded_band_results=r1, draft_band_paths=["r2.txt"],
        reader=lambda p: ({"c6_p0": np.array([2., 2.])}, wn),
        draft_session=AcquisitionSession("r2", "2026-07-17", []),
        calibration_record=None, round_background=None,
        prior_sessions=[{"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [5]}],
        prior_calibration_records=[], prior_round_backgrounds={"r1": np.array([1.0, 1.0])},
        loaded_revision=0)
    assert "r2" not in upd["round_backgrounds"]        # absent, NOT silently r1's
    assert "r1" in upd["round_backgrounds"]            # the prior round's is carried forward untouched


def test_a_blank_is_traceable_to_its_round_and_that_rounds_date_across_a_save_and_reload(tmp_path):
    # The whole point, end to end: after appending a round and saving, any blank can be asked
    # "which visit measured you, and when" -- and the answer survives the file.
    import numpy as np
    from raman.session.session_io import assemble_committed_round
    from raman.session.pointlist_results import merge_band_results, read_merged_npz
    from raman.core.acquisition_session import AcquisitionSession
    wn = np.array([1.0, 2.0])
    r1 = merge_band_results(["r1.txt"], reader=lambda p: (
        {"c5_p0": np.array([1., 1.]), "blank_1": np.array([1., 1.])}, wn)).with_round("r1")
    bf = tmp_path / "bf.png"; bf.write_bytes(b"BF"); out = tmp_path / "s.zip"
    upd = assemble_committed_round(
        loaded_band_results=r1, draft_band_paths=["r2.txt"],
        reader=lambda p: ({"c6_p0": np.array([2., 2.]), "blank_2": np.array([5., 5.])}, wn),
        draft_session=AcquisitionSession("r2", "2026-07-17", []), calibration_record=None,
        prior_sessions=[{"session_id": "r1", "acq_date": "2026-07-15", "measured_cell_ids": [5]}],
        prior_calibration_records=[], prior_round_backgrounds={}, loaded_revision=0)
    session_io.write_session_zip({
        "manifest": {"schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [1, 2]}},
        "bf_path": str(bf), "bf_stored": "bf.png", "labels": np.array([[5, 6]], dtype=np.int32),
        "zip_path": str(out), "band_results": upd["band_results"],
        "acquisition_sessions": upd["acquisition_sessions"],
        "round_backgrounds": upd["round_backgrounds"]})

    bundle = session_io.read_session(str(out), **_read_helpers(tmp_path))
    merged = read_merged_npz(bundle["band_results_npz_path"])
    dates = {s["session_id"]: s["acq_date"] for s in bundle["acquisition_sessions"]}
    assert merged.blank_round[2] == "r2"                     # blank 2 -> round r2 ...
    assert dates[merged.blank_round[2]] == "2026-07-17"      # ... measured on 2026-07-17
    assert dates[merged.blank_round[1]] == "2026-07-15"      # the round-1 blank keeps its own date
    np.testing.assert_allclose(bundle["round_backgrounds"]["r2"], [5.0, 5.0])   # r2's own background


def test_jsonable_sessions_coerces_objects_so_a_backfilled_round_can_save():
    # Regression: appending a round to a LEGACY well backfilled round 1 as an AcquisitionSession OBJECT
    # in acquisition_sessions; on the next save json.dumps raised "Object of type AcquisitionSession is
    # not JSON serializable" and the whole save failed (data loss). jsonable_sessions coerces objects to
    # dicts and passes dicts through, so the JSON write always succeeds.
    import json
    from raman.core.acquisition_session import AcquisitionSession
    from raman.session.session_io import jsonable_sessions
    mixed = [AcquisitionSession(session_id="r1", acq_date="2026-01-01", measured_cell_ids=[1, 2]),
             {"session_id": "r2", "acq_date": "2026-02-01", "measured_cell_ids": [3]}]
    out = jsonable_sessions(mixed)
    assert all(isinstance(s, dict) for s in out)
    assert [s["session_id"] for s in out] == ["r1", "r2"]
    json.dumps(out)                                   # must NOT raise — this is the bug being guarded
    assert jsonable_sessions(None) == []


# ---------------------------------------------------------------------------
# The session bundle carries PLAIN array names and no substrate verdict.
#
# For one day the bundled `results.npz` keys carried the verdict
# (`cluster_kmeans3__SUBSTRATE_CONFOUNDED`) and a `substrate_confound.json` was written beside them.
# The operator asked for that annotation gone from the exported record as well as from the plots,
# so these are the INVERTED form of the tests that used to guard it — a bundle a collaborator opens
# must not carry a caveat nobody asked for about a coverslip that may not even be the one in use.
# ---------------------------------------------------------------------------
def _snapshot_with_verdict(verdict):
    return {
        "ids": np.array([1, 2, 3]),
        "band_a": np.array([1.0, 2.0, 3.0]),
        "area": np.array([10.0, 11.0, 12.0]),
        "pca": np.zeros((3, 2)),
        "pca_var": np.array([80.0, 10.0]),
        "cluster_kmeans3": np.array([0, 1, 2]),
        "substrate_confound": {"verdict": verdict, "findings": ["because reasons"],
                               "warnings": [], "notes": [], "not_evaluated": [],
                               "metrics": {"cluster_eta2": 0.83}},
    }


def _bundled_results(tmp_path, snapshot):
    bf = tmp_path / "bf.png"; bf.write_bytes(b"FAKE-BF-IMAGE-BYTES")
    out = tmp_path / "s.zip"
    session_io.write_session_zip({
        "manifest": {"schema_version": 3,
                     "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}},
        "bf_path": str(bf), "bf_stored": "bf.png", "zip_path": str(out),
        "results_snapshot": snapshot,
        "results_csv": "cell_id\n1\n",
    })
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        npz = np.load(io.BytesIO(z.read("results.npz")))
        sub = json.loads(z.read("substrate_confound.json")) if "substrate_confound.json" in names else None
    return names, npz, sub


def _assert_plain_npz(npz):
    assert "cluster_kmeans3" in npz.files and "pca" in npz.files and "pca_var" in npz.files
    assert "ids" in npz.files and "band_a" in npz.files and "area" in npz.files
    for k in npz.files:
        for marker in ("SUBSTRATE", "substrate", "CONFOUNDED", "UNCHECKED", "__"):
            assert marker not in k, f"bundled array {k!r} carries an annotation"


def test_the_bundled_results_npz_uses_PLAIN_array_names_whatever_the_verdict(tmp_path):
    """`np.load(results.npz)["cluster_kmeans3"]` works again, on every verdict.

    "confounded" is the case that used to rename all three embedding arrays, so it is the one that
    proves the revert; the others are here because a rename that survives on any single branch is
    a rename that will come back.
    """
    for verdict in ("confounded", "caveat", "ok"):
        _names, npz, _sub = _bundled_results(tmp_path, _snapshot_with_verdict(verdict))
        _assert_plain_npz(npz)


def test_a_snapshot_with_NO_verdict_at_all_also_bundles_plain_names(tmp_path):
    """The former `__substrate_UNCHECKED` path: the diagnostic never ran. That is a fact about the
    run, not about the labels, and it does not belong in an array name either."""
    snap = _snapshot_with_verdict("ok")
    snap.pop("substrate_confound")
    _names, npz, _sub = _bundled_results(tmp_path, snap)
    _assert_plain_npz(npz)


def test_no_substrate_confound_json_is_bundled(tmp_path):
    """The verdict used to travel as its own JSON member so the bundle could explain its own column
    names. With the names plain there is nothing to explain, and a caveat file in a zip handed to a
    collaborator is the same unasked-for claim as the banner, with a longer half-life."""
    for verdict in ("confounded", "caveat", "ok"):
        names, _npz, sub = _bundled_results(tmp_path, _snapshot_with_verdict(verdict))
        assert "substrate_confound.json" not in names, verdict
        assert sub is None
    # ...and the rest of the results bundle is still there — this removed a member, not the feature.
    names, _npz, _sub = _bundled_results(tmp_path, _snapshot_with_verdict("confounded"))
    assert "results.npz" in names and "results.csv" in names
