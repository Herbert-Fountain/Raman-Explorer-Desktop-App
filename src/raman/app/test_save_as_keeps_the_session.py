"""Creating an experiment must KEEP the work that is already on screen.

OPERATOR REPORT 2026-09-28 (Herb): "there is an issue where when I save a new experiment but after
loading the images and performing cell segmentation and placing blanks that the app prompts me with this
error" — the error being the well-swap guard, *"The current well has unsaved changes. Switch wells and
discard them?"*, on the very next click.

**The guard was telling the truth**, which is why these tests are about the SAVE and not about the
dialog. "Save a new experiment" is File ▸ Save As with nothing open — the app's only experiment-creation
route — and until 2026-09-28 that branch wrote ``experiment.json`` and nothing else: the bright field,
the segmentation and the blanks stayed in memory. Measured on the reproduction, the folder the operator
had just named held exactly one file. Answering Yes to the dialog then took the cells from 25 to 0 and
the blanks from 3 to 0 with no file anywhere holding them.

So there are two halves here, and both are tested:

* the CREATION route now saves the session into the folder it just made, and leaves the state clean, so
  the title bar and the dirty flag agree (:mod:`raman.app.new_experiment`);
* the GUARD still bites. A route that does NOT save must still warn before a swap discards the work,
  because a swap is unrecoverable. The last test here is that warning, and it must never be deleted to
  make a prompt go away.

Driven through the REAL objects — a real ``TargetingWindow`` built offscreen, a real ``AppState``, the
real experiment controller, the real floppy from ``_make_session_toolbar_ops``, the real session writer
and a real folder under ``tmp_path``. ``raman.core.qt_wait.wait_for`` pumps the loop while the write
lands (``QTest.qWait`` starves the worker).
"""
import os
import types
import zipfile

import numpy as np
import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.app import napari_explorer as ne
from raman.app import new_experiment as _new_exp

_HW = (96, 128)


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _bf_file(path):
    """A bright field whose every pixel is its own value, so a round-trip cannot pass by accident."""
    y, x = np.mgrid[0:_HW[0], 0:_HW[1]]
    tifffile.imwrite(str(path), (1000 + 151 * y + x).astype(np.uint16))
    return str(path)


def _cells():
    """Nine cells, each an 8 x 8 outline at its own place — the shape a segmentation pass leaves."""
    out, cid = [], 1
    for cy in range(16, _HW[0], 32):
        for cx in range(16, _HW[1], 40):
            out.append({"id": cid, "x": float(cx), "y": float(cy), "area_px": 64.0,
                        "outline": [[cx - 4, cy - 4], [cx + 4, cy - 4], [cx + 4, cy + 4],
                                    [cx - 4, cy + 4]]})
            cid += 1
    return out


