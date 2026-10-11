"""A slide is not cut into wells until Raman has been collected on it.

OPERATOR REPORT 2026-09-22 (Herb): he loaded the whole culture-array slide, found and named its 15
wells, segmented it, pressed the toolbar floppy, closed the app and reopened it — and found the slide
had been split into 15 separate wells. He had not yet calibrated the stage:

    "This would be fine if I had already collected the Raman data however I had not had a chance to
     calibrate the stage coordinates yet and now I would have to do so for each well separately whereas
     I was hoping to calibrate on the original single image in different locations. Can we have a safe
     guard that moving forwards we dont split into wells until after the Raman data has been collected.
     I like how it was split into wells in general but not before Raman data has been collected so that
     I can do calibration on a single image rather than individual wells."

Calibration is the Landmarks table (pixel ↔ WITec stage µm) plus the fit it implies, and it is done
ONCE on the whole slide: everything exported for acquisition comes from that one fit. A well cut from
the slide is its own session with its own calibration, so cutting before acquisition turns one
registration into fifteen — which is what this build stops:

* the floppy on a slide with no Raman collected saves the SLIDE (and the index) and cuts nothing;
* once the slide holds Raman it cuts exactly as before, every protection unchanged, and saves the slide;
* Save Slide Wells stays the escape hatch: pressed before any Raman it asks first, in plain words about
  the consequence, and declining changes nothing;
* a well the cut does write inherits the slide's imaging provenance (objective, binning, zoom, expected
  wells, well diameter) instead of showing the app's construction defaults.

Driven through the REAL objects — a real ``TargetingWindow`` built offscreen, the real experiment
controller, the real session writer and loader, real experiment folders under ``tmp_path`` — on the rig
from :mod:`raman.app.test_floppy_saves_the_experiment`, where every question the dialogs module can ask
fails the test unless a test answers it on purpose.
"""
import json
import os
import zipfile

import numpy as np
import pytest

from raman.app.test_floppy_saves_the_experiment import (  # noqa: F401  (fixtures)
    _app, _back_to_the_slide, _bundle, _load_named_slide, _measure_well, _open, _sha,
    _wait_for_session_save, rig)
from raman.app.test_floppy_saves_the_slide import _cap, _load_other_image, _press, _slide_zip, _yes
from raman.targeting import test_slide_wells_keep_one_capture as _K

_NO_CUT = "They are filed as separate wells once you have collected Raman data"
#: The same press when the experiment already holds bundles for the wells named on screen.
_LEFT_FILED = "already filed well(s) were left exactly as they are"


# --------------------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------------------

def _merged_result():
    """A ``MergedResult`` as a band-result load leaves in ``state["band_results"]``."""
    from raman.session import pointlist_results as plr
    return plr.MergedResult(spectra=np.array([[1.0, 2.0, 3.0]]),
                            wavenumbers=np.array([600.0, 1200.0, 1800.0]),
                            cell_ids=np.array([1]), groups={1: "dim"})


#: The four records a collection leaves behind, one per signal, with a DISTINCT value each.
_RAMAN_SIGNALS = [("measured_ids", {1, 2}), ("bands_collected", {0}),
                  ("band_results", _merged_result), ("acquisition_sessions", [{"id": "r1"}])]
#: The one of them that belongs to the IMAGE ON SCREEN: a bright-field load clears it, and every path
#: that brings spectra back writes it (the per-band import and the area-scan coverage load).
_ON_THIS_IMAGE = _RAMAN_SIGNALS[0]
#: The three that OUTLIVE the image they were collected on, deliberately - an appended acquisition round
#: keeps them across the re-mounted sample's new bright field, which is the audit trail of round 1. So
#: they cannot say that the slide on screen has been measured, and the predicate does not read them.
_OUTLIVE_THE_IMAGE = _RAMAN_SIGNALS[1:]


def _collected(rig, key, value):
    """Record ONE signal of collected Raman on the slide on screen."""
    rig.st[key] = value() if callable(value) else value


