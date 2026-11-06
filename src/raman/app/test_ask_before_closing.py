"""Closing the main window with unsaved work asks first; a running job refuses the close by name; a Windows
restart, shutdown or log-off is blocked while there is unsaved work (:mod:`raman.app.exit_guard`).

HERB, 2026-10-21, answering the exit investigation: closing the window — the title-bar X, Alt+F4, the taskbar's
"Close window" — with unsaved work asks **Save / Close Without Saving / Cancel**; Save saves, waits until the
save has LANDED, then closes; a clean session closes without asking. While a background job runs, the close is
refused and the job named. A Windows restart, shutdown or log-off is blocked while there is unsaved work. No
Exit entry on the File menu: the X is enough. Before this, NOTHING intercepted a close: the X dropped a never-saved image in
0.41 s with no question (probe, 2026-10-21).

**What these tests drive.** The real Targeting Setup window built offscreen, the real ``AppState``, the real
experiment controller, the real floppy from ``_make_session_toolbar_ops``, the real session writer and real
folders under ``tmp_path`` — the rig ``test_save_as_keeps_the_session`` uses. The guard is installed by the same
``exit_guard.install`` that ``main()`` calls. Two things are stood in, and why:

* **The main window is a plain ``QMainWindow``.** napari's own window cannot be built offscreen on this PC: its
  vispy canvas needs an OpenGL context the offscreen platform will not create (``test_targeting_docks`` skips
  for the same reason). The guard only filters the window's Close events and calls its ``close()``, which any
  top-level window has. ``gui_flows --flow close_with_unsaved_work`` runs the same checks on napari's real
  window, on the native platform, with real WM_CLOSE / WM_SYSCOMMAND messages.
* **The X is a ``QCloseEvent`` whose ``spontaneous()`` says True.** Windows delivers the X, Alt+F4 and the
  taskbar's "Close window" as a SPONTANEOUS close; a close from code (``close()``, test teardown) is not, and
  must go through untouched. Offscreen Qt has no native window to post WM_CLOSE to, and
  ``windowHandle().close()`` is NOT spontaneous (measured, PySide6 6.11), so the flag is supplied here and the
  event goes through Qt's own dispatch: the guard's event filter first, then the window's ``closeEvent``.
* **Windows' session manager is a stand-in.** ``QSessionManager`` cannot be built from Python, and emitting
  ``commitDataRequest`` with anything else crashes the interpreter (measured), so the guard's slot is called
  with an object that has the two methods Qt's own has, and the wiring is checked by counting the signal's
  receivers.
"""
import ast
import contextlib
import os
import pathlib
import threading
import types

import numpy as np
import pytest
import tifffile
from qtpy import QtCore
from qtpy.QtGui import QCloseEvent
from qtpy.QtWidgets import QApplication, QLineEdit, QMainWindow

from raman.app import napari_explorer as ne
from raman.app import new_experiment as _new_exp
from raman.app import zoom_check_view, zoom_figure_panel
from raman.app.test_zoom_figure_panel import _a_folder_of_its_own, _no_hidden_stain_unless_asked, add, b1_pair, channel, fake_align, folder, make_panel, settled  # noqa: F401
from raman.session import zoom_project as zp

_HW = (96, 128)


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _UserClose(QCloseEvent):
    """A close the way Windows delivers the title-bar X, Alt+F4 and the taskbar's "Close window"."""

    def spontaneous(self):
        return True


class _Main(QMainWindow):
    """The main window. Records what was true at the moment it really closed, so "Save, then close" can be
    checked for its ORDER: the window must close only after the save has landed."""

    def __init__(self, at_close):
        super().__init__()
        self._at_close = at_close
        self.closes = 0

    def closeEvent(self, event):
        self.closes += 1
        self._at_close(self)
        super().closeEvent(event)


def _pump(times=3):
    app = QApplication.instance()
    for _ in range(times):
        app.processEvents()


def _delete(widget):
    """Really delete ``widget`` (and the guard, its child, with its ``commitDataRequest`` connection): a plain
    ``processEvents`` never runs deferred deletes, so each test's window would outlive it."""
    from qtpy.QtCore import QEvent
    widget.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def press_the_x(win):
    """The operator presses the title-bar X (or Alt+F4, or the taskbar's "Close window"). An accepted close
    hides the window, as Qt does with an accepted close of a top-level window; then the loop runs, which is
    when anything the guard deferred happens."""
    event = _UserClose()
    QApplication.sendEvent(win, event)
    if event.isAccepted():
        win.hide()
    _pump()


class _Manager:
    """What Qt hands ``commitDataRequest`` when Windows asks whether it may end the session."""

    def __init__(self):
        self.cancelled = False

    def allowsInteraction(self):
        return True

    def cancel(self):
        self.cancelled = True


def _bf_file(path):
    y, x = np.mgrid[0:_HW[0], 0:_HW[1]]
    tifffile.imwrite(str(path), (1000 + 151 * y + x).astype(np.uint16))
    return str(path)


