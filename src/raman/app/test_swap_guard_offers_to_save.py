"""The unsaved-work warning before a well swap must offer a way OUT that keeps the work.

Companion to ``test_save_as_keeps_the_session.py``. That file fixes the one save route that wrote
nothing; this one fixes the answer set of the warning that route used to run into, because the warning
is reached from every route and not only the one we found:

    "The current well has unsaved changes. Switch wells and discard them?"   [Yes] [No]

Yes DISCARDS work that nothing can get back; No keeps it and leaves the operator unable to move. On
2026-09-28 that pair cost a segmentation and three blanks. So when a session save is reachable the box
now offers three ways — save it first, discard it, cancel — with **Cancel as the default**.

What is NOT changed, and what these tests pin down:

* ``is_dirty`` is untouched. The guard keeps exactly the sensitivity it had, and the FIRST test here is
  the control that proves the warning still appears on genuinely unsaved work.
* With no save reachable the question stays the two-way one, word for word, so every existing caller and
  every test double behaves as before.
* "Save it first" VERIFIES. The write is asynchronous, so a refused or failed save cancels the swap
  instead of carrying on to discard the work the operator just asked to keep.
"""
import types

import pytest
from qtpy.QtWidgets import QApplication, QMessageBox

from raman.app import new_experiment as _new_exp
from raman.app import well_swap as _ws
from raman.app.test_well_swap import _FakeEW, _FakeTW
from raman.app.well_swap import WellSwapDriver


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _BusTW(_FakeTW):
    """A TargetingWindow stand-in that HAS a shared bus, so a saver can be published on it.

    ``_FakeTW`` uses ``_log`` as a recording LIST; the real window uses it as the status-box writer
    ``_log(msg, color=...)``. This one is the real shape, because what the guard has to do on a failed
    save is tell the operator, and a list would silently swallow that.
    """

    def __init__(self, state=None, saver=None):
        super().__init__(state, log=[])
        self.calls = self._log                   # what _FakeTW records, kept reachable
        self.lines = []
        self._log = lambda msg, color=None: self.lines.append((str(msg), color))
        self._targeting_shared = {}
        if saver is not None:
            self._targeting_shared[_new_exp.SAVE_SESSION] = saver


def _driver(tw, **kw):
    return WellSwapDriver(tw, _FakeEW(), **kw)


# --------------------------------------------------------------------------------------------------
# The control: the guard still bites, and with no saver the question is the old one, word for word.
# --------------------------------------------------------------------------------------------------
def test_the_warning_still_appears_on_genuinely_unsaved_work():
    """THE test that must survive every future attempt to quieten this dialog."""
    asked = []
    d = _driver(_FakeTW({"_dirty": True}),
                confirm=lambda owner, text, **k: (asked.append(text), False)[1])
    assert d.is_dirty() is True, "unsaved work is still recognised as unsaved"
    assert d.confirm() is False, "a declined warning aborts the swap"
    assert asked and "unsaved changes" in asked[0].lower(), asked


def test_with_no_saver_the_question_is_unchanged_word_for_word():
    """No bus, or a bus with nothing published: the Yes/No box, byte for byte as it always was."""
    seen = []
    tw = _FakeTW({"_dirty": True})
    assert _new_exp.session_saver(tw) is None, "control: nothing to save with"
    d = _driver(tw, confirm=lambda owner, text, **k: (seen.append((text, k)), True)[1])
    assert d.confirm() is True
    assert seen[0][0] == "The current well has unsaved changes. Switch wells and discard them?"
    assert seen[0][1] == {"destructive": True}


def test_a_bus_with_a_non_callable_under_the_key_is_no_saver():
    """A stale or wrong value on the bus must not be pressed like a button."""
    tw = _BusTW({"_dirty": True})
    tw._targeting_shared[_new_exp.SAVE_SESSION] = "not a function"
    assert _new_exp.session_saver(tw) is None
    d = _driver(tw, confirm=lambda *a, **k: False,
                choose=lambda *a, **k: pytest.fail("the three-way box must not be offered"))
    assert d.confirm() is False


# --------------------------------------------------------------------------------------------------
# With a saver: three ways out, and Save actually saves.
# --------------------------------------------------------------------------------------------------
def test_with_a_saver_the_box_offers_three_ways_and_names_the_unsaved_work():
    asked = []
    tw = _BusTW({"_dirty": True}, saver=lambda: "unfiled")
    d = _driver(tw, confirm=lambda *a, **k: pytest.fail("the two-way box must not be used"),
                choose=lambda owner, text, **k: (asked.append(text), "cancel")[1])
    d.confirm()
    assert asked and _ws.UNSAVED in asked[0] and "save" in asked[0].lower(), asked


