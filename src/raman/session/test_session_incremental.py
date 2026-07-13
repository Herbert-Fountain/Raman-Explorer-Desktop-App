import json
import os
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
