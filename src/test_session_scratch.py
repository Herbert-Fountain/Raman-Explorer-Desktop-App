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

import session_io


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
