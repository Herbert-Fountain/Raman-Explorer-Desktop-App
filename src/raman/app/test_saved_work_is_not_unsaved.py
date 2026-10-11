"""A save may only say "Saved" about what is actually in the file.

Companion to ``test_save_as_keeps_the_session.py`` (the creation route writes the work) and
``test_swap_guard_offers_to_save.py`` (the warning has a way out that keeps it). Those two fixed the
route and the dialog; the review of them found that the *reporting* was still wrong in five ways, each
of which lets the app say "Saved" over work no file holds:

* an edit made WHILE the write is in flight was wiped clean by the save's own unconditional
  ``_mark_clean`` — the file did not hold it, the title said Saved, and the next well swap discarded it
  without asking (the blocker: on Herb's 1.5 GB sessions the write takes minutes, so that window is
  the normal case, not a race);
* a bright field loaded after the experiment was created left the title reading "Saved" over a folder
  holding only ``experiment.json``, because ``_mark_dirty`` refreshed the title only on the FIRST edit
  and that first edit happens before the image exists;
* an experiment folder with an image on screen and no session bundle of its own read "Saved" whenever
  some other save had cleaned the flag;
* the three notes that exist to say "the session did NOT go in" were returned with ``saved=True`` and
  therefore never shown to anybody;
* and one of those notes was chosen by a test (``save() is None``) that a declined save does not meet.

Every test here is about the report, never about loosening the guard: the guard's own control tests
live in the two companion files and stay green.
"""
import types

from raman.app import napari_explorer as ne
from raman.app import new_experiment as _new_exp
from raman.app.test_save_as_keeps_the_session import (  # noqa: F401  (_app + rig are fixtures)
    _app, _bf_file, _bundles, _cells, _wire_the_floppy, rig,
)


def _hold_the_write(monkeypatch):
    """Hold the session write open at its seam: ``[(write, on_done)]``, neither called.

    ``_save_session`` gathers the data on the main thread and hands the write to
    ``qt_worker.run_in_thread``. Capturing that call is what lets a test do what an operator does —
    keep working while the file is being written — deterministically, instead of racing a thread.
    """
    from raman.core import qt_worker
    held = []
    monkeypatch.setattr(qt_worker, "run_in_thread",
                        lambda fn, on_done, *, name=None: (held.append((fn, on_done)), None)[1])
    return held


def _title(rig):
    return str(rig.st.get("_title_shown") or "")


def _room_for_one_more_blank(rig):
    """Raise the Blanks count, which caps how many a click may place, so a 4th click really places."""
    rig.tw._blank_spin.setValue(4)


# --------------------------------------------------------------------------------------------------
# The blocker: work done while the save is being written is not in the file, so it is not "Saved".
# --------------------------------------------------------------------------------------------------
def test_a_blank_placed_while_the_save_is_written_leaves_the_session_unsaved(rig, monkeypatch):
    """Herb's own sequence plus one more click during the write: the 4th blank is in no file.

    Measured before the fix (``drive_operator.py --scenario edit_during_save``): 4 blanks in memory,
    3 in the bundle, ``dirty=False``, title "— Saved", and the next well swap asked NOTHING and took
    the blanks to 0. The save's ``_mark_clean`` was unconditional, so it wiped the dirty flag the
    4th blank had just set.
    """
    _wire_the_floppy(rig)
    _room_for_one_more_blank(rig)
    held = _hold_the_write(monkeypatch)
    rig.ctrl.save_experiment_as(rig.dest, name="Doxo 40x Well B5 9_28_26")
    assert held, "control: the save reached the writer"
    write, on_done = held[0]
    res = write()                                    # the file is written from the gathered data
    rig.tw._place_or_remove_blank(44.0, 44.0)        # the operator keeps working: a 4th blank
    assert len(rig.st.get("blank_px") or []) == 4, "control: the edit really happened"
    on_done(res)                                     # ...and only now does the save land
    assert rig.st.get("_dirty") is True, (
        "the save said Saved about a file that does not hold the 4th blank")
    assert _title(rig).endswith("Unsaved changes"), _title(rig)
    assert any("not in it" in msg for msg, _c in rig.logs), rig.logs[-4:]


