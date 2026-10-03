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


def test_a_slide_needs_no_well(_app):
    dlg = _dialog()
    dlg._buttons[_il.SLIDE].setChecked(True)
    assert dlg._ok.isEnabled() and dlg.chosen() == (_il.SLIDE, None)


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
