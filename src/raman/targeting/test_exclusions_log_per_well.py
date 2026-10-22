"""Each well keeps its own exclusions audit trail and its own Results embedding cache.

HERB'S WELLS (investigated 2026-10-21): the exclusions_log.csv of passage-4 wells A3, B3, C2, C3 and D1, of
passage-9 wells B3, C3 and D3, and of Plate A A3, A5 and B1 held rows copied from other wells — A2's 63 rows in
four passage-4 wells, an image-only D1 with 76 rows and no cells. The exclusions themselves were right; only the
audit trail was mixed. The cause: the app kept ONE working log per process
(%TEMP%/raman_explorer_exclusions_log_<pid>.csv), reset only when a session was LOADED. A never-saved well, an
empty well, a new experiment, a Discard and a new bright field all left the previous well's rows in it, and the
next save bundled them. The Results embedding cache had the same shape: named for the last session LOADED, so a
never-saved well wrote its embeddings into the loaded well's cache file and bundled that file.

The fix keeps both in the well's state (routed AppState keys, cleared with the well by reset_well_state): a load
extracts the well's own log into its scratch and installs it; a well with none starts an empty one when its first
row is written; the save reads the log's bytes when it gathers; a new bright field starts a new log. Tests (a)-(j)
are the investigator's.
"""
import csv
import io
import json
import os
import tempfile
import types
import zipfile

import numpy as np
import pytest

from raman.core import app_state as _as
from raman.core import exclusion_log as _elog
from raman.session import session_io


def _row(cid, action="exclude"):
    return ["2026-10-20T13:04:40", str(cid), "10.0", "20.0", "50", action, "manual", "false", "herb", ""]


def _log_bytes(*cids):
    buf = io.StringIO()
    csv.writer(buf).writerows([_elog.HEADER] + [_row(c) for c in cids])
    return buf.getvalue().encode("utf-8")


def _zip(path, *, log=None, emb=None):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}}))
        z.writestr("bf.png", b"FAKE-BF-BYTES")
        if log is not None:
            z.writestr("exclusions_log.csv", log)
        if emb is not None:
            z.writestr("results_embeddings.npz", emb)
    return str(path)


def _read(path):
    return session_io.read_session(path, read_bf_arrays=lambda p: {"bf_img": np.zeros((2, 3))},
                                   read_fl_arrays=lambda *a, **k: None)


def _ids_in(path_or_bytes):
    if path_or_bytes is None:
        return []
    if isinstance(path_or_bytes, (bytes, bytearray)):
        text = path_or_bytes.decode("utf-8")
    else:
        with open(path_or_bytes, encoding="utf-8") as f:
            text = f.read()
    rows = list(csv.reader(io.StringIO(text)))
    assert not rows or rows[0] == _elog.HEADER
    return [int(r[1]) for r in rows[1:] if r and r[1]]


def _window(state):
    """The real writer, restorer and save gather over ``state``; the rest of the window is a mock."""
    from unittest.mock import MagicMock

    from raman.targeting.targeting_gating import GatingMixin
    from raman.targeting.targeting_session import SessionMixin
    ns = MagicMock()
    ns._state = state
    ns._logged = []
    ns._log = lambda msg, color=None: ns._logged.append(msg)
    ns._ensure_exclusion_log = lambda p: GatingMixin._ensure_exclusion_log(ns, p)
    ns.exclude = lambda cids, action="exclude": GatingMixin._append_exclusion_logs(
        ns, [{"id": c, "x": 10.0, "y": 20.0, "area_px": 50} for c in cids], action)
    ns.region = lambda action: GatingMixin._append_region_log(ns, action, [(0, 0), (5, 0), (5, 5)])
    ns.restore = lambda bundle: SessionMixin._restore_well_working_files(ns, bundle, {}, [], bundle["path"])
    return ns