def _cut_with_the_button(rig, *, answer=True):
    """Press Save Slide Wells, answering its before-Raman question. Returns what it asked."""
    from raman.app import dialogs
    asked = []
    real = dialogs.confirm

    def _confirm(_owner, text, **_k):
        asked.append(str(text))
        return answer
    dialogs.confirm = _confirm
    try:
        rig.tw._on_save_slide_wells()
    finally:
        dialogs.confirm = real
    return asked


def _bundles(rig):
    return {w: _sha(_bundle(rig, w)) for w in _K._WELLS if os.path.isfile(_bundle(rig, w))}


def _lines(rig):
    return [m for m, _c in rig.logs]


def _place_landmarks(rig):
    """Four landmarks enclosing the whole slide, each with a pixel AND a stage reading — the one
    calibration Herb wants to do on the single image. Stage µm is a rigid 0.7549 µm/px similarity of
    the pixels, so the fit is exact and the hull encloses every cell."""
    h, w = rig.st["bf_img"].shape[:2]
    corners = [("TL", 5.0, 5.0), ("TR", w - 6.0, 5.0), ("BR", w - 6.0, h - 6.0), ("BL", 5.0, h - 6.0)]
    rig.st["landmarks"] = [{"label": lbl, "pixel": [x, y],
                            "stage": [1000.0 + 0.7549 * x, 2000.0 + 0.7549 * y], "z": None}
                           for lbl, x, y in corners]
    return rig.st["landmarks"]


# --------------------------------------------------------------------------------------------------
# 1. Before any Raman: the slide is saved whole, and no well is cut
# --------------------------------------------------------------------------------------------------

def test_the_floppy_saves_the_whole_slide_and_cuts_no_well_before_raman(rig):
    from raman.session import experiment_store as _store
    _press(rig)
    assert os.path.isfile(_slide_zip(rig)), "the slide itself was not saved"
    assert not os.listdir(os.path.join(rig.folder, "wells")), "the slide was cut into wells"
    assert not os.path.isdir(os.path.join(rig.folder, "views")) or not os.listdir(
        os.path.join(rig.folder, "views")), "a per-well comparison record was written"
    reread = _store.load_experiment(rig.folder)
    assert reread.slides[_cap(rig.bf_path)]["file"] == _slide_zip(rig), "the index has no slide"
    assert not [w for w, h in reread.wells.items() if h.bundle_path], "a well was filed"
    assert not rig.warned, rig.warned
    said = [m for m in _lines(rig) if _NO_CUT in m]
    assert said and "6 wells found" in said[-1] and "Save Slide Wells" in said[-1], _lines(rig)
    assert rig.st["_title_shown"].endswith("Saved"), rig.st["_title_shown"]


def test_an_already_cut_well_is_never_rewritten_while_the_slide_holds_no_raman(rig):
    """The operator who filed the wells on purpose (the escape hatch) and then presses the floppy must
    not have them silently re-cut: byte-identical, and no new bundle appears."""
    _cut_with_the_button(rig)
    before = _bundles(rig)
    assert sorted(before) == sorted(_K._WELLS), "control: the button filed every well"
    os.remove(_bundle(rig, "A3"))                     # ...and one the operator deleted stays gone
    rig.logs.clear()
    _press(rig)
    assert not os.path.exists(_bundle(rig, "A3")), "a well bundle was created by the floppy"
    assert {w: s for w, s in before.items() if w != "A3"} == _bundles(rig), "a bundle was rewritten"
    # Five wells are filed at this point, so the line is the one for that state (section 6), which says
    # they were left exactly as they are rather than that they will be filed later.
    assert any(_LEFT_FILED in m and "5 already filed" in m for m in _lines(rig)), _lines(rig)
    assert os.path.isfile(_slide_zip(rig)), "the slide was not saved"