@pytest.fixture
def rig(_app, tmp_path, monkeypatch):
    """A cold start with nothing loaded, the floppy wired on the shared bus as ``main()`` wires it, and the
    guard installed on the main window. Every question is recorded and answered from ``answers``; every
    notice is recorded in ``said``; the owner every dialog was given, in ``owners``. ``while_asked`` holds
    things the operator does while the next three-way question is on screen (a second X, Windows asking)."""
    from raman.app import dialogs
    from raman.app import exit_guard
    from raman.app import image_layout_dialog as _ild
    from raman.app.test_napari_explorer_helpers import _experiment_controller_deps
    from raman.app.test_well_swap import _FakeEW
    from raman.session import image_layout as _il
    from raman.session import session_io
    from raman.targeting.test_opening_a_slide_cut_well import _real_window
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    asked, said, answers, save_paths, titles, owners, while_asked = [], [], [], [], [], [], []

    def _three_way(owner, text, *, save_label="", discard_label=""):
        owners.append(owner)
        asked.append(types.SimpleNamespace(kind="save_discard_cancel", text=str(text), save=save_label,
                                           discard=discard_label))
        while while_asked:
            while_asked.pop(0)()
        return answers.pop(0) if answers else "cancel"

    def _yes_no(kind):
        def _ask(owner, text, **_k):
            owners.append(owner)
            asked.append(types.SimpleNamespace(kind=kind, text=str(text), save=None, discard=None))
            return bool(answers.pop(0)) if answers else False
        return _ask

    def _notice(kind):
        def _say(owner, msg):
            owners.append(owner)
            said.append((kind, str(msg)))
        return _say

    def _save_file(owner, title, **_k):
        owners.append(owner)
        titles.append(title)
        return save_paths.pop(0) if save_paths else ""

    monkeypatch.setattr(dialogs, "save_discard_cancel", _three_way)
    monkeypatch.setattr(dialogs, "confirm", _yes_no("confirm"))
    monkeypatch.setattr(dialogs, "question", _yes_no("question"))
    for kind in ("warn", "info", "error"):
        monkeypatch.setattr(dialogs, kind, _notice(kind))
    monkeypatch.setattr(dialogs, "get_save_file", _save_file)
    # B3: a new experiment is 6 x 3 since 2026-10-22 (plate layouts), which has no B5.
    monkeypatch.setattr(_ild, "ask_layout", lambda owner, **kw: (_il.ONE_WELL, "B3"))

    tw = _real_window()
    tw._settle_launch_state()                      # as main() does: construction defaults are not edits
    st = tw._state
    deps, _calls = _experiment_controller_deps()
    deps["targeting_window"] = tw
    deps["explore_window"] = _FakeEW()
    deps["open_targeting_setup_window"] = lambda: None
    ctrl = ne._make_experiment_controller(**deps)
    floppy, _save_as = ne._make_session_toolbar_ops(
        lambda: None, {"save": lambda save_as=False: tw._save_session(save_as=save_as)},
        targeting_shared=tw._targeting_shared, controller=ctrl)
    tw._targeting_shared[_new_exp.SAVE_SESSION] = floppy
    at_close = {}
    main = _Main(lambda _w: at_close.update(saving=bool(st.get("_saving")), dirty=bool(st.get("_dirty"))))
    main.show()
    tw._viewer.window._qt_window = main            # as in the app: the Targeting window's viewer is napari's
    guard = exit_guard.install(main, controller=ctrl)
    yield types.SimpleNamespace(tw=tw, st=st, ctrl=ctrl, floppy=floppy, main=main, guard=guard, asked=asked,
                                said=said, answers=answers, save_paths=save_paths, titles=titles,
                                owners=owners, while_asked=while_asked, at_close=at_close, tmp=tmp_path)
    main.close()
    _delete(main)


def _load_a_never_saved_image(rig):
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(_bf_file(rig.tmp / "never_saved_bf.tif")))
    assert rig.st.get("bf_img") is not None and rig.st.get("_dirty"), "control: an image in no file"


def _a_modified_well(rig):
    """An experiment open, well B3 on screen, its image edited since it was last saved."""
    from raman.core.qt_wait import wait_for
    rig.ctrl.new_experiment(str(rig.tmp / "Plate.rexp"), name="Plate")
    rig.ctrl.on_open_well("B3")                    # a well opened from the plate
    assert rig.ctrl.get_experiment().active_well_id == "B3", rig.asked
    _load_a_never_saved_image(rig)
    rig.floppy()                                   # the well's own bundle
    assert wait_for(lambda: not rig.st.get("_saving"), timeout_s=60), "the first save never landed"
    assert (rig.tmp / "Plate.rexp" / "wells" / "B3.zip").is_file(), os.listdir(rig.tmp / "Plate.rexp")
    assert not rig.st.get("_dirty"), "control: B3 was saved"
    rig.st["blank_px"] = [[3.0, 3.0]]              # one blank placed after that save: a savable edit
    assert rig.st.get("_dirty"), "control: B3 now has unsaved changes"
    return rig.tmp / "Plate.rexp" / "wells" / "B3.zip"