def _gathered(ns, tmp_path, monkeypatch):
    """The ``data`` the REAL ``_save_session`` hands the zip writer for ``ns``'s state."""
    from raman.core import qt_worker as _qw
    from raman.targeting.targeting_session import SessionMixin
    bf = tmp_path / "bf.png"
    bf.write_bytes(b"")
    ns._state["bf_img"] = np.zeros((20, 30), dtype=float)
    ns._state["bf_path"] = str(bf)
    ns._state["session_path"] = str(tmp_path / "well.zip")
    monkeypatch.setattr(_qw, "run_in_thread", lambda fn, done, name=None: done(fn()))
    ns._write_session_zip.reset_mock()
    SessionMixin._save_session(ns)
    return ns._write_session_zip.call_args[0][0]


@pytest.fixture
def no_shared_log(monkeypatch):
    """The per-process file the app used to share between wells must never be written."""
    shared = os.path.join(tempfile.gettempdir(), f"raman_explorer_exclusions_log_{os.getpid()}.csv")
    before = os.path.getmtime(shared) if os.path.exists(shared) else None
    yield
    after = os.path.getmtime(shared) if os.path.exists(shared) else None
    assert after == before, "the per-process shared exclusions log was written"


# --- the load ------------------------------------------------------------------------------------------------------

def test_a_load_extracts_its_own_log_and_writes_no_file_another_well_owns(tmp_path, no_shared_log):
    a = _read(_zip(tmp_path / "A.zip", log=_log_bytes(101, 102)))
    assert _ids_in(a["exclusions_log_path"]) == [101, 102]
    assert os.path.commonpath([a["exclusions_log_path"], session_io._scratch_root()]) == session_io._scratch_root()
    b = _read(_zip(tmp_path / "B.zip"))
    assert b["exclusions_log_path"] is None
    assert _ids_in(a["exclusions_log_path"]) == [101, 102], "reading B touched A's log"


def test_f_a_refused_read_leaves_the_open_wells_log_as_it_was(tmp_path, no_shared_log):
    state = _as.AppState()
    ns = _window(state)
    ns.exclude([7])
    path = state.get("exclusions_log_path")
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("exclusions_log.csv", _log_bytes(999))          # no manifest: the read refuses it
    with pytest.raises(KeyError):
        _read(str(bad))
    assert state.get("exclusions_log_path") == path and _ids_in(path) == [7]


# --- swaps: never-saved, empty, Discard, Open/New Experiment -------------------------------------------------------

def test_a_never_saved_well_after_a_loaded_one_bundles_none_of_its_rows(tmp_path, monkeypatch, no_shared_log):
    state = _as.AppState()
    ns = _window(state)
    ns.restore(_read(_zip(tmp_path / "A.zip", log=_log_bytes(101, 102))))
    assert _ids_in(state.get("exclusions_log_path")) == [101, 102]
    _as.reset_well_state(state)                 # what opening never-saved well B (or an empty one) does
    data = _gathered(ns, tmp_path, monkeypatch)
    assert data.get("exclusions_log_bytes") is None, "B's save bundled A's audit trail"


def test_b_a_never_saved_well_logs_exactly_its_own_rows(tmp_path, monkeypatch, no_shared_log):
    state = _as.AppState()
    ns = _window(state)
    ns.restore(_read(_zip(tmp_path / "A.zip", log=_log_bytes(101, 102))))
    _as.reset_well_state(state)
    ns.exclude([5, 6])
    assert _ids_in(_gathered(ns, tmp_path, monkeypatch)["exclusions_log_bytes"]) == [5, 6]


def test_c_d_open_experiment_new_experiment_and_discard_start_an_empty_log(tmp_path, monkeypatch, no_shared_log):
    from raman.app import well_swap
    state = _as.AppState()
    ns = _window(state)
    ns.exclude([1])
    well_swap.clear_workspace(types.SimpleNamespace(_state=state, _mark_clean=lambda: None))
    assert state.get("exclusions_log_path") is None
    ns.exclude([2])
    assert _ids_in(state.get("exclusions_log_path")) == [2]