def test_the_slide_saved_before_any_raman_reopens_calibrated_and_exportable(rig):
    """The workflow Herb asked for: calibrate the stage ONCE on the single image, save, come back, and
    export from that one fit — with the slide still one image."""
    tw = rig.tw
    blocked = tw._export_block(tw._preview_plan())
    assert blocked and "landmarks" in blocked, f"control: uncalibrated, {blocked}"
    placed = [dict(lm) for lm in _place_landmarks(rig)]
    _press(rig)
    assert not os.listdir(os.path.join(rig.folder, "wells")), "calibrating first cost him the slide"
    _load_other_image(rig)
    assert not [lm for lm in rig.st.get("landmarks") or [] if lm.get("pixel") or lm.get("stage")], \
        "control: the new image dropped the calibration"
    assert tw._export_block(tw._preview_plan()), "control: the new image cannot be exported"
    _yes(rig.ctrl.open_slide, _cap(rig.bf_path))
    # The pixel AND the stage reading of every landmark, which is the calibration itself; the label is
    # the table's own row name and is not part of it.
    assert [(lm.get("pixel"), lm.get("stage")) for lm in rig.st["landmarks"]] == \
        [(lm["pixel"], lm["stage"]) for lm in placed], rig.st["landmarks"]
    assert rig.st.get("crop_origin") is None, "the reopened slide claims a parent frame"
    assert tw._export_block(tw._preview_plan()) is None, tw._export_block(tw._preview_plan())


# --------------------------------------------------------------------------------------------------
# 2. Each record of collected Raman lets the floppy file the wells, as it did before
# --------------------------------------------------------------------------------------------------

def test_the_record_of_measured_cells_lets_the_floppy_file_the_wells(rig):
    key = _ON_THIS_IMAGE[0]
    _collected(rig, *_ON_THIS_IMAGE)
    _press(rig)
    for well in _K._WELLS:
        assert os.path.isfile(_bundle(rig, well)), f"{well} was not filed although {key} says Raman"
    assert os.path.isfile(_slide_zip(rig)), "the slide itself was not saved beside its wells"
    assert ("Saved the slide and its 6 wells.", None) in rig.logs, rig.logs
    assert not any(_NO_CUT in m for m in _lines(rig)), _lines(rig)
    assert not rig.warned, rig.warned


@pytest.mark.parametrize("key, value", _OUTLIVE_THE_IMAGE,
                         ids=[k for k, _v in _OUTLIVE_THE_IMAGE])
def test_a_record_that_outlives_its_image_does_not_on_its_own_file_the_wells(rig, key, value):
    """These three are not evidence about the image on screen, so on their own they do not permit a cut.

    A bright-field load clears ``measured_ids`` and none of them, so counting them let Raman collected
    on an EARLIER image file the next, uncalibrated slide (section 2b - Herb's bug, one image later).
    They can only ever be set beside ``measured_ids`` in the first place: the per-band import writes
    ``measured_ids`` for every point it reads and adds ``bands_collected`` inside that same import, an
    appended round clears ``bands_collected`` but keeps ``measured_ids``, and a reopened session
    restores both. So nothing honest is lost here - and if a slide ever did hold only one of these, the
    cost is one deliberate press of Save Slide Wells, not a slide cut behind the operator.
    """
    _collected(rig, key, value)
    _press(rig)
    assert not os.listdir(os.path.join(rig.folder, "wells")), f"{key} alone filed the wells"
    assert any(_NO_CUT in m for m in _lines(rig)), _lines(rig)
    assert os.path.isfile(_slide_zip(rig)), "the slide itself was not saved"


@pytest.mark.parametrize("value", [None, set()], ids=["none", "empty"])
def test_an_empty_measurement_record_is_not_collected_raman(rig, value):
    """THE CONTROL for the signal above: the same key, empty, as every unmeasured slide holds it."""
    rig.st["measured_ids"] = value
    _press(rig)
    assert not os.listdir(os.path.join(rig.folder, "wells")), "an empty record was read as Raman"
    assert any(_NO_CUT in m for m in _lines(rig)), _lines(rig)