def _three_way_questions(rig):
    return [a for a in rig.asked if a.kind == "save_discard_cancel"]


# --------------------------------------------------------------------------------------------------------------
# Nothing unsaved
# --------------------------------------------------------------------------------------------------------------
def test_a_clean_session_closes_without_a_question(rig):
    press_the_x(rig.main)
    assert not rig.main.isVisible()
    assert rig.asked == [] and rig.said == []


def test_a_close_from_code_is_never_asked_about(rig):
    """A close made by code (napari's teardown, a test's ``close()``) is not the operator's: it goes through."""
    _load_a_never_saved_image(rig)
    rig.main.close()
    _pump()
    assert not rig.main.isVisible() and rig.asked == []


# --------------------------------------------------------------------------------------------------------------
# Never-named work: an image in no file, no experiment open
# --------------------------------------------------------------------------------------------------------------
def test_an_image_in_no_file_is_asked_about_and_cancel_keeps_the_window(rig):
    _load_a_never_saved_image(rig)
    rig.answers.append("cancel")
    press_the_x(rig.main)
    assert rig.main.isVisible(), "Cancel must keep the window"
    asked = _three_way_questions(rig)
    assert [(a.save, a.discard) for a in asked] == [("Save", "Close Without Saving")], rig.asked
    assert "never_saved_bf.tif" in asked[0].text
    assert rig.st.get("bf_img") is not None and rig.st.get("_dirty")


def test_close_without_saving_closes_and_writes_nothing(rig):
    _load_a_never_saved_image(rig)
    rig.answers.append("discard")
    press_the_x(rig.main)
    assert not rig.main.isVisible()
    assert rig.titles == [], "Close Without Saving asks for no folder"
    assert not list(rig.tmp.glob("*.rexp"))


def test_save_keeps_the_image_in_a_new_experiment_then_closes(rig):
    from raman.core.qt_wait import wait_for
    _load_a_never_saved_image(rig)
    rig.answers.append("save")
    kept = rig.tmp / "Kept.rexp"
    rig.save_paths.append(str(kept))
    press_the_x(rig.main)
    assert wait_for(lambda: not rig.main.isVisible(), timeout_s=60), (rig.asked, rig.said)
    assert rig.titles == ["Save experiment as"]
    assert (kept / "wells" / "B3.zip").is_file(), os.listdir(kept)
    assert rig.at_close == {"saving": False, "dirty": False}


def test_a_save_that_did_not_land_keeps_the_window_open(rig):
    _load_a_never_saved_image(rig)
    rig.tw._targeting_shared[_new_exp.SAVE_SESSION] = lambda: "well"      # pressed; nothing is written
    rig.answers.append("save")
    rig.save_paths.append(str(rig.tmp / "Kept.rexp"))
    press_the_x(rig.main)
    assert rig.main.isVisible(), "a save that did not land must not close the window"
    assert any("not closed" in text for _kind, text in rig.said), rig.said
    assert rig.st.get("bf_img") is not None


def test_typed_plate_parameters_with_nothing_open_are_asked_about(rig):
    from raman.session import experiment as _exp_mod
    exp = rig.ctrl.get_experiment()
    exp.name = "Doxo plate"                          # a name typed on the Experiment page, nothing open
    rig.st["experiment_meta"] = _exp_mod.experiment_meta_dict(exp)
    rig.answers.append("cancel")
    press_the_x(rig.main)
    assert rig.main.isVisible()
    asked = _three_way_questions(rig)
    assert len(asked) == 1 and "plate parameters" in asked[0].text, rig.asked


# --------------------------------------------------------------------------------------------------------------
# Modified work: an experiment open, the well on screen edited
# --------------------------------------------------------------------------------------------------------------
def test_a_modified_well_is_asked_about_and_cancel_keeps_it(rig):
    _a_modified_well(rig)
    rig.answers.append("cancel")
    press_the_x(rig.main)
    assert rig.main.isVisible()
    asked = _three_way_questions(rig)
    assert [(a.save, a.discard) for a in asked] == [("Save", "Close Without Saving")], rig.asked
    assert "B3" in asked[0].text
    assert rig.st.get("_dirty")


def test_close_without_saving_a_modified_well_leaves_its_bundle_as_it_was(rig):
    bundle = _a_modified_well(rig)
    before = bundle.read_bytes()
    rig.answers.append("discard")
    press_the_x(rig.main)
    assert not rig.main.isVisible()
    assert bundle.read_bytes() == before


