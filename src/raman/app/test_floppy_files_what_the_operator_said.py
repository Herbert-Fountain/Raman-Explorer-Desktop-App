"""The floppy files the image the way the OPERATOR SAID, and refuses to guess when nobody said.

OPERATOR REPORT 2026-09-28 (Herb). One already-cropped well image, loaded into an experiment with well
B5 selected, segmented, ten blanks placed, Save pressed. The app filed it as an unfiled SLIDE, logged
"it is not filed under a well yet", and released B5 — so opening B5 afterwards showed no bright field.

The fix is Herb's own: ask whether the image is one already-cropped well or a slide holding several
coverslips, record the answer, and read the answer instead of deducing the same thing from
``active_well_id``, ``session_path``, ``_session_bf_path`` and ``slide_regions``.

**The ordering inside :func:`~raman.app.floppy_save.classify` is the whole correctness argument**, and
it is the thing to mutation-prove. The answer is consulted BEFORE ``_is_the_open_well``, because a
genuine 18-well slide loaded into an opened EMPTY well satisfies that function's last branch — no crop
roi, no bundle on disk, and no ``slide_regions`` until Find Wells has run — so consulting the answer
afterwards would file a whole slide as one well. That is the exact mirror of Herb's bug, and asking
rather than inferring is only an improvement if the answer wins.

Driven through the same REAL rig as ``test_floppy_saves_the_experiment``: a real ``TargetingWindow``
built offscreen, the real experiment controller, the real session writer, a real experiment folder.
Every question the dialogs module can put to the operator still fails these tests — the floppy never
asks; the LOAD asks, which is a different control.
"""
import os

import numpy as np
import pytest
import tifffile

from raman.app import floppy_save
from raman.app.test_floppy_saves_the_experiment import (_bundle, _open, _wait_for_session_save,  # noqa: F401
                                                        _app, rig)
from raman.session import experiment_store as _store
from raman.session import image_layout as _il


def _cropped_well(path, hw=(700, 700)):
    """One already-cropped well image: a bright disc on a dark field, its own whole file. Deliberately
    NOT the shape of any region of the rig's slide, so nothing about it could be mistaken for a crop."""
    h, w = hw
    img = np.full((h, w), 2000, dtype=np.uint16)
    yy, xx = np.mgrid[0:h, 0:w]
    img[(yy - h / 2) ** 2 + (xx - w / 2) ** 2 < (0.44 * min(h, w)) ** 2] = 30000
    rng = np.random.default_rng(1)
    img[rng.integers(0, h, 800), rng.integers(0, w, 800)] = 9000
    tifffile.imwrite(str(path), img)
    return str(path)


def _work_on_screen(st):
    """What Herb had done before pressing Save: one segmented cell and ten blanks."""
    st["mosaic_cells"] = [{"id": 1, "x": 350.0, "y": 350.0, "area_px": 100,
                           "outline": [[345, 345], [355, 345], [355, 355], [345, 355]]}]
    st["blank_px"] = [[10.0 + 5 * k, 12.0] for k in range(10)]
    st["blank_ids"] = [f"blank_{k + 1:03d}" for k in range(10)]
    st["blank_seq"] = 10


def _herbs_sequence(rig, tmp_path, answer, well="B5"):
    """Herb's exact sequence up to the press: select the well, add an already-cropped bright field,
    answer the question, segment, place ten blanks."""
    _open(rig, well)
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_cropped_well(tmp_path / f"{well} cropped 10x.tif")))
    if answer is not None:
        _il.record_answer(rig.st, answer)
    _work_on_screen(rig.st)


def _slides_dir(rig):
    where = os.path.join(rig.folder, _store.SLIDES_DIR)
    return sorted(os.listdir(where)) if os.path.isdir(where) else []


def _wells_dir(rig):
    where = os.path.join(rig.folder, _store.WELLS_DIR)
    return sorted(os.listdir(where)) if os.path.isdir(where) else []


# --- one already-cropped well ------------------------------------------------------------------

