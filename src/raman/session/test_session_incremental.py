import builtins
import hashlib
import json
import os
import time
import zipfile

import pytest

from raman.session import session_incremental as si


def _entry(name, data, source_hash, stored=True, copyforward=True, counter=None):
    def produce(_d=data, _n=name):
        if counter is not None:
            counter[_n] = counter.get(_n, 0) + 1
        return _d
    return {"name": name, "produce": produce, "source_hash": source_hash,
            "stored": stored, "copyforward": copyforward}


def _read_zip(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_no_prior_all_produced(tmp_path):
    out = str(tmp_path / "s.zip"); cnt = {}
    entries = [_entry("big.bin", b"AAAA", "h1", counter=cnt),
               _entry("labels.npz", b"LLLL", "h2", counter=cnt)]
    si.write_zip_incremental(out, {"v": 1}, entries, prior_path=None)
    assert cnt == {"big.bin": 1, "labels.npz": 1}
    got = _read_zip(out)
    assert got["big.bin"] == b"AAAA"
    assert json.loads(got["manifest.json"])["entry_hashes"] == {
        "big.bin": "h1", "labels.npz": "h2"}


def test_unchanged_copyforward_skips_produce(tmp_path):
    out = str(tmp_path / "s.zip")
    si.write_zip_incremental(out, {"v": 1},
        [_entry("big.bin", b"AAAA", "h1"), _entry("labels.npz", b"LLLL", "h2")])
    cnt = {}
    # same source hashes but DIFFERENT produce data → must NOT call produce, must
    # keep the prior bytes (proves it copied, didn't re-serialize).
    entries = [_entry("big.bin", b"XXXX", "h1", counter=cnt),
               _entry("labels.npz", b"YYYY", "h2", counter=cnt)]
    si.write_zip_incremental(out, {"v": 2}, entries, prior_path=out)
    assert cnt == {}
    got = _read_zip(out)
    assert got["big.bin"] == b"AAAA" and got["labels.npz"] == b"LLLL"
    assert json.loads(got["manifest.json"])["v"] == 2      # manifest always fresh


def test_changed_hash_reproduces_only_that_entry(tmp_path):
    out = str(tmp_path / "s.zip")
    si.write_zip_incremental(out, {"v": 1},
        [_entry("a.bin", b"A0", "ha0"), _entry("b.bin", b"B0", "hb0")])
    cnt = {}
    entries = [_entry("a.bin", b"A1", "ha1", counter=cnt),   # changed
               _entry("b.bin", b"B0", "hb0", counter=cnt)]   # unchanged
    si.write_zip_incremental(out, {"v": 2}, entries, prior_path=out)
    assert cnt == {"a.bin": 1}
    got = _read_zip(out)
    assert got["a.bin"] == b"A1" and got["b.bin"] == b"B0"


def test_old_format_prior_without_hashes_all_produced(tmp_path):
    out = str(tmp_path / "s.zip")
    with zipfile.ZipFile(out, "w") as z:                    # old-format, no entry_hashes
        z.writestr("manifest.json", json.dumps({"v": 0}))
        z.writestr("a.bin", b"OLD")
    cnt = {}
    si.write_zip_incremental(out, {"v": 1},
        [_entry("a.bin", b"NEW", "ha", counter=cnt)], prior_path=out)
    assert cnt == {"a.bin": 1}
    assert _read_zip(out)["a.bin"] == b"NEW"


def test_non_copyforward_always_produced(tmp_path):
    out = str(tmp_path / "s.zip")
    si.write_zip_incremental(out, {"v": 1},
        [_entry("g.json", b"{}", "hg", copyforward=False)])
    cnt = {}
    si.write_zip_incremental(out, {"v": 2},
        [_entry("g.json", b"{}", "hg", copyforward=False, counter=cnt)], prior_path=out)
    assert cnt == {"g.json": 1}


def test_atomic_produce_failure_leaves_prior_intact(tmp_path):
    out = str(tmp_path / "s.zip")
    si.write_zip_incremental(out, {"v": 1}, [_entry("a.bin", b"GOOD", "ha")])
    before = _read_zip(out)

    def _boom():
        raise RuntimeError("serialize failed")
    entries = [{"name": "a.bin", "produce": _boom, "source_hash": "hDIFF",
                "stored": True, "copyforward": True}]
    with pytest.raises(RuntimeError):
        si.write_zip_incremental(out, {"v": 2}, entries, prior_path=out)
    assert _read_zip(out) == before                        # untouched
    assert not os.path.exists(out + ".tmp")                # tmp cleaned up


def test_corrupt_prior_falls_back_to_produce(tmp_path):
    out = str(tmp_path / "s.zip")
    with open(out, "wb") as f:
        f.write(b"not a zip at all")
    cnt = {}
    si.write_zip_incremental(out, {"v": 1},
        [_entry("a.bin", b"NEW", "ha", counter=cnt)], prior_path=out)
    assert cnt == {"a.bin": 1}                             # no crash, produced fresh
    assert _read_zip(out)["a.bin"] == b"NEW"


def test_verify_before_commit_catches_bad_zip_and_keeps_prior(tmp_path, monkeypatch):
    out = str(tmp_path / "s.zip")
    si.write_zip_incremental(out, {"v": 1}, [_entry("a.bin", b"GOOD", "ha")])
    before = _read_zip(out)
    # Simulate a corrupt written entry: testzip() reports a bad member.
    monkeypatch.setattr(zipfile.ZipFile, "testzip", lambda self: "a.bin")
    with pytest.raises(IOError):
        si.write_zip_incremental(out, {"v": 2},
            [_entry("a.bin", b"NEW", "hb")], prior_path=out)
    assert _read_zip(out) == before                        # original untouched
    assert not os.path.exists(out + ".tmp")                # tmp cleaned up


def test_read_manifest_hashes(tmp_path):
    out = str(tmp_path / "s.zip")
    si.write_zip_incremental(out, {"v": 1}, [_entry("a.bin", b"A", "ha")])
    assert si.read_manifest_hashes(out) == {"a.bin": "ha"}
    assert si.read_manifest_hashes(str(tmp_path / "nope.zip")) == {}


# ---- Task 3.3: monotonic revision + concurrent-write guard (crit-5) ----

def test_refuse_if_revision_advanced():
    si.refuse_if_revision_advanced(3, 3)                    # unchanged → ok
    si.refuse_if_revision_advanced(3, 2)                    # on-disk older → ok (no false alarm)
    with pytest.raises(Exception, match="revision|concurrent"):
        si.refuse_if_revision_advanced(3, 4)               # on-disk advanced → refuse


def test_read_manifest_revision(tmp_path):
    zp = str(tmp_path / "s.zip")
    si.write_zip_incremental(zp, {"revision": 7}, [])
    assert si.read_manifest_revision(zp) == 7
    si.write_zip_incremental(str(tmp_path / "s2.zip"), {"v": 1}, [])   # no revision key
    assert si.read_manifest_revision(str(tmp_path / "s2.zip")) == 0
    assert si.read_manifest_revision(str(tmp_path / "nope.zip")) == 0  # missing file → 0


def test_write_zip_incremental_refuses_a_stale_write(tmp_path):
    out = str(tmp_path / "sess.zip")
    si.write_zip_incremental(out, {"revision": 1}, [])                 # initial, revision 1
    # a concurrent process advances the on-disk revision to 5 after we loaded rev 1
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("manifest.json", json.dumps({"revision": 5, "entry_hashes": {}}))
    with pytest.raises(Exception, match="revision|concurrent"):
        si.write_zip_incremental(out, {"revision": 2}, [], expected_revision=1)
    assert not os.path.exists(out + ".tmp")                           # tmp cleaned on refusal
    with zipfile.ZipFile(out) as z:                                   # on-disk session untouched
        assert json.loads(z.read("manifest.json"))["revision"] == 5


def test_write_zip_incremental_allows_a_non_stale_write(tmp_path):
    out = str(tmp_path / "sess.zip")
    si.write_zip_incremental(out, {"revision": 1}, [])
    si.write_zip_incremental(out, {"revision": 2}, [], expected_revision=1)   # on-disk still 1 → ok
    assert si.read_manifest_revision(out) == 2


def test_a_save_refused_for_a_moment_still_lands(tmp_path, monkeypatch):
    """A reader holding the session for one batch refuses the replace on Windows. The save waits it out, for longer
    than a hand-off to WITec would."""
    out = str(tmp_path / "sess.zip")
    si.write_zip_incremental(out, {"revision": 1}, [])
    real, gives_way = os.replace, time.monotonic() + 0.3

    def held(a, b):
        if time.monotonic() < gives_way:
            raise PermissionError(5, "Access is denied", a)
        return real(a, b)

    monkeypatch.setattr(os, "replace", held)
    si.write_zip_incremental(out, {"revision": 2}, [])
    assert si.read_manifest_revision(out) == 2 and not os.path.exists(out + ".tmp")


def test_a_well_save_tries_often_enough_to_find_a_readers_gap(tmp_path, monkeypatch):
    """A reader that decodes while it holds the file lets go only for the copy of a batch, a few ms. At every 50 ms the
    save missed that for all of its 5 s on 2 of 6 whole planes at USB speed, and at every 10 ms it landed on 6 of 6. What
    it finds is timing and no use in CI, so what is pinned here is what it asks for, with the budget left as it was."""
    calls, real = [], si.replace_retrying

    def spy(src, dst, **kw):
        calls.append(kw)
        return real(src, dst, **kw)

    monkeypatch.setattr(si, "replace_retrying", spy)
    si.write_zip_incremental(str(tmp_path / "sess.zip"), {"revision": 1}, [])
    assert calls == [{"wait": 0.01}]


# ---- file-backed (streamed) entries: the bright field and every fluorescence color ----------

def _file_entry(name, path, copyforward=False):
    return {"name": name, "source_path": str(path), "source_hash": si.file_sha256(path),
            "stored": True, "copyforward": copyforward}


class _ReadRecorder:
    """Wraps a real binary file and records every read size — so a whole-file read() shows up."""

    def __init__(self, f, sizes):
        self._f, self._sizes = f, sizes

    def read(self, n=-1):
        self._sizes.append(n)
        return self._f.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._f.close()
        return False


def test_file_sha256_matches_hashlib_on_the_whole_file(tmp_path):
    p = tmp_path / "plane.bin"
    data = bytes(range(256)) * 1000 + b"tail"
    p.write_bytes(data)
    assert si.file_sha256(p, chunk_size=97) == hashlib.sha256(data).hexdigest()


def test_a_file_backed_entry_is_hashed_and_copied_in_chunks_never_read_whole(tmp_path, monkeypatch):
    src = tmp_path / "fluorescence_green.tif"
    data = os.urandom(10_007)                       # not a multiple of the chunk
    src.write_bytes(data)
    monkeypatch.setattr(si, "FILE_CHUNK", 1024)
    sizes = []
    real_open = builtins.open

    def _recording_open(path, mode="r", *a, **k):
        f = real_open(path, mode, *a, **k)
        if str(path) == str(src) and "b" in mode:
            return _ReadRecorder(f, sizes)
        return f
    monkeypatch.setattr(si, "open", _recording_open, raising=False)
    out = tmp_path / "s.zip"
    entry = _file_entry("fluorescence_green.tif", src)
    si.write_zip_incremental(str(out), {"v": 1}, [entry])
    assert _read_zip(out)["fluorescence_green.tif"] == data
    assert sizes, "the source file was never read through the module's open()"
    assert all(n == 1024 for n in sizes), f"a read was not chunked: {sorted(set(sizes))}"


def test_a_file_that_changes_between_hash_and_copy_is_refused_and_the_prior_session_survives(tmp_path):
    out = tmp_path / "s.zip"
    si.write_zip_incremental(str(out), {"v": 1}, [{"name": "a.bin", "produce": lambda: b"GOOD",
                                                  "source_hash": "ha", "stored": True,
                                                  "copyforward": False}])
    before = _read_zip(out)
    src = tmp_path / "bf.tif"
    src.write_bytes(b"ORIGINAL-BYTES")
    entry = _file_entry("bright_field.tif", src)
    src.write_bytes(b"REPLACED-BYTES")                 # changed after the manifest hash was taken
    with pytest.raises(IOError, match="changed while the session was being saved"):
        si.write_zip_incremental(str(out), {"v": 2}, [entry], prior_path=str(out))
    assert _read_zip(out) == before
    assert not os.path.exists(str(out) + ".tmp")


def test_duplicate_entry_names_are_refused_before_anything_is_written(tmp_path):
    out = tmp_path / "s.zip"
    e = {"name": "fluorescence_blue.tif", "produce": lambda: b"x", "source_hash": "h",
         "stored": True, "copyforward": False}
    with pytest.raises(ValueError, match="listed twice"):
        si.write_zip_incremental(str(out), {"v": 1}, [e, dict(e)])
    assert not out.exists() and not os.path.exists(str(out) + ".tmp")


def test_an_entry_needs_exactly_one_byte_source(tmp_path):
    out = tmp_path / "s.zip"
    both = {"name": "a", "produce": lambda: b"x", "source_path": str(tmp_path / "a"),
            "source_hash": "h", "stored": True}
    neither = {"name": "b", "source_hash": "h", "stored": True}
    for bad in (both, neither):
        with pytest.raises(ValueError, match="exactly one of produce / source_path"):
            si.write_zip_incremental(str(out), {"v": 1}, [bad])


def test_a_copyforward_file_entry_is_copied_from_the_prior_zip_without_opening_the_source(tmp_path):
    src = tmp_path / "tiles.bin"
    src.write_bytes(b"TILE-BYTES-1")
    out = tmp_path / "s.zip"
    first = _file_entry("tiles/t.bin", src, copyforward=True)
    si.write_zip_incremental(str(out), {"v": 1}, [first])
    missing = dict(first, source_path=str(tmp_path / "gone.bin"))   # same hash, file no longer there
    res = si.write_zip_incremental(str(out), {"v": 2}, [missing], prior_path=str(out))
    assert res["copied"] == ["tiles/t.bin"]
    got = _read_zip(out)
    assert got["tiles/t.bin"] == b"TILE-BYTES-1"
    assert json.loads(got["manifest.json"])["v"] == 2
