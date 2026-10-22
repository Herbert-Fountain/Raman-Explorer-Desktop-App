"""Work INSIDE an experiment: with none open, the app OFFERS one, asks which well the image on screen is
(nothing preset), files it there — and never shows one well's data under another well's name.

OPERATOR REPORT 2026-10-02 (Herb): the plate did not change after he saved a well in Targeting Setup, and
every plate well he clicked opened A1's data. He was working with no experiment open, where the plate is a
derived read-out and a well click silently showed the image on screen. His decisions: work inside an
experiment (offer one on the first well click or one-well save), ALWAYS ask which well the image is with
no preset, and say plainly when nothing is filed.

Driven through the REAL objects — a real ``TargetingWindow`` built offscreen, the real experiment
controller, the real floppy from ``_make_session_toolbar_ops``, the real session writer, a real folder
under ``tmp_path``. Only the three questions are answered from the test: the offer box (Qt's own
``QMessageBox`` built by the app, with only its blocking ``exec`` replaced), the folder question, and the
which-well question (``image_layout_dialog.ask_layout``, whose arguments are recorded so "no preset" is a
measured fact).
"""
import json
import os
import types
import zipfile

import pytest
from qtpy.QtWidgets import QApplication, QMessageBox

from raman.app import napari_explorer as ne
from raman.app import new_experiment as _new_exp
from raman.app import work_in_an_experiment as _wie
from raman.app.test_save_as_keeps_the_session import _bf_file, _cells
from raman.session import image_layout as _il

_YES, _NO, _CANCEL = (QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No,
                      QMessageBox.StandardButton.Cancel)


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def rig(_app, tmp_path, monkeypatch):
    """No experiment open, Herb's one-well image on screen with its cells; the floppy wired on the bus."""
    from raman.app import dialogs
    from raman.app import image_layout_dialog as _ild
    from raman.app.test_napari_explorer_helpers import _experiment_controller_deps
    from raman.app.test_well_swap import _FakeEW
    from raman.session import session_io
    from raman.targeting.test_opening_a_slide_cut_well import _real_window
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    monkeypatch.setattr(_wie, "ASK_DISABLED", False)
    r = types.SimpleNamespace(boxes=[], box_answers=[], asked=[], layout=(_il.UNANSWERED, None),
                              save_paths=[], save_asks=[], warned=[], errors=[], logs=[], session_saves=[])

    def _exec(box, *a, **k):
        r.boxes.append({"text": box.informativeText(),
                        "buttons": [box.button(b).text() for b in (_YES, _NO, _CANCEL) if box.button(b)]})
        return r.box_answers.pop(0) if r.box_answers else _CANCEL
    for name in ("exec", "exec_"):
        monkeypatch.setattr(QMessageBox, name, _exec)

    def _ask_layout(owner, **kw):
        r.asked.append(kw)
        return r.layout
    monkeypatch.setattr(_ild, "ask_layout", _ask_layout)
    def _get_save_file(*a, **k):
        r.save_asks.append((str(a[1]) if len(a) > 1 else "", str(k.get("start_dir") or "")))
        return r.save_paths.pop(0) if r.save_paths else ""
    monkeypatch.setattr(dialogs, "get_save_file", _get_save_file)
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: r.warned.append(str(a[1]) if len(a) > 1 else a))
    monkeypatch.setattr(dialogs, "error", lambda *a, **k: r.errors.append(str(a[1]) if len(a) > 1 else a))

    tw = _real_window()
    real_log = tw._log
    tw._log = lambda msg, color=None: (r.logs.append((str(msg), color)), real_log(msg, color=color))[1]
    r.bf_path = _bf_file(tmp_path / "Well A1 Bright Field 40x.tif")
    tw._apply_bf_loaded(tw._read_bf_arrays(r.bf_path))
    tw._state["mosaic_cells"] = _cells()
    deps, r.calls = _experiment_controller_deps()
    deps["targeting_window"] = tw
    deps["explore_window"] = _FakeEW()
    deps["open_targeting_setup_window"] = lambda: None
    r.ctrl = ne._make_experiment_controller(**deps)

    def _session_save(save_as=False):
        r.session_saves.append(save_as)
        tw._save_session(save_as=save_as)
    r.floppy, r.toolbar_save_as = ne._make_session_toolbar_ops(
        lambda: None, {"save": _session_save}, targeting_shared=tw._targeting_shared, controller=r.ctrl)
    tw._targeting_shared[_new_exp.SAVE_SESSION] = r.floppy
    r.tw, r.st = tw, tw._state
    r.dest = str(tmp_path / "Herb Plate.rexp")
    return r


def _settle(rig, clean=True):
    from raman.core.qt_wait import wait_for
    assert wait_for(lambda: not rig.st.get("_saving"), timeout_s=60), "the session save never finished"
    if clean:
        assert wait_for(lambda: not rig.st.get("_dirty"), timeout_s=10), f"still dirty: {rig.logs[-3:]}"


def _bundles(folder):
    return sorted(os.path.relpath(os.path.join(r, f), folder).replace("\\", "/")
                  for r, _d, fs in os.walk(folder) for f in fs if f.endswith(".zip"))


def _said(rig):
    return " ".join(m for m, _c in rig.logs)