def test_an_image_said_to_be_one_well_is_filed_under_the_open_well(rig, tmp_path):
    _herbs_sequence(rig, tmp_path, _il.ONE_WELL)
    assert floppy_save.classify(rig.st, rig.exp) == floppy_save.WELL
    rig.logs.clear()
    assert rig.floppy() == floppy_save.WELL
    _wait_for_session_save(rig.st)
    assert os.path.isfile(_bundle(rig, "B5")), "the well's bundle was not written"
    assert _slides_dir(rig) == [], "it was also filed as a slide of the experiment"
    assert rig.exp.active_well_id == "B5", "the well was released, so it is empty when he comes back"


def test_the_work_on_screen_goes_into_the_well_with_the_image(rig, tmp_path):
    """What unblocks him: the segmentation and the ten blanks are IN the bundle, so filing the image
    under the well does not mean doing either again."""
    import json
    import zipfile
    _herbs_sequence(rig, tmp_path, _il.ONE_WELL)
    rig.floppy()
    _wait_for_session_save(rig.st)
    with zipfile.ZipFile(_bundle(rig, "B5")) as z:
        man = json.loads(z.read("manifest.json"))
        names = set(z.namelist())
        blanks = json.loads(z.read("blank_px.json"))
    spots = blanks.get("blanks") if isinstance(blanks, dict) else blanks
    assert len(spots or []) == 10, f"the ten blanks did not go with the image: {blanks!r}"
    assert man.get("image_layout") == _il.ONE_WELL, "the bundle does not record what it is"
    assert "mosaic_cells.csv" in names, "the segmentation did not go with the image"


def test_an_answer_of_one_well_with_no_well_open_files_nothing_and_says_which_fact_is_missing(rig, tmp_path):
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_cropped_well(tmp_path / "loose well.tif")))
    _il.record_answer(rig.st, _il.ONE_WELL)
    _work_on_screen(rig.st)
    assert floppy_save.classify(rig.st, rig.exp) == floppy_save.UNFILED_NO_WELL
    rig.logs.clear()
    assert rig.floppy() == floppy_save.UNFILED_NO_WELL
    assert _wells_dir(rig) == [] and _slides_dir(rig) == [], "something was filed anyway"
    said = " ".join(m for m, _c in rig.logs)
    assert "no well" in said.lower() and "This Image Is" in said, said


def test_a_measured_well_is_never_overwritten_by_an_answer(rig, tmp_path, monkeypatch):
    _herbs_sequence(rig, tmp_path, _il.ONE_WELL)
    monkeypatch.setattr(_store, "bundle_has_spectra", lambda _p: True)
    os.makedirs(os.path.join(rig.folder, _store.WELLS_DIR), exist_ok=True)
    open(_bundle(rig, "B5"), "wb").close()
    rig.logs.clear()
    assert rig.floppy() == floppy_save.WELL_HOLDS_RAMAN
    said = " ".join(m for m, _c in rig.logs)
    assert "Raman" in said and "B5" in said, said
    assert os.path.getsize(_bundle(rig, "B5")) == 0, "the measured well was overwritten"


def test_re_saving_the_measured_well_you_opened_yourself_is_still_allowed(rig, tmp_path, monkeypatch):
    """The other half of the refusal's guard, and the case that makes it a guard rather than a wall.

    Filing one already-cropped well records ONE_WELL in that bundle, so re-opening it restores that
    answer — and by then the well may hold Raman. Re-saving your own open, measured well has always
    been allowed (``test_a_well_saved_with_measurements_reads_as_acquired``), and the answer must not
    take that away: the refusal fires only when the ANSWER is what put the press on the well path, not
    when ``_is_the_open_well`` already held."""
    _herbs_sequence(rig, tmp_path, _il.ONE_WELL)
    rig.floppy()
    _wait_for_session_save(rig.st)
    assert floppy_save._is_the_open_well(rig.st, rig.exp, rig.st.get("bf_img")) is True, (
        "control: the bundle the save just wrote is the open well's own image")
    monkeypatch.setattr(_store, "bundle_has_spectra", lambda _p: True)
    rig.logs.clear()
    assert rig.floppy() == floppy_save.WELL, [m for m, _c in rig.logs]


