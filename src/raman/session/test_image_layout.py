"""The answer to "is this image one already-cropped well, or a slide?" is RECORDED, per image and per
experiment, and the two records have different lifetimes.

Against the REAL :class:`~raman.core.app_state.AppState`, not a plain dict, because the routing table is
half of what is being asserted: the key has to be routed under ``"image"`` (so a well swap clears it)
and in ``SAVABLE_KEYS`` (so it round-trips and marks the session dirty), and a routed field set to None
is present-and-None rather than absent — the trap ``feedback_test_state_against_real_appstate`` records.
"""
import json
import os

import pytest

from raman.core import app_state as _as
from raman.session import experiment as _exp_mod
from raman.session import experiment_store as _store
from raman.session import image_layout as _il


@pytest.fixture
def state():
    return _as.AppState()


@pytest.fixture
def exp(tmp_path):
    folder = tmp_path / "Doxo.rexp"
    folder.mkdir()
    e = _exp_mod.new_experiment(name="Doxo")
    e.folder = str(folder)
    _store.write_index(e)
    return e


# --- the per-image record ----------------------------------------------------------------------

def test_an_image_starts_with_no_answer_and_that_is_not_an_answer(state):
    assert _il.answer_in(state) is None
    assert not _il.is_one_well(state) and not _il.is_slide(state)


@pytest.mark.parametrize("answer", _il.VALUES)
def test_every_legitimate_answer_round_trips_through_the_state(state, answer):
    _il.record_answer(state, answer)
    assert _il.answer_in(state) == answer


def test_junk_is_read_as_no_answer_rather_than_raised(state):
    _il.record_answer(state, "whole slide, probably")
    assert _il.answer_in(state) is None


def test_a_new_bright_field_forgets_the_previous_image_s_answer(state):
    _il.record_answer(state, _il.SLIDE)
    _il.forget_for_new_image(state)
    assert _il.answer_in(state) is None


def test_the_key_is_routed_under_image_so_a_well_swap_clears_it(state):
    assert _as.AppState._ROUTED.get(_il.STATE_KEY) == "image"
    _il.record_answer(state, _il.SLIDE)
    _as.reset_well_state(state)
    assert _il.answer_in(state) is None, "a well swap carried the previous image's answer over"


def test_answering_marks_the_session_dirty(state):
    marks = []
    state._dirty_cb = marks.append
    _il.record_answer(state, _il.ONE_WELL)
    assert _il.STATE_KEY in _as.SAVABLE_KEYS and marks, "answering did not mark the session dirty"


# --- the per-experiment record -----------------------------------------------------------------

def test_a_fresh_experiment_remembers_nothing(exp):
    assert _il.default_for(exp) is None


@pytest.mark.parametrize("answer", _il.ANSWERS)
def test_an_answer_is_remembered_for_the_next_tiff_of_the_same_experiment(exp, answer):
    assert _il.remember_default(exp, answer) is True
    assert _il.default_for(exp) == answer
    assert os.path.isfile(os.path.join(str(exp.folder), _il.RECORD_NAME))


def test_could_not_answer_is_never_remembered_as_a_standing_instruction(exp):
    assert _il.remember_default(exp, _il.UNANSWERED) is False
    assert _il.default_for(exp) is None


def test_a_corrupt_record_is_read_as_nothing_remembered(exp):
    with open(os.path.join(str(exp.folder), _il.RECORD_NAME), "w", encoding="utf-8") as fh:
        fh.write("{not json")
    assert _il.default_for(exp) is None


def test_a_record_holding_could_not_answer_is_read_as_nothing_remembered(exp):
    """Hand-written, or written by a build that remembered the wrong thing: "the question was put and
    could not be answered" is a fact about one load and must never come back as this experiment's
    standing answer, so :func:`default_for` filters it even when it is in the file."""
    with open(os.path.join(str(exp.folder), _il.RECORD_NAME), "w", encoding="utf-8") as fh:
        json.dump({"answer": _il.UNANSWERED}, fh)
    assert _il.default_for(exp) is None


def test_a_record_naming_something_else_is_read_as_nothing_remembered(exp):
    with open(os.path.join(str(exp.folder), _il.RECORD_NAME), "w", encoding="utf-8") as fh:
        json.dump({"answer": "eighteen wells"}, fh)
    assert _il.default_for(exp) is None


# --- filing the image under a well -------------------------------------------------------------

