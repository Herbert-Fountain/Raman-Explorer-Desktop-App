"""shared_capture — the slide image kept ONCE per experiment, and the references well bundles hold to it.

Save Slide Wells used to re-embed the WHOLE capture (bright field + every colour file) in every well's
bundle: 11.6 GB for the 15-well culture array, ~45 GB projected for the 18-well slide. Now the capture's
files are copied once into ``<experiment>/captures/<capture id>/`` and each well points at them. These
tests pin the three properties that make that safe:

* the kept copy is the original's EXACT bytes, written once, atomically and verified;
* a reference resolves against the experiment folder, so moving the whole folder keeps working;
* a reference whose file is missing, or whose bytes are not the ones recorded, is REFUSED with a
  message naming the file it expected and where it looked — a window is never cut out of a different
  image. The fingerprint is SHA-256 over EVERY byte (plus the size, checked first), so an edit far
  from the header, which a sampled fingerprint would skip, is refused as surely as a swapped file.
"""
import os
import shutil

import pytest

from raman.session import shared_capture as shc
from raman.session.session_incremental import file_sha256


def _source(tmp_path, name="slide BF.tif", size=300_000, seed=7):
    """An 'original' capture file outside the experiment (the E: drive stands in here)."""
    import numpy as np
    rng = np.random.default_rng(seed)
    p = tmp_path / "E_drive" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(rng.integers(0, 256, size, dtype=np.uint8).tobytes())
    return str(p)


def _experiment(tmp_path, name="Exp.rexp"):
    folder = tmp_path / name
    (folder / "wells").mkdir(parents=True)
    return str(folder)


def test_a_file_is_kept_once_with_its_exact_bytes_under_its_capture_folder(tmp_path):
    src = _source(tmp_path)
    exp = _experiment(tmp_path)
    sha = file_sha256(src)
    ref = shc.store(exp, "cap_x", "bright_field", src, sha)
    assert ref["path"] == f"captures/cap_x/bright_field-{sha[:16]}.tif", ref
    assert ref["sha256"] == sha and ref["size"] == os.path.getsize(src)
    kept = os.path.join(exp, "captures", "cap_x", f"bright_field-{sha[:16]}.tif")
    with open(kept, "rb") as a, open(src, "rb") as b:
        assert a.read() == b.read(), "the kept copy is not the original's bytes"
    assert os.listdir(os.path.dirname(kept)) == [os.path.basename(kept)], "a partial file was left"


def test_storing_the_same_file_again_writes_nothing(tmp_path, monkeypatch):
    src = _source(tmp_path)
    exp = _experiment(tmp_path)
    sha = file_sha256(src)
    first = shc.store(exp, "cap_x", "bright_field", src, sha)
    kept = os.path.join(exp, *first["path"].split("/"))
    stamp = os.stat(kept).st_mtime_ns
    copies = []
    real = shc._copy_verified
    monkeypatch.setattr(shc, "_copy_verified", lambda *a, **k: copies.append(a) or real(*a, **k))
    second = shc.store(exp, "cap_x", "bright_field", src, sha)
    assert second == first
    assert copies == [], "the file was copied a second time"
    assert os.stat(kept).st_mtime_ns == stamp


def test_a_kept_file_that_no_longer_matches_is_replaced_from_the_original(tmp_path):
    src = _source(tmp_path)
    exp = _experiment(tmp_path)
    sha = file_sha256(src)
    ref = shc.store(exp, "cap_x", "bright_field", src, sha)
    kept = os.path.join(exp, *ref["path"].split("/"))
    with open(kept, "r+b") as fh:                       # bit rot in the middle of the kept copy
        fh.seek(150_000)
        fh.write(b"\x00\x01\x02")
    assert file_sha256(kept) != sha, "control: the kept copy is damaged"
    shc.store(exp, "cap_x", "bright_field", src, sha)
    assert file_sha256(kept) == sha, "the damaged copy was not repaired from the original"


def test_a_source_that_changes_while_it_is_copied_is_refused_and_leaves_nothing(tmp_path):
    src = _source(tmp_path)
    exp = _experiment(tmp_path)
    wrong = "0" * 64                                     # the hash taken before the file changed
    with pytest.raises(shc.SharedCaptureError, match="changed while it was being copied"):
        shc.store(exp, "cap_x", "bright_field", src, wrong)
    folder = os.path.join(exp, "captures", "cap_x")
    assert not os.path.isdir(folder) or os.listdir(folder) == [], os.listdir(folder)


