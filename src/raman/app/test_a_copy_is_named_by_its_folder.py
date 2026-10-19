"""An experiment whose folder is not the one its name would be saved as is NAMED BY ITS FOLDER too.

The window title, the "Saved to" status and the Plate Name field showed only the name stored in
experiment.json. A copy made in Windows Explorer keeps that name, so ``Doxo.rexp - Copy`` opened titled
"Doxo", exactly like the original, and nothing on screen said which folder was being edited (Herb,
2026-10-19). The title now reads "Doxo (Doxo.rexp - Copy)" whenever the folder differs from the name's
own folder — a hand copy, a renamed folder, or a Plate Name rename — and the name alone otherwise.
Nothing is written: experiment.json keeps the stored name.
"""
import os
import shutil

import raman.app.test_napari_explorer_helpers as _h
from raman.app import napari_explorer as ne


def _in(tmp_path, base):
    return os.path.join(str(tmp_path), base)


# ---- the rule ----------------------------------------------------------------------------------

def test_an_original_is_named_by_its_name_alone(tmp_path):
    assert ne._shown_experiment_name("Plate A Experiment",
                                     _in(tmp_path, "Plate A Experiment.rexp")) == "Plate A Experiment"


def test_a_name_with_unsafe_characters_matches_its_cleaned_folder(tmp_path):
    """Save As cleans a name into a folder name (``_experiment_folder_name``); that is not a rename."""
    assert ne._shown_experiment_name("Dox 1/2", _in(tmp_path, "Dox 1_2.rexp")) == "Dox 1/2"


def test_a_hand_copy_is_named_by_its_folder(tmp_path):
    assert ne._shown_experiment_name("Doxo", _in(tmp_path, "Doxo.rexp - Copy")) == \
        "Doxo (Doxo.rexp - Copy)"


def test_a_plate_name_rename_is_named_by_its_folder(tmp_path):
    assert ne._shown_experiment_name("Doxo v2", _in(tmp_path, "Doxo.rexp")) == "Doxo v2 (Doxo.rexp)"


def test_no_folder_or_no_name_is_left_alone(tmp_path):
    assert ne._shown_experiment_name("Doxo", None) == "Doxo"
    assert ne._shown_experiment_name("", _in(tmp_path, "x.rexp")) == ""
    assert ne._shown_experiment_name(None, _in(tmp_path, "x.rexp")) is None


# ---- through the real controller -----------------------------------------------------------------

def _opened(monkeypatch, folder):
    from raman.core.app_state import AppState
    ctrl, _calls = _h._cold_start_controller(monkeypatch)
    ctrl.targeting_window._state = AppState()
    ctrl.open_experiment(folder)
    return ctrl


def _original_and_copy(tmp_path):
    from raman.session import experiment_store as _store
    src = _in(tmp_path, "Doxo.rexp")
    _store.create_experiment(src, name="Doxo")
    copy = _in(tmp_path, "Doxo.rexp - Copy")
    shutil.copytree(src, copy)
    return src, copy


def test_opening_a_hand_copy_titles_it_with_its_folder(monkeypatch, tmp_path):
    _src, copy = _original_and_copy(tmp_path)
    ctrl = _opened(monkeypatch, copy)
    assert ctrl.targeting_window._state["experiment_name"] == "Doxo (Doxo.rexp - Copy)"


def test_opening_the_original_titles_it_with_its_name_alone(monkeypatch, tmp_path):
    """The control: the twelve real experiments all have name == folder, so their titles keep."""
    src, _copy = _original_and_copy(tmp_path)
    ctrl = _opened(monkeypatch, src)
    assert ctrl.targeting_window._state["experiment_name"] == "Doxo"


def _suggestion(monkeypatch, ctrl):
    from raman.app import dialogs
    asked = {}

    def _get_save_file(*_a, **k):
        asked["name"] = k.get("name")
        return ""                                   # the operator cancels; only the offer matters
    monkeypatch.setattr(dialogs, "get_save_file", _get_save_file)
    _h.TestSaveAsRoundTrip._menu(monkeypatch, ctrl)["Save As"].handler()
    return asked["name"]


def test_save_as_offers_the_open_folders_own_name_for_a_hand_copy(monkeypatch, tmp_path):
    """Offering the stored name offered the ORIGINAL's folder, and accepting it beside the original
    was refused with "already contains an experiment. Open it instead"."""
    _src, copy = _original_and_copy(tmp_path)
    assert _suggestion(monkeypatch, _opened(monkeypatch, copy)) == "Doxo.rexp - Copy.rexp"


def test_save_as_offers_the_same_name_as_before_for_an_original(monkeypatch, tmp_path):
    src, _copy = _original_and_copy(tmp_path)
    assert _suggestion(monkeypatch, _opened(monkeypatch, src)) == "Doxo.rexp"
