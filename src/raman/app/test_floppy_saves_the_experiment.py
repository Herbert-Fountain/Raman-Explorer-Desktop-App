"""The floppy (and Ctrl+S) saves everything that has a place to go, and never asks.

OPERATOR REPORT 2026-09-22: with the experiment "Doxo Experiment 9_22_26" open and a whole culture-array
slide loaded in Targeting Setup — its wells found and named by Find Wells, 4025 cells segmented — the
floppy asked "Which well of “Doxo Experiment 9_22_26” did you just image?", defaulting to "A1 — empty".
Answering it would have filed the WHOLE slide's session as well A1. The agreed behaviour:

* a slide whose wells are named -> every well is saved exactly as Save Slide Wells saves it, silently,
  with the same per-well report in the log;
* a well opened from the plate -> that well is saved silently into its own bundle (unchanged);
* an image filed under no well yet -> the experiment is saved and the operator is told, in orange, that
  the image is not filed under a well yet — no question, and no guessed well;
* no image -> the experiment is saved (unchanged);
* a well that holds Raman measurements is never overwritten, and a refused or failed save is loud.

Driven through the REAL objects: a real ``TargetingWindow`` built offscreen, the real experiment
controller (Save Slide Wells, Open Well), the real session writer, and a real experiment folder under
``tmp_path``. Every prompt the dialogs module can raise FAILS the test, so a question cannot sneak back.
"""
import hashlib
import json
import os
import types
import zipfile

import pytest
from qtpy.QtWidgets import QApplication

from raman.targeting import test_slide_wells_keep_one_capture as _K


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _no_prompts(monkeypatch):
    """Any question the dialogs module can put to the operator fails the test; warnings are RECORDED
    (a refusal must be visible, so a warning is allowed — a question is not)."""
    from raman.app import dialogs
    warned = []

    def _asked(name):
        def _fail(*a, **k):
            raise AssertionError(f"the floppy asked the operator something ({name}): {a[1:3]}")
        return _fail
    for name in ("choose_item", "confirm", "question", "text_input", "get_save_file",
                 "get_open_file", "get_open_files", "get_experiment_or_session"):
        monkeypatch.setattr(dialogs, name, _asked(name))
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: warned.append(str(a[1]) if len(a) > 1 else a))
    return warned


def _load_named_slide(tw, bf_path):
    """Load the slide's bright field and name its six wells, as Find Wells leaves them."""
    tw._apply_bf_loaded(tw._read_bf_arrays(bf_path))
    st = tw._state
    st["slide_regions"] = {w: _K._box(*c) for w, c in _K._WELLS.items()}
    st["slide_region_wells"] = {w: _K._circle(*c) for w, c in _K._WELLS.items()}
    st["mosaic_cells"] = _K._cells()


def _raman_on_the_slide(rig, ids=(1, 2)):
    """Record Raman collected on the WHOLE slide, which is what lets the floppy file its wells.

    Since 2026-09-22 the floppy files a named slide's wells only once Raman has been collected on it;
    before that it saves the slide whole and cuts nothing, so the stage is calibrated ONCE on the single
    image (Herb's report, and ``test_wells_are_cut_after_raman``, which covers that gate and the Save
    Slide Wells question that overrides it). Every test here that is about the CUT therefore says so
    first, which is also the state the operator's slide is in by the time its wells are to be filed.
    """
    rig.st["measured_ids"] = set(ids)
    return rig