def test_e_a_then_b_then_a_each_well_holds_only_its_own_rows(tmp_path, monkeypatch, no_shared_log):
    state = _as.AppState()
    ns = _window(state)
    za = _zip(tmp_path / "A.zip", log=_log_bytes(101))
    ns.restore(_read(za))
    ns.exclude([103])
    a_saved = _gathered(ns, tmp_path, monkeypatch)["exclusions_log_bytes"]
    assert _ids_in(a_saved) == [101, 103]
    za2 = _zip(tmp_path / "A2.zip", log=a_saved)                # A as saved
    _as.reset_well_state(state)
    ns.exclude([5])
    zb = _zip(tmp_path / "B.zip", log=_gathered(ns, tmp_path, monkeypatch)["exclusions_log_bytes"])
    _as.reset_well_state(state)
    ns.restore(_read(za2))
    assert _ids_in(state.get("exclusions_log_path")) == [101, 103]
    assert _ids_in(_read(zb)["exclusions_log_path"]) == [5]


def test_a_region_event_goes_to_the_open_wells_log_too(tmp_path, no_shared_log):
    state = _as.AppState()
    ns = _window(state)
    ns.region("exclude_region_added")
    with open(state.get("exclusions_log_path"), encoding="utf-8") as f:
        assert "exclude_region_added (3 pts" in f.read()
    _as.reset_well_state(state)
    assert state.get("exclusions_log_path") is None


# --- the save ------------------------------------------------------------------------------------------------------

def test_g_the_save_takes_the_log_as_it_was_when_gathered(tmp_path, monkeypatch, no_shared_log):
    state = _as.AppState()
    ns = _window(state)
    ns.exclude([1])
    first = _gathered(ns, tmp_path, monkeypatch)["exclusions_log_bytes"]
    ns.exclude([2])                                          # while that save's worker is still writing
    assert _ids_in(first) == [1], "a row written after the gather reached the file being saved"
    assert _ids_in(state.get("exclusions_log_path")) == [1, 2]
    assert _ids_in(_gathered(ns, tmp_path, monkeypatch)["exclusions_log_bytes"]) == [1, 2]
    assert "exclusions_log_path" not in _gathered(ns, tmp_path, monkeypatch)