def test_a_measured_well_is_still_left_as_it_was_once_the_floppy_files_the_wells(rig):
    """Every protection the cut already had must survive the new gate: here the one that matters most,
    a well holding Raman of its own."""
    rig.st["measured_ids"] = {1, 2}
    _press(rig)
    _measure_well(rig, _K._OPENED)
    measured = _sha(_bundle(rig, _K._OPENED))
    others = {w: os.stat(_bundle(rig, w)).st_mtime_ns for w in _K._WELLS if w != _K._OPENED}
    _back_to_the_slide(rig)
    assert rig.st.get("measured_ids"), "control: the reopened slide still records its Raman"
    rig.logs.clear()
    _press(rig)
    assert _sha(_bundle(rig, _K._OPENED)) == measured, "the measured well was re-cut"
    for well, mtime in others.items():
        assert os.stat(_bundle(rig, well)).st_mtime_ns != mtime, f"{well} was not filed again"
    assert any("B3" in m and "measurements" in m for m, c in rig.logs if c == "orange"), rig.logs


# --------------------------------------------------------------------------------------------------
# 2b. The record has to belong to the IMAGE ON SCREEN, not to the one before it
# --------------------------------------------------------------------------------------------------

#: The next culture array's wells: the same six boxes under names the first slide never used, so the
#: protection that leaves a well cut from a DIFFERENT slide alone cannot be what stops a cut here.
_NEXT_WELLS = {f"C{i + 1}": c for i, (_w, c) in enumerate(sorted(_K._WELLS.items()))}


def _the_next_slide(rig):
    """Put the NEXT culture array on screen through the real Load Bright Field path and name its wells.

    The ordinary second half of an app run: finish one slide (or open a well that holds Raman), then
    load the next slide's tiff in the same window.
    """
    _load_other_image(rig)
    rig.st["slide_regions"] = {w: _K._box(*c) for w, c in _NEXT_WELLS.items()}
    rig.st["slide_region_wells"] = {w: _K._circle(*c) for w, c in _NEXT_WELLS.items()}
    rig.st["mosaic_cells"] = _K._cells()


@pytest.mark.parametrize("key, value", _RAMAN_SIGNALS, ids=[k for k, _v in _RAMAN_SIGNALS])
def test_raman_recorded_before_this_bright_field_does_not_file_this_slides_wells(rig, key, value):
    """Herb's bug one image later, and the reason the predicate reads one record and not four.

    Three of the four records a collection leaves behind survive a bright-field load - only
    ``measured_ids`` is cleared there - so a predicate that counted them answered "Raman was collected"
    for a slide that had never been on the stage, and the floppy filed it as separate wells with empty
    landmark rows, without asking and without the line that says a cut was skipped.
    """
    from raman.session import experiment_store as _store
    _collected(rig, key, value)
    _the_next_slide(rig)
    assert not [lm for lm in rig.st.get("landmarks") or [] if lm.get("stage")], \
        "control: the slide on screen carries no stage calibration"
    assert _store.slide_has_raman(rig.st) is False, f"{key} from the previous image reads as this slide's"
    rig.logs.clear()
    _press(rig)
    assert not os.listdir(os.path.join(rig.folder, "wells")), f"{key} from before this image cut it"
    assert any(_NO_CUT in m for m in _lines(rig)), _lines(rig)


def test_raman_recorded_on_the_slide_on_screen_still_files_its_wells(rig):
    """THE CONTROL for the case above: the same next slide, the same press, the record made AFTER the
    bright-field load - which is what collecting Raman on this slide leaves behind."""
    _the_next_slide(rig)
    _collected(rig, *_ON_THIS_IMAGE)
    _press(rig)
    for well in _NEXT_WELLS:
        assert os.path.isfile(_bundle(rig, well)), f"{well} was not filed"
    assert not any(_NO_CUT in m for m in _lines(rig)), _lines(rig)