@pytest.fixture
def rig(_app, tmp_path, monkeypatch):
    """A real window holding a named well slide, a real experiment folder, and the real floppy."""
    from raman.app import napari_explorer as ne
    from raman.app.gui_flows import make_well_slide
    from raman.app.test_napari_explorer_helpers import _experiment_controller_deps
    from raman.app.test_well_swap import _FakeEW
    from raman.session import session_io
    warned = _no_prompts(monkeypatch)
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    originals = tmp_path / "E_drive"
    originals.mkdir()
    bf_path = str(make_well_slide(originals / "Full Slide 10x.tif"))
    tw = _K._real_window()
    logs = []
    real_log = tw._log

    def _log(msg, color=None):
        logs.append((str(msg), color))
        real_log(msg, color=color)
    tw._log = _log
    busy = []
    real_show = tw._show_loading
    tw._show_loading = lambda msg: (busy.append(msg), real_show(msg))
    _load_named_slide(tw, bf_path)
    deps, _calls = _experiment_controller_deps()
    deps["targeting_window"] = tw
    deps["explore_window"] = _FakeEW()
    deps["open_targeting_setup_window"] = lambda: None
    ctrl = ne._make_experiment_controller(**deps)
    ctrl.new_experiment(str(tmp_path / "Doxo.rexp"), name="Doxo")
    # On the 24-well plate, as Herb's Doxo slide experiments are (their indexes record no grid) and as
    # whole-slide naming still is. A NEW experiment is 6 x 3 since 2026-10-22, which has no B5 or D4.
    from raman.session import experiment_store as _store
    from raman.session.experiment import change_layout
    from raman.session.plate_layout import DEFAULT_LAYOUT
    change_layout(ctrl.get_experiment(), DEFAULT_LAYOUT)
    _store.write_index(ctrl.get_experiment())
    session_saves = []

    def _session_save(save_as=False):
        session_saves.append(save_as)
        tw._save_session(save_as=save_as)
    floppy, save_as = ne._make_session_toolbar_ops(
        lambda: None, {"save": _session_save}, targeting_shared=tw._targeting_shared, controller=ctrl)
    return types.SimpleNamespace(tw=tw, st=tw._state, ctrl=ctrl, exp=ctrl.get_experiment(),
                                 floppy=floppy, save_as=save_as, warned=warned, logs=logs, busy=busy,
                                 session_saves=session_saves, bf_path=bf_path,
                                 folder=str(ctrl.get_experiment().folder))


def _wait_for_session_save(st):
    from raman.core.qt_wait import wait_for
    assert wait_for(lambda: not st.get("_saving"), timeout_s=30), "the session save never finished"


def _bundle(rig, well):
    return os.path.join(rig.folder, "wells", f"{well}.zip")


def _open(rig, well):
    """Open ``well`` from the plate. Leaving the slide asks to discard its unsaved changes — the swap's
    own question, not the floppy's — so it alone is answered yes here."""
    from raman.app import dialogs
    asked = dialogs.confirm
    dialogs.confirm = lambda *a, **k: True
    try:
        _K._open(rig, well)
    finally:
        dialogs.confirm = asked


def _back_to_the_slide(rig):
    """Return to the whole slide the way an operator does since the floppy saves it: Open Slide on the
    Experiment page (a fresh load of the same file is refused as a slide save — it holds none of the
    saved slide's work). The swap's own unsaved-changes question alone is answered yes."""
    import hashlib
    from raman.app import dialogs
    from raman.session.shared_capture import capture_id_for
    with open(rig.bf_path, "rb") as fh:
        cap = capture_id_for(hashlib.sha256(fh.read()).hexdigest())
    asked = dialogs.confirm
    dialogs.confirm = lambda *a, **k: True
    try:
        rig.ctrl.open_slide(cap)
    finally:
        dialogs.confirm = asked
    assert rig.exp.active_well_id is None and rig.st.get("slide_regions"), "the slide did not open"


def _measure_well(rig, well, ids=(1, 2)):
    """Open ``well`` from the plate, record Raman measured in it, and save it with the floppy — which
    is how a slide-cut well comes to hold measurements in this build."""
    _open(rig, well)
    rig.st["measured_ids"] = set(ids)
    rig.st["bands_collected"] = {0}
    rig.floppy()
    _wait_for_session_save(rig.st)
    with zipfile.ZipFile(_bundle(rig, well)) as zf:
        man = json.loads(zf.read("manifest.json"))
    assert man["display"]["measured_ids"] == sorted(ids), "control: the well's Raman reached its bundle"


# --------------------------------------------------------------------------------------------------
# 1. A slide whose wells are named: every well saved, nothing asked, the same report logged
# --------------------------------------------------------------------------------------------------

