"""A session with a complete landmark fit RECORDS the pixel size it measured, and re-loads with it.

THE DEFECT, measured on 2026-09-23 on Herb's real saved well A5 of the Doxo slide (read-only). The well
carries 20 COMPLETE landmarks. Fitting them with the app's own
``raman.imaging.registration.fit_similarity`` gives 1.518191 µm/px, and a fit-free control — the median
stage-distance over pixel-distance across all 190 landmark pairs — agrees at 1.518461, 0.02% away. What
the bundle records is ``pixel_size_um`` 0.363 (``image_scale.PIXEL_SIZE_DEFAULT_UM``, the hidden
pixel-size widget's shipped placeholder), ``image_um_per_px`` 0.754884 with source ``objective``, and NO
fitted scale of any kind. So the fit reached ``state["um_per_px"]`` in the live session and never reached
the file, and every area in that well is computed at 0.754884 — (1.5182/0.754884)² = 4.04x too small. Its
median cell, 1146 px², reads 653 µm² where the measured scale makes it 2641 µm².

It was not a display error. The debris rule's minimum is stated in µm² (450) and converted at the scale
in force, so the stored floor is 790 px², which is 1821 µm² at the scale the same well's landmarks
measure — 4.05x the rule as written. 231 objects were excluded as debris under it, and none of them was
ever measured by Raman. A wrong scale decided which objects were cells.

Three independent gaps produced that, and these tests pin the fix for each through the REAL objects — a
real ``TargetingWindow`` built offscreen, the real Save Slide Wells, the real ``floppy_save.save``, and
the real session reader and restore:

1. the fit was never PERSISTED. ``_save_session`` wrote ``pixel_size_um`` from the WIDGET, which the fit
   never touches, and there was no manifest key that meant the fit at all;
2. the fit survived a reopen only by GUI re-computation, and not at all for a COMMITTED well, whose
   ``apply_reopen_safe_state`` nulls ``um_per_px`` by design — correctly, because the registration is
   invalid on a re-mount, but that also threw away the measurement;
3. nothing said the two scales disagreed. A5 held 1.5182 and 0.754884 in the same bundle, 101% apart,
   and one subsystem sized its Raman grid at the fit while another converted the debris cutoff at the
   objective's value.

The fitted scale standing in each test is 1.37 µm/px — DISTINCT from the wells' 0.8 that these slides
carry, from the placeholder 0.363 and from every ratio between them — and every test states its CONTROL
first: the scale the app would have used before, shown to be in force, so a green result cannot come from
a harness that never reached the bug.
"""
import json
import logging as _logging
import types
import zipfile

import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.imaging import image_scale as _iscale
from raman.targeting.test_opening_a_slide_cut_well import (
    _WS_CIRCLES, _WS_HW, _WS_SCALE, _make_well_slide, _open, _real_window, _ws_box, _ws_pixels)

