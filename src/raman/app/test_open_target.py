"""What the Open picker returned — an experiment folder, or a session bundle — decided by CONTENT.

OPERATOR REPORT 2026-10-10 (Herb): "When I open the app and click File and then Open Experiment I can not
find Well A1 40x 10_2_26." It was ``data/targeting/sessions/Well A1 Bright Field 40x 10_2_26.zip``, a
standalone session bundle of 1.03 GB — one FILE — and the entry opened an existing-DIRECTORY picker, which
cannot show a file at all.

2026-10-19: the Open picker is the app's own and returns the experiment FOLDER itself (one item, one
gesture). This is the pure part: given a path, say which of the two it is. An experiment is whatever holds
``experiment.json`` — whatever its name, so ``X.rexp - Copy`` (a Windows copy) is one — and anything inside
an experiment opens that experiment. A session is a zip with ``manifest.json`` at its root, so the real
``… attempt 2.rexp.zip`` is a session while a zipped experiment or a zip of GIFs is refused by name. A
``.part`` folder is a Save As that never finished and is not an experiment.
"""
import os
import zipfile

import pytest

from raman.app import open_target as _ot


def _experiment(tmp_path, name="Doxo.rexp"):
    folder = tmp_path / name
    (folder / "wells").mkdir(parents=True)
    (folder / "experiment.json").write_text("{}")
    return folder


def _zip(path, members):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return path


def _session(tmp_path, name="Well A1 Bright Field 40x 10_2_26.zip"):
    return _zip(tmp_path / name, {"manifest.json": "{}", "bright_field.tif": b"II*\x00"})


def test_an_experiment_folder_is_an_experiment(tmp_path):
    folder = _experiment(tmp_path)
    assert _ot.resolve(str(folder)) == (_ot.EXPERIMENT, os.path.abspath(str(folder)))


def test_the_index_inside_it_names_its_folder(tmp_path):
    """The index (or anything else inside the folder) still names the folder — the answer is the FOLDER."""
    folder = _experiment(tmp_path)
    assert _ot.resolve(str(folder / "experiment.json")) == (_ot.EXPERIMENT, os.path.abspath(str(folder)))


def test_a_session_bundle_is_a_session(tmp_path):
    path = _session(tmp_path)
    assert _ot.resolve(str(path)) == (_ot.SESSION, os.path.abspath(str(path)))


def test_a_session_named_like_an_experiment_is_still_the_file_it_is(tmp_path):
    """Herb has ``Doxo 40x Well B5 9_28_26 attempt 2.rexp.zip`` — a session bundle saved with the
    experiment suffix typed into its name. It holds a manifest, so it is a session; the name is not the fact."""
    path = _session(tmp_path, "Doxo 40x Well B5 9_28_26 attempt 2.rexp.zip")
    assert _ot.resolve(str(path)) == (_ot.SESSION, os.path.abspath(str(path)))


def test_a_folder_without_an_index_is_refused_by_name(tmp_path):
    folder = tmp_path / "Not An Experiment.rexp"
    folder.mkdir()
    with pytest.raises(ValueError) as exc:
        _ot.resolve(str(folder))
    said = str(exc.value)
    assert "Not An Experiment.rexp" in said and "not an experiment" in said, said


def test_any_other_file_is_refused_by_name(tmp_path):
    tiff = tmp_path / "Well A1 Bright Field 40x.tif"
    tiff.write_bytes(b"II*\x00")
    with pytest.raises(ValueError) as exc:
        _ot.resolve(str(tiff))
    said = str(exc.value)
    assert "Well A1 Bright Field 40x.tif" in said and "neither" in said, said


def test_a_path_that_is_not_there_says_so(tmp_path):
    with pytest.raises(FileNotFoundError) as exc:
        _ot.resolve(str(tmp_path / "gone.zip"))
    assert "gone.zip" in str(exc.value), str(exc.value)


def test_nothing_chosen_is_not_an_answer(tmp_path):
    with pytest.raises(FileNotFoundError):
        _ot.resolve("")


# ---- the whole table, by content ----------------------------------------------------------------

def _make(tmp_path, kind):
    """Build one case and return (path to classify, expected kind or the refusal it must raise, the
    folder an EXPERIMENT answer must name)."""
    if kind == "experiment":
        f = _experiment(tmp_path, "X.rexp")
        return f, _ot.EXPERIMENT, f
    if kind == "windows-copy":
        f = _experiment(tmp_path, "X.rexp - Copy")
        return f, _ot.EXPERIMENT, f
    if kind == "index":
        f = _experiment(tmp_path, "X.rexp")
        return f / "experiment.json", _ot.EXPERIMENT, f
    if kind == "typed-well-inside":
        f = _experiment(tmp_path, "X.rexp")
        return _zip(f / "wells" / "A1.zip", {"manifest.json": "{}"}), _ot.EXPERIMENT, f
    if kind == "session-named-like-an-experiment":
        return _session(tmp_path, "Doxo 40x Well B5 9_28_26 attempt 2.rexp.zip"), _ot.SESSION, None
    if kind == "part":
        return _experiment(tmp_path, "X.rexp.part"), "is a folder, but not an experiment", None
    if kind == "no-index":
        f = tmp_path / "NoIndex.rexp"
        f.mkdir()
        return f, "is a folder, but not an experiment", None
    if kind == "zipped-experiment":
        return (_zip(tmp_path / "zipped.zip", {"zipped.rexp/experiment.json": "{}"}),
                "zipped experiment. Extract it first", None)
    if kind == "zip-of-gifs":
        return _zip(tmp_path / "gifs.zip", {"a.gif": b"GIF89a"}), "not a session file", None
    if kind == "tif":
        p = tmp_path / "a.tif"
        p.write_bytes(b"II*\x00")
        return p, "neither", None
    raise AssertionError(kind)