def test_cancel_aborts_the_swap_and_saves_nothing():
    pressed = []
    tw = _BusTW({"_dirty": True}, saver=lambda: pressed.append("saved"))
    d = _driver(tw, choose=lambda *a, **k: "cancel")
    assert d.confirm() is False, "Cancel must abort the swap"
    assert pressed == [], "Cancel saves nothing"


def test_discard_proceeds_and_saves_nothing():
    """Discard is still available and still means what it says — the operator may genuinely mean it."""
    pressed = []
    tw = _BusTW({"_dirty": True}, saver=lambda: pressed.append("saved"))
    d = _driver(tw, choose=lambda *a, **k: "discard")
    assert d.confirm() is True and pressed == []


class _CleanableTW(_BusTW):
    """``_BusTW`` plus the window's own ``_mark_clean`` — what a discard has to reach."""

    def _mark_clean(self):
        self._state["_dirty"] = False


def test_discarding_the_work_also_stops_it_being_reported_as_unsaved():
    """The discarded work must not follow the operator into the next well.

    Measured before the fix (``drive_operator.py --scenario guard_discard``): after a Discard the title
    read "Well B5 — Unsaved changes" over a well holding nothing at all, and the NEXT swap asked the
    same question again about work that no longer existed — an endless loop whose only exits were
    another Discard or saving an empty well.
    """
    tw = _CleanableTW({"_dirty": True}, saver=lambda: "unfiled")
    d = _driver(tw, choose=lambda *a, **k: "discard")
    assert d.confirm() is True
    assert tw._state["_dirty"] is False, "the flag followed the operator into the new well"


def test_the_two_way_yes_also_stops_the_work_being_reported_as_unsaved():
    """Same for the no-saver box, whose Yes has always meant discard."""
    tw = _CleanableTW({"_dirty": True})
    assert _new_exp.session_saver(tw) is None, "control: the two-way box"
    d = _driver(tw, confirm=lambda *a, **k: True)
    assert d.confirm() is True and tw._state["_dirty"] is False


def test_cancel_and_a_failed_save_leave_the_flag_exactly_where_it_was():
    """The control: only the two answers that mean "lose it" may clear the flag."""
    for answer, saver in (("cancel", lambda: "unfiled"), ("save", lambda: None)):
        tw = _CleanableTW({"_dirty": True}, saver=saver)
        d = _driver(tw, choose=lambda *a, **k: answer)
        assert d.confirm() is False
        assert tw._state["_dirty"] is True, f"{answer} must not clear the unsaved-changes flag"


def test_save_first_presses_the_saver_and_then_proceeds():
    tw = _BusTW({"_dirty": True})
    pressed = []

    def _save():
        pressed.append("saved")
        tw._state["_dirty"] = False          # what a save that lands does
        return "unfiled"
    tw._targeting_shared[_new_exp.SAVE_SESSION] = _save
    d = _driver(tw, choose=lambda *a, **k: "save")
    assert d.confirm() is True
    assert pressed == ["saved"], "Save it first really pressed the save"


def test_a_save_that_does_not_clean_the_state_cancels_the_swap_and_says_so():
    """A refused or failed save must NOT fall through to discarding the work.

    This is the whole point of verifying rather than assuming: the write is asynchronous, so "the
    operator pressed Save" is not evidence that the work is on disk. The flag still being set is.
    """
    tw = _BusTW({"_dirty": True}, saver=lambda: None)     # guarded_save returns None on a failure
    d = _driver(tw, choose=lambda *a, **k: "save")
    assert d.confirm() is False, "the swap must abort, keeping the work on screen"
    assert tw._state["_dirty"] is True, "nothing was discarded"
    assert any("not switched" in m for m, _c in tw.lines), tw.lines


def test_a_save_that_times_out_cancels_the_swap(monkeypatch):
    """A save still writing when the budget runs out aborts the swap, as an in-flight one already does."""
    tw = _BusTW({"_dirty": True, "_saving": True}, saver=lambda: "unfiled")
    monkeypatch.setattr(WellSwapDriver, "wait_for_save", lambda self, t: False)
    d = _driver(tw, choose=lambda *a, **k: "save")
    assert d.confirm() is False and tw._state["_dirty"] is True


def test_the_save_wait_uses_the_swaps_own_budget():
    """The wait is the swap's own step-2 wait, so it must not be given a different budget by accident."""
    from raman.session.experiment import SWAP_SAVE_TIMEOUT_S
    assert _ws.SAVE_BEFORE_SWAP_TIMEOUT_S == SWAP_SAVE_TIMEOUT_S