def test_save_waits_until_the_well_has_landed_then_closes(rig):
    """The write runs on a worker, as in the app: the window may close only once it has landed."""
    from raman.core import qt_worker
    from raman.core.qt_wait import wait_for
    bundle = _a_modified_well(rig)
    before = bundle.read_bytes()
    rig.answers.append("save")
    previous = qt_worker.set_synchronous(False)
    try:
        press_the_x(rig.main)
        assert wait_for(lambda: not rig.main.isVisible(), timeout_s=60), (rig.asked, rig.said)
    finally:
        qt_worker.set_synchronous(previous)
    assert rig.at_close == {"saving": False, "dirty": False}, "the window closed before the save landed"
    assert bundle.read_bytes() != before, "B3 was not re-saved"


def test_a_modified_well_whose_save_did_not_land_keeps_the_window_open(rig):
    _a_modified_well(rig)
    rig.tw._targeting_shared[_new_exp.SAVE_SESSION] = lambda: "well"      # pressed; nothing is written
    rig.answers.append("save")
    press_the_x(rig.main)
    assert rig.main.isVisible()
    assert any("not closed" in text for _kind, text in rig.said), rig.said


# --------------------------------------------------------------------------------------------------------------
# NOT SAVED: the experiment's index failed to write
# --------------------------------------------------------------------------------------------------------------
def _an_index_that_failed(rig, monkeypatch):
    """An experiment open whose index write failed: the title says NOT SAVED. ``drive["gone"] = False`` brings
    the drive back."""
    from raman.session import experiment_store as store
    rig.ctrl.new_experiment(str(rig.tmp / "Plate.rexp"), name="Plate")
    drive, real_write = {"gone": True}, store.write_index

    def _write(exp, *a, **k):
        if drive["gone"]:
            raise OSError("the drive is not there")
        return real_write(exp, *a, **k)
    monkeypatch.setattr(store, "write_index", _write)
    rig.ctrl.save_experiment()
    assert rig.st.get("experiment_saved") is False, "control: the title says NOT SAVED"
    return drive


def test_an_index_that_still_cannot_be_written_is_asked_about(rig, monkeypatch):
    _an_index_that_failed(rig, monkeypatch)
    rig.answers.append("cancel")
    press_the_x(rig.main)
    assert rig.main.isVisible()
    asked = _three_way_questions(rig)
    assert len(asked) == 1 and "Plate" in asked[0].text, rig.asked
    rig.answers.append("discard")
    press_the_x(rig.main)
    assert not rig.main.isVisible()


def test_an_index_that_is_written_on_the_retry_closes_without_a_question(rig, monkeypatch):
    from raman.session import experiment_store as store
    drive = _an_index_that_failed(rig, monkeypatch)
    index = store.index_path(str(rig.tmp / "Plate.rexp"))
    os.remove(index) if os.path.isfile(index) else None
    drive["gone"] = False                            # the drive is back
    press_the_x(rig.main)
    assert not rig.main.isVisible() and rig.asked == []
    assert os.path.isfile(index), "the retry did not write the index"


def test_save_on_an_index_that_still_fails_keeps_the_window_and_says_why(rig, monkeypatch):
    _an_index_that_failed(rig, monkeypatch)
    rig.answers.append("save")
    press_the_x(rig.main)
    assert rig.main.isVisible()
    assert any("drive is not there" in text for _kind, text in rig.said), rig.said


# --------------------------------------------------------------------------------------------------------------
# A background job still running
# --------------------------------------------------------------------------------------------------------------
def test_a_save_still_being_written_refuses_the_close_by_name(rig):
    """The Esc case: the save's Busy box is dismissed with Esc while the save writes, then the X."""
    from raman.core import qt_worker
    from raman.core.qt_wait import wait_for
    _a_modified_well(rig)
    previous = qt_worker.set_synchronous(False)
    try:
        rig.floppy()
        assert rig.st.get("_saving"), "control: the save is writing on its worker"
        rig.tw._hide_loading()                       # what Esc did to the Busy box
        press_the_x(rig.main)
        assert rig.main.isVisible(), "the X closed the app mid-save"
        assert rig.asked == []
        assert [kind for kind, _ in rig.said] == ["warn"] and "Saving" in rig.said[0][1], rig.said
        assert "still running" in rig.said[0][1]
        assert wait_for(lambda: not rig.st.get("_saving"), timeout_s=60)
    finally:
        qt_worker.set_synchronous(previous)


@pytest.mark.parametrize("task_name, named", [
    ("cell-figure-export", "cell spectra figure"),
    ("session-load", "Opening a session"),
    ("bf-load", "bright field"),
    ("ml-train", "Training a model"),
    ("a-job-added-later", "a-job-added-later"),
])
def test_a_background_job_still_running_refuses_the_close_by_name(rig, task_name, named):
    import threading
    from raman.core import qt_worker
    from raman.core.qt_wait import wait_for
    gate = threading.Event()
    previous = qt_worker.set_synchronous(False)
    try:
        task = qt_worker.run_task(lambda: gate.wait(30), name=task_name)
        press_the_x(rig.main)
        assert rig.main.isVisible(), f"the X closed the app while {task_name} ran"
        assert len(rig.said) == 1 and named in rig.said[0][1], rig.said
        gate.set()
        assert wait_for(lambda: task not in qt_worker._LIVE, timeout_s=30)
    finally:
        gate.set()
        qt_worker.set_synchronous(previous)
    press_the_x(rig.main)                            # the job has finished: nothing unsaved, so it closes
    assert not rig.main.isVisible()


