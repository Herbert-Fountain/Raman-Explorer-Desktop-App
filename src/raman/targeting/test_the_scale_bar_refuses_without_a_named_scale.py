"""The live Scale Bar in Targeting Setup refuses, and says why, when no scale can be named.

THE DEFECT, measured on 2026-11-03 by opening copies of Herb's real saved wells in the real window.
``_refresh_scale_bar`` read ``measurement_scale(state)[0] or pixel-size widget``, and on an image with no
scale the widget holds ``image_scale.PIXEL_SIZE_DEFAULT_UM`` = 0.363, a placeholder nothing measured. So on
Lyophilized well A2 (``measurement_scale`` is ``(None, None)``) ticking Scale Bar drew 137.74 px labelled
"50 µm", and "Test of Export Quality" well B2, saved with its bar on, drew the same on opening.

The Figure Board already refuses this case (``figure_board.scale_bar``), so one app held two policies about
the same number, and the one a reader could not see behind was the one drawing on the image. It reached a
figure: A2's saved bar position sits where the "50 µm" bar sits in Herb's A2 reference figure, at the same
length. See the notebook entry of 2026-11-03 for that measurement.

The tests below go through the REAL ``TargetingWindow``, the real session save and the real reopen. Every
one states its control first, so a green result cannot come from a harness that never reached the bug. The
scales in them are the objective's 0.754884 and a fit of 1.37, distinct from the placeholder and from
every ratio between them.
"""
import json
import types
import zipfile

import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.imaging import image_scale as _iscale
from raman.targeting.test_a_landmark_fit_records_its_measured_scale import _manifest_in, _place_a_fit
from raman.targeting.test_opening_a_slide_cut_well import _real_window, _ws_pixels
from raman.targeting.test_the_scale_in_force_is_stated_where_it_is_read import _OBJECTIVE_10X, _pick_10x

_FIT = 1.37
_PLACEHOLDER = 0.363
_BAR_UM = 50.0


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def bare(_app, tmp_path, monkeypatch):
    """One image in the REAL window with no scale of its own, no objective and no fit: what a Keyence export
    with no scale tag arrives as, and what the Lyophilized wells hold."""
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
    assert _iscale.measurement_scale(tw._state) == (None, None), "control: no scale is in force"
    assert tw._pxsz_spin.value() == pytest.approx(_PLACEHOLDER), "control: the widget holds the placeholder"
    return types.SimpleNamespace(tw=tw, tmp=tmp_path)


def _drawn(tw):
    return tw._scalebar_roi.isVisible() or tw._scalebar_text.isVisible()


def _length(tw):
    return float(tw._scalebar_roi.size()[0])


def _said(tw):
    """The refusal the operator can read beside the tick box, or "" while none is shown."""
    label = tw._lbl_scale_bar_refused
    return "" if label.isHidden() else label.text()


def _save_and_reopen(state_owner):
    """Save with the bar on, then reopen from a window that has it OFF, as when coming from another well. Left on,
    the scale's own re-decision draws the bar and a restore that never applied the saved settings would still pass."""
    tw = state_owner.tw
    out = state_owner.tmp / "session.zip"
    tw._state["session_path"] = str(out)
    tw._state["_session_bf_path"] = tw._state["bf_path"]  # a real save/open records the image with the file
    tw._save_session()
    tw._chk_scalebar.setChecked(False)
    assert not _drawn(tw), "control: the bar is off before the reopen"
    tw._load_session_path(str(out))
    return out


def test_ticking_the_bar_on_an_image_with_no_scale_draws_nothing_and_says_why(bare):
    tw = bare.tw
    tw._chk_scalebar.setChecked(True)
    assert not _drawn(tw), f"a {_length(tw):.2f} px bar labelled 50 µm was drawn from nothing anyone measured"
    assert "pixel size" in _said(tw), f"the bar went away with no reason given: {_said(tw)!r}"


def test_a_refusal_is_said_only_while_the_operator_is_asking_for_a_bar(bare):
    tw = bare.tw
    assert _said(tw) == "", "control: nobody has asked for a bar, so there is nothing to refuse"
    tw._chk_scalebar.setChecked(True)
    assert _said(tw), "control: the tick produced a refusal"
    tw._chk_scalebar.setChecked(False)
    assert _said(tw) == "", "the sentence outlived the request it answered"
    assert not _drawn(tw)


def test_a_number_left_in_the_hidden_widget_is_not_a_scale(bare):
    """Three real old sessions hold 0.5 there. It is not the placeholder and it is still not a scale: the
    widget cannot say where its number came from, whatever the number is."""
    tw = bare.tw
    tw._pxsz_spin.setValue(0.5)
    tw._chk_scalebar.setChecked(True)
    assert not _drawn(tw), f"a {_length(tw):.2f} px bar was drawn from the hidden widget's 0.5"
    assert _said(tw)