def test_a_named_slide_saves_every_well_and_asks_nothing(rig):
    assert not any(os.path.exists(_bundle(rig, w)) for w in _K._WELLS), "control: no well saved yet"
    _raman_on_the_slide(rig)
    rig.st["experiment_saved"] = None
    rig.floppy()
    assert rig.st["experiment_saved"] is True, "the experiment's save was not published"
    for well in _K._WELLS:
        assert os.path.isfile(_bundle(rig, well)), f"{well} was not saved"
        assert rig.exp.well_status_of(well) == "imaged", (well, rig.exp.well_status_of(well))
    assert rig.session_saves == [], "the whole slide was written as a session"
    assert not rig.warned, rig.warned
    counts = ", ".join(f"{w}: 3" for w in sorted(_K._WELLS))
    assert (f"Saved slide wells — {counts}.", None) in rig.logs, rig.logs


def test_the_floppy_logs_the_same_report_as_the_save_slide_wells_button(rig):
    _raman_on_the_slide(rig)                          # ...and so the button asks nothing either
    rig.floppy()
    floppy_line = [m for m, _c in rig.logs if m.startswith("Saved slide wells")]
    rig.logs.clear()
    rig.tw._on_save_slide_wells()
    button_line = [m for m, _c in rig.logs if m.startswith("Saved slide wells")]
    assert floppy_line and floppy_line == button_line, (floppy_line, button_line)


def test_the_floppy_writes_the_index_with_every_saved_well(rig):
    from raman.session import experiment_store as _store
    _raman_on_the_slide(rig)
    rig.floppy()
    reread = _store.load_experiment(rig.folder)
    assert sorted(w for w, h in reread.wells.items() if h.bundle_path) == sorted(_K._WELLS)


def test_the_slide_save_shows_that_it_is_working(rig):
    """Keeping the slide's images copies the capture into the experiment the first time (~1.8 GB on
    the culture array): the existing busy dialog is shown, and taken down afterwards."""
    rig.floppy()
    assert rig.busy, "no busy indicator while the slide's images were kept and the wells written"
    busy = getattr(rig.tw, "_busy", None)
    assert busy is None or busy._dlg is None or not busy._dlg.isVisible(), "the busy dialog stayed up"


# --------------------------------------------------------------------------------------------------
# 2. A well opened from the plate: saved silently into its own bundle
# --------------------------------------------------------------------------------------------------

def test_a_well_opened_from_the_plate_is_saved_silently_into_its_bundle(rig):
    _raman_on_the_slide(rig)
    rig.floppy()
    _open(rig, _K._OPENED)
    rig.session_saves.clear()
    rig.st["measured_ids"] = {4, 5}
    rig.floppy()
    _wait_for_session_save(rig.st)
    assert rig.session_saves == [False], rig.session_saves
    with zipfile.ZipFile(_bundle(rig, _K._OPENED)) as zf:
        man = json.loads(zf.read("manifest.json"))
    assert man["display"]["measured_ids"] == [4, 5]
    assert not rig.warned, rig.warned
    assert "Well B3 — Saved" in rig.st["_title_shown"], rig.st["_title_shown"]


def test_a_well_saved_with_measurements_reads_as_acquired(rig):
    """The acquired check must recognise a bundle the APP wrote. It keeps ``measured_ids`` inside
    ``manifest["display"]``, and the store only ever looked at the top level — so no well measured in
    this build could ever read as acquired, and nothing protected it from a re-cut."""
    from raman.session import experiment_store as _store
    _raman_on_the_slide(rig)
    rig.floppy()
    assert _store.bundle_has_spectra(_bundle(rig, _K._OPENED)) is False, "control: cut, not measured"
    _measure_well(rig, _K._OPENED)
    assert _store.bundle_has_spectra(_bundle(rig, _K._OPENED)) is True
    _store.sync_wells(rig.exp)
    assert rig.exp.well_status_of(_K._OPENED) == "acquired"


# --------------------------------------------------------------------------------------------------
# 3. An image filed under no well: no question, no guess, a plain orange sentence
# --------------------------------------------------------------------------------------------------