# --------------------------------------------------------------------------------------------------
# The dialog itself: which button means what, and which one Enter and Escape land on.
# --------------------------------------------------------------------------------------------------
def _exec_returning(monkeypatch, button, captured):
    from raman.app import dialogs

    def _exec(self):
        captured.append(self)
        return button
    monkeypatch.setattr(QMessageBox, "exec_", _exec, raising=False)
    monkeypatch.setattr(QMessageBox, "exec", _exec, raising=False)
    return dialogs


@pytest.mark.parametrize("button,expected", [
    (QMessageBox.StandardButton.Save, "save"),
    (QMessageBox.StandardButton.Discard, "discard"),
    (QMessageBox.StandardButton.Cancel, "cancel"),
    (QMessageBox.StandardButton.NoButton, "cancel"),      # a box closed some other way
])
def test_save_discard_cancel_maps_each_button(_app, monkeypatch, button, expected):
    boxes = []
    dialogs = _exec_returning(monkeypatch, button, boxes)
    assert dialogs.save_discard_cancel(None, "text") == expected


def test_save_discard_cancel_defaults_to_cancel_and_spells_its_buttons_out(_app, monkeypatch):
    """Cancel is the default, so Enter and Escape both change nothing; the labels are the house style."""
    boxes = []
    dialogs = _exec_returning(monkeypatch, QMessageBox.StandardButton.Cancel, boxes)
    dialogs.save_discard_cancel(None, "The current well has unsaved changes. Save them?")
    box = boxes[0]
    assert box.defaultButton() is box.button(QMessageBox.StandardButton.Cancel)
    # Escape lands on whichever button holds the reject role, which Qt assigns from the standard button
    # (``escapeButton()`` itself only resolves once the box is shown, so the role is what is checkable).
    assert box.buttonRole(box.button(QMessageBox.StandardButton.Cancel)) ==         QMessageBox.ButtonRole.RejectRole
    save, discard = (box.button(QMessageBox.StandardButton.Save),
                     box.button(QMessageBox.StandardButton.Discard))
    assert "Save" in save.text() and "Switch" in save.text(), save.text()
    assert "Discard" in discard.text() and "Switch" in discard.text(), discard.text()
    assert box.windowTitle() == "Warning", "an unrecoverable choice is a Warning, not a Question"


# --------------------------------------------------------------------------------------------------
# End to end, through the real windows: Save it first, then switch, really does both.
# --------------------------------------------------------------------------------------------------
from raman.app.test_save_as_keeps_the_session import _cells, rig  # noqa: E402,F401


def test_choosing_save_first_writes_the_work_and_then_swaps(rig, monkeypatch):
    """A real window, real controller, real floppy, real folder: the swap happens AND the work is kept."""
    from raman.app import dialogs
    from raman.core.qt_wait import wait_for
    rig.ctrl.new_experiment(rig.dest, name="Doxo")
    rig.tw._targeting_shared[_new_exp.SAVE_SESSION] = rig.floppy
    rig.st["mosaic_cells"] = _cells()                 # dirty: work the swap would otherwise discard
    assert rig.st.get("_dirty"), "control: there really is unsaved work"
    monkeypatch.setattr(dialogs, "save_discard_cancel", lambda *a, **k: "save")
    monkeypatch.setattr(dialogs, "confirm",
                        lambda *a, **k: pytest.fail("the two-way box must not be used here"))
    rig.ctrl.on_open_well("B3")
    assert wait_for(lambda: not rig.st.get("_saving"), timeout_s=60)
    assert rig.ctrl.get_experiment().active_well_id == "B3", "the swap went through"
    import os
    bundles = [f for _r, _d, fs in os.walk(rig.dest) for f in fs if f.endswith(".zip")]
    assert bundles, f"the work was discarded with nothing holding it: {sorted(os.listdir(rig.dest))}"


def test_choosing_cancel_keeps_the_work_and_the_well(rig, monkeypatch):
    """The other half of the same route: Cancel leaves everything exactly where it was."""
    from raman.app import dialogs
    rig.ctrl.new_experiment(rig.dest, name="Doxo")
    rig.tw._targeting_shared[_new_exp.SAVE_SESSION] = rig.floppy
    rig.st["mosaic_cells"] = _cells()
    monkeypatch.setattr(dialogs, "save_discard_cancel", lambda *a, **k: "cancel")
    rig.ctrl.on_open_well("B3")
    assert rig.ctrl.get_experiment().active_well_id != "B3"
    assert len(rig.st.get("mosaic_cells") or []) == 9, "the work is still on screen"