def test_the_button_still_asks_on_a_slide_loaded_after_an_earlier_images_raman(rig):
    """The same leak silenced the escape hatch's question, which asks the same predicate: the operator
    got neither the floppy's line nor the button's warning."""
    _collected(rig, "band_results", _merged_result)
    _the_next_slide(rig)
    asked = _cut_with_the_button(rig, answer=False)
    assert len(asked) == 1 and "Raman" in asked[0], asked
    assert not os.listdir(os.path.join(rig.folder, "wells")), "declining still filed the wells"


def test_a_bright_field_load_clears_the_one_record_the_predicate_reads(rig):
    """The invariant the predicate rests on, stated where a change to it goes red.

    ``targeting_display._apply_bf_loaded`` clears ``measured_ids`` and not the other three. That is
    deliberate on both sides: a new image has measured nothing, while ``acquisition_sessions`` and the
    loaded spectra are the multi-round record that a re-mounted sample's new bright field must not
    destroy. So the predicate is narrowed to the cleared record instead of the other three being wiped.
    """
    from raman.session import experiment_store as _store
    for key, value in _RAMAN_SIGNALS:
        _collected(rig, key, value)
    assert _store.slide_has_raman(rig.st) is True, "control: the slide on screen holds Raman"
    _load_other_image(rig)
    assert rig.st.get("measured_ids") is None, "a bright-field load no longer clears measured_ids"
    assert _store.slide_has_raman(rig.st) is False
    survived = [k for k, _v in _OUTLIVE_THE_IMAGE if rig.st.get(k)]
    assert survived == [k for k, _v in _OUTLIVE_THE_IMAGE], (
        f"only {survived} outlived the bright-field load; if the others are cleared there now, this "
        f"predicate can read them again")


# --------------------------------------------------------------------------------------------------
# 3. Save Slide Wells: the operator's escape hatch, which asks before Raman and not after
# --------------------------------------------------------------------------------------------------

def test_the_button_asks_before_filing_wells_with_no_raman_and_declining_writes_nothing(rig):
    asked = _cut_with_the_button(rig, answer=False)
    assert len(asked) == 1, asked
    text = asked[0]
    for phrase in ("Raman", "calibrat", "own session"):
        assert phrase in text, (phrase, text)
    assert not os.listdir(os.path.join(rig.folder, "wells")), "declining still filed the wells"
    assert not os.path.isdir(os.path.join(rig.folder, "captures")), "declining kept the images"
    assert not any(m.startswith("Saved slide wells") for m in _lines(rig)), _lines(rig)


def test_confirming_the_question_files_the_wells_exactly_as_before(rig):
    asked = _cut_with_the_button(rig, answer=True)
    assert len(asked) == 1, asked
    for well in _K._WELLS:
        assert os.path.isfile(_bundle(rig, well)), f"{well} was not filed"
    counts = ", ".join(f"{w}: 3" for w in sorted(_K._WELLS))
    assert f"Saved slide wells — {counts}." in _lines(rig), _lines(rig)


def test_the_button_asks_nothing_once_raman_has_been_collected(rig):
    """After acquisition the question has nothing to warn about: the rig makes any question fail."""
    _collected(rig, *_ON_THIS_IMAGE)
    rig.tw._on_save_slide_wells()
    for well in _K._WELLS:
        assert os.path.isfile(_bundle(rig, well)), f"{well} was not filed"


# --------------------------------------------------------------------------------------------------
# 4. The predicate itself, one signal at a time, against a real AppState
# --------------------------------------------------------------------------------------------------

def test_a_state_with_no_record_of_collected_raman_reads_as_none():
    """THE CONTROL, run first: a segmented, gated, EXPORTED slide that has had nothing back yet."""
    from raman.core.app_state import AppState
    from raman.session import experiment_store as _store
    st = AppState()
    st["bands_exported"] = {0, 1}
    st["point_list_path"] = "E:/targets.txt"
    st["blank_px"] = [(1.0, 2.0)]
    st["measured_ids"] = None
    st["bands_collected"] = set()
    st["acquisition_sessions"] = []
    assert _store.slide_has_raman(st) is False