def _select(rig, well):
    """Select ``well`` on the real plate widget the controller builds (what a click does)."""
    root = rig.ctrl.build_widget()
    root._experiment_panel._on_well_selected(well)
    return root._experiment_panel


# --- the floppy ----------------------------------------------------------------------------------

def test_the_first_save_offers_an_experiment_and_files_the_image_under_the_well_asked(rig):
    """Herb's sequence: one already-cropped well, no experiment, Save → the offer → Create → where → which
    well (nothing preset) → B3 → ``wells/B3.zip``, the open well, named in the title."""
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.box_answers.append(_YES)
    rig.save_paths.append(rig.dest)
    rig.layout = (_il.ONE_WELL, "B3")
    rig.floppy()
    _settle(rig)
    assert len(rig.boxes) == 1, rig.boxes
    box = rig.boxes[0]
    assert "No experiment is open" in box["text"] and "which well" in box["text"], box
    assert box["buttons"] == [_wie.CREATE_LABEL, "Cancel"], box["buttons"]
    assert os.path.normcase(str(rig.ctrl.experiment_folder())) == os.path.normcase(rig.dest)
    assert len(rig.asked) == 1, rig.asked
    asked = rig.asked[0]
    assert asked.get("active_well") is None and "selected_well" not in asked, asked
    assert asked.get("prompt") and asked.get("preset") == _il.ONE_WELL, asked
    assert _bundles(rig.dest) == ["wells/B3.zip"], _bundles(rig.dest)
    exp = rig.ctrl.get_experiment()
    assert exp.active_well_id == "B3" and rig.st.get("active_well_id") == "B3"
    title = str(rig.st.get("_title_shown") or "")
    assert "Well B3" in title and title.endswith("Saved"), title


def test_declining_the_save_offer_saves_nothing_and_says_so(rig):
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.box_answers.append(_CANCEL)
    rig.floppy()
    assert len(rig.boxes) == 1 and rig.ctrl.experiment_folder() is None
    assert rig.session_saves == [], "a session was saved after Cancel"
    assert _wie.SAVE_DECLINED in _said(rig), _said(rig)


def test_the_offer_has_no_way_to_save_outside_an_experiment_and_is_put_on_every_press(rig, tmp_path):
    """HERB, 2026-10-10: "Even if a user saves a single well, the save should be as an experiment that just
    contains a single well." So the offer's middle button — "Save Without an Experiment", which wrote the
    1.03 GB loose bundle he could then not find — is gone: Create, or Cancel and nothing is written. And the
    offer is put on EVERY press, not only the first of an image, because the condition that silenced it was
    "this image already has a file of its own", which only a loose save could make true."""
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.box_answers.append(_CANCEL)
    rig.floppy()
    assert rig.boxes[0]["buttons"] == [_wie.CREATE_LABEL, "Cancel"], rig.boxes[0]["buttons"]
    assert rig.session_saves == [] and rig.save_asks == [], f"{rig.session_saves} {rig.save_asks}"
    assert not list(tmp_path.glob("*.zip")), f"a session was written anyway: {list(tmp_path.glob('*.zip'))}"
    rig.box_answers.append(_CANCEL)
    rig.floppy()
    assert len(rig.boxes) == 2, f"the second press was not offered an experiment: {rig.boxes}"


def test_a_slide_is_offered_an_experiment_too_and_kept_in_it_as_a_slide(rig, tmp_path):
    """A slide used to be the one image a save could still write loose: it has no single well, so it was not
    offered. It is offered now — its own wording, promising no well question — and accepting keeps it in the
    experiment as a slide, which is where ``new_experiment.file_the_image_on_screen`` already put it."""
    from raman.session import experiment_store as _store
    _il.record_answer(rig.st, _il.SLIDE)
    rig.box_answers.append(_YES)
    rig.save_paths.append(rig.dest)
    rig.floppy()
    _settle(rig)
    assert len(rig.boxes) == 1, rig.boxes
    assert "slide" in rig.boxes[0]["text"] and "which well" not in rig.boxes[0]["text"], rig.boxes[0]
    assert rig.asked == [], f"a slide was asked which well it is: {rig.asked}"
    assert os.path.normcase(str(rig.ctrl.experiment_folder())) == os.path.normcase(rig.dest)
    assert _bundles(rig.dest) and all(b.startswith(f"{_store.SLIDES_DIR}/") for b in _bundles(rig.dest)), \
        _bundles(rig.dest)


def test_a_slide_offer_declined_writes_nothing(rig, tmp_path):
    _il.record_answer(rig.st, _il.SLIDE)
    rig.box_answers.append(_CANCEL)
    rig.floppy()
    assert len(rig.boxes) == 1 and rig.ctrl.experiment_folder() is None
    assert rig.session_saves == [] and not list(tmp_path.glob("*.zip")), rig.session_saves


def test_the_session_save_as_shortcut_is_offered_an_experiment_too(rig, tmp_path):
    """Ctrl+Shift+S writes a session under a typed name — the last operator route to a loose bundle once the
    floppy's standalone button went. It goes through the same offer, so there is ONE rule: with no
    experiment open, a save creates one."""
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.box_answers.append(_CANCEL)
    rig.toolbar_save_as()
    assert len(rig.boxes) == 1 and rig.boxes[0]["buttons"] == [_wie.CREATE_LABEL, "Cancel"], rig.boxes
    assert rig.session_saves == [] and not list(tmp_path.glob("*.zip")), rig.session_saves
    assert _wie.SAVE_DECLINED in _said(rig), _said(rig)