def test_the_same_save_with_no_edit_during_it_does_end_up_clean(rig, monkeypatch):
    """The control for the test above: a quiet write still reports Saved.

    Without this, "leave the flag dirty" would pass by never clearing it at all, which would put the
    unsaved-work warning in front of the operator after every save — the nuisance half of the very
    report this branch is answering.
    """
    _wire_the_floppy(rig)
    held = _hold_the_write(monkeypatch)
    rig.ctrl.save_experiment_as(rig.dest, name="Doxo")
    write, on_done = held[0]
    on_done(write())
    assert rig.st.get("_dirty") is False and _title(rig).endswith("Saved"), _title(rig)


def test_an_edit_during_the_ordinary_session_save_also_stays_unsaved(rig, monkeypatch, tmp_path):
    """The other ``_mark_clean`` a save reaches — the plain Save to a session file — has the same hole."""
    _room_for_one_more_blank(rig)
    held = _hold_the_write(monkeypatch)
    rig.st["session_path"] = str(tmp_path / "plain.zip")
    rig.st["_session_bf_path"] = rig.st.get("bf_path")  # a real save/open records the image with the file
    rig.tw._save_session()
    assert held, "control: the plain save reached the writer"
    write, on_done = held[0]
    res = write()
    rig.tw._place_or_remove_blank(44.0, 44.0)
    on_done(res)
    assert rig.st.get("_dirty") is True, "the plain save also said Saved about work it did not write"


# --------------------------------------------------------------------------------------------------
# The title must follow every edit, not only the first one.
# --------------------------------------------------------------------------------------------------
def test_loading_a_bright_field_after_creating_the_experiment_says_unsaved(rig, tmp_path):
    """Create the experiment first, THEN load the image: the title must not still read "Saved".

    ``_mark_dirty`` refreshed the title only when the flag was not already set, and
    ``_load_bf_async`` marks dirty BEFORE ``bf_img`` exists — so the one refresh computed the title
    for a state with no image and never ran again. Measured: "— Saved" over a folder holding only
    ``experiment.json``, with 25 cells and 3 blanks in memory.
    """
    _wire_the_floppy(rig)
    rig.st["bf_img"] = None                      # the cold start his Save As begins from
    rig.ctrl.save_experiment_as(rig.dest, name="Doxo")
    assert _title(rig).endswith("Saved"), f"control: {_title(rig)}"
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_bf_file(tmp_path / "later.tif")))
    assert rig.st.get("_dirty") is True, "control: an image loaded but not saved is unsaved work"
    assert _title(rig).endswith("Unsaved changes"), (
        f"the title says the work is saved and the swap guard says it is not: {_title(rig)}")


def test_an_experiment_with_an_image_and_no_session_of_its_own_never_reads_saved(rig):
    """"Saved" with no well open means the experiment HOLDS the image on screen — in a slide session.

    The failure this pins: a save of some other session cleans the flag, and the title then reads
    "Saved" for an experiment folder whose only file is its index.
    """
    rig.ctrl.new_experiment(rig.dest, name="Doxo")
    rig.tw._mark_clean()                         # what another session's save did to the flag
    assert _bundles(rig.dest) == [], "control: the experiment holds no session"
    rig.tw._update_window_title()
    assert _title(rig).endswith("Unsaved changes"), _title(rig)


# --------------------------------------------------------------------------------------------------
# The notes that say the session did not go in must reach the operator.
# --------------------------------------------------------------------------------------------------
class _Bus:
    """A window stand-in carrying just the shared bus ``keep_the_session`` reads."""

    def __init__(self, state, saver=None):
        self._targeting_shared = {"state": state}
        if saver is not None:
            self._targeting_shared[_new_exp.SAVE_SESSION] = saver


def test_keep_the_session_says_whether_the_session_went_in():
    """Three of its four notes say the session did NOT go in; the caller needs to be able to tell."""
    on_screen = {"bf_img": object(), "_dirty": True}

    def _starts_a_write():
        on_screen["_saving"] = True                  # what the real floppy does: an async write
        return "unfiled"
    started = _new_exp.keep_the_session(_Bus(on_screen, saver=_starts_a_write), "/x/Doxo.rexp")
    assert started[2] == "written" and "being written" in started[1], started
    busy = _new_exp.keep_the_session(
        _Bus({"bf_img": object(), "_saving": True}, saver=lambda: "unfiled"), "/x/Doxo.rexp")
    assert busy[2] == "refused" and "already being written" in busy[1], busy
    unwired = _new_exp.keep_the_session(_Bus({"bf_img": object(), "_dirty": True}), "/x/Doxo.rexp")
    assert unwired[2] == "unwired", "no saver on the bus is not a refusal by the saver"
    nothing = _new_exp.keep_the_session(_Bus({"bf_img": None}), "/x/Doxo.rexp")
    assert nothing[2] == "none", "nothing on screen is not a session that failed to save"