def test_an_unfiled_image_is_not_guessed_into_a_well(rig):
    rig.st["slide_regions"] = {}                      # before Find Wells
    rig.st["slide_region_wells"] = {}
    rig.st["experiment_saved"] = None
    rig.floppy()
    _wait_for_session_save(rig.st)
    assert not os.listdir(os.path.join(rig.folder, "wells")), "a well was guessed"
    assert rig.session_saves == [], "the image was written through the session prompt path"
    assert rig.st["experiment_saved"] is True, "the experiment index was not flushed"
    # Since 2026-09-22 the image is saved as a SLIDE of the experiment (test_floppy_saves_the_slide),
    # and the line says so while still saying it is filed under no well.
    assert any("not filed under a well yet" in m and "Saved this image as a slide" in m
               for m, _c in rig.logs), rig.logs
    assert not rig.warned, rig.warned


def test_a_whole_slide_dropped_into_an_opened_well_is_not_saved_as_that_well(rig):
    """session_path and the active well survive a new bright field, so "aimed at a well" alone is not
    proof that the image IS that well: a whole slide dropped into opened B3 must not become B3."""
    _raman_on_the_slide(rig)
    rig.floppy()
    _open(rig, _K._OPENED)
    before = _sha(_bundle(rig, _K._OPENED))
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(rig.bf_path))
    rig.st["slide_regions"] = {}
    rig.session_saves.clear()
    rig.floppy()
    _wait_for_session_save(rig.st)
    assert rig.session_saves == [], "the whole slide was written into the opened well's bundle"
    assert _sha(_bundle(rig, _K._OPENED)) == before
    # It is the same file whose slide session the first press saved, loaded fresh: saving it as the
    # slide would replace that session, so the slide save is refused out loud (test_floppy_saves_the_slide
    # covers a DIFFERENT image dropped into a well, which is saved as its own slide).
    assert any("already holds a saved session of this slide" in m for m, c in rig.logs
               if c == "orange"), rig.logs


# --------------------------------------------------------------------------------------------------
# 4. No image: the experiment is saved (unchanged)
# --------------------------------------------------------------------------------------------------

def test_with_no_image_the_experiment_is_saved(rig):
    rig.st["bf_img"] = None
    rig.st["experiment_saved"] = None
    rig.floppy()
    assert rig.st["experiment_saved"] is True
    assert rig.session_saves == [] and not rig.warned
    assert not os.listdir(os.path.join(rig.folder, "wells"))


# --------------------------------------------------------------------------------------------------
# 5. A measured well on the slide is never overwritten; the others are still saved
# --------------------------------------------------------------------------------------------------

def test_a_measured_well_is_left_as_it_was_and_the_others_are_saved(rig):
    _raman_on_the_slide(rig)
    rig.floppy()
    _measure_well(rig, _K._OPENED)
    measured = _sha(_bundle(rig, _K._OPENED))
    others_before = {w: os.stat(_bundle(rig, w)).st_mtime_ns for w in _K._WELLS if w != _K._OPENED}
    # Back to the whole slide, and one cell fewer so the re-cut is visible.
    _back_to_the_slide(rig)
    rig.st["mosaic_cells"] = [c for c in rig.st["mosaic_cells"] if c["id"] != 1]
    rig.logs.clear()
    rig.floppy()
    assert _sha(_bundle(rig, _K._OPENED)) == measured, "the measured well's bundle was rewritten"
    for well, mtime in others_before.items():
        assert os.stat(_bundle(rig, well)).st_mtime_ns != mtime, f"{well} was not saved again"
    assert any("B3" in m and "measurements" in m for m, c in rig.logs if c == "orange"), rig.logs
    saved = [m for m, _c in rig.logs if m.startswith("Saved slide wells")]
    # A1 lost cell 1 on the re-cut; B3 is not in the counts, and its own cells are NOT reported as
    # lying between wells (they are in a well — one that was left alone).
    assert saved == ["Saved slide wells — A1: 2, A2: 3, A3: 3, B1: 3, B2: 3."], saved
    assert rig.exp.well_status_of(_K._OPENED) == "acquired"
    assert not rig.warned, rig.warned