def test_aiming_at_a_well_makes_it_active_and_points_the_save_at_its_bundle(state, exp):
    bundle = _il.aim_at_well(state, exp, "B5")
    assert exp.active_well_id == "B5"
    assert bundle == _store.bundle_path_for(exp, "B5")
    assert _il.aimed_at_a_well(state, exp) == "B5"


def test_an_image_whose_save_is_not_aimed_at_the_active_well_is_not_filed_under_it(state, exp):
    _il.aim_at_well(state, exp, "B5")
    state["session_path"] = os.path.join(str(exp.folder), "somewhere else.zip")
    assert _il.aimed_at_a_well(state, exp) is None


def test_no_active_well_means_no_well_to_file_under(state, exp):
    assert _il.aimed_at_a_well(state, exp) is None


def test_a_well_holding_raman_refuses_to_be_overwritten(exp, monkeypatch):
    os.makedirs(os.path.join(str(exp.folder), _store.WELLS_DIR), exist_ok=True)
    open(_store.bundle_path_for(exp, "B5"), "wb").close()
    monkeypatch.setattr(_store, "bundle_has_spectra", lambda _p: True)
    why = _il.measured_well_refusal(exp, "B5")
    assert why and "B5" in why and "Raman" in why


def test_a_well_whose_bundle_cannot_be_probed_is_not_declared_empty(exp, monkeypatch):
    os.makedirs(os.path.join(str(exp.folder), _store.WELLS_DIR), exist_ok=True)
    open(_store.bundle_path_for(exp, "B5"), "wb").close()
    monkeypatch.setattr(_store, "bundle_has_spectra", lambda _p: None)
    assert _il.measured_well_refusal(exp, "B5") is None


def test_an_empty_well_is_filed_without_a_refusal_or_a_question(exp):
    assert _il.measured_well_refusal(exp, "B5") is None
    assert _il.replacing_image_question(exp, "B5") is None


def test_replacing_a_well_s_own_saved_session_is_confirmed_by_name(exp):
    os.makedirs(os.path.join(str(exp.folder), _store.WELLS_DIR), exist_ok=True)
    open(_store.bundle_path_for(exp, "B5"), "wb").close()
    ask = _il.replacing_image_question(exp, "B5")
    assert ask and "B5.zip" in ask


# --- what the operator reads -------------------------------------------------------------------

def test_the_applied_line_names_the_well_and_points_at_no_removed_control():
    """The line used to end "Change it in Load Bright Field Image ▸ This Image Is". That row is not shown
    since 2026-10-16 (every image is one well), and it never could change a well already filed — so no
    line may send the operator to it."""
    line = _il.applied_line(_il.ONE_WELL, "B5")
    assert "B5" in line
    for answer in (_il.ONE_WELL, _il.SLIDE, _il.UNANSWERED):
        assert "This Image Is" not in _il.applied_line(answer, "B5"), answer


def test_an_unfiled_image_is_told_the_control_that_files_it(monkeypatch):
    """With slides not offered, "not filed" can only mean no WELL was chosen, and Find Well Outline is
    the control that asks it (it re-asks whenever the image is unfiled in an experiment)."""
    monkeypatch.setattr(_il, "SLIDE_IS_OFFERED", False)
    line = _il.applied_line(_il.UNANSWERED)
    assert "Find Well Outline" in line and "slide" not in line.lower(), line


def test_the_unanswered_line_says_the_app_will_not_guess():
    assert "will not guess" in _il.applied_line(_il.UNANSWERED)


def test_withdrawing_the_aim_leaves_the_well_open_and_the_save_pointed_nowhere(exp):
    """Declining to overwrite a well's saved session withdraws the SAVE'S AIM, not the well.

    Something has to give when the operator says "one already-cropped well" and then refuses to replace
    what that well already holds, and it is the aim: the well keeps every byte it had, the next press is
    refused out loud with the missing fact named, and nothing is written that a later answer would have
    to undo. ``active_well_id`` is what the plate and the window title mean by "the well you are working
    in" and the operator did not leave it, so it is deliberately untouched."""
    os.makedirs(os.path.join(str(exp.folder), _store.WELLS_DIR), exist_ok=True)
    state = {}
    _il.aim_at_well(state, exp, "B5")
    assert _il.aimed_at_a_well(state, exp) == "B5"
    assert _il.stop_aiming_at_the_well(state, exp) is None
    assert _il.aimed_at_a_well(state, exp) is None
    assert exp.active_well_id == "B5", "the well the operator is working in is not taken away from them"