# --- a plate click ---------------------------------------------------------------------------------

def test_a_plate_click_with_no_experiment_is_offered_and_a_decline_shows_nothing_of_that_well(rig):
    """Select B2 and switch tab: the offer; Not Now; the switch goes on to the image on screen with a plain
    line that it is NOT B2 and nothing is filed — and the selection is let go, so the next tab press does
    not ask again."""
    _select(rig, "B2")
    rig.box_answers.append(_NO)
    assert rig.ctrl.follow_selection("Targeting Setup") is True
    assert len(rig.boxes) == 1 and "well B2" in rig.boxes[0]["text"], rig.boxes
    assert rig.boxes[0]["buttons"] == [_wie.CREATE_LABEL, _wie.NOT_NOW_LABEL], rig.boxes[0]["buttons"]
    said = _said(rig)
    assert "Well B2 was not opened" in said and "not filed" in said, said
    assert os.path.basename(rig.bf_path) in said, "the line does not say what IS on screen"
    assert rig.ctrl.experiment_folder() is None
    assert getattr(rig.ctrl.get_experiment(), "active_well_id", None) is None
    assert rig.ctrl.follow_selection("Targeting Setup") is True
    assert len(rig.boxes) == 1, "the declined offer was put again on the next tab press"


def test_a_declined_double_click_hands_the_plate_its_sentence(rig):
    rig.box_answers.append(_NO)
    said = rig.ctrl.on_open_well("B2")
    assert isinstance(said, str) and "B2" in said and "not filed" in said, said
    assert "Targeting Setup" not in rig.calls["routed"], rig.calls["routed"]


def test_accepting_from_a_plate_click_files_the_image_then_opens_the_well_clicked(rig):
    """Create from a click on C3 with Herb's image on screen: it is filed under the well he names (B3),
    saved there, and then C3 — the well he clicked — opens, empty, with nothing asked."""
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.box_answers.append(_YES)
    rig.save_paths.append(rig.dest)
    rig.layout = (_il.ONE_WELL, "B3")
    assert rig.ctrl.on_open_well("C3") is None
    _settle(rig, clean=False)
    assert _bundles(rig.dest) == ["wells/B3.zip"], _bundles(rig.dest)
    exp = rig.ctrl.get_experiment()
    assert exp.active_well_id == "C3", exp.active_well_id
    assert rig.st.get("bf_img") is None, "C3 opened showing the image filed under B3"
    assert rig.calls["routed"][-1:] == ["Targeting Setup"], rig.calls["routed"]
    assert rig.warned == [] and rig.errors == [], (rig.warned, rig.errors)


def test_the_plates_own_read_out_of_the_session_on_screen_is_not_offered(rig, tmp_path, monkeypatch):
    """With no experiment open the derived plate shows the loose session it was opened from as "A1". A
    click on it shows that session — which is what the plate says it is — so it is not offered anything."""
    from raman.session import session_io
    loose = tmp_path / "loose.zip"
    with zipfile.ZipFile(loose, "w") as z:
        z.writestr("manifest.json", json.dumps({}))
    monkeypatch.setattr(session_io, "_current_session_path", str(loose), raising=False)
    rig.st["session_path"] = str(loose)
    rig.st["_session_bf_path"] = rig.st["bf_path"]          # what reopening it records: the image it holds
    _select(rig, "A1")
    assert rig.ctrl.follow_selection("Targeting Setup") is True
    assert rig.boxes == [], rig.boxes


# --- File ▸ Save As, the same route --------------------------------------------------------------

def test_save_as_asks_which_well_a_one_well_image_is_and_files_it_there(rig):
    """Before 2026-10-02 this image was refused ("no well of the experiment is open") and the note said
    the session was "being written into it". Now the well is asked, and it is filed."""
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.layout = (_il.ONE_WELL, "D6")
    status = rig.ctrl.save_experiment_as(rig.dest, name="Herb Plate")
    _settle(rig)
    assert status.get("session") == "written", status
    assert _bundles(rig.dest) == ["wells/D6.zip"], _bundles(rig.dest)
    assert len(rig.asked) == 1 and "selected_well" not in rig.asked[0], rig.asked


def test_save_as_says_the_session_was_refused_when_the_floppy_refused(rig, tmp_path):
    """The one-well answer with the well question declined: the floppy refuses ("unfiled: no well open"),
    and Save As must say the image was NOT saved — measured on the real A1 session, it said "the session
    on screen is being written into it" whenever the session was clean before the press."""
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.st["_dirty"] = False                    # clean before the press: the case that used to lie
    rig.layout = (_il.UNANSWERED, None)
    status = rig.ctrl.save_experiment_as(rig.dest, name="Herb Plate")
    assert status.get("session") == "refused", status
    assert "being written" not in str(status.get("note")), status
    assert _bundles(rig.dest) == [], _bundles(rig.dest)


