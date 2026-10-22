"""The image-layout dialog's well picker starts with NOTHING chosen (Herb, 2026-10-02: always ask, no preset).

It used to start on its first item, A1, and later on the plate's selected well. An OK pressed without
reading then filed the image under A1 — or, in the offer to create an experiment, under the well the
operator had just CLICKED, which is exactly the well the image on screen is not. These pin the picker as
the operator meets it: unchosen, OK out of reach under One Already-Cropped Well until a well is picked, and
"no well" read back as no well.
"""
import pytest
from qtpy.QtWidgets import QApplication

from raman.app import image_layout_dialog as _ild
from raman.session import image_layout as _il

_WELLS = ("A1", "A2", "B3", "C3")


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _dialog(**kw):
    return _ild.dialog_class()(None, wells=_WELLS, **kw)


def test_the_picker_starts_with_no_well_chosen(_app):
    dlg = _dialog()
    combo = dlg._well_combo
    assert combo.currentIndex() == -1 and combo.currentText() == "", (
        f"a well was pre-picked: {combo.currentText()!r}")


def test_one_well_with_no_well_picked_cannot_be_accepted(_app):
    dlg = _dialog()
    dlg._buttons[_il.ONE_WELL].setChecked(True)
    assert not dlg._ok.isEnabled(), "OK accepts One Already-Cropped Well with no well picked"
    assert dlg.chosen() == (_il.ONE_WELL, None)
    dlg._well_combo.setCurrentIndex(dlg._well_combo.findText("B3"))
    assert dlg._ok.isEnabled() and dlg.chosen() == (_il.ONE_WELL, "B3")


def test_a_preset_answer_still_waits_for_the_well(_app):
    """The remembered answer may be preset (the operator already said "one well"); the WELL never is."""
    dlg = _dialog(preset=_il.ONE_WELL)
    assert dlg._buttons[_il.ONE_WELL].isChecked() and dlg._well_combo.currentIndex() == -1
    assert not dlg._ok.isEnabled()


def test_a_slide_needs_no_well(_app, monkeypatch):
    """Behind the flag: the slide answer is not offered since 2026-10-16, but the capability is kept for
    the sessions that recorded one, so it is still pinned with the flag on."""
    monkeypatch.setattr(_il, "SLIDE_IS_OFFERED", True)
    dlg = _dialog()
    dlg._buttons[_il.SLIDE].setChecked(True)
    assert dlg._ok.isEnabled() and dlg.chosen() == (_il.SLIDE, None)


def test_with_slides_not_offered_the_box_asks_only_the_well(_app, monkeypatch):
    """Herb, 2026-10-16: "Images moving forwards will always be a single cropped well". The box offers
    no slide answer at all, shows no one-option radio button, and is a well picker — whose well is
    STILL never pre-picked (2026-10-02), so OK waits for one."""
    monkeypatch.setattr(_il, "SLIDE_IS_OFFERED", False)
    dlg = _dialog()
    assert _il.SLIDE not in dlg._buttons, "a slide answer is still offered"
    assert dlg._buttons[_il.ONE_WELL].isHidden(), "a radio button with one option is on screen"
    assert dlg._well_combo.currentIndex() == -1, "a well was pre-picked"
    assert not dlg._ok.isEnabled(), "OK accepts with no well picked"
    dlg._well_combo.setCurrentIndex(dlg._well_combo.findText("C3"))
    assert dlg._ok.isEnabled() and dlg.chosen() == (_il.ONE_WELL, "C3")


@pytest.mark.parametrize("ask_disabled", [False, True])
def test_with_the_well_already_known_nothing_is_asked(_app, monkeypatch, ask_disabled):
    """A well is open, so nothing is missing: the answer is one well and no box is shown. And with
    asking DISABLED as well (headless): the known-well return comes first, because a known well is not a
    guess — there is no question for a headless run to be unable to put. The control runs first."""
    from types import SimpleNamespace
    monkeypatch.setattr(_il, "SLIDE_IS_OFFERED", False)
    monkeypatch.setattr(_ild, "ASK_DISABLED", ask_disabled)
    shown = []
    monkeypatch.setattr(_ild, "dialog_class", lambda: shown.append(1) or (_ for _ in ()).throw(
        AssertionError("a box was built with nothing to ask")))
    exp = SimpleNamespace(folder="/some/Plate.rexp")
    assert _ild.ask_layout(None, exp=exp, active_well="B5") == (_il.ONE_WELL, None)
    assert not shown


def test_the_dialog_is_handed_no_well_to_pre_pick(_app):
    """``_wells_to_offer`` returns the wells only — there is no second, pre-picked value to hand in."""
    from types import SimpleNamespace
    exp = SimpleNamespace(folder="/some/Plate.rexp")
    offered = _ild._wells_to_offer(exp, None)
    assert "A1" in offered and "D6" in offered
    assert _ild._wells_to_offer(exp, "B3") == (), "the picker is shown while a well is already aimed"


def test_the_callers_words_replace_the_default_ones(_app):
    from qtpy.QtWidgets import QLabel
    dlg = _dialog(prompt=_ild.WHICH_WELL_PROMPT, hint=_ild.NO_EXPERIMENT_HINT)
    words = " ".join(lbl.text() for lbl in dlg.findChildren(QLabel))
    assert _ild.WHICH_WELL_PROMPT in words and _ild.NO_EXPERIMENT_HINT in words
    assert _ild.PROMPT not in words and _ild.WELL_HINT not in words


def test_the_well_picker_offers_the_experiments_own_grid(_app):
    """2026-10-22: a 6 x 3 experiment's picker lists A1 to F3, and nothing in column 4 or beyond."""
    from raman.session.experiment import new_experiment
    from raman.session.plate_layout import PlateLayout
    exp = new_experiment(experiment_id="e", layout=PlateLayout(6, 3))
    exp.folder = "/some/Plate.rexp"
    offered = _ild._wells_to_offer(exp, None)
    assert offered[0] == "A1" and offered[-1] == "F3" and len(offered) == 18
    assert "A4" not in offered
