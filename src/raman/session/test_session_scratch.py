"""Tests for session_io's session-scratch lifetime (the 337 GB temp-file leak).

`read_session` extracts the BF/FL images, the point list, the scan and the banded npz out of the
session zip into real files. They must outlive the load — `write_session_zip` re-reads `bf_path` to
re-embed the original bytes — but nothing ever deleted them: 476 orphaned extracts totalling 337 GB
filled the acquisition PC's system drive.

Two classes of regression are pinned here, and they pull in OPPOSITE directions, which is the whole
difficulty of this bug:

  * LEAK — extracts must not accumulate. A superseded session's directory is dropped on commit, a
    crashed process's directory is swept, and this process's is dropped at exit.
  * LIFETIME — extracts must not be dropped too early. `test_load_then_save_round_trips_...` fails
    for the tempting "just unlink at the end of read_session" fix, which passes every other test in
    this repo and then silently breaks Save Session for any loaded session.

The sweep deletes directories, so `_pid_alive` is pinned too: it must err toward "alive" on every
ambiguity, since a false "dead" would delete a running instance's open session.
"""
import os
import subprocess
import sys
import types
import zipfile

import numpy as np
import pytest

from raman.session import session_io


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """Point the scratch root at tmp_path and reset the module's process-global state, so tests
    neither touch the real system temp dir nor leak atexit hooks into the pytest process."""
    root = tmp_path / "scratchroot"
    monkeypatch.setattr(session_io, "_scratch_root", lambda: str(root))
    monkeypatch.setattr(session_io, "_scratch_dir", None)
    monkeypatch.setattr(session_io, "_stale_scratch", [])
    registered = []
    monkeypatch.setattr(session_io, "_atexit_registered", False)
    monkeypatch.setattr(session_io, "_atexit",
                        types.SimpleNamespace(register=registered.append))
    return types.SimpleNamespace(root=root, registered=registered)


# --- _pid_alive: the predicate that licenses deletion -----------------------------------------

def test_pid_alive_is_true_for_this_process():
    assert session_io._pid_alive(os.getpid()) is True


def test_pid_alive_accepts_a_string_pid():
    # _sweep_dead_scratch parses the pid out of a directory name, so it hands over a str.
    assert session_io._pid_alive(str(os.getpid())) is True


def test_pid_alive_is_false_once_a_process_has_exited():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    # Hold the Popen reference: its open handle keeps the pid from being recycled, so this
    # assertion cannot flake on a reused pid.
    assert session_io._pid_alive(proc.pid) is False


# --- the sweep: only ever removes directories it can prove are ours and dead -------------------

def test_sweep_removes_dead_owner_dirs_and_keeps_live_ones(scratch):
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    scratch.root.mkdir()
    dead = scratch.root / f"pid{proc.pid}_abc"
    live = scratch.root / f"pid{os.getpid()}_xyz"
    for d in (dead, live):
        d.mkdir()
        (d / "bf.tif").write_bytes(b"x")

    session_io._sweep_dead_scratch()

    assert not dead.exists()          # owner is gone → reclaimed
    assert live.exists()              # owner is this process → untouched


def test_sweep_never_touches_directories_it_did_not_create(scratch):
    """The scratch root is what proves ownership. Anything not named `pid<N>_*` is someone
    else's and must survive, otherwise a stray sweep could eat another app's temp files."""
    scratch.root.mkdir()
    foreign = scratch.root / "tmpabc123.tif"
    foreign.write_bytes(b"not ours")
    weird = scratch.root / "pidnotanumber_x"
    weird.mkdir()

    session_io._sweep_dead_scratch()

    assert foreign.exists()
    assert weird.exists()


def test_sweep_on_a_missing_root_is_a_no_op(scratch):
    session_io._sweep_dead_scratch()          # root does not exist yet
    assert not scratch.root.exists()


# --- begin / commit: the deferred drop ---------------------------------------------------------

def test_begin_creates_a_dir_under_the_root_owned_by_this_pid(scratch):
    d = session_io._begin_session_scratch()
    assert os.path.isdir(d)
    assert os.path.dirname(d) == str(scratch.root)
    assert os.path.basename(d).startswith(f"pid{os.getpid()}_")


def test_begin_registers_the_atexit_hook_exactly_once(scratch):
    session_io._begin_session_scratch()
    session_io._begin_session_scratch()
    assert scratch.registered == [session_io._drop_all_scratch]