def test_creating_around_a_reopened_loose_session_files_it_once_not_also_as_A1(rig, tmp_path, monkeypatch):
    """A session reopened from a loose ``.zip`` is the plate's "A1" by fiat. Created around, it is filed
    under the well the operator names, and must not ALSO be carried in as A1 by reference."""
    from raman.session import experiment_store as _store
    from raman.session import session_io
    loose = tmp_path / "Well A1 Bright Field 40x 10_2_25.zip"
    with zipfile.ZipFile(loose, "w") as z:
        z.writestr("manifest.json", json.dumps({}))
    monkeypatch.setattr(session_io, "_current_session_path", str(loose), raising=False)
    rig.st["session_path"] = str(loose)
    rig.st["_session_bf_path"] = rig.st["bf_path"]          # what reopening it records: the image it holds
    assert "A1" in rig.ctrl.get_experiment().wells, "control: the derived plate reads it as A1"
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.layout = (_il.ONE_WELL, "B3")
    rig.ctrl.save_experiment_as(rig.dest, name="Herb Plate")
    _settle(rig)
    reloaded = _store.load_experiment(rig.dest)
    assert "A1" not in reloaded.wells, "the loose session was carried in as A1 as well"
    assert _bundles(rig.dest) == ["wells/B3.zip"], _bundles(rig.dest)


# --- the derived plate's rung ----------------------------------------------------------------------

@pytest.mark.parametrize("manifest, rung", (({}, "imaged"), ({"measured_ids": [1, 2]}, "acquired")))
def test_a_reopened_session_reads_imaged_unless_it_holds_raman(rig, tmp_path, monkeypatch, manifest, rung):
    """Measured on Herb's reopened A1 session (images, no Raman): it painted green "Raman Acquired"."""
    from raman.session import session_io
    loose = tmp_path / "loose.zip"
    with zipfile.ZipFile(loose, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest))
    monkeypatch.setattr(session_io, "_current_session_path", str(loose), raising=False)
    assert rig.ctrl.get_experiment().well_status_of("A1") == rung


# --- review 2026-10-02: "the session on screen" is the FILE and its IMAGE ------------------------------

def _sha(path):
    import hashlib
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _second_image(rig, tmp_path, name="Well C4 Bright Field 40x.tif"):
    """Another well's tiff loaded over the session on screen, the way Add Tiff File loads it: different
    pixels (mirrored) and a different file name."""
    import numpy as np
    import tifffile
    other = str(tmp_path / name)
    tifffile.imwrite(other, np.ascontiguousarray(tifffile.imread(rig.bf_path)[:, ::-1]))
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(other))
    return other


def _saved_standalone(rig, tmp_path, name="Well A1 loose.zip"):
    """A loose bundle from BEFORE a save became an experiment (2026-10-10) — Herb's own
    ``Well A1 Bright Field 40x 10_2_26.zip`` is one. Written through the session save itself, which is what
    a script still reaches (``ASK_DISABLED``) and what the operator's routes no longer do: both the floppy
    and Ctrl+Shift+S now offer an experiment instead. These files still have to OPEN, and still must never
    be written over by another image, which is what the tests below are about."""
    _il.record_answer(rig.st, _il.ONE_WELL)
    loose = str(tmp_path / name)
    rig.save_paths.append(loose)
    rig.tw._save_session(save_as=True)
    _settle(rig)
    assert os.path.isfile(loose), "control: the session save wrote the loose file"
    return loose


def test_a_new_image_over_a_loose_session_is_offered_and_never_written_over_that_file(rig, tmp_path):
    """Load the next well's tiff over a loose session and press Save: the new image was once written over
    ``Well A1 loose.zip`` (A1's saved session gone). The press is now offered an experiment, and cancelled
    nothing at all is written — A1's file byte-for-byte what it was, and no new file for the new image."""
    loose = _saved_standalone(rig, tmp_path)
    before = _sha(loose)
    _second_image(rig, tmp_path)
    boxes, asks = len(rig.boxes), len(rig.save_asks)
    rig.box_answers.append(_CANCEL)
    rig.floppy()
    _settle(rig, clean=False)
    assert len(rig.boxes) == boxes + 1, f"the save was not offered an experiment: {rig.boxes}"
    assert len(rig.save_asks) == asks, f"the new image was asked for a file name: {rig.save_asks}"
    assert _sha(loose) == before, "A1's loose session was overwritten by another image"
    assert sorted(p.name for p in tmp_path.glob("*.zip")) == ["Well A1 loose.zip"], \
        sorted(p.name for p in tmp_path.glob("*.zip"))


def test_re_saving_a_loose_session_is_offered_an_experiment_rather_than_written_again(rig, tmp_path):
    """The condition that used to silence the offer — this image already has a file of its own — meant a
    loose bundle, once written, was re-saved for ever without a word, which is how Herb came to have a
    1.03 GB session that no page of the app could show him. Pressing Save on one now puts the offer;
    cancelled, the file is byte-for-byte what it was."""
    loose = _saved_standalone(rig, tmp_path)
    before = _sha(loose)
    rig.st["mosaic_cells"] = _cells()                   # an edit, so the press has something to write
    rig.tw._mark_dirty()
    boxes = len(rig.boxes)
    rig.box_answers.append(_CANCEL)
    rig.floppy()
    _settle(rig, clean=False)
    assert len(rig.boxes) == boxes + 1, f"re-saving a loose session asked nothing: {rig.boxes}"
    assert _sha(loose) == before, "the loose session was written again after the offer was cancelled"