def test_a_stale_index_cannot_make_a_measured_well_look_unmeasured(rig):
    """The index caches has_spectra beside the bundle's (mtime, size) stamp. Written from a handle
    whose fact predates the bundle's last save, it paired the OLD fact with the NEW stamp, and a
    reopened experiment then trusted "no spectra" for a measured well."""
    from raman.session import experiment_store as _store
    _raman_on_the_slide(rig)
    rig.floppy()
    cut = rig.exp.well(_K._OPENED).bundle_stamp       # the stamp the cut's "no spectra" was determined at
    _measure_well(rig, _K._OPENED)
    # The fact from the cut, never refreshed — fact AND stamp, as a handle that predates the save holds them.
    # (Since 2026-10-02 a well save that LANDS refreshes both at once — work_in_an_experiment.adopt_a_landed_
    # bundle — so the stale pair is put back by hand; the index must still never pair the old fact with the
    # new file.)
    rig.exp.well(_K._OPENED).has_spectra, rig.exp.well(_K._OPENED).bundle_stamp = False, cut
    _store.write_index(rig.exp)
    reopened = _store.load_experiment(rig.folder)
    _store.sync_wells(reopened)
    assert reopened.well_status_of(_K._OPENED) == "acquired"


# --------------------------------------------------------------------------------------------------
# 6. Failures are loud
# --------------------------------------------------------------------------------------------------

def test_a_refused_slide_save_is_visible(rig):
    from raman.imaging import fl_slots
    _raman_on_the_slide(rig)                          # ...so the press reaches the cut and its refusal
    blue = _K._blue_file(os.path.join(os.path.dirname(rig.bf_path), "Blue.tif"))
    res = rig.tw._read_fl_channel(blue, rig.st["bf_img"].shape[:2], 0, "blue")
    rig.tw._apply_fl_channel_loaded(res, "0", orig_name="Blue.tif")
    fl_slots.channel(rig.st["fl"], "0")["rot"] = 1
    rig.floppy()
    assert any("rotated" in w for w in rig.warned), rig.warned
    assert any("rotated" in m for m, c in rig.logs if c == "orange"), rig.logs
    assert not any(os.path.exists(_bundle(rig, w)) for w in _K._WELLS)


def test_an_error_inside_the_floppy_is_shown_not_swallowed(rig, monkeypatch):
    def _boom():
        raise RuntimeError("disk on fire")
    monkeypatch.setattr(rig.ctrl, "save_slide_wells", _boom)
    _raman_on_the_slide(rig)
    rig.floppy()                                      # must not raise into the Qt slot
    assert any("disk on fire" in w for w in rig.warned), rig.warned
    assert any("disk on fire" in m for m, c in rig.logs if c in ("red", "orange")), rig.logs


def test_a_well_whose_bundle_could_not_be_written_is_reported_not_counted(rig, monkeypatch):
    """A failed bundle write used to be a log line only, and the report still counted the well."""
    from raman.session import slide_bundle
    real = slide_bundle.write_well_bundle

    def _flaky(path, **kw):
        if os.path.basename(str(path)) == "A2.zip":
            raise OSError("no space left on device")
        return real(path, **kw)
    monkeypatch.setattr(slide_bundle, "write_well_bundle", _flaky)
    _raman_on_the_slide(rig)
    rig.floppy()
    saved = [m for m, _c in rig.logs if m.startswith("Saved slide wells")]
    assert saved and "A2" not in saved[0], saved
    assert any("A2" in m and "no space left" in m for m, c in rig.logs if c == "red"), rig.logs


def test_an_index_that_could_not_be_written_is_reported(rig, monkeypatch):
    from raman.session import experiment_store as _store

    def _no(*_a, **_k):
        raise OSError("read-only folder")
    monkeypatch.setattr(_store, "write_index", _no)
    _raman_on_the_slide(rig)
    rig.floppy()
    assert any("read-only folder" in m for m, c in rig.logs if c == "red"), rig.logs
    assert rig.st["_title_shown"].endswith("NOT SAVED"), rig.st["_title_shown"]


# --------------------------------------------------------------------------------------------------
# 7. The Saved marker tells the truth afterwards
# --------------------------------------------------------------------------------------------------

