"""The permanent "This Image Is" control is the way out of a wrong answer, so it has to WORK from the
state the app itself steers the operator into — and it must never report something the save will not do.

SECOND OPERATOR REPORT, 2026-09-28, on the build that added the question. Four things were measured on
the real windows, and each has a test here:

1. **The control could not show "nothing chosen" once anything had been ticked.** Its ``QButtonGroup`` was
   exclusive, and an exclusive group ignores ``setChecked(False)`` on the member that is ticked — that is
   its job. So after a cancelled question the control read "One Already-Cropped Well" while the recorded
   answer was UNANSWERED and every Save was refusing: the surface the refusal points at was the one
   surface that could not be trusted.
2. **Pressing the option the refusal names did nothing.** Qt emits no ``toggled`` when an already-ticked
   option is pressed, and the handler additionally returned early when the answer asked for equalled the
   one recorded — even when the thing that was MISSING (the well) was still missing. The only escape was
   to tick the WRONG option first, which rewrote the experiment's remembered answer on the way past,
   with the operator's work unsaved throughout.
3. **A well's saved session was replaced with no confirmation.** A second tiff loaded into a well that
   already held one was filed straight over it — image, cells and blanks — because the confirmation
   ``image_layout.replacing_image_question`` exists for was reachable only from a route that carries an
   explicit well id, and the route an operator takes carries none (the well is already aimed at).
4. **A restored answer did not reach the control.** Reopening a well filed as one already-cropped well
   left the control reading whatever was ticked last.

Driven through the same REAL rig as ``test_floppy_saves_the_experiment`` — a real ``TargetingWindow``
built offscreen, the real experiment controller, the real session writer. The dialog itself is replaced
per test where its ANSWER is the input; the widget, the handler and the recording are the real ones.
"""
import numpy as np
import pytest
import tifffile

from raman.app import floppy_save
from raman.app.test_floppy_saves_the_experiment import (_bundle, _open, _wait_for_session_save,  # noqa: F401
                                                        _app, rig)
from raman.session import image_layout as _il


def _cropped_well(path, hw=(700, 700)):
    """One already-cropped well image, its own whole file — deliberately not the shape of any region of
    the rig's slide, so nothing about it could be mistaken for a crop of one."""
    h, w = hw
    img = np.full((h, w), 2000, dtype=np.uint16)
    yy, xx = np.mgrid[0:h, 0:w]
    img[(yy - h / 2) ** 2 + (xx - w / 2) ** 2 < (0.44 * min(h, w)) ** 2] = 30000
    tifffile.imwrite(str(path), img)
    return str(path)


def _load(rig, path):
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(path))


def _ticked(rig):
    return {k: b.isChecked() for k, b in rig.tw._image_layout_buttons.items()}


def _work(st, blanks=10, first=1):
    st["mosaic_cells"] = [{"id": 1, "x": 350.0, "y": 350.0, "area_px": 100,
                           "outline": [[345, 345], [355, 345], [355, 355], [345, 355]]}]
    st["blank_px"] = [[10.0 + 5 * k, 12.0] for k in range(blanks)]
    st["blank_ids"] = [first + k for k in range(blanks)]
    st["blank_seq"] = first + blanks - 1


# --------------------------------------------------------------------------------------------------
# 1. The control can report "nothing chosen" — after something has been chosen
# --------------------------------------------------------------------------------------------------

def test_the_control_goes_back_to_neither_option_when_the_question_is_left_unanswered(rig, tmp_path):
    """The reproduction, reduced: tick an answer, then record UNANSWERED (what a cancelled question
    leaves), and ask the control what it says.

    RED before the fix with ``ticked == {'one_well': True, 'slide': False}``: an exclusive QButtonGroup
    refuses to release its checked member, so the control claimed an answer the app did not hold."""
    _open(rig, "B5")
    _load(rig, _cropped_well(tmp_path / "answered.tif"))
    rig.tw._apply_image_layout_answer(_il.ONE_WELL, None)
    assert _ticked(rig) == {_il.ONE_WELL: True, _il.SLIDE: False}

    _il.record_answer(rig.st, _il.UNANSWERED)
    rig.tw._sync_image_layout_row()
    assert _ticked(rig) == {_il.ONE_WELL: False, _il.SLIDE: False}, (
        "the control still claims an answer the app does not hold — this is the state a cancelled "
        "question leaves, and the state every Save then refuses in")


def test_the_control_is_wired_to_the_press_and_not_only_to_the_state_change():
    """Static proof of the mechanism, because the failure was a signal that never fired.

    ``clicked`` fires on every press, ticked or not; ``toggled`` does not fire at all when an
    already-ticked radio is pressed, which is exactly the gesture the app's own refusal asks for."""
    import inspect
    from raman.targeting import targeting_window
    src = inspect.getsource(targeting_window.TargetingWindow._build_image_layout_row)
    assert "clicked.connect" in src, "the answer must be re-assertable by pressing the option again"
    assert "toggled.connect" not in src, (
        "wiring the answer to `toggled` as well would double-handle one mouse press — and `toggled` "
        "alone is what made the re-press unreachable")
    assert "setExclusive(False)" in src, (
        "an exclusive group cannot show 'nothing chosen'; `_sync_image_layout_row` enforces the one-of "
        "rule instead")