def test_a_saved_well_with_its_bar_on_and_no_scale_reopens_refusing(bare):
    """The shape of the real "Test of Export Quality" well B2, through the real save and the real reopen."""
    tw = bare.tw
    tw._chk_scalebar.setChecked(True)
    out = bare.tmp / "session.zip"
    tw._state["session_path"] = str(out)
    tw._state["_session_bf_path"] = tw._state["bf_path"]
    tw._save_session()
    man = _manifest_in(out)
    assert man["pixel_size_um"] == pytest.approx(_PLACEHOLDER) and man["image_um_per_px"] is None
    assert man["fit_um_per_px"] is None, "control: the bundle has the real wells' scale fields"
    with zipfile.ZipFile(str(out)) as zf:
        saved = json.loads(zf.read("scale_bar.json").decode("utf-8"))
    assert saved["visible"] is True and saved["length_um"] == _BAR_UM, "control: it was saved with its bar on"

    tw._chk_scalebar.setChecked(False)
    tw._load_session_path(str(out))
    assert tw._chk_scalebar.isChecked(), "control: the operator's request came back with the well"
    assert not _drawn(tw), f"the reopened well drew {_length(tw):.2f} px from the saved placeholder"
    assert _said(tw), "the reopened well shows a ticked box and no bar, with no reason"


def test_the_bar_arrives_with_a_scale_and_leaves_with_it(bare):
    """The tick is the operator's request and stays. Only the drawing answers to whether a scale exists, so
    nobody has to tick again after picking the objective."""
    tw = bare.tw
    tw._chk_scalebar.setChecked(True)
    assert not _drawn(tw), "control: refused while there is no scale"

    _pick_10x(tw)
    assert _drawn(tw), "the objective pick supplied a named scale and the bar did not appear"
    assert _length(tw) == pytest.approx(_BAR_UM / _OBJECTIVE_10X, rel=1e-6)
    assert _said(tw) == "", f"a drawn bar is still being refused: {_said(tw)!r}"

    _place_a_fit(tw, _FIT)
    assert _length(tw) == pytest.approx(_BAR_UM / _FIT, rel=1e-6), "the bar did not follow the landmark fit"

    path = bare.tmp / "BF_second.tif"
    tifffile.imwrite(str(path), _ws_pixels())
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    assert _iscale.measurement_scale(tw._state) == (None, None), "control: a new image has no scale"
    assert tw._chk_scalebar.isChecked(), "control: the request stands"
    assert not _drawn(tw), "the new image kept a bar sized for the last image's scale"
    assert _said(tw)


def test_a_scale_that_cannot_say_where_it_came_from_is_refused_by_number(bare):
    """``measurement_scale`` returns such a value with a None source rather than guess one, and
    ``debris_filter.scale_provenance`` refuses it for the same reason: it is indistinguishable from the
    placeholder. Saying the number tells the operator this is not the no-scale case."""
    tw = bare.tw
    tw._state["image_um_per_px"], tw._state["image_um_per_px_source"] = 0.7, None
    assert _iscale.measurement_scale(tw._state) == (0.7, None), "control: a value with no recorded origin"
    tw._chk_scalebar.setChecked(True)
    assert not _drawn(tw), f"a {_length(tw):.2f} px bar was drawn from a scale with no origin"
    assert "0.7000" in _said(tw), f"the sentence does not name the number it refused: {_said(tw)!r}"


def test_a_capture_fit_measured_in_another_well_draws_the_bar(bare):
    tw = bare.tw
    _iscale.remember_capture_fit(tw._state, {"um_per_px": _FIT, "measured_in": "A5", "n_landmarks": 20})
    assert _iscale.measurement_scale(tw._state) == (pytest.approx(_FIT), _iscale.SCALE_SOURCE_CAPTURE_FIT)
    tw._chk_scalebar.setChecked(True)
    assert _drawn(tw), "a fit measured elsewhere in this capture is a named scale, and the bar refused it"
    assert _length(tw) == pytest.approx(_BAR_UM / _FIT, rel=1e-6)


def test_remove_takes_a_drawn_bar_down_with_the_image(bare):
    """``reset_well_state`` replaces the bar's settings, and no overlay refresher used to read them back, so
    "50 µm" stayed on an empty canvas with its box ticked (review finding, 2026-11-03)."""
    tw = bare.tw
    _pick_10x(tw)
    tw._chk_scalebar.setChecked(True)
    assert _drawn(tw), "control: a named scale, a drawn bar"
    tw._remove_bf()
    assert tw._state["scale_bar"]["visible"] is False, "control: the reset put the settings back to defaults"
    assert not _drawn(tw), "the bar stayed on the canvas after its image was removed"
    assert not tw._chk_scalebar.isChecked(), "the box is ticked over a setting that says the bar is off"


def test_remove_takes_a_refusal_down_with_the_image(bare):
    tw = bare.tw
    tw._chk_scalebar.setChecked(True)
    assert _said(tw), "control: refused"
    tw._remove_bf()
    assert _said(tw) == "", f"the sentence is about an image that is gone: {_said(tw)!r}"


