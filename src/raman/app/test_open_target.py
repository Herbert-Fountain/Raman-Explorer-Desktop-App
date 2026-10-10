"""What File ▸ Open Experiment or Session was pointed at — an experiment folder, or a session bundle.

OPERATOR REPORT 2026-10-10 (Herb): "When I open the app and click File and then Open Experiment I can not
find Well A1 40x 10_2_26." It was ``data/targeting/sessions/Well A1 Bright Field 40x 10_2_26.zip``, a
standalone session bundle of 1.03 GB — one FILE — and the entry opened an existing-DIRECTORY picker, which
cannot show a file at all. The app could write a session it then had no visible route to read back.

So the one entry now takes either, and this is the pure part: given what the picker returned, say which of
the two it is. An experiment is identified by its index (``experiment.json``), which is also the file the
operator picks inside the folder, since one Qt dialog cannot offer a folder and a file at the same time
(measured: in ``FileMode.Directory`` Qt disables Choose while a file is selected). Anything else is
refused with a sentence naming what was picked, rather than opened on a guess.
"""
import os

import pytest

from raman.app import open_target as _ot


def _experiment(tmp_path, name="Doxo.rexp"):
    folder = tmp_path / name
    (folder / "wells").mkdir(parents=True)
    (folder / "experiment.json").write_text("{}")
    return folder


def _session(tmp_path, name="Well A1 Bright Field 40x 10_2_26.zip"):
    path = tmp_path / name
    path.write_bytes(b"PK\x05\x06" + b"\0" * 18)
    return path


def test_an_experiment_folder_is_an_experiment(tmp_path):
    folder = _experiment(tmp_path)
    assert _ot.resolve(str(folder)) == (_ot.EXPERIMENT, os.path.abspath(str(folder)))


def test_the_index_inside_it_names_its_folder(tmp_path):
    """What the operator really picks: the dialog shows files, so ``X.rexp/experiment.json`` is how the
    folder is chosen. The answer is the FOLDER — the index is only how it was identified."""
    folder = _experiment(tmp_path)
    assert _ot.resolve(str(folder / "experiment.json")) == (_ot.EXPERIMENT, os.path.abspath(str(folder)))


def test_a_session_bundle_is_a_session(tmp_path):
    path = _session(tmp_path)
    assert _ot.resolve(str(path)) == (_ot.SESSION, os.path.abspath(str(path)))


def test_a_session_named_like_an_experiment_is_still_the_file_it_is(tmp_path):
    """Herb has ``Doxo 40x Well B5 9_28_26 attempt 2.rexp.zip`` — a session bundle saved with the
    experiment suffix typed into its name. It is a file, so it is a session; the name is not the fact."""
    path = _session(tmp_path, "Doxo 40x Well B5 9_28_26 attempt 2.rexp.zip")
    assert _ot.resolve(str(path)) == (_ot.SESSION, os.path.abspath(str(path)))


def test_a_folder_without_an_index_is_refused_by_name(tmp_path):
    folder = tmp_path / "Not An Experiment.rexp"
    folder.mkdir()
    with pytest.raises(ValueError) as exc:
        _ot.resolve(str(folder))
    said = str(exc.value)
    assert "Not An Experiment.rexp" in said and "experiment.json" in said, said


def test_any_other_file_is_refused_by_name(tmp_path):
    tiff = tmp_path / "Well A1 Bright Field 40x.tif"
    tiff.write_bytes(b"II*\x00")
    with pytest.raises(ValueError) as exc:
        _ot.resolve(str(tiff))
    said = str(exc.value)
    assert "Well A1 Bright Field 40x.tif" in said and ".zip" in said, said


def test_a_path_that_is_not_there_says_so(tmp_path):
    with pytest.raises(FileNotFoundError) as exc:
        _ot.resolve(str(tmp_path / "gone.zip"))
    assert "gone.zip" in str(exc.value), str(exc.value)


def test_nothing_chosen_is_not_an_answer(tmp_path):
    with pytest.raises(FileNotFoundError):
        _ot.resolve("")