def test_a_copy_that_does_not_read_back_as_the_same_bytes_is_not_kept(tmp_path, monkeypatch):
    """The copy is READ BACK and hashed before it replaces anything: a disk that wrote other bytes than
    it was handed must not leave a file a well would later be cut from."""
    src = _source(tmp_path)
    exp = _experiment(tmp_path)
    sha = file_sha256(src)
    real = shc.file_sha256
    monkeypatch.setattr(shc, "file_sha256",
                        lambda p: "f" * 64 if str(p).endswith(".partial") else real(p))
    with pytest.raises(shc.SharedCaptureError, match="did not read back"):
        shc.store(exp, "cap_x", "bright_field", src, sha)
    folder = os.path.join(exp, "captures", "cap_x")
    assert os.listdir(folder) == [], os.listdir(folder)


def test_keep_capture_names_the_capture_by_its_bright_field_and_keeps_each_colour(tmp_path):
    bf = _source(tmp_path, "BF.tif", seed=1)
    blue = _source(tmp_path, "Blue.tif", seed=2)
    red = _source(tmp_path, "Red.tiff", seed=3)
    exp = _experiment(tmp_path)
    kept = shc.keep_capture(exp, bf, {"0": blue, "2": red})
    assert kept["capture"] == shc.capture_id_for(file_sha256(bf))
    assert kept["bf"]["path"].startswith(f"captures/{kept['capture']}/bright_field-")
    assert kept["fl"]["0"]["path"].startswith(f"captures/{kept['capture']}/fluorescence_blue-")
    assert kept["fl"]["2"]["path"].endswith(".tiff") and "fluorescence_red-" in kept["fl"]["2"]["path"]
    for ref, original in ((kept["bf"], bf), (kept["fl"]["0"], blue), (kept["fl"]["2"], red)):
        with open(os.path.join(exp, *ref["path"].split("/")), "rb") as a, open(original, "rb") as b:
            assert a.read() == b.read(), ref
    assert shc.capture_record_copy(kept) == {"bf": kept["bf"], "fl_channels": kept["fl"]}


def test_the_extension_is_kept_because_decoders_are_chosen_by_it(tmp_path):
    src = _source(tmp_path, name="slide.PNG")
    exp = _experiment(tmp_path)
    ref = shc.store(exp, "cap_x", "bright_field", src, file_sha256(src))
    assert ref["path"].endswith(".png"), ref


def _well_bundle(exp, well="A5"):
    path = os.path.join(exp, "wells", f"{well}.zip")
    open(path, "wb").close()
    return path


def test_a_reference_resolves_against_the_experiment_folder_and_verifies(tmp_path):
    src = _source(tmp_path)
    exp = _experiment(tmp_path)
    ref = shc.store(exp, "cap_x", "bright_field", src, file_sha256(src))
    got = shc.verify(_well_bundle(exp), ref, "bright field")
    assert os.path.samefile(got, os.path.join(exp, *ref["path"].split("/")))


def test_a_moved_experiment_folder_still_resolves(tmp_path):
    src = _source(tmp_path)
    exp = _experiment(tmp_path)
    ref = shc.store(exp, "cap_x", "bright_field", src, file_sha256(src))
    _well_bundle(exp)
    moved = str(tmp_path / "elsewhere" / "Renamed.rexp")
    shutil.move(exp, moved)
    got = shc.verify(os.path.join(moved, "wells", "A5.zip"), ref, "bright field")
    assert got.startswith(moved), got


def test_a_missing_shared_file_is_refused_naming_it_where_it_looked_and_what_to_do(tmp_path):
    src = _source(tmp_path)
    exp = _experiment(tmp_path)
    ref = shc.store(exp, "cap_x", "bright_field", src, file_sha256(src))
    bundle = _well_bundle(exp)
    kept = os.path.join(exp, *ref["path"].split("/"))
    os.remove(kept)
    with pytest.raises(shc.SharedCaptureError) as err:
        shc.verify(bundle, ref, "bright field")
    msg = str(err.value)
    assert ref["path"] in msg, msg                               # the file it expected
    assert os.path.normpath(kept) in msg, msg                    # where it looked
    assert "Nothing was opened" in msg, msg
    assert "experiment folder" in msg and "A5.zip" in msg, msg   # what to do


def test_a_bundle_copied_out_of_its_experiment_is_refused_the_same_way(tmp_path):
    src = _source(tmp_path)
    exp = _experiment(tmp_path)
    ref = shc.store(exp, "cap_x", "bright_field", src, file_sha256(src))
    loose = tmp_path / "Desktop" / "A5.zip"
    loose.parent.mkdir()
    shutil.copy(_well_bundle(exp), loose)
    with pytest.raises(shc.SharedCaptureError, match="Nothing was opened"):
        shc.verify(str(loose), ref, "bright field")