def test_a_cancelled_job_does_not_hold_the_window_open(rig):
    import threading
    from raman.core import qt_worker
    gate = threading.Event()
    previous = qt_worker.set_synchronous(False)
    try:
        task = qt_worker.run_task(lambda: gate.wait(30), name="find_wells", group="find_wells")
        task.cancel()                                # superseded: nothing will land from it
        press_the_x(rig.main)
        assert not rig.main.isVisible() and rig.said == []
    finally:
        gate.set()
        qt_worker.set_synchronous(previous)


@contextlib.contextmanager
def _a_worker_running(name):
    """A real background worker under ``name``, its thread held until the block ends."""
    from raman.core import qt_worker
    from raman.core.qt_wait import wait_for
    gate = threading.Event()
    previous = qt_worker.set_synchronous(False)
    task = None
    try:
        task = qt_worker.run_task(lambda: gate.wait(30), name=name)
        yield task
    finally:
        gate.set()
        if task is not None:
            wait_for(lambda: task not in qt_worker._LIVE, timeout_s=30)
        qt_worker.set_synchronous(previous)


def test_segment_nuclei_still_running_refuses_the_close(rig):
    with _a_worker_running("nucleus-seg"):
        rig.st["_nuc_seg_running"] = True            # as Segment Nuclei sets it before its worker starts
        press_the_x(rig.main)
        assert rig.main.isVisible()
        assert len(rig.said) == 1 and "Segment Nuclei" in rig.said[0][1], rig.said


@pytest.mark.parametrize("flag", ["_nuc_seg_running", "_saving"])
def test_a_job_flag_left_set_with_no_worker_does_not_hold_the_window_forever(rig, flag):
    """Segment Nuclei and the save set their flag BEFORE their worker starts, so a failure in between leaves it
    set with nothing running. A refusal on the flag alone would then refuse every close for the rest of the
    session, and the only way out — Task Manager — loses the very work the refusal was protecting."""
    rig.st[flag] = True
    press_the_x(rig.main)
    assert not rig.main.isVisible() and rig.said == []


def test_every_box_the_close_puts_up_has_the_main_window_as_its_parent(rig):
    """A box with no parent can open behind the maximized main window, leaving the app looking frozen."""
    from raman.app import dialogs
    _load_a_never_saved_image(rig)
    rig.answers.append("save")                       # then the folder question, answered Cancel
    press_the_x(rig.main)
    with _a_worker_running("cell-figure-export"):
        press_the_x(rig.main)
    assert rig.main.isVisible()
    assert len(rig.owners) == 3, rig.owners          # the question, the folder picker, the refusal
    assert [dialogs.main_parent(o) for o in rig.owners] == [rig.main] * 3


def test_a_second_x_while_the_question_is_up_asks_nothing_more(rig):
    _load_a_never_saved_image(rig)
    rig.while_asked.append(lambda: press_the_x(rig.main))
    rig.answers.append("cancel")
    press_the_x(rig.main)
    _pump()
    assert rig.main.isVisible() and len(_three_way_questions(rig)) == 1, rig.asked


def test_windows_asking_while_the_question_is_up_is_refused_without_a_second_question(rig):
    _load_a_never_saved_image(rig)
    manager = _Manager()
    rig.while_asked.append(lambda: rig.guard.commit_data(manager))
    rig.answers.append("cancel")
    press_the_x(rig.main)
    _pump()
    assert manager.cancelled
    assert rig.main.isVisible() and len(_three_way_questions(rig)) == 1, rig.asked


def test_a_check_that_fails_asks_whether_to_close_anyway(rig, monkeypatch):
    from raman.app import dialogs
    from raman.app import work_on_screen as wos

    def _unreadable(*_a, **_k):
        raise RuntimeError("the state could not be read")
    monkeypatch.setattr(wos, "classify", _unreadable)
    rig.answers.append(False)
    press_the_x(rig.main)
    assert rig.main.isVisible()
    assert [a.kind for a in rig.asked] == ["confirm"] and "could not be read" in rig.asked[0].text
    assert dialogs.main_parent(rig.owners[0]) is rig.main
    rig.answers.append(True)
    press_the_x(rig.main)
    assert not rig.main.isVisible()


def _run_task_names():
    """Every ``name=`` given to ``run_task`` / ``run_in_thread`` in the app: a literal, or a module constant."""
    root = pathlib.Path(__file__).resolve().parents[1]
    found = {}
    for path in root.rglob("*.py"):
        if path.name.startswith("test_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        consts = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign)
                  for t in n.targets if isinstance(t, ast.Name) and isinstance(n.value, ast.Constant)}
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", ""))
                    in ("run_task", "run_in_thread")):
                continue
            for kw in node.keywords:
                if kw.arg != "name":
                    continue
                if isinstance(kw.value, ast.Constant):
                    found[kw.value.value] = f"{path.name}:{node.lineno}"
                elif isinstance(kw.value, ast.Name) and kw.value.id in consts:
                    found[consts[kw.value.id]] = f"{path.name}:{node.lineno}"
    return found