@pytest.fixture
def rig(_app, tmp_path, monkeypatch):
    """Herb's sequence up to the save: a bright field loaded, cells segmented, blanks placed, and NO
    experiment open — the cold start his "save a new experiment" begins from."""
    from raman.app import dialogs
    from raman.app.test_napari_explorer_helpers import _experiment_controller_deps
    from raman.app.test_well_swap import _FakeEW
    from raman.session import session_io
    from raman.targeting.test_opening_a_slide_cut_well import _real_window
    # The bootstrap experiment is read from the module-global current session path, which an earlier
    # test in the same run can leave set; start from no open session, as a cold start really is.
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    asked = []
    for name in ("choose_item", "confirm", "question", "text_input", "get_save_file",
                 "get_open_file", "get_experiment_or_session"):
        monkeypatch.setattr(dialogs, name, _fails(asked, name))
    # Since 2026-10-02 creating an experiment around an image ASKS which well it is, with nothing preset
    # (Herb), and a question nobody answers files NOTHING — it is recorded as asked-and-unanswered and the
    # floppy refuses, rather than filing the image as a slide by default (review 2026-10-02). His report was
    # about Well B5 of a 24-well plate. A new experiment is 6 x 3 since 2026-10-22 (Herb), which has no B5,
    # so B3 stands in for it; every other question is still refused and recorded.
    from raman.app import image_layout_dialog as _ild
    from raman.session import image_layout as _il
    monkeypatch.setattr(_ild, "ask_layout", lambda owner, **kw: (_il.ONE_WELL, "B3"))
    warned = []
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: warned.append(str(a[1]) if len(a) > 1 else a))

    tw = _real_window()
    st = tw._state
    logs = []
    real_log = tw._log
    tw._log = lambda msg, color=None: (logs.append((str(msg), color)), real_log(msg, color=color))[1]
    bf_path = _bf_file(tmp_path / "bf.tif")
    tw._apply_bf_loaded(tw._read_bf_arrays(bf_path))
    st["mosaic_cells"] = _cells()                      # the segmentation pass's own savable write
    spin = getattr(tw, "_blank_spin", None)
    if spin is not None:
        spin.setValue(3)
    for (bx, by) in ((2, 2), (_HW[1] - 3, 2), (2, _HW[0] - 3)):
        tw._place_or_remove_blank(float(bx), float(by))      # the real blank-placing route

    deps, calls = _experiment_controller_deps()
    deps["targeting_window"] = tw
    deps["explore_window"] = _FakeEW()
    deps["open_targeting_setup_window"] = lambda: None
    ctrl = ne._make_experiment_controller(**deps)
    floppy, _save_as = ne._make_session_toolbar_ops(
        lambda: None, {"save": lambda save_as=False: tw._save_session(save_as=save_as)},
        targeting_shared=tw._targeting_shared, controller=ctrl)
    return types.SimpleNamespace(tw=tw, st=st, ctrl=ctrl, floppy=floppy, bf_path=bf_path,
                                 asked=asked, warned=warned, logs=logs, calls=calls,
                                 dest=str(tmp_path / "Doxo 40x Well B5 9_28_26.rexp"))


def _fails(asked, name):
    """Every question the app can put to the operator is RECORDED and then answered as a refusal, so a
    prompt sneaking into the save route shows up as a recorded question rather than a hang."""
    def _ask(*a, **k):
        asked.append((name, str(a[1:3])[:160]))
        return ("", False) if name in ("text_input", "choose_item") else False
    return _ask


def _wire_the_floppy(rig):
    """What ``main()`` does: publish the floppy on the shared bus, where the creation route reads it."""
    rig.tw._targeting_shared[_new_exp.SAVE_SESSION] = rig.floppy


def _settle(rig):
    from raman.core.qt_wait import wait_for
    assert wait_for(lambda: not rig.st.get("_saving"), timeout_s=60), "the session save never finished"
    assert wait_for(lambda: not rig.st.get("_dirty"), timeout_s=10), (
        f"the save left the state dirty; the log said {rig.logs[-3:]}")


def _bundles(folder):
    return sorted(os.path.relpath(os.path.join(r, f), folder)
                  for r, _d, fs in os.walk(folder) for f in fs if f.endswith(".zip"))


# --------------------------------------------------------------------------------------------------
# The data-loss half: the creation route must write the work, not only the index.
# --------------------------------------------------------------------------------------------------
def test_save_as_with_nothing_open_writes_the_session_into_the_new_experiment(rig):
    """The folder the operator just named holds their work, not just ``experiment.json``.

    This is the whole bug. Before the fix the assertion below found ``[]``: one file on disk, and the
    bright field, the 9 cells and the 3 blanks in memory only.
    """
    _wire_the_floppy(rig)
    assert rig.st.get("_dirty"), "control: the work on screen is unsaved before the Save As"
    status = rig.ctrl.save_experiment_as(rig.dest, name="Doxo 40x Well B5 9_28_26")
    assert status.get("saved") is True
    _settle(rig)
    assert _bundles(rig.dest), (
        "File ▸ Save As created the experiment and wrote the session NOWHERE — the segmentation and "
        f"the blanks exist only in memory. On disk: {sorted(os.listdir(rig.dest))}")
    assert rig.asked == [], f"the creation route must ask nothing but which well this is: {rig.asked}"
    assert _bundles(rig.dest) == [os.path.join("wells", "B3.zip")], _bundles(rig.dest)