def test_the_standalone_save_itself_never_writes_another_images_file(rig, tmp_path):
    """The choke point, on its own (every caller of the session save, not only the floppy): with no
    experiment open, a session whose file holds another image asks for a name instead of re-saving there."""
    loose = _saved_standalone(rig, tmp_path)
    before = _sha(loose)
    _second_image(rig, tmp_path)
    rig.save_paths.append(str(tmp_path / "next.zip"))
    rig.tw._save_session(save_as=False)
    _settle(rig)
    assert _sha(loose) == before and os.path.isfile(str(tmp_path / "next.zip"))
    assert "holds another image" in _said(rig), _said(rig)
    # ...and re-saving the image its file DOES hold still asks nothing (the control).
    asks = len(rig.save_asks)
    rig.st["mosaic_cells"] = _cells()
    rig.tw._save_session(save_as=False)
    _settle(rig)
    assert len(rig.save_asks) == asks, "re-saving the same image asked for a name again"


def test_opening_a_loose_session_with_no_experiment_open_says_what_it_is(rig, tmp_path, monkeypatch):
    """File ▸ Open Experiment reads these bundles now (2026-10-10), so the app says what one is
    — in no experiment, on no page, under no well — and names the one press that files it. The file itself
    cannot say it, and nothing else on screen does either: the title shows its name, which reads like a
    save that worked.

    Driven through the controller's own route, with the file picker booby-trapped: the route must open the
    path it was GIVEN (File ▸ Open Experiment has already asked) rather than ask again."""
    from raman.app import dialogs
    loose = _saved_standalone(rig, tmp_path)
    monkeypatch.setattr(dialogs, "get_open_file",
                        lambda *a, **k: pytest.fail("the open route asked for a file name again"))
    monkeypatch.setattr(dialogs, "get_experiment_or_session",
                        lambda *a, **k: pytest.fail("the open route asked for a file name again"))
    before = len(rig.logs)
    rig.ctrl.open_session(loose)
    from raman.core.qt_wait import wait_for
    assert wait_for(lambda: not rig.st.get("_restoring"), timeout_s=120), "the session never opened"
    said = " ".join(m for m, _c in rig.logs[before:])
    assert os.path.basename(loose) in said and "standalone session" in said, said
    assert "Press Save to create an experiment" in said, said
    # It must not deny what the operator can see: with no experiment open the plate IS a read-out of the
    # one file that is open, and it shows this session as a well (experiment.import_legacy_session).
    assert "does not appear on the Experiment page" not in said, said
    assert "shows it as one well because it is the file that is open" in said, said
    # ...and the operator is LOOKING at the page it loaded into. Building the panel without switching to
    # it left them on the Experiment plate while the session loaded invisibly — status line included.
    assert rig.calls["routed"][-1:] == ["Targeting Setup"], rig.calls["routed"]


def test_opening_a_file_over_unsaved_work_asks_first_and_cancelled_opens_nothing(rig, tmp_path,
                                                                                 monkeypatch):
    """The open route is on the File menu now, where it is easy to reach by accident, and a load replaces
    everything on screen. So unsaved work is asked about first
    (:func:`raman.app.well_swap.keep_unsaved_work_before`) — cancelled, nothing is read and the work is
    still there, unsaved."""
    from raman.app import dialogs
    loose = _saved_standalone(rig, tmp_path, name="Another well.zip")
    _second_image(rig, tmp_path)                       # unsaved: another image over the saved session
    rig.st["mosaic_cells"] = _cells()
    rig.tw._mark_dirty()
    asked = []
    monkeypatch.setattr(dialogs, "save_discard_cancel",
                        lambda owner, text, **k: (asked.append(text), "cancel")[1])
    monkeypatch.setattr(dialogs, "get_open_file",
                        lambda *a, **k: pytest.fail("the open route asked for a file name"))
    monkeypatch.setattr(dialogs, "get_experiment_or_session",
                        lambda *a, **k: pytest.fail("the open route asked for a file name"))
    before = os.path.basename(str(rig.st.get("bf_path")))
    assert rig.ctrl.open_session(loose) is None
    assert asked and "unsaved changes" in asked[0].lower() and "Another well.zip" in asked[0], asked
    assert os.path.basename(str(rig.st.get("bf_path"))) == before, "the image on screen was replaced"
    assert rig.st.get("_dirty") is True, "the work is no longer reported as unsaved"


def _reopened_loose(rig, tmp_path, monkeypatch):
    """A loose session reopened with no experiment open: the derived plate reads it as A1."""
    from raman.session import session_io
    loose = _saved_standalone(rig, tmp_path)
    monkeypatch.setattr(session_io, "_current_session_path", loose, raising=False)
    assert rig.ctrl.get_experiment().wells["A1"].bundle_path == loose, "control: the plate's A1 is that file"
    return loose