def test_the_record_of_measured_cells_on_its_own_reads_as_collected_raman():
    from raman.core.app_state import AppState
    from raman.session import experiment_store as _store
    st = AppState()
    key, value = _ON_THIS_IMAGE
    st[key] = value() if callable(value) else value
    assert _store.slide_has_raman(st) is True, key


@pytest.mark.parametrize("key, value", _OUTLIVE_THE_IMAGE,
                         ids=[k for k, _v in _OUTLIVE_THE_IMAGE])
def test_a_record_that_outlives_its_image_does_not_on_its_own_read_as_this_slides_raman(key, value):
    """Not because they are not evidence of a collection - they are - but because they are not evidence
    about the image on screen: a bright-field load clears ``measured_ids`` and leaves these standing."""
    from raman.core.app_state import AppState
    from raman.session import experiment_store as _store
    st = AppState()
    st[key] = value() if callable(value) else value
    assert _store.slide_has_raman(st) is False, key


def test_the_predicate_survives_a_bare_dict_and_nothing_at_all():
    from raman.session import experiment_store as _store
    assert _store.slide_has_raman(None) is False
    assert _store.slide_has_raman({}) is False
    assert _store.slide_has_raman({"measured_ids": {7}}) is True


# --------------------------------------------------------------------------------------------------
# 5. What a cut well inherits: the slide's imaging provenance, not the app's defaults
# --------------------------------------------------------------------------------------------------

def _set_imaging(rig):
    """Put DISTINCT values in the imaging boxes — none of them the app's construction default."""
    tw = rig.tw
    assert tw._imaging_obj_combo.currentText() == "40× (0.6)", "control: the default objective"
    assert tw._imaging_bin_spin.value() == 1 and tw._slide_wells_expected.value() == 18, "control"
    tw._imaging_obj_combo.setCurrentText("20× (0.45)")
    tw._imaging_bin_spin.setValue(3)
    tw._imaging_zoom_spin.setValue(2.5)
    tw._slide_wells_expected.setValue(4)
    tw._slide_wells_diameter_mm.setValue(6.0)
    return {"imaging_objective": "20× (0.45)", "imaging_binning": 3, "imaging_zoom": 2.5,
            "slide_wells_expected": 4}


def _manifest_of(path):
    with zipfile.ZipFile(path) as zf:
        return json.loads(zf.read("manifest.json"))


def test_a_cut_well_inherits_the_slides_imaging_objective_binning_zoom_and_expected_wells(rig):
    expected = _set_imaging(rig)
    rig.st["measured_ids"] = {1, 2}
    _press(rig)
    for well in _K._WELLS:
        man = _manifest_of(_bundle(rig, well))
        assert {k: man["display"].get(k) for k in expected} == expected, (well, man["display"])
        assert man.get("well_diameter_mm") == pytest.approx(6.0), (well, man.get("well_diameter_mm"))


def test_an_opened_cut_well_shows_the_slides_objective_and_well_count(rig):
    """The label is the trap the operator acts on: a cut well that reads "20× (0.45)" invites them to
    "correct" it to the slide's objective, and that rewrites the measured scale from the Keyence
    formula. So the opened well must READ what its slide was imaged at."""
    expected = _set_imaging(rig)
    rig.st["measured_ids"] = {1, 2}
    _press(rig)
    tw = rig.tw
    tw._imaging_obj_combo.setCurrentText("4× (0.13)")          # the last well opened left these
    tw._imaging_bin_spin.setValue(1)
    tw._imaging_zoom_spin.setValue(1.0)
    tw._slide_wells_expected.setValue(18)
    _open(rig, _K._OPENED)
    assert tw._imaging_obj_combo.currentText() == expected["imaging_objective"]
    assert tw._imaging_bin_spin.value() == expected["imaging_binning"]
    assert tw._imaging_zoom_spin.value() == pytest.approx(expected["imaging_zoom"])
    assert tw._slide_wells_expected.value() == expected["slide_wells_expected"]
    assert tw._slide_wells_diameter_mm.value() == pytest.approx(6.0)