def test_the_title_says_saved_once_the_slide_itself_is_saved(rig):
    """The wells are saved AND, since 2026-09-22, the slide's own session (its circles, its whole-slide
    segmentation, any Raman collected on it) is saved into the experiment's slides folder: "Saved" is
    now true, and only once that write has landed (test_floppy_saves_the_slide)."""
    rig.tw._mark_dirty()
    rig.floppy()
    _wait_for_session_save(rig.st)
    assert not rig.st.get("_dirty"), rig.logs
    assert rig.st["_title_shown"].endswith("Saved"), rig.st["_title_shown"]
    assert not any("Save As" in m for m, c in rig.logs if c == "orange"), rig.logs


def test_the_title_says_saved_when_nothing_is_loaded(rig):
    rig.st["bf_img"] = None
    rig.floppy()
    assert rig.st["_title_shown"].endswith("Saved"), rig.st["_title_shown"]


# --------------------------------------------------------------------------------------------------
# The acquired check, on bundles written by hand (the probe's own rules, with controls)
# --------------------------------------------------------------------------------------------------

def _zip(path, manifest, members=()):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        for name in members:
            zf.writestr(name, b"x")
    return str(path)


@pytest.mark.parametrize("manifest, members", [
    ({"display": {"measured_ids": [3]}}, ()),
    ({"display": {"bands_collected": [0]}}, ()),
    ({"display": {}}, ("band_results.npz",)),
    ({"display": {}}, ("acquisition_sessions.json",)),
    ({"measured_ids": [3]}, ()),                       # the legacy top-level form still counts
])
def test_a_bundle_holding_raman_is_recognised_wherever_the_app_writes_it(tmp_path, manifest, members):
    from raman.session import experiment_store as _store
    assert _store.bundle_has_spectra(_zip(tmp_path / "w.zip", manifest, members)) is True


def test_a_bundle_with_empty_measurement_records_is_not_measured(tmp_path):
    """THE CONTROL: the same keys, empty, as every cut-but-unmeasured well's bundle holds them."""
    from raman.session import experiment_store as _store
    path = _zip(tmp_path / "w.zip", {"display": {"measured_ids": [], "bands_collected": []},
                                     "measured_ids": None}, ("labels.npz",))
    assert _store.bundle_has_spectra(path) is False


def test_a_well_saved_elsewhere_with_save_as_is_not_written_by_the_floppy(rig):
    """A well forked out with Save As is aimed at THAT file, not at the well's bundle: the floppy does
    not treat it as the open well (and so does not silently write a file the experiment never sees)."""
    _raman_on_the_slide(rig)
    rig.floppy()
    _open(rig, _K._OPENED)
    before = _sha(_bundle(rig, _K._OPENED))
    rig.st["session_path"] = os.path.join(os.path.dirname(rig.bf_path), "fork.zip")
    rig.session_saves.clear()
    rig.floppy()
    assert rig.session_saves == [], "the forked session was written by the floppy"
    assert _sha(_bundle(rig, _K._OPENED)) == before
    assert any("not filed under a well yet" in m for m, c in rig.logs if c == "orange"), rig.logs


def test_the_button_reports_an_index_that_could_not_be_written(rig, monkeypatch):
    """The button has no index flush of its own after Save Slide Wells, so the REPORT must carry it."""
    from raman.session import experiment_store as _store

    def _no(*_a, **_k):
        raise OSError("read-only folder")
    monkeypatch.setattr(_store, "write_index", _no)
    _raman_on_the_slide(rig)                          # ...so the button files the wells without asking
    rig.tw._on_save_slide_wells()
    assert any("index could not be written" in m and "read-only folder" in m
               for m, c in rig.logs if c == "red"), rig.logs


def test_a_cut_wells_fact_is_cached_so_reopening_opens_no_bundle(rig, monkeypatch):
    """The cut records has_spectra=False against the bundle it just wrote, so painting the reopened
    plate trusts the index instead of opening every bundle."""
    from raman.session import experiment_store as _store
    _raman_on_the_slide(rig)
    rig.floppy()

    def _opened(_path):
        raise AssertionError("a bundle was opened to paint the plate")
    monkeypatch.setattr(_store, "bundle_has_spectra", _opened)
    reopened = _store.sync_wells(_store.load_experiment(rig.folder))
    assert all(reopened.well_status_of(w) == "imaged" for w in _K._WELLS)