def test_a_saver_that_declines_without_writing_is_not_reported_as_being_written():
    """``guarded_save`` returns its CASE, not ``None``, when ``save_slide`` declined and wrote nothing.

    So "did anything start?" cannot be read off the return value. The state says it: no write in
    flight and the work still unsaved means nothing was started.
    """
    declined = _new_exp.keep_the_session(
        _Bus({"bf_img": object(), "_dirty": True}, saver=lambda: "unfiled"), "/x/Doxo.rexp")
    assert "being written" not in declined[1], declined
    assert declined[2] == "refused", declined


def test_save_as_shows_the_note_when_the_session_did_not_go_in(monkeypatch):
    """The menu handler must SHOW the note, not drop it because the experiment itself was saved."""
    from raman.app import dialogs
    shown = []
    monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Doxo.rexp")
    monkeypatch.setattr(dialogs, "warn", lambda _o, msg: shown.append(str(msg)))
    monkeypatch.setattr(dialogs, "error", lambda _o, msg: shown.append("ERROR " + str(msg)))
    ctl = types.SimpleNamespace(
        get_experiment=lambda: types.SimpleNamespace(name="Doxo"),
        save_experiment_as=lambda folder, name="": {
            "saved": True, "session": "refused",
            "note": "Created Doxo.rexp, but the image on screen was not saved into it."},
        open_experiment=lambda folder: None)
    save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
    save_as()
    assert shown and "not saved into it" in shown[0], shown


def test_save_as_stays_quiet_when_the_session_did_go_in(monkeypatch):
    from raman.app import dialogs
    shown = []
    monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Doxo.rexp")
    for name in ("warn", "error"):
        monkeypatch.setattr(dialogs, name, lambda _o, msg: shown.append(str(msg)))
    ctl = types.SimpleNamespace(
        get_experiment=lambda: types.SimpleNamespace(name="Doxo"),
        save_experiment_as=lambda folder, name="": {"saved": True, "session": "written",
                                                    "note": "Saved to Doxo.rexp."},
        open_experiment=lambda folder: None)
    save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
    save_as()
    assert shown == [], shown


# --------------------------------------------------------------------------------------------------
# Save As to a SECOND folder: the copy's progress dialog needs a real widget to hang from.
# --------------------------------------------------------------------------------------------------
def test_the_copy_progress_dialog_is_parented_to_a_widget_not_the_controller(tmp_path):
    """``TargetingWindow`` is a plain controller, not a ``QWidget``; PySide6 refuses it as a parent.

    Measured: a second Save As logged ``TypeError: QProgressDialog.__init__ called with wrong argument
    types`` while the destination folder was fully written and the app stayed in the old one.
    """
    from qtpy.QtWidgets import QApplication, QWidget
    QApplication.instance() or QApplication([])
    main_window = QWidget()                     # what the app's real main window is
    not_a_widget = types.SimpleNamespace(root=main_window)   # the controller's own shape
    ui = {"dialog": None, "loop": None}
    ne._wait_for_copy(types.SimpleNamespace(cancel=lambda: None), {"ok": str(tmp_path)}, ui,
                      str(tmp_path), str(tmp_path), not_a_widget)
    assert ui["dialog"] is not None, "no progress dialog was built at all"
    assert ui["dialog"].parent() is main_window, (
        f"the copy dialog was given a {type(ui['dialog'].parent()).__name__} as its parent")


def test_the_controller_reports_a_refusal_when_a_save_is_already_in_flight(rig):
    """The seam between the two halves: what the controller hands the menu handler to show.

    Measured 2026-09-28 (the ``mid`` scenario): with a session save in flight, File ▸ Save As reported
    ``saved=True`` with a note saying the session had NOT gone in, and the handler dropped it.
    """
    _wire_the_floppy(rig)
    rig.st["_saving"] = True                     # a write already running, as the floppy leaves it
    status = rig.ctrl.save_experiment_as(rig.dest, name="Doxo")
    assert status.get("saved") is True, status
    assert status.get("session") == "refused", status
    assert "already being written" in str(status.get("note")), status
    assert _bundles(rig.dest) == [], "nothing may be written while another write is in flight"