def test_a_double_click_on_the_plates_own_read_out_opens_nothing_and_keeps_the_work(rig, tmp_path,
                                                                                    monkeypatch):
    """With no experiment open the plate's A1 IS the loose session on screen, so there is nothing to open.

    REVIEW 2026-10-10 (confirmed): a double click used to run a full A1-to-A1 swap on the derived,
    FOLDERLESS experiment. Its dirty guard presses the floppy, and since a save now creates an experiment
    that press created one mid-swap; the swap then reloaded the OLD loose bundle over the screen (the work
    gone from the display while the save was aimed at the new well's file, so the next Save would have
    written the stale screen over it) and ``_aim_session_at_the_well`` raised ValueError on the folderless
    local copy. Nothing is opened now, nothing is reloaded, and nothing is asked."""
    from raman.app import dialogs
    _reopened_loose(rig, tmp_path, monkeypatch)
    rig.st["mosaic_cells"] = _cells()
    rig.tw._mark_dirty()
    cells, boxes = len(rig.st["mosaic_cells"]), len(rig.boxes)
    monkeypatch.setattr(dialogs, "save_discard_cancel",
                        lambda *a, **k: pytest.fail("a swap guard asked about work nothing was swapping"))
    assert rig.ctrl.on_open_well("A1") is None, "the click reported a problem"
    assert len(rig.boxes) == boxes, f"it asked something: {rig.boxes[boxes:]}"
    assert len(rig.st.get("mosaic_cells") or []) == cells, "the work was reloaded away"
    assert rig.st.get("_dirty") is True, "the work is no longer reported as unsaved"
    assert rig.ctrl.experiment_folder() is None, "a double click created an experiment"


def test_a_reopened_loose_session_overlaid_with_another_image_is_offered_on_its_A1(rig, tmp_path, monkeypatch):
    """Clicking the plate's A1 shows the loose session A1 is — unless another image has been loaded over it:
    then that image is NOT A1, so the click is offered an experiment, and declined, the line says so."""
    _reopened_loose(rig, tmp_path, monkeypatch)
    boxes = len(rig.boxes)
    _select(rig, "A1")
    assert rig.ctrl.follow_selection("Targeting Setup") is True
    assert len(rig.boxes) == boxes, "control: A1's own image on screen is not offered anything"
    other = _second_image(rig, tmp_path)
    _select(rig, "A1")
    rig.box_answers.append(_NO)
    assert rig.ctrl.follow_selection("Targeting Setup") is True
    assert len(rig.boxes) == boxes + 1, "A1 was shown silently with another image on screen"
    said = _said(rig)
    assert os.path.basename(other) in said and "is not well A1" in said, said


def test_creating_around_an_overlaid_loose_session_carries_its_A1_and_says_so(rig, tmp_path, monkeypatch):
    """The loose A1 is no longer on screen, so creating an experiment carries it (by reference, said by file)
    AND files the image on screen under the well asked — one session per well, none dropped."""
    from raman.session import experiment_store as _store
    loose = _reopened_loose(rig, tmp_path, monkeypatch)
    _second_image(rig, tmp_path)
    rig.layout = (_il.ONE_WELL, "C4")
    rig.ctrl.save_experiment_as(rig.dest, name="Herb Plate")
    _settle(rig)
    assert _bundles(rig.dest) == ["wells/C4.zip"], _bundles(rig.dest)
    reloaded = _store.load_experiment(rig.dest)
    assert os.path.normcase(str(reloaded.wells["A1"].bundle_path)) == os.path.normcase(loose), reloaded.wells
    assert os.path.basename(loose) in _said(rig) and "It is not the image on screen" in _said(rig)


def test_filing_the_image_on_screen_under_a_carried_well_asks_before_replacing_it(rig, tmp_path, monkeypatch):
    """Answer A1 while A1 is the carried loose session: filing asks first, by file name; declined, nothing is
    written and A1 still refers to its own file."""
    loose = _reopened_loose(rig, tmp_path, monkeypatch)
    _second_image(rig, tmp_path)
    rig.layout = (_il.ONE_WELL, "A1")
    boxes = len(rig.boxes)
    rig.box_answers.append(_NO)                          # "File it under A1 anyway?" — no
    status = rig.ctrl.save_experiment_as(rig.dest, name="Herb Plate")
    assert len(rig.boxes) == boxes + 1 and os.path.basename(loose) in rig.boxes[-1]["text"], rig.boxes
    assert status.get("session") == "refused" and _bundles(rig.dest) == [], (status, _bundles(rig.dest))
    assert os.path.normcase(str(rig.ctrl.get_experiment().wells["A1"].bundle_path)) == os.path.normcase(loose)


# --- review 2026-10-02: a which-well question cancelled inside the offer ---------------------------------

def test_cancelling_the_well_question_in_the_offer_files_nothing_and_keeps_the_image(rig):
    """Measured on Herb's real A1: Create → the folder → Cancel at "which well" filed the image as a SLIDE
    and then opened the clicked well, taking the image off the screen. Now it is recorded as asked and
    unanswered, nothing is written, and the clicked well is not opened — with the reason said."""
    rig.box_answers.append(_YES)
    rig.save_paths.append(rig.dest)
    rig.layout = (_il.UNANSWERED, None)
    said = rig.ctrl.on_open_well("C3")
    assert _bundles(rig.dest) == [], f"the unanswered image was filed: {_bundles(rig.dest)}"
    assert _il.answer_in(rig.st) == _il.UNANSWERED
    assert rig.st.get("bf_img") is not None and rig.ctrl.get_experiment().active_well_id is None
    assert "Targeting Setup" not in rig.calls["routed"], rig.calls["routed"]
    assert isinstance(said, str) and "C3 was not opened" in said and "not filed" in said, said