def test_an_unknown_imaging_control_is_refused_rather_than_written():
    """The same rule the acquisition block has: a misspelt key must not be carried into every well
    under a name no reader looks for."""
    from raman.session import slide_bundle as _sb
    with pytest.raises(ValueError):
        _sb.build_well_bundle_manifest(bf_filename="s.tif", crop_hw=(4, 4), landmarks=[],
                                       um_per_px=None, crop_origin=(0, 0),
                                       imaging={"imaging_objectiv": "40× (0.6)"})


# --------------------------------------------------------------------------------------------------
# 6. When the wells are ALREADY filed, the line says they were left exactly as they are
# --------------------------------------------------------------------------------------------------

def _stages(path):
    """The stage readings a bundle's landmark rows carry — the calibration itself, as that well holds it."""
    return [lm.get("stage") for lm in _manifest_of(path)["landmarks"] if lm.get("stage")]


def test_the_line_says_the_already_filed_wells_were_left_as_they_are(rig):
    """The state Herb's slide is in right now, and the state of anyone who answers Yes to the question.

    The wells are filed, he then does what the line tells him to do — calibrate on the single image —
    and presses the floppy. Nothing is cut, which is right, and the six filed wells therefore do NOT
    carry the calibration he just did. A line saying they "are filed as separate wells once you have
    collected Raman data" would be false in front of an Experiment page that already lists six filed
    wells, and would leave him to meet the export's "place >=3 complete landmarks" with no way to
    connect it to a press that said Saved.
    """
    _cut_with_the_button(rig)
    assert sorted(_bundles(rig)) == sorted(_K._WELLS), "control: the button filed every well"
    assert _stages(_bundle(rig, "A1")) == [], "control: filed before the stage was calibrated"
    placed = [dict(lm) for lm in _place_landmarks(rig)]
    before = _bundles(rig)
    rig.logs.clear()
    _press(rig)

    said = [m for m in _lines(rig) if m.startswith("Saved the slide")]
    assert len(said) == 1, _lines(rig)
    line = said[0]
    assert "6 wells found" in line and "6 already filed" in line, line
    assert _LEFT_FILED in line and "do NOT carry" in line and "Save Slide Wells" in line, line
    assert _NO_CUT not in line, line               # ...and not the line for a slide with nothing filed
    assert before == _bundles(rig), "a filed well was rewritten"
    assert _stages(_bundle(rig, "A1")) == [], "the line is wrong: the filed well took the calibration"

    # ...and the recovery the line points at: once Raman has been collected, the same press files them
    # again from this slide, and every untouched cut then DOES carry the calibration.
    _collected(rig, *_ON_THIS_IMAGE)
    rig.logs.clear()
    _press(rig)
    assert _stages(_bundle(rig, "A1")) == [lm["stage"] for lm in placed], _stages(_bundle(rig, "A1"))
    assert any(_NO_CUT not in m and m.startswith("Saved the slide and its") for m in _lines(rig)), \
        _lines(rig)


def test_a_well_filed_under_a_name_this_slide_does_not_use_is_not_counted_as_its_own(rig):
    """THE CONTROL for the count in that line: it names the wells THIS slide would file, read from disk,
    not everything the experiment happens to hold."""
    _cut_with_the_button(rig)
    _the_next_slide(rig)                              # C1..C6: six names the first slide never used
    rig.logs.clear()
    _press(rig)
    said = [m for m in _lines(rig) if m.startswith("Saved the slide")]
    assert len(said) == 1 and _NO_CUT in said[0], said
    assert "already filed" not in said[0], said[0]