@pytest.mark.parametrize("kind", ["experiment", "windows-copy", "index", "typed-well-inside",
                                  "session-named-like-an-experiment", "part", "no-index",
                                  "zipped-experiment", "zip-of-gifs", "tif"])
def test_classification_table(tmp_path, kind):
    path, expected, folder = _make(tmp_path, kind)
    if expected in (_ot.EXPERIMENT, _ot.SESSION):
        got = _ot.classify(str(path))
        want_path = os.path.abspath(str(folder if expected == _ot.EXPERIMENT else path))
        assert got == (expected, want_path), got
    else:
        with pytest.raises(ValueError) as exc:
            _ot.classify(str(path))
        assert expected in str(exc.value), str(exc.value)
        assert os.path.basename(str(path)) in str(exc.value), str(exc.value)


@pytest.mark.parametrize("kind", ["part", "no-index", "zipped-experiment", "zip-of-gifs", "tif"])
def test_no_sentence_asks_for_experiment_json(tmp_path, kind):
    """The picker never shows the inside of an experiment, so no refusal may tell the operator to pick
    the index there (the old sentences did)."""
    path, _expected, _folder = _make(tmp_path, kind)
    with pytest.raises(ValueError) as exc:
        _ot.classify(str(path))
    assert "Choose an experiment's" not in str(exc.value), str(exc.value)


def test_enclosing_experiment_stops_at_the_root(tmp_path):
    loose = tmp_path / "a" / "b"
    loose.mkdir(parents=True)
    assert _ot.enclosing_experiment(str(loose)) is None


def test_enclosing_experiment_finds_the_nearest_experiment(tmp_path):
    f = _experiment(tmp_path, "X.rexp")
    deep = f / "wells" / "deeper"
    deep.mkdir()
    assert _ot.enclosing_experiment(str(deep)) == os.path.abspath(str(f))


def test_a_part_folder_is_not_an_experiment(tmp_path):
    assert not _ot.is_experiment_dir(str(_experiment(tmp_path, "X.rexp.part")))
    assert _ot.is_experiment_dir(str(_experiment(tmp_path, "Y.rexp")))


# ---- reachability: a drive that is not connected is not a folder that is gone ---------------------

def test_a_missing_root_is_not_connected_not_gone(tmp_path, monkeypatch):
    monkeypatch.setattr(_ot, "root_of", lambda _p: str(tmp_path / "no such drive"))
    assert _ot.reachability(str(tmp_path / "no such drive" / "X.rexp")) == "not-connected"


def test_a_present_root_with_the_folder_missing_is_gone(tmp_path, monkeypatch):
    monkeypatch.setattr(_ot, "root_of", lambda _p: str(tmp_path))
    assert _ot.reachability(str(tmp_path / "X.rexp")) == "gone"


def test_a_present_folder_is_ok(tmp_path):
    assert _ot.reachability(str(_experiment(tmp_path))) == "ok"


def test_a_unc_path_is_a_network_path(tmp_path):
    assert _ot.is_network(r"\\server\share\Doxo.rexp")
    assert not _ot.is_network(str(tmp_path))


# ---- a session saved INSIDE an experiment folder (final review, 2026-10-20) -----------------------------

def test_a_session_saved_inside_an_experiment_is_still_a_session(tmp_path):
    """Session Save As (Ctrl+Shift+S) starts in the open well's folder, so a fork like
    ``Doxo.rexp/wells/A1 before re-cut.zip`` lands inside the experiment. It is not the well's own bundle,
    so it opens as the session it is; only a well's or a slide's OWN bundle stands for its experiment."""
    f = _experiment(tmp_path, "Doxo.rexp")
    fork = _zip(f / "wells" / "A1 before re-cut.zip", {"manifest.json": "{}"})
    assert _ot.classify(str(fork)) == (_ot.SESSION, os.path.abspath(str(fork)))


def test_a_wells_and_a_slides_own_bundles_open_their_experiment(tmp_path):
    f = _experiment(tmp_path, "Doxo.rexp")
    own_well = _zip(f / "wells" / "C4.zip", {"manifest.json": "{}"})
    own_slide = _zip(f / "slides" / "cap_0123456789abcdef.zip", {"manifest.json": "{}"})
    for p in (own_well, own_slide):
        assert _ot.classify(str(p)) == (_ot.EXPERIMENT, os.path.abspath(str(f))), p


# ---- 2026-10-22: a well on any grid up to 8 x 12 is the experiment's own bundle ------------------

@pytest.mark.parametrize("rel", ["wells/E1.zip", "wells/A10.zip", "wells/H12.zip", "wells/f3.zip"])
def test_a_well_bundle_beyond_d6_is_the_experiments_own(tmp_path, rel):
    """Before grids, ``wells/E1.zip`` was read as a loose session INSIDE the experiment, not its well."""
    from raman.app.open_target import is_experiments_own_bundle
    assert is_experiments_own_bundle(tmp_path, tmp_path / rel)


@pytest.mark.parametrize("rel", ["wells/A13.zip", "wells/I1.zip", "wells/notes.zip"])
def test_a_file_no_grid_can_name_is_still_not_a_well_bundle(tmp_path, rel):
    from raman.app.open_target import is_experiments_own_bundle
    assert not is_experiments_own_bundle(tmp_path, tmp_path / rel)