# --------------------------------------------------------------------------------------------------
# 2. Pressing the option the refusal names supplies the missing fact
# --------------------------------------------------------------------------------------------------

def test_pressing_the_answer_already_in_force_still_asks_for_the_well_it_is_missing(rig, tmp_path,
                                                                                   monkeypatch):
    """The refusal says "Choose in Load Bright Field Image ▸ This Image Is". That control already shows
    One Already-Cropped Well, because the experiment's remembered answer was applied. Pressing it must
    ask the one thing that is missing — WHICH well — rather than deciding nothing has changed.

    RED before the fix: no dialog was put, the aim stayed None, and ``classify`` stayed
    ``unfiled: no well open`` however many times the option was pressed."""
    from raman.app import image_layout_dialog as _ild
    _load(rig, _cropped_well(tmp_path / "no well open.tif"))
    rig.ctrl.release_well()
    _il.record_answer(rig.st, _il.ONE_WELL)             # as the remembered answer leaves it
    rig.tw._sync_image_layout_row()
    assert _il.aimed_at_a_well(rig.st, rig.exp) is None
    assert floppy_save.classify(rig.st, rig.exp) == floppy_save.UNFILED_NO_WELL

    asked = []
    monkeypatch.setattr(_ild, "ask_layout",
                        lambda *a, **k: (asked.append(k.get("preset")), (_il.ONE_WELL, "C3"))[1])
    rig.tw._image_layout_buttons[_il.ONE_WELL].click()

    assert asked == [_il.ONE_WELL], "the press must put the question, preset to the answer in force"
    assert _il.aimed_at_a_well(rig.st, rig.exp) == "C3"
    assert floppy_save.classify(rig.st, rig.exp) == floppy_save.WELL


def test_pressing_the_answer_already_in_force_asks_nothing_when_nothing_is_missing(rig, tmp_path,
                                                                                  monkeypatch):
    """The control's other half: with the well already settled, a re-press is a no-op that asks nothing.
    Without this, the fix above would be a dialog on every stray click."""
    from raman.app import image_layout_dialog as _ild
    _open(rig, "B5")
    _load(rig, _cropped_well(tmp_path / "well open.tif"))
    rig.tw._apply_image_layout_answer(_il.ONE_WELL, None)
    monkeypatch.setattr(_ild, "ask_layout",
                        lambda *a, **k: pytest.fail("nothing was missing, so nothing may be asked"))
    rig.tw._image_layout_buttons[_il.ONE_WELL].click()
    assert _il.answer_in(rig.st) == _il.ONE_WELL
    assert _ticked(rig) == {_il.ONE_WELL: True, _il.SLIDE: False}


# --------------------------------------------------------------------------------------------------
# 3. A well's saved session is never replaced without being asked about, by name
# --------------------------------------------------------------------------------------------------

def test_a_second_image_over_a_filled_well_is_confirmed_by_name_and_declining_protects_it(rig, tmp_path,
                                                                                          monkeypatch):
    """The route that carries no well id: the answer came from the experiment's memory, the save is
    already aimed at the open well, and the image on screen is not the one that well's bundle holds.

    RED before the fix: nothing was asked, the aim stayed on B5, and the next Save rewrote its bundle."""
    from raman.app import dialogs
    _open(rig, "B5")
    _load(rig, _cropped_well(tmp_path / "first.tif"))
    rig.tw._apply_image_layout_answer(_il.ONE_WELL, None)
    _work(rig.st)
    rig.floppy()
    _wait_for_session_save(rig.st)
    assert floppy_save.classify(rig.st, rig.exp) == floppy_save.WELL

    _load(rig, _cropped_well(tmp_path / "second.tif", hw=(640, 640)))
    asked = []
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: (asked.append(str(a[1])), False)[1])
    rig.tw._apply_image_layout_answer(_il.ONE_WELL, None, remember=False)

    assert len(asked) == 1 and "B5.zip" in asked[0], (
        f"the confirmation must name the file being replaced; asked={asked}")
    assert _il.aimed_at_a_well(rig.st, rig.exp) is None, (
        "declining must leave the save aimed at no well, so nothing can overwrite it")
    assert floppy_save.classify(rig.st, rig.exp) == floppy_save.UNFILED_NO_WELL


def test_re_saving_the_well_whose_own_image_is_on_screen_is_not_confirmed(rig, tmp_path, monkeypatch):
    """The control test, and the one that stops the fix above becoming a nag: an operator re-saving the
    well they opened, with that well's own image on screen, is asked nothing. That has always been
    allowed and is the common case."""
    from raman.app import dialogs
    _open(rig, "B5")
    _load(rig, _cropped_well(tmp_path / "its own image.tif"))
    rig.tw._apply_image_layout_answer(_il.ONE_WELL, None)
    _work(rig.st)
    rig.floppy()
    _wait_for_session_save(rig.st)

    monkeypatch.setattr(dialogs, "confirm",
                        lambda *a, **k: pytest.fail(f"re-saving the open well asked: {a[1:2]}"))
    rig.tw._apply_image_layout_answer(_il.ONE_WELL, None, remember=False)
    assert _il.aimed_at_a_well(rig.st, rig.exp) == "B5"