# --------------------------------------------------------------------------------------------------
# 8. A re-cut never replaces what was not written by a cut of THIS slide (adversarial review)
# --------------------------------------------------------------------------------------------------

def _excluded(path):
    import csv
    import io
    with zipfile.ZipFile(path) as zf:
        rows = list(csv.DictReader(io.StringIO(zf.read("mosaic_cells.csv").decode())))
    return sorted(int(float(r["id"])) for r in rows
                  if str(r.get("excluded", "")).lower() in ("true", "1"))


def test_a_well_saved_on_its_own_since_the_cut_is_left_as_it_was(rig):
    """Opened from the plate, edited (an exclusion, bands exported to the WITec, no spectra back yet)
    and saved into its bundle: going back to the slide and pressing the floppy must not re-cut it."""
    _raman_on_the_slide(rig)
    rig.floppy()
    _open(rig, "B2")
    cell = rig.st["mosaic_cells"][0]
    cell["excluded"], cell["excl_reason"] = True, "manual"
    rig.st["bands_exported"] = {0}
    rig.floppy()
    _wait_for_session_save(rig.st)
    edited = _sha(_bundle(rig, "B2"))
    assert cell["id"] in _excluded(_bundle(rig, "B2")), "control: the edit reached B2's bundle"
    others = {w: os.stat(_bundle(rig, w)).st_mtime_ns for w in _K._WELLS if w != "B2"}
    _back_to_the_slide(rig)
    rig.logs.clear()
    rig.floppy()
    assert _sha(_bundle(rig, "B2")) == edited, "B2's own saved work was replaced by the slide's crop"
    for well, mtime in others.items():             # the control: an untouched cut IS cut again
        assert os.stat(_bundle(rig, well)).st_mtime_ns != mtime, f"{well} was not saved again"
    assert any("B2" in m and "since it was cut" in m for m, c in rig.logs if c == "orange"), rig.logs
    assert not rig.warned, rig.warned


def test_a_second_slide_does_not_take_over_the_first_slides_wells(rig):
    """Find Wells names a second slide's circles by grid position — the same A1..B3 the first slide's
    wells already have. The floppy must not re-point those wells at the second slide."""
    import numpy as np
    import tifffile
    _raman_on_the_slide(rig)
    rig.floppy()
    first = {w: (_sha(_bundle(rig, w)), rig.exp.well(w).source["capture"]) for w in _K._WELLS}
    slide2 = os.path.join(os.path.dirname(rig.bf_path), "Second Slide 10x.tif")
    tifffile.imwrite(slide2, np.ascontiguousarray(tifffile.imread(rig.bf_path)[:, ::-1]))
    _load_named_slide(rig.tw, slide2)
    _raman_on_the_slide(rig)                          # a new bright field clears the slide's record
    rig.logs.clear()
    rig.floppy()
    after = {w: (_sha(_bundle(rig, w)), rig.exp.well(w).source["capture"]) for w in _K._WELLS}
    assert after == first, "the first slide's wells were re-pointed at the second slide"
    orange = [m for m, c in rig.logs if c == "orange"]
    assert any("different slide" in m and "still empty" in m for m in orange), rig.logs
    assert any("different slide" in m for m in rig.warned), rig.warned