def test_a_new_image_after_remove_shows_what_the_box_says(bare):
    """The state this used to reach: a ticked box, no bar and no reason, with a named scale in force."""
    tw = bare.tw
    tw._chk_scalebar.setChecked(True)
    tw._remove_bf()
    path = bare.tmp / "BF_next.tif"
    tifffile.imwrite(str(path), _ws_pixels())
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    _pick_10x(tw)
    assert _iscale.measurement_scale(tw._state)[0] == pytest.approx(_OBJECTIVE_10X), "control: a named scale"
    assert tw._chk_scalebar.isChecked() == _drawn(tw), (
        f"box ticked: {tw._chk_scalebar.isChecked()}, bar drawn: {_drawn(tw)}, reason: {_said(tw)!r}")


def test_the_bar_controls_read_the_reset_settings_after_remove(bare):
    """The spin boxes emit only on a change, so a box left at the old value could not be set back to it."""
    tw = bare.tw
    tw._sb_um.setValue(25.0)
    tw._sb_thick.setValue(15)
    tw._sb_font.setValue(60)
    tw._remove_bf()
    assert (tw._sb_um.value(), tw._sb_thick.value(), tw._sb_font.value()) == (50.0, 6, 12), (
        "the boxes show settings the reset discarded")


def test_opening_an_empty_well_takes_the_bar_down(_app, tmp_path, monkeypatch):
    """The other route through ``reset_well_state``, through the real well open."""
    from raman.core import qt_worker
    from raman.targeting.test_opening_a_slide_cut_well import _make_well_slide, _open
    monkeypatch.setattr(qt_worker, "run_in_thread", lambda fn, done, name=None: done(fn()))
    slide = _make_well_slide(tmp_path, monkeypatch, fit_um_per_px=None)
    _open(slide, "B2")
    slide.tw._chk_scalebar.setChecked(True)
    assert _drawn(slide.tw), "control: B2 has a measured scale and draws its bar"
    _open(slide, "C1")
    assert slide.tw._state.get("bf_img") is None, "control: C1 holds no image"
    assert not _drawn(slide.tw), "the previous well's bar is on an empty well"
    assert not slide.tw._chk_scalebar.isChecked(), "the box is ticked over a setting that says the bar is off"
    assert _said(slide.tw) == ""


def test_a_well_with_only_a_recorded_fit_reopens_with_its_bar(bare):
    """A committed well's shape: a fitted scale with no live landmarks, so no landmark fit can bring it back."""
    tw = bare.tw
    tw._state["fit_um_per_px"] = _FIT
    tw._chk_scalebar.setChecked(True)
    assert _length(tw) == pytest.approx(_BAR_UM / _FIT, rel=1e-6), "control: drawn at the fit"
    _save_and_reopen(bare)
    assert tw._state["fit_um_per_px"] == pytest.approx(_FIT), "control: the fit came back with the file"
    assert not tw._state.get("um_per_px") and tw._corner_count() == 0, "control: with no landmarks behind it"
    assert tw._chk_scalebar.isChecked(), "the box did not come back with the well's saved settings"
    assert _drawn(tw), f"the restored fit did not bring the bar back: {_said(tw)!r}"
    assert _length(tw) == pytest.approx(_BAR_UM / _FIT, rel=1e-6)


def test_a_cut_well_draws_the_bar_from_the_wells_measured_scale(_app, tmp_path, monkeypatch):
    """Through the real Save Slide Wells and the real open: a cut well gets its slide's named scale."""
    from raman.core import qt_worker
    from raman.targeting.test_opening_a_slide_cut_well import _WS_SCALE, _make_well_slide, _open
    monkeypatch.setattr(qt_worker, "run_in_thread", lambda fn, done, name=None: done(fn()))
    slide = _make_well_slide(tmp_path, monkeypatch, fit_um_per_px=None)
    _open(slide, "B2")
    assert _iscale.measurement_scale(slide.tw._state) == _WS_SCALE, "control: the slide's scale reached the well"
    slide.tw._chk_scalebar.setChecked(True)
    assert _drawn(slide.tw), f"a cut well with a measured scale refused its bar: {_said(slide.tw)!r}"
    assert _length(slide.tw) == pytest.approx(_BAR_UM / _WS_SCALE[0], rel=1e-6)


@pytest.mark.parametrize("name, length", [("objective", _BAR_UM / _OBJECTIVE_10X), ("fit", _BAR_UM / _FIT)])
def test_a_well_with_a_named_scale_reopens_with_its_bar(bare, name, length):
    """The restore order is load-bearing: the bar has to be re-decided AFTER the scale is back, or every
    properly scaled well would open refusing."""
    tw = bare.tw
    _pick_10x(tw) if name == "objective" else _place_a_fit(tw, _FIT)
    tw._chk_scalebar.setChecked(True)
    assert _length(tw) == pytest.approx(length, rel=1e-6), "control: drawn at this scale before the save"
    _save_and_reopen(bare)
    assert tw._chk_scalebar.isChecked()
    assert _drawn(tw), f"a well with a named scale reopened refusing: {_said(tw)!r}"
    assert _length(tw) == pytest.approx(length, rel=1e-6)
    assert _said(tw) == ""
