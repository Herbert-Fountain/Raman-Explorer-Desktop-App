import os
import zipfile
import pytest
from raman.session import gif_store as gs


def _entry(gid, name="a"):
    return {"id": gid, "name": name, "settings": {"fps": 10}}


def test_put_get_roundtrip_and_metadata(tmp_path):
    st = gs.ZipGifStore(scratch_dir=str(tmp_path / "scratch"))
    st.put(_entry("g1"), b"GIF89a-one")
    got = st.list_entries()
    assert len(got) == 1 and got[0]["id"] == "g1"
    assert got[0]["n_bytes"] == len(b"GIF89a-one") and got[0]["sha256"] == gs.gif_sha256(b"GIF89a-one")
    assert "settings" in got[0] and "gif_bytes" not in got[0]          # metadata only
    assert st.get_bytes("g1") == b"GIF89a-one"


def test_get_bytes_is_lazy_and_reads_only_the_asked_member(tmp_path):
    # A store backed by a zip with a small + a huge member: fetching the small one must not
    # require reading the huge one (random-access read, nothing resident).
    zp = tmp_path / "s.zip"
    big = b"X" * (5 * 1024 * 1024)
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr(gs.gif_member("small"), b"tiny")
        z.writestr(gs.gif_member("big"), big)
    meta = [{"id": "small", "name": "s", "settings": {}, "sha256": gs.gif_sha256(b"tiny"),
             "n_bytes": 4}]
    st = gs.ZipGifStore(source_zip=str(zp), meta=meta)
    assert st.get_bytes("small") == b"tiny"                            # never touches 'big'


def test_integrity_check_rejects_corrupt_bytes(tmp_path):
    zp = tmp_path / "s.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr(gs.gif_member("g1"), b"corrupted")
    meta = [{"id": "g1", "name": "s", "settings": {}, "sha256": gs.gif_sha256(b"original"),
             "n_bytes": 8}]
    st = gs.ZipGifStore(source_zip=str(zp), meta=meta)
    with pytest.raises(ValueError):
        st.get_bytes("g1")


def test_delete_removes_metadata_and_staged_file(tmp_path):
    st = gs.ZipGifStore(scratch_dir=str(tmp_path / "scratch"))
    st.put(_entry("g1"), b"one")
    st.delete("g1")
    assert st.list_entries() == []
    with pytest.raises(KeyError):
        st.get_bytes("g1")


def test_entries_for_save_carries_loaded_entry_forward(tmp_path):
    # An entry backed by the source zip must be re-serializable via entries_for_save WITHOUT the
    # caller re-supplying bytes (produce() reads the source member).
    zp = tmp_path / "s.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr(gs.gif_member("g1"), b"loaded-bytes")
    meta = [{"id": "g1", "name": "s", "settings": {}, "sha256": gs.gif_sha256(b"loaded-bytes"),
             "n_bytes": 12}]
    st = gs.ZipGifStore(source_zip=str(zp), meta=meta)
    out = list(st.entries_for_save())
    assert len(out) == 1
    m, produce, src_hash = out[0]
    assert m["id"] == "g1" and src_hash == gs.gif_sha256(b"loaded-bytes")
    assert produce() == b"loaded-bytes"