def test_the_previous_dir_survives_until_commit(scratch):
    """A load that fails must not have destroyed the session that is still on screen, so
    `_begin` only *stages* the previous directory; `commit_session_scratch` does the deleting."""
    first = session_io._begin_session_scratch()
    second = session_io._begin_session_scratch()

    assert os.path.isdir(first), "previous session's extracts dropped before the new load applied"
    assert os.path.isdir(second)

    session_io.commit_session_scratch()

    assert not os.path.exists(first)           # superseded → reclaimed
    assert os.path.isdir(second)               # the open session's extracts stay


def test_commit_is_idempotent_and_spares_the_current_dir(scratch):
    session_io._begin_session_scratch()
    current = session_io._begin_session_scratch()
    session_io.commit_session_scratch()
    session_io.commit_session_scratch()
    assert os.path.isdir(current)


def test_drop_all_scratch_removes_the_current_dir_too(scratch):
    first = session_io._begin_session_scratch()
    second = session_io._begin_session_scratch()
    session_io._drop_all_scratch()
    assert not os.path.exists(first)
    assert not os.path.exists(second)
    assert session_io._scratch_dir is None


# --- read_session: extracts land in the scratch dir and survive the call -----------------------

BF_BYTES = b"FAKE-BF-IMAGE-BYTES"


def _session_zip(path, *, point_list=True):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json",
                   '{"schema_version": 3, "bright_field": '
                   '{"stored_as": "bf.png", "shape": [2, 3]}}')
        z.writestr("bf.png", BF_BYTES)
        if point_list:
            z.writestr("point_list.csv", b"x,y\n1,2\n")


def _helpers(tmp_path, seen):
    return dict(
        read_bf_arrays=lambda p: seen.append(p) or {"path": p, "img": np.zeros((2, 3))},
        read_fl_arrays=lambda *a, **k: None,
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz",
    )


def test_read_session_extracts_into_the_scratch_dir(scratch, tmp_path):
    zp = tmp_path / "s.zip"
    _session_zip(zp)
    seen = []

    bundle = session_io.read_session(str(zp), **_helpers(tmp_path, seen))

    bf_path = seen[0]
    assert os.path.dirname(bf_path) == session_io._scratch_dir
    assert os.path.dirname(bundle["point_list_path"]) == session_io._scratch_dir


def test_read_session_leaves_its_extracts_on_disk(scratch, tmp_path):
    """The decode is done, but the apply half still has to read the point list and a later Save
    has to re-read the BF. Deleting these when the load returns is the bug this pins shut."""
    zp = tmp_path / "s.zip"
    _session_zip(zp)
    seen = []

    bundle = session_io.read_session(str(zp), **_helpers(tmp_path, seen))

    assert os.path.exists(seen[0]), "BF extract deleted at end of load"
    assert open(seen[0], "rb").read() == BF_BYTES
    assert os.path.exists(bundle["point_list_path"]), "point list deleted at end of load"