def test_save_as_with_the_well_question_cancelled_files_nothing(rig):
    rig.layout = (_il.UNANSWERED, None)
    status = rig.ctrl.save_experiment_as(rig.dest, name="Herb Plate")
    assert status.get("session") == "refused" and _bundles(rig.dest) == [], (status, _bundles(rig.dest))
    assert _il.answer_in(rig.st) == _il.UNANSWERED


def test_the_slide_offer_promises_no_well_question(rig):
    _il.record_answer(rig.st, _il.SLIDE)
    rig.box_answers.append(_NO)
    rig.ctrl.on_open_well("B3")
    text = rig.boxes[-1]["text"]
    assert "kept in it as a slide" in text and "which well" not in text, text
    assert "is not well B3, and" not in _said(rig) and "not well B3's own workspace" in _said(rig), _said(rig)


# --- review 2026-10-02: the well just filed opens with its work ------------------------------------------

def test_a_double_click_on_the_well_just_filed_keeps_it_on_screen(rig):
    """File ▸ Save As files the image under B3 and shows the plate before B3's bundle lands; a double-click
    on B3 opened it EMPTY. The open well, on screen and aimed at its bundle, is already open."""
    rig.layout = (_il.ONE_WELL, "B3")
    rig.ctrl.save_experiment_as(rig.dest, name="Herb Plate")
    on_screen = rig.st.get("bf_img")
    rig.ctrl.on_open_well("B3")                       # possibly while the write is still in flight
    _settle(rig)
    assert rig.st.get("bf_img") is on_screen, "the well already open was swapped out and in again"
    assert len(rig.st.get("mosaic_cells") or []) == len(_cells())
    handle = rig.ctrl.get_experiment().wells["B3"]
    assert handle.bundle_path and os.path.isfile(handle.bundle_path), "the landed bundle was not adopted"
    assert rig.ctrl.get_experiment().well_status_of("B3") == "imaged"


def test_a_well_whose_bundle_the_index_has_not_adopted_still_opens_from_it(rig):
    """The swap itself: B3's bundle on disk, its handle not yet pointing at it — opened from the bundle, not
    reset as a never-saved well. And the emptied well before it forgets which image the last file held."""
    rig.layout = (_il.ONE_WELL, "B3")
    rig.ctrl.save_experiment_as(rig.dest, name="Herb Plate")
    _settle(rig)
    rig.ctrl.on_open_well("C3")
    assert rig.st.get("bf_img") is None and rig.st.get("_session_bf_path") is None, "C3 is not a clean well"
    rig.ctrl.get_experiment().wells["B3"].bundle_path = None      # landed after the index last looked
    rig.ctrl.on_open_well("B3")
    assert rig.st.get("bf_img") is not None and len(rig.st.get("mosaic_cells") or []) == len(_cells())


# --- review 2026-10-02: a session FILE opened inside an experiment ---------------------------------------

def test_opening_a_loose_session_inside_an_experiment_lets_the_open_well_go(rig, tmp_path, monkeypatch):
    """Opening a loose zip with B3 open kept B3 in the title, keyed read-back on B3 and, on the next return
    to the plate, wrote B3's comparison record from the loose session. Now B3 is let go, and said. Through
    the File route (the shortcut that used to be the other way in is gone, 2026-10-19)."""
    from raman.app import dialogs
    from raman.app import napari_explorer as ne
    from raman.core.qt_wait import wait_for
    from raman.session import experiment_store as _store
    loose = _saved_standalone(rig, tmp_path)
    rig.layout = (_il.ONE_WELL, "B3")
    _second_image(rig, tmp_path)                      # B3 is another image than the loose file's
    rig.box_answers.append(_YES)
    rig.save_paths.append(rig.dest)
    rig.floppy()
    _settle(rig)
    exp = rig.ctrl.get_experiment()
    assert exp.active_well_id == "B3", "control: B3 is open"
    rig.ctrl.switch()                                 # the plate: B3's comparison record is written
    view = _store.view_path_for(exp, "B3")
    before = _sha(view)
    monkeypatch.setattr(dialogs, "get_open_file", lambda *a, **k: pytest.fail("asked for the file again"))
    assert ne._open_resolved(str(loose), controller=rig.ctrl, owner=None, router=None)
    assert wait_for(lambda: not rig.st.get("_restoring"), timeout_s=60)
    assert exp.active_well_id is None and rig.st.get("active_well_id") is None
    assert "Well B3" not in str(rig.st.get("_title_shown") or ""), rig.st.get("_title_shown")
    said = _said(rig)
    assert "standalone session, not filed under any well" in said and "B3 is no longer open" in said, said
    rig.ctrl.switch()
    assert _sha(view) == before, "B3's comparison record was rewritten from the loose session"


def test_filing_under_a_carried_well_when_confirmed_makes_the_well_its_own_file(rig, tmp_path, monkeypatch):
    """Confirmed, the image on screen becomes A1's own ``wells/A1.zip`` — and A1 opens THAT, not the loose
    file it used to refer to (``sync_wells`` never replaces a handle's bundle, so the landing does)."""
    from raman.session import experiment_store as _store
    _reopened_loose(rig, tmp_path, monkeypatch)
    _second_image(rig, tmp_path)
    rig.layout = (_il.ONE_WELL, "A1")
    rig.box_answers.append(_YES)                         # "File it under A1 anyway?" — yes
    rig.ctrl.save_experiment_as(rig.dest, name="Herb Plate")
    _settle(rig)
    exp = rig.ctrl.get_experiment()
    assert _bundles(rig.dest) == ["wells/A1.zip"], _bundles(rig.dest)
    assert os.path.normcase(str(exp.wells["A1"].bundle_path)) == os.path.normcase(
        _store.bundle_path_for(exp, "A1")), exp.wells["A1"].bundle_path