def test_every_background_job_is_named_or_known_to_lose_nothing():
    """A job added later must be DECIDED: named for the refusal, or listed as one that leaves nothing behind."""
    from raman.app import exit_guard
    names = _run_task_names()
    assert len(names) >= 30, f"the scan found too few jobs to be reading the code: {names}"
    undecided = {n: where for n, where in names.items()
                 if n not in exit_guard.JOB_NAMES and n not in exit_guard.LEAVES_NOTHING}
    assert not undecided, f"background jobs the close guard does not know about: {undecided}"


# --------------------------------------------------------------------------------------------------------------
# The Zoom Figure: its own unsaved flag, asked about first, outside AppState and the well's bundle
# --------------------------------------------------------------------------------------------------------------
def state_saved():
    """A window with nothing of its own to ask about: an experiment open and nothing edited."""
    return types.SimpleNamespace(_state={})


class _Record:
    """The three-way question, answered and remembered."""

    def __init__(self, answer="discard"):
        self.answer, self.asked = answer, []

    def __call__(self, owner, text, *, save_label, discard_label):
        self.asked.append((text, save_label, discard_label))
        return self.answer


def _figure_on(ctrl, *, unsaved=True, saves=True):
    """``ctrl`` as ``_make_zoom_figure_controller`` leaves it, with the presses of Save counted."""
    pressed = []
    ctrl.zoom_figure_unsaved = lambda: unsaved
    ctrl.zoom_figure_save = lambda: pressed.append(True) or saves
    return pressed


def test_close_asks_about_an_unsaved_figure():
    from raman.app import exit_guard
    record = _Record()
    ctrl = types.SimpleNamespace(zoom_figure_unsaved=lambda: True, experiment_folder=lambda: "Plate.rexp")
    assert exit_guard.settle_before_closing(state_saved(), ctrl, ask=record) and record.asked
    assert record.asked[0][1:] == (exit_guard.SAVE, exit_guard.CLOSE_WITHOUT_SAVING)


def test_the_figures_question_is_in_title_case_and_says_what_is_unsaved():
    from raman.app import exit_guard
    record = _Record()
    ctrl = types.SimpleNamespace(zoom_figure_unsaved=lambda: True, experiment_folder=lambda: "Plate.rexp")
    exit_guard.settle_before_closing(state_saved(), ctrl, ask=record)
    assert record.asked[0][0] == "The Zoom Figure Has Unsaved Changes. Save Them Before Closing?"


@pytest.mark.parametrize("answer, saves, closes, pressed", [("save", True, True, 1), ("save", False, False, 1),
                                                            ("discard", True, True, 0), ("cancel", True, False, 0)])
def test_each_answer_about_the_figure(answer, saves, closes, pressed):
    from raman.app import exit_guard
    ctrl = types.SimpleNamespace(experiment_folder=lambda: "Plate.rexp")
    saved = _figure_on(ctrl, saves=saves)
    assert exit_guard.settle_before_closing(state_saved(), ctrl, ask=_Record(answer)) is closes
    assert len(saved) == pressed


def test_a_controller_with_no_figure_asks_nothing_about_one():
    from raman.app import exit_guard
    record = _Record()
    ctrl = types.SimpleNamespace(experiment_folder=lambda: "Plate.rexp")
    assert exit_guard.settle_before_closing(state_saved(), ctrl, ask=record) and not record.asked


def test_a_clean_figure_closes_without_a_question(rig):
    _figure_on(rig.ctrl, unsaved=False)
    press_the_x(rig.main)
    assert not rig.main.isVisible() and rig.asked == []


def test_an_unsaved_figure_is_asked_about_and_cancel_keeps_the_window(rig):
    saved = _figure_on(rig.ctrl)
    rig.answers.append("cancel")
    press_the_x(rig.main)
    assert rig.main.isVisible() and len(_three_way_questions(rig)) == 1 and "Zoom Figure" in rig.asked[0].text and not saved


def test_two_questions_figure_first_and_cancel_at_the_second_keeps_the_window(rig):
    saved = _figure_on(rig.ctrl)
    _a_modified_well(rig)
    rig.answers.extend(["save", "cancel"])
    press_the_x(rig.main)
    asked = [a.text for a in _three_way_questions(rig)]
    assert len(asked) == 2 and "Zoom Figure" in asked[0] and "Well B3" in asked[1], asked
    assert saved and rig.main.isVisible() and rig.st.get("_dirty")


def test_cancel_at_the_first_of_two_questions_asks_no_more(rig):
    saved = _figure_on(rig.ctrl)
    _a_modified_well(rig)
    rig.answers.append("cancel")
    press_the_x(rig.main)
    assert len(_three_way_questions(rig)) == 1 and not saved and rig.main.isVisible()