def test_the_zip_writer_bundles_the_gathered_bytes(tmp_path):
    bf = tmp_path / "bf.png"
    bf.write_bytes(b"FAKE-BF-IMAGE-BYTES")
    out = tmp_path / "W.zip"
    session_io.write_session_zip({
        "manifest": {"schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}},
        "bf_path": str(bf), "bf_stored": "bf.png", "labels": np.array([[0, 1], [1, 0]], dtype=np.int32),
        "zip_path": str(out), "exclusions_log_bytes": _log_bytes(42)})
    with zipfile.ZipFile(out) as z:
        assert _ids_in(z.read("exclusions_log.csv")) == [42]


# --- a new bright field --------------------------------------------------------------------------------------------

def test_h_a_new_bright_field_starts_a_new_log_and_the_same_one_keeps_it(_app, tmp_path, monkeypatch):
    import tifffile

    from raman.targeting.test_opening_a_slide_cut_well import _real_window, _ws_pixels
    from raman.app import dialogs
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    tw = _real_window()
    one, two = tmp_path / "one.tif", tmp_path / "two.tif"
    tifffile.imwrite(str(one), _ws_pixels())
    tifffile.imwrite(str(two), _ws_pixels())
    tw._apply_bf_loaded(tw._read_bf_arrays(str(one)))
    tw._state.update(_session_bf_path=tw._state.get("bf_path"))     # this image is the well's saved one
    tw._append_exclusion_logs([{"id": 1, "x": 1.0, "y": 1.0, "area_px": 9}], "exclude")
    kept = tw._state.get("exclusions_log_path")
    tw._apply_bf_loaded(tw._read_bf_arrays(str(one)))               # the same image added again
    assert tw._state.get("exclusions_log_path") == kept and _ids_in(kept) == [1]
    tw._state.update(exclusions_log_foreign=_log_bytes(77))           # rows a repair moved aside, from this well
    key = tw._state.get("results_cache_key")
    tw._apply_bf_loaded(tw._read_bf_arrays(str(one)))               # the same image again keeps them
    assert tw._state.get("exclusions_log_foreign") == _log_bytes(77) and tw._state.get("results_cache_key") == key
    tw._apply_bf_loaded(tw._read_bf_arrays(str(two)))               # another image
    assert tw._state.get("exclusions_log_path") is None
    assert tw._state.get("exclusions_log_foreign") is None, "another well's moved-aside rows would ride along"
    assert tw._state.get("results_cache_key") != key, "the new image would share the old one's embedding cache"


@pytest.fixture(scope="module")
def _app():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# --- (i) anti-drift ------------------------------------------------------------------------------------------------

def test_i_every_working_file_of_a_well_goes_with_the_well():
    scoped = _as.well_scoped_keys()
    for key in ("exclusions_log_path", "results_cache_key", "point_list_path", "scan_path", "band_results_npz"):
        assert key in scoped, f"{key} is not cleared with its well"
    assert "exclusions_log_path" not in _as.SAVABLE_KEYS and "results_cache_key" not in _as.SAVABLE_KEYS


def test_i_the_save_gathers_no_path_but_a_well_scoped_one_or_an_image_source():
    import ast
    import inspect

    from raman.targeting.targeting_session import SessionMixin
    import textwrap
    tree = ast.parse(textwrap.dedent(inspect.getsource(SessionMixin._save_session)))
    keys = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys |= {k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    paths = {k for k in keys if k.endswith("_path")}
    images = {"bf_path", "zip_path", "results_emb_path"}
    assert paths - images <= _as.well_scoped_keys(), paths - images - _as.well_scoped_keys()


# --- (j) the Results embedding cache --------------------------------------------------------------------------------

def test_j_each_well_has_its_own_embedding_cache_and_a_load_writes_none_of_them(tmp_path):
    from raman.analysis import embedding_cache as ec
    spec = np.arange(160, dtype=np.float32).reshape(40, 4)
    k_bundle = ec.cache_key("tsne", "q", spec)
    buf = io.BytesIO()
    np.savez(buf, **{k_bundle: np.full((40, 2), 22.0, dtype=np.float32)})
    processed = tmp_path / "processed"
    processed.mkdir()
    state = _as.AppState()
    never_saved = session_io.results_cache_file(processed, state)
    a = _read(_zip(tmp_path / "A.zip", emb=buf.getvalue()))
    assert a["results_emb_bytes"] == buf.getvalue() and not list(processed.iterdir()), "the read wrote a cache"
    assert a["results_cache_key"] == session_io.session_key_for(str(tmp_path / "A.zip"))
    ns = _window(state)
    ns._results_embcache_path = lambda: session_io.results_cache_file(processed, state)
    ns.restore(a)
    a_file = session_io.results_cache_file(processed, state)
    assert a_file != never_saved and a_file.parent == processed
    assert np.load(a_file, allow_pickle=False)[k_bundle][0, 0] == 22.0
    _as.reset_well_state(state)                             # never-saved well B
    b_file = session_io.results_cache_file(processed, state)
    assert b_file not in (a_file, never_saved), "B writes its embeddings into another well's cache"
    assert not b_file.exists()


def test_j_a_load_merges_into_the_wells_cache_and_keeps_what_was_computed_since(tmp_path):
    """B4 regression, kept: the bundled copy is MERGED into the well's live cache, never written over it."""
    from raman.analysis import embedding_cache as ec
    spec = np.arange(160, dtype=np.float32).reshape(40, 4)
    k_live, k_bundle = ec.cache_key("umap", "p", spec + 1.0), ec.cache_key("tsne", "q", spec)
    zp = tmp_path / "A.zip"
    processed = tmp_path / "processed"
    processed.mkdir()
    live = processed / f"results_embeddings_cache_{session_io.session_key_for(str(zp))}.npz"
    np.savez(live, **{k_live: np.full((40, 2), 11.0, dtype=np.float32)})
    buf = io.BytesIO()
    np.savez(buf, **{k_bundle: np.full((40, 2), 22.0, dtype=np.float32)})
    state = _as.AppState()
    ns = _window(state)
    ns._results_embcache_path = lambda: session_io.results_cache_file(processed, state)
    ns.restore(_read(_zip(zp, emb=buf.getvalue())))
    got = np.load(live, allow_pickle=False)
    assert got[k_live][0, 0] == 11.0 and got[k_bundle][0, 0] == 22.0


# --- the rows a repair moved aside ---------------------------------------------------------------------------------

def test_the_rows_a_repair_moved_aside_survive_every_later_save(tmp_path, monkeypatch, no_shared_log):
    """Herb chose to MOVE the other wells' rows into exclusions_log_foreign.csv rather than delete them
    (session.exclusion_log_repair), so the bytes stay in the bundle. The save rebuilds the zip from what it
    gathers, so a member it did not know was dropped at the next save; it is now read with the well and saved
    again verbatim, and goes with the well like its log."""
    foreign = _log_bytes(201, 202)
    zp = tmp_path / "A3.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}}))
        z.writestr("bf.png", b"FAKE-BF-BYTES")
        z.writestr("exclusions_log.csv", _log_bytes(5))
        z.writestr(_elog.FOREIGN_MEMBER, foreign)
    bundle = _read(str(zp))
    assert bundle["exclusions_log_foreign_bytes"] == foreign
    state = _as.AppState()
    ns = _window(state)
    ns.restore(bundle)
    ns.exclude([6])
    data = _gathered(ns, tmp_path, monkeypatch)
    assert data["exclusions_log_foreign_bytes"] == foreign and _ids_in(data["exclusions_log_bytes"]) == [5, 6]
    bf = tmp_path / "bf.png"
    bf.write_bytes(b"FAKE-BF-IMAGE-BYTES")
    out = tmp_path / "A3_saved.zip"
    session_io.write_session_zip({
        "manifest": {"schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}},
        "bf_path": str(bf), "bf_stored": "bf.png", "labels": np.array([[0, 1], [1, 0]], dtype=np.int32),
        "zip_path": str(out), "exclusions_log_bytes": data["exclusions_log_bytes"],
        "exclusions_log_foreign_bytes": data["exclusions_log_foreign_bytes"]})
    with zipfile.ZipFile(out) as z:
        assert z.read(_elog.FOREIGN_MEMBER) == foreign
    _as.reset_well_state(state)
    assert _gathered(ns, tmp_path, monkeypatch).get("exclusions_log_foreign_bytes") is None
    assert "exclusions_log_foreign" in _as.well_scoped_keys()


def test_a_damaged_moved_aside_member_costs_only_itself(tmp_path, no_shared_log):
    payload = b"FOREIGN-ROWS-" * 20
    zp = tmp_path / "A3.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}}))
        z.writestr("bf.png", b"FAKE-BF-BYTES")
        z.writestr("exclusions_log.csv", _log_bytes(5))
        z.writestr(zipfile.ZipInfo(_elog.FOREIGN_MEMBER), payload)     # stored: its bytes are on disk as is
    raw = zp.read_bytes()
    assert raw.count(payload) == 1
    zp.write_bytes(raw.replace(payload, b"X" + payload[1:]))           # one byte flipped: its CRC fails
    bundle = _read(str(zp))
    assert bundle["exclusions_log_foreign_bytes"] is None and _ids_in(bundle["exclusions_log_path"]) == [5]
    assert any("other wells" in s for s in bundle["skipped"]), bundle["skipped"]