def test_the_saved_session_really_holds_the_segmentation_and_the_blanks(rig):
    """Not just *a* zip: the bundle carries the cells and the blanks, counted off disk.

    Read as the session format stores them — the cells as rows of ``mosaic_cells.csv``, the blanks as
    ``blank_px.json`` — so a bundle that exists but is empty of the work fails here. (The full key-by-key
    round-trip through the real loader is in the 2026-09-28 notebook entry's measurements; this is the
    cheap standing guard.)
    """
    import csv
    import io
    import json
    _wire_the_floppy(rig)
    rig.ctrl.save_experiment_as(rig.dest, name="Doxo")
    _settle(rig)
    bundle = os.path.join(rig.dest, _bundles(rig.dest)[0])
    with zipfile.ZipFile(bundle) as zf:
        names = set(zf.namelist())
        assert {"mosaic_cells.csv", "blank_px.json"} <= names, sorted(names)
        rows = list(csv.DictReader(io.StringIO(zf.read("mosaic_cells.csv").decode("utf-8"))))
        blanks = json.loads(zf.read("blank_px.json").decode("utf-8"))
    assert len(rows) == 9, f"the 9 segmented cells are in the bundle, not {len(rows)}"
    assert len(blanks) == 3, f"the 3 blanks are in the bundle, not {len(blanks)}"


def test_save_as_with_nothing_open_leaves_the_state_clean_and_the_title_saved(rig):
    """The dirty flag and the title bar agree with the disk once the write lands.

    Herb's screenshot is the disagreement: "— Unsaved changes" over a folder he had just saved into.
    """
    _wire_the_floppy(rig)
    rig.ctrl.save_experiment_as(rig.dest, name="Doxo 40x Well B5 9_28_26")
    _settle(rig)
    assert rig.st.get("_dirty") is False
    assert str(rig.st.get("_title_shown") or "").endswith("Saved"), rig.st.get("_title_shown")


def test_save_as_reports_that_the_session_is_being_written(rig):
    """The note the status box shows says the session is being written, not that it has landed.

    The write is asynchronous, so claiming it landed would be a lie the operator could act on by
    closing the app. The title going to Saved is what says it landed.
    """
    _wire_the_floppy(rig)
    status = rig.ctrl.save_experiment_as(rig.dest, name="Doxo")
    assert "session" in str(status.get("note") or "").lower(), status
    _settle(rig)


def test_save_as_with_no_image_on_screen_still_just_creates_the_experiment(rig):
    """Nothing loaded -> no session is invented, and the note is the plain one.

    The floppy already refuses to build a session out of nothing (the 2026-07-29 report); the creation
    route must not reach it at all, because reaching it CONSTRUCTS the panel and its state.
    """
    _wire_the_floppy(rig)
    rig.st["bf_img"] = None
    status = rig.ctrl.save_experiment_as(rig.dest, name="Doxo")
    assert status.get("saved") is True
    assert _bundles(rig.dest) == [], "nothing on screen must not produce a session bundle"
    assert "session" not in str(status.get("note") or "").lower(), status


def test_save_as_without_a_saver_on_the_bus_still_creates_the_experiment(rig):
    """No floppy published yet (a window with no bus, a test double) -> the experiment is still made.

    ``session_saver`` returning ``None`` is a real answer, not a failure: the creation must not depend
    on wiring that may not be there, and the operator is not told a session was saved when none was.
    """
    assert _new_exp.session_saver(rig.tw) is None, "control: nothing published the floppy"
    status = rig.ctrl.save_experiment_as(rig.dest, name="Doxo")
    assert status.get("saved") is True and os.path.isdir(rig.dest)
    assert "session" not in str(status.get("note") or "").lower(), status


def test_main_publishes_the_floppy_on_the_shared_bus():
    """``main()`` must put the floppy where the creation route reads it.

    The controller is built BEFORE the floppy exists, so the floppy cannot be an argument to it; the
    shared bus is the seam, and a rename on either side would silently disarm the fix. Checked against
    the source of ``main`` because the only alternative is booting the whole app.
    """
    import inspect
    src = inspect.getsource(ne.main)
    assert f"[{_new_exp.__name__.rsplit('.', 1)[1]}.SAVE_SESSION]" in src.replace(
        "_new_experiment.SAVE_SESSION", "new_experiment.SAVE_SESSION"), (
        "main() no longer publishes the floppy under new_experiment.SAVE_SESSION, so File ▸ Save As "
        "has no way to save the session it just created a folder for")