# --- a slide stays a slide, and wins over the empty-well branch ---------------------------------

def test_a_slide_said_to_be_a_slide_is_not_filed_as_the_empty_well_it_was_opened_in(rig, tmp_path):
    """THE MIRROR BUG. The rig's slide is already on screen; opening an empty well aims the save at
    that well's bundle and leaves the slide loaded. ``_is_the_open_well``'s last branch says True for
    exactly this state (no roi, no bundle, no regions yet), so an answer consulted AFTER it would file
    the whole slide as one well."""
    rig.st["slide_regions"] = {}
    rig.st["slide_region_wells"] = {}
    _open(rig, "B5")
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(rig.bf_path))
    assert floppy_save._is_the_open_well(rig.st, rig.exp, rig.st.get("bf_img")) is True, (
        "the state this test is about no longer exists; re-derive it before trusting the assertion below")
    _il.record_answer(rig.st, _il.SLIDE)
    assert floppy_save.classify(rig.st, rig.exp) == floppy_save.UNFILED, (
        "a whole slide was filed as one well because the answer was consulted too late")


def test_a_slide_whose_wells_are_named_and_said_to_be_a_slide_is_still_a_slide(rig):
    _il.record_answer(rig.st, _il.SLIDE)
    assert floppy_save.classify(rig.st, rig.exp) == floppy_save.SLIDE


# --- the question put, and not answered --------------------------------------------------------

def test_the_question_put_and_not_answered_files_nothing_and_will_not_guess(rig, tmp_path):
    _herbs_sequence(rig, tmp_path, _il.UNANSWERED)
    assert floppy_save.classify(rig.st, rig.exp) == floppy_save.UNANSWERED
    rig.logs.clear()
    assert rig.floppy() == floppy_save.UNANSWERED
    assert _wells_dir(rig) == [], "a well was filed on a guess"
    assert _slides_dir(rig) == [], "a slide was written on a guess"
    said = " ".join(m for m, _c in rig.logs)
    assert "will not guess" in said and "This Image Is" in said, said
    assert rig.st.get("_dirty") is True, "the title does not still read Unsaved changes"


def test_the_index_is_still_written_when_nothing_could_be_filed(rig, tmp_path):
    """A refusal to file is not a refusal to save: the experiment index still lands, so nothing the
    operator did outside the image is lost while they answer the question."""
    _herbs_sequence(rig, tmp_path, _il.UNANSWERED)
    os.remove(_store.index_path(rig.folder))
    rig.floppy()
    assert os.path.isfile(_store.index_path(rig.folder))


# --- nothing already saved is reinterpreted ----------------------------------------------------

def test_an_image_nobody_answered_for_classifies_exactly_as_it_did_before(rig, tmp_path):
    """Requirement 7, on both of today's outcomes: with no answer recorded, the chain is the one that
    shipped. Every experiment that exists now is in this state."""
    _il.record_answer(rig.st, None)
    assert floppy_save.classify(rig.st, rig.exp) == floppy_save.SLIDE     # the rig's named slide
    _herbs_sequence(rig, tmp_path, None)
    assert floppy_save.classify(rig.st, rig.exp) == floppy_save.WELL      # the empty-well branch


def test_a_new_bright_field_does_not_inherit_the_previous_image_s_answer(rig, tmp_path):
    _il.record_answer(rig.st, _il.SLIDE)
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_cropped_well(tmp_path / "next.tif")))
    assert _il.answer_in(rig.st) is None, "the load carried the previous image's answer over"


@pytest.mark.parametrize("answer", (_il.ONE_WELL, _il.SLIDE, _il.UNANSWERED, None))
def test_no_answer_makes_the_floppy_ask_the_operator_anything(rig, tmp_path, answer):
    """The 2026-09-22 law, re-asserted for every new branch: the floppy never asks and never guesses.
    ``rig`` fails the test on any question the dialogs module can put."""
    _herbs_sequence(rig, tmp_path, answer)
    rig.floppy()
    _wait_for_session_save(rig.st)