def test_a_second_swap_after_a_discard_asks_nothing(rig, monkeypatch):
    """End to end through the real windows: the phantom loop Herb reported is gone.

    A discard, then a second well click. The second click must ask NOTHING — the empty well it landed
    on holds no work, so there is nothing to warn about.
    """
    from raman.app import dialogs
    rig.ctrl.new_experiment(rig.dest, name="Doxo")
    rig.tw._targeting_shared[_new_exp.SAVE_SESSION] = rig.floppy
    rig.st["mosaic_cells"] = _cells()
    assert rig.st.get("_dirty"), "control: there really is unsaved work"
    monkeypatch.setattr(dialogs, "save_discard_cancel", lambda *a, **k: "discard")
    rig.ctrl.on_open_well("B3")
    assert rig.ctrl.get_experiment().active_well_id == "B3"
    assert rig.st.get("_dirty") is False, "the discarded work is still reported as unsaved"
    assert str(rig.st.get("_title_shown") or "").endswith("Saved"), rig.st.get("_title_shown")
    asked = []
    monkeypatch.setattr(dialogs, "save_discard_cancel",
                        lambda owner, text, **k: (asked.append(text), "cancel")[1])
    monkeypatch.setattr(dialogs, "confirm", lambda owner, text, **k: (asked.append(text), False)[1])
    rig.ctrl.on_open_well("C2")                 # a second well of the 6 x 3 plate
    assert asked == [], f"asked about work that does not exist: {asked}"
    assert rig.ctrl.get_experiment().active_well_id == "C2"


# --------------------------------------------------------------------------------------------------
# The same question before OPENING a session file, which replaces what is on screen without swapping
# wells (2026-10-10: File ▸ Open Experiment made that route visible for the first time).
# --------------------------------------------------------------------------------------------------
def test_opening_a_file_over_unsaved_work_asks_before_replacing_it():
    asked = []
    tw = _BusTW({"_dirty": True}, saver=lambda: "unfiled")
    kept = _ws.keep_unsaved_work_before(tw, "Well A1 loose.zip",
                                        choose=lambda owner, text, **k: (asked.append((text, k)),
                                                                         "cancel")[1])
    assert kept is False, "Cancel must stop the file being opened"
    assert asked and _ws.UNSAVED in asked[0][0] and "Well A1 loose.zip" in asked[0][0], asked
    assert "Open" in asked[0][1].get("save_label", "") \
        and "Open" in asked[0][1].get("discard_label", ""), asked[0][1]


def test_opening_with_nothing_unsaved_asks_nothing():
    tw = _BusTW({"_dirty": False}, saver=lambda: pytest.fail("nothing to save"))
    assert _ws.keep_unsaved_work_before(
        tw, "x.zip", choose=lambda *a, **k: pytest.fail("asked about work that does not exist")) is True


def test_discard_lets_the_file_open_and_saves_nothing():
    pressed = []
    tw = _BusTW({"_dirty": True}, saver=lambda: pressed.append("saved"))
    assert _ws.keep_unsaved_work_before(tw, "x.zip", choose=lambda *a, **k: "discard") is True
    assert pressed == []


def test_save_it_first_presses_the_save_and_only_then_opens():
    """And it VERIFIES, like the swap's own guard: a save that leaves the state dirty must not be
    followed by a load that throws the work away."""
    pressed = []

    def _saver():
        pressed.append("saved")
        tw._state["_dirty"] = False
    tw = _BusTW({"_dirty": True}, saver=_saver)
    assert _ws.keep_unsaved_work_before(tw, "x.zip", choose=lambda *a, **k: "save") is True
    assert pressed == ["saved"]


def test_a_save_that_does_not_clean_the_state_stops_the_open_and_says_so():
    tw = _BusTW({"_dirty": True}, saver=lambda: None)          # pressed, nothing saved
    assert _ws.keep_unsaved_work_before(tw, "Well A1 loose.zip",
                                        choose=lambda *a, **k: "save") is False
    said = " ".join(m for m, _c in tw.lines)
    assert "was not opened" in said and "Well A1 loose.zip" in said, said


def test_with_no_saver_reachable_the_question_is_the_two_way_one():
    seen = []
    tw = _FakeTW({"_dirty": True})
    assert _new_exp.session_saver(tw) is None, "control: nothing to save with"
    assert _ws.keep_unsaved_work_before(
        tw, "x.zip", confirm=lambda owner, text, **k: (seen.append((text, k)), True)[1]) is True
    assert seen and "unsaved changes" in seen[0][0].lower() and seen[0][1] == {"destructive": True}, seen