@pytest.mark.parametrize("where", ["header", "far_from_the_header", "last_byte"])
def test_a_shared_file_edited_anywhere_is_refused(tmp_path, where):
    """The fingerprint reads EVERY byte. ``far_from_the_header`` is an offset that a sampled
    fingerprint (first/last MiB plus evenly spaced blocks) would skip; it is refused all the same."""
    src = _source(tmp_path)
    exp = _experiment(tmp_path)
    ref = shc.store(exp, "cap_x", "bright_field", src, file_sha256(src))
    bundle = _well_bundle(exp)
    kept = os.path.join(exp, *ref["path"].split("/"))
    assert shc.verify(bundle, ref, "bright field"), "control: the untouched copy verifies"
    offset = {"header": 8, "far_from_the_header": 123_457, "last_byte": ref["size"] - 1}[where]
    with open(kept, "r+b") as fh:
        fh.seek(offset)
        b = fh.read(1)
        fh.seek(offset)
        fh.write(bytes([b[0] ^ 0xFF]))
    assert os.path.getsize(kept) == ref["size"], "control: the edit kept the size"
    with pytest.raises(shc.SharedCaptureError) as err:
        shc.verify(bundle, ref, "bright field")
    msg = str(err.value)
    assert "SHA-256" in msg and "replaced or edited" in msg and "Nothing was opened" in msg, msg
    assert os.path.normpath(kept) in msg, msg


def test_a_shared_file_of_another_size_is_refused_before_it_is_hashed(tmp_path, monkeypatch):
    src = _source(tmp_path)
    exp = _experiment(tmp_path)
    ref = shc.store(exp, "cap_x", "bright_field", src, file_sha256(src))
    bundle = _well_bundle(exp)
    kept = os.path.join(exp, *ref["path"].split("/"))
    with open(kept, "ab") as fh:
        fh.write(b"more")
    hashed = []
    monkeypatch.setattr(shc, "file_sha256", lambda p: hashed.append(p) or "x")
    with pytest.raises(shc.SharedCaptureError, match="bytes"):
        shc.verify(bundle, ref, "bright field")
    assert hashed == [], "a file of the wrong size was hashed anyway"


def test_a_reference_that_leaves_the_experiment_folder_is_refused(tmp_path):
    src = _source(tmp_path)
    exp = _experiment(tmp_path)
    ref = dict(shc.store(exp, "cap_x", "bright_field", src, file_sha256(src)))
    bundle = _well_bundle(exp)
    # Inside the experiment but outside captures/: the same bytes sit there, so the size and
    # SHA-256 checks would pass and only the captures/ rule refuses these.
    for inside in ("wells/B5.zip", "experiment.json"):
        shutil.copyfile(src, os.path.join(exp, *inside.split("/")))
    for bad in ("../E_drive/slide BF.tif", "captures/../../E_drive/slide BF.tif", src,
                "C:/Windows/win.ini", "wells/B5.zip", "experiment.json"):
        with pytest.raises(shc.SharedCaptureError, match="not a place inside"):
            shc.verify(bundle, dict(ref, path=bad), "bright field")


def test_a_malformed_reference_is_refused_not_guessed(tmp_path):
    bundle = _well_bundle(_experiment(tmp_path))
    for bad in (None, {}, {"path": "captures/x.tif"}, {"path": "captures/x.tif", "sha256": "ab",
                                                          "size": 3}, "captures/x.tif"):
        with pytest.raises(shc.SharedCaptureError, match="cannot be read"):
            shc.verify(bundle, bad, "bright field")


def test_only_a_schema_5_bundle_holds_references():
    """The readers branch on the schema version, never on which keys are present: a ``shared`` block in
    an older manifest is not a reference (an embedded bundle is read as it always was)."""
    ref = {"path": "captures/cap_x/bright_field-0.tif", "sha256": "0" * 64, "size": 3}
    block = {"stored_as": "bright_field.tif", "shared": ref}
    assert shc.reference_of(block, {"schema_version": 5}) == ref
    for older in ({"schema_version": 4}, {"schema_version": 3}, {}, {"schema_version": "5"}):
        assert shc.reference_of(block, older) is None, older


def test_the_capture_id_is_the_bright_fields_content(tmp_path):
    sha = file_sha256(_source(tmp_path))
    assert shc.capture_id_for(sha) == "cap_" + sha[:16]
    assert shc.capture_id_for(sha) == shc.capture_id_for(sha.upper())
    with pytest.raises(ValueError):
        shc.capture_id_for("not a hash")