#: The scale the operator's landmarks measure in these tests. Distinct from _WS_SCALE's 0.8 by +71%, so
#: the 10% disagreement rule fires, and distinct from PIXEL_SIZE_DEFAULT_UM's 0.363 by a factor that is
#: not 2 or 4, so no confusion of the two can pass for the other. 1.37 / 0.8 - 1 = +71.2%, which several
#: tests below check to one decimal place ("+71.") rather than two: the fit is re-derived by least squares
#: from the landmarks, so its last float bit — and therefore which side of +71.25 the sentence rounds to —
#: depends on the image's shape. The exact numbers are pinned in test_measured_scale_is_recorded.
_FIT = 1.37
_PLACEHOLDER = _iscale.PIXEL_SIZE_DEFAULT_UM      # 0.363
#: A5's real numbers, kept so the notebook entry's arithmetic is checked here and not only asserted.
_A5_FIT, _A5_OBJECTIVE, _A5_MEDIAN_PX = 1.5181909217691885, 0.754884, 1146


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def raman_logs():
    """``app_logging`` sets propagate=False on the ``raman`` logger, so caplog sees nothing — collect the
    records directly (the house pattern, ``test_point_provenance.raman_logs``)."""
    records = []

    class _Collect(_logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    lg = _logging.getLogger("raman")
    handler = _Collect(level=_logging.DEBUG)
    lg.addHandler(handler)
    prev = lg.level
    lg.setLevel(_logging.DEBUG)
    try:
        yield records
    finally:
        lg.removeHandler(handler)
        lg.setLevel(prev)


def _landmarks_for(shape, upp, *, n=5):
    """``n`` landmarks spanning an image of ``shape``, mapped to the stage at exactly ``upp`` µm/px, so
    the app's fit of them is that number and the expectation is not a second implementation of the fit."""
    h, w = int(shape[0]), int(shape[1])
    pts = [(10, 10), (w - 10, 12), (12, h - 10), (w - 12, h - 12), (w / 2, h / 2)][:n]
    return [{"label": f"L{i + 1}", "pixel": [float(x), float(y)],
             "stage": [4100.0 + upp * x, -2700.0 + upp * y], "z": None}
            for i, (x, y) in enumerate(pts)]


def _place_a_fit(tw, upp):
    """The operator's gesture: landmarks with stage coordinates typed in, then the table's own refresh."""
    tw._state["landmarks"] = _landmarks_for(tw._state["bf_img"].shape, upp)
    tw._update_corner_ui()                  # what the landmark table does when a stage XY is typed
    assert tw._state.get("um_per_px") == pytest.approx(upp, rel=1e-9), (
        f"control: the fit did not take ({tw._state.get('um_per_px')})")
    return upp


def _manifest_in(path):
    with zipfile.ZipFile(str(path)) as zf:
        return json.loads(zf.read("manifest.json").decode("utf-8"))


# --------------------------------------------------------------------------------------------------
# 0. the arithmetic of the defect, checked rather than quoted
# --------------------------------------------------------------------------------------------------

def test_A5s_numbers_are_what_the_notebook_entry_says_they_are():
    from raman.imaging.debris_filter import thresholds_for_scale
    assert (_A5_FIT / _A5_OBJECTIVE) ** 2 == pytest.approx(4.045, abs=1e-3)
    assert _A5_FIT / _A5_OBJECTIVE == pytest.approx(2.011, abs=1e-3), "the 2x save-time downsample"
    assert _A5_MEDIAN_PX * _A5_OBJECTIVE ** 2 == pytest.approx(653, abs=1)
    assert _A5_MEDIAN_PX * _A5_FIT ** 2 == pytest.approx(2641, abs=1)
    assert thresholds_for_scale(_A5_OBJECTIVE)["min_area_px"] == 790
    assert thresholds_for_scale(_A5_FIT)["min_area_px"] == 196
    assert 790 * _A5_FIT ** 2 == pytest.approx(1821, abs=1), (
        "the floor the 231 verdicts were judged by, in µm² at the scale the well's landmarks measure")


# --------------------------------------------------------------------------------------------------
# 1. an ordinary session save records the measured scale, and the reload uses it
# --------------------------------------------------------------------------------------------------

@pytest.fixture
def plain(_app, tmp_path, monkeypatch):
    """One image in the REAL window, with the objective's scale standing and no fit yet — the state every
    slide is in before its landmarks are placed."""
    from raman.app import dialogs
    from raman.core import qt_worker
    from raman.session import session_io
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    monkeypatch.setattr(qt_worker, "run_in_thread", lambda fn, done, name=None: done(fn()))
    tw = _real_window()
    path = tmp_path / "BF.tif"
    tifffile.imwrite(str(path), _ws_pixels())
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    tw._state["image_um_per_px"], tw._state["image_um_per_px_source"] = _WS_SCALE
    return types.SimpleNamespace(tw=tw, tmp=tmp_path)


def test_a_saved_session_records_the_scale_its_landmarks_measured(plain):
    tw = plain.tw
    # CONTROL: before the landmarks, the wells' 0.8 is what every area is converted at.
    assert _iscale.measurement_scale(tw._state) == _WS_SCALE
    assert tw._state.get("fit_um_per_px") is None, "control: no fit has been recorded"
    _place_a_fit(tw, _FIT)
    assert tw._state["fit_um_per_px"] == pytest.approx(_FIT), (
        "the fit reached the registration slot only, which is what a committed well's reopen nulls")
    out = plain.tmp / "session.zip"
    tw._state["session_path"] = str(out)
    tw._state["_session_bf_path"] = tw._state["bf_path"]  # a real save/open records the image with the file
    tw._save_session()
    man = _manifest_in(out)
    assert man["fit_um_per_px"] == pytest.approx(_FIT, rel=1e-9), (
        f"the saved session records no fitted pixel size: {man.get('fit_um_per_px')!r}. Herb's well A5 "
        f"held 20 complete landmarks and recorded none, so every area in it was 4.04x too small.")
    assert man["pixel_size_um"] == pytest.approx(_PLACEHOLDER), (
        "control: `pixel_size_um` is still the hidden WIDGET, untouched by the fit — which is exactly "
        "why it cannot be read as a measurement")


def test_the_reload_puts_the_measured_scale_back_and_the_areas_use_it(plain):
    tw = plain.tw
    _place_a_fit(tw, _FIT)
    out = plain.tmp / "session.zip"
    tw._state["session_path"] = str(out)
    tw._state["_session_bf_path"] = tw._state["bf_path"]  # a real save/open records the image with the file
    tw._save_session()
    # Stand another scale in the slots, so "it came back" cannot be "it was never cleared".
    tw._state["fit_um_per_px"] = None
    tw._state["um_per_px"] = None
    tw._state["image_um_per_px"], tw._state["image_um_per_px_source"] = _WS_SCALE
    assert _iscale.measurement_scale(tw._state) == _WS_SCALE, "control: the other scale is in force"
    tw._load_session_path(str(out))                        # the REAL reopen
    assert tw._state["fit_um_per_px"] == pytest.approx(_FIT, rel=1e-9)
    assert _iscale.measurement_scale(tw._state) == (pytest.approx(_FIT, rel=1e-9),
                                                    _iscale.SCALE_SOURCE_FIT)


def test_a_bundle_written_before_the_key_existed_is_RECOVERED_from_its_own_landmarks(plain):
    """A repair must RECOVER a value, not merely avoid losing it. A session saved by an older build has
    no ``fit_um_per_px`` — but its landmarks are in the file, and they are a second, independent source
    for the number, which is how every well already on Herb's disk gets its scale back."""
    tw = plain.tw
    _place_a_fit(tw, _FIT)
    out = plain.tmp / "old.zip"
    tw._state["session_path"] = str(out)
    tw._state["_session_bf_path"] = tw._state["bf_path"]  # a real save/open records the image with the file
    tw._save_session()
    _strip_key(out, "fit_um_per_px")
    assert "fit_um_per_px" not in _manifest_in(out), "control: the bundle now looks like an old one"
    tw._state["fit_um_per_px"] = None
    tw._load_session_path(str(out))
    assert tw._state["fit_um_per_px"] == pytest.approx(_FIT, rel=1e-6), (
        "an older bundle's fitted scale was not recovered from its own paired landmarks")


def _strip_key(zip_path, key):
    with zipfile.ZipFile(str(zip_path)) as zf:
        members = [(i.filename, zf.read(i.filename)) for i in zf.infolist()]
    man = json.loads(dict(members)["manifest.json"].decode("utf-8"))
    man.pop(key, None)
    with zipfile.ZipFile(str(zip_path), "w", zipfile.ZIP_DEFLATED) as zf:
        for name, blob in members:
            zf.writestr(name, json.dumps(man).encode("utf-8") if name == "manifest.json" else blob)


def test_clearing_the_landmarks_withdraws_the_REGISTRATION_and_not_the_measurement(plain):
    """A scale is not a registration. Clearing the landmark table destroys this mount's pixel→stage map;
    it does not change how big a pixel on this image is, and only a NEW IMAGE does."""
    tw = plain.tw
    _place_a_fit(tw, _FIT)
    tw._state["landmarks"] = []
    tw._refresh_fit_accuracy()
    assert tw._state.get("um_per_px") is None, "control: the registration is gone, as it must be"
    assert tw._state["fit_um_per_px"] == pytest.approx(_FIT)
    assert _iscale.measurement_scale(tw._state)[1] == _iscale.SCALE_SOURCE_FIT
    # A DIFFERENT image, though, has no fit of its own — ever.
    other = plain.tmp / "other.tif"
    tifffile.imwrite(str(other), _ws_pixels())
    tw._apply_bf_loaded(tw._read_bf_arrays(str(other)))
    assert tw._state.get("fit_um_per_px") is None, (
        "a newly loaded image kept the previous image's fitted pixel size")


def test_a_committed_well_keeps_its_measured_scale_and_keeps_the_export_blocked(plain):
    """The case that cost the most. ``apply_reopen_safe_state`` nulls the registration on reopen — right,
    because a re-mounted slide's pixel→stage map is unknown — and that also threw away the operator's
    measurement, so every area in the well silently reverted to the image's own scale."""
    from raman.targeting.targeting_export import reopen_export_block_reason
    tw = plain.tw
    _place_a_fit(tw, _FIT)
    tw._state["acquisition_sessions"] = [{"acq_date": "2026-09-01", "round_id": 1}]
    out = plain.tmp / "committed.zip"
    tw._state["session_path"] = str(out)
    tw._state["_session_bf_path"] = tw._state["bf_path"]  # a real save/open records the image with the file
    tw._save_session()
    tw._state["fit_um_per_px"] = None
    tw._load_session_path(str(out))
    assert tw._state.get("um_per_px") is None, (
        "control: a committed well reopens with its registration stood down — this must not change")
    reason = reopen_export_block_reason(tw._state)
    assert reason and "Re-register" in reason, f"the coordinate export was re-armed: {reason!r}"
    assert _iscale.measurement_scale(tw._state) == (pytest.approx(_FIT, rel=1e-6),
                                                    _iscale.SCALE_SOURCE_FIT), (
        "the reopened committed well reports its cell areas at the image's scale again, which on Herb's "
        "slide is 4.04x wrong")


# --------------------------------------------------------------------------------------------------
# 2. the >10% disagreement is stated out loud, and blocks nothing
# --------------------------------------------------------------------------------------------------

def test_a_fit_that_disagrees_with_the_image_scale_by_more_than_10pc_is_SAID(plain):
    from raman.app.gui_flows import log_text, text_added
    tw = plain.tw
    before = log_text(tw)
    _place_a_fit(tw, _FIT)                        # 1.37 against the wells' 0.8: +71%
    said = text_added(before, log_text(tw))
    assert "WARNING" in said and "1.3700" in said and "0.8000" in said, (
        f"the fit and the image scale are 71% apart and nothing said so: {said!r}")
    assert "+71." in said, said
    assert "Nothing is blocked" in said
    assert "the landmark fit" in said, "the sentence does not name which scale the areas are using"


def test_a_fit_that_AGREES_says_nothing_about_a_disagreement(plain):
    """The control for the test above: the same route with a fit close to the image's own scale is silent,
    so "said" there is the warning and not this path having become chatty."""
    from raman.app.gui_flows import log_text, text_added
    tw = plain.tw
    before = log_text(tw)
    _place_a_fit(tw, 1.05 * _WS_SCALE[0])
    assert "WARNING" not in text_added(before, log_text(tw)), text_added(before, log_text(tw))


def test_the_disagreement_is_on_screen_and_not_only_in_the_log(plain):
    """Herb would have caught this in a second with the line on screen: the fit-accuracy readout sits
    beside the landmark table and is where an operator looks after placing one."""
    tw = plain.tw
    _place_a_fit(tw, 1.05 * _WS_SCALE[0])
    assert "disagrees" not in tw._lbl_fit_accuracy.text(), "control: an agreeing fit says nothing"
    _place_a_fit(tw, _FIT)
    assert "disagrees" in tw._lbl_fit_accuracy.text(), (
        f"the fit readout says nothing about the disagreement: {tw._lbl_fit_accuracy.text()!r}")


def test_the_drawn_scale_bar_uses_the_scale_in_force_and_not_the_hidden_widget(plain):
    """A drawn bar is a claim a reader measures off the page. On A5 a 50 µm bar drew 137.7 px from the
    placeholder where the fit says 32.9 px — 4.18x too long, on an image whose fit is in the same file."""
    from raman.core import scale_bar as _sb
    tw = plain.tw
    tw._state["scale_bar"] = dict(_sb.default_settings(), visible=True, length_um=50.0,
                                  pos=[100.0, 100.0])
    assert tw._pxsz_spin.value() == pytest.approx(_PLACEHOLDER), "control: the widget is at 0.363"
    tw._refresh_scale_bar()
    at_wells = tw._scalebar_roi.size()[0]
    assert at_wells == pytest.approx(50.0 / _WS_SCALE[0], rel=1e-6), (
        f"the bar was drawn from the placeholder widget, not the scale in force: {at_wells}")
    _place_a_fit(tw, _FIT)
    assert tw._scalebar_roi.size()[0] == pytest.approx(50.0 / _FIT, rel=1e-6), (
        "the bar did not follow the landmark fit")


# --------------------------------------------------------------------------------------------------
# 3. a well cut from a slide with NO fit, calibrated on its own, keeps ITS fit
# --------------------------------------------------------------------------------------------------

@pytest.fixture
def well_slide(_app, tmp_path, monkeypatch):
    """The two-circular-well slide of ``test_opening_a_slide_cut_well``: a measurement scale of 0.8 µm/px
    from its wells and NO landmark fit, which is Herb's slide's case exactly (4 landmarks, every one
    ``{"pixel": None, "stage": None}``), cut into A1 and B2 by the REAL Save Slide Wells."""
    from raman.core import qt_worker
    monkeypatch.setattr(qt_worker, "run_in_thread", lambda fn, done, name=None: done(fn()))
    return _make_well_slide(tmp_path, monkeypatch, fit_um_per_px=None)


def _press_the_floppy(slide):
    """One press of the floppy with the cut well open — the route that actually saves it."""
    from raman.app import floppy_save
    kind = floppy_save.save(controller=slide.ctrl, targeting_shared={"state": slide.tw._state},
                            session_ops=slide.tw._targeting_session_ops,
                            open_targeting_setup_window=lambda: None)
    assert kind == floppy_save.WELL, f"the floppy did not treat the open cut well as a well: {kind}"


def test_a_cut_well_starts_from_its_slides_scale_and_has_no_fit_of_its_own(well_slide):
    tw = well_slide.tw
    _open(well_slide, "B2")
    assert _iscale.measurement_scale(tw._state) == _WS_SCALE, _iscale.measurement_scale(tw._state)
    assert tw._state.get("fit_um_per_px") is None, (
        "a well cut from a slide with no fit must inherit no fit either")
    man = _manifest_in(well_slide.exp.well("B2").bundle_path)
    assert man["fit_um_per_px"] is None and man["pixel_size_um"] is None


def test_a_cut_well_CALIBRATED_ON_ITS_OWN_keeps_its_fit_through_the_floppy_and_a_reopen(well_slide):
    """The whole point of the cut-well case: the slide could never have a fit (a PDMS slide has no
    fiducials), so the fit belongs to the well, and it has to survive the well's own save."""
    tw = well_slide.tw
    _open(well_slide, "B2")
    # CONTROL: the slide's wells scale is what the well's areas use before the operator calibrates it.
    assert _iscale.measurement_scale(tw._state) == _WS_SCALE
    _place_a_fit(tw, _FIT)
    _press_the_floppy(well_slide)
    man = _manifest_in(well_slide.exp.well("B2").bundle_path)
    assert man["fit_um_per_px"] == pytest.approx(_FIT, rel=1e-9), (
        f"the well's own fit was not recorded: {man.get('fit_um_per_px')!r}")
    _open(well_slide, "A1")
    # A1 is cut from the SAME capture, so it reports the capture's measured scale — under the capture's own
    # tag, never as a fit of its own (Herb, 2026-09-23: a crop does not change µm/px; see
    # session/test_a_captures_measured_scale_reaches_every_well.py). Since 2026-10-02 the floppy refreshes
    # the experiment's index when the well lands, so this holds at once rather than after a reopen.
    assert _iscale.measurement_scale(tw._state) == (pytest.approx(_FIT, rel=1e-9),
                                                    _iscale.SCALE_SOURCE_CAPTURE_FIT), (
        _iscale.measurement_scale(tw._state))
    assert tw._state.get("fit_um_per_px") is None, (
        "B2's fitted scale carried into A1 — one well's measurement on another well's cells")
    _open(well_slide, "B2")
    assert _iscale.measurement_scale(tw._state) == (pytest.approx(_FIT, rel=1e-6),
                                                    _iscale.SCALE_SOURCE_FIT), (
        f"B2 lost the fit it was calibrated with: {_iscale.measurement_scale(tw._state)}")


def test_the_slide_wells_panel_states_the_scale_in_force_for_THIS_well(well_slide):
    """The always-visible statement. It already said "Pixel size in force: …"; what it did not do was
    notice a landmark fit disagreeing with the image scale — the two numbers that sat in Herb's A5."""
    tw = well_slide.tw
    _open(well_slide, "B2")
    before = tw._well_scale_text()
    assert "0.8000 µm/px" in before and "the well diameter you entered" in before, before
    assert "WARNING" not in before, "control: with no fit there is nothing to disagree with"
    _place_a_fit(tw, _FIT)
    said = tw._well_scale_text()
    assert "Pixel size in force: 1.3700 µm/px, from the landmark fit" in said, said
    assert "0.8000 µm/px" in said and "+71." in said, (
        f"the panel states one scale and says nothing about the other: {said!r}")
    # Guard the RENDERED label, not only the return value: Qt keeps the last text it was given.
    tw._refresh_slide_regions_summary()
    lbl = tw._slide_regions_summary_lbl
    assert not lbl.isHidden(), (
        "a well cut from a slide carries no region outlines, so this panel hid altogether and the "
        "opened well stated its pixel size nowhere")
    assert "from the landmark fit" in lbl.text() and "+71." in lbl.text(), lbl.text()


def test_remove_debris_is_not_blocked_by_the_disagreement_and_records_its_scale(well_slide):
    """Non-blocking, and the record says which scale converted the cutoff and whether it was measured."""
    from raman.targeting.test_opening_a_slide_cut_well import _press_remove_debris
    tw = well_slide.tw
    _open(well_slide, "B2")
    _place_a_fit(tw, _FIT)
    marked, said = _press_remove_debris(tw)
    assert "WARNING" in said and "+71." in said, f"the pass said nothing about it: {said!r}"
    assert "object(s) as debris" in said, f"the disagreement BLOCKED the pass: {said!r}"
    assert "measured on this image" in said, said
    pol = next(iter(marked.values()))["debris_policy"] if marked else None
    assert pol is not None, f"nothing was excluded, so no record was written: {said!r}"
    assert pol["um_per_px"] == pytest.approx(_FIT) and pol["um_per_px_source"] == "landmark_fit"
    assert pol["um_per_px_measured"] is True
    from raman.imaging.debris_filter import thresholds_for_scale
    assert pol["min_area_px"] == thresholds_for_scale(_FIT)["min_area_px"], (
        "the stored floor is not the rule's 450 µm² at the scale the record names")


def test_remove_debris_REFUSES_a_scale_that_cannot_name_where_it_came_from(well_slide):
    """The placeholder's case: a number with no recorded origin is indistinguishable from the shipped
    0.363, and a µm² cutoff converted at a placeholder is a cutoff nobody chose."""
    from raman.app.gui_flows import log_text, text_added
    tw = well_slide.tw
    _open(well_slide, "B2")
    tw._state["image_um_per_px"], tw._state["image_um_per_px_source"] = _PLACEHOLDER, None
    assert _iscale.measurement_scale(tw._state) == (_PLACEHOLDER, None), "control: in force, unnamed"
    before = log_text(tw)
    tw._on_remove_debris()
    said = text_added(before, log_text(tw))
    assert "cannot say where it came from" in said, said
    assert "object(s) as debris" not in said, f"the pass ran at an unnamed scale: {said!r}"


def test_remove_debris_WARNS_but_RUNS_at_a_trusted_unmeasured_scale(well_slide):
    """The decision, in the app: refusing here would have blocked Herb's actual workflow, because the
    objective pick is what every PDMS slide carries before its landmarks are placed."""
    from raman.targeting.test_opening_a_slide_cut_well import _press_remove_debris
    tw = well_slide.tw
    _open(well_slide, "B2")
    tw._state["image_um_per_px_source"] = _iscale.SCALE_SOURCE_OBJECTIVE
    _marked, said = _press_remove_debris(tw)
    assert "not one measured on this image" in said, said
    assert "object(s) as debris" in said, f"a trusted objective scale was refused: {said!r}"
    assert "a trusted value not measured on this image" in said, said


def test_the_comparison_record_of_a_calibrated_well_carries_its_fit(well_slide, tmp_path):
    """The plate's own reader. All 15 records of Herb's experiment hold ``um_per_px`` NaN because they
    were written on the slide and A5's later fit never refreshed its own, so the comparison table
    reported A5 at 653 µm² median while A5's own bundle reported 2641."""
    from raman.session import well_gate, well_view
    tw = well_slide.tw
    _open(well_slide, "B2")
    out = str(tmp_path / "B2.npz")
    assert well_view.write_view_record(tw._state, out, well_id="B2", capture_id="c", origin=(0, 0))
    control = well_view.read_view_obs(out)
    assert well_gate._area_scale(control)[1] == _WS_SCALE[1], "control: the slide's wells scale"
    _place_a_fit(tw, _FIT)
    assert well_view.write_view_record(tw._state, out, well_id="B2", capture_id="c", origin=(0, 0))
    obs = well_view.read_view_obs(out)
    upp, source = well_gate._area_scale(obs)
    assert (upp, source) == (pytest.approx(_FIT), _iscale.SCALE_SOURCE_FIT), (upp, source)


# --------------------------------------------------------------------------------------------------
# 4. a well cut from a slide that DOES have a fit inherits the slide's measurement
# --------------------------------------------------------------------------------------------------

def test_a_well_cut_from_a_fitted_slide_inherits_the_slides_measured_scale(_app, tmp_path,
                                                                          monkeypatch):
    from raman.core import qt_worker
    monkeypatch.setattr(qt_worker, "run_in_thread", lambda fn, done, name=None: done(fn()))
    slide = _make_well_slide(tmp_path, monkeypatch, fit_um_per_px=0.93)
    man = _manifest_in(slide.exp.well("B2").bundle_path)
    assert man["fit_um_per_px"] == pytest.approx(0.93), (
        f"the cut well did not record its slide's fitted scale: {man.get('fit_um_per_px')!r}")
    _open(slide, "B2")
    assert slide.tw._state["fit_um_per_px"] == pytest.approx(0.93)
    assert _iscale.measurement_scale(slide.tw._state)[1] == _iscale.SCALE_SOURCE_FIT


def test_the_cut_wells_own_image_and_circle_are_not_disturbed(well_slide):
    """A bracket on the change: the well cut here is still the well the other tests describe."""
    tw = well_slide.tw
    _open(well_slide, "B2")
    cx, cy, r = _WS_CIRCLES["B2"]
    assert tw._state["bf_img"].shape == (int(2 * r), int(2 * r))
    ox, oy = _ws_box(cx, cy, r)[:2]
    circle = tw._state["slide_region_wells"]["B2"]
    assert (circle["cx"], circle["cy"], circle["r"]) == (cx - ox, cy - oy, r)
    assert _WS_HW == (700, 1300), "the harness slide's shape, quoted so a change to it is visible here"