def test_a_reopened_session_saved_under_another_name_is_not_carried_in_twice(rig, tmp_path, monkeypatch):
    """Reopen X, save it as Y, then create an experiment: the plate's A1 is X, and the image on screen is X's
    image under Y's name — one session. Carried in as A1 AND filed under the well asked, it would sit at two
    wells; it is filed once."""
    from raman.session import experiment_store as _store
    from raman.session import session_io
    loose = _saved_standalone(rig, tmp_path)
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    rig.tw._load_session_path(loose)                    # reopened the real way
    a1 = rig.ctrl.get_experiment().wells["A1"]
    assert os.path.normcase(str(a1.bundle_path)) == os.path.normcase(loose), "control: the plate's A1 is X"
    rig.save_paths.append(str(tmp_path / "Y.zip"))
    rig.tw._save_session(save_as=True)
    _settle(rig)
    assert os.path.isfile(str(tmp_path / "Y.zip")), "control: saved as Y"
    rig.layout = (_il.ONE_WELL, "B3")
    rig.ctrl.save_experiment_as(rig.dest, name="Herb Plate")
    _settle(rig)
    assert "A1" not in _store.load_experiment(rig.dest).wells, "the same session was carried in as A1 too"
    assert _bundles(rig.dest) == ["wells/B3.zip"], _bundles(rig.dest)


# --------------------------------------------------------------------------------------------------
# an experiment is never saved inside another (2026-10-19)
# --------------------------------------------------------------------------------------------------

def test_a_destination_inside_an_experiment_is_refused_by_name(tmp_path, monkeypatch):
    """The Open picker shows an experiment as ONE item and cannot browse inside it, so an experiment
    saved inside another could never be opened again. Asked once, for every route that makes one (File
    ▸ Save As, the save offer), at the one question they share."""
    from raman.app import dialogs
    from raman.app.work_in_an_experiment import ask_experiment_folder
    outer = tmp_path / "Outer.rexp"
    outer.mkdir()
    (outer / "experiment.json").write_text("{}")
    said = []
    monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: str(outer / "Inner"))
    monkeypatch.setattr(dialogs, "error", lambda _o, msg: said.append(msg))
    assert ask_experiment_folder(None) is None
    assert said and "Outer.rexp" in said[0] and "Inner.rexp" in said[0], said


def test_a_destination_beside_an_experiment_is_allowed(tmp_path, monkeypatch):
    from raman.app import dialogs
    from raman.app.work_in_an_experiment import ask_experiment_folder
    outer = tmp_path / "Outer.rexp"
    outer.mkdir()
    (outer / "experiment.json").write_text("{}")
    monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: str(tmp_path / "Beside"))
    monkeypatch.setattr(dialogs, "error", lambda *_a: pytest.fail("refused a folder beside an experiment"))
    assert ask_experiment_folder(None) == (str(tmp_path / "Beside.rexp"), "Beside")


def test_the_folder_question_can_be_titled(tmp_path, monkeypatch):
    """New Experiment asks the same question under its own title, so two save dialogs in a row (the old
    work's, then the new experiment's) say which is which (spec 2026-10-20 §3.2 step 4)."""
    from raman.app import dialogs
    from raman.app.work_in_an_experiment import ask_experiment_folder
    titles = []
    monkeypatch.setattr(dialogs, "get_save_file",
                        lambda _o, title, **k: (titles.append(title), str(tmp_path / "N"))[1])
    assert ask_experiment_folder(None, title="New Experiment") == (str(tmp_path / "N.rexp"), "N")
    assert titles == ["New Experiment"]


def test_the_folder_question_keeps_its_old_title_by_default(tmp_path, monkeypatch):
    from raman.app import dialogs
    from raman.app.work_in_an_experiment import ask_experiment_folder
    titles = []
    monkeypatch.setattr(dialogs, "get_save_file",
                        lambda _o, title, **k: (titles.append(title), str(tmp_path / "N"))[1])
    ask_experiment_folder(None)
    assert titles == ["Save experiment as"]


def test_a_well_bundle_beyond_d6_is_found_as_its_well(tmp_path):
    """2026-10-22: ``wells/E1.zip`` of a 6 x 3 experiment is well E1, not a loose session in its folder."""
    from raman.app.work_in_an_experiment import well_of_bundle
    from raman.session.experiment_store import create_experiment
    from raman.session.plate_layout import PlateLayout
    exp = create_experiment(str(tmp_path / "P.rexp"), layout=PlateLayout(6, 3))
    assert well_of_bundle(exp, str(tmp_path / "P.rexp" / "wells" / "E1.zip")) == "E1"
    big = create_experiment(str(tmp_path / "Q.rexp"), layout=PlateLayout(8, 12))
    assert well_of_bundle(big, str(tmp_path / "Q.rexp" / "wells" / "A10.zip")) == "A10"