def test_load_then_save_round_trips_the_extracted_bright_field(scratch, tmp_path):
    """THE lifetime guard. Save re-opens `bf_path` and re-embeds the ORIGINAL bytes — the
    in-memory BF is a float32 grayscale collapse and cannot reproduce a colour mosaic. So a
    session that was LOADED (bf_path = an extract) must still be saveable, byte-for-byte.

    Any "fix" for the temp-file leak that unlinks the extracts when read_session returns passes
    every other test in this repo and fails right here.
    """
    src = tmp_path / "src.zip"
    _session_zip(src)
    seen = []
    session_io.read_session(str(src), **_helpers(tmp_path, seen))
    bf_extract = seen[0]

    out = tmp_path / "resaved.zip"
    session_io.write_session_zip({
        "manifest": {"schema_version": 3,
                     "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}},
        "bf_path": bf_extract, "bf_stored": "bf.png",
        "zip_path": str(out),
    })

    with zipfile.ZipFile(out) as z:
        assert z.read("bf.png") == BF_BYTES     # the loaded session re-saved byte-exact


def test_a_second_load_reclaims_the_first_loads_extracts_on_commit(scratch, tmp_path):
    """The leak bound: N loads leave at most one session's extracts behind, not N."""
    zp = tmp_path / "s.zip"
    _session_zip(zp)
    seen = []

    session_io.read_session(str(zp), **_helpers(tmp_path, seen))
    first_dir = session_io._scratch_dir
    session_io.read_session(str(zp), **_helpers(tmp_path, seen))
    second_dir = session_io._scratch_dir

    assert first_dir != second_dir
    assert os.path.isdir(first_dir)             # still live: the new bundle is not applied yet
    session_io.commit_session_scratch()         # ← what the apply half calls
    assert not os.path.exists(first_dir)
    assert os.path.isdir(second_dir)
    assert len(os.listdir(scratch.root)) == 1   # bounded, whatever N is


def test_commit_session_scratch_is_public():
    """The apply half in targeting_window imports this by name; keep it exported."""
    assert callable(session_io.commit_session_scratch)


# --- per-session embedding-cache key (P0 hygiene half, 2026-07-10) ----------------------------------
#
# The correctness half landed earlier: `embedding_cache.data_fingerprint` hashes the full spectra array,
# so a foreign entry can never be served. What remained was that every session wrote its restored
# `results_embeddings.npz` into ONE project-wide file, and a session with no cache left the previous
# session's file in place. The filename is now keyed by the session.

def test_current_session_key_is_nosession_before_any_load(monkeypatch):
    monkeypatch.setattr(session_io, "_current_session_path", None)
    assert session_io.current_session_key() == "nosession"


def test_current_session_key_is_stable_for_the_same_session(monkeypatch):
    monkeypatch.setattr(session_io, "_current_session_path", r"C:\data\Save_Session_21.zip")
    first = session_io.current_session_key()
    monkeypatch.setattr(session_io, "_current_session_path", r"C:\data\Save_Session_21.zip")
    assert session_io.current_session_key() == first          # stable across runs, not a counter
    assert len(first) == 16 and first != "nosession"


def test_current_session_key_differs_between_sessions(monkeypatch):
    monkeypatch.setattr(session_io, "_current_session_path", "/data/a.zip")
    a = session_io.current_session_key()
    monkeypatch.setattr(session_io, "_current_session_path", "/data/b.zip")
    assert session_io.current_session_key() != a


def test_current_session_key_ignores_path_spelling(monkeypatch):
    """abspath-normalised, so `./a.zip` and `a.zip` are one session, not two."""
    import os
    monkeypatch.setattr(session_io, "_current_session_path", "a.zip")
    one = session_io.current_session_key()
    monkeypatch.setattr(session_io, "_current_session_path", os.path.join(".", "a.zip"))
    assert session_io.current_session_key() == one


_EMBCACHE_KEY = "umap__p__v2-0123456789abcdef0123456789abcdef"


def _embcache_bytes(marker):
    """A REAL embedding-cache npz carrying `marker`, for use as a session zip's bundled cache.

    These used to be arbitrary placeholder bytes (`b"FAKE-NPZ"`). The restore no longer copies the
    member verbatim — it MERGES it into the live cache (see `embedding_cache.merge_cache_bytes`), so an
    unparseable payload is now correctly reported as a skipped sub-dataset instead of being written to
    disk. The key carries a current-scheme fingerprint tag so the merge keeps it.
    """
    import io as _io
    buf = _io.BytesIO()
    np.savez(buf, **{_EMBCACHE_KEY: np.full((3, 2), marker, dtype=np.float32)})
    return buf.getvalue()


def _embcache_marker(path):
    """The marker value stored in the cache file at `path`."""
    return float(np.load(path, allow_pickle=False)[_EMBCACHE_KEY][0, 0])


def test_read_session_records_the_session_before_placing_the_cache(scratch, tmp_path, monkeypatch):
    """`read_session` must set the current session BEFORE it calls the injected `results_embcache_path`,
    or the restored cache lands under the *previous* session's key — the very bug being fixed."""
    monkeypatch.setattr(session_io, "_current_session_path", str(tmp_path / "OLD.zip"))
    seen_keys = []

    zp = tmp_path / "NEW.zip"
    _session_zip(zp)
    import io as _io, zipfile as _zf
    with _zf.ZipFile(zp, "a") as z:                       # give it an embedding cache to restore
        z.writestr("results_embeddings.npz", _embcache_bytes(1.0))

    def _embcache_path():
        seen_keys.append(session_io.current_session_key())
        return tmp_path / f"cache_{session_io.current_session_key()}.npz"

    helpers = _helpers(tmp_path, [])
    helpers["results_embcache_path"] = _embcache_path
    session_io.read_session(str(zp), **helpers)

    assert seen_keys, "read_session never asked for the embedding-cache path"
    monkeypatch.setattr(session_io, "_current_session_path", str(zp))
    assert seen_keys[0] == session_io.current_session_key(), \
        "the cache was placed under the PREVIOUS session's key"
    assert _embcache_marker(tmp_path / f"cache_{seen_keys[0]}.npz") == 1.0


def test_a_session_without_a_cache_cannot_inherit_the_previous_ones(scratch, tmp_path):
    """THE defect. Session A writes its embedding cache; session B has none. Under the old shared
    filename B would read A's file. Now each session's cache is named for it, so B's simply is not there.

    (`read_session` only asks for the cache path when the zip HAS a cache, so B never calls the callable
    at all — the assertion is on the file B *would* resolve to.)"""
    import zipfile as _zf
    a_zip, b_zip = tmp_path / "A.zip", tmp_path / "B.zip"
    _session_zip(a_zip)
    _session_zip(b_zip)
    with _zf.ZipFile(a_zip, "a") as z:
        z.writestr("results_embeddings.npz", _embcache_bytes(7.0))

    def _cache_path():
        return tmp_path / f"cache_{session_io.current_session_key()}.npz"

    ha = _helpers(tmp_path, []); ha["results_embcache_path"] = _cache_path
    session_io.read_session(str(a_zip), **ha)
    a_cache = _cache_path()                      # resolved while A is the current session
    assert a_cache.exists() and _embcache_marker(a_cache) == 7.0

    hb = _helpers(tmp_path, []); hb["results_embcache_path"] = _cache_path
    session_io.read_session(str(b_zip), **hb)
    b_cache = _cache_path()                      # resolved while B is the current session

    assert b_cache != a_cache, "both sessions resolved to the SAME cache file"
    assert not b_cache.exists(), "session B inherited session A's cached coordinates"
    assert a_cache.exists(), "session A's cache was clobbered by loading B"


# --- a FAILED load must not steal the live session's key (2026-07-10 dual-review finding) ----------
#
# `read_session` advances `_current_session_path` to the session being opened, because the injected
# `results_embcache_path()` names the restored cache with `current_session_key()`. But the read half
# runs BEFORE the apply half swaps app state. If the read raises (corrupt zip, missing manifest), the
# previously-loaded session is still the live one — so the key must roll back to it, or a later Results
# embedding read/write addresses the wrong session's cache file. (Correctness is still protected by the
# in-file fingerprint, so this is efficiency + a correct key, not a miscompute.)

def test_a_successful_load_advances_the_session_key(scratch, tmp_path):
    import os
    zp = tmp_path / "good.zip"
    _session_zip(zp)
    session_io.read_session(str(zp), **_helpers(tmp_path, []))
    assert session_io._current_session_path == str(zp)
    expected = session_io.current_session_key()
    # and it is the key OF THIS path, not some stale value
    import hashlib
    assert expected == hashlib.sha256(os.path.abspath(str(zp)).encode("utf-8")).hexdigest()[:16]


def test_a_failed_load_rolls_back_to_the_previous_session_key(scratch, tmp_path, monkeypatch):
    # A previously-loaded, still-live session.
    good = tmp_path / "LIVE.zip"
    _session_zip(good)
    session_io.read_session(str(good), **_helpers(tmp_path, []))
    live_key = session_io.current_session_key()
    assert session_io._current_session_path == str(good)

    # Now attempt to open a corrupt session: a zip with no manifest.json.
    bad = tmp_path / "CORRUPT.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("not_a_manifest.txt", b"garbage")

    with pytest.raises(Exception):
        session_io.read_session(str(bad), **_helpers(tmp_path, []))

    # The failed load must NOT have advanced the key to the corrupt session.
    assert session_io._current_session_path == str(good), \
        "a failed load left the session key pointing at the session it could not open"
    assert session_io.current_session_key() == live_key


def test_a_failed_first_load_leaves_the_key_at_nosession(scratch, tmp_path, monkeypatch):
    """With nothing loaded yet, a failed load must not fabricate a current session."""
    monkeypatch.setattr(session_io, "_current_session_path", None)
    bad = tmp_path / "CORRUPT.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("nope.txt", b"x")
    with pytest.raises(Exception):
        session_io.read_session(str(bad), **_helpers(tmp_path, []))
    assert session_io._current_session_path is None
    assert session_io.current_session_key() == "nosession"