def test_with_no_file_chosen_yet_the_question_names_another_session():
    """Asked with no file named yet (``opening`` left empty), the question names "another session"
    rather than a blank."""
    asked = []
    tw = _BusTW({"_dirty": True}, saver=lambda: "unfiled")
    assert _ws.keep_unsaved_work_before(
        tw, choose=lambda owner, text, **k: (asked.append(text), "cancel")[1]) is False
    assert asked and "another session" in asked[0], asked


# --------------------------------------------------------------------------------------------------
# The same question before NEW EXPERIMENT closes what is open (spec 2026-10-20 §3.2 step 3, "Modified").
# Its own words, a wait with no time limit (Herb: "wait until it's done"), and what it says goes in a box:
# New Experiment can be chosen from the Experiment page, where the Targeting status box is not shown.
# --------------------------------------------------------------------------------------------------
_NEW_LABEL = "Saving A5 before starting the new experiment…"


def _warned(monkeypatch):
    from raman.app import dialogs
    said = []
    monkeypatch.setattr(dialogs, "warn", lambda _o, msg: said.append(str(msg)))
    return said


def test_new_experiment_question_uses_its_own_words(monkeypatch):
    _warned(monkeypatch)
    asked = []
    tw = _BusTW({"_dirty": True}, saver=lambda: "well")
    kept = _ws.keep_unsaved_work_before_a_new_experiment(
        tw, waiting_label=_NEW_LABEL, choose=lambda owner, text, **k: (asked.append((text, k)), "cancel")[1])
    assert kept is False
    text, kw = asked[0]
    assert _ws.UNSAVED in text and "starting a new experiment" in text, text
    assert kw == {"save_label": "Save It First, Then Start the New One",
                  "discard_label": "Discard It and Start the New One"}, kw


def test_new_experiment_save_waits_with_no_limit(monkeypatch):
    _warned(monkeypatch)
    waited = []
    monkeypatch.setattr(_ws, "_wait_for_save", lambda *a, **k: pytest.fail("used Open's 30 s wait"))
    monkeypatch.setattr(_ws, "wait_until_saved",
                        lambda w, label, **k: (waited.append(label), True)[1])

    def _saver():
        tw._state["_dirty"] = False
    tw = _BusTW({"_dirty": True}, saver=_saver)
    assert _ws.keep_unsaved_work_before_a_new_experiment(
        tw, waiting_label=_NEW_LABEL, choose=lambda *a, **k: "save") is True
    assert waited == [_NEW_LABEL]


def test_a_cancelled_wait_stops_and_says_nothing(monkeypatch):
    said = _warned(monkeypatch)
    monkeypatch.setattr(_ws, "wait_until_saved", lambda *a, **k: False)       # the operator pressed Cancel
    tw = _BusTW({"_dirty": True}, saver=lambda: tw._state.__setitem__("_saving", True))
    assert _ws.keep_unsaved_work_before_a_new_experiment(
        tw, waiting_label=_NEW_LABEL, choose=lambda *a, **k: "save") is False
    assert said == [] and tw.lines == [], (said, tw.lines)


def test_a_save_that_leaves_work_unsaved_stops_new_experiment(monkeypatch):
    said = _warned(monkeypatch)
    tw = _BusTW({"_dirty": True}, saver=lambda: None)                         # pressed, nothing saved
    assert _ws.keep_unsaved_work_before_a_new_experiment(
        tw, waiting_label=_NEW_LABEL, choose=lambda *a, **k: "save") is False
    assert len(said) == 1 and "no new experiment was started" in said[0], said
    assert tw.lines == [], "said in a box, not in the status box the Experiment page does not show"


def test_discard_goes_ahead_and_leaves_the_flag(monkeypatch):
    _warned(monkeypatch)
    tw = _BusTW({"_dirty": True}, saver=lambda: pytest.fail("Discard saves nothing"))
    assert _ws.keep_unsaved_work_before_a_new_experiment(
        tw, waiting_label=_NEW_LABEL, choose=lambda *a, **k: "discard") is True
    assert tw._state["_dirty"] is True, "the close discards it, not the question"


def test_with_no_saver_the_new_experiment_question_is_two_way():
    seen = []
    tw = _FakeTW({"_dirty": True})
    assert _ws.keep_unsaved_work_before_a_new_experiment(
        tw, waiting_label=_NEW_LABEL,
        confirm=lambda owner, text, **k: (seen.append((text, k)), True)[1]) is True
    assert seen[0][0].endswith("Start a new experiment and discard them?"), seen
    assert seen[0][1] == {"destructive": True}, seen