def test_find_wells_inside_an_opened_well_saves_that_well_and_cuts_nothing(rig):
    """A well that holds its own whole image (not cut from a slide) is opened, edited, and Find Wells
    names the one circle on it "A1". The image is D4's: the floppy saves D4, and must not cut D4's
    image into A1 over A1's own saved work."""
    import numpy as np
    import tifffile
    from raman.session import experiment_store as _store

    def _file(well, bf_path, excl=()):
        rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(bf_path))
        rig.st["slide_regions"], rig.st["slide_region_wells"] = {}, {}
        cells = _K._cells()
        for c in cells:
            if c["id"] in excl:
                c["excluded"], c["excl_reason"] = True, "manual"
        rig.st["mosaic_cells"] = cells
        rig.exp.ensure_well(well)
        rig.st["session_path"] = _store.bundle_path_for(rig.exp, well)
        rig.tw._save_session(save_as=False)
        _wait_for_session_save(rig.st)
        _store.sync_wells(rig.exp)
    other = os.path.join(os.path.dirname(rig.bf_path), "D4 image.tif")
    tifffile.imwrite(other, np.ascontiguousarray(tifffile.imread(rig.bf_path)[::-1, ::-1]))
    _file("A1", rig.bf_path, excl=(1, 2))
    a1 = _sha(_bundle(rig, "A1"))
    _file("D4", other)
    _open(rig, "D4")
    assert rig.exp.active_well_id == "D4"
    rig.st["mosaic_cells"][5]["excluded"] = True
    rig.st["mosaic_cells"][5]["excl_reason"] = "manual"
    moved = rig.st["mosaic_cells"][5]["id"]
    rig.st["slide_regions"] = {"A1": _K._box(*_K._WELLS["A1"])}
    rig.st["slide_region_wells"] = {"A1": _K._circle(*_K._WELLS["A1"])}
    rig.session_saves.clear()
    rig.floppy()
    _wait_for_session_save(rig.st)
    assert _sha(_bundle(rig, "A1")) == a1, "A1's saved work was replaced by a cut of D4's image"
    assert rig.session_saves == [False], "the opened well D4 was not saved"
    assert moved in _excluded(_bundle(rig, "D4")), "D4's edit did not reach its bundle"


def test_the_title_stops_naming_a_well_the_image_is_not(rig):
    """B3 is opened, then the whole slide is loaded over it: the floppy files the slide's wells, and
    the title must stop saying "Well B3" — the image on screen is not B3."""
    rig.floppy()
    _open(rig, _K._OPENED)
    assert "Well B3" in rig.st["_title_shown"], "control: the opened well is named"
    _load_named_slide(rig.tw, rig.bf_path)
    rig.floppy()
    assert "Well B3" not in rig.st["_title_shown"], rig.st["_title_shown"]
    assert rig.exp.active_well_id is None


def test_the_cut_marks_its_bundle_and_a_session_save_does_not():
    """The bundle a cut writes says so (and which capture it was cut from); a manifest in the session
    save's form does not. A cut bundle from before the mark — no ``display.measured_ids``, which every
    session save writes — still reads as a cut of the capture its shared block names."""
    from raman.session import slide_bundle as _sb
    from raman.session import experiment_store as _store
    ref = {"path": "captures/cap_x/bf.tif", "sha256": "0" * 64, "size": 1}
    man = _sb.build_well_bundle_manifest(bf_filename="s.tif", crop_hw=(4, 4), landmarks=[],
                                         um_per_px=None, crop_origin=(0, 0),
                                         shared={"capture": "cap_x", "bf": ref, "fl": {}})
    assert _store.cut_capture_of(man) == "cap_x"
    legacy = dict(man)
    legacy.pop("slide_cut")
    assert _store.cut_capture_of(legacy) == "cap_x"
    saved = dict(legacy, display=dict(legacy["display"], measured_ids=[]))
    assert _store.cut_capture_of(saved) is None


def test_an_empty_well_filed_by_loading_its_image_keeps_saving_into_that_well(rig):
    """The one-image-per-well route: open an empty well from the plate, load its image, save — and
    save again later. The second press must still go to that well (the image IS the one its file now
    holds), not be treated as an image filed under no well."""
    _open(rig, "D4")
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(rig.bf_path))
    rig.st["slide_regions"], rig.st["slide_region_wells"] = {}, {}
    rig.session_saves.clear()
    rig.floppy()
    _wait_for_session_save(rig.st)
    assert os.path.isfile(_bundle(rig, "D4")), "control: the first save filed the image as D4"
    rig.st["mosaic_cells"] = _K._cells()                 # segmented since: a change to save
    rig.floppy()
    _wait_for_session_save(rig.st)
    assert rig.session_saves == [False, False], rig.session_saves
    assert not any("not filed under a well" in m for m, _c in rig.logs), rig.logs