# --------------------------------------------------------------------------------------------------
# 4. A remembered answer is not applied where it cannot be acted on, or where it contradicts
# --------------------------------------------------------------------------------------------------

def test_a_remembered_one_well_answer_with_no_well_open_is_asked_about(rig, tmp_path):
    _load(rig, _cropped_well(tmp_path / "remembered.tif"))
    rig.ctrl.release_well()
    assert rig.tw._remembered_must_be_asked_again(_il.ONE_WELL, rig.exp) is True


def test_a_remembered_slide_answer_over_the_well_just_opened_is_asked_about(rig, tmp_path):
    """The slide operator's mirror of Herb's bug: in a slide experiment, opening an EMPTY well and
    loading one already-cropped well image into it. The remembered "a slide" answer would release the
    well and write the image as another slide of the experiment — his two reported status lines,
    word for word, for a different operator."""
    _open(rig, "D6")
    _load(rig, _cropped_well(tmp_path / "cropped in a slide experiment.tif"))
    assert floppy_save.looks_like_the_open_well(rig.st, rig.exp, rig.st.get("bf_img")) is True, (
        "if this is not True the two no longer disagree here and the assertion below proves nothing")
    assert rig.tw._remembered_must_be_asked_again(_il.SLIDE, rig.exp) is True


def test_a_remembered_answer_that_can_be_acted_on_is_applied_without_a_question(rig, tmp_path):
    """The control for both of the above: "asked once per experiment" must still hold on the ordinary
    routes, or the fix has replaced a silent guess with a modal on every tiff.

    Two ordinary routes, one per answer. One already-cropped well with the well open and the save aimed
    at it: nothing is missing. A slide with no well aimed at it — the slide operator's own route, the
    whole slide on screen — where the two never disagree, so there is nothing to notice."""
    _open(rig, "B5")
    _load(rig, _cropped_well(tmp_path / "ordinary.tif"))
    assert rig.tw._remembered_must_be_asked_again(_il.ONE_WELL, rig.exp) is False
    rig.ctrl.release_well()
    assert rig.tw._remembered_must_be_asked_again(_il.SLIDE, rig.exp) is False


# --------------------------------------------------------------------------------------------------
# 5. Every route that changes the recorded answer re-states the control
# --------------------------------------------------------------------------------------------------

def test_a_restored_answer_reaches_the_control(rig, tmp_path):
    """RED before the fix: ``_restore_image_layout`` put the bundle's answer into the state and left the
    control reading whatever was ticked last, so the recovery surface disagreed with the save."""
    _load(rig, _cropped_well(tmp_path / "restored.tif"))
    rig.tw._apply_image_layout_answer(_il.SLIDE, None)
    assert _ticked(rig) == {_il.ONE_WELL: False, _il.SLIDE: True}
    rig.tw._restore_image_layout({"image_layout": _il.ONE_WELL})
    assert _il.answer_in(rig.st) == _il.ONE_WELL
    assert _ticked(rig) == {_il.ONE_WELL: True, _il.SLIDE: False}


def test_a_new_bright_field_blanks_the_control_with_the_answer(rig, tmp_path):
    """RED before the fix: a load that asks nothing (no experiment on the bus) left the PREVIOUS image's
    tick standing over a recorded answer of None."""
    _load(rig, _cropped_well(tmp_path / "first image.tif"))
    rig.tw._apply_image_layout_answer(_il.SLIDE, None)
    assert _ticked(rig) == {_il.ONE_WELL: False, _il.SLIDE: True}
    _load(rig, _cropped_well(tmp_path / "next image.tif", hw=(640, 640)))
    assert _il.answer_in(rig.st) is None
    assert _ticked(rig) == {_il.ONE_WELL: False, _il.SLIDE: False}


def test_a_new_bright_field_arrives_with_no_blanks_on_it(rig, tmp_path):
    """The blanks were the one image-specific key ``_apply_bf_loaded`` did not clear, and they are
    quantitative: a blank is where a background spectrum is acquired, so a spot carried over from the
    previous image measures "background" at a coordinate that means nothing on this one — plausibly on a
    cell — and the exported WITec point list carries it. The monotonic id counter deliberately SURVIVES,
    so a blank placed after the load cannot reuse an already-exported ``blank_NNN`` name."""
    _load(rig, _cropped_well(tmp_path / "with blanks.tif"))
    _work(rig.st)
    assert len(rig.st.get("blank_px")) == 10 and rig.st.get("blank_seq") == 10
    _load(rig, _cropped_well(tmp_path / "without blanks.tif", hw=(640, 640)))
    assert list(rig.st.get("blank_px") or []) == []
    assert list(rig.st.get("blank_ids") or []) == []
    assert rig.st.get("blank_seq") == 10, "the high-water mark must survive, or ids collide on re-export"