# --------------------------------------------------------------------------------------------------
# The guard half: it must keep biting. A swap DISCARDS the outgoing well's unsaved work.
# --------------------------------------------------------------------------------------------------
def test_the_swap_still_warns_when_the_work_was_never_saved(rig, monkeypatch):
    """Work made and NEVER saved, then a well swap -> the operator is warned and the work survives.

    This is the test that must not be sacrificed to stop a prompt appearing. The fix above makes one
    ROUTE save; every other way of arriving at a swap with unsaved work still has to be caught here,
    because the swap is unrecoverable.
    """
    from raman.app import dialogs
    rig.ctrl.new_experiment(rig.dest, name="Doxo")     # a folder to swap wells inside
    rig.st["mosaic_cells"] = _cells()                  # dirty again: the work the swap would discard
    assert rig.st.get("_dirty"), "control: there really is unsaved work"
    seen = []
    monkeypatch.setattr(dialogs, "confirm",
                        lambda owner, text, **k: (seen.append(str(text)), False)[1])
    rig.ctrl.on_open_well("B3")
    assert seen and "unsaved changes" in seen[0].lower(), (
        f"the swap discarded unsaved work without warning: {seen}")
    assert rig.ctrl.get_experiment().active_well_id != "B3", "a declined warning aborts the swap"
    assert len(rig.st.get("mosaic_cells") or []) == 9, "the declined swap kept the work on screen"


# --------------------------------------------------------------------------------------------------
# File ▸ New Experiment over this same never-named work (spec 2026-10-20 §3.2 step 3): the real window, the
# real controller and the real floppy save the image as an experiment, then the blank one is named and shown.
# --------------------------------------------------------------------------------------------------
def _new_experiment_answers(rig, monkeypatch, *paths):
    from raman.app import dialogs
    titles, queue = [], [str(p) for p in paths]
    monkeypatch.setattr(dialogs, "get_save_file",
                        lambda _o, title, **k: (titles.append(title), queue.pop(0) if queue else "")[1])
    monkeypatch.setattr(dialogs, "save_discard_cancel", lambda *a, **k: "save")
    said = []
    for kind in ("error", "info"):
        monkeypatch.setattr(dialogs, kind, lambda _o, msg, kind=kind: said.append((kind, str(msg))))
    return titles, said


def test_saving_a_never_named_image_files_it_then_makes_the_blank_one(rig, tmp_path, monkeypatch):
    from raman.app import recent_experiments as rx
    from raman.session import experiment_store as store
    _wire_the_floppy(rig)
    old, new = tmp_path / "Old.rexp", tmp_path / "New.rexp"
    titles, said = _new_experiment_answers(rig, monkeypatch, old, new)
    assert ne._start_new_experiment(controller=rig.ctrl) is True, (said, rig.warned, rig.logs[-3:])
    assert titles == ["Save experiment as", "New Experiment"]
    assert os.path.isfile(old / "wells" / "B3.zip"), _bundles(str(old))
    assert os.path.normcase(rig.ctrl.experiment_folder()) == os.path.normcase(str(new))
    assert not store.load_experiment(str(new)).wells
    assert [os.path.normcase(os.path.abspath(p)) for p in rx.entries()[:2]] == [
        os.path.normcase(os.path.abspath(new)), os.path.normcase(os.path.abspath(old))]
    assert rig.st.get("bf_img") is None


def test_a_never_named_image_that_did_not_land_closes_nothing(rig, tmp_path, monkeypatch):
    rig.tw._targeting_shared[_new_exp.SAVE_SESSION] = lambda: "well"     # pressed; nothing is written
    old, new = tmp_path / "Old.rexp", tmp_path / "New.rexp"
    titles, _said = _new_experiment_answers(rig, monkeypatch, old, new)
    assert ne._start_new_experiment(controller=rig.ctrl) is False
    assert titles == ["Save experiment as"]
    assert os.path.normcase(rig.ctrl.experiment_folder()) == os.path.normcase(str(old))
    assert not new.exists()
    assert rig.st.get("bf_img") is not None and rig.st.get("_dirty")