def test_closing_without_saving_either_closes_and_presses_no_save(rig):
    saved = _figure_on(rig.ctrl)
    zip_path = _a_modified_well(rig)
    before = zip_path.read_bytes()
    rig.answers.extend(["discard", "discard"])
    press_the_x(rig.main)
    assert not rig.main.isVisible() and not saved and zip_path.read_bytes() == before


def test_save_at_the_second_question_saves_the_well_and_not_the_figure_again(rig):
    """The well's question presses the bus's floppy, which is never the tab's: on the tab that would save the figure twice and
    the well not at all."""
    from raman.core.qt_wait import wait_for
    saved = _figure_on(rig.ctrl)
    _a_modified_well(rig)
    rig.answers.extend(["discard", "save"])
    press_the_x(rig.main)
    assert wait_for(lambda: not rig.main.isVisible(), timeout_s=60), rig.said
    assert not saved and not rig.st.get("_dirty")


def test_an_unsaved_figure_blocks_windows_ending_the_session(rig):
    _figure_on(rig.ctrl)
    rig.answers.append("cancel")
    manager = _Manager()
    rig.guard.commit_data(manager)
    assert manager.cancelled
    _pump()
    assert len(_three_way_questions(rig)) == 1


def test_a_figure_exporting_refuses_the_close_by_name_ahead_of_any_question(rig):
    saved = _figure_on(rig.ctrl)
    with _a_worker_running("zoom-figure-export"):
        press_the_x(rig.main)
    assert rig.main.isVisible() and not rig.asked and not saved
    assert any("Exporting the zoom figure" in text for _kind, text in rig.said), rig.said


def test_a_figure_reading_does_not_hold_the_window(rig):
    """A reading only reads, and a file joins the figure once it has ended, so one cut off has placed nothing."""
    with _a_worker_running("zoom-figure-read"):
        press_the_x(rig.main)
    assert not rig.main.isVisible() and not rig.said


@pytest.fixture
def real_figure(_app, make_panel, fake_align, b1_pair, tmp_path, monkeypatch):
    """A real panel behind the real controller, read and saved, so that only what comes after can count as unsaved."""
    monkeypatch.setattr(zoom_check_view, "_SHOWN_PX", 440)      # These files are small, and a window of the real size is 12 MB of nothing.
    monkeypatch.setattr(zoom_check_view, "_STAIN_ROOM_PX", 128)
    project = tmp_path / "b1.zoomfigure.json"
    panel = add(make_panel(pick_save_path=lambda _suggested: str(project)), *b1_pair)
    assert panel.save_project() and not panel.is_unsaved()
    monkeypatch.setattr(zoom_figure_panel, "build_zoom_figure_panel", lambda **_kw: panel)
    exits = types.SimpleNamespace(experiment_folder=lambda: "Plate.rexp")
    controller = ne._make_zoom_figure_controller(show_central_override=lambda _widget: None, set_active_mode_style=lambda _name: None,
                                                 get_experiment=pytest.fail, experiment_folder=lambda: None, owner=None, cfg={},
                                                 exit_controller=exits)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(QtCore, "QCoreApplication", types.SimpleNamespace(instance=lambda: None))   # no connection to outlive this panel
        controller.switch()
    return types.SimpleNamespace(panel=panel, exits=exits, project=project)


def _moved_in_check_by_eye(figure, by=(20, 20)):
    stain = channel(figure.panel, "Hoechst")
    figure.panel.check.open(stain["id"])
    settled(figure.panel)
    moved = [stain["offset"][0] + by[0], stain["offset"][1] + by[1]]
    figure.panel.check.return_to((stain["id"], moved))
    return stain["offset"], moved


def _offset_in_the_project(figure):
    S, _notes = zp.load_project(figure.project)
    return next(c for c in S["wells"][0]["channels"] if c["name"] == "Hoechst")


def test_a_stain_moved_and_not_done_is_asked_about_though_the_figure_reads_saved(real_figure):
    from raman.app import exit_guard
    _moved_in_check_by_eye(real_figure)
    assert not real_figure.panel.is_unsaved() and real_figure.exits.zoom_figure_unsaved()
    record = _Record("cancel")
    assert not exit_guard.settle_before_closing(state_saved(), real_figure.exits, ask=record)
    asked = record.asked[0][0]
    assert "Check By Eye" in asked and "Save Presses Done" in asked and "Drops The Move" in asked and "Zoom Figure" in asked


def test_save_at_the_close_presses_done_so_a_moved_stain_lands(real_figure):
    from raman.app import exit_guard
    _start, moved = _moved_in_check_by_eye(real_figure)
    assert exit_guard.settle_before_closing(state_saved(), real_figure.exits, ask=_Record("save"))
    stain = _offset_in_the_project(real_figure)
    assert stain["offset"] == moved and stain["how"] == "Set By Hand"
    assert not real_figure.panel.check.is_open() and not real_figure.exits.zoom_figure_unsaved()


@pytest.mark.parametrize("answer, closes", [("cancel", False), ("discard", True)])
def test_the_other_answers_leave_the_project_and_the_view_as_they_were(real_figure, answer, closes):
    from raman.app import exit_guard
    start, moved = _moved_in_check_by_eye(real_figure)
    assert exit_guard.settle_before_closing(state_saved(), real_figure.exits, ask=_Record(answer)) is closes
    assert _offset_in_the_project(real_figure)["offset"] == start
    assert real_figure.panel.check.opened()[1] == moved and channel(real_figure.panel, "Hoechst")["offset"] == start


def test_a_stain_moved_out_and_back_is_asked_nothing_about(real_figure):
    from raman.app import exit_guard
    start, _moved = _moved_in_check_by_eye(real_figure)
    real_figure.panel.check.return_to((channel(real_figure.panel, "Hoechst")["id"], start))
    record = _Record()
    assert exit_guard.settle_before_closing(state_saved(), real_figure.exits, ask=record) and not record.asked


def test_a_number_being_typed_is_in_what_the_close_asks_about_and_saves(real_figure):
    from raman.app import exit_guard
    real_figure.panel.folds["Scale Bar"].set_open(True)
    real_figure.panel.findChild(QLineEdit, "field_pixel_size").setText("0.59")     # no Return and no focus out
    record = _Record("save")
    assert exit_guard.settle_before_closing(state_saved(), real_figure.exits, ask=record)
    assert record.asked[0][0] == "The Zoom Figure Has Unsaved Changes. Save Them Before Closing?"
    assert zp.load_project(real_figure.project)[0]["wells"][0]["scale"]["um_per_px"] == 0.59


# --------------------------------------------------------------------------------------------------------------
# Windows ending the session (restart, shutdown, log-off)
# --------------------------------------------------------------------------------------------------------------
def test_the_guard_listens_for_windows_ending_the_session(_app):
    from qtpy.QtCore import SIGNAL
    from raman.app import exit_guard
    signal = SIGNAL("commitDataRequest(QSessionManager&)")
    before = _app.receivers(signal)
    main = QMainWindow()
    exit_guard.install(main, controller=types.SimpleNamespace())
    try:
        assert _app.receivers(signal) == before + 1
    finally:
        _delete(main)
    assert _app.receivers(signal) == before, "the guard's connection outlived its window"


def test_windows_ending_the_session_with_unsaved_work_is_cancelled_then_asked(rig):
    _load_a_never_saved_image(rig)
    rig.answers.append("cancel")
    manager = _Manager()
    rig.guard.commit_data(manager)
    assert manager.cancelled, "Windows was let end the session over unsaved work"
    _pump()
    assert len(_three_way_questions(rig)) == 1, rig.asked
    assert rig.main.isVisible()


def test_windows_is_told_why_and_the_reason_is_taken_back_once_answered(rig, monkeypatch):
    """The "preventing shutdown" screen names the reason; once the question is answered the reason goes."""
    from raman.app import exit_guard
    calls = []

    class _User32:
        def ShutdownBlockReasonCreate(self, hwnd, text):
            calls.append(("create", text))
            return 1

        def ShutdownBlockReasonDestroy(self, hwnd):
            calls.append(("destroy",))
            return 1
    monkeypatch.setattr(exit_guard, "_user32", lambda: _User32())
    _load_a_never_saved_image(rig)
    rig.answers.append("cancel")
    rig.guard.commit_data(_Manager())
    assert calls == [("create", "There is unsaved work.")]
    _pump()
    assert calls == [("create", "There is unsaved work."), ("destroy",)]
    press_the_x(rig.main)                            # an ordinary X afterwards gives Windows no reason
    assert calls == [("create", "There is unsaved work."), ("destroy",)]


def test_windows_ending_a_clean_session_is_let_through(rig):
    manager = _Manager()
    rig.guard.commit_data(manager)
    _pump()
    assert not manager.cancelled and rig.asked == [] and rig.said == []


def test_windows_ending_the_session_while_a_job_runs_is_cancelled(rig):
    manager = _Manager()
    with _a_worker_running("nucleus-seg"):
        rig.st["_nuc_seg_running"] = True
        rig.guard.commit_data(manager)
        _pump()
    assert manager.cancelled
    assert len(rig.said) == 1 and "Segment Nuclei" in rig.said[0][1], rig.said


# --------------------------------------------------------------------------------------------------------------
# main() installs it
# --------------------------------------------------------------------------------------------------------------
def test_main_installs_the_guard_on_the_main_window():
    """Checked against the source of ``main`` because the alternative is booting the whole app, which needs the
    OpenGL context this platform does not have; ``gui_flows --flow close_with_unsaved_work`` boots it."""
    import inspect
    src = inspect.getsource(ne.main)
    assert "_exit_guard.install(viewer.window._qt_window" in src, (
        "main() no longer installs the close guard: the X would drop unsaved work without a word")
